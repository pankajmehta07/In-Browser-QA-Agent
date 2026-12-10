import pytest
from jsonschema import Draft202012Validator

from backend.page_agent import _validate_case, _case_schema
from backend.page_agent import PageAgentService
from backend.tests.test_page_agent import MemoryStore


def project_controls():
    page = {"id": "projects", "name": "Projects", "role": "button", "tag": "button", "dialog": "", "path": []}
    create = {"id": "create", "name": "Create Project", "role": "button", "tag": "button", "type": "button", "dialog": "", "path": [page]}
    edit = {"id": "edit", "name": "Edit Alpha", "role": "button", "tag": "button", "dialog": "", "record": "Alpha", "path": [page]}
    return [page, create, edit,
        {"id": "submit", "name": "Create Project", "role": "button", "tag": "button", "type": "submit", "dialog": "Create Project", "path": [page, create]},
        {"id": "name", "name": "Project Name", "role": "textbox", "tag": "input", "type": "text", "dialog": "Create Project", "path": [page, create]},
        {"id": "owner", "name": "Project Owner", "role": "combobox", "tag": "select", "dialog": "Create Project", "path": [page, create],
         "options": [{"label": "Neev Badu", "value": "neev"}, {"label": "Maya Chen", "value": "maya"}]},
        {"id": "progress", "name": "Progress (%)", "role": "slider", "tag": "input", "type": "range", "dialog": "Create Project", "path": [page, create],
         "constraints": {"min": "0", "max": "100", "step": "1"}},
        {"id": "save", "name": "Save Project", "role": "button", "tag": "button", "type": "submit", "dialog": "Edit Project", "path": [page, edit]},
    ]


def test_date_contract_exposes_iso_format_and_rejects_impossible_dates():
    from backend.control_model import interaction_contract, plan_control_errors
    control = {"name": "Due date", "role": "textbox", "tag": "input", "type": "date", "constraints": {}}
    assert interaction_contract(control)["inputType"] == "date"
    assert plan_control_errors({"steps": [{"action": "type", "target": "Due date", "value": "2026-02-30"}]}, [control])
    assert not plan_control_errors({"steps": [{"action": "type", "target": "Due date", "value": "2026-11-13"}]}, [control])
    assert not plan_control_errors({"steps": [{"action": "check_value", "target": "Due date", "value": ""}]}, [control])


def test_dropdown_slider_and_wrong_form_submit_cannot_be_marked_ready():
    case = _validate_case({"name": "Bad generated case", "expected": "Project created", "steps": [
        {"action": "click", "target": "Projects"}, {"action": "click", "target": "Create Project"},
        {"action": "type", "target": "Project Owner", "value": "Test Owner"},
        {"action": "type", "target": "Progress (%)", "value": "20"},
        {"action": "click", "target": "Save Project"},
        {"action": "check_visible", "target": "Projects"}], "cleanupSteps": []}, project_controls())
    assert case["status"] == "needs_input"
    assert any("dropdown" in reason.lower() and "Project Owner" in reason for reason in case["reasons"])
    assert any("slider" in reason.lower() for reason in case["reasons"])
    assert any("Save Project" in reason and "Create Project" in reason for reason in case["reasons"])


def test_step_contract_pairs_controls_with_actions_and_observed_options():
    from backend.control_model import plan_control_errors
    step = _case_schema(project_controls())["properties"]["cases"]["items"]["properties"]["steps"]["items"]
    validator = Draft202012Validator(step)
    def errors(action, target, value):
        return plan_control_errors({"setupSteps": [{"action": "click", "target": "Create Project"}],
            "steps": [{"action": action, "target": target, "value": value}]}, project_controls())
    assert errors("type", "Project Owner", "Test Owner")
    assert errors("select", "Project Owner", "Test Owner")
    assert validator.is_valid({"action": "select", "target": "Project Owner", "value": "Neev Badu"})
    assert not errors("select", "Project Owner", "Neev Badu")
    assert errors("type", "Progress (%)", "20")
    assert validator.is_valid({"action": "set_range", "target": "Progress (%)", "value": "20"})
    assert not errors("set_range", "Progress (%)", "20")


def test_input_issues_identify_exact_step_options_and_correction():
    case = _validate_case({"name": "Review project", "expected": "", "steps": [
        {"action": "click", "target": "Create Project"},
        {"action": "type", "target": "Project Owner", "value": "Test Owner"},
        {"action": "click", "target": "Save Project"},
        {"action": "check_visible", "target": "Projects"}]}, project_controls())
    owner = next(issue for issue in case["inputIssues"] if issue.get("target") == "Project Owner")
    assert owner["group"] == "steps" and owner["stepIndex"] == 1
    assert owner["category"] == "correction"
    assert owner["suggestedAction"] == "select"
    assert owner["options"] == [{"label": "Neev Badu", "value": "neev"}, {"label": "Maya Chen", "value": "maya"}]
    submit = next(issue for issue in case["inputIssues"] if issue.get("target") == "Save Project")
    assert submit["suggestedTarget"] == "Create Project"
    expected = next(issue for issue in case["inputIssues"] if issue["field"] == "expected")
    assert expected["category"] == "input"


def test_observed_selection_transition_blocks_writing_disabled_slider():
    from backend.control_model import plan_control_issues
    controls = project_controls() + [{"id": "status", "name": "Status", "role": "combobox", "tag": "select",
        "dialog": "Create Project", "options": [{"label": "Complete", "value": "Complete"}]}]
    states = [{"dialog": "Create Project", "controlName": "Status", "option": {"label": "Complete", "value": "Complete"},
        "effects": [{"name": "Progress (%)", "disabled": True, "value": "100"}]}]
    groups = {"steps": [{"action": "click", "target": "Create Project"},
        {"action": "select", "target": "Status", "value": "Complete"},
        {"action": "set_range", "target": "Progress (%)", "value": "100"}]}
    issues = plan_control_issues(groups, controls, states)
    issue = next(item for item in issues if item["code"] == "disabled_by_selection")
    assert issue["stepIndex"] == 2 and "Complete" in issue["message"]
    assert issue["suggestedAction"] == "check_value"
    groups["steps"][2]["action"] = "check_value"
    assert not plan_control_issues(groups, controls, states)


def test_legacy_snapshots_detect_dependency_without_assuming_from_status_names():
    from backend.control_model import plan_control_issues
    controls = project_controls()
    controls.append({"id": "status", "name": "Status", "role": "combobox", "tag": "select", "dialog": "Create Project",
        "path": [controls[0], controls[1]], "options": [{"label": "Locked", "value": "locked"}, {"label": "Editable", "value": "editable"}]})
    states = [{"trigger": "Create Project: Status = Locked", "fields": [{"name": "Progress (%)", "disabled": True, "value": "75"}]},
              {"trigger": "Create Project: Status = Editable", "fields": [{"name": "Progress (%)", "disabled": False, "value": "75"}]}]
    steps = [{"action": "click", "target": "Create Project"}, {"action": "select", "target": "Status", "value": "locked"},
             {"action": "set_range", "target": "Progress (%)", "value": "20"}]
    issues = plan_control_issues({"steps": steps}, controls, states)
    assert issues[0]["code"] == "disabled_by_selection"
    assert "suggestedAction" not in issues[0]
    steps.insert(2, {"action": "select", "target": "Status", "value": "editable"})
    assert not plan_control_issues({"steps": steps}, controls, states)


@pytest.mark.asyncio
async def test_old_conversation_gets_field_guidance_without_regeneration():
    store = MemoryStore()
    service = PageAgentService(store, object())
    session = await service.create("http://127.0.0.1:5173/", "Test Projects")
    session.update(status="completed", controls=project_controls(), cases=[{
        "id": "legacy", "name": "Legacy draft", "expected": "Owner selected", "status": "needs_input",
        "steps": [{"action": "click", "target": "Create Project"},
                  {"action": "type", "target": "Project Owner", "value": "Test Owner"},
                  {"action": "check_visible", "target": "Project Owner"}]}])
    await store.put_record("page_agent", session["id"], session)
    result = await service.get(session["id"])
    issue = next(item for item in result["cases"][0]["inputIssues"] if item["target"] == "Project Owner")
    assert issue["stepIndex"] == 1
    assert issue["options"][0]["label"] == "Neev Badu"


@pytest.mark.asyncio
async def test_llm_understands_observed_controls_before_drafting_tests():
    phases = []

    class Ai:
        api_key = "test"

        async def generate(self, task, payload, schema, **kwargs):
            phases.append(payload.get("phase", "draft"))
            if payload.get("phase") == "understand":
                owner = next(item for item in payload["elements"] if item["name"] == "Project Owner")
                assert owner["kind"] == "dropdown"
                assert owner["options"][0]["label"] == "Neev Badu"
                assert "type" not in owner["actions"]
                return {"value": {"elements": {item["id"]: "Purpose grounded in observed controls" for item in payload["elements"]}}, "metadata": {"model": "mock"}}
            return {"value": {"summary": "One case", "cases": [{"name": "Projects visible", "expected": "Projects visible",
                "steps": [{"action": "check_visible", "target": "Projects"}], "setupSteps": [], "cleanupSteps": []}]}, "metadata": {"model": "mock"}}

    async def discover(session, approved=None):
        return {"url": session["targetUrl"], "controls": project_controls(), "states": [], "coverage": {}}

    service = PageAgentService(MemoryStore(), Ai(), discover=discover)
    session = await service.create("http://127.0.0.1:5173/", "Test Projects")
    result = await service.advance(session["id"])
    assert phases == ["understand", "draft"]
    owner = next(item for item in result["elementModel"] if item["name"] == "Project Owner")
    assert owner["purpose"] == "Purpose grounded in observed controls"
    assert owner["actions"] and "type" not in owner["actions"]
