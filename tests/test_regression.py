"""Regression checks using disposable databases and in-process HTTP requests."""
import asyncio
import os
from pathlib import Path
import runpy
import sqlite3
import sys
from tempfile import TemporaryDirectory
from types import ModuleType
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

# Load the framework before fixture patch.dict(sys.modules, ...) scopes. Loading
# only a Starlette utility during test discovery otherwise leaves a partial module
# graph: later isolation can reload routing and split the Match enum identities,
# producing false redirects from unrelated routes in the combined test suite.
import fastapi


PROJECT_DIR = Path(__file__).resolve().parents[1]


class PantryRegressionTests(unittest.TestCase):
    def setUp(self):
        # Load a separate module for each test; never import the personal database.
        temporary = TemporaryDirectory(prefix=".db-test-", dir=PROJECT_DIR)
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "test.db"
        with patch.dict(os.environ, {"SMART_GROCERY_DATABASE_PATH": str(self.path)}):
            namespace = runpy.run_path(str(PROJECT_DIR / "database.py"))
        self.db = ModuleType("database")
        self.db.__dict__.update(namespace)
        self.assertEqual(self.db.DATABASE_PATH, self.path)
        self.db.initialize_database()

        # main.py receives this isolated module rather than the normal import.
        with patch.dict(sys.modules, {"database": self.db}):
            self.web = runpy.run_path(str(PROJECT_DIR / "main.py"))

    def request(self, method, path, form=None, query=None):
        """Exercise the real ASGI app without a network server or HTTP client."""
        async def exchange():
            body = urlencode(form or {}).encode()
            messages = []
            delivered = False

            async def receive():
                nonlocal delivered
                if not delivered:
                    delivered = True
                    return {"type": "http.request", "body": body, "more_body": False}
                return {"type": "http.disconnect"}

            async def send(message):
                messages.append(message)

            scope = {
                "type": "http", "asgi": {"version": "3.0"},
                "http_version": "1.1", "method": method, "scheme": "http",
                "path": path, "raw_path": path.encode(), "root_path": "",
                "query_string": urlencode(query or {}).encode(),
                "headers": [(b"host", b"testserver"),
                            (b"content-type", b"application/x-www-form-urlencoded")],
                "server": ("testserver", 80), "client": ("127.0.0.1", 1234),
            }
            await self.web["app"](scope, receive, send)
            start = next(m for m in messages if m["type"] == "http.response.start")
            content = b"".join(m.get("body", b"") for m in messages
                               if m["type"] == "http.response.body")
            return start["status"], dict(start["headers"]), content.decode()

        return asyncio.run(exchange())

    def test_configuration(self):
        for value, expected in (
            (None, PROJECT_DIR / "pantry.db"),
            ("relative.db", PROJECT_DIR / "relative.db"),
            (str(self.path), self.path),
        ):
            with self.subTest(value=value), patch.dict(os.environ, {}, clear=True):
                if value is not None:
                    os.environ["SMART_GROCERY_DATABASE_PATH"] = value
                self.assertEqual(self.db.configured_database_path(), expected)
        for value in ("", "   "):
            with self.subTest(value=value), patch.dict(
                os.environ, {"SMART_GROCERY_DATABASE_PATH": value}
            ):
                with self.assertRaises(ValueError):
                    self.db.configured_database_path()

    def test_missing_database_is_not_created(self):
        # Patch the function's globals because runpy returns a separate mapping.
        missing = self.path.parent / "missing.db"
        with patch.dict(self.db.connection.__wrapped__.__globals__, DATABASE_PATH=missing):
            with self.assertRaises(sqlite3.OperationalError):
                with self.db.connection():
                    pass
        self.assertFalse(missing.exists())

    def test_initialization_refuses_to_overwrite(self):
        original = self.path.read_bytes()
        with self.assertRaises(FileExistsError):
            self.db.initialize_database()
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(len(self.db.list_items()), 6)

    def test_crud_and_sql_parameter_binding(self):
        name = "Rice'); DROP TABLE pantry_items; --"
        self.db.save_item(name, 1, 2.5, "lb", 200)
        item = next(item for item in self.db.list_items() if item["name"] == name)
        self.db.save_item("Updated rice", 1, 3, "lb", 250, item["id"])
        updated = self.db.get_item(item["id"])
        self.assertEqual((updated["name"], updated["quantity"], updated["unit_price_cents"]),
                         ("Updated rice", 3, 250))
        self.db.delete_item(item["id"])
        self.assertIsNone(self.db.get_item(item["id"]))
        self.assertEqual(len(self.db.list_items()), 6)

    def test_database_constraints(self):
        for name, category, quantity, unit, price in (
            ("", 1, 1, "lb", 100), ("Item", -1, 1, "lb", 100),
            ("Item", 1, -1, "lb", 100), ("Item", 1, 1000001, "lb", 100),
            ("Item", 1, 1, "", 100), ("Item", 1, 1, "lb", -1),
            ("Item", 1, 1, "lb", 1.5), ("Item", 1, 1, "lb", 100000001),
        ):
            with self.subTest(values=(name, category, quantity, unit, price)):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.db.save_item(name, category, quantity, unit, price)
        self.assertEqual(len(self.db.list_items()), 6)

    def test_transaction_rollback_and_foreign_keys(self):
        with self.assertRaises(RuntimeError):
            with self.db.connection() as conn:
                self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
                conn.execute("INSERT INTO categories (name) VALUES (?)", ("Temporary",))
                raise RuntimeError("Intentional rollback")
        self.assertEqual(len(self.db.get_categories()), 4)
        with self.assertRaises(sqlite3.IntegrityError):
            with self.db.connection() as conn:
                conn.execute("DELETE FROM categories WHERE id = ?", (1,))

    def test_report_boundaries_and_aggregates(self):
        # Seeded grains cost 129 and 179 cents; both inclusive bounds must match.
        items, stats = self.db.report(category_id=1, min_price=129, max_price=179)
        self.assertEqual({item["name"] for item in items}, {"Brown rice", "Pasta"})
        self.assertEqual(stats["matching_items"], 2)
        self.assertEqual(stats["total_value_cents"], 745)
        self.assertEqual(stats["average_unit_price_cents"], 154)
        items, stats = self.db.report(min_price=1000)
        self.assertEqual(items, [])
        self.assertEqual(stats["matching_items"], 0)
        self.assertEqual(stats["total_value_cents"], 0)
        self.assertIsNone(stats["average_unit_price_cents"])

    def test_pages_render_and_root_redirects(self):
        status, headers, _ = self.request("GET", "/")
        self.assertEqual(status, 303)
        self.assertEqual(headers[b"location"], b"/pantry")
        for path, expected in (("/pantry", "Brown rice"),
                               ("/pantry/new", "Select a category"),
                               ("/reports", "Total estimated value")):
            with self.subTest(path=path):
                status, _, body = self.request("GET", path)
                self.assertEqual(status, 200)
                self.assertIn(expected, body)

    def test_http_crud(self):
        form = dict(name="Test oats", category_id="1", quantity="2", unit="lb",
                    unit_price="1.25")
        status, headers, _ = self.request("POST", "/pantry", form=form)
        self.assertEqual(status, 303)
        self.assertEqual(headers[b"location"], b"/pantry")
        item = next(item for item in self.db.list_items() if item["name"] == "Test oats")
        item_id = item["id"]
        status, _, body = self.request("GET", f"/pantry/{item_id}/edit")
        self.assertEqual(status, 200)
        self.assertIn('value="1.25"', body)
        form.update(name="Edited oats", quantity="3", unit_price="2.50")
        self.assertEqual(self.request("POST", f"/pantry/{item_id}/edit", form=form)[0], 303)
        updated = self.db.get_item(item_id)
        self.assertEqual((updated["name"], updated["quantity"], updated["unit_price_cents"]),
                         ("Edited oats", 3, 250))
        self.assertEqual(self.request("POST", f"/pantry/{item_id}/delete")[0], 303)
        self.assertIsNone(self.db.get_item(item_id))

    def test_invalid_forms_preserve_inventory(self):
        valid = dict(name="Test", category_id="1", quantity="1", unit="lb",
                     unit_price="1.00")
        for field, value in (("name", " "), ("unit", ""), ("category_id", "bad"),
                             ("category_id", "999"), ("quantity", "NaN"),
                             ("quantity", "bad"), ("quantity", "-1"),
                             ("quantity", "1000001"), ("unit_price", "Infinity"),
                             ("unit_price", "1.001"), ("unit_price", "-1")):
            with self.subTest(field=field, value=value):
                status, _, body = self.request("POST", "/pantry", form={**valid, field: value})
                self.assertEqual(status, 400)
                self.assertIn('role="alert"', body)
        self.assertEqual(len(self.db.list_items()), 6)

    def test_missing_item_routes(self):
        for method, suffix in (("GET", "edit"), ("POST", "edit"), ("POST", "delete")):
            with self.subTest(method=method, suffix=suffix):
                self.assertEqual(self.request(method, f"/pantry/999999/{suffix}")[0], 404)

    def test_report_query_validation(self):
        for query in ({"category_id": "bad"}, {"category_id": "999"},
                      {"min_price": "NaN"}, {"max_price": "-1"},
                      {"min_price": "2.00", "max_price": "1.00"}):
            with self.subTest(query=query):
                status, _, body = self.request("GET", "/reports", query=query)
                self.assertEqual(status, 400)
                self.assertIn('role="alert"', body)
        status, _, body = self.request("GET", "/reports", query={"category_id": "1"})
        self.assertEqual(status, 200)
        self.assertIn("Brown rice", body)
        self.assertNotIn("Black beans", body)


class MigratedPantryRegressionTests(PantryRegressionTests):
    """Run the same HTTP/database contract against the latest schema as well."""

    def setUp(self):
        super().setUp()
        import migrations
        migrations.apply_migrations(self.path)


if __name__ == "__main__":
    unittest.main()
