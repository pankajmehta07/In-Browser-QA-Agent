import asyncio
import hashlib
import uuid
import time
import math
from datetime import datetime, timezone


def _now():
    return datetime.now(timezone.utc).isoformat()


class JobService:
    KINDS = {"scan", "workflow", "summary", "run", "suite", "page_agent"}
    EXECUTION_KINDS = ['scan', 'run', 'suite', 'page_agent']
    GENERATION_KINDS = ['workflow', 'summary']

    def __init__(self, store, dispatch):
        self.store = store
        self.dispatch = dispatch
        self._enqueue_lock = asyncio.Lock()
        self._active = {}
        self._last_agent_sweep = 0

    async def enqueue(self, kind, input_data, request_key=None):
        if kind not in self.KINDS:
            raise ValueError("Choose scan, workflow, summary, run, or suite.")
        if not isinstance(input_data, dict):
            raise ValueError("Job input must be an object.")
        if request_key is not None and (not isinstance(request_key, str) or len(request_key) > 100):
            raise ValueError("Invalid request key.")
        team = getattr(self.store, "team_id", "local")
        job_id = hashlib.sha256(f"{team}|{kind}|{request_key}".encode()).hexdigest() if request_key else str(uuid.uuid4())
        async with self._enqueue_lock:
            existing = await self.store.get_record("job", job_id)
            if existing:
                return self._public(existing)
            adaptive_execution = False
            if input_data.get("testId"):
                test = await self.store.get_record("test", input_data["testId"])
                if not test:
                    raise ValueError("Saved test not found.")
                input_data = {**input_data, "testRevision": test["revision"]}
                adaptive_execution = (test.get("plan") or {}).get("agentVersion") == 3
            if input_data.get("draftRunId"):
                snapshot = await self.store.get_record("agent_draft_run", input_data["draftRunId"])
                adaptive_execution = bool(snapshot and snapshot.get("plan", {}).get("agentVersion") == 3)
            if kind == 'suite' and input_data.get('testIds'):
                revisions = dict(input_data.get('testRevisions') or {})
                unpinned = [identity for identity in input_data['testIds'] if identity not in revisions]
                current = await self.store.get_records('test', unpinned) if hasattr(self.store, 'get_records') else {
                    identity: await self.store.get_record('test', identity) for identity in unpinned}
                for identity in input_data['testIds']:
                    if identity not in revisions:
                        test = current.get(identity)
                        if test and test.get('revision'):
                            revisions[identity] = test['revision']
                input_data = {**input_data, 'testRevisions': revisions}
            record = {"id": job_id, "kind": kind, "encryptedInput": True,
                      "status": "queued", "createdAt": _now()}
            from backend.job_scopes import execution_scopes
            record['executionScopes'] = await execution_scopes(self.store, kind, input_data)
            if kind == 'page_agent':
                record['sourceSessionId'] = input_data.get('sessionId')
            if kind == "run" and adaptive_execution:
                input_data = {**input_data, "executionId": job_id}
            record = await self.store.create_job(record, input_data)
            return self._public(record)

    @staticmethod
    def _public(record):
        return {key: value for key, value in record.items() if key not in ("input", "queueId", "encryptedInput", "executionScopes", "sourceSessionId")}

    async def get(self, job_id):
        record = await self.store.get_record("job", job_id)
        return self._public(record) if record else None

    async def cancel(self, job_id):
        record = await self.store.get_record("job", job_id)
        if not record:
            raise ValueError("Job not found.")
        if record["status"] in ("completed", "failed", "cancelled"):
            return self._public(record)
        record = {**record, "status": "cancelled", "finishedAt": _now()}
        await self.store.put_record("job", job_id, record)
        task = self._active.get(job_id)
        if task:
            task.cancel()
        await self.store.delete_record("secret", f"job:{job_id}")
        return self._public(record)

    async def resume_waiting_agents(self):
        if hasattr(self.store, 'due_agent_sessions'):
            sessions = await self.store.due_agent_sessions(time.time())
        elif hasattr(self.store, 'list_records'):
            sessions = await self.store.list_records('page_agent', 1000)
        else:
            return
        for session in sessions:
            retry_at = session.get("retryAt")
            if ((session.get("agentVersion") not in {2, 3} and not session.get('draftRefinement')) or session.get("status") != "waiting_for_provider"
                    or not isinstance(retry_at, (int, float)) or not math.isfinite(retry_at) or retry_at > time.time()):
                continue
            lease = await self.store.get_record("agent_lease", session["id"])
            if lease and lease["until"] > time.time():
                continue
            wait_id = session.get("providerWaitId") or hashlib.sha256(str(retry_at).encode()).hexdigest()[:16]
            await self.enqueue("page_agent", {"sessionId": session["id"]}, f"agentwait:{session['id']}:{wait_id}")

    async def serve(self, stop, *, kinds=None, resume_agents=True):
        while not stop.is_set():
            handled = await self.run_once(kinds=kinds, resume_agents=resume_agents)
            if not handled:
                try:
                    await asyncio.wait_for(stop.wait(), timeout=0.5)
                except TimeoutError:
                    pass

    async def run_once(self, *, kinds=None, resume_agents=True):
        if resume_agents and time.monotonic() - self._last_agent_sweep >= 1:
            await self.resume_waiting_agents()
            self._last_agent_sweep = time.monotonic()
        record = await self.store.claim_job(kinds=kinds) if kinds is not None else await self.store.claim_job()
        if not record:
            return False
        job_id = record["id"]
        task = asyncio.current_task()
        self._active[job_id] = task
        try:
            input_data = await self.store.read_secret(f"job:{job_id}")
            if input_data is None:
                raise ValueError("Encrypted job input is unavailable.")
            result = await self.dispatch(record["kind"], input_data)
            record = {**record, "status": "completed", "result": result, "finishedAt": _now()}
        except asyncio.CancelledError:
            record = {**record, "status": "cancelled", "finishedAt": _now()}
        except Exception as error:
            record = {**record, "status": "failed", "errorMessage": str(error), "finishedAt": _now()}
        finally:
            self._active.pop(job_id, None)
            latest = await self.store.get_record("job", job_id)
            if latest and latest["status"] != "cancelled":
                await self.store.put_record("job", job_id, record)
            await self.store.delete_record("secret", f"job:{job_id}")
        return True
