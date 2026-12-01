# Recovery from grocery and plan review states

Verified November 26, 2026: all 684 tests passed, including 10 new recovery checks.
Existing Pydantic field-attribute warnings remain. Personal/demo data, schema and
dependencies are unchanged; no demo server or OR-Tools workload was started.

Grocery previews, printable checklists and package estimates now provide direct
review links for mapped pantry holdings whose measurement dimensions conflict
with requested recipe quantities. Unknown shortfalls and incomplete estimates
retain their existing meaning; a link does not resolve or convert a quantity.

## Function responsibilities

`GroceryPreviewService.preview()` calculates requirements as before. If it finds
dimension conflicts, it also reads the affected mapped holdings within the same
authorized database transaction. Frozen `PantryReviewItem` records carry ingredient
IDs and pantry snapshots in `GrocerySnapshot.review_items`. Only mismatched
dimensions for demanded ingredients are included, not compatible or unrelated stock.
The normal non-conflicting path performs no additional recovery metadata query.

`pantry_review_items()` groups these records without another database read.
`grocery_context()` and the shopping route attach them to affected display rows.
The shared `pantry_recovery_links.html` renders escaped item-specific review links
and instructions to confirm compatible contents, return and recalculate. If a
snapshot has no specific recovery metadata, the template offers ingredient-review
navigation rather than guessing a pantry ID.

Unmapped holdings already had explicit review links and remain unresolved. Recovery
does not automatically review them or change inventory. Printed draft warnings
and unknown shortfall text remain visible; known subtotals never become complete
shopping totals merely because recovery is available.

## Stale plans and access checks

Owned plan details distinguish changed recipes from unavailable recipes and offer
plan-entry review links. Unavailable recipe names remain hidden. The user must
review revisions or choose replacement meals and explicitly save before calculations
resume. No stale checklist is rendered.

The package-estimate route now includes an owned-plan edit/back action on the
existing recipe-review conflict response. Its recovery ID is supplied only after
the service verified plan ownership and raised the specific changed-recipe error.
Missing/foreign IDs retain generic 404 responses without exposing plan recovery
targets or pantry links. Existing nutrition/target/dietary review recovery routes
are unchanged.

No authorization rules, schema, recipe revisions, money/quantity arithmetic,
inventory mutation behavior or planner policy changed. The demo server stays
stopped and OR-Tools remains inactive. Visual browser inspection of the new links
is pending; prior user acceptance applies to the earlier demo version.

## Verification

```sh
.venv/bin/python -B -m unittest discover -s tests -p 'test_review_recovery.py' -v
.venv/bin/python -B -m unittest discover -s tests -v
```

Ten new checks cover live review destinations across grocery views, unknown
package totals, filtering to affected holdings, real HTTP re-review, stale-plan
edit destinations, blocked stale checklists, owner/privacy boundaries, escaped
holding names, withdrawn-public recipe privacy and concurrent mapping edits.
The concurrent test confirms that labels/links retain the same snapshot as the
calculation, then checks the new unresolved state after reload. GET workflows
preserve database bytes. All fixtures use disposable databases.

Empty-state guidance is now implemented; see [EMPTY_WORKFLOWS.md](EMPTY_WORKFLOWS.md).
Next: category creation/rename screens for fresh unseeded databases, preserving
existing setup gates and explicit user choices.
