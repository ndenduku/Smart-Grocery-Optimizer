"""Persistence workflows on temporary databases; no personal database imports."""
import os
from pathlib import Path
import runpy
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ingredients import (IngredientRepository, MissingRecordError,
                         SQLITE_MAX_INTEGER, StalePantryReviewError)
import migrations
from quantities import Quantity, missing_quantities


PROJECT_DIR = Path(__file__).resolve().parents[1]


class IngredientRepositoryTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory(prefix=".ingredient-service-test-", dir=PROJECT_DIR)
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "test.db"
        with patch.dict(os.environ, {"SMART_GROCERY_DATABASE_PATH": str(self.path)}):
            self.db = runpy.run_path(str(PROJECT_DIR / "database.py"))
        self.db["initialize_database"]()
        migrations.apply_migrations(self.path)
        self.repository = IngredientRepository(self.db["connection"])

    def rows(self, sql, parameters=()):
        with self.db["connection"]() as conn:
            return [tuple(row) for row in conn.execute(sql, parameters)]

    def map_item(self, item_id=1, amount="300", unit="g"):
        ingredient = self.repository.create_ingredient("Brown rice", "dry", 1)
        quantity = Quantity.from_amount(ingredient.id, amount, unit)
        snapshot = self.repository.pantry_snapshot(item_id)
        self.repository.save_mapping(snapshot, quantity, "Reviewed total contents")
        return ingredient, quantity, snapshot

    def test_create_fetch_and_distinct_identity(self):
        first = self.repository.create_ingredient(" Rice ", " dry ", 1)
        second = self.repository.create_ingredient("Rice", "dry", 1)
        self.assertNotEqual(first.id, second.id)
        self.assertEqual((first.name, first.preparation_state, first.category_id), ("Rice", "dry", 1))
        self.assertEqual(self.repository.get_ingredient(first.id), first)
        self.assertIsNone(self.repository.get_ingredient("not-present"))
        unspecified = self.repository.create_ingredient("Other ingredient")
        self.assertEqual((unspecified.preparation_state, unspecified.category_id), ("unspecified", None))

    def test_invalid_creation_preserves_data(self):
        for name, state, category in (("", "dry", 1), (None, "dry", 1),
                                      ("Rice", " ", 1), ("Rice", "dry", True),
                                      ("Rice", "dry", -1), ("Rice", "dry", "1"),
                                      ("Rice", "dry", 2**63)):
            with self.subTest(values=(name, state, category)), self.assertRaises(ValueError):
                self.repository.create_ingredient(name, state, category)
        with self.assertRaises(MissingRecordError):
            self.repository.create_ingredient("Rice", "dry", 999)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM ingredients"), [(0,)])

    def test_alias_candidates_preserve_ambiguity(self):
        dry = self.repository.create_ingredient("Rice", "dry")
        cooked = self.repository.create_ingredient("Rice", "cooked")
        for ingredient in (dry, cooked):
            self.repository.add_alias(ingredient.id, " rice grain ", "Reviewed label")
        candidates = self.repository.find_alias_candidates("RICE GRAIN")
        self.assertEqual(candidates, (cooked, dry))
        self.assertEqual(self.repository.find_alias_candidates("rice"), ())
        self.assertEqual(self.repository.find_alias_candidates("rice gra"), ())

    def test_renew_alias_does_not_duplicate_it(self):
        ingredient = self.repository.create_ingredient("Rice")
        self.repository.add_alias(ingredient.id, "rice", "First review")
        self.repository.add_alias(ingredient.id, "RICE", "New review")
        self.assertEqual(self.repository.find_alias_candidates("rice"), (ingredient,))
        self.assertEqual(self.rows("SELECT review_note FROM ingredient_aliases"), [("New review",)])

    def test_invalid_aliases_and_missing_identity(self):
        ingredient = self.repository.create_ingredient("Rice")
        for alias, note in ((" ", "Reviewed"), (None, "Reviewed"), ("rice", "")):
            with self.subTest(alias=alias, note=note), self.assertRaises(ValueError):
                self.repository.add_alias(ingredient.id, alias, note)
        with self.assertRaises(MissingRecordError):
            self.repository.add_alias("missing", "rice", "Reviewed")
        with self.assertRaises(ValueError):
            self.repository.find_alias_candidates("")
        self.assertEqual(self.rows("SELECT COUNT(*) FROM ingredient_aliases"), [(0,)])

    def test_sql_values_are_bound_parameters(self):
        text = "Rice'); DROP TABLE ingredients; --"
        ingredient = self.repository.create_ingredient(text)
        self.repository.add_alias(ingredient.id, text, "Reviewed literal text")
        self.assertEqual(self.repository.find_alias_candidates(text), (ingredient,))
        self.assertEqual(self.repository.get_ingredient(ingredient.id).name, text)

    def test_mapping_round_trip_and_no_inventory_changes(self):
        original = self.rows("SELECT * FROM pantry_items ORDER BY id")
        ingredient, quantity, _ = self.map_item()
        projection = self.repository.project_pantry()
        self.assertEqual(projection.quantities, (quantity,))
        self.assertEqual([item.id for item in projection.unmapped_items], [2, 3, 4, 5, 6])
        self.assertEqual(quantity.ingredient_id, ingredient.id)
        self.assertEqual(self.rows("SELECT * FROM pantry_items ORDER BY id"), original)

    def test_mapping_replacement_is_one_reviewed_total(self):
        ingredient, _, snapshot = self.map_item()
        replacement = Quantity.from_amount(ingredient.id, 450, "g")
        self.repository.save_mapping(snapshot, replacement, "Corrected total")
        self.assertEqual(self.repository.project_pantry().quantities, (replacement,))
        self.assertEqual(self.rows("SELECT quantity_ticks, review_note FROM pantry_ingredient_mappings"),
                         [(450000, "Corrected total")])

    def test_failed_replacement_preserves_previous_mapping(self):
        _, quantity, snapshot = self.map_item()
        with self.assertRaises(MissingRecordError):
            self.repository.save_mapping(snapshot, Quantity.from_amount("unknown", 10, "g"), "Reviewed")
        self.assertEqual(self.repository.project_pantry().quantities, (quantity,))

    def test_stale_review_is_rejected(self):
        ingredient = self.repository.create_ingredient("Rice")
        for field, value in (("name", "Renamed rice"), ("quantity", 3), ("unit", "bag")):
            with self.subTest(field=field):
                snapshot = self.repository.pantry_snapshot(1)
                self.rows(f"UPDATE pantry_items SET {field} = ? WHERE id = 1", (value,))
                with self.assertRaises(StalePantryReviewError):
                    self.repository.save_mapping(snapshot, Quantity.from_amount(ingredient.id, 300, "g"),
                                                 "Outdated review")
                self.assertEqual(self.rows("SELECT COUNT(*) FROM pantry_ingredient_mappings"), [(0,)])

    def test_price_edit_does_not_make_contents_review_stale(self):
        ingredient = self.repository.create_ingredient("Rice")
        snapshot = self.repository.pantry_snapshot(1)
        self.rows("UPDATE pantry_items SET unit_price_cents = 500 WHERE id = 1")
        quantity = Quantity.from_amount(ingredient.id, 300, "g")
        self.repository.save_mapping(snapshot, quantity, "Reviewed contents")
        self.assertEqual(self.repository.project_pantry().quantities, (quantity,))

    def test_deleted_item_and_invalid_ids_fail_clearly(self):
        ingredient, quantity, snapshot = self.map_item()
        self.db["delete_item"](1)
        with self.assertRaises(MissingRecordError):
            self.repository.save_mapping(snapshot, quantity, "Reviewed")
        with self.assertRaises(MissingRecordError):
            self.repository.pantry_snapshot(999)
        for item_id in (True, -1, "1", 2**63):
            with self.subTest(item_id=item_id), self.assertRaises(ValueError):
                self.repository.pantry_snapshot(item_id)
        self.assertEqual(self.repository.get_ingredient(ingredient.id), ingredient)

    def test_storage_boundary_and_invalid_mapping_inputs(self):
        ingredient = self.repository.create_ingredient("Rice")
        snapshot = self.repository.pantry_snapshot(1)
        maximum = Quantity(ingredient.id, "mass", SQLITE_MAX_INTEGER)
        self.repository.save_mapping(snapshot, maximum, "Boundary review")
        self.assertEqual(self.repository.project_pantry().quantities, (maximum,))
        with self.assertRaises(ValueError):
            self.repository.save_mapping(snapshot, Quantity(ingredient.id, "mass", 2**63), "Overflow")
        with self.assertRaises(ValueError):
            self.repository.save_mapping(snapshot, maximum, " ")
        with self.assertRaises(ValueError):
            self.repository.save_mapping(None, maximum, "Reviewed")
        self.assertEqual(self.repository.project_pantry().quantities, (maximum,))

    def test_unmapped_and_empty_inventory_are_explicit(self):
        projection = self.repository.project_pantry()
        self.assertEqual(projection.quantities, ())
        self.assertEqual(len(projection.unmapped_items), 6)
        self.rows("DELETE FROM pantry_items")
        empty = self.repository.project_pantry()
        self.assertEqual((empty.quantities, empty.unmapped_items), ((), ()))

    def test_legacy_edit_excludes_invalidated_mapping(self):
        _, _, snapshot = self.map_item()
        # Exercise the real existing save function, not a hand-written edit query.
        self.db["save_item"](snapshot.name, 1, 4, snapshot.unit, 179, snapshot.id)
        projection = self.repository.project_pantry()
        self.assertEqual(projection.quantities, ())
        self.assertEqual(len(projection.unmapped_items), 6)

    def test_projection_feeds_grocery_calculation_without_double_counting(self):
        ingredient, _, _ = self.map_item(amount="300")
        # Legacy quantity is two bags, but the mapping already describes total stock.
        projection = self.repository.project_pantry()
        demand = [Quantity.from_amount(ingredient.id, 200, "g"),
                  Quantity.from_amount(ingredient.id, 350, "g")]
        missing = missing_quantities(demand, projection.quantities)
        self.assertEqual(missing[ingredient.id].amount_in("g"), 250)
        self.assertEqual(len(projection.unmapped_items), 5)

    def test_zero_mapping_is_known_not_unresolved(self):
        _, quantity, _ = self.map_item(amount="0")
        projection = self.repository.project_pantry()
        self.assertEqual(projection.quantities, (quantity,))
        self.assertEqual(len(projection.unmapped_items), 5)

    def test_services_never_auto_migrate_legacy_database(self):
        legacy = self.path.parent / "legacy.db"
        with patch.dict(os.environ, {"SMART_GROCERY_DATABASE_PATH": str(legacy)}):
            db = runpy.run_path(str(PROJECT_DIR / "database.py"))
        db["initialize_database"]()
        repository = IngredientRepository(db["connection"])
        with self.assertRaises(sqlite3.OperationalError):
            repository.create_ingredient("Rice")
        with db["connection"]() as conn:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertEqual(tables, {"categories", "pantry_items"})


if __name__ == "__main__":
    unittest.main()
