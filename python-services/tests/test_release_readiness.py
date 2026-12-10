import os
import unittest
from unittest.mock import patch


class ReleaseReadinessTests(unittest.TestCase):
    def test_checklist_binds_evidence_and_reports_each_missing_runtime_check(self):
        from core.release_readiness import assess, REQUIRED_RUNTIME
        from core.controlled_evaluation import digest, fingerprint, runtime_fingerprint
        # Arithmetic/checklist fixture, not a real evaluation or release acceptance.
        evaluation = {'version': 1, 'releaseGate': 'passed', 'complete': True,
            'fixtureFingerprint': fingerprint(), 'runtimeFingerprint': runtime_fingerprint(),
            'policyEvidence': {'reviewedCommit': 'a' * 40, 'policyChecksPassed': True, 'compatibilityChecksPassed': True}}
        acceptance = {'version': 1, 'reviewedCommit': 'a' * 40, 'reviewer': 'fixture-reviewer', 'approveCutover': True,
            'evaluationDigest': digest(evaluation),
            'ci': {'commit': 'a' * 40, 'reference': 'fixture-ci', 'policy': True, 'compatibility': True, 'builds': True},
            'runtime': {name: {'passed': True, 'reference': 'unit-fixture-not-acceptance'} for name in REQUIRED_RUNTIME}}
        self.assertTrue(assess(evaluation, acceptance, 'a' * 40)['cutoverApproved'])
        for name in REQUIRED_RUNTIME:
            with self.subTest(name=name):
                item = acceptance['runtime'].pop(name)
                result = assess(evaluation, acceptance, 'a' * 40)
                self.assertFalse(result['cutoverApproved'])
                self.assertIn('runtime_' + name, result['missingEvidence'])
                acceptance['runtime'][name] = item
        evaluation['complete'] = False
        self.assertFalse(assess(evaluation, acceptance, 'a' * 40)['cutoverApproved'])

    def test_malformed_evidence_and_cli_default_fail_closed(self):
        import subprocess
        import sys
        from core.release_readiness import assess
        self.assertFalse(assess([], 'not-an-object', 'bad-commit')['cutoverApproved'])
        run = subprocess.run([sys.executable, '-m', 'core.release_readiness', '--commit', 'a' * 40], capture_output=True, text=True)
        self.assertEqual(run.returncode, 2)
        self.assertIn('"cutoverApproved": false', run.stdout)

    def test_missing_or_mismatched_acceptance_never_approves_cutover(self):
        from core.release_readiness import assess
        self.assertFalse(assess(None, None, 'a' * 40)['cutoverApproved'])
        evaluation = {'releaseGate': 'passed', 'policyEvidence': {'reviewedCommit': 'a' * 40}}
        self.assertFalse(assess(evaluation, {'reviewedCommit': 'b' * 40}, 'a' * 40)['cutoverApproved'])

    def test_explicit_human_review_and_runtime_matrix_are_required_even_after_evaluation(self):
        from core.release_readiness import assess, REQUIRED_RUNTIME
        evaluation = {'releaseGate': 'passed', 'policyEvidence': {'reviewedCommit': 'a' * 40}}
        acceptance = {'reviewedCommit': 'a' * 40, 'reviewer': 'fixture-reviewer', 'approveCutover': True,
            'ci': {'commit': 'a' * 40, 'policy': True, 'compatibility': True, 'builds': True},
            'runtime': {name: True for name in REQUIRED_RUNTIME}}
        # Missing immutable evaluation digest is insufficient even with all boxes true.
        self.assertFalse(assess(evaluation, acceptance, 'a' * 40)['cutoverApproved'])

    def test_connection_settings_use_structured_escaping_and_explicit_tls(self):
        from stores.db import _build_conninfo
        from psycopg.conninfo import conninfo_to_dict
        with patch.dict(os.environ, {'DB_PASSWORD': "private value' quoted", 'DB_SSLMODE': 'verify-full', 'DB_SSLROOTCERT': '/private/ca.pem'}):
            data = conninfo_to_dict(_build_conninfo())
        self.assertEqual(data['password'], "private value' quoted")
        self.assertEqual(data['sslmode'], 'verify-full')
        self.assertEqual(data['sslrootcert'], '/private/ca.pem')
