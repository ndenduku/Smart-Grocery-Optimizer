"""Bounded observed-product catalog and exact, recipe-independent grocery estimates."""
from dataclasses import dataclass
from datetime import date
import hashlib
import json
from threading import Lock
import time

from open_prices import (MAX_BYTES, TTL, ObservedPrice, OpenPricesError,
                         fetch_public_prices, parse_prices)


PAGE_SIZE = 100
MAX_PAGES = 10


@dataclass(frozen=True)
class ObservedProduct:
    observation: ObservedPrice
    conflicting: bool


@dataclass(frozen=True)
class ProductCatalog:
    products: tuple[ObservedProduct, ...]
    fetched_date: str
    observations: int
    excluded: int
    truncated: bool

    @property
    def fingerprint(self):
        return hashlib.sha256(json.dumps((self.fetched_date,
            [(p.observation.fingerprint, p.conflicting) for p in self.products])).encode()).hexdigest()


def group_products(rows):
    """Choose latest source date per barcode; conflicting same-date prices stay unknown."""
    grouped = {}
    for row in rows:
        grouped.setdefault(row.barcode, []).append(row)
    products = []
    for candidates in grouped.values():
        latest = max(row.observed_date for row in candidates)
        current = [row for row in candidates if row.observed_date == latest]
        # Same-price ties use a stable record ID for reference, never a cheaper tie.
        chosen = max(current, key=lambda row: row.identity)
        products.append(ObservedProduct(chosen, len({row.cents for row in current}) > 1))
    return tuple(sorted(products, key=lambda p: (p.observation.name.casefold(), p.observation.barcode)))


class ProductCatalogClient:
    def __init__(self, *, fetch=fetch_public_prices, monotonic=time.monotonic):
        self.fetch, self.monotonic = fetch, monotonic
        self.lock = Lock()
        self._catalog, self._expires = None, 0

    def cached(self):
        with self.lock:
            return self._catalog if self.monotonic() < self._expires else None

    def refresh(self, *, today):
        """Fetch sequentially on explicit request; publish cache only after all pages succeed."""
        with self.lock:
            if self._catalog is not None and self.monotonic() < self._expires:
                return self._catalog
            accepted, seen = [], set()
            excluded = count = 0
            expected_total = expected_pages = None
            for page in range(1, MAX_PAGES + 1):
                body = self.fetch(page=page, size=PAGE_SIZE)
                try:
                    if not isinstance(body, bytes) or len(body) > MAX_BYTES:
                        raise ValueError
                    data = json.loads(body)
                    total, pages, returned_page = data['total'], data['pages'], data['page']
                    if any(type(v) is not int for v in (total, pages, returned_page)) or total < 0 or pages < 1 or returned_page != page:
                        raise ValueError
                    if expected_total is not None and (total, pages) != (expected_total, expected_pages):
                        raise OpenPricesError('The source changed during refresh. Fetch again before relying on this catalog.')
                    expected_total, expected_pages = total, pages
                except (ValueError, KeyError, TypeError, UnicodeError) as error:
                    raise OpenPricesError('Provider returned inconsistent catalog pagination. Try refreshing again.') from error
                rows, rejected = parse_prices(body, today=today, max_rows=PAGE_SIZE)
                count += len(data['items']); excluded += rejected
                for row in rows:
                    if row.identity in seen:
                        excluded += 1
                        continue
                    seen.add(row.identity); accepted.append(row)
                if page >= pages:
                    break
            if expected_pages <= MAX_PAGES and count != expected_total:
                raise OpenPricesError('Provider returned an incomplete catalog. Fetch again; no partial result was accepted.')
            catalog = ProductCatalog(group_products(accepted), today.isoformat(), count, excluded,
                                     expected_pages > MAX_PAGES)
            self._catalog, self._expires = catalog, self.monotonic() + TTL
            return catalog


@dataclass(frozen=True)
class ListLine:
    product: ObservedProduct
    quantity: int

    @property
    def cents(self):
        return self.product.observation.cents * self.quantity


def calculate_list(catalog, selections, *, today, max_age_days):
    """Use only server-held prices and integer quoted-item counts; never browser prices."""
    if type(max_age_days) is not int or not 0 <= max_age_days <= 3650:
        raise ValueError('Choose a maximum price age from 0 to 3650 days.')
    if not 1 <= len(selections) <= 100:
        raise ValueError('Choose between 1 and 100 products.')
    products = {p.observation.barcode: p for p in catalog.products}
    lines, seen = [], set()
    for barcode, quantity in selections:
        product = products.get(barcode)
        if product is None or barcode in seen:
            raise ValueError('Choose each available product only once from the current catalog.')
        if type(quantity) is not int or not 1 <= quantity <= 99:
            raise ValueError('Quantities must be whole item counts from 1 to 99.')
        age = (today - date.fromisoformat(product.observation.observed_date)).days
        if product.conflicting or age < 0 or age > max_age_days:
            raise ValueError('A selected price is conflicting or outside your maximum age. Review the list or change the visible age policy.')
        seen.add(barcode); lines.append(ListLine(product, quantity))
    return tuple(lines), sum(line.cents for line in lines)
