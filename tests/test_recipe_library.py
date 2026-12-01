"""Offline source review through real forms; disposable databases only."""
from copy import deepcopy
from unittest.mock import patch
import unittest

from ingredients import IngredientRepository
from recipe_library import (PILOT_SLUGS, REFERENCE, blank_review, build_reviewed_recipe,
                            load_library, source_fingerprint, source_slug)
from test_ingredient_ui import FormInputs
import test_recipe_ui as recipe_ui
import test_regression as regression


class RecipeLibraryTests(unittest.TestCase):
    setUp = recipe_ui.RecipeUITests.setUp
    request = recipe_ui.RecipeUITests.request
    reload_actor = recipe_ui.RecipeUITests.reload_actor

    def source(self):
        bundle = load_library()
        return bundle, bundle['recipes'][0]

    def path_for(self, slug=None):
        return '/recipe-library/' + (slug or PILOT_SLUGS[0])

    def fields(self, slug=None):
        bundle = load_library()
        source = next(r for r in bundle['recipes'] if r['slug'] == (slug or PILOT_SLUGS[0]))
        status, _, body = self.request('GET', self.path_for(source['slug']))
        self.assertEqual(status, 200, body)
        form = [('action', 'preview'), ('form_token', FormInputs(body).values['form_token']),
                ('name', 'Synthetic reviewed source adaptation')]
        repo = IngredientRepository(self.db.connection)
        for index, line in enumerate(source['ingredients']):
            ingredient = repo.create_ingredient(f'Fixture source line {index}', 'explicit synthetic review')
            # Deliberately supplied fixture measurements, never an auto-conversion.
            form += [('ingredient_id', ingredient.id), ('amount', '100'), ('unit', 'g'),
                     ('review_note', 'Synthetic fixture: explicit reviewed identity, preparation and measured 100 g.')]
        return form

    def preview(self, fields=None, slug=None):
        return self.request('POST', self.path_for(slug), form=self.fields(slug) if fields is None else fields)

    def confirmation(self, fields=None):
        status, _, body = self.preview(fields)
        self.assertEqual(status, 200, body)
        # Read repeated hidden rows without collapsing them as a browser would.
        from html.parser import HTMLParser
        class Inputs(HTMLParser):
            def __init__(self):
                super().__init__(); self.fields = []
            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if tag == 'input' and 'name' in attrs and attrs.get('type') != 'checkbox':
                    self.fields.append((attrs['name'], attrs.get('value', '')))
        inputs = Inputs(); inputs.feed(body)
        return inputs.fields + [('confirmed', 'yes')]

    def test_bundle_is_501_attributed_candidates_with_macros_and_no_photos(self):
        bundle = load_library()
        self.assertEqual(len(bundle['recipes']), 501)
        self.assertEqual(tuple(r['slug'] for r in bundle['recipes'][:5]), PILOT_SLUGS)
        self.assertEqual(len(bundle['countries']), 127)
        self.assertEqual(bundle['license'], 'CC BY-SA 4.0')
        for row in bundle['recipes']:
            self.assertNotIn('photo', row)
            self.assertEqual(set(row['nutritionPerServing']), {'calories', 'protein', 'fat', 'carbs'})
            values = blank_review(row)
            self.assertTrue(all(line['ingredient_id'] == '' for line in values['lines']))
            for original, line in zip(row['ingredients'], values['lines']):
                if original['unit'] not in ('mg','g','kg','ml','l','each'):
                    self.assertEqual((line['amount'], line['unit']), ('',''))

    def test_browse_is_readonly_without_network_or_accepted_recipes(self):
        before = self.path.read_bytes()
        with patch('urllib.request.OpenerDirector.open', side_effect=AssertionError('No network')):
            for path in ('/recipe-library', *(self.path_for(slug) for slug in PILOT_SLUGS)):
                status, _, body = self.request('GET', path)
                self.assertEqual(status, 200, body)
                self.assertIn('source', body.lower())
        self.assertEqual(self.repository.list_visible(acting_owner_id='alice'), ())
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.request('GET', '/recipe-library/missing')[0], 404)

    def test_preview_is_readonly_and_incomplete_mappings_do_not_create(self):
        form = self.fields()
        before = self.path.read_bytes()
        self.assertEqual(self.preview(form)[0], 200)
        for key, value in (('amount','0'), ('amount','0.00001'), ('unit','tsp'),
                           ('ingredient_id','missing'), ('review_note',''), ('amount','NaN')):
            invalid = [(k, value if k==key else v) for k,v in form]
            self.assertEqual(self.preview(invalid)[0], 400, key)
        self.assertEqual(self.preview(form[:-1])[0], 400)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.repository.list_visible(acting_owner_id='alice'), ())

    def test_confirmed_save_is_private_attributed_and_replay_is_rejected(self):
        form = self.confirmation()
        status, headers, body = self.request('POST', self.path_for(), form=form + [('owner_id','bob'), ('visibility','public')])
        self.assertEqual(status, 303, body)
        path = headers[b'location'].decode()
        stored = self.repository.get(path.rsplit('/',1)[1], acting_owner_id='alice')
        self.assertEqual((stored.recipe.owner_id, stored.recipe.visibility), ('alice','private'))
        self.assertEqual(stored.recipe.provenance.reference, REFERENCE + PILOT_SLUGS[0])
        self.assertIn('proportional', stored.recipe.provenance.usage_note)
        self.assertIn('not imported nutrition', stored.recipe.provenance.usage_note)
        self.assertIn('reported macros', self.request('GET',path)[2])
        before = self.path.read_bytes()
        self.assertEqual(self.request('POST',self.path_for(),form=form)[0],400)
        self.assertEqual(self.path.read_bytes(),before)

    def test_confirmation_is_bound_to_exact_review_and_source(self):
        form = self.confirmation()
        before = self.path.read_bytes()
        for key,value in (('amount','200'),('review_note','Changed'),('name','Changed'),
                          ('form_token','corrupt'),('confirmed',''),('action','preview')):
            changed=[(k,value if k==key else v) for k,v in form]
            self.assertEqual(self.request('POST',self.path_for(),form=changed)[0],400,key)
        self.assertEqual(self.request('POST',self.path_for(PILOT_SLUGS[1]),form=form)[0],400)
        self.assertEqual(self.path.read_bytes(),before)

    def test_source_changes_invalidate_review(self):
        form=self.confirmation()
        updated=deepcopy(load_library()); updated['recipes'][0]['nutritionPerServing']['protein']+=1
        before=self.path.read_bytes()
        with patch.dict(self.web['create_recipe_library_router'].__globals__, {'load_library': lambda: updated}):
            self.assertEqual(self.request('POST',self.path_for(),form=form)[0],400)
        self.assertEqual(self.path.read_bytes(),before)

    def test_other_owner_or_app_restart_cannot_use_confirmation(self):
        form=self.confirmation()
        self.reload_actor('bob')
        before=self.path.read_bytes()
        self.assertEqual(self.request('POST',self.path_for(),form=form)[0],400)
        self.assertEqual(self.path.read_bytes(),before)

    def test_all_five_can_preview_with_explicit_complete_fixture_reviews(self):
        for slug in PILOT_SLUGS:
            status,_,body=self.preview(slug=slug)
            self.assertEqual(status,200,body)
            self.assertIn('source macros are not its verified nutrition',body)
        self.assertEqual(self.repository.list_visible(acting_owner_id='alice'),())

    def test_imported_recipe_scales_in_grocery_preview_without_source_macro_override(self):
        status,headers,body=self.request('POST',self.path_for(),form=self.confirmation())
        self.assertEqual(status,303,body)
        identity=headers[b'location'].decode().rsplit('/',1)[1]
        stored=self.repository.get(identity,acting_owner_id='alice')
        before=self.path.read_bytes()
        # Five independently reviewed 100g fixture ingredients, doubled servings.
        status,_,body=self.request('GET',f'/recipes/{identity}/preview',query={'servings':str(stored.recipe.base_servings*2)})
        self.assertEqual(status,200,body)
        self.assertIn('200 g',body)
        status,_,body=self.request('GET',f'/recipes/{identity}/nutrition')
        self.assertEqual(status,200,body)
        self.assertIn('Unknown',body)
        self.assertEqual(self.path.read_bytes(),before)

    def test_source_slug_only_accepts_known_references(self):
        self.assertEqual(source_slug(REFERENCE+PILOT_SLUGS[0]),PILOT_SLUGS[0])
        self.assertIsNone(source_slug('https://other.example/'))


class RecipeLibraryLegacyTests(unittest.TestCase):
    setUp=regression.PantryRegressionTests.setUp
    request=regression.PantryRegressionTests.request

    def test_setup_gate_does_not_migrate_or_write(self):
        before=self.path.read_bytes()
        for method,path in (('GET','/recipe-library'),('GET','/recipe-library/chapati-kenyan'),
                            ('POST','/recipe-library/chapati-kenyan')):
            self.assertEqual(self.request(method,path)[0],503)
        self.assertEqual(self.path.read_bytes(),before)
