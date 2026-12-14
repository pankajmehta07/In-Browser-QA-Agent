import time
import hashlib
from contextvars import ContextVar
from dataclasses import dataclass
from urllib.parse import urlsplit
from playwright.async_api import Locator, Page, expect

from parser.models import ActionScope, ParsedStep, StepExecutionResult, RunResult
from utils.logger import log_info, log_success, log_error, log_warning

from core.root_cause import explain_failure, RootCause
from core.resolver import resolve_button, find_interactive_locator, resolve_scope
from core.page_monitor import wait_for_page_change


# known URL targets for goto action
# extend this dict as more pages are added
GOTO_TARGETS: dict[str, str] = {
    "login":     "Login",
    "dashboard": "Dashboard",
    "settings":  "Settings",
}


class _UnresolvedElementError(Exception):
    """
    Raised when all resolution tiers fail to find an element.
    Carries the target name so _execute_step can mark
    resolution_strategy as 'unresolved' on the result.
    """
    def __init__(self, target: str, message: str):
        super().__init__(message)
        self.target = target


class RepeatedClickError(Exception):
    """A guarded click was already attempted in the same control/form context."""


@dataclass
class ActionExecutionState:
    dispatch_started: bool = False
    error_type: str | None = None


ACTION_EXECUTION_STATE: ContextVar[ActionExecutionState | None] = ContextVar(
    "action_execution_state", default=None,
)


async def _click_fingerprint(locator: Locator) -> str:
    # Compare control/form identity and inputs, not transient spinners or page text.
    context = await locator.evaluate("""element => {
        function identity(node) {
            if (!node) return null;
            const parts = [];
            for (let current = node; current && current.nodeType === 1; current = current.parentElement) {
                if (current.id) { parts.unshift("id:" + current.id); break; }
                parts.unshift(current.tagName + ":" +
                    [...current.parentElement?.children || []].indexOf(current));
            }
            return parts.join("/");
        }
        const dialog = element.closest("dialog,[role=dialog],[role=alertdialog]");
        const form = element.form || element.closest("form,[role=form]") || dialog;
        const inputs = form ? [...form.querySelectorAll("input,textarea,select")]
            .filter(field => !["hidden","submit","button","reset"].includes(field.type))
            .map(field => [identity(field), field.value, field.checked,
                field.selectedOptions ? [...field.selectedOptions].map(option => option.value) : null]) : [];
        return JSON.stringify([location.href, identity(element), identity(dialog), identity(form), inputs]);
    }""")
    return hashlib.sha256(context.encode("utf-8")).hexdigest()


async def run_steps(
    page: Page,
    steps: list[ParsedStep],
    allow_llm_fallback: bool = True,
    attempted_clicks: set[str] | None = None,
) -> tuple[RunResult, RootCause | None]:
    """
    Execute a list of ParsedStep objects against a loaded Playwright page.
    Stops execution at the first failed step.
    Returns (RunResult, RootCause | None).
    When a click guard is supplied, raises RepeatedClickError before a duplicate click.
    """
    log_info(f"Running {len(steps)} steps...")

    results: list[StepExecutionResult] = []
    overall_start = time.time()

    for index, step in enumerate(steps, start=1):
        log_info(f"  [{index}/{len(steps)}] {step.action} → {step.target}")
        result = await _execute_step(page, step, index, allow_llm_fallback, attempted_clicks)
        results.append(result)

        if result.status == "passed":
            log_success(f"  Step {index} passed ({result.duration_ms}ms)")
        else:
            log_error(f"  Step {index} failed — {result.error}")

            skipped = len(steps) - len(results)
            if skipped:
                log_warning(
                    f"Stopping execution. {skipped} remaining step(s) skipped."
                )

            break

    total_ms = int((time.time() - overall_start) * 1000)
    passed   = [r for r in results if r.status == "passed"]
    failed   = [r for r in results if r.status == "failed"]

    overall_status = "passed" if not failed else "failed"

    if overall_status == "passed":
        log_success(f"All {len(steps)} steps passed ({total_ms}ms)")
    else:
        log_error(f"{len(failed)} of {len(steps)} steps failed ({total_ms}ms)")

    run_result = RunResult(
        status=overall_status,
        total_steps=len(steps),
        passed_steps=len(passed),
        failed_steps=len(failed),
        duration_ms=total_ms,
        steps=results,
    )

    root_cause = explain_failure(run_result)

    return run_result, root_cause


# ── private: route each action ─────────────────────────────────────────────────

async def _execute_step(
    page: Page,
    step: ParsedStep,
    step_number: int,
    allow_llm_fallback: bool = True,
    attempted_clicks: set[str] | None = None,
) -> StepExecutionResult:
    """
    Route a single ParsedStep to its handler.
    Returns a StepExecutionResult, except for a click blocked by the optional repeat guard.
    """
    start = time.time()
    execution = ACTION_EXECUTION_STATE.get()

    try:
        root = await resolve_scope(page, step.scope)
        if step.action == "goto":
            extra = await _action_goto(page, step.target, allow_llm_fallback, step.scope)
        elif step.action == "type":
            extra = await _action_type(root, step.target, step.value or "")
        elif step.action == "click":
            extra = await _action_click(page, step.target, allow_llm_fallback, step.scope, attempted_clicks)
        elif step.action == "check_visible":
            extra = await _action_check_visible(root, step.target)
        elif step.action == "check_contains":
            extra = await _action_check_contains(root, step.target, step.value or "")
        elif step.action == "wait_for_change":
            extra = await _action_wait_for_change(page, step.value)
        else:
            raise ValueError(f"Unsupported action: {step.action}")

        duration_ms = int((time.time() - start) * 1000)

        return StepExecutionResult(
            step_number=step_number,
            action=step.action,
            target=step.target,
            value=step.value,
            status="passed",
            duration_ms=duration_ms,
            scope=step.scope,
            **extra,
        )

    except RepeatedClickError as error:
        if execution is not None:
            execution.error_type = type(error).__name__
        raise
    except _UnresolvedElementError as error:
        if execution is not None:
            execution.error_type = type(error).__name__
        # element not found after all tiers 
        duration_ms = int((time.time() - start) * 1000)
        return StepExecutionResult(
            step_number=step_number,
            action=step.action,
            target=step.target,
            value=step.value,
            status="failed",
            duration_ms=duration_ms,
            error=str(error),
            scope=step.scope,
            resolution_strategy="unresolved",
            confidence=0.0,
            old_selector=f'role=button[name="{step.target}"]',
            new_selector=None,
        )

    except Exception as error:
        if execution is not None:
            execution.error_type = type(error).__name__
        duration_ms = int((time.time() - start) * 1000)

        return StepExecutionResult(
            step_number=step_number,
            action=step.action,
            target=step.target,
            value=step.value,
            status="failed",
            duration_ms=duration_ms,
            error=str(error),
            scope=step.scope,
        )


# ── action handlers ────────────────────────────────────────────────────────────

async def _action_goto(
    page: Page,
    target: str,
    allow_llm_fallback: bool = True,
    scope: ActionScope | None = None,
) -> dict:
    """Open a URL or activate a named navigation button or link."""
    url = urlsplit(target)
    if url.scheme in ("http", "https") and url.netloc:
        if scope is not None:
            raise ValueError("URL navigation cannot be scoped to a container.")
        await page.goto(target, wait_until="domcontentloaded")
        return {"selector_used": target}

    normalized = target.strip().lower()
    heading_text = GOTO_TARGETS.get(normalized, target)

    root = await resolve_scope(page, scope)
    heading = root.get_by_role("heading", name=heading_text, exact=True).first
    if await heading.is_visible():
        return {"selector_used": f'role=heading[name="{heading_text}"]'}
    return await _action_click(page, target, allow_llm_fallback, scope)


async def _action_type(page: Page | Locator, target: str, value: str) -> dict:
    """
    Find a field by its label and fill it with value.
    """
    field = page.get_by_label(target)
    await field.wait_for(state="visible", timeout=5000)
    execution = ACTION_EXECUTION_STATE.get()
    if execution is not None:
        await expect(field).to_be_enabled(timeout=5000)
        await expect(field).to_be_editable(timeout=5000)
        execution.dispatch_started = True
    await field.fill(value)

    selector = f"label={target}"
    return {"selector_used": selector}


async def _action_click(
    page: Page,
    target: str,
    allow_llm_fallback: bool = True,
    scope: ActionScope | None = None,
    attempted_clicks: set[str] | None = None,
) -> dict:
    """
    Click a button or link using the full resolver pipeline.
    Tier 1 — exact match
    Tier 2 — approved memory
    Tier 3 — similarity
    Tier 4 — LLM stub
    """
    execution = ACTION_EXECUTION_STATE.get()
    locator_options = {"case_sensitive": False} if execution is not None else {}
    resolution = await resolve_button(page, target, allow_llm_fallback, scope=scope, **locator_options)
    if not resolution.resolved_name:
        raise _UnresolvedElementError(
            target, f'Could not resolve button or link "{target}" after {len(resolution.attempts)} tier(s). '
            f'Strategy: {resolution.resolution_strategy}.',
        )
    root = await resolve_scope(page, scope)
    locator = await find_interactive_locator(root, resolution.resolved_role, resolution.resolved_name, **locator_options)
    if execution is not None:
        await locator.click(trial=True, timeout=5000)
    if attempted_clicks is not None:
        fingerprint = await _click_fingerprint(locator)
        if fingerprint in attempted_clicks:
            raise RepeatedClickError(
                "That click was already attempted against the same control and unchanged form inputs. "
                "Inspect the previous outcome; do not repeat a pending or successful submission. "
                "Use an observed scope for a different control, or correct inputs after validation failure."
            )
        attempted_clicks.add(fingerprint)
    if execution is not None:
        # A failed real click may already have dispatched; never infer safety from its error text.
        execution.dispatch_started = True
    await locator.click()

    return {
        "selector_used":       resolution.new_selector,
        "was_healed":          resolution.was_healed,
        "old_selector":        resolution.old_selector,
        "new_selector":        resolution.new_selector,
        "resolution_strategy": resolution.resolution_strategy,
        "confidence":          resolution.confidence,
    }


async def _action_check_visible(page: Page | Locator, target: str) -> dict:
    """
    Assert that text or a heading matching target is visible on the page.
    """
    # try heading first, fall back to any text
    try:
        await expect(
            page.get_by_role("heading", name=target)
        ).to_be_visible(timeout=5000)
        return {"selector_used": f'role=heading[name="{target}"]'}

    except Exception:
        pass

    await expect(
        page.get_by_text(target)
    ).to_be_visible(timeout=5000)

    return {"selector_used": f'text="{target}"'}


async def _action_check_contains(page: Page | Locator, target: str, value: str) -> dict:
    """
    Assert that a field identified by label contains the expected value.
    """
    field = page.get_by_label(target)
    await expect(field).to_have_value(value, timeout=5000)

    return {"selector_used": f"label={target}"}


async def _action_wait_for_change(page: Page, value: str | None) -> dict:
    """
    Wait (default 10s, max 30s) for the page to change and settle,
    e.g. a 'Sending...' button turning into a success or error message.
    """
    try:
        seconds = float(value) if value else 10.0
    except ValueError:
        seconds = 10.0
    seconds = min(max(seconds, 1.0), 30.0)

    if not await wait_for_page_change(page, seconds):
        raise TimeoutError(f"No page change observed within {seconds:g}s.")
    return {}
