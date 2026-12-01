# Saved weekly meal plans

Status: version-4 schema, models, owner-scoped services, pages, and plan grocery
previews implemented. All 200 tests passed on November 25, 2026, including 25
meal-plan checks. The meal-row script passes node --check. Browser interaction
and layout remain unverified. Personal database unchanged.

## Workflow and scope

Open /meal-plans with an approved version-4 database and the existing registered
SMART_GROCERY_OWNER_ID configuration. Create a plan, choose its Monday date, and
assign recipes/servings to meal rows. Reopen it to edit, review recipe changes,
preview groceries, or explicitly delete it.

The start date is a calendar choice, not a date inferred from the host timezone.
Each week has seven days and breakfast, lunch, dinner, and snack slots. Each
day/slot may hold one recipe, for 1–28 entries. Servings are exact positive rationals.
Multiple named plans may use the same week. Plans are independent projections
of shared local pantry stock, not competing reservations.

## Function purposes and storage

| Component | Purpose |
| --- | --- |
| MealPlanEntry | Day/slot, recipe ID, exact servings, accepted recipe revision |
| MealPlan | Immutable owned Monday-start week with unique, sorted slots |
| MealPlanRepository.create/update | Validate owner, recipe visibility/revisions, then commit parent and entries atomically |
| MealPlanRepository.get/list_owned | Read only the acting owner's plans |
| MealPlanRepository.delete | Delete an owned expected revision and entries, preserving recipes and inventory |
| MealPlanService.review | Read saved entries with currently permitted recipe details and identify review needs |
| MealPlanService.preview | Validate accepted revisions, then project groceries in the same snapshot |
| create_meal_plan_router | Expose local pages with server-selected actor and signed review context |

Version 4 adds meal_plans and meal_plan_entries plus owner/week and recipe indexes.
Historical migrations stay unchanged. Entries store positive integer serving
numerator/denominator pairs within SQLite capacity. Foreign keys protect owners
and recipes. Plan deletion cascades to entries; referenced recipe deletion is
restricted. The recipe page explains this conflict without naming other owners' plans.
Models and transactional services enforce nonempty valid entry collections;
direct SQL is not a substitute for domain validation.

## Recipe-change policy

Plans store references and accepted revision numbers, not historical recipe copies.
Any recipe update requires review, even if only metadata changed. Grocery preview
returns HTTP 409 until the owner reviews the current recipe versions and saves.
This avoids silently changing planned quantities or assumptions.

Edit forms sign the offered recipe IDs/revisions. A recipe changed after a form
loaded cannot be accepted by submitting that old form. Reload, review, and save
explicitly. Validation errors retain the original review context rather than
silently accepting fresh recipe revisions.

If a previously public recipe becomes private, its details/name are no longer
shown to the plan owner. The entry says "Recipe unavailable" and requires a
replacement or removal. There is no automatic copy, substitution, or access downgrade.

## Plan consistency, access, and groceries

Plans are private to their local owner. HTTP actors come from server configuration,
never browser owner fields. Missing/inaccessible plans both return HTTP 404.
Local namespaces are not authentication, and pantry remains a shared local dataset.

Writes use BEGIN IMMEDIATE. Updates/deletes require the expected plan revision;
stale writes return HTTP 409. Parent values, entries, revision, and update timestamp
commit or roll back together. Creation timestamps stay fixed. Signed forms bind
action, actor, plan ID/revision, and offered recipe revisions; delete needs confirmation.
Per-process keys assume one local worker, with reload required after restart.

GET /meal-plans/{id}/groceries reads plan, recipes, pantry mappings, and labels
inside one snapshot. Repeated recipes count as separate servings. Shared demand
combines before subtracting each pantry holding once, reusing GROCERY_PREVIEW.md
completeness/dimension rules and result markup. Concurrent recipe/pantry edits
cannot mix into an established snapshot; later reads see changes and may require review.

Saving/previewing never reserves, consumes, or purchases inventory. Reopening the
preview after edits recalculates current results. Durable shopping lists, prices,
nutrition targets, automatic planning, and meal-history tracking remain deferred.

## Setup and next step

Version-3 databases show plan setup while recipe/pantry features remain available.
Version 4 and owner data still require separate approval and the backup/rehearsal
workflow in MIGRATIONS.md. Requests never upgrade databases automatically.

Store/product and package-size models with timestamped price provenance are now
implemented, along with version-5 catalog persistence; see PRODUCT_PRICING.md
and CATALOG_STORAGE.md. Manual catalog/selection UI is now connected to saved-plan
estimates while preserving accepted-recipe checks; see CATALOG_SHOPPING_UI.md.
Version-6 reviewed nutrition evidence now supports recipe and saved-plan nutrition
previews. `/meal-plans/{id}/nutrition` enforces the same accepted-recipe revision
policy, aggregates scheduled food by meal/day/plan, and preserves missing values.
See [PLAN_NUTRITION.md](PLAN_NUTRITION.md). No live pricing access is assumed.
