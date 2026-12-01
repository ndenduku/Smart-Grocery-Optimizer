"""Small-process resource guard checks, without real solver workloads."""
from dataclasses import replace
import fcntl
import os
import unittest
from unittest.mock import patch

import planner_process
from planner_process import ProcessLimits, ROOT, run_isolated


class PlannerProcessTests(unittest.TestCase):
    def task(self, function, payload=None, **options):
        return run_isolated('tests.worker_tasks', function, payload, **options)

    def test_real_diagnostic_is_monitored_and_matches_reference(self):
        result = run_isolated('planner_worker_diagnostic', 'compiled_case', 'shared-package')
        self.assertEqual(result.status, 'completed', result)
        self.assertTrue(result.payload['agreement'])
        self.assertGreater(result.peak_sampled_rss_kib, 0)

    def test_restrictions_are_applied_before_task_and_worker_is_reaped(self):
        # Deterministic reader here tests the bootstrap independently of ps timing.
        with patch('planner_process._rss_kib', return_value=1000):
            result = self.task('inspect', 'hello')
        self.assertEqual(result.status, 'completed', result)
        self.assertEqual(result.payload['cpu'], [3, 4])
        self.assertEqual(result.payload['core'], [0, 0])
        self.assertGreaterEqual(result.payload['priority'], 10)
        self.assertEqual(result.payload['threads'], '1')
        self.assertEqual(result.payload['echo'], 'hello')
        self.assertEqual(result.stages[0].name, 'restrictions_applied')
        self.assertEqual(result.stages[-1].name, 'task_complete')
        with self.assertRaises(ProcessLookupError):
            os.kill(result.payload['pid'], 0)

    def test_wall_deadline_terminates_sleeping_worker(self):
        with patch('planner_process._rss_kib', return_value=1000):
            result = self.task('pause', limits=ProcessLimits(wall_ms=150))
        self.assertEqual(result.status, 'wall_limit')

    def test_memory_threshold_terminates_without_allocating_large_memory(self):
        with patch('planner_process._rss_kib', return_value=33 * 1024):
            result = self.task('pause', limits=ProcessLimits(memory_mib=32))
        self.assertEqual(result.status, 'memory_limit')

    def test_monitor_failure_stops_worker_instead_of_running_unmonitored(self):
        with patch('planner_process._rss_kib', side_effect=OSError('Unavailable')):
            result = self.task('pause')
        self.assertEqual(result.status, 'monitor_unavailable')

    def test_output_is_bounded_and_exceptions_do_not_leak(self):
        with patch('planner_process._rss_kib', return_value=1000):
            result = self.task('flood', limits=ProcessLimits(output_bytes=512))
            failed = self.task('fail')
        self.assertEqual(result.status, 'output_limit')
        self.assertEqual(failed.status, 'worker_error')
        self.assertIsNone(failed.payload)

    def test_cpu_signal_is_reported_without_burning_cpu(self):
        with patch('planner_process._rss_kib', return_value=1000):
            result = self.task('cpu_signal')
        self.assertEqual(result.status, 'cpu_limit')

    def test_overlapping_threads_and_process_lock_are_rejected(self):
        planner_process._ACTIVE.acquire()
        try:
            self.assertEqual(self.task('inspect').status, 'busy')
        finally:
            planner_process._ACTIVE.release()
        with (ROOT / '.venv' / 'planner-worker.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(self.task('inspect').status, 'busy')

    def test_lock_is_released_after_failure(self):
        with patch('planner_process._rss_kib', return_value=1000):
            self.assertEqual(self.task('fail').status, 'worker_error')
            self.assertEqual(self.task('inspect').status, 'completed')

    def test_invalid_inputs_and_unbounded_settings_are_rejected(self):
        for options in ({'wall_ms': 0}, {'cpu_seconds': True}, {'memory_mib': 10000},
                        {'output_bytes': 0}, {'poll_ms': 10000}):
            with self.assertRaises(ValueError):
                ProcessLimits(**options)
        with self.assertRaises(ValueError):
            run_isolated('invalid-name', 'inspect', None)
        with self.assertRaises(ValueError):
            self.task('inspect', 'x' * 5000)

    def test_stages_survive_timeout_and_have_nonnegative_timing(self):
        with patch('planner_process._rss_kib', return_value=1000):
            result = self.task('staged_pause', limits=ProcessLimits(wall_ms=200))
        self.assertEqual(result.status, 'wall_limit')
        self.assertEqual(result.stages[-1].name, 'before_pause')
        self.assertTrue(all(stage.elapsed_ms >= 0 and stage.cpu_ms >= 0 for stage in result.stages))
        self.assertNotIn('task_complete', [stage.name for stage in result.stages])

    def test_non_protocol_output_is_rejected(self):
        with patch('planner_process._rss_kib', return_value=1000):
            self.assertEqual(self.task('invalid_output').status, 'invalid_output')

    def test_progress_reader_ignores_partial_invalid_or_sensitive_frames(self):
        content = b'{"status":"progress","stage":"safe","elapsed_ms":1,"cpu_ms":2}\n'
        content += b'{"status":"progress","stage":"not a safe identifier","elapsed_ms":1,"cpu_ms":2}\n'
        content += b'{"status":"progress","stage":"truncated"'
        self.assertEqual([stage.name for stage in planner_process._progress(content)], ['safe'])
