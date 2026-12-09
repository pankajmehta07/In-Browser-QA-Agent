"""Observed control contracts shared by the planner and its preflight checks."""

import re
from decimal import Decimal, InvalidOperation
from datetime import date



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
