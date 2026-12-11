import httpx
import pytest

from backend.app import create_app
from backend.authorization import can_access


@pytest.mark.parametrize("role,method,path,allowed", [
    ("owner", "DELETE", "/members/someone", True),
    ("tester", "POST", "/jobs", True),
    ("tester", "POST", "/members", False),
    ("viewer", "GET", "/scans", True),
    ("viewer", "POST", "/jobs", False),
    ("viewer", "POST", "/ai/check", False),
])
def test_role_permissions(role, method, path, allowed):
    assert can_access(role, method, path) is allowed


@pytest.mark.asyncio
async def test_hosted_jobs_require_authenticated_member(monkeypatch):
    monkeypatch.setenv("OIDC_ISSUER", "https://issuer.example")
    monkeypatch.setenv("OIDC_SESSION_SECRET", "test-session-secret-with-at-least-32-chars")
    monkeypatch.setenv("OIDC_CLIENT_ID", "client")
    monkeypatch.setenv("OIDC_CLIENT_SECRET", "client-secret")
    monkeypatch.setenv("OIDC_OWNER_EMAIL", "owner@example.com")
    monkeypatch.setenv("APP_ORIGIN", "https://app.example")
    monkeypatch.setenv("API_BASE_URL", "https://api.example")
    monkeypatch.setenv("ENCRYPTION_KEY", "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=")
    app = create_app(hosted=True, start_worker=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://api.example") as client:
        response = await client.post("/jobs", json={"kind": "run", "input": {}})
        session = await client.get("/session")
    assert response.status_code == 401
    assert session.status_code == 401
