# Backend research and compatibility-spike selection

Researched November 26, 2026 using official documentation, source and package
metadata. Select **OR-Tools CP-SAT 9.15.6755 for a compatibility spike**, conditional
on installation approval and the checks below. This is an architectural fit
decision, not measured evidence of superior speed or a production adoption claim.
Subsequent approved work installed the backend only in `.venv/solver-spike`.
Dependency consistency passed; two supervised probes timed out, so runtime
compatibility remains unverified. See [PLANNER_RESOURCES.md](PLANNER_RESOURCES.md).
Application behavior is unchanged.

## Candidate comparison

| Candidate | Fit and tradeoff | Decision |
| --- | --- | --- |
| OR-Tools CP-SAT | Integer constraints align with the compiled model, including binary choices and package rows. | First spike candidate. |
| HiGHS through highspy | Supports mixed-integer optimization; documented feasibility tolerances require careful exact-result validation at this project's boundary. | Keep as an alternative if a later formulation needs a broader linear model. |
| SCIP through PySCIPOpt | Rich optimization interface and prebuilt macOS wheels; introduces another native solver interface and installation surface. | Keep as an alternative; do not install two backends for this first spike. |

Sources: [CP-SAT integer model guide](https://developers.google.com/optimization/cp/cp_solver),
[HiGHS project](https://github.com/ERGO-Code/HiGHS),
[HiGHS feasibility/options](https://ergo-code.github.io/HiGHS/dev/options/definitions/),
[PySCIPOpt installation guide](https://pyscipopt.readthedocs.io/en/stable/install.html).
These alternatives are not ruled out as incapable of handling this problem;
CP-SAT is the closest initial match to our existing integer-only representation.

## Environment and installation footprint

Read-only local inspection found Python 3.11.9, macOS 26.5.1 and arm64. At research
time the project environment had no OR-Tools, NumPy, pandas, protobuf, absl-py or
immutabledict; typing-extensions was 4.16.0. These are observations, not changes.

The selected release publishes a CPython 3.11 macOS 11+ ARM64 wheel, approximately
21.9 MB compressed, and lists Python >=3.9 and Apache 2.0 licensing. Wheel presence
supports an installation attempt; import/runtime compatibility still needs testing.
See [release files and metadata](https://pypi.org/project/ortools/9.15.6755/).

The release's packaging source declares absl-py >=2.0.0, NumPy >=2.0.2, pandas
>=2.0.0, protobuf >=6.33.1,<6.34, typing-extensions >=4.12 and immutabledict >=3.0.0.
It therefore adds a numerical/dataframe dependency footprint beyond the native
wheel itself. [Pinned packaging source](https://raw.githubusercontent.com/google/or-tools/v9.15/ortools/python/setup.py.in).

The isolated installation resolved absl-py 2.5.1, NumPy 2.4.6, pandas 3.1.1,
protobuf 6.33.6, typing-extensions 4.16.0, immutabledict 4.3.1,
python-dateutil 4.0.0 and tzdata 2026.6. Installed disk size was not measured.

`requirements-solver.txt` pins only the optional top-level backend. Main
`requirements.txt` is unchanged; the core app does not require a solver install.
The optional file is not a complete transitive lock. Review resolver output,
record versions and check dependency consistency during the approved spike.

## Adapter decisions from source review

Translate each compiled variable/domain and inclusive linear row directly, with
the integer-cent objective unchanged. Run `CpModel.validate()` before solving;
compiler preflight does not replace backend overflow validation. Read incumbent
values via integer accessors and recalculate objective from the compiled vector,
not a floating objective display. The Python interface also exposes asynchronous
`stop_search()`; cancellation integration remains unimplemented.
[Pinned Python API source](https://raw.githubusercontent.com/google/or-tools/v9.15/ortools/sat/python/cp_model.py).

CP-SAT stores integer domains and coefficients with overflow validation. Its response
also defines an integer objective lower-bound field. For our unscaled integer
cost objective, verify that field's semantics on the installed release before
mapping it to the exact contract. Map OPTIMAL only with consistent incumbent and
bound; FEASIBLE maps to a limited incumbent, INFEASIBLE to the backend's unverified
infeasibility claim, UNKNOWN to no solution at limit, and MODEL_INVALID to an explicit
failure with diagnostics. Gap-based stopping can also yield OPTIMAL, so positive
gap tolerances must not be mistaken for an exact minimum.
[Pinned model/response definitions](https://raw.githubusercontent.com/google/or-tools/v9.15/ortools/sat/cp_model.proto).

Start with one worker and an explicit seed. Map milliseconds to the backend's
seconds setting, with zero relative and absolute objective-gap settings. Its
deterministic-time parameter has backend-specific units; its conflict limit is
not a global optimization-work counter. Initially declare `supports_work_limit=False`
and reject non-null generic work limits. Do not map them to conflicts or silently
ignore them. A future deterministic-work policy needs an explicit contract version
and tests. A fixed seed/wall-time limit does not guarantee identical search traces.
[Pinned parameter definitions](https://raw.githubusercontent.com/google/or-tools/v9.15/ortools/sat/sat_parameters.proto).

## Approved isolated installation and remaining checks

Installation and dependency-check commands executed:

```sh
.venv/bin/python -m venv .venv/solver-spike
.venv/solver-spike/bin/python -m pip install --only-binary=:all: -r requirements-solver.txt
.venv/solver-spike/bin/python -m pip check
```

The binary-only install fails rather than building native packages from source.
It added transitive packages only inside `.venv/solver-spike`, preserving installed
packages in the working `.venv`. These commands did not modify personal pantry data.
They do not authorize a migration, Git operation or application deployment.

Stage diagnostics have narrowed the guarded timeout to the native extension;
NumPy and pandas import checks pass under the same limits. The root cause within
native-library loading remains unresolved; see PLANNER_RESOURCES.md.
Next resolve the native import timeout without silently increasing budgets. Then
implement a small isolated adapter and run the 32
synthetic fixtures through independent certification. Require cost agreement with
completed tiny reference minima, handle empty/invalid models and early termination,
test exact values/bounds and zero-price ceilings, then collect weekly observations.
Accept different equal-cost meal choices unless canonical tie-breaking is explicitly
implemented. Keep model-build, solve and audit time separate. Existing fixture
`reference_limit` values count exhaustive assignments and are not CP-SAT work limits.

Record dependency/backend versions and native parameter settings. No solver-backed
save link or default planner switch is part of the spike. UI/save integration only
follows successful compatibility and audit checks.
