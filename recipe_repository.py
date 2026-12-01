"""Transactional recipe persistence with explicit actor scopes and no automatic setup.

Actor IDs are local namespace identifiers, not trusted authentication claims.
Any future HTTP layer must derive the actor from a trusted identity boundary.
"""
from dataclasses import dataclass
from fractions import Fraction
import sqlite3
from typing import Callable, ContextManager

from quantities import Quantity
from recipes import Recipe, RecipeIngredient, RecipeProvenance


SQLITE_MAX_INTEGER = 2**63 - 1


class RecipeAccessError(LookupError):
    """Record is missing or unavailable to this actor; do not disclose which."""


class RecipeRevisionError(ValueError):
    """An owner attempted to overwrite or delete a newer recipe revision."""


@dataclass(frozen=True)
class StoredRecipe:
    """A reconstructed domain recipe plus persistence-controlled metadata."""

    recipe: Recipe
    created_at: str
    updated_at: str
    source_recorded_at: str
    revision: int


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a nonempty string.")
    return value.strip()


class RecipeRepository:
    def __init__(self, connection_factory: Callable[[], ContextManager[sqlite3.Connection]]):
        self._connection = connection_factory

    def register_owner(self, owner_id, display_name):
        """Register a local namespace; this creates no credentials or login session."""
        owner_id = _text(owner_id, "Owner ID")
        display_name = _text(display_name, "Display name")
        with self._connection() as conn:
            conn.execute("INSERT INTO recipe_owners (id, display_name) VALUES (?, ?)",
                         (owner_id, display_name))

    def _actor(self, conn, acting_owner_id):
        actor = _text(acting_owner_id, "Acting owner ID")
        if conn.execute("SELECT 1 FROM recipe_owners WHERE id = ?", (actor,)).fetchone() is None:
            raise RecipeAccessError("Owner is not registered.")
        return actor

    def owner_display_name(self, *, acting_owner_id):
        """Read the configured local owner's label without registering an identity."""
        with self._connection() as conn:
            actor = self._actor(conn, acting_owner_id)
            return conn.execute("SELECT display_name FROM recipe_owners WHERE id = ?",
                                (actor,)).fetchone()[0]

    def _validate_storage(self, recipe, actor):
        """Reject owner reassignment and out-of-range exact values before writes."""
        if not isinstance(recipe, Recipe):
            raise ValueError("A validated Recipe is required.")
        if recipe.owner_id != actor:
            raise RecipeAccessError("Recipe not found or not editable.")
        values = [recipe.base_servings.numerator, recipe.base_servings.denominator]
        values.extend(line.quantity.ticks for line in recipe.ingredients)
        if any(value > SQLITE_MAX_INTEGER for value in values):
            raise ValueError("Recipe quantity or yield exceeds SQLite's integer capacity.")

    def _values(self, recipe):
        source = recipe.provenance
        return (recipe.name, recipe.base_servings.numerator, recipe.base_servings.denominator,
                recipe.visibility, source.source_type, source.attribution,
                source.reference, source.usage_note)

    def _write_lines(self, conn, recipe):
        # Foreign keys validate every ingredient reference. Any failure rolls back
        # the parent and all earlier lines as part of the caller's transaction.
        conn.executemany("""INSERT INTO recipe_ingredients
            (recipe_id, position, ingredient_id, quantity_ticks, dimension, note)
            VALUES (?, ?, ?, ?, ?, ?)""", [
                (recipe.id, position, line.quantity.ingredient_id, line.quantity.ticks,
                 line.quantity.dimension, line.note)
                for position, line in enumerate(recipe.ingredients)])
        conn.executemany("INSERT INTO recipe_instructions (recipe_id, position, instruction) "
                         "VALUES (?, ?, ?)",
                         [(recipe.id, position, step) for position, step in enumerate(recipe.instructions)])

    def _read(self, conn, row):
        """Read ordered children inside the caller's snapshot, preserving duplicates."""
        lines = conn.execute("SELECT ingredient_id, quantity_ticks, dimension, note "
                             "FROM recipe_ingredients WHERE recipe_id = ? ORDER BY position",
                             (row["id"],)).fetchall()
        steps = conn.execute("SELECT instruction FROM recipe_instructions "
                             "WHERE recipe_id = ? ORDER BY position", (row["id"],)).fetchall()
        recipe = Recipe(
            id=row["id"], name=row["name"], owner_id=row["owner_id"],
            base_servings=Fraction(row["servings_numerator"], row["servings_denominator"]),
            ingredients=tuple(RecipeIngredient(Quantity(line[0], line[2], line[1]), line[3]) for line in lines),
            instructions=tuple(step[0] for step in steps), visibility=row["visibility"],
            provenance=RecipeProvenance(row["source_type"], row["attribution"],
                                        row["source_reference"], row["usage_note"]),
        )
        return StoredRecipe(recipe, row["created_at"], row["updated_at"],
                            row["source_recorded_at"], row["revision"])

    def create(self, recipe: Recipe, *, acting_owner_id: str) -> StoredRecipe:
        """Atomically store a complete recipe owned by the explicit actor."""
        with self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            actor = self._actor(conn, acting_owner_id)
            self._validate_storage(recipe, actor)
            conn.execute("""INSERT INTO recipes
                (id, owner_id, name, servings_numerator, servings_denominator, visibility,
                 source_type, attribution, source_reference, usage_note)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                         (recipe.id, actor, *self._values(recipe)))
            self._write_lines(conn, recipe)
            return self._read(conn, conn.execute("SELECT * FROM recipes WHERE id = ?",
                                                 (recipe.id,)).fetchone())

    def get(self, recipe_id, *, acting_owner_id: str, connection=None) -> StoredRecipe | None:
        """Read an owned or public recipe; private foreign IDs look absent."""
        recipe_id = _text(recipe_id, "Recipe ID")
        if connection is None:
            with self._connection() as conn:
                conn.execute("BEGIN")
                return self.get(recipe_id, acting_owner_id=acting_owner_id, connection=conn)
        if not connection.in_transaction:
            raise ValueError("A shared read connection requires an active transaction.")
        actor = self._actor(connection, acting_owner_id)
        row = connection.execute("SELECT * FROM recipes WHERE id = ? "
                                 "AND (owner_id = ? OR visibility = 'public')", (recipe_id, actor)).fetchone()
        return self._read(connection, row) if row is not None else None

    def list_visible(self, *, acting_owner_id: str, connection=None) -> tuple[StoredRecipe, ...]:
        """List the actor's recipes plus public recipes, with consistent child data."""
        if connection is None:
            with self._connection() as conn:
                conn.execute("BEGIN")
                return self.list_visible(acting_owner_id=acting_owner_id, connection=conn)
        if not connection.in_transaction:
            raise ValueError("A shared read connection must already own a transaction.")
        actor = self._actor(connection, acting_owner_id)
        rows = connection.execute("SELECT * FROM recipes WHERE owner_id = ? OR visibility = 'public' "
                                  "ORDER BY name, id", (actor,)).fetchall()
        return tuple(self._read(connection, row) for row in rows)

    def _editable(self, conn, recipe_id, actor, expected_revision):
        if type(expected_revision) is not int or not 0 < expected_revision <= SQLITE_MAX_INTEGER:
            raise ValueError("Expected revision must be a positive SQLite integer.")
        row = conn.execute("SELECT * FROM recipes WHERE id = ? AND owner_id = ?",
                           (recipe_id, actor)).fetchone()
        if row is None:
            raise RecipeAccessError("Recipe not found or not editable.")
        if row["revision"] != expected_revision:
            raise RecipeRevisionError("Recipe changed; reload before editing.")
        return row

    def update(self, recipe: Recipe, *, acting_owner_id: str, expected_revision: int) -> StoredRecipe:
        """Replace parent and ordered children atomically, checking owner and revision."""
        with self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            actor = self._actor(conn, acting_owner_id)
            self._validate_storage(recipe, actor)
            row = self._editable(conn, recipe.id, actor, expected_revision)
            if row["revision"] == SQLITE_MAX_INTEGER:
                raise ValueError("Recipe revision exceeds SQLite's integer capacity.")
            now = conn.execute("SELECT strftime('%Y-%m-%dT%H:%M:%fZ', 'now')").fetchone()[0]
            previous_source = (row["source_type"], row["attribution"], row["source_reference"], row["usage_note"])
            source_time = now if previous_source != self._values(recipe)[4:] else row["source_recorded_at"]
            conn.execute("""UPDATE recipes SET name = ?, servings_numerator = ?, servings_denominator = ?,
                visibility = ?, source_type = ?, attribution = ?, source_reference = ?, usage_note = ?,
                updated_at = ?, source_recorded_at = ?, revision = revision + 1 WHERE id = ? AND owner_id = ?""",
                         (*self._values(recipe), now, source_time, recipe.id, actor))
            conn.execute("DELETE FROM recipe_ingredients WHERE recipe_id = ?", (recipe.id,))
            conn.execute("DELETE FROM recipe_instructions WHERE recipe_id = ?", (recipe.id,))
            self._write_lines(conn, recipe)
            return self._read(conn, conn.execute("SELECT * FROM recipes WHERE id = ?",
                                                 (recipe.id,)).fetchone())

    def delete(self, recipe_id, *, acting_owner_id: str, expected_revision: int):
        """Delete only the owner's expected revision; child rows cascade together."""
        recipe_id = _text(recipe_id, "Recipe ID")
        with self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            actor = self._actor(conn, acting_owner_id)
            self._editable(conn, recipe_id, actor, expected_revision)
            conn.execute("DELETE FROM recipes WHERE id = ? AND owner_id = ?", (recipe_id, actor))
