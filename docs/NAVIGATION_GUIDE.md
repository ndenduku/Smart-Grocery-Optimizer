# Product navigation and getting-started guidance

Verified November 26, 2026: all 655 tests passed, including seven new navigation/
guide checks. Existing Pydantic field-attribute warnings remain. Personal data,
database schema and installed packages are unchanged; OR-Tools remains inactive.

The shared page header, HTML title and FastAPI application title now use
**Smart Grocery Optimizer**. Navigation groups tasks into Plan and shop, Food and
inventory, and Prices and preferences. Existing destinations remain reachable;
the root URL still redirects to `/pantry`. Exact active-page links use
`aria-current="page"`. A keyboard skip link targets the main content area.

## Guide responsibilities

`main.getting_started()` serves `GET /guide` without opening a database or launching
processes. It can therefore explain setup even when a database is missing or old.
It is guidance, not a dynamic readiness or health check. Opening it creates no
database, local owner, mappings, prices or records.

`templates/guide.html` follows pantry review → recipes → manual/greedy planning →
saved-plan checklist → explicit package estimates. It explains manual price/nutrition
sources, selected optional constraints, stale recipe review, non-reserved inventory
and the greedy planner's limitations. It does not imply a live provider connection.

The setup section explains schema prerequisites, registered local owner configuration
and where to find README instructions. All setup-required templates include the
same `setup_link.html` link to `/guide#setup`. Personal migrations and registration
remain explicit operations; these pages perform neither.

`templates/base.html` renders grouped links using a small macro; it does not hide
navigation behind a script-driven menu. CSS allows groups and links to wrap on
narrow viewports. The grocery checklist's existing print rule still hides the
shared header. Visual accessibility and print behavior require actual browser review.

## Verification and remaining work

```sh
.venv/bin/python -B -m unittest discover -s tests -p 'test_navigation_guide.py' -v
.venv/bin/python -B -m unittest discover -s tests -v
```

Seven new HTTP checks cover branding, grouped/current links, main-content targeting,
database-independent help, missing-database behavior, legacy setup links, configured
workflow link destinations, unchanged database bytes and preserved root/add-item
routes. Guide checks explicitly prohibit SQLite connections, solver imports and
process launches. Fixtures use disposable databases; no personal data is read.

The user reported the basic isolated-demo walkthrough working. Focus/skip-link
interaction and narrow-screen coverage remain unverified specifically. The demo
server was subsequently stopped at user request and its database retained.
Next: improve pantry-edit mapping-review feedback and remaining accessibility/error
states. OR-Tools stays inactive;
backend integration, live data and personal database migrations remain out of scope.
