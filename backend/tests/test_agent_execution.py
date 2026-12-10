import pytest
from backend.tests.test_agent_browser import controlled_site
from backend.tests.test_page_agent import MemoryStore


class RunStore(MemoryStore):
    async def save_run(self, value):
        result = {"id": "saved-run", "result": value}
        await self.put_record("run", result["id"], result)
        return result


@pytest.mark.asyncio
async def test_grounded_published_plan_executes_without_parser_and_records_evidence(controlled_site, monkeypatch):
    from backend.agent_browser import BrowserObserver
    from backend.agent_contracts import digest
    from backend.execution import execute_scenario
    monkeypatch.setenv("QA_HEADLESS", "true")
    url, _ = controlled_site
    async with BrowserObserver(url) as browser:
        state = await browser.observe()
    field = next(c for c in state["controls"] if c["name"] == "Frame value")
    step = {"stateId": state["id"], "controlRef": field["id"], "action": "clear", "value": "", "recordBinding": ""}
    case = {"name": "Reject missing value", "category": "Validation", "expected": "Required field is invalid",
        "expectationSource": "native_constraint", "requirementId": "", "evidence": [state["id"]], "prerequisites": [],
        "testData": [], "setupSteps": [], "steps": [step], "assertions": [{**step, "action": "check_invalid"}], "cleanupSteps": []}
    plan = {"agentVersion": 2, "case": case, "graph": {"states": [state], "edges": [], "skipped": []}, "requirements": [], "allowWrites": False, "readPostPaths": []}
    plan["digest"] = digest(plan)
    store = RunStore()
    await store.put_record("test", "test", {"id": "test", "revision": 1, "name": case["name"], "instruction": "reviewed", "plan": plan, "targetUrl": url, "useSavedSession": False})
    async def forbidden_parser(*_, **__): raise AssertionError("v2 may not use a rule parser")
    result = await execute_scenario({"testId": "test"}, store, parser=forbidden_parser)
    assert result["status"] == "passed"
    assert result["parser"]["source"] == "grounded_llm_plan"
    assert len(result["steps"]) == 2
    assert result["planDigest"] == plan["digest"]


@pytest.mark.asyncio
async def test_tampered_plan_is_rejected_before_browser_start():
    from backend.agent_runner import execute_grounded
    with pytest.raises(ValueError, match="digest"):
        await execute_grounded({"id": "test", "plan": {"agentVersion": 2, "digest": "forged"}}, {}, RunStore())
