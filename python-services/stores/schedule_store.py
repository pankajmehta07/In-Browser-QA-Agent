"""Atomic due occurrence admission; existing queue fencing owns execution."""

import copy
import hashlib
import json
import re
import uuid

from psycopg.types.json import Jsonb
from core.ai_service import redact
from core.jobs import JobConflict
from core.plan_lifecycle import execution_options
from core.saved_plan import PreparedPlan
from parser.test_plan import TestPlan
from stores.job_store import JobStore


class ScheduleStore(JobStore):
    def _current(self, connection, units):
        for unit in units:
            row = connection.execute('SELECT revision FROM tests WHERE id=%s FOR SHARE', (unit['test_id'],)).fetchone()
            if row is None or row['revision'] != unit['revision']:
                return False
        return True

    async def create(self, body, key, target):
        if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', key): raise JobConflict('Provide a bounded Idempotency-Key.')
        digest = hashlib.sha256(json.dumps({'version': 1, 'body': body.model_dump(mode='json'), 'target': target}, sort_keys=True).encode()).hexdigest()
        def insert(connection):
            connection.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', ('suite-schedules:' + self.settings.scope,))
            previous = connection.execute('SELECT * FROM suite_schedules WHERE scope=%s AND idempotency_key=%s', (self.settings.scope, key)).fetchone()
            if previous:
                if previous['request_hash'] != digest: raise JobConflict('This schedule key belongs to different consent.')
                return previous
            if connection.execute('SELECT count(*) AS count FROM suite_schedules WHERE scope=%s AND enabled', (self.settings.scope,)).fetchone()['count'] >= 20:
                raise JobConflict('Cancel an active schedule before adding another; the limit is 20.')
            units = []
            for selected in body.tests:
                row = connection.execute('SELECT revision FROM tests WHERE id=%s FOR SHARE', (selected.test_id,)).fetchone()
                revision = connection.execute('SELECT snapshot FROM test_revisions WHERE original_test_id=%s AND revision=%s', (selected.test_id, selected.revision)).fetchone()
                if row is None or row['revision'] != selected.revision or revision is None:
                    raise JobConflict('Select current reviewed revisions; a selected definition changed or was deleted.')
                snapshot = revision['snapshot']
                try:
                    prepared = PreparedPlan(str(selected.test_id), selected.revision, snapshot, TestPlan.model_validate(snapshot.get('plan')))
                    options = execution_options(prepared, target)
                    if options.count != 1 or options.configuration.use_saved_session or redact(snapshot) != snapshot:
                        raise ValueError()
                except ValueError:
                    raise JobConflict('Schedules require one repeat per revision, no saved credentials, and a valid fully bound reviewed plan.') from None
                units.append({'test_id': str(selected.test_id), 'revision': selected.revision, 'snapshot': snapshot})
            payload = {'version': 1, 'target': target, 'units': units}
            if len(json.dumps(payload).encode()) > 1048576: raise JobConflict('Reduce the scheduled suite below 1 MiB.')
            return connection.execute('''INSERT INTO suite_schedules(id,scope,idempotency_key,request_hash,target,payload,
                interval_minutes,max_runs,next_at,expires_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,
                NOW()+make_interval(mins=>%s),NOW()+make_interval(hours=>%s)) RETURNING *''',
                (uuid.uuid4(), self.settings.scope, key, digest, target, Jsonb(payload), body.intervalMinutes,
                 body.maxRuns, body.startsAfterMinutes, body.lifetimeHours)).fetchone()
        return await self._transaction(insert)

    async def list(self):
        return await self._transaction(lambda connection: connection.execute('SELECT * FROM suite_schedules WHERE scope=%s ORDER BY enabled DESC,created_at DESC LIMIT 100', (self.settings.scope,)).fetchall())

    async def cancel(self, identity):
        def cancel(connection):
            row = connection.execute("UPDATE suite_schedules SET enabled=FALSE,reason='cancelled' WHERE scope=%s AND id=%s RETURNING *", (self.settings.scope, identity)).fetchone()
            if row and row['last_job_id']:
                connection.execute('''UPDATE background_jobs SET cancel_requested=TRUE,
                    status=CASE WHEN status='queued' THEN 'cancelled' ELSE 'cancelling' END,
                    finished_at=CASE WHEN status='queued' THEN NOW() ELSE finished_at END
                    WHERE scope=%s AND id=%s AND status IN ('queued','running','cancelling')''', (self.settings.scope, row['last_job_id']))
            return row
        return await self._transaction(cancel)

    async def tick(self, target):
        def tick(connection):
            connection.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', ('suite-schedules:' + self.settings.scope,))
            rows = connection.execute('''SELECT *,expires_at<=NOW() AS expired FROM suite_schedules WHERE scope=%s
                AND enabled AND (next_at<=NOW() OR expires_at<=NOW()) ORDER BY next_at FOR UPDATE SKIP LOCKED LIMIT 20''', (self.settings.scope,)).fetchall()
            admitted = 0
            for row in rows:
                reason = 'consent_expired' if row['expired'] else 'target_changed' if row['target'] != target else None
                last = connection.execute('SELECT status,result FROM background_jobs WHERE scope=%s AND id=%s', (self.settings.scope, row['last_job_id'])).fetchone() if row['last_job_id'] else None
                if reason is None and last:
                    if last['status'] in {'queued', 'running', 'cancelling'}: continue
                    if last['status'] != 'completed' or (last['result'] or {}).get('status') != 'passed': reason = 'previous_occurrence_needs_review'
                if reason is None and row['run_count'] >= row['max_runs']: reason = 'run_limit_reached'
                if reason is None and not self._current(connection, row['payload']['units']): reason = 'definition_changed'
                if reason:
                    connection.execute('UPDATE suite_schedules SET enabled=FALSE,reason=%s WHERE id=%s', (reason, row['id']))
                    continue
                identity = uuid.uuid4()
                payload = copy.deepcopy(row['payload'])
                payload['schedule'] = {'id': str(row['id']), 'occurrence': row['run_count'] + 1}
                digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
                key = f"schedule:{row['id']}:{row['run_count'] + 1}"
                checkpoint = {'units': [{'test_id': unit['test_id'], 'revision': unit['revision'], 'state': 'pending'} for unit in payload['units']]}
                connection.execute('''INSERT INTO background_jobs(id,scope,idempotency_key,request_hash,kind,payload,checkpoint)
                    VALUES (%s,%s,%s,%s,'suite',%s,%s)''', (identity, self.settings.scope, key, digest, Jsonb(payload), Jsonb(checkpoint)))
                connection.execute('''UPDATE suite_schedules SET run_count=run_count+1,last_job_id=%s,reason='occurrence_queued',
                    next_at=NOW()+make_interval(mins=>interval_minutes) WHERE id=%s''', (identity, row['id']))
                admitted += 1
            return admitted
        return await self._transaction(tick)

    async def guard(self, job, target):
        def guard(connection):
            reference = job['payload']['schedule']
            row = connection.execute('''SELECT * FROM suite_schedules WHERE scope=%s AND id=%s
                AND enabled AND expires_at>NOW() AND last_job_id=%s''', (self.settings.scope, reference['id'], job['id'])).fetchone()
            return bool(row and row['target'] == target and reference['occurrence'] == row['run_count']
                and job['payload']['units'] == row['payload']['units'] and self._current(connection, row['payload']['units']))
        return await self._transaction(guard)
