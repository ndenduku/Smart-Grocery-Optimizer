# Everyday app and shopping-store selection

The everyday app uses a new `grocery-app.db` with owner `local`. It is separate
from the synthetic `browser-demo.db` and the original personal `pantry.db`.
Neither existing database is erased or migrated to obtain this setup.

## Launch and select a store

From the project root, after the explicit starter initialization described below:

```sh
.venv/bin/python -B run_local.py
```

Open <http://127.0.0.1:8000/stores>. Choose **Walmart — Mountain View, California**
and click **Shop at this store**. This is the only supported external-data option
on the selection page. The header shows the default store and a Change store link.
The launcher only selects this database/profile in the server process; it does
not initialize data, change global settings, install packages or start a solver.
It uses one localhost server process without a reload watcher. Stop it with Ctrl+C.

The browser preference lasts up to one year and is scoped to the database path
and configured local owner. It survives restarts but is not authentication or an
authorization token. Only the supported store is accepted from the cookie.
Selecting a store explicitly registers the fixed catalog if missing; ordinary
page GETs never do so. Forged IDs and conflicting source-store metadata are rejected.
The cookie is HttpOnly/SameSite Strict and marked Secure when served over HTTPS.

Planner and shopping estimates default to this selected location. An explicit
existing store parameter still takes precedence for compatibility with manual
catalogs; selection does not change a previously saved plan or choose packages.
The everyday starter has only the Mountain View store. Older demo/manual catalogs
are retained in their separate databases, not offered as supported source options.

## Starter contents

The initial real recipe selection is:

- Kenyan chapati
- Coconut rice
- Cachapas
- Miso soup
- Pizza margherita

They are private, attributed UniTools adaptations with exact declared ingredient
quantities, preparation states, source instructions and serving yields. Definitions
are reviewable in `data/unitools/starter_reviews.json`. Identical *explicitly
curated* names/preparation states share an identity; source IDs are never used to
merge unrelated foods. For example, plain flour and type 00 flour remain separate.

Salt/sugar/miso/wakame masses are explicit starter recipe choices replacing source
spoon measures, not density claims. Oil uses a declared 15 ml metric tablespoon.
Recipes use proportional scaling. Validate the adaptations against the ingredients
and cooking method you actually use. Provenance identifies project-curated setup;
it does not falsely claim that the end user personally reviewed these lines.

Original source macros remain available through each recipe's source link. They
are reference estimates for the source recipe, not nutrition validation for the
adaptations or ingredient-derived planner inputs. Fiber and missing nutrition
stay unknown. See RECIPE_LIBRARY.md for the existing nutrition boundary.

The starter contains one owner, the Mountain View store, canonical ingredients,
five recipes and five pantry categories. It deliberately contains **no pantry
holdings, products, price observations, meal plans, nutrition observations or
invented cost totals**. Add your actual stock and review real observed packages
and prices. An ingredient checklist works before those prices exist; a complete
priced estimate may remain unavailable until the required evidence is entered.

## Explicit one-time initialization

```sh
.venv/bin/python -B starter_data.py --database grocery-app.db
```

The builder creates the latest schema in an owned temporary workspace directory,
populates and validates it, then publishes via a no-overwrite hard link. Any seed
failure cleans up only its staging data. Existing files, symlinks and protected
personal/demo targets are refused. It imports no normal `database` module, uses
no network, and starts no server. Do not rerun it to update an existing database;
normal edits preserve user changes. Future upgrades need their own reviewed path.

## Verification

All 753 tests passed on November 29, 2026. The authorized `grocery-app.db` was
then created in this workspace, with schema status version 8 and no pending
migrations. The everyday server was started on localhost port 8000 for user
review. Real HTTP checks found one store option and all five starter recipe names,
with no DEMO values on either page. No paid services or packages were added.

Ten new checks cover one-option selection, read-only GET, selection persistence,
planner/shopping defaults, explicit overrides, forged IDs/tokens, setup gates,
conflicting locations, safe creation/no-overwrite and failure cleanup. All five
recipes combine into a complete exact grocery calculation without incompatible
measurement dimensions. Tests create/delete only their own disposable files.

The new selection page and real-data workflow still need browser review.
