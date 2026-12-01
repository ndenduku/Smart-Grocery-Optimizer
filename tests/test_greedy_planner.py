"""Deterministic synthetic planning and independent full-plan audit, without I/O."""
from dataclasses import replace
from fractions import Fraction
import unittest
from unittest.mock import patch

import greedy_planner
from dietary import DietaryProfile, IngredientIdentitySnapshot, IngredientPreference, RecipeIngredientReview
from greedy_planner import run_greedy_plan
from ingredients import PantryProjection, PantrySnapshot
from meal_plans import MEAL_SLOTS
from nutrition_targets import NutrientTarget
from planner_audit import audit_plan
from planner_models import PlannerPolicyRef, PlannerRankKey, PlannerRecipeRef, PlannerSelection, PlannerSlot
from planner_snapshot import PlannerPolicyEvidence, PlannerPriceEvidence, PlannerRecipeEvidence, PlannerReviewEvidence
from planner_trials import evaluate_trial
from products import Money
from quantities import Quantity
from recipes import RecipeIngredient
import test_planner_trials as trials


class GreedyPlannerTests(unittest.TestCase):
    setUp = trials.PlannerTrialTests.setUp
    targets = trials.PlannerTrialTests.targets
    profile = trials.PlannerTrialTests.profile

    def selection(self, snapshot, slot, recipe=None):
        recipe = recipe or slot.locked or slot.candidates[0]
        return PlannerSelection(slot.day, slot.slot, recipe, slot.servings, slot.locked is not None,
            None if slot.locked is not None else PlannerRankKey(0, 0, 0, recipe.recipe_id))

    def audit(self, snapshot, recipe=None):
        return audit_plan(snapshot, tuple(self.selection(snapshot, slot, recipe) for slot in snapshot.request.slots))

    def codes(self, report):
        return {item.code for item in report.issues}

    def two_recipes(self, *, rice_price=300, bean_price=300):
        bean = replace(self.recipe, id='beans-recipe', name='Synthetic beans', ingredients=(
            RecipeIngredient(Quantity.from_amount('beans', 400, 'g')),))
        ref = PlannerRecipeRef(bean.id, 1)
        identity = IngredientIdentitySnapshot('beans', 'Beans', 'cooked')
        product = replace(self.product, id='beans-package', name='Synthetic beans package',
            contents=Quantity.from_amount('beans', 500, 'g'))
        quote = replace(self.price.observation, id='beans-quote', product_id=product.id,
            package_contents=product.contents, price=Money(bean_price))
        price = PlannerPriceEvidence(product, self.price.product_stored_at, 'fresh', quote, self.price.observation_stored_at)
        rice = replace(self.price, observation=replace(self.price.observation, price=Money(rice_price)))
        slots = tuple(replace(slot, candidates=(self.ref, ref)) for slot in self.snapshot.request.slots)
        from planner_models import PlannerProductChoice
        request = replace(self.snapshot.request, slots=slots, product_choices=(
            *self.snapshot.request.product_choices, PlannerProductChoice('beans', product.id)))
        return replace(self.snapshot, request=request, recipes=(*self.snapshot.recipes, PlannerRecipeEvidence(bean, 1)),
                       ingredients=(*self.snapshot.ingredients, identity), products=(rice, price))

    def with_preferences(self, snapshot, preferences):
        profile = DietaryProfile('profile', 'test-owner', 'Explicit preferences', (), tuple(preferences))
        catalog = {item.ingredient_id: item for item in snapshot.ingredients}
        reviews = tuple(PlannerReviewEvidence(RecipeIngredientReview(record.recipe.id, record.revision, profile.owner_id,
            tuple(catalog[identity] for identity in sorted({line.quantity.ingredient_id for line in record.recipe.ingredients})),
            True, 'Explicit listed ingredient coverage'), 1, trials.NOW) for record in snapshot.recipes)
        return replace(snapshot, request=replace(snapshot.request, profile=PlannerPolicyRef(profile.id, profile.owner_id, 1)),
            profile=PlannerPolicyEvidence(profile, 1, trials.NOW), reviews=reviews)

    def test_simple_plan_is_completed_audited_and_reproducible(self):
        before = self.snapshot.fingerprint
        run = run_greedy_plan(self.snapshot)
        self.assertEqual(run.result.status, 'feasible')
        self.assertEqual(run.result.total, Money(300))
        self.assertTrue(run.final_audit.audit.passed)
        self.assertEqual(run.result.input_fingerprint, before)
        self.assertEqual(run.result.unfilled_slots, ())
        self.assertEqual([item.rank.additional_purchase_cents for item in run.result.selections], [300, 0])
        self.assertEqual(run, run_greedy_plan(self.snapshot))
        self.assertEqual(self.snapshot.fingerprint, before)

    def test_package_cost_and_pantry_are_shared_in_loop_and_audit(self):
        snapshot = replace(self.snapshot, pantry=PantryProjection((Quantity.from_amount('rice', 100, 'g'),), ()))
        run = run_greedy_plan(snapshot)
        self.assertEqual([item.rank.additional_purchase_cents for item in run.result.selections], [0, 300])
        self.assertEqual(run.final_audit.purchases[0].purchase.package_count, 1)
        self.assertEqual(run.final_audit.purchases[0].purchase.surplus.ticks, 400000)
        self.assertEqual(run.final_audit.nutrition[-1].summary.total.energy_kcal, 200)

    def test_lowest_incremental_cost_precedes_recipe_id(self):
        snapshot = self.two_recipes(rice_price=100, bean_price=300)
        run = run_greedy_plan(snapshot)
        self.assertEqual(run.result.selections[0].recipe.recipe_id, self.recipe.id)
        self.assertEqual(run.result.total, Money(100))
        self.assertEqual([rank.additional_purchase_cents for rank in run.steps[0].admissible_ranks], [100, 300])

    def test_exact_cost_ties_use_case_sensitive_recipe_id(self):
        run = run_greedy_plan(self.two_recipes())
        self.assertEqual(run.result.selections[0].recipe.recipe_id, 'beans-recipe')

    def test_preferred_and_avoided_matches_break_ties_but_never_cost(self):
        choices = (IngredientPreference('rice', 'prefer'), IngredientPreference('beans', 'avoid'))
        snapshot = self.with_preferences(self.two_recipes(), choices)
        run = run_greedy_plan(snapshot)
        self.assertEqual(run.result.selections[0].recipe.recipe_id, self.recipe.id)
        self.assertEqual(run.result.selections[0].rank.preferred_match_count, 1)
        snapshot = self.with_preferences(self.two_recipes(rice_price=301), choices)
        self.assertEqual(run_greedy_plan(snapshot).result.selections[0].recipe.recipe_id, 'beans-recipe')

    def test_later_locked_meal_is_included_before_first_free_choice(self):
        snapshot = self.two_recipes(rice_price=100, bean_price=300)
        beans = next(item for item in snapshot.request.slots[1].candidates if item.recipe_id == 'beans-recipe')
        slots = (snapshot.request.slots[0], replace(snapshot.request.slots[1], locked=beans))
        snapshot = replace(snapshot, request=replace(snapshot.request, slots=slots, budget=Money(300)))
        run = run_greedy_plan(snapshot)
        self.assertEqual(run.result.status, 'feasible')
        self.assertTrue(all(item.recipe == beans for item in run.result.selections))
        self.assertTrue(run.result.selections[1].locked)
        self.assertEqual(run.result.selections[0].rank.additional_purchase_cents, 0)

    def test_all_locked_success_has_no_greedy_steps_but_has_final_audit(self):
        slots = tuple(replace(slot, locked=self.ref) for slot in self.snapshot.request.slots)
        snapshot = replace(self.snapshot, request=replace(self.snapshot.request, slots=slots))
        run = run_greedy_plan(snapshot)
        self.assertEqual(run.steps, ())
        self.assertEqual(run.result.status, 'feasible')
        self.assertTrue(all(item.locked for item in run.result.selections))

    def test_conflicting_locks_return_incomplete_without_unlocking(self):
        slots = tuple(replace(slot, locked=self.ref) for slot in self.snapshot.request.slots)
        snapshot = replace(self.snapshot, request=replace(self.snapshot.request, slots=slots, repeat_cap=1))
        run = run_greedy_plan(snapshot)
        self.assertEqual(run.result.status, 'incomplete')
        self.assertEqual(len(run.result.selections), 2)
        self.assertIn('repeat_cap', self.codes(run.result))
        self.assertFalse(run.final_audit.audit.passed)

    def test_locked_purchase_over_budget_fails_before_filling_free_slots(self):
        slots = (self.snapshot.request.slots[0], replace(self.snapshot.request.slots[1], locked=self.ref))
        snapshot = replace(self.snapshot, request=replace(self.snapshot.request, slots=slots, budget=Money(100)))
        run = run_greedy_plan(snapshot)
        self.assertEqual(run.result.status, 'incomplete')
        self.assertEqual(len(run.result.selections), 1)
        self.assertTrue(run.result.selections[0].locked)
        self.assertEqual(run.steps, ())
        self.assertIn('locked_assignment_invalid', self.codes(run.result))

    def test_missing_global_inventory_blocks_and_preserves_locks(self):
        slots = (replace(self.snapshot.request.slots[0], locked=self.ref), self.snapshot.request.slots[1])
        snapshot = replace(self.snapshot, request=replace(self.snapshot.request, slots=slots),
            pantry=PantryProjection((), (PantrySnapshot(1, 'Unknown', 1.0, 'bag'),)))
        run = run_greedy_plan(snapshot)
        self.assertEqual(run.result.status, 'blocked_inputs')
        self.assertIsNone(run.result.total)
        self.assertEqual(len(run.result.selections), 1)
        self.assertIsNone(run.final_audit)

    def test_no_candidates_stops_at_requested_slot_with_explanation(self):
        slot = replace(self.snapshot.request.slots[1], candidates=())
        snapshot = replace(self.snapshot, request=replace(self.snapshot.request, slots=(self.snapshot.request.slots[0], slot)))
        run = run_greedy_plan(snapshot)
        self.assertEqual(run.result.status, 'incomplete')
        self.assertEqual(len(run.result.selections), 1)
        self.assertEqual(run.result.unfilled_slots, (slot,))
        self.assertIn('no_admissible_candidate', self.codes(run.result))
        self.assertIsNone(run.steps[-1].chosen)

    def test_repeat_cap_rejection_can_select_another_recipe(self):
        snapshot = self.two_recipes()
        snapshot = replace(snapshot, request=replace(snapshot.request, repeat_cap=1))
        run = run_greedy_plan(snapshot)
        self.assertEqual(run.result.status, 'feasible')
        self.assertEqual(len({item.recipe.recipe_id for item in run.result.selections}), 2)
        self.assertTrue(any('repeat_cap' in {issue.code for issue in rejection.issues} for rejection in run.result.rejections))

    def test_unknown_price_candidate_is_rejected_without_blocking_known_alternative(self):
        snapshot = self.two_recipes()
        products = tuple(replace(item, state='ambiguous', observation=None, observation_stored_at=None)
            if item.product.contents.ingredient_id == 'beans' else item for item in snapshot.products)
        run = run_greedy_plan(replace(snapshot, products=products))
        self.assertEqual(run.result.status, 'feasible')
        self.assertTrue(all(item.recipe.recipe_id == self.recipe.id for item in run.result.selections))
        self.assertTrue(any('price_ambiguous' in {issue.code for issue in rejection.issues} for rejection in run.result.rejections))

    def test_zero_purchase_plan_does_not_require_quotes(self):
        snapshot = replace(self.snapshot, products=(), pantry=PantryProjection((Quantity.from_amount('rice', 200, 'g'),), ()),
            request=replace(self.snapshot.request, budget=Money(0)))
        run = run_greedy_plan(snapshot)
        self.assertEqual(run.result.status, 'feasible')
        self.assertEqual(run.result.total, Money(0))
        self.assertEqual(run.final_audit.purchases, ())

    def test_weekly_lower_bound_is_not_prematurely_rejected_but_dead_end_is_explained(self):
        self.assertEqual(run_greedy_plan(self.targets()).result.status, 'feasible')
        snapshot = self.targets(targets=(NutrientTarget('protein_g', 3),))
        run = run_greedy_plan(snapshot)
        self.assertEqual(run.result.status, 'incomplete')
        self.assertEqual(len(run.result.selections), 1)
        self.assertTrue(any('lower_bound_unmet' in {issue.code for issue in rejection.issues} for rejection in run.result.rejections))

    def test_daily_target_closure_and_missing_constrained_nutrients(self):
        slots = (self.snapshot.request.slots[0], replace(self.snapshot.request.slots[1], day=0, slot='snack'))
        snapshot = replace(self.snapshot, request=replace(self.snapshot.request, slots=slots))
        self.assertEqual(run_greedy_plan(self.targets(snapshot, period='daily')).result.status, 'feasible')
        snapshot = self.targets(targets=(NutrientTarget('fat_g', upper=1),))
        run = run_greedy_plan(snapshot)
        self.assertEqual(run.result.status, 'incomplete')
        self.assertEqual(run.result.selections, ())
        self.assertIn('nutrition_missing', {issue.code for item in run.result.rejections for issue in item.issues})

    def test_exclusion_and_incomplete_soft_review_never_become_ranked_choices(self):
        for snapshot in (self.profile(excluded=('rice',), reviewed=False),
                         self.profile(excluded=(), preferences=(IngredientPreference('rice', 'prefer'),), reviewed=False)):
            run = run_greedy_plan(snapshot)
            self.assertEqual(run.result.status, 'incomplete')
            self.assertEqual(run.steps[0].admissible_ranks, ())
            self.assertEqual(run.result.selections, ())

    def test_known_greedy_dead_end_does_not_claim_general_infeasibility(self):
        snapshot = self.two_recipes(rice_price=100, bean_price=200)
        products = []
        for record in snapshot.products:
            amount = 100 if record.product.contents.ingredient_id == 'rice' else 200
            product = replace(record.product, contents=Quantity.from_amount(record.product.contents.ingredient_id, amount, 'g'))
            products.append(replace(record, product=product, observation=replace(record.observation, package_contents=product.contents)))
        first = snapshot.request.slots[0]
        beans = next(item for item in first.candidates if item.recipe_id == 'beans-recipe')
        slots = (first, replace(snapshot.request.slots[1], candidates=(beans,)))
        snapshot = replace(snapshot, products=tuple(products), request=replace(snapshot.request, slots=slots, budget=Money(200)))
        run = run_greedy_plan(snapshot)
        self.assertEqual(run.result.status, 'incomplete')
        self.assertEqual(run.result.selections[0].recipe.recipe_id, self.recipe.id)
        alternative = self.audit(snapshot, beans)
        self.assertTrue(alternative.audit.passed)
        self.assertEqual(alternative.total, Money(200))

    def test_input_order_cannot_change_plan_fingerprint_or_trace(self):
        snapshot = self.two_recipes()
        shuffled = replace(snapshot, products=tuple(reversed(snapshot.products)), recipes=tuple(reversed(snapshot.recipes)),
            request=replace(snapshot.request, slots=tuple(reversed(snapshot.request.slots))))
        self.assertEqual(run_greedy_plan(snapshot), run_greedy_plan(shuffled))

    def test_audit_runs_without_trial_evaluator_and_recalculates_cost(self):
        with patch('planner_trials.evaluate_trial', side_effect=AssertionError('Audit cannot call trials')):
            audited = self.audit(self.snapshot)
        self.assertTrue(audited.audit.passed)
        self.assertEqual(audited.total, Money(300))
        self.assertEqual(audited.purchases[0].purchase.package_count, 1)

    def test_independent_audit_catches_faulty_admissibility_cache(self):
        snapshot = replace(self.snapshot, request=replace(self.snapshot.request, budget=Money(1)))

        def faulty_trial(*args):
            return replace(evaluate_trial(*args), issues=())

        with patch.object(greedy_planner, 'evaluate_trial', faulty_trial):
            run = run_greedy_plan(snapshot)
        self.assertEqual(run.result.status, 'incomplete')
        self.assertFalse(run.result.audit.passed)
        self.assertIn('budget_exceeded', self.codes(run.result))

    def test_cost_disagreement_with_independent_audit_cannot_be_feasible(self):
        def wrong_cost(*args):
            trial = evaluate_trial(*args)
            return replace(trial, shopping=replace(trial.shopping, known_subtotal=Money(0), total=Money(0)))

        with patch.object(greedy_planner, 'evaluate_trial', wrong_cost):
            run = run_greedy_plan(self.snapshot)
        self.assertEqual(run.result.status, 'incomplete')
        self.assertIn('final_audit_failed', self.codes(run.result))
        self.assertEqual(run.result.total, Money(300))

    def test_audit_rejects_incomplete_wrong_revision_and_changed_locks(self):
        selections = tuple(self.selection(self.snapshot, slot) for slot in self.snapshot.request.slots)
        self.assertFalse(audit_plan(self.snapshot, selections[:1]).audit.passed)
        wrong = replace(selections[0], recipe=replace(self.ref, revision=9))
        self.assertFalse(audit_plan(self.snapshot, (wrong, selections[1])).audit.passed)
        slots = (replace(self.snapshot.request.slots[0], locked=self.ref), self.snapshot.request.slots[1])
        snapshot = replace(self.snapshot, request=replace(self.snapshot.request, slots=slots))
        self.assertIn('locked_assignment_invalid', self.codes(audit_plan(snapshot, selections).audit))

    def test_audit_rejects_missing_evidence_targets_exclusions_and_repeat_caps(self):
        snapshots = (
            (replace(self.snapshot, products=()), 'product_missing'),
            (self.targets(targets=(NutrientTarget('protein_g', 3),)), 'lower_bound_unmet'),
            (self.targets(targets=(NutrientTarget('protein_g', upper=1),)), 'upper_bound_exceeded'),
            (self.targets(targets=(NutrientTarget('fat_g', upper=1),)), 'nutrition_missing'),
            (self.profile(excluded=('rice',), reviewed=False), 'excluded_ingredient'),
            (replace(self.snapshot, request=replace(self.snapshot.request, repeat_cap=1)), 'repeat_cap'),
        )
        for snapshot, code in snapshots:
            with self.subTest(code=code):
                self.assertIn(code, self.codes(self.audit(snapshot).audit))

    def test_estimated_price_policy_is_enforced_again_by_final_audit(self):
        price = replace(self.price, observation=replace(self.price.observation, status='estimated'))
        snapshot = replace(self.snapshot, products=(price,))
        failed = self.audit(snapshot)
        self.assertIn('estimated_price_disallowed', self.codes(failed.audit))
        self.assertIsNone(failed.total)
        self.assertIsNone(failed.purchases[0].total)
        allowed = replace(snapshot, request=replace(snapshot.request, allow_estimated_prices=True))
        self.assertTrue(run_greedy_plan(allowed).final_audit.purchases[0].uses_estimated_price)

    def test_maximum_slot_count_has_one_trial_per_allowed_candidate(self):
        slots = tuple(PlannerSlot(day, name, 1, (self.ref,)) for day in range(7) for name in MEAL_SLOTS)
        snapshot = replace(self.snapshot, request=replace(self.snapshot.request, slots=slots, budget=Money(100000)))
        with patch.object(greedy_planner, 'evaluate_trial', wraps=evaluate_trial) as called:
            run = run_greedy_plan(snapshot)
        self.assertEqual(run.result.status, 'feasible')
        self.assertEqual(len(run.steps), 28)
        self.assertEqual(called.call_count, 29)

    def test_fractional_servings_are_preserved_and_audited_exactly(self):
        slots = tuple(replace(slot, servings='1.5') for slot in self.snapshot.request.slots)
        snapshot = replace(self.snapshot, request=replace(self.snapshot.request, slots=slots))
        run = run_greedy_plan(snapshot)
        self.assertEqual(run.result.status, 'feasible')
        self.assertTrue(all(item.servings == Fraction(3, 2) for item in run.result.selections))
        self.assertEqual(run.final_audit.nutrition[-1].summary.total.energy_kcal, 300)

    def test_invalid_public_api_types_are_rejected(self):
        with self.assertRaises(ValueError):
            run_greedy_plan(None)
        with self.assertRaises(ValueError):
            audit_plan(self.snapshot, [])
