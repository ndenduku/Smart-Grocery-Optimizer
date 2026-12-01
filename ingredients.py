"""Ingredient persistence services for an explicitly supplied database connection.

Construct IngredientRepository with database.connection for a version-2 database.
There is no default connection, migration, network access, or import-time I/O.
"""
from dataclasses import dataclass
from typing import Callable, ContextManager
import sqlite3
from uuid import uuid4

from quantities import Quantity


SQLITE_MAX_INTEGER = 2**63 - 1


class MissingRecordError(LookupError):
    """A referenced ingredient, category, or pantry item does not exist."""


class StalePantryReviewError(ValueError):
    """Pantry contents changed after the reviewer read them."""


def _text(value, field):
    """Trim surrounding whitespace without guessing aliases or changing identity."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a nonempty string.")
    return value.strip()


def _item_id(value):
    if type(value) is not int or not 0 < value <= SQLITE_MAX_INTEGER:
        raise ValueError("Pantry item ID must be a positive SQLite integer.")
    return value


@dataclass(frozen=True)
class Ingredient:
    """A stable ID and its descriptive metadata; names are not unique identities."""

    id: str
    name: str
    preparation_state: str
    category_id: int | None


@dataclass(frozen=True)
class PantrySnapshot:
    """The legacy contents a reviewer saw; prices do not determine the mapping."""

    id: int
    name: str
    quantity: float
    unit: str


@dataclass(frozen=True)
class PantryProjection:
    """Exact mapped amounts plus unresolved items, from one consistent snapshot."""

    quantities: tuple[Quantity, ...]
    unmapped_items: tuple[PantrySnapshot, ...]


class IngredientRepository:
    def __init__(self, connection_factory: Callable[[], ContextManager[sqlite3.Connection]]):
        # Explicit injection lets tests supply isolated connections and avoids
        # accidentally choosing a personal database merely by importing a module.
        self._connection = connection_factory

    def create_ingredient(self, name, preparation_state="unspecified", category_id=None):
        """Create a distinct identity; never merge records by matching names."""
        name = _text(name, "Name")
        state = _text(preparation_state, "Preparation state")
        if category_id is not None and (type(category_id) is not int
                                        or not 0 < category_id <= SQLITE_MAX_INTEGER):
            raise ValueError("Category ID must be a positive SQLite integer.")
        ingredient = Ingredient(uuid4().hex, name, state, category_id)
        with self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if category_id is not None and conn.execute(
                "SELECT 1 FROM categories WHERE id = ?", (category_id,)
            ).fetchone() is None:
                raise MissingRecordError("Category not found.")
            conn.execute("INSERT INTO ingredients (id, name, preparation_state, category_id) "
                         "VALUES (?, ?, ?, ?)",
                         (ingredient.id, name, state, category_id))
        return ingredient

    def get_ingredient(self, ingredient_id):
        """Return one explicit identity, or None when it is absent."""
        ingredient_id = _text(ingredient_id, "Ingredient ID")
        with self._connection() as conn:
            row = conn.execute("SELECT id, name, preparation_state, category_id "
                               "FROM ingredients WHERE id = ?", (ingredient_id,)).fetchone()
        return Ingredient(*row) if row is not None else None

    def list_ingredients(self, *, connection=None):
        """List explicit identities for selection; identical names remain separate."""
        if connection is None:
            with self._connection() as conn:
                conn.execute("BEGIN")
                return self.list_ingredients(connection=conn)
        if not connection.in_transaction:
            raise ValueError("A shared read connection must already own a transaction.")
        rows = connection.execute("SELECT id, name, preparation_state, category_id "
                                  "FROM ingredients ORDER BY name, preparation_state, id").fetchall()
        return tuple(Ingredient(*row) for row in rows)

    def add_alias(self, ingredient_id, alias, review_note):
        """Record or renew a reviewed alias for a chosen identity, preserving ambiguity."""
        ingredient_id = _text(ingredient_id, "Ingredient ID")
        alias = _text(alias, "Alias")
        review_note = _text(review_note, "Review note")
        with self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM ingredients WHERE id = ?",
                            (ingredient_id,)).fetchone() is None:
                raise MissingRecordError("Ingredient not found.")
            # SQLite NOCASE applies only ASCII case folding. Do not claim Unicode
            # normalization, fuzzy matching, or automatic disambiguation here.
            conn.execute("""INSERT INTO ingredient_aliases (ingredient_id, alias, review_note)
                VALUES (?, ?, ?)
                ON CONFLICT (ingredient_id, alias) DO UPDATE SET
                    review_note = excluded.review_note,
                    reviewed_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')""",
                         (ingredient_id, alias, review_note))

    def find_alias_candidates(self, alias):
        """Return every exact reviewed alias candidate; no candidate is auto-selected."""
        alias = _text(alias, "Alias")
        with self._connection() as conn:
            rows = conn.execute("""SELECT i.id, i.name, i.preparation_state, i.category_id
                FROM ingredients AS i JOIN ingredient_aliases AS a ON a.ingredient_id = i.id
                WHERE a.alias = ? ORDER BY i.name, i.preparation_state, i.id""", (alias,)).fetchall()
        return tuple(Ingredient(*row) for row in rows)

    def pantry_snapshot(self, pantry_item_id):
        """Read reviewable legacy values before choosing total mapped contents."""
        pantry_item_id = _item_id(pantry_item_id)
        with self._connection() as conn:
            row = conn.execute("SELECT id, name, quantity, unit FROM pantry_items WHERE id = ?",
                               (pantry_item_id,)).fetchone()
        if row is None:
            raise MissingRecordError("Pantry item not found.")
        return PantrySnapshot(*row)

    def save_mapping(self, snapshot: PantrySnapshot, quantity: Quantity, review_note: str):
        """Save reviewed total contents only if the underlying pantry item is unchanged."""
        if not isinstance(snapshot, PantrySnapshot) or not isinstance(quantity, Quantity):
            raise ValueError("A pantry snapshot and exact Quantity are required.")
        _item_id(snapshot.id)
        review_note = _text(review_note, "Review note")
        if quantity.ticks > SQLITE_MAX_INTEGER:
            raise ValueError("Mapped quantity exceeds SQLite's integer capacity.")
        with self._connection() as conn:
            # Serialize comparison and write with pantry edits: no stale review can
            # slip between checking the legacy values and committing the mapping.
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT id, name, quantity, unit FROM pantry_items WHERE id = ?",
                               (snapshot.id,)).fetchone()
            if row is None:
                raise MissingRecordError("Pantry item not found.")
            if PantrySnapshot(*row) != snapshot:
                raise StalePantryReviewError("Pantry item changed; review its contents again.")
            if conn.execute("SELECT 1 FROM ingredients WHERE id = ?",
                            (quantity.ingredient_id,)).fetchone() is None:
                raise MissingRecordError("Ingredient not found.")
            conn.execute("""INSERT INTO pantry_ingredient_mappings
                (pantry_item_id, ingredient_id, quantity_ticks, dimension, review_note)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (pantry_item_id) DO UPDATE SET
                    ingredient_id = excluded.ingredient_id,
                    quantity_ticks = excluded.quantity_ticks,
                    dimension = excluded.dimension,
                    review_note = excluded.review_note,
                    reviewed_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')""",
                         (snapshot.id, quantity.ingredient_id, quantity.ticks,
                          quantity.dimension, review_note))

    def project_pantry(self, *, connection=None):
        """Read mapped quantities and unresolved records without consuming inventory."""
        if connection is None:
            with self._connection() as conn:
                conn.execute("BEGIN")
                return self.project_pantry(connection=conn)
        if not connection.in_transaction:
            raise ValueError("A shared read connection must already own a transaction.")
        # A caller may share this snapshot with recipe reads. Total mapped amounts
        # are never multiplied by legacy package counts.
        rows = connection.execute("""SELECT p.id, p.name, p.quantity, p.unit,
                    m.ingredient_id, m.quantity_ticks, m.dimension
            FROM pantry_items AS p LEFT JOIN pantry_ingredient_mappings AS m
                ON m.pantry_item_id = p.id ORDER BY p.id""").fetchall()
        mapped, unmapped = [], []
        for row in rows:
            if row[4] is None:
                unmapped.append(PantrySnapshot(*row[:4]))
            else:
                mapped.append(Quantity(row[4], row[6], row[5]))
        return PantryProjection(tuple(mapped), tuple(unmapped))
