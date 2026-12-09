import unittest
from core.agent_refinement import RefinementRequest, refinement_evidence
from test_agent_drafts import fixture


class RefinementContracts(unittest.TestCase):
    def test_refinement_needs_provider_consent_and_explicit_goal_change(self):
        for values in ({'message': 'Improve assertions', 'allowAI': False},
                       {'message': 'Improve assertions', 'goal': 'Test another flow'},
                       {'message': '   '}):
            with self.assertRaises(ValueError): RefinementRequest(expectedRevision=1, confirm=True, **values)
        request = RefinementRequest(message='Focus on required fields', allowAI=True, expectedRevision=1, confirm=True)
        self.assertIsNone(request.goal)

    def test_required_draft_targets_are_never_silently_compacted_away(self):
        graph, case = fixture()
        payload = refinement_evidence(graph, case)
        offered = {(state['id'], c['id']) for state in payload['observations'] for c in state['controls']}
        self.assertIn((case['steps'][0]['stateId'], case['steps'][0]['controlRef']), offered)
        graph['states'][0]['controls'][0]['constraints'] = {'pattern': 'x' * 9000}
        with self.assertRaises(ValueError): refinement_evidence(graph, case)
