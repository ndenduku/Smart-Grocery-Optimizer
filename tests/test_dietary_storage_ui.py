"""Profile/review persistence and explicit assessments on disposable databases."""
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
import json
import sqlite3
import unittest
from unittest.mock import patch

from dietary import DietaryProfile, IngredientPreference, RecipeIngredientReview
from dietary_repository import DietaryAccessError, DietaryRepository, DietaryRevisionError
from dietary_service import DietaryAssessmentService
from ingredients import IngredientRepository
from meal_plans import MealPlan, MealPlanEntry
from meal_plan_repository import MealPlanRecipeChangedError, MealPlanRepository
import migrations
import test_recipe_ui as recipe_ui
import test_ingredient_ui as ingredient_ui
import test_regression as regression


NOW = datetime(2026, 11, 26, 12, tzinfo=timezone.utc)


class DietaryStorageUITests(unittest.TestCase):
    request = regression.PantryRegressionTests.request
    token = recipe_ui.RecipeUITests.token
    recipe_form = recipe_ui.RecipeUITests.recipe_form
    create_recipe = recipe_ui.RecipeUITests.create_recipe

    def setUp(self):
        recipe_ui.RecipeUITests.setUp(self)
        self.now = NOW
        self.web['app'].state.clock = lambda: self.now
        self.dietary = DietaryRepository(self.db.connection, clock=lambda: self.now)
        self.service = DietaryAssessmentService(self.db.connection)
        self.other = IngredientRepository(self.db.connection).create_ingredient('Beans', 'cooked')
        self.recipe_id = self.create_recipe()

    def profile(self, **changes):
        return replace(DietaryProfile('fixture-profile', 'alice', 'Explicit fixture', (self.other.id,),
            (IngredientPreference(self.ingredient.id, 'prefer'),)), **changes)

    def create_profile(self, **changes):
        model = self.profile(**changes)
        return self.dietary.create(model, acting_owner_id=model.owner_id)

    def review_model(self, current=None, **changes):
        current = current or self.dietary.review_context(self.recipe_id, acting_owner_id='alice')
        return replace(RecipeIngredientReview(current.recipe.recipe.id, current.recipe.revision, 'alice',
            tuple(current.catalog.values()), True, 'Explicit ingredient coverage'), **changes)

    def save_review(self, **changes):
        current = self.dietary.review_context(self.recipe_id, acting_owner_id='alice')
        return self.dietary.save_review(self.review_model(current, **changes), acting_owner_id='alice',
            expected_revision=current.latest.revision if current.latest else 0)

    def plan(self):
        plan = MealPlan('fixture-plan', 'alice', 'Fixture week', date(2026, 11, 23), (
            MealPlanEntry(0, 'dinner', self.recipe_id, '1.5', 1), MealPlanEntry(2, 'lunch', self.recipe_id, 1, 1)))
        return MealPlanRepository(self.db.connection).create(plan, acting_owner_id='alice')

    def fields(self, path):
        status, _, body = self.request('GET', path)
        self.assertEqual(status, 200, body)
        return ingredient_ui.FormInputs(body).values

    def profile_form(self, path='/dietary-profiles/new', **changes):
        fields = self.fields(path)
        fields.update(name='Entered profile', confirmed='yes')
        fields['rule_' + self.ingredient.id] = 'prefer'
        fields['rule_' + self.other.id] = 'exclude'
        fields.update(changes)
        return fields

    def review_form(self, **changes):
        fields = self.fields(f'/recipes/{self.recipe_id}/ingredient-review')
        fields.update(coverage='complete', review_note='Entered review', confirmed='yes')
        fields.update(changes)
        return fields

    def test_profile_roundtrip_empty_profile_and_updated_choices(self):
        stored = self.create_profile()
        self.assertEqual(stored.profile, self.profile())
        self.assertEqual(stored.created_at, NOW)
        self.assertEqual(self.dietary.list_owned(acting_owner_id='alice'), (stored,))
        self.now += timedelta(hours=1)
        updated = self.dietary.update(self.profile(name='Empty now', excluded_ids=(), preferences=()),
                                     acting_owner_id='alice', expected_revision=1)
        self.assertEqual(updated.revision, 2)
        self.assertEqual(updated.created_at, stored.created_at)
        self.assertEqual(updated.updated_at, self.now)
        self.assertEqual(updated.profile.excluded_ids, ())
        with self.db.connection() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM dietary_profile_choices').fetchone()[0], 0)

    def test_profile_ownership_and_no_transfer(self):
        self.create_profile()
        self.assertIsNone(self.dietary.get('fixture-profile', acting_owner_id='bob'))
        self.assertIsNone(self.dietary.get('missing', acting_owner_id='bob'))
        self.assertEqual(self.dietary.list_owned(acting_owner_id='bob'), ())
        for operation in ('update', 'delete'):
            with self.assertRaises(DietaryAccessError):
                if operation == 'update':
                    self.dietary.update(self.profile(), acting_owner_id='bob', expected_revision=1)
                else:
                    self.dietary.delete('fixture-profile', acting_owner_id='bob', expected_revision=1)
        with self.assertRaises(DietaryAccessError):
            self.dietary.create(self.profile(owner_id='bob'), acting_owner_id='alice')

    def test_missing_canonical_choice_is_rejected_without_writes(self):
        with self.assertRaises(ValueError):
            self.dietary.create(self.profile(excluded_ids=('unknown',)), acting_owner_id='alice')
        self.assertEqual(self.dietary.list_owned(acting_owner_id='alice'), ())

    def test_profile_revision_and_duplicate_identity_guards(self):
        self.create_profile()
        with self.assertRaises(sqlite3.IntegrityError):
            self.create_profile(name='Duplicate')
        changed = self.dietary.update(self.profile(name='Changed'), acting_owner_id='alice', expected_revision=1)
        with self.assertRaises(DietaryRevisionError):
            self.dietary.update(self.profile(), acting_owner_id='alice', expected_revision=1)
        with self.assertRaises(DietaryRevisionError):
            self.dietary.delete('fixture-profile', acting_owner_id='alice', expected_revision=1)
        self.assertEqual(self.dietary.get('fixture-profile', acting_owner_id='alice'), changed)

    def test_failed_profile_child_writes_roll_back_parent_and_choices(self):
        original = self.create_profile()
        with patch.object(self.dietary, '_write_choices', side_effect=RuntimeError('Injected failure')):
            with self.assertRaises(RuntimeError):
                self.dietary.update(self.profile(name='Rollback'), acting_owner_id='alice', expected_revision=1)
            with self.assertRaises(RuntimeError):
                self.dietary.create(self.profile(id='failed'), acting_owner_id='alice')
        self.assertEqual(self.dietary.get('fixture-profile', acting_owner_id='alice'), original)
        self.assertIsNone(self.dietary.get('failed', acting_owner_id='alice'))

    def test_profile_and_review_clock_and_revision_validation(self):
        self.create_profile()
        self.save_review()
        self.now -= timedelta(seconds=1)
        with self.assertRaises(ValueError):
            self.dietary.update(self.profile(), acting_owner_id='alice', expected_revision=1)
        with self.assertRaises(ValueError):
            self.save_review()
        for revision in (True, -1, 2**63, '1'):
            with self.assertRaises(ValueError):
                self.dietary.save_review(self.review_model(), acting_owner_id='alice', expected_revision=revision)

    def test_profile_deletion_preserves_review_recipe_and_plan(self):
        self.create_profile()
        saved = self.save_review()
        self.plan()
        self.dietary.delete('fixture-profile', acting_owner_id='alice', expected_revision=1)
        self.assertIsNone(self.dietary.get('fixture-profile', acting_owner_id='alice'))
        self.assertEqual(self.dietary.review_context(self.recipe_id, acting_owner_id='alice').latest, saved)
        self.assertIsNotNone(MealPlanRepository(self.db.connection).get('fixture-plan', acting_owner_id='alice'))

    def test_review_roundtrip_and_no_automatic_review(self):
        self.assertIsNone(self.dietary.review_context(self.recipe_id, acting_owner_id='alice').latest)
        stored = self.save_review()
        self.assertEqual(stored.review, self.review_model())
        self.assertEqual(stored.revision, 1)
        self.assertEqual(stored.reviewed_at, NOW)
        self.assertEqual(self.dietary.review_context(self.recipe_id, acting_owner_id='alice').latest, stored)

    def test_review_corrections_append_and_stale_review_is_rejected(self):
        old_model = self.review_model()
        self.save_review()
        with self.assertRaises(DietaryRevisionError):
            self.dietary.save_review(old_model, acting_owner_id='alice', expected_revision=0)
        latest = self.save_review(reviewed_complete=False, unresolved_notes=('Compound not reviewed',), unresolved_ids=('component',))
        self.assertEqual(latest.revision, 2)
        self.create_profile()
        result = self.service.recipe(self.recipe_id, 'fixture-profile', acting_owner_id='alice')
        self.assertEqual(result.assessment.hard_status, 'unresolved')
        self.assertEqual(result.assessment.unresolved_notes, ('Compound not reviewed',))
        with self.db.connection() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM recipe_ingredient_reviews').fetchone()[0], 2)

    def test_recipe_or_description_change_rejects_open_review(self):
        model = self.review_model()
        recipe = self.repository.get(self.recipe_id, acting_owner_id='alice').recipe
        self.repository.update(replace(recipe, name='Changed recipe'), acting_owner_id='alice', expected_revision=1)
        with self.assertRaises(DietaryRevisionError):
            self.dietary.save_review(model, acting_owner_id='alice', expected_revision=0)
        model = self.review_model()
        with self.db.connection() as conn:
            conn.execute('UPDATE ingredients SET name = ? WHERE id = ?', ('Renamed rice', self.ingredient.id))
        with self.assertRaises(DietaryRevisionError):
            self.dietary.save_review(model, acting_owner_id='alice', expected_revision=0)

    def test_changed_description_invalidates_saved_coverage(self):
        self.create_profile()
        self.save_review()
        with self.db.connection() as conn:
            conn.execute('UPDATE ingredients SET preparation_state = ? WHERE id = ?', ('cooked', self.ingredient.id))
        result = self.service.recipe(self.recipe_id, 'fixture-profile', acting_owner_id='alice')
        self.assertEqual(result.assessment.hard_status, 'unresolved')
        self.assertIn('ingredient_description_changed', result.assessment.coverage_reasons)

    def test_public_recipe_review_is_private_to_each_assessing_owner(self):
        recipe = self.repository.get(self.recipe_id, acting_owner_id='alice').recipe
        self.repository.update(replace(recipe, visibility='public', provenance=replace(recipe.provenance,
            usage_note='Synthetic sharing fixture')), acting_owner_id='alice', expected_revision=1)
        alice_review = self.save_review(review_note='Alice private review note')
        bob = self.dietary.review_context(self.recipe_id, acting_owner_id='bob')
        self.assertIsNone(bob.latest)
        bob_review = replace(self.review_model(), reviewer_owner_id='bob', review_note='Bob private note')
        self.dietary.save_review(bob_review, acting_owner_id='bob', expected_revision=0)
        self.assertEqual(self.dietary.review_context(self.recipe_id, acting_owner_id='alice').latest, alice_review)
        with self.assertRaises(DietaryAccessError):
            self.dietary.save_review(bob_review, acting_owner_id='alice', expected_revision=1)

    def test_newly_private_recipe_hides_review_and_assessment_metadata(self):
        recipe = self.repository.get(self.recipe_id, acting_owner_id='alice').recipe
        public = replace(recipe, visibility='public', provenance=replace(recipe.provenance, usage_note='Synthetic sharing'))
        self.repository.update(public, acting_owner_id='alice', expected_revision=1)
        current = self.dietary.review_context(self.recipe_id, acting_owner_id='bob')
        self.dietary.save_review(self.review_model(current, reviewer_owner_id='bob'), acting_owner_id='bob', expected_revision=0)
        self.repository.update(replace(public, visibility='private'), acting_owner_id='alice', expected_revision=2)
        with self.assertRaises(DietaryAccessError):
            self.dietary.review_context(self.recipe_id, acting_owner_id='bob')
        recipe_ui.RecipeUITests.reload_actor(self, 'bob')
        for suffix in ('ingredient-review', 'dietary'):
            status, _, body = self.request('GET', f'/recipes/{self.recipe_id}/{suffix}')
            self.assertEqual(status, 404)
            self.assertNotIn('Rice bowl', body)

    def test_review_updates_and_duplicate_replacement_are_rejected(self):
        self.save_review()
        for sql in ('UPDATE recipe_ingredient_reviews SET review_note = review_note',
                    'INSERT OR REPLACE INTO recipe_ingredient_reviews SELECT * FROM recipe_ingredient_reviews'):
            with self.assertRaises(sqlite3.IntegrityError):
                with self.db.connection() as conn:
                    conn.execute(sql)

    def test_recipe_deletion_cascades_its_reviews_without_blocking_existing_crud(self):
        self.save_review()
        self.repository.delete(self.recipe_id, acting_owner_id='alice', expected_revision=1)
        with self.db.connection() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM recipe_ingredient_reviews').fetchone()[0], 0)

    def test_recipe_service_requires_explicit_owned_profile_and_does_not_write(self):
        self.create_profile(excluded_ids=(self.ingredient.id,), preferences=())
        original = self.path.read_bytes()
        result = self.service.recipe(self.recipe_id, 'fixture-profile', acting_owner_id='alice')
        self.assertEqual(result.assessment.hard_status, 'excluded')
        self.assertEqual(result.assessment.coverage_status, 'unresolved')
        self.assertEqual(self.path.read_bytes(), original)
        for identity, actor in (('missing', 'alice'), ('fixture-profile', 'bob')):
            with self.assertRaises(DietaryAccessError):
                self.service.recipe(self.recipe_id, identity, acting_owner_id=actor)

    def test_plan_service_preserves_entries_servings_and_accepted_recipe_guard(self):
        self.plan()
        self.create_profile()
        self.save_review()
        result = self.service.plan('fixture-plan', 'fixture-profile', acting_owner_id='alice')
        self.assertEqual(len(result.meals), 2)
        self.assertEqual(str(result.meals[0].snapshot.assessment.requested_servings), '3/2')
        self.assertTrue(all(meal.snapshot.assessment.hard_status == 'no_listed_exclusion' for meal in result.meals))
        recipe = self.repository.get(self.recipe_id, acting_owner_id='alice').recipe
        self.repository.update(replace(recipe, name='Changed'), acting_owner_id='alice', expected_revision=1)
        with self.assertRaises(MealPlanRecipeChangedError):
            self.service.plan('fixture-plan', 'fixture-profile', acting_owner_id='alice')

    def test_assessment_snapshot_excludes_concurrent_profile_review_and_catalog_edits(self):
        self.create_profile()
        self.save_review()
        self.plan()
        with self.db.connection() as conn:
            conn.execute('PRAGMA journal_mode = WAL').fetchone()
        original_get = DietaryRepository.get

        def concurrent_get(repository, *args, **kwargs):
            stored = original_get(repository, *args, **kwargs)
            self.dietary.update(self.profile(excluded_ids=(self.ingredient.id,), preferences=()), acting_owner_id='alice', expected_revision=1)
            self.save_review(reviewed_complete=False, unresolved_notes=('Concurrent review',))
            with self.db.connection() as conn:
                conn.execute('UPDATE ingredients SET name = ? WHERE id = ?', ('Concurrent name', self.ingredient.id))
            return stored

        with patch.object(DietaryRepository, 'get', concurrent_get):
            result = self.service.plan('fixture-plan', 'fixture-profile', acting_owner_id='alice')
        self.assertEqual(result.profile.revision, 1)
        self.assertTrue(all(meal.snapshot.assessment.hard_status == 'no_listed_exclusion' for meal in result.meals))
        fresh = self.service.recipe(self.recipe_id, 'fixture-profile', acting_owner_id='alice')
        self.assertEqual(fresh.assessment.hard_status, 'excluded')
        self.assertEqual(fresh.assessment.coverage_status, 'unresolved')

    def test_shared_reads_require_transaction_and_unknown_actor_is_rejected(self):
        with self.db.connection() as conn:
            with self.assertRaises(ValueError):
                self.dietary.review_context(self.recipe_id, acting_owner_id='alice', connection=conn)
            with self.assertRaises(ValueError):
                self.dietary.list_owned(acting_owner_id='alice', connection=conn)
        with self.assertRaises(DietaryAccessError):
            self.dietary.list_owned(acting_owner_id='unknown')

    def test_profile_web_create_edit_and_delete(self):
        form = self.profile_form(owner_id='bob')
        self.assertEqual(self.request('POST', '/dietary-profiles', form=form)[0], 303)
        stored = self.dietary.list_owned(acting_owner_id='alice')[0]
        self.assertEqual(stored.profile.excluded_ids, (self.other.id,))
        self.assertEqual(self.dietary.list_owned(acting_owner_id='bob'), ())
        identity = stored.profile.id
        form = self.profile_form(f'/dietary-profiles/{identity}/edit', name='Updated profile')
        self.assertEqual(self.request('POST', f'/dietary-profiles/{identity}/edit', form=form)[0], 303)
        fields = self.fields(f'/dietary-profiles/{identity}/delete')
        self.assertEqual(self.request('POST', f'/dietary-profiles/{identity}/delete', form=fields | {'confirmed': ''})[0], 400)
        self.assertEqual(self.request('POST', f'/dietary-profiles/{identity}/delete', form=fields | {'confirmed': 'yes'})[0], 303)
        self.assertIsNone(self.dietary.get(identity, acting_owner_id='alice'))

    def test_profile_forms_reject_tampering_invalid_choices_and_replay(self):
        for changes in ({'form_token': 'forged'}, {'confirmed': ''}, {'rule_' + self.ingredient.id: 'unknown'}, {'rule_unknown': 'exclude'}):
            self.assertEqual(self.request('POST', '/dietary-profiles', form=self.profile_form(**changes))[0], 400)
        form = self.profile_form()
        self.assertEqual(self.request('POST', '/dietary-profiles', form=form)[0], 303)
        self.assertEqual(self.request('POST', '/dietary-profiles', form=form)[0], 400)

    def test_stale_profile_form_preserves_signed_revision_and_unsaved_name(self):
        self.create_profile()
        fields = self.profile_form('/dietary-profiles/fixture-profile/edit', name='My unsaved name')
        self.dietary.update(self.profile(name='Concurrent'), acting_owner_id='alice', expected_revision=1)
        status, _, body = self.request('POST', '/dietary-profiles/fixture-profile/edit', form=fields)
        self.assertEqual(status, 409)
        returned = ingredient_ui.FormInputs(body).values
        self.assertEqual(returned['form_token'], fields['form_token'])
        self.assertEqual(returned['revision'], '1')
        self.assertIn('My unsaved name', body)

    def test_review_web_requires_explicit_confirmation_and_declaration(self):
        path = f'/recipes/{self.recipe_id}/ingredient-review'
        for changes in ({'confirmed': ''}, {'coverage': ''}, {'coverage': 'unresolved'},
                        {'form_token': 'forged'}, {'unresolved_notes': 'Contradicts complete'}):
            self.assertEqual(self.request('POST', path, form=self.review_form(**changes))[0], 400)
        self.assertIsNone(self.dietary.review_context(self.recipe_id, acting_owner_id='alice').latest)
        self.assertEqual(self.request('POST', path, form=self.review_form())[0], 303)
        self.assertTrue(self.dietary.review_context(self.recipe_id, acting_owner_id='alice').latest.review.reviewed_complete)

    def test_review_web_rejects_stale_descriptions_and_replay_without_new_form(self):
        path = f'/recipes/{self.recipe_id}/ingredient-review'
        fields = self.review_form()
        self.assertEqual(self.request('POST', path, form=fields)[0], 303)
        status, _, body = self.request('POST', path, form=fields)
        self.assertEqual(status, 409)
        self.assertNotIn('name="form_token"', body)
        fields = self.review_form()
        with self.db.connection() as conn:
            conn.execute('UPDATE ingredients SET name = ? WHERE id = ?', ('Updated name', self.ingredient.id))
        self.assertEqual(self.request('POST', path, form=fields)[0], 409)

    def test_review_form_scope_is_signed_and_recipe_bound(self):
        path = f'/recipes/{self.recipe_id}/ingredient-review'
        fields = self.review_form()
        payload = json.loads(fields['review_scope'])
        payload['recipe_revision'] = 999
        self.assertEqual(self.request('POST', path, form=fields | {'review_scope': json.dumps(payload)})[0], 400)
        other = self.create_recipe(name='Other recipe')
        self.assertEqual(self.request('POST', f'/recipes/{other}/ingredient-review', form=self.review_form())[0], 400)

    def test_recipe_and_plan_pages_require_selection_and_are_readonly(self):
        self.create_profile()
        self.save_review()
        self.plan()
        original = self.path.read_bytes()
        for path in (f'/recipes/{self.recipe_id}/dietary', '/meal-plans/fixture-plan/dietary'):
            status, _, body = self.request('GET', path)
            self.assertEqual(status, 200, body)
            self.assertIn('No profile selected', body)
            status, _, body = self.request('GET', path, query={'profile_id': 'fixture-profile', 'owner_id': 'bob', 'servings': '999'})
            self.assertEqual(status, 200, body)
            self.assertIn('No listed exclusion', body)
            self.assertIn('Preferred matches', body)
            self.assertNotIn('999 servings', body)
        self.assertEqual(self.path.read_bytes(), original)

    def test_foreign_profiles_and_recipes_do_not_leak(self):
        self.create_profile(owner_id='bob', name='Private Bob profile')
        self.assertEqual(self.request('GET', '/dietary-profiles/fixture-profile/edit')[0], 404)
        self.assertEqual(self.request('GET', f'/recipes/{self.recipe_id}/dietary', query={'profile_id': 'fixture-profile'})[0], 404)
        self.assertNotIn('Private Bob profile', self.request('GET', '/dietary-profiles')[2])
        recipe_ui.RecipeUITests.reload_actor(self, 'bob')
        self.assertEqual(self.request('GET', f'/recipes/{self.recipe_id}/ingredient-review')[0], 404)
        self.assertEqual(self.request('POST', f'/recipes/{self.recipe_id}/ingredient-review')[0], 404)

    def test_profile_names_and_review_notes_are_escaped(self):
        self.create_profile(name='<script>profile</script>')
        self.save_review(review_note='<script>review</script>')
        body = self.request('GET', '/dietary-profiles')[2]
        self.assertIn('&lt;script&gt;profile&lt;/script&gt;', body)
        body = self.request('GET', f'/recipes/{self.recipe_id}/ingredient-review')[2]
        self.assertIn('&lt;script&gt;review&lt;/script&gt;', body)
        self.assertNotIn('<script>review</script>', body)

    def test_version_seven_upgrade_and_failed_upgrade_rollback(self):
        path = self.path.parent / 'dietary-upgrade.db'
        manifest = migrations.MIGRATIONS
        with patch.object(migrations, 'MIGRATIONS', manifest[:7]):
            migrations.initialize_database(path)
        with sqlite3.connect(path) as conn:
            conn.execute("INSERT INTO categories VALUES (1, 'Preserved')")
        broken = replace(manifest[7], statements=manifest[7].statements + ('INSERT INTO missing_table VALUES (1)',))
        with patch.object(migrations, 'MIGRATIONS', (*manifest[:7], broken)):
            with self.assertRaises(sqlite3.OperationalError):
                migrations.apply_migrations(path)
        with patch.object(migrations, 'MIGRATIONS', manifest[:7]):
            self.assertEqual(migrations.migration_status(path).version, 7)
        migrations.apply_migrations(path)
        self.assertEqual(migrations.migration_status(path).version, 8)
        with sqlite3.connect(path) as conn:
            self.assertEqual(conn.execute('SELECT * FROM categories').fetchall(), [(1, 'Preserved')])
            self.assertEqual(conn.execute('SELECT count(*) FROM dietary_profiles').fetchone()[0], 0)


class DietarySetupUITests(unittest.TestCase):
    setUp = regression.PantryRegressionTests.setUp
    request = regression.PantryRegressionTests.request

    def test_old_schema_requests_never_migrate_or_register(self):
        for version in (1, 7):
            if version == 7:
                with patch.object(migrations, 'MIGRATIONS', migrations.MIGRATIONS[:7]):
                    migrations.apply_migrations(self.path)
            original = self.path.read_bytes()
            for method, path in (('GET', '/dietary-profiles'), ('GET', '/dietary-profiles/new'),
                ('POST', '/dietary-profiles'), ('GET', '/dietary-profiles/missing/edit'),
                ('POST', '/dietary-profiles/missing/edit'), ('GET', '/dietary-profiles/missing/delete'),
                ('POST', '/dietary-profiles/missing/delete'), ('GET', '/recipes/missing/ingredient-review'),
                ('POST', '/recipes/missing/ingredient-review'), ('GET', '/recipes/missing/dietary'),
                ('GET', '/meal-plans/missing/dietary')):
                self.assertEqual(self.request(method, path)[0], 503)
            self.assertEqual(self.path.read_bytes(), original)
