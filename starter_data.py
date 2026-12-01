"""Create a new everyday database with real recipe adaptations, never fake stock/prices."""
import argparse
from contextlib import contextmanager
from dataclasses import replace
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from catalog_repository import CatalogRepository
from ingredients import IngredientRepository
from migrations import initialize_database, migration_status
from open_prices import STORE
from recipe_library import build_reviewed_recipe, load_library
from recipe_repository import RecipeRepository


ROOT = Path(__file__).resolve().parent
OWNER = 'local'


def connection_factory(path):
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


def populate_starter(connection):
    """Use explicit editorial definitions; no automatic source-ID identity merging."""
    bundle = load_library()
    reviews = json.loads((ROOT / 'data/unitools/starter_reviews.json').read_text())
    if reviews['source_sha256'] != bundle['source_sha256']:
        raise ValueError('Starter reviews do not match the source snapshot.')
    recipes = RecipeRepository(connection)
    recipes.register_owner(OWNER, 'My local profile')
    catalog = CatalogRepository(connection)
    catalog.create_store(STORE)
    ingredients = IngredientRepository(connection)
    identities = {}
    for review in reviews['recipes']:
        source = next(row for row in bundle['recipes'] if row['slug'] == review['slug'])
        lines = []
        for line in review['lines']:
            key = (line['name'], line['preparation_state'])
            if key not in identities:
                identities[key] = ingredients.create_ingredient(*key).id
            lines.append({'ingredient_id': identities[key], 'amount': line['amount'],
                          'unit': line['unit'], 'review_note': line['review_note']})
        recipe = build_reviewed_recipe(bundle, source, {'name': review['name'], 'lines': lines},
            recipe_id='starter-' + review['slug'], actor=OWNER, ingredient_ids=set(identities.values()))
        provenance = replace(recipe.provenance, usage_note=recipe.provenance.usage_note.replace(
            'reviewed by the local user', 'declared in the project-curated starter definitions') +
            ' Starter adaptations: ' + reviews['notes'])
        recipes.create(replace(recipe, provenance=provenance), acting_owner_id=OWNER)
    # Empty pantry and no invented products/prices; categories support real entry.
    with connection() as conn:
        for name in ('Grains and baking', 'Produce', 'Dairy and chilled', 'Pantry staples', 'Other'):
            conn.execute('INSERT INTO categories (name) VALUES (?)', (name,))
        if conn.execute('PRAGMA foreign_key_check').fetchall():
            raise ValueError('Starter data has invalid references.')
        if conn.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise ValueError('Starter database integrity failed.')


def create_starter(database='grocery-app.db'):
    """Stage a fresh file and publish without overwriting any existing destination."""
    destination = Path(database)
    if not destination.is_absolute():
        destination = ROOT / destination
    if destination.parent.resolve() != ROOT or destination.suffix != '.db' or destination.name in ('pantry.db', 'browser-demo.db'):
        raise ValueError('Choose a new .db file in this project, separate from personal/demo databases.')
    if destination.exists() or destination.is_symlink():
        raise FileExistsError('Destination already exists; no data was replaced.')
    with TemporaryDirectory(prefix='.starter-build-', dir=ROOT) as temporary:
        staging = Path(temporary) / 'starter.db'
        initialize_database(staging)
        populate_starter(connection_factory(staging))
        migration_status(staging)
        os.link(staging, destination)
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', default='grocery-app.db')
    args = parser.parse_args()
    print('Created:', create_starter(args.database))


if __name__ == '__main__':
    main()
