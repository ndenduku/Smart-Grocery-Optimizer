# Full local app setup

Run these commands from the project root using the existing `.venv`. They are
instructions, not a record of changes to your personal database. Agent execution
of persistent database initialization, owner registration or upgrades requires
separate approval. No additional solver installation is needed.

## New empty development database

Choose a new filename. Initialization refuses any existing file and creates the
latest schema without demonstration records:

```sh
.venv/bin/python -B migrations.py init --database development.db
.venv/bin/python -B migrations.py status --database development.db
```

Register a local owner in that same selected database:

```sh
SMART_GROCERY_DATABASE_PATH=development.db .venv/bin/python -B - <<'PY'
import database
from recipe_repository import RecipeRepository

# This namespace owns local recipes and plans; it does not create login credentials.
RecipeRepository(database.connection).register_owner("local", "Local profile")
PY
```

Start the app with both settings explicitly selected:

```sh
SMART_GROCERY_DATABASE_PATH=development.db SMART_GROCERY_OWNER_ID=local .venv/bin/python -B -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000/guide>. Stop the server with Ctrl+C when finished.
It uses the greedy planner and does not run OR-Tools. Keep this unauthenticated
application local; the configured owner is a namespace, not a login boundary.

## First records

1. Under Categories, create a category; then add a pantry item.
2. Under Ingredient review, create its canonical ingredient identity and review
   the item's exact total usable contents. A bag label alone is not a measurement.
3. Create a recipe with ingredient amounts and a serving yield.
4. Create a weekly plan, choose a Monday and assign recipes and servings.
5. Open the plan's grocery checklist. Compatible reviewed stock is subtracted
   once across all meals. Unresolved stock retains review warnings.
6. Optionally enter store packages and dated prices in the catalog, then select
   them explicitly for a spending estimate. These are manual data, not live prices.
7. For generated proposals, choose the planner's inputs and policies explicitly;
   review the result before confirming its save. Nutrition and dietary checks
   require their own entered evidence and optional targets/profiles.

## Existing data and setup errors

Do not run `init` against an existing file or delete one to get past its guard.
The older `database.py` initializer creates seeded pantry-only data, not the
complete current app schema. For existing data, inspect status and arrange an
approved backup/upgrade separately; see [MIGRATIONS.md](MIGRATIONS.md).

A setup page with HTTP 503 can mean a missing/unsupported schema or an absent
configured owner. Check the selected filename and owner, then restart after
configuration changes. Requests never initialize, migrate or register owners.
If a port is occupied, use a free port instead of terminating an unknown process.
The isolated demo has its own [launch instructions](BROWSER_DEMO.md).

## Verification evidence

The fresh-workflow integration test starts with an unseeded temporary schema and
exercises category, pantry, ingredient review, recipe, plan and checklist forms.
It also checks stock-edit invalidation and explicit re-review. See
[CORE_WORKFLOWS.md](CORE_WORKFLOWS.md). This is disposable-data verification, not
a record of running the persistent setup commands above.
