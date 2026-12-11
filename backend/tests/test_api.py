import json
import asyncio

import httpx
import pytest

from backend.app import create_app
from backend.jobs import JobService
from backend.tests.test_jobs import MemoryStore
from backend.tests.test_schedules import Store as ScheduleStore


@pytest.mark.asyncio
async def test_health_reports_fastapi_entrypoint():
    app = create_app(upstream_url="http://worker.test", start_worker=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test") as client:
        response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"ok": True, "service": "in-browser-qa-agent-server"}


@pytest.mark.asyncio
async def test_unknown_route_does_not_contact_node_worker():
    calls = []
    def worker(request):
        calls.append(str(request.url))
        return httpx.Response(200, json={"worker": True})
    app = create_app(transport=httpx.MockTransport(worker), start_worker=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test") as client:
        response = await client.get("/no-such-route")
    assert response.status_code == 404
    assert calls == []


@pytest.mark.asyncio
async def test_auth_session_and_failed_run_explanation_are_native():
    class Store:
        async def get_record(self, kind, record_id):
            assert (kind, record_id) == ("run", "run-1")
            return {"id": "run-1", "result": {"status": "failed", "errorMessage": "Login was not visible", "steps": []}}
    app = create_app(store=Store(), start_worker=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test") as client:
        session = await client.get("/auth-session", params={"targetUrl": "http://127.0.0.1:5173/"})
        explanation = await client.post("/runs/run-1/explain", json={})
    assert session.status_code == 200
    assert session.json()["available"] is False
    assert explanation.status_code == 200
    assert "Login was not visible" in str(explanation.json())


@pytest.mark.asyncio
async def test_job_requests_are_validated_in_fastapi():
    app = create_app()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test") as client:
        response = await client.post("/jobs", json={"kind": "not-a-job"})
    assert response.status_code == 400
    assert response.json()["code"] == "REQUEST_FAILED"


@pytest.mark.asyncio
async def test_missing_artifact_is_not_requested_from_node():
    app = create_app()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test") as client:
        response = await client.get("/screenshots/does-not-exist.png")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_rejects_non_dashboard_origin():
    calls = 0

    def worker(_):
        nonlocal calls
        calls += 1
        return httpx.Response(200)

    app = create_app(upstream_url="http://worker.test", transport=httpx.MockTransport(worker), start_worker=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test") as client:
        response = await client.get("/tests", headers={"origin": "https://evil.example"})
    assert response.status_code == 403
    assert response.json()["code"] == "ORIGIN_NOT_ALLOWED"
    assert calls == 0


@pytest.mark.asyncio
async def test_local_scans_are_read_from_postgres():
    class FakeStore:
        async def list_records(self, kind, limit):
            assert (kind, limit) == ("scan", 100)
            return [{"scan": {"id": "scan-1"}, "targetUrl": "https://example.test", "startedAt": "now", "summary": {"issues": 1}}]

        async def get_record(self, kind, record_id):
            assert (kind, record_id) == ("scan", "scan-1")
            return {"scan": {"id": "scan-1"}, "findings": []}

    app = create_app(upstream_url="http://worker.test", start_worker=False, store=FakeStore())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test") as client:
        scans = await client.get("/scans")
        scan = await client.get("/scans/scan-1")
    assert scans.json() == [{"id": "scan-1", "targetUrl": "https://example.test", "startedAt": "now", "summary": {"issues": 1}}]
    assert scan.json() == {"scan": {"id": "scan-1"}, "findings": []}


@pytest.mark.asyncio
async def test_hosted_scans_require_fastapi_session(hosted_env):
    app = create_app(hosted=True)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://api.example") as client:
        response = await client.get("/scans")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_dashboard_cors_applies_to_native_and_proxied_routes():
    class FakeStore:
        async def list_records(self, kind, limit):
            return []

    app = create_app(
        upstream_url="http://worker.test",
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=[], headers={"access-control-allow-origin": "http://127.0.0.1:5174"})),
        start_worker=False,
        store=FakeStore(),
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test") as client:
        native = await client.get("/scans", headers={"origin": "http://127.0.0.1:5174"})
        proxied = await client.get("/tests", headers={"origin": "http://127.0.0.1:5174"})
        preflight = await client.options("/jobs", headers={"origin": "http://127.0.0.1:5174", "access-control-request-method": "POST"})
    assert native.headers["access-control-allow-origin"] == "http://127.0.0.1:5174"
    assert proxied.headers.get_list("access-control-allow-origin") == ["http://127.0.0.1:5174"]
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-methods"].find("POST") >= 0


@pytest.mark.asyncio
async def test_local_run_and_test_reads_use_postgres_without_worker():
    class FakeStore:
        async def get_record(self, kind, identity):
            return next((item for item in await self.list_records(kind, 1000) if item['id'] == identity), None)

        async def list_records(self, kind, limit):
            return {
                "run": [{"id": "run-1", "status": "passed"}],
                "test": [{"id": "test-1", "name": "Login"}],
            }[kind]

        async def list_test_revisions(self, test_id):
            assert test_id == "test-1"
            return [{"id": "test-1", "revision": 2}, {"id": "test-1", "revision": 1}]

        async def run_metrics(self):
            return {"totalExecutions": 2, "passedExecutions": 1, "failedExecutions": 1,
                    "flakyExecutions": 0, "healedExecutions": 0}

    app = create_app(upstream_url="http://worker.test", start_worker=False, store=FakeStore(),
                     transport=httpx.MockTransport(lambda _: httpx.Response(599)))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test") as client:
        runs = await client.get("/runs")
        run = await client.get("/runs/run-1")
        missing = await client.get("/runs/nope")
        tests = await client.get("/tests")
        revisions = await client.get("/tests/test-1/revisions")
        metrics = await client.get("/run-metrics")
    assert runs.json() == [{"id": "run-1", "status": "passed"}]
    assert run.json() == {"id": "run-1", "status": "passed"}
    assert missing.status_code == 404
    assert tests.json() == [{"id": "test-1", "name": "Login"}]
    assert revisions.json()[0]["revision"] == 2
    assert metrics.json()["totalExecutions"] == 2


@pytest.mark.asyncio
async def test_python_jobs_endpoint_queues_polls_and_cancels_without_node():
    store = MemoryStore()

    async def dispatch(_kind, _input):
        return {"status": "passed"}

    jobs = JobService(store, dispatch)
    app = create_app(start_worker=False, store=store, jobs=jobs)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test") as client:
        response = await client.post("/jobs", json={"kind": "run", "input": {"instruction": "Click Login."}, "requestKey": "one"})
        assert response.status_code == 202
        job_id = response.json()["id"]
        assert (await client.get(f"/jobs/{job_id}")).json()["status"] == "queued"
        await jobs.run_once()
        assert (await client.get(f"/jobs/{job_id}")).json()["result"]["status"] == "passed"
        missing = await client.get("/jobs/missing")
    assert missing.status_code == 404


@pytest.mark.asyncio
async def test_fastapi_lifespan_never_launches_a_node_worker(monkeypatch):
    calls = []

    async def forbidden(*args, **kwargs):
        calls.append(args)
        raise AssertionError("Node worker must not start")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", forbidden)

    class Store:
        async def initialize(self):
            pass

        async def close(self):
            pass

    app = create_app(store=Store())
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test") as client:
            assert (await client.get("/health")).status_code == 200
    assert calls == []


@pytest.mark.asyncio
async def test_schedule_api_uses_python_records_not_upstream():
    store = ScheduleStore()
    store.records[("test", "test-1")] = {"id": "test-1", "name": "Login", "revision": 1,
                                           "plan": {"prerequisites": [], "variables": []}}
    app = create_app(start_worker=False, store=store,
                     transport=httpx.MockTransport(lambda _: httpx.Response(599)))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test") as client:
        created = await client.post("/schedules", json={"name": "Daily", "testIds": ["test-1"], "intervalMinutes": 15})
        assert created.status_code == 201
        schedule_id = created.json()["id"]
        assert (await client.get("/schedules")).json()[0]["id"] == schedule_id
        paused = await client.patch(f"/schedules/{schedule_id}", json={"enabled": False})
        assert paused.json()["enabled"] is False
        assert (await client.delete(f"/schedules/{schedule_id}")).status_code == 204


@pytest.mark.asyncio
async def test_direct_scan_and_run_routes_use_python_services(monkeypatch):
    calls = []

    async def analyze(url, **options):
        calls.append(("scan", url, options["mode"]))
        return {"targetUrl": url, "issues": []}

    async def run(data, store):
        calls.append(("run", data["instruction"], store))
        return {"status": "passed", "savedRunId": "run-1"}

    monkeypatch.setattr("backend.app.analyze_site", analyze, raising=False)
    monkeypatch.setattr("backend.app.execute_scenario", run, raising=False)
    store = object()
    app = create_app(store=store, start_worker=False,
                     transport=httpx.MockTransport(lambda _: httpx.Response(599)))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test") as client:
        scan = await client.post("/analyze-site", json={"targetUrl": "https://example.com/", "mode": "passive"})
        executed = await client.post("/run-instruction", json={"targetUrl": "https://example.com/", "instruction": "Click Login."})
    assert scan.status_code == 200
    assert executed.json()["savedRunId"] == "run-1"
    assert calls == [("scan", "https://example.com/", "passive"), ("run", "Click Login.", store)]


@pytest.mark.asyncio
async def test_ai_status_and_check_routes_use_python_provider():
    class AI:
        async def status(self):
            return {"configured": True, "dailyBudget": 100, "today": [], "models": {"parse": "test"}}

        async def check(self):
            return {"value": {"ok": True}}

    app = create_app(start_worker=False, ai_service=AI(),
                     transport=httpx.MockTransport(lambda _: httpx.Response(599)))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test") as client:
        status = await client.get("/ai/status")
        checked = await client.post("/ai/check", json={})
    assert status.json()["configured"] is True
    assert checked.json()["value"]["ok"] is True


@pytest.mark.asyncio
async def test_voice_route_transcribes_uploaded_audio_in_python():
    class AI:
        async def transcribe(self, audio, mime, duration):
            assert (audio, mime, duration) == (b"audio-bytes", "audio/webm", 3.0)
            return {"text": "Open the projects page"}

    app = create_app(start_worker=False, ai_service=AI(),
                     transport=httpx.MockTransport(lambda _: httpx.Response(599)))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test") as client:
        response = await client.post("/voice/transcribe", data={"duration": "3"},
                                     files={"audio": ("workflow.webm", b"audio-bytes", "audio/webm")})
    assert response.json() == {"text": "Open the projects page"}


@pytest.mark.asyncio
async def test_workbook_import_uses_python_and_postgres_record():
    from backend.tests.test_imports import workbook_bytes

    class Store:
        def __init__(self):
            self.value = None

        async def put_record(self, kind, key, value):
            assert (kind, key) == ("qa_import", "test-cases")
            self.value = value

        async def list_records(self, kind, limit):
            return [self.value] if self.value else []

    store = Store()
    app = create_app(store=store, start_worker=False,
                     transport=httpx.MockTransport(lambda _: httpx.Response(599)))
    data = workbook_bytes([["Test Case ID", "Scenario Description"], ["QA-1", "Login"]])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test") as client:
        saved = await client.post("/qa-imports/test-cases?fileName=cases.xlsx", content=data,
                                  headers={"content-type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"})
        listed = await client.get("/qa-imports")
    assert saved.status_code == 201
    assert saved.json()["count"] == 1
    assert listed.json()["test-cases"]["records"][0]["id"] == "QA-1"


@pytest.mark.asyncio
async def test_screenshot_route_serves_only_files_in_artifact_directory(tmp_path, monkeypatch):
    root = tmp_path / "server" / "data" / "screenshots"
    root.mkdir(parents=True)
    (root / "failure.png").write_bytes(b"\x89PNG\r\n")
    monkeypatch.setattr("backend.app.ROOT", tmp_path)
    app = create_app(start_worker=False, transport=httpx.MockTransport(lambda _: httpx.Response(599)))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test") as client:
        found = await client.get("/screenshots/failure.png")
        invalid = await client.get("/screenshots/..%2Fsecret.txt")
    assert found.content == b"\x89PNG\r\n"
    assert invalid.status_code == 404
