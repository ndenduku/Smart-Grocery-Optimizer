# Explicit SQLite migration workflow

The migration runner is implemented in migrations.py. It is not invoked by app
requests or the existing demonstration initializer. Every command requires an
explicit database path; paths are relative to the terminal's working directory.
This differs from SMART_GROCERY_DATABASE_PATH, whose relative values are resolved
against the project directory.

The commands below are instructions, not a record of execution against a personal
database. Personal database changes and backup creation require separate approval.

## Functions and responsibilities

- `migration_status(path)` opens an existing file read-only, validates schema and
  history, and reports its state, version, and pending upgrades.
- `apply_migrations(path)` opens an existing file read-write, takes a write lock,
  validates it, and applies all pending upgrades in a single transaction.
- `initialize_database(path)` exclusively creates a new file and applies the
  registered migrations. It refuses an existing path and adds no demonstration
  data. Failed initialization removes only the file it just created.

Missing files are never silently created by status or upgrade commands.

## Current version and adoption

Version 1 contains the original categories and pantry_items definitions.
Version 2 adds canonical ingredients, reviewed aliases, and optional exact pantry
mappings. See [INGREDIENT_MODEL.md](INGREDIENT_MODEL.md). It does not backfill or
rewrite legacy pantry records. Version 3 adds local recipe owner namespaces,
owned recipes, ordered ingredient/instruction lines, timestamps, and revisions.
See [RECIPE_STORAGE.md](RECIPE_STORAGE.md). Version 4 adds saved weekly plans and
entries with accepted recipe revisions. See [MEAL_PLANS.md](MEAL_PLANS.md).
Version 5 adds immutable stores/product packages and append-only price observations.
See [CATALOG_STORAGE.md](CATALOG_STORAGE.md). Version 6 adds immutable nutrition
observations and append-only source-selection reviews; see
[NUTRITION_STORAGE.md](NUTRITION_STORAGE.md). Version 7 adds owner-specific
nutrition target sets and exact bound rows; see [TARGET_STORAGE_UI.md](TARGET_STORAGE_UI.md).
Version 8 adds owner-specific ingredient profiles/choices and recipe ingredient
review evidence; see [DIETARY_STORAGE_UI.md](DIETARY_STORAGE_UI.md).
The latest version is 8.
The runner recognizes these states:

| State | Meaning | Upgrade behavior |
| --- | --- | --- |
| empty | Existing empty SQLite file | Create all registered schema versions and history |
| legacy | Recognized original schema without history | Record version 1, then apply versions 2–8 without rewriting pantry records |
| versioned | Recognized schema and verified history | Apply pending versions, or do nothing if current |

History records version, name, checksum, and UTC application time. Legacy status
reports versions 1–8 as pending: version 1 still needs a tracking record even
though its domain tables already exist. Unknown schemas, extra objects, missing or edited
history, newer versions, and integrity/foreign-key failures are rejected.

Schema comparison deliberately ignores formatting and keyword case but is strict
about structural SQL. A semantically equivalent schema written differently may
require manual review; never force adoption by editing its history.

The historical schema.sql and `python database.py` workflow remain available to
create the existing seeded demonstration database. They do not record migration
history. The new initializer creates an empty versioned database with no categories
or pantry records. Category creation and renaming are now available in the UI.
For explicit local owner setup and the first pantry-to-checklist workflow, see
[LOCAL_APP_SETUP.md](LOCAL_APP_SETUP.md). Empty initialization does not seed a demo.

## Commands

Run from the project root. To inspect an explicitly selected existing file:

```sh
.venv/bin/python -B migrations.py status --database development.db
```

To initialize a new empty versioned file:

```sh
.venv/bin/python -B migrations.py init --database development.db
```

After a separately approved backup and migration rehearsal, upgrade that file:

```sh
.venv/bin/python -B migrations.py upgrade --database development.db
```

The tool does not automatically back up a database, downgrade schemas, or migrate
PostgreSQL. Selecting a file explicitly is not a replacement for user approval.

## Adding future versions

Append a Migration with the next consecutive version to MIGRATIONS. Historical
definitions must remain unchanged: their checksums are verified on every run.
Use reviewed individual SQL statements; never use executescript, COMMIT,
ROLLBACK, or PRAGMA in migration statements. The runner owns the transaction.
Each migration must be replayable on a fresh database as well as its supported
predecessor, because schema validation builds an in-memory reference by replay.
Data-dependent transformations may need a separate, reviewed design before this
small runner can support them; do not hide legacy quantity conversions in DDL.

Add tests for fresh initialization, upgrade from the prior version, data retention,
pending status, repeat execution, and failure after both schema and data writes.
Recheck existing HTTP and database regressions.

## Personal-database upgrade and recovery

Before any approved personal-data upgrade:

1. Stop application writes and confirm the exact target path.
2. Obtain approval for backup creation and migration operations.
3. Create a consistent backup with SQLite's backup facility, not an unchecked
   file copy of a live database. Verify the backup's integrity and relationships.
4. Rehearse the upgrade on a safe copy and compare records, reports, and legacy
   quantity/unit meanings. Review all pending SQL.
5. Apply the approved upgrade and verify its history, data, and app behavior.
6. If recovery is necessary, stop writes and obtain approval to restore the
   verified backup with compatible application code. Preserve the failed database
   for diagnosis rather than overwriting it casually.

Transactional rollback protects upgrades that raise before commit. It does not
replace a backup for an unwanted but successfully committed migration.

## Verification

```sh
.venv/bin/python -B -m unittest discover -s tests -v
```

Migration tests create disposable files inside the project and never open the
personal pantry.db. They cover fresh setup, historical adoption, schema drift,
history tampering, future upgrades, and rollback. PostgreSQL behavior, large
datasets, production concurrency, and backup restoration have not been verified.
