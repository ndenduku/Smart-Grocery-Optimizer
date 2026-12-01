"""Synthetic nutrition fixtures test arithmetic/coverage, not real dietary values."""
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal, localcontext
from fractions import Fraction
import unittest

from nutrition import (NUTRIENT_UNITS, NutrientValues, NutritionObservation,
                       calculate_recipe_nutrition, combine_nutrition, nutrition_for_quantity)
from quantities import Quantity
from recipes import RecipeIngredient
import test_recipes as recipe_models


AS_OF = datetime(2026, 11, 25, 12, tzinfo=timezone.utc)


class NutritionTests(unittest.TestCase):
    def setUp(self):
        # All numbers are deliberately synthetic and are never presented as food facts.
        self.values = NutrientValues(energy_kcal="120", protein_g="4", carbohydrate_g="20",
                                     fat_g="2", fiber_g="1")
        self.observation = NutritionObservation(
            "fixture-nutrition", Quantity.from_amount("rice", 100, "g"), "dry", self.values,
            "Synthetic fixture", "fixture:nutrition-1", "Explicit synthetic dry basis",
            AS_OF - timedelta(days=2), AS_OF - timedelta(days=1), "test-v1")

    def contribution(self, amount=250, *, unit="g", observation=None, state="dry"):
        return nutrition_for_quantity(Quantity.from_amount("rice", amount, unit),
                                      self.observation if observation is None else observation,
                                      preparation_state=state, as_of=AS_OF)

    def recipe_result(self, recipe=None, servings=4, *, observations=None, states=None):
        return calculate_recipe_nutrition(
            recipe or recipe_models.rice_recipe(), servings,
            observations={"rice": self.observation} if observations is None else observations,
            preparation_states={"rice": "dry"} if states is None else states, as_of=AS_OF)

    def test_exact_nutrient_inputs_and_explicit_units(self):
        values = NutrientValues("1.25", Decimal("0.125"), Fraction(1, 3), 0, None)
        self.assertEqual(values.energy_kcal, Fraction(5, 4))
        self.assertEqual(values.protein_g, Fraction(1, 8))
        self.assertEqual(values.carbohydrate_g, Fraction(1, 3))
        self.assertEqual(values.fat_g, 0)
        self.assertIsNone(values.fiber_g)
        self.assertEqual(NUTRIENT_UNITS["energy_kcal"], "kcal")
        self.assertEqual(NUTRIENT_UNITS["protein_g"], "g")

    def test_negative_nonfinite_float_and_boolean_values_are_rejected(self):
        for value in (-1, Fraction(-1, 3), "NaN", "Infinity", Decimal("-Infinity"),
                      "bad", True, 0.1, "1/3"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                NutrientValues(protein_g=value)

    def test_observation_requires_positive_basis_explicit_state_and_provenance(self):
        for changes in ({"basis": Quantity.from_amount("rice", 0, "g")}, {"basis": None},
                        {"preparation_state": "unspecified"}, {"preparation_state": "Unknown"},
                        {"source": ""}, {"source_reference": " "}, {"mapping_note": ""},
                        {"source_version": " "}, {"nutrients": None},
                        {"recorded_at": AS_OF - timedelta(days=3)},
                        {"observed_at": AS_OF.replace(tzinfo=None)}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(self.observation, **changes)

    def test_timestamps_normalize_offsets_and_profiles_remain_immutable(self):
        local = timezone(timedelta(hours=-5))
        observation = replace(self.observation, observed_at=self.observation.observed_at.astimezone(local))
        self.assertEqual(observation.observed_at.tzinfo, timezone.utc)
        with self.assertRaises(FrozenInstanceError):
            observation.source = "Changed"
        with self.assertRaises(FrozenInstanceError):
            self.values.protein_g = 10

    def test_quantity_basis_scales_all_reported_nutrients(self):
        contribution = self.contribution(250)
        self.assertEqual(contribution.state, "complete")
        self.assertEqual(contribution.values, NutrientValues(300, 10, 50, 5, Fraction(5, 2)))
        self.assertEqual(contribution.observation.source_reference, "fixture:nutrition-1")
        self.assertEqual(contribution.exact_ticks, 250000)

    def test_compatible_units_use_canonical_ticks(self):
        contribution = self.contribution("0.25", unit="kg")
        self.assertEqual(contribution.values.energy_kcal, 300)
        self.assertEqual(contribution.values.protein_g, 10)

    def test_volume_and_count_bases_are_explicitly_supported(self):
        for unit in ("ml", "each"):
            with self.subTest(unit=unit):
                observation = replace(self.observation, basis=Quantity.from_amount("rice", 2, unit))
                result = self.contribution(1, unit=unit, observation=observation)
                self.assertEqual(result.values.energy_kcal, 60)
                self.assertEqual(result.values.protein_g, 2)

    def test_mass_volume_and_count_mismatches_are_unknown_not_converted(self):
        for unit in ("ml", "each"):
            with self.subTest(unit=unit):
                result = self.contribution(100, unit=unit)
                self.assertEqual(result.state, "incompatible_dimension")
                self.assertEqual(result.values, NutrientValues())

    def test_preparation_state_must_be_known_and_match_exactly(self):
        for state, expected in ((None, "missing_preparation_state"), ("unspecified", "missing_preparation_state"),
                                ("", "missing_preparation_state"), ("cooked", "preparation_mismatch"),
                                ("Dry", "preparation_mismatch")):
            with self.subTest(state=state):
                result = self.contribution(state=state)
                self.assertEqual(result.state, expected)
                self.assertFalse(result.values.complete)

    def test_missing_observation_preserves_unknown_nutrients(self):
        result = nutrition_for_quantity(Quantity.from_amount("rice", 100, "g"), None,
                                         preparation_state="dry", as_of=AS_OF)
        self.assertEqual(result.state, "missing_observation")
        self.assertEqual(result.values, NutrientValues())
        summary = combine_nutrition((result,))
        self.assertEqual(summary.known_subtotal.energy_kcal, 0)
        self.assertIsNone(summary.total.energy_kcal)
        self.assertEqual(summary.missing_by_nutrient["energy_kcal"], ("rice",))

    def test_known_zero_and_missing_field_remain_distinct(self):
        observation = replace(self.observation, nutrients=replace(self.values, fat_g=0, fiber_g=None))
        result = self.contribution(100, observation=observation)
        self.assertEqual(result.state, "partial")
        self.assertEqual(result.values.fat_g, 0)
        self.assertIsNone(result.values.fiber_g)
        summary = combine_nutrition((result,))
        self.assertEqual(summary.total.fat_g, 0)
        self.assertIsNone(summary.total.fiber_g)

    def test_future_observation_or_recording_cannot_contribute(self):
        future = AS_OF + timedelta(hours=1)
        for changes in ({"observed_at": future, "recorded_at": future}, {"recorded_at": future}):
            with self.subTest(changes=changes):
                result = self.contribution(observation=replace(self.observation, **changes))
                self.assertEqual(result.state, "future_observation")
                self.assertEqual(result.values, NutrientValues())

    def test_wrong_canonical_identity_is_rejected_instead_of_substituted(self):
        observation = replace(self.observation, basis=Quantity.from_amount("beans", 100, "g"))
        with self.assertRaises(ValueError):
            self.contribution(observation=observation)

    def test_zero_quantity_requires_no_composition_guess(self):
        result = nutrition_for_quantity(Quantity.from_amount("rice", 0, "g"), None,
                                         preparation_state=None, as_of=AS_OF)
        self.assertEqual(result.state, "not_required")
        self.assertTrue(result.values.complete)
        self.assertEqual(result.values, NutrientValues(0, 0, 0, 0, 0))

    def test_base_recipe_total_and_per_serving_values(self):
        result = self.recipe_result()
        self.assertEqual(result.summary.total, NutrientValues(480, 16, 80, 8, 4))
        self.assertEqual(result.per_serving, self.values)
        self.assertTrue(result.summary.complete)
        self.assertEqual(result.requested_servings, 4)

    def test_requested_fractional_servings_scale_totals_without_changing_per_serving(self):
        result = self.recipe_result(servings=Fraction(3, 2))
        self.assertEqual(result.summary.total.energy_kcal, 180)
        self.assertEqual(result.summary.total.protein_g, 6)
        self.assertEqual(result.per_serving, self.values)

    def test_partial_field_does_not_hide_other_complete_totals(self):
        recipe = recipe_models.rice_recipe()
        recipe = replace(recipe, ingredients=recipe.ingredients + (
            RecipeIngredient(Quantity.from_amount("beans", 100, "g")),))
        beans = replace(self.observation, id="beans-fixture", basis=Quantity.from_amount("beans", 100, "g"),
                        nutrients=NutrientValues(50, None, 10, 0, 2))
        result = self.recipe_result(recipe, observations={"rice": self.observation, "beans": beans},
                                     states={"rice": "dry", "beans": "dry"})
        self.assertEqual(result.summary.total.energy_kcal, 530)
        self.assertIsNone(result.summary.total.protein_g)
        self.assertEqual(result.summary.known_subtotal.protein_g, 16)
        self.assertEqual(result.summary.missing_by_nutrient["protein_g"], ("beans",))
        self.assertEqual(result.per_serving.energy_kcal, Fraction(265, 2))
        self.assertIsNone(result.per_serving.protein_g)

    def test_missing_entire_ingredient_prevents_false_complete_totals(self):
        recipe = recipe_models.rice_recipe()
        recipe = replace(recipe, ingredients=recipe.ingredients + (
            RecipeIngredient(Quantity.from_amount("beans", 100, "g")),))
        result = self.recipe_result(recipe, states={"rice": "dry", "beans": "dry"})
        self.assertEqual(result.summary.known_subtotal.energy_kcal, 480)
        self.assertIsNone(result.summary.total.energy_kcal)
        self.assertFalse(result.summary.complete)

    def test_fractional_ticks_do_not_force_food_quantity_rounding(self):
        recipe = recipe_models.rice_recipe(servings=3, amount=1, unit="mg")
        result = self.recipe_result(recipe, servings=1)
        self.assertEqual(result.summary.contributions[0].exact_ticks, Fraction(1, 3))
        self.assertEqual(result.summary.total.energy_kcal, Fraction(1, 2500))

    def test_decimal_context_does_not_change_nutrition_results(self):
        expected = self.recipe_result(servings=Fraction(1, 3))
        with localcontext() as context:
            context.prec = 2
            actual = self.recipe_result(servings=Fraction(1, 3))
        self.assertEqual(actual, expected)

    def test_repeated_ingredient_lines_preserve_counts_and_deduplicate_missing_ids(self):
        recipe = recipe_models.rice_recipe()
        recipe = replace(recipe, ingredients=recipe.ingredients * 2)
        complete = self.recipe_result(recipe)
        self.assertEqual(complete.summary.total.energy_kcal, 960)
        missing = self.recipe_result(recipe, observations={})
        self.assertEqual(len(missing.summary.contributions), 2)
        self.assertEqual(missing.summary.missing_by_nutrient["energy_kcal"], ("rice",))

    def test_energy_is_not_derived_from_macros(self):
        observation = replace(self.observation, nutrients=replace(self.values, energy_kcal=None))
        result = self.recipe_result(observations={"rice": observation})
        self.assertIsNone(result.summary.total.energy_kcal)
        self.assertEqual(result.summary.total.protein_g, 16)

    def test_free_text_notes_do_not_override_canonical_preparation_context(self):
        recipe = recipe_models.rice_recipe()
        recipe = replace(recipe, ingredients=(replace(recipe.ingredients[0], note="Cook before serving"),))
        self.assertEqual(self.recipe_result(recipe).summary.total.energy_kcal, 480)
        self.assertFalse(self.recipe_result(recipe, states={}).summary.complete)

    def test_combining_recipe_contributions_preserves_missing_coverage(self):
        full = self.recipe_result()
        partial = self.recipe_result(observations={"rice": replace(
            self.observation, nutrients=replace(self.values, fiber_g=None))})
        result = combine_nutrition(full.summary.contributions + partial.summary.contributions)
        self.assertEqual(result.total.energy_kcal, 960)
        self.assertIsNone(result.total.fiber_g)
        self.assertEqual(result.known_subtotal.fiber_g, 4)
        with self.assertRaises(TypeError):
            result.missing_by_nutrient["fiber_g"] = ()

    def test_invalid_inputs_and_empty_aggregation_are_explicit(self):
        for servings in (0, -1, True, 1.5):
            with self.subTest(servings=servings), self.assertRaises(ValueError):
                self.recipe_result(servings=servings)
        with self.assertRaises(ValueError):
            nutrition_for_quantity(None, None, preparation_state="dry", as_of=AS_OF)
        with self.assertRaises(ValueError):
            nutrition_for_quantity(Quantity.from_amount("rice", 100, "g"), self.observation,
                                   preparation_state="dry", as_of=AS_OF.replace(tzinfo=None))
        with self.assertRaises(ValueError):
            combine_nutrition((None,))
        self.assertEqual(combine_nutrition(()).total, NutrientValues(0, 0, 0, 0, 0))


if __name__ == "__main__":
    unittest.main()
