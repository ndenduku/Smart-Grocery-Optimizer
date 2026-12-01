"""Manual catalog forms and snapshot-priced groceries on disposable databases."""
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
import unittest

from catalog_repository import CatalogRepository
from ingredients import IngredientRepository
from groceries import RequestedRecipe
from meal_plans import MealPlan, MealPlanEntry
from meal_plan_repository import MealPlanRepository
from products import Money, PriceObservation, ProductPackage, Store
from quantities import Quantity
from shopping import ShoppingPreviewService
import test_recipe_ui as recipe_ui


AS_OF = datetime(2026, 11, 25, 12, tzinfo=timezone.utc)


class CatalogShoppingUITests(unittest.TestCase):
    request = recipe_ui.RecipeUITests.request
    token = recipe_ui.RecipeUITests.token
    recipe_form = recipe_ui.RecipeUITests.recipe_form
    create_recipe = recipe_ui.RecipeUITests.create_recipe
    reload_actor = recipe_ui.RecipeUITests.reload_actor

    def setUp(self):
        recipe_ui.RecipeUITests.setUp(self)
        self.web["app"].state.clock = lambda: AS_OF
        self.recipe_id = self.create_recipe()
        self.now = AS_OF - timedelta(days=10)
        self.catalog = CatalogRepository(self.db.connection, clock=lambda: self.now)
        self.store = Store("store-a", "Fixture store", "Fixture branch")
        self.catalog.create_store(self.store)
        self.product = ProductPackage("rice-500", self.store.id, "Rice bag",
                                      Quantity.from_amount(self.ingredient.id, 500, "g"),
                                      "Reviewed contents", "Fixture label", self.now)
        self.catalog.create_product(self.product)
        self.now = AS_OF
        self.quote = PriceObservation("quote", self.store.id, self.product.id, self.product.contents,
                                      Money(399), "verified", "Fixture source", "fixture:quote",
                                      AS_OF - timedelta(days=1), AS_OF - timedelta(hours=23))
        self.catalog.append_price(self.quote)

    def product_path(self):
        return f"/catalog/stores/{self.store.id}/products/{self.product.id}"

    def shopping_query(self, *, store=True, product=True, **extra):
        query = {"recipe_id": self.recipe_id, f"servings_{self.recipe_id}": "2", "max_age_days": "7"}
        if store:
            query["store_id"] = self.store.id
        if product:
            query[f"product_{self.ingredient.id}"] = self.product.id
        query.update(extra)
        return query

    def map_inventory(self, amount=100, *, complete=False):
        repository = IngredientRepository(self.db.connection)
        repository.save_mapping(repository.pantry_snapshot(1), Quantity.from_amount(self.ingredient.id, amount, "g"),
                                "Reviewed total")
        if complete:
            for item_id in range(2, 7):
                self.db.delete_item(item_id)

    def price_form(self, **changes):
        fields = dict(form_token=self.token(self.product_path()), price="4.25", status="estimated",
                      source="Manual fixture", source_reference="fixture:manual", observed_at=(AS_OF - timedelta(hours=2)).isoformat(),
                      valid_until="", confirmed="yes")
        fields.update(changes)
        return fields

    def test_store_registration_and_escaped_catalog_display(self):
        token = self.token("/catalog")
        status, headers, _ = self.request("POST", "/catalog/stores", form={
            "form_token": token, "name": "<script>store</script>", "location": "Test branch"})
        self.assertEqual(status, 303)
        self.assertEqual(self.request("GET", headers[b"location"].decode())[0], 200)
        body = self.request("GET", "/catalog")[2]
        self.assertIn("&lt;script&gt;store&lt;/script&gt;", body)
        self.assertNotIn("<script>", body)
        self.assertEqual(len(self.catalog.list_stores()), 2)

    def test_package_creation_requires_explicit_reviewed_total(self):
        path = f"/catalog/stores/{self.store.id}"
        form = dict(form_token=self.token(path), name="Small rice", ingredient_id=self.ingredient.id,
                    amount="250", unit="g", mapping_note="Reviewed 250 g total", mapping_source="Test label", confirmed="yes")
        status, headers, _ = self.request("POST", path + "/products", form=form)
        self.assertEqual(status, 303)
        product_id = headers[b"location"].decode().rsplit("/", 1)[1]
        product = self.catalog.get_product(product_id, store_id=self.store.id)
        self.assertEqual(product.contents.amount_in("g"), 250)
        self.assertEqual(product.reviewed_at, AS_OF)

    def test_invalid_packages_and_tokens_do_not_create(self):
        path = f"/catalog/stores/{self.store.id}"
        valid = dict(form_token=self.token(path), name="Rice", ingredient_id=self.ingredient.id,
                     amount="500", unit="g", mapping_note="Reviewed", mapping_source="Label", confirmed="yes")
        for field, value in (("confirmed", ""), ("amount", "0"), ("amount", "1e999999"),
                             ("amount", "0.0001"), ("unit", "oz"), ("ingredient_id", "missing"),
                             ("form_token", "tampered"), ("mapping_note", "")):
            with self.subTest(field=field):
                status, _, body = self.request("POST", path + "/products", form={**valid, field: value})
                self.assertEqual(status, 400)
                self.assertIn('role="alert"', body)
        self.assertEqual(len(self.catalog.list_products(store_id=self.store.id)), 1)

    def test_append_price_preserves_source_times_and_server_storage_time(self):
        form = self.price_form(recorded_at="2000-01-01T00:00:00Z", owner_id="bob")
        status, _, _ = self.request("POST", self.product_path() + "/prices", form=form)
        self.assertEqual(status, 303)
        history = self.catalog.price_history(self.product.id, store_id=self.store.id)
        self.assertEqual(len(history), 2)
        latest = history[-1]
        self.assertEqual(latest.observation.price, Money(425))
        self.assertEqual(latest.observation.recorded_at, AS_OF)
        self.assertEqual(latest.stored_at, AS_OF)
        self.assertEqual(latest.observation.status, "estimated")
        body = self.request("GET", self.product_path())[2]
        self.assertIn("Price history", body)
        self.assertIn("Manual fixture", body)
        self.assertIn("$4.25", body)
        self.assertIn("Estimated", body)

    def test_invalid_price_times_amounts_and_confirmation_do_not_append(self):
        valid = self.price_form()
        for field, value in (("price", "3.999"), ("price", "-1"), ("price", "1e99999"),
                             ("observed_at", "2026-11-24T12:00:00"),
                             ("observed_at", (AS_OF + timedelta(hours=1)).isoformat()),
                             ("valid_until", "2000-01-01T00:00:00Z"), ("source_reference", ""),
                             ("status", "live"), ("confirmed", ""), ("form_token", "bad")):
            with self.subTest(field=field):
                self.assertEqual(self.request("POST", self.product_path() + "/prices", form={**valid, field: value})[0], 400)
        self.assertEqual(len(self.catalog.price_history(self.product.id, store_id=self.store.id)), 1)

    def test_wrong_action_or_store_form_token_cannot_write(self):
        form = self.price_form(form_token=self.token("/catalog"))
        self.assertEqual(self.request("POST", self.product_path() + "/prices", form=form)[0], 400)
        other = Store("other", "Other", "Other branch")
        self.catalog.create_store(other)
        token = self.token(f"/catalog/stores/{self.store.id}")
        self.assertEqual(self.request("POST", "/catalog/stores/other/products", form={"form_token": token})[0], 400)

    def test_price_form_replay_does_not_replace_or_duplicate(self):
        form = self.price_form()
        self.assertEqual(self.request("POST", self.product_path() + "/prices", form=form)[0], 303)
        self.assertEqual(self.request("POST", self.product_path() + "/prices", form=form)[0], 400)
        self.assertEqual(len(self.catalog.price_history(self.product.id, store_id=self.store.id)), 2)

    def test_history_policy_and_missing_records_are_actionable(self):
        self.assertEqual(self.request("GET", self.product_path(), query={"max_age_days": "-1"})[0], 400)
        self.assertEqual(self.request("GET", "/catalog/stores/missing")[0], 404)
        self.assertEqual(self.request("GET", f"/catalog/stores/{self.store.id}/products/missing")[0], 404)

    def test_shopping_links_and_landing_have_no_implicit_selection(self):
        body = self.request("GET", "/shopping")[2]
        self.assertIn("Start with a", body)
        status, _, body = self.request("GET", "/groceries/preview", query={
            "recipe_id": self.recipe_id, f"servings_{self.recipe_id}": "2"})
        self.assertEqual(status, 200)
        self.assertIn("/shopping?", body)
        status, _, body = self.request("GET", "/shopping", query=self.shopping_query(store=False, product=False))
        self.assertEqual(status, 200)
        self.assertIn("Select a store", body)
        self.assertNotIn("$3.99", body)

    def test_complete_estimate_has_package_count_surplus_and_exact_total(self):
        self.map_inventory(100, complete=True)
        original = self.path.read_bytes()
        status, _, body = self.request("GET", "/shopping", query=self.shopping_query())
        self.assertEqual(status, 200)
        self.assertIn("1 package(s) · 300 g surplus", body)
        self.assertIn("$3.99", body)
        self.assertIn("Complete pre-tax estimate", body)
        self.assertNotIn("Unavailable · incomplete inputs", body)
        self.assertEqual(self.path.read_bytes(), original)

    def test_unresolved_inventory_keeps_total_incomplete_with_known_subtotal(self):
        self.map_inventory(100)
        status, _, body = self.request("GET", "/shopping", query=self.shopping_query())
        self.assertEqual(status, 200)
        self.assertIn("$3.99", body)
        self.assertIn("Unavailable · incomplete inputs", body)
        self.assertIn("known subtotal is not a complete shopping total", body)
        self.assertIn("Pasta", body)

    def test_missing_and_incompatible_packages_are_not_guessed(self):
        self.map_inventory(100, complete=True)
        status, _, body = self.request("GET", "/shopping", query=self.shopping_query(product=False))
        self.assertEqual(status, 200)
        self.assertIn("No Product Selected", body)
        self.assertIn("Unavailable · incomplete inputs", body)
        incompatible = replace(self.product, id="volume-rice", contents=Quantity.from_amount(self.ingredient.id, 500, "ml"))
        self.catalog.create_product(incompatible)
        self.assertEqual(self.request("GET", "/shopping", query=self.shopping_query(**{
            f"product_{self.ingredient.id}": incompatible.id}))[0], 400)

    def test_cross_store_package_is_rejected(self):
        other = Store("other", "Other store", "Other branch")
        self.catalog.create_store(other)
        self.assertEqual(self.request("GET", "/shopping", query=self.shopping_query(store_id=other.id))[0], 400)
        self.assertEqual(self.request("GET", "/shopping", query=self.shopping_query(store_id="missing"))[0], 404)

    def test_newest_expired_quote_does_not_revive_old_fresh_price(self):
        self.map_inventory(100, complete=True)
        self.catalog.append_price(replace(self.quote, id="expired", observed_at=AS_OF - timedelta(hours=2),
                                          recorded_at=AS_OF - timedelta(hours=1), valid_until=AS_OF))
        status, _, body = self.request("GET", "/shopping", query=self.shopping_query())
        self.assertEqual(status, 200)
        self.assertIn("Expired", body)
        self.assertIn("Unavailable · incomplete inputs", body)
        self.assertNotIn("$3.99", body)

    def test_ambiguous_quotes_remain_unpriced_and_estimates_keep_status(self):
        self.map_inventory(100, complete=True)
        self.catalog.append_price(replace(self.quote, id="tied", price=Money(200)))
        body = self.request("GET", "/shopping", query=self.shopping_query())[2]
        self.assertIn("Ambiguous", body)
        self.assertIn("Unavailable · incomplete inputs", body)
        self.catalog.append_price(replace(self.quote, id="newer", observed_at=AS_OF - timedelta(hours=2),
                                          recorded_at=AS_OF - timedelta(hours=1), status="estimated", price=Money(450)))
        body = self.request("GET", "/shopping", query=self.shopping_query())[2]
        self.assertIn("Includes estimated prices", body)
        self.assertIn("$4.50", body)

    def test_readonly_saved_plan_estimate_respects_recipe_review_policy(self):
        plan = MealPlan("plan", "alice", "Weekly fixture", date(2026, 11, 23),
                        (MealPlanEntry(0, "dinner", self.recipe_id, 2, 1),))
        MealPlanRepository(self.db.connection).create(plan, acting_owner_id="alice")
        self.map_inventory(100, complete=True)
        query = {"plan_id": plan.id, "store_id": self.store.id, f"product_{self.ingredient.id}": self.product.id}
        original = self.path.read_bytes()
        status, _, body = self.request("GET", "/shopping", query=query)
        self.assertEqual(status, 200)
        self.assertIn("Weekly fixture", body)
        self.assertIn("$3.99", body)
        self.assertEqual(self.path.read_bytes(), original)
        stored = self.repository.get(self.recipe_id, acting_owner_id="alice")
        self.repository.update(replace(stored.recipe, name="Changed"), acting_owner_id="alice", expected_revision=1)
        self.assertEqual(self.request("GET", "/shopping", query=query)[0], 409)

    def test_private_recipe_and_plan_scopes_cannot_be_overridden(self):
        self.reload_actor("bob")
        self.web["app"].state.clock = lambda: AS_OF
        query = self.shopping_query(owner_id="alice", acting_owner_id="alice")
        self.assertEqual(self.request("GET", "/shopping", query=query)[0], 404)

    def test_invalid_policies_inputs_and_mixed_sources_do_not_write(self):
        original = self.path.read_bytes()
        for extra in ({"max_age_days": "-1"}, {"max_age_days": "9999"},
                      {f"servings_{self.recipe_id}": "1e999999"}, {"plan_id": "plan"}):
            with self.subTest(extra=extra):
                self.assertEqual(self.request("GET", "/shopping", query=self.shopping_query(**extra))[0], 400)
        self.assertEqual(self.path.read_bytes(), original)

    def test_no_price_or_future_package_is_not_a_zero_cost_purchase(self):
        unpriced = replace(self.product, id="no-price")
        self.catalog.create_product(unpriced)
        body = self.request("GET", "/shopping", query=self.shopping_query(**{
            f"product_{self.ingredient.id}": unpriced.id}))[2]
        self.assertIn("Unknown", body)
        self.assertIn("Unavailable · incomplete inputs", body)
        future = replace(self.product, id="future", reviewed_at=AS_OF + timedelta(days=1))
        self.catalog.create_product(future)
        self.assertEqual(self.request("GET", "/shopping", query=self.shopping_query(**{
            f"product_{self.ingredient.id}": future.id}))[0], 400)

    def test_pricing_uses_one_snapshot_during_concurrent_catalog_append(self):
        self.map_inventory(100, complete=True)
        with self.db.connection() as conn:
            conn.execute("PRAGMA journal_mode = WAL").fetchone()
        appended = False

        def concurrent_append(sql):
            nonlocal appended
            if not appended and "SELECT * FROM price_observations WHERE product_id" in sql:
                appended = True
                self.catalog.append_price(replace(self.quote, id="concurrent", observed_at=AS_OF - timedelta(hours=1),
                                                  recorded_at=AS_OF, price=Money(999)))

        @contextmanager
        def observed_connection():
            with self.db.connection() as conn:
                conn.set_trace_callback(concurrent_append)
                yield conn

        result = ShoppingPreviewService(observed_connection).preview(
            acting_owner_id="alice", requests=(RequestedRecipe(self.recipe_id, 2),),
            store_id=self.store.id, selected_products={self.ingredient.id: self.product.id},
            as_of=AS_OF, max_price_age=timedelta(days=7))
        self.assertTrue(appended)
        self.assertEqual(result.estimate.total, Money(399))
        self.assertEqual(self.catalog.select_price(self.product.id, store_id=self.store.id, as_of=AS_OF,
                                                  max_price_age=timedelta(days=7)).usable_observation.price, Money(999))

class CatalogShoppingLegacyTests(unittest.TestCase):
    setUp = recipe_ui.RecipeSetupUITests.setUp
    request = recipe_ui.RecipeSetupUITests.request

    def test_legacy_pages_and_writes_do_not_migrate(self):
        original = self.path.read_bytes()
        for method, path in (("GET", "/catalog"), ("POST", "/catalog/stores"),
                             ("GET", "/shopping"), ("POST", "/catalog/stores/x/products"),
                             ("POST", "/catalog/stores/x/products/y/prices")):
            with self.subTest(method=method, path=path):
                self.assertEqual(self.request(method, path)[0], 503)
        self.assertEqual(self.path.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
