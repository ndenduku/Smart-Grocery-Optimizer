"""Stable model export and compiled diagnostic minima on synthetic evidence."""
from dataclasses import replace
from fractions import Fraction
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from planner_benchmarks import benchmark_cases
from planner_compiled_checks import compare_compiled_case
from planner_compiled_search import search_compiled
from planner_compiler import compile_snapshot
from planner_model_export import canonical_model_json, model_fingerprint


class CompiledSearchTests(unittest.TestCase):
    def setUp(self):
        guard = patch('sqlite3.connect', side_effect=AssertionError('No database in model diagnostics'))
        guard.start()
        self.addCleanup(guard.stop)
        self.cases = {case.id: case for case in benchmark_cases()}

    def model(self, name='shared-package'):
        return compile_snapshot(self.cases[name].snapshot).model

    def test_all_cases_agree_with_reference_with_explicit_preflight_blocker(self):
        for case in self.cases.values():
            with self.subTest(case=case.id):
                report = compare_compiled_case(case)
                if case.id == 'unknown-stock':
                    self.assertEqual(report['compilation_status'], 'blocked_inputs')
                    self.assertIsNone(report['agreement'])
                else:
                    self.assertTrue(report['agreement'], report)

    def test_dead_end_finds_exact_minimum_and_valid_integer_values(self):
        from planner_compiler import check_integer_values
        model = self.model('greedy-dead-end')
        result = search_compiled(model)
        self.assertEqual(result.status, 'minimum_found')
        self.assertEqual(result.best_total_cents, 200)
        self.assertFalse(check_integer_values(model, result.values))

    def test_limited_search_retains_incumbent_without_certifying_minimum(self):
        result = search_compiled(self.model('week-28-limited'), max_combinations=2)
        self.assertEqual(result.status, 'limit_reached')
        self.assertEqual(result.total_combinations, 2 ** 28)
        self.assertEqual(result.examined_combinations, 2)
        self.assertIsNotNone(result.best_total_cents)

    def test_locks_and_empty_slots_preserve_assignment_cardinality(self):
        self.assertEqual(search_compiled(self.model('week-27-locked')).total_combinations, 2)
        snapshot = self.cases['shared-package'].snapshot
        snapshot = replace(snapshot, request=replace(snapshot.request, slots=(
            replace(snapshot.request.slots[0], candidates=()), snapshot.request.slots[1])))
        result = search_compiled(compile_snapshot(snapshot).model)
        self.assertEqual(result.total_combinations, 0)
        self.assertEqual(result.status, 'no_feasible_assignment')

    def test_export_is_exact_and_reproducible(self):
        model = self.model('sub-tick-precision')
        text = canonical_model_json(model)
        data = json.loads(text)
        fraction = data['model']['ingredients'][0]['contributions'][0][1]
        self.assertEqual(fraction, {'numerator': 100000, 'denominator': 3})
        self.assertEqual(text, canonical_model_json(model))
        self.assertEqual(len(model_fingerprint(model)), 64)

    def test_export_changes_with_model_rows_version_or_numeric_policy(self):
        model = self.model()
        original = model_fingerprint(model)
        changed = replace(model, rows=(*model.rows[:-1], replace(model.rows[-1], upper=0)))
        self.assertNotEqual(original, model_fingerprint(changed))
        self.assertNotEqual(original, model_fingerprint(replace(model, numeric_limit=model.numeric_limit - 1)))
        self.assertNotEqual(original, model_fingerprint(replace(model, version='test-change')))

    def test_compiled_search_obeys_rows_without_calling_reference_or_auditor(self):
        model = self.model()
        changed = replace(model, rows=(*model.rows[:-1], replace(model.rows[-1], upper=0)))
        with patch('planner_reference.exhaustive_reference', side_effect=AssertionError('No reference delegation')), patch(
                'planner_audit.audit_plan', side_effect=AssertionError('No audit delegation')):
            self.assertEqual(search_compiled(changed).status, 'no_feasible_assignment')

    def test_models_match_pinned_export_fingerprints(self):
        pins = json.loads((Path(__file__).parent / 'fixtures' / 'compiled_models_v1.json').read_text())
        actual = []
        for case in self.cases.values():
            compilation = compile_snapshot(case.snapshot)
            actual.append({'case_id': case.id, 'status': compilation.status,
                'model_fingerprint': model_fingerprint(compilation.model) if compilation.model else None})
        self.assertEqual(actual, pins)

    def test_invalid_inputs_and_limits_fail_explicitly(self):
        for limit in (True, 0, -1, 1.5, 100001):
            with self.assertRaises(ValueError):
                search_compiled(self.model(), max_combinations=limit)
        for function in (canonical_model_json, model_fingerprint, search_compiled):
            with self.assertRaises(ValueError):
                function(None)
