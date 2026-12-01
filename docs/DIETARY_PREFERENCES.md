# Explicit ingredient exclusions and preferences

Status: pure models and recipe assessment implemented in dietary.py on November
26, 2026. All 429 tests passed, including 19 pure checks with SQLite connections
blocked and 30 storage/service/UI checks. Version 8 adds profile/review persistence,
explicit assessments, and manual pages; see [DIETARY_STORAGE_UI.md](DIETARY_STORAGE_UI.md).
Other application flows do not automatically enforce profiles. No dietary values,
labels, or personal restrictions are seeded.

## Scope and ownership

Start with explicit canonical ingredient choices, not inferred dietary categories.
An owner may create named profiles containing hard excluded ingredient IDs and
soft `prefer` or `avoid` ingredient choices. Profiles belong to existing local
owner namespaces. Services authorize both the selected profile and
the plan, use the server actor, and hide foreign records as absent. Local owner
namespaces are not authentication.

Selection is explicit for each preview. Creating/editing a profile does not apply
it to every plan, alter saved entries, or activate it by default. Profiles describe
the rules for all selected food; the existing plan has no person-level allocation.
No profile is inferred from target values, recipe interactions, or owner names.

Hard exclusions and soft preferences are separate data. Any positive amount of
an explicitly excluded ingredient is a match, including fractional servings and
amounts below one finalized grocery tick. Pantry availability, cost, nutrition,
and preference scores cannot override that match. No quantity threshold,
preparation exemption, automatic substitution, or silent relaxation is applied.

IDs are exact and case-sensitive. Names, aliases, categories, preparation labels,
and recipe notes are not used to infer matches. Different canonical IDs, including
separately recorded raw/cooked forms or same-name duplicates, remain distinct.
The profile UI shows name, preparation, and ID and explains that each desired
identity must be selected explicitly. Reviewed aliases can help a user find
candidates, but ambiguity requires a choice and never expands an exclusion silently.

## Reviewed ingredient coverage

Existing RecipeIngredient lines contain canonical IDs and positive quantities.
That structural validity alone does not establish that a compound ingredient has
been decomposed or that every relevant recipe component was listed. Existing
recipes therefore must not automatically receive a new coverage-review status.

The explicit recipe ingredient review is separate from nutrition-source mapping
and existing plan revision acceptance. The pure review model captures:

- Recipe ID and reviewed recipe revision.
- The unique set of listed canonical IDs and their name/preparation snapshots.
- Explicit unresolved component notes/IDs, or an explicit reviewed-complete
  declaration for the listed ingredient model.
- Review note and server-selected reviewer and timestamp in persistence.

The evaluator requires the actual currently visible recipe/revision, current
canonical ingredient records, and matching review evidence as explicit inputs.
An absent/stale review, absent canonical record, changed reviewed description,
or unresolved component prevents a complete coverage result. Review evidence
must cover exactly the current listed ID set; extra/missing IDs are stale or
invalid input. A recipe update invalidates its review even when only metadata
changed. Ingredient name/preparation changes require a new review too.

“Reviewed complete” concerns the entered ingredient model only. It is a manual
declaration, not product-label verification or proof about contaminants or
unlisted components. Compound food needs explicit review of its components;
neither aliases nor nutrition composition establish that coverage. Component
expansion, identity families, provider composition, and label evidence need their
own models before automatic matching can extend beyond listed canonical IDs.

## Hard-exclusion outcomes

Return matching IDs, unresolved coverage reasons, and one stable status:

| Condition, in order | Status | Meaning |
| --- | --- | --- |
| No hard exclusions configured | `not_configured` | No hard-exclusion rule is requested; retain coverage information separately |
| Any known listed ID is explicitly excluded | `excluded` | A direct match blocks the recipe, even if other coverage is incomplete |
| No direct match but coverage is absent, stale, or unresolved | `unresolved` | Cannot determine the requested listed-ingredient result |
| Coverage is reviewed and complete with no excluded listed ID | `no_listed_exclusion` | No match within this explicitly reviewed ingredient model |

Never label the last result “allergen safe,” “free from,” or proof of a dietary
category. Product substitutions and cross-contact are outside this model. Recipe
visibility must be checked before evaluation; an inaccessible recipe is unavailable,
not a source of ingredient details to expose through matching results.

A future planner may consider recipes with `no_listed_exclusion` when exclusions
are configured. `excluded` and `unresolved` candidates must not enter its feasible
set. With `not_configured`, no exclusion filter is applied; this does not establish
reviewed coverage. A user can edit their explicit profile, but a planner cannot
turn off exclusions merely to obtain a result.

## Soft preference signals

Allow one choice per canonical ID: `prefer` or `avoid`. Reject duplicates and
opposing choices for the same ID. Reject an ID that is also hard-excluded within
the same profile, so a hard rule is never represented as an overridable dislike.
An empty profile is valid and means no configured rules; blank IDs are invalid.
Collections should be immutable, unique, and deterministically ordered.

The pure evaluator returns matched preferred IDs, matched avoided
IDs, and a coverage status, with no numeric ranking score. Count each ID once per
recipe regardless of repeated ingredient lines or serving size. An absence of
matched IDs in incomplete coverage is not evidence of neutrality. Known matches
can be reported while the signal remains partial; future ranking must explicitly
define its treatment of partial information before using those signals.

Preferences never decide hard eligibility. No automatic weight, learned score,
meal-frequency target, or recommendation quality claim is introduced. A later
deterministic baseline can define and test a scoring policy separately.

## Implemented pure components and service boundaries

| Component | Purpose |
| --- | --- |
| IngredientPreference | One explicit canonical ID and prefer/avoid choice |
| DietaryProfile | Immutable ID, owner, name, hard exclusions, and soft choices |
| IngredientIdentitySnapshot | Validate the ID/name/preparation fields used for current and reviewed descriptions |
| RecipeIngredientReview | Bind explicit coverage evidence to recipe revision and reviewed canonical descriptions |
| RecipeDietaryAssessment | Retain hard status, matched IDs, coverage reasons, and soft signals independently |
| assess_recipe_ingredients | Pure evaluation from explicit recipe/revision, canonical catalog, profile, and review evidence |

`assess_recipe_ingredients(recipe, recipe_revision=..., catalog=..., profile=...,
review=..., servings=...)` takes explicit domain inputs and performs no I/O.
The catalog maps exact IDs to IngredientIdentitySnapshot values. Optional servings
default to the base yield and use the existing exact positive serving parser;
fractions are accepted as Fraction values. Assessment never rounds to grocery ticks.

The result retains recipe/profile identity, current revision, exact requested
servings, hard status, matched excluded/preferred/avoided IDs, coverage status,
stable reason codes, unresolved IDs, and component notes. Collections are tuples
and models/results are frozen. Complete coverage yields no unresolved reasons.
Reasons include missing_review, missing_canonical_ingredient, review_owner_mismatch,
stale_recipe_review, reviewed_ids_mismatch, ingredient_description_changed, and
unresolved_components. A direct listed excluded-ID match still blocks when its
current catalog description is missing; the coverage problem remains visible.

The review validates an explicit complete declaration with no unresolved entries,
or an incomplete declaration with unresolved IDs/notes. It rejects contradictory
declarations, duplicate snapshots, blank metadata, and mutable input collections.
The reviewer owner must match the selected profile owner to establish coverage;
the recipe author can differ. This agreement check does not authorize recipe access.

Existing recipe CRUD, grocery, nutrition, and shopping pages do not automatically
enforce these profiles. Separate assessment pages explicitly select an owned
profile, authorize recipe/review access, and report the requested exclusion scope.

Saved-plan assessment first enforces the existing accepted-recipe guard.
A changed or inaccessible recipe still requires plan review. Passing that guard
does not substitute for ingredient coverage review. Assess each scheduled entry,
retain repeated occurrences by day/slot, and report direct exclusions and unresolved
coverage without deleting/replacing meals. Never aggregate soft signals into an
overall “pass.” Lack of scheduled food is not proof of dietary compliance.

Version 8 persistence adds owner-scoped profiles, child choices, optimistic
revisions, and review evidence with explicit scope. Reviews belong to the
assessing owner, including reviews of visible public recipes, with no transfer or
public trust implied. An owner's review can support that owner's explicitly
selected profiles while its recipe/ingredient snapshots remain current. Review records
bind the acting reviewer and current recipe/ingredient snapshots atomically.
Shared-plan service reads include profile, recipes, and reviews in one
snapshot. Signed forms bind actor/action/identity/revision and review scope.
See DIETARY_STORAGE_UI.md for storage, correction, and deletion semantics.

## Acceptance criteria and deferred work

Pure checks should cover exact ID matching, any positive fractional quantity,
same-name different IDs, raw/cooked identities, repeated lines, deterministic
results, immutable collections, duplicate/conflicting choices, empty profiles,
and no inferred alias/category/note matches. Coverage checks must cover absent and
stale reviews, changed descriptions, missing IDs, compound unresolved notes,
direct excluded matches despite incomplete coverage, and not-configured precedence.
Keep soft signals separate from eligibility in every case.

Integration checks use disposable workspace databases for owner access,
review ownership, accepted recipe revisions, concurrent edits, stale forms, and
read-only setup/assessment. No personal database should be opened for tests.

Diet labels, allergen ontology/claims, ingredient-family matching, product component
graphs, cross-contact, automatic substitutions, medical guidance, ML ranking, and
solver enforcement remain outside the initial scope. User preferences are not
evidence that a product or recipe satisfies any of those broader requirements.

Verification command:

```sh
.venv/bin/python -B -m unittest discover -s tests -v
```

All 429 tests passed on November 26, 2026. The 19 pure tests use synthetic domain
fixtures with sqlite3.connect patched to fail. They verify exact ID/sub-tick
matching, repeated lines, case/name/preparation separation, review scope and
ownership, missing/changed descriptions, unresolved components, hard/soft rule
separation, invalid inputs, immutability, determinism, and unchanged input values.
Existing integration tests use disposable workspace databases.

Profile/review persistence and explicit recipe/saved-plan assessment pages are now
implemented in version 8; see DIETARY_STORAGE_UI.md for the 30 new integration
checks. Next: design a reproducible greedy planning baseline. The personal database
is unchanged; personal migrations require separate approval.
