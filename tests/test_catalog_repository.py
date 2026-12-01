"""Catalog audit, price selection, and v5 migrations on disposable databases."""
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
import os
from pathlib import Path
import runpy
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from catalog_repository import CatalogReferenceError, CatalogRepository
from ingredients import IngredientRepository
from meal_plans import MealPlan, MealPlanEntry
from meal_plan_repository import MealPlanRepository
import migrations
from products import Money, PriceObservation, ProductPackage, Store, estimate_purchase
from quantities import Quantity
from recipe_repository import RecipeRepository
from recipes import RecipeIngredient
import test_recipes as recipe_models


PROJECT_DIR = Path(__file__).resolve().parents[1]
AS_OF = datetime(2026, 11, 25, 12, tzinfo=timezone.utc)
AGE = timedelta(days=7)


class CatalogRepositoryTests(unittest.TestCase):
    def setUp(self):
        # These fixtures exercise the historical v5 schema and upgrade contract.
        manifest = patch.object(migrations, 'MIGRATIONS', migrations.MIGRATIONS[:5])
        manifest.start()
        self.addCleanup(manifest.stop)
        temporary = TemporaryDirectory(prefix=".catalog-test-", dir=PROJECT_DIR)
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "test.db"
        self.db = self.database_module(self.path)
        self.db["initialize_database"]()
        migrations.apply_migrations(self.path)
        self.now = AS_OF - timedelta(days=10)
        self.catalog = CatalogRepository(self.db["connection"], clock=lambda: self.now)
        self.store = Store("fixture-store", "Fixture store", "Fixture branch")
        self.catalog.create_store(self.store)
        self.ingredient = IngredientRepository(self.db["connection"]).create_ingredient("Rice", "dry")
        self.product = ProductPackage("rice-500", self.store.id, "500 g rice",
                                      Quantity.from_amount(self.ingredient.id, 500, "g"),
                                      "Reviewed package contents", "Fixture label", self.now)
        self.catalog.create_product(self.product)
        self.now = AS_OF

    def database_module(self, path):
        with patch.dict(os.environ, {"SMART_GROCERY_DATABASE_PATH": str(path)}):
            return runpy.run_path(str(PROJECT_DIR / "database.py"))

    def quote(self, **changes):
        return replace(PriceObservation(
            "quote-1", self.store.id, self.product.id, self.product.contents, Money(399), "verified",
            "Fixture source", "fixture:quote-1", AS_OF - timedelta(days=1), AS_OF - timedelta(hours=23)), **changes)

    def select(self, *, as_of=AS_OF, age=AGE):
        return self.catalog.select_price(self.product.id, store_id=self.store.id, as_of=as_of, max_price_age=age)

    def rows(self, sql, parameters=()):
        with self.db["connection"]() as conn:
            return [tuple(row) for row in conn.execute(sql, parameters)]

    def test_store_product_and_observation_round_trip(self):
        observation = self.quote()
        stored = self.catalog.append_price(observation)
        self.assertEqual(self.catalog.get_store(self.store.id), self.store)
        self.assertEqual(self.catalog.get_product(self.product.id, store_id=self.store.id), self.product)
        self.assertEqual(self.catalog.list_stores(), (self.store,))
        self.assertEqual(self.catalog.list_products(store_id=self.store.id, ingredient_id=self.ingredient.id), (self.product,))
        self.assertEqual(stored.observation, observation)
        self.assertEqual(stored.stored_at, AS_OF)
        self.assertEqual(self.catalog.price_history(self.product.id, store_id=self.store.id), (stored,))
        self.assertEqual(self.catalog.get_product(" rice-500 ", store_id=" fixture-store "), self.product)

    def test_newest_known_observation_is_selected_and_estimated_status_retained(self):
        self.catalog.append_price(self.quote())
        newer = self.quote(id="quote-2", observed_at=AS_OF - timedelta(hours=2),
                           recorded_at=AS_OF - timedelta(hours=1), status="estimated", price=Money(450))
        self.catalog.append_price(newer)
        selected = self.select()
        self.assertEqual(selected.state, "fresh")
        self.assertEqual(selected.usable_observation, newer)
        self.assertEqual(self.catalog.latest_eligible(self.product.id, store_id=self.store.id,
                                                     as_of=AS_OF, max_price_age=AGE).observation, newer)

    def test_storage_timestamp_prevents_backdated_historical_leakage(self):
        self.catalog.append_price(self.quote())
        # The source says yesterday, but the database did not know it until AS_OF.
        self.assertEqual(self.select(as_of=AS_OF - timedelta(seconds=1)).state, "unknown")
        self.assertEqual(self.select().state, "fresh")

    def test_future_source_times_do_not_supersede_a_known_quote(self):
        known = self.quote()
        self.catalog.append_price(known)
        self.catalog.append_price(self.quote(id="future-source", observed_at=AS_OF + timedelta(hours=1),
                                             recorded_at=AS_OF + timedelta(hours=2)))
        self.catalog.append_price(self.quote(id="future-recording", observed_at=AS_OF - timedelta(hours=1),
                                             recorded_at=AS_OF + timedelta(hours=1)))
        self.assertEqual(self.select().usable_observation, known)

    def test_future_actual_storage_time_is_excluded(self):
        known = self.quote()
        self.catalog.append_price(known)
        self.now = AS_OF + timedelta(hours=1)
        self.catalog.append_price(self.quote(id="stored-later", observed_at=AS_OF - timedelta(hours=2),
                                             recorded_at=AS_OF - timedelta(hours=1)))
        self.assertEqual(self.select().usable_observation, known)

    def test_expired_latest_quote_does_not_revive_an_older_price(self):
        self.catalog.append_price(self.quote(id="older", observed_at=AS_OF - timedelta(days=2),
                                             recorded_at=AS_OF - timedelta(days=2), price=Money(100)))
        expired = self.quote(valid_until=AS_OF)
        self.catalog.append_price(expired)
        selected = self.select()
        self.assertEqual(selected.state, "expired")
        self.assertEqual(selected.record.observation, expired)
        self.assertIsNone(selected.usable_observation)
        self.assertIsNone(self.catalog.latest_eligible(self.product.id, store_id=self.store.id,
                                                       as_of=AS_OF, max_price_age=AGE))

    def test_stale_latest_quote_preserves_reason_and_provenance(self):
        old = self.quote(observed_at=AS_OF - timedelta(days=8), recorded_at=AS_OF - timedelta(days=8))
        self.catalog.append_price(old)
        selected = self.select()
        self.assertEqual(selected.state, "stale")
        self.assertEqual(selected.record.observation.source_reference, "fixture:quote-1")
        self.assertIsNone(selected.usable_observation)

    def test_freshness_boundary_and_timestamp_offsets(self):
        local = timezone(timedelta(hours=-5))
        boundary = self.quote(observed_at=(AS_OF - AGE).astimezone(local), recorded_at=AS_OF - AGE)
        self.catalog.append_price(boundary)
        self.assertEqual(self.select().state, "fresh")
        self.assertEqual(self.select(as_of=AS_OF + timedelta(microseconds=1)).state, "stale")

    def test_identical_chronology_is_ambiguous_until_an_explicit_new_record(self):
        self.catalog.append_price(self.quote())
        self.catalog.append_price(self.quote(id="competing", price=Money(200)))
        self.assertEqual(self.select().state, "ambiguous")
        self.assertIsNone(self.select().usable_observation)
        correction = self.quote(id="correction", recorded_at=AS_OF, price=Money(425))
        self.catalog.append_price(correction)
        self.assertEqual(self.select().usable_observation, correction)
        self.assertEqual(len(self.catalog.price_history(self.product.id, store_id=self.store.id)), 3)

    def test_store_scoping_and_unknown_references(self):
        other = Store("other", "Other store", "Another fixture branch")
        self.catalog.create_store(other)
        self.assertIsNone(self.catalog.get_product(self.product.id, store_id=other.id))
        self.assertEqual(self.catalog.list_products(store_id=other.id), ())
        self.assertEqual(self.catalog.list_products(store_id=self.store.id, ingredient_id="unknown"), ())
        with self.assertRaises(CatalogReferenceError):
            self.catalog.select_price(self.product.id, store_id=other.id, as_of=AS_OF, max_price_age=AGE)
        with self.assertRaises(CatalogReferenceError):
            self.catalog.get_store("missing")
        with self.assertRaises(CatalogReferenceError):
            self.catalog.append_price(self.quote(store_id=other.id))

    def test_package_basis_and_canonical_ingredient_validation(self):
        changed = Quantity.from_amount(self.ingredient.id, 750, "g")
        with self.assertRaises(ValueError):
            self.catalog.append_price(self.quote(package_contents=changed))
        with self.assertRaises(sqlite3.IntegrityError):
            self.catalog.create_product(replace(self.product, id="missing-ingredient",
                                                contents=Quantity.from_amount("missing", 500, "g")))
        self.assertEqual(self.catalog.price_history(self.product.id, store_id=self.store.id), ())

    def test_sql_foreign_key_rejects_changed_price_basis_without_repository(self):
        self.catalog.append_price(self.quote())
        with self.db["connection"]() as conn:
            row = dict(conn.execute("SELECT * FROM price_observations").fetchone())
        row.update(id="bad-basis", quantity_ticks=750000)
        with self.assertRaises(sqlite3.IntegrityError):
            self.rows("INSERT INTO price_observations (" + ", ".join(row) + ") VALUES (" +
                      ", ".join("?" for _ in row) + ")", tuple(row.values()))
        self.assertEqual(len(self.catalog.price_history(self.product.id, store_id=self.store.id)), 1)

    def test_update_delete_and_replace_cannot_rewrite_catalog_history(self):
        self.catalog.append_price(self.quote())
        for table, identity in (("stores", self.store.id), ("products", self.product.id),
                                ("price_observations", "quote-1")):
            for statement in (f"UPDATE {table} SET id = id WHERE id = ?",
                              f"DELETE FROM {table} WHERE id = ?",
                              f"INSERT OR REPLACE INTO {table} SELECT * FROM {table} WHERE id = ?"):
                with self.subTest(statement=statement), self.assertRaises(sqlite3.IntegrityError):
                    self.rows(statement, (identity,))
        self.assertEqual(self.catalog.price_history(self.product.id, store_id=self.store.id)[0].observation, self.quote())

    def test_duplicates_do_not_replace_existing_records(self):
        stored = self.catalog.append_price(self.quote())
        for operation in (lambda: self.catalog.create_store(replace(self.store, name="Changed")),
                          lambda: self.catalog.create_product(replace(self.product, name="Changed")),
                          lambda: self.catalog.append_price(self.quote(price=Money(100)))):
            with self.assertRaises(sqlite3.IntegrityError):
                operation()
        self.assertEqual(self.catalog.price_history(self.product.id, store_id=self.store.id), (stored,))

    def test_product_review_and_storage_must_exist_at_estimate_time(self):
        future = replace(self.product, id="future", reviewed_at=AS_OF + timedelta(hours=1))
        self.catalog.create_product(future)
        self.assertEqual(self.catalog.select_price(future.id, store_id=self.store.id,
                                                   as_of=AS_OF, max_price_age=AGE).state, "product_unavailable")
        self.now = AS_OF + timedelta(hours=1)
        later = replace(self.product, id="stored-later")
        self.catalog.create_product(later)
        self.assertEqual(self.catalog.select_price(later.id, store_id=self.store.id,
                                                   as_of=AS_OF, max_price_age=AGE).state, "product_unavailable")

    def test_invalid_clock_time_policy_and_storage_capacity_do_not_write(self):
        for invalid in (AS_OF.replace(tzinfo=None), AS_OF - timedelta(days=11)):
            with self.subTest(clock=invalid):
                self.now = invalid
                with self.assertRaises(ValueError):
                    self.catalog.append_price(self.quote())
        self.now = AS_OF
        with self.assertRaises(ValueError):
            self.catalog.append_price(self.quote(price=Money(2**63)))
        with self.assertRaises(ValueError):
            self.catalog.create_product(replace(self.product, id="huge", contents=Quantity(self.ingredient.id, "mass", 2**63)))
        with self.assertRaises(ValueError):
            self.select(age=timedelta(days=-1))
        self.assertEqual(self.catalog.price_history(self.product.id, store_id=self.store.id), ())

    def test_sql_values_are_bound_and_integration_with_estimate_is_exact(self):
        self.catalog.create_store(Store("store'); DROP TABLE stores; --", "Literal", "Fixture branch"))
        self.catalog.append_price(self.quote())
        selection = self.select()
        estimate = estimate_purchase(Quantity.from_amount(self.ingredient.id, 550, "g"), self.product,
                                     store=self.catalog.get_store(self.store.id), observation=selection.usable_observation,
                                     as_of=AS_OF, max_price_age=AGE)
        self.assertEqual(estimate.total, Money(798))
        self.assertEqual(estimate.purchase.package_count, 2)
        self.assertEqual(len(self.catalog.list_stores()), 2)

    def test_reads_are_readonly_and_support_a_shared_transaction(self):
        self.catalog.append_price(self.quote())
        original = self.path.read_bytes()
        with self.db["connection"]() as conn:
            with self.assertRaises(ValueError):
                self.catalog.list_stores(connection=conn)
            conn.execute("BEGIN")
            self.catalog.list_stores(connection=conn)
            self.catalog.list_products(store_id=self.store.id, connection=conn)
            self.catalog.select_price(self.product.id, store_id=self.store.id, as_of=AS_OF,
                                      max_price_age=AGE, connection=conn)
        self.assertEqual(self.path.read_bytes(), original)

    def test_shared_snapshot_excludes_concurrent_appends(self):
        known = self.quote()
        self.catalog.append_price(known)
        with self.db["connection"]() as conn:
            conn.execute("PRAGMA journal_mode = WAL").fetchone()
        with self.db["connection"]() as reader:
            reader.execute("BEGIN")
            self.catalog.list_stores(connection=reader)  # Establish the snapshot.
            newer = self.quote(id="newer", observed_at=AS_OF - timedelta(hours=2), recorded_at=AS_OF)
            self.catalog.append_price(newer)
            old_selection = self.catalog.select_price(self.product.id, store_id=self.store.id, as_of=AS_OF,
                                                       max_price_age=AGE, connection=reader)
            self.assertEqual(old_selection.usable_observation, known)
        self.assertEqual(self.select().usable_observation, newer)

    def test_no_automatic_migration_on_a_legacy_database(self):
        legacy = self.path.parent / "legacy.db"
        db = self.database_module(legacy)
        db["initialize_database"]()
        original = legacy.read_bytes()
        with self.assertRaises(sqlite3.OperationalError):
            CatalogRepository(db["connection"]).list_stores()
        self.assertEqual(legacy.read_bytes(), original)

    def test_version_four_upgrade_preserves_app_data_and_failure_rolls_back(self):
        older = self.path.parent / "older.db"
        db = self.database_module(older)
        db["initialize_database"]()
        with patch.object(migrations, "MIGRATIONS", migrations.MIGRATIONS[:4]):
            migrations.apply_migrations(older)
        ingredient = IngredientRepository(db["connection"]).create_ingredient("Rice")
        recipe_repo = RecipeRepository(db["connection"])
        recipe_repo.register_owner("test-owner", "Test owner")
        recipe = replace(recipe_models.rice_recipe(), ingredients=(
            RecipeIngredient(Quantity.from_amount(ingredient.id, 100, "g")),))
        before_recipe = recipe_repo.create(recipe, acting_owner_id="test-owner")
        plans = MealPlanRepository(db["connection"])
        plan = MealPlan("plan", "test-owner", "Week", date(2026, 11, 23),
                        (MealPlanEntry(0, "dinner", recipe.id, 1, 1),))
        before_plan = plans.create(plan, acting_owner_id="test-owner")
        before_items = [tuple(item) for item in db["list_items"]()]
        fifth = migrations.MIGRATIONS[4]
        broken = replace(fifth, statements=fifth.statements + ("INSERT INTO nonexistent_table VALUES (1)",))
        with patch.object(migrations, "MIGRATIONS", migrations.MIGRATIONS[:4] + (broken,)):
            with self.assertRaises(sqlite3.OperationalError):
                migrations.apply_migrations(older)
        self.assertEqual(migrations.migration_status(older).version, 4)
        with db["connection"]() as conn:
            self.assertIsNone(conn.execute("SELECT name FROM sqlite_master WHERE name = 'stores'").fetchone())
        self.assertEqual(migrations.apply_migrations(older).version, 5)
        self.assertEqual(recipe_repo.get(recipe.id, acting_owner_id="test-owner"), before_recipe)
        self.assertEqual(plans.get(plan.id, acting_owner_id="test-owner"), before_plan)
        self.assertEqual([tuple(item) for item in db["list_items"]()], before_items)
        self.assertEqual(CatalogRepository(db["connection"]).list_stores(), ())


if __name__ == "__main__":
    unittest.main()
