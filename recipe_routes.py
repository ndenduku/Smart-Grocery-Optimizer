"""Local recipe pages: server-selected owner, explicit writes, exact previews."""
import base64
from decimal import Decimal, localcontext
from fractions import Fraction
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
from uuid import uuid4
from urllib.parse import urlencode
from recipe_library import source_slug

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from ingredients import IngredientRepository
from groceries import GroceryPreviewService, RequestedRecipe
from grocery_views import grocery_context
from migrations import MigrationError, migration_status
from quantities import Quantity, UNITS
from recipe_repository import RecipeAccessError, RecipeRepository, RecipeRevisionError
from recipes import Recipe, RecipeIngredient, RecipePrecisionError, RecipeProvenance, recipe_requirements


DISPLAY_UNITS = {"mass": "g", "volume": "ml", "count": "each"}


def exact_servings(text):
    """Bound web input and accept exact positive decimals or explicit fractions."""
    if not re.fullmatch(r"[0-9]{1,19}(?:\.[0-9]{1,6}|/[0-9]{1,19})?", text):
        raise ValueError("Servings must be a positive decimal or fraction such as 3/2.")
    try:
        result = Fraction(text)
    except (ValueError, ZeroDivisionError):
        raise ValueError("Servings must be greater than zero with a nonzero denominator.") from None
    if result <= 0 or max(result.numerator, result.denominator) > 2**63 - 1:
        raise ValueError("Servings are outside the supported positive range.")
    return result


def create_recipe_router(database, templates):
    """Bind a single local owner at app construction; never trust a submitted owner."""
    router = APIRouter()
    repository = RecipeRepository(database.connection)
    ingredients = IngredientRepository(database.connection)
    grocery_service = GroceryPreviewService(database.connection)
    actor = os.environ.get("SMART_GROCERY_OWNER_ID", "").strip()
    form_key = secrets.token_bytes(32)

    def gate(request):
        """Keep setup read-only and isolated from existing pantry/review pages."""
        reason = "database"
        try:
            if migration_status(database.DATABASE_PATH).version >= 3:
                reason = "owner"
                if actor:
                    repository.owner_display_name(acting_owner_id=actor)
                    return None
        except RecipeAccessError:
            pass
        except (MigrationError, sqlite3.Error, OSError):
            reason = "database"
        return templates.TemplateResponse(request=request, name="recipes_unavailable.html",
                                          context={"reason": reason}, status_code=503)

    def token(action, recipe_id, revision):
        # Tokens bind action, ID, actor and revision; restarting invalidates open forms.
        payload = base64.urlsafe_b64encode(json.dumps([action, recipe_id, revision, actor]).encode()).decode()
        signature = hmac.new(form_key, payload.encode(), hashlib.sha256).hexdigest()
        return payload + "." + signature

    def read_token(raw, action, recipe_id=None):
        try:
            payload, signature = raw.rsplit(".", 1)
            expected = hmac.new(form_key, payload.encode(), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(signature, expected):
                raise ValueError
            chosen_action, chosen_id, revision, chosen_actor = json.loads(base64.urlsafe_b64decode(payload))
            if chosen_action != action or chosen_actor != actor or (recipe_id and chosen_id != recipe_id):
                raise ValueError
            return chosen_id, revision
        except (ValueError, TypeError, UnicodeError):
            raise ValueError("Recipe form expired or is invalid. Reload before trying again.") from None

    def fetch(recipe_id, *, editable=False):
        """Use identical not-found responses for absent and inaccessible recipes."""
        stored = repository.get(recipe_id, acting_owner_id=actor)
        if stored is None or (editable and stored.recipe.owner_id != actor):
            raise HTTPException(404, "Recipe not found")
        return stored

    def blank_values():
        return {"name": "", "base_servings": "1", "instructions": "", "source_type": "custom",
                "attribution": "", "reference": "", "usage_note": "", "visibility": "private",
                "lines": [{"ingredient_id": "", "amount": "", "unit": "", "note": ""}]}

    def stored_values(stored):
        recipe = stored.recipe
        source = recipe.provenance
        lines = []
        for line in recipe.ingredients:
            # Canonical display units divide by 1000 exactly; avoid float or global
            # Decimal-context rounding while reconstructing editable decimal inputs.
            with localcontext() as context:
                context.prec = 40
                amount = format(Decimal(line.quantity.ticks) / 1000, "f")
            lines.append({"ingredient_id": line.quantity.ingredient_id, "amount": amount,
                          "unit": DISPLAY_UNITS[line.quantity.dimension], "note": line.note})
        return {"name": recipe.name, "base_servings": str(recipe.base_servings),
                "instructions": "\n".join(recipe.instructions), "source_type": source.source_type,
                "attribution": source.attribution, "reference": source.reference or "",
                "usage_note": source.usage_note or "", "visibility": recipe.visibility, "lines": lines}

    def form_values(form):
        keys = ("name", "base_servings", "instructions", "source_type", "attribution", "reference",
                "usage_note", "visibility")
        values = {key: str(form.get(key, "")).strip() for key in keys}
        columns = {key: [str(value).strip() for value in form.getlist(key)]
                   for key in ("ingredient_id", "amount", "unit", "note")}
        lengths = {len(column) for column in columns.values()}
        if len(lengths) != 1 or not 1 <= len(columns["ingredient_id"]) <= 100:
            raise ValueError("Provide between 1 and 100 complete ingredient rows.")
        values["lines"] = [dict(zip(columns, row)) for row in zip(*columns.values())]
        return values

    def build_recipe(values, recipe_id):
        lines = []
        for line in values["lines"]:
            if not re.fullmatch(r"[0-9]{1,19}(?:\.[0-9]{1,6})?", line["amount"]):
                raise ValueError("Ingredient amounts must be positive decimals with at most six decimal places.")
            quantity = Quantity.from_amount(line["ingredient_id"], line["amount"], line["unit"])
            lines.append(RecipeIngredient(quantity, line["note"]))
        return Recipe(
            id=recipe_id, name=values["name"], owner_id=actor,
            base_servings=exact_servings(values["base_servings"]), ingredients=tuple(lines),
            instructions=tuple(step.strip() for step in values["instructions"].splitlines() if step.strip()),
            provenance=RecipeProvenance(values["source_type"], values["attribution"],
                                        values["reference"] or None, values["usage_note"] or None),
            visibility=values["visibility"],
        )

    def form_page(request, *, stored=None, values=None, error=None, status=200):
        action = "edit" if stored else "create"
        recipe_id = stored.recipe.id if stored else uuid4().hex
        return templates.TemplateResponse(request=request, name="recipe_form.html", context={
            "stored": stored, "values": values if values is not None else (
                stored_values(stored) if stored else blank_values()),
            "ingredients": ingredients.list_ingredients(), "units": tuple(UNITS), "error": error,
            "form_token": token(action, recipe_id, stored.revision if stored else 0),
        }, status_code=status)

    def conflict(request, recipe_id):
        # Do not attach a new revision token to an obsolete submitted recipe.
        return templates.TemplateResponse(request=request, name="recipe_conflict.html",
                                          context={"recipe_id": recipe_id}, status_code=409)

    def detail_page(request, stored, *, servings=None, error=None, status=200):
        return templates.TemplateResponse(request=request, name="recipe_detail.html", context={
            "stored": stored, "owned": stored.recipe.owner_id == actor,
            "ingredient_names": {item.id: item for item in ingredients.list_ingredients()},
            "base_lines": stored_values(stored)["lines"],
            "servings": str(stored.recipe.base_servings) if servings is None else servings,
            "requirements": (), "error": error,
            "library_slug": source_slug(stored.recipe.provenance.reference),
        }, status_code=status)

    @router.get("/recipes")
    def catalog(request: Request):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        return templates.TemplateResponse(request=request, name="recipes.html", context={
            "recipes": repository.list_visible(acting_owner_id=actor), "actor": actor,
            "owner_label": repository.owner_display_name(acting_owner_id=actor),
        })

    @router.get("/recipes/new")
    def new_recipe(request: Request):
        blocked = gate(request)
        return blocked if blocked is not None else form_page(request)

    @router.post("/recipes")
    async def create_recipe(request: Request):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        form = await request.form()
        values = None
        try:
            recipe_id, _ = read_token(str(form.get("form_token", "")), "create")
            values = form_values(form)
            stored = repository.create(build_recipe(values, recipe_id), acting_owner_id=actor)
        except (ValueError, RecipeAccessError) as error:
            return form_page(request, values=values, error=str(error), status=400)
        except sqlite3.IntegrityError:
            return form_page(request, values=values,
                             error="Recipe could not be saved. Check selected ingredients or reload the catalog.", status=400)
        return RedirectResponse(f"/recipes/{stored.recipe.id}", status_code=303)

    @router.get("/recipes/{recipe_id}")
    def detail(request: Request, recipe_id: str):
        blocked = gate(request)
        return blocked if blocked is not None else detail_page(request, fetch(recipe_id))

    @router.get("/recipes/{recipe_id}/preview")
    def preview(request: Request, recipe_id: str, servings: str = ""):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        stored = fetch(recipe_id)
        try:
            requirements = recipe_requirements(stored.recipe, exact_servings(servings))
        except ValueError as error:
            return detail_page(request, stored, servings=servings, error=str(error), status=400)
        rows = [{"ingredient_id": quantity.ingredient_id,
                 "amount": str(quantity.amount_in(DISPLAY_UNITS[quantity.dimension])),
                 "unit": DISPLAY_UNITS[quantity.dimension]} for quantity in requirements.values()]
        return templates.TemplateResponse(request=request, name="recipe_detail.html", context={
            "stored": stored, "owned": stored.recipe.owner_id == actor, "servings": servings,
            "ingredient_names": {item.id: item for item in ingredients.list_ingredients()},
            "base_lines": stored_values(stored)["lines"],
            "requirements": rows, "error": None,
            "library_slug": source_slug(stored.recipe.provenance.reference),
        })

    @router.get("/recipes/{recipe_id}/edit")
    def edit_recipe(request: Request, recipe_id: str):
        blocked = gate(request)
        return blocked if blocked is not None else form_page(request, stored=fetch(recipe_id, editable=True))

    @router.post("/recipes/{recipe_id}/edit")
    async def save_edit(request: Request, recipe_id: str):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        stored = fetch(recipe_id, editable=True)
        form = await request.form()
        values = None
        try:
            _, revision = read_token(str(form.get("form_token", "")), "edit", recipe_id)
        except ValueError as error:
            return form_page(request, stored=stored, error=str(error), status=400)
        if revision != stored.revision:
            return conflict(request, recipe_id)
        try:
            values = form_values(form)
            repository.update(build_recipe(values, recipe_id), acting_owner_id=actor, expected_revision=revision)
        except RecipeRevisionError:
            return conflict(request, recipe_id)
        except RecipeAccessError:
            raise HTTPException(404, "Recipe not found") from None
        except (ValueError, sqlite3.IntegrityError) as error:
            message = str(error) if isinstance(error, ValueError) else "Check the selected ingredients before saving."
            # Retain the original revision when redisplaying validation errors.
            return form_page(request, stored=stored, values=values, error=message, status=400)
        return RedirectResponse(f"/recipes/{recipe_id}", status_code=303)

    @router.get("/recipes/{recipe_id}/delete")
    def confirm_delete(request: Request, recipe_id: str):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        stored = fetch(recipe_id, editable=True)
        return templates.TemplateResponse(request=request, name="recipe_delete.html", context={
            "stored": stored, "form_token": token("delete", recipe_id, stored.revision), "error": None})

    @router.post("/recipes/{recipe_id}/delete")
    async def delete_recipe(request: Request, recipe_id: str):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        stored = fetch(recipe_id, editable=True)
        form = await request.form()
        try:
            _, revision = read_token(str(form.get("form_token", "")), "delete", recipe_id)
            if revision != stored.revision:
                return conflict(request, recipe_id)
            if str(form.get("confirmed", "")) != "yes":
                raise ValueError("Confirm deletion before continuing.")
            repository.delete(recipe_id, acting_owner_id=actor, expected_revision=revision)
        except RecipeRevisionError:
            return conflict(request, recipe_id)
        except RecipeAccessError:
            raise HTTPException(404, "Recipe not found") from None
        except sqlite3.IntegrityError:
            return templates.TemplateResponse(request=request, name="recipe_delete.html", context={
                "stored": stored, "form_token": token("delete", recipe_id, stored.revision),
                "error": "This recipe is used by a saved meal plan. Remove it from plans before deleting."}, status_code=409)
        except ValueError as error:
            return templates.TemplateResponse(request=request, name="recipe_delete.html", context={
                "stored": stored, "form_token": token("delete", recipe_id, stored.revision),
                "error": str(error)}, status_code=400)
        return RedirectResponse("/recipes", status_code=303)

    def grocery_page(request, *, selected=(), servings=None, snapshot=None, error=None, status=200):
        catalog = repository.list_visible(acting_owner_id=actor)
        return templates.TemplateResponse(request=request, name="groceries.html", context={
            "recipes": catalog, "selected": set(selected), "servings": servings or {},
            **grocery_context(snapshot), "error": error,
            "shopping_url": "/shopping?" + urlencode([
                pair for selection in snapshot.preview.selections for pair in (
                    ("recipe_id", selection.recipe.id),
                    (f"servings_{selection.recipe.id}", str(selection.servings)))]) if snapshot else None,
        }, status_code=status)

    @router.get("/groceries")
    def grocery_selection(request: Request):
        """Choose visible recipes and total servings without saving a meal plan."""
        blocked = gate(request)
        return blocked if blocked is not None else grocery_page(request)

    @router.get("/groceries/preview")
    def grocery_preview(request: Request):
        """Calculate current shared requirements and reviewed pantry shortfalls read-only."""
        blocked = gate(request)
        if blocked is not None:
            return blocked
        selected = request.query_params.getlist("recipe_id")
        servings = {recipe_id: request.query_params.get(f"servings_{recipe_id}", "").strip()
                    for recipe_id in selected}
        try:
            if not 1 <= len(selected) <= 100:
                raise ValueError("Select between 1 and 100 recipes.")
            if len(set(selected)) != len(selected):
                raise ValueError("Choose each recipe once and enter its total requested servings.")
            requests = [RequestedRecipe(recipe_id, exact_servings(servings[recipe_id])) for recipe_id in selected]
            snapshot = grocery_service.preview(requests, acting_owner_id=actor)
        except RecipeAccessError:
            raise HTTPException(404, "Selected recipe not found") from None
        except RecipePrecisionError:
            return grocery_page(request, selected=selected, servings=servings, status=400,
                                error="Selected servings produce an amount below supported precision. Adjust servings or review recipe quantities.")
        except ValueError as error:
            return grocery_page(request, selected=selected, servings=servings, error=str(error), status=400)
        return grocery_page(request, selected=selected, servings=servings, snapshot=snapshot)

    return router
