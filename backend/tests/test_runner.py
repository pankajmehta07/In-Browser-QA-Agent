from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from contextlib import asynccontextmanager
from types import SimpleNamespace
import os

import pytest

from backend.browser_runner import run_structured_test
from backend.instructions import parse_instruction


@pytest.mark.skipif(os.getenv("QA_HEADED_TEST") != "1", reason="opens a visible browser window")
@pytest.mark.asyncio
async def test_runner_opens_a_visible_browser_by_default(demo_page, monkeypatch):
    from backend import browser_runner
    original = browser_runner.async_playwright
    launches = []
    @asynccontextmanager
    async def observed_playwright():
        async with original() as playwright:
            async def launch(**options):
                launches.append(options)
                return await playwright.chromium.launch(**options)
            yield SimpleNamespace(chromium=SimpleNamespace(launch=launch))
    monkeypatch.delenv("QA_HEADLESS", raising=False)
    monkeypatch.setenv("QA_SLOW_MO", "100")
    monkeypatch.setattr(browser_runner, "async_playwright", observed_playwright)
    result = await run_structured_test([{"action": "click", "target": "Login"},
        {"action": "check_visible", "target": "Dashboard"}], target_url=demo_page)
    assert result["status"] == "passed", result.get("errorMessage")
    assert launches[0]["headless"] is False and launches[0]["slow_mo"] == 100


@pytest.fixture
def demo_page():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = b'''<!doctype html><title>Demo</title>
                <label>Email <input id="email"></label>
                <label>Password <input id="password" type="password"></label>
                <label>Due date <input id="due-date" type="date"></label>
                <select aria-label="Filter tasks by project"><option>All projects</option></select>
                <p id="temporary">Temporary record</p>
                <button onclick="if(confirm('Delete Temporary record?')) document.querySelector('#temporary').remove()">Delete temporary record</button>
                <button id="login" onclick="document.querySelector('#dashboard').hidden=false">Login</button>
                <h1 id="dashboard" hidden>Dashboard</h1>
                <button onclick="document.querySelector('#projects').hidden=false">Projects</button>
                <section id="projects" hidden>
                  <button onclick="document.querySelector('#form').hidden=false">Create Project</button>
                  <form id="form" hidden onsubmit="event.preventDefault();document.querySelector('#result').textContent=document.querySelector('#project-name').value">
                    <label>Project Name <input id="project-name"></label>
                    <button type="submit">Create Project</button>
                  </form>
                  <p id="result"></p>
                </section>'''
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}/"
    server.shutdown()
    server.server_close()
    thread.join()


@pytest.mark.asyncio
async def test_python_playwright_runs_login_and_project_workflow(demo_page):
    steps = parse_instruction("""Type user@example.com into Email.
Type password123 into Password.
Click Login.
Check that Dashboard is visible.
Click Projects.
Click Create Project.
Type Rudra into Project Name.
Click Create Project.
Check that Rudra is visible.""")
    result = await run_structured_test(steps, target_url=demo_page, headless=True)
    assert result["status"] == "passed", result.get("errorMessage")
    assert len(result["steps"]) == len(steps)
    assert result["durationMs"] >= 0


@pytest.mark.asyncio
async def test_saved_goto_url_navigates_before_login(demo_page):
    result = await run_structured_test([
        {"action": "goto", "target": demo_page + "login"},
        {"action": "check_url", "value": "/login"},
        {"action": "click", "target": "Login"},
        {"action": "check_visible", "target": "Dashboard"},
    ], target_url=demo_page, headless=True)
    assert result["status"] == "passed", result.get("errorMessage")


@pytest.mark.asyncio
async def test_execution_log_records_action_and_dropdown_correction(demo_page):
    result = await run_structured_test([
        {"action": "type", "target": "Filter tasks by project", "value": "All projects"},
    ], target_url=demo_page, headless=True)
    assert result["status"] == "passed", result.get("errorMessage")
    step = result["steps"][0]
    assert step["action"] == "type" and step["phase"] == "test"
    assert step["actionCorrection"] == "Selected an observed dropdown option instead of typing."
    assert step["resolutionStrategy"] == "exact_accessible_name"


@pytest.mark.asyncio
async def test_native_date_can_be_set_checked_and_cleared(demo_page):
    steps = parse_instruction("Type 2026-11-13 into Due date.\nCheck that Due date equals 2026-11-13.\nClear Due date.\nCheck that Due date is empty.")
    result = await run_structured_test(steps, target_url=demo_page, headless=True)
    assert result["status"] == "passed", result.get("errorMessage")


@pytest.mark.asyncio
async def test_custom_record_name_is_preserved_in_executable_instructions(demo_page):
    steps = parse_instruction("Click Projects.\nClick Create Project.\nType Improve UI into Project Name.\nClick Create Project.\nCheck that Improve UI is visible.")
    result = await run_structured_test(steps, target_url=demo_page, headless=True)
    assert result["status"] == "passed", result.get("errorMessage")


@pytest.mark.asyncio
async def test_fixed_name_collision_stops_before_submit_and_skips_cleanup(demo_page):
    steps = parse_instruction("Click Projects.\nClick Create Project.\nType Temporary record into Project Name.\nClick Create Project.\nCheck that Temporary record is visible.")
    result = await run_structured_test(steps, target_url=demo_page, headless=True,
        record_guards=[{"phase": "test", "index": 3, "name": "Temporary record"}],
        cleanup_steps=[{"action": "confirm_click", "target": "Delete temporary record", "value": "Delete Temporary record?"}])
    assert result["status"] == "failed"
    assert "already exists" in result["errorMessage"]
    assert result["cleanupSkipped"]
    assert not any(step["phase"] == "cleanup" for step in result["steps"])


@pytest.mark.asyncio
async def test_failure_before_fixed_name_guard_does_not_run_record_cleanup(demo_page):
    result = await run_structured_test([
        {"action": "type", "target": "Due date", "value": "not-a-date"}, {"action": "click", "target": "Projects"}],
        target_url=demo_page, headless=True, record_guards=[{"phase": "test", "index": 1, "name": "Temporary record"}],
        cleanup_steps=[{"action": "confirm_click", "target": "Delete temporary record", "value": "Delete Temporary record?"}])
    assert result["status"] == "failed"
    assert result.get("cleanupSkipped")
    assert not any(step["phase"] == "cleanup" for step in result["steps"])


@pytest.mark.asyncio
async def test_finding_recheck_fails_when_reported_issue_still_exists(demo_page):
    result = await run_structured_test(
        [{"action": "check_finding", "rule": "axe:document-title", "location": "/"}],
        target_url=demo_page, headless=True,
    )
    assert result["status"] == "passed", result.get("errorMessage")


@pytest.mark.asyncio
async def test_finding_recheck_rejects_an_issue_that_remains(demo_page):
    result = await run_structured_test(
        [{"action": "check_finding", "rule": "missing_canonical", "location": "/"}],
        target_url=demo_page, headless=True,
    )
    assert result["status"] == "failed"
    assert "matching finding" in result["errorMessage"]


@pytest.mark.asyncio
async def test_current_page_finding_recheck_inspects_current_url(demo_page, monkeypatch):
    observed = []

    async def analyzer(url, **_):
        observed.append(url)
        return {"scan": {"id": "scan-stub"}, "pages": [{"url": url, "status": 200}], "issues": []}

    monkeypatch.setattr("backend.site_analysis.analyze_site", analyzer)
    result = await run_structured_test(
        [{"action": "check_finding", "rule": "missing_canonical", "location": "current"}],
        target_url=demo_page, headless=True,
    )
    assert result["status"] == "passed", result.get("errorMessage")
    assert observed == [demo_page]


@pytest.mark.asyncio
async def test_visible_assertion_recognizes_aria_labelled_controls(demo_page):
    result = await run_structured_test([{"action": "check_visible", "target": "Filter tasks by project"}],
                                       target_url=demo_page, headless=True)
    assert result["status"] == "passed", result.get("errorMessage")


@pytest.mark.asyncio
async def test_hidden_assertion_does_not_pass_for_visible_aria_labelled_control(demo_page):
    result = await run_structured_test([{"action": "check_hidden", "target": "Filter tasks by project"}],
                                       target_url=demo_page, headless=True)
    assert result["status"] == "failed"


@pytest.mark.asyncio
@pytest.mark.parametrize("message,expected", [("Delete Temporary record?", "passed"), ("Unexpected message", "failed")])
async def test_confirm_click_accepts_only_exact_expected_native_confirmation(demo_page, message, expected):
    result = await run_structured_test([{"action": "confirm_click", "target": "Delete temporary record", "value": message},
        {"action": "check_hidden", "target": "Temporary record"}], target_url=demo_page, headless=True)
    assert result["status"] == expected
    assert result["steps"][0]["dialogs"][0]["accepted"] is (expected == "passed")
