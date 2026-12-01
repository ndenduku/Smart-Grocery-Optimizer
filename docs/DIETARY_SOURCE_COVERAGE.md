# Full source-catalog ingredient assessments

November 30, 2026: all 501 bundled source recipes have fingerprint-bound dietary
assessments. The recommendation model already supports all 501 as candidates;
the previous 25-review dietary evidence pool was restricting eligible results.
This expansion changes eligibility evidence, not taste training labels or model
parameters. The model continues to learn only from explicit user feedback.

## Reproducible evidence

- `editorial_dietary_reviews.json`: the original 25 reviewed source records,
  preserved unchanged in meaning and bound to source fingerprints.
- `ingredient_screening_rules.json`: versioned exact English ingredient-name
  facts, explicit excluded/uncertain restrictions, reasons and enumerated
  preparation notes. These are source-food semantics, not canonical ID mappings,
  manufacturer specifications or product-label certification.
- `dietary_screening.py`: explicit offline compiler. It preserves current
  editorial records and derives the other 476 assessments. Duplicate names,
  unsupported rule states, snapshot mismatches and stale editorial evidence are
  rejected. Ordinary web requests never rebuild files.
- `dietary_reviews.json`: 501 precompiled records, source fingerprints,
  per-restriction outcomes, provenance method, rule version and rule hash.

Every listed ingredient and note participates, including optional garnishes.
Only exact approved names match facts; no source-ID or substring equivalence is
inferred. Unknown ingredient names or notes make all otherwise unresolved
restrictions unknown. A recognized exclusion stays excluded even alongside an
unknown component. Final states are disjoint and cover every supported rule.
Publisher diet tags never authorize a match. Generic oils, compound sauces,
cheese rennet and unspecified grain bases can remain unresolved.

The existing 25 editorial reviews retain their own explicit judgments. They are
not silently relaxed or replaced with rule-derived states. The remaining records
are automated rule assessments, **not claimed as independent human reviews**.
Allergen/product additives and manufacturing cross-contact remain outside these
listed-ingredient checks. Tree-nut screening does not cover coconut.

## Coverage in the pinned snapshot

Counts below are independent individual restrictions, not a combined dietary plan.

| Restriction | Previous matches | Expanded matches | Excluded | Needs review |
| --- | ---: | ---: | ---: | ---: |
| Vegetarian | 14 | 48 | 307 | 146 |
| Vegan | 11 | 20 | 460 | 21 |
| Pescatarian | 18 | 54 | 248 | 199 |
| No listed gluten ingredients | 15 | 46 | 62 | 393 |
| Milk/dairy avoidance | 13 | 34 | 240 | 227 |
| Egg avoidance | 17 | 56 | 164 | 281 |
| Peanut avoidance | 15 | 60 | 23 | 418 |
| Tree-nut avoidance | 15 | 55 | 38 | 408 |
| Soy avoidance | 15 | 60 | 6 | 435 |
| Fish avoidance | 16 | 79 | 59 | 363 |
| Shellfish avoidance | 17 | 82 | 28 | 391 |
| Sesame avoidance | 14 | 57 | 22 | 422 |

New conflicts caught include publisher-vegan recipes listing ghee, chicken stock,
eggs, butter, cheese, crayfish or yoghurt. These listed components are never
silently removed to make a source pass. More coverage requires evidence for
unresolved ingredients/notes, not changing unknowns into positive matches.

## Recommendation behavior

All eligible unrated recipes are scored; the UI displays the top nine. Liked
recipes remain separately available when eligible. Current dietary checks are
applied before learned ranking. Unknown or excluded recipes are never admitted
by high taste scores. Without dietary restrictions, all 501 source recipes can
be candidates. With restrictions, only matches pass.

This does not “pre-train every recipe.” The 501 recipes supply feature inputs;
genuine user feedback supplies labels. No synthetic preference data is added.
Existing browser choices/likes keep the same source fingerprints and need no
reset. The downloaded report now includes the dietary rule version/hash for
reproducing the eligibility policy as well as the existing model/source receipt.

No database migration, personal data edit, package installation, external fetch,
paid service or solver use. The compiled artifact is about 498 KB, loaded once
per app process under a 2 MiB file cap. Source data, macro interpretation and
recipe import review are unchanged.

Verification: all **835 tests passed** on November 30, 2026 (38.555 seconds).
Ten new compiler tests cover reproducibility, explicit states, preserved
editorial evidence, unknown names/notes, optional ingredients, compound
ambiguity, publisher conflicts, stale evidence and learned scoring of new
eligible sources. A new HTTP check confirms restricted recommendations include
sources beyond the original editorial set. The local app was restarted and
GET `/recommendations` returned HTTP 200; real-browser result review is pending.

```sh
.venv/bin/python -B dietary_screening.py
.venv/bin/python -B -m unittest discover -s tests -p 'test_dietary_screening.py' -q
.venv/bin/python -B -m unittest discover -s tests -q
```
