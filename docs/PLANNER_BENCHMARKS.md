# Versioned greedy benchmark runner

Verified November 26, 2026: all 571 tests passed. The v2 extension adds 12 cases and
seven regression checks. The standalone command passes all 25 expected outcomes.
Existing Pydantic field-attribute warnings remain in the application test suite.

`planner_benchmarks.py` supplies synthetic frozen evidence and prints JSON reports:

```sh
.venv/bin/python -B planner_benchmarks.py
```

The command exits nonzero if an expected status, filled-slot count or total
changes. It neither opens a database nor imports the application, installs
packages, calls providers, or uses the current date as an input. All names,
quantities and prices are invented fixtures, not factual food data.

## Function purposes

`benchmark_cases()` builds 32 immutable cases with a fixed UTC cutoff, IDs,
revisions, explicit package choice and freshness policy. Fixture version
`grocery-baseline-v3` retains the 25 v2 inputs, including the 13 v1 cases covering shared packages, shared pantry, zero purchases,
fractional servings, sub-tick precision rejection, disallowed/allowed estimated
prices, stale and ambiguous prices, all-locked success, over-budget locks,
repeat-cap failure and unmapped stock.

`planner_benchmark_cases.extended_cases()` adds weekly lower-bound closure and
failure, sparse daily bounds, daily rejection, upper pruning, locked upper-bound
excess, a missing constrained nutrient, recipe-ID ties, preferred tie-breaking,
hard exclusion, unresolved preference coverage, and a known greedy dead end.

`planner_workload_cases.workload_cases()` adds seven v3 cases: seven and 28
single-choice meals; seven competing meals (128 complete assignments); 28 competing
slots (268,435,456 assignments, capped at 32 audits); 27 locked slots plus one free
slot (two assignments); and separate incompatible pantry/package dimension cases.
The 28-slot single-choice plan purchases six 500g packages for 1,800 cents.
No density conversion is supplied for the dimension-conflict cases.

`measure_case()` runs the existing greedy planner once and produces stable
measurements plus an observational runtime in nanoseconds. It records algorithm,
fixture and report versions, canonical input fingerprint, status, feasibility,
exact completion fraction, integer-cent costs, recipe counts, accepted entries,
package counts, surplus and issue/rejection codes. Fractions use `numerator/denominator`
strings. Surplus remains separate by ingredient and dimension, in the quantity
model's ticks; it is a purchase-surplus proxy, not a prediction of food waste.

Incomplete paths label costs as `selected-prefix`. A filled assignment can still
fail constraints, as the locked-over-budget fixture demonstrates. Always compare
feasibility before comparing costs. Unknown total remains JSON null.

`main()` prints the reports and returns the outcome-check exit status. Nothing is
saved automatically. Runtime measures selection/audit work, excludes fixture
construction, and is excluded from the stable SHA-256 result fingerprint. It is
a single observation, not a performance guarantee or statistical comparison.
Post-run policy metric calculation and report serialization are outside that timer.

`planner_benchmark_metrics.policy_metrics()` recalculates selected-food nutrition
and ingredient assessments from the frozen evidence. Configured nutrient rows
include exact totals, known subtotals, deficits/excesses, units and missing IDs.
Unknown totals and deviations remain null. Daily scopes are the requested days,
not all seven calendar days; requested but unfilled days report no scheduled food.
A prefix deficit describes selected food and does not claim an early constraint
violation. Dietary rows expose hard status, review coverage and matched soft IDs
separately. Rejected candidates remain visible through rejection codes.

## Reproducibility checks and limits

`tests/fixtures/benchmark_v3.json` pins each current case's input and result fingerprints.
The v1/v2 pins remain available and tests enforce unchanged original input fingerprints.
Result fingerprints intentionally change for report version `grocery-benchmark-report-v2`.
The regression test compares these pins rather than regenerating them. Deliberate
input changes require a reviewed fixture-version change and refreshed pins;
deliberate report changes require a report-version change. JSON output uses
sorted keys, and the frozen snapshot normalizes request/evidence ordering.

Twelve regression tests check the pinned outcomes/fingerprints, runtime separation,
stock/package accounting, failed expectations after changed input, and reordered
slots, preserved v1 inputs, exact nutrition deviations, unknown coverage, sparse
daily scopes, hard versus soft ingredient rules and competing evidence ordering.
The known dead-end case separately audits an all-bean alternative as feasible at
200 cents, while greedy stops after a 100-cent rice prefix. This demonstrates a
path failure, not general infeasibility. SQLite connections are blocked throughout.

Seven additional workload checks cover preserved v2 inputs, weekly package sharing,
complete and limited searches, locks, dimension rejection and reference-budget
overrides. Each case declares a `reference_limit`; it affects comparison reports,
not baseline inputs or fingerprints. A limited feasible incumbent is never labelled
a certified minimum. See [PLANNER_REFERENCE.md](PLANNER_REFERENCE.md).

Verified November 26, 2026: all 590 tests passed. Both CLI runners completed across
32 cases. These synthetic workloads demonstrate combinatorial growth, not a
production capacity threshold or statistical performance result. Scalable solver
integration remains planned. Next: document the constrained solver formulation,
precision policy and selection criteria before choosing a dependency.
