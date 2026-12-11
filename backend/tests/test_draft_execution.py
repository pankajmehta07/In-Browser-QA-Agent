import copy

import httpx
import pytest

from backend.tests.test_page_agent import MemoryStore
from backend.tests.test_agent_grounding import graph, draft
from backend.tests.test_agent_execution import RunStore
from backend.tests.test_agent_browser import controlled_site


async def fixture(store=None, hypothesis=True):
    store = store or MemoryStore()
    case = draft()
    if hypothesis: case["expectationSource"] = "hypothesis"
    session = {"id": "session", "agentVersion": 2, "status": "completed", "targetUrl": "https://staging.example/",
        "useSavedSession": False, "graph": graph(), "requirements": [], "options": {"readPostPaths": []},
        "cases": [{**copy.deepcopy(case), "id": "case", "draft": case, "status": "needs_review"}]}
    await store.put_record("page_agent", "session", session)
    review = {"reviewed": True, "reviewedDraft": copy.deepcopy(case), "requestId": "click-1", "allowWrites": False}
    return store, session, review


async def legacy_fixture():
    store = MemoryStore()
    case = {"id": "case", "name": "Inspect Projects", "category": "Projects", "expected": "Projects is visible",
        "status": "ready", "reasons": [], "setupSteps": [], "cleanupSteps": [],
        "steps": [{"action": "check_visible", "target": "Projects"}]}
    session = {"id": "legacy", "status": "completed", "targetUrl": "http://127.0.0.1:5173/",
        "useSavedSession": False, "controls": [{"name": "Projects", "role": "button"}], "states": [], "cases": [case]}
    await store.put_record("page_agent", "legacy", session)
    return store, session, {"reviewed": True, "reviewedDraft": copy.deepcopy(case), "requestId": "trial-1", "allowWrites": False}


@pytest.mark.asyncio
async def test_legacy_draft_can_run_without_creating_a_library_entry(monkeypatch):
    from backend.draft_execution import DraftExecutionService, execute_draft
    store, session, review = await legacy_fixture()
    snapshot = await DraftExecutionService(store).prepare("legacy", "case", review)
    runs = []
    async def save_run(result):
        runs.append(copy.deepcopy(result))
        return {"id": "run-1"}
    store.save_run = save_run
    async def runner(steps, **options):
        assert steps == [{"action": "check_visible", "target": "Projects"}]
        return {"status": "passed", "steps": [], "durationMs": 1}
    monkeypatch.setattr("backend.browser_runner.run_structured_test", runner)
    result = await execute_draft(snapshot["id"], store)
    assert result["experimental"] and result["savedRunId"] == "run-1"
    assert result["testId"] is None and result["sourcePageAgentId"] == "legacy"
    assert runs[0]["executionMode"] == "draft"
    assert not store.saved and "savedTestId" not in session["cases"][0]


@pytest.mark.asyncio
@pytest.mark.parametrize("issue", ["stale", "invalid", "active", "deleted", "write"])
async def test_legacy_draft_trials_preserve_review_and_safety_checks(issue):
    from backend.draft_execution import DraftExecutionService, execute_draft
    store, session, review = await legacy_fixture()
    if issue == "stale": review["reviewedDraft"]["expected"] = "Changed"
    if issue == "invalid":
        session["cases"][0]["steps"] = [{"action": "check_visible", "target": "Invented"}]
        review["reviewedDraft"] = copy.deepcopy(session["cases"][0])
    if issue == "active": session["status"] = "running"
    if issue == "write":
        session["cases"][0]["steps"].insert(0, {"action": "click", "target": "Projects"})
        review["reviewedDraft"] = copy.deepcopy(session["cases"][0])
    if issue == "deleted":
        snapshot = await DraftExecutionService(store).prepare("legacy", "case", review)
        await store.delete_record("page_agent", "legacy")
        with pytest.raises(ValueError, match="conversation"):
            await execute_draft(snapshot["id"], store)
    else:
        with pytest.raises(ValueError): await DraftExecutionService(store).prepare("legacy", "case", review)


@pytest.mark.asyncio
async def test_legacy_trial_snapshot_and_job_survive_reload_without_publication():
    from backend.draft_execution import DraftExecutionService
    from backend.page_agent import PageAgentService
    store, session, review = await legacy_fixture()
    service = DraftExecutionService(store)
    snapshot = await service.prepare("legacy", "case", review)
    assert (await service.prepare("legacy", "case", review))["id"] == snapshot["id"]
    await service.link_job(snapshot, {"id": "queued-job"})
    reopened = await PageAgentService(store, None).get("legacy")
    assert reopened["cases"][0]["lastDraftRun"]["id"] == "queued-job"
    summary = (await PageAgentService(store, None).list())[0]
    assert summary["draftCount"] == 1 and summary["useSavedSession"] is False
    session["cases"][0]["steps"][0]["target"] = "Changed after queue"
    assert snapshot["plan"]["test"]["plan"]["steps"][0]["target"] == "Projects"


@pytest.mark.asyncio
async def test_legacy_draft_executes_in_real_browser_with_run_history(controlled_site, monkeypatch):
    from backend.draft_execution import DraftExecutionService, execute_draft
    store, session, review = await legacy_fixture()
    monkeypatch.setenv("QA_HEADLESS", "true")
    session["targetUrl"] = controlled_site[0]
    session["controls"] = [{"name": "Catalog", "role": "heading"}]
    session["cases"][0]["steps"] = [{"action": "check_visible", "target": "Catalog"}]
    review["reviewedDraft"] = copy.deepcopy(session["cases"][0])
    runs = []
    async def save_run(result):
        runs.append(copy.deepcopy(result)); return {"id": "browser-trial"}
    store.save_run = save_run
    snapshot = await DraftExecutionService(store).prepare("legacy", "case", review)
    result = await execute_draft(snapshot["id"], store)
    assert result["status"] == "passed", result.get("errorMessage")
    assert runs[0]["experimental"] and not store.saved


@pytest.mark.asyncio
async def test_draft_snapshot_is_immutable_experimental_and_does_not_publish():
    from backend.draft_execution import DraftExecutionService
    store, session, review = await fixture()
    snapshot = await DraftExecutionService(store).prepare("session", "case", review)
    assert snapshot["plan"]["executionMode"] == "draft"
    assert snapshot["plan"]["case"]["expectationSource"] == "hypothesis"
    assert await store.list_records("test", 10) == []
    session["cases"][0]["draft"]["name"] = "Edited later"
    assert snapshot["plan"]["case"]["name"] != "Edited later"
    assert "savedTestId" not in session["cases"][0]


@pytest.mark.asyncio
async def test_snapshot_requests_are_idempotent_and_reject_stale_review():
    from backend.draft_execution import DraftExecutionService
    store, session, review = await fixture()
    service = DraftExecutionService(store)
    one = await service.prepare("session", "case", review)
    assert (await service.prepare("session", "case", review))["id"] == one["id"]
    session["cases"][0]["draft"]["steps"][0]["value"] = "Changed after review"
    with pytest.raises(ValueError, match="changed"):
        await service.prepare("session", "case", review)


@pytest.mark.asyncio
@pytest.mark.parametrize("issue", ["review", "unobserved", "wrong_type", "prerequisite", "credential", "existing_record"])
async def test_trying_draft_does_not_bypass_execution_safeguards(issue):
    from backend.draft_execution import DraftExecutionService
    store, session, review = await fixture()
    case = session["cases"][0]["draft"]
    if issue == "review": review["reviewed"] = False
    if issue == "unobserved": case["steps"][0]["controlRef"] = "invented"
    if issue == "wrong_type": case["steps"][0].update(controlRef="owner", action="type", value="Ada")
    if issue == "prerequisite": case["prerequisites"] = ["Need staging account"]
    if issue == "credential": case["credentialRef"] = "someone-elses-account"
    if issue == "existing_record": session["graph"]["states"][0]["controls"][1]["record"] = "Existing project"
    review["reviewedDraft"] = copy.deepcopy(case)
    with pytest.raises(ValueError):
        await DraftExecutionService(store).prepare("session", "case", review)
    assert await store.list_records("agent_draft_run", 10) == []


@pytest.mark.asyncio
async def test_draft_write_authorization_still_requires_exact_staging_origin(monkeypatch):
    from backend.draft_execution import DraftExecutionService
    store, _, review = await fixture()
    review["allowWrites"] = True
    monkeypatch.setenv("AGENT_ALLOWED_ORIGINS", "https://different.example")
    with pytest.raises(ValueError, match="origin"):
        await DraftExecutionService(store).prepare("session", "case", review)


@pytest.mark.asyncio
async def test_run_draft_api_queues_snapshot_not_a_saved_test():
    from backend.app import create_app
    from backend.tests.test_page_agent_api import Jobs
    store, _, review = await fixture()
    jobs = Jobs()
    app = create_app(store=store, jobs=jobs, start_worker=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test") as client:
        response = await client.post("/agent/sessions/session/cases/case/run-draft", json=review)
    assert response.status_code == 202, response.text
    snapshot = (await store.list_records("agent_draft_run", 10))[0]
    assert jobs.calls == [("run", {"draftRunId": snapshot["id"]})]
    assert response.json()["draftRunId"] == snapshot["id"]
    assert not await store.list_records("test", 10)


@pytest.mark.asyncio
async def test_hypothesis_can_execute_without_becoming_a_confirmed_bug(controlled_site, monkeypatch):
    from backend.draft_execution import DraftExecutionService, execute_draft
    from backend.agent_browser import BrowserObserver
    monkeypatch.setenv("QA_HEADLESS", "true")
    store, session, review = await fixture(RunStore())
    session["targetUrl"] = controlled_site[0]
    async with BrowserObserver(controlled_site[0]) as browser:
        state = await browser.observe()
    field = next(c for c in state["controls"] if c["name"] == "Frame value")
    step = {"stateId": state["id"], "controlRef": field["id"], "action": "clear", "value": ""}
    case = session["cases"][0]["draft"]
    case.update(evidence=[state["id"]], steps=[step], assertions=[{**step, "action": "check_valid"}])
    session["graph"] = {"states": [state], "edges": [], "skipped": []}
    await store.put_record("page_agent", "session", session)
    review["reviewedDraft"] = copy.deepcopy(case)
    snapshot = await DraftExecutionService(store).prepare("session", "case", review)
    result = await execute_draft(snapshot["id"], store)
    assert result["status"] == "failed"
    assert result["experimental"] is True
    assert result["expectationConfirmed"] is False
    assert result["bugReports"] == []
    assert result["observations"]
    assert result["steps"][-1]["failureKind"] == "experimental_assertion"
    assert result["savedRunId"]
    assert not await store.list_records("test", 10)
    assert controlled_site[1] == []


@pytest.mark.asyncio
async def test_deleted_source_stops_a_queued_trial_before_browser_start(monkeypatch):
    from backend.draft_execution import DraftExecutionService, execute_draft
    store, _, review = await fixture(RunStore())
    snapshot = await DraftExecutionService(store).prepare("session", "case", review)
    await store.delete_record("page_agent", "session")
    def forbidden(*args, **kwargs): raise AssertionError("Browser must not start after source deletion")
    monkeypatch.setattr("backend.agent_runner.BrowserObserver", forbidden)
    with pytest.raises(ValueError, match="deleted"):
        await execute_draft(snapshot["id"], store)


@pytest.mark.asyncio
async def test_trial_reports_restoration_failure_with_execution_evidence(controlled_site, monkeypatch):
    from backend.draft_execution import DraftExecutionService, execute_draft
    from backend.agent_browser import BrowserObserver
    monkeypatch.setenv("QA_HEADLESS", "true")
    store, session, review = await fixture(RunStore())
    session["targetUrl"] = controlled_site[0]
    async with BrowserObserver(controlled_site[0]) as browser:
        state = await browser.observe()
    opener = next(c for c in state["controls"] if c["name"] == "Details")
    opener["selector"] = "#removed-since-observation"
    opener['observationVersion'] = 2  # Legacy snapshots retain their original positional resolution contract.
    state["path"] = [{"stateId": state["id"], "controlRef": opener["id"], "action": "click", "value": ""}]
    field = next(c for c in state["controls"] if c["name"] == "Frame value")
    step = {"stateId": state["id"], "controlRef": field["id"], "action": "clear", "value": ""}
    case = session["cases"][0]["draft"]
    case.update(evidence=[state["id"]], steps=[step], assertions=[{**step, "action": "check_invalid"}])
    session["graph"] = {"states": [state], "edges": [], "skipped": []}
    await store.put_record("page_agent", "session", session)
    review["reviewedDraft"] = copy.deepcopy(case)
    snapshot = await DraftExecutionService(store).prepare("session", "case", review)
    result = await execute_draft(snapshot["id"], store)
    assert result["status"] == "failed"
    assert result["steps"][0]["phase"] == "navigation"
    assert result["steps"][0]["failureKind"] == "agent_or_environment"
    assert result["savedRunId"] and result["failureEvidence"]
