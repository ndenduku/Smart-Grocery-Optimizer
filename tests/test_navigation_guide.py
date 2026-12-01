"""Product navigation and database-independent help through real ASGI requests."""
from html.parser import HTMLParser
import unittest
from unittest.mock import patch

import test_regression as regression
import test_recipe_ui as recipe_ui


class Links(HTMLParser):
    def __init__(self, content):
        super().__init__()
        self.hrefs = []
        self.feed(content)

    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            self.hrefs.append(dict(attrs).get('href'))


class GuideTests(unittest.TestCase):
    setUp = regression.PantryRegressionTests.setUp
    request = regression.PantryRegressionTests.request

    def test_guide_never_opens_database_or_launches_process(self):
        before = self.path.read_bytes()
        with patch('sqlite3.connect', side_effect=AssertionError('Guide must not open SQLite')), patch(
                'subprocess.Popen', side_effect=AssertionError('Guide must not launch work')), patch.dict('sys.modules', {'ortools': None}):
            status, _, body = self.request('GET', '/guide')
        self.assertEqual(status, 200, body)
        self.assertIn('Getting started', body)
        self.assertNotIn('<form', body)
        self.assertEqual(self.path.read_bytes(), before)

    def test_guide_works_when_database_path_does_not_exist(self):
        missing = self.path.parent / 'uninitialized.db'
        with patch.object(self.db, 'DATABASE_PATH', missing):
            self.assertEqual(self.request('GET', '/guide')[0], 200)
        self.assertFalse(missing.exists())

    def test_branding_skip_link_and_grouped_navigation_render(self):
        status, _, body = self.request('GET', '/pantry')
        self.assertEqual(status, 200)
        self.assertIn('<title>Smart Grocery Optimizer</title>', body)
        self.assertIn('<h1>Smart Grocery Optimizer</h1>', body)
        self.assertNotIn('CS 348', body)
        self.assertIn('href="#main-content"', body)
        self.assertIn('id="main-content" tabindex="-1"', body)
        self.assertIn('Plan and shop', body)
        self.assertIn('Food and inventory', body)
        self.assertIn('Prices and preferences', body)
        self.assertIn('href="/pantry" aria-current="page"', body)

    def test_legacy_setup_screens_link_to_guidance_without_migration(self):
        before = self.path.read_bytes()
        for path in ('/ingredients', '/recipes', '/meal-plans', '/catalog', '/shopping',
                     '/nutrition', '/nutrition-targets', '/dietary-profiles', '/planner'):
            with self.subTest(path=path):
                status, _, body = self.request('GET', path)
                self.assertEqual(status, 503)
                self.assertIn('href="/guide#setup"', body)
        self.assertEqual(self.path.read_bytes(), before)

    def test_guide_explains_manual_sources_and_explicit_setup(self):
        body = self.request('GET', '/guide')[2]
        self.assertIn('entered manually', body)
        self.assertIn('does not guarantee the cheapest plan', body)
        self.assertIn('SMART_GROCERY_OWNER_ID', body)
        self.assertIn('version 8', body)
        self.assertIn('not a check of your current setup', body)
        self.assertIn('id="setup"', body)
        self.assertIn('href="/guide" aria-current="page"', body)


class ConfiguredNavigationTests(unittest.TestCase):
    setUp = recipe_ui.RecipeUITests.setUp
    request = recipe_ui.RecipeUITests.request

    def test_guide_links_reach_existing_configured_pages(self):
        before = self.path.read_bytes()
        body = self.request('GET', '/guide')[2]
        paths = {href.split('#')[0] for href in Links(body).hrefs if href and href.startswith('/')}
        for path in sorted(paths):
            with self.subTest(path=path):
                status, _, page = self.request('GET', path)
                self.assertEqual(status, 200, page)
                self.assertIn('Smart Grocery Optimizer', page)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.web['app'].title, 'Smart Grocery Optimizer')

    def test_root_redirect_and_existing_add_item_route_are_preserved(self):
        status, headers, _ = self.request('GET', '/')
        self.assertEqual(status, 303)
        self.assertEqual(headers[b'location'], b'/pantry')
        self.assertEqual(self.request('GET', '/pantry/new')[0], 200)
