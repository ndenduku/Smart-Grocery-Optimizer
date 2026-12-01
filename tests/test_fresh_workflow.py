"""Fresh unseeded setup through real forms, without a server or personal data."""
import os
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
from types import ModuleType
import unittest
from unittest.mock import patch

from ingredients import IngredientRepository
import migrations
from recipe_repository import RecipeRepository
from test_ingredient_ui import FormInputs
import test_recipe_ui as recipes
import test_regression as regression


class FreshWorkflowTests(unittest.TestCase):
    request = regression.PantryRegressionTests.request
    token = recipes.RecipeUITests.token
    recipe_form = recipes.RecipeUITests.recipe_form
    create_recipe = recipes.RecipeUITests.create_recipe

    def setUp(self):
        # Explicit setup is confined to this new temporary file; no seed SQL runs.
        temporary = TemporaryDirectory(prefix='.fresh-flow-', dir=regression.PROJECT_DIR)
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / 'fresh.db'
        migrations.initialize_database(self.path)
        with patch.dict(os.environ, {'SMART_GROCERY_DATABASE_PATH': str(self.path)}):
            namespace = runpy.run_path(str(regression.PROJECT_DIR / 'database.py'))
        self.db = ModuleType('database')
        self.db.__dict__.update(namespace)
        # Owner registration is explicit local setup, not an account signup form.
        RecipeRepository(self.db.connection).register_owner('alice', 'Fresh fixture owner')
        with patch.dict(os.environ, {'SMART_GROCERY_OWNER_ID': 'alice'}), patch.dict(sys.modules, {'database': self.db}):
            self.web = runpy.run_path(str(regression.PROJECT_DIR / 'main.py'))

    def test_empty_setup_to_shared_stock_checklist_and_recalculation(self):
        with patch.dict('sys.modules', {'ortools': None}), patch(
                'subprocess.Popen', side_effect=AssertionError('No background work permitted')):
            self.assertEqual(self.db.get_categories(), [])
            self.assertEqual(self.db.list_items(), [])
            self.assertEqual(self.request('POST', '/categories', form={
                'form_token': self.token('/categories'), 'name': 'Fixture grains'})[0], 303)
            category = self.db.get_categories()[0]['id']
            self.assertEqual(self.request('POST', '/pantry', form={
                'name': 'Fixture rice bag', 'category_id': category, 'quantity': '1',
                'unit': 'bag', 'unit_price': '0'})[0], 303)
            item = self.db.list_items()[0]['id']
            self.assertEqual(self.request('POST', '/ingredients', form={
                'name': 'Rice', 'preparation_state': 'dry', 'category_id': category})[0], 303)
            self.ingredient = IngredientRepository(self.db.connection).list_ingredients()[0]
            review_path = f'/ingredients/pantry/{item}/review'
            review = FormInputs(self.request('GET', review_path)[2]).values['review_token']
            self.assertEqual(self.request('POST', review_path, form={
                'review_token': review, 'ingredient_id': self.ingredient.id, 'amount': '100',
                'unit': 'g', 'review_note': 'Synthetic measured contents', 'confirmed': 'yes'})[0], 303)
            recipe_id = self.create_recipe()  # 300g recipe yielding two servings.
            fields = [('form_token', self.token('/meal-plans/new')), ('name', 'Fresh week'),
                      ('week_start', '2026-11-23')]
            for day in ('0', '1'):
                fields += [('day', day), ('slot', 'dinner'), ('recipe_id', recipe_id), ('servings', '1')]
            status, headers, body = self.request('POST', '/meal-plans', form=fields)
            self.assertEqual(status, 303, body)
            detail = headers[b'location'].decode()
            checklist = detail + '/grocery-list'
            before = self.path.read_bytes()
            status, _, body = self.request('GET', checklist)
            self.assertEqual(status, 200, body)
            self.assertIn('200 g', body)
            self.assertEqual(body.count('type="checkbox"'), 1)
            self.assertNotIn('Draft grocery checklist', body)
            self.assertEqual(self.path.read_bytes(), before)

            # A stock edit clears its review rather than treating the new amount as known.
            self.assertEqual(self.request('POST', f'/pantry/{item}/edit', form={
                'name': 'Fixture rice bag', 'category_id': category, 'quantity': '2',
                'unit': 'bag', 'unit_price': '0'})[0], 303)
            body = self.request('GET', checklist)[2]
            self.assertIn('Draft grocery checklist', body)
            review = FormInputs(self.request('GET', review_path)[2]).values['review_token']
            self.assertEqual(self.request('POST', review_path, form={
                'review_token': review, 'ingredient_id': self.ingredient.id, 'amount': '300',
                'unit': 'g', 'review_note': 'Synthetic remeasured contents', 'confirmed': 'yes'})[0], 303)
            body = self.request('GET', checklist)[2]
            self.assertIn('Nothing to add', body)
            self.assertNotIn('type="checkbox"', body)
