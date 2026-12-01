"""One-store selection and non-synthetic starter creation on disposable data."""
from uuid import uuid4
import unittest
from unittest.mock import patch

from open_prices import STORE
from products import Store
from starter_data import ROOT, create_starter, connection_factory
from catalog_repository import CatalogRepository
from recipe_repository import RecipeRepository
from groceries import RequestedRecipe, GroceryPreviewService
import test_catalog_shopping_ui as catalog_ui
import test_regression as regression


class StoreSelectionTests(unittest.TestCase):
    setUp = catalog_ui.CatalogShoppingUITests.setUp
    request = catalog_ui.CatalogShoppingUITests.request
    token = catalog_ui.CatalogShoppingUITests.token
    recipe_form = catalog_ui.CatalogShoppingUITests.recipe_form
    create_recipe = catalog_ui.CatalogShoppingUITests.create_recipe

    def choose(self, **changes):
        return self.request('POST', '/stores', form={
            'form_token': self.token('/stores'), 'store_id': STORE.id} | changes)

    def cookie_request(self, method, path, cookie, **kwargs):
        app = self.web['app']
        async def with_cookie(scope, receive, send):
            scope = dict(scope, headers=list(scope['headers']) + [(b'cookie', cookie.encode())])
            await app(scope, receive, send)
        with patch.dict(self.web, {'app': with_cookie}):
            return self.request(method, path, **kwargs)

    def selected_cookie(self):
        status, headers, body = self.choose()
        self.assertEqual(status, 303, body)
        return headers[b'set-cookie'].decode().split(';')[0]

    def test_page_offers_only_supported_store_and_get_is_readonly(self):
        before = self.path.read_bytes()
        status, _, body = self.request('GET', '/stores')
        self.assertEqual(status, 200, body)
        self.assertEqual(body.count('type="radio"'), 1)
        self.assertIn('600 Showers Drive', body)
        self.assertNotIn('Fixture store', body)
        self.assertEqual(self.path.read_bytes(), before)

    def test_selection_remembers_browser_preference_and_registers_fixed_store(self):
        cookie = self.selected_cookie()
        self.assertEqual(self.catalog.get_store(STORE.id), STORE)
        before = self.path.read_bytes()
        body = self.cookie_request('GET', '/recipes', cookie)[2]
        self.assertIn('Change store', body)
        self.assertIn('Walmart — Mountain View, California', body)
        self.assertEqual(self.path.read_bytes(), before)

    def test_selection_defaults_planner_and_shopping_without_packages_or_prices(self):
        cookie = self.selected_cookie()
        status, _, body = self.cookie_request('GET', '/planner', cookie)
        self.assertEqual(status, 200, body)
        self.assertIn('Requested slots and allowed recipes', body)
        status, _, body = self.cookie_request('GET', '/shopping', cookie, query={
            'recipe_id': self.recipe_id, f'servings_{self.recipe_id}': '2'})
        self.assertEqual(status, 200, body)
        self.assertIn(STORE.location, body)
        self.assertIn('Unavailable', body)
        # An explicit existing manual catalog selection remains respected.
        body = self.cookie_request('GET', '/shopping', cookie, query={
            'recipe_id': self.recipe_id, f'servings_{self.recipe_id}': '2', 'store_id': self.store.id})[2]
        self.assertIn('Fixture branch', body)

    def test_invalid_tokens_unsupported_ids_and_conflicts_do_not_change_data(self):
        before = self.path.read_bytes()
        self.assertEqual(self.choose(store_id='demo-market')[0], 400)
        self.assertEqual(self.choose(form_token='corrupt')[0], 400)
        self.assertEqual(self.path.read_bytes(), before)
        self.catalog.create_store(Store(STORE.id, 'Wrong branch', 'Wrong address'))
        before = self.path.read_bytes()
        self.assertEqual(self.choose()[0], 400)
        self.assertEqual(self.path.read_bytes(), before)

    def test_tampered_cookie_cannot_select_arbitrary_store(self):
        body = self.cookie_request('GET', '/recipes', 'sgo_shopping_store=store-a')[2]
        self.assertIn('Choose your shopping store', body)


class StoreSelectionLegacyTests(unittest.TestCase):
    setUp = regression.PantryRegressionTests.setUp
    request = regression.PantryRegressionTests.request

    def test_missing_setup_never_initializes_database(self):
        before = self.path.read_bytes()
        self.assertEqual(self.request('GET', '/stores')[0], 503)
        self.assertEqual(self.request('POST', '/stores')[0], 503)
        self.assertEqual(self.path.read_bytes(), before)


class StarterDataTests(unittest.TestCase):
    def setUp(self):
        self.path = ROOT / ('.starter-test-' + uuid4().hex + '.db')
        self.addCleanup(lambda: self.path.unlink(missing_ok=True))

    def test_new_database_has_real_recipes_only_one_store_and_no_fake_values(self):
        with patch('urllib.request.OpenerDirector.open', side_effect=AssertionError('No network')):
            create_starter(self.path)
        connection = connection_factory(self.path)
        stored = RecipeRepository(connection).list_visible(acting_owner_id='local')
        self.assertEqual(len(stored), 5)
        self.assertTrue(all('DEMO' not in r.recipe.name and r.recipe.provenance.source_type == 'imported' for r in stored))
        self.assertEqual(CatalogRepository(connection).list_stores(), (STORE,))
        with connection() as conn:
            for table in ('pantry_items', 'products', 'price_observations', 'nutrition_observations', 'meal_plans'):
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0], 0, table)
            self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(), [])
        for recipe in stored:
            self.assertNotIn('reviewed by the local user', recipe.recipe.provenance.usage_note)

    def test_no_overwrite_and_failed_build_never_publishes(self):
        create_starter(self.path)
        before = self.path.read_bytes()
        with self.assertRaises(FileExistsError):
            create_starter(self.path)
        self.assertEqual(self.path.read_bytes(), before)
        other = ROOT / ('.starter-fail-' + uuid4().hex + '.db')
        self.addCleanup(lambda: other.unlink(missing_ok=True))
        with patch('starter_data.populate_starter', side_effect=ValueError('fixture failure')):
            with self.assertRaises(ValueError):
                create_starter(other)
        self.assertFalse(other.exists())

    def test_forbidden_targets_and_symlinks_are_preserved(self):
        for name in ('pantry.db', 'browser-demo.db', '/tmp/not-the-workspace.db'):
            with self.assertRaises(ValueError):
                create_starter(name)
        self.path.symlink_to(ROOT / 'missing-target.db')
        with self.assertRaises(FileExistsError):
            create_starter(self.path)
        self.assertTrue(self.path.is_symlink())

    def test_all_five_generate_known_grocery_requirements_without_dimension_conflicts(self):
        create_starter(self.path)
        connection = connection_factory(self.path)
        recipes = RecipeRepository(connection).list_visible(acting_owner_id='local')
        service = GroceryPreviewService(connection)
        snapshot = service.preview(acting_owner_id='local', requests=[
            RequestedRecipe(r.recipe.id, r.recipe.base_servings) for r in recipes])
        self.assertTrue(snapshot.preview.complete)
        self.assertTrue(all(line.missing is not None for line in snapshot.preview.lines))
        self.assertTrue(all(not line.conflicting_dimensions for line in snapshot.preview.lines))
