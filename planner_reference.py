"""Bounded exhaustive diagnostic over frozen recipe choices; no I/O or pruning."""
from dataclasses import dataclass
from fractions import Fraction
from itertools import islice, product
from math import prod

from planner_audit import audit_plan
from planner_models import PlannerRankKey, PlannerSelection
from planner_snapshot import PlannerSnapshot
from products import Money


REFERENCE_VERSION = 'exhaustive-cost-v1'


@dataclass(frozen=True)
class ReferenceAssignment:
    """A reference choice has no greedy marginal-cost ranking."""
    day: int
    slot: str
    recipe_id: str
    recipe_revision: int
    servings: Fraction
    locked: bool


@dataclass(frozen=True)
class ReferenceResult:
    input_fingerprint: str
    status: str
    total_combinations: int
    examined_combinations: int
    feasible_combinations: int
    assignments: tuple[ReferenceAssignment, ...]
    best_total: Money | None
    rejection_codes: tuple[str, ...]

    @property
    def complete(self):
        return self.examined_combinations == self.total_combinations


def exhaustive_reference(snapshot, *, max_combinations=10000):
    """Audit at most the configured number of complete Cartesian assignments.

    No prefix feasibility pruning: lower nutrient bounds and fractional quantities
    may become valid only in the combined complete assignment. A limited search
    can retain a feasible incumbent but never certifies its minimum cost.
    """
    if not isinstance(snapshot, PlannerSnapshot):
        raise ValueError('An explicit frozen PlannerSnapshot is required.')
    if type(max_combinations) is not int or not 1 <= max_combinations <= 100000:
        raise ValueError('Combination limit must be a whole number from 1 to 100000.')
    slots = snapshot.request.slots
    choices = tuple((slot.locked,) if slot.locked else slot.candidates for slot in slots)
    total = prod(len(items) for items in choices)
    examined = feasible = 0
    best_key, best_choices, best_total = None, (), None
    issues = set()
    for refs in islice(product(*choices), max_combinations):
        # The auditor's existing input type requires rank metadata on free slots.
        # These zero placeholders are ignored by the audit and never exposed as
        # reference rankings; reference assignments below carry no rank field.
        selections = tuple(PlannerSelection(slot.day, slot.slot, ref, slot.servings,
            slot.locked is not None, None if slot.locked else PlannerRankKey(0, 0, 0, ref.recipe_id))
            for slot, ref in zip(slots, refs))
        audited = audit_plan(snapshot, selections)
        examined += 1
        if not audited.audit.passed or audited.total is None:
            issues.update(issue.code for issue in audited.audit.issues)
            continue
        feasible += 1
        key = (audited.total.amount_cents, tuple(ref.recipe_id for ref in refs))
        if best_key is None or key < best_key:
            best_key, best_total = key, audited.total
            best_choices = tuple(ReferenceAssignment(slot.day, slot.slot, ref.recipe_id,
                ref.revision, slot.servings, slot.locked is not None) for slot, ref in zip(slots, refs))
    status = 'limit_reached' if examined < total else 'minimum_found' if best_total is not None else 'no_feasible_assignment'
    return ReferenceResult(snapshot.fingerprint, status, total, examined, feasible,
        best_choices, best_total, tuple(sorted(issues)))
