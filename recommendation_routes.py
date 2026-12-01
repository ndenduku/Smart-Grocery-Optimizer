"""Explicit local recommendation requests; browser-owned feedback, read-only database access."""
from dataclasses import asdict
import hashlib
import json
from threading import Lock

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from catalog_web import CatalogWebContext
from recipe_browsing import (ALLERGENS, DIETS, load_dietary_reviews, parse_filters,
                             restriction_status, source_screen)
from recipe_library import BUNDLE_SHA256, load_library, source_fingerprint
from recipe_recommendations import (MAX_HISTORY, MODEL_VERSION, Choice, Preferences,
                                     read_history, recommend)
from shopping_store import cookie_value


def create_recommendation_router(database, templates):
    context = CatalogWebContext(database, templates)
    router = APIRouter()
    fitting = Lock()

    def scope():
        # Changes to source screening or the model invalidate open request forms.
        review_hash = hashlib.sha256(json.dumps(load_dietary_reviews(),sort_keys=True).encode()).hexdigest()
        return '|'.join((MODEL_VERSION,BUNDLE_SHA256,review_hash,cookie_value(database,context.actor)))

    def page(request, *, filters=None, preferences=None, choices=(), result=None,
             dropped=0, counts=None, error=None, status=200, submitted=False):
        bundle = load_library()
        for row in result['rows'] + result['liked'] if result else ():
            row['fingerprint'] = source_fingerprint(bundle,row['source'])
            row['choice_token'] = context.token('recipe_choice',row['source']['slug']+'|'+row['fingerprint'])
        return templates.TemplateResponse(request=request,name='recommendations.html',status_code=status,context={
            'bundle':bundle,'filters':filters,'preferences':preferences or Preferences(),
            'diets':DIETS,'allergens':ALLERGENS,'choices':choices,'result':result,
            'countries':sorted(bundle['countries'],key=lambda c:c['name']['en']),
            'categories':sorted({r['category'] for r in bundle['recipes']}),
            'form_token':context.token('recommend_recipes',scope()),'dropped':dropped,'counts':counts,
            'error':error,'submitted':submitted,'storage_scope':cookie_value(database,context.actor),
            'history_state':[asdict(choice) for choice in choices]})

    def gate(request):
        return context.gate(request,minimum_version=3,template='recipes_unavailable.html')

    @router.get('/recommendations')
    def index(request: Request):
        blocked = gate(request)
        # No automatic training, hidden tracking, or recommendations using guessed restrictions.
        return blocked if blocked is not None else page(request)

    @router.post('/recommendations')
    async def generate(request: Request):
        blocked = gate(request)
        if blocked is not None:
            return blocked
        form = await request.form(max_fields=100)
        filters,preferences = None,None
        try:
            def single(name,default=''):
                if len(form.getlist(name)) > 1:
                    raise ValueError('Submit each recommendation field only once.')
                return str(form.get(name,default)).strip()
            context.verify(single('form_token'),'recommend_recipes',scope())
            bundle = load_library()
            filters = parse_filters(form,bundle)
            if filters.include_unknown:
                raise ValueError('Recommendations cannot include unknown dietary matches. Review them in the recipe library instead.')
            country,category = single('favorite_country'),single('favorite_category')
            if country and country not in {r['country'] for r in bundle['recipes']}:
                raise ValueError('Choose an available preferred country.')
            if category and category not in {r['category'] for r in bundle['recipes']}:
                raise ValueError('Choose an available preferred category.')
            terms = single('preferred_ingredients')
            ingredients = tuple(dict.fromkeys(term.strip().casefold() for term in terms.split(',') if term.strip()))
            if len(terms) > 240 or len(ingredients) > 8 or any(len(term)>40 for term in ingredients):
                raise ValueError('Enter up to eight preferred ingredient phrases, each at most 40 characters (240 total).')
            preferences = Preferences(ingredients,country,category)
            choices,dropped = read_history(single('history','[]'),bundle)
            feedback = single('feedback')
            if feedback:
                parts = feedback.split('|')
                if len(parts) != 4 or parts[2] not in ('0','1'):
                    raise ValueError('Choose one of the offered recipe feedback buttons.')
                slug,fingerprint,label,token = parts
                context.verify(token,'recipe_choice',slug+'|'+fingerprint)
                source = next((r for r in bundle['recipes'] if r['slug']==slug),None)
                if source is None or fingerprint != source_fingerprint(bundle,source):
                    raise ValueError('The recipe changed. Reload recommendations before giving feedback.')
                choices = tuple(c for c in choices if c.slug != slug) + (Choice(slug,fingerprint,int(label)),)
                choices = choices[-MAX_HISTORY:]
            eligible,excluded,unknown = [],0,0
            manifest = load_dietary_reviews()
            for source in bundle['recipes']:
                state = restriction_status(source_screen(bundle,source,manifest=manifest),filters.restrictions)
                if state == 'excluded':
                    excluded += 1
                elif state == 'needs_review':
                    unknown += 1
                else:
                    eligible.append(source['slug'])
            sources = {r['slug']:r for r in bundle['recipes']}
            # Pure bounded computation runs off the async request loop. No job,
            # child process, native solver or background worker is started.
            if not fitting.acquire(blocking=False):
                return page(request,filters=filters,preferences=preferences,
                    error='Another recommendation request is running. Wait for it to finish, then update again.',status=429)
            try:
                result = await run_in_threadpool(recommend,sources,choices,preferences,eligible)
            finally:
                fitting.release()
            result['report'].update(dataset_version=bundle['version'],dataset_sha256=bundle['source_sha256'],
                bundle_sha256=BUNDLE_SHA256,restrictions=filters.restrictions,
                screening_rule_version=manifest.get('rule_version','editorial'),
                screening_rules_sha256=manifest.get('rules_sha256'),
                preferences=asdict(preferences),scope='Original source recipes; not priced, imported or product-label certified')
            return page(request,filters=filters,preferences=preferences,choices=choices,result=result,
                        dropped=dropped,counts={'excluded':excluded,'unknown':unknown},submitted=True)
        except (ValueError,TypeError,KeyError) as error:
            return page(request,filters=filters,preferences=preferences,
                error=str(error) if isinstance(error,ValueError) else 'Invalid recommendation input. Reload and review.',status=400)

    return router
