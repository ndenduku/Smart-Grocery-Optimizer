# Stored nutrition targets and plan comparisons

Implemented November 25, 2026. All 380 tests passed, including 29 new storage,
service, migration, and HTTP workflow checks. Databases used for verification were
disposable files inside the workspace. The personal database is unchanged. Browser
layout and interaction have not been checked; forms and rendering were exercised
through the real ASGI application in-process.

## Workflow and setup

Version 7 adds `nutrition_target_sets` and `nutrition_target_bounds`. It does not
seed target values, activate sets, or change existing plans, pantry, or evidence.
Use the explicit migration workflow in [MIGRATIONS.md](MIGRATIONS.md) only after
separate personal-database approval. Ordinary requests never migrate or register
owners. The existing registered `SMART_GROCERY_OWNER_ID` is required.

Open `/nutrition-targets` to manage your own sets. Creation starts with blank
values and no selected period. Enter a name, explicitly select daily or weekly,
and supply at least one nutrient bound. Both blank omits a nutrient; zero is an
explicit bound. Bounds are inclusive and accept bounded exact decimal or fraction
input. Forms also round-trip existing fractions such as `1/3` without rounding.
The repository rejects fractions exceeding SQLite signed 64-bit storage capacity.

Targets apply to all scheduled food at saved serving amounts. No per-person
allocation or dietary recommendation is inferred. The user confirms this basis
before saving. Creating or editing a set does not attach it to any plan.

From a saved plan, choose **Compare user-entered nutrition targets**, or visit
`/meal-plans/{id}/targets`. Explicitly select a target set before results appear.
Daily sets yield seven day results; unplanned days receive no numeric intake.
Weekly sets compare all scheduled food once, without multiplying daily targets or
prorating sparse weeks. Each nutrient shows bounds, known subtotal, full total,
status, exact deficit/excess where available, and missing ingredient coverage.
The existing nutrition-preview link gives meal/source details.

Deleting requires explicit confirmation and the current revision. It removes the
set and its bounds, preserving plans and nutrition observations. A comparison URL
referring to a deleted set returns 404. Results are current read-only projections;
target sets/revisions are not pinned to plans and no comparison history is saved.

## Responsibilities

| Component | Purpose |
| --- | --- |
| Migration 7 | Add owner-linked target parents and exact normalized bound rows |
| StoredTargetSet | Return domain values, revision, creation and update times |
| TargetRepository.create | Validate owner/capacity, then save the entire set atomically |
| get/list_owned | Read only the actor's sets, optionally in an existing read transaction |
| update | Require expected revision and replace parent/children atomically |
| delete | Require expected revision and delete only the actor's set |
| TargetComparisonService.preview | Read an explicitly selected owned set and accepted plan nutrition in one transaction |
| TargetComparisonSnapshot | Retain nutrition/source snapshot, stored target revision, comparison results, and evidence cutoff |
| bound_input | Parse bounded exact decimals/fractions while preserving blank versus zero |
| create_target_router | Provide signed local CRUD forms and explicit read-only comparisons |

`MealPlanNutritionService.preview` now accepts an optional caller-owned active
transaction. Its calculations and accepted-recipe checks are unchanged. The target
comparison service establishes the read snapshot while reading the owned target
set, then includes plan, recipes, ingredient descriptions, and source reviews in
that same transaction. A concurrent correction cannot mix with older targets.

## Ownership, revisions, and constraints

The actor comes from server configuration; browser owner fields are ignored.
Missing and foreign target records look equally absent. The comparison service
separately enforces ownership of both the target set and the plan. Local owner
namespaces are not authentication; no shared authenticated deployment is implied.

Writes use BEGIN IMMEDIATE. Updates/deletions reject stale revisions; successful
updates increment the revision and preserve creation time. The server clock sets
UTC timestamps and updates cannot move backwards. Parent and bound writes roll
back together, including failures after old child rows have been removed.

Bounds store exact numerator/denominator pairs; absent bounds use two NULLs.
Foreign keys, fixed nutrient/period enums, valid integer pairs, and unique nutrient
rows are enforced by SQL. Full-set nonemptiness and exact lower<=upper validation
are enforced by the domain/repository rather than unsafe cross-multiplication in
SQLite. Use repository writes; direct SQL is not the domain-validation boundary.

Forms are signed for action, configured owner, record identity, expected revision,
and original period. Edit validation/conflict pages preserve submitted values and
their original signed revision. Period changes are explicit editable values and
still require the expected revision. Delete conflict pages show the current set
and require renewed confirmation. Process restart invalidates open forms; these
keys use the existing single-local-worker pattern.

Changed or unavailable recipes block comparisons with 409 and a review link,
without exposing private recipe details. Results identify plan revision, target
ID/revision/period, and evidence cutoff. They retain the pure comparison policy in
[NUTRITION_TARGETS.md](NUTRITION_TARGETS.md): incomplete data never becomes a known
total or fabricated deficit; unscheduled days never become zero intake. Pantry
availability is not subtracted, and comparisons perform no writes.

## Verification and remaining scope

```sh
.venv/bin/python -B -m unittest discover -s tests -v
```

New checks cover exact fraction/NULL/zero storage, owner scopes and no transfer,
optimistic updates/deletes, replacement children and rollback, integer capacity,
duplicate IDs, foreign keys/SQL constraints, clock ordering, shared reads, explicit
comparison selection, accepted recipe guards, concurrent target/source edits,
signed form contexts, replay, stale input preservation, actor overrides, HTML
escaping, daily missing/unscheduled results, read-only comparisons/setup, and
v6-to-v7 preservation and failed-upgrade rollback.

No provider, automatic target values, dietary restrictions, solver enforcement,
recommendations, authentication, or deployment was introduced. Full target audit
history and plan-pinned target revisions remain future work. Explicit dietary
preferences, exclusions, and coverage review are described in
[DIETARY_PREFERENCES.md](DIETARY_PREFERENCES.md). Version 8 profile/review storage
and explicit assessment pages are now implemented; see
[DIETARY_STORAGE_UI.md](DIETARY_STORAGE_UI.md). The latest suite passes 429 tests.
Automatic planning and planner enforcement remain future work.
