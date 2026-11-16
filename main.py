from decimal import Decimal, InvalidOperation
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
import database

BASE_DIR = Path(__file__).resolve().parent
app = FastAPI(title="Budget & Pantry")
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


def money(cents):
    return "N/A" if cents is None else f"${Decimal(str(cents)) / 100:,.2f}"


templates.env.filters["money"] = money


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
    return templates.TemplateResponse(request=request, name="pantry.html",
                                      context={"items": database.list_items()})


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
