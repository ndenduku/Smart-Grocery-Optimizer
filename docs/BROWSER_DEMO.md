# Isolated browser review demo

Verified November 26, 2026: the full suite passed 663 tests. All eight focused demo
tests passed again after a final invalid-target guard. Existing Pydantic warnings
remain. No persistent browser demo, server or solver workload was created by tests.

`browser_demo.py` prepares clearly labelled synthetic data for manual browser
review. After explicit approval, `browser-demo.db` was created and the separate
local server started on port 8001. The guide and demo rice checklist returned
HTTP 200 over localhost. The user subsequently reported the demo walkthrough
working. At the user's request, the server was shut down cleanly and a real
localhost check confirmed port 8001 no longer responds. The database is retained;
no demo server is left running. No server is started by the builder itself;
OR-Tools remains inactive.

User-reported acceptance covers the basic walkthrough after checks were requested
for checklist quantities/checkmarks/printing, estimated package cost and the
pantry-covered plan. This is not an independent browser audit. Specific keyboard,
narrow-screen and error-state coverage remains unverified unless reported separately.

Follow-up review on November 26, 2026: the demo was restarted, `/guide` returned
HTTP 200, and the user reported keyboard focus, narrow layout and print preview
all working. The server was stopped afterward (process exited cleanly; localhost
no longer connected). No demo data was reset. Detailed screen-reader and error
scenarios remain outside that report.

## Approved initialization and launch commands

Executed from the project root after approving creation of the new demo file:

```sh
.venv/bin/python -B browser_demo.py --database browser-demo.db
```

Affected persistent file: `browser-demo.db` in this project, already excluded by
the database patterns in `.gitignore`. The script refuses an existing destination
or symlink, forbids personal `pantry.db`, restricts the destination to the workspace
and requires a filename ending in `-demo.db`. It never imports the normal database
module, so it does not select a database through personal environment settings.

The builder initializes the latest version-8 schema in an owned staging folder,
populates records using injected connections and repository APIs, validates
foreign keys/integrity and the two starting plans, then publishes with a
no-overwrite hard link. Seed failures and destination races leave existing files
alone. Staging files are cleaned up. It never upgrades an existing database.

After successful creation, the separate launch command is:

```sh
SMART_GROCERY_DATABASE_PATH=browser-demo.db SMART_GROCERY_OWNER_ID=browser-demo .venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8001
```

Open `http://127.0.0.1:8001/guide`. The explicit database and owner settings apply
to that command only. Port 8001 avoids changing the usual port-8000 setup; if it
is occupied, stop and choose another port rather than terminating another process.
The server is local-only, has no reload watcher and starts no optimization backend.
Stop a foreground server with Ctrl+C. No global environment settings are changed.

## What will be created

- One owner, `browser-demo`, labelled as synthetic demo data.
- Two categories, ingredients and reviewed 100g pantry holdings: rice and beans.
- Two recipes: a rice bowl using 300g per two servings, and a rice/beans recipe
  using 200g of each per two servings. Instructions and provenance are synthetic.
- A two-meal rice week requiring 300g total, with 100g reviewed rice stock and
  a 200g shortfall; plus a one-meal mixed week fully covered by existing holdings.
- One fictional store, a 500g rice package at $3.99 and a 400g beans package at
  $2.49. Both prices are explicitly **estimated** and invented.
- Reviewed invented nutrition arithmetic, optional weekly protein bounds and a
  reviewed preference for beans. No targets/profile are automatically selected
  in the planner. No nutrition or target numbers are recommendations.

The demo week is the Monday of the creation date in UTC. Quotes use creation
time; they can eventually become stale under the selected price-age policy.
Existing demo data is never refreshed or reset automatically.

## Browser walkthrough for a future approved restart

1. Open Getting started, Pantry, Ingredient review and Recipes. Confirm synthetic
   labels, quantities, current-page navigation and serving previews.
2. Open Meal plans → **DEMO week — rice shortfall** → printable grocery checklist.
   Expect one 200g rice shortfall. Toggle its checkbox and inspect print preview.
3. Open the same plan's package estimate. Select **DEMO market**, load its packages,
   choose the 500g rice package and calculate. Expect one package, 300g purchase
   surplus and a $3.99 pre-tax estimate labelled estimated.
4. Open **DEMO week — covered by pantry**. Its checklist should say nothing needs
   adding; this does not consume or reserve stock from the other plan.
5. In Planner, choose the fictional store, load its packages, select a Monday,
   explicit slots/servings/candidates and packages, a $10 budget and a seven-day
   price age. Explicitly allow estimated prices. Optional demo bounds/profile
   can then be selected deliberately. Preview and explicitly confirm saving a
   feasible proposal. Test edits only in this demo database.
6. Review narrow-screen layout, keyboard focus/skip link, draft/stale states after
   demo edits, and printing. These remain manual checks, not automated claims.

Do not change the ordinary personal-database server to perform this walkthrough.
Do not run the creator against an existing file or remove a database to get past
the no-overwrite guard; use a new approved `*-demo.db` filename if needed.

## Automated evidence

```sh
.venv/bin/python -B -m unittest discover -s tests -p 'test_browser_demo.py' -v
.venv/bin/python -B -m unittest discover -s tests -v
```

Eight new tests use disposable workspace directories. They check seeding,
stock/recipe arithmetic, existing files and symlinks, unsafe targets, seed cleanup,
publish races, ready browser routes, byte-unchanged GETs, package pricing and a
feasible greedy proposal with explicitly selected synthetic policies. Builder
checks prohibit importing the personal database module/solver and launching
processes. Tests do not create the persistent browser demo or start a server.
