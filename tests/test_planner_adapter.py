"""Future backend contract checks using synthetic responses, never real solving."""
from dataclasses import replace
from fractions import Fraction
import unittest
from unittest.mock import patch

from planner_adapter import (BackendCapabilities, BackendResult, SolveLimits, certify_result, prepare_solve)
from planner_benchmarks import benchmark_cases
from planner_compiled_search import search_compiled
from planner_audit import PlanAuditResult
from planner_models import PlannerAudit, PlannerIssue
from products import Money


class PlannerAdapterTests(unittest.TestCase):
    def setUp(self):
        guard = patch('sqlite3.connect', side_effect=AssertionError('No database in adapter contract checks'))
        guard.start()
        self.addCleanup(guard.stop)
        self.cases = {case.id: case for case in benchmark_cases()}
        self.snapshot = self.cases['shared-package'].snapshot
        self.backend = BackendCapabilities('synthetic-response', 'fixture-v1', 2 ** 63 - 1, True)
        self.limits = SolveLimits(1000, work_limit=100, seed=7)
        self.job = prepare_solve(self.snapshot, backend=self.backend, limits=self.limits).job
        self.values = search_compiled(self.job.model).values
        self.result = BackendResult(self.job.fingerprint, 'optimal', self.values, 300, Fraction(300), 1)

    def test_exact_incumbent_is_decoded_and_audited(self):
        result = certify_result(self.snapshot, self.job, self.result)
        self.assertEqual(result.status, 'audited_feasible')
        self.assertEqual(result.total_cents, 300)
        self.assertEqual(len(result.meals), 2)
        self.assertTrue(result.backend_claims_optimal)

    def test_time_limited_and_cancelled_incumbents_are_not_claimed_optimal(self):
        for status in ('feasible_limit', 'cancelled'):
            result = certify_result(self.snapshot, self.job, replace(self.result, status=status, lower_bound_cents=100))
            self.assertEqual(result.status, 'audited_feasible')
            self.assertFalse(result.backend_claims_optimal)

    def test_no_solution_claims_remain_uncertified(self):
        for status in ('infeasible', 'no_solution_limit', 'cancelled', 'unsupported', 'error'):
            result = certify_result(self.snapshot, self.job, BackendResult(self.job.fingerprint, status))
            self.assertEqual(result.status, 'no_candidate')
            self.assertFalse(result.backend_claims_optimal)

    def test_job_fingerprint_binds_limits_backend_and_model(self):
        for changed in (replace(self.job, limits=replace(self.limits, seed=8)),
                        replace(self.job, limits=replace(self.limits, time_limit_ms=500)),
                        replace(self.job, backend=replace(self.backend, version='fixture-v2'))):
            self.assertNotEqual(changed.fingerprint, self.job.fingerprint)
            self.assertEqual(certify_result(self.snapshot, changed, self.result).status, 'rejected')

    def test_recompilation_rejects_tampered_model_or_different_snapshot(self):
        changed = replace(self.job, model=replace(self.job.model, rows=self.job.model.rows[:-1]))
        response = replace(self.result, job_fingerprint=changed.fingerprint)
        self.assertEqual(certify_result(self.snapshot, changed, response).status, 'rejected')
        snapshot = replace(self.snapshot, request=replace(self.snapshot.request, budget=Money(0)))
        self.assertEqual(certify_result(snapshot, self.job, self.result).status, 'rejected')

    def test_malformed_integer_vectors_are_rejected_without_rounding(self):
        for values in ((), list(self.values), (True, *self.values[1:]), (0.99, *self.values[1:]), (-1, *self.values[1:])):
            self.assertEqual(certify_result(self.snapshot, self.job, replace(self.result, values=values)).status, 'rejected')

    def test_cost_bound_and_status_contradictions_are_rejected(self):
        variants = (replace(self.result, objective_cents=301), replace(self.result, objective_cents=True),
            replace(self.result, lower_bound_cents=301), replace(self.result, lower_bound_cents=300.0),
            replace(self.result, lower_bound_cents=None), replace(self.result, values=None),
            replace(self.result, status='infeasible'), replace(self.result, status='unknown'),
            replace(self.result, status=['invalid']),
            replace(self.result, elapsed_ms=-1))
        for response in variants:
            self.assertEqual(certify_result(self.snapshot, self.job, response).status, 'rejected')

    def test_independent_audit_failure_blocks_otherwise_valid_rows(self):
        failed = PlanAuditResult(PlannerAudit(False, (PlannerIssue('budget_exceeded', 'Injected audit disagreement'),)),
            Money(300), Money(300), (), ())
        with patch('planner_adapter.audit_plan', return_value=failed):
            self.assertEqual(certify_result(self.snapshot, self.job, self.result).status, 'rejected')

    def test_preflight_returns_explicit_blocked_numeric_and_settings_results(self):
        unknown = self.cases['unknown-stock'].snapshot
        self.assertEqual(prepare_solve(unknown, backend=self.backend, limits=self.limits).status, 'blocked_inputs')
        self.assertEqual(prepare_solve(self.snapshot, backend=replace(self.backend, integer_limit=100),
            limits=self.limits).status, 'unsupported_coefficients')
        self.assertEqual(prepare_solve(self.snapshot, backend=replace(self.backend, supports_work_limit=False),
            limits=self.limits).status, 'unsupported_settings')

    def test_all_available_fixture_incumbents_pass_certification(self):
        for case in self.cases.values():
            prepared = prepare_solve(case.snapshot, backend=self.backend, limits=self.limits)
            if prepared.job is None:
                continue
            searched = search_compiled(prepared.job.model, max_combinations=case.reference_limit)
            if searched.best_total_cents is None:
                continue
            response = BackendResult(prepared.job.fingerprint, 'feasible_limit', searched.values, searched.best_total_cents)
            with self.subTest(case=case.id):
                certified = certify_result(case.snapshot, prepared.job, response)
                self.assertEqual(certified.status, 'audited_feasible', certified.issues)

    def test_invalid_limits_capabilities_and_api_types_fail_explicitly(self):
        for options in ({'time_limit_ms': True}, {'time_limit_ms': 0}, {'time_limit_ms': 1, 'workers': 0},
                        {'time_limit_ms': 1, 'work_limit': 0}, {'time_limit_ms': 1, 'seed': -1}):
            with self.assertRaises(ValueError):
                SolveLimits(**options)
        with self.assertRaises(ValueError):
            BackendCapabilities('', '1', 100)
        with self.assertRaises(ValueError):
            prepare_solve(self.snapshot, backend=None, limits=self.limits)
        with self.assertRaises(ValueError):
            certify_result(self.snapshot, self.job, None)
