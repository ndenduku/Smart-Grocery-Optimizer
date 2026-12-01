"""Explicit shopping-store selection, with one supported external-data location."""
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse

from catalog_repository import CatalogReferenceError
from catalog_web import CatalogWebContext
from open_prices import STORE
from shopping_store import COOKIE, cookie_value, selected_store_id


def create_store_router(database, templates, *, clock=None):
    context = CatalogWebContext(database, templates, clock)
    router = APIRouter()

    def page(request, *, error=None, status=200):
        return templates.TemplateResponse(request=request, name='stores.html', status_code=status, context={
            'supported_store': STORE, 'selected': selected_store_id(request, database, context.actor),
            'error': error, 'form_token': context.token('choose_store', STORE.id)})

    @router.get('/stores')
    def index(request: Request):
        blocked = context.gate(request)
        return blocked if blocked is not None else page(request)

    @router.post('/stores')
    async def choose(request: Request):
        blocked = context.gate(request)
        if blocked is not None:
            return blocked
        form = await request.form()
        try:
            context.verify(str(form.get('form_token', '')), 'choose_store', STORE.id)
            if str(form.get('store_id', '')) != STORE.id:
                raise ValueError('Choose the supported Mountain View Walmart.')
            try:
                stored = context.catalog.get_store(STORE.id)
            except CatalogReferenceError:
                # This POST is the explicit action; GET pages never create stores.
                stored = context.catalog.create_store(STORE)
            if stored != STORE:
                raise ValueError('The source store ID has conflicting location data. No selection was changed.')
        except ValueError as error:
            return page(request, error=str(error), status=400)
        response = RedirectResponse('/recipes', status_code=303)
        response.set_cookie(COOKIE, cookie_value(database, context.actor), max_age=31536000,
                            httponly=True, samesite='strict', secure=request.url.scheme == 'https')
        return response

    return router
