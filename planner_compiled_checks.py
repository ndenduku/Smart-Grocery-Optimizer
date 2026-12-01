"""CLI for exact model export and bounded compiled/reference agreement checks."""
import argparse
import json

from planner_benchmarks import benchmark_cases
from planner_compiler import compile_snapshot
from planner_compiled_search import search_compiled
from planner_model_export import canonical_model_json
from planner_reference import exhaustive_reference


def compare_compiled_case(case):
    """Check identical enumeration limits, costs and deterministic recipe choices."""
    compiled = compile_snapshot(case.snapshot)
    report = {'case_id': case.id, 'input_fingerprint': case.snapshot.fingerprint,
        'compilation_status': compiled.status, 'issues': list(compiled.issues), 'agreement': None}
    if compiled.model is None:
        # Blocked evidence is an expected preflight outcome, not a search result.
        return report
    searched = search_compiled(compiled.model, max_combinations=case.reference_limit)
    reference = exhaustive_reference(case.snapshot, max_combinations=case.reference_limit)
    choices = {choice.variable: choice for choice in compiled.model.choices}
    selected = tuple((choices[index].day, choices[index].slot, choices[index].recipe.recipe_id,
        choices[index].recipe.revision) for index in searched.selected_variables)
    expected = tuple((item.day, item.slot, item.recipe_id, item.recipe_revision) for item in reference.assignments)
    expected_cost = reference.best_total.amount_cents if reference.best_total is not None else None
    report.update({'model_fingerprint': searched.model_fingerprint,
        'combination_limit': case.reference_limit, 'status': searched.status,
        'total_combinations': searched.total_combinations, 'examined_combinations': searched.examined_combinations,
        'feasible_combinations': searched.feasible_combinations, 'best_total_cents': searched.best_total_cents,
        'agreement': (searched.status, searched.total_combinations, searched.examined_combinations,
            searched.feasible_combinations, searched.best_total_cents, selected) == (
            reference.status, reference.total_combinations, reference.examined_combinations,
            reference.feasible_combinations, expected_cost, expected)})
    return report


def main():
    cases = {case.id: case for case in benchmark_cases()}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--export', choices=sorted(cases), help='Print one canonical compiled model as JSON.')
    args = parser.parse_args()
    if args.export:
        result = compile_snapshot(cases[args.export].snapshot)
        if result.model is None:
            print(json.dumps({'status': result.status, 'issues': result.issues}))
            return 1
        print(canonical_model_json(result.model))
        return 0
    reports = [compare_compiled_case(case) for case in cases.values()]
    print(json.dumps(reports, indent=2, sort_keys=True))
    # Unknown stock is the sole expected preflight blocker in this fixture set.
    return 0 if all(row['agreement'] is True or (row['case_id'] == 'unknown-stock'
        and row['compilation_status'] == 'blocked_inputs' and row['issues'] == ['pantry_unmapped'])
        for row in reports) else 1


if __name__ == '__main__':
    raise SystemExit(main())
