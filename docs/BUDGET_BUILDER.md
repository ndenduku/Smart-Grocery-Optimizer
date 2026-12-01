# Budget-first recipe builder

`/budget-builder` provides a simpler entry point to the existing audited greedy
planner. It accepts a USD item budget, Monday week start, 1–12 people, 1–7 days,
requested meal types, 1–100 candidate recipes and an optional repeat cap. Each
person receives one recipe serving per requested meal. All selected recipes are
eligible for all requested meal types; there is no inferred breakfast/dinner
classification. Dates begin on the chosen Monday.

Users choose explicit store packages, price age/estimated-price policy and
optional saved dietary/nutrition policies. These policies are enforced by the
existing planner. Nutrition constraints describe the total requested food, not
each person's complete intake. Imported recipe-source macros remain reference-only.

## Calculation and output

The page creates the same immutable PlannerRequest used by the advanced planner.
Signed options bind the store, recipe revisions, allowed package mappings and
owned policy revisions. The server supplies the actor and evidence clock. The
existing service loads one read snapshot, then greedy selection prefers the
lowest marginal whole-package cost. It combines shared ingredients and subtracts
reviewed pantry stock once. It does not optimize across package alternatives,
guarantee an optimum or prove infeasibility when it cannot fill all meals.

Results reuse the existing meal, package, evidence, rejection and audit details.
Only a complete feasible result shows remaining budget. Partial subtotals are
explicitly incomplete. Unknown, conflicting, stale or disallowed prices never
count as zero. Successful proposals use the existing separately confirmed save
flow; saved plans offer the printable ingredient-shortfall checklist. Previewing
does not save a plan, reserve inventory or change a database.

The budget covers estimated item purchases. No additional taxes, deposits,
shipping or fees are computed; source amounts may already include tax. The
estimate is not a guaranteed checkout total.

## Current data limitation

Open Prices barcode observations are not reviewed ingredient/package mappings.
The everyday starter intentionally has no fabricated packages or prices. Until
usable reviewed packages and observations cover a recipe's pantry shortfalls,
that recipe cannot generate a complete within-budget result. The builder lists
ingredients without registered packages and links to package review and observed
price import. That list is a setup aid, not certification that other quotes are
current; the planning engine checks actual price eligibility during preview.

This first version is recipe-based. Essential-food priorities, mixed baskets,
automatic substitutions and per-meal locks on this simplified form remain future
work. Individual locks/candidate sets are available in the advanced planner.

No dependencies, paid services, external requests, schema changes or solver
integration were added. The app remains stopped until explicitly launched.

## Verification

All 779 tests passed on November 29, 2026 (35.275 seconds). Existing Pydantic
field-attribute warnings remain; no application server was started.

Fourteen disposable-database HTTP tests cover combined package/pantry cost,
budget rejection, incomplete/unknown prices, repeats, explicit recipe exclusions,
price policy, people/day bounds, multiple meals, duplicate/tampered inputs,
private IDs, stale recipe revisions, separately confirmed save/checklist access,
read-only previews and legacy schema gates. Browser visual and keyboard review
of this new screen remains pending.
