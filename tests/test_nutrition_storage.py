"""Nutrition persistence and web workflows using workspace-only disposable data."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from fractions import Fraction
import sqlite3
import unittest
from unittest.mock import patch

import migrations
from ingredients import IngredientRepository, MissingRecordError
from nutrition import NutrientValues, NutritionObservation
from nutrition_repository import NutritionRepository, StaleNutritionReviewError
from nutrition_service import RecipeNutritionService
from quantities import Quantity
import test_recipe_ui as recipe_ui
import test_ingredient_ui as ingredient_ui
import test_regression as regression


NOW = datetime(2026, 11, 25, 12, tzinfo=timezone.utc)


class NutritionStorageTests(unittest.TestCase):
    request = regression.PantryRegressionTests.request
    token = recipe_ui.RecipeUITests.token
    recipe_form = recipe_ui.RecipeUITests.recipe_form
    create_recipe = recipe_ui.RecipeUITests.create_recipe

    def setUp(self):
        recipe_ui.RecipeUITests.setUp(self)
        self.now = NOW
        self.web['app'].state.clock = lambda: self.now
        self.nutrition = NutritionRepository(self.db.connection, clock=lambda: self.now)

    def observation(self, **changes):
        return replace(NutritionObservation(
            'fixture-source', Quantity.from_amount(self.ingredient.id, 100, 'g'), 'dry',
            NutrientValues(120, Fraction(1, 3), 0, None, 1), 'Synthetic fixture',
            'fixture:source', 'Synthetic test values, not factual food data',
            NOW - timedelta(days=1), NOW - timedelta(hours=1), 'fixture-v1'), **changes)

    def accept(self, observation=None):
        observation = observation or self.observation()
        self.nutrition.append_observation(observation)
        return self.nutrition.review(self.nutrition.snapshot(self.ingredient.id), observation.id,
                                     review_note='Explicit fixture selection')

    def page_fields(self):
        status, _, body = self.request('GET', f'/nutrition/ingredients/{self.ingredient.id}')
        self.assertEqual(status, 200, body)
        return ingredient_ui.FormInputs(body).values

    def test_fraction_unknown_and_zero_roundtrip_without_auto_selection(self):
        observation = self.observation()
        stored = self.nutrition.append_observation(observation)
        self.assertEqual(stored.observation, observation)
        self.assertEqual(self.nutrition.history(self.ingredient.id), (stored,))
        self.assertEqual(stored.stored_at, NOW)
        self.assertEqual(self.nutrition.select(self.ingredient.id, as_of=NOW).state, 'unreviewed')

    def test_review_is_explicit_and_retains_audit_details(self):
        selected = self.accept()
        self.assertEqual(selected.usable_observation, self.observation())
        self.assertEqual(selected.revision, 1)
        self.assertEqual(selected.review_note, 'Explicit fixture selection')
        self.assertEqual(selected.reviewed_at, NOW)

    def test_new_evidence_does_not_override_selection(self):
        selected = self.accept()
        self.nutrition.append_observation(self.observation(id='newer', nutrients=NutrientValues(999)))
        self.assertEqual(self.nutrition.select(self.ingredient.id, as_of=NOW), selected)

    def test_stale_review_is_rejected(self):
        snapshot = self.nutrition.snapshot(self.ingredient.id)
        self.accept()
        with self.assertRaises(StaleNutritionReviewError):
            self.nutrition.review(snapshot, 'fixture-source', review_note='Stale')

    def test_changed_ingredient_invalidates_selection_and_open_review(self):
        self.accept()
        snapshot = self.nutrition.snapshot(self.ingredient.id)
        with self.db.connection() as conn:
            conn.execute('UPDATE ingredients SET preparation_state = ? WHERE id = ?', ('cooked', self.ingredient.id))
        self.assertEqual(self.nutrition.select(self.ingredient.id, as_of=NOW).state, 'ingredient_changed')
        with self.assertRaises(StaleNutritionReviewError):
            self.nutrition.review(snapshot, 'fixture-source', review_note='Stale preparation')
        with self.assertRaises(ValueError):
            self.nutrition.review(self.nutrition.snapshot(self.ingredient.id), 'fixture-source', review_note='Wrong prep')

    def test_review_history_respects_cutoff_and_monotonic_clock(self):
        self.accept()
        self.assertEqual(self.nutrition.select(self.ingredient.id, as_of=NOW - timedelta(seconds=1)).state, 'unreviewed')
        self.now += timedelta(hours=1)
        self.nutrition.append_observation(self.observation(id='replacement'))
        self.nutrition.review(self.nutrition.snapshot(self.ingredient.id), 'replacement', review_note='Correction')
        self.assertEqual(self.nutrition.select(self.ingredient.id, as_of=NOW).record.observation.id, 'fixture-source')
        self.now = NOW
        with self.assertRaises(ValueError):
            self.nutrition.review(self.nutrition.snapshot(self.ingredient.id), 'fixture-source', review_note='Clock reversed')

    def test_future_or_late_stored_evidence_cannot_be_reviewed_early(self):
        self.nutrition.append_observation(self.observation(recorded_at=NOW + timedelta(hours=1)))
        with self.assertRaises(ValueError):
            self.nutrition.review(self.nutrition.snapshot(self.ingredient.id), 'fixture-source', review_note='Future')
        self.now = NOW + timedelta(hours=2)
        self.nutrition.append_observation(self.observation(id='late'))
        self.now = NOW
        with self.assertRaises(ValueError):
            self.nutrition.review(self.nutrition.snapshot(self.ingredient.id), 'late', review_note='Not yet stored')

    def test_wrong_ingredient_and_preparation_are_rejected(self):
        self.nutrition.append_observation(self.observation())
        other = IngredientRepository(self.db.connection).create_ingredient('Other', 'dry')
        with self.assertRaises(MissingRecordError):
            self.nutrition.review(self.nutrition.snapshot(other.id), 'fixture-source', review_note='Wrong identity')
        with self.assertRaises(ValueError):
            self.nutrition.append_observation(self.observation(id='wrong-prep', preparation_state='cooked'))

    def test_integer_capacity_validates_before_writing(self):
        for observation in (self.observation(nutrients=NutrientValues(2**63)),
                            self.observation(nutrients=NutrientValues(Fraction(1, 2**63))),
                            self.observation(basis=Quantity(self.ingredient.id, 'mass', 2**63))):
            with self.assertRaises(ValueError):
                self.nutrition.append_observation(observation)
        self.assertEqual(self.nutrition.history(self.ingredient.id), ())

    def test_immutable_records_reject_update_delete_and_replace(self):
        self.accept()
        for table in ('nutrition_observations', 'nutrition_mapping_reviews'):
            for sql in (f'DELETE FROM {table}', f'UPDATE {table} SET ingredient_id = ingredient_id',
                        f'INSERT OR REPLACE INTO {table} SELECT * FROM {table}'):
                with self.subTest(sql=sql), self.assertRaises(sqlite3.IntegrityError):
                    with self.db.connection() as conn:
                        conn.execute(sql)

    def test_recipe_preview_exact_partial_totals_and_private_access(self):
        recipe_id = self.create_recipe()
        self.accept()
        service = RecipeNutritionService(self.db.connection)
        result = service.preview(recipe_id, '1', acting_owner_id='alice', as_of=NOW)
        self.assertEqual(result.nutrition.summary.total.energy_kcal, 180)
        self.assertEqual(result.nutrition.summary.total.protein_g, Fraction(1, 2))
        self.assertEqual(result.nutrition.summary.total.carbohydrate_g, 0)
        self.assertIsNone(result.nutrition.summary.total.fat_g)
        self.assertEqual(result.nutrition.summary.known_subtotal.fat_g, 0)
        with self.assertRaises(MissingRecordError):
            service.preview(recipe_id, '1', acting_owner_id='bob', as_of=NOW)

    def test_dimension_conflict_keeps_totals_unknown(self):
        recipe_id = self.create_recipe()
        self.accept(self.observation(basis=Quantity.from_amount(self.ingredient.id, 100, 'ml')))
        result = RecipeNutritionService(self.db.connection).preview(recipe_id, acting_owner_id='alice', as_of=NOW)
        self.assertEqual(result.nutrition.summary.contributions[0].state, 'incompatible_dimension')
        self.assertIsNone(result.nutrition.summary.total.energy_kcal)

    def test_shared_reads_require_active_transaction(self):
        with self.db.connection() as conn:
            with self.assertRaises(ValueError):
                self.nutrition.history(self.ingredient.id, connection=conn)
            with self.assertRaises(ValueError):
                self.repository.get('missing', acting_owner_id='alice', connection=conn)

    def test_web_entry_review_and_recipe_preview(self):
        recipe_id = self.create_recipe()
        fields = self.page_fields()
        path = f'/nutrition/ingredients/{self.ingredient.id}'
        form = dict(form_token=fields['form_token'], amount='100', unit='g', preparation_state='dry',
                    energy_kcal='120', carbohydrate_g='0', source='Synthetic fixture',
                    source_reference='fixture:ui', mapping_note='Reviewed fixture',
                    observed_at=(NOW - timedelta(days=1)).isoformat(), confirmed='yes')
        status, _, body = self.request('POST', path + '/observations', form=form)
        self.assertEqual(status, 303, body)
        observation = self.nutrition.history(self.ingredient.id)[0].observation
        self.assertIsNone(observation.nutrients.protein_g)
        self.assertEqual(observation.nutrients.carbohydrate_g, 0)
        self.assertEqual(self.nutrition.select(self.ingredient.id, as_of=NOW).state, 'unreviewed')
        fields = self.page_fields()
        review = {key: fields[key] for key in ('review_token', 'review_scope')}
        review.update(observation_id=observation.id, review_note='Reviewed source', confirmed='yes')
        status, _, body = self.request('POST', path + '/review', form=review)
        self.assertEqual(status, 303, body)
        self.assertEqual(self.request('POST', path + '/review', form=review)[0], 409)
        status, _, body = self.request('GET', f'/recipes/{recipe_id}/nutrition', query={'servings': '1'})
        self.assertEqual(status, 200, body)
        self.assertIn('180', body)
        self.assertIn('Unknown', body)
        self.assertIn('fixture:ui', body)

    def test_web_invalid_signature_confirmation_and_number_do_not_write(self):
        path = f'/nutrition/ingredients/{self.ingredient.id}/observations'
        token = self.page_fields()['form_token']
        for changes in ({'form_token': 'forged'}, {'confirmed': ''}, {'energy_kcal': '-1'},
                        {'energy_kcal': 'NaN'}, {'observed_at': '2026-11-25T10:00:00'}):
            form = dict(form_token=token, amount='100', unit='g', preparation_state='dry',
                        energy_kcal='120', source='Fixture', source_reference='fixture:test',
                        mapping_note='Fixture', observed_at=NOW.isoformat(), confirmed='yes')
            form.update(changes)
            self.assertEqual(self.request('POST', path, form=form)[0], 400)
        self.assertEqual(self.nutrition.history(self.ingredient.id), ())

    def test_schema_five_upgrade_preserves_existing_rows(self):
        # A separate disposable fixture verifies upgrade from the previous release.
        path = self.path.parent / 'upgrade.db'
        with patch.object(migrations, 'MIGRATIONS', migrations.MIGRATIONS[:5]):
            migrations.initialize_database(path)
        with sqlite3.connect(path) as conn:
            conn.execute("INSERT INTO categories VALUES (1, 'Preserved')")
        # This test owns the historical v5-to-v6 upgrade contract.
        with patch.object(migrations, 'MIGRATIONS', migrations.MIGRATIONS[:6]):
            migrations.apply_migrations(path)
            self.assertEqual(migrations.migration_status(path).version, 6)
        with sqlite3.connect(path) as conn:
            self.assertEqual(conn.execute('SELECT * FROM categories').fetchall(), [(1, 'Preserved')])
            self.assertEqual(conn.execute('SELECT count(*) FROM nutrition_observations').fetchone()[0], 0)

    def test_failed_version_six_upgrade_rolls_back_schema_and_history(self):
        path = self.path.parent / 'rollback.db'
        manifest = migrations.MIGRATIONS
        with patch.object(migrations, 'MIGRATIONS', manifest[:5]):
            migrations.initialize_database(path)
        broken = replace(manifest[5], statements=manifest[5].statements + ('INSERT INTO missing_table VALUES (1)',))
        with patch.object(migrations, 'MIGRATIONS', (*manifest[:5], broken)):
            with self.assertRaises(sqlite3.OperationalError):
                migrations.apply_migrations(path)
        with patch.object(migrations, 'MIGRATIONS', manifest[:5]):
            self.assertEqual(migrations.migration_status(path).version, 5)

    def test_recipe_preview_uses_one_snapshot_during_concurrent_review(self):
        recipe_id = self.create_recipe()
        self.accept()
        self.nutrition.append_observation(self.observation(id='replacement', nutrients=NutrientValues(999)))
        with self.db.connection() as conn:
            conn.execute('PRAGMA journal_mode = WAL').fetchone()
        original_get = self.repository.__class__.get

        def concurrent_get(repository, *args, **kwargs):
            stored = original_get(repository, *args, **kwargs)
            self.nutrition.review(self.nutrition.snapshot(self.ingredient.id), 'replacement', review_note='Concurrent correction')
            return stored

        with patch.object(self.repository.__class__, 'get', concurrent_get):
            result = RecipeNutritionService(self.db.connection).preview(recipe_id, acting_owner_id='alice', as_of=NOW)
        self.assertEqual(result.nutrition.summary.total.energy_kcal, 360)
        self.assertEqual(self.nutrition.select(self.ingredient.id, as_of=NOW).record.observation.id, 'replacement')

    def test_web_recipe_access_and_fractional_servings_are_readonly(self):
        recipe_id = self.create_recipe()
        self.accept()
        original = self.path.read_bytes()
        status, _, body = self.request('GET', f'/recipes/{recipe_id}/nutrition', query={'servings': '1/3'})
        self.assertEqual(status, 200, body)
        self.assertIn('1/3', body)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.request('GET', f'/recipes/{recipe_id}/nutrition', query={'servings': '0'})[0], 400)
        recipe_ui.RecipeUITests.reload_actor(self, 'bob')
        self.web['app'].state.clock = lambda: NOW
        self.assertEqual(self.request('GET', f'/recipes/{recipe_id}/nutrition')[0], 404)
        self.assertEqual(self.request('GET', '/recipes/missing/nutrition')[0], 404)

    def test_review_scope_signature_cannot_be_tampered_or_moved(self):
        self.nutrition.append_observation(self.observation())
        fields = self.page_fields()
        form = dict(review_token=fields['review_token'], review_scope=fields['review_scope'],
                    observation_id='fixture-source', review_note='Attempt', confirmed='yes')
        other = IngredientRepository(self.db.connection).create_ingredient('Other', 'dry')
        self.assertEqual(self.request('POST', f'/nutrition/ingredients/{other.id}/review', form=form)[0], 400)
        form['review_scope'] = '{}'
        self.assertEqual(self.request('POST', f'/nutrition/ingredients/{self.ingredient.id}/review', form=form)[0], 400)
        self.assertEqual(self.nutrition.snapshot(self.ingredient.id).revision, 0)


class NutritionSetupTests(unittest.TestCase):
    setUp = regression.PantryRegressionTests.setUp
    request = regression.PantryRegressionTests.request

    def test_old_schema_requests_only_show_setup_without_mutation(self):
        original = self.path.read_bytes()
        for method, path in (('GET', '/nutrition'), ('GET', '/nutrition/ingredients/missing'),
                             ('POST', '/nutrition/ingredients/missing/observations'),
                             ('POST', '/nutrition/ingredients/missing/review'),
                             ('GET', '/recipes/missing/nutrition')):
            status, _, body = self.request(method, path)
            self.assertEqual(status, 503, body)
            self.assertIn('Nutrition needs setup', body)
        self.assertEqual(original, self.path.read_bytes())
