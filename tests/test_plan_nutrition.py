"""Saved-plan nutrition on workspace-only disposable databases and synthetic food."""
from dataclasses import replace
from datetime import date, timedelta
from fractions import Fraction
import unittest
from unittest.mock import patch

from ingredients import IngredientRepository
from meal_plans import MealPlan, MealPlanEntry
from meal_plan_repository import (MealPlanAccessError, MealPlanRecipeChangedError,
                                  MealPlanRepository, MealPlanService)
from nutrition import NUTRIENT_UNITS, NutrientValues
from nutrition_service import MealPlanNutritionService, RecipeNutritionService
from quantities import Quantity
from recipes import RecipeIngredient
import test_nutrition_storage as storage
import test_recipe_ui as recipe_ui
import test_regression as regression


class PlanNutritionTests(unittest.TestCase):
    request = regression.PantryRegressionTests.request
    token = recipe_ui.RecipeUITests.token
    recipe_form = recipe_ui.RecipeUITests.recipe_form
    create_recipe = recipe_ui.RecipeUITests.create_recipe
    observation = storage.NutritionStorageTests.observation
    accept = storage.NutritionStorageTests.accept

    def setUp(self):
        storage.NutritionStorageTests.setUp(self)
        self.recipe_id = self.create_recipe()
        self.plans = MealPlanRepository(self.db.connection)
        self.service = MealPlanNutritionService(self.db.connection)

    def save_plan(self, *, entries=None, **changes):
        plan = MealPlan('fixture-plan', 'alice', 'Fixture week', date(2026, 11, 23), entries or (
            MealPlanEntry(0, 'breakfast', self.recipe_id, '1', 1),
            MealPlanEntry(0, 'dinner', self.recipe_id, '2', 1),
            MealPlanEntry(2, 'lunch', self.recipe_id, Fraction(1, 3), 1)))
        plan = replace(plan, **changes)
        return self.plans.create(plan, acting_owner_id=plan.owner_id)

    def preview(self, plan_id='fixture-plan', *, actor='alice', as_of=storage.NOW):
        return self.service.preview(plan_id, acting_owner_id=actor, as_of=as_of)

    def test_exact_meal_day_and_plan_totals_count_repeated_recipes(self):
        self.save_plan()
        self.accept()
        result = self.preview()
        self.assertEqual([day.day for day in result.days], [0, 2])
        self.assertEqual(result.unplanned_days, (1, 3, 4, 5, 6))
        self.assertEqual([meal.snapshot.nutrition.summary.total.energy_kcal for meal in result.days[0].meals], [180, 360])
        self.assertEqual(result.days[0].summary.total.energy_kcal, 540)
        self.assertEqual(result.days[1].summary.total.energy_kcal, 60)
        self.assertEqual(result.summary.total.energy_kcal, 600)
        self.assertEqual(result.summary.total.protein_g, Fraction(5, 3))
        self.assertEqual(result.summary.total.carbohydrate_g, 0)
        self.assertIsNone(result.summary.total.fat_g)
        self.assertEqual(result.summary.missing_by_nutrient['fat_g'], (self.ingredient.id,))

    def test_complete_sources_produce_complete_totals(self):
        self.save_plan()
        self.accept(self.observation(nutrients=NutrientValues(120, 4, 20, 2, 1)))
        result = self.preview()
        self.assertTrue(result.summary.complete)
        self.assertTrue(all(day.summary.complete for day in result.days))
        self.assertEqual(result.summary.total.protein_g, 20)
        self.assertEqual(result.summary.total.fat_g, 10)

    def test_unreviewed_sources_remain_unknown_at_every_scope(self):
        self.save_plan()
        self.nutrition.append_observation(self.observation())
        result = self.preview()
        for field in NUTRIENT_UNITS:
            self.assertIsNone(getattr(result.summary.total, field))
            self.assertEqual(getattr(result.summary.known_subtotal, field), 0)
            self.assertEqual(result.summary.missing_by_nutrient[field], (self.ingredient.id,))
        self.assertFalse(result.days[0].summary.complete)
        self.assertEqual(result.days[0].meals[0].snapshot.selections[self.ingredient.id].state, 'unreviewed')

    def test_partial_day_does_not_hide_another_days_known_values(self):
        other = IngredientRepository(self.db.connection).create_ingredient('Unmapped food', 'raw')
        original = self.repository.get(self.recipe_id, acting_owner_id='alice').recipe
        other_recipe = replace(original, id='other-recipe', name='Unmapped recipe', ingredients=(
            RecipeIngredient(Quantity.from_amount(other.id, 100, 'g')),))
        self.repository.create(other_recipe, acting_owner_id='alice')
        self.save_plan(entries=(MealPlanEntry(0, 'dinner', self.recipe_id, 1, 1),
                                MealPlanEntry(1, 'dinner', other_recipe.id, 1, 1)))
        self.accept()
        result = self.preview()
        self.assertEqual(result.days[0].summary.total.energy_kcal, 180)
        self.assertIsNone(result.days[1].summary.total.energy_kcal)
        self.assertIsNone(result.summary.total.energy_kcal)
        self.assertEqual(result.summary.known_subtotal.energy_kcal, 180)
        self.assertEqual(result.summary.missing_by_nutrient['energy_kcal'], (other.id,))

    def test_dimension_conflicts_remain_unresolved(self):
        self.save_plan()
        self.accept(self.observation(basis=Quantity.from_amount(self.ingredient.id, 100, 'ml')))
        result = self.preview()
        self.assertIsNone(result.summary.total.energy_kcal)
        self.assertTrue(all(line.state == 'incompatible_dimension' for line in result.summary.contributions))

    def test_historical_cutoff_does_not_use_later_reviews(self):
        self.save_plan()
        self.accept()
        result = self.preview(as_of=storage.NOW - timedelta(seconds=1))
        self.assertIsNone(result.summary.total.energy_kcal)
        self.assertEqual(result.days[0].meals[0].snapshot.selections[self.ingredient.id].state, 'unreviewed')

    def test_changed_recipe_blocks_until_explicit_plan_review(self):
        stored = self.save_plan()
        self.accept()
        recipe = self.repository.get(self.recipe_id, acting_owner_id='alice').recipe
        self.repository.update(replace(recipe, name='Revised name'), acting_owner_id='alice', expected_revision=1)
        with self.assertRaises(MealPlanRecipeChangedError):
            self.preview()
        revised_plan = replace(stored.plan, entries=tuple(replace(entry, recipe_revision=2) for entry in stored.plan.entries))
        self.plans.update(revised_plan, acting_owner_id='alice', expected_revision=1)
        self.assertEqual(self.preview().summary.total.energy_kcal, 600)

    def test_private_plans_and_missing_plans_use_the_same_access_error(self):
        self.save_plan()
        for plan_id, actor in (('fixture-plan', 'bob'), ('missing', 'alice')):
            with self.assertRaises(MealPlanAccessError):
                self.preview(plan_id, actor=actor)

    def test_newly_private_recipe_blocks_without_exposing_details(self):
        original = self.repository.get(self.recipe_id, acting_owner_id='alice').recipe
        shared = replace(original, id='shared', owner_id='bob', name='Hidden secret name', visibility='public',
                         provenance=replace(original.provenance, usage_note='Synthetic fixture sharing'))
        self.repository.create(shared, acting_owner_id='bob')
        self.save_plan(entries=(MealPlanEntry(0, 'dinner', shared.id, 1, 1),))
        self.repository.update(replace(shared, visibility='private'), acting_owner_id='bob', expected_revision=1)
        status, _, body = self.request('GET', '/meal-plans/fixture-plan/nutrition')
        self.assertEqual(status, 409)
        self.assertNotIn('Hidden secret name', body)
        self.assertIn('/meal-plans/fixture-plan/edit', body)
        self.assertNotIn('Total for planned food', body)

    def test_preview_does_not_read_or_subtract_pantry_and_does_not_write(self):
        self.save_plan()
        self.accept()
        original = self.path.read_bytes()
        with patch.object(IngredientRepository, 'project_pantry', side_effect=AssertionError('Pantry must not be read')):
            result = self.preview()
        self.assertEqual(result.summary.total.energy_kcal, 600)
        self.assertEqual(self.path.read_bytes(), original)

    def test_all_meals_share_snapshot_during_recipe_and_source_changes(self):
        self.save_plan()
        self.accept()
        self.nutrition.append_observation(self.observation(id='new-source', nutrients=NutrientValues(999)))
        with self.db.connection() as conn:
            conn.execute('PRAGMA journal_mode = WAL').fetchone()
        original_review = MealPlanService.review

        def concurrent_review(service, *args, **kwargs):
            review = original_review(service, *args, **kwargs)
            self.nutrition.review(self.nutrition.snapshot(self.ingredient.id), 'new-source', review_note='Concurrent correction')
            recipe = self.repository.get(self.recipe_id, acting_owner_id='alice').recipe
            self.repository.update(replace(recipe, name='Concurrent recipe edit'), acting_owner_id='alice', expected_revision=1)
            return review

        with patch.object(MealPlanService, 'review', concurrent_review):
            result = self.preview()
        self.assertEqual(result.summary.total.energy_kcal, 600)
        self.assertTrue(all(meal.snapshot.stored_recipe.revision == 1 for day in result.days for meal in day.meals))
        with self.assertRaises(MealPlanRecipeChangedError):
            self.preview()

    def test_web_preview_has_scope_labels_sources_and_no_client_override(self):
        self.save_plan(name='<script>Unsafe plan</script>')
        self.accept()
        original = self.path.read_bytes()
        status, _, body = self.request('GET', '/meal-plans/fixture-plan/nutrition', query={
            'owner_id': 'bob', 'servings': '999', 'as_of': '2099-01-01T00:00:00Z'})
        self.assertEqual(status, 200, body)
        self.assertIn('600', body)
        self.assertIn('Unknown', body)
        self.assertIn('No meals scheduled on:', body)
        self.assertIn('Unscheduled meals are excluded', body)
        self.assertIn('fixture:source', body)
        self.assertIn('&lt;script&gt;Unsafe plan&lt;/script&gt;', body)
        self.assertNotIn('<script>Unsafe plan</script>', body)
        self.assertNotIn('2099-01-01', body)
        self.assertEqual(self.path.read_bytes(), original)
        status, _, body = self.request('GET', '/meal-plans/fixture-plan')
        self.assertEqual(status, 200, body)
        self.assertIn('/meal-plans/fixture-plan/nutrition', body)

    def test_web_owner_is_server_configured_and_missing_plan_is_404(self):
        self.save_plan()
        recipe_ui.RecipeUITests.reload_actor(self, 'bob')
        self.web['app'].state.clock = lambda: storage.NOW
        for path in ('/meal-plans/fixture-plan/nutrition', '/meal-plans/missing/nutrition'):
            status, _, body = self.request('GET', path, query={'owner_id': 'alice'})
            self.assertEqual(status, 404, body)
            self.assertNotIn('Fixture week', body)

    def test_recipe_shared_connection_requires_transaction(self):
        with self.db.connection() as conn:
            with self.assertRaises(ValueError):
                RecipeNutritionService(self.db.connection).preview(
                    self.recipe_id, acting_owner_id='alice', as_of=storage.NOW, connection=conn)


class PlanNutritionSetupTests(unittest.TestCase):
    setUp = regression.PantryRegressionTests.setUp
    request = regression.PantryRegressionTests.request

    def test_legacy_plan_nutrition_setup_is_readonly(self):
        original = self.path.read_bytes()
        status, _, body = self.request('GET', '/meal-plans/missing/nutrition')
        self.assertEqual(status, 503)
        self.assertIn('Nutrition needs setup', body)
        self.assertEqual(self.path.read_bytes(), original)
