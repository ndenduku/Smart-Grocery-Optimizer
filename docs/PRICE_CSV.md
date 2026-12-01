# Local price CSV import

Store catalog → choose a store → **Import prices from CSV**. Paste the contents
of a local CSV file, preview the rows, then explicitly confirm saving. This is
manually supplied evidence, not automatic Walmart retrieval or a file upload.
No network access, paid service, new dependency or schema migration is involved.

The exact header is:

```csv
product_id,price,status,source,source_reference,observed_at,valid_until
```

Synthetic example (replace the product ID with an existing reviewed package in
your selected store, and use your actual source/date):

```csv
product_id,price,status,source,source_reference,observed_at,valid_until
reviewed-rice-package,4.25,estimated,Manual example,fixture:example,2026-11-27T10:00:00Z,
```

Dates require an explicit timezone. The example is not a current store quote and
will be rejected if its observation time is in the future relative to the app.
Expiry may be blank. Status must be `estimated` or `verified`; verified is a user
provenance declaration, not independent validation. CSV quoting supports sources
containing commas. Prices are USD regular whole-package prices before tax with
at most two decimal places. Promotional, member and variable-weight pricing are
outside this flow. Invalid data must be corrected before saving.

Existing package IDs and names appear on the page. The importer cannot create
products, change package contents, choose ingredients, confirm availability or
convert measurements. First review packages through the existing catalog form.

## Safeguards and responsibilities

- `preview_prices` accepts at most 64,000 characters and 100 rows, resolves only
  store-scoped reviewed products and rejects duplicate products in one batch.
  Unknown products, malformed CSV, invalid/future dates and out-of-range prices
  are rejected. The entire preview is read-only.
- Confirmation is signed for the exact CSV and store under the configured local
  owner. Altering the hidden CSV requires a new preview. Confirmation after an
  application restart requires a fresh preview. These tokens are not login security.
- `CatalogRepository.append_prices` validates and saves the full batch in one
  transaction. A late conflict rolls back earlier inserts. Existing single-price
  entry delegates to the same path.
- Replaying the same confirmation cannot append duplicates: deterministic row
  IDs cause a conflict and rollback. A newly previewed batch has a new identity;
  this is not cross-batch content deduplication. Re-import deliberately only when
  another historical observation is intended.
- Old observation dates remain old; import does not make a stale quote fresh.
  Existing shopping freshness/estimated-price policies still apply. The app's
  actual save time is recorded separately. No earlier history is overwritten.

This is the free local fallback while supported free Walmart API access remains
unestablished. It does not solve the API access dependency.

## Verification

All 716 tests passed on November 27, 2026, including the ten focused import checks.
Existing Pydantic field-attribute warnings remain.

Ten focused tests cover read-only preview, exact cents, append/history behavior,
confirmation and CSV binding, replay, wrong stores, malformed/oversized input,
100-row limits, escaping, legacy setup gates and transaction rollback. Tests use
disposable databases. Manual browser acceptance of this new import screen remains
pending; previous frontend acceptance predates it.

```sh
.venv/bin/python -B -m unittest discover -s tests -p 'test_price_csv.py' -v
.venv/bin/python -B -m unittest discover -s tests -v
```
