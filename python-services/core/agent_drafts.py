"""Reviewed drafts, anonymous experimental trials and lossless native-plan export."""

import json

from core.agent_contracts import Draft
from core.agent_grounding import ASSERTIONS, controls_by_ref, validate_draft, draft_advisories, restoration_steps
from core.agent_inspection import inspection_reason
from parser.test_plan import TestPlan


def inspection_step(step, control, target):
    for intent in ('navigate', 'inspect_form', 'inspect_options', 'dismiss'):
        if inspection_reason({**step, 'inspectionIntent': intent}, control, target) == 'allowed':
            return {**step, 'inspectionIntent': intent}
    raise ValueError('This step is outside anonymous inspection permission.')


def trial_errors(case, graph, target):
    errors = validate_draft(case, graph, [{'id': 'user-goal', 'confirmed': True}], allow_hypothesis=True)
    refs = controls_by_ref(graph)
    if case.get('credentialRef'): errors.append('Target credentials are not supported by anonymous trials.')
    for step in [*restoration_steps(case, graph), *case['setupSteps'], *case['steps'], *case['assertions'], *case['cleanupSteps']]:
        control = refs.get((step['stateId'], step['controlRef']))
        if not control: continue
        if control.get('type') in {'password', 'file'}:
            errors.append('Sensitive controls are outside anonymous trial scope.')
        if step.get('recordBinding') or step.get('recordOutcomeBinding') or '{{' in step['value']:
            errors.append('Resolve bindings through a separately authorized workflow, not an anonymous trial.')
        if step['action'] not in ASSERTIONS:
            try: inspection_step(step, control, target)
            except ValueError as error: errors.append(str(error))
    return list(dict.fromkeys(errors))


def review_case(raw, graph):
    case = Draft.model_validate(raw).model_dump()
    if len(json.dumps(case).encode()) > 131072:
        raise ValueError('Draft definition exceeds 128 KiB; reduce its steps and test data.')
    errors = validate_draft(case, graph, [{'id': 'user-goal', 'confirmed': True}])
    return {'draft': case, 'errors': errors, 'advisories': draft_advisories(case, graph),
            'status': 'needs_review' if errors else 'ready', 'executed': False}


def compile_case(case, graph, target):
    errors = trial_errors(case, graph, target)
    errors.extend(validate_draft(case, graph, [{'id': 'user-goal', 'confirmed': True}]))
    if errors: raise ValueError('Correct the draft before publication: ' + ' '.join(dict.fromkeys(errors)))
    if len(case['name']) > 300 or len(case['category']) > 200 or len(case['expected']) > 10000:
        raise ValueError('Shorten the name, category or expected outcome before publication.')
    refs = controls_by_ref(graph)
    states = {state['id']: state for state in graph['states']}
    def convert(step):
        control = refs[(step['stateId'], step['controlRef'])]
        name = control.get('rawName', '')
        if not control.get('mainFrame') or not name or name != control.get('name'):
            raise ValueError('Publication requires an unredacted unique main-frame accessible name.')
        if sum(c.get('rawName') == name for c in states[step['stateId']]['controls']) != 1:
            raise ValueError('Publication cannot collapse ambiguous controls into a name-only native plan.')
        value = step['value']
        if step['action'] == 'select':
            options = [o for o in control.get('options', []) if o.get('ref') == value or o['label'] == value]
            if len(options) != 1 or '[' in options[0]['label']:
                raise ValueError('Publication requires a unique unredacted observed option label.')
            value = options[0]['label']
        return {'action': step['action'], 'target': name, 'value': value}
    return TestPlan.model_validate({'schema_version': 2,
        'setup': [convert(s) for s in [*restoration_steps(case, graph), *case['setupSteps']]],
        'steps': [convert(s) for s in [*case['steps'], *case['assertions']]],
        'cleanup': [convert(s) for s in case['cleanupSteps']]}).model_dump()
