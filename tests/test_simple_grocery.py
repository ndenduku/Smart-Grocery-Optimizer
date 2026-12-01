"""Observed-product lists, bounded catalog fetching and exact independent totals."""
from datetime import date
import json
import unittest
from unittest.mock import MagicMock

from open_prices import OpenPricesError, parse_prices
from simple_grocery import (MAX_PAGES, ProductCatalog, ProductCatalogClient,
                            calculate_list, group_products)
from test_open_prices import observation
from test_ingredient_ui import FormInputs
import test_catalog_shopping_ui as catalog_ui
import test_regression as regression


def page(*rows, number=1, pages=1, total=None):
    return json.dumps({'items':list(rows), 'page':number, 'pages':pages,
                       'total':len(rows) if total is None else total}).encode()


class SimpleGroceryModelTests(unittest.TestCase):
    def rows(self, *rows):
        return parse_prices(page(*rows), today=date(2026,11,29))[0]

    def catalog(self):
        rows=self.rows(observation(price=0.29), observation(id=124,product_code='0001234567888',price=1.99))
        return ProductCatalog(group_products(rows),'2026-11-29',2,0,False)

    def test_exact_sum_uses_integer_cents(self):
        lines,total=calculate_list(self.catalog(),[('0001234567895',3),('0001234567888',2)],
                                  today=date(2026,11,29),max_age_days=30)
        self.assertEqual(total,485)
        self.assertEqual([line.cents for line in lines],[87,398])

    def test_latest_date_wins_but_conflicting_ties_stay_unknown(self):
        rows=self.rows(observation(),observation(id=124,price=1.25,date='2026-11-15'),
                       observation(id=125,price=2.25,date='2026-11-15'))
        products=group_products(rows)
        self.assertEqual(len(products),1)
        self.assertTrue(products[0].conflicting)
        self.assertEqual(products[0].observation.observed_date,'2026-11-15')
        with self.assertRaises(ValueError):
            calculate_list(ProductCatalog(products,'2026-11-29',3,0,False),[('0001234567895',1)],
                           today=date(2026,11,29),max_age_days=30)

    def test_bad_counts_unknown_duplicate_and_stale_selections_rejected(self):
        for selections,age in (([],30),([('missing',1)],30),([('0001234567895',0)],30),
             ([('0001234567895',True)],30),([('0001234567895',100)],30),
             ([('0001234567895',1),('0001234567895',1)],30),([('0001234567895',1)],7)):
            with self.assertRaises(ValueError):
                calculate_list(self.catalog(),selections,today=date(2026,11,29),max_age_days=age)

    def test_fetches_all_pages_once_and_reuses_cache(self):
        fetch=MagicMock(side_effect=[page(observation(),pages=2,total=2),
            page(observation(id=124,product_code='0001234567888'),number=2,pages=2,total=2)])
        client=ProductCatalogClient(fetch=fetch)
        catalog=client.refresh(today=date(2026,11,29))
        self.assertEqual(len(catalog.products),2)
        self.assertFalse(catalog.truncated)
        self.assertEqual(client.refresh(today=date(2026,11,29)),catalog)
        self.assertEqual(fetch.call_count,2)
        self.assertEqual(fetch.call_args.kwargs,{'page':2,'size':100})

    def test_safety_page_limit_is_labeled_incomplete(self):
        def many(*,page,size):
            return globals()['page'](observation(id=page),number=page,pages=MAX_PAGES+1,total=MAX_PAGES+1)
        client=ProductCatalogClient(fetch=many)
        catalog=client.refresh(today=date(2026,11,29))
        self.assertTrue(catalog.truncated)
        self.assertEqual(catalog.observations,MAX_PAGES)

    def test_failed_or_inconsistent_page_never_publishes_partial_catalog(self):
        for response in (b'bad',page(observation(id=124),number=2,pages=3,total=3),
                         page(observation(id=124),number=1,pages=2,total=2)):
            client=ProductCatalogClient(fetch=MagicMock(side_effect=[page(observation(),pages=2,total=2),response]))
            with self.assertRaises(OpenPricesError):
                client.refresh(today=date(2026,11,29))
            self.assertIsNone(client.cached())


class SimpleGroceryUITests(unittest.TestCase):
    setUp_base=catalog_ui.CatalogShoppingUITests.setUp
    request=catalog_ui.CatalogShoppingUITests.request
    token=catalog_ui.CatalogShoppingUITests.token
    recipe_form=catalog_ui.CatalogShoppingUITests.recipe_form
    create_recipe=catalog_ui.CatalogShoppingUITests.create_recipe

    def setUp(self):
        self.setUp_base()
        self.client=self.web['app'].state.product_catalog_client
        self.client.fetch=MagicMock(return_value=page(observation(),observation(id=124,product_code='0001234567888',price=1.99)))

    def refresh(self):
        return self.request('POST','/grocery-list',form={'action':'refresh','form_token':self.token('/grocery-list')})

    def form(self, **changes):
        status,_,body=self.request('GET','/grocery-list')
        self.assertEqual(status,200,body)
        return {'action':'calculate','form_token':FormInputs(body).values['form_token'],
                'max_age_days':'30','product_id':'0001234567895','qty_0001234567895':'2'} | changes

    def test_get_never_fetches_and_refresh_is_readonly(self):
        before=self.path.read_bytes()
        self.assertEqual(self.request('GET','/grocery-list')[0],200)
        self.client.fetch.assert_not_called()
        self.assertEqual(self.refresh()[0],200)
        self.refresh()
        self.assertEqual(self.client.fetch.call_count,1)
        self.assertEqual(self.path.read_bytes(),before)

    def test_calculation_and_multiple_items_do_not_trust_browser_prices(self):
        self.refresh()
        before=self.path.read_bytes()
        fields=list(self.form(price='0',total='0').items())+[('product_id','0001234567888'),('qty_0001234567888','3')]
        status,_,body=self.request('POST','/grocery-list',form=fields)
        self.assertEqual(status,200,body)
        self.assertIn('$14.47',body)
        self.assertIn('Your grocery list',body)
        self.assertIn('Print grocery list',body)
        self.assertEqual(self.path.read_bytes(),before)
        self.assertEqual(self.client.fetch.call_count,1)

    def test_stale_conflicting_invalid_and_expired_input_never_yields_total(self):
        self.refresh()
        before=self.path.read_bytes()
        for changes in ({'max_age_days':'7'},{'qty_0001234567895':'-1'},
                        {'qty_0001234567895':'1.5'},{'product_id':'missing'},{'form_token':'corrupt'}):
            status,_,body=self.request('POST','/grocery-list',form=self.form(**changes))
            self.assertEqual(status,400,body)
            self.assertNotIn('id="list-heading"',body)
        form=self.form();self.client._expires=0
        self.assertEqual(self.request('POST','/grocery-list',form=form)[0],400)
        self.assertEqual(self.path.read_bytes(),before)

    def test_policy_update_and_conflict_display(self):
        self.refresh()
        status,_,body=self.request('POST','/grocery-list',form=self.form(action='policy',max_age_days='7'))
        self.assertEqual(status,200,body)
        self.assertIn('Outside selected price-age limit',body)
        self.client._expires=0
        self.client.fetch=MagicMock(return_value=page(observation(),observation(id=125,price=9.99)))
        self.refresh()
        body=self.request('GET','/grocery-list')[2]
        self.assertIn('Unknown — conflicting',body)
        self.assertEqual(self.request('POST','/grocery-list',form=self.form())[0],400)

    def test_empty_failure_and_escaped_product_names(self):
        self.client.fetch=MagicMock(side_effect=OpenPricesError('offline'))
        self.assertEqual(self.refresh()[0],502)
        self.client.fetch=MagicMock(return_value=page())
        self.assertIn('No supported products',self.refresh()[2])
        self.client._expires=0
        self.client.fetch=MagicMock(return_value=page(observation(product={'product_name':'<script>fixture</script>'})))
        body=self.refresh()[2]
        self.assertIn('&lt;script&gt;fixture&lt;/script&gt;',body)
        self.assertNotIn('<script>fixture</script>',body)


class SimpleGroceryLegacyTests(unittest.TestCase):
    setUp=regression.PantryRegressionTests.setUp
    request=regression.PantryRegressionTests.request

    def test_setup_gate_is_readonly(self):
        before=self.path.read_bytes()
        self.assertEqual(self.request('GET','/grocery-list')[0],503)
        self.assertEqual(self.request('POST','/grocery-list')[0],503)
        self.assertEqual(self.path.read_bytes(),before)
