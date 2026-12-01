"""Owner-scoped exact target sets; no default database or automatic migrations."""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from fractions import Fraction

from catalog_repository import _stamp, _time
from nutrition_targets import NutrientTarget, NutritionTargetSet


MAX_INTEGER = 2**63 - 1


class TargetAccessError(LookupError):
    """Target set is absent or outside the acting owner's namespace."""


class TargetRevisionError(ValueError):
    """Reload an edited target set before changing or deleting it."""


@dataclass(frozen=True)
class StoredTargetSet:
    targets: NutritionTargetSet
    revision: int
    created_at: datetime
    updated_at: datetime


class TargetRepository:
    def __init__(self, connection_factory, *, clock=None):
        self._connection = connection_factory
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    @contextmanager
    def _read(self, connection):
        if connection is not None:
            if not connection.in_transaction:
                raise ValueError('A shared connection requires an active transaction.')
            yield connection
        else:
            with self._connection() as conn:
                conn.execute('BEGIN')
                yield conn

    def _actor(self, conn, actor):
        if not isinstance(actor, str) or not actor.strip():
            raise TargetAccessError('Target set not found.')
        actor = actor.strip()
        if conn.execute('SELECT 1 FROM recipe_owners WHERE id = ?', (actor,)).fetchone() is None:
            raise TargetAccessError('Target set not found.')
        return actor

    def _row(self, conn, identity, actor):
        if not isinstance(identity, str) or not identity.strip():
            raise ValueError('Target set ID is required.')
        return conn.execute('SELECT * FROM nutrition_target_sets WHERE id = ? AND owner_id = ?',
                            (identity.strip(), actor)).fetchone()

    def _stored(self, conn, row):
        if row is None:
            return None
        bounds = conn.execute('SELECT * FROM nutrition_target_bounds WHERE target_set_id = ?', (row['id'],))
        targets = tuple(NutrientTarget(bound['nutrient'],
            Fraction(bound['lower_n'], bound['lower_d']) if bound['lower_n'] is not None else None,
            Fraction(bound['upper_n'], bound['upper_d']) if bound['upper_n'] is not None else None) for bound in bounds)
        return StoredTargetSet(NutritionTargetSet(row['id'], row['owner_id'], row['name'], row['period'], targets),
                               row['revision'], _time(row['created_at']), _time(row['updated_at']))

    def _validate(self, targets, actor):
        if not isinstance(targets, NutritionTargetSet):
            raise ValueError('A validated NutritionTargetSet is required.')
        if targets.owner_id != actor:
            raise TargetAccessError('Target set not found.')
        for target in targets.targets:
            for value in (target.lower, target.upper):
                if value is not None and max(value.numerator, value.denominator) > MAX_INTEGER:
                    raise ValueError('Target precision exceeds SQLite integer capacity; no rounding was applied.')

    def _write_bounds(self, conn, targets):
        """Write complete child rows inside the parent's transaction."""
        conn.executemany('INSERT INTO nutrition_target_bounds VALUES (?, ?, ?, ?, ?, ?)', [
            (targets.id, target.nutrient,
             target.lower.numerator if target.lower is not None else None,
             target.lower.denominator if target.lower is not None else None,
             target.upper.numerator if target.upper is not None else None,
             target.upper.denominator if target.upper is not None else None) for target in targets.targets])

    def create(self, targets, *, acting_owner_id):
        """Save explicit bounds atomically, without activating them for any plan."""
        with self._connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            actor = self._actor(conn, acting_owner_id)
            self._validate(targets, actor)
            now = _stamp(self._clock())
            conn.execute('INSERT INTO nutrition_target_sets VALUES (?, ?, ?, ?, ?, ?, ?)',
                         (targets.id, actor, targets.name, targets.period, 1, now, now))
            self._write_bounds(conn, targets)
            return self._stored(conn, self._row(conn, targets.id, actor))

    def get(self, identity, *, acting_owner_id, connection=None):
        with self._read(connection) as conn:
            actor = self._actor(conn, acting_owner_id)
            return self._stored(conn, self._row(conn, identity, actor))

    def list_owned(self, *, acting_owner_id, connection=None):
        with self._read(connection) as conn:
            actor = self._actor(conn, acting_owner_id)
            rows = conn.execute('SELECT * FROM nutrition_target_sets WHERE owner_id = ? ORDER BY name, id', (actor,)).fetchall()
            return tuple(self._stored(conn, row) for row in rows)

    def _editable(self, conn, identity, actor, revision):
        if type(revision) is not int or not 0 < revision <= MAX_INTEGER:
            raise ValueError('Expected revision must be a positive supported integer.')
        row = self._row(conn, identity, actor)
        if row is None:
            raise TargetAccessError('Target set not found.')
        if row['revision'] != revision:
            raise TargetRevisionError('Target set changed. Reload and review before saving or deleting.')
        return row

    def update(self, targets, *, acting_owner_id, expected_revision):
        """Replace the complete set after an owner and optimistic revision check."""
        with self._connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            actor = self._actor(conn, acting_owner_id)
            self._validate(targets, actor)
            row = self._editable(conn, targets.id, actor, expected_revision)
            if expected_revision == MAX_INTEGER:
                raise ValueError('Target revision exceeds SQLite integer capacity.')
            now = _stamp(self._clock())
            if now < row['updated_at']:
                raise ValueError('Target update clock cannot move backwards.')
            conn.execute('UPDATE nutrition_target_sets SET name = ?, period = ?, revision = revision + 1, '
                         'updated_at = ? WHERE id = ? AND owner_id = ?',
                         (targets.name, targets.period, now, targets.id, actor))
            conn.execute('DELETE FROM nutrition_target_bounds WHERE target_set_id = ?', (targets.id,))
            self._write_bounds(conn, targets)
            return self._stored(conn, self._row(conn, targets.id, actor))

    def delete(self, identity, *, acting_owner_id, expected_revision):
        """Delete only the expected owned revision; plans and evidence are preserved."""
        with self._connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            actor = self._actor(conn, acting_owner_id)
            self._editable(conn, identity, actor, expected_revision)
            conn.execute('DELETE FROM nutrition_target_sets WHERE id = ? AND owner_id = ?', (identity.strip(), actor))
