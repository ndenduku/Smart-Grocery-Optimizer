"""Tiny exhaustive search correctness, limits and comparison semantics."""
from dataclasses import replace
from fractions import Fraction
import unittest
from unittest.mock import patch

from planner_benchmarks import benchmark_cases
from planner_comparisons import compare_case
from planner_reference import exhaustive_reference
from products import Money


class PlannerReferenceTests(unittest.TestCase):
    def setUp(self):
        guard = patch('sqlite3.connect', side_effect=AssertionError('Reference must not open databases'))
        guard.start()
        self.addCleanup(guard.stop)
        self.cases = {case.id: case for case in benchmark_cases()}

    def test_dead_end_finds_feasible_plan_without_comparing_prefix_cost(self):
        row = compare_case(self.cases['greedy-dead-end'])['stable']
        self.assertEqual(row['reference_status'], 'minimum_found')
        self.assertEqual(row['best_reference_total_cents'], 200)
        self.assertTrue(row['greedy_missed_feasible'])
        self.assertIsNone(row['feasible_cost_gap_cents'])
        self.assertEqual([item['recipe_id'] for item in row['reference_assignments']], ['beans-meal'] * 2)

    def test_cheaper_complete_assignment_is_measured(self):
        case = self.cases['greedy-dead-end']
        request = replace(case.snapshot.request, budget=Money(300))
        row = compare_case(replace(case, snapshot=replace(case.snapshot, request=request)))['stable']
        self.assertTrue(row['greedy_feasible'])
        self.assertEqual(row['feasible_cost_gap_cents'], 100)

    def test_limited_search_never_claims_minimum_or_general_infeasibility(self):
        case = self.cases['recipe-id-tie']
        result = exhaustive_reference(case.snapshot, max_combinations=1)
        self.assertEqual(result.status, 'limit_reached')
        self.assertEqual(result.examined_combinations, 1)
        self.assertEqual(result.total_combinations, 4)
        self.assertEqual(result.best_total, Money(300))
        row = compare_case(case, max_combinations=1)['stable']
        self.assertIsNone(row['feasible_cost_gap_cents'])
        self.assertIsNone(row['greedy_missed_feasible'])

    def test_locks_are_fixed_and_exact_limit_is_complete(self):
        result = exhaustive_reference(self.cases['all-locked'].snapshot, max_combinations=1)
        self.assertTrue(result.complete)
        self.assertEqual(result.total_combinations, 1)
        self.assertTrue(all(item.locked for item in result.assignments))
        failed = exhaustive_reference(self.cases['locked-over-budget'].snapshot)
        self.assertEqual(failed.status, 'no_feasible_assignment')
        self.assertIn('budget_exceeded', failed.rejection_codes)

    def test_unknown_evidence_is_not_certified_feasible(self):
        result = exhaustive_reference(self.cases['unknown-stock'].snapshot)
        self.assertIsNone(result.best_total)
        self.assertIn('pantry_unmapped', result.rejection_codes)

    def test_no_candidates_has_zero_assignments(self):
        snapshot = self.cases['shared-package'].snapshot
        slots = (replace(snapshot.request.slots[0], candidates=()), snapshot.request.slots[1])
        result = exhaustive_reference(replace(snapshot, request=replace(snapshot.request, slots=slots)))
        self.assertTrue(result.complete)
        self.assertEqual(result.examined_combinations, 0)
        self.assertEqual(result.status, 'no_feasible_assignment')

    def test_lexicographic_cost_ties_and_order_are_reproducible(self):
        snapshot = self.cases['recipe-id-tie'].snapshot
        result = exhaustive_reference(snapshot)
        self.assertEqual([item.recipe_id for item in result.assignments], ['beans-meal'] * 2)
        shuffled = replace(snapshot, recipes=tuple(reversed(snapshot.recipes)),
            request=replace(snapshot.request, slots=tuple(reversed(snapshot.request.slots))))
        self.assertEqual(result, exhaustive_reference(shuffled))

    def test_complete_assignment_can_resolve_prefix_precision_failure(self):
        snapshot = self.cases['sub-tick-precision'].snapshot
        slots = (*snapshot.request.slots, replace(snapshot.request.slots[0], day=2))
        result = exhaustive_reference(replace(snapshot, request=replace(snapshot.request, slots=slots)))
        self.assertEqual(result.status, 'minimum_found')
        self.assertEqual(result.best_total, Money(300))
        self.assertTrue(all(item.servings == Fraction(1, 3) for item in result.assignments))

    def test_all_fixtures_keep_input_and_feasible_baseline_cost_bound(self):
        for case in self.cases.values():
            with self.subTest(case=case.id):
                row = compare_case(case)['stable']
                self.assertEqual(row['input_fingerprint'], case.snapshot.fingerprint)
                if row['reference_status'] == 'limit_reached':
                    self.assertIsNone(row['feasible_cost_gap_cents'])
                    self.assertIsNone(row['greedy_missed_feasible'])
                elif row['greedy_feasible']:
                    self.assertIsNotNone(row['best_reference_total_cents'])
                    self.assertGreaterEqual(row['feasible_cost_gap_cents'], 0)

    def test_invalid_inputs_and_limits_are_rejected(self):
        for limit in (0, -1, True, 1.5, 100001):
            with self.assertRaises(ValueError):
                exhaustive_reference(self.cases['shared-package'].snapshot, max_combinations=limit)
        with self.assertRaises(ValueError):
            exhaustive_reference(None)

    def test_limited_search_without_incumbent_does_not_claim_no_solution(self):
        snapshot = self.cases['greedy-dead-end'].snapshot
        # The normalized first recipe is beans: exclude it so the first complete
        # assignment fails while another combination still remains unexamined.
        from planner_snapshot import PlannerPolicyEvidence
        from planner_models import PlannerPolicyRef
        from dietary import DietaryProfile
        policy = DietaryProfile('exclude-beans', snapshot.request.owner_id, 'Explicit exclusion', ('beans',), ())
        snapshot = replace(snapshot, request=replace(snapshot.request,
            profile=PlannerPolicyRef(policy.id, policy.owner_id, 1)),
            profile=PlannerPolicyEvidence(policy, 1, snapshot.request.as_of))
        result = exhaustive_reference(snapshot, max_combinations=1)
        self.assertEqual(result.status, 'limit_reached')
        self.assertIsNone(result.best_total)
        self.assertFalse(result.complete)

    def test_comparison_runtime_is_excluded_from_stable_fingerprint(self):
        case = self.cases['shared-package']
        with patch('planner_comparisons.perf_counter_ns', side_effect=[100, 101, 100, 900]):
            first, second = compare_case(case), compare_case(case)
        self.assertEqual(first['comparison_fingerprint'], second['comparison_fingerprint'])
        self.assertEqual(first['stable'], second['stable'])
        self.assertNotEqual(first['reference_runtime_ns'], second['reference_runtime_ns'])
