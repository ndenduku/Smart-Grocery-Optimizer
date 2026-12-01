# Empty core workflow guidance

Verified November 26, 2026: all 692 tests passed, including eight new empty-workflow
checks. Existing Pydantic warnings remain. Personal/demo databases and packages
are unchanged; no demo server or OR-Tools workload was started.

Core pages now explain what to do when a configured database has no records.
This change updates templates only; existing routes, access gates, validation,
calculations, database schema and save behavior are unchanged. No sample data,
local owner, store, package or ingredient is created by viewing a page.

## States and actions

| Empty state | User guidance |
| --- | --- |
| Pantry | Add a first item and review its contents, or begin with recipes without stock. |
| Pantry categories | Explain the setup prerequisite and disable an item save that cannot select a category. |
| Recipes | Create ingredient identities if needed, then create a recipe; pantry holdings are optional. |
| Recipe ingredients | Link directly to ingredient creation and disable recipe save while no ingredient can be selected. |
| Saved plans | Choose recipes, create a manual week or build a planner proposal; checklists follow saving. |
| Plan recipes | Explain recipe creation and disable plan save while no recipe is available. |
| Planner stores | Link to store registration or manual planning; disable the empty store-load action. |
| Planner recipes | Explain the current profile's lack of visible recipes and disable its futile preview action. |
| Planner packages | Link to the selected store's catalog while preserving valid pantry-only proposals. |
| Catalog stores | Link to the existing manual registration form and explain that live prices are not imported. |

Ingredient creation and store registration sections have stable fragment IDs.
The guide includes category setup guidance for databases initialized without seeds.
No new readiness queries were added; conditions use the data already loaded for
the page. An empty list of visible recipes does not imply that no other owner's
private recipes exist. Their names are not disclosed.

Disabled buttons communicate impossible UI actions only. The server still validates
direct POST requests. Conversely, a selected slot with an explicitly empty candidate
list remains a reportable incomplete planner input when other visible recipes exist.
No automatic selections, replacements or new constraints are introduced.

Missing pantry stock does not prevent recipe/manual-plan creation. Missing package
records do not prevent a proposal whose ingredients are fully covered by reviewed
stock. Positive shortfalls still need explicit usable packages and prices. Targets
and profiles remain optional and are never silently activated.

Legacy or unconfigured feature pages retain their setup-required responses instead
of presenting a configured empty workflow. The guide remains database-independent.

## Verification and remaining work

```sh
.venv/bin/python -B -m unittest discover -s tests -p 'test_empty_workflows.py' -v
.venv/bin/python -B -m unittest discover -s tests -v
```

Eight new HTTP checks cover read-only empty pages without processes/solver imports,
category prerequisites and non-seeding validation, prerequisite transitions,
store/manual-plan alternatives, private-recipe visibility, a real pantry-only
zero-cost proposal without packages, populated-state prompts and legacy setup gates.
They use disposable databases; personal/demo files are untouched. Existing browser
acceptance applies to the earlier demo; new empty states are not visually reviewed.

Category-management screens now close the fresh-database pantry prerequisite gap.
The Add Item form links to explicit creation, and rename preserves existing
assignments and duplicate-name constraints using the existing schema. No automatic
seeding or personal database migration is required. See [CATEGORIES.md](CATEGORIES.md).

The demo stays stopped and OR-Tools inactive. Detailed keyboard/mobile review
remains pending for a future explicitly restarted demo.
