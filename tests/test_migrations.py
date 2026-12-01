"""Migration rehearsals: every file is disposable and inside the project."""
from contextlib import closing
from pathlib import Path
import os
import runpy
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import migrations
from migrations import Migration, MigrationError


PROJECT_DIR = Path(__file__).resolve().parents[1]


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.current_versions = tuple(m.version for m in migrations.MIGRATIONS)
        # Keep historical runner tests pinned to v1; ingredient tests exercise
        # the complete registry and actual v1-to-v2 upgrade separately.
        manifest = patch.object(migrations, "MIGRATIONS", migrations.MIGRATIONS[:1])
        manifest.start()
        self.addCleanup(manifest.stop)
        temporary = TemporaryDirectory(prefix=".migration-test-", dir=PROJECT_DIR)
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "test.db"

    def legacy_database(self):
        # Rehearse the actual historical schema and demo seeds, not a fake shape.
        with closing(sqlite3.connect(self.path)) as conn:
            conn.executescript((PROJECT_DIR / "schema.sql").read_text())

    def execute(self, sql, parameters=()):
        with closing(sqlite3.connect(self.path)) as conn:
            with conn:
                return conn.execute(sql, parameters).fetchall()

    def test_fresh_initialization_has_no_demo_data(self):
        result = migrations.initialize_database(self.path)
        self.assertEqual((result.state, result.version, result.pending_versions),
                         ("versioned", 1, ()))
        self.assertEqual(self.execute("SELECT COUNT(*) FROM categories"), [(0,)])
        self.assertEqual(self.execute("SELECT COUNT(*) FROM pantry_items"), [(0,)])
        applied = self.execute("SELECT version, name, applied_at FROM schema_migrations")
        self.assertEqual(applied[0][:2], (1, "initial_pantry_schema"))
        self.assertTrue(applied[0][2].endswith("Z"))

    def test_missing_paths_are_not_created(self):
        for operation in (migrations.migration_status, migrations.apply_migrations):
            with self.subTest(operation=operation.__name__):
                with self.assertRaises(sqlite3.OperationalError):
                    operation(self.path)
                self.assertFalse(self.path.exists())

    def test_initialization_refuses_existing_file(self):
        self.path.write_bytes(b"existing contents")
        with self.assertRaises(FileExistsError):
            migrations.initialize_database(self.path)
        self.assertEqual(self.path.read_bytes(), b"existing contents")

    def test_empty_database_can_be_upgraded(self):
        self.path.touch()
        status = migrations.migration_status(self.path)
        self.assertEqual((status.state, status.version, status.pending_versions), ("empty", 0, (1,)))
        self.assertEqual(migrations.apply_migrations(self.path).version, 1)

    def test_legacy_status_is_readonly(self):
        self.legacy_database()
        original = self.path.read_bytes()
        status = migrations.migration_status(self.path)
        self.assertEqual((status.state, status.version, status.pending_versions), ("legacy", 1, (1,)))
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.execute(
            "SELECT name FROM sqlite_master WHERE name = 'schema_migrations'"), [])

    def test_legacy_adoption_preserves_all_records(self):
        self.legacy_database()
        categories = self.execute("SELECT * FROM categories ORDER BY id")
        items = self.execute("SELECT * FROM pantry_items ORDER BY id")
        migrations.apply_migrations(self.path)
        self.assertEqual(self.execute("SELECT * FROM categories ORDER BY id"), categories)
        self.assertEqual(self.execute("SELECT * FROM pantry_items ORDER BY id"), items)
        # The existing database API remains usable after baseline adoption.
        with patch.dict(os.environ, {"SMART_GROCERY_DATABASE_PATH": str(self.path)}):
            db = runpy.run_path(str(PROJECT_DIR / "database.py"))
        self.assertEqual(len(db["list_items"]()), 6)
        self.assertEqual(db["report"]()[1]["matching_items"], 6)

    def test_repeated_upgrade_does_not_rewrite_history(self):
        migrations.initialize_database(self.path)
        original = self.execute("SELECT * FROM schema_migrations")
        for _ in range(2):
            self.assertEqual(migrations.apply_migrations(self.path).pending_versions, ())
        self.assertEqual(self.execute("SELECT * FROM schema_migrations"), original)

    def test_unknown_or_drifted_schemas_are_rejected(self):
        for statement in ("CREATE TABLE unrelated (id INTEGER)",
                          "CREATE TABLE sqliteXextra (id INTEGER)",
                          "ALTER TABLE pantry_items ADD COLUMN surprise TEXT",
                          "CREATE INDEX unexpected_index ON pantry_items(name)"):
            with self.subTest(statement=statement):
                # Start each case with a separate valid legacy file.
                if self.path.exists():
                    self.path.unlink()
                self.legacy_database()
                self.execute(statement)
                original = self.path.read_bytes()
                for operation in (migrations.migration_status, migrations.apply_migrations):
                    with self.assertRaises(MigrationError):
                        operation(self.path)
                self.assertEqual(self.path.read_bytes(), original)

    def test_history_tampering_and_gaps_are_rejected(self):
        for sql in ("UPDATE schema_migrations SET checksum = 'changed'",
                    "UPDATE schema_migrations SET name = 'changed'",
                    "UPDATE schema_migrations SET version = 99",
                    "DELETE FROM schema_migrations"):
            with self.subTest(sql=sql):
                if self.path.exists():
                    self.path.unlink()
                migrations.initialize_database(self.path)
                self.execute(sql)
                with self.assertRaises(MigrationError):
                    migrations.apply_migrations(self.path)

    def test_malformed_tracking_table_is_rejected(self):
        self.legacy_database()
        self.execute("CREATE TABLE schema_migrations (version INTEGER)")
        with self.assertRaises(MigrationError):
            migrations.migration_status(self.path)

    def test_foreign_key_violations_prevent_adoption(self):
        self.legacy_database()
        # This helper connection deliberately leaves FK enforcement off to create
        # a damaged fixture. The migration connection must detect it before writing.
        self.execute("UPDATE pantry_items SET category_id = -1 WHERE id = 1")
        with self.assertRaises(MigrationError):
            migrations.apply_migrations(self.path)
        self.assertEqual(self.execute(
            "SELECT name FROM sqlite_master WHERE name = 'schema_migrations'"), [])

    def test_future_upgrade_and_pending_status(self):
        migrations.initialize_database(self.path)
        second = Migration(2, "category_notes", (
            "ALTER TABLE categories ADD COLUMN notes TEXT",
        ))
        with patch.object(migrations, "MIGRATIONS", migrations.MIGRATIONS + (second,)):
            self.assertEqual(migrations.migration_status(self.path).pending_versions, (2,))
            self.assertEqual(migrations.apply_migrations(self.path).version, 2)
            self.assertEqual(migrations.migration_status(self.path).pending_versions, ())
        # Older application tooling must refuse a newer database version.
        with self.assertRaises(MigrationError):
            migrations.migration_status(self.path)

    def test_failure_rolls_back_schema_data_and_history(self):
        self.legacy_database()
        second = Migration(2, "failing_upgrade", (
            "CREATE TABLE temporary_feature (id INTEGER)",
            "UPDATE categories SET name = 'Changed' WHERE id = 1",
            "INSERT INTO nonexistent_table VALUES (1)",
        ))
        with patch.object(migrations, "MIGRATIONS", migrations.MIGRATIONS + (second,)):
            with self.assertRaises(sqlite3.OperationalError):
                migrations.apply_migrations(self.path)
        self.assertEqual(self.execute("SELECT name FROM categories WHERE id = 1"), [("Grains",)])
        self.assertEqual(self.execute(
            "SELECT name FROM sqlite_master WHERE name IN ('temporary_feature', 'schema_migrations')"), [])
        self.assertEqual(migrations.migration_status(self.path).state, "legacy")

    def test_failed_fresh_initialization_cleans_up_owned_file(self):
        broken = Migration(2, "broken", ("CREATE TABLE invalid (",))
        with patch.object(migrations, "MIGRATIONS", migrations.MIGRATIONS + (broken,)):
            with self.assertRaises(sqlite3.OperationalError):
                migrations.initialize_database(self.path)
        self.assertFalse(self.path.exists())

    def test_failed_upgrade_preserves_existing_version_history(self):
        migrations.initialize_database(self.path)
        history = self.execute("SELECT * FROM schema_migrations")
        second = Migration(2, "broken_after_ddl", (
            "ALTER TABLE categories ADD COLUMN notes TEXT",
            "INSERT INTO nonexistent_table VALUES (1)",
        ))
        with patch.object(migrations, "MIGRATIONS", migrations.MIGRATIONS + (second,)):
            with self.assertRaises(sqlite3.OperationalError):
                migrations.apply_migrations(self.path)
        self.assertEqual(self.execute("SELECT * FROM schema_migrations"), history)
        self.assertEqual(migrations.migration_status(self.path).version, 1)

    def test_noncontiguous_manifest_is_rejected(self):
        self.legacy_database()
        with patch.object(migrations, "MIGRATIONS", (Migration(2, "gap", ()),)):
            with self.assertRaises(MigrationError):
                migrations.apply_migrations(self.path)

    def test_transaction_control_is_rejected_and_rolled_back(self):
        self.legacy_database()
        second = Migration(2, "unsafe_commit", ("COMMIT",))
        with patch.object(migrations, "MIGRATIONS", migrations.MIGRATIONS + (second,)):
            with self.assertRaises(MigrationError):
                migrations.apply_migrations(self.path)
        self.assertEqual(migrations.migration_status(self.path).state, "legacy")

    def test_cli_requires_explicit_database_and_supports_status(self):
        # Subprocesses invoke only migration tooling, never the personal app config.
        command = [sys.executable, "-B", str(PROJECT_DIR / "migrations.py")]
        missing = subprocess.run(command + ["status"], capture_output=True, text=True)
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("--database", missing.stderr)
        self.legacy_database()
        result = subprocess.run(command + ["status", "--database", str(self.path)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"State: legacy; version: 1; pending: {self.current_versions}", result.stdout)


if __name__ == "__main__":
    unittest.main()
