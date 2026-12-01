"""Signed explicit planner inputs and read-only proposal previews."""
from datetime import date, timedelta
from fractions import Fraction
import json
import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from catalog_web import CatalogWebContext, cents_input, price_age, usd
from meal_plans import DAYS, MEAL_SLOTS
from nutrition import NUTRIENT_UNITS
from planner_models import PlannerPolicyRef, PlannerProductChoice, PlannerRecipeRef, PlannerRequest, PlannerSlot
from planner_service import PlannerAccessError, PlannerService, PlannerStaleInputError
from planner_saving import PendingProposals, PlannerSaveService, ProposalSaveConflictError, ProposalUnavailableError
from products import Money
from shopping_store import selected_store_id


def serving_input(text):
    """Bound exact browser input before the shared positive serving validator."""
    if re.fullmatch(r'[0-9]{1,19}/[1-9][0-9]{0,18}', text):
        return Fraction(text)
    if re.fullmatch(r'[0-9]{1,19}(?:\.[0-9]{1,18})?', text):
        return text
    raise ValueError('Enter positive decimal or exact fractional servings for each requested slot.')


def quantity_text(quantity):
    """Show exact source/package amounts in readable supported units."""
    unit = {'mass': 'g', 'volume': 'ml', 'count': 'each'}[quantity.dimension]
    return f'{quantity.amount_in(unit)} {unit}'


def create_planner_router(database, templates, *, clock=None):
    context = CatalogWebContext(database, templates, clock)
    service = PlannerService(database.connection)
    saver = PlannerSaveService(database.connection)
    proposals = PendingProposals()
    router = APIRouter()

    def gate(request):
        return context.gate(request, minimum_version=8, template='planner_unavailable.html')

    def option_scope(options):
        """Sign offered identities/revisions; browser fields cannot add private records."""
        return json.dumps({'store_id': options.store_id or '',
            'recipes': {item.recipe.id: item.revision for item in options.recipes},
            'targets': {item.targets.id: item.revision for item in options.targets},
            'profiles': {item.profile.id: item.revision for item in options.profiles},
            'packages': {identity: [p.id for p in options.products if p.contents.ingredient_id == identity]
                         for identity in {p.contents.ingredient_id for p in options.products}}}, sort_keys=True)

    def budget_page(request, store_id=None, *, values=None, error=None, status=200):
        """Present one set of recipes for every requested meal, avoiding per-slot setup."""
        try:
            options = service.options(acting_owner_id=context.actor, as_of=context.now(), store_id=store_id)
        except PlannerAccessError:
            raise HTTPException(404, 'Selected planning record not found') from None
        scope = option_scope(options)
        values = values or {}
        monday = context.now().date() - timedelta(days=context.now().weekday())
        def value(name, default=''):
            return values.get(name, [default])[0]
        def chosen(name, identity, default=False):
            return identity in values.get(name, []) if values else default
        packages = {}
        for product in options.products:
            packages.setdefault(product.contents.ingredient_id, []).append(product)
        required = {line.quantity.ingredient_id for stored in options.recipes for line in stored.recipe.ingredients}
        return templates.TemplateResponse(request=request, name='budget_builder.html', status_code=status, context={
            'options': options, 'packages': packages,
            'identities': {i.id: i for i in options.ingredients},
            'missing_packages': sorted(required - packages.keys()),
            'value': value, 'chosen': chosen, 'monday': monday, 'basis': quantity_text,
            'error': error, 'planning_scope': scope, 'form_token': context.token('budget_preview', scope)})

    @router.get('/budget-builder')
    def budget_index(request: Request):
        blocked = gate(request)
        return blocked if blocked is not None else budget_page(request,
            request.query_params.get('store_id') or selected_store_id(request, database, context.actor))

    @router.post('/budget-builder')
    async def budget_preview(request: Request):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        form = await request.form(max_fields=2000)
        values = {key: [str(item) for item in form.getlist(key)] for key in form}
        store_id = None
        try:
            scope = str(form.get('planning_scope', ''))
            context.verify(str(form.get('form_token', '')), 'budget_preview', scope)
            offered = json.loads(scope)
            store_id = offered['store_id'] or None
            if not store_id:
                raise ValueError('Choose a shopping store before building your list.')
            if form.get('confirmed') != 'yes':
                raise ValueError('Review and confirm the budget, meals, package choices and price policy.')
            def whole(field, maximum):
                text = str(form.get(field, ''))
                if not re.fullmatch(r'[1-9][0-9]?', text) or int(text) > maximum:
                    raise ValueError(f'Choose {field.replace("_", " ")} from 1 to {maximum}.')
                return int(text)
            people, day_count = whole('people', 12), whole('days', 7)
            meal_types = [str(item) for item in form.getlist('meal_type')]
            if not meal_types or len(set(meal_types)) != len(meal_types) or any(m not in MEAL_SLOTS for m in meal_types):
                raise ValueError('Choose each requested meal type once.')
            ids = [str(item) for item in form.getlist('recipe_id')]
            if not 1 <= len(ids) <= 100 or len(set(ids)) != len(ids):
                raise ValueError('Choose between 1 and 100 different recipes.')
            if any(identity not in offered['recipes'] for identity in ids):
                raise PlannerAccessError('Selected planning record not found.')
            candidates = tuple(PlannerRecipeRef(identity, offered['recipes'][identity]) for identity in ids)
            # One serving per person per meal is explicit in the form. Shared
            # demand/pantry and whole-package costs are calculated by the existing engine.
            slots = tuple(PlannerSlot(day, meal, people, candidates)
                          for day in range(day_count) for meal in meal_types)
            choices = []
            for key in form:
                if key.startswith('product_') and str(form[key]):
                    identity, product = key[8:], str(form[key])
                    if product not in offered['packages'].get(identity, []):
                        raise PlannerAccessError('Selected planning record not found.')
                    choices.append(PlannerProductChoice(identity, product))
            def policy(field, collection):
                identity = str(form.get(field, ''))
                if not identity:
                    return None
                if identity not in offered[collection]:
                    raise PlannerAccessError('Selected planning record not found.')
                return PlannerPolicyRef(identity, context.actor, offered[collection][identity])
            estimated = str(form.get('allow_estimated', ''))
            if estimated not in ('yes', 'no'):
                raise ValueError('Choose whether to allow estimated prices.')
            repeat = whole('repeat_cap', 28) if str(form.get('repeat_cap', '')).strip() else None
            model = PlannerRequest(context.actor, date.fromisoformat(str(form.get('week_start', ''))), slots,
                store_id, Money(cents_input(str(form.get('budget', '')).strip())), context.now(),
                price_age(str(form.get('max_age_days', '')).strip()), estimated == 'yes', tuple(choices),
                policy('target_set_id', 'targets'), policy('profile_id', 'profiles'), repeat)
            run = service.preview(model, acting_owner_id=context.actor)
        except PlannerAccessError:
            raise HTTPException(404, 'Selected planning record not found') from None
        except PlannerStaleInputError as error:
            return templates.TemplateResponse(request=request, name='planner_stale.html', context={'error': str(error)}, status_code=409)
        except (ValueError, TypeError, KeyError) as error:
            return budget_page(request, store_id, values=values,
                error=str(error) if isinstance(error, ValueError) else 'Invalid form. Reload and review.', status=400)
        return result_page(request, run, budget_builder=True)

    def result_page(request, run, *, budget_builder=False):
        """Share audit/evidence rendering and separately confirmed saving with the advanced planner."""
        proposal = proposals.remember(run, acting_owner_id=context.actor, now=context.now()) if run.result.status == 'feasible' else None
        return templates.TemplateResponse(request=request, name='planner_result.html', context={
            'run': run, 'days': DAYS, 'usd': usd, 'budget_builder': budget_builder,
            'recipes': {item.recipe.id: item.recipe for item in run.snapshot.recipes},
            'ingredients': {item.ingredient_id: item for item in run.snapshot.ingredients},
            'fields': NUTRIENT_UNITS, 'getattr': getattr, 'basis': quantity_text, 'proposal': proposal})

    def form_page(request, store_id=None, *, values=None, error=None, status=200, signed_scope=None, token=None):
        try:
            options = service.options(acting_owner_id=context.actor, as_of=context.now(), store_id=store_id)
        except PlannerAccessError:
            raise HTTPException(404, 'Selected planning record not found') from None
        packages = {}
        for product in options.products:
            packages.setdefault(product.contents.ingredient_id, []).append(product)
        if signed_scope is None:
            signed_scope = option_scope(options)
        values = values or {}
        def value(name, default=''):
            return values.get(name, [default])[0]
        def chosen(name, item):
            return item in values.get(name, [])
        return templates.TemplateResponse(request=request, name='planner_form.html', context={
            'options': options, 'packages': packages, 'days': DAYS, 'slots': MEAL_SLOTS,
            'identities': {item.id: item for item in options.ingredients}, 'basis': quantity_text,
            'value': value, 'chosen': chosen, 'error': error, 'planning_scope': signed_scope,
            'form_token': context.token('planner_preview', signed_scope) if token is None else token}, status_code=status)

    @router.get('/planner')
    def index(request: Request):
        blocked = gate(request)
        return blocked if blocked is not None else form_page(request,
            request.query_params.get('store_id') or selected_store_id(request, database, context.actor))

    @router.post('/planner/preview')
    async def preview(request: Request):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        # Up to 28 slots can each explicitly offer 100 recipes. Permit those
        # repeated candidate fields rather than truncating an otherwise valid form.
        form = await request.form(max_fields=20000)
        values = {key: [str(item) for item in form.getlist(key)] for key in form}
        signed_scope, token = str(form.get('planning_scope', '')), str(form.get('form_token', ''))
        store_id = None
        try:
            context.verify(token, 'planner_preview', signed_scope)
            offered = json.loads(signed_scope)
            store_id = offered['store_id'] or None
            if not store_id:
                raise ValueError('Choose and load a store before completing planner inputs.')
            if form.get('confirmed') != 'yes':
                raise ValueError('Confirm the requested food, price policy and explicitly selected hard constraints.')
            slots = []
            positions = form.getlist('position')
            if len(set(positions)) != len(positions):
                raise ValueError('Each requested slot must be selected once.')
            for position in positions:
                if not re.fullmatch(r'[0-6]:(breakfast|lunch|dinner|snack)', position):
                    raise ValueError('Unknown requested slot.')
                day, name = position.split(':')
                suffix = day + '_' + name
                references = []
                for identity in form.getlist('candidates_' + suffix):
                    if identity not in offered['recipes']:
                        raise PlannerAccessError('Selected planning record not found.')
                    references.append(PlannerRecipeRef(identity, offered['recipes'][identity]))
                lock = str(form.get('lock_' + suffix, ''))
                if lock and lock not in offered['recipes']:
                    raise PlannerAccessError('Selected planning record not found.')
                slots.append(PlannerSlot(int(day), name, serving_input(str(form.get('servings_' + suffix, '')).strip()),
                    tuple(references), PlannerRecipeRef(lock, offered['recipes'][lock]) if lock else None))
            product_choices = []
            for key in form:
                if key.startswith('product_') and str(form[key]):
                    identity, product = key[8:], str(form[key])
                    if product not in offered['packages'].get(identity, []):
                        raise PlannerAccessError('Selected planning record not found.')
                    product_choices.append(PlannerProductChoice(identity, product))
            def policy(field, collection):
                identity = str(form.get(field, ''))
                if not identity:
                    return None
                if identity not in offered[collection]:
                    raise PlannerAccessError('Selected planning record not found.')
                return PlannerPolicyRef(identity, context.actor, offered[collection][identity])
            estimated = str(form.get('allow_estimated', ''))
            if estimated not in ('yes', 'no'):
                raise ValueError('Explicitly choose whether estimated prices are allowed.')
            repeat = str(form.get('repeat_cap', '')).strip()
            if repeat and not re.fullmatch(r'[1-9][0-9]{0,3}', repeat):
                raise ValueError('Repeat cap must be a positive whole number, or blank.')
            model = PlannerRequest(context.actor, date.fromisoformat(str(form.get('week_start', ''))), tuple(slots),
                store_id, Money(cents_input(str(form.get('budget', '')).strip())), context.now(),
                price_age(str(form.get('max_age_days', '')).strip()), estimated == 'yes', tuple(product_choices),
                policy('target_set_id', 'targets'), policy('profile_id', 'profiles'), int(repeat) if repeat else None)
            run = service.preview(model, acting_owner_id=context.actor)
        except PlannerAccessError:
            raise HTTPException(404, 'Selected planning record not found') from None
        except PlannerStaleInputError as error:
            return templates.TemplateResponse(request=request, name='planner_stale.html', context={'error': str(error)}, status_code=409)
        except (ValueError, TypeError, KeyError) as error:
            return form_page(request, store_id, values=values, error=str(error) if isinstance(error, ValueError)
                else 'Invalid planning form. Reload and review.', status=400, signed_scope=signed_scope, token=token)
        return result_page(request, run)

    def save_form(request, proposal, *, error=None, name='', token=None, status=200):
        return templates.TemplateResponse(request=request, name='planner_save.html', context={
            'proposal': proposal, 'run': proposal.run, 'days': DAYS, 'usd': usd, 'error': error, 'name': name,
            'recipes': {item.recipe.id: item.recipe for item in proposal.run.snapshot.recipes},
            'form_token': context.token('planner_save', proposal.id) if token is None else token}, status_code=status)

    def unavailable(request, error, *, status=409):
        return templates.TemplateResponse(request=request, name='planner_save_unavailable.html',
            context={'error': str(error)}, status_code=status)

    @router.get('/planner/proposals/{proposal_id}/save')
    def confirmation(request: Request, proposal_id: str):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        try:
            with proposals.claim(proposal_id, acting_owner_id=context.actor, now=context.now()) as proposal:
                # A cached name/source must not be shown after access is withdrawn.
                saver.inspect(proposal.run, acting_owner_id=context.actor, as_of=context.now())
                return save_form(request, proposal)
        except PlannerAccessError:
            proposals.consume(proposal_id)
            raise HTTPException(404, 'Selected planning record not found') from None
        except PlannerStaleInputError as error:
            proposals.consume(proposal_id)
            return unavailable(request, error)
        except ProposalUnavailableError as error:
            return unavailable(request, error)

    @router.post('/planner/proposals/{proposal_id}/save')
    async def save(request: Request, proposal_id: str):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        form = await request.form()
        token, name = str(form.get('form_token', '')), str(form.get('name', '')).strip()
        try:
            # The signed new plan ID is fixed for this particular confirmation
            # form; neither actor, entries nor proposal data come from the browser.
            plan_id = context.verify(token, 'planner_save', proposal_id)
            with proposals.claim(proposal_id, acting_owner_id=context.actor, now=context.now()) as proposal:
                saver.inspect(proposal.run, acting_owner_id=context.actor, as_of=context.now())
                if form.get('confirmed') != 'yes' or not name:
                    return save_form(request, proposal, error='Enter a plan name and explicitly confirm these accepted meals.',
                                     name=name, token=token, status=400)
                saved = saver.save(proposal.run, plan_id=plan_id, name=name,
                    acting_owner_id=context.actor, as_of=context.now())
                # Consume only after the database context has committed. The claim
                # lock prevents concurrent confirmation forms creating two plans.
                proposals.consume(proposal_id)
        except PlannerAccessError:
            proposals.consume(proposal_id)
            raise HTTPException(404, 'Selected planning record not found') from None
        except PlannerStaleInputError as error:
            proposals.consume(proposal_id)
            return unavailable(request, error)
        except (ProposalUnavailableError, ProposalSaveConflictError) as error:
            return unavailable(request, error)
        except ValueError as error:
            return unavailable(request, error, status=400)
        return RedirectResponse(f'/meal-plans/{saved.plan.id}', status_code=303)

    return router
