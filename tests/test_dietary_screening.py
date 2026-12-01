"""Reproducible full-catalog evidence with conservative unknown handling."""
from copy import deepcopy
from dataclasses import replace
import json
import math
from pathlib import Path
import unittest

from dietary_screening import compile_screenings
from recipe_browsing import RULES,load_dietary_reviews,source_screen,restriction_status
from recipe_library import load_library,source_fingerprint
from recipe_recommendations import Choice,Preferences,features,recommend


class DietaryScreeningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory=Path(__file__).resolve().parents[1]/'data/unitools'
        cls.bundle=load_library()
        cls.rules=json.loads((directory/'ingredient_screening_rules.json').read_text())
        cls.editorial=json.loads((directory/'editorial_dietary_reviews.json').read_text())

    def single_source(self,name,note=''):
        source=deepcopy(self.bundle['recipes'][0])
        source.update(slug='fixture-source',diets=['vegan','gluten-free'])
        source['ingredients']=[{'id':'ambiguous-source-id','name':{'en':name},'note':{'en':note},
                               'quantity':1,'unit':'g','scaling':'linear'}]
        return dict(self.bundle,recipes=[source])

    def screen(self,name,note=''):
        bundle=self.single_source(name,note)
        evidence=compile_screenings(bundle,self.rules,dict(self.editorial,reviews=[]))
        return source_screen(bundle,bundle['recipes'][0],manifest=evidence)

    def test_full_artifact_is_reproducible_and_all_states_are_explicit(self):
        result=compile_screenings(self.bundle,self.rules,self.editorial)
        self.assertEqual(result,load_dietary_reviews())
        self.assertEqual(len(result['reviews']),501)
        for review in result['reviews']:
            states=[set(review[k]) for k in ('matches','excluded','uncertain')]
            self.assertEqual(set.union(*states),set(RULES))
            self.assertFalse(states[0]&states[1] or states[0]&states[2] or states[1]&states[2])

    def test_editorial_states_are_preserved_and_coverage_increases(self):
        result=compile_screenings(self.bundle,self.rules,self.editorial)
        by_slug={r['slug']:r for r in result['reviews']}
        for old in self.editorial['reviews']:
            for key in ('source_fingerprint','matches','excluded','uncertain','note'):
                self.assertEqual(by_slug[old['slug']][key],old[key])
        for rule in RULES:
            old=sum(rule in r['matches'] for r in self.editorial['reviews'])
            new=sum(rule in r['matches'] for r in result['reviews'])
            self.assertGreater(new,old)

    def test_unknown_name_does_not_inherit_publisher_labels_or_match_substrings(self):
        for name in ('Mystery sauce','Rice with mystery sauce','Chicken-free mystery sauce'):
            screen=self.screen(name)
            self.assertEqual(set(screen['states'].values()),{'needs_review'})

    def test_unknown_note_prevents_positive_match_but_retains_known_exclusion(self):
        screen=self.screen('Rice','or add cheese')
        self.assertEqual(screen['states']['vegan'],'needs_review')
        screen=self.screen('Eggs','or an unreviewed alternative')
        self.assertEqual(screen['states']['vegan'],'excluded')
        self.assertEqual(screen['states']['eggs'],'excluded')
        self.assertEqual(screen['states']['milk'],'needs_review')

    def test_known_preparation_does_not_remove_optional_ingredients(self):
        self.assertEqual(self.screen('Eggs','optional')['states']['vegan'],'excluded')
        self.assertEqual(self.screen('Chicken stock')['states']['vegan'],'excluded')
        self.assertEqual(self.screen('Chicken stock')['states']['gluten-free'],'needs_review')
        self.assertEqual(self.screen('Rice','rinsed')['states']['vegan'],'matches')

    def test_compounds_generic_oil_and_cheese_are_conservative(self):
        self.assertEqual(self.screen('Curry powder')['states']['vegan'],'needs_review')
        self.assertEqual(self.screen('Oil for frying')['states']['vegan'],'needs_review')
        self.assertEqual(self.screen('Mozzarella')['states']['vegetarian'],'needs_review')
        self.assertEqual(self.screen('Mozzarella')['states']['milk'],'excluded')
        self.assertEqual(self.screen('Vegetable oil')['states']['soy'],'needs_review')
        self.assertEqual(self.screen('Flour')['states']['gluten-free'],'needs_review')

    def test_publisher_vegan_conflicts_are_excluded_in_expanded_sources(self):
        sources={r['slug']:r for r in self.bundle['recipes']}
        for slug in ('samosa','jollof-rice','waakye','callaloo','gallo-pinto-nicaraguense','api-morado','bolani','koki-corn'):
            with self.subTest(slug=slug):
                self.assertIn('vegan',sources[slug]['diets'])
                self.assertEqual(source_screen(self.bundle,sources[slug])['states']['vegan'],'excluded')

    def test_changed_rules_snapshot_or_stale_editorial_evidence_rejected(self):
        with self.assertRaises(ValueError):
            compile_screenings(self.bundle,dict(self.rules,source_sha256='different'),self.editorial)
        editorial=deepcopy(self.editorial); editorial['reviews'][0]['source_fingerprint']='0'*64
        with self.assertRaises(ValueError):
            compile_screenings(self.bundle,self.rules,editorial)
        rules=deepcopy(self.rules); rules['groups'].append(rules['groups'][0])
        with self.assertRaises(ValueError):
            compile_screenings(self.bundle,rules,self.editorial)

    def test_new_source_matches_are_ranked_by_same_model(self):
        sources={r['slug']:r for r in self.bundle['recipes']}
        source=sources['chimichurri']
        self.assertNotIn(source['slug'],{r['slug'] for r in self.editorial['reviews']})
        self.assertEqual(restriction_status(source_screen(self.bundle,source),('vegan','eggs','milk')),'matches')
        history=tuple(Choice(r['slug'],source_fingerprint(self.bundle,r),i%2)
                      for i,r in enumerate(self.bundle['recipes'][:8]))
        result=recommend(sources,history,Preferences(),['chimichurri'])
        self.assertTrue(result['report']['learned'])
        self.assertEqual(result['rows'][0]['source']['slug'],'chimichurri')

    def test_model_can_score_every_source_without_fabricating_training_labels(self):
        sources={r['slug']:r for r in self.bundle['recipes']}
        for source in sources.values():
            self.assertTrue(all(math.isfinite(value) for value in features(source).values()))
        history=tuple(Choice(r['slug'],source_fingerprint(self.bundle,r),i%2)
                      for i,r in enumerate(self.bundle['recipes'][:8]))
        result=recommend(sources,history,Preferences(),sources)
        self.assertEqual(result['report']['feedback_count'],8)
        self.assertEqual(result['report']['eligible_unrated_count'],493)
