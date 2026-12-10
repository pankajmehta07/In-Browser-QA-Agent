from backend.page_discovery import _normalize, classify_control, select_target


def test_discovery_requires_approval_for_existing_record_mutations():
    assert classify_control({"role": "button", "name": "Delete", "type": "button", "record": "Apollo"}) == "write"
    assert classify_control({"role": "button", "name": "Save changes", "type": "submit", "record": "Apollo"}) == "write"
    assert classify_control({"role": "button", "name": "Create Project", "type": "button", "record": ""}) == "safe"
    assert classify_control({"role": "link", "name": "Projects", "type": "", "record": ""}) == "safe"


def test_nested_snapshot_keeps_a_stable_control_path():
    trigger = {"id": "trigger", "role": "button", "name": "Create Project", "selector": "#create", "record": ""}
    snapshot = {"url": "http://127.0.0.1:5173/projects", "controls": [
        {"role": "textbox", "name": "Project Name", "selector": "#name", "record": "", "href": ""}]}
    controls = _normalize(snapshot, [trigger])
    assert controls[0]["path"] == [trigger]
    assert controls[0]["id"]


def test_named_tab_is_selected_before_feature_exploration():
    controls = [
        {"id": "dashboard", "role": "button", "name": "Dashboard", "navigation": True},
        {"id": "projects", "role": "button", "name": "Projects", "navigation": True},
        {"id": "create", "role": "button", "name": "Create Project", "navigation": False},
    ]
    assert select_target(controls, "Go to Projects Tab and create Test Cases Fully")["id"] == "projects"
    assert select_target(controls, "Test the project page")["id"] == "projects"
    assert select_target(controls, "Test this page") is None


def test_ambiguous_named_pages_are_not_silently_chosen():
    controls = [{"id": name, "role": "tab", "name": name, "navigation": True}
                for name in ("Projects", "Archived Projects")]
    assert select_target(controls, "Test Archived Projects page")["id"] == "Archived Projects"
