# Searchable offline recipe library

Open **Recipe library** in the navigation. `/recipe-library` now contains all
501 UniTools source recipes from 127 countries, with 24 cards per page. These are
source candidates, not automatically approved local planning recipes. The new
photo-free bundle is 3,152,083 bytes; it is loaded lazily and cached once per app
process. Browsing needs no network, package installation, database migration or
background service. Existing recipe schema version 3 and
a registered server-selected owner are required. The full local app stays on
schema version 8; ordinary page visits do not upgrade it.

## Source data and license

Source: **UniTools — theunitools.com**, dataset version 2.0.0 generated September
2, 2026. The source dataset hash and attribution are retained in the bundle and
imported provenance. See [the audit](RECIPE_DATASET_AUDIT.md) and
[data notice](../data/unitools/NOTICE.md). The source and bundled data selection
use CC BY-SA 4.0, with applicable attribution and share-alike obligations. No
photos are included, because their licenses differ. This does not declare a new
license for unrelated application code.

Original instructions, yield, source quantities/units, notes, scaling rules and
publisher macros remain visible. Source ingredient IDs are descriptive metadata,
never automatic canonical identity matches. Recipes do not link to the retired
individual UniTools pages; source references use the dataset URL and recipe slug.

## Browsing and dietary filters

Search matches English/native recipe names, summaries, ingredient names and
ingredient notes. Filters combine category, country, difficulty, maximum reported
prep-plus-cooking time and minimum source protein. Sort by name, time or source
protein. Filter values travel in the URL, including pagination; no dietary
preferences or personal profiles are saved by browsing. Invalid/duplicate
restriction values return an error with no results rather than falling back to
unrestricted browsing.

Eating patterns support vegetarian, vegan, pescatarian and listed gluten
ingredients. Ingredient restrictions support milk/dairy, eggs, peanuts, tree nuts,
soy, fish, shellfish and sesame. Every selected restriction must match. Tree nuts
cover almonds, Brazil nuts, cashews, hazelnuts, macadamias, pecans, pine nuts,
pistachios and walnuts; coconut is outside this filter's scope.

The `dietary_reviews.json` manifest now contains **501 source assessments**:
25 preserved editorial reviews and 476 reproducible exact-ingredient-rule
assessments. Every restriction has an explicit matches/excluded/uncertain state
and a note. Reviews bind to the exact source fingerprint and dataset hash;
changed/missing evidence becomes unknown. Optional ingredients and garnishes are
not silently removed. Unspecified compounds/oils and cheese rennet can leave
individual restrictions unresolved. These are listed-source-ingredient checks,
not cooking validation, product-label verification or allergen/cross-contact
certification. Actual brands and adaptations require fresh checks.

`ingredient_screening_rules.json` defines exact ingredient-name facts and allowed
preparation notes. `editorial_dietary_reviews.json` preserves the original manual
batch. The explicit development command `.venv/bin/python -B dietary_screening.py`
rebuilds the compiled manifest offline, recording the rules version/hash. Unknown
names or notes prevent positive matches for unresolved restrictions; known
exclusions still take priority. Source IDs, publisher tags and substring guesses
do not establish dietary matches. This is deterministic evidence processing, not
a machine-learned dietary classifier or 501 independent human reviews.

For individual restrictions in this snapshot, vegetarian matches increased from
14 to 48, vegan from 11 to 20, pescatarian from 18 to 54, and listed-gluten checks
from 15 to 46. Combined restrictions can yield fewer results. All 501 recipes are
assessed, but they do not all pass every restriction. Most compound products and
unreviewed notes still require additional evidence. See DIETARY_SOURCE_COVERAGE.md.

Dietary filtering hides unknowns by default. A visible checkbox includes them as
**Needs dietary review**, while known exclusions remain hidden. The optional
publisher-label filter is separate, marked unverified, and never supplies a
screened match. Example: the source labels `gallo-pinto` vegan but lists eggs to
serve; the editorial check excludes it from vegan/egg-restricted results.

These source screens do not create canonical ingredient mappings, mark a recipe
ready for planning or enforce a local owner's saved dietary profile. The existing
ingredient-profile reviews and planner hard constraints remain separate. The
everyday starter retains its five curated adaptations; this expansion does not
insert 501 accepted recipes or fabricate package prices.

## Review and import

1. Open a candidate and inspect the original instructions and source macros.
2. Create any necessary canonical ingredients using Ingredient review. Explicitly
   choose each identity and preparation state in the source review form. The form
   does not create mappings or ingredients on your behalf.
3. Review every original ingredient line. Metric source amounts/units are copied
   into editable fields; unsupported units start blank. Enter a positive exact
   quantity in mg/g/kg, ml/l or each, plus an explanation of identity and amount
   review. No density, spoon convention, edible weight or count mapping is guessed.
   Every line is required, with no omit/add shortcut in this initial version.
4. Preview the complete adaptation. The source base yield and instructions are
   retained; imported amounts use the current app's **proportional** scaling.
   This differs from the source's damped/fixed behavior and is disclosed explicitly.
   Review whether your chosen amounts are suitable; adjust instructions through
   ordinary recipe editing after import if your adaptation requires it.
5. Explicitly confirm. One complete private recipe is saved for the configured
   owner, with review notes and source/license/change provenance. Only then can
   ordinary recipe and planner flows see it. Preview is read-only and unsaved
   reviews are not durable drafts.

The confirmation binds source fingerprint, owner, action and exact submitted
review. Altered amounts/notes/names, changed sources, app restarts or foreign-owner
tokens require another preview. Replaying a successful confirmation cannot create
duplicates. A fresh independent review can create a separate adaptation.
RecipeRepository performs the write atomically; incomplete/invalid reviews never
become partially accepted recipes.

## Nutrition boundary

The library displays original-source calories, protein, carbohydrate and fat
per serving. They are **publisher estimates**, not independently verified facts.
Fiber is absent and stays unknown. They are not written as ingredient nutrition,
not used in nutrition target calculations, and not used by planner nutrition
constraints in this version.

Imported recipes link back to the original source view for reference, including
after local ingredient/serving previews. That view always labels the estimates
as describing the original source rather than the local adaptation. Normal
ingredient-derived nutrition still depends on reviewed ingredient sources; it
will remain unknown where evidence is missing. Source macro display is not a
completed recipe-level nutrition-evidence integration. That requires a separate
revision-bound model and invalidation policy in a later step.

## Verification and limits

Current verification, November 29, 2026: **all 801 tests passed** in 37.102 seconds.
Twenty-two new checks cover all catalog pages, search, combined filters, exact
restriction handling, missing/stale reviews, contradictory publisher labels,
explicit unknown inclusion, escaped inputs, read-only/no-network HTTP browsing
and preview of sources outside the pilot. Existing import confirmation tests
remain passing, and the starter still contains only five curated adaptations.
The shared disposable fixture loads FastAPI before module-isolation mocks,
avoiding a partial Starlette import graph and false redirect failures when
running all checks together. Browser visual/keyboard review remains pending.

Historical pilot baseline: all 743 tests passed on November 27, 2026, including
the eleven focused library checks. Existing Pydantic field-attribute warnings remain.

Eleven focused tests exercise all five source previews, attribution/macro fields,
no-network/read-only browsing, unsupported-unit blanks, missing/invalid lines,
confirmation/source binding, private owner control, replay, legacy setup gates
and imported ingredient scaling with unknown nutrition. Test measurements are
explicitly synthetic, not validated cooking conversions for the real recipes.
Tests use disposable databases; personal/demo files are untouched.

The import screens and the culinary accuracy of pilot adaptations still need
human review. Existing frontend acceptance predates these screens. The demo
remains stopped and OR-Tools inactive. No personal ingredient setup or recipe
import has been performed by the agent.

```sh
.venv/bin/python -B -m unittest discover -s tests -p 'test_recipe_library.py' -v
.venv/bin/python -B -m unittest discover -s tests -p 'test_recipe_browsing.py' -v
.venv/bin/python -B -m unittest discover -s tests -v
```
