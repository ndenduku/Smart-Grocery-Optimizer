# Smart Grocery & Meal Optimization Platform

Status: core local workflows implemented; usability review in progress
Keyboard/mobile source improvements are verified by local checks; the user
reports keyboard focus, narrow layout and print preview working. Detailed
accessibility review remains open. See docs/KEYBOARD_MOBILE_REVIEW.md.
Baseline reviewed: November 16, 2026

The local release pass and first frontend redesign are documented in
docs/LOCAL_RELEASE.md. Core behavior is regression-verified; the user accepted
the redesigned demo. The first live-data target is one Walmart in West Lafayette,
Indiana, subject to confirming branch and provider access.

Cost boundary: no additional paid services. Walmart feasibility research has not
established free supported local-price access for this app; automatic retrieval
is deferred pending that evidence. Manual catalog entry remains available. See
docs/WALMART_FEASIBILITY.md for evidence and the first-store validation plan.

Open Prices coverage was checked live on November 27: the West Lafayette city
query and a 25km-area query returned no location records. The source is free but
usable local price coverage is not established. See docs/OPEN_PRICES_COVERAGE.md.

Kroger/Pay Less is under feasibility review. Official public APIs document local
prices, but acceptable-use restrictions may conflict with catalog persistence and
future retailer comparisons; no integration is active. See docs/KROGER_FEASIBILITY.md.

## Product purpose

Build a full-stack application that generates personalized weekly meal
plans and grocery lists using pantry inventory, grocery budgets,
store-specific products and prices, recipes, nutrition targets, dietary
requirements, and learned preferences.

The portfolio should demonstrate software engineering, optimization,
machine learning, data science, and data engineering through understandable
designs, reproducible evaluations, and documented tradeoffs.

This repository is independent of its CS 348 coursework origin.
The original coursework directory must never be accessed or modified.

## Current implemented system

An experimental source recipe recommender now combines independent strict
dietary screening, explicit soft preferences and browser-local binary choice
history. A bounded deterministic logistic learner provides personal ranking after
an explicit cold-start threshold, plus held-out baseline diagnostics and versioned
reports. Real-user recommendation quality and account-backed history are not yet
established. Eligible liked recipes stay available separately from unrated
discovery suggestions, including when discovery is exhausted; current restrictions
are rechecked without erasing likes. See docs/RECOMMENDATIONS.md. No schema/dependency changes were needed.

The offline source library now contains 501 recipes from 127 countries, with
paginated search/category/country/time/protein filters. Dietary restrictions use
501 fingerprint-bound assessments (25 editorial and 476 exact-ingredient-rule
assessments); unknowns are hidden by
default and publisher labels remain unverified metadata. Browsing does not bulk
import local recipes or supply ingredient/package mappings. See docs/RECIPE_LIBRARY.md.

The budget-first recipe builder simplifies planner inputs to budget, people,
days and candidate recipes, with explicit package/price policies and optional
hard constraints. Feasible results show remaining item budget and reuse confirmed
plan saving. Missing ingredient-package mappings/prices prevent unsupported
within-budget claims. Essentials/mixed baskets remain planned. See
docs/BUDGET_BUILDER.md.

A simple recipe-independent grocery list now fetches paginated observed Mountain
View products, groups by barcode, supports search/count selection and shows exact
line estimates/subtotals with source dates. Conflicts/stale prices are excluded;
source coverage is partial, not store inventory. See docs/SIMPLE_GROCERY_LIST.md.

An explicit shopping-store page offers Mountain View Walmart as the sole
supported source location. Its browser preference defaults planning and shopping
to that store. A separate everyday setup imports five attributed, project-curated
recipe adaptations without synthetic pantry/price records. See docs/EVERYDAY_APP.md.

UniTools recipe-source audit is complete; see docs/RECIPE_DATASET_AUDIT.md. All 501
records have reported per-serving calories/macros, but quantity ambiguity, source
identity collisions and nonlinear scaling require a curated import. Recipe-level
published nutrition is not yet integrated into calculations. The 501-candidate
offline library supports explicit per-line review, preview and confirmed
private recipe import; original-source macros remain reference-only. See
docs/RECIPE_LIBRARY.md. No personal source recipes were imported by the agent.

The initial external price source is now Open Prices for Mountain View Walmart
location 3984. Explicit bounded refresh, sanitized memory cache, package review,
signed confirmation and estimated observation import are implemented. No direct
retailer API or local West Lafayette coverage is implied. See
docs/OPEN_PRICES_INTEGRATION.md; browser acceptance of this screen is pending.

Local CSV price import supports read-only previews and signed confirmation for
atomic batches on existing reviewed store packages. It preserves source dates and
history; it does not fetch live data. See docs/PRICE_CSV.md. Browser review of this
new screen is pending; personal/demo data is unchanged.

Stack:
- Python and FastAPI.
- SQLite through Python's sqlite3 module.
- Jinja2 templates and HTML/CSS.
- Uvicorn as the development server dependency.

Files:
- main.py: routes, form validation, price parsing, template responses.
- database.py: parameterized queries, transactions, explicit initialization.
- schema.sql: categories and pantry_items tables with demonstration seed data.
- templates/: pantry listing, item forms, reports, and shared layout.
- static/styles.css: application styling.
- requirements.txt: runtime dependencies.

Implemented behavior:
- Pantry creation, listing, editing, and deletion.
- Database-driven category selection and category foreign keys.
- Required-field, category, quantity, and price validation.
- Integer-cent storage for unit prices.
- Category and inclusive unit-price filters.
- Report counts, estimated inventory value, and average unit prices.
- A shared transaction snapshot for report rows and aggregates.
- Explicit database creation that refuses to overwrite an existing file.
- Configurable database path through SMART_GROCERY_DATABASE_PATH.
- Explicit SQLite migration tooling with version history, schema validation,
  legacy baseline adoption, empty initialization, and transactional upgrades.
  The personal database has not been migrated.
- Version 2 additive schema for canonical ingredients, reviewed aliases, and
  optional exact pantry mappings with stale-mapping invalidation. This has been
  verified on disposable databases.
- Ingredient persistence services for identity creation, alias candidate lookup,
  reviewed mapping writes with stale-review checks, and read-only exact pantry
  projection with explicit unresolved inventory.
- Ingredient-review pages for identity creation, reviewed alias lookup, explicit
  pantry quantity mapping, unresolved-item visibility, and stale-review handling.
  Legacy databases display a setup page without automatic migration.
- A unittest regression suite using isolated databases and in-process HTTP requests.
- A standalone quantity-calculation module for explicit metric/count conversion,
  ingredient aggregation, pantry shortfalls, and whole-package purchase projections.
  Exact quantities can be reviewed through the UI and used in ingredient-shortfall
  previews; store-product shopping lists are not yet implemented.
- Immutable recipe domain models with explicit ownership/provenance metadata,
  exact serving scaling, and shared-ingredient requirement aggregation.
- Version 3 additive recipe storage and owner-scoped transactional CRUD services,
  preserving ordered lines, exact yields, source timestamps, and edit revisions.
- Local recipe CRUD pages and read-only serving previews, with server-configured
  owner selection, signed form tokens, stale-revision conflicts, and setup states.
  Authentication is not implemented.
- Read-only pantry-aware grocery preview from visible recipe selections, combining
  exact demand and reviewed stock in one database snapshot. Unmapped inventory and
  incompatible dimensions remain explicit; no purchases or inventory consumption.
- Version 4 saved weekly meal plans with Monday-start day/slot assignments, exact
  servings, owner scopes, revisions, explicit recipe-change review, and read-only
  grocery recalculation. Referenced recipes are protected from deletion.
- Pure store/product-package/price models and package-aware estimates, with exact
  USD cents, source timestamps, package-basis validation, freshness assessment,
  estimated-price labels, and known subtotals versus incomplete totals.
- Version 5 immutable store/product catalog and append-only price persistence,
  with package-basis constraints, actual storage timestamps, and conservative
  as-of observation selection.
- Manual catalog/package/price-history pages and explicit store/product selection
  for read-only grocery or saved-plan cost estimates, preserving price status,
  sources, freshness policy, package surplus, and incomplete totals.
- Pure nutrition observations and exact recipe/per-serving calculations with
  explicit quantity/preparation bases, source timestamps, and per-nutrient missing
  coverage. Version 6 adds immutable observations, explicit reviewed source selections,
  manual evidence entry, and snapshot recipe-nutrition pages. Saved-plan previews
  now aggregate meals, scheduled days, and planned food while enforcing accepted
  recipe revisions and independent nutrient coverage. Provider integration remains
  future work.

Pure target models and comparisons are implemented in nutrition_targets.py:
explicit daily/weekly sets with local owner metadata, exact bounds for scheduled
food, and independent coverage results without inferred dietary values. See
docs/NUTRITION_TARGETS.md. Version 7 adds owner-scoped exact target storage,
revision-checked manual forms, and explicit plan comparisons in a shared read
snapshot. See docs/TARGET_STORAGE_UI.md. No target values are inferred.

Pure dietary profiles, preferences, ingredient review snapshots, and recipe
assessment are implemented in dietary.py: explicit canonical-ID exclusions,
separate soft choices, and reviewed coverage with unresolved states. See
docs/DIETARY_PREFERENCES.md. Version 8 adds owner-specific profile CRUD and manual
ingredient reviews with recipe/description/review revision checks. Explicit recipe
and saved-plan assessments share one read snapshot and retain hard/soft/coverage
results separately; see docs/DIETARY_STORAGE_UI.md. Other application flows do not
automatically enforce profiles or infer dietary categories.

A reproducible greedy planning baseline is designed in docs/GREEDY_PLANNER.md.
It defines explicit fixed inputs, combined package/pantry accounting, hard-rule
checks, deterministic incremental-cost selection, and incomplete-path explanations.
Immutable request/result contracts and validation are implemented in
planner_models.py, including exact candidate revisions, locks, explicit policies,
structured explanations, and report consistency. Pure frozen evidence, canonical
fingerprints, and combined trial evaluation are implemented in planner_snapshot.py
and planner_trials.py; see docs/PLANNER_EVIDENCE_TRIALS.md. Pure deterministic
selection and an independent completed-plan audit are now implemented in
greedy_planner.py and planner_audit.py, with explicit locked/partial/blocked results;
see docs/GREEDY_IMPLEMENTATION.md. PlannerService now loads authorized records in
one transaction and `/planner` provides explicit input and read-only proposal
pages; see docs/PLANNER_UI.md. Separately confirmed proposal saving now rechecks
current evidence and atomically persists accepted entries; see docs/PLANNER_SAVING.md.
An initial versioned synthetic benchmark runner measures completion, feasibility,
cost, recipe/package counts and surplus with separate runtime observations;
see docs/PLANNER_BENCHMARKS.md. The v2 benchmark adds nutrition/dietary metrics and
competing recipe choices across 25 cases. A bounded exhaustive reference now
compares tiny fixtures, distinguishing completed minima from limited searches;
see docs/PLANNER_REFERENCE.md. V3 adds weekly workloads and dimension conflicts,
bringing the collection to 32 cases with explicit reference search budgets.
Scalable solver integration remains planned.

The proposed fixed-input solver formulation, exact rational coefficient handling,
audit/status requirements and backend selection criteria are documented in
docs/SOLVER_DESIGN.md. OR-Tools CP-SAT is selected for a conditional compatibility
spike following official-source research; see docs/SOLVER_SELECTION.md. It is now
installed in `.venv/solver-spike` only. Dependency consistency passed, but runtime
compatibility remains unverified after two guarded probes reached the wall limit.
The backend-neutral integer compiler and numeric preflight validator are now
implemented in planner_compiler.py; see docs/PLANNER_COMPILER.md. This creates
constraint rows, not a solver-backed application planner.
Canonical model export/fingerprints and a bounded compiled-choice diagnostic now
check minima against the independent reference; see docs/COMPILED_MODEL_CHECKS.md.
Pure backend job/response contracts and independent incumbent certification are
implemented in planner_adapter.py; see docs/SOLVER_ADAPTER.md. No concrete backend
is invoked and no solver UI/save integration is implemented.
Resource supervision now provides separate processes, deadlines, CPU-time limits,
sampled RSS stops and single-job coordination; see docs/PLANNER_RESOURCES.md.
Bounded startup stages identify the current compatibility obstacle as native
extension loading before solving; NumPy/pandas imports pass under unchanged limits.
The specific loading cause remains unresolved and no solver is connected to the app.

An explicit no-overwrite synthetic browser-demo builder is implemented in
browser_demo.py; see docs/BROWSER_DEMO.md. It is verified on disposable databases;
the approved browser demo has now been initialized and served locally on port
8001. Guide/checklist HTTP checks passed and the user accepted the basic walkthrough.
The server was then shut down at user request; port 8001 no longer responds.
The demo database remains saved. Keyboard/mobile/error-state review remains open.

Current priority is core workflow completion and usability with greedy planning.
Solver integration and native-loading probes are deferred by user direction; the
separate installation remains inactive. Saved plans now provide a printable
ingredient-shortfall checklist with unresolved-stock warnings and existing
owner/revision safeguards; see docs/CORE_WORKFLOWS.md. The user accepted the basic
demo walkthrough; detailed accessibility/error-state review remains pending.
Pantry mapping status and edit guidance are now implemented using one read snapshot,
with legacy compatibility; see docs/PANTRY_REVIEW_FEEDBACK.md. The demo stays stopped.
Snapshot-bound recovery links now identify conflicting pantry holdings and guide
stale plan estimates back to owned-plan review; see docs/REVIEW_RECOVERY.md.
Empty-state guidance and prerequisite-aware form buttons now support unpopulated
core workflows; see docs/EMPTY_WORKFLOWS.md. Category-management screens remain a
core gap for newly initialized, unseeded databases.

Current limitations:
- One local database and no authenticated user ownership.
- Free-text item names and units; quantities use SQLite REAL.
- Units may describe packages or measurements.
- Migration history is available through explicit tooling; the personal database
  remains unmodified. Database-path isolation is available for regression tests.
- Reports average prices across potentially different units.
- Product branding and grouped navigation are implemented, but visual/browser
  usability review remains pending; see docs/NAVIGATION_GUIDE.md.
- No CI, deployment configuration, automatic proposal saving,
  direct retailer price feed, nutrition provider integration,
  solver-backed optimizer, production recommendation service, or barcode scanning exists.

Source review is not a substitute for executing regression tests.
Foundation verification covers pantry behavior on legacy and migrated schemas,
quantity arithmetic, migrations, and ingredient-schema constraints.
All 835 tests passed on November 30, 2026. Recipe-row and meal-row JavaScript pass
syntax checks. UI checks exercise HTTP responses and
rendered forms in-process; a browser usability review has not been performed.
See README.md for local setup and the repeatable verification command.

Category creation and renaming are implemented using the existing schema,
including a fresh-database path to pantry entry. Existing category IDs, pantry
assignments and ingredient mappings are preserved; see docs/CATEGORIES.md.

## Intended user experience

Users will eventually be able to:
1. Set dietary preferences, restrictions, nutrition targets, budget, and store.
2. Maintain pantry inventory manually and optionally through barcode lookup.
3. Browse public recipes and create custom recipes.
4. Assign recipes and servings to days and meal slots.
5. Generate grocery requirements across a weekly plan.
6. Combine shared ingredients and subtract compatible pantry quantities.
7. Match missing quantities to purchasable store products and package sizes.
8. Review estimated spending, nutrition, missing data, and assumptions.
9. Generate feasible weekly plans under explicit constraints.
10. Receive personalized recipe recommendations.
11. Replace meals and recalculate quantities, nutrition, and costs.

## Architectural direction

Begin with a modular FastAPI application and retain Jinja2 while it serves
the product adequately. Separate business calculations from HTTP handlers
and persistence incrementally rather than rewriting the application.

Logical responsibilities:
- Presentation: forms, views, and eventually versioned API contracts if needed.
- Application services: pantry, recipes, meal plans, and grocery workflows.
- Domain calculations: quantity conversion, aggregation, purchasing, nutrition.
- Persistence: database queries and explicit transaction boundaries.
- Integrations: nutrition, product identification, pricing, and recipe imports.
- Planning engines: deterministic baseline, constrained optimization,
  and recommendation scoring.

These are responsibility boundaries, not a mandate to create every module now.

PostgreSQL is the intended deployed multi-user database. SQLAlchemy and
Alembic are candidates subject to an approved migration design.
React and TypeScript are optional future frontend choices.
pytest, Docker, and CI/CD are planned infrastructure, not installed requirements.

## Planned domain model

Design incrementally around:
- Canonical ingredients and reviewed aliases.
- Units, measurement dimensions, and supported conversion factors.
- Pantry holdings with ingredient identity and explicit quantities.
- Recipes, ingredient lines, yields, servings, ownership, and provenance.
- Weekly plans, meal slots, selected recipes, and serving counts.
- Stores, products, ingredient mappings, and package contents.
- Price observations with currency, source, timestamp, and estimation status.
- Nutrition observations with source, basis quantity, and missing-data status.
- User profiles, restrictions, goals, feedback, and interaction history.

The existing schema remains authoritative for current behavior.
This conceptual model does not authorize a schema change.

## Quantity and purchasing rules

Keep ingredient identity separate from product identity and packaging.
Distinguish mass, volume, count, and package quantities.
Convert only compatible dimensions using explicit, reviewed factors.
Mass-to-volume conversions require ingredient-specific supporting data.
Preparation state and edible yield may affect comparability.

Calculate recipe demand using requested servings, aggregate compatible
quantities, and subtract available pantry inventory without allocating the
same stock twice.

Round purchases to valid package counts. Preserve both purchased quantity
and expected leftover quantity. Pantry valuation and new grocery spending
are different measures.

Document precision, rounding, supported currency, pantry reservation,
consumption, and expiration behavior before implementing them.

## Nutrition and dietary behavior

Calculate nutrition from explicit serving and quantity bases.
Retain data source, preparation assumptions, and missing values.
Never interpret missing nutrition as zero.

Separate hard restrictions from soft preferences.
Dietary matching must account for incomplete or ambiguous ingredient data.
Define target periods, tolerances, and substitution rules before enforcement.

## Prices and external data

Use legitimate integrations only where access is available.
Do not assume a particular grocery provider or API is accessible.
Record provenance, observation time, location/store context, currency,
package size, and whether a price is verified or estimated.

Document freshness policies and treatment of unavailable products,
taxes, discounts, loyalty prices, and substitutions.
Use permitted recipe and nutrition data with attribution and licensing review.

## Constraint-based meal planning

Start with a deterministic greedy baseline.
Then evaluate a suitable constrained optimizer, potentially Google OR-Tools.

Inputs include pantry stock, recipe candidates, servings, meal slots,
budget, package prices, nutrition targets, dietary restrictions, variety,
and optional preference scores.

Separate hard constraints from weighted objectives.
Objectives may balance spending, waste, variety, and preference.
Define weights, tolerances, time limits, and tie-breaking explicitly.

Return feasibility status and explanations for unmet requirements.
Never silently relax a hard restriction.
Compare approaches on identical, versioned inputs and measure feasibility,
cost, nutritional deviations, waste proxies, variety, and runtime.
Report measured results rather than assumed improvements.

## Personalized recommendations

Begin with recipe features and explicit preferences using content-based ranking.

Before supervised preference prediction, define:
- Prediction target and intended product use.
- Genuine interaction dataset and consent requirements.
- Baseline, training split, leakage controls, and evaluation.
- Cold-start behavior and feedback collection.

Use suitable ranking metrics, including Precision@K and NDCG@K.
Define relevance and candidate sets explicitly.
Consider collaborative or hybrid methods only with sufficient genuine data.
Synthetic data may support development but cannot establish real-user quality.

## Security, privacy, and operational direction

Plan ownership boundaries before accumulating personal domain data.
Require authentication, per-user authorization, and isolation before
shared multi-user deployment.

Before public operation, address form/request security, secret management,
backup and recovery, configuration, logging, and error handling.
Define retention and deletion for profile and interaction data.
Avoid exposing sensitive dietary information in logs or demos.

## Success criteria

Deliver complete, understandable workflows with documented assumptions.
Preserve pantry behavior while extending the system incrementally.
Demonstrate reproducible algorithm comparisons and honest limitations.
Support a documented clean setup without shipping a personal database.
Provide a portfolio demo and technical explanations grounded in actual results.

## Scope and decisions

All functionality outside the current-system section is planned.
Technology candidates are not commitments to install or migrate.
Record accepted decisions and rationale in the development plan; introduce
separate architecture decision records when their complexity justifies it.
