"""Pure target/comparison checks; SQLite access is forbidden for these fixtures."""
from dataclasses import FrozenInstanceError, replace
from datetime import date, datetime, timezone
from decimal import Decimal, localcontext
from fractions import Fraction
import unittest
from unittest.mock import patch

from meal_plans import MealPlan, MealPlanEntry
from meal_plan_repository import MealPlanReview, PlanEntryReview, StoredMealPlan
from nutrition import (NUTRIENT_UNITS, NutrientValues, NutritionContribution,
                       calculate_recipe_nutrition, combine_nutrition, NutritionObservation)
from nutrition_service import (MealPlanNutritionSnapshot, PlanDayNutrition,
                               PlanMealNutrition, RecipeNutritionSnapshot)
from nutrition_targets import (NutrientTarget, NutritionTargetSet,
                                compare_nutrition_summary, compare_plan_nutrition)
from quantities import Quantity
from recipe_repository import StoredRecipe
import test_recipes as recipe_fixtures


class NutritionTargetTests(unittest.TestCase):
    def setUp(self):
        guard = patch('sqlite3.connect', side_effect=AssertionError('Pure comparisons must not open a database'))
        guard.start()
        self.addCleanup(guard.stop)

    def targets(self, *targets, period='daily', **changes):
        return replace(NutritionTargetSet('test-targets', 'test-owner', 'Synthetic bounds', period,
                                         targets or (NutrientTarget('energy_kcal', 10, 20),)), **changes)

    def summary(self, values=None, *, ingredient='fixture-food'):
        # Direct domain contributions are synthetic arithmetic inputs, not food facts.
        line = NutritionContribution(ingredient, 'mass', Fraction(1000), 'dry', None,
                                    values if values is not None else NutrientValues(15, 2, 0, None, 1), 'partial')
        return combine_nutrition((line,))

    def compare(self, values=None, targets=None, *, scheduled=True):
        return compare_nutrition_summary(self.summary(values) if scheduled else None,
                                         targets or self.targets(), period='daily', has_scheduled_food=scheduled)

    def energy(self, result):
        return result.nutrients[0]

    def snapshot(self, *, partial=False):
        recipe = recipe_fixtures.rice_recipe()
        stored_recipe = StoredRecipe(recipe, 'created', 'updated', 'recorded', 1)
        now = datetime(2026, 11, 25, tzinfo=timezone.utc)
        observation = NutritionObservation('synthetic-source', Quantity.from_amount('rice', 100, 'g'), 'dry',
            NutrientValues(12, None if partial else 4, 0, 2, 1), 'Synthetic fixture',
            'fixture:targets', 'Not factual nutrition data', now, now)
        entries = (MealPlanEntry(0, 'breakfast', recipe.id, Fraction(1, 3), 1),
                   MealPlanEntry(0, 'dinner', recipe.id, 2, 1),
                   MealPlanEntry(2, 'lunch', recipe.id, 1, 1))
        plan = MealPlan('fixture-plan', 'test-owner', 'Synthetic plan', date(2026, 11, 23), entries)
        review = MealPlanReview(StoredMealPlan(plan, 3, 'created', 'updated'),
                                tuple(PlanEntryReview(entry, stored_recipe) for entry in entries))
        meals = tuple(PlanMealNutrition(entry, RecipeNutritionSnapshot(stored_recipe,
            calculate_recipe_nutrition(recipe, entry.servings, observations={'rice': observation},
                                       preparation_states={'rice': 'dry'}, as_of=now), {}, {})) for entry in entries)
        days = tuple(PlanDayNutrition(day, tuple(meal for meal in meals if meal.entry.day == day),
            combine_nutrition(line for meal in meals if meal.entry.day == day
                               for line in meal.snapshot.nutrition.summary.contributions)) for day in (0, 2))
        return MealPlanNutritionSnapshot(review, days,
            combine_nutrition(line for day in days for line in day.summary.contributions), {}, (1, 3, 4, 5, 6))

    def test_bound_inputs_preserve_exact_numbers_and_fixed_units(self):
        for value, expected in (('0.125', Fraction(1, 8)), (Decimal('1.25'), Fraction(5, 4)),
                                (Fraction(1, 3), Fraction(1, 3)), (0, Fraction(0))):
            with self.subTest(value=value):
                target = NutrientTarget('protein_g', value)
                self.assertEqual(target.lower, expected)
                self.assertIsInstance(target.lower, Fraction)
                self.assertEqual(target.unit, 'g')
        self.assertEqual(NutrientTarget('energy_kcal', upper=1).unit, 'kcal')

    def test_blank_bounds_remain_absent_and_explicit_zero_is_retained(self):
        self.assertEqual(NutrientTarget('energy_kcal', '', '0').lower, None)
        self.assertEqual(NutrientTarget('energy_kcal', '', '0').upper, 0)
        self.assertIsNone(NutrientTarget('energy_kcal', 0, '   ').upper)
        for lower, upper in ((None, None), ('', ''), (' ', None)):
            with self.assertRaises(ValueError):
                NutrientTarget('energy_kcal', lower, upper)

    def test_invalid_bound_types_and_nonfinite_values_are_rejected(self):
        for value in (-1, '-0.01', True, False, 1.5, float('nan'), 'NaN', 'Infinity',
                      Decimal('-Infinity'), '1/3', 'bad', [], {}):
            for bound in ('lower', 'upper'):
                with self.subTest(value=value, bound=bound), self.assertRaises(ValueError):
                    NutrientTarget('energy_kcal', **{bound: value})

    def test_unknown_keys_and_reversed_bounds_are_rejected(self):
        for key in ('sodium_mg', 'Energy_kcal', '', None, []):
            with self.assertRaises(ValueError):
                NutrientTarget(key, 0)
        with self.assertRaises(ValueError):
            NutrientTarget('energy_kcal', 20, 10)
        self.assertEqual(NutrientTarget('energy_kcal', 10, 10).upper, 10)

    def test_sets_validate_identity_period_and_unique_immutable_targets(self):
        baseline = self.targets()
        for changes in ({'id': ''}, {'owner_id': None}, {'name': ' '}, {'period': 'monthly'},
                        {'period': None}, {'targets': ()}, {'targets': list(baseline.targets)},
                        {'targets': ('energy_kcal',)}, {'targets': baseline.targets * 2}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(baseline, **changes)
        trimmed = replace(baseline, id=' id ', name=' Name ', owner_id=' owner ')
        self.assertEqual((trimmed.id, trimmed.name, trimmed.owner_id), ('id', 'Name', 'owner'))

    def test_order_is_stable_and_nested_values_are_frozen(self):
        targets = self.targets(NutrientTarget('fiber_g', 1), NutrientTarget('energy_kcal', 2))
        self.assertEqual([target.nutrient for target in targets.targets], ['energy_kcal', 'fiber_g'])
        result = self.compare(targets=targets)
        self.assertEqual([row.nutrient for row in result.nutrients], list(NUTRIENT_UNITS))
        for obj, field, value in ((targets, 'name', 'Edited'), (targets.targets[0], 'lower', 5),
                                  (result, 'period', 'weekly'), (result.nutrients[0], 'status', 'other')):
            with self.assertRaises(FrozenInstanceError):
                setattr(obj, field, value)

    def test_inclusive_boundaries_and_exact_deficits_and_excesses(self):
        for value, status, deficit, excess in ((9, 'below_minimum', 1, 0), (10, 'within_bounds', 0, 0),
                                             (15, 'within_bounds', 0, 0), (20, 'within_bounds', 0, 0),
                                             (21, 'above_maximum', 0, 1)):
            with self.subTest(value=value):
                result = self.energy(self.compare(NutrientValues(value)))
                self.assertEqual((result.status, result.deficit, result.excess), (status, deficit, excess))
                self.assertEqual((result.lower, result.upper), (10, 20))

    def test_single_bounds_and_equal_bounds_have_no_implied_tolerance(self):
        for target, value, status in ((NutrientTarget('energy_kcal', 10), 50, 'within_bounds'),
                                      (NutrientTarget('energy_kcal', upper=20), 0, 'within_bounds'),
                                      (NutrientTarget('energy_kcal', 10, 10), '10.000001', 'above_maximum')):
            self.assertEqual(self.energy(self.compare(NutrientValues(value), self.targets(target))).status, status)

    def test_explicit_zero_differs_from_missing_nutrient(self):
        targets = self.targets(NutrientTarget('energy_kcal', upper=0))
        known = self.energy(self.compare(NutrientValues(0), targets))
        missing = self.energy(self.compare(NutrientValues(), targets))
        self.assertEqual(known.status, 'within_bounds')
        self.assertEqual(known.total, 0)
        self.assertEqual(missing.status, 'incomplete_data')
        self.assertIsNone(missing.total)
        self.assertIsNone(missing.deficit)
        self.assertIsNone(missing.excess)

    def test_complete_nutrients_compare_independently_of_missing_ones(self):
        result = self.compare(targets=self.targets(NutrientTarget('energy_kcal', 10, 20), NutrientTarget('fat_g', upper=2)))
        rows = {row.nutrient: row for row in result.nutrients}
        self.assertEqual(rows['energy_kcal'].status, 'within_bounds')
        self.assertEqual(rows['fat_g'].status, 'incomplete_data')
        self.assertEqual(rows['fat_g'].missing_ingredient_ids, ('fixture-food',))
        self.assertEqual(rows['protein_g'].status, 'no_target')
        self.assertEqual(rows['protein_g'].total, 2)
        self.assertIsNone(rows['protein_g'].deficit)

    def test_known_subtotal_above_upper_bound_stays_incomplete(self):
        known = self.summary(NutrientValues(21)).contributions[0]
        unknown = self.summary(NutrientValues(), ingredient='unknown-food').contributions[0]
        summary = combine_nutrition((known, unknown, unknown))
        result = compare_nutrition_summary(summary, self.targets(), period='daily', has_scheduled_food=True).nutrients[0]
        self.assertEqual(result.status, 'incomplete_data')
        self.assertEqual(result.known_subtotal, 21)
        self.assertIsNone(result.total)
        self.assertEqual(result.missing_ingredient_ids, ('unknown-food',))
        self.assertIsNone(result.excess)

    def test_no_schedule_has_no_numeric_intake_and_no_target_takes_precedence(self):
        for summary in (None, combine_nutrition(())):
            result = compare_nutrition_summary(summary, self.targets(), period='daily', has_scheduled_food=False)
            self.assertEqual(result.nutrients[0].status, 'no_scheduled_food')
            self.assertEqual(result.nutrients[1].status, 'no_target')
            for row in result.nutrients:
                self.assertIsNone(row.total)
                self.assertIsNone(row.known_subtotal)
                self.assertIsNone(row.deficit)
                self.assertIsNone(row.excess)

    def test_invalid_scope_and_summary_combinations_are_rejected(self):
        for changes in ({'period': 'weekly'}, {'period': 'monthly'}, {'has_scheduled_food': 1},
                        {'summary': None}, {'summary': combine_nutrition(())}, {'summary': '15'},
                        {'has_scheduled_food': False}, {'targets': None}):
            kwargs = dict(summary=self.summary(), targets=self.targets(), period='daily', has_scheduled_food=True)
            kwargs.update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                compare_nutrition_summary(**kwargs)

    def test_decimal_context_does_not_round_boundary_classification(self):
        targets = self.targets(NutrientTarget('energy_kcal', upper='10.000000000000000000000001'))
        with localcontext() as context:
            context.prec = 2
            result = self.energy(self.compare(NutrientValues('10.000000000000000000000002'), targets))
        self.assertEqual(result.status, 'above_maximum')
        self.assertEqual(result.excess, Fraction(1, 10**24))

    def test_pure_domain_does_not_impose_sqlite_capacity_or_round_fractions(self):
        target = NutrientTarget('energy_kcal', Fraction(1, 2**70), 2**70)
        self.assertEqual(target.lower.denominator, 2**70)
        result = self.energy(self.compare(NutrientValues(Fraction(1, 3)), self.targets(target)))
        self.assertEqual(result.total, Fraction(1, 3))
        self.assertEqual(result.status, 'within_bounds')

    def test_daily_plan_returns_seven_days_without_averaging_or_scaling(self):
        result = compare_plan_nutrition(self.snapshot(), self.targets(NutrientTarget('energy_kcal', 10, 20)))
        self.assertEqual(result.plan_id, 'fixture-plan')
        self.assertEqual(result.plan_revision, 3)
        self.assertIsNone(result.weekly)
        self.assertEqual([day.day for day in result.days], list(range(7)))
        self.assertEqual(result.days[0].comparison.nutrients[0].total, 28)
        self.assertEqual(result.days[0].comparison.nutrients[0].status, 'above_maximum')
        self.assertEqual(result.days[2].comparison.nutrients[0].total, 12)
        self.assertEqual(result.days[2].comparison.nutrients[0].status, 'within_bounds')
        self.assertEqual(result.unplanned_days, (1, 3, 4, 5, 6))
        for day in result.unplanned_days:
            self.assertEqual(result.days[day].comparison.nutrients[0].status, 'no_scheduled_food')
            self.assertIsNone(result.days[day].comparison.nutrients[0].total)

    def test_weekly_plan_compares_total_once_without_multiplying_targets(self):
        targets = self.targets(NutrientTarget('energy_kcal', 30, 40), period='weekly')
        result = compare_plan_nutrition(self.snapshot(), targets)
        self.assertEqual(result.days, ())
        self.assertEqual(result.weekly.nutrients[0].total, 40)
        self.assertEqual(result.weekly.nutrients[0].status, 'within_bounds')
        self.assertEqual(result.unplanned_days, (1, 3, 4, 5, 6))
        self.assertEqual(result.targets, targets)

    def test_plan_missing_coverage_does_not_hide_other_nutrient_results(self):
        targets = self.targets(NutrientTarget('energy_kcal', upper=40), NutrientTarget('protein_g', 1), period='weekly')
        result = compare_plan_nutrition(self.snapshot(partial=True), targets)
        self.assertEqual(result.weekly.nutrients[0].status, 'within_bounds')
        self.assertEqual(result.weekly.nutrients[1].status, 'incomplete_data')
        self.assertEqual(result.weekly.nutrients[1].missing_ingredient_ids, ('rice',))

    def test_plan_owner_agreement_is_required(self):
        with self.assertRaises(ValueError):
            compare_plan_nutrition(self.snapshot(), self.targets(owner_id='another-owner'))

    def test_changed_or_unavailable_recipes_cannot_bypass_review(self):
        snapshot = self.snapshot()
        entry = snapshot.review.entries[0]
        for current in (None, replace(entry.current_recipe, revision=2)):
            review = replace(snapshot.review, entries=(replace(entry, current_recipe=current), *snapshot.review.entries[1:]))
            with self.assertRaises(ValueError):
                compare_plan_nutrition(replace(snapshot, review=review), self.targets())

    def test_inconsistent_scheduled_days_are_rejected(self):
        snapshot = self.snapshot()
        for changes in ({'days': ()}, {'days': snapshot.days * 2}, {'unplanned_days': ()},
                        {'days': (replace(snapshot.days[0], day=7),)},
                        {'days': (replace(snapshot.days[0], meals=()), snapshot.days[1])}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                compare_plan_nutrition(replace(snapshot, **changes), self.targets())

    def test_plan_comparison_does_not_mutate_snapshot_or_targets(self):
        snapshot = self.snapshot()
        targets = self.targets()
        original = repr(snapshot), repr(targets)
        result = compare_plan_nutrition(snapshot, targets)
        self.assertEqual((repr(snapshot), repr(targets)), original)
        with self.assertRaises(FrozenInstanceError):
            result.days[0].day = 2
        with self.assertRaises(ValueError):
            compare_plan_nutrition(snapshot, None)
