"""Additional v2 synthetic policies and competing recipes; no factual food data."""
from dataclasses import replace

from dietary import DietaryProfile, IngredientIdentitySnapshot, IngredientPreference, RecipeIngredientReview
from nutrition import NutrientValues, NutritionObservation
from nutrition_targets import NutrientTarget, NutritionTargetSet
from planner_models import PlannerPolicyRef, PlannerProductChoice, PlannerRecipeRef
from planner_snapshot import PlannerNutritionEvidence, PlannerPolicyEvidence, PlannerPriceEvidence, PlannerRecipeEvidence, PlannerReviewEvidence
from products import Money
from quantities import Quantity
from recipes import RecipeIngredient


def extended_cases(base, case_type):
    """Derive explicit v2 evidence while leaving the original 13 inputs intact."""
    now = base.request.as_of
    identity = base.ingredients[0]
    observation = NutritionObservation('rice-composition', Quantity.from_amount('rice', 100, 'g'),
        'dry', NutrientValues(100, 1, 20, None, 1), 'Synthetic nutrients', 'fixture:nutrients',
        'Invented arithmetic values', now, now)
    nutritious = replace(base, nutrition=(PlannerNutritionEvidence(observation, now, identity, 1, now, 'Explicit fixture review'),))

    def targets(snapshot, lower=None, upper=None, period='weekly', nutrient='protein_g'):
        value = NutritionTargetSet('fixture-target', base.request.owner_id, 'Synthetic bounds',
            period, (NutrientTarget(nutrient, lower, upper),))
        return replace(snapshot, request=replace(snapshot.request, targets=PlannerPolicyRef(value.id, value.owner_id, 1)),
            targets=PlannerPolicyEvidence(value, 1, now))

    # A second food has explicit identity, package and price, never inferred mapping.
    bean_identity = IngredientIdentitySnapshot('beans', 'Synthetic beans', 'dry')
    bean = replace(base.recipes[0].recipe, id='beans-meal', name='Synthetic bean meal',
        ingredients=(RecipeIngredient(Quantity.from_amount('beans', 100, 'g')),))
    bean_ref = PlannerRecipeRef(bean.id, 1)
    rice_ref = base.request.slots[0].candidates[0]
    rice_price = base.products[0]
    package = replace(rice_price.product, id='beans-pack', contents=Quantity.from_amount('beans', 500, 'g'))
    quote = replace(rice_price.observation, id='beans-price', product_id=package.id, package_contents=package.contents)
    competing = replace(base, ingredients=(*base.ingredients, bean_identity),
        recipes=(*base.recipes, PlannerRecipeEvidence(bean, 1)),
        products=(*base.products, PlannerPriceEvidence(package, now, 'fresh', quote, now)),
        request=replace(base.request, slots=tuple(replace(slot, candidates=(rice_ref, bean_ref)) for slot in base.request.slots),
            product_choices=(*base.request.product_choices, PlannerProductChoice('beans', package.id))))

    def profile(snapshot, excluded=(), preferences=(), reviewed=True):
        value = DietaryProfile('fixture-profile', base.request.owner_id, 'Synthetic preferences', excluded, preferences)
        catalog = {item.ingredient_id: item for item in snapshot.ingredients}
        reviews = tuple(PlannerReviewEvidence(RecipeIngredientReview(record.recipe.id, record.revision,
            value.owner_id, tuple(catalog[line.quantity.ingredient_id] for line in record.recipe.ingredients),
            True, 'Synthetic listed ingredient review'), 1, now) for record in snapshot.recipes) if reviewed else ()
        return replace(snapshot, request=replace(snapshot.request, profile=PlannerPolicyRef(value.id, value.owner_id, 1)),
            profile=PlannerPolicyEvidence(value, 1, now), reviews=reviews)

    # Rice wins the first marginal cost, but two bean meals would share one package.
    dead_products = []
    for item in competing.products:
        rice = item.product.contents.ingredient_id == 'rice'
        product = replace(item.product, contents=Quantity.from_amount('rice' if rice else 'beans', 100 if rice else 200, 'g'))
        dead_products.append(replace(item, product=product, observation=replace(item.observation,
            package_contents=product.contents, price=Money(100 if rice else 200))))
    dead_end = replace(competing, products=tuple(dead_products), request=replace(competing.request,
        budget=Money(200), slots=(competing.request.slots[0], replace(competing.request.slots[1], candidates=(bean_ref,)))))
    locked = replace(nutritious, request=replace(nutritious.request,
        slots=tuple(replace(slot, locked=rice_ref) for slot in nutritious.request.slots)))
    return (
        case_type('weekly-lower-closure', targets(nutritious, lower=2), 'feasible', 2, 300),
        case_type('weekly-lower-dead-end', targets(nutritious, lower=3), 'incomplete', 1, 300),
        case_type('sparse-daily-bounds', targets(nutritious, lower=1, upper=1, period='daily'), 'feasible', 2, 300),
        case_type('daily-lower-rejection', targets(nutritious, lower=2, period='daily'), 'incomplete', 0, 0),
        case_type('upper-pruning', targets(nutritious, upper=1), 'incomplete', 1, 300),
        case_type('locked-upper-excess', targets(locked, upper=1), 'incomplete', 2, 300),
        case_type('missing-constrained-nutrient', targets(locked, upper=1, nutrient='fat_g'), 'incomplete', 2, 300),
        case_type('recipe-id-tie', competing, 'feasible', 2, 300),
        case_type('preferred-breaks-tie', profile(competing, preferences=(IngredientPreference('rice', 'prefer'),)), 'feasible', 2, 300),
        case_type('hard-exclusion', profile(competing, excluded=('beans',)), 'feasible', 2, 300),
        case_type('unreviewed-preference', profile(base, preferences=(IngredientPreference('rice', 'prefer'),), reviewed=False), 'incomplete', 0, 0),
        case_type('greedy-dead-end', dead_end, 'incomplete', 1, 100),
    )
