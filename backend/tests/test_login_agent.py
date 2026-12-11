import json

import pytest

from backend.page_agent import PageAgentService
from backend.tests.test_page_agent import MemoryStore


def login_controls():
    return [{"id": "email", "name": "Email", "role": "textbox", "tag": "input", "type": "email", "required": True},
            {"id": "password", "name": "Password", "role": "textbox", "tag": "input", "type": "password", "required": True},
            {"id": "login", "name": "Login", "role": "button", "tag": "button", "type": "submit"}]


class Store(MemoryStore):
    async def put_secret(self, key, value):
        self.secrets[key] = value


class Ai:
    def __init__(self):
        self.payloads = []

    async def generate(self, task, payload, schema, **options):
        self.payloads.append(payload)
        if payload.get("phase") == "understand":
            return {"value": {"elements": {item["id"]: "Observed login control" for item in payload["elements"]}}, "metadata": {}}
        return {"value": {"cases": []}, "metadata": {}}


@pytest.mark.asyncio
async def test_login_asks_for_credentials_then_drafts_matrix_without_leaking_secrets():
    store, ai = Store(), Ai()
    async def discover(*args, **kwargs):
        return {"controls": login_controls(), "authRequired": True, "features": [{"id": "login", "label": "Authentication"}], "states": [], "coverage": {"status": "partial"}}
    service = PageAgentService(store, ai, discover=discover)
    session = await service.create("http://127.0.0.1:5173/", "Test login page")
    waiting = await service.advance(session["id"])
    assert waiting["status"] == "waiting_for_user"
    assert waiting["pending"]["purpose"] == "login_test_data"
    assert not ai.payloads
    answer = {"username": "qa@example.com", "password": "TopSecret123!", "successTarget": "Dashboard", "errorTarget": "Use TopSecret123! to sign in.",
              "negativeAuthorized": True}
    await service.respond(session["id"], waiting["pending"]["id"], answer)
    completed = await service.advance(session["id"])
    assert completed["status"] == "completed"
    assert len(completed["cases"]) >= 8
    assert all(case["status"] == "ready" for case in completed["cases"]), [case["reasons"] for case in completed["cases"]]
    assert "TopSecret123!" not in json.dumps(completed)
    assert "qa@example.com" not in json.dumps(ai.payloads)
    assert "TopSecret123!" not in json.dumps(ai.payloads)
    assert any(step.get("value") == "{{login_password}}" for case in completed["cases"] for step in case["steps"])
    saved = await service.publish(session["id"], completed["cases"][0]["id"])
    assert saved["useSavedSession"] is False
    assert saved["credentialRef"]


def test_login_matrix_distinguishes_native_validation_from_authentication_rejection():
    from backend.login_design import build_login_cases
    cases = build_login_cases(login_controls(), {"successTarget": "Dashboard", "errorTarget": "Invalid credentials"})
    assert len(cases) == 8
    wrong_password = next(case for case in cases if case["objectiveId"] == "login_wrong_password")
    assert wrong_password["steps"][-1] == {"action": "check_visible", "target": "Invalid credentials"}
    assert not any(step["action"] == "check_invalid" for step in wrong_password["steps"])
    empty = next(case for case in cases if case["objectiveId"] == "login_empty_password")
    assert empty["steps"][-1] == {"action": "check_invalid", "target": "Password"}


@pytest.mark.asyncio
async def test_login_requires_explicit_authorization_for_negative_attempts():
    store = Store()
    service = PageAgentService(store, Ai())
    session = await service.create("http://127.0.0.1:5173/", "Test login")
    session.update(status="waiting_for_user", pending={"id": "prompt", "kind": "question", "purpose": "login_test_data"})
    with pytest.raises(ValueError, match="authoriz"):
        await service.respond(session["id"], "prompt", {"username": "qa", "password": "secret", "successTarget": "Dashboard"})
    assert not store.secrets


@pytest.mark.asyncio
async def test_missing_rejection_expectation_keeps_question_open_without_storing_credentials():
    store = Store()
    service = PageAgentService(store, Ai())
    session = await service.create("http://127.0.0.1:5173/", "Test login")
    session.update(status="waiting_for_user", controls=login_controls(), pending={"id": "prompt", "kind": "question", "purpose": "login_test_data"})
    with pytest.raises(ValueError, match="errorTarget"):
        await service.respond(session["id"], "prompt", {"username": "qa", "password": "secret", "successTarget": "Dashboard", "negativeAuthorized": True})
    assert not store.secrets


@pytest.mark.asyncio
async def test_sign_in_goal_also_asks_for_test_credentials_and_ignores_saved_login():
    store = Store()
    async def discover(session, **kwargs):
        assert session["useSavedSession"] is False
        return {"controls": login_controls(), "authRequired": True}
    service = PageAgentService(store, Ai(), discover=discover)
    session = await service.create("http://127.0.0.1:5173/", "Test sign-in page", use_saved_session=True)
    waiting = await service.advance(session["id"])
    assert waiting["pending"]["purpose"] == "login_test_data"
