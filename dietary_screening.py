"""Compile transparent source-ingredient evidence; never learn or guess dietary safety.

Exact named facts and enumerated preparation notes establish listed-ingredient
checks. Unknown names, alternatives, compounds or notes make every otherwise
unresolved restriction unknown. Negative evidence always takes priority. This
does not map canonical IDs, inspect product labels or certify cross-contact.
"""
import hashlib
import json
from pathlib import Path

from recipe_browsing import RULES
from recipe_library import load_library, source_fingerprint


DATA = Path(__file__).resolve().parent / 'data/unitools'


def compile_screenings(bundle, rules, editorial):
    """Rebuild evidence reproducibly for one pinned source snapshot, offline only."""
    if rules['version'] != 1 or rules['source_sha256'] != bundle['source_sha256'] or editorial['source_sha256'] != bundle['source_sha256']:
        raise ValueError('Ingredient rules/editorial reviews must match the exact source snapshot.')
    facts = {}
    for group in rules['groups']:
        excluded,uncertain = set(group['excluded']),set(group['uncertain'])
        if excluded & uncertain or not (excluded | uncertain) <= RULES.keys() or not group['basis'].strip():
            raise ValueError('Ingredient facts must use explicit supported, disjoint states and a basis.')
        for name in group['names']:
            if not isinstance(name,str) or not name.strip() or name in facts:
                raise ValueError('Ingredient facts require distinct exact names.')
            facts[name] = group
    manual = {r['slug']:r for r in editorial['reviews']}
    if len(manual) != len(editorial['reviews']):
        raise ValueError('Editorial reviews must be unique.')
    reviews = []
    for source in bundle['recipes']:
        fingerprint = source_fingerprint(bundle,source)
        previous = manual.get(source['slug'])
        if previous is not None:
            if previous['source_fingerprint'] != fingerprint:
                raise ValueError('An editorial review is stale; explicitly review it before recompiling.')
            reviews.append(dict(previous,method='editorial'))
            continue
        excluded,uncertain,reasons = set(),set(),[]
        for number,line in enumerate(source['ingredients'],1):
            name = line['name']['en']
            note = (line.get('note') or {}).get('en') or ''
            fact = facts.get(name)
            if fact is None:
                uncertain.update(RULES)
                reasons.append(f'Line {number}: unreviewed exact ingredient name: {name}.')
            else:
                excluded.update(fact['excluded'])
                uncertain.update(fact['uncertain'])
                if fact['excluded'] or fact['uncertain']:
                    reasons.append(f'Line {number} ({name}): {fact["basis"]}')
            # A recognized name cannot establish an absence when its note might
            # add other ingredients. No substring-based preparation guessing.
            if note not in rules['allowed_notes']:
                uncertain.update(RULES)
                reasons.append(f'Line {number}: unreviewed ingredient note: {note}.')
        uncertain.difference_update(excluded)
        matches = set(RULES).difference(excluded | uncertain)
        reviews.append({'slug':source['slug'],'source_fingerprint':fingerprint,
            'excluded':sorted(excluded),'uncertain':sorted(uncertain),'matches':sorted(matches),
            'method':rules['rule_version'],
            'note':'Exact listed-ingredient rule assessment; no publisher diet tag was used. ' +
                (' '.join(reasons) if reasons else 'All listed names and preparation notes have explicit facts for these checks.')})
    rules_hash = hashlib.sha256(json.dumps(rules,sort_keys=True).encode()).hexdigest()
    return {'version':1,'source_sha256':bundle['source_sha256'],
        'scope':rules['scope'],'tree_nuts':editorial['tree_nuts'],
        'rule_version':rules['rule_version'],'rules_sha256':rules_hash,'reviews':reviews}


def rebuild():
    """Explicit development command; ordinary page requests never rewrite evidence."""
    rules = json.loads((DATA/'ingredient_screening_rules.json').read_text())
    editorial = json.loads((DATA/'editorial_dietary_reviews.json').read_text())
    result = compile_screenings(load_library(),rules,editorial)
    (DATA/'dietary_reviews.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    return result


if __name__ == '__main__':
    manifest = rebuild()
    print(f'Assessed {len(manifest["reviews"])} recipes; unknowns remain explicit. No user data or model labels changed.')
