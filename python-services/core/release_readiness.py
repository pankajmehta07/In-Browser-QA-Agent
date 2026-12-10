"""Offline, fail-closed release checklist. Does not deploy or change authorization."""
import argparse
import json
import re
import subprocess

from core.controlled_evaluation import digest, fingerprint, read_json, runtime_fingerprint


REQUIRED_RUNTIME = (
    'pinnedImageObserved', 'hostedLoginObserved', 'teamIsolationObserved',
    'workerExecutionObserved', 'leaseRecoveryObserved', 'cancellationObserved',
    'targetAuthorizationObserved', 'savedSessionRevocationObserved',
    'privateArtifactAccessObserved', 'backupRestoreObserved', 'rollbackRehearsed',
)


def _reference(value):
    return isinstance(value, str) and 1 <= len(value.strip()) <= 500 and not any(ord(c) < 32 for c in value)


def assess(evaluation, acceptance, commit):
    evaluation = evaluation if isinstance(evaluation, dict) else {}
    acceptance = acceptance if isinstance(acceptance, dict) else {}
    reasons = []
    check = lambda condition, reason: reasons.append(reason) if not condition else None
    check(isinstance(commit, str) and bool(re.fullmatch(r'[0-9a-f]{40}', commit)), 'invalid_review_commit')
    check(evaluation.get('version') == 1 and evaluation.get('releaseGate') == 'passed' and evaluation.get('complete') is True,
          'heldout_evaluation_not_accepted')
    check(evaluation.get('fixtureFingerprint') == fingerprint() and evaluation.get('runtimeFingerprint') == runtime_fingerprint(),
          'evaluation_fingerprint_mismatch')
    policy = evaluation.get('policyEvidence')
    policy = policy if isinstance(policy, dict) else {}
    check(policy.get('reviewedCommit') == commit and policy.get('policyChecksPassed') is True and policy.get('compatibilityChecksPassed') is True,
          'evaluation_policy_not_accepted')
    check(acceptance.get('version') == 1 and acceptance.get('reviewedCommit') == commit, 'acceptance_commit_mismatch')
    try:
        matches = acceptance.get('evaluationDigest') == digest(evaluation)
    except (TypeError, ValueError): matches = False
    check(matches, 'evaluation_digest_mismatch')
    check(_reference(acceptance.get('reviewer')) and acceptance.get('approveCutover') is True, 'human_approval_missing')
    ci = acceptance.get('ci')
    ci = ci if isinstance(ci, dict) else {}
    check(ci.get('commit') == commit and _reference(ci.get('reference')) and
          all(ci.get(name) is True for name in ('policy', 'compatibility', 'builds')), 'ci_evidence_missing')
    runtime = acceptance.get('runtime')
    runtime = runtime if isinstance(runtime, dict) else {}
    for name in REQUIRED_RUNTIME:
        item = runtime.get(name)
        check(isinstance(item, dict) and item.get('passed') is True and _reference(item.get('reference')), 'runtime_' + name)
    return {'version': 1, 'reviewedCommit': commit, 'cutoverApproved': not reasons,
            'missingEvidence': reasons, 'operation': 'offline_checklist_only',
            'notice': 'Reviewer attestations are not independently authenticated. No deployment or backend switch performed.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evaluation'); parser.add_argument('--acceptance'); parser.add_argument('--commit')
    args = parser.parse_args()
    try:
        commit = args.commit or subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
        result = assess(read_json(args.evaluation) if args.evaluation else None,
                        read_json(args.acceptance) if args.acceptance else None, commit)
        print(json.dumps(result, indent=2, allow_nan=False))
        return 0 if result['cutoverApproved'] else 2
    except (ValueError, TypeError, OSError, subprocess.CalledProcessError):
        print(json.dumps({'cutoverApproved': False, 'error': 'Invalid or unavailable review evidence.'})); return 1


if __name__ == '__main__': raise SystemExit(main())
