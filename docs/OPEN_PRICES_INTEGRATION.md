# Initial Open Prices integration — November 27, 2026

Open **Store catalog → Explore observed Walmart prices** (`/open-prices`). This
version is fixed to Open Prices location 3984 / OSM WAY 29494712, Walmart at
600 Showers Drive, Mountain View, California. It never treats this branch's
observations as West Lafayette prices, current checkout totals or stock guarantees.

## Workflow

1. Click **Fetch observed prices**. A POST with a signed action token performs
   one public read-only request, or reuses the current 15-minute memory cache.
   Ordinary GET pages, startup and saving never fetch data.
2. Explicitly create the source-specific Mountain View local catalog if absent.
   This button writes a store record only when the user chooses it. No existing
   personal/demo store is converted or seeded during development.
3. Add reviewed packages through the normal catalog form. The initial connector
   does not create products, infer ingredients, convert package labels, or save
   provider product descriptions as automatically accepted identities.
4. Choose a reviewed package for an observation and open **Review match**.
   Compare the barcode, source name, source label, proof reference and exact
   usable local contents. Missing package metadata is clearly marked.
5. Confirm the exact package match and regular whole-package pre-tax price basis.
   Decline variable-weight, discounted/member/multibuy, tax-inclusive or otherwise
   unsuitable observations. The app cannot independently establish that basis.
6. Import explicitly. A source-attributed **estimated** price observation is
   appended, then its normal history page opens. Select that store/package in
   shopping estimates or planning under the existing price policies.

The source supplies a date, not a precise observation timestamp. Start-of-day
UTC is used conservatively for existing freshness arithmetic; UI and source
reference disclose day precision. Import time and actual storage time remain
separate. A 13-day-old observation remains stale under a seven-day rule. Users
must deliberately select a longer age if appropriate; no policy is relaxed.

## Resource and integrity boundaries

- One page of at most 20 latest non-discounted USD observations. No bulk scraping,
  pagination loop, credentials, retries, background tasks or paid API.
- HTTPS with hostname/certificate verification, rejected redirects, a 10-second
  socket timeout and a 512 KiB response-read cap. The socket timeout is not a
  guaranteed total wall-clock deadline. On macOS the existing OS CA bundle is
  loaded additively unless `SSL_CERT_FILE` is explicitly configured. No package
  installation or system trust change is made.
- Fetch runs in the server thread pool rather than blocking the async event loop.
  A per-process lock serializes refresh and caches at most one sanitized result
  for 15 minutes. Failures are shown as errors, not zero-price records. Expired
  data cannot authorize imports; restart clears pending reviews and cache.
- The parser independently checks location/OSM identity, USD, non-discount status,
  source identity/proof/barcode, date, exact cents and supported unit basis. Bad,
  duplicate and unsupported records are excluded. Receipt images and contributor
  identities are not fetched separately or retained in the cache.
- Confirmation binds the sanitized observation fingerprint and selected local
  package. Changed source data or package selection needs a fresh review. Packages
  are immutable and must belong to the fixed source store. A conflicting local
  store ID is blocked rather than overwritten.
- A deterministic observation ID prevents re-import of the same source record,
  even when mapped to another package. Source edits/corrections after import do
  not automatically rewrite history; a correction workflow is future scope.

## Attribution and licensing

UI and imported observation sources identify **Open Prices / Open Food Facts**,
link the source record and disclose **ODbL**. See the official
[data/reuse guidance](https://openfoodfacts.github.io/open-prices/guides/data/).
Review obligations before publishing or distributing a combined database.
No data is uploaded, no receipt is contributed, and no endorsement is implied.

## Verification and limits

All 732 tests passed on November 27, including 16 new provider/UI checks. Existing
Pydantic field-attribute warnings remain.

Sixteen fixture-based tests cover parsing/exclusions, exact money, transport caps
and verified TLS, cache reuse/expiry, explicit setup/import, replay/tampering,
wrong packages/stores, read-only browsing, setup gates, provider failures, escaped
content and the resulting shopping estimate/freshness behavior.

A read-only smoke check through the actual client succeeded on November 27,
returning 20 eligible observations, all dated November 14. The first smoke check
identified missing framework-Python CA configuration; the local OS-bundle fix
resolved it with verification enabled. No database was opened in either check.

The new screen still needs manual browser acceptance. Provider coverage is
partial and can change; 20 rows are not a complete store catalog. No claim of
real-time prices, full receipt validation or complete nutritional coverage is made.
The demo stays stopped, OR-Tools inactive and persistent user/demo data unchanged.

```sh
.venv/bin/python -B -m unittest discover -s tests -p 'test_open_prices.py' -v
.venv/bin/python -B -m unittest discover -s tests -v
```
