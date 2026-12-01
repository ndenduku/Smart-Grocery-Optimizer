# Product packages and price estimates

Status: pure store/product/price models and calculations implemented in products.py.
All 268 tests passed on November 25, 2026, including 26 product/price checks.
Version-5 catalog persistence is also implemented; see CATALOG_STORAGE.md.
Manual catalog and priced-shopping UI are implemented; see CATALOG_SHOPPING_UI.md.
No external integrations or dependencies were added.
Personal database unchanged.

## Function and model purposes

| Component | Purpose |
| --- | --- |
| Money | Nonnegative integer USD cents, without floats or exchange assumptions |
| Store | Specific store/location context for products and prices |
| ProductPackage | Total contents of one package with explicit ingredient mapping and review provenance |
| PriceObservation | Whole-package price, exact basis, declared status/source, observation and recording times |
| assess_price | Classify a price at an explicit time under an explicit age policy |
| estimate_purchase | Round a shortfall to packages and price a fresh matching observation |
| build_shopping_estimate | Combine explicitly selected products, preserving incomplete totals |

These immutable in-memory models do not themselves check database references;
the catalog repository validates references and exact package basis on persistence.
Callers choose products explicitly; no matching algorithm, cheapest-product search,
optimizer, or spending-improvement claim is implemented.

## Quantity and package boundaries

Package contents are an exact Quantity for the entire purchasable package.
Mapping note, source, and timezone-aware review time are mandatory. Neither names
nor legacy package labels establish ingredient equivalence. Mixed products,
density/yield conversions, and automatic package parsing are unsupported.

Products and prices must match the selected store/location. Each price retains
the package contents it describes, so changed ingredient, dimension, or size
cannot silently reuse a mismatched quote. Mappings reviewed after the estimate's
as-of time are rejected rather than introducing historical look-ahead.

Example: a 550 g shortfall and 500 g package require two packages, yielding
1000 g purchased and 450 g projected surplus. An explicitly supplied usable
fixture price of 399 cents gives a 798-cent line estimate. These are illustrative
inputs, not prices obtained from a store.

## Price provenance and freshness

PriceObservation requires a source, reference, observed_at, recorded_at, exact
package contents, and explicit Money. status is estimated or verified: a declared
provenance claim, not independent verification by this module. Unknown price is
no observation, never zero cents. An explicitly recorded free price is different.

Timestamps require offsets and normalize to UTC. recorded_at cannot precede
observed_at; optional valid_until must follow observation. Every assessment takes
explicit as_of and max_price_age values, with no hidden clock or global age rule.

| State | Rule | Cost treatment |
| --- | --- | --- |
| unknown | No observation | Withhold required purchase cost |
| future | Observation or recording after as_of | Withhold cost |
| expired | as_of at/after valid_until | Withhold cost |
| stale | Observation age exceeds max_price_age | Withhold cost |
| fresh | Available, unexpired, within age limit | Compute cost, preserving estimated/verified label |

The age boundary is inclusive; expiration is exclusive. Freshness does not prove
stock availability or guarantee checkout price. Zero shortfall needs no quote or
purchase and has zero spending.

## Costs and completeness

Only USD and unconditional regular pre-tax package prices are supported. No tax,
deposits, fees, shipping, loyalty conditions, promotions, or currency conversion
is applied. Integer cents multiply by integer package counts without rounding.
The catalog repository separately validates SQLite storage capacity.

Selected products are keyed by ingredient ID; observations by product ID.
CatalogRepository selects eligible observations; these pure calculations do not
choose among price histories.

ShoppingEstimate retains each package projection, assessment, known line cost,
and unresolved issue. known_subtotal sums usable costs only. total is None when a
needed product/price is missing or unusable, pantry quantities conflict, or unmapped
inventory remains. Known line costs stay provisional when stock is unresolved.
contains_estimated_prices marks estimated quotes actually included in costs.
Even a complete result with fresh verified observations is a pre-tax projection,
not a guaranteed checkout total, purchase, or budget-feasibility result.

## Next step

Version-5 catalog persistence and manual catalog/price-history/product selection
are implemented; see CATALOG_STORAGE.md and CATALOG_SHOPPING_UI.md. Next are
nutrition models and recipe totals. Live integrations, personal migrations,
and dependency installation still require separate approval.
