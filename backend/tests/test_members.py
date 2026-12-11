import httpx
import pytest

from backend.app import create_app


@pytest.mark.asyncio
async def test_local_member_routes_use_python_store():
    class Store:
        members = {}

        async def list_members(self):
            return sorted(self.members.values(), key=lambda item: item["email"])

        async def upsert_member(self, email, role):
            subject = f"invite:{email}"
            self.members[subject] = {"subject": subject, "email": email, "role": role}
            return self.members[subject]

        async def delete_member(self, subject):
            item = self.members.get(subject)
            if not item or item["role"] == "owner":
                return False
            del self.members[subject]
            return True

    store = Store()
    app = create_app(start_worker=False, hosted=False, store=store,
                     transport=httpx.MockTransport(lambda _: httpx.Response(599)))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test") as client:
        invalid = await client.post("/members", json={"email": "bad", "role": "owner"})
        saved = await client.post("/members", json={"email": " A@Example.com ", "role": "tester"})
        members = await client.get("/members")
        removed = await client.delete("/members/invite%3Aa%40example.com")
        missing = await client.delete("/members/invite%3Aa%40example.com")

    assert invalid.status_code == 400
    assert saved.status_code == 201
    assert saved.json() == {"subject": "invite:a@example.com", "email": "a@example.com", "role": "tester"}
    assert members.json() == [saved.json()]
    assert removed.json() == {"removed": "invite:a@example.com"}
    assert missing.status_code == 404


@pytest.mark.asyncio
async def test_hosted_members_require_fastapi_session(hosted_env):
    app = create_app(hosted=True)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://api.example") as client:
        response = await client.post("/members", json={"email": "a@example.com", "role": "tester"})
    assert response.status_code == 401
