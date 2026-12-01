"""Explicit SQLite migrations. Importing this module never opens a database.

Use an explicit path for every operation. App requests do not call this module.
Migration SQL is trusted, reviewed project code, not user-provided input.
"""
import argparse
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3


class MigrationError(ValueError):
    """The database schema or migration history cannot be upgraded safely."""


@dataclass(frozen=True)
class Migration:
    """One immutable upgrade; append new versions instead of editing old ones."""

    version: int
    name: str
    statements: tuple[str, ...]

    @property
    def checksum(self):
        # Include identity and SQL so edits to an applied migration are detected.
        payload = json.dumps((self.version, self.name, self.statements))
        return sha256(payload.encode()).hexdigest()


# Version 1 matches the original schema, without seed data or transaction commands.
# Keep historical statements fixed. Future changes belong in subsequent versions.
MIGRATIONS = (
    Migration(1, "initial_pantry_schema", (
        """CREATE TABLE categories (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL UNIQUE CHECK (length(trim(name)) > 0)
        )""",
        """CREATE TABLE pantry_items (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL CHECK (length(trim(name)) > 0),
            category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE RESTRICT,
            quantity REAL NOT NULL CHECK (quantity >= 0 AND quantity <= 1000000),
            unit TEXT NOT NULL CHECK (length(trim(unit)) > 0),
            unit_price_cents INTEGER NOT NULL CHECK (
                typeof(unit_price_cents) = 'integer' AND unit_price_cents BETWEEN 0 AND 100000000)
        )""",
    )),
    # Add identities and reviewed mappings without rewriting legacy pantry fields.
    Migration(2, "canonical_ingredient_foundation", (
        """CREATE TABLE ingredients (
            id TEXT PRIMARY KEY NOT NULL CHECK (length(trim(id)) > 0),
            name TEXT NOT NULL CHECK (length(trim(name)) > 0),
            preparation_state TEXT NOT NULL DEFAULT 'unspecified'
                CHECK (length(trim(preparation_state)) > 0),
            category_id INTEGER REFERENCES categories(id) ON DELETE RESTRICT
        )""",
        """CREATE TABLE ingredient_aliases (
            id INTEGER PRIMARY KEY,
            ingredient_id TEXT NOT NULL REFERENCES ingredients(id) ON DELETE CASCADE,
            alias TEXT NOT NULL COLLATE NOCASE CHECK (length(trim(alias)) > 0),
            review_note TEXT NOT NULL CHECK (length(trim(review_note)) > 0),
            reviewed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
            UNIQUE (ingredient_id, alias)
        )""",
        """CREATE TABLE pantry_ingredient_mappings (
            pantry_item_id INTEGER PRIMARY KEY REFERENCES pantry_items(id) ON DELETE CASCADE,
            ingredient_id TEXT NOT NULL REFERENCES ingredients(id) ON DELETE RESTRICT,
            quantity_ticks INTEGER NOT NULL CHECK (
                typeof(quantity_ticks) = 'integer' AND quantity_ticks >= 0),
            dimension TEXT NOT NULL CHECK (dimension IN ('mass', 'volume', 'count')),
            review_note TEXT NOT NULL CHECK (length(trim(review_note)) > 0),
            reviewed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
        )""",
        "CREATE INDEX pantry_mapping_ingredient_idx ON pantry_ingredient_mappings(ingredient_id)",
        # Existing forms still update legacy fields. Discard stale reviewed amounts
        # when those fields change rather than guessing how to recalculate them.
        """CREATE TRIGGER invalidate_pantry_ingredient_mapping
            AFTER UPDATE OF name, quantity, unit ON pantry_items
            WHEN OLD.name IS NOT NEW.name OR OLD.quantity IS NOT NEW.quantity
                 OR OLD.unit IS NOT NEW.unit
            BEGIN
                DELETE FROM pantry_ingredient_mappings WHERE pantry_item_id = NEW.id;
            END""",
    )),
    # Owner records are local namespaces, not authentication accounts.
    Migration(3, "owned_recipe_storage", (
        """CREATE TABLE recipe_owners (
            id TEXT PRIMARY KEY NOT NULL CHECK (length(trim(id)) > 0),
            display_name TEXT NOT NULL CHECK (length(trim(display_name)) > 0),
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
        )""",
        """CREATE TABLE recipes (
            id TEXT PRIMARY KEY NOT NULL CHECK (length(trim(id)) > 0),
            owner_id TEXT NOT NULL REFERENCES recipe_owners(id) ON DELETE RESTRICT,
            name TEXT NOT NULL CHECK (length(trim(name)) > 0),
            servings_numerator INTEGER NOT NULL CHECK (
                typeof(servings_numerator) = 'integer' AND servings_numerator > 0),
            servings_denominator INTEGER NOT NULL CHECK (
                typeof(servings_denominator) = 'integer' AND servings_denominator > 0),
            visibility TEXT NOT NULL CHECK (visibility IN ('private', 'public')),
            source_type TEXT NOT NULL CHECK (source_type IN ('custom', 'imported')),
            attribution TEXT NOT NULL CHECK (length(trim(attribution)) > 0),
            source_reference TEXT CHECK (source_reference IS NULL OR length(trim(source_reference)) > 0),
            usage_note TEXT CHECK (usage_note IS NULL OR length(trim(usage_note)) > 0),
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
            source_recorded_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
            revision INTEGER NOT NULL DEFAULT 1 CHECK (typeof(revision) = 'integer' AND revision > 0),
            CHECK (source_type != 'imported' OR (source_reference IS NOT NULL AND usage_note IS NOT NULL)),
            CHECK (visibility != 'public' OR usage_note IS NOT NULL)
        )""",
        """CREATE TABLE recipe_ingredients (
            recipe_id TEXT NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
            position INTEGER NOT NULL CHECK (typeof(position) = 'integer' AND position >= 0),
            ingredient_id TEXT NOT NULL REFERENCES ingredients(id) ON DELETE RESTRICT,
            quantity_ticks INTEGER NOT NULL CHECK (typeof(quantity_ticks) = 'integer' AND quantity_ticks > 0),
            dimension TEXT NOT NULL CHECK (dimension IN ('mass', 'volume', 'count')),
            note TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (recipe_id, position)
        )""",
        """CREATE TABLE recipe_instructions (
            recipe_id TEXT NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
            position INTEGER NOT NULL CHECK (typeof(position) = 'integer' AND position >= 0),
            instruction TEXT NOT NULL CHECK (length(trim(instruction)) > 0),
            PRIMARY KEY (recipe_id, position)
        )""",
        "CREATE INDEX recipes_owner_visibility_idx ON recipes(owner_id, visibility)",
        "CREATE INDEX recipe_ingredient_identity_idx ON recipe_ingredients(ingredient_id)",
    )),
    Migration(4, "weekly_meal_plans", (
        """CREATE TABLE meal_plans (
            id TEXT PRIMARY KEY NOT NULL CHECK (length(trim(id)) > 0),
            owner_id TEXT NOT NULL REFERENCES recipe_owners(id) ON DELETE RESTRICT,
            name TEXT NOT NULL CHECK (length(trim(name)) > 0),
            week_start TEXT NOT NULL CHECK (
                length(week_start) = 10 AND date(week_start) IS NOT NULL
                AND strftime('%w', week_start) = '1'),
            revision INTEGER NOT NULL DEFAULT 1 CHECK (typeof(revision) = 'integer' AND revision > 0),
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
        )""",
        """CREATE TABLE meal_plan_entries (
            plan_id TEXT NOT NULL REFERENCES meal_plans(id) ON DELETE CASCADE,
            day INTEGER NOT NULL CHECK (typeof(day) = 'integer' AND day BETWEEN 0 AND 6),
            slot TEXT NOT NULL CHECK (slot IN ('breakfast', 'lunch', 'dinner', 'snack')),
            recipe_id TEXT NOT NULL REFERENCES recipes(id) ON DELETE RESTRICT,
            recipe_revision INTEGER NOT NULL CHECK (typeof(recipe_revision) = 'integer' AND recipe_revision > 0),
            servings_numerator INTEGER NOT NULL CHECK (typeof(servings_numerator) = 'integer' AND servings_numerator > 0),
            servings_denominator INTEGER NOT NULL CHECK (typeof(servings_denominator) = 'integer' AND servings_denominator > 0),
            PRIMARY KEY (plan_id, day, slot)
        )""",
        "CREATE INDEX meal_plans_owner_week_idx ON meal_plans(owner_id, week_start)",
        "CREATE INDEX meal_plan_recipe_idx ON meal_plan_entries(recipe_id)",
    )),
    Migration(5, "store_product_price_catalog", (
        """CREATE TABLE stores (
            id TEXT PRIMARY KEY NOT NULL CHECK (length(trim(id)) > 0),
            name TEXT NOT NULL CHECK (length(trim(name)) > 0),
            location TEXT NOT NULL CHECK (length(trim(location)) > 0),
            currency TEXT NOT NULL CHECK (currency = 'USD'),
            stored_at TEXT NOT NULL CHECK (length(stored_at) = 27 AND substr(stored_at, 27, 1) = 'Z' AND datetime(stored_at) IS NOT NULL)
        )""",
        """CREATE TABLE products (
            id TEXT PRIMARY KEY NOT NULL CHECK (length(trim(id)) > 0),
            store_id TEXT NOT NULL REFERENCES stores(id) ON DELETE RESTRICT,
            name TEXT NOT NULL CHECK (length(trim(name)) > 0),
            ingredient_id TEXT NOT NULL REFERENCES ingredients(id) ON DELETE RESTRICT,
            quantity_ticks INTEGER NOT NULL CHECK (typeof(quantity_ticks) = 'integer' AND quantity_ticks > 0),
            dimension TEXT NOT NULL CHECK (dimension IN ('mass', 'volume', 'count')),
            mapping_note TEXT NOT NULL CHECK (length(trim(mapping_note)) > 0),
            mapping_source TEXT NOT NULL CHECK (length(trim(mapping_source)) > 0),
            reviewed_at TEXT NOT NULL CHECK (length(reviewed_at) = 27 AND substr(reviewed_at, 27, 1) = 'Z' AND datetime(reviewed_at) IS NOT NULL),
            stored_at TEXT NOT NULL CHECK (length(stored_at) = 27 AND substr(stored_at, 27, 1) = 'Z' AND datetime(stored_at) IS NOT NULL),
            UNIQUE (id, store_id, ingredient_id, quantity_ticks, dimension)
        )""",
        """CREATE TABLE price_observations (
            id TEXT PRIMARY KEY NOT NULL CHECK (length(trim(id)) > 0),
            product_id TEXT NOT NULL,
            store_id TEXT NOT NULL,
            ingredient_id TEXT NOT NULL,
            quantity_ticks INTEGER NOT NULL CHECK (typeof(quantity_ticks) = 'integer' AND quantity_ticks > 0),
            dimension TEXT NOT NULL CHECK (dimension IN ('mass', 'volume', 'count')),
            price_cents INTEGER NOT NULL CHECK (typeof(price_cents) = 'integer' AND price_cents >= 0),
            currency TEXT NOT NULL CHECK (currency = 'USD'),
            status TEXT NOT NULL CHECK (status IN ('estimated', 'verified')),
            source TEXT NOT NULL CHECK (length(trim(source)) > 0),
            source_reference TEXT NOT NULL CHECK (length(trim(source_reference)) > 0),
            price_basis TEXT NOT NULL CHECK (price_basis = 'regular_before_tax'),
            observed_at TEXT NOT NULL CHECK (length(observed_at) = 27 AND substr(observed_at, 27, 1) = 'Z' AND datetime(observed_at) IS NOT NULL),
            recorded_at TEXT NOT NULL CHECK (length(recorded_at) = 27 AND substr(recorded_at, 27, 1) = 'Z' AND datetime(recorded_at) IS NOT NULL AND recorded_at >= observed_at),
            stored_at TEXT NOT NULL CHECK (length(stored_at) = 27 AND substr(stored_at, 27, 1) = 'Z' AND datetime(stored_at) IS NOT NULL),
            valid_until TEXT CHECK (valid_until IS NULL OR (length(valid_until) = 27 AND substr(valid_until, 27, 1) = 'Z' AND datetime(valid_until) IS NOT NULL AND valid_until > observed_at)),
            FOREIGN KEY (product_id, store_id, ingredient_id, quantity_ticks, dimension)
                REFERENCES products(id, store_id, ingredient_id, quantity_ticks, dimension) ON DELETE RESTRICT
        )""",
        "CREATE INDEX products_store_ingredient_idx ON products(store_id, ingredient_id)",
        "CREATE INDEX price_history_idx ON price_observations(store_id, product_id, observed_at, recorded_at, stored_at)",
        # Keep historical identity/basis and observations immutable. Corrections
        # append a new record; a changed package must receive a distinct product ID.
        *(f"""CREATE TRIGGER immutable_{table}_{action.lower()} BEFORE {action} ON {table}
            BEGIN SELECT RAISE(ABORT, 'Catalog records are immutable; append a new record'); END"""
          for table in ("stores", "products", "price_observations") for action in ("UPDATE", "DELETE")),
        # REPLACE may bypass delete triggers when recursive triggers are off.
        # Reject duplicate identities before insertion as well as normal updates.
        *(f"""CREATE TRIGGER immutable_{table}_replace BEFORE INSERT ON {table}
            WHEN EXISTS (SELECT 1 FROM {table} WHERE id = NEW.id)
            BEGIN SELECT RAISE(ABORT, 'Catalog identity already exists'); END"""
          for table in ("stores", "products", "price_observations")),
    )),
)

# This version deliberately fixes its nutrient fields independently of the domain
# registry: future model changes must not alter an applied migration's checksum.
MIGRATIONS += (Migration(6, "reviewed_nutrition_storage", (
    """CREATE TABLE nutrition_observations (
        id TEXT PRIMARY KEY NOT NULL CHECK (length(trim(id)) > 0),
        ingredient_id TEXT NOT NULL REFERENCES ingredients(id) ON DELETE RESTRICT,
        basis_ticks INTEGER NOT NULL CHECK (typeof(basis_ticks) = 'integer' AND basis_ticks > 0),
        dimension TEXT NOT NULL CHECK (dimension IN ('mass', 'volume', 'count')),
        preparation_state TEXT NOT NULL CHECK (length(trim(preparation_state)) > 0
            AND lower(trim(preparation_state)) NOT IN ('unknown', 'unspecified')),
        energy_kcal_n INTEGER, energy_kcal_d INTEGER,
        protein_g_n INTEGER, protein_g_d INTEGER,
        carbohydrate_g_n INTEGER, carbohydrate_g_d INTEGER,
        fat_g_n INTEGER, fat_g_d INTEGER,
        fiber_g_n INTEGER, fiber_g_d INTEGER,
        source TEXT NOT NULL CHECK (length(trim(source)) > 0),
        source_reference TEXT NOT NULL CHECK (length(trim(source_reference)) > 0),
        mapping_note TEXT NOT NULL CHECK (length(trim(mapping_note)) > 0),
        source_version TEXT CHECK (source_version IS NULL OR length(trim(source_version)) > 0),
        observed_at TEXT NOT NULL, recorded_at TEXT NOT NULL, stored_at TEXT NOT NULL,
        UNIQUE (id, ingredient_id),
        CHECK (observed_at <= recorded_at)
        """ + "".join(f", CHECK (({f}_n IS NULL AND {f}_d IS NULL) OR "
                      f"(typeof({f}_n) = 'integer' AND {f}_n >= 0 AND "
                      f"typeof({f}_d) = 'integer' AND {f}_d > 0))"
                      for f in ('energy_kcal', 'protein_g', 'carbohydrate_g', 'fat_g', 'fiber_g'))
        + "".join(f", CHECK (length({f}) = 27 AND substr({f}, 27, 1) = 'Z' "
                  f"AND julianday({f}) IS NOT NULL)"
                  for f in ('observed_at', 'recorded_at', 'stored_at')) + ")",
    """CREATE TABLE nutrition_mapping_reviews (
        ingredient_id TEXT NOT NULL REFERENCES ingredients(id) ON DELETE RESTRICT,
        revision INTEGER NOT NULL CHECK (typeof(revision) = 'integer' AND revision > 0),
        observation_id TEXT NOT NULL,
        ingredient_name TEXT NOT NULL CHECK (length(trim(ingredient_name)) > 0),
        preparation_state TEXT NOT NULL CHECK (length(trim(preparation_state)) > 0),
        review_note TEXT NOT NULL CHECK (length(trim(review_note)) > 0),
        reviewed_at TEXT NOT NULL CHECK (length(reviewed_at) = 27 AND
            substr(reviewed_at, 27, 1) = 'Z' AND julianday(reviewed_at) IS NOT NULL),
        PRIMARY KEY (ingredient_id, revision),
        FOREIGN KEY (observation_id, ingredient_id)
            REFERENCES nutrition_observations(id, ingredient_id) ON DELETE RESTRICT
    )""",
    "CREATE INDEX nutrition_ingredient_idx ON nutrition_observations(ingredient_id, stored_at)",
    *(f"""CREATE TRIGGER immutable_{table}_{action.lower()} BEFORE {action} ON {table}
        BEGIN SELECT RAISE(ABORT, 'Nutrition history is immutable'); END"""
      for table in ('nutrition_observations', 'nutrition_mapping_reviews') for action in ('UPDATE', 'DELETE')),
    """CREATE TRIGGER immutable_nutrition_observations_replace BEFORE INSERT ON nutrition_observations
        WHEN EXISTS (SELECT 1 FROM nutrition_observations WHERE id = NEW.id)
        BEGIN SELECT RAISE(ABORT, 'Nutrition identity already exists'); END""",
    """CREATE TRIGGER immutable_nutrition_mapping_reviews_replace BEFORE INSERT ON nutrition_mapping_reviews
        WHEN EXISTS (SELECT 1 FROM nutrition_mapping_reviews
                     WHERE ingredient_id = NEW.ingredient_id AND revision = NEW.revision)
        BEGIN SELECT RAISE(ABORT, 'Nutrition review already exists'); END""",
)),)

MIGRATIONS += (Migration(7, "owned_nutrition_targets", (
    """CREATE TABLE nutrition_target_sets (
        id TEXT PRIMARY KEY NOT NULL CHECK (length(trim(id)) > 0),
        owner_id TEXT NOT NULL REFERENCES recipe_owners(id) ON DELETE RESTRICT,
        name TEXT NOT NULL CHECK (length(trim(name)) > 0),
        period TEXT NOT NULL CHECK (period IN ('daily', 'weekly')),
        revision INTEGER NOT NULL CHECK (typeof(revision) = 'integer' AND revision > 0),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        CHECK (updated_at >= created_at),
        CHECK (length(created_at) = 27 AND substr(created_at, 27, 1) = 'Z' AND julianday(created_at) IS NOT NULL),
        CHECK (length(updated_at) = 27 AND substr(updated_at, 27, 1) = 'Z' AND julianday(updated_at) IS NOT NULL)
    )""",
    """CREATE TABLE nutrition_target_bounds (
        target_set_id TEXT NOT NULL REFERENCES nutrition_target_sets(id) ON DELETE CASCADE,
        nutrient TEXT NOT NULL CHECK (nutrient IN
            ('energy_kcal', 'protein_g', 'carbohydrate_g', 'fat_g', 'fiber_g')),
        lower_n INTEGER, lower_d INTEGER, upper_n INTEGER, upper_d INTEGER,
        PRIMARY KEY (target_set_id, nutrient),
        CHECK (lower_n IS NOT NULL OR upper_n IS NOT NULL),
        CHECK ((lower_n IS NULL AND lower_d IS NULL) OR
            (typeof(lower_n) = 'integer' AND lower_n >= 0 AND typeof(lower_d) = 'integer' AND lower_d > 0)),
        CHECK ((upper_n IS NULL AND upper_d IS NULL) OR
            (typeof(upper_n) = 'integer' AND upper_n >= 0 AND typeof(upper_d) = 'integer' AND upper_d > 0))
    )""",
    "CREATE INDEX nutrition_target_owner_idx ON nutrition_target_sets(owner_id, name, id)",
)),)

MIGRATIONS += (Migration(8, "owned_dietary_profiles_and_reviews", (
    """CREATE TABLE dietary_profiles (
        id TEXT PRIMARY KEY NOT NULL CHECK (length(trim(id)) > 0),
        owner_id TEXT NOT NULL REFERENCES recipe_owners(id) ON DELETE RESTRICT,
        name TEXT NOT NULL CHECK (length(trim(name)) > 0),
        revision INTEGER NOT NULL CHECK (typeof(revision) = 'integer' AND revision > 0),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        CHECK (updated_at >= created_at)
    )""",
    """CREATE TABLE dietary_profile_choices (
        profile_id TEXT NOT NULL REFERENCES dietary_profiles(id) ON DELETE CASCADE,
        ingredient_id TEXT NOT NULL REFERENCES ingredients(id) ON DELETE RESTRICT,
        choice TEXT NOT NULL CHECK (choice IN ('exclude', 'prefer', 'avoid')),
        PRIMARY KEY (profile_id, ingredient_id)
    )""",
    """CREATE TABLE recipe_ingredient_reviews (
        owner_id TEXT NOT NULL REFERENCES recipe_owners(id) ON DELETE RESTRICT,
        recipe_id TEXT NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
        revision INTEGER NOT NULL CHECK (typeof(revision) = 'integer' AND revision > 0),
        recipe_revision INTEGER NOT NULL CHECK (typeof(recipe_revision) = 'integer' AND recipe_revision > 0),
        ingredients_json TEXT NOT NULL,
        reviewed_complete INTEGER NOT NULL CHECK (typeof(reviewed_complete) = 'integer' AND reviewed_complete IN (0, 1)),
        review_note TEXT NOT NULL CHECK (length(trim(review_note)) > 0),
        unresolved_ids_json TEXT NOT NULL, unresolved_notes_json TEXT NOT NULL,
        reviewed_at TEXT NOT NULL,
        PRIMARY KEY (owner_id, recipe_id, revision)
    )""",
    "CREATE INDEX dietary_profile_owner_idx ON dietary_profiles(owner_id, name, id)",
    # Corrections append a new revision. Recipe deletion may cascade the reviews
    # so adding review evidence never prevents existing recipe-delete workflows.
    """CREATE TRIGGER immutable_recipe_ingredient_reviews_update BEFORE UPDATE ON recipe_ingredient_reviews
        BEGIN SELECT RAISE(ABORT, 'Append a new ingredient review'); END""",
    """CREATE TRIGGER immutable_recipe_ingredient_reviews_replace BEFORE INSERT ON recipe_ingredient_reviews
        WHEN EXISTS (SELECT 1 FROM recipe_ingredient_reviews WHERE owner_id = NEW.owner_id
                     AND recipe_id = NEW.recipe_id AND revision = NEW.revision)
        BEGIN SELECT RAISE(ABORT, 'Ingredient review revision already exists'); END""",
)),)

HISTORY_SQL = """CREATE TABLE schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    checksum TEXT NOT NULL,
    applied_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
)"""


@dataclass(frozen=True)
class MigrationStatus:
    """State is empty, legacy, or versioned; legacy still needs baseline adoption."""

    state: str
    version: int
    pending_versions: tuple[int, ...]


def _connect(path: Path, *, readonly=False):
    # URI mode prevents an incorrect path from silently creating a database.
    mode = "ro" if readonly else "rw"
    conn = sqlite3.connect(path.resolve().as_uri() + f"?mode={mode}", uri=True)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _normalized_sql(sql):
    # Ignore formatting/case outside quoted tokens, preserving literal contents.
    tokens = re.findall(r"'(?:''|[^'])*'|\"(?:\"\"|[^\"])*\"|\w+|[^\s]", sql)
    return tuple(token if token.startswith(("'", '"')) else token.lower()
                 for token in tokens if token != ";")


def _schema(conn):
    """Compare tables, constraints, indexes, triggers, and views, not just columns."""
    return {(kind, name, table): _normalized_sql(sql)
            for kind, name, table, sql in conn.execute(
                "SELECT type, name, tbl_name, sql FROM sqlite_master "
                "WHERE substr(name, 1, 7) != 'sqlite_' AND sql IS NOT NULL"
            )}


def _execute(conn, migration):
    # execute() keeps DDL inside our transaction; executescript() may commit it.
    for statement in migration.statements:
        first = statement.lstrip().split(None, 1)[0].upper()
        if first not in {"CREATE", "ALTER", "DROP", "INSERT", "UPDATE", "DELETE"}:
            raise MigrationError("Migration statements must not control transactions or PRAGMAs.")
        conn.execute(statement)


def _expected_schema(version, *, history):
    # A disposable in-memory reference detects schema drift without touching data.
    with closing(sqlite3.connect(":memory:")) as reference:
        reference.execute("PRAGMA foreign_keys = ON")
        for migration in MIGRATIONS[:version]:
            _execute(reference, migration)
        if history:
            reference.execute(HISTORY_SQL)
        return _schema(reference)


def _inspect(conn):
    """Validate the manifest, schema, history, and data before allowing an upgrade."""
    if not MIGRATIONS or tuple(m.version for m in MIGRATIONS) != tuple(range(1, len(MIGRATIONS) + 1)):
        raise MigrationError("Migration versions must be contiguous, starting at 1.")
    actual = _schema(conn)
    has_history = ("table", "schema_migrations", "schema_migrations") in actual
    if has_history:
        # Validate the tracking table before trusting any values read from it.
        expected_history = _expected_schema(0, history=True)
        if actual.get(("table", "schema_migrations", "schema_migrations")) != next(iter(expected_history.values())):
            raise MigrationError("Unexpected migration tracking table schema.")
        rows = conn.execute("SELECT version, name, checksum FROM schema_migrations ORDER BY version").fetchall()
        if not rows or len(rows) > len(MIGRATIONS):
            raise MigrationError("Empty or unknown migration history.")
        for row, migration in zip(rows, MIGRATIONS):
            if tuple(row) != (migration.version, migration.name, migration.checksum):
                raise MigrationError("Unknown, missing, or modified migration history.")
        version, state = len(rows), "versioned"
    elif not actual:
        version, state = 0, "empty"
    else:
        # Only the recognized legacy schema may be adopted without history.
        version, state = 1, "legacy"
    if actual != _expected_schema(version, history=has_history):
        raise MigrationError("Database schema differs from the supported version.")
    if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise MigrationError("Database integrity check failed.")
    if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise MigrationError("Database contains foreign key violations.")
    # Legacy version 1 is structurally present but still needs its tracking record.
    pending_start = 0 if state == "legacy" else version
    return MigrationStatus(state, version, tuple(m.version for m in MIGRATIONS[pending_start:]))


def migration_status(path: str | Path) -> MigrationStatus:
    """Inspect an existing database through a read-only, consistent snapshot."""
    with closing(_connect(Path(path), readonly=True)) as conn:
        conn.execute("BEGIN")
        return _inspect(conn)


def apply_migrations(path: str | Path) -> MigrationStatus:
    """Atomically apply pending upgrades; never create missing database files."""
    with closing(_connect(Path(path))) as conn:
        # Lock before validation so two upgrade processes cannot race each other.
        conn.execute("BEGIN IMMEDIATE")
        try:
            status = _inspect(conn)
            if status.state != "versioned":
                conn.execute(HISTORY_SQL)
            for migration in MIGRATIONS:
                if status.state == "versioned" and migration.version <= status.version:
                    continue
                # Adoption records version 1 without recreating legacy tables or seeds.
                if not (status.state == "legacy" and migration.version == 1):
                    _execute(conn, migration)
                conn.execute(
                    "INSERT INTO schema_migrations (version, name, checksum) VALUES (?, ?, ?)",
                    (migration.version, migration.name, migration.checksum),
                )
            result = _inspect(conn)
            conn.commit()
            return result
        except BaseException:
            # Roll back schema changes, data changes, and history as one unit.
            conn.rollback()
            raise


def initialize_database(path: str | Path) -> MigrationStatus:
    """Create an empty versioned database, refusing any existing path. No seeds."""
    path = Path(path).resolve()
    # Exclusive creation proves we own this new file before failure cleanup.
    with path.open("xb"):
        pass
    try:
        return apply_migrations(path)
    except BaseException:
        path.unlink()
        raise


def main():
    """Require explicit action and path, with no personal-database default."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("status", "init", "upgrade"))
    parser.add_argument("--database", type=Path, required=True)
    args = parser.parse_args()
    operation = {"status": migration_status, "init": initialize_database,
                 "upgrade": apply_migrations}[args.action]
    try:
        status = operation(args.database)
    except (MigrationError, sqlite3.Error, OSError) as error:
        parser.exit(1, f"Migration failed: {error}\n")
    print(f"State: {status.state}; version: {status.version}; pending: {status.pending_versions}")


if __name__ == "__main__":
    main()
