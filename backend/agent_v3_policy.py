"""Deterministic v3 scope checks. Models cannot authorize their own operations."""

import re
from urllib.parse import urlsplit

from backend.agent_contracts import public_url
from backend.agent_inspection import inspection_reason
from backend.agent_v3_contracts import AuthorizationScope, exact_origin


HIGH_IMPACT = re.compile(r"\b(pay|purchase|checkout|transfer|unsubscribe|publish|send|invite|message)\b", re.I)
MUTATION_HINT = re.compile(r"\b(delete|remove|save|submit|confirm|reset|logout|signout)\b", re.I)
ASSETS = {"stylesheet", "script", "image", "font", "media"}


def connection_summary(pages=(), blocked=(), redirects=()):
    """Shared diagnostic shape; connectivity evidence is not an application bug verdict."""
    return {"authenticationRequired": any(p.get("status") in {401, 403} for p in pages),
            "blockedDependencies": list(blocked)[-50:], "redirects": list(redirects)[-20:],
            "coverage": "partial", "networkIsolation": "browser_policy_not_os_sandbox"}


def scope_object(scope):
    return scope if isinstance(scope, AuthorizationScope) else AuthorizationScope.model_validate(scope)


def request_reason(scope, url, method, resource_type):
    scope = scope_object(scope)
    try:
        parts = urlsplit(url)
        if parts.username or parts.password:
            return "credentials_in_destination"
        where = exact_origin(f"{parts.scheme}://{parts.netloc}")
    except ValueError:
        return "unsupported_destination"
    if resource_type == "document":
        if where not in scope.navigationOrigins:
            return "navigation_not_authorized"
    elif where not in scope.navigationOrigins + scope.apiOrigins:
        return "public_asset" if method == "GET" and resource_type in ASSETS else "dependency_not_authorized"
    if method in {"GET", "HEAD", "OPTIONS"}:
        return "allowed"
    endpoint = public_url(url)
    if method == "POST" and endpoint in scope.readPostEndpoints:
        return "allowed"
    return "allowed" if scope.profile == "workflow" and "submit" in scope.permittedActions else "write_request_blocked"


def action_reason(scope, action, control, value="", owned=()):
    scope = scope_object(scope)
    if action.startswith("check_") or action in {"hover", "scroll"}:
        return "allowed"
    if control.get("disabled") or control.get("readonly"):
        return "control_unavailable"
    if control.get("candidateOnly") or control.get("unnamed"):
        return "ambiguous_control"
    if HIGH_IMPACT.search(control.get("name", "") + " " + control.get("formAction", "")):
        return "high_impact_action"
    if control.get("record") and control.get("record") not in owned:
        if not (control.get("tag") == "a" and action == "click"):
            return "record_not_owned"
    if control.get("record") and control.get("record") in owned and "fixture" not in scope.permittedActions:
        return "fixture_changes_not_authorized"
    if control.get("tag") == "a" and action == "click":
        if MUTATION_HINT.search(control.get("href", "")) or HIGH_IMPACT.search(control.get("href", "")):
            return "unsafe_navigation_action"
        return request_reason(scope, control.get("href", ""), "GET", "document")
    if control.get("type") == "file":
        return "unsupported_upload"
    if control.get("type") == "password":
        return "allowed" if "authenticate" in scope.permittedActions else "credentials_not_authorized"
    if scope.profile == "workflow":
        return "allowed" if "submit" in scope.permittedActions else "action_not_authorized"
    if action in {"type", "clear"} and control.get("role") in {"textbox", "combobox", "spinbutton"}:
        return "allowed" if "search" in scope.permittedActions else "search_not_authorized"
    search = control.get("searchForm") is True
    if search and (action == "click" or action == "press" and value == "Enter"):
        return "allowed" if "search" in scope.permittedActions else "search_not_authorized"
    if MUTATION_HINT.search(control.get("name", "")):
        return "submission_not_authorized"
    for intent in ("navigate", "inspect_form", "inspect_options", "dismiss"):
        if inspection_reason({"action": action, "inspectionIntent": intent}, control, scope.navigationOrigins[0]) == "allowed":
            return "allowed"
    return "action_not_authorized"
