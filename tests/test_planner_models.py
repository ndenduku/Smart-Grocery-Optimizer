"""Planner contract checks only; no planner execution, database, or live clock."""
from dataclasses import FrozenInstanceError, replace
from datetime import date, datetime, timedelta, timezone
from decimal import localcontext
from fractions import Fraction
import unittest
from unittest.mock import patch

from planner_models import (ALGORITHM_VERSION, PlannerAudit, PlannerIssue, PlannerPolicyRef,
    PlannerProductChoice, PlannerRankKey, PlannerRecipeRef, PlannerRejection, PlannerRequest,
    PlannerResult, PlannerSelection, PlannerSlot)
from products import Money


class PlannerModelTests(unittest.TestCase):
    def setUp(self):
        guard = patch('sqlite3.connect', side_effect=AssertionError('Planner contracts must not open a database'))
        guard.start()
        self.addCleanup(guard.stop)
        self.a = PlannerRecipeRef('recipe-a', 1)
        self.b = PlannerRecipeRef('recipe-b', 2)
        self.slot = PlannerSlot(0, 'dinner', '1.5', (self.b, self.a))
        self.request = PlannerRequest('owner', date(2026, 11, 23), (self.slot,), 'store', Money(300),
            datetime(2026, 11, 26, 12, tzinfo=timezone.utc), timedelta(days=7), False)
        self.issue = PlannerIssue('budget_exceeded', 'Synthetic trial exceeds entered budget.')

    def selection(self, **changes):
        return replace(PlannerSelection(0, 'dinner', self.a, '1.5', False,
                                        PlannerRankKey(100, 0, 0, self.a.recipe_id)), **changes)

    def result(self, **changes):
        return replace(PlannerResult(self.request, 'a' * 64, 'feasible', (self.selection(),),
                                    Money(100), Money(100), audit=PlannerAudit(True)), **changes)

    def test_exact_servings_ordering_and_explicit_empty_candidates(self):
        self.assertEqual(self.slot.servings, Fraction(3, 2))
        self.assertEqual(self.slot.candidates, (self.a, self.b))
        request = replace(self.request, slots=(replace(self.slot, day=6), replace(self.slot, slot='breakfast')))
        self.assertEqual([(slot.day, slot.slot) for slot in request.slots], [(0, 'breakfast'), (6, 'dinner')])
        empty = replace(self.slot, candidates=())
        self.assertEqual(replace(self.request, slots=(empty,)).slots[0].candidates, ())

    def test_slot_rejects_invalid_day_name_servings_and_mutable_candidates(self):
        for changes in ({'day': True}, {'day': -1}, {'day': 7}, {'slot': 'brunch'}, {'servings': 0},
                        {'servings': 1.5}, {'servings': 'NaN'}, {'candidates': [self.a]}, {'candidates': ('recipe-a',)}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(self.slot, **changes)

    def test_duplicate_candidate_ids_and_lock_revision_mismatch_are_rejected(self):
        for changes in ({'candidates': (self.a, self.a)}, {'candidates': (self.a, replace(self.a, revision=2))},
                        {'locked': PlannerRecipeRef('missing', 1)}, {'locked': replace(self.a, revision=2)}, {'locked': 'recipe-a'}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(self.slot, **changes)
        self.assertEqual(replace(self.slot, locked=self.a).locked, self.a)

    def test_recipe_and_policy_refs_validate_ids_and_positive_integer_revisions(self):
        for revision in (True, 0, -1, '1', 1.5):
            with self.assertRaises(ValueError):
                PlannerRecipeRef('recipe', revision)
            with self.assertRaises(ValueError):
                PlannerPolicyRef('policy', 'owner', revision)
        with self.assertRaises(ValueError):
            PlannerRecipeRef('', 1)
        with self.assertRaises(ValueError):
            PlannerPolicyRef('id', '', 1)
        self.assertEqual(PlannerRecipeRef(' ID ', 1).recipe_id, 'ID')

    def test_request_requires_monday_unique_slots_and_immutable_collections(self):
        for changes in ({'week_start': date(2026, 11, 24)}, {'week_start': '2026-11-23'},
                        {'week_start': self.request.as_of}, {'slots': ()}, {'slots': [self.slot]},
                        {'slots': (self.slot, self.slot)}, {'owner_id': ''}, {'store_id': None}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(self.request, **changes)

    def test_recipe_revision_must_agree_across_slots(self):
        other = replace(self.slot, day=1, candidates=(replace(self.a, revision=9),))
        with self.assertRaises(ValueError):
            replace(self.request, slots=(self.slot, other))

    def test_slot_and_request_candidate_limits_do_not_truncate(self):
        refs = tuple(PlannerRecipeRef(f'recipe-{index:03}', 1) for index in range(101))
        with self.assertRaises(ValueError):
            replace(self.slot, candidates=refs)
        one = replace(self.slot, candidates=refs[:100])
        self.assertEqual(len(replace(self.request, slots=(one,)).slots[0].candidates), 100)
        with self.assertRaises(ValueError):
            replace(self.request, slots=(one, replace(self.slot, day=1, candidates=refs[100:])))

    def test_all_28_positions_are_accepted(self):
        from meal_plans import MEAL_SLOTS
        slots = tuple(replace(self.slot, day=day, slot=name) for day in range(7) for name in MEAL_SLOTS)
        self.assertEqual(len(replace(self.request, slots=slots).slots), 28)

    def test_budget_price_policy_and_algorithm_are_explicit_and_exact(self):
        for changes in ({'budget': 100}, {'budget': None}, {'allow_estimated_prices': 1},
                        {'allow_estimated_prices': None}, {'max_price_age': -timedelta(seconds=1)},
                        {'max_price_age': 7}, {'algorithm_version': 'other'}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(self.request, **changes)
        self.assertEqual(replace(self.request, budget=Money(0), max_price_age=timedelta(0)).budget.amount_cents, 0)
        self.assertEqual(self.request.algorithm_version, ALGORITHM_VERSION)
        for amount in (-1, True, 1.5):
            with self.assertRaises(ValueError):
                Money(amount)
        with self.assertRaises(ValueError):
            Money(100, 'EUR')

    def test_aware_cutoff_normalizes_to_utc_without_reading_clock(self):
        offset = timezone(timedelta(hours=-8))
        local = self.request.as_of.astimezone(offset)
        self.assertEqual(replace(self.request, as_of=local).as_of, self.request.as_of)
        self.assertIs(replace(self.request, as_of=local).as_of.tzinfo, timezone.utc)
        with self.assertRaises(ValueError):
            replace(self.request, as_of=local.replace(tzinfo=None))

    def test_selected_policies_require_matching_owner_and_explicit_revision(self):
        ref = PlannerPolicyRef('targets', 'owner', 3)
        request = replace(self.request, targets=ref, profile=replace(ref, id='profile'))
        self.assertEqual(request.targets.revision, 3)
        self.assertIsNone(self.request.targets)
        for field in ('targets', 'profile'):
            with self.assertRaises(ValueError):
                replace(self.request, **{field: replace(ref, owner_id='another')})
            with self.assertRaises(ValueError):
                replace(self.request, **{field: 'id'})

    def test_product_choices_are_unique_sorted_and_immutable(self):
        a, b = PlannerProductChoice('a', 'pkg-a'), PlannerProductChoice('b', 'pkg-b')
        self.assertEqual(replace(self.request, product_choices=(b, a)).product_choices, (a, b))
        for choices in ([a], (a, a), (a, replace(b, product_id='pkg-a')), (a, replace(b, ingredient_id='a'))):
            with self.assertRaises(ValueError):
                replace(self.request, product_choices=choices)
        with self.assertRaises(ValueError):
            PlannerProductChoice('ingredient', '')

    def test_repeat_cap_is_explicit_but_conflicting_locks_remain_reportable(self):
        for cap in (True, 0, -1, '2'):
            with self.assertRaises(ValueError):
                replace(self.request, repeat_cap=cap)
        locked = replace(self.slot, locked=self.a)
        request = replace(self.request, slots=(locked, replace(locked, day=1)), repeat_cap=1)
        selections = (self.selection(locked=True, rank=None), self.selection(day=1, locked=True, rank=None))
        result = PlannerResult(request, 'b' * 64, 'incomplete', selections, Money(100), Money(100),
            audit=PlannerAudit(False, (PlannerIssue('repeat_cap', 'Locked meals exceed cap.'),)))
        self.assertEqual(result.unfilled_slots, ())
        with self.assertRaises(ValueError):
            replace(result, status='feasible', audit=PlannerAudit(True))

    def test_rank_key_preserves_defined_cost_preference_and_id_order(self):
        keys = (PlannerRankKey(100, 1, 99, 'a'), PlannerRankKey(100, 0, 1, 'b'),
                PlannerRankKey(100, 0, 2, 'c'), PlannerRankKey(99, 9, 0, 'd'))
        self.assertEqual([key.recipe_id for key in sorted(keys, key=lambda item: item.key)], ['d', 'c', 'b', 'a'])
        self.assertLess(PlannerRankKey(0, 0, 0, 'a').key, PlannerRankKey(0, 0, 0, 'b').key)
        for changes in ({'additional_purchase_cents': -1}, {'avoided_match_count': True}, {'preferred_match_count': -1}):
            with self.assertRaises(ValueError):
                replace(keys[0], **changes)

    def test_selections_keep_lock_and_rank_responsibilities_separate(self):
        for changes in ({'locked': 1}, {'rank': None}, {'rank': PlannerRankKey(1, 0, 0, 'wrong')},
                        {'locked': True}, {'recipe': 'a'}, {'servings': 0}):
            with self.assertRaises(ValueError):
                self.selection(**changes)
        self.assertTrue(self.selection(locked=True, rank=None).locked)

    def test_issue_rejection_and_audit_require_explanations(self):
        for code in ('unsupported', [], None):
            with self.assertRaises(ValueError):
                PlannerIssue(code, 'Detail')
        with self.assertRaises(ValueError):
            PlannerIssue('budget_exceeded', '')
        for passed, issues in ((True, (self.issue,)), (False, ()), (1, ())):
            with self.assertRaises(ValueError):
                PlannerAudit(passed, issues)
        with self.assertRaises(ValueError):
            PlannerRejection(0, 'dinner', self.a, ())

    def test_feasible_result_requires_complete_costed_audited_structure(self):
        result = self.result()
        self.assertEqual(result.unfilled_slots, ())
        for changes in ({'selections': ()}, {'audit': None}, {'audit': PlannerAudit(False, (self.issue,))},
                        {'issues': (self.issue,)}, {'total': None}, {'total': Money(101)},
                        {'known_subtotal': Money(301), 'total': Money(301)}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(result, **changes)

    def test_incomplete_results_derive_unfilled_slots_and_require_reasons(self):
        rejection = PlannerRejection(0, 'dinner', self.a, (self.issue,))
        result = PlannerResult(self.request, '0' * 64, 'incomplete', (), Money(0), Money(0), (rejection,))
        self.assertEqual(result.unfilled_slots, (self.slot,))
        with self.assertRaises(ValueError):
            replace(result, rejections=())
        with self.assertRaises(ValueError):
            replace(result, selections=(self.selection(),))

    def test_blocked_results_keep_unknown_total_and_explain_missing_data(self):
        issue = PlannerIssue('pantry_unmapped', 'Review local inventory first.')
        result = PlannerResult(self.request, '0' * 64, 'blocked_inputs', (), Money(0), None, issues=(issue,))
        self.assertIsNone(result.total)
        for changes in ({'issues': ()}, {'total': Money(0)}, {'audit': PlannerAudit(True)}):
            with self.assertRaises(ValueError):
                replace(result, **changes)

    def test_partial_result_cannot_claim_a_passed_final_audit(self):
        with self.assertRaises(ValueError):
            PlannerResult(self.request, 'a' * 64, 'incomplete', (), Money(0), Money(0),
                          issues=(self.issue,), audit=PlannerAudit(True))

    def test_result_selections_and_rejections_must_match_request(self):
        result = self.result()
        for selection in (self.selection(day=1), self.selection(servings=2), self.selection(recipe=replace(self.a, revision=9))):
            with self.assertRaises(ValueError):
                replace(result, selections=(selection,))
        with self.assertRaises(ValueError):
            replace(result, selections=result.selections * 2)
        with self.assertRaises(ValueError):
            replace(result, rejections=(PlannerRejection(1, 'dinner', self.a, (self.issue,)),))

    def test_result_locks_cannot_be_dropped_changed_or_marked_unlocked(self):
        request = replace(self.request, slots=(replace(self.slot, locked=self.a),))
        locked = self.selection(locked=True, rank=None)
        result = replace(self.result(), request=request, selections=(locked,))
        for selections in ((), (self.selection(),), (replace(locked, recipe=self.b),)):
            with self.assertRaises(ValueError):
                replace(result, selections=selections)

    def test_fingerprint_and_result_collections_validate_without_claiming_hash_generation(self):
        for changes in ({'input_fingerprint': 'A' * 64}, {'input_fingerprint': 'not-a-hash'},
                        {'status': 'infeasible'}, {'selections': [self.selection()]}, {'issues': []},
                        {'audit': True}, {'known_subtotal': 0}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.result(**changes)

    def test_models_are_frozen_and_arithmetic_ignores_decimal_context(self):
        with localcontext() as context:
            context.prec = 2
            slot = replace(self.slot, servings='1.23456789')
        self.assertEqual(slot.servings, Fraction(123456789, 100000000))
        result = self.result()
        for obj, field, value in ((self.request, 'budget', Money(1)), (self.slot, 'locked', self.a),
                                  (self.a, 'revision', 9), (result, 'status', 'other')):
            with self.assertRaises(FrozenInstanceError):
                setattr(obj, field, value)
