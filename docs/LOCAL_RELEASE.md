# Local release review — November 26, 2026

All 706 regression tests passed after the first frontend design pass.
The new shared error-focus script passed Node's syntax check. Tests use disposable
databases; no persistent setup or personal migration was performed.

The shared shell has consistent surfaces, spacing, navigation states and larger
primary controls. Getting started offers inventory/planning/shopping task cards.
Manual data is labeled explicitly. Narrow-screen rules now follow desktop rules,
fixing the previous mobile action-wrapping cascade conflict. Checklist printing
removes the visual shell. Server-returned validation alerts receive keyboard focus;
this does not alter submitted values or server validation.

Core pantry-to-checklist behavior is regression-verified. After reviewing the
redesigned demo, the user reported “done everything looks good” on November 26,
2026. This records acceptance of the reviewed frontend in addition to the earlier
basic keyboard/narrow-layout/print feedback. Detailed assistive-technology, zoom
and error-state checks remain open. Personal database setup is separately approved.
The demo remains stopped and OR-Tools inactive. No dependencies were installed.

## Live-data transition

The user's first target is one Walmart in West Lafayette, Indiana. Walmart's
[official store page](https://www.walmart.com/store/2339-west-lafayette-in)
identifies Supercenter #2339 at 2801 Northwestern Ave, 47906; use this as the
provisional branch until confirmed. Supported account access is not established.
Do not assume that a public
product API supplies local shelf prices, inventory or permission to retrieve them.
Research official provider access before implementation or credential requests.

Use provider adapters that preserve existing product/package identity, source
references, observation times and price status. Review ingredient/package matches
explicitly; do not infer weight/volume conversions. Keep manual entry as a fallback.
Test using recorded fixtures. Use bounded timeouts/retries, caching and explicit
refresh rather than fetching on every page or adding an unattended polling loop.
No provider integration, credentials, paid service or store data has been added.

Official documentation reviewed November 26, 2026: Walmart's
[OPD introduction](https://www.walmart.io/docs/opd/recipe-similar-products/grocery-introduction)
describes localized price/availability by ZIP code and affiliate onboarding.
Its [API catalog](https://www.walmart.io/docs/dv-dsd-api/v1/introduction/) labels
OPD subscription-based. These pages indicate a potential integration route;
they do not establish our eligibility, cost, branch-specific coverage or working
credentials. Verify those before implementing authenticated requests.
