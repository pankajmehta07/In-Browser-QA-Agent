import pytest

from backend.job_dispatch import dispatch_job


class Store:
    def __init__(self):
        self.records = {}
        self.tests = []

    async def put_record(self, kind, key, value):
        self.records[(kind, key)] = value
        return value

    async def get_record(self, kind, key):
        return self.records.get((kind, key))

    async def save_test(self, value):
        self.tests.append(value)
        return {**value, "id": f"test-{len(self.tests)}"}


@pytest.mark.asyncio
async def test_scan_job_persists_ranked_report_and_runnable_recheck():
    store = Store()
    issue = {"id": "finding-1", "title": "Missing title", "url": "https://example.com/page",
             "location": "/page", "rule": "missing_title", "categoryLabel": "Page metadata",
             "fingerprint": "scan|/page|missing_title", "rootCause": {"assessment": "No title"},
             "recommendation": "Set title"}

    async def analyzer(url, **options):
        assert url == "https://example.com/page"
        assert options["mode"] == "passive"
        return {"scan": {"id": "scan-1"}, "targetUrl": url, "pages": [{"url": url}],
                "issues": [issue], "limitations": []}

    report = await dispatch_job("scan", {"targetUrl": "https://example.com/page", "mode": "passive", "generateAi": False},
                                store, analyzer=analyzer)
    assert report["conclusion"]["source"] == "checks"
    assert report["recheckTestIds"] == ["test-1"]
    assert store.tests[0]["plan"]["steps"] == [{"action": "check_finding", "rule": "missing_title", "location": "/page"}]
    assert store.records[("scan", "scan-1")] == report


@pytest.mark.asyncio
async def test_summary_job_reuses_stored_findings_without_inventing_issues():
    store = Store()
    store.records[("scan", "scan-1")] = {"scan": {"id": "scan-1"}, "pages": [], "issues": [], "limitations": []}
    report = await dispatch_job("summary", {"scanId": "scan-1"}, store)
    assert report["conclusion"]["priorities"] == []
    assert store.records[("scan", "scan-1")] == report


@pytest.mark.asyncio
async def test_scan_job_uses_ai_conclusion_only_when_requested():
    store = Store()
    class AI:
        calls = 0
        async def summarize(self, report):
            self.calls += 1
            return {"source": "llm", "overview": "One observed issue.", "priorities": [], "limitations": []}
    ai = AI()
    async def analyzer(url, **_):
        return {"scan": {"id": "scan-2"}, "pages": [], "issues": [], "limitations": []}
    result = await dispatch_job("scan", {"targetUrl": "https://example.com/", "generateAi": True},
                                store, analyzer=analyzer, ai_service=ai)
    assert result["conclusion"]["source"] == "llm"
    assert ai.calls == 1


@pytest.mark.asyncio
async def test_run_and_suite_jobs_use_python_executors():
    store = Store()
    seen = []

    async def scenario(input_data, selected_store):
        seen.append(("run", input_data, selected_store))
        return {"status": "passed", "savedRunId": "run-1"}

    async def suite(input_data, selected_store):
        seen.append(("suite", input_data, selected_store))
        return {"type": "suite", "status": "passed", "tests": []}

    run = await dispatch_job("run", {"testId": "test-1"}, store,
                             scenario_executor=scenario, suite_executor=suite)
    full_suite = await dispatch_job("suite", {"testIds": ["test-1"]}, store,
                                    scenario_executor=scenario, suite_executor=suite)
    assert run["savedRunId"] == "run-1"
    assert full_suite["type"] == "suite"
    assert [entry[0] for entry in seen] == ["run", "suite"]


@pytest.mark.asyncio
async def test_workflow_job_saves_executable_steps_for_dashboard():
    store = Store()

    async def build(goal, target_url):
        assert (goal, target_url) == ("Open the dashboard", "https://example.com/")
        return {"steps": [{"action": "click", "target": "Dashboard"},
                          {"action": "check_visible", "target": "Overview"}],
                "metadata": {"source": "llm", "model": "test-model"}}

    result = await dispatch_job("workflow", {"goal": "Open the dashboard", "targetUrl": "https://example.com/"},
                                store, workflow_builder=build)
    assert len(result["tests"]) == 1
    assert result["tests"][0]["generationStatus"] == "ready"
    assert result["tests"][0]["plan"]["steps"][1]["action"] == "check_visible"
    assert "Click Dashboard." in result["tests"][0]["instruction"]
