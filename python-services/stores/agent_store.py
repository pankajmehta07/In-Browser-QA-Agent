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
        return await self._transaction(lambda connection: self._admit(connection, key, data, target))

    def _admit(self, connection, key, data, target):
        request_hash = digest({'format': data['format'], 'request': data['request'], 'target': target})
        identity = uuid.uuid4()
        checkpoint = copy.deepcopy(data)
        states, edges = checkpoint['graph']['states'], checkpoint['graph']['edges']
        checkpoint['graph'].update(states=[], edges=[])
        if len(json.dumps(checkpoint).encode()) > 1048576 or sum(len(json.dumps(s).encode()) for s in states) > 8388608:
            raise JobConflict('Pinned session evidence exceeds the storage ceiling.')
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
                (self.settings.scope, identity, Jsonb(checkpoint), data['options']['tokenBudget'], data['options']['timeoutSeconds']))
            for ordinal, state in enumerate(states):
                connection.execute('INSERT INTO agent_observations(scope,session_id,identity,ordinal,snapshot) VALUES (%s,%s,%s,%s,%s)',
                                   (self.settings.scope, identity, state['id'], ordinal, Jsonb(state)))
            for ordinal, edge in enumerate(edges):
                connection.execute('INSERT INTO agent_transitions(scope,session_id,ordinal,source,destination,action) VALUES (%s,%s,%s,%s,%s,%s)',
                                   (self.settings.scope, identity, ordinal, edge['from'], edge['to'], Jsonb(edge['action'])))
        return self._load(connection, job['id'])

    def _reviewed(self, connection, identity, case_id, revision):
        job = connection.execute('SELECT * FROM background_jobs WHERE scope=%s AND id=%s FOR UPDATE',
                                 (self.settings.scope, identity)).fetchone()
        if not job or job['kind'] != 'page_agent' or job['status'] in {'queued', 'running', 'cancelling'}:
            raise JobConflict('Wait for discovery to stop before changing or using a draft.')
        connection.execute('SELECT id FROM agent_sessions WHERE scope=%s AND id=%s FOR UPDATE', (self.settings.scope, identity))
        row = self._load(connection, identity)
        if not row or row['revision'] != revision or row['data'].get('operation') in {'trial', 'adaptive', 'refinement'}:
            raise JobConflict('Drafts changed; reload before submitting this action.')
        entry = next((case for case in row['data']['cases'] if case['id'] == case_id), None)
        if not entry: raise JobConflict('Draft not found in the selected session.')
        return job, row, entry

    async def edit_case(self, identity, case_id, revision, raw):
        from core.agent_drafts import review_case
        def edit(connection):
            _, row, entry = self._reviewed(connection, identity, case_id, revision)
            try: updated = {'id': entry['id'], **review_case(raw, row['data']['graph'])}
            except ValueError as error: raise JobConflict(str(error)) from None
            row['data']['cases'] = [updated if case['id'] == case_id else case for case in row['data']['cases']]
            row['data']['graph'].update(states=[], edges=[])
            connection.execute('UPDATE agent_sessions SET data=%s,revision=revision+1 WHERE scope=%s AND id=%s',
                               (Jsonb(row['data']), self.settings.scope, identity))
            return self._load(connection, identity)
        return await self._transaction(edit)

    async def trial(self, identity, case_id, revision, key, target):
        from core.agent_drafts import trial_errors
        from core.agent_sessions import CreateSession, initial_session
        def admit(connection):
            job, row, entry = self._reviewed(connection, identity, case_id, revision)
            if job['payload']['target'] != target: raise JobConflict('Operator target changed; review a new session.')
            errors = trial_errors(entry['draft'], row['data']['graph'], target)
            if errors: raise JobConflict(' '.join(errors))
            data = initial_session(CreateSession(goal=row['data']['goal'], confirmPageRead=True), target)
            data.update(operation='trial', stage='trial', graph=copy.deepcopy(row['data']['graph']), cases=[copy.deepcopy(entry)],
                        trialOf={'sessionId': str(identity), 'caseId': case_id, 'revision': revision})
            data['options'] = row['data']['options']
            data['request'] = {'operation': 'trial', **data['trialOf'], 'digest': digest(entry['draft'])}
            return self._admit(connection, key, data, target)
        if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', key): raise JobConflict('Provide a bounded Idempotency-Key.')
        return await self._transaction(admit)

    async def trials(self, identity):
        def read(connection):
            return connection.execute('''SELECT s.id,s.revision,s.data,s.budget_tokens,s.explorer_tokens,j.status AS job_status
                FROM agent_sessions s JOIN background_jobs j ON s.id=j.id AND s.scope=j.scope
                WHERE s.scope=%s AND s.data->'trialOf'->>'sessionId'=%s ORDER BY j.created_at DESC LIMIT 50''',
                (self.settings.scope, str(identity))).fetchall()
        return await self._transaction(read)

    async def adaptive(self, identity, case_id, revision, key, target, authorization):
        from core.adaptive_policy import Authorization, intent_from_draft
        from core.agent_sessions import CreateSession, initial_session
        scope = Authorization.model_validate(authorization).approve(target)
        if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', key): raise JobConflict('Provide a bounded Idempotency-Key.')
        def admit(connection):
            job, row, entry = self._reviewed(connection, identity, case_id, revision)
            if job['payload']['target'] != target: raise JobConflict('The operator target changed.')
            try: intent = intent_from_draft(entry['draft'], row['data']['graph'])
            except ValueError as error: raise JobConflict(str(error)) from None
            data = initial_session(CreateSession(goal=row['data']['goal'], confirmPageRead=True), target)
            data.update(operation='adaptive', stage='runtime', graph=copy.deepcopy(row['data']['graph']),
                authorization=scope.model_dump(), testIntent=intent, intentDigest=digest(intent), options=row['data']['options'],
                cases=[copy.deepcopy(entry)], trialOf={'sessionId': str(identity), 'caseId': case_id, 'revision': revision})
            data['request'] = {'operation': 'adaptive', **data['trialOf'], 'authorization': scope.model_dump(), 'intentDigest': data['intentDigest']}
            return self._admit(connection, key, data, target)
        return await self._transaction(admit)

    async def messages(self, identity):
        def read(connection):
            return connection.execute('''SELECT role,content,job_id,created_at FROM (
                SELECT role,content,job_id,created_at FROM agent_messages WHERE scope=%s AND session_id=%s
                ORDER BY created_at DESC LIMIT 24) recent ORDER BY created_at,role DESC''',
                (self.settings.scope, identity)).fetchall()
        return await self._transaction(read)

    async def refine(self, identity, case_id, body, key, target):
        from core.agent_sessions import CreateSession, initial_session
        from core.agent_grounding import redacted
        request = {'operation': 'refinement', 'sessionId': str(identity), 'caseId': case_id,
            'revision': body.expectedRevision, 'messageDigest': digest(body.message),
            'goalDigest': digest(body.goal), 'allowAI': True}
        expected_hash = digest({'format': 'agent-session-v1', 'request': request, 'target': target})
        if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', key): raise JobConflict('Provide a bounded Idempotency-Key.')
        def admit(connection):
            previous = connection.execute('SELECT id,request_hash FROM background_jobs WHERE scope=%s AND idempotency_key=%s',
                                          (self.settings.scope, key)).fetchone()
            if previous:
                if previous['request_hash'] != expected_hash: raise JobConflict('This key belongs to different feedback.')
                return self._load(connection, previous['id'])
            job, row, entry = self._reviewed(connection, identity, case_id, body.expectedRevision)
            if job['payload']['target'] != target: raise JobConflict('The operator target changed.')
            if row['data'].get('operation') == 'refinement': raise JobConflict('Select an original conversation, not a refinement job.')
            messages = connection.execute('''SELECT role,content FROM agent_messages WHERE scope=%s AND session_id=%s
                ORDER BY created_at DESC LIMIT 4''', (self.settings.scope, identity)).fetchall()
            data = initial_session(CreateSession(goal=row['data']['goal'], confirmPageRead=True), target)
            data.update(operation='refinement', stage='refine', graph=copy.deepcopy(row['data']['graph']),
                cases=[copy.deepcopy(entry)], options=row['data']['options'], request=request,
                refineOf={'sessionId': str(identity), 'caseId': case_id, 'revision': body.expectedRevision},
                feedback=redacted(body.message), requestedGoal=redacted(body.goal) if body.goal else None,
                contextMessages=[{'role': item['role'], 'content': item['content'][:500]} for item in reversed(messages)])
            child = self._admit(connection, key, data, target)
            connection.execute('''INSERT INTO agent_messages(scope,session_id,job_id,role,content) VALUES (%s,%s,%s,'user',%s)
                ON CONFLICT DO NOTHING''', (self.settings.scope, identity, child['id'], data['feedback']))
            return child
        return await self._transaction(admit)

    async def apply_refinement(self, job, child_revision, proposal):
        from core.agent_drafts import review_case
        from core.agent_grounding import redacted, validate_draft
        def apply(connection):
            child = self._load(connection, job['id'])
            if not child or child['data'].get('operation') != 'refinement': return None
            parent = child['data']['refineOf']
            source_job = connection.execute('SELECT status FROM background_jobs WHERE scope=%s AND id=%s FOR UPDATE',
                                            (self.settings.scope, parent['sessionId'])).fetchone()
            if not source_job or source_job['status'] in {'queued', 'running', 'cancelling'}: return None
            live = connection.execute('''SELECT id FROM background_jobs WHERE scope=%s AND id=%s AND owner_token=%s
                AND status='running' AND NOT cancel_requested AND lease_until>NOW() FOR UPDATE''',
                (self.settings.scope, job['id'], job['owner_token'])).fetchone()
            if not live: return None
            connection.execute('SELECT id FROM agent_sessions WHERE scope=%s AND id IN (%s,%s) ORDER BY id FOR UPDATE',
                               (self.settings.scope, job['id'], parent['sessionId'])).fetchall()
            source = self._load(connection, parent['sessionId'])
            fresh_child = self._load(connection, job['id'])
            if not source or source['revision'] != parent['revision'] or fresh_child['revision'] != child_revision: return None
            if validate_draft(proposal['draft'], source['data']['graph'], [{'id': 'user-goal', 'confirmed': True}], allow_hypothesis=True):
                raise JobConflict('Refinement cannot override deterministic evidence errors.')
            try: reviewed = review_case(proposal['draft'], source['data']['graph'])
            except ValueError: raise JobConflict('Refinement did not produce a bounded valid draft.') from None
            source['data']['cases'] = [{'id': entry['id'], **reviewed} if entry['id'] == parent['caseId'] else entry
                                       for entry in source['data']['cases']]
            if fresh_child['data'].get('requestedGoal'): source['data']['goal'] = fresh_child['data']['requestedGoal']
            source['data']['graph'].update(states=[], edges=[])
            connection.execute('UPDATE agent_sessions SET data=%s,revision=revision+1 WHERE scope=%s AND id=%s',
                               (Jsonb(source['data']), self.settings.scope, source['id']))
            data = fresh_child['data']
            data.update(status='completed', stage='applied', reason='draft_refined_not_executed',
                        refinement={**proposal, 'sourceRevision': source['revision'] + 1})
            data['graph'].update(states=[], edges=[])
            connection.execute('UPDATE agent_sessions SET data=%s,revision=revision+1 WHERE scope=%s AND id=%s',
                               (Jsonb(data), self.settings.scope, job['id']))
            connection.execute('''INSERT INTO agent_messages(scope,session_id,job_id,role,content) VALUES (%s,%s,%s,'assistant',%s)
                ON CONFLICT DO NOTHING''', (self.settings.scope, source['id'], job['id'], redacted(proposal['summary'])))
            return self._load(connection, job['id'])
        return await self._transaction(apply)

    async def publish(self, identity, case_id, revision, target):
        from core.agent_drafts import compile_case
        from core.agent_contracts import public_url
        from parser.test_configuration import TestConfiguration
        def publish(connection):
            job, row, entry = self._reviewed(connection, identity, case_id, revision)
            if job['payload']['target'] != target or public_url(target) != target:
                raise JobConflict('Publication requires the unchanged query-free operator target.')
            case = entry['draft']
            try: plan = compile_case(case, row['data']['graph'], target)
            except ValueError as error: raise JobConflict(str(error)) from None
            fingerprint = digest(case)
            old = connection.execute('''SELECT test_id FROM agent_publications WHERE scope=%s AND session_id=%s
                AND case_id=%s AND case_digest=%s''', (self.settings.scope, identity, case_id, fingerprint)).fetchone()
            if old:
                if old['test_id'] is None: raise JobConflict('This published definition was deleted; review its retained history.')
                return {'testId': str(old['test_id']), 'alreadyPublished': True}
            configuration = TestConfiguration(target_url=target, category=case['category'].strip() or 'Page Agent',
                expected_outcome=case['expected'], source_metadata={'page_agent_id': str(identity), 'case_id': case_id,
                'session_revision': revision, 'draft_digest': fingerprint, 'reviewed': True, 'executed': False}).model_dump()
            test_id = uuid.uuid4()
            connection.execute('''INSERT INTO tests(id,name,instruction,variant,reruns,plan,configuration)
                VALUES (%s,%s,%s,'original',1,%s,%s)''',
                (test_id, case['name'], row['data']['goal'], Jsonb(plan), Jsonb(configuration)))
            connection.execute('INSERT INTO agent_publications(scope,session_id,case_id,case_digest,test_id) VALUES (%s,%s,%s,%s,%s)',
                               (self.settings.scope, identity, case_id, fingerprint, test_id))
            return {'testId': str(test_id), 'alreadyPublished': False}
        return await self._transaction(publish)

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
            if data.get('operation') in {'trial', 'adaptive'}:
                raise JobConflict('Trials cannot replay after interruption. Inspect the evidence before starting a new confirmed experiment.')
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
