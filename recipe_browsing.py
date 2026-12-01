"""Bounded offline filters and fingerprint-bound source dietary screening.

Publisher labels are searchable metadata, not evidence that a dietary restriction
passes. Current editorial reviews or exact ingredient-rule evidence supply
listed-ingredient matches; unreviewed compounds/alternatives remain unknown. Nothing here writes a
personal dietary profile or certifies a packaged product's allergen status.
"""
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
import json
from pathlib import Path
import re
from urllib.parse import urlencode

from recipe_library import source_fingerprint


DIETS = {'vegetarian': 'Vegetarian', 'vegan': 'Vegan',
         'pescatarian': 'Pescatarian', 'gluten-free': 'Without listed gluten ingredients'}
ALLERGENS = {'milk': 'Milk / dairy', 'eggs': 'Eggs', 'peanuts': 'Peanuts',
             'tree-nuts': 'Tree nuts', 'soy': 'Soy', 'fish': 'Fish',
             'shellfish': 'Shellfish', 'sesame': 'Sesame'}
RULES = {**DIETS, **ALLERGENS}
REVIEW_PATH = Path(__file__).resolve().parent / 'data/unitools/dietary_reviews.json'
PAGE_SIZE = 24


@lru_cache(maxsize=1)
def load_dietary_reviews():
    """Read bounded precompiled source evidence, never infer diets from source IDs."""
    raw = REVIEW_PATH.read_bytes()
    if len(raw) > 2097152:
        raise ValueError('Dietary source reviews exceed their size limit.')
    data = json.loads(raw)
    if data['version'] != 1 or not 1 <= len(data['reviews']) <= 1000:
        raise ValueError('Unsupported dietary source review version.')
    seen = set()
    for review in data['reviews']:
        if review['slug'] in seen or not review['note'].strip():
            raise ValueError('Duplicate or unexplained dietary source review.')
        excluded, uncertain, matches = set(review['excluded']), set(review['uncertain']), set(review['matches'])
        if (excluded & uncertain or excluded & matches or uncertain & matches or
                (excluded | uncertain | matches) != RULES.keys()):
            raise ValueError('Invalid dietary source review rules.')
        seen.add(review['slug'])
    return data


def source_screen(bundle, source, *, manifest=None):
    """Changed source, missing evidence and ambiguous compounds fail closed."""
    manifest = load_dietary_reviews() if manifest is None else manifest
    review = next((r for r in manifest['reviews'] if r['slug'] == source['slug']), None)
    if (review is None or manifest['source_sha256'] != bundle['source_sha256'] or
            review['source_fingerprint'] != source_fingerprint(bundle, source)):
        return {'states': {rule: 'needs_review' for rule in RULES},
                'reviewed': False, 'method':'unreviewed', 'note': 'No current ingredient screening is available.'}
    return {'states': {rule: ('excluded' if rule in review['excluded'] else
                              'matches' if rule in review['matches'] else 'needs_review') for rule in RULES},
            'reviewed': True, 'method':review.get('method','editorial'), 'note': review['note']}


def restriction_status(screen, restrictions):
    """All selected restrictions must match; an explicit exclusion takes priority."""
    states = [screen['states'][r] for r in restrictions]
    return 'excluded' if 'excluded' in states else 'needs_review' if 'needs_review' in states else 'matches'


@dataclass(frozen=True)
class BrowseFilters:
    query: str = ''
    category: str = ''
    country: str = ''
    difficulty: str = ''
    diet: str = ''
    avoid: tuple = ()
    publisher_label: str = ''
    max_minutes: int | None = None
    min_protein: Decimal | None = None
    include_unknown: bool = False
    sort: str = 'name'
    page: int = 1

    @property
    def restrictions(self):
        return tuple(dict.fromkeys(((self.diet,) if self.diet else ()) + self.avoid))


def parse_filters(params, bundle):
    """Reject invalid filter IDs/bounds instead of silently dropping a restriction."""
    for key in ('q','category','country','difficulty','diet','publisher_label',
                'max_minutes','min_protein','include_unknown','sort','page'):
        if len(params.getlist(key)) > 1:
            raise ValueError(f'Choose {key.replace("_", " ")} only once.')
    def text(key, maximum=200):
        value = params.get(key, '').strip()
        if len(value) > maximum:
            raise ValueError(f'{key.replace("_", " ").capitalize()} is too long.')
        return value
    def choice(key, allowed):
        value = text(key)
        if value and value not in allowed:
            raise ValueError(f'Choose a supported {key.replace("_", " ")}.')
        return value
    def whole(key, maximum):
        value = text(key)
        if not value:
            return None
        if not re.fullmatch(r'[1-9][0-9]{0,5}', value) or int(value) > maximum:
            raise ValueError(f'{key.replace("_", " ").capitalize()} must be from 1 to {maximum}.')
        return int(value)
    avoids = tuple(params.getlist('avoid'))
    if len(avoids) != len(set(avoids)) or any(r not in ALLERGENS for r in avoids):
        raise ValueError('Choose each supported ingredient restriction once.')
    protein = text('min_protein')
    if protein and (not re.fullmatch(r'[0-9]{1,3}(?:\.[0-9])?', protein) or Decimal(protein) > 200):
        raise ValueError('Minimum source protein must be 0–200 g with at most one decimal place.')
    unknown = text('include_unknown')
    if unknown not in ('', 'yes'):
        raise ValueError('Choose whether to include recipes needing dietary review.')
    return BrowseFilters(text('q'), choice('category', {r['category'] for r in bundle['recipes']}),
        choice('country', {r['country'] for r in bundle['recipes']}),
        choice('difficulty', {'easy','medium','hard'}), choice('diet', DIETS), avoids,
        choice('publisher_label', {'vegetarian','vegan','pescatarian','gluten-free'}),
        whole('max_minutes', 1440), Decimal(protein) if protein else None, unknown == 'yes',
        choice('sort', {'name','time','protein'}) or 'name', whole('page', 100000) or 1)


def browse_library(bundle, filters):
    """Filter first, then paginate 24 cards; only source metadata enters this view."""
    rows, excluded, unknown = [], 0, 0
    manifest = load_dietary_reviews()
    for source in bundle['recipes']:
        total_time = source['prepMinutes'] + source['cookMinutes']
        if ((filters.category and source['category'] != filters.category) or
            (filters.country and source['country'] != filters.country) or
            (filters.difficulty and source['difficulty'] != filters.difficulty) or
            (filters.publisher_label and filters.publisher_label not in source['diets']) or
            (filters.max_minutes is not None and total_time > filters.max_minutes) or
            (filters.min_protein is not None and Decimal(str(source['nutritionPerServing']['protein'])) < filters.min_protein)):
            continue
        if filters.query:
            haystack = ' '.join([source['name']['en'], source.get('nativeName') or '', source['summary']['en'],
                *(i['name']['en'] + ' ' + ((i.get('note') or {}).get('en', '')) for i in source['ingredients'])]).casefold()
            if not all(term in haystack for term in filters.query.casefold().split()):
                continue
        screen = source_screen(bundle, source, manifest=manifest)
        state = restriction_status(screen, filters.restrictions)
        if filters.restrictions:
            if state == 'excluded':
                excluded += 1
                continue
            if state == 'needs_review':
                unknown += 1
                if not filters.include_unknown:
                    continue
        rows.append({'source': source, 'screen': screen, 'state': state, 'minutes': total_time})
    def rank(row):
        source = row['source']
        prefix = ((row['minutes'],) if filters.sort == 'time' else
                  (-Decimal(str(source['nutritionPerServing']['protein'])),) if filters.sort == 'protein' else ())
        return prefix + (source['name']['en'].casefold(), source['slug'])
    rows.sort(key=rank)
    pages = max(1, (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(filters.page, pages)
    return {'rows': rows[(page-1)*PAGE_SIZE:page*PAGE_SIZE], 'total': len(rows), 'pages': pages,
            'page': page, 'excluded': excluded, 'unknown': unknown}


def page_url(filters, page):
    """Carry all restriction choices through pagination without client-side state."""
    values = [('q', filters.query), ('category', filters.category), ('country', filters.country),
              ('difficulty', filters.difficulty), ('diet', filters.diet),
              ('publisher_label', filters.publisher_label), ('sort', filters.sort)]
    values += [('avoid', item) for item in filters.avoid]
    if filters.max_minutes is not None:
        values.append(('max_minutes', str(filters.max_minutes)))
    if filters.min_protein is not None:
        values.append(('min_protein', str(filters.min_protein)))
    if filters.include_unknown:
        values.append(('include_unknown', 'yes'))
    return '/recipe-library?' + urlencode([(k,v) for k,v in values if v] + [('page', str(page))])
