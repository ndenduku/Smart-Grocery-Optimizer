"""Independent full-plan hard-constraint audit from original frozen evidence.

This deliberately does not call evaluate_trial or trust its admissibility/cost
cache. Shared pure domain arithmetic is reused; the final validation path is new.
"""
from dataclasses import dataclass, replace

from dietary import assess_recipe_ingredients
from nutrition import NutritionSummary, calculate_recipe_nutrition, combine_nutrition
from planner_models import PlannerAudit, PlannerIssue, PlannerSelection
from planner_snapshot import PlannerSnapshot
from products import Money, PurchaseEstimate, estimate_purchase
from quantities import Quantity
from recipes import RecipePrecisionError, RecipeSelection, combined_requirements


@dataclass(frozen=True)
class AuditNutrition:
    day: int | None
    summary: NutritionSummary


@dataclass(frozen=True)
class PlanAuditResult:
    audit: PlannerAudit
    known_subtotal: Money
    total: Money | None
    purchases: tuple[PurchaseEstimate, ...]
    nutrition: tuple[AuditNutrition, ...]


def audit_plan(snapshot: PlannerSnapshot, selections: tuple[PlannerSelection, ...]) -> PlanAuditResult:
    """Reconstruct a complete assignment and recalculate every entered hard rule."""
    if not isinstance(snapshot, PlannerSnapshot) or not isinstance(selections, tuple) or not all(isinstance(item, PlannerSelection) for item in selections):
        raise ValueError('Audit requires frozen evidence and immutable planner selections.')
    request = snapshot.request
    slots = {(item.day, item.slot): item for item in request.slots}
    assigned, issues = {}, []

    def issue(code, detail):
        issues.append(PlannerIssue(code, detail))

    def finish(subtotal, total, purchases=(), nutrition=()):
        unique = {(item.code, item.detail): item for item in issues}
        ordered = tuple(unique[key] for key in sorted(unique))
        return PlanAuditResult(PlannerAudit(not ordered, ordered), Money(subtotal), total, tuple(purchases), tuple(nutrition))

    for selection in selections:
        position = selection.day, selection.slot
        slot = slots.get(position)
        if (slot is None or position in assigned or selection.recipe not in slot.candidates
                or selection.servings != slot.servings):
            issue('final_audit_failed', 'Assignment does not match a unique requested slot, servings and candidate revision.')
            continue
        assigned[position] = selection
        if selection.locked != (slot.locked is not None) or (slot.locked is not None and selection.recipe != slot.locked):
            issue('locked_assignment_invalid', 'A locked assignment was changed or its lock state was lost.')
    if set(assigned) != set(slots):
        issue('final_audit_failed', 'A completed plan must fill every requested slot exactly once.')
    if issues:
        return finish(0, None)

    recipes = {item.recipe.id: item.recipe for item in snapshot.recipes}
    ordered = tuple(assigned[item.day, item.slot] for item in request.slots)
    recipe_selections = tuple(RecipeSelection(recipes[item.recipe.recipe_id], item.servings) for item in ordered)
    if request.repeat_cap is not None:
        for identity in sorted({item.recipe.recipe_id for item in ordered}):
            if sum(item.recipe.recipe_id == identity for item in ordered) > request.repeat_cap:
                issue('repeat_cap', f'Recipe {identity} exceeds the entered repeat cap.')

    # Calculate final combined demand independently of grocery/trial result rows.
    demand = None
    try:
        demand = combined_requirements(recipe_selections)
    except RecipePrecisionError:
        issue('quantity_precision', 'Final combined demand cannot finalize to supported ticks.')
    except ValueError:
        issue('dimension_conflict', 'Final recipe demand has incompatible ingredient dimensions.')
    complete_cost = demand is not None and not snapshot.pantry.unmapped_items
    if snapshot.pantry.unmapped_items:
        issue('pantry_unmapped', 'Final cost cannot be certified with unmapped pantry rows.')
    subtotal, purchases = 0, []
    evidence = {item.product.contents.ingredient_id: item for item in snapshot.products}
    for identity, required in sorted((demand or {}).items()):
        stock = tuple(item for item in snapshot.pantry.quantities if item.ingredient_id == identity)
        if any(item.dimension != required.dimension for item in stock):
            issue('dimension_conflict', f'Pantry dimensions for {identity} are incompatible with final demand.')
            complete_cost = False
            continue
        missing = max(0, required.ticks - sum(item.ticks for item in stock))
        if not missing:
            continue
        record = evidence.get(identity)
        if record is None:
            issue('product_missing', f'Final shortfall for {identity} has no explicit package.')
            complete_cost = False
            continue
        if record.product.contents.dimension != required.dimension:
            issue('dimension_conflict', f'Package dimensions for {identity} are incompatible with final demand.')
            complete_cost = False
            continue
        purchase = estimate_purchase(Quantity(identity, required.dimension, missing), record.product,
            store=snapshot.store, observation=record.observation, as_of=request.as_of, max_price_age=request.max_price_age)
        purchases.append(purchase)
        if record.state != 'fresh':
            issue('price_' + record.state, f'Final purchase for {identity} has no usable current quote.')
            complete_cost = False
        elif record.observation.status == 'estimated' and not request.allow_estimated_prices:
            issue('estimated_price_disallowed', f'Final quote for {identity} is estimated and disallowed.')
            complete_cost = False
            purchases[-1] = replace(purchase, total=None)
        elif purchase.total is None:
            issue('final_audit_failed', f'Final purchase for {identity} unexpectedly has no complete cost.')
            complete_cost = False
        else:
            subtotal += purchase.total.amount_cents
    if subtotal > request.budget.amount_cents:
        issue('budget_exceeded', f'Final known package subtotal {subtotal} exceeds budget {request.budget.amount_cents} cents.')

    composition = {item.observation.basis.ingredient_id: item.observation for item in snapshot.nutrition if item.state == 'selected'}
    catalog = {item.ingredient_id: item for item in snapshot.ingredients}
    preparation = {identity: item.preparation_state for identity, item in catalog.items()}
    reviews = {item.review.recipe_id: item.review for item in snapshot.reviews}
    by_day = {}
    for selection, recipe_selection in zip(ordered, recipe_selections):
        nutrition = calculate_recipe_nutrition(recipe_selection.recipe, selection.servings,
            observations=composition, preparation_states=preparation, as_of=request.as_of)
        by_day.setdefault(selection.day, []).extend(nutrition.summary.contributions)
        if snapshot.profile is not None:
            profile = snapshot.profile.value
            assessment = assess_recipe_ingredients(recipe_selection.recipe, recipe_revision=selection.recipe.revision,
                catalog=catalog, profile=profile, review=reviews.get(selection.recipe.recipe_id), servings=selection.servings)
            if assessment.hard_status == 'excluded':
                issue('excluded_ingredient', f'Final recipe {selection.recipe.recipe_id} contains an excluded ID.')
            if (profile.excluded_ids or profile.preferences) and assessment.coverage_status != 'complete':
                issue('ingredient_coverage_unresolved', f'Final recipe {selection.recipe.recipe_id} has unresolved coverage.')
    days = tuple(AuditNutrition(day, combine_nutrition(by_day[day])) for day in sorted(by_day))
    weekly = AuditNutrition(None, combine_nutrition(line for day in days for line in day.summary.contributions))
    if snapshot.targets is not None:
        targets = snapshot.targets.value
        for scope in days if targets.period == 'daily' else (weekly,):
            label = f'day {scope.day}' if scope.day is not None else 'requested week'
            for target in targets.targets:
                value = getattr(scope.summary.total, target.nutrient)
                if value is None:
                    issue('nutrition_missing', f'Final {label}: {target.nutrient} is incomplete.')
                else:
                    if target.lower is not None and value < target.lower:
                        issue('lower_bound_unmet', f'Final {label}: {target.nutrient} is below its lower bound.')
                    if target.upper is not None and value > target.upper:
                        issue('upper_bound_exceeded', f'Final {label}: {target.nutrient} exceeds its upper bound.')
    return finish(subtotal, Money(subtotal) if complete_cost else None, purchases, (*days, weekly))
