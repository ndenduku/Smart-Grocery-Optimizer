# Local recipe recommendations — first MLE slice

Open **Recipes for you** (`/recommendations`). Set source dietary restrictions,
optional ingredient-text/country/category preferences, then request suggestions.
“I'd choose this” and “Not for me” are explicit binary feedback, not clicks,
nutrition labels, cooking events or inferred ratings. Previously rated recipes
are omitted from new suggestions, while eligible positive choices stay in
**Recipes you liked** with links to their instructions and import review. A like
can be changed to “Not for me” without clearing other feedback. If current dietary
checks make a liked recipe ineligible, its card is hidden with a count but the
feedback is retained; it can return when restrictions change. Exhausting discovery
does not empty the liked section. Likes remain bounded by the existing 200-choice
browser retention policy, and clearing history also clears these retained likes.
This is a source discovery feature; source
review/import and package pricing are still required for grocery planning.

## Task, dataset and model

Prediction target: whether this local user explicitly says they would choose a
source recipe. The candidate collection is the existing 501-record UniTools
snapshot. Training labels come only from the user's submitted browser feedback;
unselected recipes are not negatives. No synthetic choices are installed as user
history, no pre-trained preference model is shipped, and no historical meal-plan
or browsing activity is silently converted into labels.

Cold start uses explicit preference matches with stable recipe-name ties. The
experimental learned model activates with eight distinct current-source choices,
including at least three of each response. This is an engineering threshold for
a prototype, not evidence of sufficient statistical accuracy. Sparse/one-class
feedback keeps the baseline active.

`recipe-logistic-v1` is regularized binary logistic regression implemented with
the Python standard library. `ingredient-metadata-hash256-v1` creates binary
hashed ingredient-word, country and category features plus six scaled/clipped
source time/macro features and an intercept (263 weights). Source IDs and titles
are not model features. Stable SHA-256 hashing avoids Python's randomized hash.
Source macros are reference estimates, not nutrition constraints.

Training uses fixed-order SGD, zero initialization, 40 passes, initial learning
rate 0.4 with epoch decay, and L2 0.01 (excluding the intercept). Learned ranking
is 70% model score plus 30% explicit preference score. Scores are not calibrated
probabilities of enjoyment. Explanations identify direct preference-text matches
and model use; they are not causal explanations of individual model weights.

## Hard dietary boundary

All selected source restrictions must pass fingerprint-bound editorial or exact
ingredient-rule screening **before** ranking. Explicit exclusions and
unknown/stale reviews are ineligible; a high model score, preference or old like
cannot override them. All 501 sources now have assessments (25 editorial, 476
rule-derived); unresolved ingredients still mean constrained suggestions can be
few or empty. See DIETARY_SOURCE_COVERAGE.md for rule provenance and counts. Restrictions are
never relaxed automatically.

These are listed-source-ingredient checks, not product-label or cross-contact
certification. Tree-nut screening does not cover coconut. Existing local planner
profiles use canonical ingredient IDs and are not silently mapped onto source
ingredients; the user selects source restrictions here. Imported adaptations
still need their own ingredient reviews and planner policies.

## Evaluation and reproducibility

With at least 12 retained choices and both labels in the earlier training portion,
the final fifth (at least two choices) is held out. Duplicate source IDs are
rejected; only the latest explicit response per source is retained. The split is
ordered by the retained browser feedback sequence, not trusted server timestamps.
Held-out labels never train the evaluated model. Live ranking then fits a separate
model on all retained choices.

Reports compare classifier log loss against a smoothed training-choice-rate
baseline, and NDCG@5 against explicit-preference ranking with recipe-name ties.
The evaluation candidate set is the held-out explicit choices, not the entire
catalog and not a dietary feasibility test. No positive holdout labels means
NDCG is undefined, not zero. Small, self-selected, browser-reported feedback has
exposure/selection bias; these metrics do not establish real-user improvement.
They do not automatically select a winning model.

The downloadable JSON report contains model/feature versions, hyperparameters,
data fingerprint, source snapshot hashes, applied preferences/restrictions and
diagnostic metrics. Model weights are ephemeral, not a deployed model artifact;
the same version, source snapshot and retained ordered feedback reproduce the fit.

`recommendation_evaluation.py` defines the versioned synthetic mechanics fixture.
Its consistent-preference case reports model/baseline log loss of approximately
0.0913/0.6991 and NDCG@5 1.0000/0.4982. Reversing only held-out preferences reports
log loss 2.4397/0.6885 and NDCG@5 0.3191/0.7366. These demonstrate both success and
failure of the mechanism, **not measured quality for real users**.

## Storage, resources and limits

Feedback/preferences are stored in browser localStorage, scoped to the existing
local database/profile. They are submitted to this local server only on an
explicit update/feedback request, validated against current source fingerprints,
and not written to SQLite or model files. Changed/unavailable sources are dropped
with a visible count. Clear history removes the browser's retained choice data;
preferences remain. Browser/site-data removal also loses history. There is no
account synchronization or authentication; local namespace scoping is not a
security boundary for a shared multi-user deployment. Successful server responses
persist validated state; unsupported remembered restrictions are not silently
restored as partial choices. Without JavaScript, feedback survives submitted
pages but not a fresh page load. Multi-tab write reconciliation is not implemented.

No training on GET, automatic tracking, notifications or background jobs. At most
200 distinct choices, 1,000 source candidates and 12 displayed results are allowed;
the current UI requests nine. A fit uses fixed work and 263 weights. At most two
fits run per update (held-out diagnostic and live model); a nonblocking per-process
lock returns HTTP 429 rather than launching concurrent recommendation work.
Computation uses a request worker thread, no native ML library, GPU, OR-Tools or
child process. These are work/concurrency bounds, not OS CPU/RAM quotas. No paid
service, new package, migration or personal database edit is required.

Browser persistence, report download, focus/mobile behavior and real preference
quality still require manual review. Future MLE work includes genuine consented
interaction datasets, better exposure-aware evaluation, account-scoped durable
history, model persistence/monitoring and controlled comparison of candidates.
Collaborative filtering and production recommendation quality are not implemented.

## Verification commands

November 30, 2026: all **824 tests passed** in 36.343 seconds. The 23 focused
recommendation checks now include discovery exhaustion retaining linked likes,
feedback changes, and dietary exclusion/restoration without erasing feedback.
HTTP fixtures were corrected to omit unchecked checkboxes like an actual browser.
The local walkthrough server was restarted for review of this fix; browser
acceptance of the liked section is still pending. Existing localStorage records
need no conversion: open `/recommendations` and update to reuse them.

November 29, 2026: all **820 tests passed** in 39.766 seconds, including nineteen
new recommendation model/HTTP checks. Browser JavaScript passed syntax checking;
the synthetic evaluation CLI completed successfully. Checks cover deterministic
training, held-out-label separation, cold start/class support, bounded workloads,
authoritative eligibility, stale/malformed history, signed feedback, owner-scoped
forms/storage keys, no-network/read-only behavior, HTTP 429 for busy fitting and
legacy setup gates. The app remains stopped; actual browser persistence and
download behavior are not yet accepted.

```sh
.venv/bin/python -B -m unittest discover -s tests -p 'test_recipe_recommendations.py' -v
node --check static/recommendations.js
.venv/bin/python -B recommendation_evaluation.py
.venv/bin/python -B -m unittest discover -s tests -v
```
