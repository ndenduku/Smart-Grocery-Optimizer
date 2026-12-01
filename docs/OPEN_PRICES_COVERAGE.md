# Open Prices local coverage — November 27, 2026

Decision: Open Prices is a candidate free source of observed prices, but the
current local coverage check does not support a useful automatic price feed for
the selected West Lafayette Walmart. No connector was implemented in this step.

## Live read-only findings

The public API returned HTTP success and these pagination totals:

| Query | Locations returned | Pages |
| --- | ---: | ---: |
| City name contains West Lafayette | 0 | 1 |
| Walmart name and United States country | 42 | 1 |
| Within 25 km of 40.45, -86.92 | 0 | 1 |

Exact reproducible requests:

```sh
curl --fail --silent --show-error --max-time 20 'https://prices.openfoodfacts.org/api/v1/locations?osm_address_city__like=West%20Lafayette&size=100'
curl --fail --silent --show-error --max-time 20 'https://prices.openfoodfacts.org/api/v1/locations?osm_name__like=Walmart&osm_address_country__like=United%20States&size=100'
curl --fail --silent --show-error --max-time 20 'https://prices.openfoodfacts.org/api/v1/locations/nearby?lat=40.45&lon=-86.92&radius_km=25&size=100'
```

The geographic query uses a broad West Lafayette-area center, not a claimed exact
coordinate for Walmart #2339. The city and geographic checks returned no location
IDs, so there were no matched local product prices, observation dates or proofs
to evaluate. Do not represent this as a freshness check on nonexistent rows.
The national result counts named location records, not 42 verified useful stores;
some returned records describe parking or other non-store OSM objects.

This is a point-in-time query result, not proof that the physical stores do not
exist, that the API covers all stores, or that prices can never be contributed.
Do not use another Walmart branch's prices as this branch's prices. The nationwide
records demonstrate data elsewhere, not sufficient coverage for local shopping.

## Source and implementation considerations

Official [location filters](https://openfoodfacts.github.io/documentation/docs/Open-prices/locations/locations_list/)
and [nearby-location API](https://openfoodfacts.github.io/documentation/docs/Open-prices/locations/locations_nearby_list/)
document these lookups. [Open Food Facts documentation](https://openfoodfacts.github.io/documentation/docs/)
states that APIs are free and read operations require no authentication.
[Open Prices data guidance](https://openfoodfacts.github.io/open-prices/guides/data/)
identifies ODbL licensing and attribution requirements. Review applicable reuse
obligations before distributing a combined database; no legal conclusion about
future distribution is made here.

Crowdsourced prices are dated observations, not guaranteed current prices or
inventory. A future read-only integration should preserve source IDs, location,
currency, observation date, package basis, discount context and proof references;
show freshness and missing coverage explicitly. Product barcode data can help
identity matching but does not independently establish package compatibility.

## Practical next choices

- Keep this Walmart target and use manually observed prices, optionally through
  the CSV import, until local contributions or supported retailer access exist.
- If the user wants to contribute receipts/price tags, review upload/privacy
  requirements first. Contribution requires separate approval; no account or
  upload was performed here.
- If automatic external-data integration is the immediate priority, consider a
  separate Open Food Facts product/nutrition coverage pilot. That is a distinct
  data need and must not be described as a solution for missing local prices.
- A wider price demonstration can use an explicitly chosen covered location,
  clearly labeled as a demonstration rather than the user's local shopping data.

No paid service, application dependency, personal/demo database edit, scraper,
background worker or solver workload was introduced. The demo stays stopped.
Application tests were not rerun because this step changed documentation only.
