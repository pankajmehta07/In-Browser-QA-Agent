import copy

import pytest

from backend.tests.test_page_agent import MemoryStore
from backend.tests.test_agent_pipeline import PipelineAi, FakeBrowser
from backend.tests.test_agent_browser import controlled_site


def button(**extra):
    return {"id": "open", "name": "New entry", "tag": "button", "role": "button", "type": "button",
            "disabled": False, "submit": False, "inForm": False, "record": "", **extra}


@pytest.mark.parametrize("control,action,intent", [
    (button(navigation=True), "click", "navigate"),
    (button(role="tab"), "click", "navigate"),
    (button(popup="dialog"), "click", "inspect_form"),
    (button(), "click", "inspect_form"),
    (button(role="combobox", popup="listbox"), "click", "inspect_options"),
    (button(tag="select", role="combobox", type="select-one"), "select", "inspect_options"),
    (button(dialog="New entry", inForm=True), "click", "dismiss"),
])
def test_supported_inspection_does_not_require_per_click_approval(control, action, intent):
    from backend.agent_inspection import inspection_allowed
    assert inspection_allowed({"action": action, "value": "", "inspectionIntent": intent}, control, "https://staging.example/")


@pytest.mark.parametrize("control,action,intent", [
    (button(submit=True, type="submit"), "click", "inspect_form"),
    (button(record="Existing invoice"), "click", "inspect_form"),
    (button(name="Delete everything"), "click", "navigate"),
    (button(name="Buy now"), "click", "inspect_form"),
    (button(name="Log out", navigation=True), "click", "navigate"),
    (button(name="Enable payments", role="switch"), "click", "navigate"),
    (button(inForm=True), "click", "inspect_form"),
    (button(), "click", "unknown"),
    (button(type="password"), "type", "inspect_form"),
    (button(), "press", "navigate"),
    (button(disabled=True), "click", "inspect_form"),
    (button(navigation=True), "click", "modify_record"),
])
def test_ambiguous_or_consequential_actions_still_require_permission(control, action, intent):
    from backend.agent_inspection import inspection_allowed
    assert not inspection_allowed({"action": action, "value": "", "inspectionIntent": intent}, control, "https://staging.example/")


@pytest.mark.asyncio
async def test_browser_observes_form_relationships_and_rechecks_auto_permission(controlled_site):
    from backend.agent_browser import BrowserObserver
    async with BrowserObserver(controlled_site[0]) as browser:
        await browser.page.evaluate("""() => {
            document.body.insertAdjacentHTML('beforeend', '<form id="f"></form><button id="linked" form="f">Commit changes</button>');
        }""")
        observed = await browser.observe()
        linked = next(c for c in observed["controls"] if c["name"] == "Commit changes")
        assert linked["inForm"] is True
        control = next(c for c in observed["controls"] if c["name"] == "Details")
        await browser.page.get_by_role("button", name="Details", exact=True).evaluate("el=>el.setAttribute('form','f')")
        with pytest.raises(ValueError, match="approval"):
            await browser.act({"action": "click", "value": ""}, control, inspection_intent="inspect_form")
        assert not await browser.page.locator("dialog").is_visible()


@pytest.mark.asyncio
async def test_agent_opens_form_without_question_but_stops_at_submit():
    from backend.agent_v2 import GeneralizedAgent
    initial = {"id": "start", "url": "https://staging.example/", "title": "Catalog", "controls": [button()]}
    form = {"id": "form", "url": initial["url"], "title": "Catalog", "controls": [button(id="save", name="Save", submit=True, type="submit", inForm=True)]}
    class Browser(FakeBrowser):
        def __init__(self, *args, **kwargs): self.opened = False
        async def observe(self): return copy.deepcopy(form if self.opened else initial)
        async def act(self, step, control, **kwargs):
            assert control["id"] == "open"
            assert kwargs["inspection_intent"] == "inspect_form"
            self.opened = True
    class Model(PipelineAi):
        async def generate(self, task, payload, schema, **kwargs):
            assert task == "agent_explore"
            opened = payload["currentState"] == "form"
            return {"value": {"action": "interact", "stateId": "form" if opened else "start",
                "controlRef": "save" if opened else "open", "value": "", "question": "", "reason": "Inspect form",
                "interaction": "click", "intent": "inspect_form"}, "metadata": {"inputTokens": 1, "outputTokens": 1}}
    agent = GeneralizedAgent(MemoryStore(), Model(), browser_factory=Browser)
    session = await agent.create(initial["url"], "Test the creation form", True, False, None)
    result = await agent.advance(session["id"])
    assert result["status"] == "waiting_for_user"
    assert result["pending"]["decision"]["controlRef"] == "save"
    assert len(result["graph"]["edges"]) == 1
    assert any(event["kind"] == "inspection" for event in result["events"])


@pytest.mark.asyncio
async def test_supported_navigation_restores_without_repeated_approval():
    from backend.agent_v2 import GeneralizedAgent
    store = MemoryStore(); agent = GeneralizedAgent(store, PipelineAi(), browser_factory=FakeBrowser)
    session = await agent.create("https://staging.example/", "Test tab", True, False, None)
    control = button(navigation=True)
    session["graph"] = {"states": [{"id": "start", "controls": [control]}], "edges": [], "skipped": []}
    path = [{"stateId": "start", "controlRef": "open", "action": "click", "value": "", "inspectionIntent": "navigate"}]
    class Browser(FakeBrowser):
        async def act(self, step, control, **kwargs): assert kwargs["inspection_intent"] == "navigate"
    # Restore persists checkpoints through the normal fenced session save.
    async def save(_): pass
    agent.save = save
    assert await agent.restore(session, Browser(), path)
    assert not session["pending"]


@pytest.mark.asyncio
async def test_real_browser_discovers_form_and_drafts_without_permission_prompts(controlled_site):
    from backend.agent_browser import BrowserObserver
    from backend.agent_v2 import GeneralizedAgent
    class Browser(BrowserObserver):
        async def __aenter__(self):
            await super().__aenter__()
            await self.page.get_by_role("button", name="Details", exact=True).evaluate("el=>el.type='button'")
            return self
    class Model(PipelineAi):
        async def generate(self, task, payload, schema, **kwargs):
            observations = payload["observations"]
            if task == "agent_explore":
                state = observations[0]
                details = next((c for c in state["controls"] if c["name"] == "Details" and c["role"] == "button"), None)
                value = {"action": "interact" if details else "finish", "stateId": state["id"],
                    "controlRef": details["id"] if details else "", "value": "", "question": "", "reason": "Inspect available form options",
                    "interaction": "click", "intent": "inspect_form" if details else "unknown"}
            elif task == "agent_plan":
                state = next(s for s in observations if any(c["name"] == "Owner" for c in s["controls"]))
                owner = next(c for c in state["controls"] if c["name"] == "Owner")
                step = {"stateId": state["id"], "controlRef": owner["id"], "action": "check_visible", "value": ""}
                value = {"cases": [{"name": "Owner selector is available in Details", "category": "Form inspection",
                    "expected": "The observed Owner dropdown is visible in Details", "expectationSource": "observed",
                    "requirementId": "", "evidence": [state["id"]], "prerequisites": [], "testData": [], "setupSteps": [],
                    "steps": [step], "assertions": [step], "cleanupSteps": []}], "questions": []}
            else:
                value = {"verdicts": [{"caseIndex": 0, "decision": "accept", "reasons": [], "evidence": [observations[-1]["id"]]}]}
            return {"value": value, "metadata": {"inputTokens": 1, "outputTokens": 1}}
    agent = GeneralizedAgent(MemoryStore(), Model(), browser_factory=Browser)
    session = await agent.create(controlled_site[0], "Inspect Details form", True, False, None)
    result = await agent.advance(session["id"])
    assert result["status"] == "completed", result.get("error")
    assert len(result["cases"]) == 1
    assert result["cases"][0]["status"] == "ready"
    assert not [event for event in result["events"] if event["kind"] in {"question", "permission"}]
    assert any(c["name"] == "Owner" and c["options"] for c in result["controls"])
    assert controlled_site[1] == []
