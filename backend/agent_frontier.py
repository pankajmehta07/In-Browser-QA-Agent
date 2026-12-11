"""Deterministic exploration bookkeeping: branch depth, frontier and decision grounding.

Pure functions over the persisted graph (see docs/exploration-contract.md). Nothing here
touches the browser or a model, so the rules are unit-testable and replayable.
"""

import re

from backend.agent_contracts import DEFAULT_MAX_ACTIONS, digest
from backend.agent_grounding import grounded_actions
from backend.agent_inspection import inspection_allowed

MAX_FRONTIER_STATES = 3
MAX_FRONTIER_CONTROLS = 8
MAX_CORRECTIONS = 3          # corrective Explorer requests per session (one per decision)
MAX_STALE = 3                # stale-evidence recoveries per session
EXPLORE_TOKEN_SHARE = 0.5    # Explorer may spend at most this share of tokenBudget; the rest is for planning
EXPLORABLE_ROLES = {"link", "button", "tab", "combobox", "menuitem", "option"}
INSPECTION_INTENTS = ("navigate", "inspect_form", "inspect_options", "dismiss")


def branch_depth(state):
    """Interactions needed to reopen the state from the target URL (its canonical path length)."""
    return len(state.get("path") or [])


def state_by_id(graph, state_id):
    return next((s for s in graph["states"] if s["id"] == state_id), None)


def explorable(control, target):
    """Worth offering for autonomous exploration: it would pass the existing inspection policy."""
    return (not control.get("disabled") and control.get("role") in EXPLORABLE_ROLES
            and any(inspection_allowed({"action": "click", "inspectionIntent": intent}, control, target)
                    for intent in INSPECTION_INTENTS))


def action_identity(graph, action):
    state = state_by_id(graph, action.get('stateId'))
    control = next((c for c in (state or {}).get('controls', []) if c['id'] == action.get('controlRef')), {})
    identity = digest({k: control.get(k) for k in ('frameUrl', 'frameName', 'selector', 'name', 'role', 'type')}) if state and state.get('structuralKey') else action.get('controlRef')
    value = action.get('value', '')
    option = next((o for o in control.get('options', []) if o.get('ref') == value), None)
    return ((state or {}).get('structuralKey', action.get('stateId')), identity, action.get('action'),
        digest(option['value']) if option else value)


def attempted(graph, action):
    return any(action_identity(graph, previous) == action_identity(graph, action)
        for previous in [*graph.get("attempts", []), *(e.get("action", {}) for e in graph["edges"])])


def frontier(graph, current_id, target, max_depth):
    """Other observed, expandable, non-stale states that still have untried controls."""
    stale = {i["stateId"] for i in graph["skipped"] if i.get("reason") == "stale_state" and i.get("stateId")}
    denied = {i["controlRef"] for i in graph["skipped"] if i.get("controlRef") and i.get("reason") in {"permission_denied", "stale_control"}}
    result = []
    latest = {s.get('structuralKey', s['id']): s['id'] for s in graph['states']}
    for _, state in sorted(enumerate(graph["states"]), key=lambda pair: (branch_depth(pair[1]), pair[0])):
        if latest[state.get('structuralKey', state['id'])] != state['id']: continue
        current = state_by_id(graph, current_id)
        if state["id"] == current_id or state["id"] in stale or branch_depth(state) >= max_depth or (
                current and current.get('structuralKey') and current.get('structuralKey') == state.get('structuralKey')):
            continue
        offers = []
        for control in state["controls"]:
            if control["id"] in denied or not explorable(control, target):
                continue
            base = {"stateId": state["id"], "controlRef": control["id"]}
            untried = [o.get("ref", o.get("value", "")) for o in control.get("options", []) if not o.get("disabled")
                and not attempted(graph, {**base, "action": "select", "value": o.get("ref", o.get("value", ""))})]
            if control.get("tag") == "select":
                if not untried: continue
            elif attempted(graph, {**base, "action": "click", "value": ""}): continue
            offers.append({key: value for key, value in control.items() if key in {
                "id", "name", "role", "tag", "type", "disabled", "readonly", "required", "constraints", "dialog", "popup", "inForm", "submit"}})
            offers[-1]["options"] = [{"label": o["label"], "value": o.get("ref", ""), "disabled": o.get("disabled", False)} for o in control.get("options", [])]
            offers[-1]['actions'] = grounded_actions(control)
            if control.get("tag") == "select": offers[-1]["untriedOptions"] = untried
            if len(offers) == MAX_FRONTIER_CONTROLS:
                break
        if offers:
            result.append({"stateId": state["id"], "title": state.get("title", ""), "url": state.get("url", ""),
                           "depth": branch_depth(state), "controls": offers})
            if len(result) == MAX_FRONTIER_STATES:
                break
    return result


# ---- rules-first exploration ----------------------------------------------------------------------
# Deterministic, zero-token choices for the obvious read-only inspections. They pass the same
# inspection policy as model decisions and add their own narrower allowlist, because the policy
# treats intent as necessary-not-sufficient and rules have no model judgment about a button's purpose.

RULES_FIRST_MODEL_CALLS = 3   # model Explorer requests allowed once rules have nothing left to inspect
GOAL_STOPWORDS = {"the", "and", "for", "with", "all", "any", "possible", "test", "tests", "testing", "case", "cases",
    "page", "pages", "tab", "tabs", "go", "goto", "check", "verify", "validate", "functionality", "feature", "features",
    "functional", "create", "generate", "write", "make", "please", "this", "that", "its", "into", "from", "each", "every",
    "screen", "section", "view", "site", "website", "app", "application", "using", "about", "should", "can", "new"}
FORM_OPENER = re.compile(r"\b(add|new|create|edit|open|view|details?|filters?|show|more|options|expand|compose|search)\b", re.I)


def _stem(word):
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def goal_terms(goal):
    return {_stem(w) for w in re.findall(r"[^\W\d_]{3,}", (goal or "").casefold())} - {_stem(w) for w in GOAL_STOPWORDS}


def matches(text, terms):
    return bool(terms) and bool(terms & {_stem(w) for w in re.findall(r"[^\W\d_]{3,}", (text or "").casefold())})


def _navigational(control):
    return bool(control.get("navigation")) or control.get("role") in {"tab", "link"}


def _in_scope(graph, state, terms, anchored):
    """Goal-relevant region: reached through, or titled by, a goal term. Without such anchors: the start page."""
    refs = {(s["id"], c["id"]): c for s in graph["states"] for c in s["controls"]}
    steps = [refs.get((step.get("stateId"), step.get("controlRef")), {}) for step in state.get("path") or []]
    if anchored:
        return matches(state.get("title", "") + " " + state.get("url", ""), terms) or any(matches(c.get("name", ""), terms) for c in steps)
    return not any(_navigational(c) for c in steps)


def rule_decision(graph, current, leaf, target, goal, max_depth):
    """Next read-only inspection chosen without a model, or None when only judgment calls remain."""
    terms = goal_terms(goal)
    stale = {i["stateId"] for i in graph["skipped"] if i.get("reason") == "stale_state" and i.get("stateId")}
    denied = {i["controlRef"] for i in graph["skipped"] if i.get("controlRef") and i.get("reason") in {"permission_denied", "stale_control"}}
    latest = {s.get('structuralKey', s['id']): s['id'] for s in graph['states']}
    refs = {(s["id"], c["id"]): c for s in graph["states"] for c in s["controls"]}
    # Navigation, form openers and dropdowns repeat in every derived state (an open menu is a new state);
    # once one has been used, using its twin elsewhere reveals nothing new.
    followed = {(c.get("name"), c.get("role"), e["action"].get("action")) for e in graph["edges"]
        for c in [refs.get((e["action"].get("stateId"), e["action"].get("controlRef")), {})] if c}
    anchored = any(_navigational(c) and matches(c.get("name", ""), terms) for s in graph["states"] for c in s["controls"]) \
        or any(matches(s.get("title", "") + " " + s.get("url", ""), terms) for s in graph["states"])
    candidates = []
    for order, state in enumerate(graph["states"]):
        is_current = state["id"] == current["id"]
        if (is_current and leaf) or (not is_current and (latest[state.get('structuralKey', state['id'])] != state['id']
                or state["id"] in stale or branch_depth(state) >= max_depth
                or (current.get('structuralKey') and current.get('structuralKey') == state.get('structuralKey')))):
            continue
        scoped = _in_scope(graph, state, terms, anchored)
        for control in state["controls"]:
            if control["id"] in denied or control.get("disabled"):
                continue
            relevant = matches(control.get("name", ""), terms)
            base = {"stateId": state["id"], "controlRef": control["id"]}
            if control.get("tag") == "select":
                options = [o for o in control.get("options", []) if not o.get("disabled") and o.get("ref", o.get("value"))]
                tried = any(attempted(graph, {**base, "action": "select", "value": o.get("ref", o.get("value", ""))}) for o in options)
                step = {**base, "action": "select", "value": options[-1].get("ref", options[-1].get("value", "")) if options else ""}
                tried = tried or (control.get("name"), control.get("role"), "select") in followed
                if scoped and options and not tried and inspection_allowed({**step, "inspectionIntent": "inspect_options"}, control, target):
                    candidates.append(((3, not is_current, branch_depth(state), order), step, "inspect_options", control))
                continue
            click = {**base, "action": "click", "value": ""}
            if attempted(graph, click):
                continue
            if (control.get("name"), control.get("role"), "click") in followed:
                continue
            if relevant and _navigational(control) and inspection_allowed({**click, "inspectionIntent": "navigate"}, control, target):
                candidates.append(((0, not is_current, branch_depth(state), order), click, "navigate", control))
            elif (scoped or relevant) and FORM_OPENER.search(control.get("name", "")) \
                    and inspection_allowed({**click, "inspectionIntent": "inspect_form"}, control, target):
                candidates.append(((1 if relevant else 2, not is_current, branch_depth(state), order), click, "inspect_form", control))
            elif (scoped or relevant) and (control.get("role") == "combobox" or control.get("popup") in {"listbox", "menu"}) \
                    and inspection_allowed({**click, "inspectionIntent": "inspect_options"}, control, target):
                candidates.append(((3, not is_current, branch_depth(state), order), click, "inspect_options", control))
    if not candidates:
        return None
    _, step, intent, control = min(candidates, key=lambda item: item[0])
    return {"action": "interact", "stateId": step["stateId"], "controlRef": step["controlRef"], "value": step["value"],
            "question": "", "reason": f"rules: {intent}", "intent": intent, "inputKind": "clarification",
            "interaction": step["action"]}


def model_explorer_calls(session):
    return sum(1 for u in session["usage"] if u.get("role") == "explore")


def decision_error(decision, current, leaf, front):
    """State and control must come from one offered entry. Enums cannot express this pairing."""
    if decision["action"] in {"finish", "ask"}:
        return None
    offered = {item["stateId"]: {c["id"] for c in item["controls"]} for item in front}
    if not leaf:
        offered[current["id"]] = {c["id"] for c in current["controls"]}
    if decision["stateId"] not in offered:
        return "state_not_offered"
    if decision["controlRef"] not in offered[decision["stateId"]]:
        return "control_not_in_state"
    return None


def approved_error(decision, graph, max_depth):
    """A user-approved decision survives only while its state and control are still on record."""
    state = state_by_id(graph, decision.get("stateId"))
    if not state or not any(c["id"] == decision.get("controlRef") for c in state["controls"]):
        return "unobserved"
    if any(i.get("stateId") == state["id"] and i.get("reason") == "stale_state" for i in graph["skipped"]):
        return "stale_state"
    return "depth_limit" if branch_depth(state) >= max_depth else None


def explorer_tokens(session):
    return sum(0 if u.get("cacheHit") else (u.get("inputTokens", 0) + u.get("outputTokens", 0)) or u.get("reservedTokens", 0)
               for u in session["usage"] if u.get("role") == "explore")


def exploration_limit(session):
    options = session["options"]
    if session.get("actionCount", 0) >= options.get("maxActions", DEFAULT_MAX_ACTIONS):
        return "action_limit"
    if explorer_tokens(session) >= EXPLORE_TOKEN_SHARE * options.get("tokenBudget", 50000):
        return "explore_token_limit"
    return None
