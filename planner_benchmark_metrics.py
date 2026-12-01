"""Recalculate selected-food nutrition and dietary coverage for benchmark reports."""
from dietary import assess_recipe_ingredients
from nutrition import calculate_recipe_nutrition, combine_nutrition
from nutrition_targets import compare_nutrition_summary
from recipes import RecipePrecisionError


def policy_metrics(snapshot, selections, exact):
    """Report selected food only; unfilled slots are never hypothetical zero meals.

    A prefix's lower-bound deficit is descriptive, not an early rejection rule.
    Requested but unfilled daily scopes explicitly have no scheduled food.
    """
    recipes = {item.recipe.id: item.recipe for item in snapshot.recipes}
    observations = {item.observation.basis.ingredient_id: item.observation
                    for item in snapshot.nutrition if item.state == 'selected'}
    catalog = {item.ingredient_id: item for item in snapshot.ingredients}
    preparations = {key: item.preparation_state for key, item in catalog.items()}
    reviews = {item.review.recipe_id: item.review for item in snapshot.reviews}
    by_day, dietary = {}, []
    try:
        for selection in selections:
            recipe = recipes[selection.recipe.recipe_id]
            summary = calculate_recipe_nutrition(recipe, selection.servings, observations=observations,
                preparation_states=preparations, as_of=snapshot.request.as_of).summary
            by_day.setdefault(selection.day, []).extend(summary.contributions)
            if snapshot.profile is not None:
                assessment = assess_recipe_ingredients(recipe, recipe_revision=selection.recipe.revision,
                    catalog=catalog, profile=snapshot.profile.value, review=reviews.get(recipe.id), servings=selection.servings)
                dietary.append({'day': selection.day, 'slot': selection.slot, 'recipe_id': recipe.id,
                    'hard_status': assessment.hard_status, 'coverage_status': assessment.coverage_status,
                    'preferred_ids': list(assessment.matched_preferred_ids),
                    'avoided_ids': list(assessment.matched_avoided_ids)})
    except RecipePrecisionError:
        return {'status': 'quantity_precision', 'nutrition': [], 'dietary': []}
    nutrition = []
    if snapshot.targets is not None:
        targets = snapshot.targets.value
        scopes = sorted({slot.day for slot in snapshot.request.slots}) if targets.period == 'daily' else [None]
        for day in scopes:
            lines = by_day.get(day, []) if day is not None else [line for key in sorted(by_day) for line in by_day[key]]
            comparison = compare_nutrition_summary(combine_nutrition(lines) if lines else None,
                targets, period=targets.period, has_scheduled_food=bool(lines))
            for item in comparison.nutrients:
                if item.status == 'no_target':
                    continue
                nutrition.append({'day': day, 'nutrient': item.nutrient, 'unit': item.unit, 'status': item.status,
                    'total': exact(item.total) if item.total is not None else None,
                    'known_subtotal': exact(item.known_subtotal) if item.known_subtotal is not None else None,
                    'deficit': exact(item.deficit) if item.deficit is not None else None,
                    'excess': exact(item.excess) if item.excess is not None else None,
                    'missing_ingredient_ids': list(item.missing_ingredient_ids)})
    return {'status': 'measured', 'nutrition': nutrition, 'dietary': dietary}
