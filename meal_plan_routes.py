"""Local weekly-plan pages with signed recipe-review snapshots and owner scoping."""
import base64
from datetime import date
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from grocery_views import grocery_context
from meal_plans import DAYS, MEAL_SLOTS, MealPlan, MealPlanEntry
from meal_plan_repository import (MealPlanAccessError, MealPlanRecipeChangedError,
                                  MealPlanRepository, MealPlanRevisionError, MealPlanService)
from migrations import MigrationError, migration_status
from recipe_repository import RecipeAccessError, RecipeRepository
from recipe_routes import exact_servings


def create_meal_plan_router(database, templates):
    """Bind plan pages to an existing database and the server-selected local owner."""
    router = APIRouter()
    plans = MealPlanRepository(database.connection)
    service = MealPlanService(database.connection)
    recipes = RecipeRepository(database.connection)
    actor = os.environ.get("SMART_GROCERY_OWNER_ID", "").strip()
    key = secrets.token_bytes(32)

    def gate(request):
        try:
            if migration_status(database.DATABASE_PATH).version >= 4 and actor:
                recipes.owner_display_name(acting_owner_id=actor)
                return None
        except (MigrationError, RecipeAccessError, sqlite3.Error, OSError):
            pass
        return templates.TemplateResponse(request=request, name="meal_plans_unavailable.html",
                                          context={}, status_code=503)

    def sign(action, plan_id, revision, accepted_recipes):
        # Preserve exactly which recipe revisions were visible when this form loaded.
        payload = base64.urlsafe_b64encode(json.dumps(
            [action, plan_id, revision, actor, accepted_recipes]).encode()).decode()
        return payload + "." + hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()

    def verify(raw, action, plan_id=None):
        try:
            payload, signature = raw.rsplit(".", 1)
            if not hmac.compare_digest(signature, hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()):
                raise ValueError
            chosen_action, chosen_id, revision, chosen_actor, accepted = json.loads(base64.urlsafe_b64decode(payload))
            if chosen_action != action or chosen_actor != actor or (plan_id and chosen_id != plan_id):
                raise ValueError
            return chosen_id, revision, accepted
        except (ValueError, TypeError, UnicodeError):
            raise ValueError("Plan form expired or is invalid. Reload before trying again.") from None

    def fetch(plan_id):
        stored = plans.get(plan_id, acting_owner_id=actor)
        if stored is None:
            raise HTTPException(404, "Meal plan not found")
        return stored

    def form_page(request, *, stored=None, values=None, accepted=None, error=None, status=200):
        catalog = recipes.list_visible(acting_owner_id=actor)
        if accepted is None:
            accepted = {recipe.recipe.id: recipe.revision for recipe in catalog}
        if values is None:
            values = {"name": stored.plan.name if stored else "Weekly meal plan",
                      "week_start": stored.plan.week_start.isoformat() if stored else "",
                      "entries": [{"day": str(entry.day), "slot": entry.slot,
                                   "recipe_id": entry.recipe_id, "servings": str(entry.servings)}
                                  for entry in stored.plan.entries] if stored else [
                                      {"day": "0", "slot": "dinner", "recipe_id": "", "servings": "1"}]}
        return templates.TemplateResponse(request=request, name="meal_plan_form.html", context={
            "stored": stored, "values": values, "recipes": catalog, "days": DAYS,
            "slots": MEAL_SLOTS, "recipe_ids": {recipe.recipe.id for recipe in catalog}, "error": error,
            "form_token": sign("edit" if stored else "create", stored.plan.id if stored else uuid4().hex,
                               stored.revision if stored else 0, accepted),
        }, status_code=status)

    def read_values(form):
        columns = {field: [str(value).strip() for value in form.getlist(field)]
                   for field in ("day", "slot", "recipe_id", "servings")}
        if len({len(values) for values in columns.values()}) != 1 or not 1 <= len(columns["day"]) <= 28:
            raise ValueError("Provide between 1 and 28 complete meal rows.")
        return {"name": str(form.get("name", "")).strip(),
                "week_start": str(form.get("week_start", "")).strip(),
                "entries": [dict(zip(columns, row)) for row in zip(*columns.values())]}

    def build(values, plan_id, accepted):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", values["week_start"]):
            raise ValueError("Choose the plan week's Monday date.")
        entries = []
        for entry in values["entries"]:
            if entry["recipe_id"] not in accepted:
                raise ValueError("Choose an available recipe from this form, or reload for newer choices.")
            if not re.fullmatch(r"[0-6]", entry["day"]):
                raise ValueError("Choose a day from Monday through Sunday.")
            entries.append(MealPlanEntry(int(entry["day"]), entry["slot"], entry["recipe_id"],
                                         exact_servings(entry["servings"]), accepted[entry["recipe_id"]]))
        return MealPlan(plan_id, actor, values["name"], date.fromisoformat(values["week_start"]), tuple(entries))

    def detail_page(request, plan_id, *, review=None, snapshot=None, error=None, status=200):
        try:
            review = review or service.review(plan_id, acting_owner_id=actor)
        except MealPlanAccessError:
            raise HTTPException(404, "Meal plan not found") from None
        return templates.TemplateResponse(request=request, name="meal_plan_detail.html", context={
            "review": review, "days": DAYS, "error": error, **grocery_context(snapshot),
        }, status_code=status)

    def conflict(request, plan_id):
        return detail_page(request, plan_id, status=409,
                           error="The plan or a selected recipe changed. Edit and review the current plan before saving again.")

    @router.get("/meal-plans")
    def catalog(request: Request):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        return templates.TemplateResponse(request=request, name="meal_plans.html",
                                          context={"plans": plans.list_owned(acting_owner_id=actor)})

    @router.get("/meal-plans/new")
    def new_plan(request: Request):
        blocked = gate(request)
        return blocked if blocked is not None else form_page(request)

    async def save(request, stored=None):
        form = await request.form()
        values, accepted = None, None
        try:
            plan_id, revision, accepted = verify(str(form.get("form_token", "")),
                                                  "edit" if stored else "create", stored.plan.id if stored else None)
            if stored and stored.revision != revision:
                return conflict(request, stored.plan.id)
            values = read_values(form)
            plan = build(values, plan_id, accepted)
            if stored:
                plans.update(plan, acting_owner_id=actor, expected_revision=revision)
            else:
                plans.create(plan, acting_owner_id=actor)
        except (MealPlanRevisionError, MealPlanRecipeChangedError) as error:
            if stored:
                return conflict(request, stored.plan.id)
            return form_page(request, values=values, accepted=accepted, error=str(error), status=409)
        except MealPlanAccessError:
            raise HTTPException(404, "Meal plan not found") from None
        except (ValueError, RecipeAccessError, sqlite3.IntegrityError) as error:
            message = str(error) if not isinstance(error, sqlite3.IntegrityError) else "Plan could not be saved. Reload and check your selections."
            return form_page(request, stored=stored, values=values, accepted=accepted, error=message, status=400)
        return RedirectResponse(f"/meal-plans/{plan_id}", status_code=303)

    @router.post("/meal-plans")
    async def create_plan(request: Request):
        blocked = gate(request)
        return blocked if blocked is not None else await save(request)

    @router.get("/meal-plans/{plan_id}")
    def detail(request: Request, plan_id: str):
        blocked = gate(request)
        return blocked if blocked is not None else detail_page(request, plan_id)

    @router.get("/meal-plans/{plan_id}/edit")
    def edit(request: Request, plan_id: str):
        blocked = gate(request)
        return blocked if blocked is not None else form_page(request, stored=fetch(plan_id))

    @router.post("/meal-plans/{plan_id}/edit")
    async def update(request: Request, plan_id: str):
        blocked = gate(request)
        return blocked if blocked is not None else await save(request, fetch(plan_id))

    def render_groceries(request, plan_id, *, checklist=False):
        """Share one authorized calculation for detailed and printable views."""
        blocked = gate(request)
        if blocked is not None:
            return blocked
        try:
            result = service.preview(plan_id, acting_owner_id=actor)
        except MealPlanAccessError:
            raise HTTPException(404, "Meal plan not found") from None
        except MealPlanRecipeChangedError as error:
            return detail_page(request, plan_id, error=str(error), status=409)
        except ValueError as error:
            return detail_page(request, plan_id, error=str(error), status=400)
        if checklist:
            return templates.TemplateResponse(request=request, name="grocery_checklist.html", context={
                'review': result.review, **grocery_context(result.groceries)})
        return detail_page(request, plan_id, review=result.review, snapshot=result.groceries)

    @router.get("/meal-plans/{plan_id}/groceries")
    def grocery_preview(request: Request, plan_id: str):
        return render_groceries(request, plan_id)

    @router.get("/meal-plans/{plan_id}/grocery-list")
    def grocery_checklist(request: Request, plan_id: str):
        return render_groceries(request, plan_id, checklist=True)

    @router.get("/meal-plans/{plan_id}/delete")
    def confirm_delete(request: Request, plan_id: str):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        stored = fetch(plan_id)
        return templates.TemplateResponse(request=request, name="meal_plan_delete.html", context={
            "stored": stored, "form_token": sign("delete", plan_id, stored.revision, {}), "error": None})

    @router.post("/meal-plans/{plan_id}/delete")
    async def delete(request: Request, plan_id: str):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        stored = fetch(plan_id)
        form = await request.form()
        try:
            _, revision, _ = verify(str(form.get("form_token", "")), "delete", plan_id)
            if revision != stored.revision:
                return conflict(request, plan_id)
            if str(form.get("confirmed", "")) != "yes":
                raise ValueError("Confirm plan deletion before continuing.")
            plans.delete(plan_id, acting_owner_id=actor, expected_revision=revision)
        except MealPlanRevisionError:
            return conflict(request, plan_id)
        except MealPlanAccessError:
            raise HTTPException(404, "Meal plan not found") from None
        except ValueError as error:
            return templates.TemplateResponse(request=request, name="meal_plan_delete.html", context={
                "stored": stored, "form_token": sign("delete", plan_id, stored.revision, {}), "error": str(error)},
                status_code=400)
        return RedirectResponse("/meal-plans", status_code=303)

    return router
