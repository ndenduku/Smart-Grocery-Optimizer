# Nutrition observations and recipe totals

Status: pure models and quantity/recipe calculations implemented in nutrition.py.
All 329 tests passed on November 25, 2026, including 25 pure nutrition checks,
21 storage/workflow checks, and 15 saved-plan nutrition checks using synthetic fixtures only. Version 6 persistence
and manual pages are documented in [NUTRITION_STORAGE.md](NUTRITION_STORAGE.md).
No nutrition provider is connected. Personal database is unchanged.

## Function and model purposes

| Component | Purpose |
| --- | --- |
| NutrientValues | Exact energy/macros/fiber with None for each missing nutrient |
| NutritionObservation | Source values for a specific ingredient, preparation, and positive quantity basis |
| nutrition_for_quantity | Scale one compatible observation to an explicit ingredient amount |
| NutritionContribution | Preserve scaled values, coverage state, source, and exact ingredient amount |
| combine_nutrition | Aggregate nutrient-specific known subtotals and complete totals with missing ingredient IDs |
| calculate_recipe_nutrition | Scale recipe lines to requested servings and produce totals/per-serving values |
| RecipeNutrition | Recipe ID, exact servings, contribution summary, and per-serving nutrient values |

These calculations perform no database lookup or source selection. Callers supply
reviewed observations keyed by canonical ingredient ID, canonical preparation
states, and an explicit timezone-aware as_of. The persistence layer validates
identities and records actual local storage time separately.

## Basis, units, and provenance

Energy fields use kcal; protein, carbohydrate, fat, and fiber use grams. Values
accept nonnegative integers, decimal strings, Decimal, or Fraction and normalize
to exact rational values. Floats, booleans, negative sentinels, and nonfinite inputs
are rejected. No energy is inferred from macros and no missing nutrient becomes zero.

Each observation requires a positive Quantity basis, explicit preparation state,
source/reference, mapping note, observed/recorded times, and optional source version.
The basis may use mass, volume, or count, but only an exactly matching dimension
can scale a recipe amount. No density, count-to-weight, edible yield, or cooked/raw
conversion is inferred. Free-text preparation notes do not override canonical state.
Unknown/unspecified preparation states are unresolved, not wildcard matches.
Preparation-state strings compare exactly after trimming; aliases need review.

Source times must have offsets, normalize to UTC, and recording cannot precede
observation. observed_at is declared source snapshot/reference time, not a fabricated
laboratory measurement date. A future-dated observation or recording is unusable
at as_of. No universal nutrition freshness threshold is assumed. Source metadata
does not independently verify composition accuracy or preparation equivalence.

## Exact recipe arithmetic

Scale every recipe line by requested/base servings, preserving fractional canonical
ticks rather than rounding food amounts before nutrition arithmetic. Nutrient
contribution is source value multiplied by exact amount/basis. Per-serving results
divide complete requested totals by requested servings. Recipe and pantry data
are never modified.

Nutrition arithmetic can retain a sub-tick ingredient fraction; grocery Quantity
finalization still requires whole ticks under its existing rule. This distinction
does not imply greater measurement accuracy than the source data supports.

## Missing-data and coverage rules

Contributions report complete, partial, missing_observation,
missing_preparation_state, future_observation, preparation_mismatch, or
incompatible_dimension. Wrong canonical ingredient observations raise an error
instead of being substituted. A zero amount contributes known zero without
requiring composition data; recipe ingredient lines themselves remain positive.

For each nutrient independently:

- known_subtotal sums only available contributions.
- total is None if any required ingredient contribution lacks that nutrient.
- missing_by_nutrient identifies unresolved canonical ingredient IDs, deduplicated
  across repeated lines while retaining the individual source contributions.

Thus complete energy can coexist with unknown protein. A partial protein subtotal
is not a complete protein total. Per-serving missing values stay None. Empty
aggregation means no required food and yields zero; missing positive food does not.
Immutable coverage mappings prevent accidental edits after calculation.

## Scope and next step

Fixture numbers are synthetic arithmetic inputs, not factual food nutrition.
No inferred nutritional goals, tolerances, recommendations, dietary classification,
allergen inference, retention factors, or medical guidance are implemented.
Stored canonical ingredient preparation values must be reviewed before matching
a real provider record.

Saved-plan aggregation now preserves independent nutrient coverage and accepted
recipe revisions; see [PLAN_NUTRITION.md](PLAN_NUTRITION.md). Explicit user-entered
targets, exact comparison rules, and version-7 storage/UI are now implemented; see
[TARGET_STORAGE_UI.md](TARGET_STORAGE_UI.md). Provider integration and personal
migrations still require separate approval.
