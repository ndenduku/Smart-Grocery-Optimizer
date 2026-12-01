from decimal import Decimal, InvalidOperation
from datetime import datetime, timezone
from pathlib import Path
import os
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
import database
from ingredient_routes import create_ingredient_router
from recipe_routes import create_recipe_router
from meal_plan_routes import create_meal_plan_router
from catalog_routes import create_catalog_router
from shopping_routes import create_shopping_router
from nutrition_routes import create_nutrition_router
from target_routes import create_target_router
from dietary_routes import create_dietary_router
from planner_routes import create_planner_router
from category_routes import create_category_router
from open_prices import OpenPricesClient
from open_prices_routes import create_open_prices_router
from recipe_library_routes import create_recipe_library_router
from store_routes import create_store_router
from shopping_store import selected_store_id
from open_prices import STORE as SUPPORTED_STORE
from simple_grocery import ProductCatalogClient
from simple_grocery_routes import create_simple_grocery_router
from recommendation_routes import create_recommendation_router

BASE_DIR = Path(__file__).resolve().parent
app = FastAPI(title="Smart Grocery Optimizer")
# Evidence ingestion and current price/nutrition previews share this UTC clock.
app.state.clock = lambda: datetime.now(timezone.utc)
app.state.open_prices_client = OpenPricesClient()
app.state.product_catalog_client = ProductCatalogClient()
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
shopping_actor = os.environ.get('SMART_GROCERY_OWNER_ID', '').strip()
# Header preference lookup stays database-independent, including on the help page.
templates.env.globals['shopping_store'] = lambda request: (
    SUPPORTED_STORE if selected_store_id(request, database, shopping_actor) else None)
app.include_router(create_store_router(database, templates, clock=lambda: app.state.clock()))
app.include_router(create_simple_grocery_router(database, templates, client=app.state.product_catalog_client,
                                              clock=lambda: app.state.clock()))
app.include_router(create_category_router(database, templates))
# New review pages are isolated from the legacy pantry routes and never migrate data.
app.include_router(create_ingredient_router(database, templates))
app.include_router(create_recipe_router(database, templates))
app.include_router(create_recipe_library_router(database, templates))
app.include_router(create_recommendation_router(database, templates))
app.include_router(create_meal_plan_router(database, templates))
app.include_router(create_catalog_router(database, templates, clock=lambda: app.state.clock()))
app.include_router(create_open_prices_router(database, templates, client=app.state.open_prices_client,
                                            clock=lambda: app.state.clock()))
app.include_router(create_shopping_router(database, templates, clock=lambda: app.state.clock()))
app.include_router(create_nutrition_router(database, templates, clock=lambda: app.state.clock()))
app.include_router(create_target_router(database, templates, clock=lambda: app.state.clock()))
app.include_router(create_dietary_router(database, templates, clock=lambda: app.state.clock()))
app.include_router(create_planner_router(database, templates, clock=lambda: app.state.clock()))


def money(cents):
    return "N/A" if cents is None else f"${Decimal(str(cents)) / 100:,.2f}"


templates.env.filters["money"] = money


@app.get('/guide')
def getting_started(request: Request):
    """Keep workflow/setup guidance available without opening a database."""
    return templates.TemplateResponse(request=request, name='guide.html', context={})


def price_cents(value):
    try:
        amount = Decimal(value)
        if not amount.is_finite() or not 0 <= amount <= 1000000:
            raise ValueError
        if amount * 100 != (amount * 100).to_integral_value():
            raise ValueError
        return int(amount * 100)
    except (InvalidOperation, ValueError):
        raise ValueError("Price must be between 0 and 1,000,000 with at most two decimal places.")


def item_or_404(item_id):
    item = database.get_item(item_id)
    if item is None:
        raise HTTPException(404, "Pantry item not found")
    return item


def form_response(request, values, item_id=None, error=None):
    return templates.TemplateResponse(request=request, name="item_form.html",
        context=dict(values=values, item_id=item_id, error=error,
                     categories=database.get_categories()), status_code=400 if error else 200)


async def save_item(request, item_id=None):
    if item_id is not None:
        item_or_404(item_id)
    form = await request.form()
    values = {key: str(form.get(key, "")).strip()
              for key in ("name", "category_id", "quantity", "unit", "unit_price")}
    try:
        if not values["name"] or not values["unit"]:
            raise ValueError("Name and unit are required.")
        try:
            category_id = int(values["category_id"])
        except ValueError:
            raise ValueError("Select a valid category.")
        if category_id not in {c["id"] for c in database.get_categories()}:
            raise ValueError("Select a valid category.")
        try:
            quantity = Decimal(values["quantity"])
        except InvalidOperation:
            raise ValueError("Quantity must be a valid number.")
        if not quantity.is_finite() or not 0 <= quantity <= 1000000:
            raise ValueError("Quantity must be between 0 and 1,000,000.")
        cents = price_cents(values["unit_price"])
        database.save_item(values["name"], category_id, float(quantity), values["unit"], cents, item_id)
    except ValueError as error:
        return form_response(request, values, item_id, str(error))
    return RedirectResponse("/pantry", status_code=303)


@app.get("/")
def read_root():
    return RedirectResponse("/pantry", status_code=303)


@app.get("/pantry")
def pantry(request: Request):
    # Reflect the mapping trigger's current state after a redirect or later reload,
    # rather than trusting a browser-supplied "saved" message or stale form state.
    items, reviewed_ids = database.pantry_overview()
    return templates.TemplateResponse(request=request, name="pantry.html",
        context={"items": items, "reviewed_ids": reviewed_ids,
            "needs_review_count": sum(item['id'] not in reviewed_ids for item in items) if reviewed_ids is not None else 0})


@app.get("/pantry/new")
def new_item(request: Request):
    return form_response(request, {"quantity": "1", "unit_price": "0.00"})


@app.post("/pantry")
async def create_item(request: Request):
    return await save_item(request)


@app.get("/pantry/{item_id}/edit")
def edit_item(request: Request, item_id: int):
    values = dict(item_or_404(item_id))
    values["unit_price"] = f"{Decimal(values['unit_price_cents']) / 100:.2f}"
    return form_response(request, values, item_id)


@app.post("/pantry/{item_id}/edit")
async def update_item(request: Request, item_id: int):
    return await save_item(request, item_id)


@app.post("/pantry/{item_id}/delete")
def delete_item(item_id: int):
    item_or_404(item_id)
    database.delete_item(item_id)
    return RedirectResponse("/pantry", status_code=303)


@app.get("/reports")
def reports(request: Request, category_id: str = "", min_price: str = "", max_price: str = ""):
    categories = database.get_categories()
    error, items, stats = None, [], None
    try:
        try:
            category = int(category_id) if category_id else None
        except ValueError:
            raise ValueError("Select a valid category.")
        if category is not None and category not in {c["id"] for c in categories}:
            raise ValueError("Select a valid category.")
        minimum = price_cents(min_price) if min_price else None
        maximum = price_cents(max_price) if max_price else None
        if minimum is not None and maximum is not None and minimum > maximum:
            raise ValueError("Minimum price must not exceed maximum price.")
        items, stats = database.report(category, minimum, maximum)
    except ValueError as exc:
        error = str(exc)
    return templates.TemplateResponse(request=request, name="reports.html",
        context=dict(categories=categories, category_id=category_id, min_price=min_price,
                     max_price=max_price, items=items, stats=stats, error=error),
        status_code=400 if error else 200)
