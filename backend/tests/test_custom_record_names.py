from backend.page_agent import _validate_case
from backend.tests.test_control_model import project_controls
from backend.page_agent import PageAgentService
from backend.tests.test_page_agent import MemoryStore
import pytest


def controls():
    return project_controls() + [
        {"name": "Delete Alpha", "record": "Alpha", "role": "button", "risk": "write"},
        {"name": "Cancel", "role": "button", "dialog": "Create Project"},
        {"name": "Project Name", "role": "textbox", "type": "text", "dialog": "Edit Project"},
    ]


def custom_case():
    return {"name": "Create my project", "expected": "Improve UI appears", "featureId": "create", "objectiveId": "create_fixture",
            "setupSteps": [{"action": "click", "target": "Projects"}], "steps": [
                {"action": "click", "target": "Create Project"},
                {"action": "type", "target": "Project Name", "value": "Improve UI"},
                {"action": "click", "target": "Create Project"},
                {"action": "check_visible", "target": "Improve UI"}], "cleanupSteps": []}


def test_fixed_name_is_allowed_and_duplicate_risk_is_a_warning():
    result = _validate_case(custom_case(), controls())
    assert result["status"] == "ready", result["reasons"]
    assert result["steps"][1]["value"] == "Improve UI"
    assert any("duplicate" in warning.lower() for warning in result["warnings"])


def test_cleanup_accepts_only_created_name_with_an_observed_action_template():
    raw = custom_case()
    raw["cleanupSteps"] = [{"action": "click", "target": "Delete Improve UI"}, {"action": "check_hidden", "target": "Improve UI"}]
    assert _validate_case(raw, controls())["status"] == "ready"
    raw["cleanupSteps"][0]["target"] = "Delete unrelated project"
    result = _validate_case(raw, controls())
    assert result["status"] == "needs_input"
    assert any("unrelated project" in reason for reason in result["reasons"])


def test_custom_name_does_not_make_a_missing_submit_or_wrong_assertion_valid():
    raw = custom_case()
    raw["steps"].pop(2)
    assert _validate_case(raw, controls())["status"] == "needs_input"
    raw = custom_case()
    raw["steps"][-1]["target"] = "{{fixture_name}}"
    assert _validate_case(raw, controls())["status"] == "needs_input"
    raw = custom_case()
    raw["steps"][-1]["target"] = "Create Project"
    assert _validate_case(raw, controls())["status"] == "needs_input"


def test_existing_name_collision_cannot_be_used_as_a_new_cleanup_fixture():
    raw = custom_case()
    raw["steps"][1]["value"] = "Alpha"
    raw["steps"][-1]["target"] = "Alpha"
    raw["cleanupSteps"] = [{"action": "click", "target": "Delete Alpha"}]
    assert _validate_case(raw, controls())["status"] == "needs_input"


def test_assertion_before_name_is_introduced_and_arbitrary_typed_text_stay_unobserved():
    raw = custom_case()
    raw["steps"].insert(0, {"action": "check_visible", "target": "Improve UI"})
    assert _validate_case(raw, controls())["status"] == "needs_input"
    raw = custom_case()
    raw["steps"][1]["target"] = "Project Owner"
    assert _validate_case(raw, controls())["status"] == "needs_input"


def test_fixed_name_edit_and_delete_objectives_match_the_created_record():
    base = custom_case()
    for feature, objective, steps in [
        ("delete", "delete_fixture", [{"action": "click", "target": "Delete Improve UI"}, {"action": "check_hidden", "target": "Improve UI"}]),
        ("edit", "persist_edit", [{"action": "click", "target": "Edit Improve UI"}, {"action": "type", "target": "Project Name", "value": "Improve UI updated"},
                                    {"action": "click", "target": "Save Project"}, {"action": "check_visible", "target": "Improve UI updated"}]),
    ]:
        raw = {**base, "featureId": feature, "objectiveId": objective, "setupSteps": base["setupSteps"] + base["steps"], "steps": steps}
        result = _validate_case(raw, controls())
        assert result["status"] == "ready", result["reasons"]


def test_unsaved_draft_name_can_be_checked_absent_after_cancel():
    raw = custom_case()
    raw["objectiveId"] = "discard_draft"
    raw["steps"] = [*raw["steps"][:2], {"action": "click", "target": "Cancel"},
                    {"action": "check_hidden", "target": "Project Name"}, {"action": "check_hidden", "target": "Improve UI"}]
    assert _validate_case(raw, controls())["status"] == "ready"


@pytest.mark.asyncio
async def test_existing_custom_draft_loses_obsolete_placeholder_errors_on_reload():
    store = MemoryStore()
    raw = {**custom_case(), "id": "draft", "status": "needs_input", "reasons": [
        "Unobserved target: Improve UI", "Use {{fixture_name}} for a unique disposable record name.",
        "Creation coverage must create a disposable fixture and assert that exact record is visible, not merely that a form is visible."]}
    await store.put_record("page_agent", "session", {"id": "session", "targetUrl": "http://127.0.0.1:5173/", "controls": controls(), "cases": [raw]})
    session = await PageAgentService(store, None).get("session")
    assert session["cases"][0]["status"] == "ready"
    assert not session["cases"][0]["reasons"]


@pytest.mark.asyncio
@pytest.mark.parametrize("old_message", ["{{fixture_name}} must be used for the record name.", "Use fixture_name for a unique disposable record name."])
async def test_older_naming_recommendations_do_not_block_a_valid_custom_draft(old_message):
    store = MemoryStore()
    raw = {**custom_case(), "id": "draft", "status": "needs_input", "reasons": [old_message]}
    await store.put_record("page_agent", "session", {"id": "session", "targetUrl": "http://127.0.0.1:5173/", "controls": controls(), "cases": [raw]})
    session = await PageAgentService(store, None).get("session")
    assert session["cases"][0]["status"] == "ready"
    assert not session["cases"][0]["reasons"]


@pytest.mark.asyncio
async def test_generation_prompt_explicitly_allows_custom_names():
    store = MemoryStore()
    captured = []
    class Ai:
        async def generate(self, task, payload, schema, **options):
            captured.append(payload)
            return {"value": {"cases": []}, "metadata": {}}
    service = PageAgentService(store, Ai())
    session = await service.create("http://127.0.0.1:5173/", "Test Projects")
    session.update(stage="design", controls=controls(), states=[], features=[{"id": "create", "label": "Creation"}])
    await store.put_record("page_agent", session["id"], session)
    await service.advance(session["id"])
    assert captured
    assert "optional" in captured[0]["namingRules"].lower()
    assert "custom record names are allowed" in captured[0]["namingRules"].lower()
    assert "Record workflows use {{fixture_name}};" not in captured[0]["instruction"]
