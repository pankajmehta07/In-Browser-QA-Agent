import re
from urllib.parse import parse_qs, urlsplit

from backend.browser_runner import normalize_target_url


ALLOWED_ACTIONS = {"form_validation", "button_click", "sql_injection"}
UNSAFE_BUTTON = re.compile(
    r"\b(delete|remove|archive|purchase|buy|pay|checkout|send|submit|save|create|invite|publish|upload|transfer|confirm|logout|sign out)\b",
    re.I,
)
MUTATING_PATH = re.compile(r"\b(delete|remove|logout|signout|unsubscribe|purchase|pay|transfer|create|update)\b", re.I)


def validate_external_active_scope(target_url, scope):
    target = urlsplit(normalize_target_url(target_url))
    origin = f"{target.scheme}://{target.netloc}"
    if not isinstance(scope, dict) or scope.get("authorized") is not True or scope.get("approved") is not True or scope.get("authorizedOrigin") != origin:
        raise ValueError("Confirm authorization for the exact website origin before an external Active scan.")
    actions = scope.get("allowedActions")
    if not isinstance(actions, list) or not actions or any(action not in ALLOWED_ACTIONS for action in actions):
        raise ValueError("Select at least one supported external Active check.")
    actions = list(dict.fromkeys(actions))
    button_name = scope.get("buttonName", "")
    expected_text = scope.get("expectedText", "")
    button_name = button_name.strip() if isinstance(button_name, str) else ""
    expected_text = expected_text.strip() if isinstance(expected_text, str) else ""
    if "button_click" in actions and (not button_name or len(button_name) > 100 or not expected_text or len(expected_text) > 160 or UNSAFE_BUTTON.search(button_name)):
        raise ValueError("Choose one harmless non-submit button and a visible result to verify.")
    sql_url = scope.get("sqlUrl", "")
    sql_parameter = scope.get("sqlParameter", "")
    sql_url = sql_url.strip() if isinstance(sql_url, str) else ""
    sql_parameter = sql_parameter.strip() if isinstance(sql_parameter, str) else ""
    if "sql_injection" in actions:
        try:
            candidate = urlsplit(sql_url)
            valid_url = normalize_target_url(sql_url)
        except ValueError as error:
            raise ValueError("Enter an exact URL with a GET parameter for the SQL injection check.") from error
        query = parse_qs(candidate.query, keep_blank_values=True)
        if (candidate.scheme not in ("http", "https") or
                f"{candidate.scheme}://{candidate.netloc}" != origin or
                candidate.username or candidate.password or candidate.fragment or
                len(sql_url) > 2048 or not sql_parameter or len(sql_parameter) > 100 or
                len(query.get(sql_parameter, [])) != 1 or valid_url != sql_url):
            raise ValueError("The SQL injection check needs one named GET parameter on the same approved origin.")
        if MUTATING_PATH.search(candidate.path):
            raise ValueError("Choose a read-only GET endpoint for the SQL injection check.")
    return {"authorizedOrigin": origin, "allowedActions": actions,
            "buttonName": button_name, "expectedText": expected_text,
            "sqlUrl": sql_url, "sqlParameter": sql_parameter}
