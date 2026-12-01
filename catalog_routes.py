"""Manual immutable catalog entry and append-only price-history pages."""
import sqlite3
import hashlib

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from catalog_repository import CatalogReferenceError
from catalog_web import (CatalogWebContext, DISPLAY_UNITS, amount_input, cents_input,
                         price_age, time_input, usd)
from ingredients import IngredientRepository
from products import Money, PriceObservation, ProductPackage, Store
from quantities import UNITS
from price_csv import COLUMNS, preview_prices


def create_catalog_router(database, templates, *, clock=None):
    context = CatalogWebContext(database, templates, clock)
    catalog = context.catalog
    ingredients = IngredientRepository(database.connection)
    router = APIRouter()

    def store_or_404(store_id):
        try:
            return catalog.get_store(store_id)
        except CatalogReferenceError:
            raise HTTPException(404, "Store not found") from None

    def product_or_404(store_id, product_id):
        store = store_or_404(store_id)
        product = catalog.get_product(product_id, store_id=store_id)
        if product is None:
            raise HTTPException(404, "Product not found")
        return store, product

    def fields(form, names):
        return {name: str(form.get(name, "")).strip() for name in names}

    def overview(request, *, values=None, error=None, status=200):
        return templates.TemplateResponse(request=request, name="catalog.html", context={
            "stores": catalog.list_stores(), "values": values or {}, "error": error,
            "form_token": context.token("create_store", "")}, status_code=status)

    def store_page(request, store_id, *, values=None, error=None, status=200):
        return templates.TemplateResponse(request=request, name="catalog_store.html", context={
            "store": store_or_404(store_id), "products": catalog.list_products(store_id=store_id),
            "ingredients": ingredients.list_ingredients(), "values": values or {}, "error": error,
            "units": tuple(UNITS), "display_units": DISPLAY_UNITS,
            "form_token": context.token("create_product", store_id)}, status_code=status)

    def history_page(request, store_id, product_id, *, values=None, error=None, status=200):
        store, product = product_or_404(store_id, product_id)
        age_text = request.query_params.get("max_age_days", "7")
        try:
            age = price_age(age_text)
        except ValueError as invalid:
            age, error, status = price_age("7"), str(invalid), 400
        now = context.now()
        return templates.TemplateResponse(request=request, name="catalog_product.html", context={
            "store": store, "product": product, "history": catalog.price_history(product_id, store_id=store_id),
            "selection": catalog.select_price(product_id, store_id=store_id, as_of=now, max_price_age=age),
            "as_of": now, "age_text": age_text, "values": values or {}, "error": error,
            "display_units": DISPLAY_UNITS, "usd": usd,
            "form_token": context.token("append_price", store_id + "/" + product_id)}, status_code=status)

    @router.get("/catalog")
    def index(request: Request):
        blocked = context.gate(request)
        return blocked if blocked is not None else overview(request)

    @router.post("/catalog/stores")
    async def create_store(request: Request):
        blocked = context.gate(request)
        if blocked is not None:
            return blocked
        form = await request.form()
        values = fields(form, ("name", "location"))
        try:
            identity = context.verify(str(form.get("form_token", "")), "create_store", "")
            catalog.create_store(Store(identity, values["name"], values["location"]))
        except (ValueError, sqlite3.IntegrityError) as error:
            message = str(error) if isinstance(error, ValueError) else "This entry already exists. Reload before adding another."
            return overview(request, values=values, error=message, status=400)
        return RedirectResponse(f"/catalog/stores/{identity}", status_code=303)

    @router.get("/catalog/stores/{store_id}")
    def store_detail(request: Request, store_id: str):
        blocked = context.gate(request)
        return blocked if blocked is not None else store_page(request, store_id)

    @router.post("/catalog/stores/{store_id}/products")
    async def create_product(request: Request, store_id: str):
        blocked = context.gate(request)
        if blocked is not None:
            return blocked
        store_or_404(store_id)
        form = await request.form()
        values = fields(form, ("name", "ingredient_id", "amount", "unit", "mapping_note", "mapping_source"))
        try:
            identity = context.verify(str(form.get("form_token", "")), "create_product", store_id)
            if str(form.get("confirmed", "")) != "yes":
                raise ValueError("Confirm the ingredient and total contents of one package.")
            product = ProductPackage(identity, store_id, values["name"],
                                     amount_input(values["ingredient_id"], values["amount"], values["unit"]),
                                     values["mapping_note"], values["mapping_source"], context.now())
            catalog.create_product(product)
        except (ValueError, CatalogReferenceError, sqlite3.IntegrityError) as error:
            message = str(error) if not isinstance(error, sqlite3.IntegrityError) else "Check the selected ingredient or reload before adding a package."
            return store_page(request, store_id, values=values, error=message, status=400)
        return RedirectResponse(f"/catalog/stores/{store_id}/products/{identity}", status_code=303)

    @router.get("/catalog/stores/{store_id}/products/{product_id}")
    def price_history(request: Request, store_id: str, product_id: str):
        blocked = context.gate(request)
        return blocked if blocked is not None else history_page(request, store_id, product_id)

    @router.post("/catalog/stores/{store_id}/products/{product_id}/prices")
    async def append_price(request: Request, store_id: str, product_id: str):
        blocked = context.gate(request)
        if blocked is not None:
            return blocked
        _, product = product_or_404(store_id, product_id)
        form = await request.form()
        values = fields(form, ("price", "status", "source", "source_reference", "observed_at", "valid_until"))
        try:
            identity = context.verify(str(form.get("form_token", "")), "append_price", store_id + "/" + product_id)
            if str(form.get("confirmed", "")) != "yes":
                raise ValueError("Confirm the whole-package pre-tax price and its declared source status.")
            observation = PriceObservation(
                identity, store_id, product_id, product.contents, Money(cents_input(values["price"])),
                values["status"], values["source"], values["source_reference"],
                time_input(values["observed_at"]), context.now(),
                time_input(values["valid_until"]) if values["valid_until"] else None)
            catalog.append_price(observation)
        except (ValueError, CatalogReferenceError, sqlite3.IntegrityError) as error:
            message = str(error) if not isinstance(error, sqlite3.IntegrityError) else "Observation already exists. Reload to append a new record."
            return history_page(request, store_id, product_id, values=values, error=message, status=400)
        return RedirectResponse(f"/catalog/stores/{store_id}/products/{product_id}", status_code=303)

    def import_page(request, store_id, *, text='', rows=(), error=None, status=200, confirmation=None):
        store = store_or_404(store_id)
        products = catalog.list_products(store_id=store_id)
        return templates.TemplateResponse(request=request, name='price_import.html', context={
            'store': store, 'products': products, 'csv_text': text,
            'header': ','.join(COLUMNS), 'rows': rows, 'error': error,
            'usd': usd, 'display_units': DISPLAY_UNITS,
            'form_token': context.token('preview_csv', store_id), 'confirmation': confirmation}, status_code=status)

    @router.get('/catalog/stores/{store_id}/import-prices')
    def price_import(request: Request, store_id: str):
        blocked = context.gate(request)
        return blocked if blocked is not None else import_page(request, store_id)

    @router.post('/catalog/stores/{store_id}/import-prices')
    async def price_import_post(request: Request, store_id: str):
        blocked = context.gate(request)
        if blocked is not None:
            return blocked
        store_or_404(store_id)
        form = await request.form()
        text = str(form.get('csv_text', ''))
        saving = str(form.get('action', '')) == 'save'
        # Bind confirmation to the exact data and store; do not trust hidden rows.
        scope = store_id + '/' + hashlib.sha256(text.encode()).hexdigest()
        try:
            batch_id = context.verify(str(form.get('form_token', '')),
                'save_csv' if saving else 'preview_csv', scope if saving else store_id)
            products = {product.id: product for product in catalog.list_products(store_id=store_id)}
            rows = preview_prices(text, store_id=store_id, products=products, now=context.now(), batch_id=batch_id)
            if saving:
                if str(form.get('confirmed', '')) != 'yes':
                    raise ValueError('Confirm the regular pre-tax package prices and their declared sources.')
                catalog.append_prices(rows)
                return RedirectResponse(f'/catalog/stores/{store_id}', status_code=303)
            return import_page(request, store_id, text=text, rows=rows, confirmation=context.token('save_csv', scope))
        except (ValueError, CatalogReferenceError, sqlite3.IntegrityError) as error:
            message = ('This batch was already saved or conflicts with existing records. No rows were imported.'
                       if isinstance(error, sqlite3.IntegrityError) else str(error))
            return import_page(request, store_id, text=text[:64000], error=message, status=400)

    return router
