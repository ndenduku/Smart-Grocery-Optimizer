# Core workflow review and printable grocery checklist

Verified November 26, 2026: all 648 tests passed, including 10 new checklist/core
workflow checks. Existing Pydantic field-attribute warnings remain. No solver
imports or workloads were run; browser print/layout checks remain pending.

Current priority: finish and review the local greedy-planner experience. OR-Tools
integration and native-import investigation are deferred by user direction. Its
isolated environment remains installed and inactive; the application does not
import it or start solver jobs. No dependency or personal migration is needed
for this checklist change.

## Working flow

1. Add pantry items, then review their ingredient identity, preparation state and
   exact total contents under Ingredient review. Unmapped stock stays unresolved.
2. Create recipes with reviewed ingredients, explicit yields and serving amounts.
3. Create a weekly plan manually or generate a greedy proposal using explicit
   store/package/price choices and selected hard constraints. Review a feasible
   proposal, name it and confirm saving.
4. Open the saved plan's full grocery calculation or its new printable checklist.
   Stock is combined and subtracted once across all selected meals.
5. Choose a store and explicit packages to estimate spending. Ingredient shortfalls
   are distinct from whole-package purchases and priced totals.
6. After recipe changes, edit/review accepted versions before recalculating. After
   stock or serving edits, reload to calculate current shortfalls.

These advanced flows require an explicitly configured owner and schema version 8
for the complete planner. Ordinary checklist/manual plans require version 4.
The user's personal database has not been migrated automatically. Setup instructions
are in the README; personal migrations still require separate approval.

## New checklist behavior

`GET /meal-plans/{plan_id}/grocery-list` is read-only and owner-scoped. It reuses
the existing plan preview service in one database snapshot. The detailed preview
and checklist share `render_groceries`; `grocery_context` filters positive exact
tick shortfalls into `shopping_rows`. It does not calculate another allocation.

The page lists ingredient names, preparation states, quantities and units with
accessible label-wrapped checkboxes. Checkmarks are temporary on-page aids and
are not stored or sent to the server. Browser print styling hides navigation and
actions while retaining quantities and review warnings. Printing can use the
button or the browser's own menu. Browser headers/footers remain user-controlled.

Covered ingredients are omitted from purchase items. A complete covered plan
states that nothing needs adding. With unmapped stock or incompatible pantry
dimensions, the list is labelled draft, preserves review links, and never presents
an unknown shortfall as zero. Stale recipe revisions return a review conflict;
foreign or missing plans return 404. This page does not reserve inventory, check
off purchases permanently, choose products, freeze prices or record consumption.

## Verification and limits

Fresh-database verification on November 26, 2026: the new
`test_fresh_workflow.py` integration check passed independently. It initializes
an unseeded disposable version-8 database and explicitly registers a local owner,
then submits actual forms for categories, pantry entry, ingredient identity and
contents review, recipes, and a two-meal weekly plan. Two 150g meals share one
100g holding and produce one 200g checklist entry. Checklist GET preserves the
database bytes. A stock edit makes the list draft until explicit review; reviewing
300g then produces “Nothing to add.” Subprocess launches are prohibited and
OR-Tools is unavailable during the flow. No application defect was found.
Personal/demo databases were untouched and no server was started. This adds one
passing integration test to the previous 705-test baseline; the full suite was
not rerun for this test-only addition. Existing Pydantic warnings remain.

Repeat the focused check with:

```sh
.venv/bin/python -B -m unittest discover -s tests -p 'test_fresh_workflow.py' -v
```

```sh
.venv/bin/python -B -m unittest discover -s tests -p 'test_grocery_checklist.py' -v
.venv/bin/python -B -m unittest discover -s tests -v
```

Ten new HTTP checks cover shared stock, positive-only lists, stock coverage,
fractional servings, unresolved stock, dimension conflicts, stale recipes, owner
access, escaped names, recalculation after serving edits and legacy setup states.
The integrated greedy-preview → explicit confirmation/save → checklist → package
estimate test prohibits both solver import and subprocess launch. Its synthetic
food totals 300g, with 100g stock and 200g shortfall; the explicit 500g package is
priced at a synthetic $3.99. GET rendering is checked as byte-unchanged database
access. Tests create disposable databases only.

HTTP/rendering checks do not substitute for browser review. The user reported the
basic demo walkthrough working after the checklist/print/package/covered-plan
checks were requested. This is user-reported acceptance, not agent-observed visual
testing. Specific keyboard, narrow-screen and error-state checks remain open.
Product branding, grouped navigation and a database-independent getting-started
guide are now implemented; see [NAVIGATION_GUIDE.md](NAVIGATION_GUIDE.md). Visual
navigation accessibility review remains pending beyond that basic user walkthrough.

## Manual browser acceptance checklist — basic walkthrough user-accepted

Retain the detailed checklist below for any future review; not every individual
accessibility/error-state scenario has separately recorded browser evidence.

- On a disposable configured development database, follow the flow above using
  clearly labelled synthetic food, stock and prices.
- Confirm the saved-plan link opens the checklist and returns to the same plan
  and its store estimate.
- Check and uncheck items with keyboard and pointer; inspect focus visibility and
  readability on a narrow viewport. Checkmarks must trigger no save action.
- Inspect print preview: navigation/actions hidden, all ingredient quantities,
  preparation states, plan/week identification and draft warnings retained.
- Review a fully covered plan, unresolved stock and dimension-conflict states.
  None should imply that unknown quantities are covered.
- Change servings/stock, reload and confirm quantities change. Change a recipe and
  confirm the checklist blocks calculation until explicit plan review.

Pantry-edit feedback is now implemented: current mapping status, unresolved-item
notice and direct review links; see [PANTRY_REVIEW_FEEDBACK.md](PANTRY_REVIEW_FEEDBACK.md).
Review-required recovery links are now implemented for conflicting pantry stock
and stale plan package estimates; see [REVIEW_RECOVERY.md](REVIEW_RECOVERY.md).
Core empty-state guidance is now implemented; see [EMPTY_WORKFLOWS.md](EMPTY_WORKFLOWS.md).
Category creation/rename screens are implemented for fresh unseeded databases;
see [CATEGORIES.md](CATEGORIES.md). Next: remaining keyboard/mobile/error states
when a demo is explicitly restarted.
The demo server has been stopped at user request and its database retained.
Live data, authentication,
recommendations and scalable optimization remain later scope.

The explicit no-overwrite demo builder is now prepared and tested; see
[BROWSER_DEMO.md](BROWSER_DEMO.md) for exact initialization/launch commands and
expected browser results. The approved demo was created and launched on localhost
port 8001; guide/checklist HTTP checks passed. The user accepted the basic walkthrough,
then requested shutdown; process exit and a refused localhost connection confirm
the demo is stopped.
