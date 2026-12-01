"""Real repository snapshots and signed planner HTTP previews on disposable data."""
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
import json
import unittest
from unittest.mock import patch

from catalog_repository import CatalogRepository
from dietary import DietaryProfile, IngredientPreference, RecipeIngredientReview
from dietary_repository import DietaryRepository
from ingredients import IngredientRepository
import migrations
from nutrition import NutrientValues, NutritionObservation
from nutrition_repository import NutritionRepository
from nutrition_targets import NutrientTarget, NutritionTargetSet
from planner_models import PlannerPolicyRef, PlannerProductChoice, PlannerRecipeRef, PlannerRequest, PlannerSlot
from planner_service import PlannerAccessError, PlannerService, PlannerStaleInputError
from products import Money, PriceObservation, ProductPackage, Store
from quantities import Quantity
from recipe_repository import RecipeRepository
from target_repository import TargetRepository
import test_recipe_ui as recipe_ui
import test_regression as regression
import test_ingredient_ui as ingredient_ui


NOW = datetime(2026, 11, 26, 23, 59, tzinfo=timezone.utc)


class PlannerServiceUITests(unittest.TestCase):
    request = regression.PantryRegressionTests.request
    token = recipe_ui.RecipeUITests.token
    recipe_form = recipe_ui.RecipeUITests.recipe_form
    create_recipe = recipe_ui.RecipeUITests.create_recipe

    def setUp(self):
        recipe_ui.RecipeUITests.setUp(self)
        self.now = NOW
        self.web['app'].state.clock = lambda: self.now
        self.recipe_id = self.create_recipe()
        self.service = PlannerService(self.db.connection)
        self.catalog = CatalogRepository(self.db.connection, clock=lambda: self.now)
        self.now -= timedelta(days=5)
        self.store = Store('fixture-store', 'Fixture store', 'Fixture branch')
        self.catalog.create_store(self.store)
        self.now += timedelta(days=1)
        self.product = ProductPackage('fixture-package', self.store.id, 'Rice 500 g',
            Quantity.from_amount(self.ingredient.id, 500, 'g'), 'Reviewed total', 'fixture:label', self.now)
        self.catalog.create_product(self.product)
        self.now = NOW
        self.quote = PriceObservation('fixture-quote', self.store.id, self.product.id, self.product.contents,
            Money(399), 'verified', 'Synthetic source', 'fixture:price', NOW - timedelta(days=1), NOW)
        self.catalog.append_price(self.quote)
        ingredients = IngredientRepository(self.db.connection)
        ingredients.save_mapping(ingredients.pantry_snapshot(1), Quantity.from_amount(self.ingredient.id, 100, 'g'),
                                 'Synthetic reviewed stock')
        for identity in range(2, 7):
            self.db.delete_item(identity)

    def planning_request(self, **changes):
        ref = PlannerRecipeRef(self.recipe_id, 1)
        slots = (PlannerSlot(0, 'dinner', 1, (ref,)), PlannerSlot(1, 'lunch', 1, (ref,)))
        return replace(PlannerRequest('alice', date(2026, 11, 23), slots, self.store.id, Money(1000),
            self.now, timedelta(days=7), False, (PlannerProductChoice(self.ingredient.id, self.product.id),)), **changes)

    def target(self, *, owner='alice', identity='fixture-target', minimum=2):
        repo = TargetRepository(self.db.connection, clock=lambda: self.now)
        stored = repo.create(NutritionTargetSet(identity, owner, 'Fixture targets', 'weekly', (
            NutrientTarget('protein_g', minimum),)), acting_owner_id=owner)
        return stored

    def profile(self, *, owner='alice', identity='fixture-profile'):
        return DietaryRepository(self.db.connection, clock=lambda: self.now).create(
            DietaryProfile(identity, owner, 'Fixture preferences', (), (IngredientPreference(self.ingredient.id, 'prefer'),)), acting_owner_id=owner)

    def review(self, *, complete=True):
        repo = DietaryRepository(self.db.connection, clock=lambda: self.now)
        current = repo.review_context(self.recipe_id, acting_owner_id='alice')
        return repo.save_review(RecipeIngredientReview(self.recipe_id, current.recipe.revision, 'alice',
            tuple(current.catalog.values()), complete, 'Reviewed fixture ingredients', (), () if complete else ('Compound unresolved',)),
            acting_owner_id='alice', expected_revision=current.latest.revision if current.latest else 0)

    def composition(self):
        repo = NutritionRepository(self.db.connection, clock=lambda: self.now)
        observation = NutritionObservation('composition', Quantity.from_amount(self.ingredient.id, 100, 'g'), 'dry',
            NutrientValues(100, 1, 20, None, 1), 'Synthetic composition', 'fixture:nutrition',
            'Not factual food values', NOW - timedelta(days=1), self.now)
        repo.append_observation(observation)
        repo.review(repo.snapshot(self.ingredient.id), observation.id, review_note='Explicit selection')
        return repo

    def fields(self):
        status, _, body = self.request('GET', '/planner', query={'store_id': self.store.id})
        self.assertEqual(status, 200, body)
        return ingredient_ui.FormInputs(body).values

    def form(self, **changes):
        fields = self.fields()
        fields.update(week_start='2026-11-23', budget='10.00', max_age_days='7', allow_estimated='no',
            repeat_cap='', target_set_id='', profile_id='', confirmed='yes', position='0:dinner',
            servings_0_dinner='1', candidates_0_dinner=self.recipe_id, lock_0_dinner='')
        fields['product_' + self.ingredient.id] = self.product.id
        fields.update(changes)
        return fields

    def test_loader_and_preview_are_readonly_and_preserve_exact_evidence(self):
        original = self.path.read_bytes()
        request = self.planning_request()
        snapshot = self.service.load(request, acting_owner_id='alice')
        self.assertEqual(snapshot.recipes[0].recipe.id, self.recipe_id)
        self.assertEqual(snapshot.products[0].observation.id, self.quote.id)
        self.assertEqual(snapshot.products[0].observation_stored_at, NOW)
        run = self.service.preview(request, acting_owner_id='alice')
        self.assertEqual(run.result.status, 'feasible')
        self.assertEqual(run.result.total, Money(399))
        self.assertEqual(run.result.input_fingerprint, snapshot.fingerprint)
        self.assertEqual(run, self.service.preview(request, acting_owner_id='alice'))
        self.assertEqual(self.path.read_bytes(), original)

    def test_actor_and_private_recipe_scope_are_enforced(self):
        request = self.planning_request()
        with self.assertRaises(PlannerAccessError):
            self.service.load(request, acting_owner_id='bob')
        with self.assertRaises(PlannerAccessError):
            self.service.load(replace(request, owner_id='bob'), acting_owner_id='bob')
        with self.assertRaises(PlannerAccessError):
            self.service.options(acting_owner_id='not-registered', as_of=self.now)

    def test_stale_candidate_and_policy_revisions_require_review(self):
        stored = self.target()
        request = self.planning_request(targets=PlannerPolicyRef(stored.targets.id, 'alice', 1))
        TargetRepository(self.db.connection, clock=lambda: self.now).update(replace(stored.targets, name='Changed'),
            acting_owner_id='alice', expected_revision=1)
        with self.assertRaises(PlannerStaleInputError):
            self.service.load(request, acting_owner_id='alice')
        recipe = self.repository.get(self.recipe_id, acting_owner_id='alice').recipe
        self.repository.update(replace(recipe, name='Changed recipe'), acting_owner_id='alice', expected_revision=1)
        with self.assertRaises(PlannerStaleInputError):
            self.service.load(self.planning_request(), acting_owner_id='alice')

    def test_foreign_policy_ids_and_wrong_product_basis_are_rejected(self):
        self.target(owner='bob')
        with self.assertRaises(PlannerAccessError):
            self.service.load(self.planning_request(targets=PlannerPolicyRef('fixture-target', 'alice', 1)), acting_owner_id='alice')
        with self.assertRaises(ValueError):
            self.service.load(self.planning_request(product_choices=(PlannerProductChoice('wrong-ingredient', self.product.id),)), acting_owner_id='alice')
        with self.assertRaises(PlannerAccessError):
            self.service.load(self.planning_request(store_id='missing'), acting_owner_id='alice')

    def test_complete_selected_nutrition_and_reviewed_profile_reach_final_audit(self):
        targets = self.target()
        profile = self.profile()
        self.review()
        self.composition()
        request = self.planning_request(targets=PlannerPolicyRef(targets.targets.id, 'alice', 1),
                                        profile=PlannerPolicyRef(profile.profile.id, 'alice', 1))
        run = self.service.preview(request, acting_owner_id='alice')
        self.assertEqual(run.result.status, 'feasible')
        self.assertEqual(run.snapshot.nutrition[0].review_note, 'Explicit selection')
        self.assertEqual(run.snapshot.reviews[0].review.review_note, 'Reviewed fixture ingredients')
        self.assertEqual(run.final_audit.nutrition[-1].summary.total.protein_g, 3)

    def test_unreviewed_or_invalidated_composition_is_not_substituted(self):
        target = self.target()
        request = self.planning_request(targets=PlannerPolicyRef(target.targets.id, 'alice', 1))
        run = self.service.preview(request, acting_owner_id='alice')
        self.assertEqual(run.result.status, 'incomplete')
        self.assertTrue(any(issue.code == 'nutrition_missing' for rejection in run.result.rejections for issue in rejection.issues))
        self.composition()
        with self.db.connection() as conn:
            conn.execute('UPDATE ingredients SET name = ? WHERE id = ?', ('Renamed rice', self.ingredient.id))
        snapshot = self.service.load(request, acting_owner_id='alice')
        self.assertEqual(snapshot.nutrition[0].state, 'ingredient_changed')

    def test_source_cutoff_does_not_use_later_actual_price_storage(self):
        request = self.planning_request(as_of=NOW - timedelta(seconds=1))
        snapshot = self.service.load(request, acting_owner_id='alice')
        self.assertEqual(snapshot.products[0].state, 'unknown')
        self.assertIsNone(snapshot.products[0].observation)

    def test_latest_eligible_review_is_used_without_future_review_leakage(self):
        profile = self.profile()
        self.review()
        request = self.planning_request(profile=PlannerPolicyRef(profile.profile.id, 'alice', 1))
        self.now += timedelta(hours=1)
        self.review(complete=False)
        snapshot = self.service.load(request, acting_owner_id='alice')
        self.assertEqual(snapshot.reviews[0].revision, 1)
        self.assertTrue(snapshot.reviews[0].review.reviewed_complete)
        current = self.service.load(replace(request, as_of=self.now), acting_owner_id='alice')
        self.assertEqual(current.reviews[0].revision, 2)

    def test_newest_ambiguous_or_stale_price_state_is_preserved(self):
        self.catalog.append_price(replace(self.quote, id='tied-quote', price=Money(1)))
        snapshot = self.service.load(self.planning_request(), acting_owner_id='alice')
        self.assertEqual(snapshot.products[0].state, 'ambiguous')
        self.assertIsNone(snapshot.products[0].observation)
        snapshot = self.service.load(self.planning_request(max_price_age=timedelta(0)), acting_owner_id='alice')
        self.assertEqual(snapshot.products[0].state, 'ambiguous')

    def test_loader_snapshot_excludes_concurrent_recipe_price_and_stock_edits(self):
        request = self.planning_request()
        with self.db.connection() as conn:
            conn.execute('PRAGMA journal_mode = WAL').fetchone()
        original = RecipeRepository.list_visible

        def concurrent_list(repository, *args, **kwargs):
            rows = original(repository, *args, **kwargs)
            recipe = self.repository.get(self.recipe_id, acting_owner_id='alice').recipe
            self.repository.update(replace(recipe, name='Concurrent name'), acting_owner_id='alice', expected_revision=1)
            self.catalog.append_price(replace(self.quote, id='new-price', observed_at=self.now, recorded_at=self.now, price=Money(1)))
            ingredients = IngredientRepository(self.db.connection)
            ingredients.save_mapping(ingredients.pantry_snapshot(1), Quantity.from_amount(self.ingredient.id, 0, 'g'), 'Concurrent stock review')
            return rows

        with patch.object(RecipeRepository, 'list_visible', concurrent_list):
            snapshot = self.service.load(request, acting_owner_id='alice')
        self.assertEqual(snapshot.recipes[0].recipe.name, 'Rice bowl')
        self.assertEqual(snapshot.products[0].observation.price, Money(399))
        self.assertEqual(snapshot.pantry.quantities[0].ticks, 100000)
        with self.assertRaises(PlannerStaleInputError):
            self.service.load(request, acting_owner_id='alice')

    def test_options_offer_visible_recipes_owned_policies_and_available_packages(self):
        self.target(owner='bob', identity='private-target')
        self.profile(owner='bob', identity='private-profile')
        options = self.service.options(acting_owner_id='alice', as_of=self.now, store_id=self.store.id)
        self.assertEqual(tuple(item.recipe.id for item in options.recipes), (self.recipe_id,))
        self.assertEqual(options.targets, ())
        self.assertEqual(options.profiles, ())
        self.assertEqual(options.products, (self.product,))
        earlier = self.service.options(acting_owner_id='alice', as_of=NOW - timedelta(days=6))
        self.assertEqual(earlier.stores, ())

    def test_planner_form_requires_store_and_has_no_default_recipe_or_policy(self):
        status, _, body = self.request('GET', '/planner')
        self.assertEqual(status, 200, body)
        self.assertNotIn('action="/planner/preview"', body)
        status, _, body = self.request('GET', '/planner', query={'store_id': self.store.id})
        self.assertEqual(status, 200, body)
        self.assertIn('name="planning_scope"', body)
        self.assertIn('No nutrition constraints', body)
        self.assertIn('No ingredient profile', body)
        self.assertNotIn(' checked', body)

    def test_signed_web_preview_is_readonly_and_ignores_browser_actor_and_cutoff(self):
        original = self.path.read_bytes()
        fields = self.form(owner_id='bob', as_of='2099-01-01T00:00:00Z')
        status, _, body = self.request('POST', '/planner/preview', form=fields)
        self.assertEqual(status, 200, body)
        self.assertIn('Meal proposal — Feasible', body)
        self.assertIn('$3.99', body)
        self.assertIn('Fingerprint:', body)
        self.assertIn('Final audit: Passed', body)
        self.assertIn('fixture:price', body)
        self.assertNotIn('2099-01-01', body)
        self.assertIn('No plan was saved', body)
        self.assertEqual(self.path.read_bytes(), original)

    def test_incomplete_and_blocked_proposals_are_not_reported_feasible(self):
        status, _, body = self.request('POST', '/planner/preview', form=self.form(budget='0'))
        self.assertEqual(status, 200, body)
        self.assertIn('Meal proposal — Incomplete', body)
        self.assertIn('Candidate rejection explanations', body)
        self.assertIn('Budget exceeded', body)
        self.db.save_item('Unmapped item', 1, 1.0, 'bag', 100)
        status, _, body = self.request('POST', '/planner/preview', form=self.form())
        self.assertEqual(status, 200, body)
        self.assertIn('Meal proposal — Blocked inputs', body)
        self.assertIn('Unmapped pantry', body)

    def test_invalid_inputs_keep_signed_context_without_saving(self):
        for changes in ({'form_token': 'forged'}, {'confirmed': ''}, {'budget': '-1'}, {'allow_estimated': ''},
                        {'max_age_days': '-1'}, {'servings_0_dinner': 'NaN'}, {'servings_0_dinner': '0'},
                        {'week_start': '2026-11-24'}, {'lock_0_dinner': self.recipe_id, 'candidates_0_dinner': ''}):
            status, _, body = self.request('POST', '/planner/preview', form=self.form(**changes))
            self.assertIn(status, (400, 404), body)
        fields = self.form(budget='bad')
        status, _, body = self.request('POST', '/planner/preview', form=fields)
        self.assertEqual(status, 400)
        returned = ingredient_ui.FormInputs(body).values
        self.assertEqual(returned['form_token'], fields['form_token'])
        self.assertEqual(returned['planning_scope'], fields['planning_scope'])
        self.assertIn('value="bad"', body)

    def test_stale_signed_recipe_and_target_are_409_without_auto_refresh(self):
        target = self.target()
        fields = self.form(target_set_id=target.targets.id)
        TargetRepository(self.db.connection, clock=lambda: self.now).update(replace(target.targets, name='Changed'),
            acting_owner_id='alice', expected_revision=1)
        status, _, body = self.request('POST', '/planner/preview', form=fields)
        self.assertEqual(status, 409, body)
        self.assertNotIn('name="form_token"', body)
        fields = self.form()
        recipe = self.repository.get(self.recipe_id, acting_owner_id='alice').recipe
        self.repository.update(replace(recipe, name='Changed recipe'), acting_owner_id='alice', expected_revision=1)
        self.assertEqual(self.request('POST', '/planner/preview', form=fields)[0], 409)

    def test_scope_tampering_foreign_policy_and_unknown_candidate_are_rejected(self):
        fields = self.form()
        payload = json.loads(fields['planning_scope'])
        payload['recipes'][self.recipe_id] = 99
        self.assertEqual(self.request('POST', '/planner/preview', form=fields | {'planning_scope': json.dumps(payload)})[0], 400)
        self.target(owner='bob', identity='private-target')
        self.assertEqual(self.request('POST', '/planner/preview', form=self.form(target_set_id='private-target'))[0], 404)
        self.assertEqual(self.request('POST', '/planner/preview', form=self.form(candidates_0_dinner='missing'))[0], 404)

    def test_multiple_slots_candidates_and_fractional_servings_survive_browser_form(self):
        other = self.create_recipe(name='Other visible recipe')
        fields = self.form()
        pairs = [(key, value) for key, value in fields.items() if key not in ('position', 'candidates_0_dinner')]
        pairs += [('position', '0:dinner'), ('position', '1:lunch'), ('candidates_0_dinner', self.recipe_id),
                  ('candidates_0_dinner', other), ('servings_1_lunch', '1/3'), ('candidates_1_lunch', self.recipe_id)]
        status, _, body = self.request('POST', '/planner/preview', form=pairs)
        self.assertEqual(status, 200, body)
        self.assertIn('Meal proposal — Feasible', body)
        self.assertIn('1/3', body)

    def test_estimated_policy_is_explicit_in_web_result(self):
        self.catalog.append_price(replace(self.quote, id='estimated', observed_at=NOW, recorded_at=NOW, status='estimated'))
        status, _, body = self.request('POST', '/planner/preview', form=self.form())
        self.assertEqual(status, 200, body)
        self.assertIn('Meal proposal — Incomplete', body)
        status, _, body = self.request('POST', '/planner/preview', form=self.form(allow_estimated='yes'))
        self.assertEqual(status, 200, body)
        self.assertIn('Meal proposal — Feasible', body)
        self.assertIn('Estimated', body)

    def test_profile_and_target_selection_metadata_and_html_are_escaped(self):
        self.profile()
        self.review()
        self.composition()
        self.target(minimum=1)
        fields = self.form(profile_id='fixture-profile', target_set_id='fixture-target')
        status, _, body = self.request('POST', '/planner/preview', form=fields)
        self.assertEqual(status, 200, body)
        self.assertIn('Hard bounds:', body)
        self.assertIn('Ingredient profile:', body)
        self.assertIn('fixture:nutrition', body)
        self.repository.update(replace(self.repository.get(self.recipe_id, acting_owner_id='alice').recipe,
            name='<script>recipe</script>'), acting_owner_id='alice', expected_revision=1)
        status, _, body = self.request('GET', '/planner', query={'store_id': self.store.id})
        self.assertEqual(status, 200)
        self.assertIn('&lt;script&gt;recipe&lt;/script&gt;', body)
        self.assertNotIn('<script>recipe</script>', body)

    def test_missing_or_unregistered_actor_returns_readonly_setup(self):
        original = self.path.read_bytes()
        for actor in ('', 'not-registered'):
            recipe_ui.RecipeUITests.reload_actor(self, actor)
            for method, path in (('GET', '/planner'), ('POST', '/planner/preview')):
                status, _, body = self.request(method, path)
                self.assertEqual(status, 503, body)
                self.assertIn('Planner needs setup', body)
        self.assertEqual(self.path.read_bytes(), original)

    def test_recipe_visibility_withdrawn_after_offering_is_404_without_details(self):
        original = self.repository.get(self.recipe_id, acting_owner_id='alice').recipe
        shared = replace(original, id='shared', owner_id='bob', name='Visibility withdrawal fixture', visibility='public',
                         provenance=replace(original.provenance, usage_note='Synthetic sharing'))
        self.repository.create(shared, acting_owner_id='bob')
        fields = self.form(candidates_0_dinner=shared.id)
        self.repository.update(replace(shared, visibility='private'), acting_owner_id='bob', expected_revision=1)
        status, _, body = self.request('POST', '/planner/preview', form=fields)
        self.assertEqual(status, 404, body)
        self.assertNotIn(shared.name, body)

    def test_locked_and_empty_candidate_slots_have_explicit_web_outcomes(self):
        status, _, body = self.request('POST', '/planner/preview', form=self.form(lock_0_dinner=self.recipe_id))
        self.assertEqual(status, 200, body)
        self.assertIn('Meal proposal — Feasible', body)
        self.assertIn('Locked', body)
        fields = self.form()
        del fields['candidates_0_dinner']
        status, _, body = self.request('POST', '/planner/preview', form=fields)
        self.assertEqual(status, 200, body)
        self.assertIn('Meal proposal — Incomplete', body)
        self.assertIn('No admissible candidate', body)

    def test_store_and_package_created_after_cutoff_are_not_offered_or_loaded(self):
        self.now += timedelta(hours=1)
        future_product = replace(self.product, id='future-package', reviewed_at=self.now)
        self.catalog.create_product(future_product)
        future_store = replace(self.store, id='future-store')
        self.catalog.create_store(future_store)
        options = self.service.options(acting_owner_id='alice', as_of=NOW, store_id=self.store.id)
        self.assertNotIn(future_product, options.products)
        self.assertNotIn(future_store, options.stores)
        for changes in ({'store_id': future_store.id}, {'product_choices': (PlannerProductChoice(self.ingredient.id, future_product.id),)}):
            with self.assertRaises(PlannerStaleInputError):
                self.service.load(self.planning_request(as_of=NOW, **changes), acting_owner_id='alice')


class PlannerSetupUITests(unittest.TestCase):
    setUp = regression.PantryRegressionTests.setUp
    request = regression.PantryRegressionTests.request

    def test_old_schema_never_migrates_or_registers(self):
        for version in (1, 7):
            if version == 7:
                with patch.object(migrations, 'MIGRATIONS', migrations.MIGRATIONS[:7]):
                    migrations.apply_migrations(self.path)
            original = self.path.read_bytes()
            for method, path in (('GET', '/planner'), ('POST', '/planner/preview')):
                status, _, body = self.request(method, path)
                self.assertEqual(status, 503)
                self.assertIn('Planner needs setup', body)
            self.assertEqual(self.path.read_bytes(), original)
