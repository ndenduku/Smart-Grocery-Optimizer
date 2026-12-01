# Immutable store/product catalog and price history

Status: version-5 schema and CatalogRepository implemented. All 268 tests passed
on November 25, 2026, including 21 catalog persistence checks. Manual catalog and
pricing UI are also implemented; no live price source is connected.
Personal database remains unmigrated.

## Storage and function purposes

| Table | Purpose |
| --- | --- |
| stores | Specific location, USD currency, and registration time |
| products | Reviewed whole-package contents with ingredient/store references |
| price_observations | Append-only prices, exact package basis, source and timestamps |

Version 5 is additive. A composite foreign key binds quotes to product, store,
ingredient, quantity, and dimension. Prices/quantities must fit SQLite signed
64-bit integers. Updates, deletes, duplicate identities, and INSERT OR REPLACE
cannot rewrite catalog identities or observations. Corrections append new records;
package changes need a new product ID. There is no retirement or merge mechanism
yet, so callers explicitly choose products rather than assuming old entries inactive.

| Method | Purpose |
| --- | --- |
| create_store/get_store/list_stores | Register/read explicit locations |
| create_product/get_product/list_products | Register/read reviewed store-scoped packages |
| append_price | Append a validated quote with a separate actual storage timestamp |
| price_history | Read all observations in deterministic source/storage chronology |
| select_price | Explain newest-known quote usability or rejection |
| latest_eligible | Return only a fresh unambiguous stored observation |

Construct the repository with an explicit connection factory for a version-5
database. Reads can share a caller-owned active transaction for future shopping
snapshots. No method initializes/migrates a file or contacts a provider. Catalog
data remains shared locally, not per-user private data or authenticated claims.

## Historical eligibility

Source observed_at and recorded_at stay distinct from stored_at, controlled by
the repository's injected clock (UTC now by default). All serialize as fixed-width
UTC microseconds. Stores/packages also retain actual registration times; package
review time is explicit provenance.

A quote backdated to yesterday but imported today cannot appear in an as-of-
yesterday estimate. Selection excludes quotes whose observation, declared recording,
or actual storage time is after as_of. A product reviewed/stored later is also
unavailable. Clock accuracy remains an operational assumption, not a tamper-proof
audit service. Provenance labels do not independently verify a source or price.

## Newest-known policy

Within a store/product, consider records known at as_of. Order newest first by
observed_at, recorded_at, and stored_at. Assess the newest candidate using explicit
max_price_age and valid_until, retaining its estimated/verified status.

- Fresh is usable; unknown means there is no known observation.
- Stale/expired keeps the rejected record in select_price.record with no usable
  observation. Older quotes are not revived after a possibly superseding price.
- product_unavailable means the package review/storage lies after as_of.
- ambiguous means multiple records tie on all three ordering times. Do not select
  an arbitrary ID, price, or verification status. Append an explicitly later
  correction while retaining the earlier records.

Newer estimates are not replaced by older verified prices. latest_eligible returns
None for nonfresh states. Use select_price to present the rejection reason; None
never means zero cost. products.py remains responsible for package math and totals.

## Verification and next step

Tests cover exact round-trips, references, package-basis foreign keys, immutable
SQL history, duplicates, time cutoffs, freshness/expiry/ties, capacity, read-only
snapshots, concurrent appends, version-4 preservation, rollback, and legacy setup.
All database fixtures are disposable. No dependencies or Git changes were made.

Manual entry/history and product-selection estimates are now implemented; see
CATALOG_SHOPPING_UI.md. They preserve source/status/time details and incomplete
totals. Next are nutrition models and recipe totals. Personal migrations and
external integrations still need separate approval.
