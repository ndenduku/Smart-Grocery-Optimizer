# UniTools recipe audit — November 27, 2026

Decision: promising as a **curated recipe source with estimated macros**, not a
drop-in bulk import. No recipe importer, nutrition schema change or application
database write was performed during this audit.

## Source and reproducibility

- Publisher: [UniTools open data](https://theunitools.com/en/data).
- File: [unitools-recipes-v1.json](https://theunitools.com/data/unitools-recipes-v1.json).
- Downloaded document version: **2.0.0**, generated **2026-09-02**. The filename
  still contains `v1`; do not infer the document version from that filename.
- Size: **2,733,812 bytes**. SHA-256:
  `41fdc0572b7272ca557d2df22a0fac1cc1f18146e97ebd2c8258c395daf87d8a`.
- Source attribution: **UniTools — theunitools.com**. Recipe data is declared
  **CC BY-SA 4.0**. Preserve attribution, license references and changes; comply
  with applicable share-alike requirements when distributing adaptations. This
  report does not conclude that all application code must use that license.
- The publisher says nutrition is calculated from ingredients, not measured.
  Individual recipe pages have been retired; preserve the dataset version/hash,
  recipe slug and landing page rather than promising working recipe-page URLs.
- Photo licenses vary and some are blank/ambiguous. Do not import photos in the
  initial version; review each photo's rights independently if added later.

The JSON was fetched to a temporary file with a 30-second curl limit and 5 MiB
download cap. Python standard-library analysis read that file without loading
the app or opening any database. The raw dataset was not copied into this repo.

## Whole-file structural checks

| Check | Finding |
| --- | ---: |
| Recipes / unique slugs | 501 / 501 |
| Countries / categories | 127 / 10 |
| Ingredient lines / source ingredient IDs | 5,404 / 755 |
| Instruction steps | 3,242 |
| Recipes with four finite, nonnegative macro/calorie fields | 501 |
| Recipes with positive base serving yields and English names/steps | 501 |
| Serving yield range | 2–20 |
| Recipes with at least one missing/nonpositive quantity | 379 |
| Null-quantity ingredient lines | 414 |
| Recipes using units outside the current app's explicit units | 501 |
| Recipes with non-linear or fixed scaling | 501 |
| Fully quantified, supported-unit, all-linear recipes ready unchanged | 0 |
| Source ingredient IDs with more than one English label | 217 |

Every recipe has `calories`, `protein`, `fat` and `carbs` under
`nutritionPerServing`. No recipe provides fiber there. Energy ranges from
110–1,480 kcal/serving; protein 1–78g, fat 2–82g and carbohydrate 2–108g. None of
the four fields is zero in this snapshot. These ranges establish field coverage,
not dietary suitability or independent nutrition accuracy.

A coarse screen compared calories to `4 × protein + 4 × carbs + 9 × fat`, flagging
differences over the larger of 50 kcal or 20% of reported calories. No record was
flagged. This is only a broad consistency screen: rounding, fiber and calculation
method affect energy, and passing does not validate the ingredients or servings.
No per-ingredient nutrient database references or reproducible calculation method
were provided in the inspected record schema, so independent recalculation is
not established.

## Quantity and identity compatibility

Observed unit counts: g 1,858; ml 597; kg 166; l 48; piece 1,199; tbsp 458;
toTaste 414; tsp 370; clove 187; pinch 64; sprig 31; slice 12. Numeric quantity
types were 4,841 integers and 149 decimals, plus the 414 null values. A future
parser should use decimal strings/exact values rather than binary floats.

Current app units are mg/g/kg, ml/l and each. Teaspoon/tablespoon conversions need
an explicit volume convention. Count-like units need reviewed identities and
bases. None authorizes mass-volume conversion or assumptions about edible grams.
Unknown amounts must not become zero or disappear from grocery completeness.

Scaling modes: 2,960 linear lines, 1,956 damped, 488 fixed. Every recipe has at
least one damped/fixed line, whereas the app currently scales all recipe
quantities proportionally. Do not silently drop source scaling rules or claim
source macros remain valid after changing ingredient proportions.

Most importantly, source IDs are not safe canonical ingredient IDs. For example,
`pepper` is used for black pepper and bell pepper; `rice` covers cooked rice and
several rice varieties. `stock`, `butter` and `onion` also cover alternatives or
combinations. The 217 multi-label IDs include both harmless wording differences
and materially different foods. Match each line's full name, note and preparation
state explicitly; never merge all instances merely because their source ID agrees.

## Thirty-record sample

Sampling was deterministic, not a random accuracy estimate: sort recipe slugs by
their SHA-256 digest; take the first record in each of the ten sorted categories;
then fill to 30 with new countries in that same order. This produced 29 countries
across all ten categories (two initial categories selected different Serbian
recipes). Review covered quantities, unit/scaling compatibility and macro/yield
fields. It was not cooking validation, a nutrition reanalysis, or a line-by-line
semantic review of every instruction.

All 30 have valid structural macro/yield/text fields and unit/scaling work to do;
22 contain unquantified ingredients. The following table identifies the exact
sample so a later importer review can reproduce it.

| Recipe slug | Country | Category | Base servings | Unquantified ingredient? |
| --- | --- | --- | ---: | --- |
| sel-roti | NP | bread | 8 | No |
| shakshuka-tunisian | TN | breakfast | 4 | Yes |
| papanasi | RO | dessert | 6 | No |
| suutei-tsai | MN | drink | 6 | No |
| gibanica | RS | main | 10 | Yes |
| schwaebischer-kartoffelsalat | DE | salad | 4 | Yes |
| ajvar | RS | sauce | 10 | Yes |
| colcannon | IE | side | 6 | Yes |
| bitterballen | NL | snack | 8 | Yes |
| harira | MA | soup | 6 | Yes |
| kleicha | IQ | dessert | 12 | No |
| musakhan | JO | main | 6 | Yes |
| mantu-afghan | AF | main | 5 | Yes |
| struklji | SI | dessert | 8 | No |
| roti-canai | MY | bread | 6 | No |
| jasha-maroo | BT | main | 4 | Yes |
| goi-cuon | VN | snack | 4 | Yes |
| borshch-ukrainskyi | UA | soup | 6 | Yes |
| langos | HU | snack | 4 | No |
| tiramisu | IT | dessert | 6 | Yes |
| joojeh-kabab | IR | main | 5 | Yes |
| capitaine-braise | ML | main | 4 | Yes |
| hainanese-chicken-rice | SG | main | 4 | Yes |
| salata-aswad | SD | salad | 5 | Yes |
| bunny-chow | ZA | main | 4 | Yes |
| pique-macho | BO | main | 4 | Yes |
| doro-wat | ET | main | 6 | Yes |
| doubles | TT | breakfast | 6 | Yes |
| butter-tarts | CA | dessert | 12 | No |
| tacos-al-pastor | MX | main | 4 | Yes |

## Implementation recommendation

1. Start with five reviewed pilot recipes before expanding to 20–30. Choose
   manageable ingredient lists that overlap priced products. Do not prelabel any
   record as ready merely because its title looks simple.
2. Build a source-recipe preview/draft layer that preserves original text, yield,
   macros, version, slug, attribution and scaling metadata. Unresolved imports
   must remain outside the planner's accepted recipe pool.
3. Review canonical identity, preparation state and exact usable quantity for
   every required line. Explicitly resolve ambiguous units and unmeasured
   ingredients. Do not seed personal ingredient mappings automatically.
4. Keep publisher-reported macros separate from the existing ingredient-derived
   nutrition service. The current observation schema is ingredient-based and
   cannot honestly store these as ingredient nutrition. Recipe-level evidence
   needs revision/source binding and invalidation rules before planner use.
   Fiber remains unknown, not zero.
5. Preserve the source's base recipe first. For source nonlinear scaling, either
   support the rule with defined semantics or explicitly review an adapted recipe
   with its own nutrition calculation. Do not label an adaptation with unchanged
   source macros automatically.
6. Confirm a reviewed recipe, scale its accepted servings, generate a checklist
   and price supported packages. A usable recipe dataset does not ensure that
   the limited Open Prices catalog covers every ingredient.

No packages or persistent data were changed; no demo or solver was started.
Application tests were not rerun: this was data research and documentation only.
The existing application baseline remains 732 passing tests from the prior step.
