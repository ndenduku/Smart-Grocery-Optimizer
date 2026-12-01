# Project instructions

## Purpose and boundaries

This repository is the permanent development home for the Smart Grocery &
Meal Optimization Platform.

It is independent of the original CS 348 coursework project. Never access
or modify the original coursework directory. Never modify anything outside
this project workspace.

Read PROJECT_VISION.md and docs/DEVELOPMENT_PLAN.md before proposing work.
Inspect actual source before making implementation claims. Distinguish
implemented, planned, and undecided behavior.

## Approval requirements

Source inspection is allowed.

Standing user authorization: continue routine development steps with quick local
verification without asking again for each code/documentation edit or test run.
Explain what is next, what is being changed, and the purpose of new functions.
Show verification commands before running them and report actual results.
This authorization does not cover dependency installation, personal database
changes or migrations, Git operations, external API calls, deployments, or
credential changes; obtain separate approval for those operations.

Outside that standing authorization, ask for explicit approval before:
- Creating, modifying, renaming, or deleting files.
- Running commands or tests, except source inspection explicitly allowed above.
- Installing dependencies.
- Performing database migrations or modifying data.
- Performing Git operations.
- Making external API calls, deploying, or changing credentials.

Show exact commands and affected files before requesting approval.
Request approval separately for each operation category.
Approval for one operation does not authorize another.
Approval to write documentation does not authorize implementation, Git
operations, tests, dependency installation, or database changes.

## Engineering rules

- User cost constraint: keep local development and integrations free of additional
  service fees. Do not activate paid APIs, trials that can bill, subscriptions,
  billing accounts or hosted services. Confirm free access and usage limits
  before proposing an integration as available. Any charge requires separate
  explicit approval. Existing internet/electricity and assistant usage are separate.

- Preserve existing functionality and use small, reviewable changes.
- Prefer correctness, maintainability, and explainable design.
- Add clear comments and docstrings explaining code responsibilities and rationale.
- Keep local databases, environments, caches, and credentials out of Git.
- Never use the personal pantry database for tests.
- Use parameterized SQL and explicit transaction boundaries.
- Model ingredient identity, quantity, unit, and product packaging separately.
- Never convert mass to volume without ingredient-specific evidence.
- Represent money precisely; document currency and rounding.
- Label estimated prices and record sources and observation timestamps.
- Do not silently relax dietary restrictions or optimization constraints.
- Compare optimization against a reproducible greedy baseline.
- Introduce ML only with a prediction task, dataset, baseline, and evaluation.
- Install planned technologies only when an approved task justifies them.

## Documentation

PROJECT_VISION.md owns product scope and architectural direction.
docs/DEVELOPMENT_PLAN.md owns milestones, acceptance criteria, dependencies,
and unresolved decisions.
This file owns persistent working rules.

Propose corresponding documentation updates when behavior or decisions change.
Mark features implemented only after approved verification, and report what
was actually checked. Never present plans as existing functionality.
