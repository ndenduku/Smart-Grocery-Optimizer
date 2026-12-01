"""Category creation/rename on disposable legacy and current databases."""
import sqlite3
import unittest
from unittest.mock import patch

from category_repository import CategoryChangedError, CategoryRepository
from ingredients import IngredientRepository
import migrations
from quantities import Quantity
from test_ingredient_ui import FormInputs
import test_regression as regression


class CategoryTests(unittest.TestCase):
    setUp = regression.PantryRegressionTests.setUp
    request = regression.PantryRegressionTests.request

    def token(self, path='/categories'):
        status, _, body = self.request('GET', path)
        self.assertEqual(status, 200, body)
        return FormInputs(body).values['form_token']

    def test_reads_are_readonly_and_legacy_categories_need_no_upgrade(self):
        before = self.path.read_bytes()
        for path in ('/categories', '/categories/1/edit'):
            status, _, body = self.request('GET', path)
            self.assertEqual(status, 200, body)
        categories = CategoryRepository(self.db.connection).list()
        self.assertEqual(categories[0].name, 'Canned Goods')
        self.assertEqual(CategoryRepository(self.db.connection).get(1).pantry_count, 2)
        self.assertEqual(self.path.read_bytes(), before)

    def test_create_trimmed_category_becomes_available_in_pantry_form(self):
        token = self.token()
        status, headers, body = self.request('POST', '/categories', form={'form_token': token, 'name': '  Breakfast  '})
        self.assertEqual(status, 303, body)
        self.assertEqual(headers[b'location'], b'/categories')
        categories = self.db.get_categories()
        self.assertIn('Breakfast', [item['name'] for item in categories])
        self.assertIn('Breakfast', self.request('GET', '/pantry/new')[2])

    def test_blank_long_duplicate_and_control_names_preserve_existing_data(self):
        token = self.token()
        before = self.path.read_bytes()
        for name in ('', '  ', 'x' * 101, 'Grains', '  Grains  ', 'Line\nBreak', 'Null\x00Byte'):
            status, _, _ = self.request('POST', '/categories', form={'form_token': token, 'name': name})
            self.assertEqual(status, 400, name)
        self.assertEqual(self.path.read_bytes(), before)

    def test_case_sensitive_uniqueness_matches_existing_schema(self):
        repository = CategoryRepository(self.db.connection)
        created = repository.create('grains')
        self.assertNotEqual(created.id, 1)
        self.assertEqual(repository.get(1).name, 'Grains')

    def test_rename_keeps_assignments_and_reports_follow_same_id(self):
        before = [tuple(item) for item in self.db.list_items()]
        token = self.token('/categories/1/edit')
        status, headers, body = self.request('POST', '/categories/1/edit',
            form={'form_token': token, 'name': 'Cereals', 'category_id': '2', 'original_name': 'forged'})
        self.assertEqual(status, 303, body)
        self.assertEqual(headers[b'location'], b'/categories')
        for item in self.db.list_items():
            original = next(row for row in before if row[0] == item['id'])
            self.assertEqual(tuple(item)[:-1], original[:-1])
        items, stats = self.db.report(category_id=1)
        self.assertEqual(len(items), 2)
        self.assertEqual(stats['matching_items'], 2)
        self.assertTrue(all(item['category_name'] == 'Cereals' for item in items))
        self.assertEqual(CategoryRepository(self.db.connection).get(2).name, 'Canned Goods')

    def test_duplicate_rename_rolls_back_and_preserves_input(self):
        token = self.token('/categories/1/edit')
        before = self.path.read_bytes()
        status, _, body = self.request('POST', '/categories/1/edit', form={'form_token': token, 'name': 'Dairy'})
        self.assertEqual(status, 400)
        self.assertIn('exact name already exists', body)
        self.assertIn('value="Dairy"', body)
        self.assertEqual(self.path.read_bytes(), before)

    def test_stale_rename_requires_reload_without_a_fresh_form(self):
        token = self.token('/categories/1/edit')
        CategoryRepository(self.db.connection).rename(1, 'Newer name', expected_name='Grains')
        before = self.path.read_bytes()
        status, _, body = self.request('POST', '/categories/1/edit', form={'form_token': token, 'name': 'Stale name'})
        self.assertEqual(status, 409)
        self.assertIn('Reload and review current category', body)
        self.assertNotIn('name="form_token"', body)
        self.assertEqual(self.path.read_bytes(), before)
        with self.assertRaises(CategoryChangedError):
            CategoryRepository(self.db.connection).rename(1, 'Direct stale rename', expected_name='Grains')

    def test_wrong_action_category_or_corrupt_tokens_cannot_write(self):
        create = self.token()
        rename = self.token('/categories/1/edit')
        before = self.path.read_bytes()
        for path, token in (('/categories', rename), ('/categories/1/edit', create),
                            ('/categories/2/edit', rename), ('/categories/1/edit', 'broken')):
            self.assertEqual(self.request('POST', path, form={'form_token': token, 'name': 'Must not save'})[0], 400)
        self.assertEqual(self.path.read_bytes(), before)

    def test_missing_category_is_404_and_names_are_escaped_parameterized(self):
        self.assertEqual(self.request('GET', '/categories/999/edit')[0], 404)
        self.assertEqual(self.request('POST', '/categories/999/edit')[0], 404)
        repository = CategoryRepository(self.db.connection)
        created = repository.create("<script>fixture</script>'; DROP TABLE categories;--")
        body = self.request('GET', '/categories')[2]
        self.assertIn('&lt;script&gt;fixture&lt;/script&gt;', body)
        self.assertNotIn('<script>fixture</script>', body)
        self.assertEqual(len(repository.list()), 5)
        self.assertEqual(repository.get(created.id).name, created.name)

    def test_missing_database_is_not_created(self):
        missing = self.path.parent / 'missing.db'
        with patch.object(self.db, 'DATABASE_PATH', missing):
            self.assertEqual(self.request('GET', '/categories')[0], 503)
            self.assertEqual(self.request('POST', '/categories', form={'name': 'No write'})[0], 503)
        self.assertFalse(missing.exists())

    def test_fresh_empty_database_can_create_category_then_add_pantry_item(self):
        for item in self.db.list_items():
            self.db.delete_item(item['id'])
        with self.db.connection() as conn:
            conn.execute('DELETE FROM categories')
        migrations.apply_migrations(self.path)
        token = self.token()
        self.assertEqual(self.request('POST', '/categories', form={'form_token': token, 'name': 'Fresh pantry'})[0], 303)
        category = self.db.get_categories()[0]
        status, _, body = self.request('POST', '/pantry', form={'name': 'New rice', 'category_id': str(category['id']),
            'quantity': '100', 'unit': 'g', 'unit_price': '0'})
        self.assertEqual(status, 303, body)
        self.assertEqual(self.db.list_items()[0]['category_id'], category['id'])

    def test_current_schema_rename_preserves_ingredient_and_pantry_mapping(self):
        migrations.apply_migrations(self.path)
        ingredients = IngredientRepository(self.db.connection)
        ingredient = ingredients.create_ingredient('Synthetic rice', 'dry', 1)
        ingredients.save_mapping(ingredients.pantry_snapshot(1), Quantity.from_amount(ingredient.id, 100, 'g'), 'Synthetic reviewed holding.')
        before = ingredients.project_pantry()
        CategoryRepository(self.db.connection).rename(1, 'Renamed grains', expected_name='Grains')
        self.assertEqual(ingredients.project_pantry(), before)
        self.assertEqual(ingredients.list_ingredients()[0].category_id, 1)
        with self.db.connection() as conn:
            self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_repository_identity_and_shared_transaction_validation(self):
        repository = CategoryRepository(self.db.connection)
        for identity in (True, 0, -1, '1'):
            with self.assertRaises(ValueError):
                repository.get(identity)
        with self.db.connection() as conn:
            with self.assertRaises(ValueError):
                repository.get(1, connection=conn)
