# Bounded exhaustive reference comparison

Verified November 26, 2026: all 583 tests passed, including 12 new reference and
comparison checks. The comparison command completed across all 25 fixtures.
Existing Pydantic warnings remain in application tests. Personal data was untouched.

`planner_reference.exhaustive_reference()` tries complete assignments from the
frozen request's allowed candidates. Locks become single choices. Each assignment
passes through the existing independent completed-plan auditor, preserving exact
servings, stock accounting, explicit packages, prices, bounds and ingredient rules.
No greedy prefix pruning is used: combined quantities and lower nutrient bounds
can become valid only after later meals are included.

The objective is minimum whole-package purchase cost among assignments accepted
by that auditor. Equal-cost choices use chronological recipe-ID tuples for a
deterministic tie-break. Soft preferences do not form a secondary objective here.
This reference shares domain arithmetic and the auditor with the application;
it is not independent evidence that those components are bug-free.

## Limits and result meaning

The reference API default limit is 10,000 complete assignments, configurable from
1 to 100,000. Comparisons use the fixture's declared `reference_limit` unless an
explicit `max_combinations` override is supplied. Existing tiny cases retain
10,000; weekly cases declare smaller limits for repeatable local checks.
The limit counts audits, not elapsed time; it is not a wall-clock deadline.
Candidates and slots use the existing normalized deterministic ordering.

| Status | Meaning |
| --- | --- |
| `minimum_found` | Every allowed assignment was examined; the reported cost is minimal under these frozen assumptions. |
| `no_feasible_assignment` | Every allowed assignment was examined and none passed the audit. Missing evidence may prevent certification; this is not a general claim about real-world feasibility. |
| `limit_reached` | Some assignments remain unexamined. A feasible incumbent may be returned, but neither optimality nor absence of a feasible plan is established. |

An empty candidate set gives zero possible assignments. All locks together give
one assignment. Results include input fingerprint, total/examined/feasible counts,
best accepted assignments and cost, and rejection codes across examined failures.
Reference assignments carry no greedy ranking. The audit adapter supplies ignored
zero rank placeholders required by the existing audit input contract; these are
never reported as marginal-cost evidence.

## Running comparisons

```sh
.venv/bin/python -B planner_comparisons.py
```

`compare_case()` runs greedy and the reference on the same frozen snapshot. It
reports versions, combination limit/counts, accepted reference meals and costs,
greedy completion/cost scope and a stable comparison fingerprint. Runtimes are
observational and excluded from that fingerprint. Their timers include each
algorithm's own snapshot/result work; report serialization is excluded.

Cost gaps are calculated only when greedy is feasible and the reference completed
with a feasible minimum. An incomplete greedy prefix is never compared numerically
with a full plan. Missed feasibility is reported only after a completed reference
search finds a feasible assignment. Otherwise that field remains null.

The command prints reports without saving them and exits nonzero if a baseline
fixture expectation fails. Search exhaustion with no accepted plan is a report
outcome, not a command failure. The existing 25 fixture inputs and historical v2
pins are unchanged; v3 adds weekly workloads and dimension conflicts. No application
route or proposal-saving behavior changes.

## Evidence and next work

The known dead-end fixture yields a 200-cent all-bean reference plan while greedy
stops at a 100-cent rice prefix. A separate test raises the same budget and confirms
a 100-cent cost gap between completed greedy and reference plans. Tests also cover
limits with/without incumbents, locks, missing evidence, empty choices, cost ties,
order invariance, combined fractional precision, invalid limits, runtime separation
and feasible baseline cost bounds across all 25 cases. SQLite is blocked in tests.

This is a small-fixture diagnostic, with exponential assignment growth, no solver
integration and no real-user quality claim. Weekly workload and dimension-conflict
benchmarks are now implemented with explicit search-limit outcomes; see
[PLANNER_BENCHMARKS.md](PLANNER_BENCHMARKS.md). All 590 tests passed and both runners
completed across 32 cases. Next: document solver formulation and precision criteria.
