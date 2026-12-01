"""Pantry-aware grocery projections: exact ingredient requirements, never purchases."""
from dataclasses import dataclass
from typing import Iterable

from ingredients import Ingredient, IngredientRepository, PantryProjection, PantrySnapshot
from quantities import Quantity
from recipe_repository import RecipeAccessError, RecipeRepository
from recipes import RecipeSelection, ServingAmount, combined_requirements


@dataclass(frozen=True)
class GroceryLine:
    """A required ingredient; incompatible stock leaves its shortfall unresolved."""

    required: Quantity
    available: Quantity | None
    used: Quantity | None
    missing: Quantity | None
    conflicting_dimensions: tuple[str, ...] = ()


@dataclass(frozen=True)
class GroceryPreview:
    """Read-only results, retaining selections and all unresolved inventory."""

    selections: tuple[RecipeSelection, ...]
    lines: tuple[GroceryLine, ...]
    unmapped_items: tuple[PantrySnapshot, ...]

    @property
    def complete(self):
        # Even unrelated-looking unmapped labels may hide relevant ingredients.
        return not self.unmapped_items and not any(line.conflicting_dimensions for line in self.lines)


def build_grocery_preview(selections: Iterable[RecipeSelection], pantry: PantryProjection) -> GroceryPreview:
    """Combine all recipe demand before allocating each compatible pantry total once."""
    selections = tuple(selections)
    if not selections:
        raise ValueError("Select at least one recipe for a grocery preview.")
    required = combined_requirements(selections)
    stock = {}
    for quantity in pantry.quantities:
        stock.setdefault(quantity.ingredient_id, []).append(quantity)

    lines = []
    for ingredient_id, demand in required.items():
        holdings = stock.get(ingredient_id, ())
        conflicts = tuple(sorted({item.dimension for item in holdings if item.dimension != demand.dimension}))
        if conflicts:
            # Do not report a definitive shortage when some mapped stock cannot
            # be compared. Unrelated pantry conflicts do not block other ingredients.
            lines.append(GroceryLine(demand, None, None, None, conflicts))
            continue
        available_ticks = sum(item.ticks for item in holdings)
        used_ticks = min(demand.ticks, available_ticks)
        lines.append(GroceryLine(
            required=demand,
            available=Quantity(ingredient_id, demand.dimension, available_ticks),
            used=Quantity(ingredient_id, demand.dimension, used_ticks),
            missing=Quantity(ingredient_id, demand.dimension, demand.ticks - used_ticks),
        ))
    return GroceryPreview(selections, tuple(lines), pantry.unmapped_items)


@dataclass(frozen=True)
class RequestedRecipe:
    """An explicit recipe ID and servings; never a browser-supplied owner."""

    recipe_id: str
    servings: ServingAmount


@dataclass(frozen=True)
class PantryReviewItem:
    """A conflicting mapped holding read with the grocery calculation, for recovery."""
    ingredient_id: str
    item: PantrySnapshot


@dataclass(frozen=True)
class GrocerySnapshot:
    """Calculation and ingredient labels read inside one database transaction."""

    preview: GroceryPreview
    ingredients: tuple[Ingredient, ...]
    review_items: tuple[PantryReviewItem, ...] = ()


class GroceryPreviewService:
    def __init__(self, connection_factory):
        self._connection = connection_factory
        self._recipes = RecipeRepository(connection_factory)
        self._ingredients = IngredientRepository(connection_factory)

    def preview(self, requests: Iterable[RequestedRecipe], *, acting_owner_id: str, connection=None) -> GrocerySnapshot:
        """Load visible recipes and pantry together, then calculate without writes."""
        requests = tuple(requests)
        if not 1 <= len(requests) <= 100:
            raise ValueError("Select between 1 and 100 recipes.")
        if not all(isinstance(item, RequestedRecipe) and isinstance(item.recipe_id, str)
                   and item.recipe_id.strip() for item in requests):
            raise ValueError("Every selection needs a recipe ID and requested servings.")
        if connection is None:
            with self._connection() as conn:
                conn.execute("BEGIN")
                return self.preview(requests, acting_owner_id=acting_owner_id, connection=conn)
        if not connection.in_transaction:
            raise ValueError("A shared connection requires an active transaction.")
        catalog = {stored.recipe.id: stored.recipe for stored in self._recipes.list_visible(
            acting_owner_id=acting_owner_id, connection=connection)}
        selections = []
        for request in requests:
            if request.recipe_id not in catalog:
                # Missing and private recipe IDs receive the same result.
                raise RecipeAccessError("Selected recipe not found.")
            selections.append(RecipeSelection(catalog[request.recipe_id], request.servings))
        pantry = self._ingredients.project_pantry(connection=connection)
        labels = self._ingredients.list_ingredients(connection=connection)
        preview = build_grocery_preview(selections, pantry)
        conflicts = {line.required.ingredient_id: line.conflicting_dimensions
                     for line in preview.lines if line.conflicting_dimensions}
        review_items = ()
        if conflicts:
            # Keep item-specific recovery metadata in this same authorized read
            # snapshot, rather than querying changed mappings while rendering.
            rows = connection.execute('''SELECT p.id, p.name, p.quantity, p.unit,
                    m.ingredient_id, m.dimension FROM pantry_items AS p
                    JOIN pantry_ingredient_mappings AS m ON m.pantry_item_id = p.id
                    ORDER BY p.id''').fetchall()
            review_items = tuple(PantryReviewItem(row[4], PantrySnapshot(*row[:4])) for row in rows
                                 if row[5] in conflicts.get(row[4], ()))
        return GrocerySnapshot(preview, labels, review_items)
