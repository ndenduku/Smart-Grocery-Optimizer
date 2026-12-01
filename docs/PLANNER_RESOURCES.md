# Supervised optimization processes

Implemented November 26, 2026. All 635 tests passed, including 10 new supervisor
checks. Personal data, schema, application routes and working-environment packages
are unchanged. The optional backend was installed only in `.venv/solver-spike`.

## Protections and limits

`planner_process.run_isolated()` runs a trusted internal JSON task in a separate
POSIX process/session. It is an explicit synchronous call, not a background service.
Thread and file locks allow only one supervised project task at a time. This
coordinates callers using this runner; it cannot stop unrelated external programs.

`ProcessLimits` defaults are a 5,000 ms wall deadline, three CPU seconds, a 256 MiB
resident-memory stop threshold, 50 ms polling and 256 KiB combined output limit.
Settings have bounded validation. The parent terminates the worker process group
on a limit, waits for termination and releases the lock. Worker input is limited
to 4 KiB in this diagnostic API; full model transport is future work.

`planner_process_child.py` applies `RLIMIT_CPU`, disables core dumps and lowers
priority before importing the task. CPU time is not a CPU-percentage limit: a
worker can use a full core while running. Common native thread environment
settings are one, and the CP-SAT probe explicitly requests one search worker.
These settings are not a general guarantee against all third-party threads.
See [Python resource documentation](https://docs.python.org/3/library/resource.html).

The parent queries current resident memory using `/bin/ps`. Monitoring failure
stops a live worker instead of continuing unmonitored. No `RLIMIT_RSS` or macOS
address-space behavior is advertised as a reliable hard memory cap. A sampled
threshold can overshoot between checks and can miss peaks in a short-lived worker.
It measures the worker PID, including its threads, not the sum of a child-process
tree. Tasks must not spawn subprocesses. Lower priority is a scheduling preference,
not a CPU reservation for other applications.

The parent deadline includes startup/import time. Process creation and OS query/
cleanup overhead can add delay beyond the nominal deadline; this is not a real-time
system. The CPU soft limit is three seconds, with a hard limit one second later.
No large memory allocation or sustained CPU stress is used in verification.

This is execution supervision, not a security sandbox or OS-enforced memory
container. Task module/function names are trusted internal code, not browser input.
The child inherits the user's ordinary permissions. A virtual environment isolates
packages, not access to files or credentials. Application integration remains absent.

## Verification results

```sh
.venv/bin/python -B -m unittest discover -s tests -v
.venv/bin/python -B planner_worker_diagnostic.py
.venv/bin/python -B planner_solver_probe.py
```

The synthetic compiler diagnostic completed in about 130 ms with a peak sampled
RSS of 26,512 KiB (about 26 MiB), matching its independent reference. Supervisor
tests cover applied CPU/priority/core settings, process reaping, wall deadline,
simulated high RSS, monitor failure, output bounds, hidden task exceptions, CPU
signal classification, thread/file locks, lock release and invalid settings.
The memory-threshold test simulates high readings rather than consuming large RAM.
The CPU-signal test sends the signal rather than deliberately burning the budget.

The separate solver environment installed OR-Tools 9.15.6755; pip reported no broken
requirements. The guarded import-and-toy-solve probe was attempted twice. Both
attempts hit the five-second wall deadline and were terminated, at approximately
5,001 ms. Peak sampled RSS was 51,248 and 74,144 KiB (about 50 and 72 MiB), below
the memory threshold. The probe returns no stage detail on timeout, so the precise
cause and whether it reached solving are not established. Full runtime compatibility
is therefore unverified under these limits. This is evidence that the wall watchdog
stops a worker, not evidence that a full optimization workload fits the budget.

No third probe or automatic budget increase was performed. Installation does not
start a service. The application still uses greedy planning. RAM capacity was not
verified, and these samples do not establish safe memory headroom for every workload.

## Next step

Bounded startup-stage diagnostics are now implemented without changing limits.
`planner_worker_progress.report_stage()` emits small JSON frames with static stage
identifiers, elapsed milliseconds and process CPU milliseconds. The parent retains
complete timing frames in `ProcessOutcome.stages`, including on timeout. Frames
share the existing bounded output channel; malformed final output still fails.
Core/CPU restrictions are applied before task imports and stage reporting.

The staged probe again stopped at 5,001 ms, with 72,464 KiB peak sampled RSS.
Its last stage was `cp_sat_import_start`; no model or solve stage was reached.
The public CP-SAT module imports NumPy, pandas and a native extension. Sequential
checks under unchanged limits gave:

| Component | Outcome | Overall worker elapsed | Peak sampled RSS |
| --- | --- | --- | --- |
| NumPy | Imported | 116 ms | 32,000 KiB |
| pandas | Imported | 387 ms | 71,664 KiB |
| OR-Tools `cp_model_helper` native extension | Wall deadline | 5,001 ms | 24,896 KiB |

The command variants are `planner_solver_probe.py --component numpy`, `--component
pandas` and `--component native`, run with the working `.venv/bin/python -B` launcher
which supervises the separate solver interpreter. These are fixed internal module
choices, not arbitrary input-directed imports. The native-extension task reached
its import-start marker at about 49 ms of process CPU. That marker is not a measure
of total CPU consumption after the timeout; no final CPU sample was available.

Read-only installed-library inspection confirms numerous bundled dynamic-library
dependencies. This narrows the problem to native-extension loading, but does not
identify a specific OS check or library as the cause. No signatures, extended
attributes, OS security settings, dependencies or budgets were changed. No optimization
search was reached by the staged full probe. These import timings are individual
observations, not performance guarantees or measurements of full planning workloads.

Three additional tests cover progress retained on timeout, invalid-output rejection
and incomplete/unsafe timing frame filtering. Existing resource tests still cover
deadline, sampled RSS stops, output bounds, concurrency and cleanup.
Verification: all 638 regression tests passed, including all 13 process-supervisor
checks. Existing Pydantic warnings remain. Personal data, working-env packages,
resource budgets and macOS security settings are unchanged by this diagnostic step.

Next: diagnose native-library loading before considering a backend/package change
or reviewed startup-budget adjustment. Then complete native model translation and
independent certification inside the supervised worker. Do not run unguarded
solver imports/workloads merely to bypass a timeout. Strict per-job memory/CPU
quotas would need a separately designed OS isolation layer.
