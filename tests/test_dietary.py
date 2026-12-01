"""Synthetic, database-free ingredient-rule and manual-coverage checks."""
from dataclasses import FrozenInstanceError, replace
from fractions import Fraction
import unittest
from unittest.mock import patch

from dietary import (DietaryProfile, IngredientIdentitySnapshot, IngredientPreference,
                      RecipeIngredientReview, assess_recipe_ingredients)
from quantities import Quantity
from recipes import RecipeIngredient
import test_recipes as fixtures


class DietaryTests(unittest.TestCase):
    def setUp(self):
        guard = patch('sqlite3.connect', side_effect=AssertionError('Pure assessment must not open databases'))
        guard.start()
        self.addCleanup(guard.stop)
        self.recipe = fixtures.rice_recipe()
        self.catalog = {'rice': IngredientIdentitySnapshot('rice', 'Rice', 'dry')}
        self.profile = DietaryProfile('profile', 'assessing-owner', 'Explicit rules', ('other',),
                                      (IngredientPreference('rice', 'prefer'),))
        self.review = RecipeIngredientReview(self.recipe.id, 1, self.profile.owner_id,
            tuple(self.catalog.values()), True, 'Synthetic manual coverage review')

    def assess(self, *, recipe=None, revision=1, catalog=None, profile=None, review='default', servings=None):
        return assess_recipe_ingredients(recipe or self.recipe, recipe_revision=revision,
            catalog=self.catalog if catalog is None else catalog, profile=profile or self.profile,
            review=self.review if review == 'default' else review, servings=servings)

    def test_complete_review_reports_only_listed_id_scope(self):
        result = self.assess()
        self.assertEqual(result.hard_status, 'no_listed_exclusion')
        self.assertEqual(result.coverage_status, 'complete')
        self.assertEqual(result.matched_preferred_ids, ('rice',))
        self.assertEqual(result.coverage_reasons, ())
        self.assertEqual(result.requested_servings, 4)

    def test_direct_exclusion_wins_over_missing_review_and_descriptions(self):
        profile = replace(self.profile, excluded_ids=('rice',), preferences=())
        result = self.assess(profile=profile, review=None, catalog={})
        self.assertEqual(result.hard_status, 'excluded')
        self.assertEqual(result.matched_excluded_ids, ('rice',))
        self.assertEqual(result.coverage_status, 'unresolved')
        self.assertIn('missing_canonical_ingredient', result.coverage_reasons)

    def test_fractional_sub_tick_amounts_still_match_exclusions(self):
        recipe = fixtures.rice_recipe(servings=1, amount=1, unit='mg')
        profile = replace(self.profile, excluded_ids=('rice',), preferences=())
        result = self.assess(recipe=recipe, profile=profile, servings=Fraction(1, 1000000))
        self.assertEqual(result.requested_servings, Fraction(1, 1000000))
        self.assertEqual(result.hard_status, 'excluded')

    def test_missing_review_is_not_automatic_coverage(self):
        result = self.assess(review=None)
        self.assertEqual(result.hard_status, 'unresolved')
        self.assertEqual(result.coverage_reasons, ('missing_review',))
        self.assertEqual(result.matched_preferred_ids, ('rice',))

    def test_stale_recipe_revision_or_id_prevents_complete_coverage(self):
        for review in (replace(self.review, recipe_revision=2), replace(self.review, recipe_id='another')):
            result = self.assess(review=review)
            self.assertEqual(result.hard_status, 'unresolved')
            self.assertIn('stale_recipe_review', result.coverage_reasons)

    def test_review_belongs_to_assessing_owner_not_recipe_author(self):
        self.assertNotEqual(self.recipe.owner_id, self.profile.owner_id)
        self.assertEqual(self.assess().coverage_status, 'complete')
        result = self.assess(review=replace(self.review, reviewer_owner_id=self.recipe.owner_id))
        self.assertEqual(result.hard_status, 'unresolved')
        self.assertIn('review_owner_mismatch', result.coverage_reasons)

    def test_name_and_preparation_changes_require_review(self):
        for changes in ({'name': 'Renamed rice'}, {'preparation_state': 'cooked'}):
            result = self.assess(catalog={'rice': replace(self.catalog['rice'], **changes)})
            self.assertEqual(result.hard_status, 'unresolved')
            self.assertEqual(result.unresolved_ingredient_ids, ('rice',))
            self.assertIn('ingredient_description_changed', result.coverage_reasons)

    def test_missing_and_extra_reviewed_ids_do_not_establish_coverage(self):
        other = IngredientIdentitySnapshot('other', 'Other', 'raw')
        for ingredients in ((other,), (*self.review.ingredients, other)):
            result = self.assess(review=replace(self.review, ingredients=ingredients))
            self.assertEqual(result.hard_status, 'unresolved')
            self.assertIn('reviewed_ids_mismatch', result.coverage_reasons)

    def test_unresolved_components_keep_notes_and_ids(self):
        review = replace(self.review, reviewed_complete=False, unresolved_ids=('compound-component',),
                         unresolved_notes=('Compound label not reviewed',))
        result = self.assess(review=review)
        self.assertEqual(result.hard_status, 'unresolved')
        self.assertEqual(result.unresolved_notes, ('Compound label not reviewed',))
        self.assertEqual(result.unresolved_ingredient_ids, ('compound-component',))
        self.assertIn('unresolved_components', result.coverage_reasons)

    def test_empty_profile_is_not_configured_even_with_incomplete_coverage(self):
        result = self.assess(profile=DietaryProfile('empty', 'assessing-owner', 'Empty'), review=None)
        self.assertEqual(result.hard_status, 'not_configured')
        self.assertEqual(result.coverage_status, 'unresolved')
        self.assertEqual(result.matched_preferred_ids, ())

    def test_matching_uses_case_sensitive_ids_not_names_notes_or_preparation(self):
        for excluded in ('Rice', 'cooked-rice', 'rice-alias', 'grain-category'):
            profile = replace(self.profile, excluded_ids=(excluded,))
            recipe = replace(self.recipe, ingredients=(replace(self.recipe.ingredients[0], note=excluded),))
            self.assertEqual(self.assess(recipe=recipe, profile=profile).hard_status, 'no_listed_exclusion')
        same_name = IngredientIdentitySnapshot('rice-copy', 'Rice', 'dry')
        self.assertEqual(self.assess(catalog={**self.catalog, 'rice-copy': same_name},
            profile=replace(self.profile, excluded_ids=('rice-copy',))).hard_status, 'no_listed_exclusion')

    def test_soft_matches_are_unique_and_cannot_override_hard_match(self):
        recipe = replace(self.recipe, ingredients=(*self.recipe.ingredients, self.recipe.ingredients[0],
            RecipeIngredient(Quantity.from_amount('beans', 1, 'g')),
            RecipeIngredient(Quantity.from_amount('excluded-food', 1, 'g'))))
        profile = replace(self.profile, excluded_ids=('excluded-food',), preferences=(
            IngredientPreference('rice', 'prefer'), IngredientPreference('beans', 'avoid')))
        result = self.assess(recipe=recipe, profile=profile, review=None)
        self.assertEqual(result.hard_status, 'excluded')
        self.assertEqual(result.matched_preferred_ids, ('rice',))
        self.assertEqual(result.matched_avoided_ids, ('beans',))
        self.assertEqual(result.coverage_status, 'unresolved')

    def test_no_soft_match_in_unresolved_coverage_is_not_reported_complete(self):
        profile = replace(self.profile, preferences=(IngredientPreference('beans', 'prefer'),))
        result = self.assess(profile=profile, review=None)
        self.assertEqual(result.matched_preferred_ids, ())
        self.assertEqual(result.coverage_status, 'unresolved')

    def test_profiles_reject_mutable_duplicate_and_conflicting_choices(self):
        for changes in ({'excluded_ids': ['rice']}, {'excluded_ids': ('other', 'other')},
                        {'excluded_ids': ('',)}, {'preferences': list(self.profile.preferences)},
                        {'preferences': ('rice',)}, {'preferences': self.profile.preferences * 2},
                        {'preferences': (IngredientPreference('rice', 'prefer'), IngredientPreference('rice', 'avoid'))},
                        {'excluded_ids': ('rice',)}, {'owner_id': ''}, {'id': None}, {'name': ' '}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(self.profile, **changes)

    def test_preference_and_snapshot_require_explicit_valid_text(self):
        for choice in ('like', '', None, True):
            with self.assertRaises(ValueError):
                IngredientPreference('rice', choice)
        for changes in ({'ingredient_id': ''}, {'name': None}, {'preparation_state': ' '}):
            with self.assertRaises(ValueError):
                replace(self.catalog['rice'], **changes)

    def test_reviews_reject_ambiguous_or_mutable_declarations(self):
        for changes in ({'recipe_revision': True}, {'recipe_revision': 0}, {'recipe_revision': '1'},
                        {'reviewer_owner_id': ''}, {'review_note': ''}, {'ingredients': ()},
                        {'ingredients': list(self.review.ingredients)}, {'ingredients': ('rice',)},
                        {'ingredients': self.review.ingredients * 2}, {'reviewed_complete': 1},
                        {'reviewed_complete': False}, {'unresolved_notes': ('Unresolved',)},
                        {'unresolved_ids': ['unknown']}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(self.review, **changes)

    def test_assessment_rejects_invalid_inputs_and_catalog_key_mismatch(self):
        baseline = dict(recipe=self.recipe, recipe_revision=1, profile=self.profile, catalog=self.catalog, review=self.review)
        for changes in ({'recipe': None}, {'profile': None}, {'recipe_revision': True}, {'recipe_revision': -1},
                        {'catalog': []}, {'catalog': {'wrong-key': self.catalog['rice']}},
                        {'catalog': {'rice': 'Rice'}}, {'review': 'reviewed'}, {'servings': 0}, {'servings': 0.5}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                assess_recipe_ingredients(**(baseline | changes))

    def test_models_and_results_are_frozen_and_inputs_unchanged(self):
        original = repr(self.recipe), repr(self.profile), repr(self.review), repr(self.catalog)
        result = self.assess()
        self.assertEqual((repr(self.recipe), repr(self.profile), repr(self.review), repr(self.catalog)), original)
        for value, field, replacement in ((self.profile, 'excluded_ids', ()), (self.review, 'reviewed_complete', False),
                                         (self.catalog['rice'], 'name', 'Changed'), (result, 'hard_status', 'other')):
            with self.assertRaises(FrozenInstanceError):
                setattr(value, field, replacement)

    def test_results_are_deterministic_and_collections_have_stable_order(self):
        profile = replace(self.profile, excluded_ids=('z', 'a'), preferences=(
            IngredientPreference('zebra', 'avoid'), IngredientPreference('rice', 'prefer')))
        self.assertEqual(profile.excluded_ids, ('a', 'z'))
        self.assertEqual(tuple(item.ingredient_id for item in profile.preferences), ('rice', 'zebra'))
        self.assertEqual(self.assess(profile=profile), self.assess(profile=profile))
