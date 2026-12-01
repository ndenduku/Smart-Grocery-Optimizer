"""Serving arithmetic and domain invariants, independent of databases and HTTP."""
from dataclasses import FrozenInstanceError, replace
from decimal import Decimal, localcontext
from fractions import Fraction
import unittest

from quantities import Quantity, missing_quantities, plan_purchase
from recipes import (Recipe, RecipeIngredient, RecipePrecisionError, RecipeProvenance,
                     RecipeSelection, combined_requirements, recipe_requirements, scale_recipe)


def rice_recipe(*, servings=4, amount=400, unit="g", ingredient="rice"):
    """A small authored fixture; the source attribution is test data, not a user."""
    return Recipe(
        id="rice-recipe", name="Rice bowl", owner_id="test-owner", base_servings=servings,
        ingredients=(RecipeIngredient(Quantity.from_amount(ingredient, amount, unit), "Dry weight"),),
        instructions=("Cook the rice.",),
        provenance=RecipeProvenance("custom", "Test author"),
    )


class RecipeModelTests(unittest.TestCase):
    def test_defaults_and_exact_yield(self):
        recipe = rice_recipe(servings="2.5")
        self.assertEqual(recipe.base_servings, Fraction(5, 2))
        self.assertEqual(recipe.visibility, "private")
        self.assertEqual(recipe.owner_id, "test-owner")

    def test_invalid_metadata_and_mutable_collections(self):
        recipe = rice_recipe()
        for changes in ({"id": " "}, {"name": ""}, {"owner_id": None},
                        {"ingredients": ()}, {"ingredients": list(recipe.ingredients)},
                        {"ingredients": (recipe.ingredients[0].quantity,)},
                        {"instructions": ()}, {"instructions": ["Cook"]},
                        {"instructions": (" ",)}, {"provenance": None},
                        {"visibility": "unlisted"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(recipe, **changes)

    def test_invalid_base_and_requested_servings(self):
        recipe = rice_recipe()
        for value in (0, -1, "NaN", "Infinity", "-Infinity", "bad", "", None, True, 1.5):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    replace(recipe, base_servings=value)
                with self.assertRaises(ValueError):
                    scale_recipe(recipe, value)

    def test_zero_or_invalid_ingredient_lines_are_rejected(self):
        for value in (Quantity.from_amount("rice", 0, "g"), None, "rice"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                RecipeIngredient(value)
        with self.assertRaises(ValueError):
            RecipeIngredient(Quantity.from_amount("rice", 1, "g"), note=None)

    def test_source_metadata_does_not_imply_public_visibility(self):
        source = RecipeProvenance("imported", "Test source", "test-source:recipe-1",
                                  "Test fixture; not permission verification")
        recipe = replace(rice_recipe(), provenance=source)
        self.assertEqual(recipe.visibility, "private")
        self.assertEqual(replace(recipe, visibility="public").visibility, "public")
        with self.assertRaises(ValueError):
            replace(rice_recipe(), visibility="public")

    def test_imported_provenance_requires_source_and_usage_context(self):
        for args in (("unknown", "Author"), ("custom", " "),
                     ("imported", "Author"), ("imported", "Author", "source"),
                     ("imported", "Author", "", "Usage")):
            with self.subTest(args=args), self.assertRaises(ValueError):
                RecipeProvenance(*args)

    def test_recipe_and_nested_values_are_immutable(self):
        recipe = rice_recipe()
        with self.assertRaises(FrozenInstanceError):
            recipe.name = "Changed"
        with self.assertRaises(FrozenInstanceError):
            recipe.ingredients[0].note = "Changed"

    def test_selection_requires_recipe(self):
        with self.assertRaises(ValueError):
            RecipeSelection(None, 1)
        with self.assertRaises(ValueError):
            combined_requirements([rice_recipe()])


class RecipeScalingTests(unittest.TestCase):
    def test_half_double_and_fractional_servings(self):
        recipe = rice_recipe()
        for servings, grams in ((2, 200), (8, 800), ("1.5", 150), (Decimal("0.5"), 50),
                                (Fraction(1, 2), 50)):
            with self.subTest(servings=servings):
                self.assertEqual(recipe_requirements(recipe, servings)["rice"].amount_in("g"), grams)
        self.assertEqual(recipe.ingredients[0].quantity.amount_in("g"), 400)

    def test_decimal_context_never_rounds_serving_calculations(self):
        with localcontext() as context:
            context.prec = 2
            recipe = rice_recipe(servings="2.5", amount="123456.789")
            self.assertEqual(recipe_requirements(recipe, "7.5")["rice"].ticks, 370370367)

    def test_scaled_lines_preserve_notes_and_fractional_ticks(self):
        recipe = rice_recipe(servings=3, amount=1, unit="mg")
        line = scale_recipe(recipe, 1)[0]
        self.assertEqual(line.exact_ticks, Fraction(1, 3))
        self.assertEqual((line.ingredient_id, line.dimension, line.note), ("rice", "mass", "Dry weight"))

    def test_sub_tick_total_raises_instead_of_rounding(self):
        recipe = rice_recipe(servings=3, amount=1, unit="mg")
        with self.assertRaises(RecipePrecisionError):
            recipe_requirements(recipe, 1)

    def test_fractional_ticks_combine_before_precision_check(self):
        recipe = rice_recipe(servings=3, amount=1, unit="mg")
        selection = RecipeSelection(recipe, 1)
        self.assertEqual(combined_requirements([selection, selection, selection])["rice"].ticks, 1)

    def test_repeated_lines_combine_before_precision_check(self):
        recipe = rice_recipe(servings=2, amount=1, unit="mg")
        recipe = replace(recipe, ingredients=recipe.ingredients * 2)
        self.assertEqual(recipe_requirements(recipe, 1)["rice"].ticks, 1)

    def test_different_ingredients_never_cancel_precision_errors(self):
        first = rice_recipe(servings=2, amount=1, unit="mg")
        second = rice_recipe(servings=2, amount=1, unit="mg", ingredient="beans")
        with self.assertRaises(RecipePrecisionError):
            combined_requirements([RecipeSelection(first, 1), RecipeSelection(second, 1)])

    def test_shared_ingredient_across_units_and_recipes(self):
        first = rice_recipe(servings=2, amount="0.4", unit="kg")
        second = replace(rice_recipe(servings=1, amount=350), id="other-rice-recipe")
        totals = combined_requirements([RecipeSelection(first, 1), RecipeSelection(second, 1)])
        self.assertEqual(totals["rice"].amount_in("g"), 550)
        self.assertEqual(combined_requirements([]), {})

    def test_incompatible_dimensions_require_explicit_resolution(self):
        mass = rice_recipe(amount=100, unit="g")
        volume = rice_recipe(amount=100, unit="ml")
        with self.assertRaises(ValueError):
            combined_requirements([RecipeSelection(mass, 4), RecipeSelection(volume, 4)])

    def test_servings_feed_pantry_and_package_calculations(self):
        recipe = rice_recipe(servings=2, amount=550)
        totals = recipe_requirements(recipe, 2)
        pantry = (Quantity.from_amount("rice", 300, "g"),)
        missing = missing_quantities(totals.values(), pantry)
        purchase = plan_purchase(missing["rice"], Quantity.from_amount("rice", 500, "g"))
        self.assertEqual(missing["rice"].amount_in("g"), 250)
        self.assertEqual(purchase.package_count, 1)
        self.assertEqual(purchase.surplus.amount_in("g"), 250)
        self.assertEqual(pantry[0].amount_in("g"), 300)

    def test_fractional_count_and_volume_servings(self):
        eggs = rice_recipe(servings=4, amount=2, unit="each", ingredient="eggs")
        milk = rice_recipe(servings=4, amount=1, unit="l", ingredient="milk")
        totals = combined_requirements([RecipeSelection(eggs, 1), RecipeSelection(milk, 1)])
        self.assertEqual(totals["eggs"].amount_in("each"), Fraction(1, 2))
        self.assertEqual(totals["milk"].amount_in("ml"), 250)


if __name__ == "__main__":
    unittest.main()
