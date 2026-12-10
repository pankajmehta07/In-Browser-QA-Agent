"""Discovery permission checks. Model intent is necessary, never sufficient."""

import re
from urllib.parse import urlsplit


SENSITIVE = re.compile(
    r"\b(delete|remove|erase|destroy|submit|save|confirm|purchase|buy|pay|checkout|download|upload|unsubscribe)\b"
    r"|log\s*[-_]?\s*out|sign\s*[-_]?\s*out|cancel\s+(order|subscription|payment|booking)", re.I)


def inspection_reason(step, control, target):
    """A stable reason code; only inspection_allowed authorizes dispatch."""
    action, intent = step["action"], step.get("inspectionIntent", "unknown")
    if intent in {"submit", "modify_record"}:
        return "intent_mutation"
    if control.get("candidateOnly") or control.get("unnamed"): return "dom_ambiguous"
    if control.get("disabled"): return "dom_disabled"
    if control.get("submit"): return "dom_submission"
    if control.get("type") in {"password", "file", "submit", "reset"} or control.get("role") in {"switch", "checkbox", "radio"}:
        return "dom_sensitive_control"
    if SENSITIVE.search(control.get("name", "") + " " + control.get("href", "")):
        return "sensitive_name"
    if action == "click" and control.get("tag") == "a" and control.get("href"):
        from backend.agent_browser import origin
        href = control["href"]
        parts = urlsplit(href)
        if parts.scheme not in {"http", "https"} or origin(href) != origin(target) or parts.username or parts.password:
            return "origin_restricted"
        return "allowed" if not control.get("download") and not control.get("inForm") else "dom_form_or_download"
    if control.get("record"): return "record_mutation_risk"
    if action == "click" and (control.get("navigation") or control.get("role") == "tab"):
        return "allowed" if control.get("role") in {"button", "tab", "link"} and not control.get("inForm") else "dom_form_control"
    if intent == "inspect_form" and action == "click":
        return "allowed" if (control.get("role") == "button" and control.get("type") == "button"
                and control.get("inForm") is False and not control.get("dialog")) else "dom_form_control"
    if intent == "inspect_options":
        return "allowed" if (action == "click" and (control.get("role") == "combobox" or control.get("popup") in {"listbox", "menu"})
                or action == "select" and control.get("tag") == "select"
                or action == "click" and control.get("role") == "option") else "dom_option_contract"
    if intent == "dismiss" and action == "click":
        return "allowed" if control.get("role") == "button" and control.get("type") == "button" and bool(control.get("dialog")) else "dom_dismiss_contract"
    return "intent_ambiguous"


def inspection_allowed(step, control, target):
    return inspection_reason(step, control, target) == "allowed"
