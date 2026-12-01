"""Small read-only Open Prices client; no import-time I/O or database access."""
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal, DecimalException
import hashlib
import json
import os
from pathlib import Path
import ssl
import sys
from threading import Lock
import time
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler, HTTPSHandler

from products import Store


LOCATION_ID = 3984
STORE = Store('open-prices-walmart-3984', 'Walmart — Mountain View (Open Prices)',
              '600 Showers Drive, Mountain View, CA 94040, United States')
SOURCE = 'Open Prices (Open Food Facts), ODbL'
MAX_BYTES = 524288
MAX_ROWS = 20
TTL = 900


class OpenPricesError(ValueError):
    """A recoverable provider failure that must not become a zero-price result."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise OpenPricesError('Provider redirected the request. No redirect was followed.')


def fetch_public_prices(*, page=1, size=MAX_ROWS):
    """One bounded public GET with a socket timeout; no retries or background work."""
    query = urlencode(dict(location_id=LOCATION_ID, currency='USD', price_is_discounted='false',
                           duplicate_of__isnull='true', order_by='-date', size=size, page=page))
    request = Request('https://prices.openfoodfacts.org/api/v1/prices?' + query,
                      headers={'User-Agent': 'SmartGroceryOptimizer/0.1 (local price review)', 'Accept': 'application/json'})
    try:
        context = ssl.create_default_context()
        # Framework Python on macOS may lack its default CA file. Add the existing
        # OS bundle locally, respecting explicit SSL_CERT_FILE configuration.
        if sys.platform == 'darwin' and 'SSL_CERT_FILE' not in os.environ and Path('/etc/ssl/cert.pem').is_file():
            context.load_verify_locations(cafile='/etc/ssl/cert.pem')
        with build_opener(NoRedirect, HTTPSHandler(context=context)).open(request, timeout=10) as response:
            if response.headers.get_content_type() != 'application/json':
                raise OpenPricesError('Provider did not return JSON.')
            body = response.read(MAX_BYTES + 1)
    except (URLError, TimeoutError, OSError) as error:
        raise OpenPricesError('Open Prices is unavailable. Try again later or use manual prices.') from error
    if len(body) > MAX_BYTES:
        raise OpenPricesError('Provider response exceeded the 512 KiB limit.')
    return body


@dataclass(frozen=True)
class ObservedPrice:
    identity: int
    barcode: str
    name: str
    package_label: str
    cents: int
    observed_date: str
    proof_id: int

    @property
    def reference(self):
        return f'https://prices.openfoodfacts.org/api/v1/prices/{self.identity}'

    @property
    def fingerprint(self):
        return hashlib.sha256(json.dumps(asdict(self), sort_keys=True).encode()).hexdigest()


def parse_prices(body, *, today, max_rows=MAX_ROWS):
    """Validate each observation independently; ambiguous records are excluded."""
    if not isinstance(body, bytes) or len(body) > MAX_BYTES:
        raise OpenPricesError('Provider response exceeded the allowed size.')
    try:
        payload = json.loads(body, parse_float=Decimal)
        rows = payload['items']
        if not isinstance(rows, list) or len(rows) > max_rows:
            raise ValueError
    except (ValueError, KeyError, TypeError, UnicodeError, DecimalException):
        raise OpenPricesError('Provider returned an invalid price response.') from None
    accepted, seen = [], set()
    for row in rows:
        try:
            if not isinstance(row, dict):
                raise ValueError
            identity, proof = row['id'], row['proof_id']
            if type(identity) is not int or identity < 1 or identity in seen:
                raise ValueError
            if type(proof) is not int or proof < 1:
                raise ValueError
            if (type(row.get('location_id')) is not int or row['location_id'] != LOCATION_ID
                    or row.get('currency') != 'USD' or row.get('price_is_discounted') is not False
                    or row.get('duplicate_of') is not None or row.get('type') != 'PRODUCT'
                    or row.get('price_per') not in (None, 'UNIT')):
                raise ValueError
            location = row['location']
            if location.get('osm_id') != 29494712 or location.get('osm_type') != 'WAY':
                raise ValueError
            barcode = row['product_code']
            if not isinstance(barcode, str) or not barcode.isascii() or not barcode.isdigit() or len(barcode) not in (8, 12, 13, 14):
                raise ValueError
            observed = date.fromisoformat(row['date'])
            if observed > today or observed.isoformat() != row['date']:
                raise ValueError
            value = row['price']
            if type(value) not in (int, Decimal):
                raise ValueError
            cents = Decimal(value) * 100
            if not cents.is_finite() or not 0 <= cents <= 100000000 or cents != cents.to_integral_value():
                raise ValueError
            product = row.get('product') or {}
            name = product.get('product_name') or row.get('product_name') or barcode
            label = product.get('quantity') or 'Not supplied — review package evidence'
            if not isinstance(name, str) or not isinstance(label, str) or len(name) > 500 or len(label) > 500:
                raise ValueError
            accepted.append(ObservedPrice(identity, barcode, name, label, int(cents), observed.isoformat(), proof))
            seen.add(identity)
        except (KeyError, ValueError, TypeError, AttributeError, DecimalException):
            continue
    return tuple(accepted), len(rows) - len(accepted)


class OpenPricesClient:
    def __init__(self, *, fetch=fetch_public_prices, monotonic=time.monotonic):
        self.fetch, self.monotonic = fetch, monotonic
        self.lock = Lock()
        self._result, self._expires = None, 0

    def cached(self):
        """Expired or absent data cannot authorize saving a review."""
        with self.lock:
            return self._result if self.monotonic() < self._expires else None

    def refresh(self, *, today):
        # One process-wide client serializes refreshes and reuses data for 15 min.
        with self.lock:
            if self._result is not None and self.monotonic() < self._expires:
                return self._result
            result = parse_prices(self.fetch(), today=today)
            self._result, self._expires = result, self.monotonic() + TTL
            return result
