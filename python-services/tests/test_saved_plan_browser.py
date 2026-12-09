"""Real Chromium against an ephemeral, loopback-only synthetic fixture."""

import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import AsyncMock, patch

from core.browser import close_browser, launch_browser, navigate_to
from core.saved_plan import execute_plan, _origin, PreparedPlan
from core.saved_suite import execute_selected_suite
from parser.test_plan import TestPlan


HTML = b'''<!doctype html><html><body><h1>Plan fixture</h1>
<label for="name">Name</label><input id="name">
<button onclick="document.getElementById('record').textContent=document.getElementById('name').value;localStorage.setItem('suite-marker','written')">Save</button>
<button onclick="document.getElementById('record').textContent='Cleared'">Reset</button>
<h2 id="record">Empty</h2>
<script>if(localStorage.getItem('suite-marker'))document.getElementById('record').textContent='Reused storage';</script>
</body></html>'''


class FixtureHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(HTML)

    def log_message(self, *args):
        pass


@unittest.skipUnless(os.getenv("RUN_PLAN_BROWSER_TESTS") == "1", "Opt-in local Chromium fixture")
class PlanBrowserTests(unittest.IsolatedAsyncioTestCase):
    async def test_opt_in_artifacts_capture_real_trace_and_success_viewport(self):
        import tempfile
        from types import SimpleNamespace
        from core.saved_plan import _execute_iteration
        from core.run_artifacts import read_artifact
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'ENABLE_RUN_ARTIFACTS': 'true', 'RUN_ARTIFACT_ROOT': directory}):
            plan = TestPlan.model_validate({'schema_version': 2, 'steps': [{'action': 'check_visible', 'target': 'Plan fixture'}]})
            report = await _execute_iteration(plan, SimpleNamespace(expected_origin=_origin(self.url), target_url=self.url, headless=True, slow_mo=0))
            self.assertEqual(report['status'], 'passed')
            self.assertTrue(read_artifact(report['artifacts']['trace'], directory).startswith(b'PK'))
            self.assertTrue(read_artifact(report['artifacts']['final'], directory).startswith(b'\x89PNG'))
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    async def asyncSetUp(self):
        self.session = await launch_browser()
        self.addAsyncCleanup(close_browser, self.session)
        self.assertTrue(await navigate_to(self.session.page, self.url))

    async def test_setup_test_and_cleanup_execute_real_controls(self):
        plan = TestPlan.model_validate({"schema_version": 1,
            "setup": [{"action": "type", "target": "Name", "value": "Created record"}],
            "steps": [{"action": "click", "target": "Save"}, {"action": "check_visible", "target": "Created record"}],
            "cleanup": [{"action": "click", "target": "Reset"}, {"action": "check_visible", "target": "Cleared"}]})
        result = await execute_plan(self.session.page, plan, expected_origin=_origin(self.url))
        self.assertEqual(result["status"], "passed")
        self.assertEqual(len(result["steps"]), 5)
        self.assertEqual(await self.session.page.locator("#record").text_content(), "Cleared")

    async def test_repeats_bind_unique_fixtures_and_use_fresh_storage_per_iteration(self):
        from core.saved_plan import execute_prepared_plan
        plan = TestPlan.model_validate({"schema_version": 2,
            "setup": [{"action": "check_visible", "target": "Empty"},
                      {"action": "type", "target": "Name", "value": "{{fixture_name}}"}],
            "steps": [{"action": "click", "target": "Save"},
                      {"action": "check_visible", "target": "{{fixture_name}}"}],
            "cleanup": [{"action": "click", "target": "Reset"}, {"action": "check_visible", "target": "Cleared"}]})
        prepared = PreparedPlan("00000000-0000-0000-0000-000000000001", 1,
            {"instruction": "Repeated disposable workflow", "reruns": 2, "plan": plan.model_dump()}, plan)
        with patch("core.saved_plan.save_run", new_callable=AsyncMock,
                   return_value={"id": "00000000-0000-0000-0000-000000000002"}) as save:
            result = await execute_prepared_plan(prepared, self.url)
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["run_count"], 2)
        self.assertNotEqual(result["runs"][0]["execution_bindings"]["fixture_name"],
                            result["runs"][1]["execution_bindings"]["fixture_name"])
        self.assertTrue(all(run["phases"]["cleanup"]["status"] == "passed" for run in result["runs"]))
        save.assert_awaited_once()

    async def test_literal_custom_name_runs_without_a_fixture_placeholder(self):
        from core.saved_plan import execute_prepared_plan
        plan = TestPlan.model_validate({"schema_version": 2,
            "steps": [{"action": "type", "target": "Name", "value": "{{project_name}}"},
                      {"action": "click", "target": "Save"}, {"action": "check_visible", "target": "Rudra"}]})
        prepared = PreparedPlan("00000000-0000-0000-0000-000000000001", 1,
            {"instruction": "Custom name", "configuration": {"variables": {"project_name": "Rudra"}},
             "plan": plan.model_dump()}, plan)
        with patch("core.saved_plan.save_run", new_callable=AsyncMock,
                   return_value={"id": "00000000-0000-0000-0000-000000000002"}):
            result = await execute_prepared_plan(prepared, self.url)
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["execution_bindings"], {"project_name": "Rudra"})
        self.assertEqual(result["cleanup_status"], "not_configured")
        self.assertNotIn("fixtures", result)

    async def test_primary_screenshot_observes_failure_state_before_cleanup(self):
        import tempfile
        from pathlib import Path
        from api.dashboard_dto import _result
        snapshots = []
        original_screenshot = self.session.page.screenshot

        async def screenshot(**kwargs):
            snapshots.append(await self.session.page.locator("#record").text_content())
            return await original_screenshot(**kwargs)

        plan = TestPlan.model_validate({"schema_version": 2,
            "steps": [{"action": "type", "target": "Name", "value": "Record before failure"},
                      {"action": "click", "target": "Save"},
                      {"action": "check_value", "target": "Name", "value": "Different value"}],
            "cleanup": [{"action": "click", "target": "Reset"}]})
        with tempfile.TemporaryDirectory() as directory, \
             patch.dict(os.environ, {"ENABLE_RUN_SCREENSHOT_CAPTURE": "true", "RUN_SCREENSHOT_ROOT": directory}), \
             patch.object(self.session.page, "screenshot", side_effect=screenshot):
            result = await execute_plan(self.session.page, plan, expected_origin=_origin(self.url))
            self.assertEqual(snapshots, ["Record before failure"])
            self.assertTrue(Path(result["screenshot_path"]).is_file())
            self.assertNotIn(directory, str(_result(result)))
        self.assertEqual(result["test_status"], "failed")
        self.assertEqual(result["cleanup_status"], "passed")
        self.assertEqual(await self.session.page.locator("#record").text_content(), "Cleared")

    async def test_failed_setup_does_not_submit_and_cleanup_still_runs(self):
        plan = TestPlan.model_validate({"schema_version": 1,
            "setup": [{"action": "type", "target": "Missing field", "value": "No write"}],
            "steps": [{"action": "click", "target": "Save"}],
            "cleanup": [{"action": "click", "target": "Reset"}]})
        result = await execute_plan(self.session.page, plan, expected_origin=_origin(self.url))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["phases"]["test"]["status"], "skipped")
        self.assertEqual(await self.session.page.locator("#record").text_content(), "Cleared")

    async def test_cleanup_failure_is_reported_after_main_assertion_passes(self):
        plan = TestPlan.model_validate({"schema_version": 1,
            "steps": [{"action": "check_visible", "target": "Plan fixture"}],
            "cleanup": [{"action": "goto", "target": "Missing heading"}]})
        result = await execute_plan(self.session.page, plan, expected_origin=_origin(self.url))
        self.assertEqual(result["phases"]["test"]["status"], "passed")
        self.assertEqual(result["phases"]["cleanup"]["status"], "failed")
        self.assertEqual(result["status"], "failed")

    async def test_selected_suite_uses_fresh_browser_storage_for_each_case(self):
        first = TestPlan.model_validate({"schema_version": 1,
            "setup": [{"action": "type", "target": "Name", "value": "Suite record"}],
            "steps": [{"action": "click", "target": "Save"}, {"action": "check_visible", "target": "Suite record"}]})
        second = TestPlan.model_validate({"schema_version": 1, "steps": [{"action": "check_visible", "target": "Empty"}]})
        one, two = "00000000-0000-0000-0000-000000000001", "00000000-0000-0000-0000-000000000002"
        definitions = [PreparedPlan(one, 1, {"name": "First", "instruction": "First", "plan": first.model_dump()}, first),
                       PreparedPlan(two, 1, {"name": "Second", "instruction": "Second", "plan": second.model_dump()}, second)]
        with patch("core.saved_suite.prepare_saved_plan", new_callable=AsyncMock, side_effect=definitions), \
             patch("core.saved_plan.save_run", new_callable=AsyncMock, side_effect=[{"id": "run-one"}, {"id": "run-two"}]) as save:
            report = await execute_selected_suite([{"test_id": one, "revision": 1}, {"test_id": two, "revision": 1}], self.url)
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["counts"]["completed"], 2)
        self.assertEqual(save.await_count, 2)

    async def test_instruction_preview_observes_real_controls_without_executing_draft(self):
        from api.instruction_preview import preview_instruction
        from core.ai_service import AiResult
        from types import SimpleNamespace
        steps = [{"action": "type", "target": "Name", "value": "Must not be entered"},
                 {"action": "click", "target": "Save"}]
        with patch.dict(os.environ, {"TARGET_APP_URL": self.url}), \
             patch("core.browser.launch_browser", new_callable=AsyncMock, return_value=self.session), \
             patch("core.browser.close_browser", new_callable=AsyncMock) as close, \
             patch("parser.workflow.get_ai_service", return_value=SimpleNamespace(generate=AsyncMock(
                   return_value=AiResult(value={"plan": {"schema_version": 2, "steps": steps}, "questions": []}, metadata={})))) as service:
            result = await preview_instruction("Enter a name and save")
        self.assertEqual(result["status"], "draft")
        self.assertEqual(await self.session.page.get_by_label("Name").input_value(), "")
        self.assertEqual(await self.session.page.locator("#record").text_content(), "Empty")
        self.assertIsNone(await self.session.page.evaluate("localStorage.getItem('suite-marker')"))
        self.assertIn("Save", [node["name"] for node in service.return_value.generate.await_args.args[1]["page"]["controls"]])
        close.assert_awaited_once_with(self.session)

    async def test_failed_saved_plan_captures_readable_viewport_evidence(self):
        import tempfile
        from pathlib import Path
        from api.dashboard_dto import _result
        from api.run_screenshots import read_screenshot
        from core.saved_plan import execute_prepared_plan
        plan = TestPlan(schema_version=1, steps=[{"action": "goto", "target": "Missing heading"}])
        definition = PreparedPlan("00000000-0000-0000-0000-000000000001", 1,
                                  {"instruction": "Check missing heading", "plan": plan.model_dump()}, plan)
        with tempfile.TemporaryDirectory() as directory, \
             patch.dict(os.environ, {"ENABLE_RUN_SCREENSHOT_CAPTURE": "true", "RUN_SCREENSHOT_ROOT": directory}), \
             patch("core.saved_plan.save_run", new_callable=AsyncMock,
                   return_value={"id": "00000000-0000-0000-0000-000000000002"}) as save:
            result = await execute_prepared_plan(definition, self.url)
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["screenshotCapture"]["status"], "captured")
            path = save.await_args.args[0]["screenshotPath"]
            content = read_screenshot(path, directory)
            self.assertTrue(content.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(len(list(Path(directory).glob("*.png"))), 1)
            mapped = _result(result)
            self.assertEqual(mapped["screenshotCapture"]["status"], "captured")
            self.assertNotIn("screenshot_path", mapped)
            self.assertEqual(mapped["artifactAvailability"], "not_exposed")
