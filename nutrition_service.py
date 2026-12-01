"""Recipe and saved-plan nutrition from permission-checked SQLite snapshots."""
from dataclasses import dataclass

from ingredients import Ingredient, IngredientRepository, MissingRecordError
from meal_plans import MealPlanEntry
from meal_plan_repository import MealPlanReview, MealPlanRecipeChangedError, MealPlanService
from nutrition import NutritionSummary, RecipeNutrition, calculate_recipe_nutrition, combine_nutrition
from nutrition_repository import NutritionRepository, NutritionSelection
from recipe_repository import RecipeRepository, StoredRecipe


@dataclass(frozen=True)
class RecipeNutritionSnapshot:
    stored_recipe: StoredRecipe
    nutrition: RecipeNutrition
    ingredients: dict[str, Ingredient]
    selections: dict[str, NutritionSelection]


class RecipeNutritionService:
    def __init__(self, connection_factory):
        self._connection = connection_factory

    def preview(self, recipe_id, servings=None, *, acting_owner_id, as_of, connection=None):
        """Read recipe, ingredient descriptions and reviewed sources consistently."""
        if connection is None:
            with self._connection() as conn:
                conn.execute('BEGIN')
                return self.preview(recipe_id, servings, acting_owner_id=acting_owner_id,
                                    as_of=as_of, connection=conn)
        if not connection.in_transaction:
            raise ValueError('A shared connection requires an active transaction.')
        stored = RecipeRepository(self._connection).get(
            recipe_id, acting_owner_id=acting_owner_id, connection=connection)
        if stored is None:
            raise MissingRecordError('Recipe not found.')
        ids = {line.quantity.ingredient_id for line in stored.recipe.ingredients}
        ingredients = {item.id: item for item in IngredientRepository(self._connection)
                       .list_ingredients(connection=connection) if item.id in ids}
        repository = NutritionRepository(self._connection)
        selections = {identity: repository.select(identity, as_of=as_of, connection=connection)
                      for identity in ids}
        result = calculate_recipe_nutrition(
            stored.recipe, stored.recipe.base_servings if servings is None else servings,
            observations={identity: selection.usable_observation for identity, selection in selections.items()
                          if selection.usable_observation is not None},
            preparation_states={identity: item.preparation_state for identity, item in ingredients.items()},
            as_of=as_of)
        return RecipeNutritionSnapshot(stored, result, ingredients, selections)


@dataclass(frozen=True)
class PlanMealNutrition:
    """Keep each scheduled occurrence, including repeats, and its source coverage."""

    entry: MealPlanEntry
    snapshot: RecipeNutritionSnapshot


@dataclass(frozen=True)
class PlanDayNutrition:
    day: int
    meals: tuple[PlanMealNutrition, ...]
    summary: NutritionSummary


@dataclass(frozen=True)
class MealPlanNutritionSnapshot:
    review: MealPlanReview
    days: tuple[PlanDayNutrition, ...]
    summary: NutritionSummary
    ingredients: dict[str, Ingredient]
    unplanned_days: tuple[int, ...]


class MealPlanNutritionService:
    def __init__(self, connection_factory):
        self._connection = connection_factory

    def preview(self, plan_id, *, acting_owner_id, as_of, connection=None):
        """Sum planned food without treating unscheduled meals as zero intake.

        Accepted recipe revisions are references, not historical copies. Review
        must succeed before any nutritional totals can be returned. Every source
        lookup shares the plan's read transaction, so concurrent corrections
        cannot mix evidence or recipes from different database snapshots.
        """
        if connection is None:
            with self._connection() as conn:
                conn.execute('BEGIN')
                return self.preview(plan_id, acting_owner_id=acting_owner_id, as_of=as_of, connection=conn)
        if not connection.in_transaction:
            raise ValueError('A shared connection requires an active transaction.')
        # The caller may include the target set in this same established snapshot.
        return self._preview(plan_id, acting_owner_id=acting_owner_id, as_of=as_of, conn=connection)

    def _preview(self, plan_id, *, acting_owner_id, as_of, conn):
        review = MealPlanService(self._connection).review(
            plan_id, acting_owner_id=acting_owner_id, connection=conn)
        if review.needs_review:
            raise MealPlanRecipeChangedError(
                'A recipe changed or is unavailable. Edit and review the plan before previewing nutrition.')
        recipes = RecipeNutritionService(self._connection)
        meals = tuple(PlanMealNutrition(item.entry, recipes.preview(
            item.entry.recipe_id, item.entry.servings, acting_owner_id=acting_owner_id,
            as_of=as_of, connection=conn)) for item in review.entries)
        scheduled = sorted({meal.entry.day for meal in meals})
        days = tuple(PlanDayNutrition(day, tuple(meal for meal in meals if meal.entry.day == day),
                                     combine_nutrition(line for meal in meals if meal.entry.day == day
                                                       for line in meal.snapshot.nutrition.summary.contributions))
                     for day in scheduled)
        # Sum contributions, not per-serving values or rounded day totals.
        summary = combine_nutrition(line for day in days for line in day.summary.contributions)
        ingredients = {identity: item for meal in meals for identity, item in meal.snapshot.ingredients.items()}
        return MealPlanNutritionSnapshot(review, days, summary, ingredients,
                                         tuple(day for day in range(7) if day not in scheduled))
