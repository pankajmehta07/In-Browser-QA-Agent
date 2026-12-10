"""Scoped conversation state and immutable observations, fenced by the shared job lease."""

import copy
import json
import re
import uuid
from psycopg.types.json import Jsonb

from core.agent_contracts import digest
from core.jobs import JobConflict
from stores.job_store import JobStore


class AgentStore(JobStore):
    def _load(self, connection, identity):
        row = connection.execute('''SELECT s.*,j.status AS job_status FROM agent_sessions s
            JOIN background_jobs j ON j.id=s.id AND j.scope=s.scope WHERE s.scope=%s AND s.id=%s''',
            (self.settings.scope, identity)).fetchone()
        if row:
            row['data']['graph']['states'] = [item['snapshot'] for item in connection.execute(
                'SELECT snapshot FROM agent_observations WHERE scope=%s AND session_id=%s ORDER BY ordinal',
                (self.settings.scope, identity)).fetchall()]
            row['data']['graph']['edges'] = [dict(item) for item in connection.execute(
                'SELECT source AS "from",destination AS "to",action FROM agent_transitions WHERE scope=%s AND session_id=%s ORDER BY ordinal',
                (self.settings.scope, identity)).fetchall()]
        return row

    async def get(self, identity):
        return await self._transaction(lambda connection: self._load(connection, identity))

    async def list(self, limit=50):
        def read(connection):
            return connection.execute('''SELECT s.id,s.revision,s.data,s.budget_tokens,s.explorer_tokens,
                j.status AS job_status FROM agent_sessions s JOIN background_jobs j ON s.id=j.id AND s.scope=j.scope
                WHERE s.scope=%s ORDER BY j.created_at DESC LIMIT %s''', (self.settings.scope, min(limit, 100))).fetchall()
        return await self._transaction(read)

    async def create(self, key, data, target):
        if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', key): raise JobConflict('Provide a bounded Idempotency-Key.')
        request_hash = digest({'format': data['format'], 'request': data['request'], 'target': target})
        identity = uuid.uuid4()
        def create(connection):
            connection.execute('''INSERT INTO background_jobs(id,scope,idempotency_key,request_hash,kind,payload)
                VALUES (%s,%s,%s,%s,'page_agent',%s) ON CONFLICT(scope,idempotency_key) DO NOTHING''',
                (identity, self.settings.scope, key, request_hash, Jsonb({'version': 1, 'target': target})))
            job = connection.execute('SELECT id,request_hash,kind FROM background_jobs WHERE scope=%s AND idempotency_key=%s',
                                     (self.settings.scope, key)).fetchone()
            if job['request_hash'] != request_hash or job['kind'] != 'page_agent':
                raise JobConflict('This key belongs to a different reviewed request.')
            if job['id'] == identity:
                connection.execute('''INSERT INTO agent_sessions(scope,id,data,token_limit,expires_at)
                    VALUES (%s,%s,%s,%s,NOW()+make_interval(secs=>%s))''',
                    (self.settings.scope, identity, Jsonb(data), data['options']['tokenBudget'], data['options']['timeoutSeconds']))
            return self._load(connection, job['id'])
        return await self._transaction(create)

    async def save(self, job, data, revision, *, owner=None):
        saved = copy.deepcopy(data)
        states = saved['graph'].pop('states')
        edges = saved['graph'].pop('edges')
        saved['graph'].update(states=[], edges=[])
        if len(json.dumps(saved).encode()) > 1048576 or sum(len(json.dumps(s).encode()) for s in states) > 8388608:
            raise JobConflict('Evidence storage ceiling reached; narrow the goal.')
        if any(len(json.dumps(state).encode()) > 524288 for state in states):
            raise JobConflict('An observation exceeds the private evidence ceiling.')
        def save(connection):
            live = connection.execute('''SELECT id FROM background_jobs WHERE scope=%s AND id=%s AND owner_token=%s
                AND status='running' AND NOT cancel_requested AND lease_until>NOW() FOR UPDATE''',
                (self.settings.scope, job['id'], owner or job['owner_token'])).fetchone()
            if not live: return None
            row = connection.execute('SELECT revision FROM agent_sessions WHERE scope=%s AND id=%s FOR UPDATE',
                                     (self.settings.scope, job['id'])).fetchone()
            if not row or row['revision'] != revision: return None
            existing = connection.execute('SELECT identity,snapshot FROM agent_observations WHERE scope=%s AND session_id=%s',
                                          (self.settings.scope, job['id'])).fetchall()
            prior = {item['identity']: item['snapshot'] for item in existing}
            if not set(prior) <= {s['id'] for s in states}:
                raise JobConflict('Saved observations cannot be removed.')
            for ordinal, state in enumerate(states):
                if state['id'] in prior:
                    if prior[state['id']] != state: raise JobConflict('Saved observations are immutable.')
                else:
                    connection.execute('INSERT INTO agent_observations(scope,session_id,identity,ordinal,snapshot) VALUES (%s,%s,%s,%s,%s)',
                        (self.settings.scope, job['id'], state['id'], ordinal, Jsonb(state)))
            identities = {state['id'] for state in states}
            for ordinal, edge in enumerate(edges):
                if edge['from'] not in identities or edge['to'] not in identities:
                    raise JobConflict('Transitions require persisted source and destination evidence.')
                connection.execute('''INSERT INTO agent_transitions(scope,session_id,ordinal,source,destination,action)
                    VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING''',
                    (self.settings.scope, job['id'], ordinal, edge['from'], edge['to'], Jsonb(edge['action'])))
                old = connection.execute('SELECT source,destination,action FROM agent_transitions WHERE scope=%s AND session_id=%s AND ordinal=%s',
                                         (self.settings.scope, job['id'], ordinal)).fetchone()
                if (old['source'], old['destination'], old['action']) != (edge['from'], edge['to'], edge['action']):
                    raise JobConflict('Saved transitions are immutable.')
            count = connection.execute('SELECT count(*) AS n FROM agent_transitions WHERE scope=%s AND session_id=%s',
                                       (self.settings.scope, job['id'])).fetchone()['n']
            if count != len(edges): raise JobConflict('Saved transitions cannot be removed.')
            connection.execute('UPDATE agent_sessions SET data=%s,revision=revision+1 WHERE scope=%s AND id=%s',
                               (Jsonb(saved), self.settings.scope, job['id']))
            return self._load(connection, job['id'])
        return await self._transaction(save)

    async def resume(self, identity, *, acknowledge):
        def resume(connection):
            job = connection.execute('SELECT * FROM background_jobs WHERE scope=%s AND id=%s FOR UPDATE',
                                     (self.settings.scope, identity)).fetchone()
            if not job or job['kind'] != 'page_agent': return None
            row = self._load(connection, identity)
            data = row['data']
            if job['status'] not in {'interrupted', 'failed', 'completed'} or data['status'] == 'completed' or data['resumes'] >= 3:
                raise JobConflict('Only partial sessions can resume, at most three times.')
            if data.get('retryAt', 0):
                import time
                if data['retryAt'] > time.time(): raise JobConflict('Provider cooldown is still active.')
            journal = data['journal']
            if journal and journal['status'] in {'reserved', 'dispatched'}:
                if not acknowledge: raise JobConflict('Acknowledge the uncertain action before continuing; it will not be replayed.')
                data['acknowledgedActions'] += 1
                data['journal'] = None
            data['resumes'] += 1
            data.update(status='queued', reason=None)
            data['graph'].update(states=[], edges=[])
            connection.execute('UPDATE agent_sessions SET data=%s,revision=revision+1 WHERE scope=%s AND id=%s',
                               (Jsonb(data), self.settings.scope, identity))
            connection.execute('''UPDATE background_jobs SET status='queued',cancel_requested=FALSE,owner_token=NULL,
                lease_until=NULL,finished_at=NULL,error_code=NULL,result=NULL WHERE id=%s''', (identity,))
            return self._load(connection, identity)
        return await self._transaction(resume)
