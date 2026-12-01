"""Read current groceries and explicit store choices in a single priced snapshot."""
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

from catalog_repository import CatalogPriceSelection, CatalogRepository
from groceries import GroceryPreviewService, GrocerySnapshot
from meal_plan_repository import MealPlanService, MealPlanReview
from products import ProductPackage, ShoppingEstimate, Store, assess_price, build_shopping_estimate


@dataclass(frozen=True)
class ShoppingSnapshot:
    groceries: GrocerySnapshot
    stores: tuple[Store, ...]
    store: Store | None
    choices: Mapping[str, tuple[ProductPackage, ...]]
    prices: Mapping[str, CatalogPriceSelection]
    estimate: ShoppingEstimate | None
    plan_review: MealPlanReview | None


class ShoppingPreviewService:
    def __init__(self, connection_factory):
        self._connection = connection_factory
        self._catalog = CatalogRepository(connection_factory)
        self._groceries = GroceryPreviewService(connection_factory)
        self._plans = MealPlanService(connection_factory)

    def preview(self, *, acting_owner_id, requests=(), plan_id=None, store_id=None,
                selected_products=None, as_of, max_price_age):
        """Price current permitted inputs without reserving stock or writing records."""
        requests = tuple(requests)
        assess_price(None, as_of=as_of, max_age=max_price_age)
        if bool(requests) == bool(plan_id):
            raise ValueError("Choose recipe selections or one saved plan, not both.")
        selected_products = selected_products or {}
        with self._connection() as conn:
            conn.execute("BEGIN")
            plan_review = None
            if plan_id:
                planned = self._plans.preview(plan_id, acting_owner_id=acting_owner_id, connection=conn)
                groceries, plan_review = planned.groceries, planned.review
            else:
                groceries = self._groceries.preview(requests, acting_owner_id=acting_owner_id, connection=conn)
            stores = self._catalog.list_stores(connection=conn)
            if not store_id:
                if selected_products:
                    raise ValueError("Choose a store before selecting packages.")
                return ShoppingSnapshot(groceries, stores, None, MappingProxyType({}),
                                        MappingProxyType({}), None, plan_review)
            store = self._catalog.get_store(store_id, connection=conn)
            demanded = {line.required.ingredient_id for line in groceries.preview.lines}
            if set(selected_products) - demanded:
                raise ValueError("Package selections no longer match current requirements. Review the selections again.")
            choices, products, prices, observations = {}, {}, {}, {}
            for line in groceries.preview.lines:
                ingredient_id = line.required.ingredient_id
                candidates = self._catalog.list_products(store_id=store_id, ingredient_id=ingredient_id,
                                                          as_of=as_of, connection=conn)
                candidates = tuple(product for product in candidates
                                   if product.contents.dimension == line.required.dimension)
                choices[ingredient_id] = candidates
                selected = selected_products.get(ingredient_id)
                if not selected or line.missing is None or line.missing.ticks == 0:
                    continue
                product = next((product for product in candidates if product.id == selected), None)
                if product is None:
                    raise ValueError("A selected package does not match this store, ingredient, or measurement dimension.")
                products[ingredient_id] = product
                price = self._catalog.select_price(product.id, store_id=store_id, as_of=as_of,
                                                    max_price_age=max_price_age, connection=conn)
                prices[product.id] = price
                # Preserve the newest rejected quote for pure freshness assessment.
                # Ambiguity has no chosen quote; its catalog reason remains in prices.
                if price.record is not None:
                    observations[product.id] = price.record.observation
            estimate = build_shopping_estimate(groceries.preview, store=store, selected_products=products,
                                                observations=observations, as_of=as_of,
                                                max_price_age=max_price_age)
            return ShoppingSnapshot(groceries, stores, store, MappingProxyType(choices),
                                    MappingProxyType(prices), estimate, plan_review)
