"""Demo publication and browser starting points on disposable workspace paths."""
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
from types import ModuleType
import unittest
from unittest.mock import patch

import browser_demo
from browser_demo import create_demo, demo_connection_factory, OWNER, PLAN, COVERED_PLAN, ROOT, STORE
from ingredients import IngredientRepository
from meal_plan_repository import MealPlanService
from migrations import migration_status
from planner_models import PlannerPolicyRef, PlannerProductChoice, PlannerRecipeRef, PlannerRequest, PlannerSlot
from planner_service import PlannerService
from products import Money
import test_regression as regression


NOW = datetime(2026, 11, 26, 23, 59, tzinfo=timezone.utc)


class BrowserDemoTests(unittest.TestCase):
    request = regression.PantryRegressionTests.request

    def setUp(self):
        folder = TemporaryDirectory(prefix='.demo-test-', dir=ROOT)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.path = self.folder / 'browser-demo.db'

    def build(self):
        with patch.dict(sys.modules, {'database': None, 'ortools': None}), patch(
                'subprocess.Popen', side_effect=AssertionError('Demo builder must not start a process')):
            summary = create_demo(self.path, now=NOW)
        self.connection = demo_connection_factory(self.path)
        return summary

    def load_app(self):
        with patch.dict(os.environ, {'SMART_GROCERY_DATABASE_PATH': str(self.path), 'SMART_GROCERY_OWNER_ID': OWNER}):
            database = ModuleType('database')
            database.__dict__.update(runpy.run_path(str(ROOT / 'database.py')))
            with patch.dict(sys.modules, {'database': database, 'ortools': None}):
                self.web = runpy.run_path(str(ROOT / 'main.py'))
        self.web['app'].state.clock = lambda: NOW + timedelta(minutes=1)

    def test_new_demo_is_complete_and_expected_plans_are_ready(self):
        summary = self.build()
        self.assertEqual(summary.owner_id, OWNER)
        self.assertEqual(summary.week_start, '2026-11-23')
        self.assertEqual(migration_status(self.path).version, 8)
        pantry = IngredientRepository(self.connection).project_pantry()
        self.assertEqual(pantry.unmapped_items, ())
        self.assertEqual(len(pantry.quantities), 2)
        service = MealPlanService(self.connection)
        needed = service.preview(PLAN, acting_owner_id=OWNER).groceries.preview
        covered = service.preview(COVERED_PLAN, acting_owner_id=OWNER).groceries.preview
        self.assertEqual(needed.lines[0].missing.ticks, 200000)
        self.assertTrue(covered.complete)
        self.assertTrue(all(line.missing.ticks == 0 for line in covered.lines))
        with self.connection() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM recipes').fetchone()[0], 2)
            self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_existing_destination_and_symlink_are_never_overwritten(self):
        self.path.write_bytes(b'existing file sentinel')
        with self.assertRaises(FileExistsError):
            create_demo(self.path, now=NOW)
        self.assertEqual(self.path.read_bytes(), b'existing file sentinel')
        link = self.folder / 'linked-demo.db'
        link.symlink_to(self.folder / 'missing-target.db')
        with self.assertRaises(FileExistsError):
            create_demo(link, now=NOW)
        self.assertTrue(link.is_symlink())
        self.assertFalse((self.folder / 'missing-target.db').exists())

    def test_paths_cannot_target_personal_database_or_outside_workspace(self):
        for path in (self.folder / 'pantry.db', ROOT.parent / 'outside-demo.db', ROOT / '.git' / 'test-demo.db', ROOT):
            with self.subTest(path=path), self.assertRaises(ValueError):
                create_demo(path, now=NOW)
        self.assertFalse(self.path.exists())

    def test_failed_seed_leaves_no_published_or_staging_database(self):
        with patch('browser_demo._seed', side_effect=RuntimeError('Injected failure')):
            with self.assertRaises(RuntimeError):
                create_demo(self.path, now=NOW)
        self.assertFalse(self.path.exists())
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_publish_race_preserves_the_other_file(self):
        def collision(source, destination):
            Path(destination).write_bytes(b'other file wins')
            raise FileExistsError('Injected destination race')
        with patch('browser_demo.os.link', side_effect=collision):
            with self.assertRaises(FileExistsError):
                create_demo(self.path, now=NOW)
        self.assertEqual(self.path.read_bytes(), b'other file wins')
        self.assertEqual(list(self.folder.iterdir()), [self.path])

    def test_main_browser_pages_and_package_estimate_are_readonly(self):
        self.build()
        self.load_app()
        before = self.path.read_bytes()
        for path in ('/guide', '/pantry', '/ingredients', '/recipes', '/meal-plans', '/catalog',
                     '/nutrition', '/nutrition-targets', '/dietary-profiles', '/planner',
                     f'/meal-plans/{PLAN}/grocery-list', f'/meal-plans/{COVERED_PLAN}/grocery-list'):
            with self.subTest(path=path):
                status, _, body = self.request('GET', path)
                self.assertEqual(status, 200, body)
        self.assertIn('200 g', self.request('GET', f'/meal-plans/{PLAN}/grocery-list')[2])
        self.assertIn('Nothing to add', self.request('GET', f'/meal-plans/{COVERED_PLAN}/grocery-list')[2])
        with self.connection() as conn:
            rice_id = conn.execute('SELECT id FROM ingredients WHERE name = ?', ('DEMO rice',)).fetchone()[0]
        status, _, body = self.request('GET', '/shopping', query={'plan_id': PLAN, 'store_id': STORE,
            'max_age_days': '7', 'product_' + rice_id: 'demo-rice-pack'})
        self.assertEqual(status, 200, body)
        self.assertIn('$3.99', body)
        self.assertIn('estimated prices', body)
        self.assertEqual(self.path.read_bytes(), before)

    def test_seeded_greedy_inputs_work_with_explicit_estimated_price_policy(self):
        summary = self.build()
        refs = (PlannerRecipeRef('demo-rice', 1), PlannerRecipeRef('demo-rice-beans', 1))
        ingredients = IngredientRepository(self.connection).list_ingredients()
        model = PlannerRequest(OWNER, NOW.date() - timedelta(days=NOW.weekday()),
            (PlannerSlot(0, 'dinner', 1, refs), PlannerSlot(1, 'lunch', 1, refs)), STORE, Money(1000),
            NOW + timedelta(minutes=1), timedelta(days=7), True,
            tuple(PlannerProductChoice(item.id, 'demo-rice-pack' if item.name == 'DEMO rice' else 'demo-beans-pack') for item in ingredients),
            targets=PlannerPolicyRef('demo-targets', OWNER, 1), profile=PlannerPolicyRef('demo-profile', OWNER, 1))
        run = PlannerService(self.connection).preview(model, acting_owner_id=OWNER)
        self.assertEqual(run.result.status, 'feasible')
        self.assertEqual(run.result.total, Money(399))

    def test_invalid_clock_and_missing_parent_do_not_create_files(self):
        with self.assertRaises(ValueError):
            create_demo(self.path, now=datetime(2026, 11, 26))
        with self.assertRaises(ValueError):
            create_demo(self.folder / 'missing' / 'nested-demo.db', now=NOW)
        self.assertEqual(list(self.folder.iterdir()), [])
