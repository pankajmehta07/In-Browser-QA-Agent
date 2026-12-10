"""Login coverage grounded in observed fields and tester-confirmed outcomes."""

import re


LOGIN_OBJECTIVES = [
    ("login_success", "Valid username and valid password"),
    ("login_wrong_password", "Valid username and invalid password"),
    ("login_wrong_username", "Invalid username and valid password"),
    ("login_both_invalid", "Invalid username and invalid password"),
    ("login_empty_username", "Empty username and valid password"),
    ("login_empty_password", "Valid username and empty password"),
    ("login_both_empty", "Both credential fields empty"),
]


def login_goal(goal):
    return bool(re.search(r"\b(log[ -]?in|sign[ -]?in|authentication)\b", goal, re.I))


def login_form(controls):
    passwords = [c for c in controls if c.get("type") == "password" and not c.get("disabled")]
    users = [c for c in controls if c.get("role") == "textbox" and c.get("type") in (None, "", "text", "email")
             and re.search(r"email|user.?name|login.?id", c["name"], re.I) and not c.get("disabled")]
    submits = [c for c in controls if c.get("role") == "button" and re.fullmatch(r"log[ -]?in|sign[ -]?in", c["name"], re.I)]
    return {"username": users[0], "password": passwords[0], "submit": submits[0]} if len(passwords) == len(users) == len(submits) == 1 else None


def login_objectives(controls):
    form = login_form(controls)
    return LOGIN_OBJECTIVES + ([("login_invalid_email", "Malformed email is blocked by native validation")] if form and form["username"].get("type") == "email" else [])


def login_targets(session):
    config = session.get("loginConfig", {})
    return [config[key] for key in ("successTarget", "errorTarget") if config.get(key)]


def build_login_cases(controls, config):
    form = login_form(controls)
    if not form:
        raise ValueError("Identify one username field, password field, and login button before designing login tests.")
    user, password, submit = (form[key]["name"] for key in ("username", "password", "submit"))
    matrix = [("login_success", "{{login_username}}", "{{login_password}}", None),
              ("login_wrong_password", "{{login_username}}", "{{login_invalid_password}}", None),
              ("login_wrong_username", "{{login_invalid_username}}", "{{login_password}}", None),
              ("login_both_invalid", "{{login_invalid_username}}", "{{login_invalid_password}}", None),
              ("login_empty_username", "", "{{login_password}}", form["username"] if form["username"].get("required") else None),
              ("login_empty_password", "{{login_username}}", "", form["password"] if form["password"].get("required") else None),
              ("login_both_empty", "", "", next((form[key] for key in ("username", "password") if form[key].get("required")), None))]
    if form["username"].get("type") == "email":
        matrix.append(("login_invalid_email", "not-an-email", "{{login_password}}", form["username"]))
    titles = dict(login_objectives(controls))
    cases = []
    for objective, username_value, password_value, native in matrix:
        steps = [{"action": "type", "target": target, "value": value} for target, value in ((user, username_value), (password, password_value)) if value]
        steps.append({"action": "click", "target": submit})
        target = config.get("successTarget" if objective == "login_success" else "errorTarget", "")
        assertion = {"action": "check_invalid", "target": native["name"]} if native else {"action": "check_visible", "target": target}
        steps.append(assertion)
        expected = f'{native["name"]} blocks submission through observed HTML validation.' if native else (
            f'Login shows "{target}".' if target else "Confirm the visible rejection message before running this case.")
        cases.append({"name": "Verify login: " + titles[objective].lower(), "category": "Authentication", "featureId": "login", "objectiveId": objective,
                      "priority": "P1", "testType": "Validation" if native else "Functional", "expected": expected,
                      "setupSteps": [{"action": "clear", "target": user}, {"action": "clear", "target": password}], "steps": steps,
                      "cleanupSteps": [], "_compiledObjective": True})
    return cases
