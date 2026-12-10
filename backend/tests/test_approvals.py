import httpx
import pytest

from backend.app import create_app


@pytest.mark.asyncio
async def test_local_approvals_use_postgres_without_node_worker():
    class Store:
        records = []

        async def list_records(self, kind, limit):
            assert (kind, limit) == ("approval", 1000)
            return self.records

        async def put_record(self, kind, record_id, data):
            assert kind == "approval"
            assert record_id == data["id"]
            self.records.append(data)
            return data

    store = Store()
    app = create_app(start_worker=False, hosted=False, store=store,
                     transport=httpx.MockTransport(lambda _: httpx.Response(599)))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test") as client:
        missing = await client.post("/approvals", json={"decision": "approved"})
        invalid_shape = await client.post("/approvals", json=[])
        invalid = await client.post("/approvals", json={"runId": "r1", "stepName": "Click Login", "decision": "maybe"})
        saved = await client.post("/approvals", json={
            "runId": "r1", "stepName": "Click Login", "decision": "approved",
            "oldTarget": "Login", "newTarget": "Sign In", "confidence": 0.92,
        })
        listed = await client.get("/approvals")

    assert missing.status_code == 400
    assert missing.json()["code"] == "APPROVAL_FIELDS_REQUIRED"
    assert invalid_shape.status_code == 400
    assert invalid.status_code == 400
    assert invalid.json()["code"] == "INVALID_APPROVAL_DECISION"
    assert saved.status_code == 200
    assert saved.json()["id"]
    assert saved.json()["savedAt"]
    assert listed.json() == [saved.json()]


@pytest.mark.asyncio
async def test_hosted_approvals_require_fastapi_session(hosted_env):
    app = create_app(hosted=True)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://api.example") as client:
        response = await client.get("/approvals")
    assert response.status_code == 401
