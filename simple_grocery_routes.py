"""Manual product picking and read-only observed-price totals, independent of recipes."""
from datetime import date
import re

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from catalog_web import CatalogWebContext, price_age, usd
from open_prices import STORE, OpenPricesError
from shopping_store import cookie_value
from simple_grocery import calculate_list


def create_simple_grocery_router(database, templates, *, client, clock):
    context = CatalogWebContext(database, templates, clock)
    router = APIRouter()

    def page(request, *, selections=None, age_text='30', lines=(), total=None,
             error=None, status=200, submitted=False):
        catalog = client.cached()
        choices = dict(selections or [])
        try:
            age = price_age(age_text).days
        except ValueError:
            age = 30
        today = context.now().date()
        rows = []
        if catalog:
            for product in catalog.products:
                observed = product.observation
                days = (today - date.fromisoformat(observed.observed_date)).days
                rows.append({'product': product, 'age': days, 'blocked': product.conflicting or not 0 <= days <= age,
                             'selected': observed.barcode in choices, 'quantity': choices.get(observed.barcode, '1')})
        return templates.TemplateResponse(request=request, name='simple_grocery.html', status_code=status, context={
            'store': STORE, 'catalog': catalog, 'rows': rows, 'age_text': age_text,
            'lines': lines, 'total': total, 'usd': usd, 'error': error, 'submitted': submitted,
            'storage_scope': cookie_value(database, context.actor),
            'refresh_token': context.token('simple_refresh', STORE.id),
            'list_token': context.token('simple_total', catalog.fingerprint) if catalog else None})

    @router.get('/grocery-list')
    def index(request: Request):
        blocked = context.gate(request)
        return blocked if blocked is not None else page(request)

    @router.post('/grocery-list')
    async def operate(request: Request):
        blocked = context.gate(request)
        if blocked is not None:
            return blocked
        form = await request.form()
        action = str(form.get('action', ''))
        age_text = str(form.get('max_age_days', '30')).strip()
        selected = form.getlist('product_id')
        selections = [(str(code), str(form.get('qty_' + str(code), '')).strip()) for code in selected]
        try:
            if action == 'refresh':
                context.verify(str(form.get('form_token', '')), 'simple_refresh', STORE.id)
                await run_in_threadpool(client.refresh, today=context.now().date())
                return page(request)
            if action not in ('calculate', 'policy'):
                raise ValueError('Fetch products or calculate your selected grocery list.')
            catalog = client.cached()
            if catalog is None:
                raise ValueError('The catalog cache expired or the app restarted. Fetch products again; browser selections can be restored.')
            context.verify(str(form.get('form_token', '')), 'simple_total', catalog.fingerprint)
            age = price_age(age_text).days
            if action == 'policy':
                return page(request, selections=selections, age_text=age_text, submitted=True)
            if any(not re.fullmatch(r'[0-9]{1,2}', quantity) for _, quantity in selections):
                raise ValueError('Choose whole item quantities from 1 to 99.')
            lines, total = calculate_list(catalog, [(code, int(qty)) for code, qty in selections],
                                          today=context.now().date(), max_age_days=age)
            return page(request, selections=selections, age_text=age_text, lines=lines, total=total, submitted=True)
        except OpenPricesError as error:
            return page(request, error=str(error), status=502)
        except ValueError as error:
            return page(request, selections=selections, age_text=age_text, error=str(error), status=400, submitted=True)

    return router
