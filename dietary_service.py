"""Explicit, read-only recipe and saved-plan ingredient assessments."""
from dataclasses import dataclass

from dietary import RecipeDietaryAssessment, assess_recipe_ingredients
from dietary_repository import DietaryAccessError, DietaryRepository, IngredientReviewContext, StoredDietaryProfile
from meal_plans import MealPlanEntry
from meal_plan_repository import MealPlanRecipeChangedError, MealPlanReview, MealPlanService


@dataclass(frozen=True)
class RecipeAssessmentSnapshot:
    profile: StoredDietaryProfile
    context: IngredientReviewContext
    assessment: RecipeDietaryAssessment


@dataclass(frozen=True)
class PlanMealAssessment:
    entry: MealPlanEntry
    snapshot: RecipeAssessmentSnapshot


@dataclass(frozen=True)
class PlanDietarySnapshot:
    profile: StoredDietaryProfile
    review: MealPlanReview
    meals: tuple[PlanMealAssessment, ...]


class DietaryAssessmentService:
    def __init__(self, connection_factory):
        self._connection = connection_factory

    def _profile(self, conn, identity, actor):
        stored = DietaryRepository(self._connection).get(identity, acting_owner_id=actor, connection=conn)
        if stored is None:
            raise DietaryAccessError('Profile not found.')
        return stored

    def _recipe(self, conn, recipe_id, profile, actor, servings=None):
        context = DietaryRepository(self._connection).review_context(recipe_id, acting_owner_id=actor, connection=conn)
        result = assess_recipe_ingredients(context.recipe.recipe, recipe_revision=context.recipe.revision,
            catalog=context.catalog, profile=profile.profile,
            review=context.latest.review if context.latest else None, servings=servings)
        return RecipeAssessmentSnapshot(profile, context, result)

    def recipe(self, recipe_id, profile_id, *, acting_owner_id):
        """Read an explicitly owned profile and visible recipe/review consistently."""
        with self._connection() as conn:
            conn.execute('BEGIN')
            profile = self._profile(conn, profile_id, acting_owner_id)
            return self._recipe(conn, recipe_id, profile, acting_owner_id)

    def plan(self, plan_id, profile_id, *, acting_owner_id):
        """Enforce accepted recipe revisions before assessing each saved occurrence."""
        with self._connection() as conn:
            conn.execute('BEGIN')
            profile = self._profile(conn, profile_id, acting_owner_id)
            review = MealPlanService(self._connection).review(plan_id, acting_owner_id=acting_owner_id, connection=conn)
            if review.needs_review:
                raise MealPlanRecipeChangedError('A recipe changed or is unavailable. Edit and review the plan before assessing ingredients.')
            meals = tuple(PlanMealAssessment(item.entry, self._recipe(conn, item.entry.recipe_id,
                profile, acting_owner_id, item.entry.servings)) for item in review.entries)
            return PlanDietarySnapshot(profile, review, meals)
