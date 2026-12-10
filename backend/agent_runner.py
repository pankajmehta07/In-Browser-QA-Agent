"""Execution of immutable grounded plans. No natural-language parsing or plan repair."""

import copy
import os
import re
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from backend.agent_browser import BrowserObserver
from backend.agent_contracts import digest, public_url
from backend.agent_grounding import ASSERTIONS, controls_by_ref, validate_draft, redacted, validate_restoration, restoration_steps, requires_record_ownership


async def execute_grounded(test, input_data, store):
    plan = copy.deepcopy(test["plan"])
    expected_digest = plan.pop("digest", None)
    if digest(plan) != expected_digest:
        raise ValueError("The saved plan digest does not match its reviewed contents.")
    if plan.get('targetUrl', test['targetUrl']) != test['targetUrl']:
        raise ValueError('Review and republish the grounded plan before changing its target URL.')
    experimental = plan.get("executionMode") == "draft"
    if experimental:
        stored = await store.get_record("agent_draft_run", test["id"])
        if (not stored or stored["plan"]["digest"] != expected_digest or plan.get("executionReviewed") is not True
                or plan.get("draftRunId") != test["id"]):
            raise ValueError("Draft execution requires an authorized immutable snapshot.")
        if not await store.get_record("page_agent", plan["sourcePageAgentId"]):
            raise ValueError("The source conversation was deleted; this draft trial will not run.")
    errors = validate_draft(plan["case"], plan["graph"], plan["requirements"], allow_hypothesis=experimental)
    if errors: raise ValueError("Review the saved grounded case: " + " ".join(errors))
    validate_restoration(plan['case'], plan['graph'])
    target = test["targetUrl"]
    origin = f"{urlsplit(target).scheme}://{urlsplit(target).netloc}"
    if plan["allowWrites"] and origin not in {o.strip() for o in os.getenv("AGENT_ALLOWED_ORIGINS", "").split(",")}:
        raise ValueError("The staging write authorization is no longer configured.")
    saved = await store.read_secret("session:" + origin) if test.get("useSavedSession") else None
    if test.get("useSavedSession") and not saved: raise ValueError("Set up a saved session for this origin before running.")
    case, graph = plan["case"], plan["graph"]
    expectation_confirmed = case["expectationSource"] in {"tester_requirement", "native_constraint"}
    credentials = await store.read_secret(case["credentialRef"]) if case.get("credentialRef") else {}
    if case.get("credentialRef") and not credentials:
        raise ValueError("Encrypted test credentials are unavailable; supply them again before running.")
    refs = controls_by_ref(graph)
    outcomes = []
    count = int(input_data.get('reruns') or test.get("reruns", 1))
    if count not in range(1, 6): raise ValueError("Repeat count must be between one and five.")
    for repeat in range(count):
        values = {item["name"]: item["value"] for item in case["testData"]}
        values.update(input_data.get("variables") or {})
        values.update(credentials or {})
        if not all(isinstance(k, str) and isinstance(v, str) for k, v in values.items()): raise ValueError("Variables must be string bindings.")
        values.setdefault("fixture_name", "QA-Agent-" + uuid.uuid4().hex[:12])
        record_keys = {step.get(key) for phase in ("setupSteps", "steps", "assertions", "cleanupSteps")
            for step in case[phase] for key in ('recordBinding', 'recordOutcomeBinding')} - {"", None}
        record_names = {values[key] for key in record_keys if key in values} | {values["fixture_name"]}
        def bind(text):
            def replace(match):
                if match[1] not in values: raise ValueError("Supply the required binding: " + match[1])
                return values[match[1]]
            return re.sub(r"\{\{([A-Za-z]\w*)\}\}", replace, text)
        started = time.monotonic()
        result = {"status": "passed", "testStatus": "passed", "cleanupStatus": "not_configured", "steps": [],
            "targetUrl": public_url(target), "testId": test["id"], "testRevision": test.get("revision"), "planDigest": expected_digest,
            "parser": {"source": "grounded_llm_plan", "agentVersion": 2}, "runNumber": repeat + 1,
            "bugReports": [], "failureEvidence": []}
        if experimental:
            result.update(name=case["name"], experimental=True, executionMode="draft", draftRunId=test["id"],
                sourcePageAgentId=plan["sourcePageAgentId"], sourcePageAgentCaseId=plan["sourcePageAgentCaseId"],
                expectationConfirmed=expectation_confirmed, expectationSource=case["expectationSource"], observations=[])
        owned, candidates, submitted = set(), {}, set()
        async with BrowserObserver(target, storage_state=saved, read_posts=plan.get("readPostPaths", []), readonly=not plan["allowWrites"],
            headless=os.getenv("QA_HEADLESS", "false").lower() in {"true", "1", "yes"}) as browser:
            async def capture(phase, entry):
                directory = Path(__file__).resolve().parent.parent / "server" / "data" / "screenshots"
                directory.mkdir(parents=True, exist_ok=True)
                filename = "agent-v2-failure-" + uuid.uuid4().hex + ".png"
                try:
                    await browser.page.screenshot(path=str(directory / filename), full_page=True)
                    screenshot = {"urlPath": "/screenshots/" + filename}
                    result.setdefault("screenshot", screenshot)
                    result["failureEvidence"].append({"phase": phase, "step": entry, "screenshot": screenshot})
                except Exception:
                    result["failureEvidence"].append({"phase": phase, "step": entry, "screenshotUnavailable": True})

            async def phase(name, steps):
                for index, original in enumerate(steps):
                    began = time.monotonic()
                    control = copy.deepcopy(refs[(original["stateId"], original["controlRef"])])
                    step = {**original, "value": bind(original["value"])}
                    entry = {"name": f"{step['action']} {control['name']}", "action": step["action"], "target": control["name"],
                        "phase": name, "controlRef": original["controlRef"], "stateId": original["stateId"], "status": "passed"}
                    try:
                        binding = step.get("recordBinding")
                        outcome_binding = step.get('recordOutcomeBinding')
                        if outcome_binding:
                            value = values.get(outcome_binding, '')
                            if not value.strip(): raise ValueError('Supply a concrete record outcome binding.')
                            step['boundOutcomeName'] = value
                        if binding:
                            value = values.get(binding)
                            if not value or not control.get("record"): raise ValueError("Record binding requires an observed record template and supplied name.")
                            if step["action"] not in ASSERTIONS and value not in owned:
                                raise ValueError("This test has not established ownership of the record to mutate.")
                            control["rawName"] = control.get("rawName", control["name"]).replace(control.get("rawRecord", control["record"]), value)
                            control["boundRecord"] = value
                        elif requires_record_ownership(step, control, target):
                            raise ValueError("Existing-record mutation is blocked. Use an independently created fixture.")
                        if step["action"] == "type" and step["value"] in record_names:
                            if await browser.record_exists(step["value"]):
                                raise ValueError("This test data already identifies visible content; choose a unique fixture name.")
                            candidates[step['value']] = (control.get('frameUrl'), control.get('formSelector'))
                        submitting = control.get('submit') and step['action'] == 'click' or (
                            control.get('inForm') and step['action'] == 'press' and step['value'] == 'Enter')
                        proposed = {value for value, form in candidates.items() if form[1] and form == (control.get('frameUrl'), control.get('formSelector'))} if submitting else set()
                        for value in proposed:
                            if await browser.record_exists(value):
                                raise ValueError('Record collision before creation; ownership cannot be established.')
                        await browser.act(step, control)
                        if proposed and plan['allowWrites']: submitted.update(proposed)
                        verified = values.get(outcome_binding or binding)
                        if verified in submitted and step['action'] == 'check_visible' and (outcome_binding or control.get('record')):
                            owned.add(verified)
                    except Exception as error:
                        entry.update(status="failed", error="Assertion outcome did not match the reviewed expectation." if isinstance(error, AssertionError) else "Observed control, state or permission precondition failed; review evidence.")
                        result["status"] = "failed"
                        result["errorMessage"] = entry["error"]
                        kind = ("experimental_assertion" if experimental and not expectation_confirmed else "application_assertion") if isinstance(error, AssertionError) else "agent_or_environment"
                        if kind == "experimental_assertion":
                            entry["error"] = "Experimental assertion did not match the proposed, unconfirmed expectation."
                            result["errorMessage"] = entry["error"]
                        entry["failureKind"] = kind
                        await capture(name, index + 1)
                        if kind == "application_assertion":
                            result["bugReports"].append({"status": "candidate", "expected": case["expected"], "observed": entry["error"],
                                "testId": test["id"], "planDigest": expected_digest, "stateId": original["stateId"], "controlRef": original["controlRef"],
                                "evidence": result["failureEvidence"][-1]})
                        elif kind == "experimental_assertion":
                            result["observations"].append({"status": "unconfirmed", "expected": case["expected"],
                                "observed": entry["error"], "evidence": result["failureEvidence"][-1]})
                    entry["durationMs"] = round((time.monotonic() - began) * 1000)
                    result["steps"].append(entry)
                    if entry["status"] == "failed": return False
                return True
            navigation_ok = await phase("navigation", restoration_steps(case, graph))
            setup_ok = navigation_ok and await phase("setup", case["setupSteps"])
            if setup_ok:
                test_ok = await phase("test", case["steps"])
                if test_ok: await phase("assertion", case["assertions"])
            result["testStatus"] = result["status"]
            if case["cleanupSteps"]:
                result["cleanupStatus"] = "passed" if await phase("cleanup", case["cleanupSteps"]) else "failed"
            result["durationMs"] = round((time.monotonic() - started) * 1000)
        outcomes.append(result)
    result = copy.deepcopy(outcomes[-1])
    if len(outcomes) > 1:
        result["runs"] = outcomes
        statuses = {row["status"] for row in outcomes}
        result["status"] = "flaky" if len(statuses) > 1 else outcomes[0]["status"]
    saved_run = await store.save_run(result)
    return {**result, "savedRunId": saved_run["id"]}
