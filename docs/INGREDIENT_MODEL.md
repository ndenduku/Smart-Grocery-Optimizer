# Canonical ingredient foundation

Status: schema version 2 implemented and exercised on disposable databases.
The personal database has not been upgraded. Ingredient-review pages are implemented.
Ingredient persistence services are implemented in ingredients.py and verified
with disposable databases. All 100 tests passed on November 25, 2026.

## Purpose

Recipes and pantry stock need a shared identity before their quantities can be
combined safely. A display label is not that identity: dry rice and cooked rice
can share a name while representing different ingredients for calculation.

Version 2 is additive. It creates three tables, an index, and a stale-mapping
invalidation trigger. It does not alter or backfill the legacy pantry fields.

## Tables and responsibilities

| Table | Key | Purpose |
| --- | --- | --- |
| ingredients | Nonempty text id | Stable identity, display name, preparation state, optional category |
| ingredient_aliases | Integer id; unique ingredient/alias pair | Reviewed alternative labels that may produce multiple candidates |
| pantry_ingredient_mappings | Pantry item id | Explicit link from one pantry record to one canonical ingredient and exact total amount |

Ingredient IDs are strings compatible with quantities.Quantity. Creation services
generate stable opaque UUID-based IDs; existing IDs must not change when
display names change. Names are intentionally not unique. Preparation state
defaults to `unspecified`, which does not imply raw, cooked, drained, or dry.
Changes that alter ingredient meaning should create a new identity rather than
silently changing the meaning of existing recipe and pantry references.

Aliases have a review note and UTC review timestamp. The same alias may refer to
multiple ingredients because preparation state or other context can be necessary
to resolve it. SQLite NOCASE provides ASCII case-insensitive comparison, not
complete Unicode normalization. There is no fuzzy matching or automatic merge.
The lookup service returns candidates and preserves ambiguity.

## Reviewed quantity mappings

A pantry mapping contains:

- The existing pantry item ID and canonical ingredient ID.
- Exact total contents in integer ticks, not contents per package.
- Dimension: mass, volume, or count.
- A nonempty review note and UTC timestamp.

Ticks have the same meaning as the calculation layer: milligrams, microliters,
or thousandths of an item. Database INTEGER capacity limits stored values to
SQLite's signed 64-bit range; save_mapping validates that boundary explicitly.
Unlike legacy REAL quantities, mapped amounts do not rely
on binary floating-point arithmetic.

For example, a row with quantity 2 and unit `1 lb bag` remains unchanged. It
contributes nothing to canonical calculations until an explicit mapping records
verified total contents and ingredient identity. The system must not infer those
contents from the label or multiply a total mapping by the legacy quantity again.

Each pantry item can map to only one ingredient. Mixed products that require
multiple ingredient components are unsupported and stay unmapped for now.
Missing mappings mean unresolved inventory, not zero inventory and not permission
to guess. Future grocery results must expose unresolved records and assumptions.

## Keeping mappings valid

The invalidation trigger removes a mapping when the corresponding pantry item's
name, quantity, or unit changes. It does nothing for unchanged values or price-only
edits. Category is classification metadata and does not change mapped contents.
Deleting the pantry item cascades to its mapping.

This supports the existing forms without requiring them to understand canonical
units. A future mapping service can update legacy values and replace the reviewed
mapping in the same transaction. Mapping invalidation rolls back if the edit fails.

Deleting an ingredient used by pantry mappings is restricted. Aliases cascade
when an otherwise unused ingredient is deleted. Category references are checked;
they never determine ingredient identity or measurement dimension.

## Compatibility and migration

Version 1 remains unchanged. Upgrade supports both recognized unversioned legacy
databases and version 1 databases with history. Fresh version 2 databases contain
no seeds. The existing demo initializer remains legacy-compatible.

Tests compare original pantry records before and after upgrade, check constraints
and cascades, and run the existing HTTP/database regression contract against both
the legacy and latest schemas. No migration is applied during application startup.
Operational approval and backup requirements remain in MIGRATIONS.md.

## Persistence service responsibilities

IngredientRepository requires an explicit connection factory. It has no default
personal database and does not migrate or create tables. Supply database.connection
only after selecting an approved version-2 database before the module loads.

| Function | Purpose |
| --- | --- |
| create_ingredient | Create a distinct canonical identity, with validated metadata and category |
| get_ingredient | Fetch one chosen identity; return None if missing |
| list_ingredients | List explicit identities for user selection without merging names |
| add_alias | Add or renew an explicitly reviewed alias for one chosen ingredient |
| find_alias_candidates | Return all exact ASCII case-insensitive alias candidates in deterministic order |
| pantry_snapshot | Read the current legacy name, quantity, and unit for review |
| save_mapping | Save or replace an exact total amount after checking the review is current |
| project_pantry | Read mapped Quantity values and unresolved PantrySnapshot records together |

Mapping writes compare the submitted pantry snapshot to current name, quantity,
and unit while holding a write lock. Stale values raise StalePantryReviewError.
Deleted/missing references raise MissingRecordError. Prices do not affect content
review. Validation failures leave an existing mapping intact.

A snapshot is a consistency check, not authorization or proof that a person has
verified the contents. The UI asks for a review note and explicit confirmation;
authentication and authorization remain future work. The service does not infer
package contents or edit legacy stock.

Projection returns immutable tuples without aggregating incompatible dimensions.
Pass projection.quantities to the quantity-calculation functions and carry
projection.unmapped_items into user-visible completeness information. An empty
unmapped list and a known zero quantity are different from unresolved inventory.
The projection never multiplies total mapped amounts by legacy package counts.

## Deferred work and next implementation

The ingredient-review interface is implemented in ingredient_routes.py with
templates for the overview, per-item review, and unavailable/setup state.
It supports creation, alias recording/candidate lookup, total quantity mapping,
and unresolved inventory. Signed hidden snapshots carry reviewed legacy values;
the repository still checks their freshness under a write lock before saving.
Stale submissions return HTTP 409 and clear proposed quantities; invalid forms
return HTTP 400; missing items return HTTP 404. An unsupported database returns
HTTP 503 without migration. Per-process signing assumes a single local worker.

Recipe domain modeling and serving scaling are implemented using canonical IDs
and exact quantities. See RECIPE_MODEL.md for declared ownership/provenance and
the next persistence slice. Personal-database migration and backups still require
separate approval. Browser usability has not yet been reviewed.

Authentication, per-user ownership, recipe tables, product packages, density/yield
conversions, mixed products, pantry lots, and expiry/reservation behavior remain
future work. Define ownership before exposing public/custom recipes or deploying
shared multi-user access.
