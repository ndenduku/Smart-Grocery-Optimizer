# UniTools recipe data

Attribution: **UniTools — theunitools.com**.

Source: https://theunitools.com/data/unitools-recipes-v1.json
Landing page: https://theunitools.com/en/data
Source version: 2.0.0, generated September 2, 2026.
Source SHA-256: `41fdc0572b7272ca557d2df22a0fac1cc1f18146e97ebd2c8258c395daf87d8a`.

The full 501-record collection and retained five-record pilot selection use the source data license,
**Creative Commons Attribution-ShareAlike 4.0 International**:
https://creativecommons.org/licenses/by-sa/4.0/legalcode

Changes: the initial pilot selected five recipes from 501. `full_recipes.json`
includes all 501, placing those five first, and preserves country metadata.
Both bundles remove photo metadata and retain recipe fields, original amounts,
scaling metadata and publisher-reported nutrition. Dataset provenance fields
were added. The full bundled artifact SHA-256 is
`727d8fde25e5643eccaeabf9b84f43bf4e0ad516910b4075926e503fe0d7c3a3`.
No photos are bundled. This notice applies to the recipe data selection, not an
assertion of a new license for unrelated application code.

`starter_reviews.json` adds project-curated ingredient identities/preparation
states and explicit measured recipe adaptations, including edited salt/sugar/
miso/wakame quantities and a 15 ml metric tablespoon convention for oil. These
are declared recipe choices, not independently established source conversions.
The adapted definitions retain the source data's CC BY-SA 4.0 attribution and
applicable share-alike terms. Publisher macros do not validate these adaptations.

Nutrition is publisher-calculated and has not been independently validated.
Imported local recipes are explicit user-reviewed adaptations. Preserve source
attribution/license and identify changes when sharing applicable adaptations.

`editorial_dietary_reviews.json` preserves editorial source-ingredient screening for 25 recipes,
including explicit unknown states and a correction for vegan-labelled gallo
pinto listing eggs. These annotations are project judgments about listed source
ingredients, not publisher certification, independent cooking/nutrition
validation or packaged-product allergen/cross-contact verification. Applicable
adapted recipe data and annotations retain CC BY-SA 4.0 attribution/share-alike.

`ingredient_screening_rules.json` adds exact ingredient-name and preparation-note
facts. `dietary_reviews.json` now combines those 25 editorial reviews with 476
reproducible rule-derived assessments. These are not 501 independent human
reviews. Publisher labels never supply approval; unknown compounds and notes
remain unresolved. The data annotations retain applicable CC BY-SA 4.0 terms.
