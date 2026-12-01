"""Explicit global pantry category creation/rename; no schema or default DB access."""
from dataclasses import dataclass
import sqlite3


class CategoryMissingError(LookupError):
    pass


class CategoryChangedError(ValueError):
    pass


@dataclass(frozen=True)
class Category:
    id: int
    name: str
    pantry_count: int


def category_name(value):
    """Trim UI whitespace without merging case-sensitive category identities."""
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 100 or any(char in value for char in '\x00\r\n'):
        raise ValueError('Enter a category name of 1–100 characters on one line.')
    return value.strip()


SELECT = '''SELECT c.id, c.name, COUNT(p.id) AS pantry_count FROM categories AS c
    LEFT JOIN pantry_items AS p ON p.category_id = c.id'''


class CategoryRepository:
    def __init__(self, connection_factory):
        self._connection = connection_factory

    def list(self):
        with self._connection() as conn:
            conn.execute('BEGIN')
            return tuple(Category(*row) for row in conn.execute(SELECT + ' GROUP BY c.id ORDER BY c.name, c.id'))

    def get(self, identity, *, connection=None):
        if type(identity) is not int or identity < 1:
            raise ValueError('A positive category ID is required.')
        if connection is None:
            with self._connection() as conn:
                conn.execute('BEGIN')
                return self.get(identity, connection=conn)
        if not connection.in_transaction:
            raise ValueError('A shared connection needs an active transaction.')
        row = connection.execute(SELECT + ' WHERE c.id = ? GROUP BY c.id', (identity,)).fetchone()
        if row is None:
            raise CategoryMissingError('Category not found.')
        return Category(*row)

    def _write(self, conn, sql, values):
        try:
            return conn.execute(sql, values)
        except sqlite3.IntegrityError as error:
            if getattr(error, 'sqlite_errorcode', None) == sqlite3.SQLITE_CONSTRAINT_UNIQUE:
                raise ValueError('A category with that exact name already exists.') from None
            raise

    def create(self, name):
        name = category_name(name)
        with self._connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            result = self._write(conn, 'INSERT INTO categories (name) VALUES (?)', (name,))
            return self.get(result.lastrowid, connection=conn)

    def rename(self, identity, name, *, expected_name):
        """Serialize the accepted-name check and update without changing identity."""
        name = category_name(name)
        with self._connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            current = self.get(identity, connection=conn)
            if current.name != expected_name:
                raise CategoryChangedError('Category changed. Reload and review its current name before saving.')
            self._write(conn, 'UPDATE categories SET name = ? WHERE id = ? AND name = ?',
                        (name, identity, expected_name))
            return self.get(identity, connection=conn)
