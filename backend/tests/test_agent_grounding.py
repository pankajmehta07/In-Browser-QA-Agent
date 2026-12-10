import pytest

from backend.agent_contracts import Draft


def graph():
    return {"states": [{"id": "s1", "url": "https://example.test/", "controls": [
        {"id": "owner", "name": "Responsible person", "role": "combobox", "tag": "select", "type": "", "disabled": False,
         "options": [{"label": "Ada", "value": "a", "disabled": False}], "constraints": {}},
        {"id": "title", "name": "Title", "role": "textbox", "tag": "input", "type": "text", "required": True,
         "disabled": False, "options": [], "constraints": {}}
    ]}], "edges": [], "skipped": []}


def draft():
    return {"name": "Verify required title", "category": "Validation", "expected": "Empty title is invalid",
        "expectationSource": "native_constraint", "requirementId": "", "evidence": ["s1"], "prerequisites": [],
        "testData": [], "setupSteps": [], "steps": [{"stateId": "s1", "controlRef": "title", "action": "clear", "value": ""}],
        "assertions": [{"stateId": "s1", "controlRef": "title", "action": "check_invalid", "value": ""}], "cleanupSteps": []}


def test_generic_grounding_rejects_fabricated_refs_and_wrong_control_types():
    from backend.agent_grounding import validate_draft
    case = draft()
    assert validate_draft(case, graph(), []) == []
    case["steps"][0].update(controlRef="owner", action="type", value="Grace")
    assert any("action" in issue.lower() for issue in validate_draft(case, graph(), []))
    case["steps"][0].update(action="select")
    assert any("option" in issue.lower() for issue in validate_draft(case, graph(), []))
    case["steps"][0]["controlRef"] = "invented"
    assert any("observed" in issue.lower() for issue in validate_draft(case, graph(), []))


def test_judge_cannot_turn_hypothesis_into_known_requirement():
    from backend.agent_grounding import validate_draft
    case = draft()
    case.update(expectationSource="tester_requirement", requirementId="invented")
    assert any("requirement" in issue.lower() for issue in validate_draft(case, graph(), []))
    case.update(expectationSource="hypothesis")
    assert any("confirm" in issue.lower() for issue in validate_draft(case, graph(), []))


def test_assertions_must_assert_and_evidence_must_exist():
    from backend.agent_grounding import validate_draft
    case = draft(); case["assertions"][0]["action"] = "clear"; case["evidence"] = ["invented"]
    issues = validate_draft(case, graph(), [])
    assert any("assertion" in issue.lower() for issue in issues)
    assert any("evidence" in issue.lower() for issue in issues)


def test_ordinary_fields_cannot_claim_record_ownership_and_self_bindings_need_input():
    from backend.agent_grounding import validate_draft
    case = draft()
    case['testData'] = [{'name': 'customName', 'value': '{{customName}}'}]
    case['steps'][0]['recordBinding'] = 'customName'
    issues = validate_draft(case, graph(), [])
    assert any('record binding' in issue.lower() for issue in issues)
    assert any('customName' in issue and 'value' in issue for issue in issues)
