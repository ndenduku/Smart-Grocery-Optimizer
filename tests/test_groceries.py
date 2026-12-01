"""Pure grocery projections and full read-only workflows on disposable data."""
from contextlib import contextmanager
from dataclasses import replace
import unittest

from groceries import (GroceryPreviewService, RequestedRecipe, build_grocery_preview)
from ingredients import IngredientRepository, PantryProjection, PantrySnapshot
from quantities import Quantity
from recipe_repository import RecipeAccessError
from recipes import RecipePrecisionError, RecipeSelection
import test_recipe_ui as recipe_ui
import test_recipes as recipe_models


class GroceryCalculationTests(unittest.TestCase):
    def selection(self, amount=550, *, ingredient="rice", unit="g", servings=1, base=1):
        recipe = recipe_models.rice_recipe(servings=base, amount=amount, unit=unit, ingredient=ingredient)
        return RecipeSelection(recipe, servings)

    def test_shared_demand_and_multiple_holdings_subtract_once(self):
        selections = (self.selection(200), self.selection(350))
        stock = (Quantity.from_amount("rice", 100, "g"), Quantity.from_amount("rice", "0.2", "kg"))
        result = build_grocery_preview(selections, PantryProjection(stock, ()))
        line = result.lines[0]
        self.assertEqual(tuple(value.amount_in("g") for value in (
            line.required, line.available, line.used, line.missing)), (550, 300, 300, 250))
        self.assertTrue(result.complete)
        self.assertEqual(stock[0].amount_in("g"), 100)

    def test_absent_excess_and_zero_stock(self):
        for available, used, missing in ((0, 0, 550), (550, 550, 0), (1000, 550, 0)):
            with self.subTest(available=available):
                pantry = PantryProjection((Quantity.from_amount("rice", available, "g"),), ())
                line = build_grocery_preview((self.selection(),), pantry).lines[0]
                self.assertEqual(line.used.amount_in("g"), used)
                self.assertEqual(line.missing.amount_in("g"), missing)
        line = build_grocery_preview((self.selection(),), PantryProjection((), ())).lines[0]
        self.assertEqual(line.available.ticks, 0)
        self.assertEqual(line.missing.amount_in("g"), 550)

    def test_unmapped_stock_is_excluded_and_keeps_preview_incomplete(self):
        unknown = PantrySnapshot(1, "Unreviewed rice", 2, "bag")
        result = build_grocery_preview((self.selection(),), PantryProjection((), (unknown,)))
        self.assertEqual(result.unmapped_items, (unknown,))
        self.assertFalse(result.complete)
        self.assertEqual(result.lines[0].missing.amount_in("g"), 550)

    def test_conflicting_stock_leaves_shortfall_unresolved(self):
        stock = (Quantity.from_amount("rice", 100, "g"), Quantity.from_amount("rice", 500, "ml"))
        result = build_grocery_preview((self.selection(),), PantryProjection(stock, ()))
        line = result.lines[0]
        self.assertEqual(line.conflicting_dimensions, ("volume",))
        self.assertEqual((line.available, line.used, line.missing), (None, None, None))
        self.assertFalse(result.complete)

    def test_unrelated_conflicts_do_not_block_demanded_ingredients(self):
        stock = (Quantity.from_amount("beans", 100, "g"), Quantity.from_amount("beans", 100, "ml"))
        result = build_grocery_preview((self.selection(),), PantryProjection(stock, ()))
        self.assertTrue(result.complete)
        self.assertEqual(result.lines[0].missing.amount_in("g"), 550)

    def test_conflicts_preserve_other_resolved_lines(self):
        selections = (self.selection(), self.selection(100, ingredient="beans"))
        stock = (Quantity.from_amount("rice", 100, "ml"), Quantity.from_amount("beans", 50, "g"))
        result = build_grocery_preview(selections, PantryProjection(stock, ()))
        self.assertIsNone(result.lines[0].missing)
        self.assertEqual(result.lines[1].missing.amount_in("g"), 50)

    def test_complete_selection_aggregation_precedes_precision_check(self):
        selection = self.selection(1, unit="mg", base=3)
        result = build_grocery_preview((selection,) * 3, PantryProjection((), ()))
        self.assertEqual(result.lines[0].missing.ticks, 1)
        with self.assertRaises(RecipePrecisionError):
            build_grocery_preview((selection,), PantryProjection((), ()))

    def test_empty_selections_and_cross_dimension_recipe_demand_fail(self):
        with self.assertRaises(ValueError):
            build_grocery_preview((), PantryProjection((), ()))
        with self.assertRaises(ValueError):
            build_grocery_preview((self.selection(), self.selection(unit="ml")), PantryProjection((), ()))


class GroceryWorkflowTests(unittest.TestCase):
    # Reuse isolated setup/helpers without inheriting and rerunning recipe UI tests.
    setUp = recipe_ui.RecipeUITests.setUp
    request = recipe_ui.RecipeUITests.request
    token = recipe_ui.RecipeUITests.token
    recipe_form = recipe_ui.RecipeUITests.recipe_form
    create_recipe = recipe_ui.RecipeUITests.create_recipe
    reload_actor = recipe_ui.RecipeUITests.reload_actor

    def map_stock(self, item_id=1, amount=100, unit="g"):
        repository = IngredientRepository(self.db.connection)
        repository.save_mapping(repository.pantry_snapshot(item_id),
                                Quantity.from_amount(self.ingredient.id, amount, unit), "Reviewed test total")

    def preview_query(self, recipe_id, servings="2"):
        return [("recipe_id", recipe_id), (f"servings_{recipe_id}", servings)]

    def test_selection_page_lists_visible_recipes(self):
        recipe_id = self.create_recipe()
        status, _, body = self.request("GET", "/groceries")
        self.assertEqual(status, 200)
        self.assertIn("Rice bowl", body)
        self.assertIn(f'name="servings_{recipe_id}"', body)
        self.assertNotIn('name="owner_id"', body)

    def test_preview_shortfall_and_unmapped_items_are_readonly(self):
        recipe_id = self.create_recipe()
        self.map_stock(amount=100)
        original = self.path.read_bytes()
        status, _, body = self.request("GET", "/groceries/preview", query=self.preview_query(recipe_id))
        self.assertEqual(status, 200)
        self.assertIn("300 g", body)
        self.assertIn("100 g", body)
        self.assertIn("200 g", body)
        self.assertIn("preview is incomplete", body)
        self.assertIn("Pasta", body)
        self.assertIn("/ingredients/pantry/2/review", body)
        self.assertNotIn("/ingredients/pantry/1/review", body)
        self.assertEqual(self.path.read_bytes(), original)

    def test_two_selected_recipes_share_stock_once(self):
        first = self.create_recipe(name="First rice")
        second = self.create_recipe(name="Second rice")
        self.map_stock(amount=100)
        query = self.preview_query(first, "1") + self.preview_query(second, "1")
        status, _, body = self.request("GET", "/groceries/preview", query=query)
        self.assertEqual(status, 200)
        self.assertIn("200 g", body)
        snapshot = GroceryPreviewService(self.db.connection).preview(
            (RequestedRecipe(first, 1), RequestedRecipe(second, 1)), acting_owner_id="alice")
        self.assertEqual(snapshot.preview.lines[0].missing.amount_in("g"), 200)

    def test_form_replacement_recalculates_without_persisting_selections(self):
        first, second = self.create_recipe(), self.create_recipe(name="Other recipe")
        self.map_stock(amount=100)
        both = self.preview_query(first, "1") + self.preview_query(second, "1")
        one = self.preview_query(first, "1")
        service = GroceryPreviewService(self.db.connection)
        self.assertEqual(self.request("GET", "/groceries/preview", query=both)[0], 200)
        self.assertEqual(self.request("GET", "/groceries/preview", query=one)[0], 200)
        result = service.preview((RequestedRecipe(first, 1),), acting_owner_id="alice")
        self.assertEqual(result.preview.lines[0].missing.amount_in("g"), 50)
        self.assertEqual(len(result.preview.selections), 1)

    def test_incompatible_stock_is_flagged_not_converted(self):
        recipe_id = self.create_recipe()
        self.map_stock(amount=100, unit="ml")
        status, _, body = self.request("GET", "/groceries/preview", query=self.preview_query(recipe_id))
        self.assertEqual(status, 200)
        self.assertIn("Needs review", body)
        self.assertIn("incompatible dimensions (volume)", body)
        self.assertIn("No conversion or shortfall has been assumed", body)

    def test_private_or_missing_recipe_ids_return_same_not_found(self):
        recipe_id = self.create_recipe(name="Private secret")
        self.reload_actor("bob")
        for selected in (recipe_id, "missing"):
            with self.subTest(selected=selected):
                status, _, body = self.request("GET", "/groceries/preview", query=self.preview_query(selected))
                self.assertEqual(status, 404)
                self.assertIn("Selected recipe not found", body)
                self.assertNotIn("Private secret", body)
        with self.assertRaises(RecipeAccessError):
            GroceryPreviewService(self.db.connection).preview((RequestedRecipe(recipe_id, 1),), acting_owner_id="bob")

    def test_public_recipes_and_server_actor_scope_are_respected(self):
        recipe_id = self.create_recipe(visibility="public", usage_note="Declared sharing")
        self.reload_actor("bob")
        query = self.preview_query(recipe_id) + [("owner_id", "alice"), ("acting_owner_id", "alice")]
        self.assertEqual(self.request("GET", "/groceries/preview", query=query)[0], 200)

    def test_invalid_empty_duplicate_and_precision_selections_fail(self):
        recipe_id = self.create_recipe()
        for query in ([], self.preview_query(recipe_id, "0"), self.preview_query(recipe_id, "1e9999999"),
                      self.preview_query(recipe_id, "1/7"),
                      self.preview_query(recipe_id) + self.preview_query(recipe_id)):
            with self.subTest(query=query):
                status, _, body = self.request("GET", "/groceries/preview", query=query)
                self.assertEqual(status, 400)
                self.assertIn('role="alert"', body)

    def test_unmapped_or_deleted_mapping_is_not_reused(self):
        recipe_id = self.create_recipe()
        self.map_stock(amount=100)
        self.db.save_item("Rice changed", 1, 5, "bag", 200, 1)
        result = GroceryPreviewService(self.db.connection).preview((RequestedRecipe(recipe_id, 2),), acting_owner_id="alice")
        self.assertEqual(result.preview.lines[0].missing.amount_in("g"), 300)
        self.assertEqual(len(result.preview.unmapped_items), 6)

    def test_request_limits_and_shared_connection_guards(self):
        service = GroceryPreviewService(self.db.connection)
        for requests in ((), (RequestedRecipe("id", 1),) * 101, (None,)):
            with self.subTest(requests=requests), self.assertRaises(ValueError):
                service.preview(requests, acting_owner_id="alice")
        with self.db.connection() as conn:
            for read in (lambda: self.repository.list_visible(acting_owner_id="alice", connection=conn),
                         lambda: IngredientRepository(self.db.connection).project_pantry(connection=conn),
                         lambda: IngredientRepository(self.db.connection).list_ingredients(connection=conn)):
                with self.assertRaises(ValueError):
                    read()

    def test_preview_uses_one_snapshot_during_concurrent_edit(self):
        recipe_id = self.create_recipe()
        self.map_stock(amount=100)
        # WAL lets a writer commit while the preview retains its established
        # read snapshot. Only this disposable fixture changes journal mode.
        with self.db.connection() as conn:
            conn.execute("PRAGMA journal_mode = WAL").fetchone()
        edited = False

        def concurrent_edit(sql):
            nonlocal edited
            if not edited and "SELECT p.id, p.name" in sql:
                edited = True
                with self.db.connection() as writer:
                    writer.execute("UPDATE pantry_items SET quantity = 3 WHERE id = 1")
                    writer.execute("UPDATE ingredients SET name = 'Changed label' WHERE id = ?", (self.ingredient.id,))

        @contextmanager
        def observed_connection():
            with self.db.connection() as conn:
                conn.set_trace_callback(concurrent_edit)
                yield conn

        snapshot = GroceryPreviewService(observed_connection).preview(
            (RequestedRecipe(recipe_id, 2),), acting_owner_id="alice")
        self.assertTrue(edited)
        self.assertEqual(snapshot.preview.lines[0].available.amount_in("g"), 100)
        self.assertEqual(snapshot.ingredients[0].name, "Rice")
        current = IngredientRepository(self.db.connection).project_pantry()
        self.assertEqual(current.quantities, ())
        self.assertEqual(len(current.unmapped_items), 6)

    def test_missing_owner_setup_is_readonly(self):
        self.reload_actor("")
        original = self.path.read_bytes()
        self.assertEqual(self.request("GET", "/groceries")[0], 503)
        self.assertEqual(self.request("GET", "/groceries/preview")[0], 503)
        self.assertEqual(self.path.read_bytes(), original)


class GroceryLegacySetupTests(unittest.TestCase):
    setUp = recipe_ui.RecipeSetupUITests.setUp
    request = recipe_ui.RecipeSetupUITests.request

    def test_legacy_database_is_not_migrated_by_grocery_pages(self):
        original = self.path.read_bytes()
        for path in ("/groceries", "/groceries/preview"):
            with self.subTest(path=path):
                self.assertEqual(self.request("GET", path)[0], 503)
        self.assertEqual(self.path.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
