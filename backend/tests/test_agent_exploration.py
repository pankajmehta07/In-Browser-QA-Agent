"""Regression tests for agent v2 exploration (docs/exploration-contract.md).

Written before the fix. Tests marked [guard] describe behavior that must be identical before
and after the change (compatibility, uncertain-action safety).
"""

import asyncio
import copy
import functools

from backend.tests.support_agent_exploration import (
    FakeBrowser, Harness, Site, StaleControlError, TARGET, ctl, decide, link, offered, pick, scripted, skipped_reasons, state_ids,
)
from backend import agent_v2
from backend.agent_contracts import digest

import pytest

@pytest.fixture(autouse=True)
def isolated_exploration(monkeypatch):
    monkeypatch.setenv("AGENT_EVALUATION_NO_CACHE", "1")
    monkeypatch.setattr(agent_v2, "estimate_request_tokens", lambda *args, **kwargs: 100)


def sync(test):
    @functools.wraps(test)
    def wrapper():
        asyncio.run(test())
    return wrapper


def bad_decision(_payload):
    return decide("interact", "", "")  # ids are in the schema enum as '' so the schema alone cannot reject it


def assert_graph_consistent(h, session):
    ids = state_ids(session)
    for edge in session["graph"]["edges"]:
        assert edge["from"] in ids and edge["to"] in ids, f"edge references an unpersisted state: {edge['from']} -> {edge['to']}"
    for sid in ids:
        assert ("agent_observation", f"{session['id']}:{sid}") in h.store.records, f"state {sid} has no observation record"


def edges(session):
    return {(e["from"], e["to"]) for e in session["graph"]["edges"]}


def acted(h):
    return [a[2] for a in h.acts()]


# ---------------------------------------------------------------- 1. second form via a known state

@sync
async def test_inspects_a_second_form_after_returning_to_a_known_state():
    h = Harness(explorer=scripted(
        lambda p: pick(p, "Projects"),
        lambda p: pick(p, "Add project", intent="inspect_form"),
        lambda p: pick(p, "Tasks", "home"),                       # current state is a leaf: only the frontier is selectable
        lambda p: pick(p, "Add task", intent="inspect_form")))
    session = await h.run(maxDepth=2)
    assert session["status"] == "completed", session.get("error")
    assert {"add_project", "add_task"} <= state_ids(session)
    assert {("home", "projects"), ("projects", "add_project"), ("home", "tasks"), ("tasks", "add_task")} <= edges(session)
    assert acted(h) == ["Projects", "Add project", "Tasks", "Add task"]
    assert len(h.ai.explore_calls()) == 5  # URL equality alone cannot eliminate untried SPA navigation.
    leaf_call = h.ai.explore_calls()[2]
    states = leaf_call["schema"]["properties"]["stateId"]["enum"]
    refs = leaf_call["schema"]["properties"]["controlRef"]["enum"]
    assert "home" in states and "add_project" not in states
    assert "home/2" in refs and not any(r.startswith("add_project/") for r in refs)
    assert [e for e in h.logs() if e[0] == "visit"] == [("visit", TARGET)]   # reopened from the root URL only
    assert_graph_consistent(h, session)


# ---------------------------------------------------------------- 2. branch limit is per branch

@sync
async def test_branch_limit_does_not_terminate_other_branches():
    h = Harness(site=Site.hub(), explorer=scripted(
        lambda p: pick(p, "A"), lambda p: pick(p, "B", "home"), lambda p: pick(p, "C", "home")))
    session = await h.run(maxDepth=1)
    assert session["status"] == "completed", session.get("error")
    assert {"a", "b", "c"} <= state_ids(session)
    assert skipped_reasons(session).count("depth_limit") == 3
    assert acted(h) == ["A", "B", "C"]
    assert session["actionCount"] == 3                              # depth is per branch; actions are counted separately
    assert_graph_consistent(h, session)


# ---------------------------------------------------------------- 3. malformed decisions

@sync
async def test_unobserved_reference_gets_exactly_one_correction_then_proceeds():
    h = Harness(explorer=scripted(bad_decision, lambda p: pick(p, "Projects")))
    session = await h.run()
    assert session["status"] == "completed", session.get("error")
    first, second, *_ = h.ai.explore_calls()
    assert "correction" not in first["payload"] and second["payload"]["correction"]["problem"]
    assert acted(h) == ["Projects"]


@sync
async def test_state_control_pairing_is_checked_after_the_model_returns():
    def mispaired(p):
        wrong = next(c for s, c in offered(p) if c["name"] == "Add project")
        return decide("interact", "home", wrong["id"], intent="inspect_form")   # control from another state
    h = Harness(explorer=scripted(lambda p: pick(p, "Projects"), mispaired, lambda p: pick(p, "Add project", intent="inspect_form")))
    session = await h.run()
    assert session["status"] == "completed", session.get("error")
    calls = h.ai.explore_calls()
    assert "correction" in calls[2]["payload"] and acted(h) == ["Projects", "Add project"]


@sync
async def test_second_malformed_decision_stops_exploration_without_failing_the_session():
    h = Harness(explorer=scripted(bad_decision, bad_decision, bad_decision))
    session = await h.run()
    assert session["status"] == "completed", session.get("error")
    assert len(h.ai.explore_calls()) == 2 and h.acts() == []        # one decision, one correction, nothing else
    assert "explorer_malformed_decision" in skipped_reasons(session)
    assert any(c["role"] == "plan" for c in h.ai.calls)            # partial coverage still reaches design


@sync
async def test_corrections_are_capped_per_session():
    good = lambda p: pick(p, "Next")
    h = Harness(site=Site.chain(), explorer=scripted(bad_decision, good, bad_decision, good, bad_decision, good, bad_decision, good))
    session = await h.run(maxDepth=10)
    assert session["status"] == "completed", session.get("error")
    assert len(h.ai.explore_calls()) == 7 and len(h.acts()) == 3    # 4th malformed decision gets no correction
    assert "explorer_malformed_decision" in skipped_reasons(session)


# ---------------------------------------------------------------- 4. stale evidence

def projects_only_home(site):
    site.pages["home"]["controls"] = [ctl("Dashboard", "heading"), link("Projects", "projects", "/projects")]
    return site


@sync
async def test_stale_restore_path_reobserves_once_and_never_guesses_a_selector():
    site = projects_only_home(Site.standard())

    def drift_then_pick(p):
        site.pages["home"]["controls"] = [ctl("Dashboard", "heading")]     # the Projects link disappeared
        return pick(p, "Tasks", "projects")
    h = Harness(site=site, explorer=scripted(
        lambda p: pick(p, "Projects"), lambda p: pick(p, "Add project", intent="inspect_form"), drift_then_pick))
    session = await h.run(maxDepth=2)
    assert session["status"] == "completed", session.get("error")
    assert session["staleCount"] == 1
    assert {"stateId": "projects", "reason": "stale_state"} in session["graph"]["skipped"]
    assert [a[1:] for a in h.acts()].count(("click", "Projects", False)) == 1   # the recorded control was tried once, nothing else
    assert len(h.acts()) == 3
    assert {e[1] for e in h.logs() if e[0] == "visit"} == {TARGET}           # never navigated to a guessed URL
    assert "inFlightAction" not in session
    last = h.ai.explore_calls()[-1]["payload"]
    assert all(item["stateId"] != "projects" for item in last.get("frontier", []))


@sync
async def test_restored_state_that_changed_is_marked_stale_and_reobserved_once():
    site = projects_only_home(Site.standard())

    def reroute_then_pick(p):
        site.pages["home"]["controls"][1]["to"] = "tasks"                   # same link now lands elsewhere
        return pick(p, "Tasks", "projects")
    h = Harness(site=site, explorer=scripted(
        lambda p: pick(p, "Projects"), lambda p: pick(p, "Add project", intent="inspect_form"), reroute_then_pick))
    session = await h.run(maxDepth=2)
    assert session["status"] == "completed", session.get("error")
    assert session["staleCount"] == 1 and "tasks" in state_ids(session)
    assert {"stateId": "projects", "reason": "stale_state"} in session["graph"]["skipped"]
    assert len([e for e in h.logs() if e[0] == "visit"]) == 1
    assert_graph_consistent(h, session)


@sync
async def test_control_gone_between_observation_and_act_is_not_a_failure():
    site = Site.standard()

    def vanish_then_pick(p):
        site.pages["projects"]["controls"] = [c for c in site.pages["projects"]["controls"] if c["name"] != "Add project"]
        return pick(p, "Add project", intent="inspect_form")
    h = Harness(site=site, explorer=scripted(lambda p: pick(p, "Projects"), vanish_then_pick))
    session = await h.run()
    assert session["status"] == "completed", session.get("error")
    assert [a[1:] for a in h.acts()].count(("click", "Add project", False)) == 1
    assert session["staleCount"] == 1 and "inFlightAction" not in session


@sync
async def test_stale_events_are_bounded():
    site = Site.hub(("a", "b", "c", "d", "e"))

    def vanish(name):
        def step(p):
            site.pages["home"]["controls"] = [c for c in site.pages["home"]["controls"] if c["name"] != name]
            return pick(p, name)
        return step
    h = Harness(site=site, explorer=scripted(*[vanish(n) for n in "ABCDE"]))
    session = await h.run()
    assert session["status"] == "completed", session.get("error")
    assert len(h.acts()) == 4 and len(h.ai.explore_calls()) == 4
    assert "stale_limit" in skipped_reasons(session)


# ---------------------------------------------------------------- 5. uncertain actions are never replayed

@sync
async def test_uncertain_action_is_not_replayed_by_recovery():                          # [guard]
    site = Site.standard()
    site.pages["projects"]["controls"][-1]["fail"] = "timeout"
    h = Harness(site=site, explorer=scripted(lambda p: pick(p, "Projects"), lambda p: pick(p, "Add project", intent="inspect_form")))
    session = await h.run()
    assert session["status"] == "failed" and session["inFlightAction"]
    acts_before, calls_before = len(h.acts()), len(h.ai.calls)
    again = await h.advance()
    assert again["pending"]["purpose"] == "uncertain"
    assert len(h.acts()) == acts_before and len(h.ai.calls) == calls_before


def seed_detail_session(h, record_step_fails):
    """Home plus a 'detail' state whose only path is an approved, record-scoped click."""
    site = h.site
    site.pages["home"] = {"id": "home", "title": "Home", "url": TARGET,
                          "controls": [ctl("Archive Alpha", to="detail", record="Alpha", fail="stale" if record_step_fails else None)]}
    site.pages["detail"] = {"id": "detail", "title": "Detail", "url": TARGET + "detail",
                            "controls": [link("Reports", "home", "/reports")]}

    async def seed():
        browser = h.browser_factory(TARGET)
        home = await browser.observe()
        browser.where = "detail"
        detail = await browser.observe()
        session = await h.store.get_record("page_agent", h.identity)
        step = {"stateId": "home", "controlRef": home["controls"][0]["id"], "action": "click", "value": ""}
        session["graph"]["states"] = [{**home, "path": []}, {**detail, "path": [step]}]
        await h.store.put_record("page_agent", h.identity, session)
    return seed()


@sync
async def test_state_reached_by_a_non_inspection_step_needs_approval_and_is_never_auto_replayed():
    h = Harness(explorer=scripted(lambda p: pick(p, "Reports", "detail"), lambda p: decide("finish")))
    await h.start(maxDepth=3)
    await seed_detail_session(h, record_step_fails=True)
    session = await h.advance()
    assert session["status"] == "waiting_for_user" and session["pending"]["purpose"] == "restore"
    assert h.acts() == []                                                # nothing replays before the grant
    await h.agent.respond(h.identity, session["pending"]["id"], "approve")
    session = await h.advance()
    assert session["status"] == "completed", session.get("error")
    assert [a[2] for a in h.acts()] == ["Archive Alpha"]                      # attempted once, then recovery stopped
    assert {"stateId": "detail", "reason": "stale_state"} in session["graph"]["skipped"]
    assert not any(a.startswith("restore:") for a in session["approvals"])      # grant consumed, not reusable
    assert all(i["stateId"] != "detail" for i in h.ai.explore_calls()[-1]["payload"].get("frontier", []))


# ---------------------------------------------------------------- 6. persisted transitions

@sync
async def test_transition_destinations_are_persisted_even_if_the_page_keeps_settling():
    site = Site.standard()
    site.pages["projects_loading"] = {"id": "projects_loading", "title": "Loading", "url": TARGET + "projects",
                                     "controls": [ctl("Loading projects", "status")]}
    site.settle = {"projects": "projects_loading"}
    h = Harness(site=site, explorer=scripted(lambda p: pick(p, "Projects")))
    session = await h.run()
    assert session["status"] == "completed", session.get("error")
    assert edges(session), "expected a recorded transition"
    assert_graph_consistent(h, session)


# ---------------------------------------------------------------- 7. compatibility

@sync
async def test_legacy_session_without_new_fields_still_explores():                      # [guard]
    h = Harness(explorer=scripted(lambda p: pick(p, "Projects")))
    await h.start()
    session = await h.store.get_record("page_agent", h.identity)
    session["options"].pop("maxActions", None)
    for key in ("actionCount", "staleCount", "corrections"):
        session.pop(key, None)
    session["graph"]["edges"].append({"from": "ghost", "to": "ghost-2", "action": {"stateId": "ghost", "controlRef": "x", "action": "click", "value": ""}})
    await h.store.put_record("page_agent", h.identity, session)
    session = await h.advance()
    assert session["status"] == "completed", session.get("error")
    assert {"home", "projects"} <= state_ids(session)


@sync
async def test_stale_approved_decision_is_dropped_not_fatal():
    h = Harness(explorer=scripted(lambda p: pick(p, "Projects")))
    await h.start()
    session = await h.store.get_record("page_agent", h.identity)
    session["approvedDecision"] = decide("interact", "gone-state", "gone-control")
    await h.store.put_record("page_agent", h.identity, session)
    session = await h.advance()
    assert session["status"] == "completed", session.get("error")
    assert "approvedDecision" not in session and {"projects"} <= state_ids(session)


@sync
async def test_published_plan_shape_and_restoration_are_unchanged():                   # [guard]
    from backend.agent_grounding import restoration_steps, validate_restoration
    h = Harness(explorer=scripted(lambda p: pick(p, "Projects")))
    session = await h.run()
    for state in session["graph"]["states"]:
        assert set(state) == {"id", "url", "navigationUrl", "title", "controls", "truncated", "path"}
    nav, add = "home/1", "projects/3"
    step = lambda state, ref, action: {"stateId": state, "controlRef": ref, "action": action, "value": "", "recordBinding": ""}
    draft = {"name": "Open projects", "category": "navigation", "expected": "Projects page offers Add project",
             "expectationSource": "observed", "requirementId": "", "credentialRef": "", "evidence": ["home", "projects"],
             "prerequisites": [], "testData": [], "setupSteps": [], "steps": [step("home", nav, "click")],
             "assertions": [step("projects", add, "check_visible")], "cleanupSteps": []}
    record = await h.store.get_record("page_agent", h.identity)
    record["cases"].append({**draft, "id": "case-1", "draft": draft, "critic": None, "status": "ready", "reasons": []})
    await h.store.put_record("page_agent", h.identity, record)
    saved = await h.agent.publish(h.identity, "case-1", {"reviewed": True})
    plan = copy.deepcopy(saved["plan"])
    expected_digest = plan.pop("digest")
    assert digest(plan) == expected_digest
    assert set(plan) == {"agentVersion", "targetUrl", "case", "graph", "requirements", "allowWrites", "readPostPaths"}
    projects = next(s for s in plan["graph"]["states"] if s["id"] == "projects")
    assert [set(step) - {"inspectionIntent"} for step in projects["path"]] == [{"stateId", "controlRef", "action", "value"}]
    validate_restoration({**draft, "steps": [step("projects", add, "hover")]}, plan["graph"])
    assert [s["controlRef"] for s in restoration_steps({**draft, "steps": [step("projects", add, "hover")]}, plan["graph"])] == [nav]


# ---------------------------------------------------------------- 8. limits stay enforced

@sync
async def test_action_limit_is_enforced():
    h = Harness(site=Site.chain(), explorer=scripted(*[lambda p: pick(p, "Next")] * 5))
    session = await h.run(maxDepth=10, maxActions=2)
    assert session["status"] == "completed", session.get("error")
    assert len(h.acts()) == 2 and len(h.ai.explore_calls()) == 2
    assert "action_limit" in skipped_reasons(session)


@sync
async def test_replayed_steps_count_against_the_action_budget_before_they_run():
    site = projects_only_home(Site.standard())
    h = Harness(site=site, explorer=scripted(
        lambda p: pick(p, "Projects"), lambda p: pick(p, "Add project", intent="inspect_form"), lambda p: pick(p, "Tasks", "projects")))
    session = await h.run(maxDepth=2, maxActions=3)
    assert len(h.acts()) == 2                                            # reopening 'projects' + the click would exceed 3
    assert "action_limit" in skipped_reasons(session) and session["status"] == "completed"


@sync
async def test_explorer_spend_leaves_budget_for_planning():
    h = Harness(site=Site.chain(), tokens=(300, 100), explorer=scripted(*[lambda p: pick(p, "Next")] * 6))
    session = await h.run(maxDepth=10, tokenBudget=1000)
    assert session["status"] == "completed", session.get("error")
    assert len(h.ai.explore_calls()) == 2                                # 2 x 400 reaches 50% of 1000
    assert "explore_token_limit" in skipped_reasons(session)
    assert any(c["role"] == "plan" for c in h.ai.calls)
