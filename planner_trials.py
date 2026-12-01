"""Pure combined trial evaluation; no recipe selection, persistence or live reads."""
from dataclasses import dataclass, replace

from dietary import RecipeDietaryAssessment, assess_recipe_ingredients
from groceries import GroceryPreview, build_grocery_preview
from nutrition import NutritionSummary, calculate_recipe_nutrition, combine_nutrition
from planner_models import PlannerIssue, PlannerRecipeRef, _position
from planner_snapshot import PlannerSnapshot
from products import Money, ShoppingEstimate, build_shopping_estimate
from recipes import RecipePrecisionError, RecipeSelection


@dataclass(frozen=True)
class PlannerTrialMeal:
    """One tentative assignment; exact servings always come from its request slot."""

    day: int
    slot: str
    recipe: PlannerRecipeRef

    def __post_init__(self):
        _position(self.day, self.slot)
        if not isinstance(self.recipe, PlannerRecipeRef):
            raise ValueError('Trial assignment requires an exact candidate reference.')


@dataclass(frozen=True)
class TrialNutritionScope:
    day: int | None
    summary: NutritionSummary
    closed: bool


@dataclass(frozen=True)
class TrialEvaluation:
    meals: tuple[PlannerTrialMeal, ...]
    shopping: ShoppingEstimate | None
    nutrition: tuple[TrialNutritionScope, ...]
    dietary: tuple[RecipeDietaryAssessment, ...]
    issues: tuple[PlannerIssue, ...]
    blocked_inputs: bool

    @property
    def admissible(self):
        return not self.issues and self.shopping is not None and self.shopping.total is not None


def evaluate_trial(snapshot: PlannerSnapshot, meals: tuple[PlannerTrialMeal, ...]) -> TrialEvaluation:
    """Evaluate the whole selected set, including every lock, from original stock.

    Prefixes only enforce nutrition lower bounds when a requested period closes.
    This function reports admissibility, not a complete plan or a greedy decision.
    """
    if not isinstance(snapshot, PlannerSnapshot) or not isinstance(meals, tuple) or not all(isinstance(item, PlannerTrialMeal) for item in meals):
        raise ValueError('Explicit snapshot and immutable trial assignments are required.')
    request = snapshot.request
    slots = {(item.day, item.slot): item for item in request.slots}
    selected = {}
    for meal in meals:
        position = meal.day, meal.slot
        slot = slots.get(position)
        if position in selected or slot is None or meal.recipe not in slot.candidates:
            raise ValueError('Trial assignments must uniquely match requested candidate revisions.')
        if slot.locked is not None and slot.locked != meal.recipe:
            raise ValueError('A locked assignment cannot be changed.')
        selected[position] = meal
    if any(slot.locked is not None and position not in selected for position, slot in slots.items()):
        raise ValueError('Trial must include every requested lock, including later meals.')
    meals = tuple(sorted(meals, key=lambda item: _position(item.day, item.slot)))
    recipes = {item.recipe.id: item for item in snapshot.recipes}
    catalog = {item.ingredient_id: item for item in snapshot.ingredients}
    selections = tuple(RecipeSelection(recipes[item.recipe.recipe_id].recipe, slots[item.day, item.slot].servings) for item in meals)
    issues = []

    def issue(code, detail):
        issues.append(PlannerIssue(code, detail))

    if snapshot.pantry.unmapped_items:
        issue('pantry_unmapped', 'Unmapped pantry rows prevent a complete new-purchase estimate.')
    if request.repeat_cap is not None:
        for identity in sorted({item.recipe.recipe_id for item in meals}):
            if sum(item.recipe.recipe_id == identity for item in meals) > request.repeat_cap:
                issue('repeat_cap', f'Recipe {identity} exceeds the entered repeat cap.')

    # Groceries are computed together: stock and package surplus are never
    # allocated independently per recipe. The empty prefix has no food demand.
    preview = None
    try:
        preview = build_grocery_preview(selections, snapshot.pantry) if selections else GroceryPreview((), (), snapshot.pantry.unmapped_items)
    except RecipePrecisionError:
        issue('quantity_precision', 'Combined demand cannot finalize to whole supported quantity ticks.')
    except ValueError:
        issue('dimension_conflict', 'Recipe demand combines incompatible dimensions for one ingredient.')
    shopping = None
    if preview is not None:
        evidence = {item.product.contents.ingredient_id: item for item in snapshot.products}
        products, observations, dimension_issues = {}, {}, set()
        for line in preview.lines:
            identity = line.required.ingredient_id
            record = evidence.get(identity)
            if line.missing is None:
                issue('dimension_conflict', f'Pantry quantity for {identity} has incompatible dimensions.')
            elif line.missing.ticks > 0 and record is not None:
                if record.product.contents.dimension != line.missing.dimension:
                    dimension_issues.add(identity)
                    issue('dimension_conflict', f'Selected package for {identity} has an incompatible dimension.')
                else:
                    products[identity] = record.product
                    if record.observation is not None:
                        observations[record.product.id] = record.observation
        shopping = build_shopping_estimate(preview, store=snapshot.store, selected_products=products,
            observations=observations, as_of=request.as_of, max_price_age=request.max_price_age)
        lines = []
        for line in shopping.lines:
            record = evidence.get(line.ingredient_id)
            code = None
            if line.missing is not None and line.missing.ticks > 0 and line.ingredient_id not in dimension_issues:
                if record is None:
                    code = 'product_missing'
                elif record.state != 'fresh':
                    code = 'price_' + record.state
                elif record.observation.status == 'estimated' and not request.allow_estimated_prices:
                    code = 'estimated_price_disallowed'
                if code:
                    issue(code, f'Purchase for {line.ingredient_id}: {code.replace("_", " ")}.')
                    # Retain the quote and package count while explicitly removing
                    # an inadmissible cost from both subtotal and complete total.
                    line = replace(line, cost=None, issue=code,
                        estimate=replace(line.estimate, total=None) if line.estimate is not None else None)
            lines.append(line)
        subtotal = Money(sum(line.cost.amount_cents for line in lines if line.cost is not None))
        total = subtotal if preview.complete and all(line.cost is not None for line in lines) else None
        shopping = replace(shopping, lines=tuple(lines), known_subtotal=subtotal, total=total)
        if subtotal.amount_cents > request.budget.amount_cents:
            issue('budget_exceeded', f'Known package subtotal {subtotal.amount_cents} exceeds budget {request.budget.amount_cents} cents.')

    observations = {item.observation.basis.ingredient_id: item.observation for item in snapshot.nutrition if item.state == 'selected'}
    preparation = {identity: item.preparation_state for identity, item in catalog.items()}
    reviews = {item.review.recipe_id: item.review for item in snapshot.reviews}
    per_day, dietary = {}, []
    for meal, selection in zip(meals, selections):
        nutrients = calculate_recipe_nutrition(selection.recipe, selection.servings, observations=observations,
            preparation_states=preparation, as_of=request.as_of)
        per_day.setdefault(meal.day, []).extend(nutrients.summary.contributions)
        if snapshot.profile is not None:
            profile = snapshot.profile.value
            result = assess_recipe_ingredients(selection.recipe, recipe_revision=meal.recipe.revision,
                catalog=catalog, profile=profile, review=reviews.get(meal.recipe.recipe_id), servings=selection.servings)
            dietary.append(result)
            if result.hard_status == 'excluded':
                issue('excluded_ingredient', f'Recipe {meal.recipe.recipe_id} contains an explicitly excluded ID.')
            if (profile.excluded_ids or profile.preferences) and result.coverage_status != 'complete':
                issue('ingredient_coverage_unresolved', f'Recipe {meal.recipe.recipe_id} needs current complete ingredient coverage.')
    scopes = tuple(TrialNutritionScope(day, combine_nutrition(per_day[day]),
        all(position in selected for position in slots if position[0] == day)) for day in sorted(per_day))
    weekly = TrialNutritionScope(None, combine_nutrition(line for scope in scopes for line in scope.summary.contributions), len(meals) == len(slots))
    if snapshot.targets is not None:
        targets = snapshot.targets.value
        for scope in scopes if targets.period == 'daily' else (weekly,):
            # No requested food has been assigned in an open empty weekly prefix.
            # It is not an intake assertion or a premature lower-bound failure.
            if not scope.summary.contributions:
                continue
            label = f'day {scope.day}' if scope.day is not None else 'requested week'
            for target in targets.targets:
                value = getattr(scope.summary.total, target.nutrient)
                if value is None:
                    issue('nutrition_missing', f'{label}: {target.nutrient} has incomplete ingredient coverage.')
                else:
                    if target.upper is not None and value > target.upper:
                        issue('upper_bound_exceeded', f'{label}: {target.nutrient} exceeds its entered upper bound.')
                    if scope.closed and target.lower is not None and value < target.lower:
                        issue('lower_bound_unmet', f'{label}: {target.nutrient} is below its entered lower bound at period closure.')
    # Exact issue ordering and deduplication make traces stable across input order.
    unique = {(item.code, item.detail): item for item in issues}
    return TrialEvaluation(meals, shopping, (*scopes, weekly), tuple(dietary),
        tuple(unique[key] for key in sorted(unique)), bool(snapshot.pantry.unmapped_items))
