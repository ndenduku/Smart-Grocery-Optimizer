"""Explicit owner-scoped profiles and revision-bound manual ingredient reviews."""
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json

from catalog_repository import _stamp, _time
from dietary import DietaryProfile, IngredientIdentitySnapshot, IngredientPreference, RecipeIngredientReview
from ingredients import IngredientRepository
from recipe_repository import RecipeRepository, StoredRecipe


MAX_INTEGER = 2**63 - 1


class DietaryAccessError(LookupError):
    """The profile or visible recipe is absent in the actor's scope."""


class DietaryRevisionError(ValueError):
    """The profile, recipe, ingredient description or review changed during editing."""


@dataclass(frozen=True)
class StoredDietaryProfile:
    profile: DietaryProfile
    revision: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class StoredIngredientReview:
    review: RecipeIngredientReview
    revision: int
    reviewed_at: datetime


@dataclass(frozen=True)
class IngredientReviewContext:
    recipe: StoredRecipe
    catalog: dict[str, IngredientIdentitySnapshot]
    latest: StoredIngredientReview | None


class DietaryRepository:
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
            raise DietaryAccessError('Record not found.')
        actor = actor.strip()
        if conn.execute('SELECT 1 FROM recipe_owners WHERE id = ?', (actor,)).fetchone() is None:
            raise DietaryAccessError('Record not found.')
        return actor

    def _revision(self, value, *, allow_zero=False):
        minimum = 0 if allow_zero else 1
        if type(value) is not int or not minimum <= value <= MAX_INTEGER:
            raise ValueError('Expected revision is outside supported integer capacity.')

    def _profile_row(self, conn, identity, actor):
        if not isinstance(identity, str) or not identity.strip():
            raise ValueError('Profile ID is required.')
        return conn.execute('SELECT * FROM dietary_profiles WHERE id = ? AND owner_id = ?', (identity.strip(), actor)).fetchone()

    def _stored_profile(self, conn, row):
        if row is None:
            return None
        choices = conn.execute('SELECT ingredient_id, choice FROM dietary_profile_choices WHERE profile_id = ?', (row['id'],)).fetchall()
        profile = DietaryProfile(row['id'], row['owner_id'], row['name'],
            tuple(item['ingredient_id'] for item in choices if item['choice'] == 'exclude'),
            tuple(IngredientPreference(item['ingredient_id'], item['choice']) for item in choices if item['choice'] != 'exclude'))
        return StoredDietaryProfile(profile, row['revision'], _time(row['created_at']), _time(row['updated_at']))

    def _validate_profile(self, conn, profile, actor):
        if not isinstance(profile, DietaryProfile):
            raise ValueError('A validated DietaryProfile is required.')
        if profile.owner_id != actor:
            raise DietaryAccessError('Profile not found.')
        ids = (*profile.excluded_ids, *(item.ingredient_id for item in profile.preferences))
        for identity in ids:
            if conn.execute('SELECT 1 FROM ingredients WHERE id = ?', (identity,)).fetchone() is None:
                raise ValueError('A selected canonical ingredient is unavailable. Reload and review.')

    def _write_choices(self, conn, profile):
        rows = [(profile.id, identity, 'exclude') for identity in profile.excluded_ids]
        rows.extend((profile.id, item.ingredient_id, item.choice) for item in profile.preferences)
        conn.executemany('INSERT INTO dietary_profile_choices VALUES (?, ?, ?)', rows)

    def create(self, profile, *, acting_owner_id):
        """Store an explicitly entered profile; never activate it for any plan."""
        with self._connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            actor = self._actor(conn, acting_owner_id)
            self._validate_profile(conn, profile, actor)
            now = _stamp(self._clock())
            conn.execute('INSERT INTO dietary_profiles VALUES (?, ?, ?, ?, ?, ?)', (profile.id, actor, profile.name, 1, now, now))
            self._write_choices(conn, profile)
            return self._stored_profile(conn, self._profile_row(conn, profile.id, actor))

    def get(self, identity, *, acting_owner_id, connection=None):
        with self._read(connection) as conn:
            actor = self._actor(conn, acting_owner_id)
            return self._stored_profile(conn, self._profile_row(conn, identity, actor))

    def list_owned(self, *, acting_owner_id, connection=None):
        with self._read(connection) as conn:
            actor = self._actor(conn, acting_owner_id)
            rows = conn.execute('SELECT * FROM dietary_profiles WHERE owner_id = ? ORDER BY name, id', (actor,)).fetchall()
            return tuple(self._stored_profile(conn, row) for row in rows)

    def _editable(self, conn, identity, actor, revision):
        self._revision(revision)
        row = self._profile_row(conn, identity, actor)
        if row is None:
            raise DietaryAccessError('Profile not found.')
        if row['revision'] != revision:
            raise DietaryRevisionError('Profile changed. Reload and review before saving or deleting.')
        return row

    def update(self, profile, *, acting_owner_id, expected_revision):
        """Replace profile choices atomically after owner/revision checks."""
        with self._connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            actor = self._actor(conn, acting_owner_id)
            self._validate_profile(conn, profile, actor)
            row = self._editable(conn, profile.id, actor, expected_revision)
            if expected_revision == MAX_INTEGER:
                raise ValueError('Profile revision exceeds SQLite capacity.')
            now = _stamp(self._clock())
            if now < row['updated_at']:
                raise ValueError('Profile clock cannot move backwards.')
            conn.execute('UPDATE dietary_profiles SET name = ?, revision = revision + 1, updated_at = ? WHERE id = ? AND owner_id = ?',
                         (profile.name, now, profile.id, actor))
            conn.execute('DELETE FROM dietary_profile_choices WHERE profile_id = ?', (profile.id,))
            self._write_choices(conn, profile)
            return self._stored_profile(conn, self._profile_row(conn, profile.id, actor))

    def delete(self, identity, *, acting_owner_id, expected_revision):
        with self._connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            actor = self._actor(conn, acting_owner_id)
            self._editable(conn, identity, actor, expected_revision)
            conn.execute('DELETE FROM dietary_profiles WHERE id = ? AND owner_id = ?', (identity.strip(), actor))

    def _stored_review(self, row):
        if row is None:
            return None
        review = RecipeIngredientReview(row['recipe_id'], row['recipe_revision'], row['owner_id'],
            tuple(IngredientIdentitySnapshot(**item) for item in json.loads(row['ingredients_json'])),
            bool(row['reviewed_complete']), row['review_note'], tuple(json.loads(row['unresolved_ids_json'])),
            tuple(json.loads(row['unresolved_notes_json'])))
        return StoredIngredientReview(review, row['revision'], _time(row['reviewed_at']))

    def review_context(self, recipe_id, *, acting_owner_id, connection=None, as_of=None):
        """Read only this actor's latest review and currently visible recipe/catalog."""
        with self._read(connection) as conn:
            actor = self._actor(conn, acting_owner_id)
            recipe = RecipeRepository(self._connection).get(recipe_id, acting_owner_id=actor, connection=conn)
            if recipe is None:
                raise DietaryAccessError('Recipe not found.')
            ids = {line.quantity.ingredient_id for line in recipe.recipe.ingredients}
            catalog = {item.id: IngredientIdentitySnapshot(item.id, item.name, item.preparation_state)
                       for item in IngredientRepository(self._connection).list_ingredients(connection=conn) if item.id in ids}
            sql = 'SELECT * FROM recipe_ingredient_reviews WHERE owner_id = ? AND recipe_id = ? '
            parameters = [actor, recipe.recipe.id]
            if as_of is not None:
                sql += 'AND reviewed_at <= ? '
                parameters.append(_stamp(as_of))
            row = conn.execute(sql + 'ORDER BY revision DESC LIMIT 1', parameters).fetchone()
            return IngredientReviewContext(recipe, catalog, self._stored_review(row))

    def save_review(self, review, *, acting_owner_id, expected_revision):
        """Append evidence only if recipe, descriptions and previous review still match."""
        if not isinstance(review, RecipeIngredientReview):
            raise ValueError('Explicit RecipeIngredientReview evidence is required.')
        self._revision(expected_revision, allow_zero=True)
        self._revision(review.recipe_revision)
        if expected_revision == MAX_INTEGER:
            raise ValueError('Review revision exceeds SQLite capacity.')
        with self._connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            actor = self._actor(conn, acting_owner_id)
            if review.reviewer_owner_id != actor:
                raise DietaryAccessError('Review not found.')
            current = self.review_context(review.recipe_id, acting_owner_id=actor, connection=conn)
            previous = current.latest.revision if current.latest else 0
            listed_ids = {line.quantity.ingredient_id for line in current.recipe.recipe.ingredients}
            if (previous != expected_revision or current.recipe.revision != review.recipe_revision or
                    set(current.catalog) != listed_ids or
                    tuple(sorted(current.catalog.values(), key=lambda item: item.ingredient_id)) != review.ingredients):
                raise DietaryRevisionError('Recipe, ingredient descriptions or review changed. Reload and review again.')
            now = _stamp(self._clock())
            if current.latest and now < _stamp(current.latest.reviewed_at):
                raise ValueError('Review clock cannot move backwards.')
            conn.execute('INSERT INTO recipe_ingredient_reviews VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                (actor, review.recipe_id, previous + 1, review.recipe_revision,
                 json.dumps([asdict(item) for item in review.ingredients], sort_keys=True), int(review.reviewed_complete),
                 review.review_note, json.dumps(review.unresolved_ids), json.dumps(review.unresolved_notes), now))
            return self._stored_review(conn.execute('SELECT * FROM recipe_ingredient_reviews WHERE owner_id = ? '
                'AND recipe_id = ? AND revision = ?', (actor, review.recipe_id, previous + 1)).fetchone())
