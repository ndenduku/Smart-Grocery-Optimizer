"""Pure store/package/price models and estimates; no catalog I/O or product selection.

Callers explicitly choose products and observations. Declared verified prices and
reviewed mappings are provenance claims, not independent checks by this module.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Mapping

from groceries import GroceryPreview
from quantities import PackagePurchase, Quantity, plan_purchase


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be nonempty text.")
    return value.strip()


def _utc(value, field):
    """Reject ambiguous timestamps and normalize explicit offsets to UTC."""
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError(f"{field} must be a timezone-aware datetime.")
    return value.astimezone(timezone.utc)


def _currency(value):
    # The current app uses USD cents. Do not pretend all currencies share a scale
    # or silently introduce exchange rates before a currency model is approved.
    if value != "USD":
        raise ValueError("Only USD is supported by the current cents model.")
    return value


@dataclass(frozen=True)
class Money:
    amount_cents: int
    currency: str = "USD"

    def __post_init__(self):
        if type(self.amount_cents) is not int or self.amount_cents < 0:
            raise ValueError("Money must use nonnegative integer cents.")
        _currency(self.currency)


@dataclass(frozen=True)
class Store:
    """A specific store/location context, not a chain-wide price assumption."""

    id: str
    name: str
    location: str
    currency: str = "USD"

    def __post_init__(self):
        for field in ("id", "name", "location"):
            object.__setattr__(self, field, _text(getattr(self, field), field))
        _currency(self.currency)


@dataclass(frozen=True)
class ProductPackage:
    """Explicit total contents of one purchasable package for one ingredient."""

    id: str
    store_id: str
    name: str
    contents: Quantity
    mapping_note: str
    mapping_source: str
    reviewed_at: datetime

    def __post_init__(self):
        for field in ("id", "store_id", "name", "mapping_note", "mapping_source"):
            object.__setattr__(self, field, _text(getattr(self, field), field))
        if not isinstance(self.contents, Quantity) or self.contents.ticks == 0:
            raise ValueError("A package must have positive, explicitly mapped contents.")
        object.__setattr__(self, "reviewed_at", _utc(self.reviewed_at, "Mapping review time"))


@dataclass(frozen=True)
class PriceObservation:
    """A whole-package regular pre-tax price with explicit basis and provenance."""

    id: str
    store_id: str
    product_id: str
    package_contents: Quantity
    price: Money
    status: str
    source: str
    source_reference: str
    observed_at: datetime
    recorded_at: datetime
    valid_until: datetime | None = None
    price_basis: str = "regular_before_tax"

    def __post_init__(self):
        for field in ("id", "store_id", "product_id", "source", "source_reference"):
            object.__setattr__(self, field, _text(getattr(self, field), field))
        if not isinstance(self.package_contents, Quantity) or self.package_contents.ticks == 0:
            raise ValueError("Price observations require the exact positive package contents.")
        if not isinstance(self.price, Money):
            raise ValueError("An explicit Money price is required; missing prices are not zero.")
        if self.status not in ("estimated", "verified"):
            raise ValueError("Price status must be estimated or verified.")
        if self.price_basis != "regular_before_tax":
            raise ValueError("Only unconditional regular pre-tax package prices are supported.")
        for field in ("observed_at", "recorded_at"):
            object.__setattr__(self, field, _utc(getattr(self, field), field))
        if self.recorded_at < self.observed_at:
            raise ValueError("A price cannot be recorded before it was observed.")
        if self.valid_until is not None:
            object.__setattr__(self, "valid_until", _utc(self.valid_until, "Expiry time"))
            if self.valid_until <= self.observed_at:
                raise ValueError("Price validity must end after its observation time.")


@dataclass(frozen=True)
class PriceAssessment:
    """Freshness is separate from the observation's estimated/verified provenance."""

    state: str
    observation: PriceObservation | None


def assess_price(observation: PriceObservation | None, *, as_of: datetime,
                 max_age: timedelta) -> PriceAssessment:
    """Classify unknown/future/expired/stale/fresh without consulting a hidden clock."""
    as_of = _utc(as_of, "Estimate time")
    if not isinstance(max_age, timedelta) or max_age < timedelta(0):
        raise ValueError("An explicit nonnegative maximum price age is required.")
    if observation is None:
        return PriceAssessment("unknown", None)
    if not isinstance(observation, PriceObservation):
        raise ValueError("A PriceObservation or None is required.")
    if as_of < observation.observed_at or as_of < observation.recorded_at:
        return PriceAssessment("future", observation)
    if observation.valid_until is not None and as_of >= observation.valid_until:
        return PriceAssessment("expired", observation)
    if as_of - observation.observed_at > max_age:
        return PriceAssessment("stale", observation)
    return PriceAssessment("fresh", observation)


@dataclass(frozen=True)
class PurchaseEstimate:
    product: ProductPackage
    purchase: PackagePurchase
    price_assessment: PriceAssessment
    total: Money | None

    @property
    def uses_estimated_price(self):
        return (self.purchase.package_count > 0 and self.total is not None
                and self.price_assessment.observation is not None
                and self.price_assessment.observation.status == "estimated")


def estimate_purchase(required: Quantity, product: ProductPackage, *, store: Store,
                      observation: PriceObservation | None, as_of: datetime,
                      max_price_age: timedelta) -> PurchaseEstimate:
    """Round one shortfall to packages, then price only a fresh matching observation."""
    as_of = _utc(as_of, "Estimate time")
    if not isinstance(store, Store) or not isinstance(product, ProductPackage):
        raise ValueError("An explicit store and product package are required.")
    if product.store_id != store.id:
        raise ValueError("Product does not belong to the selected store.")
    if product.reviewed_at > as_of:
        raise ValueError("Product mapping was not available at the estimate time.")
    assessment = assess_price(observation, as_of=as_of, max_age=max_price_age)
    if observation is not None:
        if (observation.store_id != store.id or observation.product_id != product.id
                or observation.package_contents != product.contents):
            raise ValueError("Price observation does not match this store, product, and package basis.")
        if observation.price.currency != store.currency:
            raise ValueError("Price currency does not match the selected store.")
    purchase = plan_purchase(required, product.contents)
    # Zero demand needs no purchase. Otherwise an unusable quote leaves cost unknown.
    total = Money(0, store.currency) if purchase.package_count == 0 else None
    if purchase.package_count and assessment.state == "fresh":
        total = Money(purchase.package_count * observation.price.amount_cents, store.currency)
    return PurchaseEstimate(product, purchase, assessment, total)


@dataclass(frozen=True)
class ShoppingLine:
    ingredient_id: str
    missing: Quantity | None
    estimate: PurchaseEstimate | None
    cost: Money | None
    issue: str | None = None


@dataclass(frozen=True)
class ShoppingEstimate:
    """A known subtotal is not a complete total when any required input is unresolved."""

    lines: tuple[ShoppingLine, ...]
    known_subtotal: Money
    total: Money | None
    inventory_complete: bool
    as_of: datetime

    @property
    def contains_estimated_prices(self):
        return any(line.estimate is not None and line.estimate.uses_estimated_price for line in self.lines)


def build_shopping_estimate(preview: GroceryPreview, *, store: Store,
                            selected_products: Mapping[str, ProductPackage],
                            observations: Mapping[str, PriceObservation],
                            as_of: datetime, max_price_age: timedelta) -> ShoppingEstimate:
    """Estimate explicitly chosen products; never auto-select a cheaper or guessed match."""
    if not isinstance(preview, GroceryPreview) or not isinstance(store, Store):
        raise ValueError("A grocery preview and selected store are required.")
    as_of = _utc(as_of, "Estimate time")
    # Validate policy even when the preview requires no priced purchases.
    assess_price(None, as_of=as_of, max_age=max_price_age)
    lines = []
    for line in preview.lines:
        ingredient_id = line.required.ingredient_id
        if line.missing is None:
            lines.append(ShoppingLine(ingredient_id, None, None, None, "pantry_quantity_unresolved"))
        elif line.missing.ticks == 0:
            lines.append(ShoppingLine(ingredient_id, line.missing, None, Money(0, store.currency)))
        elif ingredient_id not in selected_products:
            lines.append(ShoppingLine(ingredient_id, line.missing, None, None, "no_product_selected"))
        else:
            product = selected_products[ingredient_id]
            estimate = estimate_purchase(line.missing, product, store=store,
                                         observation=observations.get(product.id), as_of=as_of,
                                         max_price_age=max_price_age)
            issue = None if estimate.total is not None else "price_" + estimate.price_assessment.state
            lines.append(ShoppingLine(ingredient_id, line.missing, estimate, estimate.total, issue))
    subtotal = Money(sum(line.cost.amount_cents for line in lines if line.cost is not None), store.currency)
    complete = preview.complete and all(line.cost is not None for line in lines)
    return ShoppingEstimate(tuple(lines), subtotal, subtotal if complete else None, preview.complete, as_of)
