"""Synthetic frozen evidence and combined trials, with database access forbidden."""
from dataclasses import FrozenInstanceError, replace
from datetime import date, datetime, timedelta, timezone
from fractions import Fraction
import json
import unittest
from unittest.mock import patch

from dietary import DietaryProfile, IngredientIdentitySnapshot, IngredientPreference, RecipeIngredientReview
from ingredients import PantryProjection, PantrySnapshot
from nutrition import NutrientValues, NutritionObservation
from nutrition_targets import NutrientTarget, NutritionTargetSet
from planner_models import PlannerPolicyRef, PlannerProductChoice, PlannerRecipeRef, PlannerRequest, PlannerSlot
from planner_snapshot import (PlannerNutritionEvidence, PlannerPolicyEvidence, PlannerPriceEvidence,
    PlannerRecipeEvidence, PlannerReviewEvidence, PlannerSnapshot, canonical_snapshot_json)
from planner_trials import PlannerTrialMeal, evaluate_trial
from products import Money, PriceObservation, ProductPackage, Store
from quantities import Quantity
from recipes import RecipeIngredient
import test_recipes as fixtures


NOW = datetime(2026, 11, 26, 12, tzinfo=timezone.utc)


class PlannerTrialTests(unittest.TestCase):
    def setUp(self):
        guard = patch('sqlite3.connect', side_effect=AssertionError('Frozen trial tests must not open databases'))
        guard.start()
        self.addCleanup(guard.stop)
        self.recipe = fixtures.rice_recipe()
        self.ref = PlannerRecipeRef(self.recipe.id, 1)
        self.identity = IngredientIdentitySnapshot('rice', 'Rice', 'dry')
        self.store = Store('store', 'Synthetic store', 'Fixture branch')
        self.product = ProductPackage('rice-package', self.store.id, 'Synthetic package',
            Quantity.from_amount('rice', 500, 'g'), 'Explicit contents', 'fixture:label', NOW - timedelta(days=4))
        quote = PriceObservation('quote', self.store.id, self.product.id, self.product.contents, Money(300),
            'verified', 'Synthetic quote', 'fixture:quote', NOW - timedelta(days=2), NOW - timedelta(days=1))
        self.price = PlannerPriceEvidence(self.product, NOW - timedelta(days=4), 'fresh', quote, NOW - timedelta(days=1))
        observation = NutritionObservation('composition', Quantity.from_amount('rice', 100, 'g'), 'dry',
            NutrientValues(100, 1, 20, None, 1), 'Synthetic nutrients', 'fixture:nutrition', 'Not factual food data',
            NOW - timedelta(days=3), NOW - timedelta(days=2))
        self.nutrition = PlannerNutritionEvidence(observation, NOW - timedelta(days=2), self.identity,
            1, NOW - timedelta(days=1), 'Explicit source selection')
        slots = (PlannerSlot(0, 'dinner', 1, (self.ref,)), PlannerSlot(1, 'dinner', 1, (self.ref,)))
        request = PlannerRequest('test-owner', date(2026, 11, 23), slots, self.store.id, Money(1000), NOW,
            timedelta(days=7), False, (PlannerProductChoice('rice', self.product.id),))
        self.snapshot = PlannerSnapshot(request, (PlannerRecipeEvidence(self.recipe, 1),), (self.identity,),
            PantryProjection((), ()), self.store, NOW - timedelta(days=5), (self.price,), (self.nutrition,))

    def meals(self, snapshot=None, count=None):
        snapshot = snapshot or self.snapshot
        slots = snapshot.request.slots if count is None else snapshot.request.slots[:count]
        return tuple(PlannerTrialMeal(slot.day, slot.slot, slot.candidates[0]) for slot in slots)

    def codes(self, result):
        return {issue.code for issue in result.issues}

    def targets(self, snapshot=None, *, period='weekly', targets=None):
        snapshot = snapshot or self.snapshot
        value = NutritionTargetSet('targets', 'test-owner', 'Synthetic bounds', period,
            targets or (NutrientTarget('protein_g', 2, 3),))
        return replace(snapshot, request=replace(snapshot.request, targets=PlannerPolicyRef(value.id, value.owner_id, 1)),
            targets=PlannerPolicyEvidence(value, 1, NOW - timedelta(hours=1)))

    def profile(self, *, excluded=('beans',), preferences=(), reviewed=True):
        value = DietaryProfile('profile', 'test-owner', 'Explicit rules', excluded, preferences)
        reviews = ()
        if reviewed:
            review = RecipeIngredientReview(self.recipe.id, 1, value.owner_id, (self.identity,), True, 'Listed model reviewed')
            reviews = (PlannerReviewEvidence(review, 1, NOW - timedelta(hours=1)),)
        return replace(self.snapshot, request=replace(self.snapshot.request, profile=PlannerPolicyRef(value.id, value.owner_id, 1)),
            profile=PlannerPolicyEvidence(value, 1, NOW - timedelta(hours=1)), reviews=reviews)

    def test_snapshot_and_canonical_json_are_immutable_and_deterministic(self):
        before = self.snapshot.fingerprint
        payload = json.loads(canonical_snapshot_json(self.snapshot))
        self.assertEqual(payload['schema'], 'planner-evidence-v1')
        self.assertEqual(len(before), 64)
        self.assertEqual(before, self.snapshot.fingerprint)
        with self.assertRaises(FrozenInstanceError):
            self.snapshot.store_stored_at = NOW
        with self.assertRaises(FrozenInstanceError):
            self.snapshot.nutrition[0].observation.nutrients.protein_g = 99

    def test_unordered_evidence_and_request_order_have_same_fingerprint(self):
        extra = IngredientIdentitySnapshot('beans', 'Beans', 'cooked')
        quantities = (Quantity.from_amount('rice', 2, 'g'), Quantity.from_amount('rice', 1, 'g'))
        a = replace(self.snapshot, ingredients=(extra, self.identity), pantry=PantryProjection(quantities, ()))
        b = replace(a, ingredients=tuple(reversed(a.ingredients)), pantry=PantryProjection(tuple(reversed(quantities)), ()),
            request=replace(a.request, slots=tuple(reversed(a.request.slots))))
        self.assertEqual(a.fingerprint, b.fingerprint)

    def test_timezone_offsets_do_not_change_fingerprint(self):
        local = timezone(timedelta(hours=-8))
        equivalent = replace(self.snapshot, store_stored_at=self.snapshot.store_stored_at.astimezone(local),
            request=replace(self.snapshot.request, as_of=NOW.astimezone(local)),
            products=(replace(self.price, product_stored_at=self.price.product_stored_at.astimezone(local)),))
        self.assertEqual(equivalent.fingerprint, self.snapshot.fingerprint)

    def test_fingerprint_changes_for_policies_quantities_and_source_metadata(self):
        variants = (
            replace(self.snapshot, request=replace(self.snapshot.request, budget=Money(999))),
            replace(self.snapshot, pantry=PantryProjection((Quantity.from_amount('rice', 1, 'g'),), ())),
            replace(self.snapshot, products=(replace(self.price, observation=replace(self.price.observation, source_reference='fixture:changed')),)),
            replace(self.snapshot, nutrition=(replace(self.nutrition, review_revision=2),)),
            replace(self.snapshot, ingredients=(replace(self.identity, name='New name'),),
                    nutrition=(replace(self.nutrition, state='ingredient_changed'),)),
        )
        self.assertEqual(len({self.snapshot.fingerprint, *(item.fingerprint for item in variants)}), 6)

    def test_legacy_float_is_explicit_and_nonfinite_evidence_is_rejected(self):
        snapshot = replace(self.snapshot, pantry=PantryProjection((), (PantrySnapshot(1, 'Unmapped', 0.1, 'bag'),)))
        self.assertIn('legacy_float_hex', canonical_snapshot_json(snapshot))
        for quantity in (float('nan'), float('inf'), -1, True):
            with self.assertRaises(ValueError):
                replace(self.snapshot, pantry=PantryProjection((), (PantrySnapshot(1, 'Bad', quantity, 'bag'),)))

    def test_snapshot_rejects_mutable_duplicate_missing_and_wrong_revision_evidence(self):
        for changes in ({'recipes': list(self.snapshot.recipes)}, {'recipes': self.snapshot.recipes * 2},
                        {'recipes': ()}, {'recipes': (PlannerRecipeEvidence(self.recipe, 2),)},
                        {'ingredients': ()}, {'pantry': PantryProjection([], ())},
                        {'store': replace(self.store, id='another-store')}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(self.snapshot, **changes)

    def test_cutoff_rejects_future_actual_storage_and_misclassified_price(self):
        for price in (replace(self.price, product_stored_at=NOW + timedelta(seconds=1)),
                      replace(self.price, observation_stored_at=NOW + timedelta(seconds=1)),
                      replace(self.price, state='stale')):
            with self.assertRaises(ValueError):
                replace(self.snapshot, products=(price,))
        with self.assertRaises(ValueError):
            replace(self.snapshot, store_stored_at=NOW + timedelta(seconds=1))
        with self.assertRaises(ValueError):
            replace(self.snapshot, nutrition=(replace(self.nutrition, stored_at=NOW + timedelta(seconds=1)),))

    def test_selected_nutrition_requires_current_identity_and_review_chronology(self):
        for evidence in (replace(self.nutrition, reviewed_identity=replace(self.identity, name='Old name')),
                         replace(self.nutrition, reviewed_at=NOW - timedelta(days=4))):
            with self.assertRaises(ValueError):
                replace(self.snapshot, nutrition=(evidence,))
        snapshot = replace(self.snapshot, nutrition=(replace(self.nutrition, state='ingredient_changed'),))
        result = evaluate_trial(self.targets(snapshot), self.meals(snapshot))
        self.assertIn('nutrition_missing', self.codes(result))

    def test_policy_and_review_owner_revision_cutoff_checks(self):
        snapshot = self.targets()
        for evidence in (replace(snapshot.targets, revision=2),
                         replace(snapshot.targets, updated_at=NOW + timedelta(seconds=1))):
            with self.assertRaises(ValueError):
                replace(snapshot, targets=evidence)
        with self.assertRaises(ValueError):
            replace(self.snapshot, targets=snapshot.targets)
        snapshot = self.profile()
        foreign = replace(snapshot.reviews[0], review=replace(snapshot.reviews[0].review, reviewer_owner_id='foreign'))
        with self.assertRaises(ValueError):
            replace(snapshot, reviews=(foreign,))

    def test_private_foreign_recipe_and_wrong_product_mapping_are_rejected(self):
        with self.assertRaises(ValueError):
            replace(self.snapshot, recipes=(PlannerRecipeEvidence(replace(self.recipe, owner_id='foreign'), 1),))
        with self.assertRaises(ValueError):
            replace(self.snapshot, request=replace(self.snapshot.request, product_choices=()))
        with self.assertRaises(ValueError):
            replace(self.price, observation=replace(self.price.observation, package_contents=Quantity.from_amount('rice', 1, 'g')))

    def test_combined_trials_subtract_stock_once_and_share_whole_package(self):
        snapshot = replace(self.snapshot, pantry=PantryProjection((Quantity.from_amount('rice', 100, 'g'),), ()))
        result = evaluate_trial(snapshot, self.meals())
        self.assertTrue(result.admissible)
        line = result.shopping.lines[0]
        self.assertEqual(line.missing.ticks, 100000)
        self.assertEqual(line.estimate.purchase.package_count, 1)
        self.assertEqual(line.estimate.purchase.surplus.ticks, 400000)
        self.assertEqual(result.shopping.total, Money(300))
        self.assertEqual(result.nutrition[-1].summary.total.energy_kcal, 200)

    def test_fully_covered_meal_needs_no_package_or_price(self):
        snapshot = replace(self.snapshot, products=(), pantry=PantryProjection((Quantity.from_amount('rice', 200, 'g'),), ()))
        result = evaluate_trial(snapshot, self.meals())
        self.assertTrue(result.admissible)
        self.assertEqual(result.shopping.total, Money(0))
        self.assertEqual(result.nutrition[-1].summary.total.energy_kcal, 200)

    def test_empty_prefix_is_zero_purchase_without_fake_nutrition_intake(self):
        result = evaluate_trial(self.targets(), ())
        self.assertTrue(result.admissible)
        self.assertEqual(result.shopping.total, Money(0))
        self.assertFalse(result.nutrition[-1].closed)
        self.assertEqual(result.nutrition[-1].summary.contributions, ())

    def test_global_unmapped_stock_blocks_even_empty_prefix(self):
        snapshot = replace(self.snapshot, pantry=PantryProjection((), (PantrySnapshot(1, 'Unknown', 1.0, 'bag'),)))
        result = evaluate_trial(snapshot, ())
        self.assertTrue(result.blocked_inputs)
        self.assertFalse(result.admissible)
        self.assertIsNone(result.shopping.total)
        self.assertIn('pantry_unmapped', self.codes(result))

    def test_budget_repeat_cap_and_missing_product_are_reported(self):
        snapshot = replace(self.snapshot, request=replace(self.snapshot.request, budget=Money(299), repeat_cap=1))
        result = evaluate_trial(snapshot, self.meals())
        self.assertEqual(self.codes(result), {'budget_exceeded', 'repeat_cap'})
        result = evaluate_trial(replace(self.snapshot, products=()), self.meals())
        self.assertIn('product_missing', self.codes(result))
        self.assertIsNone(result.shopping.total)

    def test_unknown_ambiguous_stale_expired_and_future_quotes_are_not_free(self):
        for state in ('unknown', 'ambiguous', 'stale', 'expired', 'future'):
            observation = self.price.observation
            if state in ('unknown', 'ambiguous'):
                price = replace(self.price, state=state, observation=None, observation_stored_at=None)
            else:
                if state == 'stale':
                    observation = replace(observation, observed_at=NOW - timedelta(days=10))
                elif state == 'expired':
                    observation = replace(observation, valid_until=NOW)
                else:
                    observation = replace(observation, observed_at=NOW + timedelta(days=1), recorded_at=NOW + timedelta(days=1))
                price = replace(self.price, state=state, observation=observation)
            snapshot = replace(self.snapshot, products=(price,))
            result = evaluate_trial(snapshot, self.meals())
            self.assertIn('price_' + state, self.codes(result))
            self.assertEqual(result.shopping.known_subtotal, Money(0))
            self.assertIsNone(result.shopping.total)

    def test_estimated_quote_policy_is_explicit_and_preserves_status(self):
        price = replace(self.price, observation=replace(self.price.observation, status='estimated'))
        snapshot = replace(self.snapshot, products=(price,))
        result = evaluate_trial(snapshot, self.meals())
        self.assertIn('estimated_price_disallowed', self.codes(result))
        self.assertIsNone(result.shopping.total)
        snapshot = replace(snapshot, request=replace(snapshot.request, allow_estimated_prices=True))
        result = evaluate_trial(snapshot, self.meals())
        self.assertTrue(result.admissible)
        self.assertTrue(result.shopping.contains_estimated_prices)

    def test_dimension_conflicts_do_not_guess_stock_or_package_conversion(self):
        snapshot = replace(self.snapshot, pantry=PantryProjection((Quantity.from_amount('rice', 10, 'ml'),), ()))
        result = evaluate_trial(snapshot, self.meals())
        self.assertIn('dimension_conflict', self.codes(result))
        self.assertIsNone(result.shopping.total)
        product = replace(self.product, contents=Quantity.from_amount('rice', 500, 'ml'))
        price = replace(self.price, product=product, observation=replace(self.price.observation, package_contents=product.contents))
        result = evaluate_trial(replace(self.snapshot, products=(price,)), self.meals())
        self.assertIn('dimension_conflict', self.codes(result))

    def test_fractional_ticks_can_fail_prefix_and_resolve_in_combined_trial(self):
        recipe = fixtures.rice_recipe(servings=2, amount=1, unit='mg')
        snapshot = replace(self.snapshot, recipes=(PlannerRecipeEvidence(recipe, 1),))
        partial = evaluate_trial(snapshot, self.meals(count=1))
        self.assertIn('quantity_precision', self.codes(partial))
        self.assertIsNone(partial.shopping)
        self.assertTrue(evaluate_trial(snapshot, self.meals()).admissible)

    def test_weekly_lower_bound_waits_for_period_closure_and_upper_never_waits(self):
        snapshot = self.targets(targets=(NutrientTarget('protein_g', 3),))
        partial = evaluate_trial(snapshot, self.meals(count=1))
        complete = evaluate_trial(snapshot, self.meals())
        self.assertNotIn('lower_bound_unmet', self.codes(partial))
        self.assertIn('lower_bound_unmet', self.codes(complete))
        snapshot = self.targets(targets=(NutrientTarget('protein_g', upper=0),))
        self.assertIn('upper_bound_exceeded', self.codes(evaluate_trial(snapshot, self.meals(count=1))))

    def test_daily_lower_bound_closes_at_last_requested_slot_without_week_scaling(self):
        slots = (self.snapshot.request.slots[0], replace(self.snapshot.request.slots[1], day=0, slot='snack'))
        snapshot = self.targets(replace(self.snapshot, request=replace(self.snapshot.request, slots=slots)), period='daily')
        partial = evaluate_trial(snapshot, self.meals(snapshot, count=1))
        complete = evaluate_trial(snapshot, self.meals(snapshot))
        self.assertNotIn('lower_bound_unmet', self.codes(partial))
        self.assertTrue(complete.admissible)
        self.assertEqual([scope.day for scope in complete.nutrition], [0, None])

    def test_only_constrained_missing_nutrients_block_trials(self):
        self.assertTrue(evaluate_trial(self.targets(), self.meals()).admissible)
        snapshot = self.targets(targets=(NutrientTarget('fat_g', upper=10),))
        result = evaluate_trial(snapshot, self.meals())
        self.assertIn('nutrition_missing', self.codes(result))
        self.assertNotIn('upper_bound_exceeded', self.codes(result))
        self.assertIsNone(result.nutrition[-1].summary.total.fat_g)

    def test_exclusions_and_partial_soft_coverage_cannot_be_overridden(self):
        snapshot = self.profile(excluded=('rice',), reviewed=False)
        result = evaluate_trial(snapshot, self.meals())
        self.assertIn('excluded_ingredient', self.codes(result))
        self.assertIn('ingredient_coverage_unresolved', self.codes(result))
        snapshot = self.profile(excluded=(), preferences=(IngredientPreference('rice', 'prefer'),), reviewed=False)
        self.assertIn('ingredient_coverage_unresolved', self.codes(evaluate_trial(snapshot, self.meals())))
        snapshot = self.profile(excluded=(), reviewed=False)
        self.assertTrue(evaluate_trial(snapshot, self.meals()).admissible)

    def test_reviewed_soft_signals_and_stale_reviews_remain_separate(self):
        snapshot = self.profile(preferences=(IngredientPreference('rice', 'prefer'),))
        result = evaluate_trial(snapshot, self.meals())
        self.assertTrue(result.admissible)
        self.assertEqual(result.dietary[0].matched_preferred_ids, ('rice',))
        review = replace(snapshot.reviews[0], review=replace(snapshot.reviews[0].review, recipe_revision=2))
        result = evaluate_trial(replace(snapshot, reviews=(review,)), self.meals())
        self.assertIn('ingredient_coverage_unresolved', self.codes(result))

    def test_trial_requires_locks_exact_candidates_unique_slots_and_tuple_inputs(self):
        slots = (self.snapshot.request.slots[0], replace(self.snapshot.request.slots[1], locked=self.ref))
        snapshot = replace(self.snapshot, request=replace(self.snapshot.request, slots=slots))
        with self.assertRaises(ValueError):
            evaluate_trial(snapshot, self.meals(count=1))
        self.assertTrue(evaluate_trial(snapshot, (self.meals()[1],)).admissible)
        for meals in (list(self.meals()), self.meals() * 2, (PlannerTrialMeal(6, 'snack', self.ref),),
                      (PlannerTrialMeal(0, 'dinner', replace(self.ref, revision=9)),)):
            with self.assertRaises(ValueError):
                evaluate_trial(self.snapshot, meals)

    def test_all_locked_lower_bounds_are_checked_without_replanning(self):
        slots = tuple(replace(slot, locked=self.ref) for slot in self.snapshot.request.slots)
        snapshot = self.targets(replace(self.snapshot, request=replace(self.snapshot.request, slots=slots)),
            targets=(NutrientTarget('protein_g', 3),))
        self.assertIn('lower_bound_unmet', self.codes(evaluate_trial(snapshot, self.meals())))

    def test_trials_are_order_independent_and_do_not_mutate_snapshot(self):
        before = self.snapshot.fingerprint
        first = evaluate_trial(self.snapshot, self.meals())
        second = evaluate_trial(self.snapshot, tuple(reversed(self.meals())))
        self.assertEqual(first, second)
        self.assertEqual(self.snapshot.fingerprint, before)
        self.assertIsInstance(first.nutrition[-1].summary.total.protein_g, Fraction)

    def test_storage_chronology_rejects_quotes_or_packages_before_registration(self):
        for evidence in (replace(self.price, product_stored_at=NOW - timedelta(days=6)),
                         replace(self.price, observation_stored_at=NOW - timedelta(days=5))):
            with self.assertRaises(ValueError):
                replace(self.snapshot, products=(evidence,))

    def test_known_over_budget_subtotal_is_reported_even_with_an_unknown_total(self):
        recipe = replace(self.recipe, ingredients=(*self.recipe.ingredients,
            RecipeIngredient(Quantity.from_amount('beans', 400, 'g'))))
        snapshot = replace(self.snapshot, recipes=(PlannerRecipeEvidence(recipe, 1),),
            ingredients=(self.identity, IngredientIdentitySnapshot('beans', 'Beans', 'cooked')),
            request=replace(self.snapshot.request, budget=Money(299)))
        result = evaluate_trial(snapshot, self.meals())
        self.assertEqual(result.shopping.known_subtotal, Money(300))
        self.assertIsNone(result.shopping.total)
        self.assertIn('budget_exceeded', self.codes(result))
        self.assertIn('product_missing', self.codes(result))

    def test_malformed_unmapped_identity_and_oversized_legacy_amount_are_rejected(self):
        for rows in ((PantrySnapshot('bad-id', 'Unknown', 1.0, 'bag'), PantrySnapshot(1, 'Other', 1.0, 'bag')),
                     (PantrySnapshot(1, 'Unknown', 2**10000, 'bag'),)):
            with self.assertRaises(ValueError):
                replace(self.snapshot, pantry=PantryProjection((), rows))
