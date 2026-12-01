"""Reproducible synthetic mechanics checks, NOT a real-user quality benchmark."""
from dataclasses import replace
import hashlib
import json

from recipe_recommendations import Choice, Preferences, evaluate_history, MODEL_VERSION


FIXTURE_VERSION = 'synthetic-recipe-choices-v1'


def synthetic_case(*, reverse_holdout=False):
    """Construct balanced explicit toy labels; never install them as user history.

    Two ingredient families make the intended signal inspectable. Reversing only
    held-out labels deliberately demonstrates that the learner can underperform.
    """
    sources, choices = {}, []
    for number in range(32):
        plant = number % 2 == 0
        slug = f'synthetic-{number:02}'
        source = {'slug':slug,'name':{'en':f'Toy recipe {number:02}'},'country':'XX','category':'main',
            'ingredients':[{'name':{'en':word}} for word in ('chickpeas','lemon','parsley') if plant]
                + [{'name':{'en':word}} for word in ('beef','butter','stock') if not plant],
            'prepMinutes':10,'cookMinutes':20,
            'nutritionPerServing':{'calories':400,'protein':20,'carbs':40,'fat':15}}
        fingerprint = hashlib.sha256(json.dumps(source,sort_keys=True).encode()).hexdigest()
        sources[slug] = source
        choices.append(Choice(slug,fingerprint,int(plant)))
    if reverse_holdout:
        choices = choices[:25] + [replace(c,choice=1-c.choice) for c in choices[25:]]
    return sources,tuple(choices)


def run_evaluation():
    cases = []
    for reverse in (False,True):
        sources,choices = synthetic_case(reverse_holdout=reverse)
        cases.append({'case':'reversed-heldout-preferences' if reverse else 'consistent-ingredient-preferences',
            'data_fingerprint':hashlib.sha256(json.dumps([(c.slug,c.fingerprint,c.choice) for c in choices]).encode()).hexdigest(),
            'evaluation':evaluate_history(sources,choices,Preferences())})
    return {'fixture_version':FIXTURE_VERSION,'model_version':MODEL_VERSION,
            'scope':'Synthetic mechanics only; no real-user quality or dietary validation claim', 'cases':cases}


if __name__ == '__main__':
    print(json.dumps(run_evaluation(),sort_keys=True,indent=2))
