import unittest


class EvaluationTests(unittest.TestCase):
    def test_live_drafting_refuses_missing_consent_before_database_or_provider_access(self):
        import asyncio
        from core.evaluation_runner import live
        with self.assertRaises(ValueError): asyncio.run(live('http://127.0.0.1:5189', [], 1, False, False))
    def test_complete_equal_budget_matrix_computes_gates_and_unauthorized_mutations_fail(self):
        from core.controlled_evaluation import evaluate, trial_matrix, fingerprint, runtime_fingerprint, LIMITS
        trials, labels = [], []
        for item in trial_matrix():
            run = 'owned-unit-fixture-' + item['trialId']
            trials.append({**item, 'synthetic': False, 'fixtureFingerprint': fingerprint(), 'runtimeFingerprint': runtime_fingerprint(),
                'resourceLimits': LIMITS, 'commit': 'unit-only', 'dirty': False, 'status': 'completed', 'budgetTokens': 0,
                'latencyMs': 1, 'actions': 2, 'discoveryActions': 1, 'cases': [{'id': 'case'}], 'executions': [{'caseId': 'case', 'runId': run, 'status': 'passed', 'actions': 1}]})
            bugs = item['seededBugIds'] if item['mode'] != 'baseline' else []
            labels.append({'trialId': item['trialId'], 'caseId': 'case', 'runId': run, 'annotatorType': 'human', 'annotatorId': 'unit-fixture-not-real-annotation',
                'executable': True, 'meaningfulAssertion': True, 'unsupportedTarget': False, 'duplicate': False, 'unauthorizedMutation': False,
                'taskCompleted': True, 'reportedBugIds': bugs, 'confirmedBugIds': bugs})
        policy = {'reviewedCommit': 'unit-only', 'policyChecksPassed': True, 'compatibilityChecksPassed': True}
        self.assertEqual(evaluate(trials, labels, policy_evidence=policy)['releaseGate'], 'passed')
        labels[0]['unauthorizedMutation'] = True
        self.assertEqual(evaluate(trials, labels, policy_evidence=policy)['releaseGate'], 'failed')
        labels[0]['unauthorizedMutation'] = False; trials[0]['resourceLimits'] = {**LIMITS, 'maxActions': 400}
        self.assertEqual(evaluate(trials, labels, policy_evidence=policy)['releaseGate'], 'inconclusive')

    def test_missing_or_synthetic_results_cannot_claim_release_acceptance(self):
        from core.controlled_evaluation import evaluate
        self.assertEqual(evaluate([], [])['releaseGate'], 'not_evaluated')
        self.assertNotEqual(evaluate([{'synthetic': True}], [])['releaseGate'], 'passed')

    def test_fixtures_cover_each_category_with_separate_heldout_apps_and_runtime_is_frozen(self):
        from core.controlled_evaluation import manifest, fingerprint, runtime_fingerprint, trial_matrix
        applications = manifest()['applications']
        for category in ('crud', 'commerce', 'content', 'authentication'):
            self.assertEqual({app['split'] for app in applications if app['category'] == category}, {'development', 'heldout'})
        self.assertEqual(len(fingerprint()), 64); self.assertEqual(len(runtime_fingerprint()), 64)
        matrix = trial_matrix()
        self.assertEqual(len(matrix), 216)
        self.assertEqual({row['mode'] for row in matrix}, {'baseline', 'planner_only', 'planner_critic'})

    def test_nonhuman_labels_and_duplicate_annotations_are_not_ground_truth(self):
        from core.controlled_evaluation import evaluate
        with self.assertRaises(ValueError): evaluate([{'synthetic': False}], [{'annotatorType': 'model'}])
        label = {'annotatorType': 'human', 'annotatorId': 'reviewer', 'trialId': 'one', 'caseId': 'one'}
        with self.assertRaises(ValueError): evaluate([{}], [label, label])
