"""Exact nutrition scaling with explicit bases and missing-data coverage.

Pure calculations only: no provider lookup, database access, inferred density,
cooking yield, nutrient derivation, dietary target, or medical recommendation.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from types import MappingProxyType
from typing import Iterable, Mapping

from quantities import Quantity
from recipes import Recipe, ServingAmount, parse_servings, scale_recipe


NUTRIENT_UNITS = MappingProxyType({
    "energy_kcal": "kcal", "protein_g": "g", "carbohydrate_g": "g",
    "fat_g": "g", "fiber_g": "g",
})
ExactNutrient = str | int | Decimal | Fraction | None


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be nonempty text.")
    return value.strip()


def _utc(value, field):
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError(f"{field} must be a timezone-aware datetime.")
    return value.astimezone(timezone.utc)


def _nutrient(value):
    """Keep missing values unknown and normalize only explicit exact numeric input."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (str, int, Decimal, Fraction)):
        raise ValueError("Nutrients require exact nonnegative numbers or None; floats are unsupported.")
    if isinstance(value, Fraction):
        result = value
    else:
        try:
            decimal = Decimal(value)
        except (InvalidOperation, ValueError):
            raise ValueError("Nutrients must be finite nonnegative numbers.") from None
        if not decimal.is_finite():
            raise ValueError("Nutrients must be finite nonnegative numbers.")
        result = Fraction(decimal)
    if result < 0:
        raise ValueError("Nutrients must be nonnegative; missing values use None.")
    return result


@dataclass(frozen=True)
class NutrientValues:
    """Energy is kcal; all macro/fiber fields are grams. None never means zero."""

    energy_kcal: ExactNutrient = None
    protein_g: ExactNutrient = None
    carbohydrate_g: ExactNutrient = None
    fat_g: ExactNutrient = None
    fiber_g: ExactNutrient = None

    def __post_init__(self):
        for field in NUTRIENT_UNITS:
            object.__setattr__(self, field, _nutrient(getattr(self, field)))

    @property
    def complete(self):
        return all(getattr(self, field) is not None for field in NUTRIENT_UNITS)


@dataclass(frozen=True)
class NutritionObservation:
    """Reported nutrients for one explicit ingredient/preparation/quantity basis."""

    id: str
    basis: Quantity
    preparation_state: str
    nutrients: NutrientValues
    source: str
    source_reference: str
    mapping_note: str
    observed_at: datetime
    recorded_at: datetime
    source_version: str | None = None

    def __post_init__(self):
        for field in ("id", "preparation_state", "source", "source_reference", "mapping_note"):
            object.__setattr__(self, field, _text(getattr(self, field), field))
        if self.preparation_state.casefold() in ("unknown", "unspecified"):
            raise ValueError("Nutrition observations require an explicit preparation state.")
        if not isinstance(self.basis, Quantity) or self.basis.ticks == 0:
            raise ValueError("Nutrition basis must be a positive exact Quantity.")
        if not isinstance(self.nutrients, NutrientValues):
            raise ValueError("Explicit NutrientValues are required.")
        if self.source_version is not None:
            object.__setattr__(self, "source_version", _text(self.source_version, "Source version"))
        for field in ("observed_at", "recorded_at"):
            object.__setattr__(self, field, _utc(getattr(self, field), field))
        if self.recorded_at < self.observed_at:
            raise ValueError("Nutrition cannot be recorded before its declared observation time.")


@dataclass(frozen=True)
class NutritionContribution:
    """One exact ingredient amount, selected source, coverage state and scaled values."""

    ingredient_id: str
    dimension: str
    exact_ticks: Fraction
    preparation_state: str | None
    observation: NutritionObservation | None
    values: NutrientValues
    state: str


def _scaled_values(values, factor):
    return NutrientValues(**{field: getattr(values, field) * factor
                             if getattr(values, field) is not None else None
                             for field in NUTRIENT_UNITS})


def _contribution(ingredient_id, dimension, ticks, observation, preparation_state, as_of):
    """Resolve coverage without guessing units, preparation equivalence or source choice."""
    if observation is not None and not isinstance(observation, NutritionObservation):
        raise ValueError("Select a NutritionObservation explicitly or use None.")
    if observation is not None and observation.basis.ingredient_id != ingredient_id:
        raise ValueError("Nutrition observation refers to another canonical ingredient.")
    state, values = "complete", NutrientValues()
    if ticks == 0:
        # No food contributes zero, even when its composition is not available.
        state, values = "not_required", NutrientValues(**{field: 0 for field in NUTRIENT_UNITS})
    elif (not isinstance(preparation_state, str) or not preparation_state.strip()
          or preparation_state.strip().casefold() in ("unknown", "unspecified")):
        state = "missing_preparation_state"
    elif observation is None:
        state = "missing_observation"
    elif observation.observed_at > as_of or observation.recorded_at > as_of:
        state = "future_observation"
    elif observation.preparation_state != preparation_state.strip():
        state = "preparation_mismatch"
    elif observation.basis.dimension != dimension:
        state = "incompatible_dimension"
    else:
        values = _scaled_values(observation.nutrients, ticks / observation.basis.ticks)
        state = "complete" if values.complete else "partial"
    return NutritionContribution(ingredient_id, dimension, ticks, preparation_state, observation, values, state)


def nutrition_for_quantity(quantity: Quantity, observation: NutritionObservation | None, *,
                           preparation_state: str | None, as_of: datetime) -> NutritionContribution:
    """Scale an explicit ingredient quantity using only a compatible source basis."""
    if not isinstance(quantity, Quantity):
        raise ValueError("An explicit Quantity is required.")
    return _contribution(quantity.ingredient_id, quantity.dimension, Fraction(quantity.ticks),
                         observation, preparation_state, _utc(as_of, "Calculation time"))


@dataclass(frozen=True)
class NutritionSummary:
    """Per-nutrient known subtotal and complete total, with explicit missing IDs."""

    contributions: tuple[NutritionContribution, ...]
    known_subtotal: NutrientValues
    total: NutrientValues
    missing_by_nutrient: Mapping[str, tuple[str, ...]]

    @property
    def complete(self):
        return self.total.complete


def combine_nutrition(contributions: Iterable[NutritionContribution]) -> NutritionSummary:
    """Sum independent nutrient coverage; partial protein need not hide known energy."""
    contributions = tuple(contributions)
    if not all(isinstance(item, NutritionContribution) for item in contributions):
        raise ValueError("Every contribution must be a NutritionContribution.")
    known, total, missing = {}, {}, {}
    for field in NUTRIENT_UNITS:
        absent = tuple(sorted({item.ingredient_id for item in contributions if getattr(item.values, field) is None}))
        subtotal = sum((getattr(item.values, field) for item in contributions
                        if getattr(item.values, field) is not None), Fraction(0))
        known[field], total[field], missing[field] = subtotal, None if absent else subtotal, absent
    return NutritionSummary(contributions, NutrientValues(**known), NutrientValues(**total),
                            MappingProxyType(missing))


@dataclass(frozen=True)
class RecipeNutrition:
    recipe_id: str
    requested_servings: Fraction
    summary: NutritionSummary
    per_serving: NutrientValues


def calculate_recipe_nutrition(recipe: Recipe, requested_servings: ServingAmount, *,
                               observations: Mapping[str, NutritionObservation],
                               preparation_states: Mapping[str, str], as_of: datetime) -> RecipeNutrition:
    """Calculate requested recipe totals/per-serving values without quantity rounding.

    Canonical preparation states must be supplied separately; free-text recipe
    notes are never interpreted as evidence of dry/cooked/edible equivalence.
    """
    servings = parse_servings(requested_servings)
    as_of = _utc(as_of, "Calculation time")
    contributions = tuple(_contribution(
        line.ingredient_id, line.dimension, line.exact_ticks,
        observations.get(line.ingredient_id), preparation_states.get(line.ingredient_id), as_of)
        for line in scale_recipe(recipe, servings))
    summary = combine_nutrition(contributions)
    return RecipeNutrition(recipe.id, servings, summary, _scaled_values(summary.total, 1 / servings))
