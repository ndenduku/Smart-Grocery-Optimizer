"""Pure explicit ingredient rules; no inferred diets, I/O, or automatic enforcement.

Callers must authorize recipe access before assessment. Owner metadata and manual
coverage declarations do not authenticate users or verify product composition.
"""
from dataclasses import dataclass
from fractions import Fraction
from typing import Mapping

from recipes import Recipe, parse_servings, scale_recipe


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{field} must be nonempty text.')
    return value.strip()


def _ids(values, field):
    if not isinstance(values, tuple):
        raise ValueError(f'{field} must be an immutable tuple.')
    result = tuple(_text(value, field) for value in values)
    if len(set(result)) != len(result):
        raise ValueError(f'{field} cannot contain duplicates.')
    return tuple(sorted(result))


@dataclass(frozen=True)
class IngredientPreference:
    ingredient_id: str
    choice: str

    def __post_init__(self):
        object.__setattr__(self, 'ingredient_id', _text(self.ingredient_id, 'Ingredient ID'))
        if self.choice not in ('prefer', 'avoid'):
            raise ValueError('Preference must be prefer or avoid.')


@dataclass(frozen=True)
class DietaryProfile:
    id: str
    owner_id: str
    name: str
    excluded_ids: tuple[str, ...] = ()
    preferences: tuple[IngredientPreference, ...] = ()

    def __post_init__(self):
        for field in ('id', 'owner_id', 'name'):
            object.__setattr__(self, field, _text(getattr(self, field), field))
        object.__setattr__(self, 'excluded_ids', _ids(self.excluded_ids, 'Excluded IDs'))
        if not isinstance(self.preferences, tuple) or not all(isinstance(item, IngredientPreference) for item in self.preferences):
            raise ValueError('Preferences must be an immutable tuple of IngredientPreference values.')
        ids = tuple(item.ingredient_id for item in self.preferences)
        if len(set(ids)) != len(ids) or set(ids).intersection(self.excluded_ids):
            raise ValueError('Preference IDs must be unique and separate from hard exclusions.')
        object.__setattr__(self, 'preferences', tuple(sorted(self.preferences, key=lambda item: item.ingredient_id)))


@dataclass(frozen=True)
class IngredientIdentitySnapshot:
    """Only reviewed descriptive fields; names/preparation never imply ID equivalence."""

    ingredient_id: str
    name: str
    preparation_state: str

    def __post_init__(self):
        for field in ('ingredient_id', 'name', 'preparation_state'):
            object.__setattr__(self, field, _text(getattr(self, field), field))


@dataclass(frozen=True)
class RecipeIngredientReview:
    recipe_id: str
    recipe_revision: int
    reviewer_owner_id: str
    ingredients: tuple[IngredientIdentitySnapshot, ...]
    reviewed_complete: bool
    review_note: str
    unresolved_ids: tuple[str, ...] = ()
    unresolved_notes: tuple[str, ...] = ()

    def __post_init__(self):
        for field in ('recipe_id', 'reviewer_owner_id', 'review_note'):
            object.__setattr__(self, field, _text(getattr(self, field), field))
        if type(self.recipe_revision) is not int or self.recipe_revision <= 0:
            raise ValueError('Recipe revision must be a positive integer.')
        if not isinstance(self.ingredients, tuple) or not self.ingredients or not all(
                isinstance(item, IngredientIdentitySnapshot) for item in self.ingredients):
            raise ValueError('Review needs an immutable nonempty tuple of ingredient snapshots.')
        _ids(tuple(item.ingredient_id for item in self.ingredients), 'Reviewed ingredient IDs')
        object.__setattr__(self, 'ingredients', tuple(sorted(self.ingredients, key=lambda item: item.ingredient_id)))
        object.__setattr__(self, 'unresolved_ids', _ids(self.unresolved_ids, 'Unresolved IDs'))
        object.__setattr__(self, 'unresolved_notes', _ids(self.unresolved_notes, 'Unresolved notes'))
        if type(self.reviewed_complete) is not bool:
            raise ValueError('Coverage declaration must be an explicit boolean.')
        unresolved = bool(self.unresolved_ids or self.unresolved_notes)
        if self.reviewed_complete == unresolved:
            raise ValueError('Complete reviews cannot have unresolved components; incomplete reviews must explain them.')


@dataclass(frozen=True)
class RecipeDietaryAssessment:
    recipe_id: str
    recipe_revision: int
    profile_id: str
    requested_servings: Fraction
    hard_status: str
    matched_excluded_ids: tuple[str, ...]
    matched_preferred_ids: tuple[str, ...]
    matched_avoided_ids: tuple[str, ...]
    coverage_status: str
    coverage_reasons: tuple[str, ...]
    unresolved_ingredient_ids: tuple[str, ...]
    unresolved_notes: tuple[str, ...]


def assess_recipe_ingredients(recipe: Recipe, *, recipe_revision: int,
        catalog: Mapping[str, IngredientIdentitySnapshot], profile: DietaryProfile,
        review: RecipeIngredientReview | None = None, servings=None) -> RecipeDietaryAssessment:
    """Report hard matches and soft signals independently within listed-ID scope.

    Never finalize grocery ticks: every positive exact amount remains relevant.
    Missing/stale coverage cannot hide an explicit exclusion or imply neutrality.
    """
    if not isinstance(recipe, Recipe) or not isinstance(profile, DietaryProfile):
        raise ValueError('Explicit Recipe and DietaryProfile values are required.')
    if type(recipe_revision) is not int or recipe_revision <= 0:
        raise ValueError('Current recipe revision must be a positive integer.')
    if review is not None and not isinstance(review, RecipeIngredientReview):
        raise ValueError('Review must be RecipeIngredientReview or None.')
    if not isinstance(catalog, Mapping) or any(not isinstance(item, IngredientIdentitySnapshot)
            or key != item.ingredient_id for key, item in catalog.items()):
        raise ValueError('Catalog keys must match explicit IngredientIdentitySnapshot IDs.')
    servings = parse_servings(recipe.base_servings if servings is None else servings)
    listed = {line.ingredient_id for line in scale_recipe(recipe, servings) if line.exact_ticks > 0}
    reasons, unresolved = set(), listed.difference(catalog)
    notes = ()
    if unresolved:
        reasons.add('missing_canonical_ingredient')
    if review is None:
        reasons.add('missing_review')
    else:
        if review.reviewer_owner_id != profile.owner_id:
            reasons.add('review_owner_mismatch')
        if review.recipe_id != recipe.id or review.recipe_revision != recipe_revision:
            reasons.add('stale_recipe_review')
        reviewed = {item.ingredient_id: item for item in review.ingredients}
        if set(reviewed) != listed:
            reasons.add('reviewed_ids_mismatch')
            unresolved.update(set(reviewed).symmetric_difference(listed))
        changed = {identity for identity in listed.intersection(reviewed).intersection(catalog)
                   if reviewed[identity] != catalog[identity]}
        if changed:
            reasons.add('ingredient_description_changed')
            unresolved.update(changed)
        if not review.reviewed_complete:
            reasons.add('unresolved_components')
            unresolved.update(review.unresolved_ids)
            notes = review.unresolved_notes
    excluded = tuple(sorted(listed.intersection(profile.excluded_ids)))
    # A direct listed ID match is decisive even if its current description is
    # missing. Coverage problems stay visible alongside the blocking match.
    status = ('not_configured' if not profile.excluded_ids else 'excluded' if excluded
              else 'unresolved' if reasons else 'no_listed_exclusion')
    preferred = tuple(item.ingredient_id for item in profile.preferences if item.choice == 'prefer' and item.ingredient_id in listed)
    avoided = tuple(item.ingredient_id for item in profile.preferences if item.choice == 'avoid' and item.ingredient_id in listed)
    return RecipeDietaryAssessment(recipe.id, recipe_revision, profile.id, servings, status,
        excluded, preferred, avoided, 'unresolved' if reasons else 'complete', tuple(sorted(reasons)),
        tuple(sorted(unresolved)), notes)
