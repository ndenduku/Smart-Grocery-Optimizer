# Pantry-aware grocery preview

Status: pure calculation, snapshot service, and /groceries UI implemented.
All 200 tests passed on November 25, 2026, including the 21 grocery checks.
Personal database unchanged. The ad-hoc preview needs no schema beyond version 3;
saved plans require version 4. No dependencies were added.
Browser interaction/layout review remains pending.

## User workflow

Open /groceries after the same version-3/local-owner setup used by recipe pages.
Choose each visible recipe once and enter its total requested servings. Submit
to /groceries/preview, or change selections/servings and recalculate.

The result shows required ingredient quantities, reviewed compatible pantry
availability, stock used in the projection, and missing quantities. All calculations
use canonical ingredient IDs and exact arithmetic. Unmapped pantry records are
listed with links to review their contents. This is not a saved weekly plan or a
reservation: nothing is consumed, stored, ordered, or purchased.

## Functions and responsibilities

| Function/model | Purpose |
| --- | --- |
| build_grocery_preview | Combine all selected recipe demand, then subtract compatible pantry totals once |
| RequestedRecipe | Carry a recipe ID and requested servings, without an acting owner field |
| GroceryPreviewService.preview | Load allowed recipes, pantry quantities, and ingredient labels in one read transaction |
| GroceryLine | Keep required/available/used/missing quantities, or explicit dimension conflicts |
| GroceryPreview | Retain selections, result lines, unresolved pantry records, and completeness status |

Shared repository reads accept an existing connection only when it already has
an active transaction. Standalone calls still own and close their own read scope.
This lets the service retain a single SQLite snapshot across recipe and pantry
reads without bypassing recipe visibility rules. A WAL-mode concurrency test
verifies that a writer's committed pantry edit cannot mix into an existing preview.
Only the disposable test fixture changes journal mode; the app does not do so.

## Quantity and completeness semantics

First combine every selected recipe's exact scaled requirements. Only then enforce
whole canonical ticks, preserving valid totals made from fractional intermediate
lines. Repeat selections are supported by the service for future meal slots; the
current UI uses one row per recipe with total servings and rejects duplicate IDs.

For each demanded ingredient with compatible stock:

- Available is the sum of reviewed total holdings, never multiplied by legacy
  package counts.
- Used is the smaller of required and available stock.
- Missing is required minus used, with a minimum of zero.

An unmapped pantry item is excluded from availability and remains visible as
unresolved. Its name cannot establish ingredient identity. Any unmapped item makes
the preview incomplete because it might contain a required ingredient.

If a demanded ingredient has stock mapped under an incompatible dimension, its
available/used/missing values remain unresolved (None). The page shows "Needs
review" and does not invent a density or count-to-weight conversion. Other
ingredients may still have useful resolved rows. Conflicts among unrelated mapped
ingredients do not block requirements that do not use them.

GroceryPreview.complete means there are no unmapped records or demanded-ingredient
stock conflicts. It does not mean zero shortfall, nutrition completeness, verified
prices, or readiness to place an order. Quantity/precision errors within recipe
demand produce HTTP 400 instead of a silently rounded result.

## Access and current limits

The server-configured local owner controls which recipes can be selected. Unknown
and inaccessible private recipe IDs both return HTTP 404; public recipes may be
selected by other registered local owners. Submitted owner fields are ignored.
Missing owner/schema setup stays HTTP 503 without migration or profile creation.
Input is bounded to 1–100 selected recipes and the recipe pages' exact serving
syntax. All requests are GET-only and calculations use the latest visible data
at the start of the read snapshot, not cached selections from an earlier preview.

Pantry remains the existing shared local dataset; recipe owner scopes do not
provide per-user pantry isolation or authentication. Do not represent this as a
shared multi-user deployment. No store products, package counts, prices, tax,
nutrition, or budget feasibility are inferred. Partial results must not be shown
as a finalized shopping list.

## Next step

Saved weekly meal plans now reuse the snapshot calculation after validating their
accepted recipe revisions. See MEAL_PLANS.md. Pure package/price calculations now
exist in products.py and are connected to version-5 manual catalog selection at
/shopping; see PRODUCT_PRICING.md and CATALOG_SHOPPING_UI.md. Next are nutrition
models and recipe totals. Personal upgrades/backups still require separate approval.
