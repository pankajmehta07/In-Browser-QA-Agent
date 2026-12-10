import copy
import pytest

from backend.page_agent import PageAgentService
from backend.tests.test_page_agent import MemoryStore


@pytest.mark.asyncio
async def test_v2_session_is_opt_in_and_has_bounded_versioned_contract():
    service = PageAgentService(MemoryStore(), object())
    session = await service.create("https://staging.example/", "Inspect the catalog", authorized=True,
                                   agent_mode="llm_v2")
    assert session["agentVersion"] == 2
    assert session["options"]["maxPages"] == 20
    assert session["options"]["maxStates"] == 40
    assert session["options"]["tokenBudget"] == 50000
    assert session["graph"] == {"states": [], "edges": [], "skipped": []}
    assert session["cases"] == []


@pytest.mark.asyncio
async def test_v2_requires_scope_acknowledgement_even_for_demo():
    with pytest.raises(ValueError, match="Authorize"):
        await PageAgentService(MemoryStore(), object()).create("http://127.0.0.1:5173/", "Test",
                                                              agent_mode="llm_v2")


@pytest.mark.asyncio
async def test_v2_invalid_limits_do_not_create_records():
    store = MemoryStore()
    with pytest.raises(ValueError):
        await PageAgentService(store, object()).create("https://staging.example/", "Test", authorized=True,
            agent_mode="llm_v2", agent_options={"maxStates": -1})
    assert not store.records
