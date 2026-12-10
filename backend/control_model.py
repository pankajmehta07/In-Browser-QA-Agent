"""Observed control contracts shared by the planner and its preflight checks."""

import re
from decimal import Decimal, InvalidOperation
from datetime import date
from backend.record_plan import record_provenance


def control_names(control, record_names=()):
    names = {control.get("name", "")}
    if control.get("record"):
        for fixture in ("{{fixture_name}}", "{{fixture_name}}-edited", *record_names):
            names.add(control["name"].replace(control["record"], fixture))
    return names - {""}


def control_kind(control):
    role, tag, kind = control.get("role"), control.get("tag"), control.get("type")
    if tag == "select" or role == "combobox":
        return "dropdown" if tag in (None, "select") else "custom dropdown"
    if role == "slider" or kind == "range":
        return "slider"
    if role in ("checkbox", "switch") or kind == "checkbox":
        return "checkbox"
    if role == "radio" or kind == "radio":
        return "radio"
    if role in ("textbox", "spinbutton") or tag in ("input", "textarea"):
        return "text field"
    return role or "unknown"


def allowed_actions(control):
    kind = control_kind(control)
    actions = {"check_visible", "check_hidden"}
    if kind not in ("heading", "unknown"):
        actions |= {"check_enabled", "check_disabled"}
    if kind == "text field":
        actions |= {"type", "clear", "press", "check_value", "check_valid", "check_invalid"}
    elif kind == "dropdown":
        actions |= {"select", "press", "check_value", "check_valid", "check_invalid"}
    elif kind == "slider":
        actions |= {"set_range", "press", "check_value", "check_valid", "check_invalid"}
    elif kind == "checkbox":
        actions |= {"check", "uncheck", "check_checked", "check_unchecked"}
    elif kind == "radio":
        actions |= {"check", "check_checked", "check_unchecked"}
    elif kind in ("button", "link", "tab", "custom dropdown"):
        actions |= {"click", "goto"}
        if control.get("confirmationTemplate"):
            actions.add("confirm_click")
    elif kind == "heading":
        actions |= {"goto", "check_text", "check_contains"}
    if control.get("readonly"):
        actions -= {"type", "clear", "select", "set_range", "check", "uncheck"}
    return sorted(actions)


def interaction_contract(control):
    return {"id": control.get("id"), "name": control.get("name"), "kind": control_kind(control),
        "dialog": control.get("dialog", ""), "inputType": control.get("type", ""), "actions": allowed_actions(control),
        **({"valueFormat": "YYYY-MM-DD; clear to remove an optional date"} if control.get("type") == "date" else {}),
        "options": [option for option in control.get("options", []) if not option.get("disabled")],
        "constraints": control.get("constraints", {}), "required": control.get("required", False),
        "disabled": control.get("disabled", False),
        "path": [part["name"] for part in control.get("path", [])]}


def ground_step_schema(step_schema, controls):
    if not any(control.get("role") for control in controls):
        return step_schema
    # Provider strict schemas cannot express overlapping action/target unions.
    # Enforce their relationships in plan_control_errors after generation.
    actions = {action for control in controls for action in allowed_actions(control)} | {"press_escape"}
    properties = dict(step_schema["properties"])
    properties["action"] = {"type": "string", "enum": sorted(actions & set(properties["action"]["enum"]))}
    return {**step_schema, "properties": properties}


def range_error(control, value):
    try:
        constraints = control.get("constraints", {})
        minimum = Decimal(constraints.get("min") or "0")
        maximum = Decimal(constraints.get("max") or "100")
        step = Decimal(constraints.get("step") or "1")
        desired = Decimal(value)
        if not all(number.is_finite() for number in (minimum, maximum, step, desired)):
            raise InvalidOperation
        if not minimum <= desired <= maximum or step <= 0 or (desired - minimum) % step:
            return f'Choose {control["name"]} between {minimum} and {maximum}, in steps of {step}.'
    except (InvalidOperation, ValueError, TypeError):
        return f'{control["name"]} needs a numeric value matching its observed range.'
    return None


def _selection_effects(states, control, value):
    option = next((item for item in control.get("options", []) if value in (item["label"], item["value"])), None)
    if not option:
        return []
    effects = []
    for state in states or []:
        if (state.get("dialog") == control.get("dialog") and state.get("controlName") == control["name"]
                and value in (state.get("option", {}).get("label"), state.get("option", {}).get("value"))):
            effects.extend(state.get("effects", []))
    # Older discoveries stored named snapshots rather than structured transitions.
    # Infer a dependency only when the field's disabled state varies across options.
    if not effects and control.get("path"):
        prefix = f'{control["path"][-1]["name"]}: {control["name"]} = '
        snapshots = [state for state in states or [] if state.get("trigger", "").startswith(prefix) and state.get("fields")]
        selected = next((state for state in snapshots if state["trigger"] == prefix + option["label"]), None)
        if selected:
            for field in selected["fields"]:
                variants = {item.get("disabled") for state in snapshots for item in state["fields"] if item["name"] == field["name"]}
                if field["name"] != control["name"] and variants == {True, False}:
                    effects.append(field)
    return effects


def plan_control_issues(groups, controls, states=None):
    errors = []
    active_dialog = ""
    field_states = {}
    provenance = record_provenance(groups, controls)
    for phase in ("setupSteps", "steps", "cleanupSteps"):
        for index, step in enumerate(groups.get(phase, []), 1):
            action, target = step["action"], step.get("target", "")
            created_names = provenance["before"][phase, index - 1][0]
            prefix = f"{phase} {index}: "
            def issue(code, message, control=None, **details):
                errors.append({"code": code, "category": "correction", "field": "step", "group": phase,
                    "stepIndex": index - 1, "target": target, "message": prefix + message,
                    "options": [option for option in (control or {}).get("options", []) if not option.get("disabled")],
                    **details})
            if action == "press_escape":
                active_dialog = ""
                field_states = {}
                continue
            matching = [control for control in controls if target.casefold() in {name.casefold() for name in control_names(control, created_names)}]
            interactive = action in ("click", "confirm_click", "goto", "type", "clear", "select", "set_range", "press", "check", "uncheck",
                                     "check_value", "check_valid", "check_invalid", "check_enabled", "check_disabled", "check_checked", "check_unchecked")
            scoped = [control for control in matching if control.get("dialog", "") == active_dialog]
            if interactive and matching and not scoped and any(control.get("dialog") for control in matching):
                dialogs = sorted({control.get("dialog") for control in matching if control.get("dialog")})
                submits = [control["name"] for control in controls if control.get("dialog") == active_dialog and control.get("type") == "submit"]
                issue("wrong_form", f'"{target}" belongs to {", ".join(dialogs)}; {active_dialog or "the page"} is open.'
                      + (f' Use the observed submit button: {", ".join(submits)}.' if submits else " Open the correct form first."),
                      **({"suggestedTarget": submits[0]} if len(submits) == 1 and any(item.get("type") == "submit" for item in matching) else {}))
            candidates = scoped or matching
            if not candidates:
                continue
            known = [control for control in candidates if control.get("role")]
            current = field_states.get(target, {})
            if action in ("type", "clear", "select", "set_range", "press", "check", "uncheck") and current.get("disabled"):
                message = f'"{target}" is disabled after {current["cause"]}.'
                matches = str(current.get("value")) == str(step.get("value"))
                issue("disabled_by_selection", message + (f' Its value is already {current["value"]}; verify the value instead of setting it.'
                    if matches else " Choose an observed state that enables this field before changing it."),
                    **({"suggestedAction": "check_value"} if matches else {}))
            if known and action not in {item for control in known for item in allowed_actions(control)}:
                control = known[0]
                kind = control_kind(control)
                options = ", ".join(option["label"] for option in control.get("options", []) if not option.get("disabled"))
                preferred = "select" if kind == "dropdown" else "set_range" if kind == "slider" else None
                issue("wrong_action", f'"{target}" is a {kind}. '
                      + (f'Choose an available option with Select, not {action}.' if kind == "dropdown" else
                         f'Use {preferred or ", ".join(allowed_actions(control))}, not {action}.')
                      + (f" Available options: {options}." if options else ""), control,
                      **({"suggestedAction": preferred} if preferred else {}))
            if action == "select":
                options = {str(option[key]) for control in candidates for option in control.get("options", [])
                           if not option.get("disabled") for key in ("label", "value")}
                if options and step.get("value") not in options:
                    issue("invalid_option", f'"{step.get("value")}" is not an available option for {target}. Choose an observed option.', candidates[0])
                for effect in _selection_effects(states, candidates[0], step.get("value")):
                    field_states[effect["name"]] = {**effect, "cause": f'{target} = {step["value"]}'}
            if action == "set_range":
                control = next((control for control in candidates if control_kind(control) == "slider"), None)
                if control and (error := range_error(control, step.get("value"))):
                    issue("invalid_range", error, control)
            if action in ("type", "check_value") and any(control.get("type") == "date" for control in candidates) and step.get("value"):
                value = step["value"]
                try:
                    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                        raise ValueError
                    date.fromisoformat(value)
                except ValueError:
                    issue("invalid_date", f'"{target}" needs a real calendar date in YYYY-MM-DD format, for example 2026-11-13.', candidates[0])
            if action in ("click", "confirm_click", "goto"):
                control = (scoped or candidates)[0]
                if control.get("type") == "submit" or re.match(r"^(cancel|close)\b", target, re.I):
                    active_dialog = ""
                    field_states = {}
                else:
                    opened = [item["dialog"] for item in controls if item.get("dialog") and item.get("path")
                              and target.casefold() in {name.casefold() for name in control_names(item["path"][-1], created_names)}]
                    if opened:
                        active_dialog = opened[0]
                        field_states = {}
    return errors


def plan_control_errors(groups, controls, states=None):
    return list(dict.fromkeys(issue["message"] for issue in plan_control_issues(groups, controls, states)))
