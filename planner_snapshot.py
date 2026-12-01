"""Frozen explicit planning evidence and canonical fingerprints, without I/O.

PlannerService authorizes and loads one coherent database snapshot for app previews.
These constructors validate supplied evidence; they cannot certify its provenance.
"""
from dataclasses import dataclass, fields, is_dataclass
from datetime import date, datetime, timedelta, timezone
from fractions import Fraction
from hashlib import sha256
import json
import math

from dietary import DietaryProfile, IngredientIdentitySnapshot, RecipeIngredientReview
from ingredients import PantryProjection, PantrySnapshot
from nutrition import NutritionObservation
from nutrition_targets import NutritionTargetSet
from planner_models import PlannerPolicyRef, PlannerRequest
from products import PriceObservation, ProductPackage, Store, assess_price
from quantities import Quantity
from recipes import Recipe


SNAPSHOT_VERSION = 'planner-evidence-v1'


def _utc(value):
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError('Evidence timestamps must be timezone-aware.')
    return value.astimezone(timezone.utc)


def _positive(value):
    if type(value) is not int or value <= 0:
        raise ValueError('Evidence revisions must be positive integers.')


def _ordered(values, kind, key):
    if not isinstance(values, tuple) or not all(isinstance(item, kind) for item in values):
        raise ValueError(f'Evidence requires an immutable tuple of {kind.__name__} values.')
    if len({key(item) for item in values}) != len(values):
        raise ValueError('Evidence identities cannot be duplicated.')
    return tuple(sorted(values, key=key))


@dataclass(frozen=True)
class PlannerRecipeEvidence:
    recipe: Recipe
    revision: int

    def __post_init__(self):
        if not isinstance(self.recipe, Recipe):
            raise ValueError('Explicit Recipe evidence is required.')
        _positive(self.revision)


@dataclass(frozen=True)
class PlannerPriceEvidence:
    """One explicit package and catalog quote selection, including rejection state."""

    product: ProductPackage
    product_stored_at: datetime
    state: str
    observation: PriceObservation | None = None
    observation_stored_at: datetime | None = None

    def __post_init__(self):
        if not isinstance(self.product, ProductPackage):
            raise ValueError('Explicit package evidence is required.')
        object.__setattr__(self, 'product_stored_at', _utc(self.product_stored_at))
        if self.state not in ('fresh', 'stale', 'expired', 'future', 'unknown', 'ambiguous'):
            raise ValueError('Unknown catalog price selection state.')
        if self.state in ('unknown', 'ambiguous'):
            if self.observation is not None or self.observation_stored_at is not None:
                raise ValueError('Unknown/ambiguous selections cannot choose an observation.')
        else:
            if not isinstance(self.observation, PriceObservation):
                raise ValueError('A classified quote requires its observation.')
            object.__setattr__(self, 'observation_stored_at', _utc(self.observation_stored_at))
            if (self.observation.product_id != self.product.id or self.observation.store_id != self.product.store_id
                    or self.observation.package_contents != self.product.contents):
                raise ValueError('Quote must match the exact product, store and package basis.')


@dataclass(frozen=True)
class PlannerNutritionEvidence:
    observation: NutritionObservation
    stored_at: datetime
    reviewed_identity: IngredientIdentitySnapshot
    review_revision: int
    reviewed_at: datetime
    review_note: str
    state: str = 'selected'

    def __post_init__(self):
        if not isinstance(self.observation, NutritionObservation) or not isinstance(self.reviewed_identity, IngredientIdentitySnapshot):
            raise ValueError('Explicit nutrition observation and reviewed identity are required.')
        if self.observation.basis.ingredient_id != self.reviewed_identity.ingredient_id:
            raise ValueError('Nutrition review must refer to the observation ingredient.')
        _positive(self.review_revision)
        for field in ('stored_at', 'reviewed_at'):
            object.__setattr__(self, field, _utc(getattr(self, field)))
        if not isinstance(self.review_note, str) or not self.review_note.strip():
            raise ValueError('Nutrition review note is required.')
        if self.state not in ('selected', 'ingredient_changed', 'observation_unavailable'):
            raise ValueError('Unknown nutrition selection state.')


@dataclass(frozen=True)
class PlannerReviewEvidence:
    review: RecipeIngredientReview
    revision: int
    reviewed_at: datetime

    def __post_init__(self):
        if not isinstance(self.review, RecipeIngredientReview):
            raise ValueError('Explicit ingredient review is required.')
        _positive(self.revision)
        object.__setattr__(self, 'reviewed_at', _utc(self.reviewed_at))


@dataclass(frozen=True)
class PlannerPolicyEvidence:
    value: NutritionTargetSet | DietaryProfile
    revision: int
    updated_at: datetime

    def __post_init__(self):
        if not isinstance(self.value, (NutritionTargetSet, DietaryProfile)):
            raise ValueError('Explicit target set or dietary profile is required.')
        _positive(self.revision)
        object.__setattr__(self, 'updated_at', _utc(self.updated_at))


@dataclass(frozen=True)
class PlannerSnapshot:
    request: PlannerRequest
    recipes: tuple[PlannerRecipeEvidence, ...]
    ingredients: tuple[IngredientIdentitySnapshot, ...]
    pantry: PantryProjection
    store: Store
    store_stored_at: datetime
    products: tuple[PlannerPriceEvidence, ...] = ()
    nutrition: tuple[PlannerNutritionEvidence, ...] = ()
    reviews: tuple[PlannerReviewEvidence, ...] = ()
    targets: PlannerPolicyEvidence | None = None
    profile: PlannerPolicyEvidence | None = None

    def __post_init__(self):
        if not isinstance(self.request, PlannerRequest) or not isinstance(self.store, Store) or self.store.id != self.request.store_id:
            raise ValueError('Snapshot store must match an explicit request.')
        object.__setattr__(self, 'store_stored_at', _utc(self.store_stored_at))
        if self.store_stored_at > self.request.as_of:
            raise ValueError('Store was not available at the cutoff.')
        for field, kind, key in (
            ('recipes', PlannerRecipeEvidence, lambda item: item.recipe.id),
            ('ingredients', IngredientIdentitySnapshot, lambda item: item.ingredient_id),
            ('products', PlannerPriceEvidence, lambda item: item.product.id),
            ('nutrition', PlannerNutritionEvidence, lambda item: item.observation.basis.ingredient_id),
            ('reviews', PlannerReviewEvidence, lambda item: item.review.recipe_id)):
            object.__setattr__(self, field, _ordered(getattr(self, field), kind, key))
        expected = {item.recipe_id: item.revision for slot in self.request.slots for item in slot.candidates}
        if {item.recipe.id: item.revision for item in self.recipes} != expected:
            raise ValueError('Snapshot recipes must exactly match requested candidate revisions.')
        catalog = {item.ingredient_id: item for item in self.ingredients}
        for item in self.recipes:
            if item.recipe.owner_id != self.request.owner_id and item.recipe.visibility != 'public':
                raise ValueError('Foreign private recipe cannot be supplied to this owner.')
            if any(line.quantity.ingredient_id not in catalog for line in item.recipe.ingredients):
                raise ValueError('Recipe canonical ingredient evidence is missing.')
        if not isinstance(self.pantry, PantryProjection):
            raise ValueError('Explicit pantry projection is required.')
        if not isinstance(self.pantry.quantities, tuple) or not all(isinstance(item, Quantity) for item in self.pantry.quantities):
            raise ValueError('Pantry quantities must be an immutable tuple.')
        if not isinstance(self.pantry.unmapped_items, tuple) or not all(isinstance(item, PantrySnapshot) for item in self.pantry.unmapped_items):
            raise ValueError('Unmapped pantry evidence must be an immutable tuple.')
        for item in self.pantry.unmapped_items:
            if (type(item.id) is not int or item.id <= 0 or not isinstance(item.name, str) or not item.name.strip()
                    or not isinstance(item.unit, str) or not item.unit.strip() or type(item.quantity) not in (int, float)
                    or not 0 <= item.quantity <= 1000000):
                raise ValueError('Unmapped pantry evidence must have valid legacy identity and quantity fields.')
        unmapped = _ordered(self.pantry.unmapped_items, PantrySnapshot, lambda item: item.id)
        quantities = tuple(sorted(self.pantry.quantities, key=lambda item: (item.ingredient_id, item.dimension, item.ticks)))
        object.__setattr__(self, 'pantry', PantryProjection(quantities, unmapped))
        choices = {item.product_id: item.ingredient_id for item in self.request.product_choices}
        for item in self.products:
            product = item.product
            if product.store_id != self.store.id or choices.get(product.id) != product.contents.ingredient_id:
                raise ValueError('Package evidence must match the requested explicit ingredient/store choice.')
            if item.product_stored_at < self.store_stored_at or max(product.reviewed_at, item.product_stored_at) > self.request.as_of:
                raise ValueError('Package evidence was not available at the cutoff.')
            if item.observation is not None:
                if item.observation_stored_at < item.product_stored_at or item.observation_stored_at > self.request.as_of:
                    raise ValueError('Quote storage must follow package registration and precede the cutoff.')
                if assess_price(item.observation, as_of=self.request.as_of, max_age=self.request.max_price_age).state != item.state:
                    raise ValueError('Declared quote state disagrees with the frozen cutoff/policy.')
        for item in self.nutrition:
            identity = item.observation.basis.ingredient_id
            if identity not in catalog or max(item.stored_at, item.reviewed_at) > self.request.as_of:
                raise ValueError('Nutrition evidence is unknown or was unavailable at the cutoff.')
            if item.state == 'selected' and (item.reviewed_identity != catalog[identity]
                    or item.observation.preparation_state != catalog[identity].preparation_state
                    or max(item.observation.observed_at, item.observation.recorded_at, item.stored_at) > item.reviewed_at):
                raise ValueError('Selected nutrition must have a current identity and evidence available when reviewed.')
        for item in self.reviews:
            if (item.review.recipe_id not in expected or item.review.reviewer_owner_id != self.request.owner_id
                    or item.reviewed_at > self.request.as_of):
                raise ValueError('Ingredient review is foreign or unavailable at the cutoff.')
        for name, kind in (('targets', NutritionTargetSet), ('profile', DietaryProfile)):
            reference, evidence = getattr(self.request, name), getattr(self, name)
            if reference is None:
                if evidence is not None:
                    raise ValueError('Unselected policies cannot be injected into a snapshot.')
            elif (not isinstance(evidence, PlannerPolicyEvidence) or not isinstance(evidence.value, kind)
                    or PlannerPolicyRef(evidence.value.id, evidence.value.owner_id, evidence.revision) != reference
                    or evidence.updated_at > self.request.as_of):
                raise ValueError('Policy evidence must match the selected ID, owner, revision and cutoff.')

    @property
    def fingerprint(self):
        return sha256(canonical_snapshot_json(self).encode('utf-8')).hexdigest()


def _canonical(value):
    """Tagged exact values avoid repr, float formatting, and local timezone drift."""
    if is_dataclass(value):
        return {'type': type(value).__name__, 'fields': {field.name: _canonical(getattr(value, field.name)) for field in fields(value)}}
    if isinstance(value, Fraction):
        return {'fraction': [value.numerator, value.denominator]}
    if isinstance(value, datetime):
        return {'utc': _utc(value).isoformat(timespec='microseconds')}
    if isinstance(value, date):
        return {'date': value.isoformat()}
    if isinstance(value, timedelta):
        return {'microseconds': (value.days * 86400 + value.seconds) * 1000000 + value.microseconds}
    if isinstance(value, tuple):
        return [_canonical(item) for item in value]
    if type(value) is float and math.isfinite(value):
        # Only legacy unmapped pantry quantities have floats. Preserve the actual
        # binary value rather than pretending it is an exact recipe amount.
        return {'legacy_float_hex': value.hex()}
    if value is None or type(value) in (str, int, bool):
        return value
    raise ValueError('Unsupported value in canonical planning evidence.')


def canonical_snapshot_json(snapshot):
    if not isinstance(snapshot, PlannerSnapshot):
        raise ValueError('A validated PlannerSnapshot is required.')
    return json.dumps({'schema': SNAPSHOT_VERSION, 'snapshot': _canonical(snapshot)},
                      sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)
