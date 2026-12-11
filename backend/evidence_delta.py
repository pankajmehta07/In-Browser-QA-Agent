"""Self-contained contract dictionaries; no reliance on provider conversation memory."""
import copy
import json
from collections import Counter

INLINE = {'id', 'name', 'role', 'tag', 'type'}


def _controls(payload):
    for collection in ('observations', 'frontier'):
        for state in payload.get(collection, []):
            yield from state.get('controls', [])


def compact_evidence(payload):
    if 'evidenceEncoding' in payload:
        return payload
    bodies = [json.dumps({key: value for key, value in control.items() if key not in INLINE},
        sort_keys=True, ensure_ascii=False, separators=(',', ':')) for control in _controls(payload)]
    counts = Counter(bodies)
    repeated = sorted(body for body, count in counts.items() if count > 1 and body != '{}')
    if not repeated:
        return payload
    keys = {body: 'c' + str(index) for index, body in enumerate(repeated)}
    candidate = copy.deepcopy(payload)
    for control, body in zip(_controls(candidate), bodies):
        if body in keys:
            for key in list(control):
                if key not in INLINE:
                    control.pop(key)
            control['contractRef'] = keys[body]
    candidate['evidenceEncoding'] = {'version': 1, 'contracts': {keys[body]: json.loads(body) for body in repeated},
        'rule': 'For each control merge contracts[contractRef] with its inline fields; inline fields win. References remain scoped to their containing state.'}
    from backend.ai_service import estimate_request_tokens
    if (len(json.dumps(candidate)) < len(json.dumps(payload))
            and estimate_request_tokens(candidate, {}, 0) < estimate_request_tokens(payload, {}, 0)):
        return candidate
    return payload


def expand_evidence(payload):
    result = copy.deepcopy(payload)
    encoding = result.pop('evidenceEncoding', None)
    if not encoding:
        return result
    if encoding.get('version') != 1:
        raise ValueError('Unsupported evidence encoding.')
    for control in _controls(result):
        reference = control.pop('contractRef', None)
        if reference is not None:
            if reference not in encoding['contracts']:
                raise ValueError('Missing evidence contract.')
            merged = {**copy.deepcopy(encoding['contracts'][reference]), **control}
            control.clear()
            control.update(merged)
    return result
