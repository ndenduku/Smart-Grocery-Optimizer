# Kroger / West Lafayette Pay Less feasibility — November 27, 2026

Technical capability is documented; this app's free account access, exact store
response and compatibility with provider usage rules remain unconfirmed. No
connector or authenticated product request was made.

## Official findings

The [Pay Less store page](https://www.pay-less.com/stores/grocery/in/west-lafayette/w-lafayette-payless/021/00824)
identifies W Lafayette Payless at 1032 Sagamore Pkwy W, West Lafayette, IN 47906.
Its division/store URL is 021/00824. `02100824` is a candidate API location ID,
not an ID verified by an authenticated Locations API response.

Kroger's [quick start](https://developer.kroger.com/documentation/public/getting-started/quick-start)
describes developer account creation, email verification, app registration and
client ID/secret issuance, then OAuth client-credentials token retrieval. The
public documentation index explicitly describes Public APIs as self-service.
The docs reviewed do not establish an explicit price schedule or a guarantee of
free account eligibility for this app; verify the signup terms before proceeding.

The [Products overview](https://developer.kroger.com/documentation/api-products/public/products/overview)
documents regular/promo prices when `filter.locationId` is supplied, fulfillment
flags, aisle locations and optional stock levels. The `instore` flag means the
product is sold there, not that stock is currently available. Product calls have
a 10,000/day limit. The [Locations overview](https://developer.kroger.com/documentation/api-products/public/locations/overview)
documents location search/details and 1,600 calls/day per endpoint. These limits
are ceilings, not a proposal to request that much data.

## Important use constraints

The [Acceptable Use page](https://developer.kroger.com/documentation/public/getting-started/acceptable-use)
allows product display as returned and omission/filtering of irrelevant fields.
It prohibits cross-retailer product/price comparison, changing returned product
values, tracking/storing customer search-derived data, and systematic collection
of API responses into a database. Locations have related restrictions.

Our app currently keeps historical price observations and may eventually compare
retailers. Therefore do not assume a normal public API account authorizes an
adapter that writes Kroger responses to this catalog. A narrowly scoped direct
lookup/display experience is a possible design to investigate, not a confirmed
permission determination. Clarify applicable use before collecting or caching
responses. Do not treat authorization success as permission for every use case.

## Retrieval evidence

The portal serves a JavaScript shell, so browser text extraction initially failed.
Reading the public bundle revealed the public content API used by the site.
The public `content/manifests.json` listed the documents below; each was fetched
without credentials and its `data.content` base64 text decoded locally. Initial
guessed path-based content URLs returned 404; the manifest's document IDs worked.
No authenticated/internal content endpoint was used or authentication bypassed.

Base URL: `https://developer.kroger.com/api/v1/developer/content/`

| Document | Public content filename |
| --- | --- |
| Index | manifests.json |
| Quick start | b5058159-807b-4849-acd8-4c147cfd0e89.json |
| Acceptable use | 50de2d9d-11f5-44f1-89f7-426feae26650.json |
| Products overview | 5c035b04-d0df-44e4-8338-a93a10909c54.json |
| Locations overview | 3a343d54-154e-421b-bb98-2148ff17cc87.json |
| API basics | aa356708-6691-4604-8e79-abe7637a0a33.json |

## Next decision

Before testing product prices, the user must review account terms and confirm a
no-fee access route. Then clarify whether the intended grocery planning and price
storage are permitted. Any contact with Kroger or account/credential operation
requires separate authorization; none occurred during this research.

If those conditions are met, resolve the candidate branch through Locations and
make a small authenticated product lookup, inspecting regular-price basis and
missing fields. Store secrets locally outside Git and never paste them into chat
or third-party base64 websites. Do not implement catalog ingestion first.

If access/use remains unsuitable, Open Prices is the clearer open-data path for
a covered store. West Lafayette coverage and the Mountain View candidate are
separate questions; do not treat data from one branch as data for another.

No account, credential, paid service, application dependency or personal/demo
database was changed. No demo or solver was started. This documentation-only
research does not require application regression tests.
