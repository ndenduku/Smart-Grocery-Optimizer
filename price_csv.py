"""Bounded local CSV parsing; no network, database writes or inferred mappings."""
import csv
from io import StringIO
from uuid import NAMESPACE_URL, uuid5

from catalog_web import cents_input, time_input
from catalog_repository import MAX_INTEGER
from products import Money, PriceObservation


COLUMNS = ('product_id', 'price', 'status', 'source', 'source_reference', 'observed_at', 'valid_until')
MAX_CSV = 64000


def preview_prices(text, *, store_id, products, now, batch_id):
    """Resolve only explicitly selected store packages; reject the entire invalid batch."""
    if not isinstance(text, str) or len(text) > MAX_CSV or '\x00' in text:
        raise ValueError('Use CSV text of at most 64,000 characters without NUL characters.')
    reader = csv.DictReader(StringIO(text.lstrip('\ufeff')), strict=True)
    seen, result = set(), []
    try:
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise ValueError('Use the exact CSV header shown below, in the same order.')
        for number, row in enumerate(reader, 2):
            if len(result) >= 100:
                raise ValueError('Import at most 100 rows at a time.')
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f'Row {number}: every column is required (expiry may be blank).')
            row = {key: value.strip() for key, value in row.items()}
            product = products.get(row['product_id'])
            if product is None:
                raise ValueError(f'Row {number}: product is not a reviewed package in this store.')
            if product.id in seen:
                raise ValueError(f'Row {number}: include each product only once per batch.')
            seen.add(product.id)
            try:
                observation = PriceObservation(
                    uuid5(NAMESPACE_URL, f'local-price-csv:{batch_id}:{number}').hex,
                    store_id, product.id, product.contents, Money(cents_input(row['price'])),
                    row['status'], row['source'], row['source_reference'],
                    time_input(row['observed_at']), now,
                    time_input(row['valid_until']) if row['valid_until'] else None)
                if observation.price.amount_cents > MAX_INTEGER:
                    raise ValueError('Price exceeds the database integer capacity.')
            except ValueError as error:
                raise ValueError(f'Row {number}: {error}') from None
            result.append(observation)
    except csv.Error:
        raise ValueError('CSV could not be parsed. Check quotes and comma-separated columns.') from None
    if not result:
        raise ValueError('Include at least one price row after the header.')
    return tuple(result)
