"""Evidence-grounded QA objectives and checks for generated test usefulness."""

import json
import re
from datetime import date, timedelta
from backend.record_plan import record_provenance, record_action_matches
from backend.login_design import login_objectives


def qa_objectives(feature, controls):
    if feature == "login":
        return [{"id": key, "intent": intent, "priority": "P1"} for key, intent in login_objectives(controls)]
    catalog = {
        "overview": [("page_scope", "Verify the requested page and its primary controls are available. Do not create, edit, or delete records here.")],
        "create": [("create_fixture", "Create a uniquely named record with observed valid field values; verify the new record appears.")],
        "edit": [("persist_edit", "Create an independent fixture, edit it, save, and verify the changed name or saved field value. Never edit an existing sample record.")],
        "delete": [("delete_fixture", "Create one independent fixture, delete that exact fixture through its observed action, and verify it disappears. Do not repeat the same deletion under different record names.")],
        "filters": [("filter_match", "Create a known fixture and verify it is shown under matching observed filter values."),
                    ("filter_exclude", "Create a known fixture and verify a different observed filter value hides it."),
                    ("filter_reset", "After filtering out the fixture, reset the observed filter and verify the fixture returns.")],
        "validation": [("native_constraint", "Verify an observed required field or HTML boundary. Keep form validation separate from CRUD success cases; do not invent business limits.")],
        "state": [("record_state", "Create a fixture, change its observed checkbox state, and assert the resulting state on that fixture.")],
    }
    objectives = catalog.get(feature, [("verified_workflow", "Verify one observed workflow with an explicit outcome.")])
    if feature == "create" and any(item.get("dialog") and item.get("name", "").casefold() == "cancel" for item in controls):
        objectives = [*objectives, ("discard_draft", "Enter a unique draft record name, use the observed Cancel control, and verify BOTH that the form closes and that the draft record was not created. Opening and closing an unchanged form is not sufficient.")]
    date_fields = [item for item in controls if item.get("type") == "date" and re.search(r"\bedit\b", item.get("dialog", ""), re.I)
                   and not item.get("disabled") and not item.get("readonly")]
    if feature == "edit" and date_fields:
        objectives = [*objectives, ("persist_date", "Set an observed date field with an ISO YYYY-MM-DD date, save, reopen the disposable record, and verify the persisted date. Do not invent past/future business restrictions.")]
        if any(not item.get("required") for item in date_fields):
            objectives = [*objectives, ("clear_date", "Set a date on a disposable record, save, then clear the optional date, save and reopen; verify the value is empty.")]
    return [{"id": key, "intent": intent, "priority": "P1" if feature in ("create", "edit", "delete", "state") else "P2"}
            for key, intent in objectives]


def case_signature(case):
    return json.dumps({key: [{field: step[field] for field in ("action", "target", "value", "rule", "location") if field in step}
                            for step in case.get(key, [])] for key in ("setupSteps", "steps")}, sort_keys=True)


def compile_objective(raw, controls, entry_path, *, today=None):
    """Build known native-form workflows, never guessed selectors or business rules."""
    objective = raw.get("objectiveId")
    if objective not in {"create_fixture", "discard_draft", "persist_edit", "persist_date", "clear_date", "delete_fixture", "record_state", "filter_match", "filter_exclude", "filter_reset"}:
        return None
    name_field = next((item for item in controls if item.get("dialog") and not re.search(r"\bedit\b", item["dialog"], re.I)
        and item.get("role") == "textbox" and item.get("type") in (None, "", "text")
        and re.search(r"\bname\b", item["name"], re.I) and item.get("path")), None)
    if not name_field:
        return None
    dialog = name_field["dialog"]
    entity = re.sub(r"^(add|create|new)\s+", "", dialog, flags=re.I).lower()
    fields = [item for item in controls if item.get("dialog") == dialog]
    submits = [item for item in fields if item.get("role") == "button" and item.get("type") == "submit"]
    if len(submits) != 1:
        return None
    if any(item.get("required") and item["name"] != name_field["name"] and item.get("role") in ("textbox", "spinbutton") for item in fields):
        return None  # More required data needs an explicit, reviewed fixture plan.
    entry = [{"action": "click", "target": item["name"]} for item in entry_path]
    opening = [{"action": "click", "target": item["name"]} for item in name_field["path"]]
    if opening[:len(entry)] == entry:
        opening = opening[len(entry):]
    fixture = "{{fixture_name}}"
    fill = [{"action": "type", "target": name_field["name"], "value": fixture}]
    selections = {}
    for field in fields:
        if field.get("role") != "combobox" or field.get("disabled") or field.get("tag") not in (None, "select"):
            continue
        options = [item for item in field.get("options", []) if not item.get("disabled")]
        if not options:
            return None
        option = next((item for item in options if item["value"] == field.get("value")), options[0])
        selections[field["name"]] = option
        fill.append({"action": "select", "target": field["name"], "value": option["label"] or option["value"]})
    create = [*opening, *fill, {"action": "click", "target": submits[0]["name"]}]
    def record_action(pattern, record_name):
        control = next((item for item in controls if item.get("record") and item.get("role") in ("button", "checkbox")
                        and re.match(pattern, item["name"], re.I)), None)
        return control["name"].replace(control["record"], record_name) if control else None
    def cleanup(record_name):
        delete = record_action(r"^(delete|remove)\b", record_name)
        return [delete_step(record_name), {"action": "check_hidden", "target": record_name}] if delete else []
    def delete_step(record_name):
        target = record_action(r"^(delete|remove)\b", record_name)
        control = next((item for item in controls if item.get("confirmationTemplate") and item.get("record")
                        and item["name"].replace(item["record"], record_name) == target), None)
        return {"action": "confirm_click", "target": target, "value": control["confirmationTemplate"].replace("{{record}}", record_name)} if control else {"action": "click", "target": target}
    result = {**raw, "setupSteps": entry, "cleanupSteps": cleanup(fixture), "_compiledObjective": True}
    if objective == "create_fixture":
        result.update(name=f"Verify {entity} is created with valid observed values", steps=create, assertion={"action": "check_visible", "target": fixture},
                      expected=f'The new record named {fixture} appears after submitting {submits[0]["name"]}.')
    elif objective == "discard_draft":
        cancel = next((item["name"] for item in fields if item.get("role") == "button" and item["name"].casefold() == "cancel"), None)
        if not cancel:
            return None
        result.update(name=f"Verify discarding a populated {entity} draft creates no record", steps=[*opening, fill[0], {"action": "click", "target": cancel},
                      {"action": "check_hidden", "target": name_field["name"]}],
                      assertion={"action": "check_hidden", "target": fixture}, cleanupSteps=[],
                      expected="The populated draft form closes without creating the uniquely named record.")
    else:
        result["setupSteps"] = [*entry, *create, {"action": "check_visible", "target": fixture}]
        if objective in ("persist_date", "clear_date"):
            edit = record_action(r"^edit\b", fixture)
            edit_fields = [item for item in controls if item.get("type") == "date" and re.search(r"\bedit\b", item.get("dialog", ""), re.I)
                           and not item.get("disabled") and not item.get("readonly") and (objective != "clear_date" or not item.get("required"))]
            if not edit or not edit_fields:
                return None
            field = edit_fields[0]
            save = next((item["name"] for item in controls if item.get("type") == "submit" and item.get("dialog") == field["dialog"]), None)
            close = next((item["name"] for item in controls if item.get("dialog") == field["dialog"] and item.get("role") == "button"
                          and item["name"].casefold() in ("cancel", "close")), None)
            if not save or not close:
                return None
            constraints = field.get("constraints", {})
            try:
                chosen = (today or date.today()) + timedelta(days=7)
                minimum = date.fromisoformat(constraints["min"]) if constraints.get("min") else date.min
                maximum = date.fromisoformat(constraints["max"]) if constraints.get("max") else date.max
                if minimum > maximum or constraints.get("step", "1") not in ("", "1", "any"):
                    return None  # Nonstandard day increments need an explicit reviewed date.
                chosen = min(max(chosen, minimum), maximum).isoformat()
            except (ValueError, OverflowError):
                return None
            steps = [{"action": "click", "target": edit}, {"action": "type", "target": field["name"], "value": chosen},
                     {"action": "click", "target": save}, {"action": "click", "target": edit}]
            if objective == "clear_date":
                steps.extend([{"action": "check_value", "target": field["name"], "value": chosen}, {"action": "clear", "target": field["name"]},
                              {"action": "click", "target": save}, {"action": "click", "target": edit}])
            result.update(name=f'Verify {field["name"]} {"can be cleared" if objective == "clear_date" else "persists after saving"}',
                          steps=steps, assertion={"action": "check_value", "target": field["name"], "value": "" if objective == "clear_date" else chosen},
                          cleanupSteps=[{"action": "click", "target": close}, *cleanup(fixture)],
                          expected=f'Reopening the saved {entity} shows {field["name"]} ' + ("empty after clearing the optional date." if objective == "clear_date" else f"equal to {chosen}."))
        elif objective == "persist_edit":
            edit = record_action(r"^edit\b", fixture)
            save = next((item["name"] for item in controls if item.get("type") == "submit" and re.search(r"\bedit\b", item.get("dialog", ""), re.I)), None)
            if not edit or not save:
                return None
            renamed = fixture + "-edited"
            result.update(name=f"Verify renamed {entity} persists after saving", steps=[{"action": "click", "target": edit}, {"action": "type", "target": name_field["name"], "value": renamed},
                          {"action": "click", "target": save}], assertion={"action": "check_visible", "target": renamed},
                          cleanupSteps=cleanup(renamed), expected=f'The saved record appears under its updated name {renamed}.')
        elif objective == "delete_fixture":
            delete = record_action(r"^(delete|remove)\b", fixture)
            if not delete:
                return None
            result.update(name=f"Verify deleting a disposable {entity} removes it from the list", steps=[delete_step(fixture)], assertion={"action": "check_hidden", "target": fixture},
                          cleanupSteps=[], expected="The independently created fixture is no longer visible after its Delete action.")
        elif objective == "record_state":
            checkbox = next((item for item in controls if item.get("role") == "checkbox" and item.get("record")), None)
            if not checkbox:
                return None
            target = checkbox["name"].replace(checkbox["record"], fixture)
            result.update(name=f"Verify the {entity} checkbox state is updated", steps=[{"action": "check", "target": target}], assertion={"action": "check_checked", "target": target},
                          expected="The fixture's observed checkbox is checked after the state-change action.")
        else:
            candidates = []
            for field in controls:
                if field.get("dialog") or field.get("role") != "combobox":
                    continue
                for name, selected in selections.items():
                    if name.casefold() not in field["name"].casefold():
                        continue
                    options = [item for item in field.get("options", []) if not item.get("disabled")]
                    match = next((item for item in options if item["value"] == selected["value"] or item["label"] == selected["label"]), None)
                    other = next((item for item in options if item != match and item["value"] and not re.match(r"^all\b", item["label"], re.I)), None)
                    initial = next((item for item in options if item["value"] == field.get("value")), None)
                    if match and other and initial:
                        candidates.append((field, match, other, initial))
            if not candidates:
                return None
            field, match, other, initial = candidates[0]
            selected = match if objective == "filter_match" else other
            steps = [{"action": "select", "target": field["name"], "value": selected["label"] or selected["value"]}]
            if objective == "filter_reset":
                steps.extend([{"action": "check_hidden", "target": fixture}, {"action": "select", "target": field["name"], "value": initial["label"] or initial["value"]}])
            visible = objective != "filter_exclude"
            title = (f'Verify resetting {field["name"]} restores the {entity}' if objective == "filter_reset" else
                     f'Verify {field["name"]} {"includes a matching" if visible else "hides a non-matching"} {entity}')
            result.update(name=title, steps=steps, assertion={"action": "check_visible" if visible else "check_hidden", "target": fixture},
                cleanupSteps=[{"action": "select", "target": field["name"], "value": initial["label"] or initial["value"]}, *cleanup(fixture)],
                expected=f'The known fixture is {"visible" if visible else "hidden"} after applying the observed {field["name"]} setting.')
    return result


def review_objective(case, feature, controls):
    objective = case.get("objectiveId")
    if not objective:
        return []  # Legacy/manual cases are not reclassified without regeneration.
    allowed = {item["id"] for item in qa_objectives(feature, controls)}
    if objective not in allowed:
        return ["Choose a QA objective belonging to this feature category."]
    steps = case.get("steps", [])
    all_steps = [*case.get("setupSteps", []), *steps]
    provenance = record_provenance(case, controls)
    introduced = provenance["created"] | provenance["drafts"]
    uses_fixture = any(step["action"] == "type" and "{{fixture_name}}" in step.get("value", "") for step in all_steps)
    def own_name(target):
        return (uses_fixture and "{{fixture_name}}" in target) or target in introduced
    fixture_assertions = [step for step in steps if step["action"] in ("check_visible", "check_hidden") and own_name(step.get("target", ""))]
    typed_fixture = bool(provenance["created"]) or any(step["action"] == "type" and "{{fixture_name}}" in step.get("value", "") for step in all_steps)
    if objective == "discard_draft":
        changed = any(step["action"] == "type" and own_name(step.get("value", "")) for step in steps)
        closed = any(step["action"] == "click" and step.get("target", "").casefold() == "cancel" for step in steps)
        absent = any(step["action"] == "check_hidden" for step in fixture_assertions)
        form_closed = any(step["action"] == "check_hidden" and not own_name(step.get("target", "")) for step in steps)
        if not (changed and closed and absent and form_closed):
            return ["Discard-draft coverage must enter disposable data, cancel, verify the form closes, and verify no record was created."]
    elif feature == "create" and not (typed_fixture and any(step["action"] == "check_visible" for step in fixture_assertions)):
        return ["Creation coverage must submit the record's name and verify that same record is visible, not merely that a form is visible. Custom names and {{fixture_name}} are both supported."]
    elif feature == "edit":
        edited = any(step["action"] == "click" and re.match(r"^edit\b", step.get("target", ""), re.I)
                     and ("{{fixture_name}}" in step["target"] or record_action_matches(step["target"], provenance["created"], controls)) for step in steps)
        saved = next((index for index, step in enumerate(steps) if step["action"] == "click" and re.match(r"^(save|update|apply)\b", step.get("target", ""), re.I)), None)
        outcome = saved is not None and any(step["action"] == "check_value" or (step["action"] == "check_visible" and ("{{fixture_name}}-edited" in step.get("target", "") or step.get("target") in provenance["renamed"])) for step in steps[saved + 1:])
        if not (typed_fixture and edited and outcome):
            return ["Edit coverage must create its own fixture, edit that fixture, save, and verify a persisted changed value or renamed record."]
    elif feature == "delete":
        deleted = any(step["action"] in ("click", "confirm_click") and re.match(r"^(delete|remove)\b", step.get("target", ""), re.I)
                      and ("{{fixture_name}}" in step["target"] or record_action_matches(step["target"], provenance["created"], controls)) for step in steps)
        if not (typed_fixture and deleted and any(step["action"] == "check_hidden" for step in fixture_assertions)):
            return ["Delete coverage must create its own fixture, delete that exact fixture, and assert its absence."]
    elif feature == "filters":
        names = {control["name"] for control in controls if not control.get("dialog") and (
            control.get("role") == "combobox" or re.search(r"filter|search", control["name"], re.I))}
        changed = any(step["action"] in ("select", "type", "clear") and step.get("target") in names for step in steps)
        if not (changed and typed_fixture and fixture_assertions):
            return ["Filter coverage must change an observed filter and assert whether a known fixture is included or excluded; cancelling a form does not test filtering."]
    elif feature == "state":
        changed = any(step["action"] in ("check", "uncheck") and ("{{fixture_name}}" in step.get("target", "") or record_action_matches(step.get("target", ""), provenance["created"], controls)) for step in steps)
        asserted = any(step["action"] in ("check_checked", "check_unchecked") and ("{{fixture_name}}" in step.get("target", "") or record_action_matches(step.get("target", ""), provenance["created"], controls)) for step in steps)
        if not (typed_fixture and changed and asserted):
            return ["Record-state coverage must change and assert the observed checkbox on a newly created fixture, not a sample record."]
    elif feature == "overview" and any(step["action"] in ("type", "select", "set_range", "check", "uncheck") for step in all_steps):
        return ["Page/navigation coverage must stay read-only; put CRUD, field validation, and filters in their own categories."]
    return []
