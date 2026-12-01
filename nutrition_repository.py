"""Explicit nutrition evidence and append-only human source reviews.

All I/O uses an injected connection. Nothing migrates a database or selects a
source automatically. Source times and actual local storage times stay distinct.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from fractions import Fraction

from catalog_repository import _stamp, _time
from ingredients import MissingRecordError, _text
from nutrition import NUTRIENT_UNITS, NutrientValues, NutritionObservation
from quantities import Quantity


MAX_INTEGER = 2**63 - 1


class StaleNutritionReviewError(ValueError):
    """The ingredient or accepted source changed while its form was open."""


@dataclass(frozen=True)
class NutritionReviewSnapshot:
    ingredient_id: str
    name: str
    preparation_state: str
    revision: int


@dataclass(frozen=True)
class StoredNutritionObservation:
    observation: NutritionObservation
    stored_at: datetime


@dataclass(frozen=True)
class NutritionSelection:
    state: str
    record: StoredNutritionObservation | None
    revision: int = 0
    review_note: str | None = None
    reviewed_at: datetime | None = None

    @property
    def usable_observation(self):
        return self.record.observation if self.state == 'selected' else None


class NutritionRepository:
    def __init__(self, connection_factory, *, clock=None):
        self._connection = connection_factory
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    @contextmanager
    def _read(self, connection):
        """Let recipe calculations reuse one snapshot for recipe and evidence."""
        if connection is not None:
            if not connection.in_transaction:
                raise ValueError('A shared connection requires an active transaction.')
            yield connection
        else:
            with self._connection() as conn:
                conn.execute('BEGIN')
                yield conn

    def _ingredient(self, conn, ingredient_id):
        row = conn.execute('SELECT * FROM ingredients WHERE id = ?',
                           (_text(ingredient_id, 'Ingredient ID'),)).fetchone()
        if row is None:
            raise MissingRecordError('Ingredient not found.')
        return row

    def _record(self, row):
        if row is None:
            return None
        values = {field: Fraction(row[field + '_n'], row[field + '_d'])
                  if row[field + '_n'] is not None else None for field in NUTRIENT_UNITS}
        return StoredNutritionObservation(NutritionObservation(
            row['id'], Quantity(row['ingredient_id'], row['dimension'], row['basis_ticks']),
            row['preparation_state'], NutrientValues(**values), row['source'],
            row['source_reference'], row['mapping_note'], _time(row['observed_at']),
            _time(row['recorded_at']), row['source_version']), _time(row['stored_at']))

    def append_observation(self, observation):
        """Store evidence, preserving exact fractions and unknown nutrient fields."""
        if not isinstance(observation, NutritionObservation):
            raise ValueError('A validated NutritionObservation is required.')
        columns, values = [], []
        for field in NUTRIENT_UNITS:
            nutrient = getattr(observation.nutrients, field)
            pair = (nutrient.numerator, nutrient.denominator) if nutrient is not None else (None, None)
            if any(value is not None and value > MAX_INTEGER for value in pair):
                raise ValueError('Nutrient precision exceeds SQLite integer capacity.')
            columns.extend((field + '_n', field + '_d'))
            values.extend(pair)
        if observation.basis.ticks > MAX_INTEGER:
            raise ValueError('Nutrition basis exceeds SQLite integer capacity.')
        with self._connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            ingredient = self._ingredient(conn, observation.basis.ingredient_id)
            if ingredient['preparation_state'] != observation.preparation_state:
                raise ValueError('Observation preparation must match the canonical ingredient exactly.')
            stored_at = _stamp(self._clock())
            # Only fixed internal column names enter SQL; all data is parameterized.
            columns = ['id', 'ingredient_id', 'basis_ticks', 'dimension', 'preparation_state',
                       *columns, 'source', 'source_reference', 'mapping_note', 'source_version',
                       'observed_at', 'recorded_at', 'stored_at']
            values = [observation.id, observation.basis.ingredient_id, observation.basis.ticks,
                      observation.basis.dimension, observation.preparation_state, *values,
                      observation.source, observation.source_reference, observation.mapping_note,
                      observation.source_version, _stamp(observation.observed_at),
                      _stamp(observation.recorded_at), stored_at]
            conn.execute(f"INSERT INTO nutrition_observations ({', '.join(columns)}) "
                         f"VALUES ({', '.join('?' for _ in columns)})", values)
            return StoredNutritionObservation(observation, _time(stored_at))

    def history(self, ingredient_id, *, connection=None):
        """List evidence for review without implying that newest means preferred."""
        with self._read(connection) as conn:
            ingredient = self._ingredient(conn, ingredient_id)
            return tuple(self._record(row) for row in conn.execute(
                'SELECT * FROM nutrition_observations WHERE ingredient_id = ? ORDER BY stored_at, id',
                (ingredient['id'],)))

    def snapshot(self, ingredient_id, *, connection=None):
        with self._read(connection) as conn:
            ingredient = self._ingredient(conn, ingredient_id)
            revision = conn.execute('SELECT coalesce(max(revision), 0) FROM nutrition_mapping_reviews '
                                    'WHERE ingredient_id = ?', (ingredient['id'],)).fetchone()[0]
            return NutritionReviewSnapshot(ingredient['id'], ingredient['name'],
                                           ingredient['preparation_state'], revision)

    def review(self, snapshot, observation_id, *, review_note):
        """Accept one explicitly chosen source, rejecting stale ingredient/review forms."""
        if not isinstance(snapshot, NutritionReviewSnapshot):
            raise ValueError('An explicit review snapshot is required.')
        note = _text(review_note, 'Review note')
        observation_id = _text(observation_id, 'Observation ID')
        with self._connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            if self.snapshot(snapshot.ingredient_id, connection=conn) != snapshot:
                raise StaleNutritionReviewError('Ingredient or source selection changed; review again.')
            row = conn.execute('SELECT * FROM nutrition_observations WHERE id = ? AND ingredient_id = ?',
                               (observation_id, snapshot.ingredient_id)).fetchone()
            if row is None:
                raise MissingRecordError('Observation not found for this ingredient.')
            now = _stamp(self._clock())
            if row['preparation_state'] != snapshot.preparation_state:
                raise ValueError('Selected source preparation no longer matches the ingredient.')
            if any(row[field] > now for field in ('observed_at', 'recorded_at', 'stored_at')):
                raise ValueError('Selected observation is not yet available at the review time.')
            previous = conn.execute('SELECT max(reviewed_at) FROM nutrition_mapping_reviews '
                                    'WHERE ingredient_id = ?', (snapshot.ingredient_id,)).fetchone()[0]
            if previous is not None and now < previous:
                raise ValueError('Review clock cannot move backwards.')
            if snapshot.revision >= MAX_INTEGER:
                raise ValueError('Review revision exceeds SQLite integer capacity.')
            conn.execute('INSERT INTO nutrition_mapping_reviews VALUES (?, ?, ?, ?, ?, ?, ?)',
                         (snapshot.ingredient_id, snapshot.revision + 1, observation_id,
                          snapshot.name, snapshot.preparation_state, note, now))
            return self.select(snapshot.ingredient_id, as_of=_time(now), connection=conn)

    def select(self, ingredient_id, *, as_of, connection=None):
        """Use only an accepted review known at the cutoff; never guess a fallback."""
        cutoff = _stamp(as_of)
        with self._read(connection) as conn:
            ingredient = self._ingredient(conn, ingredient_id)
            review = conn.execute('SELECT * FROM nutrition_mapping_reviews WHERE ingredient_id = ? '
                                  'AND reviewed_at <= ? ORDER BY revision DESC LIMIT 1',
                                  (ingredient['id'], cutoff)).fetchone()
            if review is None:
                return NutritionSelection('unreviewed', None)
            row = conn.execute('SELECT * FROM nutrition_observations WHERE id = ?',
                               (review['observation_id'],)).fetchone()
            state = 'selected'
            if (review['ingredient_name'] != ingredient['name'] or
                    review['preparation_state'] != ingredient['preparation_state']):
                state = 'ingredient_changed'
            elif any(row[field] > cutoff for field in ('observed_at', 'recorded_at', 'stored_at')):
                state = 'observation_unavailable'
            return NutritionSelection(state, self._record(row), review['revision'],
                                      review['review_note'], _time(review['reviewed_at']))
