# Simple observed-product grocery list

Open **Simple grocery list** in navigation or from the shopping-store page.
`/grocery-list` works independently of recipes, pantry mappings and local product
imports. It is fixed to Mountain View Walmart, Open Prices location 3984.

## Use

1. Click **Fetch observed product catalog**. The app retrieves non-discounted USD
   observations from Open Prices, not Walmart's full inventory. This does not
   create product/price records in the application database.
2. Search product names, package labels or barcodes. Each barcode appears once,
   using its latest eligible source date. Multiple observations are history, not
   distinct shelf products. Same-date price conflicts cannot be selected.
3. Choose products and whole quoted-item quantities from 1 to 99. Confirm package
   details in the linked source record; missing size information is not filled in.
   Per-weight and unsupported observations are excluded, not silently converted.
4. Set the visible maximum age. The default on this page is 30 days, separate
   from recipe/planner policies. Apply a changed age before selecting older rows.
   Stale/conflicting rows are disabled and rejected again by the server.
5. Click **Calculate grocery list**. The result shows selected product names,
   counts, observed unit prices, dates, line estimates and an exact-cents subtotal.
   No additional tax, deposits, shipping or fees are added; promotions and
   availability are not calculated. Source amounts are not independently verified
   as pre-tax. Check the evidence.
6. Print the resulting list or use temporary checkboxes while shopping. Changing
   selections marks the existing summary outdated until recalculated. Printing
   retains store/source/date/estimate context and hides the product-picker UI.

Only barcode/count selections are remembered in browser localStorage, scoped to
the database/profile/store. Quotes and totals are never taken from localStorage.
Unavailable remembered products are reported and not included in a new estimate.
The list is not saved as a database record, and purchases never consume pantry
stock. Browser storage may be unavailable; the server form remains usable.

## Fetch and calculation safeguards

`ProductCatalogClient` requests sequential pages of 100 observations, with a hard
cap of ten pages / 1,000 rows, a 512 KiB per-response read cap and the existing
verified HTTPS/socket timeout. No redirects, retries, bulk exports or background
polling. A 15-minute per-process memory cache avoids repeated fetches. Reaching
the page cap is explicitly labeled incomplete; page failures and inconsistent
pagination do not publish partial data as complete.

Parsing reuses the existing fixed-store validation. Unsupported location/currency,
discounted/duplicate source records, invalid prices/dates/barcodes and unsupported
unit bases are excluded. This remains partial crowdsourced data even when every
returned page has been fetched; no inventory guarantee is inferred.

`calculate_list` permits at most 100 selected products, validates quantities and
age again, and calculates from server-held integer cents. Signed forms bind the
actor, action and current catalog fingerprint. Client-supplied prices/totals are
ignored; unknown products, changed catalogs and expired caches cannot be priced
by an old form. No subtotal is rendered for a rejected selection.

## Attribution and verification

Data: **Open Prices / Open Food Facts**, ODbL. Source links and attribution appear
on the picker and printable list. See the [official data guidance](https://openfoodfacts.github.io/open-prices/guides/data/)
before distributing a combined database. No data is uploaded.

Twelve new fixture-based checks cover exact totals, latest-date deduplication,
conflicting prices, age/count/identity validation, full pagination/cache reuse,
caps, incomplete failures, read-only HTTP flow, untrusted browser prices, empty
data, source failures, escaping and legacy setup. JavaScript passes Node's syntax
check; browser persistence/filter/print review remains pending. Tests use
disposable databases and mocked network responses.

All 765 tests passed on November 29, 2026. Existing Pydantic field-attribute
warnings remain. No new dependency, paid service or database migration was needed.

Live everyday-app verification retrieved 467 eligible source observations, grouped
them into 283 products, and offered 34 under the visible 30-day age policy. An
unsaved two-product selection returned a $17.02 estimate. This was a point-in-time
read-only HTTP check, not a saved user list or current checkout-price guarantee.

```sh
node --check static/simple_grocery.js
.venv/bin/python -B -m unittest discover -s tests -p 'test_simple_grocery.py' -v
.venv/bin/python -B -m unittest discover -s tests -v
```
