# Recipe domain and serving calculations

Status: immutable domain models and pure serving calculations implemented in
recipes.py. Recipe storage and owner-scoped CRUD services are also implemented;
local CRUD pages and previews are implemented. See RECIPE_STORAGE.md and RECIPE_UI.md.
All 154 tests passed on November 25, 2026, including 19 recipe-model/scaling tests.

## Model responsibilities

| Model | Purpose |
| --- | --- |
| Recipe | Stable recipe ID, name, owner ID, base yield, required ingredients, instructions, provenance, and visibility |
| RecipeIngredient | An exact positive Quantity for the complete base yield, with preparation notes |
| RecipeProvenance | Declared custom/imported origin, attribution, optional source reference and usage note |
| RecipeSelection | A recipe and an exact positive number of requested servings |
| ScaledIngredient | A scaled line with exact fractional ticks, before final aggregation |

Recipe and ingredient IDs must refer to explicit canonical identities. Pure models
cannot check their existence in a database. Recipe ingredients and instructions
are nonempty immutable tuples; all ingredient lines are required. Optional lines,
substitutions, cooking yields, nutrition, and leftovers are not inferred.

Base yield and requested servings accept integers, decimal strings, Decimal, or
Fraction values. Floats, booleans, nonfinite values, and nonpositive yields are
rejected. Recipes are unchanged when scaled; a selection is not a saved meal plan.

## Ownership and provenance boundary

Every Recipe requires an explicit owner_id. Visibility defaults to private.
An imported origin requires attribution, a source reference, and a usage note.
Public visibility requires an explicit usage note as well. These are declared
metadata, not authentication, authorization, or verified permission to publish.
Imported does not imply public, and no recipe is actually published by these models.

Persistence validates local owner and ingredient references, retains source and
creation/update/source-recording timestamps, and requires an explicit acting
owner on every read or write. Private recipes are owner-scoped; public recipes
may be read by other registered owners but edited only by their owner. These
rules are tested, but no authentication system is implemented. Actual external
retrieval times and public-recipe copying remain deferred. Copying should create
a new identity with retained attribution and a source relationship.

## Function purposes and precision

- scale_recipe(recipe, servings) multiplies each base line by requested/base
  servings, preserving notes and exact fractional canonical ticks.
- recipe_requirements(recipe, servings) aggregates one recipe's scaled lines and
  returns ingredient IDs mapped to Quantity values.
- combined_requirements(selections) combines shared demand across all selections
  before enforcing whole-tick measurement precision. Repeated selections count
  as repeated meals, even if they refer to the same recipe ID.

All arithmetic uses exact rational values, independently of Decimal context
precision. Quantities are combined only when ingredient identity and dimension
agree. No density, count-to-weight, preparation-state, or substitution conversion
is inferred.

The final per-ingredient total must fit a whole canonical tick: 1 mg, 1 microliter,
or 0.001 each. Otherwise RecipePrecisionError identifies the ingredient requiring
adjusted servings or explicit quantity review. Nothing rounds silently. For
example, three scaled lines of one-third mg combine to one mg, but one such line
on its own cannot become a Quantity. Call combined_requirements on the complete
selection list rather than finalizing and rounding individual recipes first.

## Example

```python
from quantities import Quantity, missing_quantities, plan_purchase
from recipes import Recipe, RecipeIngredient, RecipeProvenance, recipe_requirements

# Quantities describe the full two-serving base yield.
recipe = Recipe(
    id="example-recipe", name="Rice bowl", owner_id="example-owner",
    base_servings=2,
    ingredients=(RecipeIngredient(Quantity.from_amount("rice", 550, "g")),),
    instructions=("Cook the rice.",),
    provenance=RecipeProvenance("custom", "Example author"),
)
demand = recipe_requirements(recipe, 2)
pantry = (Quantity.from_amount("rice", 300, "g"),)
missing = missing_quantities(demand.values(), pantry)
purchase = plan_purchase(missing["rice"], Quantity.from_amount("rice", 500, "g"))
assert purchase.package_count == 1
assert purchase.surplus.amount_in("g") == 250
```

These example IDs are illustrative, not records created in the personal database.
When using IngredientRepository.project_pantry, carry unmapped_items alongside
the calculations so incomplete inventory remains visible.

## Next implementation slice

Completed: version-3 migration and owner-scoped repository. Exact yields, ordered
lines, source metadata, timestamps, and revisions survive persistence round-trips.
Transactional CRUD, privacy boundaries, and upgrade failure recovery are tested.

Completed: local recipe CRUD pages and serving previews with a server-side actor,
stale-revision handling, and graceful setup messaging for older databases.
Next: aggregate selected recipe servings and reviewed pantry stock into a grocery
preview. Personal migration still requires separate approval.
