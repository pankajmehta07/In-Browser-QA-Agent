import unittest
from core.adaptive_policy import Authorization, RequestRule, request_rule, action_reason, bind_intent, intent_from_draft
from core.agent_contracts import Draft
from test_agent_drafts import fixture

TARGET = 'https://staging.example/'


class AdaptivePolicyTests(unittest.TestCase):
    def test_browse_cannot_grant_writes_and_workflow_never_grants_arbitrary_posts(self):
        with self.assertRaises(ValueError): Authorization(profile='browse', navigationOrigins=[TARGET],
            writes=[RequestRule(endpoint=TARGET + 'api/items', payload={'name': 'Owned'}, purpose='create')])
        scope = Authorization(profile='workflow', navigationOrigins=[TARGET])
        self.assertIsNone(request_rule(scope, TARGET + 'api/items', 'POST', {'name': 'Owned'}, write=True))
        self.assertIsNone(request_rule(scope, 'https://outside.example/api/items', 'POST', {}, write=True))

    def test_exact_body_binding_and_no_credential_or_high_impact_endpoints(self):
        scope = Authorization(profile='workflow', navigationOrigins=[TARGET], writes=[
            RequestRule(endpoint=TARGET + 'api/items', payload={'name': 'Owned'}, purpose='create')])
        self.assertIsNotNone(request_rule(scope, TARGET + 'api/items', 'POST', {'name': 'Owned'}, write=True))
        self.assertIsNone(request_rule(scope, TARGET + 'api/items?mode=delete', 'POST', {'name': 'Owned'}, write=True))
        self.assertIsNone(request_rule(scope, TARGET + 'api/items', 'POST', {'name': 'Existing'}, write=True))
        for endpoint, payload in [('payment', {'name': 'Owned'}), ('api/items', {'password': 'secret'})]:
            with self.assertRaises(ValueError): RequestRule(endpoint=TARGET + endpoint, payload=payload, purpose='create')

    def test_form_submission_requires_live_form_contract_and_existing_records_stay_protected(self):
        scope = Authorization(profile='workflow', navigationOrigins=[TARGET], writes=[
            RequestRule(endpoint=TARGET + 'api/items', payload={'name': 'Owned'}, purpose='create')])
        control = {'name': 'Create', 'tag': 'button', 'type': 'submit', 'submit': True,
                   'inForm': True, 'formAction': TARGET + 'api/items', 'formMethod': 'post'}
        self.assertEqual(action_reason(scope, {'action': 'click', 'value': ''}, control, TARGET), 'allowed')
        self.assertNotEqual(action_reason(scope, {'action': 'click', 'value': ''}, {**control, 'record': 'Existing'}, TARGET), 'allowed')
        self.assertNotEqual(action_reason(scope, {'action': 'click', 'value': ''}, {**control, 'formAction': TARGET + 'other'}, TARGET), 'allowed')

    def test_runtime_binding_is_exact_unique_and_does_not_rewrite_assertion(self):
        intent = {'name': 'Search', 'role': 'textbox', 'container': ''}
        controls = [{'id': 'one', 'rawName': 'Search', 'name': 'Search', 'role': 'textbox'}]
        self.assertEqual(bind_intent(intent, controls)['id'], 'one')
        with self.assertRaises(ValueError): bind_intent(intent, controls * 2)
        with self.assertRaises(ValueError): bind_intent({**intent, 'name': 'Search something'}, controls)
        graph, draft = fixture()
        converted = intent_from_draft(Draft.model_validate(draft).model_dump(), graph)
        self.assertEqual(converted['assertions'][0]['target']['name'], 'Catalog')
        self.assertEqual(converted['assertions'][0]['action'], draft['assertions'][0]['action'])
