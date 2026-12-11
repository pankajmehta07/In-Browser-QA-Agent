import pytest

from backend.instructions import parse_instruction, validate_steps


def test_rule_parser_preserves_order_and_values():
    steps = parse_instruction("Go to Login.\nType user@example.com into Email.\nClick Login.\nCheck that Dashboard is visible.")
    assert steps == [
        {"action": "goto", "target": "Login"},
        {"action": "type", "target": "Email", "value": "user@example.com"},
        {"action": "click", "target": "Login"},
        {"action": "check_visible", "target": "Dashboard"},
    ]


def test_finding_recheck_is_structured_and_runnable():
    assert parse_instruction("Check that every image has alternative text.") == [
        {"action": "check_finding", "rule": "axe:image-alt", "location": "current"}
    ]


def test_multi_action_line_requires_llm_instead_of_becoming_one_target():
    with pytest.raises(ValueError, match="Unsupported instruction line"):
        parse_instruction("Log in with user@example.com and create a project named Rudra.")


def test_steps_reject_invented_actions_and_credentials_in_url():
    with pytest.raises(ValueError, match="unsupported action"):
        validate_steps([{"action": "execute_javascript", "target": "alert(1)"}])
    with pytest.raises(ValueError, match="without credentials"):
        validate_steps([{"action": "navigate", "target": "https://user:pass@example.com/"}])


def test_native_field_validity_assertions_are_runnable_instructions():
    assert parse_instruction("Check that Project Name is invalid.\nCheck that Project Name is valid.") == [
        {"action": "check_invalid", "target": "Project Name"},
        {"action": "check_valid", "target": "Project Name"},
    ]


def test_numeric_slider_instructions_are_structured():
    assert parse_instruction("Set Progress (%) to 20.") == [{"action": "set_range", "target": "Progress (%)", "value": "20"}]


@pytest.mark.parametrize("target", [
    "http://127.0.0.1:5173/",
    "[http://127.0.0.1:5173/](http://127.0.0.1:5173/)",
])
def test_go_to_url_is_navigation_not_a_control(target):
    assert parse_instruction(f"Go to {target}.") == [
        {"action": "navigate", "target": "http://127.0.0.1:5173/"}
    ]


def test_saved_goto_url_is_normalized_without_changing_named_navigation():
    assert validate_steps([
        {"action": "goto", "target": "https://example.com/projects"},
        {"action": "goto", "target": "Projects"},
    ]) == [
        {"action": "navigate", "target": "https://example.com/projects"},
        {"action": "goto", "target": "Projects"},
    ]


def test_goto_url_cannot_bypass_credential_validation():
    with pytest.raises(ValueError, match="without credentials"):
        validate_steps([{"action": "goto", "target": "https://user:pass@example.com/"}])
