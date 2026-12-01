"""Versioned weekly workloads and incompatible dimensions, with bounded audits."""
from dataclasses import replace

from ingredients import PantryProjection
from meal_plans import MEAL_SLOTS
from planner_models import PlannerSlot
from products import Money
from quantities import Quantity


def workload_cases(base, competing, case_type):
    """Keep serving/package assumptions fixed while growing assignment space."""
    ref = base.request.slots[0].candidates[0]
    week = tuple(PlannerSlot(day, 'dinner', 1, (ref,)) for day in range(7))
    full = tuple(PlannerSlot(day, slot, 1, (ref,)) for day in range(7) for slot in MEAL_SLOTS)
    candidates = competing.request.slots[0].candidates

    def schedule(snapshot, slots):
        return replace(snapshot, request=replace(snapshot.request, slots=slots, budget=Money(10000)))

    many = tuple(replace(slot, candidates=candidates) for slot in full)
    mostly_locked = tuple(replace(slot, locked=ref) if index else slot for index, slot in enumerate(many))
    product = replace(base.products[0].product, contents=Quantity.from_amount('rice', 500, 'ml'))
    price = replace(base.products[0], product=product, observation=replace(base.products[0].observation,
        package_contents=product.contents))
    return (
        case_type('week-seven-single', schedule(base, week), 'feasible', 7, 600),
        case_type('week-28-single', schedule(base, full), 'feasible', 28, 1800),
        case_type('week-seven-competing', schedule(competing, tuple(replace(slot, candidates=candidates)
            for slot in week)), 'feasible', 7, 600, 128),
        # 2**28 assignments: intentional limited search, not a performance test.
        case_type('week-28-limited', schedule(competing, many), 'feasible', 28, 1800, 32),
        case_type('week-27-locked', schedule(competing, mostly_locked), 'feasible', 28, 1800, 2),
        case_type('pantry-dimension-conflict', replace(base, pantry=PantryProjection(
            (Quantity.from_amount('rice', 100, 'ml'),), ())), 'incomplete', 0, 0),
        case_type('package-dimension-conflict', replace(base, products=(price,)), 'incomplete', 0, 0),
    )
