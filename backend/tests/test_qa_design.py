from backend.qa_design import qa_objectives, review_objective, case_signature


def test_delete_has_one_meaningful_objective_not_three_renamed_records():
    objectives = qa_objectives("delete", [])
    assert len(objectives) == 1
    assert objectives[0]["id"] == "delete_fixture"


def test_filters_reject_a_cancel_form_case_as_off_topic():
    case = {"objectiveId": "filter_match", "steps": [{"action": "click", "target": "Add Task"},
        {"action": "press_escape"}, {"action": "check_hidden", "target": "Task Name"}]}
    issues = review_objective(case, "filters", [{"name": "Filter tasks by status", "role": "combobox", "dialog": ""}])
    assert any("filter" in issue.lower() for issue in issues)


def test_discarding_unchanged_form_is_not_accepted_as_data_integrity_test():
    case = {"objectiveId": "discard_draft", "steps": [{"action": "click", "target": "Add Task"},
        {"action": "click", "target": "Cancel"}, {"action": "check_hidden", "target": "Task Name"}]}
    controls = [{"name": "Cancel", "dialog": "Add Task"}]
    assert review_objective(case, "create", controls)
    case["steps"].insert(1, {"action": "type", "target": "Task Name", "value": "{{fixture_name}}"})
    case["steps"].append({"action": "check_hidden", "target": "{{fixture_name}}"})
    assert not review_objective(case, "create", controls)


def test_same_execution_is_duplicate_even_when_case_titles_differ():
    one = {"name": "Delete Alpha", "steps": [{"action": "click", "target": "Delete task {{fixture_name}}"}]}
    two = {**one, "name": "Delete Beta", "expected": "Different prose"}
    assert case_signature(one) == case_signature(two)


def test_create_success_needs_actual_fixture_assertion_not_only_form_visibility():
    case = {"objectiveId": "create_fixture", "steps": [{"action": "check_visible", "target": "Add Task"}]}
    assert review_objective(case, "create", [])


def test_native_crud_compiler_uses_observed_submit_and_delete_not_invented_buttons():
    from backend.qa_design import compile_objective
    from backend.tests.test_control_model import project_controls
    controls = project_controls() + [{"name": "Delete Alpha", "record": "Alpha", "role": "button", "dialog": ""}]
    raw = {"name": "Verify project creation", "objectiveId": "create_fixture", "cleanupSteps": [{"action": "click", "target": "Confirm Delete"}]}
    result = compile_objective(raw, controls, [{"name": "Projects"}])
    assert result
    assert result["steps"][-1] == {"action": "click", "target": "Create Project"}
    assert result["assertion"] == {"action": "check_visible", "target": "{{fixture_name}}"}
    assert result["cleanupSteps"][0]["target"] == "Delete {{fixture_name}}"
    assert any(step["action"] == "select" and step["target"] == "Project Owner" for step in result["steps"])


def test_compiler_preserves_exact_native_confirmation_and_filter_reset():
    from backend.qa_design import compile_objective
    from backend.tests.test_control_model import project_controls
    from backend.instructions import validate_steps
    controls = project_controls() + [
        {"name": "Delete Alpha", "record": "Alpha", "role": "button", "dialog": "", "confirmationTemplate": "Delete {{record}}?"},
        {"name": "Filter by Project Owner", "role": "combobox", "dialog": "", "value": "all", "options": [
            {"label": "All owners", "value": "all"}, {"label": "Neev Badu", "value": "neev"}, {"label": "Maya Chen", "value": "maya"}]}]
    compiled = compile_objective({"name": "Filter reset", "objectiveId": "filter_reset"}, controls, [{"name": "Projects"}])
    assert compiled["steps"][-1] == {"action": "select", "target": "Filter by Project Owner", "value": "All owners"}
    assert compiled["cleanupSteps"][1] == {"action": "confirm_click", "target": "Delete {{fixture_name}}", "value": "Delete {{fixture_name}}?"}
    assert validate_steps([*compiled["setupSteps"], *compiled["steps"], compiled["assertion"], *compiled["cleanupSteps"]])


def test_compiler_does_not_invent_unknown_required_business_data():
    from backend.qa_design import compile_objective
    from backend.tests.test_control_model import project_controls
    controls = project_controls() + [{"name": "Account number", "role": "textbox", "required": True, "dialog": "Create Project"}]
    assert compile_objective({"objectiveId": "create_fixture"}, controls, []) is None


def date_controls(required=False):
    from backend.tests.test_control_model import project_controls
    return project_controls() + [{"name": "Cancel", "role": "button", "dialog": "Edit Project", "type": "button"}] + [
        {"name": "Due date", "role": "textbox", "tag": "input", "type": "date", "dialog": dialog,
         "required": required, "constraints": {}, "path": []}
        for dialog in ("Create Project", "Edit Project")]


def test_date_objectives_only_cover_observed_editable_fields_and_optional_clear():
    ids = {item["id"] for item in qa_objectives("edit", date_controls())}
    assert {"persist_date", "clear_date"} <= ids
    assert "clear_date" not in {item["id"] for item in qa_objectives("edit", date_controls(required=True))}
    assert "persist_date" not in {item["id"] for item in qa_objectives("edit", [])}


def test_date_compiler_reopens_record_to_assert_persistence_and_clearing():
    from backend.qa_design import compile_objective
    from backend.instructions import validate_steps
    from datetime import date
    for objective in ("persist_date", "clear_date"):
        result = compile_objective({"objectiveId": objective}, date_controls(), [], today=date(2026, 11, 6))
        assert result
        assert result["steps"][-1] == {"action": "click", "target": "Edit {{fixture_name}}"}
        assert result["assertion"] == {"action": "check_value", "target": "Due date", "value": "2026-11-13" if objective == "persist_date" else ""}
        assert result["cleanupSteps"][0] == {"action": "click", "target": "Cancel"}
        assert validate_steps([*result["setupSteps"], *result["steps"], result["assertion"]])


def test_date_compiler_respects_observed_bounds_without_inventing_business_limits():
    from backend.qa_design import compile_objective
    from datetime import date
    controls = date_controls()
    for field in controls:
        if field.get("type") == "date":
            field["constraints"] = {"min": "2026-12-01", "max": "2026-12-10"}
    result = compile_objective({"objectiveId": "persist_date"}, controls, [], today=date(2026, 11, 6))
    assert result["assertion"]["value"] == "2026-12-01"
