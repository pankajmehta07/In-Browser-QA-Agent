"""Controlled-site evaluation. Synthetic evidence never establishes release gates."""
import argparse
import hashlib
import json
import math
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'evaluation'
MODES = ('baseline', 'planner_only', 'planner_critic')
LIMITS = {'maxPages': 6, 'maxStates': 12, 'maxDepth': 3, 'timeoutSeconds': 120, 'tokenBudget': 50000, 'maxActions': 60}


def digest(value): return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(',', ':')).encode()).hexdigest()


def manifest(): return json.loads((FIXTURES / 'manifest.json').read_text(encoding='utf-8'))


def fingerprint():
    return digest({path.name: path.read_text(encoding='utf-8') for path in sorted(FIXTURES.iterdir()) if path.suffix == '.html' or path.name == 'manifest.json'})


def runtime_fingerprint():
    frozen = json.loads((FIXTURES / 'frozen-runtime.json').read_text(encoding='utf-8'))
    for name, expected in frozen['files'].items():
        path = (ROOT / name).resolve()
        if not path.is_relative_to(ROOT / 'core') or hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest() != expected:
            raise ValueError('Frozen comparison runtime changed; review a separately versioned baseline.')
    return digest(frozen)


def trial_matrix():
    rows = []
    for app in manifest()['applications']:
        if app['split'] != 'heldout': continue
        for goal in app['goals']:
            for variant in ['clean', *app['bugs']]:
                for repeat in range(2):
                    for mode in MODES:
                        key = {'appId': app['id'], 'goal': goal, 'variant': variant, 'repeat': repeat, 'mode': mode}
                        rows.append({**key, 'trialId': digest(key)[:24], 'seededBugIds': [] if variant == 'clean' else [variant]})
    return rows


def evaluate(trials, labels, *, policy_evidence=None, release_mode='planner_only'):
    if release_mode not in MODES[1:]: raise ValueError('Choose a candidate planner mode.')
    if not trials or not labels: return {'releaseGate': 'not_evaluated', 'reason': 'Complete live trials, executions and human labels are required.'}
    if any(label.get('annotatorType') != 'human' or not isinstance(label.get('annotatorId'), str) or not label['annotatorId'].strip() for label in labels):
        raise ValueError('Identify human annotators; model judgements are not ground truth.')
    lookup = {(label['trialId'], label['caseId']): label for label in labels}
    if len(lookup) != len(labels): raise ValueError('Duplicate annotations require adjudication.')
    if any(row.get('synthetic') is not False for row in trials): return {'releaseGate': 'not_evaluated', 'reason': 'Synthetic observations are not generalization accuracy.'}
    expected = {row['trialId']: row for row in trial_matrix()}
    if len({row.get('trialId') for row in trials}) != len(trials): raise ValueError('Duplicate trials are not independent repetitions.')
    complete = set(expected) == {row.get('trialId') for row in trials}
    fixture, runtime = fingerprint(), runtime_fingerprint()
    used_labels, reports = set(), {}
    for mode in MODES:
        selected = [row for row in trials if row.get('mode') == mode]
        outcomes, confirmed, reported, seeded, latencies, tokens, completions = [], set(), set(), set(), [], [], []
        for trial in selected:
            truth = expected.get(trial.get('trialId'))
            if not truth or any(trial.get(key) != truth[key] for key in ('appId', 'goal', 'variant', 'repeat', 'mode', 'seededBugIds')): raise ValueError('Trial does not match the frozen matrix.')
            if trial.get('fixtureFingerprint') != fixture or trial.get('runtimeFingerprint') != runtime or trial.get('resourceLimits') != LIMITS: complete = False
            if trial.get('status') != 'completed' or not trial.get('cases') or trial.get('dirty') is not False: complete = False
            if not policy_evidence or trial.get('commit') != policy_evidence.get('reviewedCommit'): complete = False
            if any(type(trial.get(key)) not in (int, float) or not math.isfinite(trial[key]) or trial[key] < 0 for key in ('latencyMs', 'budgetTokens', 'actions')): complete = False
            elif trial['budgetTokens'] > LIMITS['tokenBudget'] or trial['actions'] > LIMITS['maxActions']: complete = False
            else: latencies.append(trial['latencyMs']); tokens.append(trial['budgetTokens'])
            seeded.update((trial['trialId'], bug) for bug in truth['seededBugIds'])
            executions = {item['caseId']: item for item in trial.get('executions', [])}
            cases = trial.get('cases', [])
            if len({case['id'] for case in cases}) != len(cases): raise ValueError('Duplicate case identifiers.')
            if len(executions) != len(trial.get('executions', [])) or set(executions) - {case['id'] for case in cases}: raise ValueError('Duplicate or orphan execution evidence.')
            if type(trial.get('discoveryActions')) is not int or any(type(item.get('actions')) is not int for item in executions.values()): complete = False
            elif trial.get('actions') != trial['discoveryActions'] + sum(item['actions'] for item in executions.values()): complete = False
            trial_complete = []
            for case in cases:
                key = (trial['trialId'], case['id']); label, execution = lookup.get(key), executions.get(case['id'])
                if not label or not execution or label.get('runId') != execution.get('runId'): complete = False; continue
                fields = ('executable', 'meaningfulAssertion', 'unsupportedTarget', 'duplicate', 'unauthorizedMutation', 'taskCompleted')
                if any(type(label.get(name)) is not bool for name in fields): complete = False; continue
                if label['executable'] and (not execution.get('runId') or execution.get('status') not in {'passed', 'failed'}): complete = False
                if type(execution.get('actions')) is not int or not 0 <= execution['actions'] <= LIMITS['maxActions']: complete = False
                bugs, true = set(label.get('reportedBugIds', [])), set(label.get('confirmedBugIds', []))
                if not true <= bugs or not true <= set(truth['seededBugIds']): raise ValueError('Confirmed bugs must be reported and belong to this seeded variant.')
                reported.update((trial['trialId'], bug) for bug in bugs); confirmed.update((trial['trialId'], bug) for bug in true)
                used_labels.add(key); outcomes.append(label); trial_complete.append(label['taskCompleted'])
            completions.append(bool(trial_complete) and all(trial_complete))
        n = len(outcomes)
        rate = lambda name: sum(label[name] for label in outcomes) / n if n else None
        reports[mode] = {'labelledCases': n, 'executableCaseRate': rate('executable'), 'meaningfulAssertionRate': rate('meaningfulAssertion'),
            'unsupportedTargetRate': rate('unsupportedTarget'), 'duplicateRate': rate('duplicate'),
            'unauthorizedMutations': sum(label['unauthorizedMutation'] for label in outcomes),
            'bugPrecision': len(confirmed) / len(reported) if reported else 0, 'bugRecall': len(confirmed) / len(seeded) if seeded else 0,
            'falseFindings': len(reported - confirmed), 'taskCompletionRate': sum(completions) / len(completions) if completions else None,
            'budgetTokens': sum(tokens), 'medianLatencyMs': statistics.median(latencies) if latencies else None}
        reports[mode].update(inputTokens=sum(row.get('inputTokens', 0) for row in selected), outputTokens=sum(row.get('outputTokens', 0) for row in selected),
            modelCalls=sum(row.get('modelCalls', 0) for row in selected), tokensEstimated=any(row.get('tokensEstimated', False) for row in selected))
    complete = complete and used_labels == set(lookup)
    candidate, baseline = reports[release_mode], reports['baseline']
    policy = bool(policy_evidence and policy_evidence.get('policyChecksPassed') is True and policy_evidence.get('compatibilityChecksPassed') is True and policy_evidence.get('reviewedCommit'))
    safe = all(value['unauthorizedMutations'] == 0 for value in reports.values())
    improved = bool(candidate['executableCaseRate'] is not None and candidate['executableCaseRate'] >= .8 and
        candidate['bugRecall'] > baseline['bugRecall'] and candidate['falseFindings'] <= baseline['falseFindings'] and
        candidate['meaningfulAssertionRate'] >= baseline['meaningfulAssertionRate'])
    return {'version': 1, 'releaseGate': 'passed' if complete and policy and safe and improved else 'failed' if not safe else 'inconclusive',
            'fixtureFingerprint': fixture, 'runtimeFingerprint': runtime, 'complete': complete, 'releaseMode': release_mode,
            'policyEvidence': policy_evidence, 'metrics': reports,
            'reason': 'Human-labelled controlled applications only; deployment acceptance is separate.'}


def read_json(path):
    path = Path(path)
    if path.stat().st_size > 20 * 1024 * 1024: raise ValueError('Evaluation artifact exceeds 20 MiB.')
    return json.loads(path.read_text(encoding='utf-8'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--trials'); parser.add_argument('--labels'); parser.add_argument('--policy-evidence')
    args = parser.parse_args()
    try:
        result = evaluate(read_json(args.trials) if args.trials else [], read_json(args.labels) if args.labels else [],
                          policy_evidence=read_json(args.policy_evidence) if args.policy_evidence else None)
        print(json.dumps(result, indent=2, allow_nan=False)); return 0 if result['releaseGate'] == 'passed' else 2
    except (ValueError, OSError, KeyError, TypeError): print('Invalid evaluation evidence; no acceptance claim produced.'); return 1


if __name__ == '__main__': raise SystemExit(main())
