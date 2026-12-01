# Foundation design proposal

Status: quantity calculations, migration tooling, and the version 2 canonical
ingredient foundation implemented. Personal database unchanged.
Prepared: November 25, 2026.

## Current compatibility boundary

Existing pantry records store an item name, category, quantity, free-text unit,
and integer-cent unit price. The displayed quantity counts the entire listed
unit: two `15 oz can` units mean two cans, not two ounces.

Retain these fields and their current meanings until an explicit, reviewed
migration can preserve them. Do not parse ambiguous legacy text automatically.
Keep inventory valuation separate from future grocery purchase estimates.

## Proposed ingredient and quantity model

Use canonical ingredients as shared identities for recipe requirements and pantry
stock. Product names, brands, and packaging remain separate. Keep aliases as
reviewed mappings rather than merging records solely because names look similar.

An initial normalized design can use:

| Concept | Responsibility |
| --- | --- |
| Ingredient | Canonical name, category, and preparation state where relevant |
| Unit | Stable code, dimension, and exact factor to a canonical unit |
| Ingredient alias | Reviewed alternative name mapped to an ingredient |
| Pantry holding | Ingredient, quantity, unit, and optional acquisition/expiry metadata |
| Product package | Store product identity and explicit contents per package |
| Recipe ingredient | Ingredient, required quantity, unit, and preparation notes |

Version 2 implements ingredients, aliases, and a separate reviewed pantry mapping
table. See INGREDIENT_MODEL.md for exact semantics and compatibility safeguards.
Product packages, recipe lines, lots, and expiration tracking remain future work.

### Dimensions and precision

Start with mass in grams, volume in milliliters, and count in each.
Use explicit unit codes: distinguish US fluid ounces from mass ounces and
document the measurement convention. Reject ambiguous abbreviations.

The calculation layer uses scaled integers: milligrams for mass, microliters for volume,
and thousandths of an item for fractional count requirements. Keep conversion
factors as exact ratios and perform arithmetic with Decimal or rational values.
Round only at documented boundaries, not independently at each recipe line.
If a value is below supported precision, report it rather than silently dropping it.
This choice is implemented in quantities.py and version 2 reviewed pantry mappings.
Legacy pantry quantities remain unchanged.

The initial unit codes are `mg`, `g`, `kg`, `ml`, `l`, and `each`. No imperial
or kitchen units are inferred. Inputs accept decimal strings, integers, or Decimal;
floats are rejected. Conversions return Fraction values to preserve exactness.
Precision finer than a canonical tick raises ValueError instead of rounding.

Do not convert between dimensions without ingredient-specific evidence.
Density data needs provenance and a preparation-state match. Count-to-mass
conversions likewise require a known item size or product-specific contents.

### Worked examples

- Two recipes needing 200 g and 350 g rice require 550 g in total. With 300 g
  available, the missing requirement is 250 g. If only 500 g bags are sold,
  buy one bag and report 250 g projected surplus.
- Two 15 oz cans describe package counts. Convert their contents to mass only
  after confirming mass ounces and whether the requirement uses net or drained
  weight. Preserve the original text if this is unknown.
- A recipe requiring 100 g flour cannot consume 100 mL of pantry flour without
  reviewed density information. Report the unresolved conversion.
- Three eggs cannot satisfy a mass-based egg requirement without an explicit
  size/yield mapping. A count-based requirement may match directly.

Pantry availability must be allocated once across the entire plan. Planning
should initially be a read-only projection; consuming stock should be a separate
explicit action. Reservation and concurrent plan behavior remain decisions.

## Money and price semantics

Continue storing observed prices in integer minor currency units. Associate
future prices with currency, store, product/package, source, observed timestamp,
and verification status. A package price is different from a normalized unit price.

Use Decimal for fractional valuations and specify a rounding policy before
changing current displays. Proposed policy: aggregate unrounded inventory values
then round the displayed total to cents; purchase totals use integer package
counts times integer-cent prices. Tax and promotion assumptions must be visible.

## Migration strategy

Retain direct sqlite3 for the next small domain step. An immediate ORM rewrite
would combine persistence changes with domain changes and make regressions
harder to locate. Reassess SQLAlchemy/Alembic before substantial relationship
growth or PostgreSQL implementation; neither is installed by this proposal.

The explicit versioned migration mechanism is implemented in migrations.py and
tested on disposable databases. Its requirements are:

1. Record applied versions and refuse unknown or incompatible versions.
2. Keep application requests free of automatic schema creation or migration.
3. Distinguish fresh database setup, demonstration seed data, and upgrades.
4. Apply each supported SQLite upgrade transactionally where possible, and test
   rollback on failure. Do not assume executescript preserves an outer transaction.
5. Test both fresh setup and upgrade from the existing two-table schema.
6. Define recovery and compatibility behavior before applying an upgrade.

Version 1 recognizes the historical domain schema and records adoption without
rewriting pantry data. New versioned databases contain no demonstration seeds.
See MIGRATIONS.md for strict schema validation, append-only migration definitions,
atomic upgrade behavior, operational commands, and recovery limitations.

For an approved personal-database upgrade, stop writes, create a consistent
backup using SQLite's backup facility, verify it, rehearse the migration on a
copy, and verify row counts, relationships, and legacy value semantics.
Backup creation and data migration require separate approval. Recovery should
restore the verified backup with compatible application code rather than rely
on an untested destructive down migration.

Initial normalized fields should be additive and permit an unresolved legacy
mapping. Keep legacy units and names until the user confirms ambiguous mappings.
An unmapped item remains visible but cannot silently contribute a guessed
quantity to an automated grocery calculation.

For PostgreSQL, review numeric types, identifiers, foreign keys, transaction
behavior, connection lifecycle, and ownership constraints explicitly. A SQLite
migration test alone does not establish PostgreSQL compatibility.

## Remaining decisions

- Apply the same exact precision consistently to future recipe and product quantities.
- Expand the metric/count unit catalog only with explicit conversion conventions.
- Define ingredient preparation states and package net/drained quantities.
- Define ownership before introducing public/custom recipes.
- Reassess the small sqlite3 migration runner before data-dependent transformations
  or PostgreSQL; a personal upgrade remains subject to explicit approval.
- Decide whether pantry lots, reservations, and expiry are needed for the first
  grocery workflow or can be introduced later.

## Next implementation slice

Completed: pure quantity conversion, aggregation, pantry subtraction, and package
rounding, with 15 quantity tests. All 27 tests including pantry regressions passed.
Calculations remain independent of schema changes and external services.

Completed: explicit versioned migration tooling rehearsed only against disposable
databases. No existing personal database upgrade is authorized.

Completed: additive canonical ingredient schema and explicit reviewed pantry
mapping boundary, preserving existing pantry fields and application behavior.

Completed: persistence services for ingredient creation, alias candidates,
reviewed mappings with stale-review rejection, and read-only projection into
quantity calculations. Projection also exposes unresolved pantry records.

Completed: ingredient-review interface, with explicit quantity selection,
unresolved-item visibility, signed review snapshots, stale-review conflicts, and
a legacy setup state. It never triggers an automatic migration.

Completed: recipe domain modeling and exact serving scaling, with declared
ownership and provenance, documented in RECIPE_MODEL.md.

Completed: version-3 additive recipe persistence and owner-scoped services, with
source metadata/timestamps, transactional ordered lines, revisions, and privacy
tests. See RECIPE_STORAGE.md.

Completed: recipe CRUD pages and serving previews with an explicit server-side
actor boundary and graceful behavior on unmigrated databases. See RECIPE_UI.md.

Completed: pantry-aware grocery preview combining selected recipe servings and
reviewed stock in one snapshot, without consuming inventory or hiding unresolved
records. See GROCERY_PREVIEW.md.

Completed: saved weekly plans with owner scopes, day/slot assignments, exact
servings, stale-edit handling, explicit recipe-change review, and snapshot grocery
previews. See MEAL_PLANS.md.

Completed: pure store/product/package/price models with timestamped provenance,
exact costs, freshness classification, and incomplete totals. See PRODUCT_PRICING.md.

Completed: version-5 catalog persistence and historical price selection, with
immutable package basis and distinct source/storage times. See CATALOG_STORAGE.md.

Completed: manual catalog and product-selection UI with one-snapshot grocery/plan
costs, explicit price status, and incomplete totals. See CATALOG_SHOPPING_UI.md.

Completed: nutrition domain models and recipe totals with exact bases, source
provenance, preparation matching, and independent missing coverage. See NUTRITION_MODEL.md.

Next: immutable nutrition persistence and reviewed manual mapping/preview services
before provider integration or nutritional constraints.
