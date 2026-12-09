"""Explicit saved-plan execution, isolated from the legacy instruction pipeline."""

import os
import time
from copy import deepcopy
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

from core.browser import close_browser, launch_browser, navigate_to
from core.run_evidence import capture_screenshot
from core.job_control import checkpoint, execution_job
from core.target_sessions import load_session, canonical_origin
from core.control_actions import run_control_step
from core.plan_lifecycle import bind_plan, execution_options, plan_settings, origin as _origin, ExecutionPreflightError
from parser.models import ParsedStep
from parser.step_runner import run_steps
from parser.test_plan import TestPlan
from stores.run_store import save_run
from stores.test_store import get_test_by_id, list_test_revisions


class SavedPlanNotFound(LookupError):
    pass


class PlanPersistenceError(RuntimeError):
    pass


class PlanExecutionInterrupted(RuntimeError):
    def __init__(self, completed_runs, planned_runs):
        self.completed_runs = deepcopy(completed_runs)
        self.planned_runs = planned_runs
        super().__init__("Execution was interrupted; website changes may have occurred. Do not automatically retry.")


@dataclass(frozen=True)
class PreparedPlan:
    test_id: str
    revision: int
    snapshot: dict
    plan: TestPlan


async def execute_plan(page, plan: TestPlan, *, expected_origin=None):
    started = time.perf_counter()
    steps, phases = [], {}
    root_cause = None
    setup_failed = False
    failure_evidence = []
    for phase, configured in (("setup", plan.setup), ("test", plan.steps), ("cleanup", plan.cleanup)):
        info = {"status": "passed" if configured else "not_configured", "configured_steps": len(configured), "executed_steps": 0}
        phases[phase] = info
        if phase == "test" and setup_failed:
            info["status"] = "skipped"
            continue
        for number, step in enumerate(configured, 1):
            await checkpoint(phase=phase, step=number, action=step.action)
            entry = {"phase": phase, "phase_step": number, "action": step.action,
                     "target": step.target, "status": "failed", "duration_ms": 0}
            try:
                if expected_origin is not None and _origin(page.url) != expected_origin:
                    raise ValueError("The page left the configured origin; no further action was performed")
                # Stored v1 goto means a heading check, not CLI navigation.
                if plan.schema_version == 2 or step.action == "goto":
                    control_result = await run_control_step(page, step, expected_origin=expected_origin or _origin(page.url))
                    entry.update(asdict(control_result))
                    if control_result.status == "failed" and root_cause is None:
                        root_cause = {"title": "Browser step failed", "summary": f'The browser could not complete {step.action} on "{step.target}".',
                                      "likelyCause": control_result.error,
                                      "recommendation": "Review the observed control, its available options and prerequisite state.",
                                      "evidence": control_result.error}
                    result, cause = None, None
                else:
                    result, cause = await run_steps(page, [ParsedStep(step.action, step.target, step.value)])
                if result is not None and not result.steps:
                    raise RuntimeError("The step runner returned no result")
                if result is not None:
                    entry.update(asdict(result.steps[0]))
                if result is not None and result.status == "failed" and root_cause is None and cause:
                    root_cause = {"title": cause.title, "summary": cause.summary,
                                  "likelyCause": cause.likely_cause, "recommendation": cause.recommendation,
                                  "evidence": cause.evidence}
                if expected_origin is not None and _origin(page.url) != expected_origin:
                    entry.update(status="failed", error="The page left the configured origin")
            except Exception:
                entry.update(status="failed", error="Step could not complete within the configured page scope")
            entry["step_number"] = len(steps) + 1
            steps.append(entry)
            info["executed_steps"] += 1
            if entry["status"] != "passed":
                info["status"] = "failed"
                if os.getenv("ENABLE_RUN_SCREENSHOT_CAPTURE", "false").lower() == "true":
                    failure_evidence.append({"phase": phase, "phase_step": number,
                        **await _failure_capture(page, expected_origin,
                            "at_cleanup_failure" if phase == "cleanup" else "at_failed_step_before_cleanup")})
                break
        if phase == "setup":
            setup_failed = info["status"] == "failed"
    cleanup_error = next((step.get("error") for step in steps if step["phase"] == "cleanup" and step["status"] == "failed"), None)
    report = {"status": "failed" if any(info["status"] == "failed" for info in phases.values()) else "passed",
            "test_status": phases["test"]["status"], "cleanup_status": phases["cleanup"]["status"],
            "cleanup_error": cleanup_error,
            "steps": steps, "phases": phases, "rootCause": root_cause,
            "duration_ms": int((time.perf_counter() - started) * 1000)}
    if failure_evidence:
        report["failure_evidence"] = failure_evidence
        report.update({key: value for key, value in failure_evidence[0].items()
                       if key in {"screenshotCapture", "screenshot_path"}})
    return report


async def _failure_capture(page, expected_origin, timing):
    try:
        if expected_origin is not None and _origin(page.url) != expected_origin:
            return {"screenshotCapture": {"status": "skipped", "reason": "Page is outside the configured origin"}}
        path = await capture_screenshot(page, os.getenv("RUN_SCREENSHOT_ROOT", ""))
        return {"screenshot_path": path, "screenshotCapture": {"status": "captured", "timing": timing}}
    except Exception:
        return {"screenshotCapture": {"status": "unavailable", "reason": "Failure evidence could not be captured; the test outcome is unchanged"}}


async def prepare_saved_plan(test_id, revision):
    """Load and validate a pinned definition without performing browser actions."""
    if type(revision) is not int or revision < 1:
        raise ValueError("Choose a positive saved revision")
    if not await get_test_by_id(test_id):
        raise SavedPlanNotFound("Saved test not found")
    history = await list_test_revisions(test_id)
    selected = next((item for item in history if item["revision"] == revision), None)
    if selected is None:
        raise SavedPlanNotFound("Saved test revision not found")
    snapshot = deepcopy(selected["snapshot"])
    if not snapshot.get("plan"):
        raise ValueError("This revision has no structured plan; save a reviewed plan first")
    plan = TestPlan.model_validate(snapshot["plan"])
    plan_settings(snapshot, plan)
    return PreparedPlan(test_id, revision, snapshot, plan)


async def execute_saved_plan(test_id, revision, url):
    """Caller must authorize execution and supply an operator-approved target."""
    _origin(url)
    prepared = await prepare_saved_plan(test_id, revision)
    return await execute_prepared_plan(prepared, url)


async def execute_prepared_plan(prepared: PreparedPlan, url):
    """Execute a previously validated snapshot; internal callers must authorize it."""
    options = execution_options(prepared, url)
    if options.configuration.use_saved_session:
        await load_session(options.target_url)
    started_at = datetime.now(timezone.utc).isoformat()
    started = time.perf_counter()
    runs = []
    for number in range(1, options.count + 1):
        await checkpoint(phase="repeat", repeat=number)
        bound, bindings = bind_plan(prepared.plan, options.configuration.variables)
        try:
            if options.configuration.use_saved_session:
                # Reload for every repeat so a revoked/expired session is not reused.
                state = await load_session(options.target_url)
                result = await _execute_iteration(bound, options, authenticated_state=state)
            else:
                result = await _execute_iteration(bound, options)
        except Exception as exc:
            raise PlanExecutionInterrupted(runs, options.count) from exc
        result.update(runNumber=number, execution_bindings=bindings)
        if "fixture_name" in bindings:
            result["fixtures"] = [{"name": bindings["fixture_name"], "creation_status": "not_verified",
                "source": "provided" if "fixture_name" in options.configuration.variables else "generated",
                "cleanup_status": result.get("phases", {}).get("cleanup", {}).get("status", "not_configured")}]
        runs.append(result)
    selected = next((run for run in runs if run["status"] == "failed"), runs[0])
    result = deepcopy(selected)
    statuses = {run["status"] for run in runs}
    status = "flaky" if statuses == {"passed", "failed"} else selected["status"]
    if options.count > 1:
        result["runs"] = runs
    result.update(status=status, flaky=status == "flaky", run_count=options.count,
                  test_id=prepared.test_id, test_revision=prepared.revision, definition_snapshot=deepcopy(prepared.snapshot),
                  target_url=options.target_url, startedAt=started_at, finishedAt=datetime.now(timezone.utc).isoformat(),
                  duration_ms=int((time.perf_counter() - started) * 1000))
    healed = sum(bool(step.get("was_healed")) for run in runs for step in run["steps"])
    if execution_job.get() is not None:
        result["background_job"] = dict(execution_job.get())
    payload = {"status": status, "flaky": status == "flaky", "durationMs": result["duration_ms"], "runCount": options.count,
               "instruction": prepared.snapshot["instruction"], "variant": prepared.snapshot.get("variant", "original"),
               "healedCount": healed, "wasHealed": healed > 0, "result": result}
    if result.get("screenshot_path"):
        payload["screenshotPath"] = result["screenshot_path"]
    try:
        saved = await save_run(payload)
    except Exception as exc:
        raise PlanPersistenceError("Browser execution finished but its result could not be saved. Do not automatically rerun it.") from exc
    return {**result, "saved_run_id": str(saved["id"])}


async def _execute_iteration(plan, options, *, authenticated_state=None):
    origin, url = options.expected_origin, options.target_url
    started_at = datetime.now(timezone.utc).isoformat()
    started = time.perf_counter()
    private_options = {"storage_state": authenticated_state, "allowed_origin": canonical_origin(url)} if authenticated_state is not None else {}
    session = await launch_browser(headless=options.headless, slow_mo=options.slow_mo, **private_options)
    artifacts, trace = {}, None
    try:
        if os.getenv('ENABLE_RUN_ARTIFACTS', 'false').lower() == 'true':
            from core.run_artifacts import allocate
            try:
                trace = allocate(os.getenv('RUN_ARTIFACT_ROOT', ''), '.zip')
                await session.page.context.tracing.start(screenshots=True, snapshots=True, sources=False)
            except Exception:
                artifacts['captureStatus'] = 'trace_unavailable'
        if await navigate_to(session.page, url, **({"private": True} if authenticated_state is not None else {})) and _origin(session.page.url) == origin:
            result = await execute_plan(session.page, plan, expected_origin=origin)
        else:
            result = {"status": "failed", "steps": [], "phases": {}, "duration_ms": 0,
                      "error_message": "Target navigation failed or left the configured origin"}
        if (result["status"] == "failed" and "screenshotCapture" not in result
                and os.getenv("ENABLE_RUN_SCREENSHOT_CAPTURE", "false").lower() == "true"):
            result.update(await _failure_capture(session.page, origin, "after_execution_before_close"))
        if os.getenv('ENABLE_RUN_ARTIFACTS', 'false').lower() == 'true' and _origin(session.page.url) == origin:
            from core.run_artifacts import allocate, publish
            try:
                image = allocate(os.getenv('RUN_ARTIFACT_ROOT', ''), '.png')
                await session.page.screenshot(path=str(image), type='png', full_page=False, timeout=5000)
                artifacts['final'] = publish(image, os.getenv('RUN_ARTIFACT_ROOT', ''), 'final')
            except Exception:
                artifacts['captureStatus'] = 'image_unavailable'
    finally:
        if trace:
            from core.run_artifacts import publish
            try:
                await session.page.context.tracing.stop(path=str(trace))
                artifacts['trace'] = publish(trace, os.getenv('RUN_ARTIFACT_ROOT', ''), 'trace')
            except Exception:
                artifacts['captureStatus'] = 'trace_unavailable'
        await close_browser(session)
    result = deepcopy(result)
    if artifacts: result['artifacts'] = artifacts
    result.update(target_url=url, startedAt=started_at, finishedAt=datetime.now(timezone.utc).isoformat(),
                  duration_ms=int((time.perf_counter() - started) * 1000))
    return result
