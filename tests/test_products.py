"""Package estimates and provenance/freshness boundaries with deterministic fixtures."""
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone
import unittest

from groceries import build_grocery_preview
from ingredients import PantryProjection, PantrySnapshot
from products import (Money, PriceObservation, ProductPackage, Store, assess_price,
                      build_shopping_estimate, estimate_purchase)
from quantities import Quantity
from recipes import RecipeSelection
import test_recipes as recipe_models


AS_OF = datetime(2026, 11, 25, 12, tzinfo=timezone.utc)
MAX_AGE = timedelta(days=7)


class ProductEstimateTests(unittest.TestCase):
    def setUp(self):
        self.store = Store("fixture-store", "Fixture store", "Fixture branch")
        self.product = ProductPackage(
            "rice-500", self.store.id, "500 g rice bag", Quantity.from_amount("rice", 500, "g"),
            "Reviewed total package contents", "Fixture label", AS_OF - timedelta(days=10))
        self.observation = PriceObservation(
            "quote-1", self.store.id, self.product.id, self.product.contents, Money(399), "verified",
            "Fixture observation", "fixture:quote-1", AS_OF - timedelta(days=1), AS_OF - timedelta(hours=23))

    def estimate(self, required=550, **changes):
        args = dict(store=self.store, observation=self.observation, as_of=AS_OF, max_price_age=MAX_AGE)
        args.update(changes)
        return estimate_purchase(Quantity.from_amount("rice", required, "g"), self.product, **args)

    def grocery(self, *, stock=300, unmapped=()):
        selection = RecipeSelection(recipe_models.rice_recipe(servings=1, amount=550), 1)
        pantry = PantryProjection((Quantity.from_amount("rice", stock, "g"),), tuple(unmapped))
        return build_grocery_preview((selection,), pantry)

    def shopping(self, preview=None, *, products=None, observations=None):
        return build_shopping_estimate(
            preview or self.grocery(), store=self.store,
            selected_products={"rice": self.product} if products is None else products,
            observations={self.product.id: self.observation} if observations is None else observations,
            as_of=AS_OF, max_price_age=MAX_AGE)

    def test_money_and_store_validation(self):
        for cents in (-1, True, 1.5, "100"):
            with self.subTest(cents=cents), self.assertRaises(ValueError):
                Money(cents)
        self.assertEqual(Money(0).amount_cents, 0)
        with self.assertRaises(ValueError):
            Money(100, "EUR")
        for changes in ({"id": ""}, {"location": " "}, {"name": None}, {"currency": "JPY"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(self.store, **changes)

    def test_package_contents_and_mapping_provenance_are_required(self):
        for changes in ({"contents": Quantity.from_amount("rice", 0, "g")},
                        {"contents": None}, {"mapping_note": ""}, {"mapping_source": " "},
                        {"reviewed_at": AS_OF.replace(tzinfo=None)}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(self.product, **changes)

    def test_price_basis_status_and_provenance_validation(self):
        for changes in ({"source": ""}, {"source_reference": " "}, {"price": None},
                        {"status": "live"}, {"price_basis": "loyalty_promotion"},
                        {"package_contents": Quantity.from_amount("rice", 0, "g")},
                        {"recorded_at": AS_OF - timedelta(days=2)},
                        {"valid_until": self.observation.observed_at},
                        {"observed_at": AS_OF.replace(tzinfo=None)}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(self.observation, **changes)

    def test_timestamps_normalize_explicit_offsets_to_utc(self):
        offset = timezone(timedelta(hours=-5))
        local = AS_OF.astimezone(offset)
        product = replace(self.product, reviewed_at=local)
        observation = replace(self.observation, observed_at=local, recorded_at=local)
        self.assertEqual(product.reviewed_at, AS_OF)
        self.assertEqual(observation.observed_at.tzinfo, timezone.utc)
        self.assertEqual(assess_price(observation, as_of=local, max_age=MAX_AGE).state, "fresh")

    def test_whole_packages_surplus_and_integer_cost(self):
        result = self.estimate()
        self.assertEqual(result.purchase.package_count, 2)
        self.assertEqual(result.purchase.purchased.amount_in("g"), 1000)
        self.assertEqual(result.purchase.surplus.amount_in("g"), 450)
        self.assertEqual(result.total, Money(798))
        self.assertEqual(result.price_assessment.state, "fresh")
        self.assertFalse(result.uses_estimated_price)

    def test_fresh_estimated_price_stays_labeled_estimated(self):
        result = self.estimate(250, observation=replace(self.observation, status="estimated"))
        self.assertEqual(result.total, Money(399))
        self.assertTrue(result.uses_estimated_price)
        self.assertEqual(result.price_assessment.observation.source_reference, "fixture:quote-1")

    def test_unknown_price_is_not_a_free_package(self):
        result = self.estimate(observation=None)
        self.assertEqual(result.purchase.package_count, 2)
        self.assertEqual(result.price_assessment.state, "unknown")
        self.assertIsNone(result.total)
        explicitly_free = self.estimate(observation=replace(self.observation, price=Money(0)))
        self.assertEqual(explicitly_free.total, Money(0))

    def test_no_demand_requires_no_quote_or_purchase(self):
        result = self.estimate(0, observation=None)
        self.assertEqual(result.purchase.package_count, 0)
        self.assertEqual(result.total, Money(0))
        self.assertFalse(result.uses_estimated_price)

    def test_freshness_boundary_is_inclusive(self):
        boundary = replace(self.observation, observed_at=AS_OF - MAX_AGE, recorded_at=AS_OF - MAX_AGE)
        self.assertEqual(assess_price(boundary, as_of=AS_OF, max_age=MAX_AGE).state, "fresh")
        self.assertEqual(assess_price(boundary, as_of=AS_OF + timedelta(microseconds=1), max_age=MAX_AGE).state, "stale")

    def test_stale_and_expired_quotes_do_not_contribute_cost(self):
        old = replace(self.observation, observed_at=AS_OF - timedelta(days=8), recorded_at=AS_OF - timedelta(days=8))
        expired = replace(self.observation, valid_until=AS_OF)
        for observation, state in ((old, "stale"), (expired, "expired")):
            with self.subTest(state=state):
                result = self.estimate(observation=observation)
                self.assertEqual(result.price_assessment.state, state)
                self.assertIsNone(result.total)

    def test_future_observation_or_recording_is_excluded(self):
        future = AS_OF + timedelta(hours=1)
        for observation in (replace(self.observation, observed_at=future, recorded_at=future),
                            replace(self.observation, recorded_at=future)):
            with self.subTest(observation=observation):
                result = self.estimate(observation=observation)
                self.assertEqual(result.price_assessment.state, "future")
                self.assertIsNone(result.total)

    def test_explicit_time_and_age_policy_are_required(self):
        for as_of, max_age in ((AS_OF.replace(tzinfo=None), MAX_AGE),
                              (AS_OF, timedelta(days=-1)), (AS_OF, None)):
            with self.subTest(as_of=as_of, max_age=max_age), self.assertRaises(ValueError):
                assess_price(None, as_of=as_of, max_age=max_age)

    def test_store_product_and_changed_package_basis_must_match(self):
        for observation in (replace(self.observation, store_id="other"),
                            replace(self.observation, product_id="other"),
                            replace(self.observation, package_contents=Quantity.from_amount("rice", 750, "g"))):
            with self.subTest(observation=observation), self.assertRaises(ValueError):
                self.estimate(observation=observation)
        with self.assertRaises(ValueError):
            self.estimate(store=replace(self.store, id="other"))

    def test_incompatible_ingredient_or_dimension_is_never_inferred(self):
        for required in (Quantity.from_amount("beans", 100, "g"), Quantity.from_amount("rice", 100, "ml")):
            with self.subTest(required=required), self.assertRaises(ValueError):
                estimate_purchase(required, self.product, store=self.store, observation=self.observation,
                                  as_of=AS_OF, max_price_age=MAX_AGE)

    def test_future_mapping_cannot_be_used_in_a_historical_estimate(self):
        product = replace(self.product, reviewed_at=AS_OF + timedelta(days=1))
        with self.assertRaises(ValueError):
            estimate_purchase(Quantity.from_amount("rice", 100, "g"), product, store=self.store,
                              observation=self.observation, as_of=AS_OF, max_price_age=MAX_AGE)

    def test_large_cent_values_are_exact(self):
        cents = 2**60 + 3
        result = self.estimate(observation=replace(self.observation, price=Money(cents)))
        self.assertEqual(result.total.amount_cents, 2 * cents)

    def test_immutable_package_and_price_records(self):
        with self.assertRaises(FrozenInstanceError):
            self.product.name = "Changed"
        with self.assertRaises(FrozenInstanceError):
            self.observation.status = "estimated"

    def test_shopping_preview_connects_shortfall_to_one_package(self):
        result = self.shopping()
        self.assertEqual(result.lines[0].missing.amount_in("g"), 250)
        self.assertEqual(result.lines[0].estimate.purchase.package_count, 1)
        self.assertEqual(result.lines[0].estimate.purchase.surplus.amount_in("g"), 250)
        self.assertEqual(result.known_subtotal, Money(399))
        self.assertEqual(result.total, Money(399))
        self.assertTrue(result.inventory_complete)
        self.assertFalse(result.contains_estimated_prices)
        self.assertEqual(self.shopping(), result)

    def test_unknown_or_stale_prices_keep_complete_total_unknown(self):
        old = replace(self.observation, observed_at=AS_OF - timedelta(days=8), recorded_at=AS_OF - timedelta(days=8))
        for observations, issue in (({}, "price_unknown"), ({self.product.id: old}, "price_stale")):
            with self.subTest(issue=issue):
                result = self.shopping(observations=observations)
                self.assertEqual(result.lines[0].issue, issue)
                self.assertEqual(result.known_subtotal, Money(0))
                self.assertIsNone(result.total)

    def test_missing_product_is_explicit_and_not_zero_cost(self):
        result = self.shopping(products={})
        self.assertEqual(result.lines[0].issue, "no_product_selected")
        self.assertIsNone(result.lines[0].cost)
        self.assertIsNone(result.total)

    def test_unresolved_pantry_withholds_total_even_when_all_prices_are_known(self):
        preview = self.grocery(unmapped=(PantrySnapshot(1, "Rice bag", 1, "bag"),))
        result = self.shopping(preview)
        self.assertEqual(result.known_subtotal, Money(399))
        self.assertIsNone(result.total)
        self.assertFalse(result.inventory_complete)

    def test_conflicting_pantry_quantity_withholds_purchase(self):
        selection = RecipeSelection(recipe_models.rice_recipe(servings=1, amount=550), 1)
        preview = build_grocery_preview((selection,), PantryProjection((Quantity.from_amount("rice", 100, "ml"),), ()))
        result = self.shopping(preview)
        self.assertEqual(result.lines[0].issue, "pantry_quantity_unresolved")
        self.assertIsNone(result.lines[0].estimate)
        self.assertIsNone(result.total)

    def test_no_shortfall_needs_no_product_and_has_zero_spending(self):
        result = self.shopping(self.grocery(stock=1000), products={}, observations={})
        self.assertEqual(result.total, Money(0))
        self.assertIsNone(result.lines[0].issue)

    def test_estimated_price_flag_survives_shopping_aggregation(self):
        result = self.shopping(observations={self.product.id: replace(self.observation, status="estimated")})
        self.assertTrue(result.contains_estimated_prices)
        self.assertEqual(result.total, Money(399))

    def test_subtotal_is_only_the_known_part_of_multiple_ingredients(self):
        selections = (RecipeSelection(recipe_models.rice_recipe(servings=1, amount=550), 1),
                      RecipeSelection(recipe_models.rice_recipe(servings=1, amount=100, ingredient="beans"), 1))
        preview = build_grocery_preview(selections, PantryProjection((), ()))
        beans = replace(self.product, id="beans-200", contents=Quantity.from_amount("beans", 200, "g"))
        quote = replace(self.observation, product_id=beans.id, package_contents=beans.contents, price=Money(299))
        result = self.shopping(preview, products={"rice": self.product, "beans": beans}, observations={beans.id: quote})
        self.assertEqual(result.known_subtotal, Money(299))
        self.assertIsNone(result.total)
        self.assertIsNone(result.lines[0].cost)
        self.assertEqual(result.lines[1].cost, Money(299))

    def test_product_choice_is_explicit_not_an_optimization_claim(self):
        large = replace(self.product, id="rice-1000", contents=Quantity.from_amount("rice", 1000, "g"))
        expensive = replace(self.observation, product_id=large.id, package_contents=large.contents, price=Money(1000))
        result = self.shopping(products={"rice": large}, observations={self.product.id: self.observation, large.id: expensive})
        self.assertEqual(result.total, Money(1000))
        self.assertEqual(result.lines[0].estimate.product.id, large.id)


if __name__ == "__main__":
    unittest.main()
