"""Coordination keys, not grants of permission to execute."""
import hashlib
from urllib.parse import urlsplit
from datetime import datetime, timezone


def origin_scope(url):
    try:
        parts = urlsplit(url)
        if parts.scheme not in {'http', 'https'} or not parts.hostname or parts.username or parts.password:
            return '*'
        host = parts.hostname.encode('idna').decode().lower()
        host = '[' + host + ']' if ':' in host else host
        port = parts.port
        suffix = ':' + str(port) if port and port != (443 if parts.scheme == 'https' else 80) else ''
        return 'origin:' + parts.scheme + '://' + host + suffix
    except (TypeError, ValueError, UnicodeError):
        return '*'


async def execution_scopes(store, kind, inputs):
    if kind not in {'run', 'suite', 'scan', 'page_agent'}:
        return []
    documents = [inputs]
    async def saved_test(identity, revision):
        if revision:
            if hasattr(store, 'pinned_tests'):
                return (await store.pinned_tests({identity: revision})).get(identity)
            if not hasattr(store, 'list_test_revisions'):
                return None
            return next((item for item in await store.list_test_revisions(identity) if item.get('revision') == revision), None)
        return await store.get_record('test', identity)
    if kind == 'suite':
        ids = inputs.get('testIds') or []
        if not ids:
            return ['*']
        revisions = inputs.get('testRevisions') or {}
        if hasattr(store, 'pinned_tests') and hasattr(store, 'get_records'):
            pinned = await store.pinned_tests({identity: revisions[identity] for identity in ids if revisions.get(identity)})
            latest = await store.get_records('test', [identity for identity in ids if not revisions.get(identity)])
            documents = [pinned.get(identity) if revisions.get(identity) else latest.get(identity) for identity in ids]
        else:
            documents = [await saved_test(identity, revisions.get(identity)) for identity in ids]
    elif kind == 'page_agent':
        documents = [await store.get_record('page_agent', inputs.get('sessionId', ''))]
    elif inputs.get('testId') or inputs.get('draftRunId'):
        documents = [await saved_test(inputs['testId'], inputs.get('testRevision')) if inputs.get('testId')
            else await store.get_record('agent_draft_run', inputs['draftRunId'])]
    keys = set()
    for document in documents:
        if not document:
            return ['*']
        plan = document.get('plan') or {}
        target = document.get('targetUrl') or plan.get('targetUrl')
        keys.add(origin_scope(target))
        authorization = document.get('authorization') or plan.get('authorization') or (document.get('options') or {}).get('authorization') or {}
        for url in [*authorization.get('navigationOrigins', []), *authorization.get('apiOrigins', [])]:
            keys.add(origin_scope(url))
        credential = document.get('credentialRef') or plan.get('credentialRef')
        if credential:
            keys.add('credential:' + hashlib.sha256(str(credential).encode()).hexdigest())
        for phase in ('steps', 'setupSteps', 'cleanupSteps'):
            for step in document.get(phase, []) or plan.get(phase, []):
                if step.get('action') == 'goto' and str(step.get('target', '')).startswith(('http://', 'https://')):
                    keys.add(origin_scope(step['target']))
    return ['*'] if '*' in keys or not keys else sorted(keys)


def uncertainty_snapshot(row):
    return {**{key: row.get(key) for key in ('pendingAction', 'inFlightAction', 'uncertainAction', 'browserLostAfterWrite', 'actionCount')},
        'journalLength': len(row.get('journal') or [])}


async def acknowledge_scope(store, identity, expected_updated, inspected):
    from backend.agent_state import AgentState
    if inspected is not True or not isinstance(expected_updated, str) or not expected_updated:
        raise ValueError('Explicitly confirm inspection of the current uncertain action.')
    async with AgentState(store).transaction(identity) as tx:
        row = await tx.get('page_agent', identity)
        if not row:
            raise LookupError('Conversation not found.')
        lease = await tx.get('agent_lease', identity)
        if row['status'] not in {'failed', 'interrupted', 'cancelled', 'completed'} or lease and lease['until'] > await tx.clock():
            raise ValueError('Stop active execution before acknowledging its outcome.')
        if row.get('updatedAt') != expected_updated:
            raise ValueError('The action changed. Reload before acknowledging inspection.')
        snapshot = uncertainty_snapshot(row)
        if not any(snapshot[key] is not None and snapshot[key] is not False
                for key in ('pendingAction', 'inFlightAction', 'uncertainAction', 'browserLostAfterWrite')):
            raise ValueError('This conversation has no uncertain action to acknowledge.')
        row.update(scopeAcknowledgement=snapshot, scopeAcknowledgedAt=datetime.now(timezone.utc).isoformat())
        row['updatedAt'] = row['scopeAcknowledgedAt']
        await tx.put('page_agent', identity, row)
        return row
