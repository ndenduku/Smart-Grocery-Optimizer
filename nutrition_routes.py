"""Manual nutrition evidence, explicit source reviews, and read-only recipe totals."""
from dataclasses import asdict
from fractions import Fraction
import json
import re
import sqlite3

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from catalog_web import CatalogWebContext, DISPLAY_UNITS, amount_input, time_input
from ingredients import IngredientRepository, MissingRecordError
from meal_plans import DAYS
from meal_plan_repository import MealPlanAccessError, MealPlanRecipeChangedError
from nutrition import NUTRIENT_UNITS, NutrientValues, NutritionObservation
from nutrition_repository import (NutritionRepository, NutritionReviewSnapshot,
                                  StaleNutritionReviewError)
from nutrition_service import MealPlanNutritionService, RecipeNutritionService
from quantities import UNITS


def create_nutrition_router(database, templates, *, clock=None):
    context = CatalogWebContext(database, templates, clock)
    repository = NutritionRepository(database.connection, clock=context.now)
    ingredients = IngredientRepository(database.connection)
    service = RecipeNutritionService(database.connection)
    plans = MealPlanNutritionService(database.connection)
    router = APIRouter()

    def basis_text(quantity):
        unit = DISPLAY_UNITS[quantity.dimension]
        return f'{quantity.amount_in(unit)} {unit}'

    def gate(request):
        return context.gate(request, minimum_version=6, template='nutrition_unavailable.html')

    def render(request, ingredient_id=None, *, values=None, error=None, status=200):
        items = ingredients.list_ingredients()
        selected = next((item for item in items if item.id == ingredient_id), None)
        if ingredient_id is not None and selected is None:
            raise HTTPException(404, 'Ingredient not found')
        snapshot = repository.snapshot(ingredient_id) if selected else None
        scope = json.dumps(asdict(snapshot), sort_keys=True) if snapshot else None
        return templates.TemplateResponse(request=request, name='nutrition.html', context={
            'ingredients': items, 'ingredient': selected, 'snapshot': snapshot, 'review_scope': scope,
            'selection': repository.select(ingredient_id, as_of=context.now()) if selected else None,
            'history': repository.history(ingredient_id) if selected else (),
            'form_token': context.token('nutrition_append', ingredient_id) if selected else None,
            'review_token': context.token('nutrition_review', scope) if selected else None,
            'fields': NUTRIENT_UNITS, 'units': tuple(UNITS), 'values': values or {},
            'basis_text': basis_text, 'getattr': getattr,
            'error': error, 'now': context.now()}, status_code=status)

    @router.get('/nutrition')
    def index(request: Request):
        blocked = gate(request)
        return blocked if blocked is not None else render(request)

    @router.get('/nutrition/ingredients/{ingredient_id}')
    def detail(request: Request, ingredient_id: str):
        blocked = gate(request)
        return blocked if blocked is not None else render(request, ingredient_id)

    @router.post('/nutrition/ingredients/{ingredient_id}/observations')
    async def append(request: Request, ingredient_id: str):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        form = await request.form()
        values = {name: str(form.get(name, '')).strip() for name in (
            'amount', 'unit', 'preparation_state', 'source', 'source_reference', 'source_version',
            'mapping_note', 'observed_at', *NUTRIENT_UNITS)}
        try:
            identity = context.verify(str(form.get('form_token', '')), 'nutrition_append', ingredient_id)
            if form.get('confirmed') != 'yes':
                raise ValueError('Confirm the ingredient, preparation and source basis.')
            for field in NUTRIENT_UNITS:
                if values[field] and not re.fullmatch(r'[0-9]{1,12}(?:\.[0-9]{1,6})?', values[field]):
                    raise ValueError('Nutrients require nonnegative decimals with up to six decimal places; blank means unknown.')
            repository.append_observation(NutritionObservation(
                identity, amount_input(ingredient_id, values['amount'], values['unit']),
                values['preparation_state'],
                NutrientValues(**{field: values[field] or None for field in NUTRIENT_UNITS}),
                values['source'], values['source_reference'], values['mapping_note'],
                time_input(values['observed_at']), context.now(), values['source_version'] or None))
        except MissingRecordError:
            raise HTTPException(404, 'Ingredient not found') from None
        except (ValueError, sqlite3.IntegrityError) as error:
            message = str(error) if isinstance(error, ValueError) else 'Observation already exists; reload the form.'
            return render(request, ingredient_id, values=values, error=message, status=400)
        return RedirectResponse(f'/nutrition/ingredients/{ingredient_id}', status_code=303)

    @router.post('/nutrition/ingredients/{ingredient_id}/review')
    async def review(request: Request, ingredient_id: str):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        form = await request.form()
        try:
            scope = str(form.get('review_scope', ''))
            context.verify(str(form.get('review_token', '')), 'nutrition_review', scope)
            snapshot = NutritionReviewSnapshot(**json.loads(scope))
            if snapshot.ingredient_id != ingredient_id or form.get('confirmed') != 'yes':
                raise ValueError('Confirm this source selection for this ingredient.')
            repository.review(snapshot, str(form.get('observation_id', '')),
                              review_note=str(form.get('review_note', '')))
        except StaleNutritionReviewError as error:
            return render(request, ingredient_id, error=str(error), status=409)
        except (ValueError, TypeError, MissingRecordError, sqlite3.IntegrityError) as error:
            return render(request, ingredient_id, error=str(error), status=400)
        return RedirectResponse(f'/nutrition/ingredients/{ingredient_id}', status_code=303)

    @router.get('/recipes/{recipe_id}/nutrition')
    def preview(request: Request, recipe_id: str):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        servings = request.query_params.get('servings')
        as_of = context.now()
        try:
            # Exact fractional yields must survive submitting the preview's own
            # displayed value, including yields without a finite decimal form.
            if servings is not None and re.fullmatch(r'[0-9]{1,19}/[1-9][0-9]{0,18}', servings):
                servings = Fraction(servings)
            result = service.preview(recipe_id, servings, acting_owner_id=context.actor, as_of=as_of)
        except MissingRecordError:
            raise HTTPException(404, 'Recipe not found') from None
        except ValueError as error:
            raise HTTPException(400, str(error)) from None
        return templates.TemplateResponse(request=request, name='recipe_nutrition.html', context={
            'snapshot': result, 'fields': NUTRIENT_UNITS, 'as_of': as_of,
            'getattr': getattr, 'basis_text': basis_text})

    @router.get('/meal-plans/{plan_id}/nutrition')
    def plan_preview(request: Request, plan_id: str):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        as_of = context.now()
        try:
            snapshot = plans.preview(plan_id, acting_owner_id=context.actor, as_of=as_of)
        except MealPlanAccessError:
            raise HTTPException(404, 'Plan not found') from None
        except MealPlanRecipeChangedError as error:
            # Keep the recovery link visible, without leaking unavailable recipes.
            return templates.TemplateResponse(request=request, name='plan_nutrition_review.html',
                context={'plan_id': plan_id, 'error': str(error)}, status_code=409)
        return templates.TemplateResponse(request=request, name='plan_nutrition.html', context={
            'snapshot': snapshot, 'fields': NUTRIENT_UNITS, 'as_of': as_of,
            'days': DAYS, 'getattr': getattr, 'basis_text': basis_text})

    return router
