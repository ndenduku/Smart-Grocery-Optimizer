"""Budget-first HTTP flows exercise real planning on disposable SQLite fixtures."""
import unittest
import re
from dataclasses import replace
from unittest.mock import patch

import test_planner_service_ui as planner_ui
import test_ingredient_ui as ingredient_ui
import test_regression as regression


class BudgetBuilderTests(unittest.TestCase):
    # Reuse fixture construction, not the advanced planner's test methods.
    setUp = planner_ui.PlannerServiceUITests.setUp
    request = planner_ui.PlannerServiceUITests.request
    token = planner_ui.PlannerServiceUITests.token
    recipe_form = planner_ui.PlannerServiceUITests.recipe_form
    create_recipe = planner_ui.PlannerServiceUITests.create_recipe

    def fields(self, **changes):
        status, _, body = self.request('GET', '/budget-builder', query={'store_id': self.store.id})
        self.assertEqual(status, 200, body)
        fields = ingredient_ui.FormInputs(body).values
        fields.update(week_start='2026-11-23', budget='10.00', people='2', days='2',
                      meal_type='dinner', recipe_id=self.recipe_id, max_age_days='7',
                      allow_estimated='no', confirmed='yes', repeat_cap='',
                      target_set_id='', profile_id='')
        fields['product_' + self.ingredient.id] = self.product.id
        fields.update(changes)
        return fields

    def test_people_days_shared_packages_and_remaining_budget(self):
        original = self.path.read_bytes()
        # Two meals for two people require 600g; reviewed pantry contributes
        # 100g, so one 500g package covers BOTH meals for $3.99.
        with patch('subprocess.Popen', side_effect=AssertionError('No solver or process needed')):
            status, _, body = self.request('POST', '/budget-builder', form=self.fields())
        self.assertEqual(status, 200, body)
        self.assertIn('All requested meals filled', body)
        self.assertIn('Remaining item budget: <strong>$6.01</strong>', body)
        self.assertIn('Monday dinner', body)
        self.assertIn('Tuesday dinner', body)
        self.assertIn('Review and save this proposal', body)
        self.assertEqual(self.path.read_bytes(), original)

    def test_budget_is_hard_and_incomplete_is_not_a_success(self):
        status, _, body = self.request('POST', '/budget-builder', form=self.fields(budget='3.98'))
        self.assertEqual(status, 200, body)
        self.assertIn('Budget exceeded', body)
        self.assertIn('not a complete within-budget grocery list', body)
        self.assertNotIn('Remaining item budget:', body)
        self.assertNotIn('Review and save this proposal', body)

    def test_unpriced_ingredients_are_never_free(self):
        fields = self.fields()
        fields['product_' + self.ingredient.id] = ''
        status, _, body = self.request('POST', '/budget-builder', form=fields)
        self.assertEqual(status, 200, body)
        self.assertNotIn('All requested meals filled', body)
        self.assertIn('Product missing', body)

    def test_repeat_limit_is_enforced(self):
        status, _, body = self.request('POST', '/budget-builder', form=self.fields(repeat_cap='1'))
        self.assertEqual(status, 200, body)
        self.assertIn('Repeat cap', body)
        self.assertNotIn('All requested meals filled', body)

    def test_unselected_recipes_are_not_candidates(self):
        self.create_recipe(name='Excluded recipe')
        status, _, body = self.request('POST', '/budget-builder', form=self.fields())
        self.assertEqual(status, 200, body)
        self.assertIn('All requested meals filled', body)
        self.assertNotIn('Excluded recipe', body)

    def test_price_age_and_estimated_policy_are_enforced(self):
        status, _, body = self.request('POST', '/budget-builder', form=self.fields(max_age_days='0'))
        self.assertEqual(status, 200, body)
        self.assertNotIn('All requested meals filled', body)
        self.now += planner_ui.timedelta(seconds=1)
        self.catalog.append_price(replace(self.quote, id='estimate', status='estimated',
                                         observed_at=self.now, recorded_at=self.now))
        for policy, complete in [('no', False), ('yes', True)]:
            status, _, body = self.request('POST', '/budget-builder', form=self.fields(allow_estimated=policy))
            self.assertEqual(status, 200, body)
            self.assertEqual('All requested meals filled' in body, complete)

    def test_separate_save_confirmation_creates_printable_plan(self):
        status, _, body = self.request('POST', '/budget-builder', form=self.fields())
        self.assertEqual(status, 200, body)
        path = re.search(r'href="(/planner/proposals/[0-9a-f]+/save)"', body).group(1)
        status, _, body = self.request('GET', path)
        self.assertEqual(status, 200, body)
        fields = ingredient_ui.FormInputs(body).values
        status, headers, body = self.request('POST', path, form=fields | {'name': 'Budget week', 'confirmed': 'yes'})
        self.assertEqual(status, 303, body)
        plan_path = headers[b'location'].decode()
        status, _, body = self.request('GET', plan_path + '/grocery-list')
        self.assertEqual(status, 200, body)
        self.assertIn('Rice', body)

    def test_invalid_inputs_are_rejected_without_writes(self):
        original = self.path.read_bytes()
        for changes in ({'people': '0'}, {'people': '13'}, {'people': '1.5'}, {'days': '8'},
                        {'days': '0'}, {'meal_type': 'brunch'}, {'budget': '-1'},
                        {'confirmed': ''}, {'recipe_id': ''}, {'allow_estimated': ''},
                        {'max_age_days': '-1'}, {'week_start': '2026-11-24'},
                        {'repeat_cap': '29'}, {'form_token': 'forged'}):
            with self.subTest(changes=changes):
                status, _, body = self.request('POST', '/budget-builder', form=self.fields(**changes))
                self.assertIn(status, (400, 404), body)
        self.assertEqual(self.path.read_bytes(), original)

    def test_duplicate_candidates_and_meal_types_rejected(self):
        fields = self.fields()
        for key in ('recipe_id', 'meal_type'):
            pairs = list(fields.items()) + [(key, fields[key])]
            self.assertEqual(self.request('POST', '/budget-builder', form=pairs)[0], 400)

    def test_multiple_meal_types_have_explicit_people_servings(self):
        fields = self.fields(days='1', people='1')
        status, _, body = self.request('POST', '/budget-builder',
                                      form=list(fields.items()) + [('meal_type', 'lunch')])
        self.assertEqual(status, 200, body)
        self.assertIn('Monday lunch', body)
        self.assertIn('Monday dinner', body)
        self.assertNotIn('Tuesday dinner', body)
        self.assertIn('All requested meals filled', body)

    def test_signed_scope_cannot_be_tampered_and_private_ids_rejected(self):
        fields = self.fields()
        self.assertEqual(self.request('POST', '/budget-builder',
                         form=fields | {'planning_scope': '{}'})[0], 400)
        for changes in ({'recipe_id': 'foreign-private'}, {'profile_id': 'foreign-profile'},
                        {'target_set_id': 'foreign-target'},
                        {'product_' + self.ingredient.id: 'foreign-product'}):
            self.assertEqual(self.request('POST', '/budget-builder', form=fields | changes)[0], 404)

    def test_changed_recipe_requires_new_review(self):
        fields = self.fields()
        with self.db.connection() as conn:
            conn.execute('UPDATE recipes SET revision = revision + 1 WHERE id = ?', (self.recipe_id,))
        self.assertEqual(self.request('POST', '/budget-builder', form=fields)[0], 409)

    def test_missing_store_and_navigation_are_readonly(self):
        original = self.path.read_bytes()
        status, _, body = self.request('GET', '/budget-builder')
        self.assertEqual(status, 200, body)
        self.assertIn('Budget meal builder', body)
        self.assertNotIn('method="post" action="/budget-builder"', body)
        self.assertEqual(self.path.read_bytes(), original)


class LegacyBudgetBuilderTests(unittest.TestCase):
    setUp = regression.PantryRegressionTests.setUp
    request = regression.PantryRegressionTests.request

    def test_no_automatic_migration(self):
        original = self.path.read_bytes()
        for method in ('GET', 'POST'):
            self.assertEqual(self.request(method, '/budget-builder')[0], 503)
        self.assertEqual(self.path.read_bytes(), original)
