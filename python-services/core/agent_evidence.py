"""Immutable in-memory graph revisions and model-visible reference contracts."""

import copy
import json

from core.agent_contracts import Decision, strict_schema
from core.agent_frontier import branch_depth, decision_error, frontier
from core.agent_grounding import grounded_actions


def remember(graph, observation, path):
    previous = next((state for state in graph["states"] if state["id"] == observation["id"]), None)
    if previous is not None:
        return copy.deepcopy(previous)
    canonical = next((state.get("path", []) for state in graph["states"]
                      if state.get("structuralKey") == observation.get("structuralKey")), path)
    saved = {**copy.deepcopy(observation), "path": copy.deepcopy(canonical)}
    graph["states"].append(saved)
    return copy.deepcopy(saved)


def compact_control(control):
    fields = ("id", "name", "role", "tag", "type", "disabled", "readonly", "required", "constraints", "dialog", "popup", "inForm", "submit", "navigation", "unnamed", "candidateOnly", "omittedOptions")
    result = {key: control[key] for key in fields if key in control}
    result["actions"] = grounded_actions(control)
    result["options"] = [{"label": item["label"], "value": item.get("ref", ""), "disabled": item.get("disabled", False)}
                         for item in control.get("options", [])[:50]]
    return result


def decision_payload(graph, current, goal, max_depth, *, max_bytes=18000):
    if not 1024 <= max_bytes <= 18000:
        raise ValueError("Evidence request must remain within 1-18 KiB")
    payload = {"format": "discovery-v1", "goal": goal, "currentLeaf": branch_depth(current) >= max_depth,
        "observations": [{"id": current["id"], "url": current["url"], "title": current.get("title", ""),
                          "controls": [compact_control(control) for control in current["controls"]]}],
        "frontier": frontier(graph, current["id"], current.get("navigationUrl", current["url"]), max_depth),
        "omittedControls": 0}
    def size():
        return len(json.dumps(payload, ensure_ascii=True).encode())
    while size() > max_bytes:
        # Evidence omitted by compaction cannot authorize a model decision.
        candidates = [entry["controls"] for entry in payload["frontier"] if entry["controls"]]
        if candidates:
            candidates[-1].pop()
        elif payload["observations"][0]["controls"]:
            payload["observations"][0]["controls"].pop()
        else:
            raise ValueError("Goal or required context exceeds the evidence ceiling; narrow the request")
        payload["omittedControls"] += 1
    payload["frontier"] = [item for item in payload["frontier"] if item["controls"]]
    return payload


def decision_schema(payload):
    schema = strict_schema(Decision)
    current = [] if payload["currentLeaf"] else payload["observations"]
    schema["properties"]["stateId"]["enum"] = [*[state["id"] for state in current], *[state["stateId"] for state in payload["frontier"]], ""]
    schema["properties"]["controlRef"]["enum"] = [*dict.fromkeys(control["id"] for item in [*current, *payload["frontier"]] for control in item["controls"]), ""]
    return schema


def validate_decision(raw, payload):
    decision = Decision.model_validate(raw).model_dump()
    error = decision_error(decision, payload["observations"][0], payload["currentLeaf"], payload["frontier"])
    if error:
        raise ValueError(error)
    return decision


def planning_payload(graph, *, max_bytes=6500, evidence_ids=None):
    selected = [state for state in graph['states'] if evidence_ids is None or state['id'] in evidence_ids]
    payload = {'format': 'planning-evidence-v1', 'observations': [
        {'id': state['id'], 'url': state['url'], 'title': state.get('title', ''),
         'controls': [compact_control(c) for c in state['controls']]} for state in selected],
        'transitions': [{'from': edge['from'], 'to': edge['to'], 'action': edge['action']['action']}
                        for edge in graph['edges'][-10:]], 'omittedControls': 0, 'omittedStates': 0}
    def size(): return len(json.dumps(payload, ensure_ascii=True).encode())
    while size() > max_bytes:
        controls = [state['controls'] for state in payload['observations'] if state['controls']]
        if controls:
            max(controls, key=len).pop()
            payload['omittedControls'] += 1
        elif payload['observations']:
            payload['observations'].pop(0)
            payload['omittedStates'] += 1
        elif payload['transitions']:
            payload['transitions'].pop(0)
        else: raise ValueError('Required planning evidence exceeds the payload ceiling.')
    return payload
