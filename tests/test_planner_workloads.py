"""Weekly cardinality, fixed search budgets and dimension rejection contracts."""
from dataclasses import replace
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from planner_benchmarks import benchmark_cases, measure_case
from planner_comparisons import compare_case


class PlannerWorkloadTests(unittest.TestCase):
    def setUp(self):
        guard = patch('sqlite3.connect', side_effect=AssertionError('Workloads must not open databases'))
        guard.start()
        self.addCleanup(guard.stop)
        self.cases = {case.id: case for case in benchmark_cases()}

    def test_all_previous_inputs_are_unchanged(self):
        previous = json.loads((Path(__file__).parent / 'fixtures' / 'benchmark_v2.json').read_text())
        for row in previous:
            self.assertEqual(self.cases[row['case_id']].snapshot.fingerprint, row['input_fingerprint'])

    def test_single_choice_weeks_share_packages_across_days(self):
        for name, slots, packages in (('week-seven-single', 7, 2), ('week-28-single', 28, 6)):
            row = measure_case(self.cases[name])['stable']
            self.assertEqual(row['filled_slots'], slots)
            self.assertEqual(row['total_cents'], packages * 300)
            self.assertEqual(row['purchases'][0]['package_count'], packages)
            self.assertEqual(compare_case(self.cases[name])['stable']['examined_combinations'], 1)

    def test_seven_competing_meals_exhaust_all_128_combinations(self):
        row = compare_case(self.cases['week-seven-competing'])['stable']
        self.assertEqual(row['examined_combinations'], 128)
        self.assertEqual(row['reference_status'], 'minimum_found')
        self.assertEqual(row['feasible_cost_gap_cents'], 0)

    def test_28_competing_slots_have_explicit_bounded_search(self):
        row = compare_case(self.cases['week-28-limited'])['stable']
        self.assertEqual(row['total_combinations'], 2 ** 28)
        self.assertEqual(row['examined_combinations'], 32)
        self.assertEqual(row['reference_status'], 'limit_reached')
        self.assertIsNotNone(row['best_reference_total_cents'])
        self.assertIsNone(row['feasible_cost_gap_cents'])
        override = compare_case(self.cases['week-28-limited'], max_combinations=1)['stable']
        self.assertEqual(override['examined_combinations'], 1)

    def test_locks_reduce_cartesian_space_without_changing_servings(self):
        row = compare_case(self.cases['week-27-locked'])['stable']
        self.assertEqual(row['total_combinations'], 2)
        self.assertEqual(row['reference_status'], 'minimum_found')
        self.assertEqual(sum(item['locked'] for item in row['reference_assignments']), 27)
        self.assertTrue(all(item['servings'] == '1/1' for item in row['reference_assignments']))

    def test_dimensions_are_rejected_without_density_inference(self):
        for name in ('pantry-dimension-conflict', 'package-dimension-conflict'):
            with self.subTest(case=name):
                row = measure_case(self.cases[name])['stable']
                self.assertFalse(row['feasible'])
                self.assertIn('dimension_conflict', row['rejection_codes'])
                ref = compare_case(self.cases[name])['stable']
                self.assertEqual(ref['reference_status'], 'no_feasible_assignment')
                self.assertIn('dimension_conflict', ref['reference_rejection_codes'])

    def test_reference_budget_does_not_change_baseline_input(self):
        case = self.cases['week-28-limited']
        other = replace(case, reference_limit=1)
        self.assertEqual(measure_case(case)['result_fingerprint'], measure_case(other)['result_fingerprint'])
        self.assertNotEqual(compare_case(case)['comparison_fingerprint'], compare_case(other)['comparison_fingerprint'])
