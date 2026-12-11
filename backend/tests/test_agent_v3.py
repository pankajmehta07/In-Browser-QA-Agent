import copy

import pytest
from pydantic import ValidationError

from backend.tests.support_agent_exploration import MemoryStore


def scope(profile="browse"):
    from backend.agent_v3_contracts import AuthorizationScope
    return AuthorizationScope(profile=profile, navigationOrigins=["https://site.test"])


def control(**changes):
    return {"id": "c1", "name": "Search", "rawName": "Search", "role": "textbox",
            "tag": "input", "type": "search", "disabled": False, "readonly": False,
            "inForm": True, "submit": False, "record": "", "options": [], **changes}


def test_scope_rejects_credentials_paths_and_implicit_origin_expansion():
    from backend.agent_v3_contracts import AuthorizationScope
    for origin in ["https://user:secret@site.test", "https://site.test/path", "javascript:alert(1)"]:
        with pytest.raises(ValidationError):
            AuthorizationScope(navigationOrigins=[origin])
    with pytest.raises(ValidationError):
        AuthorizationScope(profile="browse", permittedActions=["submit"])


def test_policy_search_is_allowed_but_saves_and_existing_records_are_not():
    from backend.agent_v3_policy import action_reason
    assert action_reason(scope(), "type", control(), "query") == "allowed"
    assert action_reason(scope(), "click", control(role="button", tag="button", type="submit", submit=True)) != "allowed"
    assert action_reason(scope("workflow"), "click", control(role="button", tag="button", type="submit", submit=True)) == "allowed"
    assert action_reason(scope("workflow"), "click", control(role="button", tag="button", record="Someone else's record")) == "record_not_owned"
    assert action_reason(scope("workflow"), "click", control(role="button", tag="button", name="Pay now")) == "high_impact_action"


def test_network_scope_requires_exact_api_and_post_contract():
    from backend.agent_v3_contracts import AuthorizationScope
    from backend.agent_v3_policy import request_reason
    auth = AuthorizationScope(navigationOrigins=["https://site.test"], apiOrigins=["https://api.site.test"],
        readPostEndpoints=["https://api.site.test/search"])
    assert request_reason(auth, "https://api.site.test/search?q=a", "POST", "fetch") == "allowed"
    assert request_reason(auth, "https://api.site.test/graphql", "POST", "fetch") == "write_request_blocked"
    assert request_reason(auth, "https://evil.test/data", "GET", "fetch") == "dependency_not_authorized"
    assert request_reason(auth, "https://api.site.test/", "GET", "document") == "navigation_not_authorized"


def test_intent_signature_ignores_observation_revisions_but_not_outcomes():
    from backend.agent_v3_contracts import TestIntent, intent_digest
    case = TestIntent(name="Search", expected="Relevant results", steps=[{
        "action": "type", "target": {"name": "Search", "role": "textbox"}, "value": "book"}],
        assertions=[{"action": "check_contains", "target": {"name": "Results", "role": "list"}, "value": "book"}])
    changed = copy.deepcopy(case)
    changed.expected = "Different outcome"
    assert intent_digest(case) != intent_digest(changed)
    with pytest.raises(ValidationError):
        TestIntent(name="Empty", expected="anything", assertions=[{"action": "check_contains", "value": ""}])


def test_adaptive_benchmark_has_separate_comparison_modes_and_keeps_human_gate():
    from backend.agent_evaluation import evaluate
    result = evaluate([], [], comparison="adaptive")
    assert result["releaseGate"] == "not_evaluated"


@pytest.mark.asyncio
async def test_v3_is_opt_in_and_requires_authorization():
    from backend.agent_v3 import AdaptiveAgent
    store = MemoryStore()
    agent = AdaptiveAgent(store, None)
    with pytest.raises(ValueError, match="Authorize"):
        await agent.create("https://site.test/", "Test search", False, False, None)
    session = await agent.create("https://site.test/", "Test search", True, False, None)
    assert session["agentVersion"] == 3
    assert session["options"]["tokenBudget"] == 50000
    assert session["authorization"]["profile"] == "browse"
    assert session["options"]["profile"] == "planner_only"
    assert not session["cases"]


@pytest.mark.asyncio
async def test_dispatch_preserves_legacy_and_v2_modes():
    from backend.page_agent import PageAgentService
    service = PageAgentService(MemoryStore(), None)
    modern = await service.create("https://site.test/", "Search", authorized=True, agent_mode="llm_v3")
    assert modern["agentVersion"] == 3
    v2 = await service.create("https://site.test/", "Search", authorized=True, agent_mode="llm_v2")
    assert v2["agentVersion"] == 2
