"""Exact, user-entered targets and pure comparisons of scheduled food.

No database access, target recommendations, implicit period conversion, or
per-person allocation. Application services remain responsible for authorization
and obtaining a consistent, accepted nutrition snapshot.
"""
from dataclasses import dataclass
from fractions import Fraction
from typing import TYPE_CHECKING, Literal

from nutrition import ExactNutrient, NUTRIENT_UNITS, NutrientValues, NutritionSummary

if TYPE_CHECKING:
    from nutrition_service import MealPlanNutritionSnapshot


Period = Literal['daily', 'weekly']


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{field} must be nonempty text.')
    return value.strip()


@dataclass(frozen=True)
class NutrientTarget:
    """Inclusive bounds in the nutrient's fixed unit; blanks mean no bound."""

    nutrient: str
    lower: ExactNutrient = None
    upper: ExactNutrient = None

    def __post_init__(self):
        if not isinstance(self.nutrient, str) or self.nutrient not in NUTRIENT_UNITS:
            raise ValueError('Choose a supported nutrient key.')
        for field in ('lower', 'upper'):
            value = getattr(self, field)
            if isinstance(value, str) and not value.strip():
                value = None
            # Reuse the public nutrition model's exact numeric rules for every
            # nutrient, rather than introducing float/rounding differences.
            normalized = getattr(NutrientValues(**{self.nutrient: value}), self.nutrient)
            object.__setattr__(self, field, normalized)
        if self.lower is None and self.upper is None:
            raise ValueError('A nutrient target needs at least one bound.')
        if self.lower is not None and self.upper is not None and self.lower > self.upper:
            raise ValueError('Lower bound cannot exceed upper bound.')

    @property
    def unit(self):
        return NUTRIENT_UNITS[self.nutrient]


@dataclass(frozen=True)
class NutritionTargetSet:
    """One local owner's explicitly selected bounds for one calendar period."""

    id: str
    owner_id: str
    name: str
    period: Period
    targets: tuple[NutrientTarget, ...]

    def __post_init__(self):
        for field in ('id', 'owner_id', 'name'):
            object.__setattr__(self, field, _text(getattr(self, field), field))
        if self.period not in ('daily', 'weekly'):
            raise ValueError('Target period must be daily or weekly.')
        if not isinstance(self.targets, tuple) or not self.targets or not all(
                isinstance(target, NutrientTarget) for target in self.targets):
            raise ValueError('Targets must be a nonempty tuple of NutrientTarget values.')
        if len({target.nutrient for target in self.targets}) != len(self.targets):
            raise ValueError('Each nutrient can have only one target in a set.')
        # Stable domain order makes output reproducible without changing values.
        order = tuple(NUTRIENT_UNITS)
        object.__setattr__(self, 'targets', tuple(sorted(self.targets, key=lambda target: order.index(target.nutrient))))


@dataclass(frozen=True)
class NutrientComparison:
    nutrient: str
    unit: str
    lower: Fraction | None
    upper: Fraction | None
    known_subtotal: Fraction | None
    total: Fraction | None
    missing_ingredient_ids: tuple[str, ...]
    status: str
    deficit: Fraction | None
    excess: Fraction | None


@dataclass(frozen=True)
class NutritionComparison:
    period: Period
    has_scheduled_food: bool
    nutrients: tuple[NutrientComparison, ...]


def compare_nutrition_summary(summary: NutritionSummary | None, targets: NutritionTargetSet, *,
                              period: Period, has_scheduled_food: bool) -> NutritionComparison:
    """Assess each nutrient independently, never substituting a partial subtotal.

    The schedule flag is explicit because an empty sum's arithmetic zero is not
    evidence of zero food intake. Unscheduled scopes expose no numeric intake.
    """
    if not isinstance(targets, NutritionTargetSet):
        raise ValueError('An explicit NutritionTargetSet is required.')
    if period not in ('daily', 'weekly') or period != targets.period:
        raise ValueError('Comparison period must match the target set exactly.')
    if type(has_scheduled_food) is not bool:
        raise ValueError('Specify whether food is scheduled using a boolean.')
    if summary is not None and not isinstance(summary, NutritionSummary):
        raise ValueError('Use a NutritionSummary or None for an unscheduled scope.')
    if has_scheduled_food and (summary is None or not summary.contributions):
        raise ValueError('Scheduled food requires a nonempty nutrition summary.')
    if not has_scheduled_food and summary is not None and summary.contributions:
        raise ValueError('An unscheduled scope cannot contain food contributions.')
    configured = {target.nutrient: target for target in targets.targets}
    comparisons = []
    for nutrient, unit in NUTRIENT_UNITS.items():
        target = configured.get(nutrient)
        lower, upper = (target.lower, target.upper) if target else (None, None)
        subtotal = getattr(summary.known_subtotal, nutrient) if has_scheduled_food else None
        total = getattr(summary.total, nutrient) if has_scheduled_food else None
        missing = tuple(summary.missing_by_nutrient[nutrient]) if has_scheduled_food else ()
        deficit = excess = None
        if target is None:
            status = 'no_target'
        elif not has_scheduled_food:
            status = 'no_scheduled_food'
        elif total is None or missing:
            status = 'incomplete_data'
        else:
            deficit = max(Fraction(0), lower - total) if lower is not None else Fraction(0)
            excess = max(Fraction(0), total - upper) if upper is not None else Fraction(0)
            status = 'below_minimum' if deficit else 'above_maximum' if excess else 'within_bounds'
        comparisons.append(NutrientComparison(nutrient, unit, lower, upper, subtotal, total,
                                             missing, status, deficit, excess))
    return NutritionComparison(period, has_scheduled_food, tuple(comparisons))


@dataclass(frozen=True)
class DayTargetComparison:
    day: int
    comparison: NutritionComparison


@dataclass(frozen=True)
class PlanTargetComparison:
    """Daily results or one weekly result, with explicit target/plan identity."""

    plan_id: str
    plan_revision: int
    targets: NutritionTargetSet
    days: tuple[DayTargetComparison, ...]
    weekly: NutritionComparison | None
    unplanned_days: tuple[int, ...]


def compare_plan_nutrition(snapshot: 'MealPlanNutritionSnapshot', targets: NutritionTargetSet) -> PlanTargetComparison:
    """Compare an accepted snapshot without rereading recipes, pantry, or sources.

    Ownership agreement here catches mismatched inputs; it is not authentication
    or authorization. Callers must first obtain the plan and targets for the actor.
    """
    if not isinstance(targets, NutritionTargetSet):
        raise ValueError('An explicit NutritionTargetSet is required.')
    if snapshot.review.needs_review:
        raise ValueError('Review changed or unavailable recipes before comparing targets.')
    stored = snapshot.review.stored
    if targets.owner_id != stored.plan.owner_id:
        raise ValueError('Plan and targets must belong to the same local owner.')
    scheduled = {day.day: day for day in snapshot.days}
    if (len(scheduled) != len(snapshot.days) or not scheduled or
            any(type(day) is not int or not 0 <= day <= 6 for day in scheduled) or
            any(not day.meals for day in snapshot.days)):
        raise ValueError('Snapshot must contain unique scheduled days with meals.')
    unplanned = tuple(day for day in range(7) if day not in scheduled)
    if tuple(snapshot.unplanned_days) != unplanned:
        raise ValueError('Snapshot scheduled and unplanned days must agree.')
    if targets.period == 'daily':
        days = tuple(DayTargetComparison(day, compare_nutrition_summary(
            scheduled[day].summary if day in scheduled else None, targets,
            period='daily', has_scheduled_food=day in scheduled)) for day in range(7))
        weekly = None
    else:
        days = ()
        weekly = compare_nutrition_summary(snapshot.summary, targets, period='weekly', has_scheduled_food=True)
    return PlanTargetComparison(stored.plan.id, stored.revision, targets, days, weekly, unplanned)
