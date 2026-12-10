import httpx
import pytest

from backend.app import create_app
from backend.page_agent import PageAgentService
from backend.tests.test_page_agent import FakeAi, MemoryStore


class Jobs:
    def __init__(self):
        self.calls = []

    async def enqueue(self, kind, data, request_key=None):
        self.calls.append((kind, data))
        return {"id": f"job-{len(self.calls)}", "status": "queued"}

    async def cancel(self, job_id):
        return {"id": job_id, "status": "cancelled"}


@pytest.mark.asyncio
async def test_agent_api_creates_lists_and_resumes_a_persisted_conversation():
    store = MemoryStore()
    jobs = Jobs()
    service = PageAgentService(store, FakeAi())
    app = create_app(store=store, jobs=jobs, page_agent_service=service, start_worker=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test") as client:
        created = await client.post("/agent/sessions", json={"targetUrl": "http://127.0.0.1:5173/projects",
            "goal": "test Projects", "authorized": True, "useSavedSession": False})
        assert created.status_code == 201, created.text
        session = created.json()
        assert jobs.calls == [("page_agent", {"sessionId": session["id"]})]
        assert (await client.get("/agent/sessions")).json()[0]["id"] == session["id"]
        assert (await client.get(f'/agent/sessions/{session["id"]}')).json()["goal"] == "test Projects"
        deleted = await client.delete(f'/agent/sessions/{session["id"]}')
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True
        assert (await client.get(f'/agent/sessions/{session["id"]}')).status_code == 404
        assert (await client.get("/agent/sessions")).json() == []
