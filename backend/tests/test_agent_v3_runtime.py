import pytest

from backend.tests.support_agent_exploration import MemoryStore


class Store(MemoryStore):
    async def save_run(self, result):
        result = {**result, "id": "run-" + str(len(self.records))}
        await self.put_record("run", result["id"], result)
        return result


class Browser:
    def __init__(self, *args, **kwargs):
        self.blocked = []
        self.owned = set()
        self.where = "start"
        self.interactions = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def visit(self, url):
        self.where = "start"

    async def observe(self):
        name = "Open" if self.where == "start" else "Details"
        return {"id": self.where, "structuralKey": self.where, "url": "https://site.test/", "navigationUrl": "https://site.test/",
            "title": name, "controls": [{"id": "c-" + self.where, "name": name, "rawName": name,
                "role": "button" if self.where == "start" else "heading", "type": "button", "tag": "button",
                "inForm": False, "disabled": False, "record": "", "options": []}], "observationMetadata": {"settled": True}}

    async def resolve_intent(self, target, state):
        from backend.agent_browser import StaleControlError
        found = [c for c in state["controls"] if c["name"] == target.name]
        if len(found) != 1:
            raise StaleControlError("Not observed")
        return found[0]

    async def act(self, step, control):
        self.interactions.append((step["action"], control["name"]))
        if step["action"] == "click":
            self.where = "details"

    def preflight(self):
        return {"blockedDependencies": [], "coverage": "partial"}

    async def finish_evidence(self):
        return {"diagnostics": []}


class Ai:
    api_key = "fake"
    models = {"workflow": "planner", "parse": "explorer"}

    def __init__(self):
        self.calls = []

    async def generate(self, task, payload, schema, **kwargs):
        self.calls.append(task)
        case = {"name": "Open details", "expected": "Details shown", "expectationSource": "hypothesis",
            "steps": [{"action": "click", "target": {"name": "Open", "role": "button"}}],
            "assertions": [{"action": "check_visible", "target": {"name": "Details", "role": "heading"}}]}
        return {"value": {"objectives": ["Open details"], "cases": [case], "complete": True},
            "metadata": {"inputTokens": 20, "outputTokens": 20}}


@pytest.mark.asyncio
async def test_v3_autorun_reobserves_between_steps_and_pins_intent_without_publication():
    from backend.agent_v3 import AdaptiveAgent
    store, ai = Store(), Ai()
    agent = AdaptiveAgent(store, ai, browser_factory=Browser)
    session = await agent.create("https://site.test/", "Test details", True, False,
        {"authorization": {"profile": "workflow"}})
    done = await agent.advance(session["id"])
    assert done["status"] == "completed", done.get("error")
    case = done["cases"][0]
    assert case["lastRun"]["status"] == "passed"
    assert case["lastRun"]["experimental"] is True
    assert case["lastRun"]["expectationConfirmed"] is False
    assert not await store.list_records("test")
    journal = done["journal"]
    assert [j["status"] for j in journal] == ["completed", "completed"]
    assert [j["stateId"] for j in journal] == ["start", "details"]
    assert done["coverage"]["executedCases"] == 1


@pytest.mark.asyncio
async def test_uncertain_restart_never_replays_a_write():
    from backend.agent_v3 import AdaptiveAgent
    store, ai = Store(), Ai()
    agent = AdaptiveAgent(store, ai, browser_factory=Browser)
    session = await agent.create("https://site.test/", "Test details", True, False, None)
    session["inFlightAction"] = {"action": "click", "submission": True}
    await store.put_record("page_agent", session["id"], session)
    paused = await agent.advance(session["id"])
    assert paused["status"] == "waiting_for_user"
    assert paused["pending"]["purpose"] == "uncertain"
    assert not ai.calls


def saved_plan():
    from backend.agent_contracts import digest
    from backend.agent_v3_contracts import AdaptiveOptions, TestIntent, intent_digest
    intent = TestIntent.model_validate({"name": "Details", "expected": "Details visible", "expectationSource": "hypothesis",
        "assertions": [{"action": "check_visible", "target": {"name": "Details", "role": "heading"}}]}).model_dump()
    options = AdaptiveOptions.model_validate({"authorization": {"navigationOrigins": ["https://site.test"]}}).model_dump()
    plan = {"agentVersion": 3, "targetUrl": "https://site.test/", "intent": intent, "intentDigest": intent_digest(intent),
        "options": options, "authorization": options["authorization"], "requirements": []}
    plan["digest"] = digest(plan)
    return {"id": "saved", "name": "Details", "targetUrl": plan["targetUrl"], "plan": plan, "reruns": 1}


@pytest.mark.asyncio
async def test_published_execution_reconnects_result_without_model_or_browser(monkeypatch):
    from backend import agent_v3
    store = Store()
    await store.put_record("agent_v3_execution", "job-one", {"result": {"status": "passed", "savedRunId": "one"}})
    result = await agent_v3.execute_adaptive(saved_plan(), {"executionId": "job-one"}, store)
    assert result["savedRunId"] == "one"
    test = saved_plan()
    test["plan"]["intent"]["expected"] = "changed"
    with pytest.raises(ValueError, match="plan changed"):
        await agent_v3.execute_adaptive(test, {"executionId": "job-one"}, store)


@pytest.mark.asyncio
async def test_published_interrupted_journal_never_replays():
    from backend.agent_v3 import execute_adaptive
    store = Store()
    await store.put_record("agent_v3_execution", "interrupted", {"journal": [{"status": "dispatching"}]})
    with pytest.raises(ValueError, match="cannot be replayed"):
        await execute_adaptive(saved_plan(), {"executionId": "interrupted"}, store)


@pytest.mark.asyncio
async def test_adaptive_repeat_setting_is_not_silently_ignored():
    from backend.agent_v3 import execute_adaptive
    with pytest.raises(ValueError, match="one trial"):
        await execute_adaptive(saved_plan(), {"reruns": 3}, Store())


@pytest.mark.asyncio
async def test_uncertain_acknowledgment_does_not_reauthorize_the_interrupted_case():
    from backend.agent_v3 import AdaptiveAgent
    store, ai = Store(), Ai()
    agent = AdaptiveAgent(store, ai, browser_factory=Browser)
    session = await agent.create("https://site.test/", "Test details", True, False, None)
    session["cases"] = [{"id": "case", "activeRunId": "trial", "runStatus": "running"}]
    session["journal"] = [{"runId": "trial", "status": "dispatching"}]
    session["browserLostAfterWrite"] = True
    session["inFlightAction"] = {"submission": True}
    await store.put_record("page_agent", session["id"], session)
    paused = await agent.advance(session["id"])
    answered = await agent.respond(session["id"], paused["pending"]["id"], "acknowledge")
    assert answered["cases"][0]["runStatus"] == "uncertain"
    assert answered["journal"][0]["status"] == "acknowledged_uncertain"
    assert "inFlightAction" not in answered
    assert "browserLostAfterWrite" not in answered
    assert not ai.calls
