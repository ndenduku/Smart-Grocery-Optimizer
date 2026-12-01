# Local recipe pages

Status: recipe CRUD pages and exact serving previews implemented. All 200 tests
passed on November 25, 2026; the ingredient-row JavaScript passes node --check.
HTTP/template checks run in-process. Browser layout and DOM interactions have
not yet been verified in a browser. Personal database unchanged.

## Setup and local identity

Recipe pages require an approved version-3 database and an existing recipe owner.
Set SMART_GROCERY_OWNER_ID before starting the server. The app reads it once when
constructing the recipe router. It never accepts an acting owner from form/query
parameters and never registers owners during a page request.

Missing/unsupported schema or a missing/unregistered local owner produces a setup
page with HTTP 503. Pantry/reports and eligible ingredient-review pages keep their
existing behavior. Setup responses do not mutate the database.

After separately approved initialization/upgrade of a development database, this
example registers a local profile. It modifies that selected database and is not
an instruction to run it against personal data without approval:

```sh
SMART_GROCERY_DATABASE_PATH=development.db .venv/bin/python -B - <<'PY'
import database
from recipe_repository import RecipeRepository

RecipeRepository(database.connection).register_owner("local", "Local profile")
PY
```

Then select that database and owner when starting the local server:

```sh
SMART_GROCERY_DATABASE_PATH=development.db SMART_GROCERY_OWNER_ID=local .venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Registration creates a local namespace, not credentials or authentication.
This remains a single-user local application. A future authenticated boundary
must replace server configuration before shared multi-user deployment.

## Pages and purpose

| Route | Purpose |
| --- | --- |
| GET /recipes | List owned/public recipes and the configured profile label |
| GET /recipes/new | Show a blank recipe form |
| POST /recipes | Create a complete recipe for the server-configured owner |
| GET /recipes/{id} | Show recipe ingredients, instructions, and declared source |
| GET /recipes/{id}/preview | Calculate exact requirements for requested servings |
| GET/POST /recipes/{id}/edit | Review and save an owned revision |
| GET/POST /recipes/{id}/delete | Confirm and delete an owned revision |

Private foreign recipe IDs look absent. Public foreign recipes can be read and
previewed, but their edit/delete routes return HTTP 404. Visibility means access
within this local application's owner scopes, not publication to an online service.

## Form behavior and exact inputs

Ingredient rows explicitly select canonical ingredient IDs, amounts, units, and
notes. A small dependency-free script adds/removes rows while preserving order.
The server independently requires 1–100 complete rows. All lines are required.
Instructions use one step per nonempty line. Source attribution is mandatory;
imported recipes require source references and usage notes, and public recipes
also require a usage note. Declared metadata does not verify publication rights.

Web amounts accept nonnegative decimal syntax with up to 19 integer digits and
6 decimal places, then domain validation requires a positive, whole-tick amount
that fits storage capacity. Servings additionally accept exact fractions like
3/2. Exponent strings, floats, zero denominators, unsupported units, and unrepresentable
precision are rejected. The calculation layer never silently rounds.

Editable quantities are displayed in canonical g/ml/each units using exact decimal
arithmetic; changing the display unit does not reinterpret legacy pantry labels.
Preview results retain exact rational representations where appropriate.

## Consistency and function responsibilities

create_recipe_router binds the database, templates, and server-selected owner.
Its setup gate inspects schema read-only and validates the registered profile.
exact_servings bounds untrusted web input before constructing exact fractions.
Form parsing preserves ingredient order; domain/repository services validate and
save parent and children atomically. The preview handler calls recipe_requirements
without saving recipe or pantry changes.

Signed form tokens bind action, recipe ID, owner, and revision. Altered, cross-action,
cross-record, missing, and pre-restart tokens fail validation. An edit/delete that
targets a newer revision returns HTTP 409 with a reload link; obsolete input is
never silently combined with a fresh revision token. Other invalid inputs return
HTTP 400 with an actionable form error. Deletion requires explicit confirmation.
Recipes referenced by saved plans cannot be deleted until removed from those
plans; the UI explains this conflict with HTTP 409.

Keys are ephemeral and per process, so forms currently assume one local worker.
These tokens are not a replacement for authentication or broader production
request-security controls. The actor remains server-selected after form parsing.

## Next step

The pantry-aware grocery preview is implemented at /groceries. It combines selected
recipe servings before subtracting reviewed stock, exposing unresolved inventory
without consumption. See GROCERY_PREVIEW.md. Saved weekly plans are also implemented
in version 4; see MEAL_PLANS.md. Store products/prices and nutrition remain later work.
