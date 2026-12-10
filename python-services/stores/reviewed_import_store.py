import uuid
from psycopg.types.json import Jsonb
from core.jobs import JobConflict
from stores.job_store import JobStore


class ReviewedImportStore(JobStore):
    async def stage(self, report):
        def stage(connection):
            connection.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', ('reviewed-imports:' + self.settings.scope,))
            connection.execute('DELETE FROM reviewed_import_previews WHERE scope=%s AND expires_at<=NOW()', (self.settings.scope,))
            if connection.execute('SELECT count(*) AS count FROM reviewed_import_previews WHERE scope=%s', (self.settings.scope,)).fetchone()['count'] >= 20: raise JobConflict('Preview limit reached; allow an existing preview to expire.')
            return connection.execute('''INSERT INTO reviewed_import_previews(id,scope,digest,data)
                VALUES (%s,%s,%s,%s) RETURNING id,expires_at''', (uuid.uuid4(), self.settings.scope, report['digest'], Jsonb(report))).fetchone()
        return await self._transaction(stage)

    async def apply(self, identity, digest, indices):
        def apply(connection):
            connection.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', ('reviewed-imports:' + self.settings.scope,))
            preview = connection.execute('SELECT *,expires_at<=NOW() AS expired FROM reviewed_import_previews WHERE scope=%s AND id=%s FOR UPDATE', (self.settings.scope, identity)).fetchone()
            if preview is None or preview['digest'] != digest: raise JobConflict('Preview is unavailable or its digest changed.')
            candidates = preview['data']['candidates']
            if not indices or len(set(indices)) != len(indices) or any(type(index) is not int or index < 0 or index >= len(candidates) for index in indices): raise JobConflict('Select valid distinct preview rows.')
            imported = []
            for index in indices:
                candidate = candidates[index]; source_id = candidate['id']
                existing = connection.execute('SELECT destination_id FROM reviewed_import_items WHERE scope=%s AND source_digest=%s AND source_id=%s', (self.settings.scope, digest, source_id)).fetchone()
                if existing:
                    imported.append({'id': str(existing['destination_id']), 'alreadyImported': True}); continue
                if preview['expired']: raise JobConflict('Preview expired; upload and review again.')
                collision = connection.execute('SELECT 1 FROM test_revisions WHERE original_test_id=%s LIMIT 1', (source_id,)).fetchone()
                if collision or connection.execute('SELECT 1 FROM tests WHERE id=%s', (source_id,)).fetchone(): raise JobConflict('A selected ID already exists or belongs to deleted history; no rows were overwritten.')
                data = candidate['definition']
                configuration = {'source_metadata': {'import_digest': digest, 'source_revision': candidate['sourceRevision'], 'history_archived': True}}
                connection.execute('''INSERT INTO tests(id,name,instruction,variant,reruns,plan,configuration) VALUES (%s,%s,%s,%s,%s,%s,%s)''',
                    (source_id, data['name'], data['instruction'], data['variant'], data['reruns'], Jsonb(data['plan']) if data['plan'] is not None else None, Jsonb(configuration)))
                connection.execute('''INSERT INTO reviewed_import_items(scope,source_digest,source_id,destination_id,source_revision,source_history)
                    VALUES (%s,%s,%s,%s,%s,%s)''', (self.settings.scope, digest, source_id, source_id, candidate['sourceRevision'], Jsonb(candidate['history'])))
                imported.append({'id': source_id, 'alreadyImported': False})
            return imported
        return await self._transaction(apply)
