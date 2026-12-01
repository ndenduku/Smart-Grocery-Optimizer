"""Prediction, hard-filter boundaries, feedback validation and read-only HTTP workflows."""
from dataclasses import replace
from html.parser import HTMLParser
import json
import unittest
from unittest.mock import patch

from recommendation_evaluation import run_evaluation, synthetic_case
from recipe_library import load_library, source_fingerprint
from recipe_recommendations import (Choice, Preferences, features, read_history,
                                     recommend, train, evaluate_history)
import test_recipe_ui as recipe_ui
import test_regression as regression
from test_ingredient_ui import FormInputs


class RecommendationModelTests(unittest.TestCase):
    def test_synthetic_evaluation_is_deterministic_and_can_underperform(self):
        result = run_evaluation()
        self.assertEqual(result,run_evaluation())
        first,second = [row['evaluation'] for row in result['cases']]
        self.assertLess(first['model_log_loss'],first['baseline_log_loss'])
        self.assertGreater(second['model_log_loss'],second['baseline_log_loss'])
        self.assertEqual(first['training_count'],25)
        self.assertEqual(first['heldout_count'],7)

    def test_heldout_labels_do_not_train_the_evaluated_model(self):
        sources,choices = synthetic_case()
        first = evaluate_history(sources,choices,Preferences())
        changed = choices[:25] + tuple(replace(c,choice=1-c.choice) for c in choices[25:])
        second = evaluate_history(sources,changed,Preferences())
        # Complementary labels complement binary cross entropy for the same
        # predictions; this identity would fail if holdout feedback trained it.
        self.assertAlmostEqual(first['model_log_loss'] + second['model_log_loss'],
            -sum(__import__('math').log(p*(1-p)) for p in self._holdout_predictions(sources,choices))/7)

    def _holdout_predictions(self,sources,choices):
        from recipe_recommendations import predict
        weights = train([(features(sources[c.slug]),c.choice) for c in choices[:25]])
        return [predict(weights,features(sources[c.slug])) for c in choices[25:]]

    def test_cold_start_is_explicit_preference_baseline(self):
        sources,choices = synthetic_case()
        result = recommend(sources,(),Preferences(('chickpeas',)),sources)
        self.assertFalse(result['report']['learned'])
        self.assertFalse(result['report']['evaluation']['available'])
        self.assertTrue(all(int(row['source']['slug'].split('-')[1])%2 == 0 for row in result['rows']))

    def test_learning_has_minimum_class_support_and_excludes_rated_recipes(self):
        sources,choices = synthetic_case()
        result = recommend(sources,choices[:8],Preferences(),sources)
        self.assertTrue(result['report']['learned'])
        self.assertTrue({r['source']['slug'] for r in result['rows']}.isdisjoint(c.slug for c in choices[:8]))
        self.assertFalse(recommend(sources,choices[:7],Preferences(),sources)['report']['learned'])
        all_positive = tuple(replace(c,choice=1) for c in choices[:20])
        self.assertFalse(recommend(sources,all_positive,Preferences(),sources)['report']['learned'])

    def test_eligible_set_is_authoritative_even_with_extreme_preferences(self):
        sources,choices = synthetic_case()
        allowed = {'synthetic-09','synthetic-11'}
        result = recommend(sources,choices[:8],Preferences(('chickpeas',)),allowed)
        self.assertEqual({r['source']['slug'] for r in result['rows']},allowed)
        self.assertEqual(recommend(sources,choices[:8],Preferences(),())['rows'],[])

    def test_exhausting_discovery_keeps_liked_recipes_available(self):
        sources,choices = synthetic_case()
        rated = choices[:2]
        result = recommend(sources,rated,Preferences(),[c.slug for c in rated])
        self.assertEqual(result['rows'],[])
        self.assertEqual([r['source']['slug'] for r in result['liked']],['synthetic-00'])
        self.assertEqual(result['report']['positive'],1)

    def test_likes_recheck_current_eligibility_without_erasing_feedback(self):
        sources,choices = synthetic_case()
        result = recommend(sources,choices[:8],Preferences(),['synthetic-09'])
        self.assertEqual(result['liked'],[])
        self.assertEqual(result['report']['unavailable_liked_count'],4)
        restored = recommend(sources,choices[:8],Preferences(),sources)
        self.assertEqual(restored['report']['eligible_liked_count'],4)
        self.assertEqual(restored['report']['training_fingerprint'],result['report']['training_fingerprint'])

    def test_source_ids_are_not_features_and_training_is_reproducible(self):
        sources,choices = synthetic_case()
        original = sources['synthetic-00']
        changed = dict(original,slug='different',name={'en':'Different title'})
        self.assertEqual(features(original),features(changed))
        rows = [(features(sources[c.slug]),c.choice) for c in choices]
        self.assertEqual(train(rows),train(rows))
        self.assertEqual(len(train(rows)),263)

    def test_bounded_workload_and_invalid_labels_rejected(self):
        sources,choices = synthetic_case()
        for history in (choices[:1],tuple(replace(c,choice=1) for c in choices),choices*7):
            with self.assertRaises(ValueError):
                train([(features(sources[c.slug]),c.choice) for c in history])
        with self.assertRaises(ValueError):
            recommend(sources,(choices[0],choices[0]),Preferences(),sources)
        with self.assertRaises(ValueError):
            recommend(sources,(),Preferences(),sources,limit=13)

    def test_fingerprint_changes_when_feedback_changes(self):
        sources,choices = synthetic_case()
        first = recommend(sources,choices[:8],Preferences(),sources)['report']['training_fingerprint']
        second = recommend(sources,(replace(choices[0],choice=0),)+choices[1:8],Preferences(),sources)['report']['training_fingerprint']
        self.assertNotEqual(first,second)

    def test_feedback_validation_drops_stale_sources_and_rejects_malformed_data(self):
        bundle = load_library()
        source = bundle['recipes'][0]
        good = {'slug':source['slug'],'fingerprint':source_fingerprint(bundle,source),'choice':1}
        choices,dropped = read_history(json.dumps([good]),bundle)
        self.assertEqual((len(choices),dropped),(1,0))
        choices,dropped = read_history(json.dumps([dict(good,fingerprint='0'*64)]),bundle)
        self.assertEqual((choices,dropped),((),1))
        for value in ('invalid','{}',json.dumps([good,good]),json.dumps([dict(good,choice=True)]),
                      json.dumps([dict(good,choice=2)]),json.dumps([dict(good,extra='not allowed')]),json.dumps([good]*201)):
            with self.subTest(value=value[:60]),self.assertRaises(ValueError):
                read_history(value,bundle)


class FeedbackButtons(HTMLParser):
    def __init__(self,body):
        super().__init__(); self.values=[]; self.feed(body)

    def handle_starttag(self,tag,attrs):
        attrs = dict(attrs)
        if tag == 'button' and attrs.get('name') == 'feedback':
            self.values.append(attrs['value'])


class RecommendationHTTPTests(unittest.TestCase):
    setUp = recipe_ui.RecipeUITests.setUp
    request = recipe_ui.RecipeUITests.request
    reload_actor = recipe_ui.RecipeUITests.reload_actor

    def fields(self,**changes):
        status,_,body = self.request('GET','/recommendations')
        self.assertEqual(status,200,body)
        fields = FormInputs(body).values
        # The generic input parser also reads unchecked checkboxes. A browser
        # omits them; add avoid restrictions only when a test explicitly asks.
        fields.pop('avoid',None)
        fields.update(diet='',favorite_country='',favorite_category='',preferred_ingredients='')
        fields.update(changes)
        return fields

    def history(self,count=16):
        bundle = load_library()
        return json.dumps([{'slug':r['slug'],'fingerprint':source_fingerprint(bundle,r),'choice':i%2}
                          for i,r in enumerate(bundle['recipes'][:count])])

    def test_get_does_not_train_track_or_write(self):
        original = self.path.read_bytes()
        with patch('recipe_recommendations.train',side_effect=AssertionError('No training on GET')):
            status,_,body = self.request('GET','/recommendations')
        self.assertEqual(status,200,body)
        self.assertIn('Viewing this page does not record clicks or train',body)
        self.assertNotIn('id="recommendation-results"',body)
        self.assertEqual(self.path.read_bytes(),original)

    def test_cold_start_and_learning_report_are_readonly_and_offline(self):
        original = self.path.read_bytes()
        with patch('urllib.request.OpenerDirector.open',side_effect=AssertionError('No network')),patch(
                'subprocess.Popen',side_effect=AssertionError('No child processes')):
            status,_,body = self.request('POST','/recommendations',form=self.fields(preferred_ingredients='rice'))
            self.assertEqual(status,200,body)
            self.assertIn('Starting with your explicit preferences',body)
            self.assertIn('Contains preferred ingredient text: rice',body)
            status,_,body = self.request('POST','/recommendations',form=self.fields(history=self.history()))
        self.assertEqual(status,200,body)
        self.assertIn('Learning from your choices',body)
        self.assertIn('Choice log loss',body)
        self.assertIn('NDCG@5',body)
        self.assertIn('not an unbiased estimate',body)
        self.assertEqual(self.path.read_bytes(),original)

    def test_dietary_constraints_cannot_be_overridden_by_preference_or_model(self):
        fields = self.fields(diet='vegan',preferred_ingredients='eggs, cheese',history=self.history())
        fields['avoid'] = 'sesame'
        status,_,body = self.request('POST','/recommendations',form=fields)
        self.assertEqual(status,200,body)
        forbidden = {'gallo-pinto','pizza-margherita','hummus','miso-soup','shakshuka'}
        offered = {value.split('|')[0] for value in FeedbackButtons(body).values}
        self.assertTrue(offered.isdisjoint(forbidden))
        self.assertIn('needing review under your selected restrictions',body)

    def test_signed_like_stays_accessible_and_can_be_changed_to_not_for_me(self):
        status,_,body = self.request('POST','/recommendations',form=self.fields())
        self.assertEqual(status,200,body)
        feedback = FeedbackButtons(body).values[0]
        fields = FormInputs(body).values
        fields.pop('avoid',None)
        fields['feedback'] = feedback
        original = self.path.read_bytes()
        status,_,body = self.request('POST','/recommendations',form=fields)
        self.assertEqual(status,200,body)
        state = json.loads(FormInputs(body).values['history'])
        self.assertEqual(len(state),1)
        self.assertEqual(state[0]['slug'],feedback.split('|')[0])
        self.assertEqual(state[0]['choice'],1)
        slug = feedback.split('|')[0]
        self.assertIn(f'data-liked-recipe="{slug}"',body)
        self.assertNotIn(f'data-new-recipe="{slug}"',body)
        self.assertIn('Recipes you liked (1)',body)
        self.assertIn(f'href="/recipe-library/{slug}"',body)
        fields = FormInputs(body).values
        fields.pop('avoid',None)
        fields['feedback'] = next(v for v in FeedbackButtons(body).values if v.split('|')[0] == slug)
        status,_,body = self.request('POST','/recommendations',form=fields)
        self.assertEqual(status,200,body)
        self.assertNotIn(f'data-liked-recipe="{slug}"',body)
        self.assertEqual(json.loads(FormInputs(body).values['history'])[0]['choice'],0)
        self.assertEqual(self.path.read_bytes(),original)

    def test_liked_recipe_hidden_by_new_restrictions_returns_when_they_change(self):
        bundle = load_library()
        source = next(r for r in bundle['recipes'] if r['slug']=='pizza-margherita')
        history = json.dumps([{'slug':source['slug'],'fingerprint':source_fingerprint(bundle,source),'choice':1}])
        status,_,body = self.request('POST','/recommendations',form=self.fields(history=history,diet='vegan'))
        self.assertEqual(status,200,body)
        self.assertNotIn('data-liked-recipe="pizza-margherita"',body)
        self.assertIn('1 liked recipe(s) do not currently pass',body)
        self.assertEqual(len(json.loads(FormInputs(body).values['history'])),1)
        status,_,body = self.request('POST','/recommendations',form=self.fields(history=history))
        self.assertEqual(status,200,body)
        self.assertIn('data-liked-recipe="pizza-margherita"',body)

    def test_exhausted_filtered_history_keeps_positive_choices_linked(self):
        from recipe_browsing import source_screen,restriction_status
        bundle = load_library()
        eligible = [r for r in bundle['recipes'] if restriction_status(source_screen(bundle,r),('vegan',))=='matches']
        history = json.dumps([{'slug':r['slug'],'fingerprint':source_fingerprint(bundle,r),'choice':1} for r in eligible])
        status,_,body = self.request('POST','/recommendations',form=self.fields(history=history,diet='vegan'))
        self.assertEqual(status,200,body)
        self.assertIn('No new, unrated recipes',body)
        self.assertEqual(body.count('data-liked-recipe='),len(eligible))
        self.assertNotIn('data-new-recipe=',body)

    def test_restricted_recommendations_include_newly_assessed_sources(self):
        from recipe_browsing import load_dietary_reviews
        editorial={r['slug'] for r in load_dietary_reviews()['reviews'] if r['method']=='editorial'}
        status,_,body=self.request('POST','/recommendations',form=self.fields(diet='vegan',history=self.history()))
        self.assertEqual(status,200,body)
        offered={v.split('|')[0] for v in FeedbackButtons(body).values}
        self.assertTrue(offered-editorial)
        self.assertIn('All 501 source recipes have ingredient assessments',body)
        self.assertIn('exact-ingredient-screen-v1',body)

    def test_unknown_diet_and_bad_inputs_fail_without_training_or_results(self):
        for changes in ({'diet':'keto'},{'avoid':'unknown'},{'include_unknown':'yes'},
                        {'history':'bad'},{'form_token':'forged'},{'feedback':'forged'},
                        {'favorite_country':'XX'},{'favorite_category':'not-real'},
                        {'preferred_ingredients':'x'*241}):
            with self.subTest(changes=changes),patch('recipe_recommendations.train',side_effect=AssertionError('No training')):
                status,_,body = self.request('POST','/recommendations',form=self.fields(**changes))
                self.assertEqual(status,400,body)
                self.assertNotIn('id="recommendation-results"',body)

    def test_foreign_owner_or_restart_invalidates_feedback_form(self):
        fields = self.fields()
        self.reload_actor('bob')
        self.assertEqual(self.request('POST','/recommendations',form=fields)[0],400)

    def test_stale_history_is_disclosed_and_not_used_for_training(self):
        history = json.loads(self.history(1)); history[0]['fingerprint']='0'*64
        status,_,body = self.request('POST','/recommendations',form=self.fields(history=json.dumps(history)))
        self.assertEqual(status,200,body)
        self.assertIn('1 old feedback record(s) were ignored',body)
        self.assertEqual(json.loads(FormInputs(body).values['history']),[])

    def test_busy_fit_returns_429_instead_of_starting_more_work(self):
        from threading import Lock
        lock = Lock(); lock.acquire()
        with patch('recommendation_routes.Lock',return_value=lock):
            self.reload_actor('alice')
        with patch('recommendation_routes.recommend',side_effect=AssertionError('No second fit')):
            status,_,body = self.request('POST','/recommendations',form=self.fields(history=self.history()))
        self.assertEqual(status,429,body)
        self.assertIn('Another recommendation request is running',body)

    def test_free_text_is_escaped_and_storage_scope_is_profile_specific(self):
        status,_,body = self.request('POST','/recommendations',form=self.fields(preferred_ingredients='<script>bad()</script>'))
        self.assertEqual(status,200,body)
        self.assertNotIn('<script>bad()</script>',body)
        self.assertIn('&lt;script&gt;',body)
        import re
        first = re.search(r'data-storage-scope="([^"]+)"',body).group(1)
        self.reload_actor('bob')
        second = re.search(r'data-storage-scope="([^"]+)"',self.request('GET','/recommendations')[2]).group(1)
        self.assertNotEqual(first,second)


class LegacyRecommendationTests(unittest.TestCase):
    setUp = regression.PantryRegressionTests.setUp
    request = regression.PantryRegressionTests.request

    def test_no_automatic_setup_or_migration(self):
        original = self.path.read_bytes()
        for method in ('GET','POST'):
            self.assertEqual(self.request(method,'/recommendations')[0],503)
        self.assertEqual(self.path.read_bytes(),original)
