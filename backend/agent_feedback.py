"""Queued, evidence-grounded draft revisions for legacy and v2 sessions."""
import copy
import time
import uuid
from datetime import datetime, timezone
from jsonschema import validate
from backend.agent_contracts import AgentOptions, Draft, Strict, digest
from backend.agent_grounding import redacted, validate_draft, draft_advisories
from backend.agent_state import AgentState

CONTENT = ('name', 'category', 'expected', 'expectationSource', 'requirementId', 'credentialRef', 'outcomeClass',
    'objectiveId', 'priority', 'testType', 'assertion', 'evidence', 'prerequisites', 'testData',
    'setupSteps', 'steps', 'assertions', 'cleanupSteps')


def feedback_digest(case):
    body = case.get('draft', case)
    return digest({key: body[key] for key in CONTENT if key in body})


class Revision(Strict):
    draft: Draft
    summary: str


async def request_feedback(store, identity, case_id, feedback, expected_digest):
    if not isinstance(feedback, str) or not 1 <= len(feedback.strip()) <= 1500 or redacted(feedback) != feedback:
        raise ValueError('Describe changes in 1-1500 characters without credentials.')
    async with AgentState(store).transaction(identity) as tx:
        session = await tx.get('page_agent', identity)
        if not session: raise LookupError('Conversation not found.')
        lease = await tx.get('agent_lease', identity)
        if session['status'] not in {'completed', 'failed', 'cancelled'} or session.get('pending') or lease and lease['until'] > await tx.clock():
            raise ValueError('Stop generation or answer the pending question before refining a draft.')
        if session.get('inFlightAction') or session.get('browserLostAfterWrite'):
            raise ValueError('Resolve the uncertain action before requesting a revision.')
        case = next((c for c in session['cases'] if c['id'] == case_id), None)
        if not case: raise LookupError('Draft not found.')
        if not expected_digest or feedback_digest(case) != expected_digest:
            raise ValueError('This draft changed. Reload before sending feedback.')
        session['draftRefinement'] = {'id': str(uuid.uuid4()), 'caseId': case_id, 'feedback': feedback.strip(), 'digest': expected_digest}
        session.setdefault('options', AgentOptions().model_dump())
        session.setdefault('usage', [])
        session.update(status='queued', stage='refine', pending=None)
        for key in ('error', 'stopReason', 'outcome'): session.pop(key, None)
        session.setdefault('events', []).append({'id': str(uuid.uuid4()), 'kind': 'user', 'text': 'Draft feedback: ' + feedback.strip(),
            'createdAt': datetime.now(timezone.utc).isoformat()})
        await tx.put('page_agent', identity, session)
        return session


async def refine_draft(agent, session):
    request = session['draftRefinement']
    case = next((c for c in session['cases'] if c['id'] == request['caseId']), None)
    if not case or feedback_digest(case) != request['digest']:
        raise ValueError('This draft changed. Reload before sending feedback.')
    original = copy.deepcopy(case.get('draft', case))
    payload = {'goal': redacted(session['goal']), 'feedback': request['feedback'],
        'currentDraft': {k: original[k] for k in CONTENT if k in original},
        'instructions': 'Revise ONLY the selected draft using saved evidence. Do not execute, publish, invent controls or requirements, '
            'expand permissions or include credentials. Return a complete replacement and a concise change summary.'}
    if session.get('agentVersion') == 2:
        payload.update(observations=agent.evidence(session), requirements=session['requirements'])
        response = await agent.call(session, 'plan', payload, Revision)
        replacement = response['draft']
        if any(replacement[k] != original.get(k) for k in ('expected', 'expectationSource', 'requirementId')):
            replacement.update(expectationSource='hypothesis', requirementId='')
        if replacement.get('credentialRef') not in {'', session.get('credentialRef', '')}:
            raise ValueError('A revision cannot introduce a different credential binding.')
        errors = validate_draft(replacement, session['graph'], session['requirements'], allow_hypothesis=True)
        if errors: raise ValueError('Revision requires more observed evidence: ' + '; '.join(errors[:4]))
        updated = {**replacement, 'draft': replacement, 'reasons': [], 'warnings': draft_advisories(replacement, session['graph'])}
        summary = response['summary']
    else:
        from backend.page_agent import _case_schema, _validate_case, login_targets
        schema = _case_schema(session['controls'])
        item = schema['properties']['cases']['items']
        item['properties']['objectiveId']['enum'] = [original.get('objectiveId', '')]
        schema['properties']['cases'].update(minItems=1, maxItems=1)
        allowed = set(item['properties'])
        payload['currentDraft'] = {k: v for k, v in payload['currentDraft'].items() if k in allowed}
        keys = {'name', 'role', 'tag', 'type', 'required', 'disabled', 'readonly', 'constraints', 'options', 'dialog', 'record'}
        payload.update(controls=[{k: v for k, v in c.items() if k in keys} for c in session['controls']])
        try:
            response = await agent.ai.generate('workflow', payload, schema, output_limit=2000, budget_session=session)
        except Exception as error:
            from backend.ai_service import AiRateLimitError
            from backend.agent_v2 import AgentProviderWait
            if isinstance(error, AiRateLimitError) and error.limit_kind != 'daily' and 0 < error.retry_after_seconds <= 900:
                retries = request.get('retries', 0) + 1
                if retries > 8: raise ValueError('Provider retries exhausted. The previous draft is retained.') from error
                request['retries'] = retries
                session.update(retryAt=time.time() + error.retry_after_seconds, waitingRole='plan', providerWaitId=str(uuid.uuid4()))
                raise AgentProviderWait() from error
            raise
        value = response['value']
        validate(value, schema)
        replacement = value['cases'][0]
        updated = _validate_case(replacement, session['controls'], session.get('states', []), login_targets(session))
        updated.update(expectationSource='hypothesis', requirementId='')
        summary = value['summary']
    prior = {k: copy.deepcopy(v) for k, v in case.items() if k != 'revisionHistory'}
    history = [*case.get('revisionHistory', []), {**prior, 'feedback': request['feedback']}]
    for key in ('lastRun', 'lastDraftRun', 'runStatus', 'activeRunId', 'savedTestId', 'critic'):
        case.pop(key, None)
    case.update({**updated, 'id': request['caseId']}, revisionHistory=history, revision=len(history) + 1, status='needs_review')
    notice = 'This revision has not been run or published.'
    case.setdefault('warnings', []).append({'code': 'revised_draft', 'message': notice} if session.get('agentVersion') == 2 else notice)
    session.pop('draftRefinement', None)
    session.update(status='completed', stage='review', lastOperation='draft_refinement', stopReason='draft_refinement',
        summary=redacted(summary) + ' This revision has not been run or published.')
    agent.event(session, 'suggestion', session['summary'])


async def attach_trial(store, session, case):
    await attach_trials(store, session, [case])


async def _records(store, kind, ids):
    ids = list(dict.fromkeys(ids))
    if not ids:
        return {}
    if hasattr(store, 'get_records'):
        return await store.get_records(kind, ids)
    records = {}
    for identity in ids:
        record = await store.get_record(kind, identity)
        if record is not None:
            records[identity] = record
    return records


async def attach_trials(store, session, cases):
    statuses = await _records(store, 'agent_draft_status', [session['id'] + ':' + case['id'] for case in cases])
    matching = []
    for case in cases:
        last = statuses.get(session['id'] + ':' + case['id'])
        if not last:
            continue
        fingerprint = last.get('feedbackDigest')
        if (fingerprint and fingerprint != feedback_digest(case)) or (not fingerprint and case.get('revision', 1) > 1):
            case.pop('lastDraftRun', None)
            case.pop('draftTrialResult', None)
            continue
        matching.append((case, last))
    jobs = await _records(store, 'job', [last['id'] for _, last in matching])
    for case, last in matching:
        _attach_trial(case, last, jobs.get(last['id']))


def _attach_trial(case, last, job):
    if not last: return
    fingerprint = last.get('feedbackDigest')
    if (fingerprint and fingerprint != feedback_digest(case)) or (not fingerprint and case.get('revision', 1) > 1):
        case.pop('lastDraftRun', None)
        case.pop('draftTrialResult', None)
        return
    case['lastDraftRun'] = copy.deepcopy(last)
    if job:
        case['lastDraftRun']['jobStatus'] = job['status']
        if job['status'] == 'completed' and isinstance(job.get('result'), dict):
            result = job['result']
            case['draftTrialResult'] = {k: result[k] for k in ('status', 'experimental', 'expectationConfirmed') if k in result}
            case['draftTrialResult']['steps'] = [{k: step[k] for k in ('status', 'phase', 'failureKind') if k in step}
                for step in result.get('steps', [])[:200] if isinstance(step, dict)]
