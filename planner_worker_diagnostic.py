"""Resource-supervised synthetic compiler check; no database or backend needed."""
import json

from planner_process import run_isolated


def compiled_case(case_id):
    # Imports happen after the worker bootstrap applies CPU/priority restrictions.
    from planner_benchmarks import benchmark_cases
    from planner_compiled_checks import compare_compiled_case
    case = next(case for case in benchmark_cases() if case.id == case_id)
    return compare_compiled_case(case)


def main():
    result = run_isolated('planner_worker_diagnostic', 'compiled_case', 'shared-package')
    print(json.dumps({'status': result.status, 'peak_sampled_rss_kib': result.peak_sampled_rss_kib,
        'elapsed_ms': result.elapsed_ms, 'payload': result.payload}, indent=2))
    return 0 if result.status == 'completed' and result.payload['agreement'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
