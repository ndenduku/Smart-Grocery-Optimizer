"""Owner target storage and HTTP comparisons on disposable workspace databases."""
from dataclasses import replace
from datetime import date, timedelta
from fractions import Fraction
import sqlite3
import unittest
from unittest.mock import patch

import migrations
from meal_plans import MealPlan, MealPlanEntry
from meal_plan_repository import MealPlanAccessError, MealPlanRecipeChangedError, MealPlanRepository
from nutrition import NutrientValues
from nutrition_service import MealPlanNutritionService
from nutrition_targets import NutrientTarget, NutritionTargetSet
from target_repository import TargetAccessError, TargetRepository, TargetRevisionError
from target_service import TargetComparisonService
import test_nutrition_storage as storage
import test_recipe_ui as recipe_ui
import test_ingredient_ui as ingredient_ui
import test_regression as regression


class TargetStorageUITests(unittest.TestCase):
    request = regression.PantryRegressionTests.request
    token = recipe_ui.RecipeUITests.token
    recipe_form = recipe_ui.RecipeUITests.recipe_form
    create_recipe = recipe_ui.RecipeUITests.create_recipe
    observation = storage.NutritionStorageTests.observation
    accept = storage.NutritionStorageTests.accept

    def setUp(self):
        storage.NutritionStorageTests.setUp(self)
        self.targets = TargetRepository(self.db.connection, clock=lambda: self.now)
        self.service = TargetComparisonService(self.db.connection)

    def model(self, **changes):
        return replace(NutritionTargetSet('fixture-target', 'alice', 'Synthetic bounds', 'weekly', (
            NutrientTarget('energy_kcal', 500, 600), NutrientTarget('protein_g', Fraction(1, 3)),
            NutrientTarget('carbohydrate_g', upper=0))), **changes)

    def create_target(self, **changes):
        return self.targets.create(self.model(**changes), acting_owner_id=changes.get('owner_id', 'alice'))

    def plan(self):
        recipe = self.create_recipe()
        model = MealPlan('fixture-plan', 'alice', 'Fixture plan', date(2026, 11, 23), (
            MealPlanEntry(0, 'dinner', recipe, 1, 1), MealPlanEntry(2, 'lunch', recipe, 2, 1)))
        MealPlanRepository(self.db.connection).create(model, acting_owner_id='alice')
        return recipe

    def fields(self, path):
        status, _, body = self.request('GET', path)
        self.assertEqual(status, 200, body)
        return ingredient_ui.FormInputs(body).values

    def form(self, path='/nutrition-targets/new', **changes):
        fields = self.fields(path)
        fields.update(name='User test bounds', period='weekly', energy_kcal_lower='500',
                      energy_kcal_upper='600', confirmed='yes')
        fields.update(changes)
        return fields

    def test_exact_bounds_owner_and_timestamps_roundtrip(self):
        stored = self.create_target()
        self.assertEqual(stored.targets, self.model())
        self.assertEqual(stored.revision, 1)
        self.assertEqual(stored.created_at, storage.NOW)
        self.assertEqual(stored.updated_at, storage.NOW)
        self.assertEqual(self.targets.get(stored.targets.id, acting_owner_id='alice'), stored)
        self.assertEqual(self.targets.list_owned(acting_owner_id='alice'), (stored,))
        self.assertEqual(stored.targets.targets[2].upper, 0)
        self.assertIsNone(stored.targets.targets[2].lower)

    def test_owner_scoped_reads_writes_and_no_owner_transfer(self):
        self.create_target()
        self.assertIsNone(self.targets.get('fixture-target', acting_owner_id='bob'))
        self.assertIsNone(self.targets.get('missing', acting_owner_id='bob'))
        self.assertEqual(self.targets.list_owned(acting_owner_id='bob'), ())
        for actor in ('bob', 'unknown', ''):
            with self.assertRaises(TargetAccessError):
                self.targets.update(self.model(), acting_owner_id=actor, expected_revision=1)
            with self.assertRaises(TargetAccessError):
                self.targets.delete('fixture-target', acting_owner_id=actor, expected_revision=1)
        with self.assertRaises(TargetAccessError):
            self.targets.create(self.model(id='foreign', owner_id='bob'), acting_owner_id='alice')

    def test_updates_replace_children_keep_creation_and_increment_revision(self):
        original = self.create_target()
        self.now += timedelta(hours=1)
        model = self.model(name='Updated', period='daily', targets=(NutrientTarget('fiber_g', upper=Fraction(2, 3)),))
        updated = self.targets.update(model, acting_owner_id='alice', expected_revision=1)
        self.assertEqual(updated.targets, model)
        self.assertEqual(updated.revision, 2)
        self.assertEqual(updated.created_at, original.created_at)
        self.assertEqual(updated.updated_at, self.now)
        with self.db.connection() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM nutrition_target_bounds').fetchone()[0], 1)

    def test_stale_updates_and_deletes_preserve_newer_set(self):
        self.create_target()
        changed = self.targets.update(self.model(name='Newer'), acting_owner_id='alice', expected_revision=1)
        with self.assertRaises(TargetRevisionError):
            self.targets.update(self.model(), acting_owner_id='alice', expected_revision=1)
        with self.assertRaises(TargetRevisionError):
            self.targets.delete('fixture-target', acting_owner_id='alice', expected_revision=1)
        self.assertEqual(self.targets.get('fixture-target', acting_owner_id='alice'), changed)

    def test_storage_capacity_errors_do_not_create_or_modify(self):
        self.create_target()
        for value in (2**63, Fraction(1, 2**63)):
            model = self.model(targets=(NutrientTarget('energy_kcal', upper=value),))
            with self.assertRaises(ValueError):
                self.targets.update(model, acting_owner_id='alice', expected_revision=1)
            with self.assertRaises(ValueError):
                self.targets.create(replace(model, id='too-big'), acting_owner_id='alice')
        self.assertEqual(self.targets.get('fixture-target', acting_owner_id='alice').targets, self.model())
        self.assertIsNone(self.targets.get('too-big', acting_owner_id='alice'))

    def test_failed_child_write_rolls_back_parent_children_and_revision(self):
        original = self.create_target()
        with patch.object(self.targets, '_write_bounds', side_effect=RuntimeError('Injected child failure')):
            with self.assertRaises(RuntimeError):
                self.targets.update(self.model(name='Must roll back'), acting_owner_id='alice', expected_revision=1)
            with self.assertRaises(RuntimeError):
                self.targets.create(self.model(id='failed-create'), acting_owner_id='alice')
        self.assertEqual(self.targets.get('fixture-target', acting_owner_id='alice'), original)
        self.assertIsNone(self.targets.get('failed-create', acting_owner_id='alice'))

    def test_delete_cascades_bounds_without_changing_plan_or_evidence(self):
        self.plan()
        self.accept()
        self.create_target()
        self.targets.delete('fixture-target', acting_owner_id='alice', expected_revision=1)
        self.assertIsNone(self.targets.get('fixture-target', acting_owner_id='alice'))
        self.assertIsNotNone(MealPlanRepository(self.db.connection).get('fixture-plan', acting_owner_id='alice'))
        self.assertEqual(len(self.nutrition.history(self.ingredient.id)), 1)
        with self.db.connection() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM nutrition_target_bounds').fetchone()[0], 0)

    def test_duplicate_identity_does_not_replace_existing(self):
        original = self.create_target()
        with self.assertRaises(sqlite3.IntegrityError):
            self.create_target(name='Duplicate')
        self.assertEqual(self.targets.get('fixture-target', acting_owner_id='alice'), original)

    def test_shared_reads_require_transaction_and_are_readonly(self):
        self.create_target()
        original = self.path.read_bytes()
        with self.db.connection() as conn:
            with self.assertRaises(ValueError):
                self.targets.get('fixture-target', acting_owner_id='alice', connection=conn)
            with self.assertRaises(ValueError):
                MealPlanNutritionService(self.db.connection).preview('missing', acting_owner_id='alice', as_of=self.now, connection=conn)
            conn.execute('BEGIN')
            self.targets.list_owned(acting_owner_id='alice', connection=conn)
        self.assertEqual(self.path.read_bytes(), original)

    def test_bad_revisions_and_backwards_clock_are_rejected(self):
        self.create_target()
        for revision in (True, 0, -1, '1', 2**63):
            with self.assertRaises(ValueError):
                self.targets.update(self.model(), acting_owner_id='alice', expected_revision=revision)
        self.now -= timedelta(seconds=1)
        with self.assertRaises(ValueError):
            self.targets.update(self.model(), acting_owner_id='alice', expected_revision=1)

    def test_comparison_reads_explicit_owned_targets_and_plan(self):
        self.plan()
        self.accept()
        self.create_target()
        result = self.service.preview('fixture-plan', 'fixture-target', acting_owner_id='alice', as_of=self.now)
        self.assertEqual(result.comparison.weekly.nutrients[0].total, 540)
        self.assertEqual(result.comparison.weekly.nutrients[0].status, 'within_bounds')
        self.assertEqual(result.target_set.revision, 1)
        self.assertEqual(result.as_of, self.now)
        for target_id, actor in (('fixture-target', 'bob'), ('missing', 'alice')):
            with self.assertRaises(TargetAccessError):
                self.service.preview('fixture-plan', target_id, acting_owner_id=actor, as_of=self.now)
        with self.assertRaises(MealPlanAccessError):
            self.service.preview('missing', 'fixture-target', acting_owner_id='alice', as_of=self.now)

    def test_recipe_change_still_blocks_target_comparisons(self):
        recipe_id = self.plan()
        self.create_target()
        recipe = self.repository.get(recipe_id, acting_owner_id='alice').recipe
        self.repository.update(replace(recipe, name='Changed'), acting_owner_id='alice', expected_revision=1)
        with self.assertRaises(MealPlanRecipeChangedError):
            self.service.preview('fixture-plan', 'fixture-target', acting_owner_id='alice', as_of=self.now)
        status, _, body = self.request('GET', '/meal-plans/fixture-plan/targets', query={'target_set_id': 'fixture-target'})
        self.assertEqual(status, 409)
        self.assertIn('/meal-plans/fixture-plan/edit', body)

    def test_comparison_snapshot_excludes_concurrent_target_and_source_edits(self):
        self.plan()
        self.accept()
        self.create_target()
        self.nutrition.append_observation(self.observation(id='correction', nutrients=NutrientValues(999)))
        with self.db.connection() as conn:
            conn.execute('PRAGMA journal_mode = WAL').fetchone()
        original_get = TargetRepository.get

        def concurrent_get(repository, *args, **kwargs):
            stored = original_get(repository, *args, **kwargs)
            self.targets.update(self.model(targets=(NutrientTarget('energy_kcal', upper=1),)), acting_owner_id='alice', expected_revision=1)
            self.nutrition.review(self.nutrition.snapshot(self.ingredient.id), 'correction', review_note='Concurrent correction')
            return stored

        with patch.object(TargetRepository, 'get', concurrent_get):
            result = self.service.preview('fixture-plan', 'fixture-target', acting_owner_id='alice', as_of=self.now)
        self.assertEqual(result.target_set.revision, 1)
        self.assertEqual(result.comparison.weekly.nutrients[0].total, 540)
        self.assertEqual(result.comparison.weekly.nutrients[0].status, 'within_bounds')
        fresh = self.service.preview('fixture-plan', 'fixture-target', acting_owner_id='alice', as_of=self.now)
        self.assertEqual(fresh.target_set.revision, 2)
        self.assertEqual(fresh.comparison.weekly.nutrients[0].status, 'above_maximum')

    def test_blank_form_create_and_exact_fraction_edit_roundtrip(self):
        form = self.fields('/nutrition-targets/new')
        self.assertEqual(form['energy_kcal_lower'], '')
        self.assertEqual(form['protein_g_upper'], '')
        status, _, body = self.request('POST', '/nutrition-targets', form=self.form(protein_g_lower='1/3', carbohydrate_g_upper='0'))
        self.assertEqual(status, 303, body)
        stored = self.targets.list_owned(acting_owner_id='alice')[0]
        self.assertEqual(stored.targets.targets[1].lower, Fraction(1, 3))
        self.assertEqual(stored.targets.targets[2].upper, 0)
        fields = self.fields(f'/nutrition-targets/{stored.targets.id}/edit')
        self.assertEqual(fields['protein_g_lower'], '1/3')
        fields['name'] = 'Edited'
        # FormInputs captures input elements, not the browser's selected option.
        fields['period'] = stored.targets.period
        fields['confirmed'] = 'yes'
        self.assertEqual(self.request('POST', f'/nutrition-targets/{stored.targets.id}/edit', form=fields)[0], 303)
        self.assertEqual(self.targets.get(stored.targets.id, acting_owner_id='alice').revision, 2)

    def test_invalid_forms_and_signature_do_not_write(self):
        for changes in ({'form_token': 'forged'}, {'confirmed': ''}, {'energy_kcal_lower': 'NaN'},
                        {'energy_kcal_lower': '-1'}, {'energy_kcal_lower': '700'}, {'period': ''},
                        {'energy_kcal_lower': '', 'energy_kcal_upper': ''}):
            status, _, body = self.request('POST', '/nutrition-targets', form=self.form(**changes))
            self.assertEqual(status, 400, body)
        self.assertEqual(self.targets.list_owned(acting_owner_id='alice'), ())

    def test_form_replay_does_not_replace_created_set(self):
        form = self.form()
        self.assertEqual(self.request('POST', '/nutrition-targets', form=form)[0], 303)
        self.assertEqual(self.request('POST', '/nutrition-targets', form=form)[0], 400)
        self.assertEqual(len(self.targets.list_owned(acting_owner_id='alice')), 1)

    def test_stale_edit_preserves_submitted_context_and_values(self):
        self.create_target()
        form = self.form('/nutrition-targets/fixture-target/edit', name='My unsaved bounds')
        self.targets.update(self.model(name='Concurrent'), acting_owner_id='alice', expected_revision=1)
        status, _, body = self.request('POST', '/nutrition-targets/fixture-target/edit', form=form)
        self.assertEqual(status, 409, body)
        fields = ingredient_ui.FormInputs(body).values
        self.assertEqual(fields['revision'], '1')
        self.assertEqual(fields['form_token'], form['form_token'])
        self.assertIn('My unsaved bounds', body)
        self.assertEqual(self.targets.get('fixture-target', acting_owner_id='alice').targets.name, 'Concurrent')

    def test_action_identity_and_period_bound_tokens_cannot_be_moved(self):
        self.create_target()
        self.create_target(id='other')
        fields = self.form('/nutrition-targets/fixture-target/edit')
        self.assertEqual(self.request('POST', '/nutrition-targets/other/edit', form=fields)[0], 400)
        fields['original_period'] = 'daily'
        self.assertEqual(self.request('POST', '/nutrition-targets/fixture-target/edit', form=fields)[0], 400)
        self.assertEqual(self.request('POST', '/nutrition-targets/fixture-target/delete', form=fields)[0], 400)

    def test_delete_requires_confirmation_and_current_revision(self):
        self.create_target()
        form = self.fields('/nutrition-targets/fixture-target/delete')
        form['confirmed'] = ''
        self.assertEqual(self.request('POST', '/nutrition-targets/fixture-target/delete', form=form)[0], 400)
        form['confirmed'] = 'yes'
        self.targets.update(self.model(name='Changed'), acting_owner_id='alice', expected_revision=1)
        self.assertEqual(self.request('POST', '/nutrition-targets/fixture-target/delete', form=form)[0], 409)
        form = self.fields('/nutrition-targets/fixture-target/delete')
        form['confirmed'] = 'yes'
        self.assertEqual(self.request('POST', '/nutrition-targets/fixture-target/delete', form=form)[0], 303)
        self.assertIsNone(self.targets.get('fixture-target', acting_owner_id='alice'))

    def test_browser_owner_fields_cannot_override_server_actor(self):
        form = self.form(owner_id='bob')
        self.assertEqual(self.request('POST', '/nutrition-targets', form=form)[0], 303)
        self.assertEqual(self.targets.list_owned(acting_owner_id='bob'), ())
        self.create_target(id='bob-private', owner_id='bob', name='Bob private bounds')
        for path in ('/nutrition-targets/bob-private/edit', '/nutrition-targets/bob-private/delete', '/nutrition-targets/missing/edit'):
            self.assertEqual(self.request('GET', path)[0], 404)
        self.assertNotIn('Bob private bounds', self.request('GET', '/nutrition-targets')[2])

    def test_comparison_requires_explicit_selection_and_is_readonly(self):
        self.plan()
        self.accept()
        self.create_target()
        original = self.path.read_bytes()
        status, _, body = self.request('GET', '/meal-plans/fixture-plan/targets')
        self.assertEqual(status, 200, body)
        self.assertIn('No targets selected', body)
        self.assertNotIn('Within bounds', body)
        status, _, body = self.request('GET', '/meal-plans/fixture-plan/targets', query={
            'target_set_id': 'fixture-target', 'owner_id': 'bob', 'as_of': '2099-01-01', 'servings': '999'})
        self.assertEqual(status, 200, body)
        self.assertIn('540', body)
        self.assertIn('Within bounds', body)
        self.assertIn('target revision 1', body)
        self.assertNotIn('2099-01-01', body)
        self.assertEqual(self.path.read_bytes(), original)

    def test_daily_comparison_labels_unscheduled_days_and_missing_data(self):
        self.plan()
        self.accept()
        self.create_target(period='daily', targets=(NutrientTarget('energy_kcal', 200, 300), NutrientTarget('fat_g', upper=1)))
        status, _, body = self.request('GET', '/meal-plans/fixture-plan/targets', query={'target_set_id': 'fixture-target'})
        self.assertEqual(status, 200, body)
        for text in ('Monday', 'Sunday', 'Below minimum', 'Above maximum', 'No scheduled food', 'Incomplete data', 'No target', 'Not assigned'):
            self.assertIn(text, body)

    def test_foreign_plan_or_targets_and_missing_records_are_404(self):
        self.plan()
        self.create_target(owner_id='bob')
        self.assertEqual(self.request('GET', '/meal-plans/fixture-plan/targets', query={'target_set_id': 'fixture-target'})[0], 404)
        self.assertEqual(self.request('GET', '/meal-plans/missing/targets')[0], 404)
        recipe_ui.RecipeUITests.reload_actor(self, 'bob')
        self.assertEqual(self.request('GET', '/meal-plans/fixture-plan/targets')[0], 404)

    def test_set_names_are_escaped(self):
        self.create_target(name='<script>private</script>')
        body = self.request('GET', '/nutrition-targets')[2]
        self.assertIn('&lt;script&gt;private&lt;/script&gt;', body)
        self.assertNotIn('<script>private</script>', body)

    def test_sql_constraints_reject_invalid_exact_bounds_and_foreign_keys(self):
        self.create_target()
        for identity, nutrient, lower_n, lower_d, upper_n, upper_d in (
                ('fixture-target', 'fat_g', None, None, None, None),
                ('fixture-target', 'fat_g', 1, 0, None, None),
                ('fixture-target', 'fat_g', -1, 1, None, None),
                ('fixture-target', 'fat_g', None, 1, 1, 1),
                ('fixture-target', 'unsupported', 1, 1, None, None),
                ('missing', 'fat_g', 1, 1, None, None)):
            with self.assertRaises(sqlite3.IntegrityError):
                with self.db.connection() as conn:
                    conn.execute('INSERT INTO nutrition_target_bounds VALUES (?, ?, ?, ?, ?, ?)',
                                 (identity, nutrient, lower_n, lower_d, upper_n, upper_d))

    def test_form_storage_overflow_keeps_input_without_rounding_or_writes(self):
        value = str(2**63)
        status, _, body = self.request('POST', '/nutrition-targets', form=self.form(
            energy_kcal_lower='', energy_kcal_upper=value))
        self.assertEqual(status, 400, body)
        self.assertIn(value, body)
        self.assertIn('no rounding was applied', body)
        self.assertEqual(self.targets.list_owned(acting_owner_id='alice'), ())

    def test_missing_or_unregistered_actor_is_readonly_setup(self):
        original = self.path.read_bytes()
        for actor in ('', 'not-registered'):
            recipe_ui.RecipeUITests.reload_actor(self, actor)
            status, _, body = self.request('GET', '/nutrition-targets')
            self.assertEqual(status, 503, body)
            self.assertIn('Nutrition targets need setup', body)
        self.assertEqual(self.path.read_bytes(), original)

    def test_version_six_upgrade_preserves_existing_records_and_rolls_back_failure(self):
        path = self.path.parent / 'upgrade-targets.db'
        manifest = migrations.MIGRATIONS
        with patch.object(migrations, 'MIGRATIONS', manifest[:6]):
            migrations.initialize_database(path)
        with sqlite3.connect(path) as conn:
            conn.execute("INSERT INTO categories VALUES (1, 'Preserved')")
            conn.execute("INSERT INTO recipe_owners (id, display_name) VALUES ('existing', 'Preserved owner')")
        broken = replace(manifest[6], statements=manifest[6].statements + ('INSERT INTO missing_table VALUES (1)',))
        with patch.object(migrations, 'MIGRATIONS', (*manifest[:6], broken)):
            with self.assertRaises(sqlite3.OperationalError):
                migrations.apply_migrations(path)
        with patch.object(migrations, 'MIGRATIONS', manifest[:6]):
            self.assertEqual(migrations.migration_status(path).version, 6)
        # Preserve this test's historical v6-to-v7 upgrade contract.
        with patch.object(migrations, 'MIGRATIONS', manifest[:7]):
            migrations.apply_migrations(path)
            self.assertEqual(migrations.migration_status(path).version, 7)
        with sqlite3.connect(path) as conn:
            self.assertEqual(conn.execute('SELECT * FROM categories').fetchall(), [(1, 'Preserved')])
            self.assertEqual(conn.execute('SELECT id FROM recipe_owners').fetchall(), [('existing',)])
            self.assertEqual(conn.execute('SELECT count(*) FROM nutrition_target_sets').fetchone()[0], 0)


class TargetSetupUITests(unittest.TestCase):
    setUp = regression.PantryRegressionTests.setUp
    request = regression.PantryRegressionTests.request

    def test_old_schema_requests_do_not_migrate_or_register(self):
        for version in (1, 6):
            if version == 6:
                with patch.object(migrations, 'MIGRATIONS', migrations.MIGRATIONS[:6]):
                    migrations.apply_migrations(self.path)
            original = self.path.read_bytes()
            for method, path in (('GET', '/nutrition-targets'), ('GET', '/nutrition-targets/new'),
                                 ('POST', '/nutrition-targets'), ('GET', '/nutrition-targets/missing/edit'),
                                 ('POST', '/nutrition-targets/missing/edit'), ('GET', '/nutrition-targets/missing/delete'),
                                 ('POST', '/nutrition-targets/missing/delete'), ('GET', '/meal-plans/missing/targets')):
                status, _, body = self.request(method, path)
                self.assertEqual(status, 503, body)
                self.assertIn('Nutrition targets need setup', body)
            self.assertEqual(self.path.read_bytes(), original)
