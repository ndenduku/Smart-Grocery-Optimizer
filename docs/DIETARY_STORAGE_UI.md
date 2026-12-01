# Stored ingredient profiles, reviews, and assessments

Implemented November 26, 2026. All 429 tests passed, including 30 new profile,
review, assessment-service, migration, and HTTP checks. Verification used disposable
workspace databases. The personal database remains unchanged. Forms/rendering were
checked through ASGI requests; browser layout and interaction remain unverified.

## Setup and workflow

Version 8 adds owner-scoped ingredient profiles/choices and owner-specific recipe
ingredient reviews. Requests require an existing registered SMART_GROCERY_OWNER_ID
and an explicitly upgraded database. They never migrate or register an owner.
Personal upgrades need separate approval through [MIGRATIONS.md](MIGRATIONS.md).
Existing recipes do not automatically acquire ingredient coverage reviews.

1. Open `/dietary-profiles` and create a named profile. Each ingredient displays
   its name, preparation, and canonical ID. Choose no rule, hard exclusion, prefer,
   or avoid. Different identities remain separate, including raw/cooked variants.
   Empty profiles are allowed; no rules are inferred or selected automatically.
2. On a visible recipe, open **Review ingredient coverage** at
   `/recipes/{id}/ingredient-review`. Read the recipe and current listed ingredient
   descriptions. Explicitly declare reviewed complete for the listed model, or
   unresolved with component notes/IDs. Supply a review note and confirm.
3. Open `/recipes/{id}/dietary`, explicitly select your profile, and assess. Results
   separate direct exclusions, coverage reasons, and preferred/avoided matches.
4. Use `/meal-plans/{id}/dietary` to assess scheduled meals with saved servings and
   accepted recipe revisions. It preserves repeated occurrences and reports each
   independently, without an overall dietary-compliance result or meal changes.

Hard exclusions use exact listed IDs, independent of cost, stock, nutrition, and
preferences. Known excluded IDs remain blocking when coverage is incomplete.
No listed exclusion is restricted to the reviewed ingredient model; it is not an
allergen, product-label, cross-contact, or dietary-category guarantee. Soft signals
have no numeric score and cannot override exclusions.

## Function responsibilities

| Component | Purpose |
| --- | --- |
| Migration 8 | Add profile parents/choices and revisioned owner-specific review evidence |
| DietaryRepository.create/get/list_owned | Persist and read only the acting owner's explicit profiles |
| update/delete | Require expected profile revision and atomically update/delete profile choices |
| review_context | Read a visible recipe, its current ingredient descriptions, and only this owner's latest review |
| save_review | Append evidence after checking reviewer, recipe revision, exact descriptions, and expected prior review |
| StoredDietaryProfile | Retain immutable domain profile, revision, and creation/update timestamps |
| StoredIngredientReview | Retain validated evidence, append revision, and server review time |
| IngredientReviewContext | Bundle visible recipe revision, canonical snapshots, and latest owned evidence |
| DietaryAssessmentService.recipe | Assess an explicitly owned profile against a currently visible recipe in one read snapshot |
| DietaryAssessmentService.plan | Check accepted recipes and assess each saved occurrence in the same snapshot |
| create_dietary_router | Expose signed local profile/review writes and explicit read-only assessment pages |

## Storage and consistency

Profile choices store a canonical ingredient FK and one exclude/prefer/avoid value
per profile/ingredient. The domain separates hard exclusions from soft signals.
The repository rejects missing canonical IDs, ownership transfers, invalid revisions,
and capacity overflow. Profile writes use BEGIN IMMEDIATE; parent, choice rows,
revision, and timestamps commit or roll back together. Updates preserve creation
time, increment revision, and reject backwards server clocks.

Ingredient reviews belong to the assessing owner, including for visible public
recipes. They are independent of profile identity, so the same current owned
review can support multiple explicitly selected owned profiles. The recipe author's
review is not shared or implicitly trusted. Latest review lookup is always scoped
by owner and currently visible recipe; foreign/private recipe details are not
exposed through review pages or assessment results.

Reviews retain recipe revision, ingredient ID/name/preparation snapshots, coverage
declaration, unresolved component notes/IDs, note, and server timestamp. The domain
validates these values before canonical JSON storage. JSON payload structure and
complete/incomplete declaration consistency are repository/domain boundaries, not
direct-SQL authoring interfaces. Updates and duplicate-revision replacement are
blocked by triggers. Repository corrections append a revision; the latest one is
assessed without reviving an older complete review when the newest is unresolved.

Recipe deletion cascades its ingredient reviews to preserve existing recipe-delete
behaviour. Reviews are not a permanent audit archive after recipe deletion. Existing
saved-plan recipe references still prevent deletion under their established rules.
Deleting a profile removes its choices but preserves recipes, plans, and reviews.

Saving a review compares the original recipe revision, exact ingredient descriptions,
and previous owned review revision inside a write transaction. Changes produce
a conflict and require reloading/reviewing. Assessment of already stored evidence
also detects stale recipe/description snapshots. Profile, recipe/catalog, review,
and saved-plan reads share a snapshot, so concurrent changes cannot mix old rules
with new descriptions or evidence. A later request sees the newer state.

## Forms and access boundaries

The actor comes from server configuration; browser actor fields cannot change it.
Local owner namespaces are not authentication. Missing/foreign profiles and missing/
private recipes return 404. Missing schema or owner setup returns 503 read-only.

Profile forms sign action, actor, record identity, and expected revision. Stale edit
pages preserve unsaved values and their submitted signed revision. Profile deletion
requires confirmation and the expected revision. Review forms sign recipe revision,
ingredient snapshots, and prior owned review revision. They start with no coverage
declaration. A stale/invalid review response supplies a reload link and the submitted
review note, without minting a replacement form that could accept fresh evidence
silently. Restart invalidates open forms under the existing single-local-worker key.

Assessment requires explicit profile selection. Browser servings/actor fields do
not override saved-plan quantities or server ownership. Recipe assessment currently
uses the recipe's base yield. Results show profile, recipe, plan (where applicable),
and review revisions/timestamps. They expose coverage reasons and review notes,
not a medical or dietary-safety classification. Existing grocery, nutrition,
shopping, and manual-plan CRUD do not automatically enforce these profiles.

## Verification and next step

```sh
.venv/bin/python -B -m unittest discover -s tests -v
```

New checks cover exact/empty profile roundtrips, canonical references, owner scopes,
optimistic edits/deletes, child-write rollback, clocks/capacity, review append/replay,
recipe/description changes, private public-recipe reviews, visibility withdrawal,
SQL update/replace guards, review cascade deletion, profile/review independence,
read-only recipe/plan assessments, accepted-recipe checks, concurrent profile/review/
catalog changes, signed form scopes, explicit confirmation, HTML escaping, schema
setup, and v7-to-v8 preservation/rollback.

The reproducible greedy baseline is now designed in
[GREEDY_PLANNER.md](GREEDY_PLANNER.md), including explicit inputs, feasibility
explanations, and stable tie-breaking. Pure request/result contracts and validation
are implemented in planner_models.py. Pure frozen evidence/fingerprints and trial
evaluation are now implemented too; see [PLANNER_EVIDENCE_TRIALS.md](PLANNER_EVIDENCE_TRIALS.md).
The pure selection loop and independent audit are now implemented; see
[GREEDY_IMPLEMENTATION.md](GREEDY_IMPLEMENTATION.md). The latest suite passes
559 tests. Authorized snapshot loading and `/planner` are now implemented; see
[PLANNER_UI.md](PLANNER_UI.md). Separately confirmed saving is implemented;
see [PLANNER_SAVING.md](PLANNER_SAVING.md). Next: reproducible benchmark measurement.
No automatic planning, solver, ML, provider, or deployment is added here.
