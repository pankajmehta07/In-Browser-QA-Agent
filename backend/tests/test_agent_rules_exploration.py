"""Rules-first exploration and per-request token ceilings (token-efficiency changes)."""

import pytest

from backend.agent_contracts import AgentOptions, Batch
from backend.agent_frontier import RULES_FIRST_MODEL_CALLS, goal_terms, rule_decision
from backend.ai_service import estimate_request_tokens
from backend.tests.support_agent_exploration import TARGET, Harness, Site, ctl, decide, link, run, state_ids


def acted(h):
    return [name for _, _, name, _ in h.acts()]


def test_new_sessions_default_to_rules_first_and_legacy_sessions_keep_model_exploration():
    assert AgentOptions().exploration == "rules_first"
    h = Harness()   # scripted model explorer finishes immediately

    async def scenario():
        session = await h.start()
        session["options"].pop("exploration")   # persisted before this option existed
        await h.store.put_record("page_agent", session["id"], session)
        return await h.advance()
    session = run(scenario())
    assert session["status"] == "completed", session.get("error")
    assert acted(h) == [] and len(h.ai.explore_calls()) == 1


def test_goal_terms_ignore_generic_testing_words_and_plurals():
    assert goal_terms("Go to Projects tab and create all possible test cases") == {"project"}
    assert goal_terms("Test the page") == set()


def test_rules_inspect_goal_relevant_area_without_model_calls():
    h = Harness()

    async def scenario():
        await h.start(exploration="rules_first")
        return await h.advance()
    session = run(scenario())
    assert session["status"] == "completed", session.get("error")
    # Projects navigation, then its form opener, chosen deterministically; Tasks is outside the goal.
    assert acted(h)[:2] == ["Projects", "Add project"]
    assert "Tasks" not in acted(h) and "Add task" not in acted(h)
    assert {"projects", "add_project"} <= state_ids(session)
    assert len(h.ai.explore_calls()) <= RULES_FIRST_MODEL_CALLS
    assert any(e["kind"] == "inspection" for e in session["events"])


def test_model_explorer_is_capped_once_rules_are_exhausted():
    calls = []

    def wanderer(payload, schema, ai):
        calls.append(payload)
        offered = [(item["stateId"], c) for item in payload.get("frontier", []) for c in item["controls"]]
        if not payload.get("currentLeaf"):
            offered = [(s["id"], c) for s in payload["observations"] for c in s["controls"]] + offered
        for state, control in offered:
            if control["name"] in {"Tasks", "Add task", "Home"}:
                return decide("interact", state, control["id"], intent="navigate" if control["name"] != "Add task" else "inspect_form")
        return decide("finish")
    h = Harness(explorer=wanderer)

    async def scenario():
        await h.start(exploration="rules_first")
        return await h.advance()
    session = run(scenario())
    assert session["status"] == "completed", session.get("error")
    assert len(h.ai.explore_calls()) <= RULES_FIRST_MODEL_CALLS


def test_rules_never_click_unrecognised_or_sensitive_buttons():
    site = Site({"home": {"id": "home", "title": "Projects", "url": TARGET, "controls": [
        ctl("Archive projects"), ctl("Delete project"), ctl("Sync now"), ctl("Add project", to="form")]},
        "form": {"id": "form", "title": "Projects", "url": TARGET, "dialog": "New project",
                 "controls": [ctl("Project name", "textbox", tag="input", dialog="New project")]}})
    h = Harness(site=site)

    async def scenario():
        await h.start(exploration="rules_first")
        return await h.advance()
    session = run(scenario())
    assert session["status"] == "completed", session.get("error")
    assert acted(h) == ["Add project"]


def test_rules_stay_on_start_page_when_goal_names_no_area():
    site = Site({"home": {"id": "home", "title": "Home", "url": TARGET, "controls": [
        link("Reports", "reports", "/reports"), ctl("Filter results", to="filters")]},
        "filters": {"id": "filters", "title": "Home", "url": TARGET, "dialog": "Filters", "controls": []},
        "reports": {"id": "reports", "title": "Reports", "url": TARGET + "reports", "controls": []}})
    h = Harness(site=site)

    async def scenario():
        await h.start(exploration="rules_first")
        return await h.advance()
    session = run(scenario())
    assert session["status"] == "completed", session.get("error")
    assert "Filter results" in acted(h) and "Reports" not in acted(h)


def test_rule_decision_returns_none_for_a_leaf_with_nothing_else_to_inspect():
    state = {"id": "s", "url": TARGET, "title": "Home", "path": [], "controls": [
        {"id": "a", "name": "Add item", "role": "button", "tag": "button", "type": "button", "inForm": False}]}
    graph = {"states": [state], "edges": [], "skipped": [], "attempts": []}
    assert rule_decision(graph, state, True, TARGET, "items", 3) is None
    assert rule_decision(graph, state, False, TARGET, "items", 3)["controlRef"] == "a"


def test_requests_are_trimmed_to_the_provider_token_ceiling(monkeypatch):
    monkeypatch.setenv("AGENT_MAX_REQUEST_TOKENS", "3000")
    site = Site({"home": {"id": "home", "title": "Big", "url": TARGET, "controls": [
        ctl(f"Column {i} " + "x" * 40, "columnheader") for i in range(300)]}})
    h = Harness(site=site)
    session = run(h.run())
    assert session["status"] == "completed", session.get("error")
    sent = next(c for c in h.ai.calls if c["role"] == "plan")
    assert estimate_request_tokens(sent["payload"], sent["schema"], 0) <= 3000
    assert sent["payload"]["observations"][0]["omittedControls"] > 0
    kept = {c["id"] for c in sent["payload"]["observations"][0]["controls"]}
    assert set(sent["schema"]["$defs"]["Step"]["properties"]["controlRef"]["enum"]) == kept
    assert any(d["role"] == "plan" and d["tokenCeiling"] == 3000 for d in session["contextDiagnostics"])


def test_request_that_cannot_fit_reports_the_ceiling(monkeypatch):
    monkeypatch.setenv("AGENT_MAX_REQUEST_TOKENS", "2000")
    h = Harness()

    async def scenario():
        session = await h.start()
        with pytest.raises(ValueError, match="AGENT_MAX_REQUEST_TOKENS=2000"):
            await h.agent.call(session, "plan", {"goal": "x" * 9000, "observations": []}, Batch)
    run(scenario())


def test_rules_open_a_repeated_form_opener_once_across_derived_states():
    # Opening the Status dropdown yields a new state that still shows "Add project".
    site = Site({
        "projects": {"id": "projects", "title": "Projects", "url": TARGET, "controls": [
            ctl("Add project", to="form"), ctl("Status", "combobox", to="status_open")]},
        "status_open": {"id": "status_open", "title": "Projects", "url": TARGET, "controls": [
            ctl("Add project", to="form"), ctl("Status", "combobox", to="status_open")]},
        "form": {"id": "form", "title": "Projects", "url": TARGET, "dialog": "New project",
                 "controls": [ctl("Project name", "textbox", tag="input", dialog="New project")]}}, root="projects")
    h = Harness(site=site)

    async def scenario():
        await h.start(exploration="rules_first")
        return await h.advance()
    session = run(scenario())
    assert session["status"] == "completed", session.get("error")
    assert acted(h).count("Add project") == 1 and acted(h).count("Status") == 1
