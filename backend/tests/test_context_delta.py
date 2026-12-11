from copy import deepcopy
import json


def test_delta_context_is_lossless_and_preserves_every_state_control_pair():
    from backend.evidence_delta import compact_evidence, expand_evidence
    control = {'name': 'Search', 'role': 'textbox', 'constraints': {'required': True},
        'actionContract': {'actions': ['type', 'clear'], 'description': 'Observed contract ' * 30},
        'options': [{'value': 'नेपाली', 'label': 'नेपाली'}], 'disabled': False}
    payload = {'goal': 'Search', 'observations': [
        {'id': str(index), 'controls': [{**deepcopy(control), 'id': 'control-' + str(index)}]}
        for index in range(5)], 'authorization': {'profile': 'browsing'}}
    encoded = compact_evidence(payload)
    assert len(json.dumps(encoded)) < len(json.dumps(payload))
    assert expand_evidence(encoded) == payload
    assert [row['controls'][0]['id'] for row in encoded['observations']] == ['control-' + str(i) for i in range(5)]
    assert payload['observations'][0]['controls'][0]['constraints']['required']


def test_small_unique_evidence_is_not_inflated():
    from backend.evidence_delta import compact_evidence
    payload = {'observations': [{'id': 'state', 'controls': [{'id': 'one', 'name': 'Open'}]}]}
    assert compact_evidence(payload) == payload
