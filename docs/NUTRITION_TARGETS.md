# Nutrition target and comparison design

Status: pure models and comparison functions implemented in nutrition_targets.py
on November 25, 2026. All 380 tests passed, including 22 pure target checks with
SQLite connections blocked and 29 storage/service/UI checks. Version 7 persistence,
forms, and application-service comparisons are implemented; see
[TARGET_STORAGE_UI.md](TARGET_STORAGE_UI.md). No dietary values, default ranges,
or recommendations are supplied.

## Scope and ownership

A target set belongs to one existing local owner namespace, using the same
server-configured actor and owner-only access rules as saved plans. Missing and
foreign sets must look equally absent. Browser-supplied owner IDs cannot select
another owner. Local namespaces are not authentication.

Each named set has exactly one period: `daily` or `weekly`. Daily bounds apply
independently to each calendar day of the selected Monday-start plan; weekly
bounds apply to all scheduled food in that saved week. Periods are never converted
implicitly: no multiplying by seven, averaging across planned days, prorating for
empty days, or comparing a weekly sum to daily bounds. A user can create separate
sets for each period. Per-day overrides and meal-specific targets are deferred.

The quantity basis is **all scheduled food at the plan's saved serving amounts**.
This must appear beside target entry and comparison results. Existing plans do
not allocate portions to people, so targets cannot be described as per-person
goals. No household count, allocation, or intake is inferred. Users enter bounds
appropriate to the food they have chosen to plan. Per-person targets require an
explicit allocation model before they can be supported.

The owner explicitly selects a set for a comparison. Creating or editing a set
does not activate it automatically, attach it to every plan, or rewrite a plan.
No target is selected by default. The first comparison workflow is a read-only
preview; attaching a durable accepted target revision to a plan is deferred.

## Implemented exact domain models

| Component | Purpose |
| --- | --- |
| NutrientTarget | One supported nutrient with an optional lower and/or upper bound |
| NutritionTargetSet | Immutable ID, owner, name, period, and unique nutrient targets |
| NutrientComparison | Retain nutrient, bounds, known subtotal, complete total, missing IDs, and status |
| compare_nutrition_summary | Compare an existing NutritionSummary with targets for one matching scope |
| compare_plan_nutrition | Apply daily or weekly targets to an accepted plan nutrition snapshot |
| NutritionComparison | Immutable results for all supported nutrients in one explicit period |
| DayTargetComparison | Associate a calendar day index with that day's comparison |
| PlanTargetComparison | Retain plan ID/revision, selected target set, daily or weekly results, and unplanned days |

Use the existing nutrient keys and units: energy in kcal; protein, carbohydrate,
fat, and fiber in grams. Accept exact nonnegative integers, decimal strings,
Decimal, or Fraction; reject bool, float, nonfinite, and negative values. Normalize
to Fraction with the same exact arithmetic policy as the existing nutrition code.
Persistence, when introduced, must validate signed 64-bit numerator/denominator
capacity separately rather than rounding a value to make it fit.

Bounds are inclusive. A target must have at least one bound; when both exist,
lower must not exceed upper. Zero is a valid explicit bound, including upper zero.
Equal bounds define an exact requested amount. Blank means no bound, never zero.
An omitted nutrient has no target. Reject unsupported keys, duplicate nutrient
targets, empty sets, invalid periods, blank names/IDs, and mutable target lists.
Units are fixed by nutrient identity rather than accepted as arbitrary labels.

No tolerance is inferred, no percentage default is added, and no bound is relaxed.
A user wanting a range enters both endpoints. Editing targets remains distinct
from dietary restrictions, allergens, medical guidance, or solver constraints.

## Comparison rules

Compare each supported nutrient independently, in the existing stable nutrient
order. Use exact values for classification; display rounding must never change a
boundary decision. The comparison caller must supply the matching period and
whether food is scheduled for that scope. An empty contribution collection alone
cannot establish that a person had zero intake.

Apply these rules in order:

| Condition | Status | Meaning |
| --- | --- | --- |
| No target for the nutrient | `no_target` | There is no requested comparison for this nutrient |
| Target exists, but no food is scheduled in the scope | `no_scheduled_food` | No intake or target-compliance result is assigned |
| Target exists and required nutrient coverage is missing | `incomplete_data` | Full total is unknown; known subtotal is not substituted |
| Complete total is less than the lower bound | `below_minimum` | Planned food is below the entered lower bound |
| Complete total is greater than the upper bound | `above_maximum` | Planned food exceeds the entered upper bound |
| Complete total satisfies every supplied bound | `within_bounds` | Planned food matches the entered bounds |

No overall success flag should hide independent missing nutrient results.
Unconfigured nutrients do not become zero targets. A complete energy total can
be compared even if protein is incomplete. Retain missing ingredient IDs and
known subtotals with incomplete results; do not fabricate deficits, surpluses,
percentages, or a complete total. Even a known subtotal above an upper bound
remains `incomplete_data` in this initial, conservative classification policy.

For complete results, an exact below-minimum gap is `lower - total`; an exact
above-maximum excess is `total - upper`. Within bounds has zero gap/excess.
No-target, no-schedule, and incomplete results have no gap/excess value. Percentage
progress is deferred, avoiding both ambiguous two-bound denominators and division
by zero for explicit zero targets.

Daily comparisons return seven ordered day results. Days absent from the current
snapshot's scheduled-day collection get `no_scheduled_food` for configured
nutrients, not an empty NutritionSummary interpreted as a known zero meal.
Weekly comparisons use the snapshot's all-planned-food summary once. Missing days
remain visible context, but are not added as zero intake, imputed, or used to
rescale weekly bounds. A within-bounds weekly result describes scheduled food
only; it does not assert that all food for the week has been planned or consumed.

Synthetic arithmetic examples, not dietary suggestions:

| Bounds | Complete total / coverage | Result |
| --- | --- | --- |
| Lower 10, upper 20 | 10 or 20 | within_bounds (inclusive) |
| Lower 10 | 9 | below_minimum, gap 1 |
| Upper 20 | 21 | above_maximum, excess 1 |
| Upper 0 | Explicit known zero | within_bounds |
| Lower 10 | Known subtotal 12, total unknown | incomplete_data |
| Upper 20 | Known subtotal 21, total unknown | incomplete_data |
| Lower 10 | Day has no scheduled food | no_scheduled_food |
| No target | Any coverage | no_target |

## Application service and storage/UI boundaries

The existing plan revision check remains the first prerequisite. A changed or
unavailable recipe blocks comparison until explicit plan review; a target must
never bypass that check. Reuse the accepted nutrition snapshot instead of
recomputing nutrition from grocery shortfalls or pantry quantities.

The pure domain layer takes explicit targets plus an existing snapshot and performs
no I/O. `compare_nutrition_summary(summary, targets, period=..., has_scheduled_food=...)`
requires a matching period and an explicit boolean schedule flag. Scheduled food
needs a nonempty summary. An unscheduled scope accepts None or an empty summary,
but exposes no numeric intake. Deficit/excess fields are exact fractions when
complete; they are None when comparison is unavailable.

`compare_plan_nutrition(snapshot, targets)` accepts the existing
MealPlanNutritionSnapshot, rejects changed/unavailable recipe reviews and mismatched
plan/target owner IDs, and checks unique valid scheduled days and matching unplanned
days. It returns seven ordered daily results or one weekly result. It does not
reread recipes, pantry, sources, or profiles. Snapshots are trusted outputs of the
existing preview service; this function does not authenticate a caller or establish
that manually fabricated inputs were authorized. Database access and actor
authorization are enforced by TargetComparisonService before calling this function.

Result collections and target collections are tuples in frozen dataclasses;
target keys use the existing stable nutrient order. Numeric normalization reuses
the public NutrientValues model. No SQL capacity limit is imposed by pure
arithmetic; TargetRepository applies its own exact storage checks.

The persistence layer uses owner-scoped named sets, exact bound pairs, a revision
for optimistic writes, and created/updated timestamps. It validates the full set
before an atomic write. Editing/deleting requires the current revision, and signed
local forms bind owner, action, set ID/revision, and original period. Missing and
foreign records look equally absent. Requests never register owners or migrate
databases. Version 7 implements this additive schema and has been
verified on disposable databases only; the personal database remains unchanged.

TargetComparisonService reads the selected owned target set and accepted
plan nutrition within one database snapshot. Results return plan revision, target-set
ID/revision/period, and evidence cutoff for traceability. Opening an old comparison
URL may produce new current results and must identify the revisions used; this
design does not promise historical target or recipe reconstruction. Full target
audit history and plan-pinned target revisions are separate future work.

The forms start blank, label all values as user entered, show the period
and full-planned-food quantity basis, and offer explicit set selection. They preserve
edit validation input and explain incomplete/no-schedule results without health
ratings or claims of nutritional adequacy. Preferences, dietary exclusions, and
automatic planner enforcement remain separate features.

## Acceptance checks for implementation

Pure checks should cover inclusive boundaries, exact fractional/decimal inputs,
lower-only and upper-only ranges, equal bounds, explicit zero, missing bounds,
duplicate/unknown nutrients, invalid period/type/value combinations, and immutable
collections. Cover independent coverage, missing versus zero, incomplete subtotals
above bounds, no-schedule versus zero contribution, and absent targets.

Plan checks should cover all seven daily results, sparse weeks, weekly scope
without implicit scaling, repeated/fractional meal servings, unchanged accepted
recipe guards, and no pantry subtraction. New pure tests must not open any database.
Service/HTTP tests use disposable workspace databases for owner scopes,
stale writes, snapshot consistency, signed forms, and read-only setup behavior.

Verification command:

```sh
.venv/bin/python -B -m unittest discover -s tests -v
```

All 380 tests passed. The 22 pure target tests use in-memory synthetic domain fixtures
with sqlite3.connect patched to fail. They cover numeric/type validation, exact
inclusive bounds, immutability, independent missing coverage, zero versus unknown,
subtotals above bounds, scope mismatch, no-schedule results, decimal context
independence, sparse weekly/daily scopes, repeated fractional servings, owner
agreement, accepted recipe-review guards, and unchanged input snapshots.
Existing integration tests continue to use disposable workspace databases.

Target storage/forms and shared-snapshot comparisons are now implemented; see
TARGET_STORAGE_UI.md for workflow and verification. Next: design explicit dietary
preferences and ingredient exclusions before building planner constraints.
Personal migration, dependencies, and external operations retain separate approvals.
