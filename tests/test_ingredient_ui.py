"""Exercise review forms through the real app on disposable legacy/latest databases."""
from html.parser import HTMLParser
import unittest

from ingredients import IngredientRepository
import migrations
import test_regression as regression


class FormInputs(HTMLParser):
    """Read hidden values as a browser would, including HTML entity decoding."""

    def __init__(self, html):
        super().__init__()
        self.values = {}
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "input" and "name" in attrs:
            self.values[attrs["name"]] = attrs.get("value", "")


class LegacyIngredientUITests(unittest.TestCase):
    # Reuse the isolated fixture and ASGI helper without inheriting its test cases.
    setUp = regression.PantryRegressionTests.setUp
    request = regression.PantryRegressionTests.request

    def test_legacy_pages_offer_setup_without_touching_database(self):
        original = self.path.read_bytes()
        for path in ("/ingredients", "/ingredients/pantry/1/review"):
            with self.subTest(path=path):
                status, _, body = self.request("GET", path)
                self.assertEqual(status, 503)
                self.assertIn("Ingredient review needs setup", body)
                self.assertIn("Return to pantry", body)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.request("GET", "/pantry")[0], 200)
        self.assertEqual(self.request("GET", "/reports")[0], 200)

    def test_legacy_post_actions_do_not_migrate(self):
        original = self.path.read_bytes()
        for path in ("/ingredients", "/ingredients/aliases", "/ingredients/pantry/1/review"):
            with self.subTest(path=path):
                self.assertEqual(self.request("POST", path, form={"name": "Rice"})[0], 503)
        self.assertEqual(self.path.read_bytes(), original)


class IngredientUITests(unittest.TestCase):
    request = regression.PantryRegressionTests.request

    def setUp(self):
        regression.PantryRegressionTests.setUp(self)
        migrations.apply_migrations(self.path)
        self.repository = IngredientRepository(self.db.connection)
        self.ingredient = self.repository.create_ingredient("Brown rice", "dry", 1)

    def mapping_form(self, item_id=1):
        status, _, body = self.request("GET", f"/ingredients/pantry/{item_id}/review")
        self.assertEqual(status, 200)
        token = FormInputs(body).values["review_token"]
        return dict(review_token=token, ingredient_id=self.ingredient.id, amount="300",
                    unit="g", review_note="Reviewed total usable contents", confirmed="yes")

    def count_mappings(self):
        with self.db.connection() as conn:
            return conn.execute("SELECT COUNT(*) FROM pantry_ingredient_mappings").fetchone()[0]

    def test_overview_renders_catalog_and_unresolved_inventory(self):
        status, _, body = self.request("GET", "/ingredients")
        self.assertEqual(status, 200)
        self.assertIn("Unresolved pantry items", body)
        self.assertIn("Brown rice", body)
        self.assertIn("dry", body)
        self.assertEqual(body.count(">Unresolved</td>"), 6)
        self.assertIn("/ingredients/pantry/1/review", body)

    def test_create_identity_and_escaped_display(self):
        status, headers, _ = self.request("POST", "/ingredients", form={
            "name": "<script>alert(1)</script>", "preparation_state": "cooked", "category_id": "1"})
        self.assertEqual(status, 303)
        self.assertEqual(headers[b"location"], b"/ingredients")
        body = self.request("GET", "/ingredients")[2]
        self.assertIn("&lt;script&gt;", body)
        self.assertNotIn("<script>", body)
        self.assertEqual(len(self.repository.list_ingredients()), 2)

    def test_invalid_identity_preserves_form_and_catalog(self):
        for category in ("bad", "999"):
            with self.subTest(category=category):
                status, _, body = self.request("POST", "/ingredients", form={
                    "name": "New rice", "preparation_state": "dry", "category_id": category})
                self.assertEqual(status, 400)
                self.assertIn('role="alert"', body)
                self.assertEqual(FormInputs(body).values["name"], "New rice")
        self.assertEqual(len(self.repository.list_ingredients()), 1)

    def test_alias_review_and_ambiguous_candidate_lookup(self):
        cooked = self.repository.create_ingredient("Brown rice", "cooked")
        for ingredient in (self.ingredient, cooked):
            status, _, _ = self.request("POST", "/ingredients/aliases", form={
                "ingredient_id": ingredient.id, "alias": "rice", "review_note": "Reviewed label"})
            self.assertEqual(status, 303)
        status, _, body = self.request("GET", "/ingredients", query={"alias": "RICE"})
        self.assertEqual(status, 200)
        self.assertIn("Candidates for", body)
        self.assertIn("cooked", body)
        self.assertIn("dry", body)
        self.assertNotIn(" selected", self.request("GET", "/ingredients/pantry/1/review")[2])
        self.assertEqual(self.count_mappings(), 0)

    def test_invalid_alias_is_actionable(self):
        status, _, body = self.request("POST", "/ingredients/aliases", form={
            "ingredient_id": "missing", "alias": "rice", "review_note": "Reviewed"})
        self.assertEqual(status, 400)
        self.assertIn("Ingredient not found", body)
        self.assertEqual(FormInputs(body).values["alias"], "rice")

    def test_review_form_has_explicit_units_and_no_inferred_total(self):
        body = self.request("GET", "/ingredients/pantry/1/review")[2]
        self.assertIn("total usable contents", body)
        self.assertIn("2.0 1 lb bag", body)
        self.assertEqual(FormInputs(body).values["amount"], "")
        self.assertIn('value="mg"', body)
        self.assertNotIn('value="oz"', body)

    def test_save_review_keeps_legacy_values_and_updates_overview(self):
        original = tuple(self.db.get_item(1))
        form = self.mapping_form()
        status, headers, _ = self.request("POST", "/ingredients/pantry/1/review", form=form)
        self.assertEqual(status, 303)
        self.assertEqual(headers[b"location"], b"/ingredients")
        self.assertEqual(tuple(self.db.get_item(1)), original)
        self.assertEqual(self.repository.project_pantry().quantities[0].amount_in("g"), 300)
        body = self.request("GET", "/ingredients")[2]
        self.assertEqual(body.count(">Unresolved</td>"), 5)
        self.assertEqual(body.count(">Reviewed</td>"), 1)

    def test_invalid_quantities_and_missing_confirmation_never_save(self):
        form = self.mapping_form()
        for field, value in (("amount", "NaN"), ("amount", "-1"), ("amount", "0.0001"),
                             ("amount", "1e999999999"), ("amount", "9999999999999999999"),
                             ("unit", "oz"), ("confirmed", ""), ("review_note", ""),
                             ("ingredient_id", "missing")):
            with self.subTest(field=field, value=value):
                status, _, body = self.request("POST", "/ingredients/pantry/1/review",
                                               form={**form, field: value})
                self.assertEqual(status, 400)
                self.assertIn('role="alert"', body)
        self.assertEqual(self.count_mappings(), 0)

    def test_tampered_missing_or_cross_item_token_is_rejected(self):
        form = self.mapping_form()
        for token in ("", form["review_token"] + "x", "not-a-valid-form"):
            with self.subTest(token=token):
                status, _, body = self.request("POST", "/ingredients/pantry/1/review",
                                               form={**form, "review_token": token})
                self.assertEqual(status, 400)
                self.assertIn("Review form expired or is invalid", body)
        self.assertEqual(self.request("POST", "/ingredients/pantry/2/review", form=form)[0], 400)
        self.assertEqual(self.count_mappings(), 0)

    def test_stale_review_returns_conflict_and_clears_total(self):
        form = self.mapping_form()
        self.db.save_item("Brown rice", 1, 3, "1 lb bag", 179, 1)
        status, _, body = self.request("POST", "/ingredients/pantry/1/review", form=form)
        self.assertEqual(status, 409)
        self.assertIn("Pantry item changed", body)
        self.assertIn("3.0 1 lb bag", body)
        self.assertEqual(FormInputs(body).values["amount"], "")
        self.assertEqual(self.count_mappings(), 0)

    def test_invalid_stale_review_cannot_be_silently_refreshed(self):
        form = self.mapping_form()
        self.db.save_item("Renamed rice", 1, 2, "1 lb bag", 179, 1)
        for changes in ({"confirmed": ""}, {"ingredient_id": "missing"}):
            with self.subTest(changes=changes):
                status, _, body = self.request("POST", "/ingredients/pantry/1/review", form={**form, **changes})
                self.assertEqual(status, 409)
                self.assertEqual(FormInputs(body).values["amount"], "")

    def test_deleted_item_or_unknown_review_is_not_found(self):
        form = self.mapping_form()
        self.db.delete_item(1)
        self.assertEqual(self.request("POST", "/ingredients/pantry/1/review", form=form)[0], 404)
        self.assertEqual(self.request("GET", "/ingredients/pantry/999/review")[0], 404)


if __name__ == "__main__":
    unittest.main()
