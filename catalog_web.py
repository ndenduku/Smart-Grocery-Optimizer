"""Local catalog page utilities: setup gate, exact inputs, and signed write forms."""
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
from uuid import uuid4

from catalog_repository import CatalogRepository
from migrations import MigrationError, migration_status
from quantities import Quantity
from recipe_repository import RecipeAccessError, RecipeRepository


DISPLAY_UNITS = {"mass": "g", "volume": "ml", "count": "each"}


def usd(cents):
    """Format integer cents exactly, including totals larger than Decimal context."""
    if cents is None:
        return "Unknown"
    dollars, remainder = divmod(cents, 100)
    return f"${dollars:,}.{remainder:02d}"


def amount_input(ingredient_id, amount, unit):
    if not re.fullmatch(r"[0-9]{1,19}(?:\.[0-9]{1,6})?", amount):
        raise ValueError("Use a positive decimal package amount with at most six decimal places.")
    return Quantity.from_amount(ingredient_id, amount, unit)


def cents_input(amount):
    if not re.fullmatch(r"[0-9]{1,19}(?:\.[0-9]{1,2})?", amount):
        raise ValueError("Use a nonnegative USD price with at most two decimal places.")
    whole, _, fraction = amount.partition(".")
    return int(whole) * 100 + int(fraction.ljust(2, "0"))


def time_input(value):
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if result.utcoffset() is None:
            raise ValueError
        return result.astimezone(timezone.utc)
    except (ValueError, TypeError):
        raise ValueError("Use an ISO timestamp with an explicit offset, such as YYYY-MM-DDTHH:MM:SS+00:00.") from None


def price_age(value):
    if not re.fullmatch(r"[0-9]{1,4}", value) or int(value) > 3650:
        raise ValueError("Maximum price age must be a whole number from 0 to 3650 days.")
    return timedelta(days=int(value))


class CatalogWebContext:
    def __init__(self, database, templates, clock=None):
        self.database, self.templates = database, templates
        self.actor = os.environ.get("SMART_GROCERY_OWNER_ID", "").strip()
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.catalog = CatalogRepository(database.connection, clock=self.now)
        self._key = secrets.token_bytes(32)

    def now(self):
        """Use the injected server clock, never a browser-provided estimate time."""
        result = self.clock()
        if not isinstance(result, datetime) or result.utcoffset() is None:
            raise ValueError("Server clock must provide timezone-aware timestamps.")
        return result.astimezone(timezone.utc)

    def gate(self, request, *, minimum_version=5, template="catalog_unavailable.html"):
        """Require existing schema/owner setup; ordinary requests never migrate/register."""
        try:
            if migration_status(self.database.DATABASE_PATH).version >= minimum_version and self.actor:
                RecipeRepository(self.database.connection).owner_display_name(acting_owner_id=self.actor)
                return None
        except (MigrationError, RecipeAccessError, sqlite3.Error, OSError):
            pass
        return self.templates.TemplateResponse(request=request, name=template,
                                                context={}, status_code=503)

    def token(self, action, scope):
        payload = base64.urlsafe_b64encode(json.dumps([action, scope, uuid4().hex, self.actor]).encode()).decode()
        return payload + "." + hmac.new(self._key, payload.encode(), hashlib.sha256).hexdigest()

    def verify(self, value, action, scope):
        """Bind record ID, action, actor, and immutable store/product context."""
        try:
            payload, signature = value.rsplit(".", 1)
            if not hmac.compare_digest(signature, hmac.new(self._key, payload.encode(), hashlib.sha256).hexdigest()):
                raise ValueError
            chosen_action, chosen_scope, record_id, actor = json.loads(base64.urlsafe_b64decode(payload))
            if (chosen_action, chosen_scope, actor) != (action, scope, self.actor):
                raise ValueError
            return record_id
        except (ValueError, TypeError, UnicodeError):
            raise ValueError("Catalog form expired or is invalid. Reload before trying again.") from None
