"""Read-only package/price selection for current groceries or an accepted saved plan."""
from fastapi import APIRouter, HTTPException, Request

from catalog_repository import CatalogReferenceError
from catalog_web import CatalogWebContext, DISPLAY_UNITS, price_age, usd
from groceries import RequestedRecipe
from grocery_views import pantry_review_items
from meal_plan_repository import MealPlanAccessError, MealPlanRecipeChangedError
from recipe_repository import RecipeAccessError
from recipe_routes import exact_servings
from shopping import ShoppingPreviewService
from shopping_store import selected_store_id


def create_shopping_router(database, templates, *, clock=None):
    context = CatalogWebContext(database, templates, clock)
    service = ShoppingPreviewService(database.connection)
    router = APIRouter()

    def page(request, *, snapshot=None, source_fields=(), selections=None,
             age_text="7", error=None, status=200, plan_recovery_id=None):
        choices = selections or {}
        lines = []
        if snapshot is not None:
            recovery = pantry_review_items(snapshot.groceries)
            estimates = {line.ingredient_id: line for line in snapshot.estimate.lines} if snapshot.estimate else {}
            names = {item.id: item for item in snapshot.groceries.ingredients}
            for line in snapshot.groceries.preview.lines:
                identity = line.required.ingredient_id
                unit = DISPLAY_UNITS[line.required.dimension]
                estimate_line = estimates.get(identity)
                purchase = estimate_line.estimate if estimate_line else None
                selection = snapshot.prices.get(purchase.product.id) if purchase else None
                lines.append({"ingredient": names[identity], "unit": unit,
                              "missing": str(line.missing.amount_in(unit)) if line.missing is not None else None,
                              "review_items": recovery.get(identity, []),
                              "choices": snapshot.choices.get(identity, ()), "selected": choices.get(identity, ""),
                              "line": estimate_line, "purchase": purchase, "selection": selection,
                              "issue": selection.state if selection and selection.state != "fresh" else (
                                  estimate_line.issue if estimate_line else None)})
        return templates.TemplateResponse(request=request, name="shopping.html", context={
            "snapshot": snapshot, "lines": lines, "source_fields": source_fields, "age_text": age_text,
            "display_units": DISPLAY_UNITS, "usd": usd, "error": error, "plan_recovery_id": plan_recovery_id,
        }, status_code=status)

    @router.get("/shopping")
    def estimate(request: Request):
        blocked = context.gate(request)
        if blocked is not None:
            return blocked
        query = request.query_params
        plan_id = query.get("plan_id", "").strip()
        selected = query.getlist("recipe_id")
        age_text = query.get("max_age_days", "7").strip()
        source_fields = []
        selections = {key.removeprefix("product_"): value for key, value in query.items()
                      if key.startswith("product_") and value}
        if not plan_id and not selected:
            return page(request)
        try:
            age = price_age(age_text)
            if len(selected) > 100 or len(set(selected)) != len(selected):
                raise ValueError("Choose each recipe once and no more than 100 recipes.")
            requests = []
            if plan_id:
                source_fields.append(("plan_id", plan_id))
            for identity in selected:
                amount = query.get(f"servings_{identity}", "").strip()
                requests.append(RequestedRecipe(identity, exact_servings(amount)))
                source_fields.extend((("recipe_id", identity), (f"servings_{identity}", amount)))
            snapshot = service.preview(acting_owner_id=context.actor, requests=requests, plan_id=plan_id or None,
                                       store_id=query.get("store_id") or selected_store_id(request, database, context.actor), selected_products=selections,
                                       as_of=context.now(), max_price_age=age)
        except (MealPlanAccessError, RecipeAccessError):
            raise HTTPException(404, "Selected plan or recipe not found") from None
        except CatalogReferenceError:
            raise HTTPException(404, "Selected store or product not found") from None
        except MealPlanRecipeChangedError as error:
            # This exception follows the service's owned-plan check. Unknown or
            # foreign IDs take the separate generic 404 path without recovery IDs.
            return page(request, source_fields=source_fields, age_text=age_text, error=str(error), status=409,
                        plan_recovery_id=plan_id)
        except ValueError as error:
            return page(request, source_fields=source_fields, age_text=age_text, error=str(error), status=400)
        return page(request, snapshot=snapshot, source_fields=source_fields, selections=selections, age_text=age_text)

    return router
