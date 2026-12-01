"""Local ingredient-review pages, with explicit selection and no automatic upgrades."""
import base64
import hashlib
import hmac
import json
import re
import secrets
import sqlite3

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from ingredients import (IngredientRepository, MissingRecordError, PantrySnapshot,
                         StalePantryReviewError)
from migrations import MigrationError, migration_status
from quantities import Quantity, UNITS


def create_ingredient_router(database, templates):
    """Bind routes to the selected database and this app instance's templates."""
    router = APIRouter()
    repository = IngredientRepository(database.connection)
    # An ephemeral per-process key signs review snapshots, not user authentication.
    # A restart invalidates old forms; reloading obtains a fresh review token.
    review_key = secrets.token_bytes(32)

    def unavailable(request):
        """Gate only the new pages; inspect read-only and never upgrade on a request."""
        try:
            ready = migration_status(database.DATABASE_PATH).version >= 2
        except (MigrationError, sqlite3.Error, OSError):
            ready = False
        if not ready:
            return templates.TemplateResponse(
                request=request, name="ingredients_unavailable.html", context={}, status_code=503)
        return None

    def review_token(snapshot):
        """Bind the reviewed legacy contents to a tamper-evident hidden field."""
        payload = json.dumps([snapshot.id, snapshot.name, snapshot.quantity, snapshot.unit]).encode()
        encoded = base64.urlsafe_b64encode(payload).decode()
        signature = hmac.new(review_key, encoded.encode(), hashlib.sha256).hexdigest()
        return encoded + "." + signature

    def read_review_token(token, item_id):
        try:
            encoded, signature = token.rsplit(".", 1)
            expected = hmac.new(review_key, encoded.encode(), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(signature, expected):
                raise ValueError
            snapshot = PantrySnapshot(*json.loads(base64.urlsafe_b64decode(encoded)))
            if snapshot.id != item_id:
                raise ValueError
            return snapshot
        except (ValueError, TypeError, UnicodeError):
            raise ValueError("Review form expired or is invalid. Review the current item again.") from None

    def overview(request, *, values=None, error=None, status=200, alias=""):
        projection = repository.project_pantry()
        return templates.TemplateResponse(request=request, name="ingredients.html", context={
            "ingredients": repository.list_ingredients(), "categories": database.get_categories(),
            "items": database.list_items(), "unmapped_ids": {item.id for item in projection.unmapped_items},
            "unmapped_count": len(projection.unmapped_items), "mapped_count": len(projection.quantities),
            "alias": alias, "candidates": repository.find_alias_candidates(alias) if alias.strip() else (),
            "values": values or {}, "error": error,
        }, status_code=status)

    def review_page(request, item_id, *, values=None, error=None, status=200, snapshot=None):
        if snapshot is None:
            try:
                snapshot = repository.pantry_snapshot(item_id)
            except (MissingRecordError, ValueError):
                raise HTTPException(404, "Pantry item not found") from None
        return templates.TemplateResponse(request=request, name="ingredient_review.html", context={
            "item": snapshot, "review_token": review_token(snapshot),
            "ingredients": repository.list_ingredients(), "units": tuple(UNITS),
            "values": values or {}, "error": error,
        }, status_code=status)

    @router.get("/ingredients")
    def ingredient_overview(request: Request, alias: str = ""):
        """Show identities, explicit alias candidates, and unresolved inventory."""
        blocked = unavailable(request)
        if blocked is not None:
            return blocked
        return overview(request, alias=alias)

    @router.post("/ingredients")
    async def create_ingredient(request: Request):
        blocked = unavailable(request)
        if blocked is not None:
            return blocked
        form = await request.form()
        values = {key: str(form.get(key, "")).strip()
                  for key in ("name", "preparation_state", "category_id")}
        try:
            category = int(values["category_id"]) if values["category_id"] else None
            repository.create_ingredient(values["name"], values["preparation_state"], category)
        except (ValueError, MissingRecordError) as error:
            return overview(request, values=values, error=str(error), status=400)
        return RedirectResponse("/ingredients", status_code=303)

    @router.post("/ingredients/aliases")
    async def save_alias(request: Request):
        blocked = unavailable(request)
        if blocked is not None:
            return blocked
        form = await request.form()
        values = {key: str(form.get(key, "")).strip()
                  for key in ("ingredient_id", "alias", "review_note")}
        try:
            repository.add_alias(values["ingredient_id"], values["alias"], values["review_note"])
        except (ValueError, MissingRecordError) as error:
            return overview(request, values=values, error=str(error), status=400)
        return RedirectResponse("/ingredients", status_code=303)

    @router.get("/ingredients/pantry/{item_id}/review")
    def review_item(request: Request, item_id: int):
        blocked = unavailable(request)
        if blocked is not None:
            return blocked
        return review_page(request, item_id)

    @router.post("/ingredients/pantry/{item_id}/review")
    async def save_review(request: Request, item_id: int):
        blocked = unavailable(request)
        if blocked is not None:
            return blocked
        form = await request.form()
        values = {key: str(form.get(key, "")).strip()
                  for key in ("ingredient_id", "amount", "unit", "review_note", "confirmed")}
        try:
            snapshot = read_review_token(str(form.get("review_token", "")), item_id)
        except ValueError as error:
            return review_page(request, item_id, error=str(error), status=400)
        try:
            if values["confirmed"] != "yes":
                raise ValueError("Confirm that you reviewed the total contents and ingredient.")
            # Bound decimal form input before exact arithmetic. This prevents huge
            # exponent strings and never silently rounds sub-tick measurements.
            if not re.fullmatch(r"[0-9]{1,19}(?:\.[0-9]{1,6})?", values["amount"]):
                raise ValueError("Use a nonnegative decimal with at most six decimal places.")
            quantity = Quantity.from_amount(values["ingredient_id"], values["amount"], values["unit"])
            repository.save_mapping(snapshot, quantity, values["review_note"])
        except StalePantryReviewError as error:
            # Do not carry an outdated total into a newly signed review form.
            return review_page(request, item_id, error=str(error), status=409)
        except (ValueError, MissingRecordError) as error:
            # If the item changed while validation failed, require a fresh review
            # rather than signing new legacy values alongside an old proposed total.
            try:
                current = repository.pantry_snapshot(item_id)
            except (MissingRecordError, ValueError):
                raise HTTPException(404, "Pantry item not found") from None
            if current != snapshot:
                return review_page(request, item_id, error="Pantry item changed; review its contents again.",
                                   status=409)
            return review_page(request, item_id, values=values, error=str(error), status=400,
                               snapshot=snapshot)
        return RedirectResponse("/ingredients", status_code=303)

    return router
