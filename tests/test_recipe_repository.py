"""Recipe CRUD and version-3 migration rehearsals using disposable databases only."""
from dataclasses import replace
from datetime import datetime, timezone
from fractions import Fraction
import os
from pathlib import Path
import runpy
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from ingredients import IngredientRepository
import migrations
from quantities import Quantity
from recipe_repository import RecipeAccessError, RecipeRepository, RecipeRevisionError
from recipes import Recipe, RecipeIngredient, RecipeProvenance, recipe_requirements


PROJECT_DIR = Path(__file__).resolve().parents[1]


class RecipeRepositoryTests(unittest.TestCase):
    def setUp(self):
        # Keep historical v3 migration assertions independent of later versions.
        manifest = patch.object(migrations, "MIGRATIONS", migrations.MIGRATIONS[:3])
        manifest.start()
        self.addCleanup(manifest.stop)
        temporary = TemporaryDirectory(prefix=".recipe-test-", dir=PROJECT_DIR)
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "test.db"
        with patch.dict(os.environ, {"SMART_GROCERY_DATABASE_PATH": str(self.path)}):
            self.db = runpy.run_path(str(PROJECT_DIR / "database.py"))
        self.db["initialize_database"]()
        migrations.apply_migrations(self.path)
        self.repository = RecipeRepository(self.db["connection"])
        self.repository.register_owner("alice", "Alice (test)")
        self.repository.register_owner("bob", "Bob (test)")
        ingredients = IngredientRepository(self.db["connection"])
        self.rice = ingredients.create_ingredient("Rice", "dry")
        self.milk = ingredients.create_ingredient("Milk")

    def recipe(self, **changes):
        # Distinct IDs let tests create independent records without name-based merging.
        recipe = Recipe(
            id=uuid4().hex, name="Rice bowl", owner_id="alice", base_servings="2.5",
            ingredients=(RecipeIngredient(Quantity.from_amount(self.rice.id, 300, "g"), "Dry weight"),
                         RecipeIngredient(Quantity.from_amount(self.milk.id, 250, "ml"), "For sauce")),
            instructions=("Cook rice.", "Make sauce.", "Combine."),
            provenance=RecipeProvenance("custom", "Alice (test)"),
        )
        return replace(recipe, **changes)

    def rows(self, sql, parameters=()):
        with self.db["connection"]() as conn:
            return [tuple(row) for row in conn.execute(sql, parameters)]

    def test_complete_round_trip_and_exact_servings(self):
        recipe = self.recipe()
        stored = self.repository.create(recipe, acting_owner_id="alice")
        loaded = self.repository.get(recipe.id, acting_owner_id="alice")
        self.assertEqual(stored, loaded)
        self.assertEqual(loaded.recipe, recipe)
        self.assertEqual(loaded.recipe.base_servings, Fraction(5, 2))
        self.assertEqual(loaded.revision, 1)
        for stamp in (stored.created_at, stored.updated_at, stored.source_recorded_at):
            self.assertEqual(datetime.fromisoformat(stamp).utcoffset(), timezone.utc.utcoffset(None))

    def test_line_order_duplicate_ingredients_and_notes_survive(self):
        recipe = self.recipe()
        recipe = replace(recipe, ingredients=recipe.ingredients + (
            RecipeIngredient(Quantity.from_amount(self.rice.id, 50, "g"), "For topping"),))
        self.repository.create(recipe, acting_owner_id="alice")
        loaded = self.repository.get(recipe.id, acting_owner_id="alice").recipe
        self.assertEqual(loaded.ingredients, recipe.ingredients)
        self.assertEqual(loaded.instructions, recipe.instructions)
        self.assertEqual(recipe_requirements(loaded, 5)[self.rice.id].amount_in("g"), 700)

    def test_private_recipes_are_hidden_from_other_owner(self):
        recipe = self.recipe()
        self.repository.create(recipe, acting_owner_id="alice")
        self.assertIsNone(self.repository.get(recipe.id, acting_owner_id="bob"))
        self.assertIsNone(self.repository.get("absent", acting_owner_id="bob"))
        self.assertEqual(self.repository.list_visible(acting_owner_id="bob"), ())
        self.assertEqual(len(self.repository.list_visible(acting_owner_id="alice")), 1)

    def test_public_read_does_not_authorize_edit_or_delete(self):
        recipe = self.recipe(visibility="public", provenance=RecipeProvenance(
            "custom", "Alice", usage_note="Author-declared test sharing context"))
        self.repository.create(recipe, acting_owner_id="alice")
        self.assertEqual(self.repository.get(recipe.id, acting_owner_id="bob").recipe, recipe)
        self.assertEqual(len(self.repository.list_visible(acting_owner_id="bob")), 1)
        # Even forging the supplied model's owner cannot change persisted ownership.
        with self.assertRaises(RecipeAccessError):
            self.repository.update(replace(recipe, owner_id="bob"), acting_owner_id="bob", expected_revision=1)
        with self.assertRaises(RecipeAccessError):
            self.repository.delete(recipe.id, acting_owner_id="bob", expected_revision=1)
        self.assertEqual(self.repository.get(recipe.id, acting_owner_id="alice").revision, 1)

    def test_explicit_registered_actor_is_required(self):
        recipe = self.recipe()
        for actor in ("unregistered", "", None):
            with self.subTest(actor=actor), self.assertRaises((RecipeAccessError, ValueError)):
                self.repository.create(recipe, acting_owner_id=actor)
        with self.assertRaises(RecipeAccessError):
            self.repository.create(recipe, acting_owner_id="bob")
        with self.assertRaises(RecipeAccessError):
            self.repository.list_visible(acting_owner_id="unregistered")
        with self.assertRaises(RecipeAccessError):
            self.repository.get("absent", acting_owner_id="unregistered")
        self.assertEqual(self.rows("SELECT COUNT(*) FROM recipes"), [(0,)])

    def test_owner_registration_validation_and_uniqueness(self):
        for owner, name in (("", "Name"), ("owner", " ")):
            with self.subTest(owner=owner), self.assertRaises(ValueError):
                self.repository.register_owner(owner, name)
        with self.assertRaises(sqlite3.IntegrityError):
            self.repository.register_owner("alice", "Different label")

    def test_missing_ingredient_rolls_back_complete_create(self):
        recipe = self.recipe()
        invalid = RecipeIngredient(Quantity.from_amount("missing", 1, "g"))
        recipe = replace(recipe, ingredients=recipe.ingredients + (invalid,))
        with self.assertRaises(sqlite3.IntegrityError):
            self.repository.create(recipe, acting_owner_id="alice")
        for table in ("recipes", "recipe_ingredients", "recipe_instructions"):
            self.assertEqual(self.rows(f"SELECT COUNT(*) FROM {table}"), [(0,)])

    def test_update_replaces_complete_recipe_and_preserves_created_time(self):
        recipe = self.recipe()
        original = self.repository.create(recipe, acting_owner_id="alice")
        changed = replace(recipe, name="Updated bowl", base_servings=4,
                          ingredients=(recipe.ingredients[0],), instructions=("New instructions.",))
        updated = self.repository.update(changed, acting_owner_id="alice", expected_revision=1)
        self.assertEqual(updated.recipe, changed)
        self.assertEqual(updated.created_at, original.created_at)
        self.assertEqual(updated.source_recorded_at, original.source_recorded_at)
        self.assertEqual(updated.revision, 2)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM recipe_ingredients"), [(1,)])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM recipe_instructions"), [(1,)])

    def test_failed_update_restores_parent_children_and_revision(self):
        recipe = self.recipe()
        original = self.repository.create(recipe, acting_owner_id="alice")
        invalid = replace(recipe, name="Must roll back", ingredients=recipe.ingredients + (
            RecipeIngredient(Quantity.from_amount("missing", 1, "g")),))
        with self.assertRaises(sqlite3.IntegrityError):
            self.repository.update(invalid, acting_owner_id="alice", expected_revision=1)
        self.assertEqual(self.repository.get(recipe.id, acting_owner_id="alice"), original)

    def test_stale_update_and_delete_preserve_newer_recipe(self):
        recipe = self.recipe()
        self.repository.create(recipe, acting_owner_id="alice")
        updated = self.repository.update(replace(recipe, name="New revision"),
                                          acting_owner_id="alice", expected_revision=1)
        with self.assertRaises(RecipeRevisionError):
            self.repository.update(recipe, acting_owner_id="alice", expected_revision=1)
        with self.assertRaises(RecipeRevisionError):
            self.repository.delete(recipe.id, acting_owner_id="alice", expected_revision=1)
        self.assertEqual(self.repository.get(recipe.id, acting_owner_id="alice"), updated)

    def test_delete_cascades_only_recipe_children(self):
        recipe = self.recipe()
        self.repository.create(recipe, acting_owner_id="alice")
        self.repository.delete(recipe.id, acting_owner_id="alice", expected_revision=1)
        self.assertIsNone(self.repository.get(recipe.id, acting_owner_id="alice"))
        for table in ("recipes", "recipe_ingredients", "recipe_instructions"):
            self.assertEqual(self.rows(f"SELECT COUNT(*) FROM {table}"), [(0,)])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM ingredients"), [(2,)])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM pantry_items"), [(6,)])

    def test_owner_transfer_and_missing_edits_are_rejected(self):
        recipe = self.recipe()
        self.repository.create(recipe, acting_owner_id="alice")
        with self.assertRaises(RecipeAccessError):
            self.repository.update(replace(recipe, owner_id="bob"), acting_owner_id="alice", expected_revision=1)
        with self.assertRaises(RecipeAccessError):
            self.repository.update(replace(recipe, id="missing"), acting_owner_id="alice", expected_revision=1)
        with self.assertRaises(RecipeAccessError):
            self.repository.delete("missing", acting_owner_id="alice", expected_revision=1)

    def test_imported_source_is_retained_and_source_edits_are_timestamped(self):
        source = RecipeProvenance("imported", "Fixture source", "fixture:1", "Declared test usage")
        recipe = self.recipe(provenance=source)
        self.repository.create(recipe, acting_owner_id="alice")
        # A deterministic historical timestamp avoids wall-clock sleeps in this test.
        old = "2000-01-01T00:00:00.000Z"
        self.rows("UPDATE recipes SET source_recorded_at = ? WHERE id = ?", (old, recipe.id))
        unchanged = self.repository.update(replace(recipe, name="New name"), acting_owner_id="alice", expected_revision=1)
        self.assertEqual(unchanged.source_recorded_at, old)
        changed_source = replace(source, reference="fixture:2")
        changed = self.repository.update(replace(recipe, provenance=changed_source),
                                          acting_owner_id="alice", expected_revision=2)
        self.assertNotEqual(changed.source_recorded_at, old)
        self.assertEqual(changed.recipe.provenance, changed_source)

    def test_storage_integer_limits_and_revision_validation(self):
        recipe = self.recipe()
        maximum = 2**63 - 1
        valid = replace(recipe, base_servings=Fraction(maximum, maximum - 1))
        self.repository.create(valid, acting_owner_id="alice")
        self.assertEqual(self.repository.get(valid.id, acting_owner_id="alice").recipe.base_servings,
                         valid.base_servings)
        for yield_value in (Fraction(2**63, 1), Fraction(1, 2**63)):
            with self.subTest(yield_value=yield_value), self.assertRaises(ValueError):
                self.repository.create(self.recipe(base_servings=yield_value), acting_owner_id="alice")
        huge_line = RecipeIngredient(Quantity(self.rice.id, "mass", 2**63))
        with self.assertRaises(ValueError):
            self.repository.create(self.recipe(ingredients=(huge_line,)), acting_owner_id="alice")
        for revision in (True, 0, "1", 2**63):
            with self.subTest(revision=revision), self.assertRaises(ValueError):
                self.repository.delete(recipe.id, acting_owner_id="alice", expected_revision=revision)

    def test_sql_values_are_bound_and_duplicate_id_does_not_replace(self):
        recipe = self.recipe(name="Bowl'); DROP TABLE recipes; --")
        stored = self.repository.create(recipe, acting_owner_id="alice")
        with self.assertRaises(sqlite3.IntegrityError):
            self.repository.create(replace(recipe, name="Duplicate"), acting_owner_id="alice")
        self.assertEqual(self.repository.get(recipe.id, acting_owner_id="alice"), stored)
        self.assertIsNone(self.repository.get("' OR 1=1 --", acting_owner_id="bob"))

    def test_ingredient_and_owner_deletion_are_restricted(self):
        self.repository.create(self.recipe(), acting_owner_id="alice")
        for sql, value in (("DELETE FROM ingredients WHERE id = ?", self.rice.id),
                           ("DELETE FROM recipe_owners WHERE id = ?", "alice")):
            with self.subTest(sql=sql), self.assertRaises(sqlite3.IntegrityError):
                self.rows(sql, (value,))

    def test_version_two_upgrade_preserves_ingredient_and_pantry_records(self):
        older = self.path.parent / "older.db"
        with patch.object(migrations, "MIGRATIONS", migrations.MIGRATIONS[:2]):
            migrations.initialize_database(older)
        # Existing data is intentionally small and explicit; no personal copy is used.
        with sqlite3.connect(older) as conn:
            conn.execute("INSERT INTO categories (id, name) VALUES (1, 'Grains')")
            conn.execute("INSERT INTO pantry_items VALUES (1, 'Rice', 1, 2, 'bag', 200)")
            conn.execute("INSERT INTO ingredients (id, name) VALUES ('rice', 'Rice')")
        self.assertEqual(migrations.migration_status(older).pending_versions, (3,))
        self.assertEqual(migrations.apply_migrations(older).version, 3)
        with sqlite3.connect(older) as conn:
            self.assertEqual(conn.execute("SELECT * FROM pantry_items").fetchall(), [(1, "Rice", 1, 2, "bag", 200)])
            self.assertEqual(conn.execute("SELECT id, name FROM ingredients").fetchall(), [("rice", "Rice")])
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM recipes").fetchone()[0], 0)

    def test_failed_version_three_upgrade_rolls_back_all_new_tables(self):
        older = self.path.parent / "rollback.db"
        with patch.object(migrations, "MIGRATIONS", migrations.MIGRATIONS[:2]):
            migrations.initialize_database(older)
        third = migrations.MIGRATIONS[2]
        broken = replace(third, statements=third.statements + ("INSERT INTO absent_table VALUES (1)",))
        with patch.object(migrations, "MIGRATIONS", migrations.MIGRATIONS[:2] + (broken,)):
            with self.assertRaises(sqlite3.OperationalError):
                migrations.apply_migrations(older)
        self.assertEqual(migrations.migration_status(older).version, 2)
        with sqlite3.connect(older) as conn:
            self.assertIsNone(conn.execute("SELECT name FROM sqlite_master WHERE name = 'recipes'").fetchone())

    def test_repository_does_not_auto_migrate(self):
        older = self.path.parent / "unmigrated.db"
        with patch.dict(os.environ, {"SMART_GROCERY_DATABASE_PATH": str(older)}):
            db = runpy.run_path(str(PROJECT_DIR / "database.py"))
        db["initialize_database"]()
        repository = RecipeRepository(db["connection"])
        with self.assertRaises(sqlite3.OperationalError):
            repository.register_owner("local", "Local")
        self.assertEqual(migrations.migration_status(older).state, "legacy")


if __name__ == "__main__":
    unittest.main()
