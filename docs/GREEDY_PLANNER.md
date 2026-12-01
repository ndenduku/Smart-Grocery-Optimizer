# Reproducible greedy planning baseline

Status: request/result contracts implemented in planner_models.py on November 26,
2026. Pure frozen evidence, canonical fingerprints, and combined trial evaluation
are also implemented, along with deterministic selection and independent final
audit. All 559 tests passed, including 24 contract, 30 snapshot/trial, and 28
selection/audit checks with SQLite connections blocked, plus 25 service/UI checks
on disposable databases. Authorized snapshot loading and read-only `/planner`
are implemented; see [PLANNER_UI.md](PLANNER_UI.md). Confirmed proposal saving is
implemented with 23 additional checks; see [PLANNER_SAVING.md](PLANNER_SAVING.md).
Benchmark measurement remains planned. Personal data and schema are unchanged.

## Purpose and initial scope

Produce a deterministic read-only proposal for explicitly requested meal slots,
respecting entered hard constraints and exposing reasons for incomplete results.
This is a comparison baseline for a later optimizer, not an optimality claim.
Start with one selected USD store, fixed metric/count quantities, fixed servings
per slot, one explicitly selected package per ingredient, and current reviewed
data. No provider, solver, ML, substitution, product search, or implicit defaults
are introduced by this design.

The initial planner neither writes a plan nor reserves/consumes inventory. A future
save action must be separate and review recipe revisions again. Existing manual
plan CRUD remains available and does not silently enforce planner constraints.

## Explicit input contract

| Planned input | Required meaning |
| --- | --- |
| Actor and snapshot | Registered local owner; authorized, consistent source snapshot with an explicit aware UTC cutoff |
| Requested week and slots | Monday start, 1–28 unique day/slot pairs, sorted by day then existing MEAL_SLOTS order |
| Slot servings | One exact positive serving amount per slot; no inferred household allocation or automatic serving adjustment |
| Allowed candidates | Explicit finite visible recipe IDs/revisions for each slot, up to 100 unique recipes overall |
| Locked assignments | Optional fixed recipe in an allowed requested slot, with accepted revision and the slot's fixed servings |
| Pantry | Reviewed quantities plus explicit unmapped/conflicting state, using current projection semantics |
| Store and packages | One store and an explicit ingredient-to-package mapping; no automatic cheapest-package choice |
| Prices | Catalog-selected quotes with actual storage eligibility, source status, cutoff, and explicit maximum age |
| Estimated-price policy | Explicit boolean allowing or rejecting estimated observations; no fallback to older verified quotes |
| Budget | Explicit nonnegative USD cents for new regular pre-tax package purchases |
| Nutrition constraints | Optional explicitly selected owned daily OR weekly target set, explicitly accepted as hard bounds for this run |
| Ingredient rules | Optional explicitly selected owned dietary profile plus this owner's recipe ingredient-review evidence |
| Repeat cap | Optional explicit positive maximum occurrences per recipe across requested slots, including locks |
| Algorithm version | A fixed identifier for these rules, ordering, and result semantics |

No target/profile is selected automatically. Supplying nutrition bounds for the
planner is a separate explicit choice from opening a comparison page. Omitted
bounds mean no nutrition constraint for that nutrient, not a zero bound. Target
units and periods remain unchanged: no multiplying daily bounds into weekly ones,
averaging, or rescaling for sparse weeks. Daily bounds apply independently to days
with requested slots; unrequested days remain labelled no scheduled food and are
outside this run's target scope. Weekly bounds cover all requested food together.
Neither scope represents complete consumption or per-person dietary adequacy.

Reject malformed requests rather than repairing them: duplicate slots/candidates,
unknown slot names, nonpositive/float servings, negative/float budget, unsupported
currency, out-of-range sizes, mismatched owners, stale candidate revisions, or
locks outside their requested slot/candidate set. Inaccessible IDs must not reveal
private details. Missing environmental/reference setup is distinct from a valid
request whose available candidates cannot be selected.

## Data preparation and hard eligibility

A later application service must authorize owners/recipes and collect candidates,
locks, pantry, store/packages, catalog quote selections, nutrition selections,
target/profile revisions, and ingredient reviews in one read transaction. The pure
planner receives immutable explicit inputs and performs no database or network I/O.
Repeated trials must not consult the live clock or refresh evidence mid-run.

When hard exclusions are configured, require `no_listed_exclusion`; reject both
direct exclusions and unresolved coverage. With no hard exclusions, the profile's
`not_configured` status imposes no exclusion rule. If soft choices are configured,
the initial ranking policy also requires complete ingredient coverage, so unknown
composition cannot appear neutral or earn an incomplete preference advantage.
An empty profile adds neither filter nor ranking signal. No dietary categories
or ingredient equivalence are inferred beyond the selected canonical IDs.

For each constrained nutrient, require complete compatible nutrition contributions
for trial food. Unconstrained nutrients may remain unknown and must still be shown
as unknown in output. No mass/volume, raw/cooked, density, or yield inference is
introduced. Ingredient coverage and nutrition coverage are separate requirements.

Unmapped pantry rows block cost-certified planning under the current conservative
GroceryPreview completeness policy. Do not silently drop them. Demanded stock with
incompatible dimensions also blocks that trial. Unrelated mapped dimension issues
retain the existing grocery semantics. A future explicit ignored-stock policy
would be a separate versioned change, not an undocumented override.

Only positive shortfalls require a compatible selected package and usable price.
Food fully covered by reviewed pantry needs no quote for a new purchase. A quote
must be fresh, unambiguous, known/stored by the cutoff, and allowed by the entered
estimated-price policy. Unknown, stale, expired, future, or rejected quotes never
become free purchases or revive superseded observations.

## Combined cost and nutrition evaluation

For every trial, recompute requirements for **all locked and greedily selected
meals plus the candidate**. Use the existing exact recipe aggregation and grocery
semantics, subtract each pantry holding once, and round each ingredient shortfall
to whole counts of its fixed selected package. Sum integer package costs in cents.
Do not sum standalone recipe estimates, subtract pantry separately per meal, or
charge a new full package for stock already covered by a previous trial purchase.

Every trial starts from the same frozen pantry snapshot. Purchases/surplus are
derived from the complete selected demand, not mutations of an inventory ledger.
An empty selected set has an internal zero-new-purchase baseline; do not call
existing nonempty-recipe preview APIs with an invalid empty selection.

Reject trial requirements that cannot finalize to whole canonical ticks under the
existing grocery policy. A later selection might resolve fractional aggregation,
but this baseline does not search through unsupported intermediate precision.
Report this conservative limitation as a trial rejection, not proof that all
combinations are impossible. Conflicting demanded dimensions remain unresolved.

Compute nutrition for the full recipe servings, including food already owned;
never compute it from grocery shortfalls or package purchases. Preserve exact
fractions until display. Additional meals have nonnegative nutrient contributions,
so hard upper bounds can be checked after every trial. Lower bounds are checked
when their period is closed: after the last requested free slot for a daily scope,
or the final free slot for weekly scope. All locks already contribute, even if
their chronological positions are later. Lock-only periods are checked up front.
Do not reject an early partial day's meal merely because its lower target has
not yet been met. This is not a reachability or look-ahead calculation.

Budget checks use combined new-purchase cost and include all locks from the start.
The budget excludes tax, fees, promotions, pantry valuation, and future stock
availability guarantees, matching current regular pre-tax estimates. When estimated
quotes are allowed, preserve their status visibly in every resulting total.

## Deterministic selection procedure

1. Validate the request and frozen input identities/revisions. Reject oversized
   requests explicitly; do not silently truncate candidates.
2. Place every locked assignment in the incumbent selection. Check locked recipe
   access/revisions, applicable ingredient/nutrition coverage, repeat cap, grocery
   precision, package prices, budget, upper bounds, and lock-only lower bounds.
   Conflicting locked constraints return an explained incomplete result; missing
   shared data can return blocked inputs. Never replace or unlock a meal.
3. Visit remaining requested slots chronologically, by day then the existing
   breakfast/lunch/dinner/snack order. Candidate traversal uses stable recipe IDs.
4. For each allowed recipe at the slot's fixed servings, evaluate the combined
   trial. Reject violations of hard rules, incomplete required data, repeat cap,
   budget, upper bounds, and lower bounds for a period closing at this slot.
   Record structured reasons, retaining all independent failed checks that can
   be evaluated; do not invent numeric deficits from missing nutrient totals.
5. Among admissible trials, minimize this lexicographic key:
   `(additional_purchase_cents, avoided_ID_match_count, -preferred_ID_match_count,
   recipe_id)`. Additional cost is trial cost minus incumbent cost. Soft counts
   are unique matched IDs in this candidate occurrence, not quantities, line
   counts, or an inferred learned score. With no configured soft choices both
   counts are zero. Fixed package choices make costs reproducible.
6. Select that trial and continue. If no candidate is admissible, stop at that
   slot and return the incumbent, unfilled slots, and rejection explanations.
   Do not skip a requested slot, backtrack, repair, change packages/servings,
   relax a bound, or substitute a different ingredient.
7. When all slots are filled, audit every hard constraint again against the
   entire proposal. Return feasible only when the independent final audit passes.
   A final-audit discrepancy must not be presented as a successful proposal.

Repeated recipes are allowed unless the explicit repeat cap forbids them. This
baseline has no hidden variety objective, randomized seed, time-based tie-break,
or search timeout. It performs at most 28 times 100 candidate trials, plus locked
and final checks; this is a trial-count bound, not a measured runtime promise.

## Results and explanations

| Result | Meaning |
| --- | --- |
| `feasible` | All requested slots filled and all entered hard constraints pass for frozen inputs |
| `incomplete` | Locks violate constraints, or this greedy path could not complete the request |
| `blocked_inputs` | Shared required setup/evidence prevents a meaningful cost/constraint assessment |

Malformed request structure should raise a validation error before planning.
Candidate-specific missing data is a recorded rejection; it does not discard
other assessable candidates. If none remain, return incomplete with the recorded
causes. Unknown global pantry completeness is a blocked-input cause. Never claim
general infeasibility or optimality from this heuristic.

Retain algorithm version and input fingerprint, selected/locked occurrences,
unfilled slots, chosen rank keys, per-slot rejection records, budget/target/profile
policies, exact totals and coverage, package counts, per-ingredient surplus,
price/source status, and all recipe/source/review/profile/target revisions needed
to identify the frozen evidence. Explanations should use stable reason codes such
as excluded_ingredient, ingredient_coverage_unresolved, nutrition_missing,
quantity_precision, dimension_conflict, product_missing, price_stale,
price_ambiguous, estimated_price_disallowed, budget_exceeded, upper_bound_exceeded,
lower_bound_unmet, repeat_cap, or locked_assignment_invalid. Surface descriptive
details only for already authorized records.

The result is a current proposal, not a reservation or guarantee about market
prices, later evidence, or full food intake. A later save workflow must confirm
the displayed proposal and recheck current revisions without silently replanning.

## Why incomplete does not mean infeasible

Synthetic example with no stock or nutrition/profile restrictions:

- Recipe A uses 100 g of X; its selected 100 g package costs 100 cents.
- Recipe B uses 100 g of Y; its selected 200 g package costs 200 cents.
- Slot 1 allows A or B; slot 2 allows only B. Budget is 200 cents.

The baseline selects A for slot 1 because its incremental cost is 100 cents. Adding
B then costs 300 cents in total and is rejected. The result is incomplete. Choosing
B twice would fit in one 200-cent package and be feasible. This fixture must be
part of verification so future UI and metrics do not mislabel a greedy dead end.

## Implemented contracts

| Component | Purpose |
| --- | --- |
| PlannerRecipeRef | Bind an explicit candidate ID and positive accepted revision |
| PlannerPolicyRef | Bind selected target/profile ID, declared owner, and revision |
| PlannerProductChoice | Identify one explicitly chosen package per canonical ingredient |
| PlannerSlot | Validate day/slot, exact servings, allowed candidate revisions, and optional exact lock |
| PlannerRequest | Validate/sort slots and choices, policies, budget, cutoff, age, repeat cap, and algorithm version |
| PlannerRankKey | Expose the stable incremental-cost/avoid/prefer/recipe-ID lexicographic key |
| PlannerSelection | Retain a requested occurrence with its lock state and matching rank for a free choice |
| PlannerIssue | Retain a stable reason code and nonempty explanation |
| PlannerRejection | Bind failed checks to an allowed candidate in a requested slot |
| PlannerAudit | Represent a producer-reported final audit outcome and its issues |
| PlannerResult | Validate report consistency and derive unfilled slots without losing locks |

Collections are tuples in frozen dataclasses; mutable inputs are rejected. Ordering
is canonical for slots, candidates, product choices, and selected occurrences.
Rejection sequence remains the producer's trace order. Exact servings reuse
parse_servings; budgets reuse USD Money. Cutoffs must be aware and normalize to UTC.
Price age and the allow-estimated boolean are explicit required inputs. The initial
reserved algorithm identifier is `greedy-v1`; declaring it does not execute a planner.

Each slot allows zero to 100 candidate IDs; an explicitly empty candidate set is
structurally valid so the future loop can explain the unfillable requested slot.
Duplicate candidate IDs are invalid even if their revisions differ. A candidate ID
must have one revision across all slots, with at most 100 unique IDs overall.
Locks must exactly match the slot's candidates and fixed servings. Repeat-cap
conflicts among locks are kept as valid request structure so the future evaluator
can report the conflicting hard constraints instead of dropping a lock.

Selected policy references must declare the same owner as the request. Product
choices cannot repeat an ingredient or map one product identity to different
ingredients. These are agreement checks only: PlannerService validates actual
records, policy values/revisions, package/store/basis matches,
recipe visibility, and evidence eligibility. No ownership lookup, provider call,
default policy selection, or access authorization occurs in these pure models.

Result selections/rejections must refer to the actual requested slot/candidate
revisions. Selected servings and locks must match exactly, and every lock remains
in incomplete/blocked reports too. Unfilled slots are derived from the request.
A feasible report requires all slots, known cost matching the known subtotal,
budget/repeat-cap compliance, no global issues, and a reported passed audit.
Incomplete reports need reasons; a completely filled failure needs a failed audit.
Blocked-input reports need explanations, unknown total, and no final audit.
Only a feasible completed report can carry a passed final audit.

These contracts do not prove constraints were calculated correctly. PlannerAudit
is a report structure, not the independent audit algorithm. PlannerResult validates
fingerprint syntax; planner_snapshot.py now generates actual versioned canonical
SHA-256 fingerprints. PlannerSnapshot and evaluate_trial are implemented, with
source evidence and calculated package/nutrient/coverage details retained separately
from the report contract; see [PLANNER_EVIDENCE_TRIALS.md](PLANNER_EVIDENCE_TRIALS.md).
The loop and independent hard-rule audit are implemented in greedy_planner.py and
planner_audit.py; see [GREEDY_IMPLEMENTATION.md](GREEDY_IMPLEMENTATION.md). Generated
results have been checked on synthetic frozen fixtures and the real ASGI preview
workflow with disposable databases. Browser usability remains unverified.

## Remaining components and implementation slices

| Planned component | Purpose |
| --- | --- |
| Benchmark runner | Measure versioned frozen fixtures without changing planning inputs between algorithms |

The immutable request/result contracts, frozen evidence/fingerprints, trial
evaluation, greedy loop, independent final checks, and pure tests are implemented.
The auditor recalculates constraints without evaluate_trial or cached admissibility;
shared pure domain arithmetic remains a common dependency. The snapshot service/UI
are implemented and collect one coherent read transaction rather than mixing
independent current reads. Separately confirmed saving is also implemented;
see [PLANNER_SAVING.md](PLANNER_SAVING.md). Next: the benchmark runner.
No schema migration is assigned by this design; version 8 remains current.

## Benchmark and acceptance plan

Use versioned synthetic fixture manifests with exact numeric strings/integers,
fixed UTC cutoff and freshness policy, stable IDs/revisions, explicit product
choices, locks, targets/profile selection, and expected outcomes. Canonicalize
ordering and serialization before hashing; do not hash process reprs, live clocks,
object identities, or secrets. Reordering input dictionaries must not alter results.
Store algorithm and fixture versions with every measurement.

Cover shared pantry counted once, shared package surplus, zero-purchase meals,
estimated/fresh/stale/ambiguous prices, unknown stock, incompatible dimensions,
fractional precision, sparse daily versus weekly bounds, period closure for lower
targets, upper-bound pruning, repeated meals/caps, immutable locks, owned review
coverage, hard-versus-soft separation, exact tie-breaks, and the greedy dead-end
example above. Include all-locked requests and locked assignments that already
violate budget or target bounds. Tests must not open the personal database.

Measure requested-slot completion, full-constraint feasibility, package cost,
configured-nutrient deficits/excesses and missing coverage, recipe counts, package
counts, and surplus by ingredient/dimension. Do not add grams and millilitres into
one waste total. Runtime measurements are observational and separate from stable
result fingerprints. Synthetic results establish arithmetic/algorithm behaviour,
not real-user quality or provider accuracy.

Later solver comparisons must use the same frozen candidate sets, quantities,
package choices, pantry accounting, entered constraints, and missing-data policies.
Report feasibility before comparing costs; separate feasible-completed baselines
from incomplete paths. A solver that also chooses packages is a broader problem
and needs a correspondingly capable baseline or an explicitly separate benchmark.

Verification command:

```sh
.venv/bin/python -B -m unittest discover -s tests -v
```

All 559 tests passed on November 26, 2026. The 24 contract checks cover exact
servings and numeric policies, Monday/slot/candidate bounds, revision agreement,
immutable collections, UTC cutoff, owner-reference agreement, explicit packages,
lock preservation, repeat-cap reporting, rank ordering, structured explanations,
report/audit consistency, fingerprint syntax, and zero budget. SQLite connections
are blocked in these pure tests. Existing workflow tests use disposable databases.
The 30 snapshot/trial checks and their limits are documented in
[PLANNER_EVIDENCE_TRIALS.md](PLANNER_EVIDENCE_TRIALS.md).
The 28 selection/audit checks, including the greedy dead-end example and
fault-injected trial mistakes, are documented in
[GREEDY_IMPLEMENTATION.md](GREEDY_IMPLEMENTATION.md).
The 25 authorized snapshot and planner-page checks are documented in
[PLANNER_UI.md](PLANNER_UI.md). No personal data, dependencies, schema, or deployments changed.
