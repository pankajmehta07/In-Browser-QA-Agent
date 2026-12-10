"""Lifecycle behavior around real validation, binding, and aggregation code."""

import asyncio
import os
from contextlib import ExitStack
from copy import deepcopy
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from core.saved_plan import PreparedPlan, execute_prepared_plan, prepare_saved_plan, PlanPersistenceError
from parser.models import RunResult, StepExecutionResult
from parser.test_plan import TestPlan
from core.job_control import execution_job


TARGET = "http://127.0.0.1:5173/"
ID = "00000000-0000-0000-0000-000000000001"
RUN = "00000000-0000-0000-0000-000000000002"


def definition(*, reruns=1, configuration=None, name="{{project_name}}", cleanup=True):
    plan = TestPlan.model_validate({"schema_version": 2,
        "setup": [{"action": "click", "target": "Open"}],
        "steps": [{"action": "type", "target": "Project Name", "value": name},
                  {"action": "check_visible", "target": name}],
        "cleanup": [{"action": "click", "target": "Delete " + name}] if cleanup else []})
    snapshot = {"id": ID, "name": "Project", "instruction": "Create project", "revision": 1,
                "variant": "original", "reruns": reruns, "configuration": configuration or {},
                "plan": plan.model_dump()}
    return PreparedPlan(ID, 1, snapshot, plan)


def outcome(status="passed"):
    return {"status": status, "steps": [], "phases": {"setup": {"status": "passed"},
            "test": {"status": status}, "cleanup": {"status": "passed"}}, "duration_ms": 2}


class LifecycleTests(IsolatedAsyncioTestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ, {"QA_HEADLESS": "true", "QA_SLOW_MO": "0",
                                                   "ENABLE_RUN_SCREENSHOT_CAPTURE": "false"}))
        self.page = SimpleNamespace(url=TARGET)
        self.launch = stack.enter_context(patch("core.saved_plan.launch_browser", new_callable=AsyncMock,
                                               side_effect=lambda **kwargs: SimpleNamespace(page=self.page)))
        self.navigate = stack.enter_context(patch("core.saved_plan.navigate_to", new_callable=AsyncMock, return_value=True))
        self.close = stack.enter_context(patch("core.saved_plan.close_browser", new_callable=AsyncMock))
        self.execute = stack.enter_context(patch("core.saved_plan.execute_plan", new_callable=AsyncMock,
                                                side_effect=lambda *args, **kwargs: outcome()))
        self.save = stack.enter_context(patch("core.saved_plan.save_run", new_callable=AsyncMock, return_value={"id": RUN}))

    async def test_custom_name_is_bound_in_test_and_cleanup_without_mutating_snapshot(self):
        prepared = definition(configuration={"variables": {"project_name": "Rudra"}})
        original = deepcopy(prepared.snapshot)
        report = await execute_prepared_plan(prepared, TARGET)
        bound = self.execute.await_args.args[1]
        self.assertEqual(bound.steps[0].value, "Rudra")
        self.assertEqual(bound.cleanup[0].target, "Delete Rudra")
        self.assertEqual(report["execution_bindings"], {"project_name": "Rudra"})
        self.assertEqual(prepared.snapshot, original)
        self.assertEqual(report["definition_snapshot"], original)

    async def test_background_job_link_is_saved_without_a_lease_token_or_browser_state(self):
        token = execution_job.set({"id": "job-reference", "unit": 1})
        try:
            report = await execute_prepared_plan(definition(name="Rudra"), TARGET)
        finally:
            execution_job.reset(token)
        self.assertEqual(report["background_job"], {"id": "job-reference", "unit": 1})
        self.assertEqual(self.save.await_args.args[0]["result"]["background_job"], report["background_job"])

    async def test_generated_fixture_is_unique_per_repeat_and_shared_with_its_cleanup(self):
        prepared = definition(reruns=3, name="{{fixture_name}}")
        report = await execute_prepared_plan(prepared, TARGET)
        names = [run["execution_bindings"]["fixture_name"] for run in report["runs"]]
        self.assertEqual(len(set(names)), 3)
        self.assertTrue(all(name.startswith("QA-Agent-") for name in names))
        for call, name in zip(self.execute.await_args_list, names):
            self.assertEqual(call.args[1].steps[0].value, name)
            self.assertEqual(call.args[1].cleanup[0].target, "Delete " + name)
        self.assertEqual(report["run_count"], 3)
        self.assertEqual(self.save.await_args.args[0]["runCount"], 3)
        self.assertEqual(self.save.await_count, 1)

    async def test_mixed_repeat_results_are_flaky_not_a_clean_pass(self):
        self.execute.side_effect = [outcome("passed"), outcome("failed"), outcome("passed")]
        report = await execute_prepared_plan(definition(reruns=3, name="Rudra"), TARGET)
        self.assertEqual(report["status"], "flaky")
        self.assertTrue(report["flaky"])
        self.assertEqual([run["status"] for run in report["runs"]], ["passed", "failed", "passed"])
        self.assertEqual(self.launch.await_count, 3)
        self.assertEqual(self.close.await_count, 3)
        self.assertEqual(self.save.await_args.args[0]["status"], "flaky")

    async def test_all_failed_repeat_results_stay_failed(self):
        self.execute.side_effect = [outcome("failed"), outcome("failed")]
        report = await execute_prepared_plan(definition(reruns=2, name="Rudra"), TARGET)
        self.assertEqual(report["status"], "failed")
        self.assertFalse(report["flaky"])

    async def test_unknown_variables_fail_before_browser_launch(self):
        with self.assertRaises(ValueError):
            await execute_prepared_plan(definition(), TARGET)
        self.launch.assert_not_awaited()
        self.save.assert_not_awaited()

    async def test_generated_binding_length_is_validated_before_browser_launch(self):
        prepared = definition(name="x" * 1984 + "{{fixture_name}}", cleanup=False)
        with patch("core.saved_plan.get_test_by_id", new_callable=AsyncMock, return_value={"id": ID}), \
             patch("core.saved_plan.list_test_revisions", new_callable=AsyncMock,
                   return_value=[{"revision": 1, "snapshot": prepared.snapshot}]), self.assertRaises(ValueError):
            await prepare_saved_plan(ID, 1)
        self.launch.assert_not_awaited()

    async def test_nested_placeholders_are_not_interpreted_as_extra_variables(self):
        with self.assertRaises(ValueError):
            await execute_prepared_plan(definition(configuration={"variables": {"project_name": "{{other}}", "other": "Rudra"}}), TARGET)
        self.launch.assert_not_awaited()

    async def test_demo_variant_does_not_apply_to_external_sites(self):
        prepared = definition(name="Rudra")
        prepared.snapshot["variant"] = "changed"
        with self.assertRaises(ValueError):
            await execute_prepared_plan(prepared, "https://authorized-staging.example/")
        self.launch.assert_not_awaited()

    async def test_saved_session_is_not_silently_ignored(self):
        with self.assertRaises(ValueError):
            await execute_prepared_plan(definition(name="Rudra", configuration={"use_saved_session": True}), TARGET)
        self.launch.assert_not_awaited()

    async def test_authenticated_repeats_reload_state_without_persisting_it_in_history(self):
        secret = {"cookies": [], "origins": [{"origin": TARGET.rstrip("/"),
            "localStorage": [{"name": "auth", "value": "private-session-secret"}]}]}
        with patch("core.saved_plan.load_session", new_callable=AsyncMock, return_value=secret) as load:
            report = await execute_prepared_plan(definition(name="Rudra", reruns=2,
                configuration={"use_saved_session": True}), TARGET)
        self.assertEqual(load.await_count, 3)
        self.assertEqual(self.launch.await_args.kwargs["storage_state"], secret)
        self.assertEqual(self.launch.await_args.kwargs["allowed_origin"], TARGET.rstrip("/"))
        self.assertTrue(self.navigate.await_args.kwargs["private"])
        self.assertNotIn("private-session-secret", str(report))
        self.assertNotIn("private-session-secret", str(self.save.await_args))

    async def test_saved_target_can_select_a_path_but_cannot_change_approved_origin(self):
        report = await execute_prepared_plan(definition(name="Rudra", configuration={"target_url": TARGET + "projects"}), TARGET)
        self.assertEqual(report["target_url"], TARGET + "projects")
        self.assertEqual(self.navigate.await_args.args[1], TARGET + "projects")
        count = self.launch.await_count
        with self.assertRaises(ValueError):
            await execute_prepared_plan(definition(name="Rudra", configuration={"target_url": "https://unapproved.example/"}), TARGET)
        self.assertEqual(self.launch.await_count, count)

    async def test_visible_browser_and_slow_motion_are_operator_settings(self):
        with patch.dict(os.environ, {"QA_HEADLESS": "false", "QA_SLOW_MO": "150"}):
            await execute_prepared_plan(definition(name="Rudra"), TARGET)
        self.launch.assert_awaited_once_with(headless=False, slow_mo=150)

    async def test_invalid_environment_and_repeat_count_fail_before_browser_launch(self):
        for environment in ({"QA_HEADLESS": "sometimes"}, {"QA_SLOW_MO": "-1"}, {"QA_SLOW_MO": "2001"}):
            with self.subTest(environment=environment), patch.dict(os.environ, environment), self.assertRaises(ValueError):
                await execute_prepared_plan(definition(name="Rudra"), TARGET)
        for count in (0, 6, True, "2"):
            with self.subTest(count=count), self.assertRaises(ValueError):
                await execute_prepared_plan(definition(name="Rudra", reruns=count), TARGET)
        self.launch.assert_not_awaited()

    async def test_optional_cleanup_does_not_block_execution_or_claim_record_removed(self):
        self.execute.side_effect = lambda *args, **kwargs: {
            **outcome(), "phases": {"test": {"status": "passed"}, "cleanup": {"status": "not_configured"}}}
        report = await execute_prepared_plan(definition(name="{{fixture_name}}", cleanup=False), TARGET)
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["fixtures"][0]["cleanup_status"], "not_configured")
        self.assertEqual(report["fixtures"][0]["creation_status"], "not_verified")

    async def test_storage_failure_does_not_repeat_any_browser_action(self):
        self.save.side_effect = RuntimeError("private database error")
        with self.assertRaises(PlanPersistenceError):
            await execute_prepared_plan(definition(name="Rudra", reruns=2), TARGET)
        self.assertEqual(self.execute.await_count, 2)
        self.assertEqual(self.save.await_count, 1)

    async def test_cancellation_closes_browser_and_does_not_start_next_repeat(self):
        self.execute.side_effect = asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await execute_prepared_plan(definition(name="Rudra", reruns=3), TARGET)
        self.assertEqual(self.launch.await_count, 1)
        self.close.assert_awaited_once()
        self.save.assert_not_awaited()

    async def test_preparation_accepts_repeat_and_known_variables_without_binding_a_fixture_early(self):
        prepared = definition(name="{{fixture_name}}", reruns=2)
        with patch("core.saved_plan.get_test_by_id", new_callable=AsyncMock, return_value={"id": ID}), \
             patch("core.saved_plan.list_test_revisions", new_callable=AsyncMock,
                   return_value=[{"revision": 1, "snapshot": prepared.snapshot}]):
            result = await prepare_saved_plan(ID, 1)
        self.assertEqual(result.plan.steps[0].value, "{{fixture_name}}")
        self.assertEqual(result.snapshot["reruns"], 2)


class PhaseDiagnosticsTests(IsolatedAsyncioTestCase):
    async def test_failure_screenshot_is_taken_before_cleanup_changes_the_page(self):
        from core.saved_plan import execute_plan
        events = []
        plan = TestPlan(schema_version=1, steps=[{"action": "click", "target": "Save"}],
                        cleanup=[{"action": "click", "target": "Remove"}])

        async def run(page, steps):
            cleanup = steps[0].target == "Remove"
            events.append("cleanup" if cleanup else "main")
            status = "passed" if cleanup else "failed"
            step = StepExecutionResult(1, "click", steps[0].target, None, status, 1, error=None if cleanup else "Failed")
            return RunResult(status, 1, int(cleanup), int(not cleanup), 1, [step]), None

        async def capture(*args):
            events.append("capture")
            return "/private/failure.png"

        with patch.dict(os.environ, {"ENABLE_RUN_SCREENSHOT_CAPTURE": "true", "RUN_SCREENSHOT_ROOT": "/private"}), \
             patch("core.saved_plan.run_steps", side_effect=run), \
             patch("core.saved_plan.capture_screenshot", side_effect=capture):
            report = await execute_plan(SimpleNamespace(url=TARGET), plan, expected_origin=("http", "127.0.0.1", 5173))
        self.assertEqual(events, ["main", "capture", "cleanup"])
        self.assertEqual(report["failure_evidence"][0]["phase"], "test")
        self.assertEqual(report["screenshotCapture"]["timing"], "at_failed_step_before_cleanup")

    async def test_primary_failure_and_cleanup_failure_are_reported_separately(self):
        from core.saved_plan import execute_plan
        plan = TestPlan(schema_version=1, steps=[{"action": "click", "target": "Save"}],
                        cleanup=[{"action": "click", "target": "Remove"}])
        failed = StepExecutionResult(1, "click", "Save", None, "failed", 1, error="Primary assertion failed")
        cleanup = StepExecutionResult(1, "click", "Remove", None, "failed", 1, error="Cleanup failed")
        results = [(RunResult("failed", 1, 0, 1, 1, [failed]), None),
                   (RunResult("failed", 1, 0, 1, 1, [cleanup]), None)]
        with patch("core.saved_plan.run_steps", new_callable=AsyncMock, side_effect=results):
            report = await execute_plan(object(), plan)
        self.assertEqual(report["test_status"], "failed")
        self.assertEqual(report["cleanup_error"], "Cleanup failed")
        self.assertEqual(report["steps"][0]["error"], "Primary assertion failed")
