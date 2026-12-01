"""Small deterministic content-based learner; no I/O, dependencies or background jobs.

Task: predict explicit choose/not-for-me feedback from source recipe features.
This is personal preference learning, never dietary or nutrition certification.
Callers must filter eligible candidates BEFORE ranking and validate feedback
against current source fingerprints. Unobserved recipes are never negative labels.
"""
from dataclasses import dataclass
import hashlib
import json
import math
import re


MODEL_VERSION = 'recipe-logistic-v1'
FEATURE_VERSION = 'ingredient-metadata-hash256-v1'
MAX_HISTORY = 200
EPOCHS = 40
DIMENSIONS = 263  # 256 hashed features, six numeric features, one intercept.
LEARNING_RATE = 0.4
L2 = 0.01


@dataclass(frozen=True)
class Choice:
    slug: str
    fingerprint: str
    choice: int


@dataclass(frozen=True)
class Preferences:
    ingredients: tuple[str, ...] = ()
    country: str = ''
    category: str = ''


def features(source):
    """Stable hashing avoids a fitted vocabulary, native libraries and source-ID memorization."""
    labels = {'country:' + source['country'], 'category:' + source['category']}
    for ingredient in source['ingredients']:
        labels.update('ingredient:' + token for token in re.findall(r'[a-z]+', ingredient['name']['en'].casefold())
                      if token not in {'and','or','for','the','to','of','with'})
    vector = {}
    for label in sorted(labels):
        index = int.from_bytes(hashlib.sha256(label.encode()).digest()[:4], 'big') % 256
        vector[index] = 1.0
    nutrition = source['nutritionPerServing']
    numbers = (source['prepMinutes']/120, source['cookMinutes']/180,
               nutrition['calories']/1000, nutrition['protein']/50,
               nutrition['carbs']/100, nutrition['fat']/50)
    vector.update({256+i: min(2.0, float(value)) for i, value in enumerate(numbers)})
    norm = math.sqrt(sum(value*value for value in vector.values())) or 1
    vector = {index: value/norm for index, value in vector.items()}
    vector[262] = 1.0
    return vector


def sigmoid(value):
    return 1 / (1 + math.exp(-max(-35, min(35, value))))


def predict(weights, vector):
    return sigmoid(sum(weights[index]*value for index, value in vector.items()))


def train(examples):
    """Bounded regularized logistic SGD, fixed order/epochs and zero initialization.

    Training order follows the retained explicit feedback sequence. Weights are
    ephemeral: no model process, scheduled retraining or disk writes are needed.
    """
    if not 2 <= len(examples) <= MAX_HISTORY or {label for _,label in examples} != {0,1}:
        raise ValueError('Training requires bounded examples with both explicit choices.')
    weights = [0.0] * DIMENSIONS
    for epoch in range(EPOCHS):
        rate = LEARNING_RATE / math.sqrt(1 + epoch/10)
        for vector, label in examples:
            error = predict(weights, vector) - label
            for index in range(DIMENSIONS - 1):
                weights[index] *= 1 - rate*L2
            for index, value in vector.items():
                weights[index] -= rate*error*value
    return tuple(weights)


def preference_matches(source, preferences):
    """Explicit ingredient/country/category preferences are soft ranking signals only."""
    names = ' '.join(line['name']['en'] for line in source['ingredients']).casefold()
    reasons = [f'Contains preferred ingredient text: {term}' for term in preferences.ingredients if term in names]
    if preferences.country and source['country'] == preferences.country:
        reasons.append('Matches your preferred country / cuisine')
    if preferences.category and source['category'] == preferences.category:
        reasons.append('Matches your preferred recipe category')
    denominator = len(preferences.ingredients) + bool(preferences.country) + bool(preferences.category)
    return len(reasons)/max(1,denominator), reasons


def ranking_score(source, preferences, weights=None, vector=None):
    baseline, reasons = preference_matches(source, preferences)
    if weights is None:
        return baseline, reasons
    score = 0.7*predict(weights, features(source) if vector is None else vector) + 0.3*baseline
    return score, reasons + ['Ranked using a model fitted to your explicit choice feedback']


def _log_loss(probabilities, labels):
    return -sum(y*math.log(max(1e-12,p)) + (1-y)*math.log(max(1e-12,1-p))
                for p,y in zip(probabilities,labels)) / len(labels)


def _ndcg(order, labels, k=5):
    actual = sum(labels[index]/math.log2(position+2) for position,index in enumerate(order[:k]))
    ideal = sum(y/math.log2(position+2) for position,y in enumerate(sorted(labels,reverse=True)[:k]))
    return actual/ideal if ideal else None


def evaluate_history(sources, choices, preferences):
    """Hold out the final fifth of unique-recipe feedback; never train on held-out labels.

    This small self-selected dataset is a diagnostic, not an unbiased user study.
    Classification baseline is the smoothed training like rate. Ranking baseline
    uses only explicit preferences, with stable recipe-name ties.
    """
    if len(choices) < 12:
        return {'available': False, 'reason': 'At least 12 retained choices are needed for a held-out diagnostic.'}
    split = len(choices) - max(2, math.ceil(len(choices)*0.2))
    training, heldout = choices[:split], choices[split:]
    if {c.choice for c in training} != {0,1}:
        return {'available': False, 'reason': 'The earlier training portion needs both choose and not-for-me feedback.'}
    weights = train([(features(sources[c.slug]),c.choice) for c in training])
    probabilities = [predict(weights,features(sources[c.slug])) for c in heldout]
    labels = [c.choice for c in heldout]
    prior = (sum(c.choice for c in training)+1)/(len(training)+2)
    def order(model):
        return sorted(range(len(heldout)), key=lambda i: (
            -ranking_score(sources[heldout[i].slug],preferences,model)[0],
            sources[heldout[i].slug]['name']['en'].casefold(),heldout[i].slug))
    return {'available': True, 'training_count': len(training), 'heldout_count': len(heldout),
            'model_log_loss': _log_loss(probabilities,labels),
            'baseline_log_loss': _log_loss([prior]*len(labels),labels),
            'model_ndcg5': _ndcg(order(weights),labels), 'baseline_ndcg5': _ndcg(order(None),labels)}


def recommend(sources, choices, preferences, eligible_ids, *, limit=9):
    """Keep eligible likes available beside new suggestions; never bypass eligibility."""
    if len(sources) > 1000 or len(choices) > MAX_HISTORY or not 1 <= limit <= 12:
        raise ValueError('Recommendation request exceeds its bounded workload.')
    if len({c.slug for c in choices}) != len(choices) or any(c.slug not in sources or type(c.choice) is not int or c.choice not in (0,1) for c in choices):
        raise ValueError('Feedback must refer to distinct available recipes and binary explicit choices.')
    positive = sum(c.choice for c in choices)
    negative = len(choices)-positive
    learned = len(choices) >= 8 and min(positive,negative) >= 3
    weights = train([(features(sources[c.slug]),c.choice) for c in choices]) if learned else None
    seen = {c.slug for c in choices}
    eligible = set(eligible_ids).intersection(sources)
    # A positive training label also represents a recipe the user wants to return
    # to. Keep it distinct from discovery, rechecking current restrictions first.
    liked_ids = {c.slug for c in choices if c.choice == 1}
    liked = [{'source':sources[slug]} for slug in liked_ids.intersection(eligible)]
    liked.sort(key=lambda row:(row['source']['name']['en'].casefold(),row['source']['slug']))
    rows = []
    for slug in sorted(eligible.difference(seen)):
        source = sources[slug]
        score,reasons = ranking_score(source,preferences,weights)
        rows.append({'source':source,'score':score,'reasons':reasons or ['Discover a recipe from the eligible source collection']})
    rows.sort(key=lambda row:(-row['score'],row['source']['name']['en'].casefold(),row['source']['slug']))
    fingerprint = hashlib.sha256(json.dumps((MODEL_VERSION,FEATURE_VERSION,EPOCHS,LEARNING_RATE,L2,
        [(c.slug,c.fingerprint,c.choice) for c in choices]),sort_keys=True).encode()).hexdigest()
    report = {'model_version':MODEL_VERSION,'feature_version':FEATURE_VERSION,
        'training_fingerprint':fingerprint,'learned':learned,'positive':positive,'negative':negative,
        'feedback_count':len(choices),'epochs':EPOCHS,'dimensions':DIMENSIONS,
        'learning_rate':LEARNING_RATE,'l2':L2,'eligible_unrated_count':len(rows),
        'eligible_liked_count':len(liked),'unavailable_liked_count':len(liked_ids.difference(eligible)),
        'evaluation':evaluate_history(sources,choices,preferences)}
    return {'rows':rows[:limit],'liked':liked,'report':report}


def read_history(raw, bundle):
    """Validate self-reported browser feedback and discard changed source evidence."""
    if len(raw.encode()) > 65536:
        raise ValueError('Feedback history is too large; keep at most 200 choices.')
    try:
        data = json.loads(raw)
    except (ValueError,TypeError):
        raise ValueError('Feedback history is invalid. Clear it or reload before trying again.') from None
    if not isinstance(data,list) or len(data) > MAX_HISTORY:
        raise ValueError('Feedback history must contain at most 200 choices.')
    from recipe_library import source_fingerprint
    sources = {r['slug']:r for r in bundle['recipes']}
    choices, seen, dropped = [],set(),0
    for item in data:
        if (not isinstance(item,dict) or set(item) != {'slug','fingerprint','choice'} or
            not isinstance(item['slug'],str) or len(item['slug']) > 100 or
            not isinstance(item['fingerprint'],str) or not re.fullmatch(r'[0-9a-f]{64}',item['fingerprint']) or
            type(item['choice']) is not int or item['choice'] not in (0,1) or item['slug'] in seen):
            raise ValueError('Feedback must contain distinct recipes, source fingerprints and explicit binary choices.')
        seen.add(item['slug'])
        if item['slug'] not in sources or item['fingerprint'] != source_fingerprint(bundle,sources[item['slug']]):
            dropped += 1
            continue
        choices.append(Choice(item['slug'],item['fingerprint'],item['choice']))
    return tuple(choices),dropped
