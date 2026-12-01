"""Explicit synthetic browser-demo creation; never imports the personal database.

Build in an owned staging directory and publish with a no-overwrite hard link.
No server, solver, external data source or background job is started.
"""
import argparse
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from catalog_repository import CatalogRepository
from dietary import DietaryProfile, IngredientPreference, RecipeIngredientReview
from dietary_repository import DietaryRepository
from ingredients import IngredientRepository
from meal_plan_repository import MealPlanRepository, MealPlanService
from meal_plans import MealPlan, MealPlanEntry
from migrations import initialize_database, migration_status
from nutrition import NutrientValues, NutritionObservation
from nutrition_repository import NutritionRepository
from nutrition_targets import NutrientTarget, NutritionTargetSet
from products import Money, PriceObservation, ProductPackage, Store
from quantities import Quantity
from recipe_repository import RecipeRepository
from recipes import Recipe, RecipeIngredient, RecipeProvenance
from target_repository import TargetRepository


ROOT = Path(__file__).resolve().parent
OWNER = 'browser-demo'
STORE = 'demo-market'
PLAN = 'demo-rice-week'
COVERED_PLAN = 'demo-covered-week'


@dataclass(frozen=True)
class DemoSummary:
    path: Path
    owner_id: str
    week_start: str
    created_at: str


def demo_connection_factory(path):
    """Use only the explicit demo/test path; ordinary connections never create it."""
    path = Path(path).resolve()

    @contextmanager
    def connection():
        conn = sqlite3.connect(path.as_uri() + '?mode=rw', uri=True)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys = ON')
        try:
            with conn:
                yield conn
        finally:
            conn.close()
    return connection


def _seed(path, now):
    connection = demo_connection_factory(path)
    monday = now.date() - timedelta(days=now.weekday())
    with connection() as conn:
        conn.executemany('INSERT INTO categories (id, name) VALUES (?, ?)',
            ((1, 'DEMO grains'), (2, 'DEMO beans')))
        conn.executemany('''INSERT INTO pantry_items
            (id, name, category_id, quantity, unit, unit_price_cents) VALUES (?, ?, ?, ?, ?, ?)''',
            ((1, 'DEMO rice holding', 1, 100, 'g', 0), (2, 'DEMO beans holding', 2, 100, 'g', 0)))
    ingredients = IngredientRepository(connection)
    rice = ingredients.create_ingredient('DEMO rice', 'dry', 1)
    beans = ingredients.create_ingredient('DEMO beans', 'cooked', 2)
    for identity, ingredient in ((1, rice), (2, beans)):
        ingredients.save_mapping(ingredients.pantry_snapshot(identity), Quantity.from_amount(ingredient.id, 100, 'g'),
            'Synthetic reviewed total for browser demonstration only.')
    recipes = RecipeRepository(connection)
    recipes.register_owner(OWNER, 'Browser demo — synthetic data')
    provenance = RecipeProvenance('custom', 'Synthetic browser fixture author',
        'demo:recipe', 'Invented arithmetic data, not a factual recipe or dietary recommendation.')
    rice_recipe = Recipe('demo-rice', 'DEMO rice bowl', OWNER, 2,
        (RecipeIngredient(Quantity.from_amount(rice.id, 300, 'g')),), ('Example instruction for the demo.',), provenance)
    mixed_recipe = Recipe('demo-rice-beans', 'DEMO rice and beans', OWNER, 2,
        (RecipeIngredient(Quantity.from_amount(rice.id, 200, 'g')),
         RecipeIngredient(Quantity.from_amount(beans.id, 200, 'g'))), ('Example instruction for the demo.',), provenance)
    for recipe in (rice_recipe, mixed_recipe):
        recipes.create(recipe, acting_owner_id=OWNER)
    plans = MealPlanRepository(connection)
    plans.create(MealPlan(PLAN, OWNER, 'DEMO week — rice shortfall', monday, (
        MealPlanEntry(0, 'dinner', rice_recipe.id, 1, 1), MealPlanEntry(1, 'lunch', rice_recipe.id, 1, 1))), acting_owner_id=OWNER)
    plans.create(MealPlan(COVERED_PLAN, OWNER, 'DEMO week — covered by pantry', monday,
        (MealPlanEntry(0, 'dinner', mixed_recipe.id, 1, 1),)), acting_owner_id=OWNER)

    catalog = CatalogRepository(connection, clock=lambda: now)
    catalog.create_store(Store(STORE, 'DEMO market', 'Fictional location — no live data'))
    nutrition = NutritionRepository(connection, clock=lambda: now)
    for ingredient, package_id, grams, cents, nutrients in (
        (rice, 'demo-rice-pack', 500, 399, NutrientValues(100, 1, 20, 0, 1)),
        (beans, 'demo-beans-pack', 400, 249, NutrientValues(100, 10, 15, 1, 5))):
        contents = Quantity.from_amount(ingredient.id, grams, 'g')
        product = ProductPackage(package_id, STORE, ingredient.name + f' {grams} g', contents,
            'Synthetic package contents', 'demo:package', now)
        catalog.create_product(product)
        catalog.append_price(PriceObservation(package_id + '-price', STORE, product.id, contents, Money(cents),
            'estimated', 'Invented demo estimate — not a real store quote', 'demo:price', now, now))
        observation = NutritionObservation(package_id + '-nutrition', Quantity.from_amount(ingredient.id, 100, 'g'),
            ingredient.preparation_state, nutrients, 'Invented demo nutrients', 'demo:nutrition',
            'Synthetic arithmetic fixture, not factual food data.', now, now)
        nutrition.append_observation(observation)
        nutrition.review(nutrition.snapshot(ingredient.id), observation.id, review_note='Explicit synthetic demo selection.')
    TargetRepository(connection, clock=lambda: now).create(NutritionTargetSet('demo-targets', OWNER,
        'DEMO bounds — not dietary recommendations', 'weekly', (NutrientTarget('protein_g', 2, 100),)), acting_owner_id=OWNER)
    dietary = DietaryRepository(connection, clock=lambda: now)
    dietary.create(DietaryProfile('demo-profile', OWNER, 'DEMO preference — prefer beans', (),
        (IngredientPreference(beans.id, 'prefer'),)), acting_owner_id=OWNER)
    for recipe in (rice_recipe, mixed_recipe):
        current = dietary.review_context(recipe.id, acting_owner_id=OWNER)
        dietary.save_review(RecipeIngredientReview(recipe.id, current.recipe.revision, OWNER,
            tuple(current.catalog.values()), True, 'Listed synthetic ingredients reviewed.'),
            acting_owner_id=OWNER, expected_revision=0)
    # Verify the intended browser starting points before the file becomes visible.
    service = MealPlanService(connection)
    shortfall = service.preview(PLAN, acting_owner_id=OWNER).groceries.preview
    covered = service.preview(COVERED_PLAN, acting_owner_id=OWNER).groceries.preview
    if (not shortfall.complete or shortfall.lines[0].missing.ticks != 200000
            or not covered.complete or any(line.missing.ticks for line in covered.lines)):
        raise ValueError('Demo validation failed.')
    with connection() as conn:
        if conn.execute('PRAGMA integrity_check').fetchone()[0] != 'ok' or conn.execute('PRAGMA foreign_key_check').fetchall():
            raise ValueError('Demo integrity check failed.')
    return monday


def create_demo(database='browser-demo.db', *, now=None):
    """Create a new demo file inside this project, never modify an existing path."""
    requested = Path(database)
    requested = requested if requested.is_absolute() else ROOT / requested
    relative = requested.relative_to(ROOT)  # Reject targets outside this project.
    if not relative.parts or '..' in relative.parts or relative.parts[0] in {'.git', '.agents', '.codex', '.aws'}:
        raise ValueError('Choose a demo path inside the project workspace.')
    if not requested.name.endswith('-demo.db'):
        raise ValueError('Demo filename must end with -demo.db; pantry.db is never a target.')
    if os.path.lexists(requested):
        raise FileExistsError('Demo destination already exists; it will not be overwritten.')
    destination = requested.parent.resolve() / requested.name
    destination.relative_to(ROOT)
    if not destination.parent.is_dir():
        raise ValueError('Demo parent directory must already exist.')
    now = datetime.now(timezone.utc) if now is None else now
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise ValueError('Demo clock must be timezone-aware.')
    now = now.astimezone(timezone.utc)
    # Staging cleanup owns only these temporary files, even if seeding fails.
    with TemporaryDirectory(prefix='.browser-demo-', dir=destination.parent) as folder:
        staging = Path(folder) / 'staging.db'
        initialize_database(staging)
        monday = _seed(staging, now)
        if migration_status(staging).version != 8:
            raise ValueError('Demo builder must be reviewed for a newer schema.')
        os.link(staging, destination)  # Atomic publish; fails if another file won the race.
    return DemoSummary(destination, OWNER, monday.isoformat(), now.isoformat())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', default='browser-demo.db')
    args = parser.parse_args()
    try:
        result = create_demo(args.database)
    except (ValueError, OSError, sqlite3.Error) as error:
        parser.exit(1, f'Demo was not created: {error}\n')
    print(f'Created synthetic demo: {result.path}\nOwner: {result.owner_id}\nWeek: {result.week_start}')
    print('No server was started. Prices and nutrients are invented demo values.')


if __name__ == '__main__':
    raise SystemExit(main())
