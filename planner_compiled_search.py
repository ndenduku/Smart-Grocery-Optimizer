"""Bounded complete-choice enumeration over integer rows, without domain auditing."""
from dataclasses import dataclass
from itertools import islice, product
from math import prod

from planner_compiler import CompiledModel, assignment_values, check_integer_values
from planner_model_export import model_fingerprint


SEARCH_VERSION = 'compiled-choice-enumeration-v1'


@dataclass(frozen=True)
class CompiledSearchResult:
    model_fingerprint: str
    status: str
    total_combinations: int
    examined_combinations: int
    feasible_combinations: int
    selected_variables: tuple[int, ...]
    values: tuple[int, ...]
    best_total_cents: int | None


def search_compiled(model, *, max_combinations=10000):
    """Enumerate complete recipe choices, deriving auxiliaries then checking rows.

    This is a diagnostic for the compiler's encoding and auxiliary construction,
    not a general integer-program solver. It does not enumerate every auxiliary
    vector or prove that helper-generated auxiliaries exhaust arbitrary models.
    """
    if not isinstance(model, CompiledModel):
        raise ValueError('A compiled integer model is required.')
    if type(max_combinations) is not int or not 1 <= max_combinations <= 100000:
        raise ValueError('Combination limit must be a whole number from 1 to 100000.')
    metadata = {choice.variable: choice for choice in model.choices}
    # Slot equalities include empty slots; grouping only choice metadata would
    # accidentally omit an empty requested slot and change the assignment space.
    groups = tuple(tuple(index for index, _ in row.terms
        if 'locked_assignment_invalid' not in metadata[index].forbidden_codes)
        for row in model.rows if row.name.startswith('slot:'))
    total = prod(len(group) for group in groups)
    examined = feasible = 0
    best_key, best_ids, best_values, best_cost = None, (), (), None
    for selected in islice(product(*groups), max_combinations):
        examined += 1
        values = assignment_values(model, selected)
        if check_integer_values(model, values):
            continue
        feasible += 1
        cost = sum(values[index] * cents for index, cents in model.objective)
        key = cost, tuple(metadata[index].recipe.recipe_id for index in selected)
        if best_key is None or key < best_key:
            best_key, best_ids, best_values, best_cost = key, selected, values, cost
    status = 'limit_reached' if examined < total else 'minimum_found' if best_cost is not None else 'no_feasible_assignment'
    return CompiledSearchResult(model_fingerprint(model), status, total, examined, feasible,
        best_ids, best_values, best_cost)
