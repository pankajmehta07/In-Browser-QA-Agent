"""Reporting is independent of the backward-compatible job lifecycle status."""


def session_outcome(session):
    counts = dict(drafted=len(session.get('cases', [])), attempted=0, executed=0, passed=0, failed=0, blocked=0, uncertain=0, experimental=0)
    for case in session.get('cases', []):
        run = case.get('draftTrialResult') or case.get('lastRun') or case.get('lastDraftRun') or {}
        status = run.get('status')
        if run: counts['attempted'] += 1
        if case.get('runStatus') == 'uncertain' or any(s.get('failureKind') == 'uncertain_action' for s in run.get('steps', [])):
            counts['uncertain'] += 1
            continue
        if status == 'blocked' or case.get('runStatus') == 'blocked' or any(
                s.get('failureKind') == 'target_or_policy_precondition' for s in run.get('steps', [])):
            counts['blocked'] += 1
            continue
        if status in {'passed', 'failed'} and run.get('steps'):
            counts['executed'] += 1
            counts[status] += 1
            if run.get('experimental'): counts['experimental'] += 1
        elif status == 'blocked' or case.get('runStatus') == 'blocked' or case.get('reasons') or case.get('inputIssues'):
            counts['blocked'] += 1
    counts['notExecuted'] = counts['drafted'] - counts['executed']
    reason = session.get('stopReason', '')
    if session.get('inFlightAction') or counts['uncertain']:
        status = 'uncertain'
    elif session.get('status') in {'queued', 'running', 'waiting_for_provider', 'waiting_for_user'} or any(
            c.get('lastDraftRun', {}).get('jobStatus') in {'queued', 'running'} for c in session.get('cases', [])):
        status = 'in_progress'
    elif reason and reason not in {'proposal_complete', 'draft_refinement'}:
        status = 'partial'
    elif session.get('status') in {'failed', 'cancelled'}:
        status = 'partial'
    elif counts['failed']:
        status = 'tests_failed'
    elif not counts['executed']:
        status = 'blocked' if counts['blocked'] or not counts['drafted'] else 'drafts_ready'
    elif counts['notExecuted'] or counts['blocked']:
        status = 'partial'
    else:
        status = 'checks_passed'
    return {**counts, 'status': status, 'stopReason': reason, 'coverage': 'partial'}


def refresh_objectives(session, current_case=None, result=None):
    for objective in session.get('objectives', []):
        matching = [c for c in session.get('cases', []) if objective['text'] in c.get('draft', c).get('objectives', [])]
        evidence = [{**c, 'lastRun': result} if c['id'] == current_case else c for c in matching]
        report = session_outcome({'status': 'completed', 'cases': evidence})
        objective['status'] = 'executed' if matching and report['executed'] == len(matching) else 'partial' if report['executed'] else 'proposed'
        objective['outcome'] = report['status'] if matching else 'uncovered'
