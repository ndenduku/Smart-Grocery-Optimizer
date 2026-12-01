# Frozen planner evidence and combined trial evaluation

Implemented November 26, 2026. All 483 tests passed, including 30 new pure snapshot
and trial checks with SQLite connections blocked. Existing integration tests use
disposable workspace databases. Personal data, application pages, dependencies,
and schema are unchanged; schema version 8 remains current.

This layer does not choose meals, load a database snapshot, or save proposals.
Inputs are explicit domain values; PlannerService now authorizes database records
and collects them within one read transaction before constructing these values.
See [PLANNER_UI.md](PLANNER_UI.md). Pure constructor validation alone does not
establish database provenance.

## Responsibilities

| Component | Purpose |
| --- | --- |
| PlannerRecipeEvidence | Freeze a recipe's contents and accepted revision |
| PlannerPriceEvidence | Freeze an explicit package, actual storage times, and catalog quote selection/rejection state |
| PlannerNutritionEvidence | Freeze selected or invalidated composition evidence, reviewed identity, source/storage/review metadata |
| PlannerReviewEvidence | Freeze an owner's recipe ingredient-review contents, append revision, and review time |
| PlannerPolicyEvidence | Freeze selected target/profile contents, revision, and update time |
| PlannerSnapshot | Validate identity, revision, policy, cutoff and package relationships; retain immutable evidence collections |
| canonical_snapshot_json | Serialize exact evidence with a versioned deterministic representation |
| PlannerSnapshot.fingerprint | Compute SHA-256 of that canonical UTF-8 representation |
| PlannerTrialMeal | Identify one tentative day/slot and exact candidate revision; servings come from the request |
| TrialNutritionScope | Retain one scheduled day's or whole trial's exact nutrient totals and period-closure state |
| TrialEvaluation | Retain trial assignments, purchase estimate, nutrition scopes, independent dietary results, and issues |
| evaluate_trial | Recalculate the complete tentative selection from the frozen original evidence |

## Snapshot validation and time eligibility

Candidate evidence exactly matches requested recipe IDs/revisions, including all
per-slot choices. Canonical descriptions must exist for recipe ingredients. Foreign
private recipes are rejected based on their supplied ownership/visibility metadata;
actual authorization remains the future loader's responsibility.

Store/package identities match the selected store and explicit ingredient/package
choices. Package review/storage times must be available at the cutoff; actual
package storage cannot precede store registration. Chosen price observations must
match the exact product/store/package basis and their declared freshness state
must agree with the request's cutoff and maximum age. Actual quote storage follows
package registration and cannot be after the cutoff. An explicitly future-dated
source quote can be retained with rejected `future` status; it is never usable.
Unknown and ambiguous catalog selections choose no observation.

Nutrition evidence includes actual observation storage, source times, review time,
selection revision/note, and reviewed ingredient descriptions. Active selected
composition must match current preparation/description and have been available
when reviewed. Invalidated selections remain explicit but supply no composition
to arithmetic. Absence of evidence does not select an alternative automatically.

Recipe coverage reviews must belong to the requesting owner and be known by the
cutoff. Stale recipe/description contents are retained so the existing pure
assessment can report unresolved coverage. Target/profile contents must match
the selected ID/owner/revision and be available at the cutoff. Unselected policies
cannot be injected into the snapshot. No profile, target, quote, or product is
chosen implicitly.

Inputs use tuples and frozen domain values. Snapshot construction sorts unordered
evidence collections, validates duplicates, and copies the pantry into a new
immutable projection. It does not mutate a caller's pantry or maintain a stock
ledger. Legacy unmapped pantry amounts retain their finite, bounded numeric values
instead of being reinterpreted as exact reviewed quantities.

The model captures the supplied evidence, not every row in a historical database.
In particular, unknown/ambiguous price records preserve the catalog selection state,
not an archive of all rejected quotes. The future loader must supply the actual
catalog selection, latest appropriate owner review, and registered-actor context.
Current recipe contents are not a promise of historical recipe reconstruction.

## Reproducible fingerprint

Canonical JSON has schema identifier `planner-evidence-v1` and includes the entire
request, reserved algorithm version, provided values, revisions, timestamps, source
references, policies, and selection/rejection states. Dataclass fields have explicit
type tags; exact fractions use numerator/denominator pairs, timedeltas use integer
microseconds, aware timestamps normalize to UTC microseconds, and calendar dates
remain dates. Only legacy pantry float fields use explicit finite binary hex form.

Object field keys are sorted, separators are fixed, and JSON is UTF-8. Evidence,
slot, and pantry collection order is canonical; recipe instruction/ingredient order
is preserved because it is part of the recipe. Duplicate equal pantry quantities
remain separate contributions rather than being silently removed. Equivalent UTC
offsets or collection permutations give the same fingerprint. Meaningful input
changes give a different fingerprint. Any future canonical-format change must
change its schema identifier.

The fingerprint identifies provided inputs; it does not authenticate their source,
prove correctness, or claim that a plan is feasible. No live clock, random seed,
object repr, or Python process hash enters the calculation. There is currently no
snapshot persistence/import UI or benchmark runner.

## Trial behaviour

Pass `evaluate_trial(snapshot, meals)` an immutable tuple of PlannerTrialMeal values.
Assignments must uniquely match requested day/slot/candidate revisions. Every lock
must be present unchanged, including locks chronologically later than a free slot.
Trials can contain a partial set of free slots or all requested slots.

For costs, all trial recipes are scaled at their request-slot servings, combined,
and projected against original reviewed pantry once. The selected package for each
positive shortfall determines whole-package count and surplus. Standalone recipe
costs are never added together. Covered demand needs no package/quote. An empty
prefix has an internal zero-purchase baseline and does not call the nonempty
grocery preview interface with invalid input.

Unknown, ambiguous, stale, expired, future, and disallowed estimated prices leave
the affected purchase cost unresolved. Known subtotals remain separate from the
full total. A known subtotal above the budget is independently a budget violation
even if another purchase price is unknown. Allowed estimated quotes retain their
estimated status. No store stock, tax, fee, or promotion guarantee is inferred.

Unmapped pantry rows produce a blocked-input issue even for an empty prefix.
Incompatible stock/package dimensions produce explicit issues; no conversion is
guessed. Unsupported finalized grocery precision blocks that trial. Nutrition and
dietary checks still run where independently calculable. A later larger combined
selection may resolve fractional ticks, but this function does not search for it.

Nutrition uses all planned food, including pantry-covered food, with exact fractional
scaling. Results retain each scheduled day and the combined weekly scope. Missing
unconstrained nutrients remain unknown; missing constrained nutrients are issues.
Upper bounds are checked immediately. Lower bounds are checked only when all
requested slots in that daily/weekly scope are assigned. This includes lock-only
periods. Sparse/unrequested days are not fabricated as intake; an empty open prefix
has no food contributions and is not classified as meeting dietary targets.

With an explicit profile, direct exclusions block; incomplete coverage also blocks
when exclusions or soft preferences are configured. An empty profile adds no filter.
Preferred/avoided IDs remain separate signals with no score. Repeat-cap violations
are reported without changing any assignment. Issues are deduplicated and sorted
by stable code/detail for repeatability.

`TrialEvaluation.admissible` means this tentative selection has no reported issue
and a known purchase estimate. It does not mean every requested slot is filled,
that the final independent audit passed, or that this is the best candidate.
The shopping estimate exposes package counts/costs/surplus; nutrition scopes and
dietary assessments retain their independent coverage. Source evidence remains
available in the immutable snapshot. No plan-generation function is implemented.

## Verification and next step

```sh
.venv/bin/python -B -m unittest discover -s tests -v
```

The 30 new tests cover frozen values, canonical order/UTC equivalence, fingerprint
sensitivity, legacy floats, candidate/revision/owner/policy validation, actual
storage chronology, nutrition selection eligibility, combined stock/package
accounting, zero purchases, empty prefixes, unmapped stock, missing products,
all rejected price states, estimated-price policy, budget/repeat caps, dimensions,
fractional precision, daily/weekly period closure, missing nutrients, exclusions,
partial soft coverage, stale reviews, immutable locks, independent issue reporting,
and unchanged inputs. Synthetic nutrient/price values are arithmetic fixtures only.

Pure deterministic selection and an independent final audit now use these frozen
inputs; see [GREEDY_IMPLEMENTATION.md](GREEDY_IMPLEMENTATION.md). The latest suite
passes 559 tests. Authorized database loading and `/planner` are now implemented;
see [PLANNER_UI.md](PLANNER_UI.md). Separate confirmation and atomic saving are
implemented; see [PLANNER_SAVING.md](PLANNER_SAVING.md). Benchmark measurements remain planned.
