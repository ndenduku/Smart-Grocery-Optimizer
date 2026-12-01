"""Confirmed proposal saves and atomic freshness checks on disposable databases."""
from dataclasses import replace
from datetime import timedelta
from fractions import Fraction
import re
import sqlite3
import unittest
from unittest.mock import patch

from dietary_repository import DietaryRepository
from ingredients import IngredientRepository
from meal_plan_repository import MealPlanRepository
from planner_models import PlannerPolicyRef
from planner_saving import (PendingProposals, PlannerSaveService, ProposalSaveConflictError,
                            ProposalUnavailableError)
from planner_service import PlannerAccessError, PlannerStaleInputError
from products import Money
from quantities import Quantity
from target_repository import TargetRepository
import test_planner_service_ui as planner_ui
import test_ingredient_ui as ingredient_ui
import test_recipe_ui as recipe_ui


class PlannerSavingTests(unittest.TestCase):
    setUp = planner_ui.PlannerServiceUITests.setUp
    request = planner_ui.PlannerServiceUITests.request
    token = planner_ui.PlannerServiceUITests.token
    recipe_form = planner_ui.PlannerServiceUITests.recipe_form
    create_recipe = planner_ui.PlannerServiceUITests.create_recipe
    planning_request = planner_ui.PlannerServiceUITests.planning_request
    fields = planner_ui.PlannerServiceUITests.fields
    form = planner_ui.PlannerServiceUITests.form
    target = planner_ui.PlannerServiceUITests.target
    profile = planner_ui.PlannerServiceUITests.profile
    review = planner_ui.PlannerServiceUITests.review
    composition = planner_ui.PlannerServiceUITests.composition

    def proposal_run(self, **changes):
        return self.service.preview(self.planning_request(**changes), acting_owner_id='alice')

    def plans(self):
        return MealPlanRepository(self.db.connection).list_owned(acting_owner_id='alice')

    def save_service(self, run, *, identity='saved-proposal', name='Accepted week', actor='alice'):
        return PlannerSaveService(self.db.connection).save(run, plan_id=identity, name=name,
                                                         acting_owner_id=actor, as_of=self.now)

    def web_proposal(self, **changes):
        status, _, body = self.request('POST', '/planner/preview', form=self.form(**changes))
        self.assertEqual(status, 200, body)
        match = re.search(r'href="(/planner/proposals/[0-9a-f]+/save)"', body)
        self.assertIsNotNone(match, body)
        return match.group(1)

    def confirmation_fields(self, path):
        status, _, body = self.request('GET', path)
        self.assertEqual(status, 200, body)
        fields = ingredient_ui.FormInputs(body).values
        fields.update(name='Confirmed planner week', confirmed='yes')
        return fields

    def test_save_exact_entries_and_preserve_pantry_policies_and_recipes(self):
        model = self.planning_request()
        slots = (replace(model.slots[0], servings=Fraction(1, 3), locked=model.slots[0].candidates[0]),
                 replace(model.slots[1], servings='1.5'))
        run = self.proposal_run(slots=slots)
        with self.db.connection() as conn:
            pantry = [tuple(row) for row in conn.execute('SELECT * FROM pantry_items')]
        saved = self.save_service(run)
        self.assertEqual(saved.plan.owner_id, 'alice')
        self.assertEqual(saved.plan.week_start, run.snapshot.request.week_start)
        self.assertEqual([entry.servings for entry in saved.plan.entries], [Fraction(1, 3), Fraction(3, 2)])
        self.assertTrue(all(entry.recipe_id == self.recipe_id and entry.recipe_revision == 1 for entry in saved.plan.entries))
        with self.db.connection() as conn:
            self.assertEqual([tuple(row) for row in conn.execute('SELECT * FROM pantry_items')], pantry)
            self.assertEqual(conn.execute('SELECT count(*) FROM recipes').fetchone()[0], 1)
        self.assertEqual(saved.revision, 1)

    def test_time_can_advance_without_rejecting_unchanged_fresh_evidence(self):
        run = self.proposal_run()
        self.now += timedelta(minutes=1)
        current = PlannerSaveService(self.db.connection).inspect(run, acting_owner_id='alice', as_of=self.now)
        self.assertEqual(current.request.as_of, self.now)
        self.assertNotEqual(current.fingerprint, run.result.input_fingerprint)
        self.assertEqual(self.save_service(run).plan.name, 'Accepted week')

    def test_incomplete_or_wrong_owner_proposals_cannot_be_saved(self):
        incomplete = self.proposal_run(budget=Money(0))
        with self.assertRaises(ValueError):
            self.save_service(incomplete)
        with self.assertRaises(PlannerAccessError):
            self.save_service(self.proposal_run(), actor='bob')
        self.assertEqual(self.plans(), ())

    def test_recipe_edit_and_stock_change_each_require_new_preview(self):
        run = self.proposal_run()
        ingredients = IngredientRepository(self.db.connection)
        ingredients.save_mapping(ingredients.pantry_snapshot(1), Quantity.from_amount(self.ingredient.id, 0, 'g'), 'Changed stock')
        with self.assertRaises(PlannerStaleInputError):
            self.save_service(run)
        run = self.proposal_run()
        recipe = self.repository.get(self.recipe_id, acting_owner_id='alice').recipe
        self.repository.update(replace(recipe, name='Changed recipe'), acting_owner_id='alice', expected_revision=1)
        with self.assertRaises(PlannerStaleInputError):
            self.save_service(run)
        self.assertEqual(self.plans(), ())

    def test_new_price_is_detected_even_when_recorded_after_preview_cutoff(self):
        run = self.proposal_run()
        self.now += timedelta(seconds=1)
        self.catalog.append_price(replace(self.quote, id='new-quote', observed_at=self.now, recorded_at=self.now, price=Money(1)))
        with self.assertRaises(PlannerStaleInputError):
            self.save_service(run)
        self.assertEqual(self.plans(), ())

    def test_price_can_become_stale_without_any_database_write(self):
        run = self.proposal_run(max_price_age=timedelta(days=1))
        original = self.path.read_bytes()
        self.now += timedelta(seconds=1)
        with self.assertRaises(PlannerStaleInputError):
            self.save_service(run)
        self.assertEqual(self.path.read_bytes(), original)

    def test_profile_revision_change_requires_explicit_new_preview(self):
        stored = self.profile()
        self.review()
        run = self.proposal_run(profile=PlannerPolicyRef(stored.profile.id, 'alice', 1))
        DietaryRepository(self.db.connection, clock=lambda: self.now).update(replace(stored.profile, name='Changed'),
            acting_owner_id='alice', expected_revision=1)
        with self.assertRaises(PlannerStaleInputError):
            self.save_service(run)

    def test_target_revision_change_requires_explicit_new_preview(self):
        stored = self.target()
        self.composition()
        run = self.proposal_run(targets=PlannerPolicyRef(stored.targets.id, 'alice', 1))
        TargetRepository(self.db.connection, clock=lambda: self.now).update(replace(stored.targets, name='Changed'),
            acting_owner_id='alice', expected_revision=1)
        with self.assertRaises(PlannerStaleInputError):
            self.save_service(run)

    def test_new_nutrition_selection_or_ingredient_review_invalidates_evidence(self):
        repo = self.composition()
        run = self.proposal_run()
        self.now += timedelta(seconds=1)
        observation = replace(repo.history(self.ingredient.id)[0].observation, id='new-composition', recorded_at=self.now)
        repo.append_observation(observation)
        repo.review(repo.snapshot(self.ingredient.id), observation.id, review_note='New source selection')
        with self.assertRaises(PlannerStaleInputError):
            self.save_service(run)
        profile = self.profile()
        self.review()
        run = self.proposal_run(profile=PlannerPolicyRef(profile.profile.id, 'alice', 1))
        self.now += timedelta(seconds=1)
        self.review(complete=False)
        with self.assertRaises(PlannerStaleInputError):
            self.save_service(run)

    def test_duplicate_plan_identity_never_overwrites(self):
        run = self.proposal_run()
        saved = self.save_service(run)
        with self.assertRaises(ProposalSaveConflictError):
            self.save_service(run, name='Must not overwrite')
        self.assertEqual(self.plans(), (saved,))

    def test_child_write_failure_rolls_back_parent_and_entries(self):
        run = self.proposal_run()
        with patch.object(MealPlanRepository, '_write_entries', side_effect=RuntimeError('Injected entry failure')):
            with self.assertRaises(RuntimeError):
                self.save_service(run)
        self.assertEqual(self.plans(), ())
        with self.db.connection() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM meal_plan_entries').fetchone()[0], 0)

    def test_freshness_check_and_insert_share_one_write_lock(self):
        run = self.proposal_run()
        original = PlannerSaveService.inspect
        blocked = []

        def inspect_then_try_writer(service, *args, **kwargs):
            snapshot = original(service, *args, **kwargs)
            self.assertTrue(kwargs['connection'].in_transaction)
            with sqlite3.connect(self.path, timeout=0) as writer:
                try:
                    writer.execute('UPDATE pantry_items SET quantity = quantity + 1')
                except sqlite3.OperationalError as error:
                    blocked.append('locked' in str(error).lower())
                else:
                    self.fail('Concurrent writer entered between freshness validation and save.')
            return snapshot

        with patch.object(PlannerSaveService, 'inspect', inspect_then_try_writer):
            self.save_service(run)
        self.assertEqual(blocked, [True])
        self.assertEqual(len(self.plans()), 1)

    def test_shared_repository_methods_require_an_active_transaction(self):
        run = self.proposal_run()
        from meal_plans import MealPlan, MealPlanEntry
        plan = MealPlan('id', 'alice', 'Name', run.snapshot.request.week_start,
                        tuple(MealPlanEntry(item.day, item.slot, item.recipe.recipe_id, item.servings, item.recipe.revision)
                              for item in run.result.selections))
        with self.db.connection() as conn:
            with self.assertRaises(ValueError):
                self.service.load(run.snapshot.request, acting_owner_id='alice', connection=conn)
            with self.assertRaises(ValueError):
                MealPlanRepository(self.db.connection).create(plan, acting_owner_id='alice', connection=conn)

    def test_pending_handles_expire_are_owner_scoped_and_bounded(self):
        cache = PendingProposals(capacity=2, lifetime=timedelta(minutes=1))
        run = self.proposal_run()
        first = cache.remember(run, acting_owner_id='alice', now=self.now)
        second = cache.remember(run, acting_owner_id='alice', now=self.now)
        cache.remember(run, acting_owner_id='alice', now=self.now)
        with self.assertRaises(ProposalUnavailableError):
            with cache.claim(first.id, acting_owner_id='alice', now=self.now):
                pass
        with self.assertRaises(ProposalUnavailableError):
            with cache.claim(second.id, acting_owner_id='bob', now=self.now):
                pass
        with self.assertRaises(ProposalUnavailableError):
            with cache.claim(second.id, acting_owner_id='alice', now=self.now + timedelta(minutes=1)):
                pass

    def test_confirmation_get_is_readonly_and_post_saves_exact_proposal(self):
        path = self.web_proposal()
        original = self.path.read_bytes()
        fields = self.confirmation_fields(path)
        self.assertEqual(self.path.read_bytes(), original)
        status, headers, body = self.request('POST', path, form=fields | {'owner_id': 'bob', 'recipe_id': 'forged', 'week_start': '2099-01-01'})
        self.assertEqual(status, 303, body)
        self.assertTrue(headers[b'location'].decode().startswith('/meal-plans/'))
        saved = self.plans()[0]
        self.assertEqual(saved.plan.name, 'Confirmed planner week')
        self.assertEqual(saved.plan.owner_id, 'alice')
        self.assertEqual(saved.plan.entries[0].recipe_id, self.recipe_id)
        self.assertEqual(len(saved.plan.entries), 1)

    def test_name_and_checkbox_are_required_and_validation_keeps_original_token(self):
        path = self.web_proposal()
        fields = self.confirmation_fields(path)
        for changes in ({'confirmed': ''}, {'name': ' '}):
            status, _, body = self.request('POST', path, form=fields | changes)
            self.assertEqual(status, 400, body)
            self.assertEqual(ingredient_ui.FormInputs(body).values['form_token'], fields['form_token'])
            self.assertEqual(self.plans(), ())
        self.assertEqual(self.request('POST', path, form=fields)[0], 303)

    def test_save_tokens_are_proposal_and_action_bound(self):
        first, second = self.web_proposal(), self.web_proposal()
        fields = self.confirmation_fields(first)
        self.assertEqual(self.request('POST', second, form=fields)[0], 400)
        self.assertEqual(self.request('POST', first, form=fields | {'form_token': self.fields()['form_token']})[0], 400)
        self.assertEqual(self.plans(), ())
        self.assertEqual(self.request('POST', first, form=fields)[0], 303)

    def test_multiple_confirmation_forms_save_once_and_cannot_resurrect_deleted_plan(self):
        path = self.web_proposal()
        first, second = self.confirmation_fields(path), self.confirmation_fields(path)
        self.assertNotEqual(first['form_token'], second['form_token'])
        self.assertEqual(self.request('POST', path, form=first)[0], 303)
        self.assertEqual(self.request('POST', path, form=second)[0], 409)
        saved = self.plans()[0]
        MealPlanRepository(self.db.connection).delete(saved.plan.id, acting_owner_id='alice', expected_revision=1)
        self.assertEqual(self.request('POST', path, form=first)[0], 409)
        self.assertEqual(self.plans(), ())

    def test_changed_evidence_returns_409_and_does_not_mint_a_fresh_confirmation(self):
        path = self.web_proposal()
        fields = self.confirmation_fields(path)
        ingredients = IngredientRepository(self.db.connection)
        ingredients.save_mapping(ingredients.pantry_snapshot(1), Quantity.from_amount(self.ingredient.id, 0, 'g'), 'New stock')
        status, _, body = self.request('POST', path, form=fields)
        self.assertEqual(status, 409, body)
        self.assertNotIn('name="form_token"', body)
        self.assertEqual(self.plans(), ())
        self.assertEqual(self.request('GET', path)[0], 409)

    def test_expiry_and_app_restart_require_a_new_preview(self):
        path = self.web_proposal()
        fields = self.confirmation_fields(path)
        self.now += timedelta(minutes=15)
        self.assertEqual(self.request('GET', path)[0], 409)
        self.assertEqual(self.request('POST', path, form=fields)[0], 409)
        self.now = planner_ui.NOW
        path = self.web_proposal()
        recipe_ui.RecipeUITests.reload_actor(self, 'alice')
        self.assertEqual(self.request('GET', path)[0], 409)
        self.assertEqual(self.plans(), ())

    def test_private_recipe_after_preview_is_not_exposed_on_confirmation(self):
        recipe = self.repository.get(self.recipe_id, acting_owner_id='alice').recipe
        shared = replace(recipe, id='shared', owner_id='bob', name='Private recipe title', visibility='public',
                         provenance=replace(recipe.provenance, usage_note='Synthetic sharing'))
        self.repository.create(shared, acting_owner_id='bob')
        path = self.web_proposal(candidates_0_dinner=shared.id)
        fields = self.confirmation_fields(path)
        self.repository.update(replace(shared, visibility='private'), acting_owner_id='bob', expected_revision=1)
        status, _, body = self.request('POST', path, form=fields)
        self.assertEqual(status, 404, body)
        self.assertNotIn(shared.name, body)
        self.assertEqual(self.plans(), ())

    def test_incomplete_previews_do_not_offer_saving_and_unknown_handles_fail(self):
        status, _, body = self.request('POST', '/planner/preview', form=self.form(budget='0'))
        self.assertEqual(status, 200)
        self.assertNotIn('/planner/proposals/', body)
        self.assertEqual(self.request('GET', '/planner/proposals/missing/save')[0], 409)

    def test_plan_name_is_parameterized_and_escaped_in_saved_plan(self):
        path = self.web_proposal()
        name = '<script>plan</script>'
        fields = self.confirmation_fields(path) | {'name': name}
        status, headers, _ = self.request('POST', path, form=fields)
        self.assertEqual(status, 303)
        status, _, body = self.request('GET', headers[b'location'].decode())
        self.assertEqual(status, 200)
        self.assertIn('&lt;script&gt;plan&lt;/script&gt;', body)
        self.assertNotIn('<script>plan</script>', body)
