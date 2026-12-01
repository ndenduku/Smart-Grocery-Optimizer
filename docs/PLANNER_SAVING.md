# Confirmed planner proposal saving

Implemented November 26, 2026. All 559 tests passed, including 23 new service and
HTTP checks on disposable databases. No migration or dependency is required;
schema version 8 remains current. The personal database was not accessed.

## User workflow

A feasible `/planner/preview` result offers a review-and-save link. Previewing
still writes no database records. Opening the confirmation page also remains
read-only. The page shows the exact meals, servings, accepted recipe revisions,
cost, budget, policy context and evidence fingerprint. Enter a plan name and
explicitly confirm before submitting. A successful save redirects to the ordinary
saved meal-plan page. Incomplete and blocked proposals cannot be saved.

The saved plan retains the week, meal entries, exact servings and accepted recipe
revisions. It does not retain planner locks, store/price settings, policy bindings,
or the frozen evidence as a historical receipt. The confirmation page explains
this limitation. Saving does not reserve or consume pantry stock. Existing saved
plan workflows continue to assess current evidence explicitly.

## Function responsibilities

| Component | Purpose |
| --- | --- |
| `PendingProposals.remember` | Keep a feasible proposal in bounded process memory without a database write. |
| `PendingProposals.claim` | Check owner, availability and expiry; serialize confirmation of one handle. |
| `PendingProposals.consume` | Invalidate the handle after a successful commit. |
| `PlannerSaveService.inspect` | Reload authorized current evidence, compare its fingerprint, and independently audit the fixed meals. |
| `PlannerSaveService.save` | Recheck and insert the accepted entries within one write transaction. |
| `PlannerService.load(connection=...)` | Read evidence within the caller's active transaction. |
| `MealPlanRepository.create(connection=...)` | Insert a plan and its entries within that same transaction. |

Handles last 15 minutes, with at most 32 pending proposals per router process.
Expiry, eviction, process restart or successful consumption requires a new preview.
This is a single-process local workflow; shared durable confirmation storage for
multiple workers is not implemented. Signed confirmation tokens bind actor,
action, proposal handle and new plan identity. Multiple forms cannot save the same
handle twice, even after deleting the resulting plan.

## Freshness and atomicity

Confirmation reloads evidence using the current server cutoff. It normalizes only
the cutoff back to the original request for fingerprint comparison, revalidating
the snapshot in the process. Unchanged, still-eligible evidence can therefore
survive elapsed time; changed stock, recipes, identities, policies, selections,
reviews or price eligibility require a fresh preview. This conservative comparison
also includes canonical identities beyond the chosen meals.

The independent auditor recalculates the exact proposed meals with current
evidence and must reproduce the reviewed total. Selection is never silently run
again. Newly private recipes are checked before cached titles can be displayed.

The POST performs the final reload, audit and parent/child insert under one
`BEGIN IMMEDIATE` transaction. Concurrent writers cannot change inputs between
the check and insert. Any failure rolls back the whole write. Existing plan IDs
are never overwritten. The handle is consumed only after commit.

## Verification

```sh
.venv/bin/python -B -m unittest discover -s tests -v
```

The 23 new checks cover exact fractional and locked entries, elapsed time,
ownership, recipe/stock/policy changes, new prices and aged prices, composition
selections and ingredient reviews, duplicate IDs, injected child-write rollback,
write-lock coverage, shared-transaction requirements, cache bounds/expiry/restart,
read-only confirmation, explicit name/checkbox validation, signed form scopes,
single use across multiple forms/deletion, private recipe withdrawal, incomplete
proposals and escaped plan names. HTTP checks use the ASGI app; browser usability
has not been reviewed. Prices and nutrients are synthetic fixtures.

An initial versioned benchmark runner is now implemented; see
[PLANNER_BENCHMARKS.md](PLANNER_BENCHMARKS.md). Nutrition/dietary and multi-candidate
benchmark extensions remain planned before comparing another optimization method.
