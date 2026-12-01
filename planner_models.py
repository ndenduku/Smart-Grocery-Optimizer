"""Pure contracts for the planned greedy baseline; no planning or I/O.

These models validate structure and consistency, not access rights or feasibility.
Frozen evidence, trial evaluation, greedy selection and independent final audit
live in separate modules. PlannerService and planner_routes provide read-only app previews.
"""
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from fractions import Fraction
import re

from meal_plans import MEAL_SLOTS
from products import Money
from recipes import ServingAmount, parse_servings


ALGORITHM_VERSION = 'greedy-v1'
ISSUE_CODES = frozenset({
    'excluded_ingredient', 'ingredient_coverage_unresolved', 'nutrition_missing',
    'quantity_precision', 'dimension_conflict', 'product_missing', 'price_unknown',
    'price_stale', 'price_expired', 'price_future', 'price_ambiguous',
    'estimated_price_disallowed', 'budget_exceeded', 'upper_bound_exceeded',
    'lower_bound_unmet', 'repeat_cap', 'locked_assignment_invalid',
    'pantry_unmapped', 'setup_missing', 'final_audit_failed', 'no_admissible_candidate',
})


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{field} must be nonempty text.')
    return value.strip()


def _integer(value, field, minimum=1):
    if type(value) is not int or value < minimum:
        raise ValueError(f'{field} must be an integer of at least {minimum}.')


def _tuple(values, kind, field):
    if not isinstance(values, tuple) or not all(isinstance(item, kind) for item in values):
        raise ValueError(f'{field} must be an immutable tuple of {kind.__name__} values.')


def _position(day, slot):
    if type(day) is not int or not 0 <= day <= 6 or slot not in MEAL_SLOTS:
        raise ValueError('Use a day from 0 to 6 and an existing meal slot.')
    return day, MEAL_SLOTS.index(slot)


@dataclass(frozen=True)
class PlannerRecipeRef:
    recipe_id: str
    revision: int

    def __post_init__(self):
        object.__setattr__(self, 'recipe_id', _text(self.recipe_id, 'Recipe ID'))
        _integer(self.revision, 'Recipe revision')


@dataclass(frozen=True)
class PlannerPolicyRef:
    """Explicit selected target/profile metadata; services must authorize it."""

    id: str
    owner_id: str
    revision: int

    def __post_init__(self):
        for field in ('id', 'owner_id'):
            object.__setattr__(self, field, _text(getattr(self, field), field))
        _integer(self.revision, 'Policy revision')


@dataclass(frozen=True)
class PlannerProductChoice:
    ingredient_id: str
    product_id: str

    def __post_init__(self):
        for field in ('ingredient_id', 'product_id'):
            object.__setattr__(self, field, _text(getattr(self, field), field))


@dataclass(frozen=True)
class PlannerSlot:
    """Fixed servings and exact allowed revisions, with an optional fixed choice."""

    day: int
    slot: str
    servings: ServingAmount
    candidates: tuple[PlannerRecipeRef, ...]
    locked: PlannerRecipeRef | None = None

    def __post_init__(self):
        _position(self.day, self.slot)
        object.__setattr__(self, 'servings', parse_servings(self.servings))
        _tuple(self.candidates, PlannerRecipeRef, 'Candidates')
        if len(self.candidates) > 100 or len({item.recipe_id for item in self.candidates}) != len(self.candidates):
            raise ValueError('A slot allows at most 100 unique candidate recipe IDs.')
        if self.locked is not None and (not isinstance(self.locked, PlannerRecipeRef) or self.locked not in self.candidates):
            raise ValueError('A lock must match an allowed recipe ID and revision exactly.')
        object.__setattr__(self, 'candidates', tuple(sorted(self.candidates, key=lambda item: item.recipe_id)))


@dataclass(frozen=True)
class PlannerRequest:
    owner_id: str
    week_start: date
    slots: tuple[PlannerSlot, ...]
    store_id: str
    budget: Money
    as_of: datetime
    max_price_age: timedelta
    allow_estimated_prices: bool
    product_choices: tuple[PlannerProductChoice, ...] = ()
    targets: PlannerPolicyRef | None = None
    profile: PlannerPolicyRef | None = None
    repeat_cap: int | None = None
    algorithm_version: str = ALGORITHM_VERSION

    def __post_init__(self):
        for field in ('owner_id', 'store_id'):
            object.__setattr__(self, field, _text(getattr(self, field), field))
        if type(self.week_start) is not date or self.week_start.weekday() != 0:
            raise ValueError('Choose a Monday calendar date.')
        _tuple(self.slots, PlannerSlot, 'Slots')
        if not 1 <= len(self.slots) <= 28 or len({(item.day, item.slot) for item in self.slots}) != len(self.slots):
            raise ValueError('Request 1–28 unique day/slot positions.')
        revisions = {}
        for slot in self.slots:
            for candidate in slot.candidates:
                if candidate.recipe_id in revisions and revisions[candidate.recipe_id] != candidate.revision:
                    raise ValueError('One recipe ID cannot have different revisions across slots.')
                revisions[candidate.recipe_id] = candidate.revision
        if len(revisions) > 100:
            raise ValueError('At most 100 unique candidate recipes are supported per request.')
        if not isinstance(self.budget, Money):
            raise ValueError('Budget requires exact nonnegative USD Money.')
        if not isinstance(self.as_of, datetime) or self.as_of.utcoffset() is None:
            raise ValueError('An explicit timezone-aware evidence cutoff is required.')
        object.__setattr__(self, 'as_of', self.as_of.astimezone(timezone.utc))
        if not isinstance(self.max_price_age, timedelta) or self.max_price_age < timedelta(0):
            raise ValueError('Maximum price age must be an explicit nonnegative timedelta.')
        if type(self.allow_estimated_prices) is not bool:
            raise ValueError('Explicitly allow or reject estimated prices using a boolean.')
        _tuple(self.product_choices, PlannerProductChoice, 'Product choices')
        if (len({item.ingredient_id for item in self.product_choices}) != len(self.product_choices) or
                len({item.product_id for item in self.product_choices}) != len(self.product_choices)):
            raise ValueError('Each ingredient and each package identity must have one explicit mapping.')
        for policy in (self.targets, self.profile):
            if policy is not None and (not isinstance(policy, PlannerPolicyRef) or policy.owner_id != self.owner_id):
                raise ValueError('Selected policy metadata must match the request owner.')
        if self.repeat_cap is not None:
            _integer(self.repeat_cap, 'Repeat cap')
        if self.algorithm_version != ALGORITHM_VERSION:
            raise ValueError('Unsupported planner algorithm version.')
        # Canonical ordering is deterministic; duplicate/conflicting input is
        # rejected before sorting, rather than silently repaired or truncated.
        object.__setattr__(self, 'slots', tuple(sorted(self.slots, key=lambda item: _position(item.day, item.slot))))
        object.__setattr__(self, 'product_choices', tuple(sorted(self.product_choices, key=lambda item: item.ingredient_id)))


@dataclass(frozen=True)
class PlannerRankKey:
    additional_purchase_cents: int
    avoided_match_count: int
    preferred_match_count: int
    recipe_id: str

    def __post_init__(self):
        for field in ('additional_purchase_cents', 'avoided_match_count', 'preferred_match_count'):
            _integer(getattr(self, field), field, 0)
        object.__setattr__(self, 'recipe_id', _text(self.recipe_id, 'Recipe ID'))

    @property
    def key(self):
        """Lower cost/avoid count wins; more preferred matches wins the next tie."""
        return self.additional_purchase_cents, self.avoided_match_count, -self.preferred_match_count, self.recipe_id


@dataclass(frozen=True)
class PlannerSelection:
    day: int
    slot: str
    recipe: PlannerRecipeRef
    servings: ServingAmount
    locked: bool
    rank: PlannerRankKey | None = None

    def __post_init__(self):
        _position(self.day, self.slot)
        if not isinstance(self.recipe, PlannerRecipeRef) or type(self.locked) is not bool:
            raise ValueError('Selection requires an explicit recipe reference and boolean lock state.')
        object.__setattr__(self, 'servings', parse_servings(self.servings))
        if self.locked:
            if self.rank is not None:
                raise ValueError('Locked assignments are not greedily ranked.')
        elif not isinstance(self.rank, PlannerRankKey) or self.rank.recipe_id != self.recipe.recipe_id:
            raise ValueError('An unlocked selection needs its matching recipe rank key.')


@dataclass(frozen=True)
class PlannerIssue:
    code: str
    detail: str

    def __post_init__(self):
        if not isinstance(self.code, str) or self.code not in ISSUE_CODES:
            raise ValueError('Unknown planner issue code.')
        object.__setattr__(self, 'detail', _text(self.detail, 'Issue detail'))


@dataclass(frozen=True)
class PlannerRejection:
    day: int
    slot: str
    recipe: PlannerRecipeRef
    issues: tuple[PlannerIssue, ...]

    def __post_init__(self):
        _position(self.day, self.slot)
        if not isinstance(self.recipe, PlannerRecipeRef):
            raise ValueError('Rejection requires a candidate recipe reference.')
        _tuple(self.issues, PlannerIssue, 'Rejection issues')
        if not self.issues:
            raise ValueError('A rejection must explain at least one failed check.')


@dataclass(frozen=True)
class PlannerAudit:
    passed: bool
    issues: tuple[PlannerIssue, ...] = ()

    def __post_init__(self):
        _tuple(self.issues, PlannerIssue, 'Audit issues')
        if type(self.passed) is not bool or self.passed != (not self.issues):
            raise ValueError('A passed audit has no issues; a failed audit must explain its failures.')


@dataclass(frozen=True)
class PlannerResult:
    """Validated report structure; the producer still must actually audit the plan.

    Fingerprint syntax is checked here; planner_snapshot computes actual hashes.
    Detailed package/nutrient results are currently carried by TrialEvaluation.
    """

    request: PlannerRequest
    input_fingerprint: str
    status: str
    selections: tuple[PlannerSelection, ...]
    known_subtotal: Money
    total: Money | None
    rejections: tuple[PlannerRejection, ...] = ()
    issues: tuple[PlannerIssue, ...] = ()
    audit: PlannerAudit | None = None

    def __post_init__(self):
        if not isinstance(self.request, PlannerRequest):
            raise ValueError('Result requires the explicit planner request.')
        if not isinstance(self.input_fingerprint, str) or not re.fullmatch(r'[0-9a-f]{64}', self.input_fingerprint):
            raise ValueError('Input fingerprint must be a lowercase SHA-256 hexadecimal string.')
        if self.status not in ('feasible', 'incomplete', 'blocked_inputs'):
            raise ValueError('Unknown planner result status.')
        _tuple(self.selections, PlannerSelection, 'Selections')
        _tuple(self.rejections, PlannerRejection, 'Rejections')
        _tuple(self.issues, PlannerIssue, 'Result issues')
        if self.audit is not None and not isinstance(self.audit, PlannerAudit):
            raise ValueError('Audit must be PlannerAudit or None.')
        if self.audit is not None and self.audit.passed and self.status != 'feasible':
            raise ValueError('Only a feasible completed report can carry a passed final audit.')
        if not isinstance(self.known_subtotal, Money) or (self.total is not None and
                (not isinstance(self.total, Money) or self.total != self.known_subtotal)):
            raise ValueError('Known subtotal requires Money; a known total must equal that subtotal.')
        slots = {(item.day, item.slot): item for item in self.request.slots}
        selected = {}
        for item in self.selections:
            position = item.day, item.slot
            slot = slots.get(position)
            if position in selected or slot is None or item.recipe not in slot.candidates or item.servings != slot.servings:
                raise ValueError('Selections must uniquely match requested slots, servings, and recipe revisions.')
            if item.locked != (slot.locked is not None) or (slot.locked is not None and item.recipe != slot.locked):
                raise ValueError('Locked assignments must remain exactly as requested.')
            selected[position] = item
        if any(slot.locked is not None and position not in selected for position, slot in slots.items()):
            raise ValueError('Even incomplete results must retain every locked assignment.')
        for rejection in self.rejections:
            slot = slots.get((rejection.day, rejection.slot))
            if slot is None or rejection.recipe not in slot.candidates:
                raise ValueError('Rejections must reference a requested slot and allowed recipe revision.')
        filled = len(selected) == len(slots)
        if self.status == 'feasible':
            if not filled or self.audit is None or not self.audit.passed or self.issues or self.total is None:
                raise ValueError('Feasible reports need every slot, a passed audit, no global issues, and a known total.')
            if self.total.amount_cents > self.request.budget.amount_cents:
                raise ValueError('A feasible report cannot exceed the entered budget.')
            if self.request.repeat_cap is not None and any(
                    sum(item.recipe == candidate.recipe for item in self.selections) > self.request.repeat_cap
                    for candidate in self.selections):
                raise ValueError('A feasible report cannot violate the repeat cap.')
        elif self.status == 'blocked_inputs':
            if not self.issues or self.total is not None or self.audit is not None:
                raise ValueError('Blocked inputs require explanations, an unknown total, and no completed audit.')
        else:
            failed_audit = self.audit is not None and not self.audit.passed
            if not (self.issues or self.rejections or failed_audit) or (filled and not failed_audit):
                raise ValueError('Incomplete reports require reasons; a fully filled failure needs a failed audit.')
        object.__setattr__(self, 'selections', tuple(sorted(self.selections, key=lambda item: _position(item.day, item.slot))))

    @property
    def unfilled_slots(self):
        selected = {(item.day, item.slot) for item in self.selections}
        return tuple(item for item in self.request.slots if (item.day, item.slot) not in selected)
