"""Pure exact integer model compilation; no backend, database or search.

Rows use bounded integer variables and inclusive bounds. Binary auxiliaries make
shortfalls and package ceilings exact even when a package costs zero cents.
"""
from dataclasses import dataclass
from fractions import Fraction
from functools import reduce
from math import ceil, gcd, lcm

from dietary import assess_recipe_ingredients
from nutrition import calculate_recipe_nutrition
from planner_models import PlannerRecipeRef
from planner_snapshot import PlannerSnapshot
from recipes import scale_recipe


COMPILER_VERSION = 'exact-integer-model-v1'
DEFAULT_LIMIT = 2 ** 63 - 1


@dataclass(frozen=True)
class IntegerVariable:
    name: str
    lower: int
    upper: int


@dataclass(frozen=True)
class IntegerRow:
    name: str
    terms: tuple[tuple[int, int], ...]
    lower: int | None
    upper: int | None


@dataclass(frozen=True)
class CompiledChoice:
    variable: int
    day: int
    slot: str
    recipe: PlannerRecipeRef
    forbidden_codes: tuple[str, ...]


@dataclass(frozen=True)
class CompiledIngredient:
    ingredient_id: str
    dimension: str
    # Rational recipe coefficients are retained for the diagnostic assignment checker.
    contributions: tuple[tuple[int, Fraction], ...]
    presence: int
    demand: int
    shortfall: int
    positive_shortfall: int
    packages: int
    positive_packages: int
    pantry_ticks: int
    package_ticks: int
    price_cents: int | None


@dataclass(frozen=True)
class CompiledModel:
    input_fingerprint: str
    numeric_limit: int
    variables: tuple[IntegerVariable, ...]
    rows: tuple[IntegerRow, ...]
    choices: tuple[CompiledChoice, ...]
    ingredients: tuple[CompiledIngredient, ...]
    objective: tuple[tuple[int, int], ...]
    version: str = COMPILER_VERSION


@dataclass(frozen=True)
class Compilation:
    status: str
    model: CompiledModel | None
    issues: tuple[str, ...]


class _Unsupported(ValueError):
    pass


def scale_integer_row(name, terms, lower=None, upper=None, *, numeric_limit=DEFAULT_LIMIT):
    """Clear rational denominators across the whole row, then reduce its GCD.

    Reject excessive intermediate scales as well as final coefficients. No
    rounding, tolerance or fixed decimal precision is used.
    """
    if type(numeric_limit) is not int or numeric_limit < 1:
        raise ValueError('Numeric limit must be a positive integer.')
    if any(isinstance(value, (float, bool)) for value in (lower, upper) if value is not None):
        raise ValueError('Row bounds require exact values.')
    combined = {}
    for variable, value in terms:
        if type(variable) is not int or variable < 0 or isinstance(value, (float, bool)):
            raise ValueError('Row terms require variable indices and exact coefficients.')
        combined[variable] = combined.get(variable, Fraction(0)) + Fraction(value)
    values = [value for value in combined.values()] + [Fraction(value) for value in (lower, upper) if value is not None]
    scale = 1
    for value in values:
        scale = lcm(scale, value.denominator)
        if scale > numeric_limit:
            raise _Unsupported(f'{name}: denominator scale exceeds numeric limit.')
    coefficients = tuple((key, int(value * scale)) for key, value in sorted(combined.items()) if value)
    lo, hi = (None if value is None else int(Fraction(value) * scale) for value in (lower, upper))
    divisor = reduce(gcd, (abs(value) for value in [*(value for _, value in coefficients),
        *(value for value in (lo, hi) if value is not None)]), 0) or 1
    coefficients = tuple((key, value // divisor) for key, value in coefficients)
    lo, hi = (None if value is None else value // divisor for value in (lo, hi))
    if any(abs(value) > numeric_limit for value in [*(value for _, value in coefficients),
            *(value for value in (lo, hi) if value is not None)]):
        raise _Unsupported(f'{name}: integer coefficient/bound exceeds numeric limit.')
    return IntegerRow(name, coefficients, lo, hi)


def compile_snapshot(snapshot, *, numeric_limit=DEFAULT_LIMIT):
    """Preflight and compile one frozen snapshot without selecting any meals."""
    if not isinstance(snapshot, PlannerSnapshot):
        raise ValueError('An explicit frozen PlannerSnapshot is required.')
    if type(numeric_limit) is not int or numeric_limit < 1:
        raise ValueError('Numeric limit must be a positive integer.')
    if snapshot.pantry.unmapped_items:
        return Compilation('blocked_inputs', None, ('pantry_unmapped',))
    try:
        return Compilation('ready', _compile(snapshot, numeric_limit), ())
    except _Unsupported as error:
        return Compilation('unsupported_coefficients', None, (str(error),))


def _compile(snapshot, limit):
    variables, rows, choices, ingredients, objective = [], [], [], [], []

    def variable(name, upper):
        if type(upper) is not int or not 0 <= upper <= limit:
            raise _Unsupported(f'{name}: variable domain exceeds numeric limit.')
        variables.append(IntegerVariable(name, 0, upper))
        return len(variables) - 1

    def row(name, terms, lower=None, upper=None):
        result = scale_integer_row(name, terms, lower, upper, numeric_limit=limit)
        # Conservative sum of absolute term maxima bounds every row activity.
        activity = sum(abs(value) * variables[index].upper for index, value in result.terms)
        if activity > limit:
            raise _Unsupported(f'{name}: row activity exceeds numeric limit.')
        rows.append(result)

    request = snapshot.request
    recipes = {item.recipe.id: item.recipe for item in snapshot.recipes}
    catalog = {item.ingredient_id: item for item in snapshot.ingredients}
    composition = {item.observation.basis.ingredient_id: item.observation for item in snapshot.nutrition if item.state == 'selected'}
    preparation = {key: value.preparation_state for key, value in catalog.items()}
    reviews = {item.review.recipe_id: item.review for item in snapshot.reviews}
    demand_terms, nutrient_terms, slot_variables = {}, {}, {}
    for slot in request.slots:
        position = slot.day, slot.slot
        slot_variables[position] = []
        for ref in slot.candidates:
            x = variable(f'choice:{slot.day}:{slot.slot}:{ref.recipe_id}', 1)
            slot_variables[position].append(x)
            recipe = recipes[ref.recipe_id]
            forbidden = set()
            if slot.locked is not None and ref != slot.locked:
                forbidden.add('locked_assignment_invalid')
            if snapshot.profile is not None:
                profile = snapshot.profile.value
                assessment = assess_recipe_ingredients(recipe, recipe_revision=ref.revision, catalog=catalog,
                    profile=profile, review=reviews.get(ref.recipe_id), servings=slot.servings)
                if assessment.hard_status == 'excluded':
                    forbidden.add('excluded_ingredient')
                if (profile.excluded_ids or profile.preferences) and assessment.coverage_status != 'complete':
                    forbidden.add('ingredient_coverage_unresolved')
            if snapshot.targets is not None:
                summary = calculate_recipe_nutrition(recipe, slot.servings, observations=composition,
                    preparation_states=preparation, as_of=request.as_of).summary
                for target in snapshot.targets.value.targets:
                    amount = getattr(summary.total, target.nutrient)
                    if amount is None:
                        forbidden.add('nutrition_missing')
                    else:
                        day = slot.day if snapshot.targets.value.period == 'daily' else None
                        nutrient_terms.setdefault((day, target.nutrient), []).append((x, amount))
            for line in scale_recipe(recipe, slot.servings):
                terms = demand_terms.setdefault((line.ingredient_id, line.dimension), {})
                terms[x] = terms.get(x, Fraction(0)) + line.exact_ticks
            choices.append(CompiledChoice(x, slot.day, slot.slot, ref, tuple(sorted(forbidden))))
            if forbidden:
                row(f'forbidden:{x}', ((x, 1),), 0, 0)
        row(f'slot:{position}', ((x, 1) for x in slot_variables[position]), 1, 1)
    if request.repeat_cap is not None:
        for identity in sorted(recipes):
            row(f'repeat:{identity}', ((item.variable, 1) for item in choices if item.recipe.recipe_id == identity), upper=request.repeat_cap)
    if snapshot.targets is not None:
        targets = snapshot.targets.value
        days = sorted({slot.day for slot in request.slots}) if targets.period == 'daily' else [None]
        for day in days:
            for target in targets.targets:
                row(f'nutrition:{day}:{target.nutrient}', nutrient_terms.get((day, target.nutrient), ()), target.lower, target.upper)

    products = {item.product.contents.ingredient_id: item for item in snapshot.products}
    dimension_presence = {}
    for (identity, dimension), terms in sorted(demand_terms.items()):
        tag = f'{identity}:{dimension}'
        # Maximum per slot (not per recipe) avoids counting mutually exclusive choices.
        upper = ceil(sum((max((terms.get(x, Fraction(0)) for x in ids), default=Fraction(0))
            for ids in slot_variables.values()), Fraction(0)))
        stock = tuple(item for item in snapshot.pantry.quantities if item.ingredient_id == identity)
        pantry = sum(item.ticks for item in stock if item.dimension == dimension)
        b = variable(f'present:{tag}', 1)
        dimension_presence.setdefault(identity, []).append(b)
        for x in terms:
            row(f'presence:{tag}:{x}', ((x, 1), (b, -1)), upper=0)
        row(f'presence-upper:{tag}', ((b, 1), *((x, -1) for x in terms)), upper=0)
        if any(item.dimension != dimension for item in stock):
            row(f'pantry-dimension:{tag}', ((b, 1),), 0, 0)
        d = variable(f'demand:{tag}', upper)
        row(f'demand:{tag}', (*terms.items(), (d, -1)), 0, 0)
        qmax = max(0, upper - pantry)
        q, z = variable(f'shortfall:{tag}', qmax), variable(f'shortfall-positive:{tag}', 1)
        row(f'shortfall-lower:{tag}', ((q, 1), (d, -1)), lower=-pantry)
        row(f'shortfall-upper:{tag}', ((q, 1), (d, -1), (z, pantry)), upper=0)
        row(f'shortfall-active:{tag}', ((q, 1), (z, -qmax)), upper=0)
        record = products.get(identity)
        usable = (record is not None and record.product.contents.dimension == dimension and record.state == 'fresh'
            and record.observation is not None and (record.observation.status != 'estimated' or request.allow_estimated_prices))
        package = record.product.contents.ticks if usable else 1
        cost = record.observation.price.amount_cents if usable else None
        nmax = (qmax + package - 1) // package if usable else 0
        n, y = variable(f'packages:{tag}', nmax), variable(f'packages-positive:{tag}', 1)
        if not usable:
            row(f'unavailable-purchase:{tag}', ((q, 1),), 0, 0)
        row(f'package-cover:{tag}', ((n, package), (q, -1)), lower=0)
        row(f'package-ceiling:{tag}', ((q, 1), (n, -package), (y, package - 1)), lower=0)
        row(f'package-positive:{tag}', ((n, 1), (y, -1)), lower=0)
        row(f'package-active:{tag}', ((n, 1), (y, -nmax)), upper=0)
        if cost is not None:
            objective.append((n, cost))
        ingredients.append(CompiledIngredient(identity, dimension, tuple(sorted(terms.items())), b, d, q, z, n, y,
            pantry, package, cost))
    for identity, ids in sorted(dimension_presence.items()):
        row(f'dimension:{identity}', ((b, 1) for b in ids), upper=1)
    row('budget', objective, upper=request.budget.amount_cents)
    return CompiledModel(snapshot.fingerprint, limit, tuple(variables), tuple(rows), tuple(choices),
        tuple(ingredients), tuple(objective))


def check_integer_values(model, values):
    """Evaluate compiled domains/rows exactly, without domain audit or solving."""
    if not isinstance(model, CompiledModel) or not isinstance(values, tuple) or len(values) != len(model.variables):
        raise ValueError('Supply one integer value per compiled variable.')
    failed = []
    for index, (variable, value) in enumerate(zip(model.variables, values)):
        if type(value) is not int or not variable.lower <= value <= variable.upper:
            failed.append(f'domain:{index}')
    if failed:
        return tuple(failed)
    for row in model.rows:
        activity = sum(values[index] * coefficient for index, coefficient in row.terms)
        if (row.lower is not None and activity < row.lower) or (row.upper is not None and activity > row.upper):
            failed.append(row.name)
    return tuple(failed)


def assignment_values(model, selected_variables):
    """Construct diagnostic auxiliary values for a complete or invalid assignment.

    Fractional final demand uses a floor solely to expose the unsatisfied demand
    equality; it is never accepted as a rounded quantity. This is not a search.
    """
    if not isinstance(model, CompiledModel) or not isinstance(selected_variables, tuple):
        raise ValueError('Supply a compiled model and immutable choice variable IDs.')
    allowed = {choice.variable for choice in model.choices}
    if len(set(selected_variables)) != len(selected_variables) or any(type(x) is not int or x not in allowed for x in selected_variables):
        raise ValueError('Choices must be unique compiled choice variable IDs.')
    selected = set(selected_variables)
    values = [0] * len(model.variables)
    for x in selected:
        values[x] = 1
    for item in model.ingredients:
        demand = sum((amount for x, amount in item.contributions if x in selected), Fraction(0))
        d = demand.numerator // demand.denominator
        q = max(0, d - item.pantry_ticks)
        n = (q + item.package_ticks - 1) // item.package_ticks if item.price_cents is not None else 0
        for index, value in ((item.presence, int(any(x in selected for x, _ in item.contributions))),
                (item.demand, d), (item.shortfall, q), (item.positive_shortfall, int(q > 0)),
                (item.packages, n), (item.positive_packages, int(n > 0))):
            values[index] = value
    return tuple(values)
