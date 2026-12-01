"""Provider contracts and explicit imports, with synthetic fixtures and no live API."""
from datetime import date
from email.message import Message
import json
import ssl
from unittest.mock import MagicMock, patch
from urllib.error import URLError
import unittest

from open_prices import (MAX_BYTES, OpenPricesClient, OpenPricesError, NoRedirect,
                         STORE, parse_prices, fetch_public_prices)
from products import ProductPackage, Store
from test_ingredient_ui import FormInputs
import test_catalog_shopping_ui as catalog_ui
import test_regression as regression


def observation(**changes):
    """Synthetic record matches documented fields; no contributor data is retained."""
    row = dict(id=123, location_id=3984, currency='USD', price=4.25,
               price_is_discounted=False, duplicate_of=None, type='PRODUCT', price_per=None,
               product_code='0001234567895', proof_id=456, date='2026-11-14',
               location={'osm_id': 29494712, 'osm_type': 'WAY'},
               product={'product_name': 'Synthetic rice', 'quantity': '500 g'})
    row.update(changes)
    return row


def payload(*rows):
    return json.dumps({'items': list(rows), 'total': len(rows)}).encode()


class OpenPricesClientTests(unittest.TestCase):
    def parse(self, *rows):
        return parse_prices(payload(*rows), today=date(2026, 11, 27))

    def test_exact_price_and_source_identity(self):
        rows, excluded = self.parse(observation(price=0.29))
        self.assertEqual((rows[0].cents, excluded), (29, 0))
        self.assertEqual(rows[0].reference, 'https://prices.openfoodfacts.org/api/v1/prices/123')
        self.assertEqual(rows[0].fingerprint, self.parse(observation(price=0.29))[0][0].fingerprint)

    def test_rejects_unsupported_price_location_and_identity_fields(self):
        changes = ({'currency': 'EUR'}, {'location_id': 1}, {'location_id': True},
                   {'location': {'osm_id': 1, 'osm_type': 'WAY'}}, {'price_is_discounted': True},
                   {'price_is_discounted': None}, {'duplicate_of': 4}, {'price_per': 'KILOGRAM'},
                   {'type': 'CATEGORY'}, {'product_code': None}, {'proof_id': None},
                   {'price': '4.25'}, {'price': True}, {'price': -1}, {'price': 0.001},
                   {'date': '2027-01-01'}, {'date': 'invalid'}, {'id': True},
                   {'price': 1000001}, {'product_code': 'not-barcode'})
        for change in changes:
            with self.subTest(change=change):
                self.assertEqual(self.parse(observation(**change)), ((), 1))

    def test_missing_package_never_becomes_inferred_measurement(self):
        rows, _ = self.parse(observation(product={'product_name': 'Unknown package'}))
        self.assertIn('Not supplied', rows[0].package_label)

    def test_malformed_envelope_oversized_and_too_many_rows(self):
        for body in (b'invalid', b'{}', b'[]', b'{"items":{}}', b'x' * (MAX_BYTES + 1),
                     payload(*(observation(id=i+1) for i in range(21)))):
            with self.assertRaises(OpenPricesError):
                parse_prices(body, today=date(2026, 11, 27))

    def test_duplicate_and_bad_rows_excluded_without_losing_good_row(self):
        rows, excluded = self.parse(observation(), observation(), None, observation(id=124))
        self.assertEqual(([r.identity for r in rows], excluded), ([123, 124], 2))

    def test_cache_reuses_then_expires_and_failure_cannot_authorize_save(self):
        now = [0]
        fetch = MagicMock(return_value=payload(observation()))
        client = OpenPricesClient(fetch=fetch, monotonic=lambda: now[0])
        self.assertIsNone(client.cached())
        client.refresh(today=date(2026, 11, 27))
        client.refresh(today=date(2026, 11, 27))
        self.assertEqual(fetch.call_count, 1)
        now[0] = 901
        self.assertIsNone(client.cached())
        fetch.side_effect = OpenPricesError('offline')
        with self.assertRaises(OpenPricesError):
            client.refresh(today=date(2026, 11, 27))
        self.assertIsNone(client.cached())

    def test_transport_limits_timeout_and_no_redirects(self):
        headers = Message(); headers['Content-Type'] = 'application/json'
        response = MagicMock(); response.headers = headers
        response.read.return_value = payload(observation())
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value = response
        with patch('open_prices.build_opener', return_value=opener):
            fetch_public_prices()
        self.assertEqual(opener.open.call_args.kwargs['timeout'], 10)
        self.assertIn('location_id=3984', opener.open.call_args.args[0].full_url)
        # Inspect the actual HTTPS handler passed to the mocked opener.
        with patch('open_prices.build_opener', return_value=opener) as factory:
            fetch_public_prices()
        tls = factory.call_args.args[1]._context
        self.assertTrue(tls.check_hostname)
        self.assertEqual(tls.verify_mode, ssl.CERT_REQUIRED)
        response.read.assert_called_with(MAX_BYTES + 1)
        with self.assertRaises(OpenPricesError):
            NoRedirect().redirect_request(None, None, 302, None, None, 'http://other.example')
        with patch('open_prices.build_opener', side_effect=URLError('offline')):
            with self.assertRaises(OpenPricesError):
                fetch_public_prices()

    def test_transport_rejects_oversized_or_non_json_response(self):
        response = MagicMock(); response.headers = Message()
        response.headers['Content-Type'] = 'application/json'
        response.read.return_value = b'x' * (MAX_BYTES + 1)
        opener = MagicMock(); opener.open.return_value.__enter__.return_value = response
        with patch('open_prices.build_opener', return_value=opener):
            with self.assertRaises(OpenPricesError):
                fetch_public_prices()
            response.headers.replace_header('Content-Type', 'text/html')
            with self.assertRaises(OpenPricesError):
                fetch_public_prices()


class OpenPricesUITests(unittest.TestCase):
    setUp_base = catalog_ui.CatalogShoppingUITests.setUp
    request = catalog_ui.CatalogShoppingUITests.request
    token = catalog_ui.CatalogShoppingUITests.token
    recipe_form = catalog_ui.CatalogShoppingUITests.recipe_form
    create_recipe = catalog_ui.CatalogShoppingUITests.create_recipe
    map_inventory = catalog_ui.CatalogShoppingUITests.map_inventory

    def setUp(self):
        self.setUp_base()
        self.client = self.web['app'].state.open_prices_client
        self.fetch = MagicMock(return_value=payload(observation()))
        self.client.fetch = self.fetch

    def token_for(self, name):
        status, _, body = self.request('GET', '/open-prices')
        self.assertEqual(status, 200, body)
        # Multiple independent forms have distinct action-specific tokens.
        import re
        return re.search(r'name="action" value="' + name + r'"[^>]*><input type="hidden" name="form_token" value="([^"]+)"', body).group(1)

    def setup_store(self):
        self.assertEqual(self.request('POST', '/open-prices', form={
            'action': 'setup', 'form_token': self.token_for('setup')})[0], 200)
        self.op_product = ProductPackage('op-rice', STORE.id, 'Reviewed synthetic rice', self.product.contents,
                                        'Synthetic reviewed exact contents', 'Synthetic label', catalog_ui.AS_OF)
        self.catalog.create_product(self.op_product)

    def refresh(self):
        return self.request('POST', '/open-prices', form={'action': 'refresh', 'form_token': self.token_for('refresh')})

    def review(self, product_id='op-rice'):
        status, _, body = self.request('GET', '/open-prices')
        form = FormInputs(body).values
        return self.request('POST', '/open-prices', form={
            'action': 'review', 'form_token': form['form_token'], 'observation_id': '123', 'product_id': product_id})

    def save_form(self):
        status, _, body = self.review()
        self.assertEqual(status, 200, body)
        # The confirmation form appears before per-row match forms.
        import re
        html = re.search(r'<form method="post" class="fields">(.*?)</form>', body, re.S).group(1)
        return FormInputs(html).values | {'confirmed': 'yes'}

    def test_get_and_refresh_do_not_write_and_only_explicit_refresh_fetches(self):
        before = self.path.read_bytes()
        self.assertEqual(self.request('GET', '/open-prices')[0], 200)
        self.fetch.assert_not_called()
        status, _, body = self.refresh()
        self.assertEqual(status, 200, body)
        self.assertIn('Synthetic rice', body)
        self.assertIn('Mountain View', body)
        self.assertIn('not West Lafayette', body)
        self.refresh()
        self.assertEqual(self.fetch.call_count, 1)
        self.assertEqual(self.path.read_bytes(), before)

    def test_explicit_setup_review_save_and_replay(self):
        self.setup_store(); self.refresh()
        before = self.path.read_bytes()
        form = self.save_form()
        self.assertEqual(self.path.read_bytes(), before)
        status, _, body = self.request('POST', '/open-prices', form=form)
        self.assertEqual(status, 303, body)
        history = self.catalog.price_history('op-rice', store_id=STORE.id)
        self.assertEqual(len(history), 1)
        record = history[0].observation
        self.assertEqual((record.price.amount_cents, record.status), (425, 'estimated'))
        self.assertEqual(record.observed_at.isoformat(), '2026-11-14T00:00:00+00:00')
        self.assertIn('ODbL', record.source)
        before = self.path.read_bytes()
        self.assertEqual(self.request('POST', '/open-prices', form=form)[0], 400)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.fetch.call_count, 1)

    def test_wrong_store_product_tampering_missing_confirmation_and_expired_cache(self):
        self.setup_store(); self.refresh()
        self.assertEqual(self.review('rice-500')[0], 400)
        form = self.save_form()
        before = self.path.read_bytes()
        for changes in ({'confirmed': ''}, {'form_token': 'corrupt'},
                        {'product_id': 'rice-500'}, {'observation_id': '999'}):
            self.assertEqual(self.request('POST', '/open-prices', form=form | changes)[0], 400)
        self.client._expires = 0
        self.assertEqual(self.request('POST', '/open-prices', form=form)[0], 400)
        self.assertEqual(self.path.read_bytes(), before)

    def test_provider_failure_empty_and_escaped_results(self):
        self.fetch.side_effect = OpenPricesError('offline')
        self.assertEqual(self.refresh()[0], 502)
        self.fetch.side_effect = None
        self.fetch.return_value = payload()
        status, _, body = self.refresh()
        self.assertEqual(status, 200, body)
        self.assertIn('No eligible observations', body)
        self.client._expires = 0
        self.fetch.return_value = payload(observation(product={'product_name': '<script>bad</script>'}))
        body = self.refresh()[2]
        self.assertIn('&lt;script&gt;bad&lt;/script&gt;', body)
        self.assertNotIn('<script>bad</script>', body)

    def test_changed_source_or_package_cannot_reuse_confirmation(self):
        self.setup_store(); self.refresh()
        form = self.save_form()
        other = ProductPackage('op-other', STORE.id, 'Different package', self.product.contents,
                               'Reviewed separately', 'Synthetic label', catalog_ui.AS_OF)
        self.catalog.create_product(other)
        before = self.path.read_bytes()
        self.assertEqual(self.request('POST', '/open-prices', form=form | {'product_id': other.id})[0], 400)
        self.client._expires = 0
        self.fetch.return_value = payload(observation(price=9.99))
        self.refresh()
        self.assertEqual(self.request('POST', '/open-prices', form=form)[0], 400)
        self.assertEqual(self.path.read_bytes(), before)

    def test_existing_fixed_store_conflict_is_readonly(self):
        self.catalog.create_store(Store(STORE.id, 'Different store', 'Different address'))
        before = self.path.read_bytes()
        self.assertEqual(self.request('GET', '/open-prices')[0], 409)
        self.assertEqual(self.path.read_bytes(), before)

    def test_imported_price_feeds_estimates_without_relaxing_freshness(self):
        self.setup_store(); self.refresh()
        self.assertEqual(self.request('POST', '/open-prices', form=self.save_form())[0], 303)
        self.map_inventory(100, complete=True)
        query = {'recipe_id': self.recipe_id, f'servings_{self.recipe_id}': '2',
                 'store_id': STORE.id, f'product_{self.ingredient.id}': 'op-rice', 'max_age_days': '7'}
        before = self.path.read_bytes()
        status, _, body = self.request('GET', '/shopping', query=query)
        self.assertEqual(status, 200, body)
        self.assertIn('Stale', body)
        status, _, body = self.request('GET', '/shopping', query=query | {'max_age_days': '30'})
        self.assertEqual(status, 200, body)
        self.assertIn('$4.25', body)
        self.assertIn('1 package(s)', body)
        self.assertEqual(self.path.read_bytes(), before)


class OpenPricesLegacyTests(unittest.TestCase):
    setUp = regression.PantryRegressionTests.setUp
    request = regression.PantryRegressionTests.request

    def test_unconfigured_pages_never_fetch_or_migrate(self):
        before = self.path.read_bytes()
        with patch('open_prices.build_opener', side_effect=AssertionError('No network')):
            self.assertEqual(self.request('GET', '/open-prices')[0], 503)
            self.assertEqual(self.request('POST', '/open-prices')[0], 503)
        self.assertEqual(self.path.read_bytes(), before)
