from backend.agent_grounding import step_errors, validate_draft
from backend.tests.test_agent_grounding import draft, graph


def test_empty_substring_is_invalid_but_empty_value_is_meaningful():
    control = graph()['states'][0]['controls'][1]
    assert step_errors({'action': 'check_contains', 'value': ''}, control)
    assert not step_errors({'action': 'check_value', 'value': ''}, control)
    assert any('empty substring' in e for e in step_errors({'action': 'check_contains', 'value': ''}, {'role': 'status'}))


def test_record_outcome_requires_container_and_concrete_binding():
    case, observed = draft(), graph()
    case['outcomeClass'] = 'persistence_mutation'
    case['expectationSource'] = 'observed'
    case['assertions'] = [dict(stateId='s1', controlRef='title', action='check_visible', value='', recordOutcomeBinding='custom')]
    assert any('container' in i.lower() for i in validate_draft(case, observed, []))
    observed['states'][0]['controls'].append(dict(id='records', role='list', tag='ul', name='Records'))
    case['assertions'][0]['controlRef'] = 'records'
    assert any('binding' in i.lower() for i in validate_draft(case, observed, []))
    case['testData'] = [dict(name='custom', value='My unique record')]
    assert validate_draft(case, observed, []) == []


def test_advisories_do_not_override_valid_assertions_or_confirm_expectations():
    from backend.agent_grounding import draft_advisories
    case = draft()
    case['outcomeClass'] = 'persistence_mutation'
    case['steps'][0].update(action='type', value='My record')
    case['assertions'][0].update(action='check_value', value='My record')
    codes = {finding['code'] for finding in draft_advisories(case, graph())}
    assert 'input_echo' in codes and 'unproven_persistence' in codes
    case['outcomeClass'] = 'navigation_rendering'
    case['steps'][0].update(action='check_visible', value='')
    case['assertions'][0].update(action='check_visible', value='')
    assert 'checks_only' in {finding['code'] for finding in draft_advisories(case, graph())}
    assert not any('unproven_persistence' == f['code'] for f in draft_advisories(case, graph()))


def test_record_read_links_are_not_mistaken_for_mutations():
    from backend.agent_grounding import requires_record_ownership
    control = dict(record='Known record', tag='a', role='link', href='https://example.test/record', name='Details')
    assert not requires_record_ownership(dict(action='click'), control, 'https://example.test/')
    assert requires_record_ownership(dict(action='click'), {**control, 'href': 'https://elsewhere.test/record'}, 'https://example.test/')
    assert requires_record_ownership(dict(action='click'), {**control, 'href': 'https://example.test/delete'}, 'https://example.test/')


def test_contenteditable_contract_does_not_advertise_native_value_or_validity():
    from backend.agent_grounding import grounded_actions
    actions = grounded_actions(dict(role='textbox', tag='div', editable=True))
    assert {'type', 'clear', 'check_text', 'check_contains'} <= set(actions)
    assert not {'check_value', 'check_valid', 'check_invalid'} & set(actions)
