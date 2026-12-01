"""Explicit local target forms and read-only plan comparisons; no dietary defaults."""
from fractions import Fraction
import json
import re
import sqlite3

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from catalog_web import CatalogWebContext
from meal_plans import DAYS
from meal_plan_repository import MealPlanAccessError, MealPlanRecipeChangedError, MealPlanRepository
from nutrition import NUTRIENT_UNITS
from nutrition_targets import NutrientTarget, NutritionTargetSet
from target_repository import TargetAccessError, TargetRepository, TargetRevisionError
from target_service import TargetComparisonService


def bound_input(value):
    """Bounded exact decimal/fraction input also round-trips stored rational values."""
    if not value:
        return None
    if re.fullmatch(r'[0-9]{1,19}/[1-9][0-9]{0,18}', value):
        return Fraction(value)
    if re.fullmatch(r'[0-9]{1,19}(?:\.[0-9]{1,18})?', value):
        return value
    raise ValueError('Use a nonnegative decimal or fraction; leave unused bounds blank.')


def create_target_router(database, templates, *, clock=None):
    context = CatalogWebContext(database, templates, clock)
    repository = TargetRepository(database.connection, clock=context.now)
    service = TargetComparisonService(database.connection)
    router = APIRouter()

    def gate(request):
        return context.gate(request, minimum_version=7, template='targets_unavailable.html')

    def owned(identity):
        stored = repository.get(identity, acting_owner_id=context.actor)
        if stored is None:
            raise HTTPException(404, 'Target set not found')
        return stored

    def scope(identity, revision, original_period):
        return json.dumps([identity, revision, original_period])

    def form_page(request, *, stored=None, values=None, revision=None, original_period=None,
                  error=None, status=200, token=None):
        identity = stored.targets.id if stored else ''
        if revision is None:
            revision = stored.revision if stored else 0
        if original_period is None:
            original_period = stored.targets.period if stored else ''
        if values is None:
            values = {'name': stored.targets.name, 'period': stored.targets.period} if stored else {}
            if stored:
                for target in stored.targets.targets:
                    for side in ('lower', 'upper'):
                        value = getattr(target, side)
                        values[target.nutrient + '_' + side] = str(value) if value is not None else ''
        return templates.TemplateResponse(request=request, name='target_form.html', context={
            'identity': identity, 'revision': revision, 'original_period': original_period,
            'values': values, 'fields': NUTRIENT_UNITS, 'error': error,
            'form_token': token or context.token('target_edit' if stored else 'target_create',
                                                scope(identity, revision, original_period))}, status_code=status)

    @router.get('/nutrition-targets')
    def index(request: Request):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        return templates.TemplateResponse(request=request, name='targets.html', context={
            'sets': repository.list_owned(acting_owner_id=context.actor)})

    @router.get('/nutrition-targets/new')
    def new(request: Request):
        blocked = gate(request)
        return blocked if blocked is not None else form_page(request)

    @router.get('/nutrition-targets/{identity}/edit')
    def edit(request: Request, identity: str):
        blocked = gate(request)
        return blocked if blocked is not None else form_page(request, stored=owned(identity))

    async def save(request, identity=None):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        stored = owned(identity) if identity else None
        form = await request.form()
        values = {key: str(form.get(key, '')).strip() for key in (
            'name', 'period', *(field + '_' + side for field in NUTRIENT_UNITS for side in ('lower', 'upper')))}
        revision, original_period = None, str(form.get('original_period', ''))
        token = str(form.get('form_token', ''))
        try:
            revision_text = str(form.get('revision', ''))
            if not re.fullmatch(r'[0-9]{1,19}', revision_text):
                raise ValueError('Invalid target revision. Reload the form.')
            revision = int(revision_text)
            record_id = context.verify(token, 'target_edit' if stored else 'target_create',
                scope(identity or '', revision, original_period))
            if not stored and (revision != 0 or original_period != ''):
                raise ValueError('Invalid creation context. Reload the form.')
            if form.get('confirmed') != 'yes':
                raise ValueError('Confirm that these are your entered bounds for all scheduled food.')
            targets = []
            for field in NUTRIENT_UNITS:
                lower, upper = (bound_input(values[field + '_' + side]) for side in ('lower', 'upper'))
                if lower is not None or upper is not None:
                    targets.append(NutrientTarget(field, lower, upper))
            model = NutritionTargetSet(identity or record_id, context.actor, values['name'], values['period'], tuple(targets))
            if stored:
                repository.update(model, acting_owner_id=context.actor, expected_revision=revision)
            else:
                repository.create(model, acting_owner_id=context.actor)
        except TargetAccessError:
            raise HTTPException(404, 'Target set not found') from None
        except (ValueError, sqlite3.IntegrityError) as error:
            # Preserve the submitted signed revision after validation/conflicts;
            # displaying an error must never silently accept a newer revision.
            message = str(error) if isinstance(error, ValueError) else 'Entry already exists or is invalid. Reload before retrying.'
            return form_page(request, stored=stored, values=values, revision=revision,
                original_period=original_period, token=token, error=message,
                status=409 if isinstance(error, TargetRevisionError) else 400)
        return RedirectResponse('/nutrition-targets', status_code=303)

    @router.post('/nutrition-targets')
    async def create(request: Request):
        return await save(request)

    @router.post('/nutrition-targets/{identity}/edit')
    async def update(request: Request, identity: str):
        return await save(request, identity)

    def delete_page(request, stored, *, error=None, status=200):
        return templates.TemplateResponse(request=request, name='target_delete.html', context={
            'stored': stored, 'error': error,
            'form_token': context.token('target_delete', scope(stored.targets.id, stored.revision, stored.targets.period))},
            status_code=status)

    @router.get('/nutrition-targets/{identity}/delete')
    def delete_form(request: Request, identity: str):
        blocked = gate(request)
        return blocked if blocked is not None else delete_page(request, owned(identity))

    @router.post('/nutrition-targets/{identity}/delete')
    async def delete(request: Request, identity: str):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        stored = owned(identity)
        form = await request.form()
        try:
            text = str(form.get('revision', ''))
            if not re.fullmatch(r'[0-9]{1,19}', text):
                raise ValueError('Reload the deletion form.')
            revision = int(text)
            context.verify(str(form.get('form_token', '')), 'target_delete',
                           scope(identity, revision, str(form.get('original_period', ''))))
            if form.get('confirmed') != 'yes':
                raise ValueError('Confirm deletion of this target set.')
            repository.delete(identity, acting_owner_id=context.actor, expected_revision=revision)
        except (ValueError, TargetAccessError) as error:
            if isinstance(error, TargetAccessError):
                raise HTTPException(404, 'Target set not found') from None
            return delete_page(request, stored, error=str(error), status=409 if isinstance(error, TargetRevisionError) else 400)
        return RedirectResponse('/nutrition-targets', status_code=303)

    @router.get('/meal-plans/{plan_id}/targets')
    def compare(request: Request, plan_id: str):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        # Never expose target selection for an inaccessible plan.
        stored = MealPlanRepository(database.connection).get(plan_id, acting_owner_id=context.actor)
        if stored is None:
            raise HTTPException(404, 'Plan not found')
        identity = request.query_params.get('target_set_id', '')
        result = None
        if identity:
            try:
                result = service.preview(plan_id, identity, acting_owner_id=context.actor, as_of=context.now())
            except (TargetAccessError, MealPlanAccessError):
                raise HTTPException(404, 'Plan or target set not found') from None
            except MealPlanRecipeChangedError as error:
                return templates.TemplateResponse(request=request, name='plan_nutrition_review.html',
                    context={'plan_id': plan_id, 'error': str(error)}, status_code=409)
        return templates.TemplateResponse(request=request, name='target_comparison.html', context={
            'stored': result.nutrition.review.stored if result else stored, 'result': result,
            'sets': repository.list_owned(acting_owner_id=context.actor), 'selected': identity, 'days': DAYS})

    return router
