"""Offline source catalog and exact review validation; never creates mappings or DBs."""
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re

from quantities import Quantity, UNITS
from recipes import Recipe, RecipeIngredient, RecipeProvenance


PILOT_SLUGS = ('chapati-kenyan', 'arroz-con-coco', 'cachapas', 'miso-soup', 'pizza-margherita')
DATA_PATH = Path(__file__).resolve().parent / 'data' / 'unitools' / 'full_recipes.json'
BUNDLE_SHA256 = '727d8fde25e5643eccaeabf9b84f43bf4e0ad516910b4075926e503fe0d7c3a3'
REFERENCE = 'https://theunitools.com/data/unitools-recipes-v1.json#'


@lru_cache(maxsize=1)
def load_library():
    """Load one pinned offline snapshot lazily; callers must not mutate shared data.

    Caching avoids parsing the 3 MB bundle on each browse/detail request. Updating
    this versioned source bundle requires an app restart, never a background job.
    """
    raw = DATA_PATH.read_bytes()
    if len(raw) > 4194304:
        raise ValueError('Recipe source bundle exceeds its size limit.')
    if hashlib.sha256(raw).hexdigest() != BUNDLE_SHA256:
        raise ValueError('Recipe source bundle differs from the reviewed snapshot.')
    bundle = json.loads(raw)
    slugs = [row['slug'] for row in bundle['recipes']]
    if bundle['license'] != 'CC BY-SA 4.0' or len(slugs) != 501 or len(set(slugs)) != 501:
        raise ValueError('Recipe source bundle does not match the supported catalog.')
    return bundle


def source_fingerprint(bundle, source):
    """Bind review to the original recipe, nutrition and dataset provenance."""
    return hashlib.sha256(json.dumps((bundle['version'], bundle['source_sha256'], source),
                                    sort_keys=True).encode()).hexdigest()


def source_slug(reference):
    """Only link known public source records, never browser-supplied URLs."""
    return next((row['slug'] for row in load_library()['recipes'] if reference == REFERENCE + row['slug']), None)


def blank_review(source):
    # Unsupported units remain blank; even piece/clove mappings need explicit review.
    return {'name': source['name']['en'] + ' (reviewed adaptation)', 'lines': [
        {'ingredient_id': '', 'amount': str(line['quantity']) if line['unit'] in UNITS else '',
         'unit': line['unit'] if line['unit'] in UNITS else '', 'review_note': ''}
        for line in source['ingredients']]}


def read_review(form, source):
    keys = ('ingredient_id', 'amount', 'unit', 'review_note')
    columns = {key: [str(value).strip() for value in form.getlist(key)] for key in keys}
    if any(len(values) != len(source['ingredients']) for values in columns.values()):
        raise ValueError('Review every original ingredient line exactly once; no omitted or extra lines.')
    return {'name': str(form.get('name', '')).strip(),
            'lines': [dict(zip(keys, row)) for row in zip(*columns.values())]}


def review_digest(values):
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


def build_reviewed_recipe(bundle, source, values, *, recipe_id, actor, ingredient_ids):
    """Only complete user-reviewed amounts become a private, proportionally scaled recipe."""
    if not 1 <= len(values['name']) <= 200:
        raise ValueError('Enter a recipe name of 1–200 characters.')
    if len(values['lines']) != len(source['ingredients']):
        raise ValueError('Review every original ingredient line.')
    lines = []
    for number, (line, original) in enumerate(zip(values['lines'], source['ingredients']), 1):
        if line['ingredient_id'] not in ingredient_ids:
            raise ValueError(f'Line {number}: choose an existing canonical ingredient and preparation state.')
        if not re.fullmatch(r'[0-9]{1,19}(?:\.[0-9]{1,6})?', line['amount']):
            raise ValueError(f'Line {number}: enter an exact positive decimal quantity.')
        if not 1 <= len(line['review_note']) <= 1000:
            raise ValueError(f'Line {number}: explain the identity, preparation state and amount/unit review.')
        quantity = Quantity.from_amount(line['ingredient_id'], line['amount'], line['unit'])
        if quantity.ticks > 2**63 - 1:
            raise ValueError(f'Line {number}: quantity exceeds the database integer capacity.')
        lines.append(RecipeIngredient(quantity,
            f"UniTools source line {number} ({original['id']}); reviewed adaptation: {line['review_note']}"))
    provenance = RecipeProvenance('imported', bundle['attribution'], REFERENCE + source['slug'],
        f"CC BY-SA 4.0; https://creativecommons.org/licenses/by-sa/4.0/ . "
        f"Adapted from UniTools {bundle['version']}; source SHA-256 {bundle['source_sha256']}. "
        'Canonical identities, preparation and quantities reviewed by the local user. '
        'All imported lines use proportional scaling; source damped/fixed rules are not implemented. '
        'Publisher macros describe the original source only and are not imported nutrition for this adaptation.')
    return Recipe(recipe_id, values['name'], actor, source['baseServings'], tuple(lines),
                  tuple(step['text']['en'] for step in source['steps']), provenance, 'private')
