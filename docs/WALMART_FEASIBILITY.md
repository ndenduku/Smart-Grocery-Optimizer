# Walmart feasibility decision — November 26, 2026

Decision: no automatic Walmart connector yet. A free, supported access route for
this local personal project has not been established. This is an access decision,
not a finding that Walmart integration is impossible or necessarily paid.

## Target and evidence

Provisional target: Walmart Supercenter #2339, 2801 Northwestern Ave, West
Lafayette, Indiana 47906, identified by the
[official store page](https://www.walmart.com/store/2339-west-lafayette-in).
The user selected Walmart in West Lafayette; the precise branch remains provisional.

The official [OPD introduction](https://walmart.io/docs/opd/quick-start-guide/grocery-introduction)
describes product discovery, store refinement, and localized pricing/availability.
It requires Impact Radius setup, an access request, and assessment by a Walmart
business manager for its private partnership network. It does not establish that
a local personal project will be approved, publish a usable free allowance for
this project, or guarantee the target branch's coverage.

The published [API terms](https://walmart.io/termsandcondition) describe approved
affiliate use focused on advertising Walmart.com products. Do not assume that an
API listing or a third-party directory's “free” label establishes suitable access
for our use. The listed terms date to 2020, so verify applicable terms during any
actual onboarding rather than treating the retrieved page as a complete agreement.

Research limitation: direct document opens returned JavaScript shells without
readable text; the substantive findings above came from search-indexed copies
of the official pages. No authenticated request or product-data endpoint was
tested. Account eligibility, exact price, quotas and coverage remain unverified.

| Requirement | Current finding |
| --- | --- |
| Specific store identity | Official page identifies #2339; user confirmation pending |
| Local product/price/availability API concept | Documented by Walmart OPD |
| Approved account and credentials | Not obtained |
| Zero-cost access for this app | Not established |
| Store #2339 response coverage | Not tested |
| Freshness, request limits and retention | Need applicable access documentation |
| Online/pickup price versus shelf price | Must be distinguished; not assumed equal |

No account was created, terms accepted, message sent, credential collected,
package installed, billable service enabled or store data fetched. No scraping
service or substitute endpoint was introduced.

## Small practical validation dataset

Once suitable access exists, validate 10–20 staple products against a few recipes
before expanding coverage. Use one branch and one explicit fulfillment context.
For each product retain its source ID/URL, package size, USD whole-package price,
source observation time, and separate availability information if supplied.

Ingredient identity, preparation state and exact usable package contents require
review. Do not parse “bag” into grams or equate online stock with shelf inventory.
Variable-weight, promotional/member and multibuy prices should stay outside the
initial regular whole-package model unless modeled explicitly.

Current `Store`, `ProductPackage`, `PriceObservation` and `CatalogRepository`
already represent store-scoped packages, reviewed quantity mappings, exact cents,
source references and observation/storage timestamps. They do not provide a
provider client or persisted live availability model. A future adapter should
reuse these boundaries and distinguish source product IDs from local IDs.

An acceptance exercise should combine two meals, subtract shared stock once,
choose whole packages, and compare the resulting estimate against the same store
and fulfillment context. Exercise missing, stale, conflicting and unavailable
records; never turn those into zero-price or guaranteed-in-stock claims.

## How to proceed without spending

1. Keep Walmart automatic retrieval deferred until free access is established.
   Account creation, acceptance of terms and contact with Walmart remain user
   decisions; the agent has not performed them.
2. The existing manual catalog can already capture user-observed products and
   prices with sources and dates. This is a usable fallback, not live integration.
   Do not insert real records into personal/demo databases without approval.
3. A local CSV preview/confirmation flow is now implemented for prices on existing
   reviewed packages. It uses user-provided records, preserves sources/dates and
   saves atomically after confirmation. See [PRICE_CSV.md](PRICE_CSV.md).
4. Frontend work and the pending review of the new design can proceed independently.
   A React migration does not resolve provider eligibility or make source data free.

For any future network connector, require explicit user-triggered refresh, bounded
timeouts/retries and batches, a documented no-cost quota, and a cache consistent
with source permissions. No unattended polling is needed for the first version.
