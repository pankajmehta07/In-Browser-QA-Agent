"""Request-local session accounting, inside the existing daily reservation transaction."""

from contextvars import ContextVar
from core.ai_service import AiBudgetError, AiStorageError


agent_request = ContextVar('agent_request', default=None)


async def reserve_session(connection, request_id, tokens):
    context = agent_request.get()
    if context is None: return
    scope, identity, owner, role = context[:4]
    budget_identity = context[4] if len(context) == 5 else identity
    cursor = await connection.execute('''SELECT id FROM background_jobs WHERE scope=%s AND id=%s AND owner_token=%s
        AND status='running' AND NOT cancel_requested AND lease_until>NOW() FOR UPDATE''', (scope, identity, owner))
    if await cursor.fetchone() is None: raise AiStorageError()
    if budget_identity != identity:
        cursor = await connection.execute('''SELECT id FROM agent_sessions WHERE scope=%s AND id=%s
            AND data->'refineOf'->>'sessionId'=%s AND expires_at>NOW()''', (scope, identity, str(budget_identity)))
        if role != 'plan' or await cursor.fetchone() is None: raise AiStorageError()
    cursor = await connection.execute('''UPDATE agent_sessions SET budget_tokens=budget_tokens+%s,
        explorer_tokens=explorer_tokens+%s WHERE scope=%s AND id=%s AND (expires_at>NOW() OR %s)
        AND budget_tokens+%s<=token_limit AND explorer_tokens+%s<=token_limit/2 RETURNING id''',
        (tokens, tokens if role == 'explore' else 0, scope, budget_identity, budget_identity != identity, tokens, tokens if role == 'explore' else 0))
    if await cursor.fetchone() is None:
        raise AiBudgetError('Session or Explorer token allowance reached; saved evidence remains available.', code='agent_token_budget')
    await connection.execute('INSERT INTO agent_ai_reservations(request_id,scope,session_id,role) VALUES (%s,%s,%s,%s)',
                             (request_id, scope, budget_identity, role))


async def settle_session(connection, request_id, delta):
    if agent_request.get() is None: return
    cursor = await connection.execute('SELECT scope,session_id,role FROM agent_ai_reservations WHERE request_id=%s', (request_id,))
    row = await cursor.fetchone()
    if row:
        await connection.execute('''UPDATE agent_sessions SET budget_tokens=budget_tokens+%s,
            explorer_tokens=explorer_tokens+%s WHERE scope=%s AND id=%s''',
            (delta, delta if row[2] == 'explore' else 0, row[0], row[1]))
