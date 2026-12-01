# Smart Grocery Optimizer

The local FastAPI/SQLite application supports pantry inventory, reviewed ingredient
quantities, recipe management, saved weekly meal plans, printable grocery checklists,
manual store/package prices and nutrition evidence. Its greedy planner generates
proposals with explicit constraints and review-before-save behavior. A small
Open Prices connector retrieves dated observations for one Mountain View Walmart,
with explicit package review and confirmation before import. An experimental
local recipe recommender learns explicit choice feedback with independent dietary
filtering and baseline/held-out diagnostics. Direct retailer feeds, production
recommendation quality and scalable solver integration remain future work.

Open **Getting started** (`/guide`) in the navigation for the pantry-to-shopping
workflow and setup prerequisites. It stays available without opening a database.
The grouped navigation and product branding are described in
[docs/NAVIGATION_GUIDE.md](docs/NAVIGATION_GUIDE.md). OR-Tools remains inactive in
its separate test environment while development focuses on core usability.

See [PROJECT_VISION.md](PROJECT_VISION.md) for scope,
[docs/DEVELOPMENT_PLAN.md](docs/DEVELOPMENT_PLAN.md) for the roadmap, and
[AGENTS.md](AGENTS.md) for development and approval rules.

## Local setup

Use **Recipes for you** (`/recommendations`) for source recipe discovery using
hard dietary filters, soft preferences and explicit browser-local choice history.
A small logistic model activates after enough feedback; cold start uses preference
rules. No model download, paid service or database migration is needed. See
[docs/RECOMMENDATIONS.md](docs/RECOMMENDATIONS.md) for evaluation and limitations.

Use **Recipe library** (`/recipe-library`) to browse 501 offline source recipes
with search, country/category/time/protein filters and dietary restrictions.
All 501 recipes have ingredient assessments (25 editorial and 476 derived from
explicit ingredient rules); strict dietary filters hide unresolved recipes unless
explicitly included in browsing. Recommendations always exclude unknown matches. Review/import remains
required for local planning. See [docs/RECIPE_LIBRARY.md](docs/RECIPE_LIBRARY.md).

Use **Budget meal builder** (`/budget-builder`) to suggest catalog recipes and
combined grocery purchases from a budget, people and days. Reviewed ingredient
packages/prices are required for pantry shortfalls; unknown costs never count as
free. See [docs/BUDGET_BUILDER.md](docs/BUDGET_BUILDER.md).

Use **Simple grocery list** to fetch observed Mountain View products, select
quantities and calculate/print an estimated subtotal without creating recipes or
importing product mappings. See [docs/SIMPLE_GROCERY_LIST.md](docs/SIMPLE_GROCERY_LIST.md)
for source coverage, browser remembering and freshness limits.

For everyday use with five real recipe adaptations and the Mountain View store,
use [docs/EVERYDAY_APP.md](docs/EVERYDAY_APP.md). Start the initialized everyday
database with `.venv/bin/python -B run_local.py` and open
<http://127.0.0.1:8000/stores>. This is separate from the older synthetic demo.

The full source recipe library is available in the navigation. Review every
ingredient and quantity, preview, then confirm a private adaptation. Original
source macros are displayed separately and are not planner nutrition inputs.
See [docs/RECIPE_LIBRARY.md](docs/RECIPE_LIBRARY.md).

For bulk entry of your own price observations, use Store catalog → select store →
Import prices from CSV. Preview and confirmation are required. This free local
flow does not retrieve live prices; see [docs/PRICE_CSV.md](docs/PRICE_CSV.md).

For the initial free external price source, see
[docs/OPEN_PRICES_INTEGRATION.md](docs/OPEN_PRICES_INTEGRATION.md).
Direct Walmart API access is not connected. Its access assessment and
zero-additional-service-cost boundary are documented in
[docs/WALMART_FEASIBILITY.md](docs/WALMART_FEASIBILITY.md).

See [docs/LOCAL_RELEASE.md](docs/LOCAL_RELEASE.md) for the latest release checks
and frontend changes. The user accepted the redesigned demo; the newer Open Prices
screen still needs browser review.

For the complete current app on a new empty database, follow
[Full local app setup](docs/LOCAL_APP_SETUP.md): current schema, explicit local
owner, launch command, and first pantry-to-grocery workflow. The historical
initializer below creates seeded pantry-only data.

For the prepared isolated browser-review workflow, see
[docs/BROWSER_DEMO.md](docs/BROWSER_DEMO.md). Its builder and disposable tests are
implemented; the approved demo database is saved, but its server is stopped.
It can be explicitly restarted on localhost port 8001. The builder never uses
or upgrades an existing personal database.

Run commands from this repository folder. Dependency installation and database
initialization require approval when an agent performs them.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

For a fresh checkout with no database, explicitly create a database with
demonstration categories and pantry items:

```sh
.venv/bin/python database.py
```

Initialization refuses to overwrite an existing database. It is not a migration
command. Do not delete an existing database to apply future schema changes.
Local database files and credentials must remain untracked.

Explicit versioned migration tooling is also available, with separate empty
initialization and upgrade commands. See [docs/MIGRATIONS.md](docs/MIGRATIONS.md).
It does not run automatically and has not been applied to the personal database.
Version 2 adds canonical ingredients and reviewed pantry mappings. Version 3
adds owner-scoped recipe storage. Version 4 adds saved weekly plans; version 5
adds immutable store/product/price catalog storage. Version 6 adds nutrition
observations and reviewed source selections. Version 7 adds owner-specific
nutrition target sets with exact bounds. Version 8 is now
the latest migration and adds ingredient profiles and owner-specific recipe reviews. See
[docs/INGREDIENT_MODEL.md](docs/INGREDIENT_MODEL.md) and
[docs/RECIPE_STORAGE.md](docs/RECIPE_STORAGE.md). Existing pantry records are not
automatically mapped, and no personal migration has been applied.

Start the application:

```sh
.venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000/pantry> or <http://127.0.0.1:8000/reports>.
This is a local, single-user application without authentication.

## Database configuration

By default, the app uses `pantry.db` beside `database.py`.
Set `SMART_GROCERY_DATABASE_PATH` before starting the application or initialization
command to select another database. Relative paths resolve against the project
folder, independently of the terminal's working directory. The parent directory
must already exist. Empty or whitespace-only overrides fail explicitly.

For example, this starts the app against an already initialized alternate file:

```sh
SMART_GROCERY_DATABASE_PATH=alternate.db .venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Configuration is read when the database module loads. Restart the process after
changing it. Normal application connections never create a missing database.

## Regression checks

With runtime dependencies installed, run:

```sh
.venv/bin/python -B -m unittest discover -s tests -v
```

The suite uses Python's built-in unittest and exercises the HTTP application
in-process, without starting a server or installing an HTTP test client.
Every test selects a fresh temporary database inside this repository before
loading the application. Tests initialize only that database and remove it during
cleanup; they do not open the personal `pantry.db`.

Coverage includes path configuration, initialization safeguards, pantry CRUD,
database constraints, transaction rollback, parameter binding, report filtering
and aggregates, HTTP validation, rendering, redirects, and missing-item responses.
These checks do not establish production readiness or browser usability.

## Quantity calculation functions

`quantities.py` contains pure functions: they never access a database or change
inventory. Supply canonical ingredient IDs and explicit units, not legacy pantry
labels. Supported units are `mg`, `g`, `kg`, `ml`, `l`, and `each`.

- `Quantity.from_amount()` validates and normalizes an exact input amount.
- `amount_in()` converts within one dimension, returning an exact Fraction.
- `aggregate_quantities()` combines lines for the same ingredient.
- `missing_quantities()` subtracts aggregate pantry stock once per ingredient.
- `plan_purchase()` calculates whole packages, purchased contents, and surplus.

For example:

```python
from quantities import Quantity, missing_quantities, plan_purchase

# Two recipes share rice; subtract the pantry total from their combined demand.
requirements = [Quantity.from_amount("rice", 200, "g"),
                Quantity.from_amount("rice", 350, "g")]
pantry = [Quantity.from_amount("rice", 300, "g")]
missing = missing_quantities(requirements, pantry)

# A 250 g shortfall requires one 500 g bag, leaving 250 g of surplus contents.
purchase = plan_purchase(missing["rice"], Quantity.from_amount("rice", 500, "g"))
assert purchase.package_count == 1
assert purchase.surplus.amount_in("g") == 250
```

Amounts accept strings, integers, or Decimal values; floats are rejected.
Precision is 1 mg, 1 microliter, or 0.001 each. Smaller increments raise an error.
Incompatible dimensions and unknown units require explicit resolution; the layer
does not infer densities, ingredient aliases, or package contents. Fractional
ingredient counts are allowed, but purchasable package counts are always whole.

## Ingredient persistence services

`ingredients.py` connects version-2 ingredient tables to the calculation layer.
It requires an explicitly supplied connection factory and never auto-migrates.
Use it only against an approved, explicitly selected version-2 database.

```python
import database
from ingredients import IngredientRepository

# This constructs a service; it does not open or modify the selected database.
ingredients = IngredientRepository(database.connection)
```

The service creates ingredient identities, fetches all reviewed alias candidates,
saves reviewed exact-total pantry mappings, and projects pantry stock as Quantity
values. Mapping writes require a pantry_snapshot and reject reviews whose name,
quantity, or unit has changed. Read-only project_pantry returns both quantities
and unmapped_items, so unresolved inventory stays visible to future workflows.
See [docs/INGREDIENT_MODEL.md](docs/INGREDIENT_MODEL.md) for each function's purpose.

## Ingredient-review interface

Open `/ingredients` using the navigation link. On a version-2 database you can:

1. Create an ingredient with an explicit preparation state.
2. Record a reviewed alias and inspect all candidates for an exact alias.
3. Select a pantry item and explicitly choose its ingredient and total usable
   amount, unit, and review note.
4. Confirm the review and see which pantry items are still unresolved.

The total describes the entire pantry record, not one package. The form leaves
quantities blank rather than deriving contents from a legacy package label.
Saving affects only the mapping, preserving original pantry quantities and prices.
Reviewing an already mapped item replaces its mapping after explicit confirmation.

Signed form snapshots reject altered forms and reviews of changed pantry values.
On a conflict, the proposed total is cleared for a fresh review. These signatures
are local consistency checks, not authentication or full request-security controls.
Restarting the app invalidates open review forms; reload them before saving.
The form key is per process, so this workflow currently assumes one app worker.

On a legacy, missing, or unsupported database, the ingredient pages return a setup
message (HTTP 503). They never run a migration; the existing pantry workflow is
preserved. Upgrading a personal database still requires separate approval and
the backup/rehearsal procedure in docs/MIGRATIONS.md.

## Recipe serving calculations

`recipes.py` defines immutable recipes, source/ownership metadata, ingredient
lines, and selections. `scale_recipe()` scales individual lines exactly;
`recipe_requirements()` and `combined_requirements()` aggregate demand into
Quantity values for pantry subtraction. Fractional ticks are combined before
precision checking, with no silent rounding or cross-dimension conversion.

See [docs/RECIPE_MODEL.md](docs/RECIPE_MODEL.md) for the model, an example, and
ownership/provenance limits. This module does not access a database, publish
recipes or authenticate users. The local recipe pages use this pure calculation layer.

## Recipe storage

`recipe_repository.py` stores complete recipes and ordered lines transactionally
on an explicitly selected version-3 database. Every CRUD call requires an acting
owner. Private recipes are owner-scoped; public recipes are readable by other
registered local owners but editable only by their owner. Updates and deletes
require the expected revision to prevent lost changes.

Local owner registration creates no credentials or authentication. The recipe UI
obtains its actor from a server-side configuration, not a submitted owner
field. Stored metadata includes UTC creation/update/source-recording timestamps.
See [docs/RECIPE_STORAGE.md](docs/RECIPE_STORAGE.md) for function purposes and limits.

## Recipe pages

Open `/recipes` after selecting an approved version-3 database and registered
local owner through SMART_GROCERY_OWNER_ID before server startup. Pages support
recipe creation, ordered ingredient rows, source attribution, editing, confirmed
deletion, and read-only exact serving previews. Public recipes owned by another
local profile are read only; private ones are hidden. No owner is created and no
database is upgraded automatically.

See [docs/RECIPE_UI.md](docs/RECIPE_UI.md) for setup instructions and configuration
examples. Missing setup displays HTTP 503 while pantry/report behavior remains
available. Personal database upgrades and owner registration require approval.

## Pantry-aware grocery preview

Open `/groceries` using the same configured owner and version-3 database as recipes.
Select recipes, enter total requested servings, and calculate shared ingredient
requirements minus reviewed pantry stock. The preview lists unresolved pantry
items and flags incompatible dimensions without guessing conversions.

This is read-only: no saved plan, stock consumption, package purchasing, or price
estimate is created. Results use one database snapshot and preserve recipe access
scopes. See [docs/GROCERY_PREVIEW.md](docs/GROCERY_PREVIEW.md) for function purposes,
completeness rules, and limits.

## Saved weekly plans

Open `/meal-plans` on an approved version-4 database using the recipe owner
configuration. Assign recipes and exact servings to days and meal slots,
save/reopen/edit the week, and preview pantry-aware grocery shortfalls.

Plans record accepted recipe revisions. Changed or inaccessible recipes require
explicit review before grocery recalculation. Referenced recipes cannot be deleted
until removed from plans. No stock is reserved or consumed. Version-3 databases
show setup instead of being upgraded automatically.
See [docs/MEAL_PLANS.md](docs/MEAL_PLANS.md) for function purposes and review rules.

## Product packages and prices

`products.py` models explicit store locations, reviewed package contents, and
timestamped price observations. `estimate_purchase()` rounds a shortfall to whole
packages and costs a fresh matching quote. `build_shopping_estimate()` combines
explicit product choices while preserving unknown costs and incomplete inventory.

Prices use USD cents and regular pre-tax package costs. Estimated and verified
observations stay distinct; unknown, stale, expired, or future observations never
become zero-cost purchases. Known subtotals are separate from complete estimates.
Catalog persistence, manual pricing and reviewed Open Prices observation import
are implemented. No direct retailer price feed is connected.
See [docs/PRODUCT_PRICING.md](docs/PRODUCT_PRICING.md) for purposes and limitations.

## Catalog storage and price history

`catalog_repository.py` registers immutable stores/packages and appends price
observations on an explicitly selected version-5 database. Observed, declared
recorded, and actual stored timestamps remain distinct. As-of selection excludes
future information, preserves estimated/verified status, and keeps stale, expired,
or ambiguous newest quotes unresolved without reviving older prices.

No personal migration has been applied. See
[docs/CATALOG_STORAGE.md](docs/CATALOG_STORAGE.md) for method purposes, chronology,
immutability rules, and eligibility policy.

## Manual catalog and package estimates

Open `/catalog` with an approved version-5 database and registered local owner to
add store locations, reviewed packages, and offset-aware price observations.
History retains observed, recorded, and actual storage times. Records are immutable;
corrections append rather than overwrite.

Follow the package-estimate link from a grocery preview or saved plan to `/shopping`.
Choose a store and visible maximum-age policy, load compatible packages, explicitly
select products, and calculate package counts, surplus, and exact pre-tax costs.
Known subtotals stay separate from complete estimates; unresolved inputs never
become free purchases. No stock is consumed and no order is placed.

See [docs/CATALOG_SHOPPING_UI.md](docs/CATALOG_SHOPPING_UI.md) for function purposes,
setup, time/price semantics, and tested limits. Personal database remains unmigrated.

## Nutrition calculations

`nutrition.py` models explicitly sourced nutrient values for a canonical ingredient,
preparation state, and quantity basis. `nutrition_for_quantity()` scales a compatible
observation; `calculate_recipe_nutrition()` produces exact requested and per-serving
values. `combine_nutrition()` preserves per-nutrient known subtotals, complete totals,
and missing ingredient IDs. Missing values stay unknown rather than becoming zero.

Version 6 stores immutable observations and append-only source reviews. After
separately approved database setup and local owner configuration, open `/nutrition`,
choose an ingredient, append manually reviewed evidence, then explicitly accept a
source. Open the nutrition-preview link on a recipe to see requested and per-serving
totals, coverage, and source details. Blank nutrients are unknown; explicit zero is
retained. New evidence does not automatically replace an accepted source.

Saved plans now offer **Preview plan nutrition** at `/meal-plans/{id}/nutrition`.
This shows each meal, scheduled day, and the entire plan using saved serving
quantities and accepted recipe revisions. Recipe changes require explicit plan
review before totals are shown. Totals cover scheduled food only; unplanned days
are labelled and missing nutrient values remain unknown. Pantry is not subtracted.
See [docs/PLAN_NUTRITION.md](docs/PLAN_NUTRITION.md) for the workflow and functions.

All 835 tests passed on November 30, 2026. Test fixtures use disposable data.
No provider is connected, and no personal migration was run.
See [docs/NUTRITION_MODEL.md](docs/NUTRITION_MODEL.md) for arithmetic and
[docs/NUTRITION_STORAGE.md](docs/NUTRITION_STORAGE.md) for storage, functions,
manual workflow, and tested limits.

`nutrition_targets.py` now provides immutable user-entered daily/weekly bounds and
pure comparisons against nutrition summaries or accepted plan snapshots. It uses
exact inclusive bounds, keeps missing nutrients incomplete, and returns seven day
results for daily targets without assigning zero intake to unscheduled days.
It supplies no default dietary values and performs no database access.
See [docs/NUTRITION_TARGETS.md](docs/NUTRITION_TARGETS.md) for function purposes,
scope, and coverage rules.

Version 7 adds owner-specific target storage and forms at `/nutrition-targets`.
Create or edit exact daily/weekly bounds, then explicitly choose a set through a
saved plan's comparison link (`/meal-plans/{id}/targets`). Comparison pages retain
missing coverage and identify plan/target revisions and the evidence cutoff.
No default targets are supplied, and saving a set does not activate it for plans.
See [docs/TARGET_STORAGE_UI.md](docs/TARGET_STORAGE_UI.md) for setup, function
purposes, revision checks, and tested limits. Your database must be separately
approved and upgraded before these pages can be used; requests never migrate it.

`dietary.py` provides immutable dietary profiles, ingredient preferences, explicit
ingredient review snapshots, and `assess_recipe_ingredients()`. It separates hard
ID exclusions from soft prefer/avoid matches and requires current reviewed coverage
before reporting no listed exclusion. Missing or stale coverage remains unresolved;
any directly listed excluded ID still blocks. No dietary category is inferred.
See [docs/DIETARY_PREFERENCES.md](docs/DIETARY_PREFERENCES.md) for function inputs,
results, and tested limits.

Version 8 adds owner-specific profiles at `/dietary-profiles` and manual ingredient
reviews at `/recipes/{id}/ingredient-review`. Select a profile explicitly through
`/recipes/{id}/dietary` or `/meal-plans/{id}/dietary` to assess listed ingredients.
Reviews are scoped to the assessing owner and become stale when recipe revisions
or reviewed descriptions change. Saving a profile/review does not automatically
enforce it in other workflows. See
[docs/DIETARY_STORAGE_UI.md](docs/DIETARY_STORAGE_UI.md) for setup, function purposes,
revision/access rules, and tested limits. Your personal database remains unchanged;
using these pages requires a separately approved version-8 upgrade.

The greedy planner baseline is designed in
[docs/GREEDY_PLANNER.md](docs/GREEDY_PLANNER.md): fixed slot servings, explicit
packages, shared pantry accounting, entered hard constraints, deterministic
selection, and explained incomplete results. `planner_models.py` now implements
immutable request/result contracts, exact revision/lock validation, explicit
price policies, structured reasons, and report consistency checks. All 24 new
contract tests run with SQLite access blocked. `planner_snapshot.py` now freezes
explicit evidence and generates canonical reproducible fingerprints.
`planner_trials.py` evaluates combined grocery/package cost, nutrition bounds,
ingredient rules, and repeat limits for tentative assignments. The 30 new evidence/
trial checks also block SQLite access. See
[docs/PLANNER_EVIDENCE_TRIALS.md](docs/PLANNER_EVIDENCE_TRIALS.md) for function purposes
and tested limits.

`greedy_planner.run_greedy_plan()` now chooses recipes deterministically from a
frozen snapshot, preserving locks and entered hard constraints. `planner_audit.audit_plan()`
recalculates final constraints independently of trial decisions before a proposal
can be labelled feasible. Incomplete paths retain candidate rejection explanations
and unfilled slots; they are not claims that no feasible alternative exists.
See [docs/GREEDY_IMPLEMENTATION.md](docs/GREEDY_IMPLEMENTATION.md) for function
purposes, result objects, and 28 pure checks.

`planner_service.py` now loads current authorized planning records in one read
transaction and runs the frozen baseline. Open `/planner` on an explicitly configured
version-8 database to choose a store, requested slots/servings, allowed recipes,
locks, packages, price policy and optional hard targets/ingredient profile.
The preview shows the proposal, audit, costs/coverage, ranking and rejection trace,
and source fingerprint without saving or consuming inventory. Your personal
database remains unchanged. See [docs/PLANNER_UI.md](docs/PLANNER_UI.md) for setup,
function purposes, signed-input/revision rules, and the 25 new service/UI checks.
Feasible previews now offer a separate confirmation page. Saving rechecks current
evidence and atomically stores the exact accepted entries without rerunning selection.
Saved plans retain meals and recipe revisions; planner locks, policy bindings and
frozen evidence are not persisted. See [docs/PLANNER_SAVING.md](docs/PLANNER_SAVING.md)
for the 15-minute single-use workflow and 23 new checks.

`planner_benchmarks.py` now measures 32 versioned synthetic cases, with pinned
input/result fingerprints and runtime kept separate from stable results. Run
`.venv/bin/python -B planner_benchmarks.py` to print JSON. See
[docs/PLANNER_BENCHMARKS.md](docs/PLANNER_BENCHMARKS.md) for metric definitions and
nutrition deviations/missing coverage, dietary rules, competing recipe choices,
and the known greedy dead end. A bounded exhaustive reference now compares tiny
fixtures on identical inputs: run `.venv/bin/python -B planner_comparisons.py`.
See [docs/PLANNER_REFERENCE.md](docs/PLANNER_REFERENCE.md) for limits, minimum-cost
semantics and feasibility-first comparisons. Weekly workloads declare explicit
search budgets; dimension conflicts are rejected without density inference.
Scalable solver integration remains planned.
The proposed formulation and precision/selection criteria are documented in
[docs/SOLVER_DESIGN.md](docs/SOLVER_DESIGN.md); this design does not add a solver.
The pure coefficient compiler and numeric preflight validator are now implemented;
see [docs/PLANNER_COMPILER.md](docs/PLANNER_COMPILER.md). They produce exact integer
constraint rows without solving or changing the app's planner behavior.
Stable compiled-model JSON export and bounded diagnostic minimum-cost comparisons
are available through `.venv/bin/python -B planner_compiled_checks.py`; see
[docs/COMPILED_MODEL_CHECKS.md](docs/COMPILED_MODEL_CHECKS.md).
The pure backend contract now binds solve settings and independently certifies
returned integer assignments; see [docs/SOLVER_ADAPTER.md](docs/SOLVER_ADAPTER.md).
No concrete solver adapter is installed or connected to the application.
Official-source research selects OR-Tools CP-SAT for a conditional compatibility
spike; see [docs/SOLVER_SELECTION.md](docs/SOLVER_SELECTION.md). Optional
`requirements-solver.txt` pins the backend release. It is installed only in the
separate `.venv/solver-spike` environment; dependency consistency passed.
The resource supervisor is implemented, but two guarded toy probes hit their
five-second deadline, so solver runtime compatibility remains unverified.
See [docs/PLANNER_RESOURCES.md](docs/PLANNER_RESOURCES.md) for measured samples,
limits and the distinction between a memory-stop threshold and a hard quota.
Bounded stage diagnostics now locate the timeout inside the native OR-Tools
extension import, before solving. NumPy and pandas import successfully under the
same budgets. The native-loading cause remains unresolved; resource limits and
macOS security settings are unchanged.

Current development focuses on the core greedy-planner workflow; OR-Tools remains
inactive and its integration is deferred. Saved plans now offer **Open printable
grocery checklist**, listing positive ingredient shortfalls after shared pantry
subtraction. Unresolved quantities stay clearly marked for review. Checkmarks are
temporary and printing does not change inventory or save purchases. See
[docs/CORE_WORKFLOWS.md](docs/CORE_WORKFLOWS.md) for the full flow and pending browser checks.

The pantry now shows **Reviewed / Needs review** status and direct ingredient-review
links. Name, quantity or unit edits invalidate mappings under the existing rules;
the edit form explains this, and the list reflects current state after saving.
Legacy databases retain pantry functionality and receive setup guidance. See
[docs/PANTRY_REVIEW_FEEDBACK.md](docs/PANTRY_REVIEW_FEEDBACK.md).
Conflicting-stock grocery/checklist/package results now link to the relevant
pantry review, and stale owned-plan estimates link to explicit plan revision review.
Unknown quantities and totals stay unknown; see
[docs/REVIEW_RECOVERY.md](docs/REVIEW_RECOVERY.md).
Empty pantry, recipe, plan and planner pages now explain their next action and
missing prerequisites. Pantry-covered planning remains possible without packages.
Fresh migration initialization does not seed categories. The category page now
supports explicit creation and renaming while preserving existing assignments.
See [docs/CATEGORIES.md](docs/CATEGORIES.md) and
[docs/EMPTY_WORKFLOWS.md](docs/EMPTY_WORKFLOWS.md).
