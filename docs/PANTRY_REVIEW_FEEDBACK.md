# Pantry mapping review feedback

Verified November 26, 2026: all 674 tests passed, including 11 new feedback and
snapshot checks. Existing Pydantic field-attribute warnings remain. No demo server,
OR-Tools workload, dependency install or personal database change was performed.

Pantry rows now show their current ingredient-mapping status on databases with
the mapping schema. **Reviewed** means a mapping exists, including a reviewed
zero quantity. **Needs review** means no mapping exists. Neither label certifies
compatibility with every recipe's measurement dimension.

The list includes a count and explanation for unresolved rows, plus a direct
review link for each item. Distinct accessible link names include the escaped item
name. An edit-form note explains that changes to name, quantity or unit clear a
previous mapping; price-only and category-only changes preserve it.

## Responsibilities and unchanged behavior

`database.pantry_overview()` reads pantry rows and mapping presence in one explicit
read transaction. The optional mapping-table check preserves the legacy schema:
no mapping table returns `None`, not an empty set implying supported review state.
The page then offers setup guidance and retains the original table layout.

`main.pantry()` builds the unresolved count from that same snapshot. The template
renders current database state after a save redirect or later reload. There is no
query-string success message, cached per-browser review state or automatic review.

The existing version-2 invalidation trigger remains unchanged. Pantry saves,
validation, category/price behavior, stock projections and redirect URLs are also
unchanged. Invalid forms do not discard mappings. Equivalent numeric quantities
stored as the same existing value do not invalidate them. Explicit re-review
restores the mapping and removes the unresolved notice on reload.

No migration, dependency, schema checksum or personal-data change was introduced.
The saved demo server remains stopped, and no OR-Tools probes run for this work.
The overview is mapping presence feedback, not a complete schema health check.

## Verification

```sh
.venv/bin/python -B -m unittest discover -s tests -p 'test_pantry_review_feedback.py' -v
.venv/bin/python -B -m unittest discover -s tests -v
```

Eleven new checks cover read-only overview/edit GETs; name/quantity/unit changes;
price/category/equivalent-quantity preservation; invalid input; actual HTTP
re-review; zero quantities; empty layouts; escaped accessible names; legacy reads
and writes; and a concurrent update between row/status reads under WAL. Tests
use disposable databases and never start a demo or solver.

Browser rendering is exercised through ASGI; the new feedback has not been
visually inspected in a restarted demo. Existing user-accepted browser results
apply to the preceding demo version. Review-required grocery/plan recovery is now
implemented; see [REVIEW_RECOVERY.md](REVIEW_RECOVERY.md). Explicit unknown values
and existing access checks are preserved. Next: core empty-state guidance.
