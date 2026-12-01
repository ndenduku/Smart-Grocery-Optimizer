# Development plan

Status: local pantry/recipe/meal-plan/grocery workflows, manual catalog/nutrition
and greedy planning implemented. Current priority is core workflow usability and
verification; scalable solver integration is deferred.
Baseline reviewed: November 16, 2026.

All execution follows AGENTS.md approval requirements.
Milestones describe outcomes rather than fixed dates.

## Current baseline

November 30: full-catalog dietary assessment expands recommendation eligibility
beyond the original 25 editorial reviews. An offline versioned exact-ingredient
compiler assesses the other 476 sources with explicit unknown states; all 501
can be scored by the existing model when eligible. Individual vegetarian matches
increase 14→48 and vegan 11→20. Taste labels remain explicit user feedback, not
publisher diet tags or generated training data. Existing browser likes/history
are retained. See DIETARY_SOURCE_COVERAGE.md.

Verification: all 835 tests passed in 38.555 seconds, including ten compiler/
evidence checks and a new learned recommendation flow for newly assessed
sources. All 501 source feature vectors are supported without inventing taste
labels. The local app was restarted and the recommendation page returned HTTP
200. No personal database, dependency, model parameter or source-recipe change
was required. Browser acceptance of the expanded results remains pending.

November 30: recommendation usability fix keeps eligible positive feedback in a
linked “Recipes you liked” section beside unrated discovery. Exhausting new
suggestions no longer removes liked recipes. Current dietary eligibility is
rechecked for likes, with a hidden count and retained feedback for ineligible
items; a like can be changed to not-for-me. Existing browser history is reused,
with no migration or feedback reset.

Verification: all 824 tests passed in 36.343 seconds, including exhaustion,
retained likes, changing feedback, and dietary eligibility/restoration checks.
Recommendation HTTP fixtures now omit unchecked restriction checkboxes, matching
real browser submissions. The local walkthrough server was restarted with the
fix; existing browser history and saved databases are preserved. Browser
acceptance of the liked section remains pending.

November 29: first MLE recommendation slice at `/recommendations`: explicit
browser-local choose/not-for-me history, soft preferences, independent strict
source dietary filtering, bounded deterministic logistic learning, cold-start
baseline, held-out log-loss/NDCG diagnostics, source/feature/model fingerprints
and a downloadable report. No source clicks are silently logged; unknown dietary
matches are ineligible. Synthetic mechanics checks deliberately include a case
where the model underperforms. Real-user quality, browser acceptance, durable
account history and production monitoring remain open. See RECOMMENDATIONS.md.

Verification: all 820 tests passed in 39.766 seconds, including nineteen new
recommendation model/HTTP checks. The browser script passed `node --check` and
the versioned synthetic evaluation completed with both improvement and
underperformance cases. Personal/demo databases, schema and installed packages
are unchanged. No external requests were made for this feature; the app remains
stopped and OR-Tools inactive. Browser persistence/download/visual review remains
pending; no real-user quality claim is made.

November 29: full 501-recipe offline UniTools library, 24-card pagination,
search/category/country/difficulty/time/protein filters and dietary restriction
screening are implemented. An initial 25-source editorial batch records explicit
matches/exclusions/uncertainties bound to exact source fingerprints. Unknowns
remain hidden unless requested; contradictory publisher tags do not supply a
screened match. User product-label/cross-contact review and additional source
screenings remain open. No bulk local recipe import or schema change occurred.
See RECIPE_LIBRARY.md. Browser review of the new filters remains pending.

Verification: all 801 tests passed in 37.102 seconds, including 22 new browsing
checks and updated full-bundle/import tests. The disposable test harness now
loads FastAPI before module-isolation scopes to prevent split Starlette routing
enum identities from producing false redirects in combined runs. The source
download matches the previously audited SHA-256. No personal/demo database,
schema or dependency changes were made; the app remains stopped and OR-Tools
inactive.

November 29: `/budget-builder` adds budget-first recipe suggestions through the
existing greedy service and audited/save-confirmed result flow. People, days,
meal types, candidate exclusions, repeat limits, explicit package policies and
optional hard constraints are supported. Unknown ingredient prices remain
unresolved, with setup links; the everyday starter has no invented packages or
quotes. Essentials/mixed baskets and browser review remain pending. See
BUDGET_BUILDER.md.

Verification: all 779 tests passed in 35.275 seconds, including fourteen new
builder checks and the existing planner/save regressions. No personal/demo data,
schema, installed packages or external sources changed. The everyday server
remains stopped. Existing Pydantic field-attribute warnings remain.

November 29: recipe-independent simple grocery list implemented, using explicit
bounded catalog refresh, latest eligible observation per barcode, visible age
policy and exact-cents product/count totals. Browser remembering stores only
barcode/count selections; no database or schema writes. Twelve focused checks
pass; browser review remains pending. See SIMPLE_GROCERY_LIST.md.

All 765 tests passed. The everyday server was restarted and a live HTTP check
retrieved 467 observations / 283 grouped products (34 within the 30-day policy),
then calculated an unsaved two-product estimate. No database records were written.

November 29: shopping-store selection and a separate everyday starter are
implemented. Mountain View is the only supported selection; the browser choice
defaults planner/shopping inputs. The starter has five real recipe adaptations,
explicit curated identities/amounts and no fake stock, products or prices. Existing
personal/demo databases are preserved. See EVERYDAY_APP.md for launch, boundaries
and safe initialization. Browser acceptance remains pending.

Verification: all 753 tests passed. The requested real starter import was executed
into new grocery-app.db; version 8 has no pending migrations. The everyday app was
launched on localhost:8000/stores for review, and real HTTP checks confirmed one
store option plus all five non-DEMO recipes. The prior demo/personal DBs were not
modified. No invented stock, product packages or prices were inserted.

November 27: implemented the five-candidate offline UniTools library, source macro
display, complete per-line mapping/quantity review and signed preview/confirmed
private import using existing recipe persistence. All 743 tests pass, including
eleven focused library checks.
Source macros remain reference-only, separate from ingredient-derived nutrition
and planner targets. No schema, dependency or personal/demo data changes were
needed. See RECIPE_LIBRARY.md; browser/culinary review remains pending.

November 27 UniTools audit: inspected the 501-record version 2.0.0 snapshot and a
deterministic 30-record sample across all ten categories. Macro/yield coverage is
complete, but 379 recipes have unquantified lines, all require unit/scaling review,
and source ingredient IDs cannot be accepted as canonical identities. Recommend
five curated pilot recipes and separate revision-bound recipe nutrition evidence.
See RECIPE_DATASET_AUDIT.md. No importer or database change was made.

November 27: initial Open Prices connector implemented for Mountain View Walmart
3984, with explicit bounded read-only fetch, short memory cache, reviewed package
matching and confirmed attributed import. Sixteen provider/UI tests pass; a live
client smoke check returned 20 observations dated November 14. No persistent data,
dependencies or provider account was changed. See OPEN_PRICES_INTEGRATION.md.
The screen needs browser acceptance; direct retailer integrations remain deferred.

November 27 Kroger research: official public docs retrieved successfully through
the portal's public content API. Store-specific prices are documented, but account
cost/eligibility and Pay Less API coverage are untested. Acceptable-use rules
restrict cross-retailer comparisons and systematic database collection, so do not
connect the public API to our historical catalog without resolving that mismatch.
See KROGER_FEASIBILITY.md. No credentials or accounts were created.

November 27 Open Prices coverage research: successful unauthenticated API requests
returned zero West Lafayette city matches, zero locations within 25km of an area
center, and 42 Walmart-named U.S. location records. No matched local prices existed
to assess freshness or product coverage. See OPEN_PRICES_COVERAGE.md for exact
queries and limits; no integration, upload or persistent data change was performed.

November 27: implemented local CSV price preview and confirmed atomic import for
existing reviewed store packages. All 716 tests pass, including ten new focused
disposable-data checks. No
network client, migration, dependencies or persistent data edits were required.
See PRICE_CSV.md. The new screen still needs browser acceptance.

Walmart feasibility decision, November 26: official OPD documentation describes
localized price/availability but requires private partner assessment. Free access,
account eligibility and store coverage are unverified, so no connector is active.
The user's zero-additional-service-cost constraint is recorded in AGENTS.md.
See WALMART_FEASIBILITY.md for source links, evidence limits and next steps.

November 26 local release pass: all 706 tests passed after shared-shell styling,
quick-start task cards, validation-alert focus and corrected mobile CSS ordering.
The new script passes syntax checks. The user reviewed the redesigned demo and
reported everything looks good; the demo was stopped afterward. Detailed
accessibility checks remain open. See LOCAL_RELEASE.md for acceptance limits.
The first live-data target is one Walmart in West Lafayette, Indiana; exact branch
and supported source access remain to be confirmed. No integration is active.

Implemented: single-user pantry CRUD, categories, filtered SQL reports,
integer-cent unit prices, parameterized SQL, and explicit SQLite initialization.
Database-path configuration, 12 isolated pantry regression tests, and 15 pure
quantity tests are implemented. The standalone calculation layer supports metric
and count quantities, aggregation, pantry shortfalls, and whole-package rounding.
Quantity calculations are connected to ingredient persistence through an explicit
read-only pantry projection. The ingredient-review UI supports explicit quantity
mapping and unresolved inventory. Recipe CRUD/serving-preview pages are implemented;
the pantry-aware grocery preview and saved weekly plans are also implemented.
Pure store/product/price models and package-aware cost calculations are implemented;
catalog storage, manual catalog-management pages, and read-only priced-shopping
UI are implemented. Live provider integration remains future work.
Local setup and verification are documented in README.md.
Explicit versioned SQLite migration tooling now supports schema validation,
history checksums, empty initialization, legacy adoption, and atomic upgrades.
It has only been exercised against disposable databases.
Version 2 defines canonical ingredient persistence, reviewed aliases, and exact
optional pantry mappings; no production/personal schema upgrade has been applied.

Ingredient services support identity creation, reviewed alias candidates, exact
mapping writes with stale-review rejection, and explicit unresolved inventory.

The ingredient-review UI supports identity creation, reviewed aliases, per-item
total-content mapping, and graceful setup messaging on an unmigrated database.

Recipe domain models, exact serving calculations, and version-3 owner-scoped
transactional persistence and recipe routes are implemented. Ownership and
provenance boundaries are documented in docs/RECIPE_MODEL.md and
docs/RECIPE_STORAGE.md. Local UI/owner configuration is documented in
docs/RECIPE_UI.md; no authentication or online publishing system is implied.

The read-only grocery preview combines selected recipes and subtracts reviewed
stock in one snapshot, exposing unmapped inventory and dimension conflicts.

Version 4 adds saved weekly plans, owner-scoped CRUD, accepted recipe revisions,
stale-edit checks, and snapshot grocery previews. See docs/MEAL_PLANS.md.

Product estimates preserve USD cents, package counts, source/basis and timestamps,
freshness, and known subtotals versus incomplete totals. See docs/PRODUCT_PRICING.md.
Version 5 adds immutable catalog records, append-only observations, and as-of
price selection with actual storage timestamps. See docs/CATALOG_STORAGE.md.
Manual catalog entry and store/package selection now connect that persistence to
read-only grocery/plan cost estimates; see docs/CATALOG_SHOPPING_UI.md.
Open Prices now supplies optional dated observations for one Mountain View Walmart;
no direct retailer price feed is connected.

Pure nutrition models and exact recipe/per-serving totals are implemented, with
per-nutrient known subtotals, missing coverage, and strict basis/preparation matching.
Version 6 adds immutable evidence, append-only source reviews, manual entry, and
snapshot recipe-nutrition pages. Saved plans now aggregate per-meal, scheduled-day,
and all-planned-food nutrition within one read snapshot and enforce accepted
recipe revisions. See docs/NUTRITION_MODEL.md, docs/NUTRITION_STORAGE.md, and
docs/PLAN_NUTRITION.md. Pure target models and exact daily/weekly comparisons
against existing summaries/snapshots are also implemented in nutrition_targets.py;
see docs/NUTRITION_TARGETS.md. Version 7 stores owner-specific target sets with
exact bounds and optimistic revisions. Manual forms and snapshot comparison pages
are implemented; see docs/TARGET_STORAGE_UI.md. No factual food data has been imported.

Pure dietary profiles, explicit ingredient review snapshots, and recipe ingredient
assessment are implemented in dietary.py; see docs/DIETARY_PREFERENCES.md.
Version 8 adds owner-specific profile/review persistence, manual review pages, and
explicit recipe/saved-plan assessments; see docs/DIETARY_STORAGE_UI.md. Pure greedy
planning now enforces explicitly selected constraints on frozen inputs, with an
independent final audit; see docs/GREEDY_IMPLEMENTATION.md. Authorized snapshot loading
and explicit read-only planner pages are implemented; see docs/PLANNER_UI.md.

Confirmed proposal saving now rechecks evidence and atomically persists accepted
entries without replanning; see docs/PLANNER_SAVING.md.

Product branding, grouped task navigation and a database-independent `/guide`
page are implemented; see NAVIGATION_GUIDE.md. Setup-required screens link to the
guide without changing data. Browser visual review remains pending.

Saved plans now offer a printable, positive-shortfall grocery checklist with draft
warnings and owner/revision checks; see CORE_WORKFLOWS.md for the workflow trace,
isolated HTTP verification and pending manual browser review.

User decision: keep greedy as the active planner and defer OR-Tools integration
until core features and user workflows are stable. The separate solver-spike
environment remains installed and inactive. Do not resume solver probes as part
of routine core feature work.

Not implemented: live pricing integration,
nutrition provider integration, solver optimization, production recommendations,
authentication, production deployment, or barcode scanning.

## Delivery rules

- Propose one small change with affected files and exact commands.
- Obtain separate approvals for files, commands/tests, dependencies,
  database changes, Git operations, and external actions.
- Preserve personal pantry data; use isolated temporary databases for tests.
- Document acceptance evidence and known limitations.
- Mark work complete only after its acceptance criteria are verified.
- Do not treat roadmap inclusion as implementation approval.

## Milestone 1 — Foundation

Dependencies: current application and approved documentation.

Deliverables:
- Establish an isolated database boundary for automated tests.
- Add meaningful pantry and report regression coverage.
- Document ingredient, quantity, unit, and package semantics.
- Choose migration and database configuration strategies.
- Separate domain calculations from routes when actual features need them.
- Document reproducible local setup and database initialization.

Acceptance:
- Tests cannot open or modify the personal pantry.db.
- Regression coverage includes CRUD, validation, missing records,
  category constraints, inclusive report filters, and aggregates.
- Database initialization is distinguished from migration and seed loading.
- A migration proposal explains existing-data compatibility, backups,
  rollback/recovery, and SQLite-to-PostgreSQL considerations.
- Quantity examples cover mass, volume, count, packages, and unsupported
  conversions without silently inventing factors.
- Existing pantry behavior is preserved.

Decisions:
- Quantity precision and rounding.
- Canonical ingredient identity and aliases.
- Database configuration and test fixture lifecycle.
- Whether SQLAlchemy/Alembic are justified.
- Dependency reproducibility strategy.

## Milestone 2 — Recipes and pantry-aware grocery lists

Dependencies: quantity model, database strategy, and regression foundation.

Deliverables:
- Recipe CRUD, ingredient lines, yields, and serving scaling.
- Public/custom visibility semantics and provenance.
- Weekly meal slots and selected serving counts.
- Deterministic ingredient aggregation and pantry subtraction.
- Missing-ingredient grocery lists and meal replacement recalculation.

Acceptance:
- Shared compatible ingredients combine correctly.
- Serving changes scale requirements predictably.
- Pantry stock is never counted more than once within a plan.
- Unsupported conversions remain explicit unresolved requirements.
- Meal replacement recalculates without stale results.
- Recipe provenance and ownership boundaries are represented.
- Grocery requirements are clearly distinguished from purchasable products.

Decisions:
- Public recipe source and usage rights.
- Leftovers, repeat meals, household servings, and plan lifecycle.
- Whether planning reserves stock and when consumption changes inventory.
- Handling optional ingredients, preparation state, and substitutions.

## Milestone 3 — Store pricing and nutrition

Dependencies: recipe quantities and grocery requirements.

Deliverables:
- Store/product catalog and reviewed ingredient mappings.
- Package-size-aware purchasing.
- Timestamped price observations and freshness policy.
- Nutrition mappings, serving calculations, and user targets.
- Explicit user profile ownership, initially local if appropriate.

Acceptance:
- Whole-package purchasing covers required quantities and reports leftovers.
- Unknown or stale prices remain visible.
- Estimated and verified prices are clearly labeled.
- Nutrition calculations preserve sources, bases, and missing values.
- Currency, rounding, tax, discount, and store-context assumptions are stated.
- External data access and licensing are approved before integration.

Decisions:
- Initial store and nutrition sources.
- Catalog coverage and manual correction workflow.
- Edible yields, cooked/raw quantities, allergens, and missing-data policies.
- Daily versus weekly nutrition targets and tolerances.

## Milestone 4 — Budget optimization

Dependencies: reliable quantity, purchasing, price, nutrition, and target models.

Deliverables:
- Deterministic greedy baseline.
- Versioned benchmark inputs.
- Constraint-based planner using a justified solver.
- User-visible feasibility and constraint explanations.
- Recalculation after a user replaces or locks a meal.

Acceptance:
- Hard restrictions and resource constraints are respected.
- Infeasible cases return an explicit status and useful explanation.
- Budget calculations use package costs and avoid double-counting pantry stock.
- Baseline and solver use identical benchmark assumptions.
- Comparisons report feasibility, cost, nutrition deviations, variety,
  waste proxy, and runtime.
- Results are reproducible within documented solver limits.

Decisions:
- Candidate-set limits, objectives, weights, tolerances, and time limits.
- Pantry opportunity cost and waste definition.
- Treatment of unknown prices or nutrition.
- Which constraints users may explicitly choose to relax.

The proposed fixed-input solver formulation and exact-quantity rules are documented
in [SOLVER_DESIGN.md](SOLVER_DESIGN.md). The initial proposed objective is package
purchase cost, with no silent relaxation and an independent exact audit. Backend,
production time/work budgets remain undecided. CP-SAT is installed only in the
separate solver-spike environment; application integration remains absent.

## Milestone 5 — Personalized recommendations

Status: initial local explicit-feedback prototype implemented; milestone
acceptance remains open pending genuine interaction quality, browser review and
production data/privacy/monitoring decisions. See RECOMMENDATIONS.md.

Dependencies: recipe features, explicit preferences, and approved data collection.

Deliverables:
- Interaction event definitions and privacy controls.
- Content-based ranking and a simple comparison baseline.
- Supervised preference prediction only after a data-readiness review.
- Offline evaluation and feedback integration.

Acceptance:
- Prediction/ranking task and relevance labels are documented.
- Evaluation specifies candidate sets, splits, and leakage prevention.
- Precision@K and NDCG@K are reported with dataset limitations.
- Cold-start users receive useful recommendations.
- Dietary exclusions are enforced independently of preference ranking.
- Synthetic interactions are not represented as evidence of real-user quality.

Decisions:
- Minimum evidence required for supervised learning.
- Event retention, consent, deletion, and bias monitoring.
- Whether collaborative/hybrid methods have enough genuine data.

## Milestone 6 — Production readiness

Dependencies: stable core workflows; security and ownership design begin earlier.

Deliverables:
- Authentication, per-user authorization, and isolation.
- Approved PostgreSQL migration.
- Automated testing and CI/CD.
- Containerized application and deployment configuration.
- Backups, recovery procedure, observability, and demo documentation.

Acceptance:
- Cross-user access is rejected and covered by tests.
- Migration is rehearsed against a safe copy with recovery documented.
- Clean checkout setup works without a committed personal database.
- CI runs approved checks with no production secrets.
- Deployment includes appropriate request security and configuration.
- Backup restoration is demonstrated.
- Portfolio claims match measured results and implemented features.

Decisions:
- Hosting, authentication provider, session design, and deployment budget.
- Environment management, monitoring, and data retention.
- Whether React/TypeScript provides sufficient product benefit.

Do not expose a shared multi-user deployment before authentication,
authorization, and isolation are complete.

## Milestone 7 — Advanced functionality

Dependencies: stable core domain model and relevant production safeguards.

Deliverables:
- Barcode-based product identification.
- Improved mobile experience.
- Ingredient substitutions.
- More sophisticated recommendations where evidence supports them.
- Optional approved integrations.

Acceptance:
- Barcode ambiguity and missing products have manual fallback.
- Product identity is not treated as proof of live price or stock.
- Substitutions preserve explicit dietary and quantity constraints.
- Mobile workflows meet defined usability and accessibility checks.
- Added complexity has documented user value and evaluation.

Decisions:
- Supported barcode sources and device capabilities.
- Substitution equivalence and approval rules.
- Which integrations justify maintenance cost.

## Recommended first implementation task

Status: implemented and verified November 25, 2026. Configuration checks and
connection/initialization checks passed; the persistent regression suite also
passes all 12 tests. No personal database was opened by verification.

Make the database path explicitly configurable while preserving pantry.db
as the default.

Scope:
- Introduce a small database-path configuration boundary.
- Preserve existing query, transaction, initialization, and route behavior.
- Validate against an isolated temporary database after separate test approval.
- Do not add features, migrate data, or introduce an ORM.

Acceptance:
- Default execution still targets this project's pantry.db.
- An explicitly selected test path cannot fall back to pantry.db.
- A missing selected database fails without silently creating one.
- Initialization still refuses to overwrite an existing database.
- Verification leaves the personal database untouched.

Propose the precise configuration interface and file changes before execution.
Request dependency approval if the chosen verification needs new packages.

## Documentation maintenance

AGENTS.md owns working rules and approval boundaries.
PROJECT_VISION.md owns product scope and architectural direction.
This document owns milestones, acceptance evidence, and open decisions.

For each approved change:
- Identify affected documentation in the proposal.
- Request approval for documentation edits.
- Update current-state descriptions only when functionality exists.
- Record verification results, limitations, and accepted decisions.
- Keep incomplete work marked planned or in progress.

Use a small decision log here initially:
- Date
- Decision and rationale
- Alternatives considered
- Consequences
- Approval or implementation status

Create separate architecture decision records only when needed.
Documentation approval alone never authorizes code or operational changes.

## Foundation progress and next decisions

- Verified: configurable database path, missing-file behavior, overwrite refusal,
  foreign keys, rollback, CRUD, report aggregates and inclusive filters, form
  validation, rendering, redirects, and missing-item HTTP responses.
- Implemented: README.md setup instructions and isolated regression suite.
- Implemented: quantities.py pure calculation layer; all 27 tests passed.
- Documented: docs/FOUNDATION_DESIGN.md quantity rules and proposed migration design.
- Implemented: migrations.py; operational and recovery instructions in docs/MIGRATIONS.md.
- Verification: all 45 tests passed on November 25, 2026, including 18 migration
  tests. Personal database untouched; no dependency installation or Git operations.
- Pending: review the proposed model before schema implementation; migration
  execution and personal-data conversion require separate approval.
- Implemented: version 2 canonical ingredient schema, documented in
  docs/INGREDIENT_MODEL.md and tested on disposable databases only.
- Implemented: ingredients.py persistence services and read-only mapped-pantry
  projection, verified by 18 additional service tests.
- Implemented: ingredient-review interface with explicit selection, reviewed total
  quantities, signed snapshots, stale-review handling, and legacy-schema setup state.
- Personal database remains unmigrated. The new interface needs version 2 to use
  its review functions; existing pantry behavior remains supported on legacy data.
- Verification before recipe models: all 100 tests passed, including 14 ingredient-UI checks,
  ingredient services/schema, and pantry/HTTP regressions on legacy and version 2.
- Implemented: immutable recipe models, declared ownership/provenance, and exact
  serving scaling with aggregation before precision validation.
- Implemented: version-3 recipe persistence and owner-scoped CRUD services with
  ordered children, exact yields, source metadata/timestamps, and revision checks.
- Repository verification: all 138 tests passed, including 19 recipe repository/migration
  tests and 19 recipe model/scaling tests.
- Implemented: recipe CRUD/serving-preview pages with server-selected local actor,
  explicit ingredient rows, signed action/revision tokens, and setup states.
- Recipe UI verification: all 154 tests passed, including 16 recipe-UI checks.
  node --check static/recipe_form.js also passed; browser interactions are unverified.
- Implemented: groceries.py calculation/snapshot service and /groceries pages,
  preserving owner scopes, aggregate precision, and explicit unresolved stock.
- Grocery verification: all 175 tests passed, including 21 grocery calculation,
  workflow, access, read-only, setup, and concurrent-snapshot checks.
- Implemented: version-4 weekly plans, day/slot/serving assignments, owner scopes,
  revisions, recipe-change review, and shared-snapshot grocery previews.
- Meal-plan verification: all 200 tests passed, including 25 meal-plan checks.
  node --check static/meal_plan_form.js passed; browser interactions are unverified.
- Implemented: products.py store/package/price models and exact estimates, with
  explicit selections, freshness, package-basis validation, and incomplete totals.
- Product verification: all 226 tests passed, including 26 product/price tests.
- Implemented: version-5 immutable catalog persistence and historical observation
  selection, preserving actual storage time and newest-known rejection reasons.
- Catalog persistence verification: all 247 tests passed, including 21 catalog checks.
- Implemented: manual catalog/price-history pages and explicit store/package
  selection with snapshot costs for groceries or accepted saved plans.
- Catalog/shopping UI verification: all 268 tests passed, including 21 new catalog/shopping UI
  and pricing-snapshot checks. Browser usability remains unverified.
- Implemented: nutrition.py explicit basis/preparation/source models and exact
  recipe totals/per-serving values, preserving independent missing nutrient coverage.
- Nutrition calculation verification: all 293 tests passed, including 25 synthetic checks.
- Implemented: version-6 nutrition storage, explicit optimistic source reviews,
  manual evidence pages, and permission-checked snapshot recipe nutrition previews.
- Nutrition storage verification: all 314 tests passed, including 21 new nutrition storage,
  source review, migration rollback, concurrent snapshot, and HTTP workflow checks.
- Implemented: saved-plan meal/day/planned-food nutrition, accepted-recipe checks,
  source details, and explicit unplanned-day labels, with no schema change.
- Plan nutrition verification: all 329 tests passed, including 15 new saved-plan nutrition
  checks for exact aggregation, partial coverage, access, concurrent snapshot
  consistency, read-only behavior, and HTTP rendering/setup.
- Designed: explicit owner-scoped daily or weekly targets for full planned food,
  exact inclusive bounds, independent missing-data statuses, and no implicit period
  conversion or per-person allocation. See NUTRITION_TARGETS.md.
- Implemented: nutrition_targets.py immutable bound/set/result models and pure
  summary/plan comparisons, including independent incomplete-data states, exact
  deficit/excess values, and seven-day daily results with explicit unscheduled days.
- Pure target verification: all 351 tests passed, including 22 new pure target checks
  with SQLite connections blocked. Existing workflow tests use disposable databases.
- Implemented: version-7 owner-scoped target storage, revision-checked signed
  manual forms, and explicit plan comparisons with targets/nutrition in one snapshot.
- Target storage verification: all 380 tests passed, including 29 new storage/service/UI
  checks for ownership, exact values, stale writes, concurrent snapshots, migration
  rollback/preservation, signed contexts, and read-only setup/comparison behavior.
- Designed November 26, 2026: explicit hard ingredient exclusions, separate soft
  prefer/avoid choices, and recipe-revision-bound ingredient coverage reviews.
  Unknown or stale coverage remains unresolved; known excluded IDs still block.
  See DIETARY_PREFERENCES.md.
- Implemented November 26, 2026: dietary.py immutable profiles/preferences/review
  snapshots and pure recipe assessment, with exact ID matches, independent soft
  signals, and unresolved coverage for missing/stale/foreign-owner review evidence.
- Pure dietary verification: all 399 tests passed, including 19 new pure dietary checks
  with SQLite connections blocked. Existing pages and schema are unchanged.
- Implemented: version-8 owner-specific profile CRUD, appended ingredient reviews,
  stale-review checks, signed local forms, and explicit recipe/saved-plan assessments
  within a shared read snapshot. Other workflows do not automatically enforce profiles.
- Dietary integration verification: all 429 tests passed, including 30 new persistence, migration,
  service and HTTP checks for ownership, stale forms, rollback, visibility, review
  cascade deletion, concurrent edits, explicit selection, and read-only setup/results.
- Designed November 26, 2026: fixed-input greedy planning with shared package/pantry
  accounting, explicit hard policies, locked-first chronological selection, exact
  tie-breaking, period-closure lower-bound checks, and explained incomplete results.
  See GREEDY_PLANNER.md.
- Implemented: planner_models.py immutable request/result contracts, exact candidate
  and lock revision checks, explicit budget/price/policy inputs, rank keys, structured
  issue/rejection/audit reports, and consistency checks.
- Planner contract verification: all 453 tests passed, including 24 pure planner-contract checks
  with SQLite connections blocked. Existing pages, personal data, and schema are unchanged.
- Implemented: immutable explicit planner evidence with canonical fingerprints and
  pure combined trials for costs, nutrition bounds, ingredient coverage and repeat
  caps; see PLANNER_EVIDENCE_TRIALS.md.
- Snapshot/trial verification: all 483 tests passed, including 30 new snapshot/trial checks
  with SQLite connections blocked. Existing pages, data, and schema are unchanged.
- Implemented: greedy_planner.py deterministic marginal-package-cost selection and
  planner_audit.py independent completed-plan hard-rule recalculation, with locked,
  incomplete and blocked outcomes; see GREEDY_IMPLEMENTATION.md.
- Greedy/audit verification: all 511 tests passed, including 28 pure selection/audit checks
  with SQLite connections blocked, a known greedy dead end, and fault-injected trial
  admissibility/cost errors caught by final audit. No app page or data changed.
- Implemented: PlannerService read-only loading in one authorized repository snapshot,
  explicit signed planner input/preview pages, server-clock evidence eligibility,
  and revision conflicts without silent input refresh; see PLANNER_UI.md.
- Planner service verification: all 536 tests passed, including 25 new service/UI checks for
  ownership, source eligibility, concurrency, stale/tampered forms, exact inputs,
  read-only preview/setup and evidence/result rendering. Browser usability remains unverified.
- Implemented: separately confirmed proposal saving with current revision/evidence
  checks and atomic accepted-entry persistence, without silently replanning;
  see PLANNER_SAVING.md. Saved entries retain recipe revisions, but do not persist
  planner locks, policy bindings or frozen evidence receipts.
- Latest verification: all 559 tests passed, including 23 new save checks covering
  freshness/expiry, ownership, signed confirmation, one-use handles, exact entries,
  concurrent-write exclusion, rollback and read-only confirmation.
- Implemented: an initial versioned frozen benchmark runner with 13 synthetic
  cases, pinned input/result fingerprints, exact completion/cost/package/surplus
  metrics and separate runtime observations; see PLANNER_BENCHMARKS.md.
- Benchmark verification: all 564 tests passed, including five new benchmark
  checks with SQLite blocked. The standalone runner exited successfully with all
  13 expected outcomes. Existing Pydantic field-attribute warnings remain.
- Implemented: v2 fixtures/report with 25 cases, exact configured-nutrient
  deviations/missing IDs, daily/weekly scope handling, ingredient coverage,
  hard exclusions, preference/ID ties and a known greedy dead end. Original v1
  input fingerprints are preserved; report versions/pins advance explicitly.
- V2 verification: all 571 tests passed, including seven new benchmark regression
  checks; the standalone runner passed all 25 expected outcomes. Personal data,
  schema, dependencies and application behavior are unchanged.
- Implemented: bounded exhaustive cost reference and separate comparison reports
  for tiny frozen fixtures; see PLANNER_REFERENCE.md. Complete assignments use
  the independent auditor; limited searches never certify minima/infeasibility.
- Reference verification: all 583 tests passed, including 12 new reference and
  comparison checks with SQLite blocked. The comparison CLI completed successfully
  across all 25 existing fixtures. Existing Pydantic warnings remain. Personal
  data, application behavior, dependencies and schema are unchanged.
- Implemented: v3 collection with 32 cases, weekly single/competing/locked workloads,
  pantry/package dimension conflicts and fixture-declared reference limits. All
  25 v2 input fingerprints are preserved. Comparison overrides remain explicit.
- V3 verification: all 590 tests passed, including seven new workload checks with
  SQLite blocked. Both runners completed across 32 cases. The 28-slot competing
  case stops at 32 of 268,435,456 combinations without certifying a minimum.
- Documented: proposed fixed-package solver formulation, combined-demand tick
  integrality, exact rational row scaling, derived bounds, evidence handling,
  certification/status rules and dependency criteria; see SOLVER_DESIGN.md.
  This is design, not executable solver behavior.
- Implemented: pure backend-neutral integer coefficient compiler and preflight
  validator, with exact row scaling, shared stock/package constraints, dietary/
  nutrition rules, combined tick integrality and structured overflow handling;
  see PLANNER_COMPILER.md. No application route, dependency or database changed.
- Compiler verification: all 605 tests passed, including 15 new checks with
  SQLite blocked. Compiled feasibility/cost matches the independent auditor across
  bounded assignments from the 32 fixtures; tiny auxiliary domains are also
  enumerated to check the shortfall/ceiling encoding itself.
- Implemented: canonical exact model export, SHA-256 model pins, bounded compiled
  choice search and independent-reference comparison reports; see COMPILED_MODEL_CHECKS.md.
  Limited searches retain explicit status; this diagnostic is not a general backend.
- Compiled-search verification: all 614 tests passed, including nine new checks
  with SQLite blocked. Both CLI modes succeeded; 31 compiled fixtures agree with
  the reference and the remaining unmapped-stock fixture is correctly blocked.
- Implemented: pure backend capabilities/limits/job/response contract, model-bound
  job hashes, strict integer decoding and independent incumbent certification;
  see SOLVER_ADAPTER.md. Backend optimality claims remain distinct from audited
  feasibility; no concrete backend is invoked or installed.
- Adapter verification: full suite passed 625 tests, including 11 new contract
  checks with SQLite blocked; the focused 11 passed again after adding a final
  non-text-status guard. Personal data and application behavior are unchanged.
- Researched: official-source backend comparison selects OR-Tools CP-SAT 9.15.6755
  for a conditional compatibility spike; see SOLVER_SELECTION.md. Optional
  requirements-solver.txt pins the proposed release, not a full transitive lock.
  Generic work limits must initially be rejected; source review found no safe
  direct mapping to a global conflict counter. No package was installed.
- Implemented: POSIX process supervision, external wall deadline, CPU-time limit,
  lower priority, sampled memory stops, bounded I/O and project-wide single-job
  coordination. See PLANNER_RESOURCES.md for the absence of a hard memory quota.
- Installed after approval: OR-Tools 9.15.6755 and dependencies in `.venv/solver-spike`
  only; pip check passed. Both guarded toy probes stopped at the five-second wall
  deadline. Sampled memory peaks were about 50/72 MiB. Runtime compatibility remains
  unverified; no budgets were automatically increased and no solver route was added.
- Resource verification: all 635 tests passed, including 10 new supervisor tests.
  A supervised synthetic compiler diagnostic completed in about 130 ms at about
  26 MiB peak sampled RSS. Personal database and working-env packages are unchanged.
- Implemented: bounded JSON startup stages retained after timeout, with elapsed
  and CPU timestamps. No resource budgets or macOS security settings changed.
- Diagnosed phase: full CP-SAT probe stops inside import before model/solve;
  NumPy/pandas import in about 116/387 ms, while the native extension import alone
  reaches the five-second wall deadline at about 24 MiB sampled RSS. The particular
  library/OS loading cause remains unresolved; see PLANNER_RESOURCES.md.
- Stage-reporting verification: all 638 tests passed, including three new checks
  and all 13 supervisor tests. Resource budgets, OS settings, packages and personal
  database are unchanged by this step; no optimization solve was reached.
- Deferred by user direction: native-library investigation and solver integration.
  Keep the isolated installation inactive while finishing core workflows.
- Implemented: read-only printable saved-plan grocery checklist, using the same
  snapshot/stock arithmetic as detailed previews, with positive-only ingredient
  quantities, draft warnings and stale/owner safeguards; see CORE_WORKFLOWS.md.
- Core checklist verification: all 648 tests passed, including 10 new HTTP checks.
  The greedy-preview/save/checklist/package-estimate flow passes with solver import
  and process launches explicitly prohibited. GETs preserve database bytes.
  Browser interaction and printing remain unverified. Personal data is unchanged.
- Implemented: Smart Grocery Optimizer page/API branding, grouped task navigation,
  active-page links, a skip-to-content link and `/guide` workflow/setup guidance.
  Help remains available without opening/creating a database; setup gates remain
  unchanged. See NAVIGATION_GUIDE.md.
- Navigation/guide verification: all 655 tests passed, including seven new HTTP
  checks for configured links, read-only legacy setup, help without a database,
  branding/accessibility markup and preserved routes. Real-browser visual review
  remains pending. OR-Tools stayed inactive and personal data is unchanged.
- Implemented: explicit no-overwrite browser demo builder with staging publication,
  synthetic pantry/recipes/plans/catalog/nutrition/policies and no personal DB import;
  see BROWSER_DEMO.md. Persistent demo initialization/server launch were separately
  approved and completed; guide/checklist returned HTTP 200 on localhost port 8001.
- Demo preparation verification: full suite passed 663 tests, including eight new
  demo checks; all eight passed again after a final path guard. Existing files,
  personal data and solver installation remain untouched. No server was started.
- User-reported browser acceptance: the basic demo walkthrough works after the
  checklist/print/package/covered-plan checks were requested. Detailed keyboard,
  narrow-screen and error-state coverage is not independently recorded.
- Demo shutdown completed at user request: graceful server exit and a refused
  localhost connection confirm port 8001 is stopped. Demo database retained;
  personal data unchanged. No solver workloads or new tests were run in shutdown.
- Implemented: pantry Reviewed/Needs review status, unresolved-item explanation,
  direct review links and edit guidance, with one coherent read snapshot and
  legacy schema support; see PANTRY_REVIEW_FEEDBACK.md. Existing mutation/trigger
  behavior, schema, redirect URLs and stock calculations remain unchanged.
- Pantry-feedback verification: all 674 tests passed, including 11 new checks
  covering invalidation/preservation, re-review, legacy schemas, accessible links
  and coherent concurrent reads. Personal/demo databases were untouched and the
  demo stayed stopped. Existing Pydantic warnings remain; visual review is pending.
- Implemented: snapshot-bound item-specific recovery links for conflicting pantry
  dimensions in grocery previews, checklists and package estimates; stale plan
  recovery links only after owner validation. No unknown quantity is replaced with
  zero and no review is accepted automatically; see REVIEW_RECOVERY.md.
- Recovery verification: all 684 tests passed, including 10 new checks for exact
  recovery targets, owner/private-recipe boundaries, snapshot consistency, escaped
  names and explicit re-review. GETs preserve data; personal/demo DBs are untouched.
  The demo remains stopped, OR-Tools inactive and visual review pending.
- Implemented: actionable empty-state guidance and prerequisite-aware buttons for
  pantry, recipes, plans, catalog and planner. Existing visible options determine
  guidance; no records are seeded and pantry-only zero-purchase proposals remain
  possible without packages. See EMPTY_WORKFLOWS.md.
- Empty-workflow verification: all 692 tests passed, including eight new HTTP
  checks for prerequisites, visibility, non-seeding behavior and valid zero-cost
  pantry-only proposals. Personal/demo files remain untouched. Visual review is
  pending; existing Pydantic warnings remain.
- Implemented: category creation/rename UI for unseeded databases, using the
  existing schema and constraints. Rename preserves assignments and mappings;
  signed forms check the displayed name before saving. See CATEGORIES.md.
- Category verification: all 705 tests passed, including 13 category checks for
  fresh-database entry, validation, signed forms, stale names, read-only access,
  and preserved references. Tests used disposable databases. Existing Pydantic
  warnings remain; browser keyboard/mobile review is pending.
- Partial keyboard/mobile improvements: named focusable pantry/category/report
  table regions, narrow-screen wrapping, and nearby focus after dynamic row
  removal. Both scripts pass syntax checks; seven navigation/help HTTP checks
  pass. Browser accessibility acceptance and remaining tables/error states are
  still pending. See KEYBOARD_MOBILE_REVIEW.md.
- Next: remaining accessibility/error-state review in a browser.
- User reports keyboard focus, narrow layout and print preview all worked in the
  restarted demo. Server shutdown and a failed localhost connection were verified.
  Detailed screen-reader, zoom and error-state coverage remain open. Full local
  setup is consolidated in LOCAL_APP_SETUP.md; historical migration/category
  guidance was corrected. No persistent setup commands were executed.
- Follow-up table source audit: remaining workflow tables now have named,
  focusable overflow containers; recipe nutrition's bare table is contained.
  All 135 UI tests and 10 checklist tests passed. Print source reviewed, but
  actual print/mobile/keyboard browser acceptance remains pending because this
  session has no browser automation tool. See KEYBOARD_MOBILE_REVIEW.md.
- Fresh unseeded-database acceptance check passed independently: explicit owner
  setup, category/pantry/ingredient/recipe/plan forms, shared-stock checklist,
  mapping invalidation and explicit re-review. No server or solver ran, no personal
  data changed, and no application fix was needed. This one new integration test
  supplements the previous 705-test full-suite result; see CORE_WORKFLOWS.md.
  The demo stays stopped.
  Benchmark coverage is not full milestone acceptance; solver work stays deferred.
  Personal migration remains separately approved; latest schema is version 8.
  Browser usability remains unverified; personal database is unchanged.

### Decision log — November 25, 2026

- Use SMART_GROCERY_DATABASE_PATH, read at module load, with project-relative
  resolution and explicit rejection of blank values. Preserve pantry.db as default.
- Start regression coverage with standard-library unittest and a small ASGI
  request helper. This avoids a new dependency while exercising actual routes.
  Revisit pytest and an HTTP client when fixture or request complexity warrants it.
- User authorized continued routine development with quick verification, and
  requested explanatory code comments. Dependencies, personal-data changes,
  external actions, and Git operations remain separate approval boundaries.
- Use exact integer ticks for mass (mg), volume (microliters), and count
  (thousandths). Accept only explicit metric/count units initially; reject
  sub-tick inputs, float inputs, and dimension mismatches rather than guessing.
  Preserve exact conversion outputs with Fraction. This decision currently
  applies to the pure calculation layer, not the existing database schema.
- Keep sqlite3 and implement a small explicit, append-only migration registry.
  Validate schema and history before upgrades, require explicit paths, and own
  the transaction in the runner. Keep demo seeding separate. Revisit an ORM and
  Alembic before PostgreSQL or transformations beyond the runner's replay model.
- Use separate optional pantry mappings rather than reinterpret legacy fields.
  Store exact total contents and require explicit review notes. Invalidate mappings
  when item identity/quantity/unit changes. Preserve alias ambiguity and preparation
  state; do not automatically backfill identities or parse package labels.
- Inject an explicit connection factory into ingredient persistence. Serialize
  review comparison and mapping writes with BEGIN IMMEDIATE; return unresolved
  stock alongside exact quantities. Do not infer ingredient identities or modify
  legacy stock when projecting grocery availability.
- Isolate ingredient-review routes in a router and guard them with read-only
  schema validation. Sign the original review snapshot per local app process,
  reject stale/tampered forms, and clear outdated totals before another review.
- Keep serving arithmetic rational through complete demand aggregation, then
  require whole canonical ticks. Reject unresolved precision or dimension mismatches
  instead of silently rounding. Require explicit owner and provenance metadata;
  models alone do not authorize reads, edits, or public sharing.
- Persist local owner namespaces rather than invent authentication accounts.
  Require explicit acting owners in recipe CRUD; enforce owned/public read scopes
  and owner-only writes. Use revisions for stale-write detection and record local
  UTC timestamps without claiming external retrieval or verification.
- Read SMART_GROCERY_OWNER_ID at router construction and require an existing
  registered owner. Never accept browser-supplied acting owners or create profiles
  during ordinary requests. Keep setup read-only and recipe forms action/revision bound.
- Build grocery previews within one shared read transaction. Subtract each reviewed
  pantry holding once; preserve unknown stock and mark incompatible demanded stock
  unresolved. Ingredient shortfalls are not purchasable products or spending estimates.
- Save Monday-start weeks with one recipe per day/slot and accepted recipe
  revisions. Block previews after recipe changes until explicit review; preserve
  private recipe visibility and restrict deletion of referenced recipes. Plans
  remain independent stock projections, not reservations.
