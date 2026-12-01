"""Versioned synthetic baseline measurements. No database or live clock inputs.

Run this module to print JSON. Runtime is observational and is deliberately kept
outside the stable result fingerprint. Fixture changes require a version bump.
"""
from collections import Counter
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from fractions import Fraction
from hashlib import sha256
import json
from time import perf_counter_ns

from dietary import IngredientIdentitySnapshot
from greedy_planner import run_greedy_plan
from ingredients import PantryProjection, PantrySnapshot
from planner_models import PlannerProductChoice, PlannerRecipeRef, PlannerRequest, PlannerSlot
from planner_snapshot import PlannerPriceEvidence, PlannerRecipeEvidence, PlannerSnapshot
from products import Money, PriceObservation, ProductPackage, Store
from quantities import Quantity
from recipes import Recipe, RecipeIngredient, RecipeProvenance


FIXTURE_VERSION = 'grocery-baseline-v3'
REPORT_VERSION = 'grocery-benchmark-report-v2'
NOW = datetime(2026, 11, 26, 12, tzinfo=timezone.utc)


@dataclass(frozen=True)
class BenchmarkCase:
    id: str
    snapshot: PlannerSnapshot
    expected_status: str
    expected_filled: int
    expected_total_cents: int | None
    reference_limit: int = 10000


def benchmark_cases():
    """Build fresh immutable evidence; all prices are invented, not food facts."""
    store = Store('fixture-store', 'Synthetic store', 'Fixture branch')
    identity = IngredientIdentitySnapshot('rice', 'Synthetic rice', 'dry')
    recipe = Recipe('rice-meal', 'Synthetic meal', 'fixture-owner', 1,
        (RecipeIngredient(Quantity.from_amount('rice', 100, 'g')),),
        ('Synthetic instruction',), RecipeProvenance('custom', 'Benchmark fixture'))
    ref = PlannerRecipeRef(recipe.id, 1)
    product = ProductPackage('rice-pack', store.id, 'Synthetic 500g package',
        Quantity.from_amount('rice', 500, 'g'), 'Explicit contents', 'fixture:package', NOW)
    quote = PriceObservation('rice-price', store.id, product.id, product.contents, Money(300),
        'verified', 'Synthetic price', 'fixture:price', NOW, NOW)
    price = PlannerPriceEvidence(product, NOW, 'fresh', quote, NOW)
    slots = (PlannerSlot(0, 'dinner', 1, (ref,)), PlannerSlot(1, 'dinner', 1, (ref,)))
    request = PlannerRequest('fixture-owner', date(2026, 11, 23), slots, store.id,
        Money(1000), NOW, timedelta(days=7), False, (PlannerProductChoice('rice', product.id),))
    base = PlannerSnapshot(request, (PlannerRecipeEvidence(recipe, 1),), (identity,),
        PantryProjection((), ()), store, NOW, (price,), ())

    def configured(**changes):
        return replace(base, request=replace(request, **changes))

    locked = tuple(replace(slot, locked=ref) for slot in slots)
    estimated = replace(price, observation=replace(quote, status='estimated'))
    stale = replace(price, state='stale', observation=replace(quote,
        observed_at=NOW - timedelta(days=8)))
    original = (
        BenchmarkCase('shared-package', base, 'feasible', 2, 300),
        BenchmarkCase('shared-pantry', replace(base, pantry=PantryProjection(
            (Quantity.from_amount('rice', 100, 'g'),), ())), 'feasible', 2, 300),
        BenchmarkCase('zero-purchase', replace(configured(budget=Money(0)), products=(),
            pantry=PantryProjection((Quantity.from_amount('rice', 200, 'g'),), ())), 'feasible', 2, 0),
        BenchmarkCase('fractional-servings', configured(slots=tuple(replace(slot,
            servings=Fraction(3, 2)) for slot in slots)), 'feasible', 2, 300),
        BenchmarkCase('sub-tick-precision', configured(slots=tuple(replace(slot,
            servings=Fraction(1, 3)) for slot in slots)), 'incomplete', 0, 0),
        BenchmarkCase('estimated-rejected', replace(base, products=(estimated,)), 'incomplete', 0, 0),
        BenchmarkCase('estimated-allowed', replace(configured(allow_estimated_prices=True),
            products=(estimated,)), 'feasible', 2, 300),
        BenchmarkCase('stale-price', replace(base, products=(stale,)), 'incomplete', 0, 0),
        BenchmarkCase('ambiguous-price', replace(base, products=(replace(price, state='ambiguous',
            observation=None, observation_stored_at=None),)), 'incomplete', 0, 0),
        BenchmarkCase('all-locked', configured(slots=locked), 'feasible', 2, 300),
        BenchmarkCase('locked-over-budget', configured(slots=locked, budget=Money(100)), 'incomplete', 2, 300),
        BenchmarkCase('repeat-cap', configured(repeat_cap=1), 'incomplete', 1, 300),
        BenchmarkCase('unknown-stock', replace(base, pantry=PantryProjection((),
            (PantrySnapshot(1, 'Unmapped fixture', 1.0, 'bag'),))), 'blocked_inputs', 0, None),
    )
    from planner_benchmark_cases import extended_cases
    from planner_workload_cases import workload_cases
    extended = extended_cases(base, BenchmarkCase)
    competing = next(case.snapshot for case in extended if case.id == 'recipe-id-tie')
    return (*original, *extended, *workload_cases(base, competing, BenchmarkCase))


def _exact(value):
    """Keep fractions exact in JSON rather than rounding benchmark quantities."""
    number = Fraction(value)
    return f'{number.numerator}/{number.denominator}'


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def measure_case(case):
    """Measure one fixed case; prefix costs are explicitly not completed-plan costs."""
    if not isinstance(case, BenchmarkCase):
        raise ValueError('A versioned BenchmarkCase is required.')
    started = perf_counter_ns()
    run = run_greedy_plan(case.snapshot)
    elapsed = perf_counter_ns() - started
    result = run.result
    # For incomplete prefixes use the incumbent trial's purchase accounting.
    purchases = run.final_audit.purchases if run.final_audit is not None else (
        tuple(line.estimate for line in run.evaluation.shopping.lines if line.estimate is not None)
        if run.evaluation.shopping is not None else ())
    stable = {
        'report_version': REPORT_VERSION, 'fixture_version': FIXTURE_VERSION,
        'case_id': case.id, 'algorithm_version': result.request.algorithm_version,
        'input_fingerprint': case.snapshot.fingerprint,
        'status': result.status, 'feasible': result.status == 'feasible',
        'requested_slots': len(result.request.slots), 'filled_slots': len(result.selections),
        'completion': _exact(Fraction(len(result.selections), len(result.request.slots))),
        'cost_scope': 'complete' if not result.unfilled_slots else 'selected-prefix',
        'known_subtotal_cents': result.known_subtotal.amount_cents,
        'total_cents': result.total.amount_cents if result.total is not None else None,
        'recipe_counts': dict(sorted(Counter(item.recipe.recipe_id for item in result.selections).items())),
        'selections': [{'day': item.day, 'slot': item.slot, 'recipe_id': item.recipe.recipe_id,
            'revision': item.recipe.revision, 'servings': _exact(item.servings), 'locked': item.locked}
            for item in result.selections],
        'purchases': [{'ingredient_id': item.purchase.purchased.ingredient_id,
            'dimension': item.purchase.purchased.dimension, 'product_id': item.product.id,
            'package_count': item.purchase.package_count, 'surplus_ticks': _exact(item.purchase.surplus.ticks)}
            for item in purchases],
        'issue_codes': sorted({issue.code for issue in result.issues}),
        'rejection_codes': sorted({issue.code for rejection in result.rejections for issue in rejection.issues}),
        'expectation_passed': (result.status, len(result.selections),
            result.total.amount_cents if result.total is not None else None) == (
                case.expected_status, case.expected_filled, case.expected_total_cents),
    }
    from planner_benchmark_metrics import policy_metrics
    stable['policy_metrics'] = policy_metrics(case.snapshot, result.selections, _exact)
    return {'stable': stable, 'result_fingerprint': sha256(_json(stable).encode()).hexdigest(),
            'runtime_ns': elapsed}


def main():
    """Print measurements; fail the command when a pinned outcome regresses."""
    reports = [measure_case(case) for case in benchmark_cases()]
    print(json.dumps(reports, indent=2, sort_keys=True))
    return 0 if all(report['stable']['expectation_passed'] for report in reports) else 1


if __name__ == '__main__':
    raise SystemExit(main())
