# Constrained planner formulation and solver selection criteria

Design recorded November 26, 2026. The pure integer coefficient compiler and
preflight validator are now implemented; see [PLANNER_COMPILER.md](PLANNER_COMPILER.md).
This document also specifies future solver behavior. No solver dependency,
backend adapter, solver UI selector or new storage is implemented. Greedy and
the exhaustive reference remain the executable search implementations.

## Scope and fixed inputs

Consume one authorized frozen `PlannerSnapshot` without reading current records
during model building or solving. Preserve its fingerprint, allowed recipe IDs and
revisions, requested slots/servings, locks, explicit package choice per ingredient,
store, price cutoff/eligibility, budget, optional target/profile and repeat cap.
Retain the current limits of 28 slots and 100 distinct candidate recipes.

Solve the same fixed-package purchase problem as greedy and the reference.
Choosing other products, changing servings, adding recipes, relaxing constraints,
substituting ingredients or inferring density would change the problem and require
a separate design/benchmark version. Stock is projected, never reserved or consumed.

## Variables and hard constraints

Let `s` be a requested slot, `r` an allowed candidate at that slot, and `i` a
canonical ingredient with an explicit measurement dimension. All coefficients
come from the frozen input. Zero/positive tests below use exact arithmetic.

| Symbol | Meaning |
| --- | --- |
| `x[s,r]` | Binary recipe choice for one allowed slot/candidate pair. |
| `a[s,r,i]` | Rational ticks of ingredient i at the slot's exact requested servings. |
| `D[i]` | Nonnegative integer ticks of combined selected demand. |
| `P[i]` | Sum of compatible reviewed pantry ticks, counted once for the entire request. |
| `q[i]` | Integer purchase shortfall ticks, `max(0, D[i] - P[i])`. |
| `K[i]` | Positive integer contents of the explicitly chosen package, when present. |
| `n[i]` | Nonnegative integer number of those packages to purchase. |
| `c[i]` | Eligible package price in integer USD cents. |

Every requested slot requires `sum_r x[s,r] = 1`. A lock fixes its accepted
candidate to one. Other candidates at that slot are zero. If a repeat cap is
configured, `sum_s x[s,r] <= cap` for each recipe ID. Empty allowed sets are
represented explicitly; they cannot silently gain candidates.

Ingredient demand satisfies `D[i] = sum_(s,r) a[s,r,i] * x[s,r]`.
The integer domain of D enforces the existing final combined tick precision.
Do not round `a`, or remove a candidate merely because one scaled meal uses
fractional ticks: three 1/3 servings can aggregate to valid integer demand.

For compatible stock and packages, enforce the shortfall equation exactly using
a supported max constraint or a bounded indicator formulation. If an ingredient
has no usable package/quote, constrain its demand to pantry coverage instead:
`D[i] <= P[i]`, `q[i] = n[i] = 0`. A missing or stale quote must not prohibit a
zero-purchase meal that existing stock can cover. Invalid-price coefficients are
never replaced with zero. Estimated quotes are usable only under the entered policy.

For usable packages, enforce `n[i] = ceil(q[i] / K[i])` exactly. One equivalent
indicator formulation is:

- `n[i] = 0` implies `q[i] = 0`.
- `n[i] >= 1` implies `K[i] * (n[i] - 1) + 1 <= q[i] <= K[i] * n[i]`.

This prevents arbitrary extra packages, including with zero-cent quotes. Mere
coverage plus a cost objective is insufficient for those ties. Purchase surplus
is `K[i] * n[i] - q[i]`, tracked by ingredient and dimension. It is not pantry
remainder or an aggregate mass-plus-volume waste measure. Total purchase cost is
`C = sum_i c[i] * n[i]`, with `C <= entered_budget_cents`.

Bounds must be derived from allowed slot demands and package sizes, not arbitrary
large constants. A safe demand upper bound is the ceiling of the sum of each
slot's maximum rational demand for that ingredient. This bounds shortfall and
package counts independently of positive prices and therefore handles free packages.

## Invalid evidence and dimensions

Unmapped pantry rows block certification under the existing global stock policy;
report blocked inputs before solving. Do not interpret an unknown row as zero.

Different dimensions for the same ingredient cannot be summed. Model the
co-occurrence of conflicting recipe dimensions as forbidden; do not globally
remove valid alternative candidates just because another candidate conflicts.
If demanded stock has an incompatible dimension, positive demand for that
ingredient is forbidden under the existing audit semantics. An incompatible
package is unavailable for purchases; compatible stock-only coverage may still
work. Any compiler encoding must match `audit_plan` on these distinctions.

Known hard-excluded ingredient IDs forbid the relevant choices. If a selected
profile has exclusions or preferences, current complete owned ingredient-review
coverage is also required, matching the existing planner. Empty profiles do not
create an implicit review requirement. Soft preferred/avoided matches are
reported separately and cannot override exclusions or missing required reviews.

Nutrition coefficients use the selected composition source, exact basis and
preparation state. With configured bounds, forbid choices missing the constrained
nutrient rather than substituting a known subtotal or zero. Unconstrained missing
nutrients do not automatically forbid a choice. Apply inclusive bounds to the
sum over all requested slots for weekly targets, or separately to each requested
day for daily targets. Unrequested days are outside this model. A complete-assignment
solver enforces lower bounds on complete periods, without greedy prefix pruning.

## Precision and backend requirements

The domain remains authoritative: fractions, integer ticks and integer cents.
For an integer-only backend, multiply each rational constraint row by the least
common multiple of its denominators, then reduce by any common divisor. Scale
the whole row, including bounds and the D variable coefficient. Nutrient rows
can use separate scales; do not impose a single arbitrary decimal precision.

Compute scales, coefficients, variable domains and worst-case row activity using
Python integers before invoking a backend. Check all against the backend's
documented supported ranges. Denominator or coefficient overflow returns a
structured unsupported-input result; it does not trigger rounding, hidden unit
conversion or relaxation. Floating relaxations may guide search only if final
assignments still pass exact domain auditing. Approximate feasibility is never
enough to save a proposal.

## Objective, output and reproducibility

The initial objective is minimum C among feasible complete assignments. Report
nutrition deviations, variety, soft preferences and surplus as separate metrics;
do not introduce unreviewed weighted scores or pantry opportunity costs.
If a canonical tie-break is supported, first prove minimum cost, fix that cost,
then minimize chronological recipe IDs lexicographically. Report partial tie-break
completion honestly if another solve reaches its limit. Otherwise report multiple
optimal assignments as valid; do not claim deterministic selections from a seed alone.

Keep solver status separate from application certification. Proposed status
categories are optimal, feasible at limit, no certified assignment at limit,
proved model infeasible, blocked evidence, unsupported coefficients, backend error
and failed independent audit. A limited feasible incumbent has no proven minimum.
Model infeasibility is conditional on frozen candidates, hard rules and evidence,
not a general real-world impossibility claim. Preserve objective bound/gap when
available, but never manufacture one.

Decode assignments and recompute cost and hard rules through the independent
auditor. Any disagreement fails certification and produces a diagnostic instead
of a save link. Solving remains read-only. An eventual UI integration must reuse
explicit confirmation, fresh revision/evidence checks and atomic saving; current
save handles are specifically implemented for `GreedyPlan` and need deliberate
adaptation before accepting another result type.

Record backend/version, model/compiler version, fixture/input fingerprint,
parameters, seed, worker settings, stopping reason, objective/bound, audited
metrics and separate model-build/solve/audit runtime. Separate variable runtime
from stable result fingerprints. Wall-clock limits alone do not promise identical
search traces across machines. Record any deterministic work limits too.

## Selection gate and implementation slices

OR-Tools CP-SAT 9.15.6755 is selected for a conditional compatibility spike after
official-source research; see [SOLVER_SELECTION.md](SOLVER_SELECTION.md). It is not
installed or performance-validated. The evaluation criteria remain:

- Exact integer/Boolean constraints, bounded package ceiling/max formulations,
  rational-row scaling and documented overflow behavior.
- Supported Python/macOS environment, license, distribution/install footprint,
  maintenance and reproducible version pinning.
- Clear feasible/optimal/infeasible/limit/error statuses, objective bounds,
  cancellation, time/work limits and reproducibility controls.
- Behavior on the same 32 fixtures, exact reference minima on completed tiny
  searches, and limited weekly searches without unsupported optimality claims.

Do not select on one observed runtime. Add representative candidate/quantity
diversity and repeat measurements before making capacity claims. Backend tests
must use synthetic frozen inputs and never the personal database.

Implemented slice: a pure backend-neutral coefficient compiler and preflight
validator with exact row scaling, derived bounds, source eligibility and conflict
rows. Compiled constraints are checked against tiny exhaustive assignments;
see [PLANNER_COMPILER.md](PLANNER_COMPILER.md). Bounded compiled-model minimum-cost
comparisons and stable export are also implemented; see
[COMPILED_MODEL_CHECKS.md](COMPILED_MODEL_CHECKS.md). Pure backend job/response
contracts and incumbent certification are also implemented; see
[SOLVER_ADAPTER.md](SOLVER_ADAPTER.md). Later slices are backend research/selection,
separately approved installation, audited solving/comparison, and explicit UI/save
integration. No dependency, personal migration or external call is authorized
merely by this design document.
