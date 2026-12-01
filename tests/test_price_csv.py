"""Local CSV preview/confirmation and atomic catalog writes on disposable data."""
from dataclasses import replace
import sqlite3
import unittest

from price_csv import COLUMNS, preview_prices
from test_ingredient_ui import FormInputs
import test_catalog_shopping_ui as catalog_ui
import test_regression as regression


class PriceCSVTests(unittest.TestCase):
    setUp = catalog_ui.CatalogShoppingUITests.setUp
    request = catalog_ui.CatalogShoppingUITests.request
    token = catalog_ui.CatalogShoppingUITests.token
    recipe_form = catalog_ui.CatalogShoppingUITests.recipe_form
    create_recipe = catalog_ui.CatalogShoppingUITests.create_recipe

    def route_path(self):
        return '/catalog/stores/store-a/import-prices'

    def csv(self, **changes):
        row = dict(product_id='rice-500', price='4.25', status='estimated',
                   source='User observation', source_reference='receipt:fixture',
                   observed_at='2026-11-25T10:00:00Z', valid_until='')
        row.update(changes)
        return ','.join(COLUMNS) + '\n' + ','.join(row.values()) + '\n'

    def preview(self, text=None):
        return self.request('POST', self.route_path(), form={
            'form_token': self.token(self.route_path()), 'csv_text': self.csv() if text is None else text})

    def confirmation(self, text=None):
        status, _, body = self.preview(text)
        self.assertEqual(status, 200, body)
        return FormInputs(body).values | {'confirmed': 'yes'}

    def test_preview_is_readonly_and_save_appends_exact_cents_and_preserves_history(self):
        before = self.path_db_bytes()
        form = self.confirmation()
        self.assertEqual(self.path_db_bytes(), before)
        status, _, body = self.request('POST', self.route_path(), form=form)
        self.assertEqual(status, 303, body)
        history = self.catalog.price_history('rice-500', store_id='store-a')
        self.assertEqual(len(history), 2)
        self.assertEqual(history[-1].observation.price.amount_cents, 425)
        self.assertEqual(history[-1].observation.status, 'estimated')

    def path_db_bytes(self):
        return self.path.read_bytes()

    def test_invalid_rows_preserve_database(self):
        before = self.path.read_bytes()
        for text in ('', self.csv(price='NaN'), self.csv(price='1.005'), self.csv(price='9999999999999999999'), self.csv(product_id='missing'),
                     self.csv(observed_at='2027-01-01T00:00:00Z'), self.csv(observed_at='2026-11-25'),
                     self.csv(status='live'), self.csv() + self.csv().split('\n')[1] + '\n',
                     self.csv().replace('product_id,price', 'price,product_id'), 'x' * 64001):
            with self.subTest(text=text[:90]):
                status, _, body = self.preview(text)
                self.assertEqual(status, 400, body)
                self.assertIn('role="alert"', body)
        self.assertEqual(self.path.read_bytes(), before)

    def test_confirmation_required_and_csv_cannot_change_after_preview(self):
        form = self.confirmation()
        before = self.path.read_bytes()
        for changes in ({'confirmed': ''}, {'csv_text': self.csv(price='0')},
                        {'form_token': 'corrupt'}, {'action': ''}):
            status, _, _ = self.request('POST', self.route_path(), form=form | changes)
            self.assertEqual(status, 400)
        self.assertEqual(self.path.read_bytes(), before)

    def test_replaying_same_confirmation_does_not_duplicate_history(self):
        form = self.confirmation()
        self.assertEqual(self.request('POST', self.route_path(), form=form)[0], 303)
        before = self.path.read_bytes()
        self.assertEqual(self.request('POST', self.route_path(), form=form)[0], 400)
        self.assertEqual(self.path.read_bytes(), before)

    def test_atomic_batch_rolls_back_when_later_row_conflicts(self):
        first = replace(self.quote, id='new-first')
        before = self.path.read_bytes()
        with self.assertRaises(sqlite3.IntegrityError):
            self.catalog.append_prices((first, self.quote))
        self.assertEqual(self.path.read_bytes(), before)

    def test_wrong_store_and_missing_store(self):
        from products import Store
        self.catalog.create_store(Store('other', 'Other store', 'Other branch'))
        path = '/catalog/stores/other/import-prices'
        before = self.path.read_bytes()
        self.assertEqual(self.request('POST', path, form={
            'form_token': self.token(path), 'csv_text': self.csv()})[0], 400)
        form = self.confirmation()
        self.assertEqual(self.request('POST', path, form=form)[0], 400)
        self.assertEqual(self.request('GET', '/catalog/stores/missing/import-prices')[0], 404)
        self.assertEqual(self.path.read_bytes(), before)

    def test_quoted_sources_escape_html_and_preserve_commas(self):
        text = self.csv(source='"<script>fixture</script>, receipt"')
        status, _, body = self.preview(text)
        self.assertEqual(status, 200, body)
        self.assertIn('&lt;script&gt;fixture&lt;/script&gt;, receipt', body)
        self.assertNotIn('<script>fixture</script>', body)

    def test_parser_rejects_malformed_csv_and_empty_batch(self):
        for text in (','.join(COLUMNS) + '\n', ','.join(COLUMNS) + '\n"unterminated',
                     self.csv() + '\x00', self.csv().replace(',4.25,', ',4.25,extra,')):
            with self.assertRaises(ValueError):
                preview_prices(text, store_id='store-a', products={'rice-500': self.product},
                               now=catalog_ui.AS_OF, batch_id='fixture')

    def test_row_limit_accepts_100_and_rejects_101(self):
        products = {f'fixture-{i}': replace(self.product, id=f'fixture-{i}') for i in range(101)}
        text = ','.join(COLUMNS) + '\n' + '\n'.join(
            f'fixture-{i},1.25,estimated,Fixture,receipt:fixture,2026-11-25T10:00:00Z,' for i in range(100))
        self.assertEqual(len(preview_prices(text, store_id='store-a', products=products,
                         now=catalog_ui.AS_OF, batch_id='limit')), 100)
        with self.assertRaisesRegex(ValueError, 'at most 100'):
            preview_prices(text + '\nfixture-100,1.25,estimated,Fixture,receipt:fixture,2026-11-25T10:00:00Z,',
                           store_id='store-a', products=products, now=catalog_ui.AS_OF, batch_id='limit')


class PriceCSVLegacyTests(unittest.TestCase):
    setUp = regression.PantryRegressionTests.setUp
    request = regression.PantryRegressionTests.request

    def test_unconfigured_import_does_not_migrate_or_write(self):
        before = self.path.read_bytes()
        path = '/catalog/stores/missing/import-prices'
        self.assertEqual(self.request('GET', path)[0], 503)
        self.assertEqual(self.request('POST', path)[0], 503)
        self.assertEqual(self.path.read_bytes(), before)
