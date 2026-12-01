"""Offline browsing, conservative restriction semantics and real disposable HTTP flows."""
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from starlette.datastructures import QueryParams
from recipe_browsing import (BrowseFilters, browse_library, load_dietary_reviews,
                             page_url, parse_filters, restriction_status, source_screen)
from recipe_library import load_library, source_slug, REFERENCE
import test_recipe_library as library_ui


class SourceBrowsingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle = load_library()
        cls.sources = {r['slug']: r for r in cls.bundle['recipes']}

    def test_full_catalog_has_501_unique_linkable_sources(self):
        self.assertEqual(len(self.sources), 501)
        for slug in self.sources:
            self.assertEqual(source_slug(REFERENCE + slug), slug)
        self.assertIsNone(source_slug(REFERENCE + 'not-a-real-source'))

    def test_all_pages_cover_catalog_once_with_bounded_cards(self):
        found = []
        for page in range(1, 22):
            result = browse_library(self.bundle, BrowseFilters(page=page))
            self.assertEqual(result['total'], 501)
            self.assertLessEqual(len(result['rows']), 24)
            found.extend(r['source']['slug'] for r in result['rows'])
        self.assertEqual(len(set(found)), 501)
        self.assertEqual(len(found), 501)
        self.assertEqual(browse_library(self.bundle, BrowseFilters(page=999))['page'], 21)

    def test_search_covers_names_ingredients_and_notes_case_insensitively(self):
        result = browse_library(self.bundle, BrowseFilters(query='RATATOUILLE'))
        self.assertEqual([r['source']['slug'] for r in result['rows']], ['ratatouille'])
        result = browse_library(self.bundle, BrowseFilters(query='bonito'))
        self.assertIn('miso-soup', [r['source']['slug'] for r in result['rows']])
        result = browse_library(self.bundle, BrowseFilters(query='wiped washed'))
        self.assertIn('miso-soup', [r['source']['slug'] for r in result['rows']])

    def test_filters_combine_country_category_difficulty_time_and_protein(self):
        filters = BrowseFilters(country='FR', category='main', difficulty='easy',
                                query='ratatouille', max_minutes=180, min_protein=Decimal('0'))
        result = browse_library(self.bundle, filters)
        self.assertEqual(result['total'], 1)
        self.assertEqual(result['rows'][0]['source']['slug'], 'ratatouille')
        self.assertEqual(browse_library(self.bundle, replace(filters, max_minutes=1))['total'], 0)
        self.assertEqual(browse_library(self.bundle, replace(filters, min_protein=Decimal('200')))['total'], 0)

    def test_numeric_sorts_are_deterministic(self):
        times = browse_library(self.bundle, BrowseFilters(sort='time'))['rows']
        self.assertEqual([r['minutes'] for r in times], sorted(r['minutes'] for r in times))
        protein = browse_library(self.bundle, BrowseFilters(sort='protein'))['rows']
        values = [r['source']['nutritionPerServing']['protein'] for r in protein]
        self.assertEqual(values, sorted(values, reverse=True))

    def test_current_manifest_has_501_source_bound_assessments_and_25_editorial_reviews(self):
        manifest = load_dietary_reviews()
        self.assertEqual(len(manifest['reviews']), 501)
        self.assertEqual(sum(r['method']=='editorial' for r in manifest['reviews']),25)
        for review in manifest['reviews']:
            self.assertTrue(source_screen(self.bundle, self.sources[review['slug']])['reviewed'])

    def test_vegan_publisher_conflict_is_excluded_even_with_unknowns_enabled(self):
        source = self.sources['gallo-pinto']
        self.assertIn('vegan', source['diets'])
        screen = source_screen(self.bundle, source)
        self.assertEqual(screen['states']['vegan'], 'excluded')
        self.assertEqual(screen['states']['eggs'], 'excluded')
        for include in (False, True):
            result = browse_library(self.bundle, BrowseFilters(diet='vegan', query='gallo pinto', include_unknown=include))
            self.assertNotIn('gallo-pinto', [r['source']['slug'] for r in result['rows']])

    def test_unknown_hidden_by_default_and_explicitly_included(self):
        strict = browse_library(self.bundle, BrowseFilters(diet='vegan', query='misir wat'))
        self.assertEqual(strict['total'], 0)
        self.assertEqual(strict['unknown'], 1)
        result = browse_library(self.bundle, BrowseFilters(diet='vegan', query='misir wat', include_unknown=True))
        self.assertEqual(result['total'], 1)
        self.assertEqual(result['rows'][0]['state'], 'needs_review')
        result = browse_library(self.bundle, BrowseFilters(diet='vegan'))
        self.assertGreater(result['total'], 0)
        self.assertTrue(all(r['state'] == 'matches' for r in result['rows']))

    def test_multiple_restrictions_are_all_required(self):
        self.assertEqual(browse_library(self.bundle, BrowseFilters(query='hummus', diet='vegan', avoid=('sesame',)))['total'], 0)
        result = browse_library(self.bundle, BrowseFilters(query='ratatouille', diet='vegan', avoid=('eggs','milk','sesame')))
        self.assertEqual(result['total'], 1)
        self.assertEqual(result['rows'][0]['state'], 'matches')
        screen = source_screen(self.bundle, self.sources['miso-soup'])
        self.assertEqual(restriction_status(screen, ('milk','fish')), 'excluded')

    def test_compound_uncertainty_never_inherits_publisher_vegetarian_tag(self):
        source = self.sources['pizza-margherita']
        self.assertIn('vegetarian', source['diets'])
        screen = source_screen(self.bundle, source)
        self.assertEqual(screen['states']['vegetarian'], 'needs_review')
        self.assertEqual(screen['states']['milk'], 'excluded')
        self.assertEqual(screen['states']['gluten-free'], 'excluded')

    def test_review_manifest_requires_explicit_outcome_for_every_rule(self):
        data = deepcopy(load_dietary_reviews())
        data['reviews'][0]['matches'] = []
        import json
        with patch('pathlib.Path.read_bytes', return_value=json.dumps(data).encode()):
            with self.assertRaises(ValueError):
                load_dietary_reviews.__wrapped__()

    def test_stale_source_notes_ingredients_and_macros_invalidate_screen(self):
        for field in ('ingredients', 'nutritionPerServing', 'diets'):
            source = deepcopy(self.sources['ratatouille'])
            if field == 'ingredients':
                source[field][0]['note'] = {'en': 'Or butter', 'ru': ''}
            elif field == 'nutritionPerServing':
                source[field]['protein'] += 1
            else:
                source[field] = []
            screen = source_screen(self.bundle, source)
            self.assertFalse(screen['reviewed'])
            self.assertEqual(set(screen['states'].values()), {'needs_review'})

    def test_missing_reviews_and_changed_bundle_never_inherit_tags(self):
        source = self.sources['gazpacho']
        self.assertIn('vegan', source['diets'])
        self.assertEqual(source_screen(self.bundle, source)['states']['vegan'], 'needs_review')
        bundle = dict(self.bundle, source_sha256='changed')
        self.assertEqual(source_screen(bundle, self.sources['ratatouille'])['states']['vegan'], 'needs_review')

    def test_source_label_filter_is_separate_from_screened_matching(self):
        result = browse_library(self.bundle, BrowseFilters(publisher_label='vegan'))
        self.assertEqual(result['total'], 45)
        strict = browse_library(self.bundle, BrowseFilters(publisher_label='vegan', diet='vegan'))
        self.assertLess(strict['total'], result['total'])

    def test_invalid_filter_values_and_duplicate_restrictions_are_rejected(self):
        for query in ('diet=keto', 'avoid=unknown', 'avoid=milk&avoid=milk', 'country=XX', 'category=other',
                      'difficulty=expert', 'max_minutes=-1', 'max_minutes=1441', 'min_protein=NaN',
                      'min_protein=201', 'min_protein=0.01', 'page=0', 'include_unknown=true', 'sort=cost',
                      'diet=vegan&diet=vegetarian', 'include_unknown=&include_unknown=yes'):
            with self.subTest(query=query), self.assertRaises(ValueError):
                parse_filters(QueryParams(query), self.bundle)

    def test_pagination_preserves_every_restriction_and_encoded_search(self):
        filters = BrowseFilters(query='rice & beans', diet='vegan', avoid=('milk','eggs'),
                                include_unknown=True, min_protein=Decimal('10.5'), max_minutes=60,
                                publisher_label='vegan', sort='protein')
        url = page_url(filters, 2)
        params = QueryParams(urlsplit(url).query)
        self.assertEqual(parse_filters(params, self.bundle), replace(filters, page=2))


class RecipeBrowsingHTTPTests(unittest.TestCase):
    setUp = library_ui.RecipeLibraryTests.setUp
    request = library_ui.RecipeLibraryTests.request
    fields = library_ui.RecipeLibraryTests.fields
    path_for = library_ui.RecipeLibraryTests.path_for
    preview = library_ui.RecipeLibraryTests.preview

    def test_browsing_is_readonly_offline_and_paginates(self):
        original = self.path.read_bytes()
        with patch('urllib.request.OpenerDirector.open', side_effect=AssertionError('No network')):
            status, _, body = self.request('GET', '/recipe-library')
            self.assertEqual(status, 200, body)
            self.assertIn('501 source recipes', body)
            self.assertEqual(body.count('<article class="task-card">'), 24)
            self.assertIn('aria-label="Recipe library pages"', body)
            status, _, body = self.request('GET', '/recipe-library', query={'page':'21'})
            self.assertEqual(status, 200, body)
            self.assertEqual(body.count('<article class="task-card">'), 21)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.repository.list_visible(acting_owner_id='alice'), ())

    def test_vegan_filter_and_unknown_toggle_are_explicit(self):
        status, _, body = self.request('GET', '/recipe-library', query={'diet':'vegan', 'q':'misir wat'})
        self.assertEqual(status, 200, body)
        self.assertIn('0 recipes found', body)
        self.assertNotIn('<article class="task-card">', body)
        status, _, body = self.request('GET', '/recipe-library', query={'diet':'vegan', 'q':'misir wat','include_unknown':'yes'})
        self.assertEqual(status, 200, body)
        self.assertIn('Needs dietary review — not a confirmed match', body)

    def test_invalid_restriction_shows_error_not_unrestricted_recipes(self):
        status, _, body = self.request('GET', '/recipe-library', query={'avoid':'unsupported'})
        self.assertEqual(status, 400, body)
        self.assertIn('No recipes are shown until the filters are corrected', body)
        self.assertNotIn('<article class="task-card">', body)

    def test_filter_text_is_escaped(self):
        status, _, body = self.request('GET', '/recipe-library', query={'q':'<script>alert(1)</script>'})
        self.assertEqual(status, 200, body)
        self.assertNotIn('<script>alert(1)</script>', body)
        self.assertIn('&lt;script&gt;', body)

    def test_detail_outside_pilot_renders_and_can_preview_without_import(self):
        original = self.path.read_bytes()
        status, _, body = self.request('GET', '/recipe-library/ratatouille')
        self.assertEqual(status, 200, body)
        self.assertIn('Editorial source-ingredient screening:', body)
        self.assertIn('Original instructions', body)
        self.assertIn('matches listed-ingredient checks', body)
        self.assertEqual(self.path.read_bytes(), original)
        status, _, body = self.preview(slug='ratatouille')
        self.assertEqual(status, 200, body)
        self.assertIn('Confirm the reviewed adaptation', body)
        self.assertEqual(self.repository.list_visible(acting_owner_id='alice'), ())

    def test_conflicting_publisher_label_explained_in_detail(self):
        status, _, body = self.request('GET', '/recipe-library/gallo-pinto')
        self.assertEqual(status, 200, body)
        self.assertIn('Eggs to serve remain a listed ingredient', body)
        self.assertIn('Vegan: <strong>excluded by listed ingredients', body)
