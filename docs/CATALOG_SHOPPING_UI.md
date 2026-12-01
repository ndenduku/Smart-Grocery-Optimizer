# Manual catalog and package estimates

Status: catalog entry, price history, and explicit priced-shopping pages implemented.
All 268 tests passed on November 25, 2026, including 21 new catalog/shopping UI
and snapshot checks. Browser layout/interaction remains unverified. No personal
migration, dependency installation, external call, or Git operation was performed.

## Setup and pages

Use an approved version-5 database and registered SMART_GROCERY_OWNER_ID, configured
before server startup. A shared read-only gate checks setup; ordinary requests never
upgrade a database or create a profile. Missing setup returns HTTP 503 while older
features continue working where already configured.

| Page | Purpose |
| --- | --- |
| /catalog | Register an explicit USD store location and browse stores |
| /catalog/stores/{id} | Review/store whole-package ingredient contents |
| /catalog/stores/{id}/products/{id} | Inspect price history and append an observation |
| /shopping | Select store/packages for a grocery preview or accepted saved plan |

Catalog records are shared locally, immutable, and manual. Corrections append new
records; there is no editing, deletion, or retirement UI. Registered local profiles
are not authenticated accounts. Live providers, stock feeds, and online purchasing
are not connected.

## Manual entry and provenance

Stores require a name and specific branch/location. Packages require an explicit
canonical ingredient/preparation state, total contents of one purchasable package,
unit, mapping source/note, and review confirmation. Package mapping review time is
recorded from the server clock; contents are never guessed from a label.

Price entry requires a whole-package regular pre-tax USD amount, declared estimated
or user-verified status, source/reference, and observation timestamp. Offset-aware
ISO timestamps are required; naive timestamps are rejected rather than assigned a
timezone. Valid-until is optional. The server controls recording/storage times;
submitted owner/recording fields cannot change those values. The app does not
independently verify a declared source or price status.

Source observations cannot lie after the manual recording time. Prices use exact
integer cents with at most two input decimal places. Package amounts must fit the
existing canonical tick precision and storage capacity. Forms are signed against
their action, actor, immutable store/product scope, and generated record ID.
Altered/cross-action/cross-store forms fail, and replay cannot replace history.
Keys are per process: use one local worker and reload forms after restart.

The history page displays observed, recorded, and actual stored times separately,
plus the newest-known assessment under a visible maximum-age policy. Seven days
is the editable initial UI value, not a universal claim of price reliability.

## Estimate workflow

Open a grocery preview and follow "Estimate packages at a store", or use the
package-estimate link on a saved plan. The plan path retains accepted-recipe-revision
checks and returns HTTP 409 if review is needed. Private recipe/plan IDs remain
inaccessible to other local owners, with the same HTTP 404 as missing records.

1. Choose a store and maximum quote age, then load that store's packages.
2. Explicitly select compatible packages for required ingredients.
3. Calculate package counts, projected surplus, and costs.

Store selection is a separate form so changing stores discards prior package
choices. Product candidates must match store, canonical ingredient, dimension,
and review/storage availability. No cheapest match is selected automatically.
Unknown products or incompatible/stale selections require review rather than substitution.

ShoppingPreviewService reads current permitted recipes or accepted plan, pantry
stock, ingredient labels, products, and prices in one shared transaction. A
concurrent price append cannot mix into that established snapshot. The web uses
the current server-clock instant; it does not accept a browser-supplied as-of time.
The service's price as_of parameter scopes catalog eligibility, not reconstruction
of historical recipe or pantry states.

## Totals and purpose of implemented functions

CatalogWebContext supplies the read-only setup gate, injectable UTC clock, and
action-bound forms. Input helpers validate exact decimal cents, canonical amounts,
explicit time offsets, and bounded age policy. Currency display uses integer
division, avoiding Decimal-context rounding even for large totals.

ShoppingPreviewService.preview loads one consistent snapshot and validates explicit
product selections. It reuses build_shopping_estimate for whole-package math and
retains catalog rejection reasons, including ambiguous newest prices. Catalog
reads accept a shared transaction and filter products by as-of availability.

The page distinguishes known subtotal from complete pre-tax estimate. Unmapped
inventory, incompatible quantities, missing packages, or unusable quotes withhold
the complete total. Fresh estimated prices stay labeled estimated; stale, expired,
unknown, future, or ambiguous quotes do not become free purchases. Zero shortfall
needs no product or quote. Source/status/observation time remain visible for chosen
quotes. Tax, fees, deposits, promotions, loyalty conditions, and availability are
excluded. No purchase, inventory consumption, or budget-feasibility claim is made.

## Next step

Nutrition domain models and recipe-level calculations are implemented; see
NUTRITION_MODEL.md. Next is immutable observation persistence and reviewed manual
mapping/preview services. Keep provenance and preparation explicit before any
nutrition provider integration or nutritional constraints.
