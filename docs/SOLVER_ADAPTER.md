# Solver adapter contract and incumbent certification

Verified November 26, 2026: the full suite passed 625 tests. After a final
non-text-status guard was added, all 11 focused adapter tests passed again.
Existing Pydantic field-attribute warnings remain in application tests. Personal
data, dependencies, schema and application behavior are unchanged.

`planner_adapter.py` implements pure backend-neutral job preparation, response
types and independent feasibility certification. It does not load or invoke a
solver, create an application route, or save a proposal. No backend is selected
in application planning. The backend package is now installed only in the isolated
solver-spike environment; guarded runtime compatibility remains unverified.
Tests supply synthetic responses from existing diagnostic fixtures.

## Boundary and function purposes

| Component | Purpose |
| --- | --- |
| `SolveLimits` | Require explicit positive time limit in milliseconds, optional positive work limit, worker count and nonnegative seed. |
| `BackendCapabilities` | Declare backend identity/version, integer ceiling and work-limit support. |
| `prepare_solve` | Reject unsupported settings, compile at the declared numeric ceiling, and return a job or structured preflight failure. |
| `SolveJob.fingerprint` | Bind contract version, exact model hash, backend capabilities and all requested settings. |
| `SolverBackend.solve` | Define the future synchronous adapter interface; no implementation is supplied. |
| `BackendResult` | Carry untrusted status, exact incumbent vector/objective, optional exact lower bound and observational elapsed time. |
| `certify_result` | Bind the response to the job, check rows and cost, decode choices and independently audit the resulting meals. |

The protocol requires a future implementation to validate its backend model and
settings before search. The declared numeric ceiling is a preliminary guard, not
proof that every model fits a particular backend. Unsupported time/work/worker/seed
settings must be reported, never silently ignored. The future adapter must map
backend termination states and cancellation honestly using its documented APIs.
This contract does not itself enforce elapsed time or interrupt a solve.

## Response semantics

| Backend status | Incumbent handling |
| --- | --- |
| `optimal` | Requires exact integer values, exact matching objective and a lower bound equal to that objective. |
| `feasible_limit` | Requires an incumbent; certification can accept feasibility without claiming optimality. |
| `no_solution_limit` | No incumbent; reaching a limit proves neither feasibility nor infeasibility. |
| `infeasible` | No incumbent; the backend claim is retained but not independently proved here. |
| `cancelled` | May carry a feasible incumbent, otherwise no candidate. |
| `unsupported` or `error` | No incumbent; no candidate can be certified. |

A lower bound must use an integer or Fraction, never a float/bool. With an
incumbent it cannot exceed the independently recomputed integer objective.
Unknown statuses, contradictory payloads and invalid elapsed-time metadata are
rejected. There is no automatic rounding of floating backend values. Any future
conversion from native backend representations requires its own exact validation.

## Certification sequence

1. Recompile the supplied frozen snapshot at the declared backend ceiling and
   compare the complete model. This detects model edits and another snapshot.
2. Require the response's job hash to match model, backend and requested settings.
3. Require one actual integer per variable and evaluate every domain and integer row.
4. Recalculate purchase cost and validate the reported objective/bound/status.
5. Decode selected candidates with servings and locks from the frozen request.
6. Run `audit_plan` and require its cost and hard-rule assessment to agree.

Decoded meals contain no greedy rank. The existing auditor requires rank metadata
for free choices, so its adapter supplies ignored placeholders internally, as the
reference already does. These are never returned as marginal-cost evidence.

Certification yields `audited_feasible`, `no_candidate` or `rejected`. An
`audited_feasible` result certifies the incumbent's frozen-input feasibility only.
`backend_claims_optimal` records a consistent backend claim; checking one plan and
its reported bound is not an independent optimality proof. A backend's infeasibility
claim likewise remains unverified by this boundary.

The caller remains responsible for authorizing the input snapshot. Fingerprints
are identity bindings, not authentication. Certification reads no current database
state, so it does not establish evidence freshness at a later save. Current save
handles still require `GreedyPlan`; solver UI/save integration is future work.

## Verification and next work

The 11 contract tests cover decoding/auditing, limited/cancelled incumbents,
no-candidate outcomes, job hash binding, fresh recompilation, exact vector checks,
objective/bound contradictions, injected independent audit rejection, structured
preflight outcomes, all available fixture incumbents and invalid settings/types.
SQLite is blocked; no real backend runs.

Official-source research now selects CP-SAT for a conditional compatibility spike;
see [SOLVER_SELECTION.md](SOLVER_SELECTION.md). Installation in a separate venv is
complete, but guarded probes timed out; see [PLANNER_RESOURCES.md](PLANNER_RESOURCES.md).
Next: bounded startup diagnosis and the compatibility spike.
The compiler, diagnostic reference and certification contract are ready to support
that evaluation; scalable solving, timing guarantees and UI integration are not
implemented by this step.
