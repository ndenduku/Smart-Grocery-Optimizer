"""Authorized, read-only loading of one coherent planning evidence snapshot."""
from dataclasses import dataclass
from contextlib import contextmanager

from catalog_repository import CatalogReferenceError, CatalogRepository, _time
from dietary import IngredientIdentitySnapshot
from dietary_repository import DietaryRepository, DietaryAccessError
from greedy_planner import run_greedy_plan
from ingredients import IngredientRepository
from nutrition_repository import NutritionRepository
from planner_models import PlannerRequest
from planner_snapshot import (PlannerNutritionEvidence, PlannerPolicyEvidence, PlannerPriceEvidence,
    PlannerRecipeEvidence, PlannerReviewEvidence, PlannerSnapshot, _utc)
from recipe_repository import RecipeAccessError, RecipeRepository
from target_repository import TargetAccessError, TargetRepository


class PlannerAccessError(LookupError):
    """Missing and inaccessible selected records are intentionally indistinguishable."""


class PlannerStaleInputError(ValueError):
    """The offered candidate/policy revision changed; explicit review is needed."""


@dataclass(frozen=True)
class PlannerOptions:
    recipes: tuple
    ingredients: tuple
    stores: tuple
    products: tuple
    targets: tuple
    profiles: tuple
    store_id: str | None


class PlannerService:
    def __init__(self, connection_factory):
        self._connection = connection_factory

    @contextmanager
    def _read(self, connection):
        """Allow confirmation and insertion to share a caller's write transaction."""
        if connection is not None:
            if not connection.in_transaction:
                raise ValueError('A shared connection requires an active transaction.')
            yield connection
        else:
            with self._connection() as conn:
                conn.execute('BEGIN')
                yield conn

    def options(self, *, acting_owner_id, as_of, store_id=None):
        """Offer only visible recipes, owned policies, and available store packages."""
        as_of = _utc(as_of)
        with self._connection() as conn:
            conn.execute('BEGIN')
            try:
                recipes = RecipeRepository(self._connection).list_visible(acting_owner_id=acting_owner_id, connection=conn)
                ingredients = IngredientRepository(self._connection).list_ingredients(connection=conn)
                targets = TargetRepository(self._connection).list_owned(acting_owner_id=acting_owner_id, connection=conn)
                profiles = DietaryRepository(self._connection).list_owned(acting_owner_id=acting_owner_id, connection=conn)
                catalog = CatalogRepository(self._connection)
                stores = tuple(store for store in catalog.list_stores(connection=conn) if _time(conn.execute(
                    'SELECT stored_at FROM stores WHERE id = ?', (store.id,)).fetchone()[0]) <= as_of)
                if store_id and store_id not in {store.id for store in stores}:
                    raise PlannerAccessError('Selected store not found.')
                products = catalog.list_products(store_id=store_id, as_of=as_of, connection=conn) if store_id else ()
            except (RecipeAccessError, TargetAccessError, DietaryAccessError, CatalogReferenceError):
                raise PlannerAccessError('Selected planning record not found.') from None
            return PlannerOptions(recipes, ingredients, stores, products,
                tuple(item for item in targets if item.updated_at <= as_of),
                tuple(item for item in profiles if item.updated_at <= as_of), store_id or None)

    def load(self, request: PlannerRequest, *, acting_owner_id, connection=None) -> PlannerSnapshot:
        """Read current permitted records once; preserve accepted input revisions.

        Price/composition/review eligibility uses the explicit cutoff. Current
        recipes, pantry and policies are not reconstructed from historical edits.
        No migrations, profile registration, inventory writes, or external calls.
        """
        if not isinstance(request, PlannerRequest):
            raise ValueError('An explicit PlannerRequest is required.')
        if not isinstance(acting_owner_id, str) or acting_owner_id.strip() != request.owner_id:
            raise PlannerAccessError('Selected planning record not found.')
        with self._read(connection) as conn:
            recipes = RecipeRepository(self._connection)
            try:
                # Establish both owner authorization and the shared read snapshot.
                visible = {item.recipe.id: item for item in recipes.list_visible(acting_owner_id=acting_owner_id, connection=conn)}
                selected = {}
                for slot in request.slots:
                    for reference in slot.candidates:
                        stored = visible.get(reference.recipe_id)
                        if stored is None:
                            raise PlannerAccessError('Selected planning record not found.')
                        if stored.revision != reference.revision:
                            raise PlannerStaleInputError('A candidate recipe changed. Reload and review the planner inputs.')
                        selected[stored.recipe.id] = stored
                ingredients_repo = IngredientRepository(self._connection)
                identities = tuple(IngredientIdentitySnapshot(item.id, item.name, item.preparation_state)
                    for item in ingredients_repo.list_ingredients(connection=conn))
                pantry = ingredients_repo.project_pantry(connection=conn)
                catalog = CatalogRepository(self._connection)
                store = catalog.get_store(request.store_id, connection=conn)
                # Domain repositories expose contents; actual registration metadata
                # is read through parameterized SQL in this same transaction.
                store_time = _time(conn.execute('SELECT stored_at FROM stores WHERE id = ?', (store.id,)).fetchone()[0])
                if store_time > request.as_of:
                    raise PlannerStaleInputError('Selected store was unavailable at the cutoff.')
                products = []
                for choice in request.product_choices:
                    product = catalog.get_product(choice.product_id, store_id=store.id, connection=conn)
                    if product is None:
                        raise PlannerAccessError('Selected planning record not found.')
                    if product.contents.ingredient_id != choice.ingredient_id:
                        raise ValueError('A selected package does not match its explicit ingredient.')
                    product_time = _time(conn.execute('SELECT stored_at FROM products WHERE id = ?', (product.id,)).fetchone()[0])
                    if max(product_time, product.reviewed_at) > request.as_of:
                        raise PlannerStaleInputError('Selected package was unavailable at the cutoff.')
                    quote = catalog.select_price(product.id, store_id=store.id, as_of=request.as_of,
                        max_price_age=request.max_price_age, connection=conn)
                    products.append(PlannerPriceEvidence(product, product_time, quote.state,
                        quote.record.observation if quote.record else None, quote.record.stored_at if quote.record else None))
                targets = self._policy(conn, request.targets, TargetRepository(self._connection), 'targets', request)
                profile = self._policy(conn, request.profile, DietaryRepository(self._connection), 'profile', request)
                nutrition, reviews = [], []
                demanded = {line.quantity.ingredient_id for item in selected.values() for line in item.recipe.ingredients}
                composition = NutritionRepository(self._connection)
                for identity in sorted(demanded):
                    selection = composition.select(identity, as_of=request.as_of, connection=conn)
                    if selection.record is None or selection.record.stored_at > request.as_of:
                        continue
                    metadata = conn.execute('SELECT ingredient_name, preparation_state FROM nutrition_mapping_reviews '
                        'WHERE ingredient_id = ? AND revision = ?', (identity, selection.revision)).fetchone()
                    nutrition.append(PlannerNutritionEvidence(selection.record.observation, selection.record.stored_at,
                        IngredientIdentitySnapshot(identity, metadata['ingredient_name'], metadata['preparation_state']),
                        selection.revision, selection.reviewed_at, selection.review_note, selection.state))
                if profile is not None:
                    dietary = DietaryRepository(self._connection)
                    for identity in sorted(selected):
                        latest = dietary.review_context(identity, acting_owner_id=acting_owner_id,
                            as_of=request.as_of, connection=conn).latest
                        if latest is not None:
                            reviews.append(PlannerReviewEvidence(latest.review, latest.revision, latest.reviewed_at))
            except (RecipeAccessError, TargetAccessError, DietaryAccessError, CatalogReferenceError):
                raise PlannerAccessError('Selected planning record not found.') from None
            return PlannerSnapshot(request, tuple(PlannerRecipeEvidence(item.recipe, item.revision) for item in selected.values()),
                identities, pantry, store, store_time, tuple(products), tuple(nutrition), tuple(reviews), targets, profile)

    def _policy(self, conn, reference, repository, field, request):
        if reference is None:
            return None
        stored = repository.get(reference.id, acting_owner_id=request.owner_id, connection=conn)
        if stored is None:
            raise PlannerAccessError('Selected planning record not found.')
        if stored.revision != reference.revision or stored.updated_at > request.as_of:
            raise PlannerStaleInputError('A selected target set or ingredient profile changed. Reload and review.')
        return PlannerPolicyEvidence(getattr(stored, field), stored.revision, stored.updated_at)

    def preview(self, request, *, acting_owner_id):
        """Run pure selection after the immutable read snapshot is fully loaded."""
        return run_greedy_plan(self.load(request, acting_owner_id=acting_owner_id))
