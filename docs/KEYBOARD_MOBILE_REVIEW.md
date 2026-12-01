# Keyboard and narrow-screen review

Redesign review, November 26, 2026: the user reviewed the new frontend and reported
everything looks good. The demo was stopped cleanly afterward. This is acceptance
of the reviewed experience, not evidence of comprehensive accessibility testing.

Source review and local checks completed November 26, 2026. This is partial
verification, not browser accessibility acceptance.

User-reported browser review on November 26, 2026: keyboard focus, narrow layout,
and print preview all worked as expected. The demo was then stopped cleanly;
its process exited and a localhost check failed to connect. Its data is preserved.
This accepts the three basic checks, not a screen-reader audit or every viewport,
zoom level, dynamic-row interaction, or error scenario listed below.

The shared layout already includes a skip link targeting a focusable main
landmark, visible keyboard focus, and navigation that wraps without JavaScript.
Pantry, category and report table containers now have keyboard focus and named
region semantics so users can reach their horizontal scrolling areas. Table
semantics remain intact. The follow-up source audit extends these named,
focusable scrolling containers to recipe/plan lists, ingredient review,
grocery calculations, shopping estimates, price history, planner proposal and
confirmation tables, and nutrition/target comparisons. Recipe nutrition now has
an overflow container instead of a bare wide table.

Narrow screens use smaller page/table spacing and allow pantry action controls
to wrap. Long headings, labels and explanatory text wrap within the viewport;
fieldsets can shrink around their existing wrapping controls.

Removing a recipe ingredient or meal now moves focus to the next surviving row,
or the previous row when removing the last one. Clearing the only row retains
focus there. Adding rows retains the existing focus on the added row. The server
continues to validate submitted rows independently.

Verification: both row scripts passed `node --check`; all seven navigation/help
HTTP checks passed against disposable databases. Existing Pydantic warnings
remain. No new browser dependencies were installed, demo launched, personal data
changed, or solver run.

Pending browser review: at 320px and 200% zoom, check page versus table overflow,
focus visibility, Tab/Shift+Tab order, skip-link behavior, arrow-key table scrolling,
and row add/remove focus. Submit invalid forms and check that errors are easy to
find with a screen reader; existing alert markup alone does not prove this.
Review remaining workflow tables and touch targets. The demo remains stopped;
a browser walkthrough requires an explicitly restarted demo.

Follow-up verification: 135 UI tests and 10 grocery-checklist tests passed with
disposable databases. Print source retains plan identification, ingredient
quantities and draft warnings while hiding navigation and screen-only actions.
No browser automation tool is available in this session, so actual print preview,
screen-reader behavior and mobile layout remain unverified. No browser packages
were installed and no demo was restarted.
