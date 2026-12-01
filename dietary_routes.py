"""Local explicit profile selection, signed review forms, and read-only assessment."""
from dataclasses import asdict
import json
import re
import sqlite3

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from catalog_web import CatalogWebContext
from dietary import DietaryProfile, IngredientIdentitySnapshot, IngredientPreference, RecipeIngredientReview
from dietary_repository import DietaryAccessError, DietaryRepository, DietaryRevisionError
from dietary_service import DietaryAssessmentService
from ingredients import IngredientRepository
from meal_plans import DAYS
from meal_plan_repository import MealPlanAccessError, MealPlanRecipeChangedError, MealPlanRepository


def create_dietary_router(database, templates, *, clock=None):
    context = CatalogWebContext(database, templates, clock)
    repository = DietaryRepository(database.connection, clock=context.now)
    service = DietaryAssessmentService(database.connection)
    router = APIRouter()

    def gate(request):
        return context.gate(request, minimum_version=8, template='dietary_unavailable.html')

    def owned(identity):
        stored = repository.get(identity, acting_owner_id=context.actor)
        if stored is None:
            raise HTTPException(404, 'Profile not found')
        return stored

    def scope(identity, revision):
        return json.dumps([identity, revision])

    def conflict(request, message, back, *, status=409, notes=''):
        return templates.TemplateResponse(request=request, name='dietary_conflict.html', context={
            'error': message, 'back': back, 'notes': notes}, status_code=status)

    def profile_form(request, stored=None, *, values=None, error=None, status=200, token=None, revision=None):
        identity = stored.profile.id if stored else ''
        if revision is None:
            revision = stored.revision if stored else 0
        if values is None:
            values = {'name': stored.profile.name} if stored else {}
            if stored:
                values.update({'rule_' + item: 'exclude' for item in stored.profile.excluded_ids})
                values.update({'rule_' + item.ingredient_id: item.choice for item in stored.profile.preferences})
        return templates.TemplateResponse(request=request, name='dietary_profile_form.html', context={
            'identity': identity, 'revision': revision, 'values': values, 'error': error,
            'ingredients': IngredientRepository(database.connection).list_ingredients(),
            'form_token': token or context.token('dietary_edit' if stored else 'dietary_create', scope(identity, revision))}, status_code=status)

    @router.get('/dietary-profiles')
    def index(request: Request):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        return templates.TemplateResponse(request=request, name='dietary_profiles.html', context={
            'profiles': repository.list_owned(acting_owner_id=context.actor)})

    @router.get('/dietary-profiles/new')
    def new(request: Request):
        blocked = gate(request)
        return blocked if blocked is not None else profile_form(request)

    @router.get('/dietary-profiles/{identity}/edit')
    def edit(request: Request, identity: str):
        blocked = gate(request)
        return blocked if blocked is not None else profile_form(request, owned(identity))

    async def save_profile(request, identity=None):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        stored = owned(identity) if identity else None
        form = await request.form()
        values = {key: str(value).strip() for key, value in form.items() if key == 'name' or key.startswith('rule_')}
        token = str(form.get('form_token', ''))
        revision = None
        try:
            revision_text = str(form.get('revision', ''))
            if not re.fullmatch(r'[0-9]{1,19}', revision_text):
                raise ValueError('Invalid revision. Reload the form.')
            revision = int(revision_text)
            record_id = context.verify(token, 'dietary_edit' if stored else 'dietary_create', scope(identity or '', revision))
            if not stored and revision != 0:
                raise ValueError('Creation revision must be zero.')
            if form.get('confirmed') != 'yes':
                raise ValueError('Confirm these explicit ingredient choices.')
            excluded, preferences = [], []
            for key, value in values.items():
                if not key.startswith('rule_'):
                    continue
                if value not in ('none', 'exclude', 'prefer', 'avoid'):
                    raise ValueError('Choose no rule, exclude, prefer, or avoid.')
                if value == 'exclude':
                    excluded.append(key[5:])
                elif value != 'none':
                    preferences.append(IngredientPreference(key[5:], value))
            profile = DietaryProfile(identity or record_id, context.actor, values.get('name', ''), tuple(excluded), tuple(preferences))
            if stored:
                repository.update(profile, acting_owner_id=context.actor, expected_revision=revision)
            else:
                repository.create(profile, acting_owner_id=context.actor)
        except DietaryAccessError:
            raise HTTPException(404, 'Profile not found') from None
        except (ValueError, sqlite3.IntegrityError) as error:
            return profile_form(request, stored, values=values, error=str(error) if isinstance(error, ValueError)
                else 'Entry already exists or is invalid. Reload the form.', status=409 if isinstance(error, DietaryRevisionError) else 400,
                token=token, revision=revision)
        return RedirectResponse('/dietary-profiles', status_code=303)

    @router.post('/dietary-profiles')
    async def create(request: Request):
        return await save_profile(request)

    @router.post('/dietary-profiles/{identity}/edit')
    async def update(request: Request, identity: str):
        return await save_profile(request, identity)

    @router.get('/dietary-profiles/{identity}/delete')
    def deletion_form(request: Request, identity: str):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        stored = owned(identity)
        return templates.TemplateResponse(request=request, name='dietary_profile_delete.html', context={
            'stored': stored, 'form_token': context.token('dietary_delete', scope(identity, stored.revision))})

    @router.post('/dietary-profiles/{identity}/delete')
    async def delete(request: Request, identity: str):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        owned(identity)
        form = await request.form()
        try:
            text = str(form.get('revision', ''))
            if not re.fullmatch(r'[0-9]{1,19}', text):
                raise ValueError('Reload the deletion form.')
            revision = int(text)
            context.verify(str(form.get('form_token', '')), 'dietary_delete', scope(identity, revision))
            if form.get('confirmed') != 'yes':
                raise ValueError('Confirm profile deletion.')
            repository.delete(identity, acting_owner_id=context.actor, expected_revision=revision)
        except DietaryAccessError:
            raise HTTPException(404, 'Profile not found') from None
        except ValueError as error:
            return conflict(request, str(error), f'/dietary-profiles/{identity}/delete',
                            status=409 if isinstance(error, DietaryRevisionError) else 400)
        return RedirectResponse('/dietary-profiles', status_code=303)

    @router.get('/recipes/{recipe_id}/ingredient-review')
    def review_form(request: Request, recipe_id: str):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        try:
            current = repository.review_context(recipe_id, acting_owner_id=context.actor)
        except DietaryAccessError:
            raise HTTPException(404, 'Recipe not found') from None
        payload = json.dumps({'recipe_id': recipe_id, 'recipe_revision': current.recipe.revision,
            'expected_revision': current.latest.revision if current.latest else 0,
            'ingredients': [asdict(item) for item in sorted(current.catalog.values(), key=lambda item: item.ingredient_id)]}, sort_keys=True)
        return templates.TemplateResponse(request=request, name='dietary_review.html', context={
            'current': current, 'review_scope': payload, 'form_token': context.token('dietary_review', payload)})

    @router.post('/recipes/{recipe_id}/ingredient-review')
    async def save_review(request: Request, recipe_id: str):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        # Authorization precedes any review metadata or validation error output.
        try:
            repository.review_context(recipe_id, acting_owner_id=context.actor)
        except DietaryAccessError:
            raise HTTPException(404, 'Recipe not found') from None
        form = await request.form()
        try:
            payload = str(form.get('review_scope', ''))
            context.verify(str(form.get('form_token', '')), 'dietary_review', payload)
            data = json.loads(payload)
            if data['recipe_id'] != recipe_id or form.get('confirmed') != 'yes':
                raise ValueError('Confirm the reviewed recipe and ingredient descriptions.')
            if form.get('coverage') not in ('complete', 'unresolved'):
                raise ValueError('Choose an explicit coverage declaration.')
            review = RecipeIngredientReview(recipe_id, data['recipe_revision'], context.actor,
                tuple(IngredientIdentitySnapshot(**item) for item in data['ingredients']), form['coverage'] == 'complete',
                str(form.get('review_note', '')), tuple(line.strip() for line in str(form.get('unresolved_ids', '')).splitlines() if line.strip()),
                tuple(line.strip() for line in str(form.get('unresolved_notes', '')).splitlines() if line.strip()))
            repository.save_review(review, acting_owner_id=context.actor, expected_revision=data['expected_revision'])
        except DietaryAccessError:
            raise HTTPException(404, 'Recipe not found') from None
        except (ValueError, TypeError, KeyError, sqlite3.IntegrityError) as error:
            return conflict(request, str(error) if isinstance(error, ValueError) else 'Invalid review. Reload and review again.',
                f'/recipes/{recipe_id}/ingredient-review', status=409 if isinstance(error, DietaryRevisionError) else 400,
                notes=str(form.get('review_note', '')))
        return RedirectResponse(f'/recipes/{recipe_id}/ingredient-review', status_code=303)

    def assessment_page(request, identity, *, plan=False):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        selected = request.query_params.get('profile_id', '')
        try:
            if plan:
                stored = MealPlanRepository(database.connection).get(identity, acting_owner_id=context.actor)
                if stored is None:
                    raise MealPlanAccessError('Plan not found.')
                title = stored.plan.name
                result = service.plan(identity, selected, acting_owner_id=context.actor) if selected else None
            else:
                current = repository.review_context(identity, acting_owner_id=context.actor)
                title = current.recipe.recipe.name
                result = service.recipe(identity, selected, acting_owner_id=context.actor) if selected else None
        except (DietaryAccessError, MealPlanAccessError):
            raise HTTPException(404, 'Recipe, plan or profile not found') from None
        except MealPlanRecipeChangedError as error:
            return conflict(request, str(error), f'/meal-plans/{identity}/edit')
        return templates.TemplateResponse(request=request, name='dietary_assessment.html', context={
            'title': title, 'identity': identity, 'plan': plan, 'result': result, 'selected': selected, 'days': DAYS,
            'profiles': repository.list_owned(acting_owner_id=context.actor)})

    @router.get('/recipes/{recipe_id}/dietary')
    def recipe_assessment(request: Request, recipe_id: str):
        return assessment_page(request, recipe_id)

    @router.get('/meal-plans/{plan_id}/dietary')
    def plan_assessment(request: Request, plan_id: str):
        return assessment_page(request, plan_id, plan=True)

    return router
