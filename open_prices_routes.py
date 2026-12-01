"""Explicit fetch, package review and confirmed import of one store's observations."""
from datetime import datetime, timezone
import sqlite3
from uuid import NAMESPACE_URL, uuid5

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from starlette.concurrency import run_in_threadpool

from catalog_repository import CatalogReferenceError
from catalog_web import CatalogWebContext, DISPLAY_UNITS, usd
from open_prices import LOCATION_ID, SOURCE, STORE, OpenPricesError
from products import Money, PriceObservation


def create_open_prices_router(database, templates, *, client, clock):
    router = APIRouter()
    context = CatalogWebContext(database, templates, clock)
    catalog = context.catalog

    def local_store():
        try:
            store = catalog.get_store(STORE.id)
        except CatalogReferenceError:
            return None
        if store != STORE:
            raise ValueError('The local source store conflicts with the fixed Mountain View location.')
        return store

    def page(request, *, error=None, status=200, review=None, product=None):
        try:
            store = local_store()
        except ValueError as conflict:
            store, error, status = None, str(conflict), 409
        cached = client.cached()
        return templates.TemplateResponse(request=request, name='open_prices.html', status_code=status, context={
            'store': STORE, 'registered': store is not None, 'rows': cached[0] if cached else None,
            'excluded': cached[1] if cached else 0, 'error': error, 'usd': usd, 'units': DISPLAY_UNITS,
            'products': catalog.list_products(store_id=STORE.id) if store else (),
            'refresh_token': context.token('refresh_op', STORE.id),
            'setup_token': context.token('setup_op', STORE.id),
            'review_token': context.token('review_op', STORE.id),
            'review': review, 'product': product,
            'save_token': context.token('save_op', scope(review, product)) if review else None})

    def scope(row, product):
        return f'{STORE.id}|{row.identity}|{row.fingerprint}|{product.id}'

    @router.get('/open-prices')
    def index(request: Request):
        blocked = context.gate(request)
        return blocked if blocked is not None else page(request)

    @router.post('/open-prices')
    async def operate(request: Request):
        blocked = context.gate(request)
        if blocked is not None:
            return blocked
        form = await request.form()
        action, token = str(form.get('action', '')), str(form.get('form_token', ''))
        try:
            if action == 'refresh':
                context.verify(token, 'refresh_op', STORE.id)
                # Network work stays off the event loop. Saving never refetches data.
                await run_in_threadpool(client.refresh, today=context.now().date())
                return page(request)
            if action == 'setup':
                context.verify(token, 'setup_op', STORE.id)
                if local_store() is None:
                    catalog.create_store(STORE)
                return page(request)
            if action not in ('review', 'save'):
                raise ValueError('Choose refresh, store setup or a package review.')
            if action == 'review':
                context.verify(token, 'review_op', STORE.id)
            if local_store() is None:
                raise ValueError('Create the Mountain View catalog and review a package first.')
            cached = client.cached()
            if cached is None:
                raise ValueError('Fetched observations expired or the app restarted. Refresh and review again.')
            row = next((row for row in cached[0] if str(row.identity) == str(form.get('observation_id', ''))), None)
            if row is None:
                raise ValueError('Observation is not in the current reviewed source batch.')
            product = catalog.get_product(str(form.get('product_id', '')), store_id=STORE.id)
            if product is None:
                raise ValueError('Choose a reviewed package from the Mountain View catalog.')
            if action == 'review':
                return page(request, review=row, product=product)
            context.verify(token, 'save_op', scope(row, product))
            if str(form.get('confirmed', '')) != 'yes':
                raise ValueError('Confirm barcode, exact package contents and the regular pre-tax price basis.')
            # The source supplies a date, not an exact observation time. Start-of-day
            # UTC is a conservative freshness convention, shown explicitly to users.
            observed_at = datetime.fromisoformat(row.observed_date).replace(tzinfo=timezone.utc)
            observation = PriceObservation(uuid5(NAMESPACE_URL, f'open-prices:{LOCATION_ID}:{row.identity}').hex,
                STORE.id, product.id, product.contents, Money(row.cents), 'estimated', SOURCE,
                row.reference + f' (source date {row.observed_date}; date precision; reviewed package match)',
                observed_at, context.now())
            catalog.append_price(observation)
            return RedirectResponse(f'/catalog/stores/{STORE.id}/products/{product.id}', status_code=303)
        except OpenPricesError as error:
            return page(request, error=str(error), status=502)
        except (ValueError, CatalogReferenceError, sqlite3.IntegrityError) as error:
            message = ('This source observation was already imported. No duplicate was saved.'
                       if isinstance(error, sqlite3.IntegrityError) else str(error))
            return page(request, error=message, status=400)

    return router
