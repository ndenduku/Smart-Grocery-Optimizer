# Planner snapshot service and read-only preview page

Implemented November 26, 2026. All 536 tests passed, including 25 new repository,
snapshot-loading and HTTP workflow checks. Tests used disposable workspace
databases; the personal database is unchanged. HTTP forms/rendering were exercised
through the real ASGI app. Browser layout, keyboard interaction and visual usability
have not been reviewed.

## Setup and workflow

The planner requires schema version 8 and an existing registered local owner selected
by SMART_GROCERY_OWNER_ID. It adds no migration. Opening a page never migrates or
registers an owner; incomplete setup returns HTTP 503. Personal-database upgrades
still need separate approval through [MIGRATIONS.md](MIGRATIONS.md).

With the local app running, open `/planner` from the navigation bar:

1. Explicitly choose a store and load its packages. This reloads the planning form;
   choose the store before entering the other inputs.
2. Enter the Monday date, USD budget for new regular pre-tax purchases, maximum
   quote age, and explicit estimated-price policy. Optionally enter a repeat cap.
3. Optionally select owned nutrition targets as hard bounds for this run, and/or
   an owned ingredient profile. Neither is selected automatically. The confirmation
   explains that bounds cover all requested food, not inferred per-person portions.
4. Check each requested day/meal, enter exact positive servings, and explicitly
   select its allowed recipes from the multiple-choice list. A locked recipe must
   also be among that slot's candidates. Up to 28 requested slots and 100 unique
   candidate recipes are supported. An empty allowed list has an explained
   incomplete outcome rather than silently offering other recipes.
5. Select explicit packages for ingredients that may need new purchases. Missing
   package choices remain unresolved for positive shortfalls; fully covered stock
   needs no quote. No cheapest-package selection is made automatically.
6. Confirm the entered food, price policy, and hard constraints and preview.

The response shows selected and locked meals, requested unfilled slots, known
subtotal versus complete purchase estimate, package counts/surplus, nutrition
coverage, independent ingredient results, chosen marginal costs, admissible rank
alternatives, and rejected-candidate explanations. Evidence details include the
input fingerprint, algorithm/cutoff, audit status, policy revisions, quotes and
composition sources/bases/timestamps, and owned ingredient-review revisions.

An incomplete prefix's estimate covers selected food only. It is not the budget
for filling the remaining slots. Blocked inputs and incomplete greedy paths are
not labelled feasible, and a greedy dead end does not prove that no combination
can work. Totals retain unknown coverage and estimated-price status.

POST `/planner/preview` is a computation-only
request, with no plan, inventory, review, or policy writes. Repeating a preview can
produce different inputs/results as evidence or the server cutoff changes. Saving
a reviewed proposal is now a separate explicit confirmation action with fresh
revision/evidence checks; see [PLANNER_SAVING.md](PLANNER_SAVING.md).

## Responsibilities

| Component | Purpose |
| --- | --- |
| PlannerService.options | Offer visible recipes, owned policies, and store/packages available by the cutoff |
| PlannerOptions | Bundle form choices from one authorized read transaction |
| PlannerService.load | Build the immutable evidence snapshot in one read transaction, validating exact offered revisions |
| PlannerService.preview | Run the pure greedy algorithm after snapshot loading completes |
| PlannerAccessError | Keep missing and inaccessible selected records indistinguishable |
| PlannerStaleInputError | Require explicit input review after a candidate/policy revision changes |
| serving_input | Bound exact decimal/fraction browser input before shared positive-serving validation |
| quantity_text | Display exact source/package quantities in grams, millilitres or individual units |
| create_planner_router | Provide signed explicit inputs, read-only previews, setup and stale-input responses |
| DietaryRepository.review_context(as_of=...) | Optionally read the latest owned ingredient review known by the cutoff |

The review-context default remains unchanged for existing pages and writes. Its
new optional cutoff supports planner evidence reads; saving reviews still checks
the actual latest revision and does not ignore newer reviews.

## Snapshot loading and access

The actor is server-configured. PlannerService rejects a request whose declared
owner differs from the acting owner, then validates owner registration through
the recipe repository. Recipe reads are owned/public scoped; target/profile reads
are owner-only. Missing/private/foreign selected IDs return a generic access error.
Unknown or unregistered server actor setup returns 503 on pages. Local namespaces
remain distinct from authentication; this is not a shared authenticated deployment.

The loader begins one transaction and uses it for visible candidates, exact recipe
revisions, canonical descriptions, reviewed pantry, explicit store/packages, catalog
quote selection, owned policies, selected nutrition, and owned ingredient reviews.
Actual store/product storage timestamps and nutrition review description snapshots
are fetched with parameterized metadata queries in that same transaction because
the existing domain-returning repository APIs omit those fields.

Candidate/policy revision mismatches produce 409; the loader never accepts a new
revision silently. Missing or wrong-store products are rejected, and ingredient
IDs must match their selected packages exactly. Quotes use the catalog's newest
known selection at the cutoff, preserving ambiguous/stale/unknown states instead
of substituting older prices. Store/package/observation actual storage eligibility
is checked by existing catalog rules and frozen snapshot validation.

Nutrition sources come only from explicit reviewed selections, including invalidated
states. The historical reviewed name/preparation and actual source/review times
are retained. Unreviewed/unavailable composition is not filled from arbitrary newer
observations. Ingredient coverage uses only this owner's latest review known by
the cutoff, and retains stale recipe/description evidence for unresolved assessment.

Selection runs after the read transaction ends and uses the immutable loaded
snapshot. Concurrent edits therefore cannot mix new prices/stock with older recipe
or policy values within a run. The service is not a historical database replay:
recipe, pantry, and policy values are current at the read snapshot; the explicit
cutoff governs evidence eligibility, not reconstruction of prior edits.

## Signed forms and validation

Forms bind action, configured actor, store, offered recipe revisions, owned policy
revisions, and offered package IDs. Recipe/profile/target changes require reloading
and reviewing current inputs; stale responses contain no newly accepted form token.
Validation errors preserve the submitted values and original signed context.
Tampered scopes are rejected. Browser owner/cutoff fields cannot change the server
actor or clock. Changing the app process invalidates forms under the existing
single-local-worker signing pattern.

The domain validates Monday dates, unique requested positions, exact servings,
candidate caps/revision agreement, allowed locks, budget, repeat cap and policies.
Each slot has independent allowed candidates and fixed servings. The parser allows
the repeated fields required by 28 slots with up to 100 candidate recipes without
silently truncating choices. No new JavaScript or dependency was introduced.

## Verification and next step

```sh
.venv/bin/python -B -m unittest discover -s tests -v
```

The 25 new checks cover byte-unchanged read-only loading/previews, exact source
metadata, actor/private recipe scopes, stale recipe/policy revisions, foreign
policies, package bases, explicit composition/reviews, invalidated evidence,
historical actual-storage/review cutoff, ambiguous quotes, concurrent recipe/price/
stock edits, signed form scopes, server actor/time control, required policies,
locked and empty candidate slots, multiple/fractional inputs, unknown/estimated
costs, blocked stock, HTML escaping, late-created store/package rejection, and
read-only older-schema/missing-owner setup. Fixtures are synthetic, not food facts.

Confirmed proposal saving is now implemented separately from this preview;
see [PLANNER_SAVING.md](PLANNER_SAVING.md). It rechecks current evidence and saves
the exact accepted entries atomically without silently replanning. The latest
suite passes 559 tests. Next: versioned benchmark fixtures and a baseline runner.
