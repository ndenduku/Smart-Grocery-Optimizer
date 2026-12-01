"""Usable saved-plan grocery lists and greedy-to-shopping flow on disposable data."""
from dataclasses import replace
from datetime import date
import re
import unittest
from unittest.mock import patch

from ingredients import IngredientRepository
from meal_plan_repository import MealPlanRepository
from meal_plans import MealPlan, MealPlanEntry
from quantities import Quantity
import test_planner_service_ui as ui
import test_recipe_ui as recipe_ui
import test_ingredient_ui as ingredient_ui
import test_regression as regression


class GroceryChecklistTests(unittest.TestCase):
    setUp = ui.PlannerServiceUITests.setUp
    request = ui.PlannerServiceUITests.request
    token = ui.PlannerServiceUITests.token
    recipe_form = ui.PlannerServiceUITests.recipe_form
    create_recipe = ui.PlannerServiceUITests.create_recipe
    fields = ui.PlannerServiceUITests.fields
    form = ui.PlannerServiceUITests.form
    reload_actor = recipe_ui.RecipeUITests.reload_actor

    def plan(self, *, servings=1, name='Checklist fixture week'):
        plan = MealPlan('checklist-week', 'alice', name, date(2026, 11, 23), (
            MealPlanEntry(0, 'dinner', self.recipe_id, servings, 1),
            MealPlanEntry(1, 'lunch', self.recipe_id, servings, 1)))
        return MealPlanRepository(self.db.connection).create(plan, acting_owner_id='alice')

    def checklist(self):
        return self.request('GET', '/meal-plans/checklist-week/grocery-list')

    def test_positive_shortfall_is_combined_once_and_get_is_readonly(self):
        self.plan()
        before = self.path.read_bytes()
        status, _, body = self.checklist()
        self.assertEqual(status, 200, body)
        self.assertIn('200 g', body)  # Two 150g meals minus one shared 100g holding.
        self.assertEqual(body.count('type="checkbox"'), 1)
        self.assertNotIn('Draft grocery checklist', body)
        self.assertIn('Print checklist', body)
        self.assertEqual(self.path.read_bytes(), before)

    def test_stock_covered_plan_has_no_purchase_checkboxes(self):
        self.plan()
        repository = IngredientRepository(self.db.connection)
        repository.save_mapping(repository.pantry_snapshot(1), Quantity.from_amount(self.ingredient.id, 500, 'g'),
                                'Reviewed larger fixture holding')
        status, _, body = self.checklist()
        self.assertEqual(status, 200)
        self.assertIn('Nothing to add', body)
        self.assertNotIn('type="checkbox"', body)

    def test_fractional_servings_keep_exact_shortfall(self):
        self.plan(servings='1.5')
        self.assertIn('350 g', self.checklist()[2])

    def test_unmapped_pantry_marks_list_draft_with_review_link(self):
        self.plan()
        self.db.save_item('Unknown fixture bag', self.db.get_categories()[0]['id'], 1, 'bag', 100)
        status, _, body = self.checklist()
        self.assertEqual(status, 200)
        self.assertIn('Draft grocery checklist', body)
        self.assertIn('Unknown fixture bag', body)
        self.assertIn('Review contents', body)
        self.assertIn('200 g', body)

    def test_dimension_conflict_never_becomes_a_confirmed_shortfall(self):
        self.plan()
        repository = IngredientRepository(self.db.connection)
        repository.save_mapping(repository.pantry_snapshot(1), Quantity.from_amount(self.ingredient.id, 100, 'ml'),
                                'Explicit incompatible fixture measurement')
        status, _, body = self.checklist()
        self.assertEqual(status, 200)
        self.assertIn('Draft grocery checklist', body)
        self.assertIn('Shortfall is unknown', body)
        self.assertNotIn('type="checkbox"', body)
        self.assertNotIn('Nothing to add', body)

    def test_recipe_changes_block_list_and_hide_print_action(self):
        self.plan()
        stored = self.repository.get(self.recipe_id, acting_owner_id='alice')
        self.repository.update(replace(stored.recipe, name='Changed recipe'), acting_owner_id='alice', expected_revision=stored.revision)
        before = self.path.read_bytes()
        status, _, body = self.checklist()
        self.assertEqual(status, 409)
        self.assertIn('Edit and review', body)
        self.assertNotIn('Print checklist', body)
        self.assertEqual(self.path.read_bytes(), before)

    def test_owner_scope_and_missing_plan_return_404(self):
        self.plan(name='Private checklist title')
        self.assertEqual(self.request('GET', '/meal-plans/missing/grocery-list')[0], 404)
        self.reload_actor('bob')
        status, _, body = self.checklist()
        self.assertEqual(status, 404)
        self.assertNotIn('Private checklist title', body)

    def test_names_are_escaped_and_servings_edits_recalculate(self):
        stored = self.plan(name='<script>fixture</script>')
        self.assertIn('&lt;script&gt;fixture&lt;/script&gt;', self.checklist()[2])
        changed = replace(stored.plan, entries=tuple(replace(entry, servings=2) for entry in stored.plan.entries))
        MealPlanRepository(self.db.connection).update(changed, acting_owner_id='alice', expected_revision=stored.revision)
        self.assertIn('500 g', self.checklist()[2])

    def test_greedy_preview_confirm_save_checklist_and_package_estimate(self):
        # Exercise actual HTTP links/forms while prohibiting any solver/process use.
        with patch.dict('sys.modules', {'ortools': None}), patch('subprocess.Popen', side_effect=AssertionError('Core workflow must not launch solvers')):
            fields = list(self.form().items()) + [('position', '1:lunch'), ('servings_1_lunch', '1'),
                ('candidates_1_lunch', self.recipe_id), ('lock_1_lunch', '')]
            status, _, body = self.request('POST', '/planner/preview', form=fields)
            self.assertEqual(status, 200, body)
            path = re.search(r'href="(/planner/proposals/[0-9a-f]+/save)"', body).group(1)
            status, _, body = self.request('GET', path)
            self.assertEqual(status, 200, body)
            confirmation = ingredient_ui.FormInputs(body).values | {'name': 'Core flow week', 'confirmed': 'yes'}
            status, headers, body = self.request('POST', path, form=confirmation)
            self.assertEqual(status, 303, body)
            detail = headers[b'location'].decode()
            status, _, body = self.request('GET', detail)
            self.assertEqual(status, 200)
            self.assertIn(detail + '/grocery-list', body)
            before = self.path.read_bytes()
            status, _, body = self.request('GET', detail + '/grocery-list')
            self.assertEqual(status, 200, body)
            self.assertIn('200 g', body)
            status, _, body = self.request('GET', '/shopping', query={'plan_id': detail.rsplit('/', 1)[1],
                'store_id': self.store.id, 'max_age_days': '7', 'product_' + self.ingredient.id: self.product.id})
            self.assertEqual(status, 200, body)
            self.assertIn('1 package(s)', body)
            self.assertIn('$3.99', body)
            self.assertEqual(self.path.read_bytes(), before)


class ChecklistLegacyTests(unittest.TestCase):
    setUp = regression.PantryRegressionTests.setUp
    request = regression.PantryRegressionTests.request

    def test_old_schema_returns_setup_without_migration(self):
        before = self.path.read_bytes()
        self.assertEqual(self.request('GET', '/meal-plans/missing/grocery-list')[0], 503)
        self.assertEqual(self.path.read_bytes(), before)
