"""Pantry edits visibly invalidate mappings without changing legacy behavior."""
from contextlib import contextmanager
import unittest
from unittest.mock import patch

from ingredients import IngredientRepository
from quantities import Quantity
import migrations
import test_regression as regression
from test_ingredient_ui import FormInputs


class PantryReviewFeedbackTests(unittest.TestCase):
    request = regression.PantryRegressionTests.request

    def setUp(self):
        regression.PantryRegressionTests.setUp(self)
        migrations.apply_migrations(self.path)
        for identity in range(2, 7):
            self.db.delete_item(identity)
        self.repository = IngredientRepository(self.db.connection)
        self.ingredient = self.repository.create_ingredient('Fixture rice', 'dry', 1)
        self.review()

    def review(self, amount=100):
        self.repository.save_mapping(self.repository.pantry_snapshot(1),
            Quantity.from_amount(self.ingredient.id, amount, 'g'), 'Synthetic reviewed total.')

    def form(self, **changes):
        item = self.db.get_item(1)
        fields = {'name': item['name'], 'category_id': str(item['category_id']),
            'quantity': str(item['quantity']), 'unit': item['unit'], 'unit_price': '1.79'}
        fields.update(changes)
        return fields

    def test_current_state_and_readonly_gets_show_review_link(self):
        before = self.path.read_bytes()
        with patch.dict('sys.modules', {'ortools': None}), patch('subprocess.Popen', side_effect=AssertionError('No jobs')):
            status, _, body = self.request('GET', '/pantry')
            self.assertEqual(status, 200)
            self.assertIn('<strong>Reviewed</strong>', body)
            self.assertNotIn('role="status"', body)
            self.assertIn('/ingredients/pantry/1/review', body)
            status, _, body = self.request('GET', '/pantry/1/edit')
            self.assertEqual(status, 200)
            self.assertIn('changing its name, quantity or unit clears that mapping', body)
        self.assertEqual(self.path.read_bytes(), before)

    def test_name_quantity_and_unit_changes_each_require_review_after_redirect(self):
        for changes in ({'name': 'Renamed fixture'}, {'quantity': '3'}, {'unit': 'kg'}):
            with self.subTest(changes=changes):
                self.review()
                status, headers, body = self.request('POST', '/pantry/1/edit', form=self.form(**changes))
                self.assertEqual(status, 303, body)
                self.assertEqual(headers[b'location'], b'/pantry')
                body = self.request('GET', '/pantry')[2]
                self.assertIn('<strong>Needs review</strong>', body)
                self.assertIn('excluded from available stock', body)
                self.assertIn('1 pantry item(s)', body)
                self.assertEqual(self.repository.project_pantry().quantities, ())

    def test_price_category_and_equivalent_quantity_edits_preserve_mapping(self):
        for changes in ({'unit_price': '2.99'}, {'category_id': '2'}, {'quantity': '02.000'}):
            with self.subTest(changes=changes):
                status, _, body = self.request('POST', '/pantry/1/edit', form=self.form(**changes))
                self.assertEqual(status, 303, body)
                self.assertIn('<strong>Reviewed</strong>', self.request('GET', '/pantry')[2])
                self.assertEqual(self.repository.project_pantry().quantities[0].ticks, 100000)

    def test_invalid_form_preserves_mapping_and_explains_review_rule(self):
        before = self.path.read_bytes()
        status, _, body = self.request('POST', '/pantry/1/edit', form=self.form(quantity='-1'))
        self.assertEqual(status, 400)
        self.assertIn('mapping-edit-help', body)
        self.assertIn('<strong>Reviewed</strong>', self.request('GET', '/pantry')[2])
        self.assertEqual(self.path.read_bytes(), before)

    def test_explicit_rereview_restores_status_and_stock(self):
        self.request('POST', '/pantry/1/edit', form=self.form(quantity='3'))
        body = self.request('GET', '/ingredients/pantry/1/review')[2]
        form = FormInputs(body).values | {'ingredient_id': self.ingredient.id, 'amount': '150',
            'unit': 'g', 'review_note': 'Reviewed revised synthetic total.', 'confirmed': 'yes'}
        self.assertEqual(self.request('POST', '/ingredients/pantry/1/review', form=form)[0], 303)
        body = self.request('GET', '/pantry')[2]
        self.assertIn('<strong>Reviewed</strong>', body)
        self.assertNotIn('role="status"', body)
        self.assertEqual(self.repository.project_pantry().quantities[0].ticks, 150000)

    def test_zero_reviewed_contents_are_not_mislabelled_unreviewed(self):
        self.review(amount=0)
        self.assertIn('<strong>Reviewed</strong>', self.request('GET', '/pantry')[2])

    def test_empty_pantry_uses_correct_column_span(self):
        self.db.delete_item(1)
        body = self.request('GET', '/pantry')[2]
        self.assertIn('colspan="8"', body)
        self.assertNotIn('role="status"', body)

    def test_snapshot_does_not_mix_old_item_with_new_mapping_state(self):
        original = self.db.connection
        with original() as conn:
            conn.execute('PRAGMA journal_mode = WAL')
        changed = False

        class ConnectionProxy:
            def execute(proxy, sql, parameters=()):
                nonlocal changed
                result = proxy.connection.execute(sql, parameters)
                if sql.startswith(self.db.ITEM_SELECT) and not changed:
                    changed = True
                    with original() as writer:
                        writer.execute('UPDATE pantry_items SET quantity = ? WHERE id = ?', (3, 1))
                return result

        @contextmanager
        def concurrent_connection():
            with original() as conn:
                proxy = ConnectionProxy()
                proxy.connection = conn
                yield proxy

        # runpy fixture functions retain the original namespace dictionary;
        # replace the factory they actually resolve rather than the module copy.
        with patch.dict(self.db.pantry_overview.__globals__, {'connection': concurrent_connection}):
            items, reviewed = self.db.pantry_overview()
        self.assertTrue(changed)
        self.assertEqual(items[0]['quantity'], 2)
        self.assertEqual(reviewed, frozenset({1}))
        items, reviewed = self.db.pantry_overview()
        self.assertEqual(items[0]['quantity'], 3)
        self.assertEqual(reviewed, frozenset())

    def test_review_link_accessible_name_escapes_item_text(self):
        self.request('POST', '/pantry/1/edit', form=self.form(name='<script>fixture</script>'))
        body = self.request('GET', '/pantry')[2]
        self.assertIn('for &lt;script&gt;fixture&lt;/script&gt;', body)
        self.assertNotIn('<script>fixture</script>', body)


class LegacyPantryFeedbackTests(unittest.TestCase):
    setUp = regression.PantryRegressionTests.setUp
    request = regression.PantryRegressionTests.request

    def test_legacy_overview_offers_setup_without_creating_mapping_table(self):
        before = self.path.read_bytes()
        items, reviewed = self.db.pantry_overview()
        self.assertEqual(len(items), 6)
        self.assertIsNone(reviewed)
        status, _, body = self.request('GET', '/pantry')
        self.assertEqual(status, 200)
        self.assertIn('/guide#setup', body)
        self.assertNotIn('<th>Grocery review</th>', body)
        self.assertEqual(self.path.read_bytes(), before)

    def test_legacy_edit_continues_working(self):
        status, headers, _ = self.request('POST', '/pantry/1/edit', form={'name': 'Legacy rice',
            'category_id': '1', 'quantity': '3', 'unit': 'bag', 'unit_price': '1.79'})
        self.assertEqual(status, 303)
        self.assertEqual(headers[b'location'], b'/pantry')
        self.assertEqual(self.db.get_item(1)['quantity'], 3)
        self.assertIsNone(self.db.pantry_overview()[1])
