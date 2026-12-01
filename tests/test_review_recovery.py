"""Actionable review recovery, exact unknowns and owner-safe stale-plan links."""
from contextlib import contextmanager
from dataclasses import replace
import unittest

from groceries import GroceryPreviewService, RequestedRecipe
from ingredients import IngredientRepository
from meal_plan_repository import MealPlanRepository
from quantities import Quantity
import test_grocery_checklist as checklist
from test_ingredient_ui import FormInputs


class ReviewRecoveryTests(unittest.TestCase):
    setUp = checklist.GroceryChecklistTests.setUp
    request = checklist.GroceryChecklistTests.request
    token = checklist.GroceryChecklistTests.token
    recipe_form = checklist.GroceryChecklistTests.recipe_form
    create_recipe = checklist.GroceryChecklistTests.create_recipe
    plan = checklist.GroceryChecklistTests.plan
    reload_actor = checklist.GroceryChecklistTests.reload_actor

    def conflict(self):
        repository = IngredientRepository(self.db.connection)
        repository.save_mapping(repository.pantry_snapshot(1), Quantity.from_amount(self.ingredient.id, 100, 'ml'),
                                'Synthetic incompatible total for recovery checks.')

    def shopping(self, plan_id='checklist-week'):
        return self.request('GET', '/shopping', query={'plan_id': plan_id, 'store_id': self.store.id,
            'max_age_days': '7', 'product_' + self.ingredient.id: self.product.id})

    def change_recipe(self):
        stored = self.repository.get(self.recipe_id, acting_owner_id='alice')
        return self.repository.update(replace(stored.recipe, name='Changed recovery recipe'),
            acting_owner_id='alice', expected_revision=stored.revision)

    def test_conflicting_holding_has_live_review_link_in_all_grocery_views(self):
        self.plan()
        self.conflict()
        before = self.path.read_bytes()
        for path in ('/meal-plans/checklist-week/groceries', '/meal-plans/checklist-week/grocery-list'):
            with self.subTest(path=path):
                status, _, body = self.request('GET', path)
                self.assertEqual(status, 200, body)
                self.assertIn('href="/ingredients/pantry/1/review"', body)
                self.assertIn('Review contents for', body)
                self.assertIn('return and recalculate', body)
        status, _, body = self.request('GET', '/groceries/preview', query={
            'recipe_id': self.recipe_id, 'servings_' + self.recipe_id: '2'})
        self.assertEqual(status, 200, body)
        self.assertIn('href="/ingredients/pantry/1/review"', body)
        self.assertEqual(self.request('GET', '/ingredients/pantry/1/review')[0], 200)
        self.assertEqual(self.path.read_bytes(), before)

    def test_package_estimate_keeps_unknown_total_and_offers_specific_review(self):
        self.plan()
        self.conflict()
        before = self.path.read_bytes()
        status, _, body = self.shopping()
        self.assertEqual(status, 200, body)
        self.assertIn('Needs pantry review', body)
        self.assertIn('href="/ingredients/pantry/1/review"', body)
        self.assertIn('Unavailable · incomplete inputs', body)
        self.assertEqual(self.path.read_bytes(), before)

    def test_only_mismatched_holdings_are_listed_not_compatible_or_unrelated_rows(self):
        self.plan()
        self.conflict()
        repository = IngredientRepository(self.db.connection)
        other = repository.create_ingredient('Unrelated fixture', 'dry')
        for name, ingredient in (('Compatible holding', self.ingredient), ('Unrelated holding', other)):
            self.db.save_item(name, 1, 1, 'bag', 0)
            identity = next(item['id'] for item in self.db.list_items() if item['name'] == name)
            repository.save_mapping(repository.pantry_snapshot(identity), Quantity.from_amount(ingredient.id, 100, 'g'), 'Synthetic total.')
        result = GroceryPreviewService(self.db.connection).preview((RequestedRecipe(self.recipe_id, 2),), acting_owner_id='alice')
        self.assertEqual([record.item.id for record in result.review_items], [1])

    def test_explicit_rereview_resolves_the_recovery_state(self):
        self.plan()
        self.conflict()
        self.assertIn('Shortfall is unknown', self.request('GET', '/meal-plans/checklist-week/grocery-list')[2])
        fields = FormInputs(self.request('GET', '/ingredients/pantry/1/review')[2]).values
        fields.update(ingredient_id=self.ingredient.id, amount='100', unit='g',
            review_note='Explicitly corrected synthetic total.', confirmed='yes')
        self.assertEqual(self.request('POST', '/ingredients/pantry/1/review', form=fields)[0], 303)
        status, _, body = self.request('GET', '/meal-plans/checklist-week/grocery-list')
        self.assertEqual(status, 200)
        self.assertIn('200 g', body)
        self.assertNotIn('Shortfall is unknown', body)
        self.assertNotIn('Review contents for', body)

    def test_stale_package_estimate_offers_owned_plan_edit_without_estimate(self):
        self.plan()
        self.change_recipe()
        before = self.path.read_bytes()
        status, _, body = self.shopping()
        self.assertEqual(status, 409)
        self.assertIn('href="/meal-plans/checklist-week/edit"', body)
        self.assertIn('Edit and review this plan', body)
        self.assertIn('No new estimate has been calculated', body)
        self.assertNotIn('Estimated spending', body)
        self.assertEqual(self.request('GET', '/meal-plans/checklist-week/edit')[0], 200)
        self.assertEqual(self.path.read_bytes(), before)

    def test_stale_plan_identifies_changed_entry_and_blocks_checklist(self):
        self.plan()
        self.change_recipe()
        status, _, body = self.request('GET', '/meal-plans/checklist-week/grocery-list')
        self.assertEqual(status, 409)
        self.assertIn('Needs review — Recipe changed', body)
        self.assertIn('Review this plan entry', body)
        self.assertNotIn('Print checklist', body)

    def test_foreign_or_missing_plan_never_exposes_recovery_target(self):
        self.plan(name='Private recovery week')
        self.change_recipe()
        self.reload_actor('bob')
        for identity in ('checklist-week', 'missing'):
            status, _, body = self.shopping(identity)
            self.assertEqual(status, 404)
            self.assertNotIn('Private recovery week', body)
            self.assertNotIn('/meal-plans/checklist-week/edit', body)
            self.assertNotIn('/ingredients/pantry/1/review', body)

    def test_recovery_names_are_escaped(self):
        self.plan()
        self.db.save_item('<script>holding</script>', 1, 1, 'bag', 0, item_id=1)
        self.conflict()
        body = self.request('GET', '/meal-plans/checklist-week/grocery-list')[2]
        self.assertIn('Review contents for &lt;script&gt;holding&lt;/script&gt;', body)
        self.assertNotIn('<script>holding</script>', body)

    def test_withdrawn_public_recipe_offers_replacement_without_private_details(self):
        source = self.repository.get(self.recipe_id, acting_owner_id='alice').recipe
        shared = replace(source, id='shared-recovery-recipe', owner_id='bob', name='Old shared title',
            visibility='public', provenance=replace(source.provenance, usage_note='Synthetic public fixture.'))
        self.repository.create(shared, acting_owner_id='bob')
        stored = self.plan()
        MealPlanRepository(self.db.connection).update(replace(stored.plan,
            entries=tuple(replace(entry, recipe_id=shared.id) for entry in stored.plan.entries)),
            acting_owner_id='alice', expected_revision=stored.revision)
        self.repository.update(replace(shared, visibility='private', name='Private withdrawn title'),
            acting_owner_id='bob', expected_revision=1)
        status, _, body = self.request('GET', '/meal-plans/checklist-week')
        self.assertEqual(status, 200)
        self.assertIn('Recipe unavailable', body)
        self.assertIn('Review this plan entry', body)
        self.assertNotIn('Old shared title', body)
        self.assertNotIn('Private withdrawn title', body)
        status, _, body = self.shopping()
        self.assertEqual(status, 409)
        self.assertIn('href="/meal-plans/checklist-week/edit"', body)
        self.assertNotIn('Private withdrawn title', body)

    def test_conflicting_metadata_retains_old_snapshot_during_concurrent_edit(self):
        self.conflict()
        factory = self.db.connection
        with factory() as conn:
            conn.execute('PRAGMA journal_mode = WAL')
        old_name = self.db.get_item(1)['name']
        changed = False

        def concurrent_edit(sql):
            nonlocal changed
            if 'JOIN pantry_ingredient_mappings AS m' in sql and 'LEFT JOIN' not in sql and not changed:
                changed = True
                self.db.save_item('Concurrent renamed holding', 1, 2, 'bag', 0, item_id=1)

        @contextmanager
        def observed():
            with factory() as conn:
                conn.set_trace_callback(concurrent_edit)
                yield conn

        result = GroceryPreviewService(observed).preview((RequestedRecipe(self.recipe_id, 2),), acting_owner_id='alice')
        self.assertTrue(changed)
        self.assertEqual(result.review_items[0].item.name, old_name)
        self.assertIsNone(result.preview.lines[0].missing)
        fresh = GroceryPreviewService(factory).preview((RequestedRecipe(self.recipe_id, 2),), acting_owner_id='alice')
        self.assertEqual(fresh.review_items, ())
        self.assertFalse(fresh.preview.complete)  # The edit invalidated the mapping.
