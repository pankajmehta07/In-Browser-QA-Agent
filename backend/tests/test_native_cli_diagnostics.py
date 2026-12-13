import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from backend.native_cli import NativeCliAgent, native
from backend.tests.test_page_agent import MemoryStore


@pytest.mark.asyncio
async def test_anonymous_cli_http_service_does_not_require_secure_saved_auth(monkeypatch):
    native()
    context = SimpleNamespace(route=AsyncMock())
    page = SimpleNamespace(context=context, on=lambda *args: None)
    browser = SimpleNamespace(launch_browser=AsyncMock(return_value=SimpleNamespace(page=page)),
                              navigate_to=AsyncMock(return_value=True), close_browser=AsyncMock())

    async def done(session, goal, dry_run, **kwargs):
        await kwargs["interaction"].finish(SimpleNamespace(kind="done", answer="Observed result", sources=[]))

    monkeypatch.setattr("backend.native_cli.native", lambda: (SimpleNamespace(process_natural_language_instruction=done), browser))
    monkeypatch.delenv("OIDC_ISSUER", raising=False)
    agent = NativeCliAgent(MemoryStore(), SimpleNamespace(api_key="test"))
    row = await agent.create("http://target-app:5173/", "Inspect Add User", True, False, None)
    await agent.advance(row["id"])
    final = await agent.get(row["id"])
    assert final["status"] == "completed", final
    assert final["actionCount"] == 1
    assert browser.launch_browser.await_args.kwargs.get("storage_state") is None
    assert browser.launch_browser.await_args.kwargs["allowed_origin"] == "http://target-app:5173"


@pytest.mark.asyncio
@pytest.mark.parametrize("stage,error,code", [
    ("launch_browser", RuntimeError("Executable doesn't exist at /private/secret-path"), "cli_browser_unavailable"),
    ("navigate", RuntimeError("net::ERR_NAME_NOT_RESOLVED private-password"), "cli_target_unreachable"),
    ("planning", RuntimeError("All configured LLM providers failed: Bearer secret-key"), "cli_provider_failure"),
    ("planning", ValueError("Agent session token budget reached private-password"), "cli_budget_exhausted"),
    ("judging", RuntimeError("401 invalid_api_key secret-key"), "cli_provider_authentication"),
    ("planning", RuntimeError("429 rate limit secret-key"), "cli_provider_rate_limit"),
    ("planning", RuntimeError("model_not_found secret-key"), "cli_provider_model_unavailable"),
    ("planning", ValueError("AI provider rate limit reached. This is separate from the application token budget."), "cli_provider_rate_limit"),
    ("planning", ValueError("AI provider daily quota reached. This is separate from the application token budget."), "cli_provider_quota"),
])
async def test_cli_failure_reports_stage_and_safe_cause(monkeypatch, stage, error, code):
    monkeypatch.delenv("OIDC_ISSUER", raising=False)
    agent = NativeCliAgent(MemoryStore(), SimpleNamespace(api_key="test"))
    row = await agent.create("https://fixture.test/", "Use private-password", True, False, None)

    async def fail(current, hook):
        current["stage"] = stage
        raise error

    monkeypatch.setattr(agent, "execute", fail)
    final = await agent.advance(row["id"])
    assert final["status"] == "failed"
    failure = final.get("nativeFailure") or {}
    assert failure.get("code") == code
    assert failure["stage"] == stage
    assert failure["errorType"] == type(error).__name__
    assert failure["recommendation"]
    assert "private-password" not in json.dumps(failure)
    assert "secret-key" not in json.dumps(failure)
    assert "secret-path" not in json.dumps(failure)


@pytest.mark.asyncio
async def test_missing_provider_is_actionable_before_browser_launch(monkeypatch):
    monkeypatch.delenv("OIDC_ISSUER", raising=False)
    agent = NativeCliAgent(MemoryStore(), SimpleNamespace(api_key=""))
    row = await agent.create("https://fixture.test/", "Inspect Add User", True, False, None)
    final = await agent.advance(row["id"])
    assert final["status"] == "failed" and final["actionCount"] == 0
    assert (final.get("nativeFailure") or {}).get("code") == "cli_provider_configuration"


@pytest.mark.asyncio
async def test_cli_without_a_final_outcome_is_not_completed(monkeypatch):
    monkeypatch.delenv("OIDC_ISSUER", raising=False)
    agent = NativeCliAgent(MemoryStore(), SimpleNamespace(api_key="test"))
    row = await agent.create("https://fixture.test/", "Inspect Add User", True, False, None)
    monkeypatch.setattr(agent, "execute", AsyncMock())
    final = await agent.advance(row["id"])
    assert final["status"] == "failed"
    assert final["nativeFailure"]["code"] == "cli_incomplete"


@pytest.mark.asyncio
async def test_dashboard_interaction_does_not_swallow_provider_errors(monkeypatch):
    module, _ = native()
    page = SimpleNamespace(url="https://fixture.test/", on=lambda *args: None,
                           title=AsyncMock(return_value="Fixture"),
                           locator=lambda *args: SimpleNamespace(inner_text=AsyncMock(return_value="Fixture")))
    monkeypatch.setattr(module, "extract_accessibility_tree", AsyncMock(return_value=SimpleNamespace(nodes=[])))
    monkeypatch.setattr(module, "respond_to_instruction", AsyncMock(side_effect=RuntimeError("provider unavailable")))
    interaction = SimpleNamespace(checkpoint=AsyncMock(), observation=AsyncMock())
    with pytest.raises(RuntimeError, match="provider unavailable"):
        await module.process_natural_language_instruction(SimpleNamespace(page=page), "Inspect", False, interaction=interaction)


@pytest.mark.asyncio
async def test_stopped_cli_is_cancelled_and_dispatched_failure_is_interrupted(monkeypatch):
    monkeypatch.delenv("OIDC_ISSUER", raising=False)
    agent = NativeCliAgent(MemoryStore(), SimpleNamespace(api_key="test"))
    async def stop(current, hook):
        hook.stopped = True
    monkeypatch.setattr(agent, "execute", stop)
    row = await agent.create("https://fixture.test/", "Inspect", True, False, None)
    assert (await agent.advance(row["id"]))["status"] == "cancelled"
    async def uncertain(current, hook):
        current.update(stage="executing", pendingAction={"action": "click", "target": "Submit"})
        raise RuntimeError("private-password")
    monkeypatch.setattr(agent, "execute", uncertain)
    row = await agent.create("https://fixture.test/", "Inspect", True, False, None)
    final = await agent.advance(row["id"])
    assert final["status"] == "interrupted" and final["uncertainAction"]
    assert final["pendingAction"]["target"] == "Submit"
    assert "private-password" not in json.dumps(final["nativeFailure"])
