"""Immutable recipe models and exact serving calculations, without persistence.

Ownership and source metadata describe intent; they do not authenticate users or
verify publishing rights. Database services must later validate referenced IDs.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from typing import Iterable

from quantities import Quantity


ServingAmount = str | int | Decimal | Fraction


def _required_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a nonempty string.")
    return value.strip()


def parse_servings(value: ServingAmount) -> Fraction:
    """Parse positive exact servings, rejecting floats and nonfinite values."""
    if isinstance(value, bool) or not isinstance(value, (str, int, Decimal, Fraction)):
        raise ValueError("Servings must be an exact positive number, not a float.")
    if isinstance(value, Fraction):
        result = value
    else:
        try:
            decimal = Decimal(value)
        except (InvalidOperation, ValueError):
            raise ValueError("Servings must be a finite positive number.") from None
        if not decimal.is_finite():
            raise ValueError("Servings must be a finite positive number.")
        result = Fraction(decimal)
    if result <= 0:
        raise ValueError("Servings must be greater than zero.")
    return result


@dataclass(frozen=True)
class RecipeProvenance:
    """Declared source context; imported recipes require a reference and usage note."""

    source_type: str
    attribution: str
    reference: str | None = None
    usage_note: str | None = None

    def __post_init__(self):
        if self.source_type not in ("custom", "imported"):
            raise ValueError("Recipe source type must be custom or imported.")
        object.__setattr__(self, "attribution", _required_text(self.attribution, "Attribution"))
        for field in ("reference", "usage_note"):
            value = getattr(self, field)
            if value is not None:
                object.__setattr__(self, field, _required_text(value, field))
        if self.source_type == "imported" and (self.reference is None or self.usage_note is None):
            raise ValueError("Imported recipes require a source reference and usage note.")


@dataclass(frozen=True)
class RecipeIngredient:
    """One required line, expressed for the recipe's complete base yield."""

    quantity: Quantity
    note: str = ""

    def __post_init__(self):
        if not isinstance(self.quantity, Quantity) or self.quantity.ticks == 0:
            raise ValueError("Recipe ingredient quantities must be positive exact Quantities.")
        if not isinstance(self.note, str):
            raise ValueError("Ingredient note must be text.")


@dataclass(frozen=True)
class Recipe:
    """An owned recipe definition; all ingredient amounts describe base_servings."""

    id: str
    name: str
    owner_id: str
    base_servings: ServingAmount
    ingredients: tuple[RecipeIngredient, ...]
    instructions: tuple[str, ...]
    provenance: RecipeProvenance
    visibility: str = "private"

    def __post_init__(self):
        for field in ("id", "name", "owner_id"):
            object.__setattr__(self, field, _required_text(getattr(self, field), field))
        # Store the yield as a rational value even when given a decimal string.
        object.__setattr__(self, "base_servings", parse_servings(self.base_servings))
        if not isinstance(self.ingredients, tuple) or not self.ingredients:
            raise ValueError("Recipe ingredients must be a nonempty immutable tuple.")
        if not all(isinstance(line, RecipeIngredient) for line in self.ingredients):
            raise ValueError("Every ingredient line must be a RecipeIngredient.")
        if not isinstance(self.instructions, tuple) or not self.instructions:
            raise ValueError("Recipe instructions must be a nonempty immutable tuple.")
        object.__setattr__(self, "instructions", tuple(
            _required_text(step, "Instruction") for step in self.instructions))
        if not isinstance(self.provenance, RecipeProvenance):
            raise ValueError("Recipe provenance is required.")
        if self.visibility not in ("private", "public"):
            raise ValueError("Recipe visibility must be private or public.")
        # Metadata is a design boundary, not an implemented sharing/auth system.
        if self.visibility == "public" and self.provenance.usage_note is None:
            raise ValueError("Public recipes require an explicit usage note.")


@dataclass(frozen=True)
class RecipeSelection:
    """A chosen recipe and requested servings; repeated selections count separately."""

    recipe: Recipe
    servings: ServingAmount

    def __post_init__(self):
        if not isinstance(self.recipe, Recipe):
            raise ValueError("A Recipe is required.")
        object.__setattr__(self, "servings", parse_servings(self.servings))


@dataclass(frozen=True)
class ScaledIngredient:
    """A scaled line retaining fractional ticks until shared demand is combined."""

    ingredient_id: str
    dimension: str
    exact_ticks: Fraction
    note: str


class RecipePrecisionError(ValueError):
    """Combined demand cannot be represented as whole canonical measurement ticks."""


def scale_recipe(recipe: Recipe, requested_servings: ServingAmount) -> tuple[ScaledIngredient, ...]:
    """Scale each line by requested/base servings without rounding or mutation."""
    selection = RecipeSelection(recipe, requested_servings)
    factor = selection.servings / recipe.base_servings
    return tuple(ScaledIngredient(line.quantity.ingredient_id, line.quantity.dimension,
                                  line.quantity.ticks * factor, line.note)
                 for line in recipe.ingredients)


def combined_requirements(selections: Iterable[RecipeSelection]) -> dict[str, Quantity]:
    """Combine exact shared demand across selections before enforcing tick precision.

    Only ingredient identity and compatible dimensions allow aggregation. No
    pantry subtraction, optional ingredients, substitutions, or yield assumptions
    are applied here. The result feeds quantities.missing_quantities directly.
    """
    totals = {}
    for selection in selections:
        if not isinstance(selection, RecipeSelection):
            raise ValueError("Every selection must be a RecipeSelection.")
        for line in scale_recipe(selection.recipe, selection.servings):
            previous = totals.get(line.ingredient_id)
            if previous is not None and previous[0] != line.dimension:
                raise ValueError(f"Incompatible dimensions for ingredient {line.ingredient_id!r}.")
            ticks = (previous[1] if previous else Fraction(0)) + line.exact_ticks
            totals[line.ingredient_id] = (line.dimension, ticks)

    result = {}
    for ingredient_id, (dimension, ticks) in totals.items():
        if ticks.denominator != 1:
            raise RecipePrecisionError(
                f"Combined amount for ingredient {ingredient_id!r} exceeds supported precision; "
                "adjust servings or explicitly review the quantity."
            )
        result[ingredient_id] = Quantity(ingredient_id, dimension, ticks.numerator)
    return result


def recipe_requirements(recipe: Recipe, requested_servings: ServingAmount) -> dict[str, Quantity]:
    """Return one recipe's aggregated exact requirements for requested servings."""
    return combined_requirements((RecipeSelection(recipe, requested_servings),))
