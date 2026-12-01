"""Recipe page workflows through the real ASGI app, with disposable data only."""
from dataclasses import replace
import os
import runpy
import sys
import unittest
from unittest.mock import patch

import test_ingredient_ui as review_tests
import test_regression as regression
from ingredients import IngredientRepository
import migrations
from recipe_repository import RecipeRepository
from recipes import RecipeProvenance


class RecipeSetupUITests(unittest.TestCase):
    setUp = regression.PantryRegressionTests.setUp
    request = regression.PantryRegressionTests.request

    def test_legacy_recipe_pages_and_posts_never_migrate(self):
        original = self.path.read_bytes()
        for method, path in (("GET", "/recipes"), ("GET", "/recipes/new"),
                             ("GET", "/recipes/missing"), ("POST", "/recipes"),
                             ("POST", "/recipes/missing/edit"), ("POST", "/recipes/missing/delete")):
            with self.subTest(method=method, path=path):
                status, _, body = self.request(method, path)
                self.assertEqual(status, 503)
                self.assertIn("Recipes need setup", body)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.request("GET", "/pantry")[0], 200)


class RecipeUITests(unittest.TestCase):
    request = regression.PantryRegressionTests.request

    def setUp(self):
        with patch.dict(os.environ, {"SMART_GROCERY_OWNER_ID": "alice"}):
            regression.PantryRegressionTests.setUp(self)
        migrations.apply_migrations(self.path)
        self.repository = RecipeRepository(self.db.connection)
        self.repository.register_owner("alice", "Alice test profile")
        self.repository.register_owner("bob", "Bob test profile")
        self.ingredient = IngredientRepository(self.db.connection).create_ingredient("Rice", "dry")

    def reload_actor(self, actor):
        # Construct a new app as a server restart would; submitted forms cannot do this.
        with patch.dict(os.environ, {"SMART_GROCERY_OWNER_ID": actor}), patch.dict(
            sys.modules, {"database": self.db}
        ):
            self.web = runpy.run_path(str(regression.PROJECT_DIR / "main.py"))

    def token(self, path):
        status, _, body = self.request("GET", path)
        self.assertEqual(status, 200, body)
        return review_tests.FormInputs(body).values["form_token"]

    def recipe_form(self, *, form_token=None, **changes):
        fields = dict(form_token=form_token or self.token("/recipes/new"), name="Rice bowl",
                      base_servings="2", instructions="Cook rice.\nServe.", source_type="custom",
                      attribution="Test author", reference="", usage_note="", visibility="private")
        fields.update(changes)
        # Repeated keys preserve ingredient row order exactly as a browser form does.
        return list(fields.items()) + [("ingredient_id", self.ingredient.id), ("amount", "300"),
                                       ("unit", "g"), ("note", "Dry weight")]

    def create_recipe(self, **changes):
        status, headers, body = self.request("POST", "/recipes", form=self.recipe_form(**changes))
        self.assertEqual(status, 303, body)
        return headers[b"location"].decode().rsplit("/", 1)[1]

    def test_empty_catalog_new_form_and_profile(self):
        status, _, body = self.request("GET", "/recipes")
        self.assertEqual(status, 200)
        self.assertIn("Alice test profile", body)
        self.assertIn("No recipes yet", body)
        body = self.request("GET", "/recipes/new")[2]
        self.assertIn("/static/recipe_form.js", body)
        self.assertIn("Add ingredient", body)
        self.assertIn("Rice · dry", body)
        self.assertNotIn('name="owner_id"', body)

    def test_create_view_edit_and_delete_complete_recipe(self):
        recipe_id = self.create_recipe()
        status, _, body = self.request("GET", f"/recipes/{recipe_id}")
        self.assertEqual(status, 200)
        self.assertIn("Rice bowl", body)
        self.assertIn("Cook rice.", body)
        self.assertIn("300 g Rice", body)
        token = self.token(f"/recipes/{recipe_id}/edit")
        status, headers, _ = self.request("POST", f"/recipes/{recipe_id}/edit", form=self.recipe_form(
            form_token=token, name="Updated rice", base_servings="3/2"))
        self.assertEqual(status, 303)
        self.assertEqual(headers[b"location"], f"/recipes/{recipe_id}".encode())
        stored = self.repository.get(recipe_id, acting_owner_id="alice")
        self.assertEqual((stored.recipe.name, str(stored.recipe.base_servings), stored.revision),
                         ("Updated rice", "3/2", 2))
        token = self.token(f"/recipes/{recipe_id}/delete")
        self.assertIsNotNone(self.repository.get(recipe_id, acting_owner_id="alice"))
        status, _, _ = self.request("POST", f"/recipes/{recipe_id}/delete",
                                    form={"form_token": token, "confirmed": "yes"})
        self.assertEqual(status, 303)
        self.assertIsNone(self.repository.get(recipe_id, acting_owner_id="alice"))
        self.assertEqual(len(self.db.list_items()), 6)

    def test_multiple_rows_round_trip_and_shared_serving_preview(self):
        form = self.recipe_form() + [("ingredient_id", self.ingredient.id), ("amount", "50"),
                                     ("unit", "g"), ("note", "For garnish")]
        status, headers, _ = self.request("POST", "/recipes", form=form)
        self.assertEqual(status, 303)
        path = headers[b"location"].decode()
        status, _, body = self.request("GET", path + "/preview", query={"servings": "4"})
        self.assertEqual(status, 200)
        self.assertIn("700 g Rice", body)
        recipe = self.repository.get(path.rsplit("/", 1)[1], acting_owner_id="alice").recipe
        self.assertEqual([line.note for line in recipe.ingredients], ["Dry weight", "For garnish"])
        edit = self.request("GET", path + "/edit")[2]
        self.assertIn('value="300"', edit)
        self.assertIn('value="50"', edit)

    def test_submitted_owner_cannot_override_server_owner(self):
        recipe_id = self.create_recipe(owner_id="bob", acting_owner_id="bob")
        self.assertEqual(self.repository.get(recipe_id, acting_owner_id="alice").recipe.owner_id, "alice")
        self.assertIsNone(self.repository.get(recipe_id, acting_owner_id="bob"))

    def test_invalid_metadata_preserves_inputs_without_creating(self):
        for changes in ({"name": ""}, {"base_servings": "0"}, {"base_servings": "1/0"},
                        {"base_servings": "1e999999"}, {"instructions": ""},
                        {"source_type": "imported"}, {"visibility": "public"}, {"attribution": ""}):
            with self.subTest(changes=changes):
                status, _, body = self.request("POST", "/recipes", form=self.recipe_form(**changes))
                self.assertEqual(status, 400)
                self.assertIn('role="alert"', body)
        self.assertEqual(self.repository.list_visible(acting_owner_id="alice"), ())

    def test_unknown_units_precision_and_references_do_not_save(self):
        for field, value in (("ingredient_id", "missing"), ("amount", "0"),
                             ("amount", "0.0001"), ("amount", "1e9999999"), ("unit", "oz")):
            with self.subTest(field=field, value=value):
                form = [(key, value if key == field else item) for key, item in self.recipe_form()]
                status, _, body = self.request("POST", "/recipes", form=form)
                self.assertEqual(status, 400)
                self.assertIn('role="alert"', body)
        self.assertEqual(self.repository.list_visible(acting_owner_id="alice"), ())

    def test_misaligned_rows_are_rejected(self):
        form = [(key, value) for key, value in self.recipe_form() if key != "note"]
        status, _, body = self.request("POST", "/recipes", form=form)
        self.assertEqual(status, 400)
        self.assertIn("complete ingredient rows", body)

    def test_public_recipe_is_readonly_and_private_recipe_hidden(self):
        private_id = self.create_recipe(name="Private secret recipe")
        public_id = self.create_recipe(name="Public rice", visibility="public", usage_note="Declared sharing")
        self.reload_actor("bob")
        catalog = self.request("GET", "/recipes")[2]
        self.assertIn("Public rice", catalog)
        self.assertNotIn("Private secret recipe", catalog)
        self.assertEqual(self.request("GET", f"/recipes/{private_id}")[0], 404)
        detail = self.request("GET", f"/recipes/{public_id}")[2]
        self.assertIn("read only", detail)
        self.assertNotIn("Edit recipe", detail)
        self.assertEqual(self.request("GET", f"/recipes/{public_id}/preview", query={"servings": "1"})[0], 200)
        for method, suffix in (("GET", "edit"), ("POST", "edit"), ("GET", "delete"), ("POST", "delete")):
            with self.subTest(method=method, suffix=suffix):
                self.assertEqual(self.request(method, f"/recipes/{public_id}/{suffix}")[0], 404)

    def test_stale_edit_and_delete_do_not_overwrite_newer_revision(self):
        recipe_id = self.create_recipe()
        edit_token = self.token(f"/recipes/{recipe_id}/edit")
        delete_token = self.token(f"/recipes/{recipe_id}/delete")
        stored = self.repository.get(recipe_id, acting_owner_id="alice")
        updated = self.repository.update(replace(stored.recipe, name="Newer name"),
                                          acting_owner_id="alice", expected_revision=1)
        status, _, body = self.request("POST", f"/recipes/{recipe_id}/edit", form=self.recipe_form(
            form_token=edit_token, name="Obsolete edit"))
        self.assertEqual(status, 409)
        self.assertIn("Recipe changed", body)
        self.assertNotIn('name="form_token"', body)
        status, _, _ = self.request("POST", f"/recipes/{recipe_id}/delete",
                                    form={"form_token": delete_token, "confirmed": "yes"})
        self.assertEqual(status, 409)
        self.assertEqual(self.repository.get(recipe_id, acting_owner_id="alice"), updated)

    def test_delete_requires_confirmation_and_correct_action_token(self):
        recipe_id = self.create_recipe()
        token = self.token(f"/recipes/{recipe_id}/delete")
        status, _, body = self.request("POST", f"/recipes/{recipe_id}/delete", form={"form_token": token})
        self.assertEqual(status, 400)
        self.assertIn("Confirm deletion", body)
        edit_token = self.token(f"/recipes/{recipe_id}/edit")
        self.assertEqual(self.request("POST", f"/recipes/{recipe_id}/delete", form={
            "form_token": edit_token, "confirmed": "yes"})[0], 400)
        self.assertIsNotNone(self.repository.get(recipe_id, acting_owner_id="alice"))

    def test_tampered_missing_and_cross_recipe_tokens_are_rejected(self):
        original = self.recipe_form()
        for token in ("", "bad-token", self.token("/recipes/new") + "x"):
            with self.subTest(token=token):
                form = [(key, token if key == "form_token" else value) for key, value in original]
                self.assertEqual(self.request("POST", "/recipes", form=form)[0], 400)
        first, second = self.create_recipe(), self.create_recipe()
        token = self.token(f"/recipes/{first}/edit")
        self.assertEqual(self.request("POST", f"/recipes/{second}/edit",
                                      form=self.recipe_form(form_token=token))[0], 400)

    def test_serving_preview_is_exact_readonly_and_reports_precision_errors(self):
        recipe_id = self.create_recipe()
        original = self.repository.get(recipe_id, acting_owner_id="alice")
        pantry = [tuple(item) for item in self.db.list_items()]
        status, _, body = self.request("GET", f"/recipes/{recipe_id}/preview", query={"servings": "3/2"})
        self.assertEqual(status, 200)
        self.assertIn("225 g Rice", body)
        for servings in ("", "0", "NaN", "1/0", "1e999999", "1/7"):
            with self.subTest(servings=servings):
                status, _, body = self.request("GET", f"/recipes/{recipe_id}/preview", query={"servings": servings})
                self.assertEqual(status, 400)
                self.assertIn('role="alert"', body)
        self.assertEqual(self.repository.get(recipe_id, acting_owner_id="alice"), original)
        self.assertEqual([tuple(item) for item in self.db.list_items()], pantry)

    def test_recipe_content_is_escaped(self):
        recipe_id = self.create_recipe(name="<script>bad()</script>", instructions="<img src=x onerror=bad()>")
        body = self.request("GET", f"/recipes/{recipe_id}")[2]
        self.assertIn("&lt;script&gt;", body)
        self.assertIn("&lt;img", body)
        self.assertNotIn("<script>", body)
        self.assertNotIn("<img", body)

    def test_missing_or_unregistered_server_owner_is_setup_only(self):
        for actor in ("", "missing-owner"):
            with self.subTest(actor=actor):
                self.reload_actor(actor)
                original = self.path.read_bytes()
                status, _, body = self.request("GET", "/recipes")
                self.assertEqual(status, 503)
                self.assertIn("local recipe profile", body)
                self.assertEqual(self.request("POST", "/recipes")[0], 503)
                self.assertEqual(self.path.read_bytes(), original)
                self.assertEqual(self.request("GET", "/ingredients")[0], 200)
                self.assertEqual(self.request("GET", "/pantry")[0], 200)

    def test_unknown_recipe_returns_not_found(self):
        for suffix in ("", "/edit", "/delete", "/preview"):
            with self.subTest(suffix=suffix):
                self.assertEqual(self.request("GET", "/recipes/missing" + suffix)[0], 404)


if __name__ == "__main__":
    unittest.main()
