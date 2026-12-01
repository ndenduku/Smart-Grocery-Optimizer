"""Immutable store/package catalog and append-only, historically scoped prices.

The injected clock timestamps storage, independently of source-declared times.
No import-time I/O, external calls, implicit database selection, or migration.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from products import Money, PriceObservation, ProductPackage, Store, assess_price
from quantities import Quantity


MAX_INTEGER = 2**63 - 1


class CatalogReferenceError(LookupError):
    """The selected store or store-scoped product is unavailable."""


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be nonempty text.")
    return value.strip()


def _stamp(value):
    """Fixed-width UTC microseconds keep stored time ordering exact and portable."""
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("A timezone-aware datetime is required.")
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


@dataclass(frozen=True)
class StoredPriceObservation:
    observation: PriceObservation
    stored_at: datetime


@dataclass(frozen=True)
class CatalogPriceSelection:
    """Retain the newest known quote's rejection reason instead of hiding it."""

    state: str
    record: StoredPriceObservation | None

    @property
    def usable_observation(self):
        return self.record.observation if self.state == "fresh" and self.record is not None else None


class CatalogRepository:
    def __init__(self, connection_factory, *, clock=None):
        self._connection = connection_factory
        self._clock = clock if clock is not None else lambda: datetime.now(timezone.utc)

    @contextmanager
    def _read_connection(self, connection):
        """Allow shopping services to share a read snapshot without nested BEGIN."""
        if connection is not None:
            if not connection.in_transaction:
                raise ValueError("A shared connection requires an active transaction.")
            yield connection
        else:
            with self._connection() as conn:
                conn.execute("BEGIN")
                yield conn

    def _store(self, conn, store_id):
        store_id = _text(store_id, "Store ID")
        row = conn.execute("SELECT * FROM stores WHERE id = ?", (store_id,)).fetchone()
        if row is None:
            raise CatalogReferenceError("Store not found.")
        return row

    def _product(self, conn, product_id, store_id):
        store_id = _text(store_id, "Store ID")
        self._store(conn, store_id)
        product_id = _text(product_id, "Product ID")
        return conn.execute("SELECT * FROM products WHERE id = ? AND store_id = ?",
                            (product_id, store_id)).fetchone()

    def _read_product(self, row):
        return ProductPackage(row["id"], row["store_id"], row["name"],
                              Quantity(row["ingredient_id"], row["dimension"], row["quantity_ticks"]),
                              row["mapping_note"], row["mapping_source"], _time(row["reviewed_at"]))

    def _read_price(self, row):
        observation = PriceObservation(
            row["id"], row["store_id"], row["product_id"],
            Quantity(row["ingredient_id"], row["dimension"], row["quantity_ticks"]),
            Money(row["price_cents"], row["currency"]), row["status"], row["source"], row["source_reference"],
            _time(row["observed_at"]), _time(row["recorded_at"]),
            _time(row["valid_until"]) if row["valid_until"] else None, row["price_basis"])
        return StoredPriceObservation(observation, _time(row["stored_at"]))

    def create_store(self, store: Store):
        """Persist a specific immutable location; never overwrite an existing ID."""
        if not isinstance(store, Store):
            raise ValueError("A validated Store is required.")
        with self._connection() as conn:
            conn.execute("INSERT INTO stores (id, name, location, currency, stored_at) VALUES (?, ?, ?, ?, ?)",
                         (store.id, store.name, store.location, store.currency, _stamp(self._clock())))
        return store

    def get_store(self, store_id, *, connection=None):
        """Read one explicit store; absence is an actionable reference error."""
        with self._read_connection(connection) as conn:
            row = self._store(conn, store_id)
            return Store(row["id"], row["name"], row["location"], row["currency"])

    def list_stores(self, *, connection=None):
        """List registered locations without mutating catalog or clock state."""
        with self._read_connection(connection) as conn:
            return tuple(Store(row["id"], row["name"], row["location"], row["currency"])
                         for row in conn.execute("SELECT * FROM stores ORDER BY name, location, id"))

    def create_product(self, product: ProductPackage):
        """Store a reviewed package with canonical ingredient and store references."""
        if not isinstance(product, ProductPackage) or product.contents.ticks > MAX_INTEGER:
            raise ValueError("A validated product with a supported integer quantity is required.")
        with self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            store = self._store(conn, product.store_id)
            stored_at = _stamp(self._clock())
            if stored_at < store["stored_at"]:
                raise ValueError("Product storage time cannot precede store registration.")
            conn.execute("""INSERT INTO products (id, store_id, name, ingredient_id, quantity_ticks,
                dimension, mapping_note, mapping_source, reviewed_at, stored_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                         (product.id, product.store_id, product.name, product.contents.ingredient_id,
                          product.contents.ticks, product.contents.dimension, product.mapping_note,
                          product.mapping_source, _stamp(product.reviewed_at), stored_at))
        return product

    def get_product(self, product_id, *, store_id, connection=None):
        """Get a package only in its explicit store context; wrong-store IDs look absent."""
        with self._read_connection(connection) as conn:
            row = self._product(conn, product_id, store_id)
            return self._read_product(row) if row is not None else None

    def list_products(self, *, store_id, ingredient_id=None, as_of=None, connection=None):
        """List this store's packages, optionally filtered by canonical ingredient."""
        store_id = _text(store_id, "Store ID")
        with self._read_connection(connection) as conn:
            self._store(conn, store_id)
            sql, parameters = "SELECT * FROM products WHERE store_id = ?", [store_id]
            if ingredient_id is not None:
                sql += " AND ingredient_id = ?"
                parameters.append(_text(ingredient_id, "Ingredient ID"))
            if as_of is not None:
                sql += " AND reviewed_at <= ? AND stored_at <= ?"
                parameters.extend((_stamp(as_of), _stamp(as_of)))
            rows = conn.execute(sql + " ORDER BY name, id", parameters).fetchall()
            return tuple(self._read_product(row) for row in rows)

    def append_price(self, observation: PriceObservation) -> StoredPriceObservation:
        """Append one quote through the same atomic path as a reviewed batch."""
        return self.append_prices((observation,))[0]

    def append_prices(self, observations):
        """Save a bounded batch atomically; any rejected row rolls back all rows."""
        observations = tuple(observations)
        if not 1 <= len(observations) <= 100:
            raise ValueError("Import between 1 and 100 price observations.")
        for observation in observations:
            if not isinstance(observation, PriceObservation):
                raise ValueError("A validated PriceObservation is required.")
            if max(observation.price.amount_cents, observation.package_contents.ticks) > MAX_INTEGER:
                raise ValueError("Price or package quantity exceeds SQLite's integer capacity.")
        with self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            return tuple(self._append_price(conn, observation) for observation in observations)

    def _append_price(self, conn, observation):
        """Validate immutable package basis and append within the caller's transaction."""
        product = self._product(conn, observation.product_id, observation.store_id)
        if product is None:
            raise CatalogReferenceError("Product not found in selected store.")
        if self._read_product(product).contents != observation.package_contents:
            raise ValueError("Price package basis does not match the immutable product.")
        stored_at = _stamp(self._clock())
        if stored_at < product["stored_at"]:
            raise ValueError("Price storage time cannot precede product registration.")
        conn.execute("""INSERT INTO price_observations
            (id, product_id, store_id, ingredient_id, quantity_ticks, dimension, price_cents,
             currency, status, source, source_reference, price_basis, observed_at, recorded_at,
             stored_at, valid_until) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                     (observation.id, observation.product_id, observation.store_id,
                      observation.package_contents.ingredient_id, observation.package_contents.ticks,
                      observation.package_contents.dimension, observation.price.amount_cents,
                      observation.price.currency, observation.status, observation.source,
                      observation.source_reference, observation.price_basis, _stamp(observation.observed_at),
                      _stamp(observation.recorded_at), stored_at,
                      _stamp(observation.valid_until) if observation.valid_until else None))
        return self._read_price(conn.execute("SELECT * FROM price_observations WHERE id = ?",
                                             (observation.id,)).fetchone())

    def price_history(self, product_id, *, store_id, connection=None):
        """Read all recorded observations in deterministic source/storage chronology."""
        product_id = _text(product_id, "Product ID")
        store_id = _text(store_id, "Store ID")
        with self._read_connection(connection) as conn:
            if self._product(conn, product_id, store_id) is None:
                raise CatalogReferenceError("Product not found in selected store.")
            rows = conn.execute("SELECT * FROM price_observations WHERE product_id = ? AND store_id = ? "
                                "ORDER BY observed_at, recorded_at, stored_at, id", (product_id, store_id)).fetchall()
            return tuple(self._read_price(row) for row in rows)

    def select_price(self, product_id, *, store_id, as_of: datetime,
                     max_price_age: timedelta, connection=None) -> CatalogPriceSelection:
        """Assess the newest known quote; never revive superseded old prices."""
        product_id = _text(product_id, "Product ID")
        store_id = _text(store_id, "Store ID")
        assess_price(None, as_of=as_of, max_age=max_price_age)
        cutoff = _stamp(as_of)
        with self._read_connection(connection) as conn:
            product = self._product(conn, product_id, store_id)
            if product is None:
                raise CatalogReferenceError("Product not found in selected store.")
            if product["reviewed_at"] > cutoff or product["stored_at"] > cutoff:
                return CatalogPriceSelection("product_unavailable", None)
            rows = conn.execute("""SELECT * FROM price_observations WHERE product_id = ? AND store_id = ?
                AND observed_at <= ? AND recorded_at <= ? AND stored_at <= ?
                ORDER BY observed_at DESC, recorded_at DESC, stored_at DESC, id LIMIT 2""",
                                (product_id, store_id, cutoff, cutoff, cutoff)).fetchall()
            if not rows:
                return CatalogPriceSelection("unknown", None)
            # Identical chronology cannot establish which independent quote supersedes
            # the other. Keep the estimate unresolved instead of picking a cheap ID.
            times = ("observed_at", "recorded_at", "stored_at")
            if len(rows) > 1 and all(rows[0][field] == rows[1][field] for field in times):
                return CatalogPriceSelection("ambiguous", None)
            record = self._read_price(rows[0])
            assessment = assess_price(record.observation, as_of=as_of, max_age=max_price_age)
            return CatalogPriceSelection(assessment.state, record)

    def latest_eligible(self, product_id, *, store_id, as_of, max_price_age, connection=None):
        """Return only a fresh unambiguous stored quote, retaining its audit timestamp."""
        selection = self.select_price(product_id, store_id=store_id, as_of=as_of,
                                      max_price_age=max_price_age, connection=connection)
        return selection.record if selection.state == "fresh" else None
