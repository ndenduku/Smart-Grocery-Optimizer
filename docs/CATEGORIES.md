# Pantry categories

The `/categories` page lists categories and their pantry item counts, creates
categories, and links to explicit rename forms. It is available from inventory
navigation, the pantry, and the Add Item form. A database initialized without
seed data can create its first category here before adding pantry items.

`CategoryRepository` uses the existing category table and bound SQL parameters.
Creation and renaming run in explicit write transactions. Renaming preserves the
category ID, pantry assignments, ingredient references, and reviewed mappings.
No deletion, merging, automatic seeding, or schema migration is performed.
Missing or unsupported databases receive setup guidance without creating files.

Names are trimmed, must contain 1–100 characters on one line, and cannot contain
NUL characters. Exact duplicate names are rejected by the existing unique
constraint; case-sensitive uniqueness is preserved (`Grains` and `grains` differ).

Forms carry signed action tokens. Rename tokens also bind the category ID and
the name shown when the form was opened. The current name is checked again inside
the write transaction; a different name requires reloading before saving. This
is a name snapshot, not a revision history: an intervening rename from A to B and
back to A cannot be detected. Tokens are neither one-use nor authentication, and
become invalid after an application restart. Categories retain the existing
local, global pantry namespace.

All 705 tests passed on November 26, 2026, including 13 category checks.
Verification uses disposable databases and covers creation followed by pantry
entry on an empty schema, legacy reads without migration, validation, escaping,
signed forms, stale names, and preservation of assignments and mappings. Browser
keyboard/mobile review remains pending. The demo stays stopped and its database
is preserved.
