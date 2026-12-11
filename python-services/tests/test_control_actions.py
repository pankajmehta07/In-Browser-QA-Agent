"""Versioned control contracts and real, loopback-only browser interactions."""

import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from pydantic import ValidationError

from core.browser import close_browser, launch_browser, navigate_to
from core.saved_plan import execute_plan, _origin
from parser.test_plan import TestPlan


class ControlPlanContractTests(unittest.TestCase):
    def test_version_two_accepts_control_and_page_actions(self):
        steps = [
            {"action": "select", "target": "Owner", "value": "Alice"},
            {"action": "set_range", "target": "Progress", "value": "20"},
            {"action": "type", "target": "Due date", "value": "2026-11-13"},
            {"action": "clear", "target": "Name"},
            {"action": "check", "target": "Enabled"},
            {"action": "uncheck", "target": "Enabled"},
            {"action": "press", "target": "Name", "value": "Tab"},
            {"action": "press_escape"},
            {"action": "double_click", "target": "Open"},
            {"action": "hover", "target": "Help"},
            {"action": "wait_for", "target": "Ready"},
            {"action": "confirm_click", "target": "Delete", "value": "Delete record?"},
            {"action": "navigate", "target": "http://127.0.0.1:5173/projects"},
            {"action": "check_url", "value": "/projects"},
            {"action": "check_page_title", "value": "Projects"},
            *[{"action": action, "target": "Name"} for action in (
                "check_visible", "check_hidden", "check_enabled", "check_disabled",
                "check_checked", "check_unchecked", "check_valid", "check_invalid")],
            *[{"action": action, "target": "Name", "value": ""} for action in (
                "check_text", "check_value", "check_contains")],
        ]
        try:
            plan = TestPlan.model_validate({"schema_version": 2, "steps": steps})
        except ValidationError as exc:
            self.fail(f"The version-two control contract is missing: {exc}")
        self.assertEqual([step.action for step in plan.steps], [step["action"] for step in steps])

    def test_version_one_does_not_silently_accept_new_actions(self):
        with self.assertRaises(ValidationError):
            TestPlan.model_validate({"schema_version": 1, "steps": [
                {"action": "navigate", "target": "http://127.0.0.1:5173/"}]})

    def test_invalid_control_steps_are_rejected_before_execution(self):
        for step in (
            {"action": "select", "target": "Owner"},
            {"action": "set_range", "target": "Progress", "value": "NaN"},
            {"action": "navigate", "target": "javascript:alert(1)"},
            {"action": "check_url"}, {"action": "click"},
            {"action": "type", "target": "Name", "value": 123},
            {"action": "execute_js", "target": "body"},
        ):
            with self.subTest(step=step), self.assertRaises(ValidationError):
                TestPlan.model_validate({"schema_version": 2, "steps": [step]})


HTML = b'''<!doctype html><html><head><title>Control fixture</title></head><body>
<h1>Login</h1>
<label for="name">Name</label><input id="name" required>
<label for="due">Due date</label><input id="due" type="date">
<label for="owner">Owner</label><select id="owner"><option value="alice">Alice</option><option disabled>Unavailable</option><option value="bob">Bob</option></select>
<label for="range">Progress</label><input id="range" type="range" min="0" max="100" step="5" value="0" oninput="document.getElementById('range-output').textContent=this.value">
<output id="range-output" aria-label="Range output">0</output>
<label><input type="checkbox" id="enabled">Enabled</label>
<label>Locked<input disabled></label>
<label>Read only<input readonly value="Keep me"></label>
<div contenteditable="true" aria-label="Notes"></div>
<span aria-label="Message">Ready to test</span><span hidden aria-label="Hidden">Secret</span>
<label>Ambiguous<input></label><label>Ambiguous<input></label>
<button onclick="document.getElementById('form').showModal()">Open form</button>
<dialog id="form"><h2>Create record</h2><label>Owner<select><option>Alice</option><option>Bob</option></select></label><button onclick="document.getElementById('form').close()">Close form</button></dialog>
<button ondblclick="document.getElementById('result').textContent='Double clicked'">Double</button>
<button onmouseover="document.getElementById('result').textContent='Hovered'">Help</button>
<button onclick="if(confirm('Delete disposable record?'))document.getElementById('result').textContent='Deleted'">Delete fixture</button>
<a href="/projects">Projects</a><p id="result" aria-label="Result">Unchanged</p>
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
class ControlBrowserTests(unittest.IsolatedAsyncioTestCase):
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
        await navigate_to(self.session.page, self.url)

    async def test_version_one_heading_check_never_clicks_same_named_button(self):
        plan = TestPlan.model_validate({"schema_version": 1, "steps": [
            {"action": "goto", "target": "Open form"}]})
        result = await execute_plan(self.session.page, plan, expected_origin=_origin(self.url))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(await self.session.page.get_by_role("dialog").count(), 0)

    async def test_click_uses_named_button_instead_of_same_named_heading(self):
        await self.session.page.set_content('''<h1>Login</h1><button onclick="document.getElementById('result').textContent='Clicked'">Login</button><output id="result" aria-label="Result">Unchanged</output>''')
        result = await self.run_plan([{'action': 'click', 'target': 'Login'}, {'action': 'check_text', 'target': 'Result', 'value': 'Clicked'}])
        self.assertEqual(result['status'], 'passed')

    async def test_click_rejects_multiple_named_interactive_controls(self):
        for controls in ('<button>Login</button><button>Login</button>', '<button>Login</button><a href="/projects">Login</a>'):
            with self.subTest(controls=controls):
                await self.session.page.set_content('<h1>Login</h1>' + controls)
                result = await self.run_plan([{'action': 'click', 'target': 'Login'}])
                self.assertEqual(result['status'], 'failed')
                self.assertIn('multiple controls', result['steps'][0]['error'])

    async def test_click_cannot_fall_back_past_a_disabled_named_button(self):
        await self.session.page.set_content('<h1>Login</h1><button disabled>Login</button>')
        result = await self.run_plan([{'action': 'click', 'target': 'Login'}])
        self.assertEqual(result['status'], 'failed')
        self.assertIn('disabled', result['steps'][0]['error'])

    async def run_plan(self, steps, *, version=2):
        plan = TestPlan.model_validate({"schema_version": version, "steps": steps})
        return await execute_plan(self.session.page, plan, expected_origin=_origin(self.url))

    async def test_dropdown_date_range_checkbox_and_validation_actions(self):
        result = await self.run_plan([
            {"action": "check_invalid", "target": "Name"},
            {"action": "type", "target": "Name", "value": "Rudra"},
            {"action": "check_valid", "target": "Name"},
            {"action": "check_value", "target": "Name", "value": "Rudra"},
            {"action": "select", "target": "Owner", "value": "Bob"},
            {"action": "check_value", "target": "Owner", "value": "bob"},
            {"action": "type", "target": "Due date", "value": "2026-11-13"},
            {"action": "check_value", "target": "Due date", "value": "2026-11-13"},
            {"action": "set_range", "target": "Progress", "value": "20"},
            {"action": "check_text", "target": "Range output", "value": "20"},
            {"action": "check", "target": "Enabled"},
            {"action": "check_checked", "target": "Enabled"},
            {"action": "uncheck", "target": "Enabled"},
            {"action": "check_unchecked", "target": "Enabled"},
            {"action": "check_disabled", "target": "Locked"},
            {"action": "check_enabled", "target": "Name"},
            {"action": "clear", "target": "Name"},
            {"action": "check_value", "target": "Name", "value": ""},
        ])
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(await self.session.page.get_by_label("Owner", exact=True).input_value(), "bob")

    async def test_wrong_control_type_and_invalid_options_report_available_choices(self):
        result = await self.run_plan([{"action": "type", "target": "Owner", "value": "Test Owner"}])
        self.assertEqual(result["status"], "failed")
        self.assertIn("select", result["steps"][0]["error"].lower())
        self.assertIn("Alice", result["steps"][0]["error"])
        result = await self.run_plan([{"action": "select", "target": "Owner", "value": "Not an owner"}])
        self.assertEqual(result["status"], "failed")
        self.assertIn("Bob", result["steps"][0]["error"])
        self.assertEqual(await self.session.page.get_by_label("Owner", exact=True).input_value(), "alice")

    async def test_ambiguous_disabled_and_off_step_controls_are_not_modified(self):
        for step in ({"action": "type", "target": "Ambiguous", "value": "wrong"},
                     {"action": "type", "target": "Locked", "value": "wrong"},
                     {"action": "set_range", "target": "Progress", "value": "23"},
                     {"action": "set_range", "target": "Progress", "value": "105"}):
            with self.subTest(step=step):
                result = await self.run_plan([step])
                self.assertEqual(result["status"], "failed")
                self.assertTrue(result["steps"][0]["error"])
        self.assertEqual(await self.session.page.get_by_label("Progress").input_value(), "0")
        self.assertEqual(await self.session.page.get_by_label("Ambiguous").evaluate_all(
            "els => els.map(el => el.value)"), ["", ""])

    async def test_active_dialog_scopes_duplicate_control_names(self):
        result = await self.run_plan([
            {"action": "click", "target": "Open form"},
            {"action": "select", "target": "Owner", "value": "Bob"},
            {"action": "check_value", "target": "Owner", "value": "Bob"},
            {"action": "click", "target": "Close form"},
        ])
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(await self.session.page.locator("#owner").input_value(), "alice")

    async def test_keyboard_hover_double_click_contenteditable_and_text_checks(self):
        result = await self.run_plan([
            {"action": "type", "target": "Notes", "value": "QA notes"},
            {"action": "check_text", "target": "Notes", "value": "QA notes"},
            {"action": "press", "target": "Name", "value": "Tab"},
            {"action": "press_escape"},
            {"action": "hover", "target": "Help"},
            {"action": "check_text", "target": "Result", "value": "Hovered"},
            {"action": "double_click", "target": "Double"},
            {"action": "check_contains", "target": "Result", "value": "clicked"},
            {"action": "wait_for", "target": "Message"},
            {"action": "check_hidden", "target": "Hidden"},
        ])
        self.assertEqual(result["status"], "passed", result)

    async def test_confirm_click_requires_the_exact_confirmation_message(self):
        wrong = await self.run_plan([{"action": "confirm_click", "target": "Delete fixture", "value": "Wrong record"}])
        self.assertEqual(wrong["status"], "failed")
        self.assertEqual(await self.session.page.locator("#result").text_content(), "Unchanged")
        right = await self.run_plan([{"action": "confirm_click", "target": "Delete fixture", "value": "Delete disposable record?"}])
        self.assertEqual(right["status"], "passed", right)
        self.assertEqual(await self.session.page.locator("#result").text_content(), "Deleted")

    async def test_unapproved_confirmation_is_dismissed_and_reported(self):
        result = await self.run_plan([{"action": "click", "target": "Delete fixture"}])
        self.assertEqual(result["status"], "failed")
        self.assertIn("confirm_click", result["steps"][0]["error"])
        self.assertEqual(await self.session.page.locator("#result").text_content(), "Unchanged")

    async def test_decimal_range_value_uses_its_canonical_browser_value(self):
        result = await self.run_plan([{"action": "set_range", "target": "Progress", "value": "20.0"}])
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(await self.session.page.get_by_label("Progress").input_value(), "20")

    async def test_readonly_field_is_rejected_without_changing_its_value(self):
        result = await self.run_plan([{"action": "type", "target": "Read only", "value": "Changed"}])
        self.assertEqual(result["status"], "failed")
        self.assertIn("read-only", result["steps"][0]["error"])
        self.assertEqual(await self.session.page.get_by_label("Read only").input_value(), "Keep me")

    async def test_navigation_is_explicit_and_same_origin(self):
        result = await self.run_plan([{"action": "navigate", "target": self.url + "projects"},
                                      {"action": "check_url", "value": "/projects"},
                                      {"action": "check_page_title", "value": "Control fixture"}])
        self.assertEqual(result["status"], "passed", result)
        before = self.session.page.url
        result = await self.run_plan([{"action": "navigate", "target": "http://127.0.0.1:1/"}])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(self.session.page.url, before)

    async def test_version_one_goto_remains_a_heading_assertion(self):
        result = await self.run_plan([{"action": "goto", "target": "Login"}], version=1)
        self.assertEqual(result["status"], "passed")
        self.assertEqual(self.session.page.url, self.url)
