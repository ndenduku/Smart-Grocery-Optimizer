"""Explicit initialization: python database.py. App requests never create a database."""
from contextlib import contextmanager
from pathlib import Path
import os
import sqlite3

BASE_DIR = Path(__file__).resolve().parent


def configured_database_path():
    """Read configuration at import time; relative paths use the project folder."""
    configured_path = os.environ.get("SMART_GROCERY_DATABASE_PATH")
    # Preserve the existing database unless an override is explicitly provided.
    if configured_path is None:
        return BASE_DIR / "pantry.db"
    # Reject a blank override so a configuration mistake cannot select pantry.db.
    if not configured_path.strip():
        raise ValueError("SMART_GROCERY_DATABASE_PATH must not be empty.")
    path = Path(configured_path)
    # Anchor relative paths here, regardless of where the server is launched.
    if not path.is_absolute():
        path = BASE_DIR / path
    return path.resolve()


# Choose once when this module loads; set the environment before starting the app.
DATABASE_PATH = configured_database_path()


@contextmanager
def connection():
    conn = sqlite3.connect(DATABASE_PATH.as_uri() + "?mode=rw", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def get_categories():
    with connection() as conn:
        return conn.execute("SELECT id, name FROM categories ORDER BY name").fetchall()


def get_item(item_id):
    with connection() as conn:
        return conn.execute("SELECT * FROM pantry_items WHERE id = ?", (item_id,)).fetchone()


ITEM_SELECT = """SELECT p.*, c.name AS category_name
    FROM pantry_items AS p JOIN categories AS c ON c.id = p.category_id"""


def list_items():
    with connection() as conn:
        return conn.execute(ITEM_SELECT + " ORDER BY p.name, p.id").fetchall()


def pantry_overview():
    """Read pantry rows and optional mapping presence in one coherent snapshot.

    None means the legacy schema has no mapping table, not that every holding is
    reviewed. This read never initializes or migrates the selected database.
    """
    with connection() as conn:
        conn.execute('BEGIN')
        items = conn.execute(ITEM_SELECT + ' ORDER BY p.name, p.id').fetchall()
        supported = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                                 ('pantry_ingredient_mappings',)).fetchone()
        reviewed = frozenset(row[0] for row in conn.execute('SELECT pantry_item_id FROM pantry_ingredient_mappings')) if supported else None
        return items, reviewed


def save_item(name, category_id, quantity, unit, unit_price_cents, item_id=None):
    values = (name, category_id, quantity, unit, unit_price_cents)
    with connection() as conn:
        if item_id is None:
            conn.execute("""INSERT INTO pantry_items
                (name, category_id, quantity, unit, unit_price_cents)
                VALUES (?, ?, ?, ?, ?)""", values)
        else:
            conn.execute("""UPDATE pantry_items SET name = ?, category_id = ?,
                quantity = ?, unit = ?, unit_price_cents = ? WHERE id = ?""", values + (item_id,))


def delete_item(item_id):
    with connection() as conn:
        conn.execute("DELETE FROM pantry_items WHERE id = ?", (item_id,))


def report(category_id=None, min_price=None, max_price=None):
    conditions, parameters = [], []
    for value, condition in ((category_id, "p.category_id = ?"),
                             (min_price, "p.unit_price_cents >= ?"),
                             (max_price, "p.unit_price_cents <= ?")):
        if value is not None:
            conditions.append(condition)
            parameters.append(value)
    # Only fixed SQL fragments are joined. User values use bound parameters.
    where = " WHERE " + " AND ".join(conditions) if conditions else ""
    with connection() as conn:
        conn.execute("BEGIN")  # List and aggregates share the same snapshot.
        items = conn.execute(ITEM_SELECT + where + " ORDER BY p.name, p.id", parameters).fetchall()
        stats = conn.execute("""SELECT COUNT(*) AS matching_items,
            COALESCE(SUM(p.quantity * p.unit_price_cents), 0) AS total_value_cents,
            AVG(p.unit_price_cents) AS average_unit_price_cents
            FROM pantry_items AS p""" + where, parameters).fetchone()
        return items, stats


def initialize_database():
    # Refuse to overwrite an existing database.
    with DATABASE_PATH.open("xb"):
        pass
    conn = sqlite3.connect(DATABASE_PATH)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript((BASE_DIR / "schema.sql").read_text())
    finally:
        conn.close()


if __name__ == "__main__":
    initialize_database()
    print(f"Created and seeded {DATABASE_PATH}")
