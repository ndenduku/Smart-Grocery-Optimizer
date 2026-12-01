"""Weekly-plan domain, persistence, recipe-change policy, and HTTP workflows."""
from dataclasses import replace
from contextlib import contextmanager
from datetime import date
from fractions import Fraction
import os
import runpy
import sqlite3
import unittest
from unittest.mock import patch
from uuid import uuid4

from ingredients import IngredientRepository
from meal_plans import MealPlan, MealPlanEntry
from meal_plan_repository import (MealPlanAccessError, MealPlanRecipeChangedError,
                                  MealPlanRepository, MealPlanRevisionError, MealPlanService)
import migrations
from quantities import Quantity
from recipe_repository import RecipeAccessError, RecipeRepository
from recipes import RecipeIngredient
import test_recipe_ui as recipe_ui


MONDAY = date(2026, 11, 23)


class MealPlanModelTests(unittest.TestCase):
    def entry(self, **changes):
        return replace(MealPlanEntry(0, "dinner", "recipe", "1.5", 1), **changes)

    def test_exact_servings_and_chronological_order(self):
        plan = MealPlan("id", "owner", "Week", MONDAY,
                        (self.entry(day=6), self.entry(slot="breakfast"), self.entry()))
        self.assertEqual([(entry.day, entry.slot) for entry in plan.entries],
                         [(0, "breakfast"), (0, "dinner"), (6, "dinner")])
        self.assertEqual(plan.entries[0].servings, Fraction(3, 2))

    def test_invalid_entry_values(self):
        for changes in ({"day": True}, {"day": 7}, {"day": -1}, {"slot": "brunch"},
                        {"recipe_id": " "}, {"servings": 0}, {"servings": 1.5},
                        {"recipe_revision": True}, {"recipe_revision": 0}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.entry(**changes)

    def test_monday_nonempty_immutable_entries_and_unique_slots(self):
        plan = MealPlan("id", "owner", "Week", MONDAY, (self.entry(),))
        for changes in ({"week_start": date(2026, 11, 24)}, {"week_start": "2026-11-23"},
                        {"entries": ()}, {"entries": [self.entry()]},
                        {"entries": (self.entry(), self.entry())}, {"name": ""}, {"owner_id": ""}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(plan, **changes)


class MealPlanWorkflowTests(unittest.TestCase):
    request = recipe_ui.RecipeUITests.request
    token = recipe_ui.RecipeUITests.token
    recipe_form = recipe_ui.RecipeUITests.recipe_form
    create_recipe = recipe_ui.RecipeUITests.create_recipe
    reload_actor = recipe_ui.RecipeUITests.reload_actor

    def setUp(self):
        # Historical v4 upgrade assertions stay pinned; catalog tests cover v5.
        manifest = patch.object(migrations, "MIGRATIONS", migrations.MIGRATIONS[:4])
        manifest.start()
        self.addCleanup(manifest.stop)
        recipe_ui.RecipeUITests.setUp(self)
        self.recipe_id = self.create_recipe()
        self.plans = MealPlanRepository(self.db.connection)
        self.service = MealPlanService(self.db.connection)

    def plan(self, **changes):
        plan = MealPlan(uuid4().hex, "alice", "Test week", MONDAY,
                        (MealPlanEntry(0, "dinner", self.recipe_id, "1.5", 1),))
        return replace(plan, **changes)

    def plan_form(self, *, form_token=None, **changes):
        fields = dict(form_token=form_token or self.token("/meal-plans/new"),
                      name="My week", week_start=MONDAY.isoformat())
        fields.update(changes)
        return list(fields.items()) + [("day", "0"), ("slot", "dinner"),
                                       ("recipe_id", self.recipe_id), ("servings", "1")]

    def create_plan(self, **changes):
        status, headers, body = self.request("POST", "/meal-plans", form=self.plan_form(**changes))
        self.assertEqual(status, 303, body)
        return headers[b"location"].decode().rsplit("/", 1)[1]

    def test_repository_create_read_list_update_delete(self):
        plan = self.plan()
        original = self.plans.create(plan, acting_owner_id="alice")
        self.assertEqual(self.plans.get(plan.id, acting_owner_id="alice"), original)
        self.assertEqual(self.plans.list_owned(acting_owner_id="alice"), (original,))
        changed = replace(plan, name="Updated week", entries=plan.entries + (
            MealPlanEntry(2, "lunch", self.recipe_id, Fraction(1, 2), 1),))
        updated = self.plans.update(changed, acting_owner_id="alice", expected_revision=1)
        self.assertEqual(updated.plan, changed)
        self.assertEqual(updated.revision, 2)
        self.assertEqual(updated.created_at, original.created_at)
        self.plans.delete(plan.id, acting_owner_id="alice", expected_revision=2)
        self.assertIsNone(self.plans.get(plan.id, acting_owner_id="alice"))
        self.assertIsNotNone(self.repository.get(self.recipe_id, acting_owner_id="alice"))
        self.assertEqual(len(self.db.list_items()), 6)

    def test_other_owners_cannot_read_mutate_or_transfer_plans(self):
        plan = self.plan()
        self.plans.create(plan, acting_owner_id="alice")
        self.assertIsNone(self.plans.get(plan.id, acting_owner_id="bob"))
        self.assertEqual(self.plans.list_owned(acting_owner_id="bob"), ())
        with self.assertRaises(MealPlanAccessError):
            self.plans.update(replace(plan, owner_id="bob"), acting_owner_id="bob", expected_revision=1)
        with self.assertRaises(MealPlanAccessError):
            self.plans.update(replace(plan, owner_id="bob"), acting_owner_id="alice", expected_revision=1)
        with self.assertRaises(MealPlanAccessError):
            self.plans.delete(plan.id, acting_owner_id="bob", expected_revision=1)

    def test_stale_plan_edits_and_deletes_are_rejected(self):
        plan = self.plan()
        self.plans.create(plan, acting_owner_id="alice")
        updated = self.plans.update(replace(plan, name="Newer"), acting_owner_id="alice", expected_revision=1)
        with self.assertRaises(MealPlanRevisionError):
            self.plans.update(plan, acting_owner_id="alice", expected_revision=1)
        with self.assertRaises(MealPlanRevisionError):
            self.plans.delete(plan.id, acting_owner_id="alice", expected_revision=1)
        self.assertEqual(self.plans.get(plan.id, acting_owner_id="alice"), updated)

    def test_recipe_changes_require_explicit_plan_review(self):
        plan = self.plan()
        self.plans.create(plan, acting_owner_id="alice")
        stored = self.repository.get(self.recipe_id, acting_owner_id="alice")
        self.repository.update(replace(stored.recipe, name="Changed recipe"), acting_owner_id="alice", expected_revision=1)
        self.assertTrue(self.service.review(plan.id, acting_owner_id="alice").needs_review)
        with self.assertRaises(MealPlanRecipeChangedError):
            self.service.preview(plan.id, acting_owner_id="alice")
        with self.assertRaises(MealPlanRecipeChangedError):
            self.plans.update(plan, acting_owner_id="alice", expected_revision=1)
        accepted = replace(plan, entries=(replace(plan.entries[0], recipe_revision=2),))
        self.plans.update(accepted, acting_owner_id="alice", expected_revision=1)
        self.assertFalse(self.service.review(plan.id, acting_owner_id="alice").needs_review)

    def test_missing_private_and_stale_recipes_cannot_be_saved(self):
        for entry in (MealPlanEntry(0, "dinner", "missing", 1, 1),
                      MealPlanEntry(0, "dinner", self.recipe_id, 1, 999)):
            with self.subTest(entry=entry), self.assertRaises((RecipeAccessError, MealPlanRecipeChangedError)):
                self.plans.create(self.plan(entries=(entry,)), acting_owner_id="alice")
        with self.assertRaises(RecipeAccessError):
            self.plans.create(self.plan(owner_id="bob"), acting_owner_id="bob")
        self.assertEqual(self.plans.list_owned(acting_owner_id="alice"), ())

    def test_failed_update_preserves_original_parent_and_entries(self):
        plan = self.plan()
        original = self.plans.create(plan, acting_owner_id="alice")
        invalid = replace(plan, name="Must not persist", entries=plan.entries + (
            MealPlanEntry(1, "lunch", "missing", 1, 1),))
        with self.assertRaises(RecipeAccessError):
            self.plans.update(invalid, acting_owner_id="alice", expected_revision=1)
        self.assertEqual(self.plans.get(plan.id, acting_owner_id="alice"), original)
        # Rehearse an actual SQL failure after the parent and some entries write.
        with self.db.connection() as conn:
            conn.execute("""CREATE TRIGGER reject_test_entry BEFORE INSERT ON meal_plan_entries
                WHEN NEW.day = 1 BEGIN SELECT RAISE(ABORT, 'test failure'); END""")
        changed = replace(plan, name="Rollback SQL", entries=plan.entries + (
            MealPlanEntry(1, "lunch", self.recipe_id, 1, 1),))
        with self.assertRaises(sqlite3.IntegrityError):
            self.plans.update(changed, acting_owner_id="alice", expected_revision=1)
        self.assertEqual(self.plans.get(plan.id, acting_owner_id="alice"), original)

    def test_plan_preview_aggregates_repeated_recipe_and_subtracts_stock_once(self):
        plan = self.plan(entries=(MealPlanEntry(0, "dinner", self.recipe_id, 1, 1),
                                  MealPlanEntry(1, "lunch", self.recipe_id, 1, 1)))
        self.plans.create(plan, acting_owner_id="alice")
        ingredients = IngredientRepository(self.db.connection)
        ingredients.save_mapping(ingredients.pantry_snapshot(1), Quantity.from_amount(self.ingredient.id, 100, "g"), "Reviewed")
        original = self.path.read_bytes()
        preview = self.service.preview(plan.id, acting_owner_id="alice")
        self.assertEqual(preview.groceries.preview.lines[0].missing.amount_in("g"), 200)
        self.assertEqual(len(preview.groceries.preview.unmapped_items), 5)
        self.assertEqual(self.path.read_bytes(), original)

    def test_recipe_visibility_loss_hides_name_and_blocks_preview(self):
        stored = self.repository.get(self.recipe_id, acting_owner_id="alice")
        public = replace(stored.recipe, name="Previously shared title", visibility="public",
                         provenance=replace(stored.recipe.provenance, usage_note="Declared sharing"))
        self.repository.update(public, acting_owner_id="alice", expected_revision=1)
        plan = self.plan(owner_id="bob", entries=(MealPlanEntry(0, "dinner", self.recipe_id, 1, 2),))
        self.plans.create(plan, acting_owner_id="bob")
        self.repository.update(replace(public, visibility="private"), acting_owner_id="alice", expected_revision=2)
        review = self.service.review(plan.id, acting_owner_id="bob")
        self.assertIsNone(review.entries[0].current_recipe)
        with self.assertRaises(MealPlanRecipeChangedError):
            self.service.preview(plan.id, acting_owner_id="bob")
        self.reload_actor("bob")
        status, _, body = self.request("GET", f"/meal-plans/{plan.id}")
        self.assertEqual(status, 200)
        self.assertIn("Recipe unavailable", body)
        self.assertNotIn("Previously shared title", body)
        self.assertEqual(self.request("GET", f"/meal-plans/{plan.id}/groceries")[0], 409)

    def test_ui_create_reopen_edit_and_delete(self):
        plan_id = self.create_plan(owner_id="bob")
        stored = self.plans.get(plan_id, acting_owner_id="alice")
        self.assertEqual(stored.plan.owner_id, "alice")
        status, _, body = self.request("GET", f"/meal-plans/{plan_id}")
        self.assertEqual(status, 200)
        self.assertIn("Monday", body)
        self.assertIn("Dinner", body)
        self.assertIn("Rice bowl", body)
        self.assertIn("My week", self.request("GET", "/meal-plans")[2])
        token = self.token(f"/meal-plans/{plan_id}/edit")
        status, _, _ = self.request("POST", f"/meal-plans/{plan_id}/edit", form=self.plan_form(
            form_token=token, name="Edited week"))
        self.assertEqual(status, 303)
        self.assertEqual(self.plans.get(plan_id, acting_owner_id="alice").revision, 2)
        token = self.token(f"/meal-plans/{plan_id}/delete")
        self.assertEqual(self.request("POST", f"/meal-plans/{plan_id}/delete", form={"form_token": token})[0], 400)
        self.assertEqual(self.request("POST", f"/meal-plans/{plan_id}/delete",
                                      form={"form_token": token, "confirmed": "yes"})[0], 303)
        self.assertIsNone(self.plans.get(plan_id, acting_owner_id="alice"))

    def test_ui_multiple_meals_and_readonly_grocery_preview(self):
        form = self.plan_form() + [("day", "1"), ("slot", "lunch"),
                                   ("recipe_id", self.recipe_id), ("servings", "1")]
        status, headers, body = self.request("POST", "/meal-plans", form=form)
        self.assertEqual(status, 303, body)
        path = headers[b"location"].decode()
        original = self.path.read_bytes()
        status, _, body = self.request("GET", path + "/groceries")
        self.assertEqual(status, 200)
        self.assertIn("300 g", body)
        self.assertIn("Unresolved pantry items", body)
        self.assertEqual(self.path.read_bytes(), original)

    def test_ui_duplicate_slots_invalid_dates_and_servings(self):
        for changes in ({"week_start": "2026-11-24"}, {"week_start": "bad"}, {"name": ""}):
            with self.subTest(changes=changes):
                self.assertEqual(self.request("POST", "/meal-plans", form=self.plan_form(**changes))[0], 400)
        duplicate = self.plan_form() + [("day", "0"), ("slot", "dinner"),
                                        ("recipe_id", self.recipe_id), ("servings", "1")]
        self.assertEqual(self.request("POST", "/meal-plans", form=duplicate)[0], 400)
        malformed = [(key, "1e999999" if key == "servings" else value) for key, value in self.plan_form()]
        self.assertEqual(self.request("POST", "/meal-plans", form=malformed)[0], 400)
        self.assertEqual(self.plans.list_owned(acting_owner_id="alice"), ())

    def test_ui_stale_plan_token_and_wrong_action_are_rejected(self):
        plan_id = self.create_plan()
        token = self.token(f"/meal-plans/{plan_id}/edit")
        delete_token = self.token(f"/meal-plans/{plan_id}/delete")
        stored = self.plans.get(plan_id, acting_owner_id="alice")
        self.plans.update(replace(stored.plan, name="Newer"), acting_owner_id="alice", expected_revision=1)
        self.assertEqual(self.request("POST", f"/meal-plans/{plan_id}/edit", form=self.plan_form(form_token=token))[0], 409)
        self.assertEqual(self.request("POST", f"/meal-plans/{plan_id}/delete", form={
            "form_token": delete_token, "confirmed": "yes"})[0], 409)
        fresh_edit = self.token(f"/meal-plans/{plan_id}/edit")
        self.assertEqual(self.request("POST", f"/meal-plans/{plan_id}/delete", form={
            "form_token": fresh_edit, "confirmed": "yes"})[0], 400)

    def test_ui_recipe_change_requires_reload_then_explicit_resave(self):
        plan_id = self.create_plan()
        old_token = self.token(f"/meal-plans/{plan_id}/edit")
        stored = self.repository.get(self.recipe_id, acting_owner_id="alice")
        self.repository.update(replace(stored.recipe, name="Changed"), acting_owner_id="alice", expected_revision=1)
        self.assertEqual(self.request("GET", f"/meal-plans/{plan_id}/groceries")[0], 409)
        self.assertEqual(self.request("POST", f"/meal-plans/{plan_id}/edit",
                                      form=self.plan_form(form_token=old_token))[0], 409)
        fresh_token = self.token(f"/meal-plans/{plan_id}/edit")
        self.assertEqual(self.request("POST", f"/meal-plans/{plan_id}/edit",
                                      form=self.plan_form(form_token=fresh_token))[0], 303)
        self.assertEqual(self.request("GET", f"/meal-plans/{plan_id}/groceries")[0], 200)

    def test_ui_recipe_change_during_new_plan_form_does_not_silently_accept(self):
        form = self.plan_form()
        stored = self.repository.get(self.recipe_id, acting_owner_id="alice")
        self.repository.update(replace(stored.recipe, name="Changed"), acting_owner_id="alice", expected_revision=1)
        self.assertEqual(self.request("POST", "/meal-plans", form=form)[0], 409)
        self.assertEqual(self.plans.list_owned(acting_owner_id="alice"), ())

    def test_ui_other_owner_gets_not_found_for_every_plan_action(self):
        plan_id = self.create_plan()
        self.reload_actor("bob")
        for method, suffix in (("GET", ""), ("GET", "/edit"), ("POST", "/edit"),
                               ("GET", "/delete"), ("POST", "/delete"), ("GET", "/groceries")):
            with self.subTest(method=method, suffix=suffix):
                self.assertEqual(self.request(method, f"/meal-plans/{plan_id}" + suffix)[0], 404)
        self.assertNotIn("My week", self.request("GET", "/meal-plans")[2])

    def test_ui_tampered_tokens_and_missing_plan_fail_safely(self):
        form = self.plan_form()
        altered = [(key, value + "x" if key == "form_token" else value) for key, value in form]
        self.assertEqual(self.request("POST", "/meal-plans", form=altered)[0], 400)
        self.assertEqual(self.request("GET", "/meal-plans/missing")[0], 404)
        self.assertEqual(self.plans.list_owned(acting_owner_id="alice"), ())

    def test_referenced_recipe_deletion_explains_conflict_until_plan_removed(self):
        plan_id = self.create_plan()
        token = self.token(f"/recipes/{self.recipe_id}/delete")
        status, _, body = self.request("POST", f"/recipes/{self.recipe_id}/delete", form={
            "form_token": token, "confirmed": "yes"})
        self.assertEqual(status, 409)
        self.assertIn("used by a saved meal plan", body)
        self.plans.delete(plan_id, acting_owner_id="alice", expected_revision=1)
        self.assertEqual(self.request("POST", f"/recipes/{self.recipe_id}/delete", form={
            "form_token": token, "confirmed": "yes"})[0], 303)

    def test_version_three_upgrade_preserves_recipes_and_failed_upgrade_rolls_back(self):
        older = self.path.parent / "older.db"
        with patch.object(migrations, "MIGRATIONS", migrations.MIGRATIONS[:3]):
            migrations.initialize_database(older)
        with patch.dict(os.environ, {"SMART_GROCERY_DATABASE_PATH": str(older)}):
            db = runpy.run_path(str(recipe_ui.regression.PROJECT_DIR / "database.py"))
        repository = RecipeRepository(db["connection"])
        repository.register_owner("alice", "Test")
        ingredient = IngredientRepository(db["connection"]).create_ingredient("Rice")
        original = self.repository.get(self.recipe_id, acting_owner_id="alice").recipe
        original = replace(original, ingredients=(RecipeIngredient(Quantity.from_amount(ingredient.id, 1, "g")),))
        before = repository.create(original, acting_owner_id="alice")
        fourth = migrations.MIGRATIONS[3]
        broken = replace(fourth, statements=fourth.statements + ("INSERT INTO missing_table VALUES (1)",))
        with patch.object(migrations, "MIGRATIONS", migrations.MIGRATIONS[:3] + (broken,)):
            with self.assertRaises(sqlite3.OperationalError):
                migrations.apply_migrations(older)
        self.assertEqual(migrations.migration_status(older).version, 3)
        with db["connection"]() as conn:
            self.assertIsNone(conn.execute("SELECT name FROM sqlite_master WHERE name = 'meal_plans'").fetchone())
        self.assertEqual(migrations.apply_migrations(older).version, 4)
        self.assertEqual(repository.get(original.id, acting_owner_id="alice"), before)

    def test_quantity_capacity_and_unregistered_owner_are_rejected(self):
        huge = replace(self.plan().entries[0], servings=Fraction(2**63))
        with self.assertRaises(ValueError):
            self.plans.create(self.plan(entries=(huge,)), acting_owner_id="alice")
        with self.assertRaises(MealPlanAccessError):
            self.plans.create(self.plan(), acting_owner_id="missing")
        self.assertEqual(self.plans.list_owned(acting_owner_id="alice"), ())

    def test_recipe_change_during_preview_cannot_mix_plan_and_recipe_snapshots(self):
        plan = self.plan()
        self.plans.create(plan, acting_owner_id="alice")
        with self.db.connection() as conn:
            conn.execute("PRAGMA journal_mode = WAL").fetchone()
        changed = False

        def concurrent_recipe_edit(sql):
            nonlocal changed
            if not changed and sql.startswith("SELECT * FROM recipes WHERE owner_id"):
                changed = True
                with self.db.connection() as writer:
                    writer.execute("UPDATE recipes SET revision = revision + 1 WHERE id = ?", (self.recipe_id,))
                    writer.execute("UPDATE recipe_ingredients SET quantity_ticks = 600000 WHERE recipe_id = ?",
                                   (self.recipe_id,))

        @contextmanager
        def observed_connection():
            with self.db.connection() as conn:
                conn.set_trace_callback(concurrent_recipe_edit)
                yield conn

        result = MealPlanService(observed_connection).preview(plan.id, acting_owner_id="alice")
        self.assertTrue(changed)
        # The original 300 g / 2-serving recipe still governs this 1.5-serving read.
        self.assertEqual(result.groceries.preview.lines[0].required.amount_in("g"), 225)
        self.assertFalse(result.review.needs_review)
        # A subsequent read must detect the newly committed recipe revision.
        self.assertTrue(self.service.review(plan.id, acting_owner_id="alice").needs_review)


class MealPlanLegacyTests(unittest.TestCase):
    setUp = recipe_ui.RecipeSetupUITests.setUp
    request = recipe_ui.RecipeSetupUITests.request

    def test_legacy_pages_never_migrate(self):
        original = self.path.read_bytes()
        for method, path in (("GET", "/meal-plans"), ("GET", "/meal-plans/new"),
                             ("POST", "/meal-plans"), ("GET", "/meal-plans/missing/groceries")):
            with self.subTest(method=method, path=path):
                self.assertEqual(self.request(method, path)[0], 503)
        self.assertEqual(self.path.read_bytes(), original)

    def test_version_three_database_requires_explicit_plan_upgrade(self):
        with patch.object(migrations, "MIGRATIONS", migrations.MIGRATIONS[:3]):
            migrations.apply_migrations(self.path)
        original = self.path.read_bytes()
        self.assertEqual(self.request("GET", "/meal-plans")[0], 503)
        self.assertEqual(self.request("POST", "/meal-plans")[0], 503)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(migrations.migration_status(self.path).version, 3)


if __name__ == "__main__":
    unittest.main()
