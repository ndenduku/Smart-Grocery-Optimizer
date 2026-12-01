"""Empty configured workflows remain actionable without auto-seeding or inference."""
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
import os
import unittest
from unittest.mock import patch

from catalog_repository import CatalogRepository
from ingredients import IngredientRepository
import migrations
from products import Store
from quantities import Quantity
from recipe_repository import RecipeRepository
from recipes import Recipe, RecipeIngredient, RecipeProvenance
from test_ingredient_ui import FormInputs
import test_regression as regression


NOW = datetime(2026, 11, 26, 23, 59, tzinfo=timezone.utc)


class Buttons(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.buttons = {}
        self.current = None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag == 'button':
            self.current = ['', 'disabled' in dict(attrs)]

    def handle_data(self, data):
        if self.current is not None:
            self.current[0] += data

    def handle_endtag(self, tag):
        if tag == 'button' and self.current is not None:
            self.buttons[self.current[0].strip()] = self.current[1]
            self.current = None


class EmptyWorkflowTests(unittest.TestCase):
    request = regression.PantryRegressionTests.request

    def setUp(self):
        with patch.dict(os.environ, {'SMART_GROCERY_OWNER_ID': 'alice'}):
            regression.PantryRegressionTests.setUp(self)
        migrations.apply_migrations(self.path)
        self.recipes = RecipeRepository(self.db.connection)
        self.recipes.register_owner('alice', 'Empty workflow owner')
        self.recipes.register_owner('bob', 'Other fixture owner')
        for item in self.db.list_items():
            self.db.delete_item(item['id'])
        self.web['app'].state.clock = lambda: NOW + timedelta(seconds=1)

    def recipe(self, *, owner='alice', name='Visible fixture meal'):
        self.ingredient = IngredientRepository(self.db.connection).create_ingredient('Fixture rice', 'dry', 1)
        recipe = Recipe('empty-fixture-meal', name, owner, 1,
            (RecipeIngredient(Quantity.from_amount(self.ingredient.id, 100, 'g')),),
            ('Synthetic fixture instruction',), RecipeProvenance('custom', 'Fixture author'))
        self.recipes.create(recipe, acting_owner_id=owner)
        return recipe

    def store(self):
        store = Store('empty-fixture-store', 'Fixture market', 'Synthetic location')
        CatalogRepository(self.db.connection, clock=lambda: NOW).create_store(store)
        return store

    def test_empty_pages_offer_actions_without_writes_solver_or_processes(self):
        before = self.path.read_bytes()
        with patch.dict('sys.modules', {'ortools': None}), patch('subprocess.Popen', side_effect=AssertionError('No workers')):
            for path, expected in (('/pantry', 'Add your first pantry item'),
                                   ('/recipes', 'create your first recipe'),
                                   ('/meal-plans', 'create a weekly plan manually'),
                                   ('/catalog', 'Register your first store below')):
                with self.subTest(path=path):
                    status, _, body = self.request('GET', path)
                    self.assertEqual(status, 200, body)
                    self.assertIn(expected, body)
            for path in ('/pantry/new', '/ingredients', '/recipes/new', '/meal-plans/new', '/planner', '/guide'):
                self.assertEqual(self.request('GET', path)[0], 200)
        self.assertEqual(self.path.read_bytes(), before)

    def test_missing_categories_explain_setup_and_invalid_post_does_not_seed(self):
        with self.db.connection() as conn:
            conn.execute('DELETE FROM categories')
        before = self.path.read_bytes()
        status, _, body = self.request('GET', '/pantry/new')
        self.assertEqual(status, 200)
        self.assertTrue(Buttons(body).buttons['Save item'])
        self.assertIn('href="/guide#categories"', body)
        status, _, _ = self.request('POST', '/pantry', form={'name': 'Fixture', 'category_id': '',
            'quantity': '1', 'unit': 'g', 'unit_price': '0'})
        self.assertEqual(status, 400)
        self.assertEqual(self.db.get_categories(), [])
        self.assertEqual(self.path.read_bytes(), before)

    def test_missing_ingredients_or_recipes_disable_futile_form_submits(self):
        body = self.request('GET', '/recipes/new')[2]
        self.assertTrue(Buttons(body).buttons['Save recipe'])
        self.assertIn('/ingredients#create-ingredient', body)
        self.assertTrue(Buttons(self.request('GET', '/meal-plans/new')[2]).buttons['Save weekly plan'])
        # Adding the actual prerequisite enables both; stock is not required.
        self.recipe()
        self.assertFalse(Buttons(self.request('GET', '/recipes/new')[2]).buttons['Save recipe'])
        self.assertFalse(Buttons(self.request('GET', '/meal-plans/new')[2]).buttons['Save weekly plan'])

    def test_planner_no_store_links_to_registration_and_manual_alternative(self):
        before = self.path.read_bytes()
        status, _, body = self.request('GET', '/planner')
        self.assertEqual(status, 200)
        self.assertTrue(Buttons(body).buttons['Load store packages and planner form'])
        self.assertIn('href="/catalog#register-store"', body)
        self.assertIn('href="/meal-plans/new"', body)
        self.assertEqual(self.path.read_bytes(), before)

    def test_store_without_recipes_disables_preview_without_showing_private_recipe(self):
        self.recipe(owner='bob', name='Private other-owner recipe title')
        store = self.store()
        before = self.path.read_bytes()
        status, _, body = self.request('GET', '/planner', query={'store_id': store.id})
        self.assertEqual(status, 200)
        self.assertTrue(Buttons(body).buttons['Preview proposal'])
        self.assertIn('No visible recipes', body)
        self.assertNotIn('Private other-owner recipe title', body)
        body = self.request('GET', '/recipes')[2]
        self.assertIn('No recipes yet for this profile', body)
        self.assertNotIn('Private other-owner recipe title', body)
        self.assertEqual(self.path.read_bytes(), before)

    def test_no_packages_keeps_pantry_covered_proposal_available(self):
        recipe = self.recipe()
        store = self.store()
        self.db.save_item('Fixture holding', 1, 200, 'g', 0)
        identity = self.db.list_items()[0]['id']
        repository = IngredientRepository(self.db.connection)
        repository.save_mapping(repository.pantry_snapshot(identity), Quantity.from_amount(self.ingredient.id, 200, 'g'),
                                'Synthetic complete holding.')
        status, _, body = self.request('GET', '/planner', query={'store_id': store.id})
        self.assertEqual(status, 200)
        self.assertFalse(Buttons(body).buttons['Preview proposal'])
        self.assertIn(f'href="/catalog/stores/{store.id}"', body)
        fields = FormInputs(body).values
        fields.update(week_start='2026-11-23', budget='0', max_age_days='7', allow_estimated='no',
            repeat_cap='', target_set_id='', profile_id='', confirmed='yes', position='0:dinner',
            servings_0_dinner='1', candidates_0_dinner=recipe.id, lock_0_dinner='')
        before = self.path.read_bytes()
        status, _, result = self.request('POST', '/planner/preview', form=fields)
        self.assertEqual(status, 200, result)
        self.assertIn('Meal proposal — Feasible', result)
        self.assertIn('$0.00', result)
        self.assertEqual(self.path.read_bytes(), before)

    def test_populated_pages_do_not_display_empty_record_prompts(self):
        self.recipe()
        self.store()
        self.assertNotIn('No recipes yet for this profile', self.request('GET', '/recipes')[2])
        self.assertNotIn('No stores recorded yet', self.request('GET', '/catalog')[2])
        self.assertIn('id="create-ingredient"', self.request('GET', '/ingredients')[2])
        self.assertIn('id="categories"', self.request('GET', '/guide')[2])


class EmptyStateLegacyTests(unittest.TestCase):
    setUp = regression.PantryRegressionTests.setUp
    request = regression.PantryRegressionTests.request

    def test_setup_required_is_not_replaced_with_configured_empty_state(self):
        before = self.path.read_bytes()
        for path in ('/recipes', '/meal-plans', '/catalog', '/planner'):
            self.assertEqual(self.request('GET', path)[0], 503)
        body = self.request('GET', '/pantry/new')[2]
        self.assertFalse(Buttons(body).buttons['Save item'])
        self.assertEqual(self.path.read_bytes(), before)
