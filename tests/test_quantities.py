"""Domain examples and boundary cases without any database or external data."""
from dataclasses import FrozenInstanceError
from decimal import Decimal, localcontext
from fractions import Fraction
import unittest

from quantities import Quantity, aggregate_quantities, missing_quantities, plan_purchase


class QuantityTests(unittest.TestCase):
    def test_supported_conversions(self):
        for amount, source, target, expected in (
            ("1.25", "kg", "g", 1250),
            ("250", "mg", "g", Fraction(1, 4)),
            ("1.5", "l", "ml", 1500),
            ("0.001", "ml", "l", Fraction(1, 1000000)),
            ("0.5", "each", "each", Fraction(1, 2)),
        ):
            with self.subTest(source=source, target=target):
                self.assertEqual(Quantity.from_amount("ingredient", amount, source)
                                 .amount_in(target), expected)

    def test_minimum_precision_and_zero(self):
        for amount, unit in (("1", "mg"), ("0.001", "ml"), ("0.001", "each")):
            with self.subTest(unit=unit):
                self.assertEqual(Quantity.from_amount("item", amount, unit).ticks, 1)
                self.assertEqual(Quantity.from_amount("item", 0, unit).ticks, 0)

    def test_rejects_invalid_amounts_without_rounding(self):
        for amount in ("bad", "NaN", "Infinity", "-Infinity", "-1", "0.0001",
                       True, 0.1, None):
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                Quantity.from_amount("rice", amount, "g")
        for unit in ("mg", "ml", "each"):
            with self.subTest(unit=unit), self.assertRaises(ValueError):
                Quantity.from_amount("item", "0.0001", unit)

    def test_decimal_precision_is_independent_of_context(self):
        # Low global precision must never silently change inventory arithmetic.
        with localcontext() as context:
            context.prec = 2
            quantity = Quantity.from_amount("rice", Decimal("123456789.123"), "g")
            self.assertEqual(quantity.ticks, 123456789123)
            self.assertEqual(quantity.amount_in("g"), Fraction(123456789123, 1000))

    def test_ambiguous_or_unsupported_units_fail(self):
        for unit in ("oz", "cup", "bag", "15 oz can", "ML", "", None):
            with self.subTest(unit=unit), self.assertRaises(ValueError):
                Quantity.from_amount("item", 1, unit)

    def test_cross_dimension_conversion_fails(self):
        for source, target in (("g", "ml"), ("each", "g"), ("ml", "each")):
            with self.subTest(source=source, target=target), self.assertRaises(ValueError):
                Quantity.from_amount("item", 1, source).amount_in(target)

    def test_direct_construction_validates_invariants(self):
        for ingredient, dimension, ticks in (
            ("", "mass", 1), (" ", "mass", 1), (None, "mass", 1),
            ("rice", "unknown", 1), ("rice", "mass", -1),
            ("rice", "mass", True), ("rice", "mass", 1.5),
        ):
            with self.subTest(values=(ingredient, dimension, ticks)), self.assertRaises(ValueError):
                Quantity(ingredient, dimension, ticks)

    def test_quantities_are_immutable(self):
        quantity = Quantity.from_amount("rice", 1, "kg")
        with self.assertRaises(FrozenInstanceError):
            quantity.ticks = 2


class GroceryCalculationTests(unittest.TestCase):
    def test_aggregate_compatible_units_and_distinct_ingredients(self):
        totals = aggregate_quantities([
            Quantity.from_amount("rice", "0.2", "kg"),
            Quantity.from_amount("rice", 350, "g"),
            Quantity.from_amount("beans", 100, "g"),
        ])
        self.assertEqual(totals["rice"].amount_in("g"), 550)
        self.assertEqual(totals["beans"].amount_in("g"), 100)
        self.assertEqual(aggregate_quantities([]), {})

    def test_aggregation_rejects_conflicting_dimensions(self):
        with self.assertRaises(ValueError):
            aggregate_quantities([Quantity.from_amount("flour", 100, "g"),
                                  Quantity.from_amount("flour", 100, "ml")])

    def test_shared_recipe_demand_consumes_pantry_only_once(self):
        requirements = [Quantity.from_amount("rice", 200, "g"),
                        Quantity.from_amount("rice", 350, "g")]
        pantry = [Quantity.from_amount("rice", 100, "g"),
                  Quantity.from_amount("rice", "0.2", "kg")]
        missing = missing_quantities(requirements, pantry)
        self.assertEqual(missing["rice"].amount_in("g"), 250)
        # Projection must not mutate the caller's inventory or demand.
        self.assertEqual(pantry[0].amount_in("g"), 100)
        self.assertEqual(requirements[0].amount_in("g"), 200)
        purchase = plan_purchase(missing["rice"], Quantity.from_amount("rice", 500, "g"))
        self.assertEqual(purchase.package_count, 1)
        self.assertEqual(purchase.purchased.amount_in("g"), 500)
        self.assertEqual(purchase.surplus.amount_in("g"), 250)

    def test_absent_sufficient_and_unrelated_inventory(self):
        needed = Quantity.from_amount("rice", 200, "g")
        self.assertEqual(missing_quantities([needed], []), {"rice": needed})
        for stock in (200, 300):
            with self.subTest(stock=stock):
                self.assertEqual(missing_quantities(
                    [needed], [Quantity.from_amount("rice", stock, "g")]), {})
        self.assertEqual(missing_quantities([], [needed]), {})
        self.assertEqual(missing_quantities(
            [needed], [Quantity.from_amount("beans", 500, "g")]), {"rice": needed})

    def test_pantry_dimension_mismatch_requires_resolution(self):
        with self.assertRaises(ValueError):
            missing_quantities([Quantity.from_amount("flour", 100, "g")],
                               [Quantity.from_amount("flour", 100, "ml")])

    def test_whole_package_rounding(self):
        package = Quantity.from_amount("rice", 500, "g")
        for required, count, surplus in ((0, 0, 0), (500, 1, 0), (501, 2, 499)):
            with self.subTest(required=required):
                purchase = plan_purchase(Quantity.from_amount("rice", required, "g"), package)
                self.assertEqual(purchase.package_count, count)
                self.assertEqual(purchase.surplus.amount_in("g"), surplus)
        # A tiny shortfall must still buy a whole package.
        self.assertEqual(plan_purchase(Quantity.from_amount("rice", 1, "mg"),
                                       package).package_count, 1)

    def test_invalid_package_definitions(self):
        required = Quantity.from_amount("rice", 100, "g")
        for package in (Quantity.from_amount("rice", 0, "g"),
                        Quantity.from_amount("beans", 500, "g"),
                        Quantity.from_amount("rice", 500, "ml")):
            with self.subTest(package=package), self.assertRaises(ValueError):
                plan_purchase(required, package)


if __name__ == "__main__":
    unittest.main()
