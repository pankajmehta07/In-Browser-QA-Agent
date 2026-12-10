"""Explicit background worker; no browser-write job is automatically replayed."""

import argparse
import asyncio
import copy
import os
import sys

from api.instruction_preview import preview_instruction
from core.ai_service import AiError
from core.job_control import execution_checkpoint, execution_job, JobAbort
from core.jobs import JobError, JobSettings, JobStorageError
from core.plan_lifecycle import execution_options
from core.saved_plan import PreparedPlan, execute_prepared_plan, PlanPersistenceError, PlanExecutionInterrupted
from parser.test_plan import TestPlan
from stores.job_store import JobStore
from stores.scan_store import ScanStore
from core.site_scan import ScanOptions, run_scan
from core.active_probe import ProbeOptions, run_probe
from core.scan_recheck import run_recheck
from stores.db import close_pool


class Worker:
    def __init__(self, store):
        self.store = store

    async def _schedule_guard(self, row):
        if row['payload'].get('schedule'):
            from core.schedules import enabled
            from stores.schedule_store import ScheduleStore
            target = os.getenv('TARGET_APP_URL', 'http://127.0.0.1:5173/')
            if not enabled() or not await ScheduleStore(self.store.settings).guard(row, target):
                raise JobAbort('scheduled_consent_expired_or_changed')

    async def _save_checkpoint(self, row, checkpoint):
        await self._schedule_guard(row)
        control = await self.store.pulse(row["id"], row["owner_token"])
        if control is None:
            raise JobAbort("lease_lost")
        if control["cancel_requested"]:
            raise JobAbort("cancelled")
        if not await self.store.progress(row["id"], row["owner_token"], checkpoint):
            raise JobAbort("lease_lost")

    async def _heartbeat(self, row, task):
        while True:
            await asyncio.sleep(min(5, self.store.settings.lease_seconds / 3))
            try:
                control = await self.store.pulse(row["id"], row["owner_token"])
            except JobStorageError:
                task.cancel("storage_unavailable")
                return
            if control is None or control["cancel_requested"]:
                task.cancel("cancelled" if control else "lease_lost")
                return

    async def _execute(self, row):
        await self._schedule_guard(row)
        payload = row["payload"]
        target = os.getenv("TARGET_APP_URL", "http://127.0.0.1:5173/")
        if payload.get("version") != 1 or payload["target"] != target:
            raise JobError("The operator target or job contract changed. Review before submitting a new job.")
        checkpoint = copy.deepcopy(row["checkpoint"])
        checkpoint.setdefault("events", [])
        if row['kind'] == 'page_agent':
            from core.agent_orchestrator import run_agent
            return await run_agent(self.store, row)
        if row["kind"] in {"site_scan", "site_probe"}:
            scans = ScanStore(self.store.settings)
            async def save_scan(report):
                if not await scans.save(row["id"], row["owner_token"], report):
                    raise JobAbort("scan_lease_lost_or_cancelled")
            async def scan_progress(value):
                checkpoint.update(value)
                await self._save_checkpoint(row, checkpoint)
            if row["kind"] == "site_probe":
                report = await run_probe(target, ProbeOptions.model_validate(payload["probe"]), save_scan, scan_progress)
            elif payload.get("recheck"):
                report = await run_recheck(payload["recheck"], save_scan, scan_progress)
            else:
                report = await run_scan(target, ScanOptions.model_validate(payload["scan"]), save_scan, scan_progress)
            return {"operation": row["kind"], "scan_id": str(row["id"]), "status": report["status"], "safe_to_retry": False}
        if row["kind"] == "workflow_preview":
            if os.getenv("ENABLE_INSTRUCTION_PREVIEW", "false").lower() != "true":
                raise JobError("Instruction preview is disabled.")
            checkpoint["stage"] = "observing_and_planning"
            await self._save_checkpoint(row, checkpoint)
            result = await preview_instruction(payload["instruction"], use_saved_session=payload["use_saved_session"])
            return {"operation": "workflow_preview", "preview": result, "safe_to_retry": False}
        if os.getenv("ENABLE_SAVED_PLAN_RUNS", "false").lower() != "true":
            raise JobError("Saved-plan execution is disabled.")
        definitions = [PreparedPlan(unit["test_id"], unit["revision"], copy.deepcopy(unit["snapshot"]),
            TestPlan.model_validate(unit["snapshot"]["plan"])) for unit in payload["units"]]
        for definition in definitions:
            execution_options(definition, target)
        checkpoint.setdefault("units", [{"test_id": unit["test_id"], "revision": unit["revision"], "state": "pending"} for unit in payload["units"]])
        if len(checkpoint["units"]) != len(definitions):
            raise JobError("Job checkpoint does not match its pinned definitions.")
        for index, (unit, definition) in enumerate(zip(checkpoint["units"], definitions)):
            if unit["state"] in {"completed", "skipped_uncertain"}:
                continue
            if unit["state"] != "pending":
                raise JobError("An uncertain test cannot be automatically replayed.")
            unit["state"] = "started"
            checkpoint.update(current_unit=index + 1, total_units=len(definitions), stage="executing")
            await self._save_checkpoint(row, checkpoint)

            async def step_progress(progress):
                if "repeat" in progress:
                    checkpoint["current_repeat"] = progress["repeat"]
                checkpoint["last_step"] = progress
                checkpoint["events"] = [*checkpoint["events"], {"unit": index + 1, **progress}][-50:]
                await self._save_checkpoint(row, checkpoint)

            token = execution_checkpoint.set(step_progress)
            provenance = execution_job.set({"id": str(row["id"]), "unit": index + 1,
                **({'schedule': payload['schedule']} if payload.get('schedule') else {})})
            try:
                result = await execute_prepared_plan(definition, target)
                if not result.get("saved_run_id") or result.get("status") not in {"passed", "failed", "flaky"}:
                    raise JobError("Execution did not return a persisted result; review before retrying.")
            finally:
                execution_checkpoint.reset(token)
                execution_job.reset(provenance)
            unit.update(state="completed", status=result["status"], saved_run_id=result["saved_run_id"])
            checkpoint["completed_units"] = sum(item["state"] == "completed" for item in checkpoint["units"])
            if not await self.store.progress(row["id"], row["owner_token"], checkpoint, allow_cancelling=True):
                raise JobAbort("lease_lost")
            await self._save_checkpoint(row, checkpoint)
        checkpoint["stage"] = "finished"
        await self._save_checkpoint(row, checkpoint)
        outcomes = checkpoint["units"]
        status = ("incomplete" if any(unit["state"] != "completed" for unit in outcomes) else
                  "failed" if any(unit["status"] == "failed" for unit in outcomes) else
                  "flaky" if any(unit["status"] == "flaky" for unit in outcomes) else "passed")
        return {"operation": row["kind"], "status": status, "tests": outcomes, "safe_to_retry": False}

    async def run_once(self):
        from core.hosted_identity import HostedSettings, require_database_binding, hosted_enabled, IdentityError
        try:
            if hosted_enabled(): await require_database_binding(HostedSettings.from_env().team)
        except IdentityError: raise JobStorageError('Hosted database binding is unavailable; no work was claimed.') from None
        await self.store.recover()
        from core.schedules import enabled
        if enabled():
            from stores.schedule_store import ScheduleStore
            await ScheduleStore(self.store.settings).tick(os.getenv('TARGET_APP_URL', 'http://127.0.0.1:5173/'))
        row = await self.store.claim()
        if row is None:
            return False
        task = asyncio.create_task(self._execute(row))
        heartbeat = asyncio.create_task(self._heartbeat(row, task))
        try:
            result = await task
        except asyncio.CancelledError:
            latest = await self.store.get(row["id"])
            cancelled = bool(latest and latest["cancel_requested"])
            await self.store.finish(row["id"], row["owner_token"], "cancelled" if cancelled else "interrupted",
                                    error_code="cancel_requested" if cancelled else "worker_stopped_or_lease_lost")
            if asyncio.current_task().cancelling():
                raise
        except (PlanExecutionInterrupted, PlanPersistenceError):
            await self.store.finish(row["id"], row["owner_token"], "interrupted", error_code="execution_outcome_uncertain")
        except AiError as error:
            await self.store.finish(row["id"], row["owner_token"], "failed",
                error_code=error.code, result={"ai": error.public(), "safe_to_retry": False})
        except Exception:
            # Never persist raw provider, database or Playwright exception text.
            await self.store.finish(row["id"], row["owner_token"], "interrupted", error_code="operation_stopped_review_required")
        else:
            await self.store.finish(row["id"], row["owner_token"], "completed", result=result)
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            heartbeat.cancel()
            await asyncio.gather(heartbeat, return_exceptions=True)
        return True


async def run(once):
    settings = JobSettings.from_env()
    worker = Worker(JobStore(settings))
    try:
        while True:
            try:
                worked = await worker.run_once()
            except JobStorageError:
                print("Job storage unavailable; active work is not automatically replayed.", file=sys.stderr)
                if once:
                    return 1
                worked = False
            if once:
                return 0
            if not worked:
                await asyncio.sleep(settings.poll_seconds)
    finally:
        await close_pool()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Process at most one queued job, then exit")
    args = parser.parse_args()
    if sys.platform == "win32":
        print("Run the worker in Linux Docker/WSL: existing async PostgreSQL persistence and Playwright require different native Windows event loops.", file=sys.stderr)
        return 2
    try:
        return asyncio.run(run(args.once))
    except KeyboardInterrupt:
        return 130
    except (JobError, JobStorageError):
        print("Worker could not start. Review background-job configuration, migration and database access.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
