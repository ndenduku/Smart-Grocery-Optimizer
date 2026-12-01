"""Signed category forms for the existing local/global pantry namespace."""
import base64
import hashlib
import hmac
import json
import secrets
import sqlite3

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from category_repository import CategoryChangedError, CategoryMissingError, CategoryRepository
from migrations import MigrationError, migration_status


def create_category_router(database, templates):
    router = APIRouter()
    repository = CategoryRepository(database.connection)
    key = secrets.token_bytes(32)

    def gate(request):
        try:
            if migration_status(database.DATABASE_PATH).version >= 1:
                return None
        except (MigrationError, OSError, sqlite3.Error):
            pass
        return templates.TemplateResponse(request=request, name='categories_unavailable.html', context={}, status_code=503)

    def token(action, category=None):
        # Existing names are concurrency snapshots; no category ID/name is
        # accepted from unsigned browser fields when deciding what to rename.
        payload = base64.urlsafe_b64encode(json.dumps([action, category.id if category else None,
            category.name if category else None]).encode()).decode()
        return payload + '.' + hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()

    def verify(raw, action, identity=None):
        try:
            payload, signature = raw.rsplit('.', 1)
            expected = hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(signature, expected):
                raise ValueError
            chosen_action, chosen_id, original_name = json.loads(base64.urlsafe_b64decode(payload))
            if chosen_action != action or chosen_id != identity:
                raise ValueError
            return original_name
        except (ValueError, TypeError, UnicodeError):
            raise ValueError('Category form expired or is invalid. Reload before saving.') from None

    def fetch(identity):
        try:
            return repository.get(identity)
        except CategoryMissingError:
            raise HTTPException(404, 'Category not found') from None

    def catalog(request, *, name='', error=None, status=200):
        return templates.TemplateResponse(request=request, name='categories.html', context={
            'categories': repository.list(), 'name': name, 'error': error, 'form_token': token('create')}, status_code=status)

    def edit_form(request, category, *, name=None, error=None, status=200, original_token=None):
        return templates.TemplateResponse(request=request, name='category_form.html', context={
            'category': category, 'name': category.name if name is None else name, 'error': error,
            'form_token': token('rename', category) if original_token is None else original_token}, status_code=status)

    def conflict(request, identity, error, status=409):
        return templates.TemplateResponse(request=request, name='category_conflict.html', context={
            'category_id': identity, 'error': str(error)}, status_code=status)

    @router.get('/categories')
    def index(request: Request):
        blocked = gate(request)
        return blocked if blocked is not None else catalog(request)

    @router.post('/categories')
    async def create(request: Request):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        form = await request.form()
        name = str(form.get('name', ''))
        try:
            verify(str(form.get('form_token', '')), 'create')
            repository.create(name)
        except ValueError as error:
            return catalog(request, name=name, error=str(error), status=400)
        return RedirectResponse('/categories', status_code=303)

    @router.get('/categories/{category_id}/edit')
    def edit(request: Request, category_id: int):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        if category_id < 1:
            raise HTTPException(404, 'Category not found')
        return edit_form(request, fetch(category_id))

    @router.post('/categories/{category_id}/edit')
    async def rename(request: Request, category_id: int):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        if category_id < 1:
            raise HTTPException(404, 'Category not found')
        current = fetch(category_id)
        form = await request.form()
        raw = str(form.get('form_token', ''))
        try:
            original_name = verify(raw, 'rename', category_id)
        except ValueError as error:
            return conflict(request, category_id, error, status=400)
        if current.name != original_name:
            return conflict(request, category_id, 'Category changed. Reload and review its current name before saving.')
        name = str(form.get('name', ''))
        try:
            repository.rename(category_id, name, expected_name=original_name)
        except CategoryChangedError as error:
            return conflict(request, category_id, error)
        except CategoryMissingError:
            raise HTTPException(404, 'Category not found') from None
        except ValueError as error:
            return edit_form(request, current, name=name, error=str(error), status=400, original_token=raw)
        return RedirectResponse('/categories', status_code=303)

    return router
