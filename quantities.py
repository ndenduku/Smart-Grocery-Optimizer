"""Pure ingredient calculations; no database access or inventory modifications.

Callers must supply reviewed ingredient IDs and explicit supported units. This
module never infers identity, density, package contents, or legacy unit meanings.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from types import MappingProxyType
from typing import Iterable


@dataclass(frozen=True)
class Unit:
    """A measurement dimension and its integer ticks per unit."""

    dimension: str
    ticks_per_unit: int


# Canonical ticks are mg, microliters, and thousandths of an item. The catalog
# intentionally excludes ambiguous names and package descriptions like "bag".
UNITS = MappingProxyType({
    "mg": Unit("mass", 1),
    "g": Unit("mass", 1000),
    "kg": Unit("mass", 1000000),
    "ml": Unit("volume", 1000),
    "l": Unit("volume", 1000000),
    "each": Unit("count", 1000),
})
DIMENSIONS = frozenset(unit.dimension for unit in UNITS.values())


def _unit(code: str) -> Unit:
    """Fail explicitly for unsupported units rather than guessing a conversion."""
    try:
        return UNITS[code]
    except (KeyError, TypeError):
        raise ValueError(f"Unsupported unit: {code!r}.") from None


@dataclass(frozen=True)
class Quantity:
    """An immutable amount belonging to one canonical ingredient and dimension."""

    ingredient_id: str
    dimension: str
    ticks: int

    def __post_init__(self):
        # Validate direct construction too, so callers cannot bypass invariants.
        if not isinstance(self.ingredient_id, str) or not self.ingredient_id.strip():
            raise ValueError("A nonempty canonical ingredient ID is required.")
        if self.dimension not in DIMENSIONS:
            raise ValueError("Unknown measurement dimension.")
        if type(self.ticks) is not int or self.ticks < 0:
            raise ValueError("Quantity ticks must be a nonnegative integer.")

    @classmethod
    def from_amount(cls, ingredient_id: str, amount: str | int | Decimal,
                    unit: str) -> "Quantity":
        """Normalize an exact decimal amount; reject lost precision and floats."""
        definition = _unit(unit)
        # Floats may already contain rounding errors before reaching this layer.
        if isinstance(amount, bool) or not isinstance(amount, (str, int, Decimal)):
            raise ValueError("Use a decimal string, integer, or Decimal for amounts.")
        try:
            decimal = Decimal(amount)
        except (InvalidOperation, ValueError):
            raise ValueError("Quantity must be a finite nonnegative number.") from None
        if not decimal.is_finite() or decimal < 0:
            raise ValueError("Quantity must be a finite nonnegative number.")

        # Fraction avoids Decimal context rounding when scaling large values.
        ticks = Fraction(decimal) * definition.ticks_per_unit
        if ticks.denominator != 1:
            raise ValueError("Quantity exceeds the supported measurement precision.")
        return cls(ingredient_id, definition.dimension, ticks.numerator)

    def amount_in(self, unit: str) -> Fraction:
        """Return an exact value in a compatible unit, without display rounding."""
        definition = _unit(unit)
        if self.dimension != definition.dimension:
            raise ValueError("Cannot convert between measurement dimensions.")
        return Fraction(self.ticks, definition.ticks_per_unit)


def _require_compatible(left: Quantity, right: Quantity):
    """Never combine different ingredients or infer a cross-dimension mapping."""
    if left.ingredient_id != right.ingredient_id:
        raise ValueError("Quantities must refer to the same ingredient.")
    if left.dimension != right.dimension:
        raise ValueError("Ingredient quantities use incompatible dimensions.")


def aggregate_quantities(quantities: Iterable[Quantity]) -> dict[str, Quantity]:
    """Combine recipe lines or pantry holdings by canonical ingredient ID."""
    totals = {}
    for quantity in quantities:
        previous = totals.get(quantity.ingredient_id)
        if previous is not None:
            _require_compatible(previous, quantity)
            quantity = Quantity(quantity.ingredient_id, quantity.dimension,
                                previous.ticks + quantity.ticks)
        totals[quantity.ingredient_id] = quantity
    return totals


def missing_quantities(requirements: Iterable[Quantity],
                       pantry: Iterable[Quantity]) -> dict[str, Quantity]:
    """Return positive shortfalls after allocating each pantry amount once.

    This is a projection: inputs remain unchanged and no inventory is consumed.
    Incompatible demand/stock raises an error for the caller to resolve explicitly.
    """
    required = aggregate_quantities(requirements)
    available = aggregate_quantities(pantry)
    missing = {}
    for ingredient_id, quantity in required.items():
        stock = available.get(ingredient_id)
        if stock is not None:
            _require_compatible(quantity, stock)
        shortfall = max(0, quantity.ticks - (stock.ticks if stock is not None else 0))
        if shortfall:
            missing[ingredient_id] = Quantity(ingredient_id, quantity.dimension, shortfall)
    return missing


@dataclass(frozen=True)
class PackagePurchase:
    """A purchase projection for one package size; no prices or product matching."""

    package_count: int
    purchased: Quantity
    surplus: Quantity


def plan_purchase(required: Quantity, package_size: Quantity) -> PackagePurchase:
    """Cover a missing quantity with whole packages and report unused contents."""
    _require_compatible(required, package_size)
    if package_size.ticks == 0:
        raise ValueError("Package contents must be greater than zero.")
    # Integer ceiling division buys enough packages without floating-point error.
    count = (required.ticks + package_size.ticks - 1) // package_size.ticks
    purchased_ticks = count * package_size.ticks
    return PackagePurchase(
        package_count=count,
        purchased=Quantity(required.ingredient_id, required.dimension, purchased_ticks),
        surplus=Quantity(required.ingredient_id, required.dimension,
                         purchased_ticks - required.ticks),
    )
