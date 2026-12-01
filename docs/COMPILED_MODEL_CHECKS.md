# Stable model export and bounded minimum-cost checks

Verified November 26, 2026: all 614 tests passed, including nine new diagnostic
checks. Both CLI modes completed successfully. Comparisons agree for 31 compiled
fixtures; unmapped stock correctly blocks the remaining fixture. Existing
Pydantic warnings remain in application tests. Personal data is unchanged.

The pure compiler now has canonical JSON export, SHA-256 model fingerprints and
a bounded search that evaluates compiled integer rows. No backend dependency,
application planner change, migration or personal-data access is involved.

## Function purposes

| Function | Responsibility |
| --- | --- |
| `canonical_model_json` | Serialize every compiled model field under export schema `compiled-grocery-model-v1`. |
| `model_fingerprint` | Hash the UTF-8 canonical export, independently of the source input fingerprint. |
| `search_compiled` | Enumerate bounded complete candidate assignments, derive diagnostic auxiliary values and check the integer rows. |
| `compare_compiled_case` | Compare compiled search with the independent-auditor reference on identical inputs and limits. |

JSON uses sorted keys and exact numerator/denominator records. Variable/row order
and indices are part of the representation; semantically equivalent reordered or
rescaled models need not share a fingerprint. The compiler already normalizes
input ordering. Export includes compiler version, numeric limit, source
fingerprint, choice metadata, rational contributions, variables, rows and objective.
No runtime, current clock or object representation enters the hash.

The export is for inspection and regression comparison. There is no import API,
schema migration for exported models, or guarantee for editing arbitrary model
records. The diagnostic consumes models produced by the current compiler.

## Commands

```sh
.venv/bin/python -B planner_compiled_checks.py
.venv/bin/python -B planner_compiled_checks.py --export shared-package
.venv/bin/python -B -m unittest discover -s tests -v
```

The default CLI prints comparison reports for all 32 synthetic fixtures. Each
uses its declared reference limit. It exits nonzero on disagreement or unexpected
preflight failure. The unmapped-stock fixture is the expected blocked case, with
agreement left null because there is no compiled model to search. Export mode
prints one model and exits nonzero if compilation is blocked or unsupported.
Both modes print to stdout and save no files automatically.

Search version `compiled-choice-enumeration-v1` returns combination counts,
feasible counts, selected variable IDs, the best integer vector/cost and its model
fingerprint. Slot equality rows retain empty candidate sets; lock exclusions reduce
the search space exactly as in the reference. Cost ties use chronological recipe
IDs. `minimum_found` means the diagnostic exhausted its complete choice space;
`no_feasible_assignment` means none of those assignments passed; `limit_reached`
never certifies a minimum, even if a feasible incumbent exists.

This diagnostic derives auxiliaries with `assignment_values`; it does not enumerate
every possible integer variable vector and is not a general integer-program
solver. Agreement validates the compiler/helper combination on bounded fixtures,
not a proof of arbitrary encodings. The existing tiny auxiliary-domain enumeration
tests provide a separate check on the shortfall and package-ceiling rows themselves.
Any eventual solver result still requires independent domain auditing.

## Regression evidence and remaining work

`tests/fixtures/compiled_models_v1.json` pins compilation statuses and model hashes
for all 32 cases. Regression tests compare pins without regenerating them. Deliberate
translation or export changes must review the appropriate compiler/export version
and pins. Historical benchmark input/result pins are unchanged.

Nine new checks cover bounded agreement with the reference, the 200-cent dead-end
minimum, limited weekly incumbents, locks and empty slots, exact fractional export,
hash sensitivity, enforcement of altered budget rows without audit delegation,
pinned models and invalid inputs/limits. SQLite is blocked during these tests.

The backend adapter contract, result decoding and independent incumbent
certification are now implemented; see [SOLVER_ADAPTER.md](SOLVER_ADAPTER.md).
External backend research and any
dependency installation remain separate approval steps. No scalable backend has
been selected or installed.
