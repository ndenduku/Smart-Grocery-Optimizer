# Pure greedy selection and final audit

Implemented November 26, 2026. All 511 tests passed, including 28 new synthetic
selection/audit checks with SQLite access blocked. Personal data, application
pages, dependencies, and schema are unchanged; version 8 remains current.

This module remains pure planner logic. PlannerService now supplies authorized
database snapshots and `/planner` exposes read-only previews; see
[PLANNER_UI.md](PLANNER_UI.md). The latest suite passes 559 tests. Separately
confirmed saving is implemented; see [PLANNER_SAVING.md](PLANNER_SAVING.md).
Benchmark measurement remains future work.

## Responsibilities

| Component | Purpose |
| --- | --- |
| run_greedy_plan | Preserve locks, visit free requested slots chronologically, rank admissible trials, stop with explanations or final audit |
| GreedyStep | Retain a free slot's chosen recipe and the ordered rank keys of admissible alternatives |
| GreedyPlan | Bundle frozen evidence, validated report, last trial, independent audit, and stable selection trace |
| audit_plan | Reconstruct complete assignments and recalculate final hard constraints without evaluate_trial |
| PlanAuditResult | Retain independent audit issues, known subtotal/full total, whole-package purchases, and nutrition scopes |
| AuditNutrition | Associate independently recalculated nutrient coverage with a scheduled day or requested week |

The algorithm follows [GREEDY_PLANNER.md](GREEDY_PLANNER.md), using the frozen
evidence and trial rules in [PLANNER_EVIDENCE_TRIALS.md](PLANNER_EVIDENCE_TRIALS.md).
There is no database, live-clock, random, provider, or filesystem access in the loop
or audit. The reserved `greedy-v1` request identifier now has an implementation.

## Selection and outcomes

All locked assignments enter the initial combined trial, including later-day meals.
The planner checks their costs/coverage and any closed target periods before adding
free choices. It never unlocks, moves, substitutes, or changes their servings.
An unknown global pantry projection returns blocked_inputs and retains every lock.
Conflicting locked constraints return incomplete with reasons; an all-locked result
still receives an independent audit before any feasible classification.

Free slots use request order (day, then breakfast/lunch/dinner/snack). Each allowed
candidate is evaluated with all locks and selected meals. The ranking key is exact
additional package cents, then avoided-ID count, then negative preferred-ID count,
then stable recipe ID. Soft counts apply only to that candidate occurrence and
cannot override cost or a hard rule. Complete ingredient coverage remains required
for configured exclusions or soft preferences under the baseline's policy.

Shared pantry and packages are evaluated through combined demand, rather than
adding standalone meal costs. A later occurrence can have zero additional purchase
cost when the existing selected package covers it. No stock is reserved or consumed.
Repeats are allowed unless an explicit cap blocks them. All rejected candidates
retain their independent failed checks; admissible alternatives retain rank keys.

If no candidate can fill a requested slot, the planner stops at that slot and
returns the incumbent plus unfilled slots and `no_admissible_candidate`. Empty
allowed-candidate sets are explained the same way. It does not backtrack, skip the
slot, choose a new package, adjust servings, or relax entered bounds. It never
labels a heuristic dead end generally infeasible or optimal.

The synthetic shared-package counterexample in GREEDY_PLANNER.md is tested: the
greedy first choice causes an incomplete path, while a separately audited alternative
fills both slots within budget. This distinction is part of the reported semantics.

## Independent final audit

The auditor accepts frozen evidence and complete PlannerSelection values. It
checks exact slot/candidate revisions, servings, unique assignments, all requested
slots, and lock states before evaluating food. Malformed assignment structures
produce a failed audit rather than exposing unrelated recipe data.

It independently aggregates exact recipe requirements, subtracts original compatible
stock once, and calculates whole-package purchases from the frozen explicit choices.
It recalculates price freshness and applies catalog ambiguity and estimated-price
policy, keeping unknown costs unresolved and known subtotals separate. It checks
the entered budget and repeat cap, recomputes nutrition for all food, and checks
all entered daily/weekly bounds after full period closure. It reassesses ingredient
exclusions and review coverage for each occurrence.

The audit reuses shared pure domain arithmetic such as combined_requirements,
estimate_purchase, calculate_recipe_nutrition, and assess_recipe_ingredients.
It does not call evaluate_trial, reuse cached nutrient/cost rows, or trust a cached
admissible flag. Tests deliberately bypass trial rejections and falsify trial costs
to show that final budget violations and cost disagreements remain non-feasible.
Shared domain functions are still shared dependencies; this is an independent
validation path, not a separate proof of those functions' correctness.

A filled result is feasible only when the independent audit passes, its cost
agrees with the final trial, and trial/audit admissibility agree. A discrepancy
is reported as final_audit_failed and incomplete. Audited cost/coverage remains
available in the result bundle; failed hard rules are not silently corrected.
An incomplete prefix is not passed to the completed-plan auditor merely to
manufacture a final-audit result.

Feasible means feasible for the explicit requested slots, selected data and entered
constraints. It does not imply complete food intake, optimality, live stock, guaranteed
market prices, or an allergen/dietary-category classification. Estimated price status
and unrequested-day scope remain visible in evidence/results.

## Trace and verification

GreedyPlan retains the source snapshot and fingerprint, PlannerResult, final trial,
optional PlanAuditResult, and chronological free-slot steps. PlannerResult preserves
all selections/locks, exact servings, chosen rank keys, rejection records, known
subtotal/full total, audit outcome and unfilled requested slots. Shopping/nutrition/
ingredient details remain in the trial and audit objects rather than being copied
into inconsistent parallel report rows. Reordering canonical input collections does
not change fingerprint, proposal, or trace.

```sh
.venv/bin/python -B -m unittest discover -s tests -v
```

The 28 new tests cover reproducibility, exact fractional servings, 28 requested
slots, marginal cost/stock/package sharing, ID/preference tie-breaks, immutable
later locks, all-locked success/conflicts, blocked inventory, empty candidate sets,
repeat caps, ambiguous-price alternatives, zero-purchase plans, period-closing
nutrition minimums, missing constrained nutrients, hard/soft coverage, a known greedy
dead end, structural audit failures, estimated-price policy, and fault-injected trial
admissibility/cost errors. Trial-count checks are not runtime benchmarks. All values
are synthetic fixtures; no real-user planning-quality claim is made.

The authorized snapshot service and planner preview page are now implemented;
see [PLANNER_UI.md](PLANNER_UI.md). Separate explicit saving with current evidence
checks is also implemented; see [PLANNER_SAVING.md](PLANNER_SAVING.md).
Next: versioned benchmark fixtures and a baseline runner.
