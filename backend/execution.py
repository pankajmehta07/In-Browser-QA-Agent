import re
import uuid
from backend.browser_runtime import reuse_browser
from urllib.parse import urlsplit

from backend.ai_parser import parse_with_fallback
from backend.browser_runner import normalize_target_url, run_structured_test
from backend.control_model import plan_control_errors
from backend.record_plan import record_provenance


def bind_variables(steps, values):
    def bind(value):
        if not isinstance(value, str):
            return value

        def replace(match):
            replacement = values.get(match[1])
            if not isinstance(replacement, str) or not replacement:
                raise ValueError(f"Supply a value for {match[1]}.")
            return replacement

        return re.sub(r"\{\{([A-Za-z]\w*)\}\}", replace, value)

    return [{key: bind(value) for key, value in step.items()} for step in steps]


def _redact_credentials(value, credentials, key=""):
    if isinstance(value, dict):
        return {field: _redact_credentials(item, credentials, field) for field, item in value.items()}
    if isinstance(value, list):
        return [_redact_credentials(item, credentials, key) for item in value]
    if isinstance(value, str) and key not in ("status", "action", "phase", "source", "provider", "model"):
        for secret in sorted(set(credentials.values()), key=len, reverse=True):
            if secret:
                value = value.replace(secret, "[redacted]")
    return value


def explain_failure(result):
    if result.get("status") != "failed":
        return None
    failed = next((step for step in result.get("steps", []) if step.get("status") == "failed"), None)
    message = result.get("errorMessage", "Execution failed.")
    finding = (failed or {}).get("finding")
    if finding:
        return {"title": "Finding still present", "summary": f'{finding["title"]} was detected on {finding["location"]}.',
                "likelyCause": finding.get("observed"), "recommendation": finding.get("recommendation"),
                "expectedResult": finding.get("expected"), "evidence": finding.get("evidence")}
    if "disabled in the current form state" in message:
        return {"title": "Test tried to change a disabled field", "summary": "An earlier form choice may have made this field read-only.",
            "likelyCause": message, "recommendation": "Check the field's current value and enabled state. If the form already assigned the expected value, replace the write step with check_value and check_disabled. Otherwise select an observed state that enables the field. Do not force-enable it.",
            "evidence": message}
    return {
        "title": "Browser step failed" if failed else "Test failed before step logging",
        "summary": f'The browser could not complete "{failed["name"]}".' if failed else "The test stopped before a step could be recorded.",
        "likelyCause": message[:300],
        "recommendation": "Inspect the failure screenshot and the affected control, then update the instruction or application.",
        "evidence": message[:500],
    }


@reuse_browser
async def execute_scenario(input_data, store, *, runner=run_structured_test, parser=parse_with_fallback, reviewed_test=None):
    test = reviewed_test
    if input_data.get("testId"):
        test = await store.get_record("test", input_data["testId"])
        if input_data.get("testRevision"):
            versions = await store.list_test_revisions(input_data["testId"])
            test = next((item for item in versions if item["revision"] == input_data["testRevision"]), None)
        if test is None:
            raise ValueError("Saved test not found.")
    instruction = input_data.get("instruction") or (test or {}).get("instruction")
    if not isinstance(instruction, str) or not instruction.strip():
        raise ValueError("Enter test instructions.")
    target_url = normalize_target_url((test or {}).get("targetUrl") or input_data.get("targetUrl") or "http://127.0.0.1:5173/")
    visual_test_id = input_data.get("visualTestId") or ((test or {}).get("id") if (test or {}).get("visual") else None)
    if visual_test_id:
        visual_test = test if test and test["id"] == visual_test_id else await store.get_record("test", visual_test_id)
        if not visual_test or not visual_test.get("visual") or visual_test.get("instruction") != instruction or normalize_target_url(visual_test.get("targetUrl")) != target_url:
            raise ValueError("Visual checks require the matching saved test and target URL.")
    plan = (test or {}).get("plan") if test and instruction == test["instruction"] else None
    if plan and plan.get("agentVersion") == 3:
        from backend.agent_v3 import execute_adaptive
        return await execute_adaptive(test, input_data, store)
    if plan and plan.get("agentVersion") == 2:
        from backend.agent_runner import execute_grounded
        return await execute_grounded(test, input_data, store)
    if plan and plan.get("prerequisites"):
        raise ValueError("This workflow needs input: " + " ".join(plan["prerequisites"]))
    record_guards = []
    if plan and (test or {}).get("sourcePageAgentId"):
        origin = await store.get_record("page_agent", test["sourcePageAgentId"])
        if origin and origin.get("controls"):
            errors = plan_control_errors(plan, origin["controls"], origin.get("states", []))
            if errors:
                raise ValueError("Review this generated test before running: " + " ".join(errors))
            record_guards = [guard for guard in record_provenance(plan, origin["controls"])["introductions"] if "{{" not in guard["name"]]
    parsed = {"steps": plan["steps"], "metadata": {"source": "saved_plan", "revision": test["revision"]}} if plan else await parser(
        instruction, target_url=target_url
    )
    # A saved test's explicit authentication state is part of its setup contract.
    use_saved_session = bool(test["useSavedSession"] if test and isinstance(test.get("useSavedSession"), bool)
                             else input_data.get("useSavedSession", False))
    session_state = None
    credentials = {}
    if (test or {}).get("credentialRef"):
        credentials = await store.read_secret(test["credentialRef"])
        if not credentials:
            raise ValueError("Login test credentials are unavailable. Set up the login conversation again before running.")
    if use_saved_session:
        parts = urlsplit(target_url)
        session_state = await store.read_secret(f"session:{parts.scheme}://{parts.netloc}")
        if not session_state:
            raise ValueError("Set up a saved session for this website before running an authenticated test.")
    count = max(1, min(int(input_data.get("reruns") or (test or {}).get("reruns") or 1), 5))
    runs = []
    for number in range(1, count + 1):
        values = dict(input_data.get("variables") or {})
        values.update(credentials)
        if (test or {}).get("sourcePageAgentId"):
            values["fixture_name"] = f"QA-Agent-{uuid.uuid4().hex[:12]}"
        steps = bind_variables(parsed["steps"], values)
        setup_steps = bind_variables(plan.get("setupSteps", []), values) if plan else []
        cleanup_steps = bind_variables(plan.get("cleanupSteps", []), values) if plan else []
        runner_options = {"target_url": target_url, "variant": input_data.get("variant") or (test or {}).get("variant", "original"),
                          "use_saved_session": use_saved_session}
        if visual_test_id:
            runner_options["visual_test_id"] = visual_test_id
        if record_guards:
            runner_options["record_guards"] = record_guards
        if use_saved_session:
            runner_options["storage_state"] = session_state
        if setup_steps or cleanup_steps:
            runner_options["setup_steps"] = setup_steps
            runner_options["cleanup_steps"] = cleanup_steps
        result = await runner(steps, **runner_options)
        if credentials:
            result = _redact_credentials(result, credentials)
        runs.append({**result, "targetUrl": target_url, "fixtureName": values.get("fixture_name"), "parser": parsed["metadata"], "rootCause": explain_failure(result),
                     "accessibilityAudit": {"issueCount": 0, "warningCount": 0, "issues": [], "warnings": []},
                     "testId": (test or {}).get("id"), "testRevision": (test or {}).get("revision"), "runNumber": number})
    final = dict(runs[-1])
    if reviewed_test is not None:
        final.update(experimental=True, executionMode="draft", expectationConfirmed=False,
            sourcePageAgentId=test["sourcePageAgentId"], sourcePageAgentCaseId=test.get("sourcePageAgentCaseId"),
            draftRunId=test.get("draftRunId"), testId=None, testRevision=None)
    if len(runs) > 1:
        statuses = {run["status"] for run in runs}
        final.update(runs=runs, status="flaky" if len(statuses) > 1 else runs[0]["status"], flaky=len(statuses) > 1)
    saved = await store.save_run(final)
    return {**final, "savedRunId": saved["id"]}


@reuse_browser
async def execute_suite(input_data, store, *, runner=run_structured_test, parser=parse_with_fallback):
    catalog = hasattr(store, 'test_catalog')
    available = await store.test_catalog() if catalog else await store.list_records("test", 1000)
    ids = input_data.get("testIds") or [item["id"] for item in available]
    if not ids:
        raise ValueError("No saved tests selected.")
    results = []
    for test_id in ids:
        test = await store.get_record('test', test_id) if catalog else next((item for item in available if item["id"] == test_id), None)
        if test is None:
            results.append({"id": test_id, "name": "Removed test", "status": "blocked", "errorMessage": "Saved test is no longer available."})
            continue
        revision = (input_data.get("testRevisions") or {}).get(test_id)
        pinned = next((item for item in await store.list_test_revisions(test_id) if item["revision"] == revision), None) if revision else test
        if pinned is None:
            results.append({"id": test_id, "name": test["name"], "status": "blocked", "errorMessage": "The scheduled test revision is no longer available."})
            continue
        if pinned.get("plan", {}).get("prerequisites"):
            results.append({"id": test_id, "name": test["name"], "status": "blocked", "errorMessage": "Supply the workflow prerequisites and variables."})
            continue
        try:
            result = await execute_scenario({**input_data, "testId": test_id, "testRevision": revision}, store, runner=runner, parser=parser)
        except ValueError as error:
            results.append({"id": test_id, "name": test["name"], "status": "blocked", "errorMessage": str(error)})
            continue
        results.append({"id": test_id, "name": test["name"], "targetUrl": result.get("targetUrl"),
                        "status": result["status"], "durationMs": result.get("durationMs"), "result": result})
    status = "passed" if all(item["status"] == "passed" for item in results) else "failed" if any(item["status"] == "failed" for item in results) else "blocked"
    return {"type": "suite", "tests": results, "testCount": len(results),
            "passedCount": sum(item["status"] == "passed" for item in results),
            "failedCount": sum(item["status"] == "failed" for item in results),
            "flakyCount": sum(item["status"] == "flaky" for item in results),
            "blockedCount": sum(item["status"] == "blocked" for item in results), "status": status}
