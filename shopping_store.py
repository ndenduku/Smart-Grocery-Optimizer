"""A browser preference for the supported store; never authentication or stock data."""
import hashlib

from open_prices import STORE


COOKIE = 'sgo_shopping_store'


def cookie_value(database, actor):
    # Scope preferences to this database/owner so a demo or another local profile
    # does not silently inherit an everyday app's selected store.
    scope = hashlib.sha256((str(database.DATABASE_PATH) + '|' + actor).encode()).hexdigest()[:24]
    return STORE.id + '.' + scope


def selected_store_id(request, database, actor):
    """Accept only the supported ID in this app scope, never arbitrary cookie IDs."""
    return STORE.id if request.cookies.get(COOKIE) == cookie_value(database, actor) else None
