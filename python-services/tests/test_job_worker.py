import asyncio
import copy
import os
import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from core.job_control import checkpoint, execution_checkpoint, JobAbort
from core.job_worker import Worker
from core.job_worker import main
from core.saved_plan import execute_plan, PlanPersistenceError
from core.ai_service import AiError
from parser.test_plan import TestPlan


TARGET = "https://staging.example/"


def job(count=1):
    units = []
    for i in range(count):
        plan = {"schema_version": 2, "steps": [{"action": "click", "target": "Save"}]}
        units.append({"test_id": f"00000000-0000-0000-0000-{i+1:012d}", "revision": 1,
            "snapshot": {"name": "Pinned", "instruction": "Reviewed action", "plan": plan, "reruns": 1, "configuration": {}}})
    return {"id": "job-id", "owner_token": "owner", "kind": "run" if count == 1 else "suite",
            "status": "queued", "payload": {"version": 1, "target": TARGET, "units": units},
            "checkpoint": {"units": [{"test_id": unit["test_id"], "revision": 1, "state": "pending"} for unit in units]},
            "cancel_requested": False}


class MemoryStore:
    def __init__(self, row):
        self.row = copy.deepcopy(row)
        self.settings = SimpleNamespace(lease_seconds=30)
        self.recover = AsyncMock()
    async def claim(self):
        if self.row["status"] != "queued":
            return None
        self.row["status"] = "running"
        return copy.deepcopy(self.row)
    async def pulse(self, identity, owner):
        return {"cancel_requested": self.row["cancel_requested"]}
    async def progress(self, identity, owner, value, **kwargs):
        self.row["checkpoint"] = copy.deepcopy(value)
        return {"id": identity}
    async def get(self, identity):
        return copy.deepcopy(self.row)
    async def finish(self, identity, owner, status, **kwargs):
        self.row.update(status=status, **kwargs)
        return copy.deepcopy(self.row)


class WorkerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ, {"TARGET_APP_URL": TARGET, "ENABLE_SAVED_PLAN_RUNS": "true",
            "QA_HEADLESS": "true", "QA_SLOW_MO": "0"}))
        self.execute = stack.enter_context(patch("core.job_worker.execute_prepared_plan", new_callable=AsyncMock,
            return_value={"status": "passed", "saved_run_id": "saved-result"}))

    async def test_claimed_job_uses_pinned_snapshot_and_keeps_only_saved_result_references(self):
        store = MemoryStore(job())
        with patch("core.saved_plan.prepare_saved_plan", new_callable=AsyncMock) as load_current:
            self.assertTrue(await Worker(store).run_once())
        load_current.assert_not_awaited()
        self.assertEqual(self.execute.await_args.args[0].snapshot["name"], "Pinned")
        self.assertEqual(store.row["status"], "completed")
        self.assertEqual(store.row["result"]["tests"][0]["saved_run_id"], "saved-result")
        self.assertFalse(await Worker(store).run_once())
        self.assertEqual(self.execute.await_count, 1)

    async def test_resumed_suite_never_replays_completed_or_uncertain_tests(self):
        row = job(3)
        row["checkpoint"]["units"][0].update(state="completed", status="passed", saved_run_id="previous")
        row["checkpoint"]["units"][1].update(state="skipped_uncertain", status="unknown")
        store = MemoryStore(row)
        await Worker(store).run_once()
        self.assertEqual(self.execute.await_count, 1)
        self.assertEqual(self.execute.await_args.args[0].test_id, row["payload"]["units"][2]["test_id"])
        self.assertEqual(store.row["result"]["status"], "incomplete")

    async def test_uncertain_persistence_is_not_automatically_retried(self):
        store = MemoryStore(job())
        self.execute.side_effect = PlanPersistenceError("private database detail")
        await Worker(store).run_once()
        self.assertEqual(store.row["status"], "interrupted")
        self.assertEqual(store.row["checkpoint"]["units"][0]["state"], "started")
        self.assertNotIn("private database detail", str(store.row))
        self.assertFalse(await Worker(store).run_once())

    async def test_cancel_stops_future_steps_and_cleanup_without_undoing_the_first_action(self):
        store = MemoryStore(job())
        actions = []
        async def execute(*args):
            await checkpoint(phase="test", step=1, action="click")
            actions.append("write")
            store.row["cancel_requested"] = True
            await checkpoint(phase="cleanup", step=1, action="click")
            actions.append("cleanup")
        self.execute.side_effect = execute
        await Worker(store).run_once()
        self.assertEqual(actions, ["write"])
        self.assertEqual(store.row["status"], "cancelled")

    async def test_changed_server_target_stops_before_browser_execution(self):
        store = MemoryStore(job())
        with patch.dict(os.environ, {"TARGET_APP_URL": "https://other.example/"}):
            await Worker(store).run_once()
        self.execute.assert_not_awaited()
        self.assertEqual(store.row["status"], "interrupted")

    async def test_cancellation_hook_is_outside_step_error_recovery_and_task_local(self):
        async def abort(progress):
            raise JobAbort("cancelled")
        token = execution_checkpoint.set(abort)
        try:
            with patch("core.saved_plan.run_control_step", new_callable=AsyncMock) as action:
                with self.assertRaises(JobAbort):
                    await execute_plan(SimpleNamespace(url=TARGET), TestPlan(schema_version=2,
                        steps=[{"action": "click", "target": "Save"}]))
                action.assert_not_awaited()
        finally:
            execution_checkpoint.reset(token)
        await checkpoint(phase="not_a_job")

    async def test_heartbeat_loss_cancels_an_inflight_task(self):
        store = MemoryStore(job())
        store.pulse = AsyncMock(return_value=None)
        task = asyncio.create_task(asyncio.sleep(60))
        with patch("core.job_worker.asyncio.sleep", new_callable=AsyncMock):
            await Worker(store)._heartbeat(store.row, task)
        with self.assertRaises(asyncio.CancelledError):
            await task

    async def test_read_only_provider_failure_retains_safe_diagnostics(self):
        row = job()
        row["kind"] = "workflow_preview"
        row["payload"].update(instruction="Test login", use_saved_session=False)
        store = MemoryStore(row)
        with patch.dict(os.environ, {"ENABLE_INSTRUCTION_PREVIEW": "true"}), \
             patch("core.job_worker.preview_instruction", new_callable=AsyncMock,
                   side_effect=AiError("Wait", code="ai_rate_limit", status_code=429, retry_after_seconds=12)):
            await Worker(store).run_once()
        self.assertEqual(store.row["status"], "failed")
        self.assertEqual(store.row["result"]["ai"]["retryAfterSeconds"], 12)
        self.execute.assert_not_awaited()


class WorkerCommandTests(unittest.TestCase):
    def test_native_windows_command_explains_the_required_worker_runtime(self):
        with patch("sys.argv", ["job_worker", "--once"]), patch("core.job_worker.sys.platform", "win32"), \
             patch("core.job_worker.asyncio.run") as execute, patch("builtins.print"):
            self.assertEqual(main(), 2)
        execute.assert_not_called()

    def test_worker_is_disabled_by_default_and_never_claims_a_job(self):
        with patch("sys.argv", ["job_worker", "--once"]), patch("core.job_worker.sys.platform", "linux"), \
             patch.dict(os.environ, {"ENABLE_BACKGROUND_JOBS": "false"}), patch("builtins.print"), \
             patch("core.job_worker.JobStore") as store:
            self.assertEqual(main(), 1)
        store.assert_not_called()
