"""Offline searchable library and two-phase import; source previews stay outside planning."""
import sqlite3

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from catalog_web import CatalogWebContext
from ingredients import IngredientRepository
from quantities import UNITS
from recipe_library import (blank_review, build_reviewed_recipe, load_library,
                            read_review, review_digest, source_fingerprint)
from recipe_repository import RecipeRepository
from recipe_browsing import (ALLERGENS, DIETS, RULES, BrowseFilters, browse_library,
                             load_dietary_reviews, page_url, parse_filters, source_screen)


def create_recipe_library_router(database, templates):
    context = CatalogWebContext(database, templates)
    repository = RecipeRepository(database.connection)
    ingredients = IngredientRepository(database.connection)
    router = APIRouter()

    def gate(request):
        return context.gate(request, minimum_version=3, template='recipes_unavailable.html')

    def source_for(slug):
        bundle = load_library()
        source = next((row for row in bundle['recipes'] if row['slug'] == slug), None)
        if source is None:
            raise HTTPException(404, 'Source recipe not found')
        return bundle, source

    def page(request, bundle, source, *, values=None, error=None, status=200, preview=False):
        values = blank_review(source) if values is None else values
        scope = source['slug'] + '|' + source_fingerprint(bundle, source)
        if preview:
            scope += '|' + review_digest(values)
        return templates.TemplateResponse(request=request, name='recipe_library_review.html', status_code=status, context={
            'bundle': bundle, 'source': source, 'values': values, 'error': error, 'preview': preview,
            'screen': source_screen(bundle, source), 'diet_rules': RULES,
            'ingredients': ingredients.list_ingredients(), 'units': tuple(UNITS),
            'form_token': context.token('save_source' if preview else 'review_source', scope)})

    @router.get('/recipe-library')
    def index(request: Request):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        bundle = load_library()
        error, status = None, 200
        try:
            filters = parse_filters(request.query_params, bundle)
            result = browse_library(bundle, filters)
        except ValueError as problem:
            # Invalid restrictions never fall back to an unrestricted result list.
            filters, error, status = BrowseFilters(), str(problem), 400
            result = {'rows': [], 'total': 0, 'pages': 1, 'page': 1, 'excluded': 0, 'unknown': 0}
        return templates.TemplateResponse(request=request, name='recipe_library.html', status_code=status, context={
            'bundle': bundle, 'filters': filters, 'result': result, 'error': error,
            'categories': sorted({r['category'] for r in bundle['recipes']}),
            'countries': sorted(bundle['countries'], key=lambda c: c['name']['en']),
            'diets': DIETS, 'allergens': ALLERGENS, 'diet_rules': RULES,
            'screened_count': len(load_dietary_reviews()['reviews']),
            'page_url': lambda number: page_url(filters, number)})

    @router.get('/recipe-library/{slug}')
    def source_detail(request: Request, slug: str):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        bundle, source = source_for(slug)
        return page(request, bundle, source)

    @router.post('/recipe-library/{slug}')
    async def review_or_save(request: Request, slug: str):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        bundle, source = source_for(slug)
        form = await request.form()
        values = None
        try:
            action = str(form.get('action', ''))
            if action not in ('preview', 'save'):
                raise ValueError('Preview the complete ingredient review before importing.')
            values = read_review(form, source)
            scope = slug + '|' + source_fingerprint(bundle, source)
            if action == 'save':
                scope += '|' + review_digest(values)
            identity = context.verify(str(form.get('form_token', '')),
                                      'save_source' if action == 'save' else 'review_source', scope)
            recipe = build_reviewed_recipe(bundle, source, values, recipe_id=identity,
                actor=context.actor, ingredient_ids={item.id for item in ingredients.list_ingredients()})
            if action == 'preview':
                return page(request, bundle, source, values=values, preview=True)
            if str(form.get('confirmed', '')) != 'yes':
                raise ValueError('Confirm all ingredient reviews, adapted scaling and nutrition limitations.')
            repository.create(recipe, acting_owner_id=context.actor)
        except (ValueError, sqlite3.IntegrityError) as error:
            message = ('This confirmation was already used or a referenced ingredient changed. No partial recipe was saved.'
                       if isinstance(error, sqlite3.IntegrityError) else str(error))
            return page(request, bundle, source, values=values, error=message, status=400)
        return RedirectResponse('/recipes/' + recipe.id, status_code=303)

    return router
