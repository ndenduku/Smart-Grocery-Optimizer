"""Compare greedy with a tiny exhaustive reference on identical frozen fixtures."""
from hashlib import sha256
import json
from time import perf_counter_ns

from planner_benchmarks import FIXTURE_VERSION, _exact, _json, benchmark_cases, measure_case
from planner_reference import REFERENCE_VERSION, exhaustive_reference


def compare_case(case, *, max_combinations=None):
    """Only completed reference searches can establish missed plans or cost gaps."""
    max_combinations = case.reference_limit if max_combinations is None else max_combinations
    greedy = measure_case(case)
    started = perf_counter_ns()
    reference = exhaustive_reference(case.snapshot, max_combinations=max_combinations)
    elapsed = perf_counter_ns() - started
    baseline = greedy['stable']
    gap = None
    if reference.complete and reference.best_total is not None and baseline['feasible']:
        gap = baseline['total_cents'] - reference.best_total.amount_cents
    stable = {'schema': 'grocery-comparison-v1', 'fixture_version': FIXTURE_VERSION,
        'case_id': case.id, 'input_fingerprint': reference.input_fingerprint,
        'greedy_result_fingerprint': greedy['result_fingerprint'],
        'greedy_algorithm_version': baseline['algorithm_version'], 'reference_version': REFERENCE_VERSION,
        'combination_limit': max_combinations, 'reference_status': reference.status,
        'total_combinations': reference.total_combinations, 'examined_combinations': reference.examined_combinations,
        'feasible_combinations': reference.feasible_combinations,
        'best_reference_total_cents': reference.best_total.amount_cents if reference.best_total is not None else None,
        'greedy_feasible': baseline['feasible'], 'greedy_status': baseline['status'],
        'greedy_total_cents': baseline['total_cents'], 'greedy_cost_scope': baseline['cost_scope'],
        'greedy_missed_feasible': (not baseline['feasible']) if reference.complete and reference.best_total is not None else None,
        'feasible_cost_gap_cents': gap, 'reference_rejection_codes': list(reference.rejection_codes),
        'reference_assignments': [{'day': item.day, 'slot': item.slot, 'recipe_id': item.recipe_id,
            'revision': item.recipe_revision, 'servings': _exact(item.servings), 'locked': item.locked}
            for item in reference.assignments]}
    return {'stable': stable, 'comparison_fingerprint': sha256(_json(stable).encode()).hexdigest(),
            'greedy_runtime_ns': greedy['runtime_ns'], 'reference_runtime_ns': elapsed,
            'baseline_expectation_passed': baseline['expectation_passed']}


def main():
    reports = [compare_case(case) for case in benchmark_cases()]
    print(json.dumps(reports, indent=2, sort_keys=True))
    return 0 if all(report['baseline_expectation_passed'] for report in reports) else 1


if __name__ == '__main__':
    raise SystemExit(main())
