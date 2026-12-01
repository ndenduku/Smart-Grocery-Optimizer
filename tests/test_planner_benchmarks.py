"""Benchmark regression contracts: synthetic evidence only, no SQLite access."""
from dataclasses import replace
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from planner_benchmarks import benchmark_cases, measure_case
from products import Money


class PlannerBenchmarkTests(unittest.TestCase):
    def setUp(self):
        guard = patch('sqlite3.connect', side_effect=AssertionError('Benchmarks must not open a database'))
        guard.start()
        self.addCleanup(guard.stop)

    def test_all_cases_match_pinned_outcomes_and_input_result_fingerprints(self):
        expected = json.loads((Path(__file__).parent / 'fixtures' / 'benchmark_v3.json').read_text())
        actual = []
        for case in benchmark_cases():
            with self.subTest(case=case.id):
                report = measure_case(case)
                self.assertTrue(report['stable']['expectation_passed'])
                actual.append({'case_id': case.id, 'input_fingerprint': case.snapshot.fingerprint,
                               'result_fingerprint': report['result_fingerprint']})
        self.assertEqual(actual, expected)

    def test_runtime_does_not_change_stable_measurements(self):
        case = benchmark_cases()[0]
        with patch('planner_benchmarks.perf_counter_ns', side_effect=[100, 101, 100, 900]):
            first, second = measure_case(case), measure_case(case)
        self.assertEqual(first['stable'], second['stable'])
        self.assertEqual(first['result_fingerprint'], second['result_fingerprint'])
        self.assertNotEqual(first['runtime_ns'], second['runtime_ns'])

    def test_shared_pantry_and_package_surplus_are_distinct(self):
        reports = {case.id: measure_case(case)['stable'] for case in benchmark_cases()}
        self.assertEqual(reports['shared-package']['purchases'][0]['surplus_ticks'], '300000/1')
        self.assertEqual(reports['shared-pantry']['purchases'][0]['surplus_ticks'], '400000/1')
        self.assertEqual(reports['zero-purchase']['purchases'], [])
        self.assertEqual(reports['repeat-cap']['cost_scope'], 'selected-prefix')
        self.assertFalse(reports['locked-over-budget']['feasible'])
        self.assertEqual(reports['sub-tick-precision']['rejection_codes'], ['quantity_precision'])

    def test_changed_input_is_visible_and_failed_expectation_is_reported(self):
        case = benchmark_cases()[0]
        snapshot = replace(case.snapshot, request=replace(case.snapshot.request, budget=Money(0)))
        report = measure_case(replace(case, snapshot=snapshot))
        self.assertFalse(report['stable']['expectation_passed'])
        self.assertNotEqual(report['stable']['input_fingerprint'], case.snapshot.fingerprint)

    def test_ordered_snapshot_normalization_preserves_measurements(self):
        case = benchmark_cases()[0]
        shuffled = replace(case.snapshot, request=replace(case.snapshot.request,
            slots=tuple(reversed(case.snapshot.request.slots))))
        self.assertEqual(measure_case(case)['result_fingerprint'],
                         measure_case(replace(case, snapshot=shuffled))['result_fingerprint'])

    def reports(self):
        return {case.id: measure_case(case)['stable'] for case in benchmark_cases()}

    def test_original_input_fingerprints_are_preserved(self):
        previous = json.loads((Path(__file__).parent / 'fixtures' / 'benchmark_v1.json').read_text())
        current = {case.id: case.snapshot.fingerprint for case in benchmark_cases()}
        for item in previous:
            self.assertEqual(current[item['case_id']], item['input_fingerprint'])

    def test_weekly_deficit_and_excess_are_exact_for_selected_food(self):
        reports = self.reports()
        self.assertEqual(reports['weekly-lower-closure']['policy_metrics']['nutrition'][0]['deficit'], '0/1')
        prefix = reports['weekly-lower-dead-end']
        self.assertEqual(prefix['cost_scope'], 'selected-prefix')
        self.assertEqual(prefix['policy_metrics']['nutrition'][0]['deficit'], '2/1')
        self.assertEqual(reports['locked-upper-excess']['policy_metrics']['nutrition'][0]['excess'], '1/1')

    def test_daily_scopes_are_requested_days_with_explicit_empty_food(self):
        reports = self.reports()
        measured = reports['sparse-daily-bounds']['policy_metrics']['nutrition']
        self.assertEqual([item['day'] for item in measured], [0, 1])
        self.assertTrue(all(item['status'] == 'within_bounds' for item in measured))
        empty = reports['daily-lower-rejection']['policy_metrics']['nutrition']
        self.assertTrue(all(item['status'] == 'no_scheduled_food' and item['total'] is None
                            and item['deficit'] is None for item in empty))

    def test_missing_nutrients_remain_unknown_with_coverage_ids(self):
        row = self.reports()['missing-constrained-nutrient']['policy_metrics']['nutrition'][0]
        self.assertEqual(row['status'], 'incomplete_data')
        self.assertEqual(row['missing_ingredient_ids'], ['rice'])
        self.assertIsNone(row['total'])
        self.assertIsNone(row['excess'])
        self.assertIsNone(row['deficit'])

    def test_competing_choices_keep_preferences_separate_from_hard_exclusions(self):
        reports = self.reports()
        self.assertEqual(reports['recipe-id-tie']['recipe_counts'], {'beans-meal': 2})
        preferred = reports['preferred-breaks-tie']
        self.assertEqual(preferred['recipe_counts'], {'rice-meal': 2})
        self.assertTrue(all(item['preferred_ids'] == ['rice'] for item in preferred['policy_metrics']['dietary']))
        self.assertEqual(reports['hard-exclusion']['recipe_counts'], {'rice-meal': 2})
        self.assertIn('excluded_ingredient', reports['hard-exclusion']['rejection_codes'])
        self.assertIn('ingredient_coverage_unresolved', reports['unreviewed-preference']['rejection_codes'])

    def test_greedy_dead_end_has_independently_audited_feasible_alternative(self):
        from planner_audit import audit_plan
        from planner_models import PlannerRankKey, PlannerSelection
        case = next(case for case in benchmark_cases() if case.id == 'greedy-dead-end')
        self.assertFalse(measure_case(case)['stable']['feasible'])
        beans = next(ref for ref in case.snapshot.request.slots[0].candidates if ref.recipe_id == 'beans-meal')
        alternative = tuple(PlannerSelection(slot.day, slot.slot, beans, slot.servings, False,
            PlannerRankKey(0, 0, 0, beans.recipe_id)) for slot in case.snapshot.request.slots)
        audited = audit_plan(case.snapshot, alternative)
        self.assertTrue(audited.audit.passed)
        self.assertEqual(audited.total, Money(200))

    def test_competing_evidence_reordering_preserves_full_report(self):
        case = next(case for case in benchmark_cases() if case.id == 'preferred-breaks-tie')
        snapshot = replace(case.snapshot, recipes=tuple(reversed(case.snapshot.recipes)),
            products=tuple(reversed(case.snapshot.products)), reviews=tuple(reversed(case.snapshot.reviews)),
            ingredients=tuple(reversed(case.snapshot.ingredients)))
        self.assertEqual(measure_case(case)['stable'], measure_case(replace(case, snapshot=snapshot))['stable'])
