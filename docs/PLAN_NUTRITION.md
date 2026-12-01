# Saved-plan nutrition previews

Implemented November 25, 2026. All 329 tests passed, including 15 new plan-nutrition
checks using synthetic food values and disposable databases. No schema change,
personal migration, dependency installation, external data call, or Git operation
was needed. Browser layout and interactions remain unverified; HTTP routes and
rendered content were checked in-process.

## Workflow

With an explicitly configured version-6 database and registered local owner, open
a saved plan and select **Preview plan nutrition**. The read-only route is
`/meal-plans/{id}/nutrition`. It uses saved serving quantities and currently accepted
nutrition evidence. Browser parameters cannot override the owner, servings, or
evidence cutoff; the server supplies the current timestamp.

The page shows totals for all planned meals, each scheduled day, and each meal.
Each scope separates known subtotals from complete totals and identifies ingredients
with missing coverage for each nutrient. Meal details retain source reference,
version, quantity/preparation basis, observation/recording/storage times, and source
review note/time. Evidence-review links allow explicit manual corrections.

These are totals for scheduled food, not a complete record of intake. Unscheduled
meals contribute no calculation, and days without any scheduled meals are labelled
without assigning an intake total. No daily averages, household per-person
assumptions, target comparisons, or dietary adequacy claims are made.

## Functions and calculation boundaries

| Component | Purpose |
| --- | --- |
| RecipeNutritionService.preview | Calculate one recipe, optionally using a caller's active read transaction |
| PlanMealNutrition | Associate a scheduled occurrence with its exact recipe nutrition and reviewed sources |
| PlanDayNutrition | Group scheduled meals and their independent nutrient coverage by day |
| MealPlanNutritionSnapshot | Retain reviewed plan, day results, aggregate coverage, ingredient labels, and unplanned days |
| MealPlanNutritionService.preview | Check plan ownership and accepted recipe revisions, then calculate all meals in one snapshot |
| plan_preview route | Enforce setup and server owner/time; render results or actionable recipe-review guidance |

Repeated recipes remain separate scheduled occurrences, each scaled to its own
servings. Exact contributions are combined with `combine_nutrition`; per-serving
values and displayed totals are never rounded or reinterpreted as portions for
the whole plan. Missing ingredient IDs are deduplicated within each nutrient's
coverage list, while their repeated meal contributions still count in totals.
A missing fat value does not hide known energy. Wrong quantity dimensions and
unreviewed, unavailable, or invalidated evidence stay unresolved.

Nutrition is calculated for the full planned recipe quantities. Pantry availability
is neither read nor subtracted: already-owned food contributes nutrition too.
No recipe, plan, source selection, or inventory is modified by previewing.

## Access, revisions, and consistency

Plans remain private to their local owner; missing and inaccessible plans both
return HTTP 404. Local owner namespaces still do not provide authentication.
Use the existing local setup boundaries rather than exposing this as a shared service.

The plan stores accepted recipe revision numbers, not historical recipe copies.
Any changed or now-inaccessible recipe blocks all nutrition totals with HTTP 409
and a link to edit/review the plan. Hidden recipe details are omitted. The owner
must explicitly review current recipes and save before recalculation succeeds.

Plan, visible recipes, canonical ingredient descriptions, and source reviews are
read in one transaction. Concurrent recipe edits or source corrections cannot mix
into an established preview. A later request sees the changes and may require
recipe review. Nutrition evidence uses the current accepted source at the server
cutoff; source choices are not frozen when a plan is saved. This is not a historical
reconstruction of food intake or a guarantee about future source availability.

An older schema returns the existing nutrition setup page with HTTP 503. Requests
never migrate or register owners. Nutrition previews require at least version 6;
the latest schema is version 8, which also supports stored ingredient profiles/reviews. Personal database upgrades
still need separate approval.

## Verification

```sh
.venv/bin/python -B -m unittest discover -s tests -v
```

New checks cover exact repeated/fractional servings, meal/day/plan totals, complete
and partial nutrients, zero versus unknown, unmapped evidence, wrong dimensions,
historical source cutoff, recipe changes and explicit reacceptance, owner access,
newly private recipes, no stock subtraction/writes, concurrent recipe/source
corrections, HTML escaping, ignored browser overrides, shared-transaction guards,
and read-only legacy setup.

Target scope, ownership, and incomplete-data comparisons are now designed in
[NUTRITION_TARGETS.md](NUTRITION_TARGETS.md). Pure target models and snapshot
comparison functions are implemented. Version 7 now adds stored targets and explicit
plan comparisons; see [TARGET_STORAGE_UI.md](TARGET_STORAGE_UI.md). The latest suite
passes all 380 tests. Plan nutrition pages retain their existing calculation rules.
No target values or nutritional advice are inferred.
