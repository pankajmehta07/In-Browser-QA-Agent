import re
from urllib.parse import urlsplit


RECHECKS = {
    "page_unreachable": "this page opens successfully",
    "http_error": "this page returns a successful HTTP status",
    "page_unstable": "this page finishes loading without unexpected navigation",
    "missing_title": "this page has a document title",
    "missing_meta_description": "this page has a meta description",
    "missing_canonical": "this page has a canonical URL",
    "h1_count": "this page has exactly one primary heading",
    "missing_og_title": "this page has an Open Graph title",
    "horizontal_overflow": "the mobile page has no horizontal overflow",
    "touch_target_small": "visible touch targets are at least 44 pixels",
    "console_error": "this page has no browser console errors",
    "failed_request": "this page has no failed resource requests",
    "performance_ttfb": "the initial response begins within 800 milliseconds",
    "performance_weight": "the initial page transfers less than 5 MB",
    "performance_lcp": "largest contentful paint is within 2.5 seconds",
    "performance_cls": "cumulative layout shift is at most 0.1",
    "ssl_certificate_error": "this page has a valid TLS certificate",
    "ssl_insecure_transport": "this public page uses HTTPS",
    "ssl_mixed_content": "this page loads no insecure HTTP resources",
    "ssl_password_form_http": "password fields are served over HTTPS",
    "ssl_password_form_insecure_action": "password forms submit only to HTTPS endpoints",
    "security_header_content_security_policy": "the response has a Content-Security-Policy header",
    "security_header_x_content_type_options": "the response has an X-Content-Type-Options header",
    "security_header_referrer_policy": "the response has a Referrer-Policy header",
    "security_header_strict_transport_security": "the response has a Strict-Transport-Security header",
    "security_header_x_frame_options": "the response has frame protection",
    "security_header_cookie_flags": "session cookies have protective flags",
    "security_header_weak_script_policy": "the script policy avoids risky execution sources",
    "security_header_hsts_disabled": "HSTS has a positive max-age",
    "security_content_secret": "this page exposes no credential-like value",
    "security_content_stack": "this page shows no internal stack trace",
    "security_content_source_map": "this page exposes no source map reference",
    "form_required_field": "required fields block empty submission",
    "button_no_effect": "the tested button updates its visible state",
    "session_lost_on_reload": "the signed-in session survives a reload",
    "axe:label": "every form field has an accessible label",
    "axe:link-name": "every link has an accessible name",
    "axe:button-name": "every button has an accessible name",
    "axe:image-alt": "every image has alternative text",
    "axe:color-contrast": "text has sufficient color contrast",
    "axe:document-title": "the document has an accessible title",
    "axe:html-has-lang": "the page declares its language",
    "axe:region": "content is inside landmark regions",
}
RECHECK_BY_TEXT = {text.lower(): rule for rule, text in RECHECKS.items()}
ACTIONS = {
    "goto": ("target",), "navigate": ("target",), "check_url": ("value",),
    "type": ("target", "value"), "clear": ("target",), "click": ("target",),
    "double_click": ("target",), "select": ("target", "value"),
    "confirm_click": ("target", "value"),
    "set_range": ("target", "value"),
    "check": ("target",), "uncheck": ("target",), "press": ("target", "value"),
    "press_escape": (), "hover": ("target",), "wait_for": ("target",),
    "check_visible": ("target",), "check_hidden": ("target",),
    "check_contains": ("target", "value"), "check_page_title": ("value",),
    "check_text": ("target", "value"), "check_value": ("target", "value"),
    "check_enabled": ("target",), "check_disabled": ("target",),
    "check_checked": ("target",), "check_unchecked": ("target",),
    "check_valid": ("target",), "check_invalid": ("target",),
    "check_finding": ("rule", "location"), "check_accessibility_issue": ("target",),
}


def validate_steps(steps):
    if not isinstance(steps, list) or not steps:
        raise ValueError("At least one instruction is required.")
    validated = []
    for index, step in enumerate(steps, 1):
        if not isinstance(step, dict):
            raise ValueError(f"Step {index} must be an object.")
        required = ACTIONS.get(step.get("action"))
        if required is None:
            raise ValueError(f"Step {index} uses unsupported action: {step.get('action')}")
        result = {"action": step["action"]}
        for field in required:
            allow_empty = step["action"] == "check_value" and field == "value"
            if not isinstance(step.get(field), str) or (not allow_empty and not step[field].strip()):
                raise ValueError(f"Step {index} ({step['action']}) requires a non-empty {field}.")
            result[field] = step[field].strip()
        if result["action"] in {"goto", "navigate"}:
            target = result["target"]
            link = re.fullmatch(r"\[[^\]\n]*\]\((https?://[^\s]+)\)", target, re.I)
            if link:
                target = link[1]
            if result["action"] == "navigate" or re.match(r"https?://", target, re.I):
                result.update(action="navigate", target=target)
        if result["action"] == "navigate":
            url = urlsplit(result["target"])
            if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password:
                raise ValueError("Navigation requires an HTTP(S) URL without credentials.")
        if result["action"] == "check_finding":
            rule = result["rule"]
            if (rule not in RECHECKS and not re.fullmatch(r"axe:[a-z0-9-]+", rule)) or not (
                result["location"] == "current" or result["location"].startswith("/")
            ):
                raise ValueError(f"Step {index} uses an unknown finding rule or location.")
        validated.append(result)
    return validated


PATTERNS = [
    (r"open url (https?://\S+)", "navigate", ("target",)),
    (r"check that url contains (.+)", "check_url", ("value",)),
    (r"check that accessibility issue \"(.+)\" is absent", "check_accessibility_issue", ("target",)),
    (r"check that finding (\S+) on (\S+) is resolved", "check_finding", ("rule", "location")),
    (r"go to (.+)", "goto", ("target",)),
    (r"type (.+) into (.+)", "type", ("value", "target")),
    (r"clear (.+)", "clear", ("target",)),
    (r'click (.+) and confirm "(.+)"', "confirm_click", ("target", "value")),
    (r"double click (.+)", "double_click", ("target",)),
    (r"select (.+) from (.+)", "select", ("value", "target")),
    (r"set (.+) to (-?\d+(?:\.\d+)?)", "set_range", ("target", "value")),
    (r"uncheck (.+)", "uncheck", ("target",)),
    (r"check that (.+) is unchecked", "check_unchecked", ("target",)),
    (r"check that (.+) is checked", "check_checked", ("target",)),
    (r"check (?!that\b)(.+)", "check", ("target",)),
    (r"press (.+) in (.+)", "press", ("value", "target")),
    (r"press escape", "press_escape", ()),
    (r"hover over (.+)", "hover", ("target",)),
    (r"wait for (.+)", "wait_for", ("target",)),
    (r"click (?:on )?(.+)", "click", ("target",)),
    (r"check that (.+) is visible", "check_visible", ("target",)),
    (r"check that (.+) is hidden", "check_hidden", ("target",)),
    (r"check that (.+) is enabled", "check_enabled", ("target",)),
    (r"check that (.+) is disabled", "check_disabled", ("target",)),
    (r"check that (.+) is invalid", "check_invalid", ("target",)),
    (r"check that (.+) is valid", "check_valid", ("target",)),
    (r"check that (.+) has text (.+)", "check_text", ("target", "value")),
    (r"check that (.+) equals (.+)", "check_value", ("target", "value")),
    (r"check that page title contains (.+)", "check_page_title", ("value",)),
    (r"check that (.+) contains (.+)", "check_contains", ("target", "value")),
]


def parse_instruction(instruction):
    lines = [line.strip().removesuffix(".") for line in instruction.splitlines() if line.strip()]
    parsed = []
    for line in lines:
        if empty := re.fullmatch(r"check that (.+) is empty", line, re.I):
            parsed.append({"action": "check_value", "target": empty[1], "value": ""})
            continue
        if line.lower().startswith("check that ") and line[11:].lower() in RECHECK_BY_TEXT:
            parsed.append({"action": "check_finding", "rule": RECHECK_BY_TEXT[line[11:].lower()], "location": "current"})
            continue
        if re.search(r"(?:[,;.!?]\s*|\b(?:and|then)\s+)(?:then\s+)?(?:go to|open|navigate|visit|type|enter|fill|click|press|select|check|verify|create|add|submit|log\s*in|sign\s*in)\b", line, re.I):
            raise ValueError(f'Unsupported instruction line: "{line}"')
        found = False
        for pattern, action, fields in PATTERNS:
            match = re.fullmatch(pattern, line, re.I)
            if match:
                if action == "check" and re.search(r"[:]|\b(?:flow|using|with|named|works|working|succeeds)\b", match[1], re.I):
                    break
                parsed.append({"action": action, **dict(zip(fields, match.groups()))})
                found = True
                break
        if not found:
            raise ValueError(f'Unsupported instruction line: "{line}"')
    return validate_steps(parsed)
