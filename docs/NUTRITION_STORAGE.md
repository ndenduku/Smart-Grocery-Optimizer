# Reviewed nutrition storage and manual pages

Implemented and checked on November 25, 2026: all 329 tests passed, including
21 nutrition storage and 15 saved-plan nutrition checks. No personal database was opened or migrated.
Test nutrient values are synthetic, not factual food data. Browser usability has
not been checked; HTTP forms and rendered content were exercised in-process.

## Responsibilities

| Component | Purpose |
| --- | --- |
| Migration 6 | Add nutrition evidence and source-review history without rewriting existing records |
| NutritionRepository.append_observation | Validate canonical preparation and persist exact fractions/unknowns plus actual storage time |
| history | List ingredient evidence without choosing a preferred source |
| snapshot | Capture ingredient name, preparation, and accepted review revision |
| review | Explicitly accept one compatible source in a write transaction, rejecting stale snapshots |
| select | Read the accepted review known at a specified time and retain rejection/audit details |
| RecipeNutritionService.preview | Read permitted recipe, canonical ingredients, and accepted sources in one transaction |
| create_nutrition_router | Provide signed manual forms and read-only recipe totals with an injected server clock |

The recipe repository's `get` method now accepts an optional caller-owned active
transaction so recipe contents and evidence cannot come from different snapshots.

## Evidence and review history

Each observation has canonical ingredient ID, positive quantity basis, exact
preparation state, five independent nutrients, source/reference/version, mapping
note, source observation time, recording time, and actual local storage time.
Fractions use integer numerator/denominator pairs within SQLite signed 64-bit
capacity; missing nutrients use two NULLs. Explicit zero remains a known zero.
Correction means appending another observation. Update, delete, and duplicate-ID
replacement are rejected by database triggers.

Source acceptance is separate and append-only. A review captures the ingredient
name/preparation, expected review revision, selected observation, note, and server
review time. A stale form produces a conflict rather than overwriting another
review. New observations never select themselves. Review times cannot move
backwards within an ingredient's review history. Same-time reviews use revision
order, not arbitrary source ID or nutrient values.

As-of reads exclude reviews after the cutoff. Review acceptance requires source
observation, recording, and actual storage times to be available at the server's
review time. Changed current ingredient name/preparation invalidates the selection
until reviewed again; the repository never revives an older source automatically.
Ingredient descriptions are not versioned, so this is conservative evidence
eligibility, not a complete historical reconstruction of ingredient edits.
No universal age limit or composition-accuracy guarantee is implied.

## Manual workflow

The existing database must be explicitly upgraded to version 6 and a registered
local owner configured with `SMART_GROCERY_OWNER_ID`. See README.md and MIGRATIONS.md.
These actions require separate approval for the personal database. Requests never
migrate or create owners; incomplete setup returns HTTP 503.

1. Open `/nutrition` and select an existing canonical ingredient.
2. Enter an amount/unit, exact preparation, source values, reference, mapping note,
   source timestamp with offset, and optional source version. Blank nutrients mean
   unknown; enter zero only when the source explicitly reports zero.
3. Confirm and append the observation. Recording/storage times come from the server.
4. Review the history, explicitly select an observation, provide a selection note,
   and confirm acceptance. Saving evidence alone has no effect on recipe totals.
5. Use the nutrition link on a recipe, or `/recipes/{id}/nutrition`. Requested
   servings accept exact decimal or positive fraction input. The preview separates
   known subtotals, complete totals, per-serving totals, and missing ingredient
   coverage, with source/preparation/basis and audit timestamps.

Forms bind action, ingredient/review snapshot, record identity, and configured
owner using the existing process-local signing pattern. Restarting invalidates
open forms. Local owner namespaces are not authentication. Nutrition evidence is
shared within this local database; private recipe visibility remains enforced.
Do not expose this local workflow as an authenticated shared deployment.

## Limits and verification

The composition layer introduces no provider, imported food dataset, density/cooking
conversion, inferred dietary target, allergen inference, or recommendation. A selected source with the
wrong quantity dimension remains unresolved during calculation. Unknown values
never become zero or complete totals. No recipe or pantry quantities are changed.

Tests cover exact fraction/NULL/zero roundtrips, explicit selection, correction
history, integer limits, immutable triggers including REPLACE, stale review and
ingredient changes, future/backdated storage eligibility, clock ordering, recipe
access, incompatible dimensions, concurrent review snapshots, signed HTTP forms,
fractional servings, setup without migration, upgrade preservation and rollback.

Run from the project root:

```sh
.venv/bin/python -B -m unittest discover -s tests -v
```

Saved-plan aggregation now retains accepted-recipe revision checks and per-nutrient
missing coverage; see [PLAN_NUTRITION.md](PLAN_NUTRITION.md). Explicit user-entered
targets now have their own comparison models, version-7 storage, and manual pages;
see [TARGET_STORAGE_UI.md](TARGET_STORAGE_UI.md).
