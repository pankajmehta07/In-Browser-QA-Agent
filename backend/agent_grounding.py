"""Control and evidence validation, independent of model opinion or site labels."""

import re
from datetime import date
from backend.agent_contracts import Draft, digest
from backend.control_model import allowed_actions, range_error


ASSERTIONS = {"check_visible", "check_hidden", "check_text", "check_contains", "check_value", "check_enabled",
              "check_disabled", "check_checked", "check_unchecked", "check_valid", "check_invalid"}


def grounded_actions(control):
    actions = set(allowed_actions(control)) - {'goto', 'confirm_click'}
    actions.add('hover')
    if control.get('role') in {'status', 'alert', 'paragraph', 'listitem', 'row', 'cell', 'gridcell', 'columnheader', 'generic', 'list', 'table', 'grid'}:
        actions |= {'check_text', 'check_contains'}
    if control.get('role') in {'option', 'menuitem', 'treeitem'}: actions.add('click')
    if control.get('editable'):
        actions -= {'check_value', 'check_valid', 'check_invalid'}
        actions |= {'check_text', 'check_contains'}
    return sorted(actions)


def controls_by_ref(graph):
    return {(state["id"], control["id"]): control for state in graph["states"] for control in state["controls"]}


def requires_record_ownership(step, control, target):
    if not control.get('record') or step['action'] in ASSERTIONS | {'hover'}: return False
    from backend.agent_inspection import inspection_allowed
    return not (control.get('tag') == 'a' and inspection_allowed({**step, 'inspectionIntent': 'navigate'}, control, target))


def restoration_steps(case, graph):
    first = next((step for phase in ('setupSteps', 'steps', 'assertions') for step in case[phase]), None)
    state = next((s for s in graph['states'] if first and s['id'] == first['stateId']), None)
    return (state or {}).get('path', [])


def validate_restoration(case, graph):
    refs = controls_by_ref(graph)
    for step in restoration_steps(case, graph):
        control = refs.get((step['stateId'], step['controlRef']))
        if not control or step_errors(step, control):
            raise ValueError('The saved restoration path no longer matches observed control contracts.')
        if requires_record_ownership(step, control, graph['states'][0]['url']):
            raise ValueError('Existing-record actions in restoration are blocked; construct an independent fixture in the reviewed setup instead.')


def step_errors(step, control):
    action, value = step["action"], step["value"]
    errors = []
    permitted = set(grounded_actions(control))
    if action == 'check_contains' and value == '':
        errors.append('An empty substring cannot discriminate any outcome.')
    if action not in permitted:
        errors.append("Action does not match the observed control contract.")
    if not action.startswith("check_") and control.get("disabled"):
        errors.append("The observed control is disabled.")
    if action == "select" and value not in {item.get(key) for item in control.get("options", []) if not item.get("disabled") for key in ("value", "label", "ref")}:
        errors.append("Choose an observed enabled option.")
    if action == "set_range":
        error = range_error(control, value)
        if error:
            errors.append(error)
    if action == "type" and control.get("type") == "date":
        try:
            if date.fromisoformat(value).isoformat() != value:
                raise ValueError()
        except ValueError:
            errors.append("Date values require a real YYYY-MM-DD date.")
    if action == "press" and value not in {"Enter", "Escape", "Tab", "Space", "Home", "End", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"}:
        errors.append("Keyboard action is outside the supported key set.")
    return errors


def validate_draft(raw, graph, requirements, *, allow_hypothesis=False):
    try:
        case = Draft.model_validate(raw).model_dump()
    except ValueError:
        return ["The case does not match the version-two case schema."]
    errors, refs = [], controls_by_ref(graph)
    states = {item["id"] for item in graph["states"]}
    if not case["name"].strip() or not case["expected"].strip():
        errors.append("Provide a name and expected result.")
    if not case["evidence"] or not set(case["evidence"]) <= states:
        errors.append("Case evidence must reference observed states.")
    if not case["steps"] or not case["assertions"]:
        errors.append("Add test steps and measurable assertions.")
    if case["prerequisites"]:
        errors.append("Resolve prerequisites: " + "; ".join(case["prerequisites"]))
    for item in case['testData']:
        if item['value'] == '{{' + item['name'] + '}}':
            errors.append('Supply a concrete value for ' + item['name'] + '; a self-referencing binding is unresolved input.')
    if len({item['name'] for item in case['testData']}) != len(case['testData']):
        errors.append('Test-data binding names must be unique.')
    if any(re.search(r"password|token|secret|api.?key", item["name"], re.I) and not item["value"].startswith("{{") for item in case["testData"]):
        errors.append("Credentials require encrypted references, not literal test-data values.")
    if case["expectationSource"] == "hypothesis" and not allow_hypothesis:
        errors.append("Confirm the hypothesized expected outcome with the tester.")
    if case["expectationSource"] == "tester_requirement" and not any(
        item["id"] == case["requirementId"] and item.get("confirmed") for item in requirements):
        errors.append("The referenced tester requirement has not been confirmed.")
    for phase in ("setupSteps", "steps", "assertions", "cleanupSteps"):
        for index, step in enumerate(case[phase]):
            control = refs.get((step["stateId"], step["controlRef"]))
            prefix = f"{phase} {index + 1}: "
            if not control:
                errors.append(prefix + "Target is not an observed control in that state.")
                continue
            if step["stateId"] not in case["evidence"]:
                errors.append(prefix + "Include this state in the case evidence.")
            if step.get('recordBinding') and not control.get('record'):
                errors.append(prefix + 'A record binding requires an observed record template, not an ordinary form field.')
            if step.get('recordBinding'):
                data = {item['name']: item['value'] for item in case['testData']}
                binding = step['recordBinding']
                if binding != 'fixture_name' and (not data.get(binding, '').strip() or '{{' in data[binding]):
                    errors.append(prefix + 'Supply a concrete test-data binding for record mutation.')
            if step.get('recordOutcomeBinding'):
                binding = step['recordOutcomeBinding']
                if control.get('role') not in {'list', 'table', 'grid'} or step['action'] not in {'check_visible', 'check_hidden'}:
                    errors.append(prefix + 'A record outcome requires a visibility/absence assertion within an observed list/table container.')
                data = {item['name']: item['value'] for item in case['testData']}
                if binding != 'fixture_name' and (not data.get(binding, '').strip() or '{{' in data[binding]):
                    errors.append(prefix + 'Supply a concrete test-data binding for the record outcome.')
                if step.get('recordBinding'):
                    errors.append(prefix + 'Record outcomes cannot authorize a record mutation binding.')
            errors.extend(prefix + error for error in step_errors(step, control))
            if phase == "assertions" and step["action"] not in ASSERTIONS:
                errors.append(prefix + "An assertion must check an observable outcome, not perform an action.")
    if case["expectationSource"] == "native_constraint":
        native = [step for step in case["assertions"] if step["action"] in {"check_valid", "check_invalid"}]
        if not native or any(not (refs.get((s["stateId"], s["controlRef"]), {}).get("required") or
            refs.get((s["stateId"], s["controlRef"]), {}).get("constraints") or
            refs.get((s["stateId"], s["controlRef"]), {}).get("type") in {"email", "url", "number", "date"}) for s in native):
            errors.append("A native-constraint expectation requires observed HTML constraints and validity assertions.")
    return list(dict.fromkeys(errors))


def draft_advisories(case, graph):
    """Review guidance only: these findings cannot establish business requirements."""
    findings = []
    def add(code, message): findings.append({'code': code, 'message': message})
    interactions = [s for phase in ('setupSteps', 'steps') for s in case.get(phase, []) if s['action'] not in ASSERTIONS]
    assertions = case.get('assertions', [])
    if not interactions: add('checks_only', 'This workflow only checks the current page; it does not exercise a functional change.')
    entered = {(s['stateId'], s['controlRef'], s['value']) for s in interactions if s['action'] == 'type'}
    if any(s['action'] == 'check_value' and (s['stateId'], s['controlRef'], s['value']) in entered for s in assertions):
        add('input_echo', 'An assertion repeats an entered field value; this does not demonstrate persistence.')
    if case.get('outcomeClass') == 'persistence_mutation' and not any(s.get('recordOutcomeBinding') or
            s['action'] in {'check_text', 'check_contains', 'check_hidden'} for s in assertions):
        add('unproven_persistence', 'The assertions do not discriminate the stated record-persistence outcome.')
    preconditions = {(s['stateId'], s['controlRef'], s['action'], s['value']) for s in case.get('setupSteps', []) if s['action'] in ASSERTIONS}
    if assertions and all((s['stateId'], s['controlRef'], s['action'], s['value']) in preconditions for s in assertions):
        add('repeated_precondition', 'Every final assertion repeats a setup check; inspect whether the intended outcome is measured.')
    return findings


def signature(case):
    return digest({key: [{k: v for k, v in step.items() if k not in {'recordBinding', 'recordOutcomeBinding'} or v}
        for step in case[key]] for key in ("setupSteps", "steps", "assertions", "cleanupSteps")})


def redacted(text):
    text = re.sub(r"\b(?:gsk_|sk-)[A-Za-z0-9_-]+\b|Bearer\s+\S+", "[redacted]", str(text), flags=re.I)
    text = re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[email]", text)
    return re.sub(r"(?i)(password|token|secret|api[ _-]?key)(\s*[:=]\s*)\S+", r"\1\2[redacted]", text)[:2000]
