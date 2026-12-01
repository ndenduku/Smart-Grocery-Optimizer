"""Verify additive ingredient persistence without touching the personal database."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import migrations
from quantities import Quantity


PROJECT_DIR = Path(__file__).resolve().parents[1]


class IngredientSchemaTests(unittest.TestCase):
    def setUp(self):
        # Pin historical schema tests to v2; recipe tests cover the latest upgrade.
        manifest = patch.object(migrations, "MIGRATIONS", migrations.MIGRATIONS[:2])
        manifest.start()
        self.addCleanup(manifest.stop)
        temporary = TemporaryDirectory(prefix=".ingredient-test-", dir=PROJECT_DIR)
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "test.db"
        with closing(sqlite3.connect(self.path)) as conn:
            conn.executescript((PROJECT_DIR / "schema.sql").read_text())
        migrations.apply_migrations(self.path)

    def execute(self, sql, parameters=()):
        # Unlike damaged migration fixtures, domain fixtures always enforce FKs.
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute("PRAGMA foreign_keys = ON")
            with conn:
                return conn.execute(sql, parameters).fetchall()

    def add_ingredient(self, ingredient_id="rice", name="Brown rice", state="dry"):
        self.execute("INSERT INTO ingredients (id, name, preparation_state, category_id) "
                     "VALUES (?, ?, ?, ?)", (ingredient_id, name, state, 1))

    def add_mapping(self):
        self.add_ingredient()
        self.execute("INSERT INTO pantry_ingredient_mappings "
                     "(pantry_item_id, ingredient_id, quantity_ticks, dimension, review_note) "
                     "VALUES (?, ?, ?, ?, ?)",
                     (1, "rice", 300000, "mass", "Reviewed total contents: 300 g"))

    def test_fresh_and_legacy_upgrades_reach_version_two_without_backfill(self):
        fresh = self.path.parent / "fresh.db"
        self.assertEqual(migrations.initialize_database(fresh).version, 2)
        self.assertEqual(migrations.migration_status(self.path).version, 2)
        for table in ("ingredients", "ingredient_aliases", "pantry_ingredient_mappings"):
            self.assertEqual(self.execute(f"SELECT COUNT(*) FROM {table}"), [(0,)])
        self.assertEqual(self.execute("SELECT COUNT(*) FROM pantry_items"), [(6,)])

    def test_version_one_upgrade_preserves_original_records(self):
        older = self.path.parent / "older.db"
        with closing(sqlite3.connect(older)) as conn:
            conn.executescript((PROJECT_DIR / "schema.sql").read_text())
            before = conn.execute("SELECT * FROM pantry_items ORDER BY id").fetchall()
        with patch.object(migrations, "MIGRATIONS", migrations.MIGRATIONS[:1]):
            migrations.apply_migrations(older)
        self.assertEqual(migrations.migration_status(older).pending_versions, (2,))
        migrations.apply_migrations(older)
        with closing(sqlite3.connect(older)) as conn:
            self.assertEqual(conn.execute("SELECT * FROM pantry_items ORDER BY id").fetchall(), before)

    def test_preparation_states_and_ids_remain_distinct(self):
        self.add_ingredient()
        self.add_ingredient("cooked-rice", "Brown rice", "cooked")
        self.assertEqual(self.execute("SELECT COUNT(*) FROM ingredients"), [(2,)])
        with self.assertRaises(sqlite3.IntegrityError):
            self.add_ingredient("rice", "Another rice", "dry")

    def test_aliases_are_reviewed_and_can_be_ambiguous(self):
        self.add_ingredient()
        self.add_ingredient("cooked-rice", "Brown rice", "cooked")
        for ingredient in ("rice", "cooked-rice"):
            self.execute("INSERT INTO ingredient_aliases (ingredient_id, alias, review_note) "
                         "VALUES (?, ?, ?)", (ingredient, "rice", "Reviewed name, state needs context"))
        self.assertEqual(self.execute(
            "SELECT ingredient_id FROM ingredient_aliases WHERE alias = ? ORDER BY ingredient_id",
            ("RICE",)), [("cooked-rice",), ("rice",)])
        with self.assertRaises(sqlite3.IntegrityError):
            self.execute("INSERT INTO ingredient_aliases (ingredient_id, alias, review_note) "
                         "VALUES (?, ?, ?)", ("rice", "RICE", "Duplicate"))

    def test_required_fields_and_links_are_enforced(self):
        self.add_ingredient()
        for values in (("", "Name", "dry", 1), ("id", " ", "dry", 1),
                       ("id", "Name", "", 1), ("id", "Name", "dry", -1),
                       (None, "Name", "dry", 1)):
            with self.subTest(values=values), self.assertRaises(sqlite3.IntegrityError):
                self.execute("INSERT INTO ingredients (id, name, preparation_state, category_id) "
                             "VALUES (?, ?, ?, ?)", values)
        for ingredient, alias, note in (("missing", "rice", "Reviewed"),
                                         ("rice", "", "Reviewed"), ("rice", "rice", "")):
            with self.subTest(alias=alias, note=note), self.assertRaises(sqlite3.IntegrityError):
                self.execute("INSERT INTO ingredient_aliases (ingredient_id, alias, review_note) "
                             "VALUES (?, ?, ?)", (ingredient, alias, note))

    def test_mapping_round_trips_exact_quantity(self):
        self.add_mapping()
        ingredient, ticks, dimension = self.execute(
            "SELECT ingredient_id, quantity_ticks, dimension FROM pantry_ingredient_mappings")[0]
        quantity = Quantity(ingredient, dimension, ticks)
        self.assertEqual(quantity.amount_in("g"), 300)
        self.assertEqual(self.execute(
            "SELECT name, quantity, unit FROM pantry_items WHERE id = 1"),
            [("Brown rice", 2, "1 lb bag")])

    def test_invalid_mapping_values_are_rejected(self):
        self.add_ingredient()
        for item_id, ingredient, ticks, dimension, note in (
            (-1, "rice", 1, "mass", "Reviewed"),
            (1, "missing", 1, "mass", "Reviewed"),
            (1, "rice", -1, "mass", "Reviewed"),
            (1, "rice", 1.5, "mass", "Reviewed"),
            (1, "rice", 1, "unknown", "Reviewed"),
            (1, "rice", 1, "mass", ""),
        ):
            with self.subTest(values=(item_id, ingredient, ticks, dimension, note)):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.execute("INSERT INTO pantry_ingredient_mappings "
                                 "(pantry_item_id, ingredient_id, quantity_ticks, dimension, review_note) "
                                 "VALUES (?, ?, ?, ?, ?)",
                                 (item_id, ingredient, ticks, dimension, note))

    def test_name_quantity_or_unit_edits_invalidate_mapping(self):
        self.add_mapping()
        for field, value in (("name", "Changed rice"), ("quantity", 3), ("unit", "g")):
            with self.subTest(field=field):
                self.execute("INSERT OR REPLACE INTO pantry_ingredient_mappings "
                             "(pantry_item_id, ingredient_id, quantity_ticks, dimension, review_note) "
                             "VALUES (1, 'rice', 300000, 'mass', 'Reviewed')")
                self.execute(f"UPDATE pantry_items SET {field} = ? WHERE id = 1", (value,))
                self.assertEqual(self.execute("SELECT COUNT(*) FROM pantry_ingredient_mappings"), [(0,)])

    def test_price_and_unchanged_edits_preserve_mapping(self):
        self.add_mapping()
        self.execute("UPDATE pantry_items SET unit_price_cents = 500 WHERE id = 1")
        self.execute("UPDATE pantry_items SET name = name, quantity = quantity, unit = unit WHERE id = 1")
        self.assertEqual(self.execute("SELECT COUNT(*) FROM pantry_ingredient_mappings"), [(1,)])

    def test_deletion_cascades_and_restrictions(self):
        self.add_mapping()
        with self.assertRaises(sqlite3.IntegrityError):
            self.execute("DELETE FROM ingredients WHERE id = 'rice'")
        self.execute("DELETE FROM pantry_items WHERE id = 1")
        self.assertEqual(self.execute("SELECT COUNT(*) FROM pantry_ingredient_mappings"), [(0,)])
        self.execute("INSERT INTO ingredient_aliases (ingredient_id, alias, review_note) "
                     "VALUES ('rice', 'rice grain', 'Reviewed')")
        self.execute("DELETE FROM ingredients WHERE id = 'rice'")
        self.assertEqual(self.execute("SELECT COUNT(*) FROM ingredient_aliases"), [(0,)])

    def test_trigger_invalidation_rolls_back_with_failed_edit(self):
        self.add_mapping()
        with closing(sqlite3.connect(self.path)) as conn:
            with self.assertRaises(RuntimeError):
                with conn:
                    conn.execute("UPDATE pantry_items SET quantity = 3 WHERE id = 1")
                    raise RuntimeError("Rollback both edit and invalidation")
        self.assertEqual(self.execute("SELECT COUNT(*) FROM pantry_ingredient_mappings"), [(1,)])
        self.assertEqual(self.execute("SELECT quantity FROM pantry_items WHERE id = 1"), [(2,)])


if __name__ == "__main__":
    unittest.main()
