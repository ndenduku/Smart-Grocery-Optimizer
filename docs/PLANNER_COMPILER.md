# Exact integer coefficient compiler

Verified November 26, 2026: all 605 tests passed, including 15 new compiler checks.
Existing Pydantic field-attribute warnings remain in application tests. All new
checks use synthetic frozen inputs with SQLite access blocked.

`planner_compiler.py` implements a pure backend-neutral model compiler and
preflight checker. It does not solve the model, select recipes, call a backend,
open a database or write a plan. Application routes and saved proposals continue
to use the greedy implementation. No dependency or migration was added.

## Function responsibilities

| Function | Purpose |
| --- | --- |
| `compile_snapshot` | Accept one validated frozen snapshot, block unknown stock, and return a complete model or a structured unsupported result. |
| `scale_integer_row` | Clear exact rational denominators across coefficients and bounds, then reduce the entire row by its common divisor. |
| `assignment_values` | Build diagnostic integer values for caller-chosen candidates and their auxiliary variables; it performs no search. |
| `check_integer_values` | Evaluate variable domains and compiled rows using integer arithmetic, without calling trials or the auditor. |

Compilation status `ready` means the representation passed numeric preflight;
it does not mean a feasible assignment exists. An empty candidate slot produces
an explicit contradictory equality. `blocked_inputs` returns no model for unmapped
pantry stock. `unsupported_coefficients` returns no partial model when a domain,
denominator scale, coefficient, bound or conservative row activity exceeds the
declared numeric limit.

The default limit is `2**63 - 1`, a compiler ceiling rather than a claim of
compatibility with any backend. A backend adapter must apply its own documented
limits, validate the model and possibly impose stricter checks before solving.

## Compiled representation

Frozen records retain the source input fingerprint, compiler version, numeric
limit, integer variable domains, sparse inclusive-bound rows, candidate metadata,
ingredient coefficients and an integer-cent cost objective. Variables are referenced
by stable indices. Names help diagnostics; the indices define identity.

The model contains:

- Binary recipe choices, one-choice slot equalities, lock exclusions and repeat caps.
- Candidate exclusions for hard ingredient matches, required unresolved reviews
  and missing configured nutrient evidence. These are local restrictions, not
  global removal of all alternative choices.
- Daily or weekly nutrient rows using exact values and the requested period scopes.
- Rational demand equalities with integer final demand variables. Fractions remain
  valid until combined demand is checked, allowing three one-third servings to
  resolve a quantity that an individual prefix cannot represent in whole ticks.
- Ingredient/dimension presence variables. Different demanded dimensions cannot
  co-occur, and incompatible pantry dimensions forbid the corresponding choices.
- Shared pantry subtraction, bounded shortfalls and exact whole-package ceilings.
  Unavailable quotes or packages still permit compatible stock-only meals.
- An integer-cent budget row and purchase-cost objective. Package ceilings remain
  exact when price is zero, so the model cannot buy arbitrary extra free packages.

Demand upper bounds use each slot's maximum contribution, then aggregate across
slots. Shortfall and package bounds derive from that demand bound. Rows use no
arbitrary large constants. Conservative absolute activity bounds may reject a
model that another encoding could support; the compiler never rounds to bypass
that rejection.

`assignment_values` uses a floor for a fractional final demand only to construct
an intentionally invalid diagnostic vector: the exact demand equality must fail.
This is not a quantity-rounding policy. A future backend supplies its own integer
solution values and must pass row checks plus independent domain auditing.

## Verification and remaining work

The compiler tests compare complete assignments against `audit_plan` across the
32 versioned fixtures: all combinations where small, and up to the first 128 for
larger weekly cases. Unknown stock is checked as a blocked compilation instead.
This is bounded synthetic coverage, not a proof for arbitrary inputs. Domain
arithmetic for recipe scaling, nutrition and ingredient assessment is shared;
the constraint checking path does not delegate feasibility to the auditor.

Additional tests cover whole-row scaling, combined fractional precision, free
package ceilings, unavailable quotes with sufficient stock, overflow/no partial
model, empty slots, locks, immutable/order-invariant output, incompatible candidate
dimensions, input validation, and all auxiliary assignments in a tiny integer model.
SQLite access is blocked in these tests.

```sh
.venv/bin/python -B -m unittest discover -s tests -v
```

A bounded diagnostic search now checks compiled-model minima against the reference;
canonical model export and fingerprints are also implemented. See
[COMPILED_MODEL_CHECKS.md](COMPILED_MODEL_CHECKS.md) for commands, pins and limits.
Backend research, dependency installation, scalable solving and UI/save integration
remain separate future work.
