import copy
import unittest
from core.agent_drafts import compile_case, trial_errors
from core.agent_contracts import Draft
from core.agent_orchestrator import Orchestrator
from test_agent_orchestration import snapshot, MemoryStore
from core.agent_sessions import CreateSession


TARGET = 'https://staging.example/'


def fixture():
    state = snapshot(2)
    state['controls'][0]['mainFrame'] = True
    graph = {'states': [state], 'edges': [], 'attempts': [], 'skipped': []}
    instance = Orchestrator.__new__(Orchestrator)
    instance.data = {'graph': graph}
    case = Draft.model_validate(instance.legacy_cases()[0]).model_dump()
    return graph, case


class DraftTests(unittest.TestCase):
    def test_compile_preserves_assertions_and_never_requires_library_save_for_trial(self):
        graph, case = fixture()
        self.assertEqual(trial_errors(case, graph, TARGET), [])
        plan = compile_case(case, graph, TARGET)
        self.assertEqual(plan['schema_version'], 2)
        self.assertEqual(plan['steps'][-1], {'action': 'check_visible', 'target': 'Catalog', 'value': ''})

    def test_mutations_credential_references_and_record_bindings_cannot_gain_authority(self):
        graph, case = fixture()
        for changed in ({'credentialRef': 'saved-account'},
                        {'steps': [{**case['steps'][0], 'action': 'click'}]},
                        {'cleanupSteps': [{**case['steps'][0], 'action': 'click'}]}):
            self.assertTrue(trial_errors({**case, **changed}, graph, TARGET))
        case['assertions'][0]['recordOutcomeBinding'] = 'fixture_name'
        self.assertTrue(trial_errors(case, graph, TARGET))

    def test_publication_refuses_frame_redaction_ambiguity_and_hypothesis(self):
        graph, case = fixture()
        for alteration in ('frame', 'redacted', 'duplicate', 'hypothesis'):
            data, draft = copy.deepcopy(graph), copy.deepcopy(case)
            if alteration == 'frame': data['states'][0]['controls'][0]['mainFrame'] = False
            if alteration == 'redacted': data['states'][0]['controls'][0]['rawName'] = 'private@example.com'
            if alteration == 'duplicate': data['states'][0]['controls'].append({**data['states'][0]['controls'][0], 'id': 'duplicate'})
            if alteration == 'hypothesis': draft['expectationSource'] = 'hypothesis'
            with self.subTest(alteration=alteration), self.assertRaises(ValueError): compile_case(draft, data, TARGET)
