import asyncio
import os
import re
import time
import uuid
from difflib import SequenceMatcher
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from playwright.async_api import TimeoutError as PlaywrightTimeoutError, async_playwright

from backend.instructions import RECHECKS, validate_steps
from backend.paths import data_root


ROOT = Path(__file__).resolve().parent.parent
ARTIFACTS = data_root()


def normalize_target_url(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 2048:
        raise ValueError("Enter a valid HTTP or HTTPS website URL.")
    url = urlsplit(value.strip())
    if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password:
        raise ValueError("Enter a valid HTTP or HTTPS website URL without credentials.")
    return urlunsplit((url.scheme, url.netloc, url.path or "/", url.query, ""))


async def _visible(locator):
    return [locator.nth(i) for i in range(await locator.count()) if await locator.nth(i).is_visible()]


async def _one(locator, target):
    visible = await _visible(locator)
    if len(visible) != 1:
        raise ValueError(f'Unable to resolve unique control "{target}" ({len(visible)} visible matches).')
    return visible[0]


def _similarity(wanted, found):
    left, right = wanted.casefold().strip(), found.casefold().strip()
    if left == right:
        return 1.0
    if {left, right} == {"login", "sign in"}:
        return 0.94
    prefixes = ("add ", "create ", "new ")
    if any(left.startswith(prefix) for prefix in prefixes) and any(right.startswith(prefix) for prefix in prefixes):
        left_tail, right_tail = left.split(" ", 1)[1], right.split(" ", 1)[1]
        if left_tail == right_tail:
            return 0.92
    if left in right or right in left:
        return 0.88 if min(len(left), len(right)) >= 5 else 0.0
    return SequenceMatcher(None, left, right).ratio() * 0.85


def _resolution(entry, target, actual, *, field=False):
    if entry is None:
        return
    healed = target != actual
    selector = "role=textbox[name" if field else "role=button[name"
    entry.update(wasHealed=healed, oldSelector=f'{selector}="{target}"]',
                 newSelector=f'{selector}="{actual}"]',
                 resolutionStrategy=("accessibility_field_name_similarity" if field else "accessibility_text_similarity")
                 if healed else "exact_accessible_name", confidence=_similarity(target, actual))


async def _button(page, target, entry=None):
    deadline = time.monotonic() + 5
    while True:
        matches = await _visible(page.get_by_role("button", name=target, exact=True))
        if not matches and target.lower().startswith("create new "):
            matches = await _visible(page.get_by_role("button", name="Create " + target[11:], exact=True))
        if matches or time.monotonic() >= deadline:
            break
        await asyncio.sleep(0.1)
    if len(matches) == 1:
        _resolution(entry, target, target)
        return matches[0]
    if len(matches) > 1:
        submits = [item for item in matches if await item.evaluate("el => el.type === 'submit' && !!el.closest('form')")]
        if len(submits) == 1:
            _resolution(entry, target, target)
            return submits[0]
    candidates = []
    for control in await _visible(page.get_by_role("button")):
        name = (await control.get_attribute("aria-label") or await control.inner_text()).strip()
        score = _similarity(target, name)
        if score >= 0.75:
            candidates.append((score, name, control))
    candidates.sort(key=lambda item: item[0], reverse=True)
    if len(candidates) > 1:
        submits = [item for item in candidates if await item[2].evaluate("el => el.type === 'submit' && !!el.closest('form')")]
        if len(submits) == 1:
            _, name, control = submits[0]
            _resolution(entry, target, name)
            return control
    if candidates and (len(candidates) == 1 or candidates[0][0] - candidates[1][0] >= 0.1):
        _, name, control = candidates[0]
        _resolution(entry, target, name)
        return control
    raise ValueError(f'Unable to resolve unique button "{target}" ({len(matches)} visible matches).')


async def _control(page, target, *, field=False, entry=None):
    if field:
        deadline = time.monotonic() + 5
        while True:
            labelled = await _visible(page.get_by_label(target, exact=True))
            if len(labelled) == 1:
                _resolution(entry, target, target, field=True)
                return labelled[0]
            prefix = await _visible(page.get_by_label(target, exact=False))
            if len(prefix) == 1:
                actual = await prefix[0].evaluate("el => (el.getAttribute('aria-label') || el.labels?.[0]?.textContent || '').trim()")
                _resolution(entry, target, actual or target, field=True)
                return prefix[0]
            placeholder = await _visible(page.get_by_placeholder(target, exact=True))
            if len(placeholder) == 1:
                _resolution(entry, target, target, field=True)
                return placeholder[0]
            if time.monotonic() >= deadline:
                break
            await asyncio.sleep(0.1)
        raise ValueError(f'Unable to resolve unique field "{target}".')
    deadline = time.monotonic() + 5
    while True:
        links = await _visible(page.get_by_role("link", name=target, exact=True))
        if len(links) == 1:
            _resolution(entry, target, target)
            return links[0]
        options = await _visible(page.get_by_role("option", name=target, exact=True))
        if len(options) == 1:
            _resolution(entry, target, target)
            return options[0]
        buttons = await _visible(page.get_by_role("button", name=target, exact=True))
        if not buttons and target.lower().startswith("create new "):
            buttons = await _visible(page.get_by_role("button", name="Create " + target[11:], exact=True))
        if buttons or time.monotonic() >= deadline:
            break
        await asyncio.sleep(0.1)
    return await _button(page, target, entry)


async def _select_option(control, target, value):
    details = await control.evaluate("el => ({tag: el.tagName.toLowerCase(), options: el.tagName === 'SELECT' ? [...el.options].filter(o=>!o.disabled).map(o=>({label:o.textContent.trim(),value:o.value})) : []})")
    if details["tag"] != "select":
        raise ValueError(f'"{target}" is not a native dropdown. Inspect its visible options before choosing an interaction.')
    option = next((option for option in details["options"] if option["label"] == value or option["value"] == value), None)
    if not option:
        raise ValueError(f'"{target}" is a dropdown. "{value}" is not available. Choose: {", ".join(option["label"] for option in details["options"])}.')
    await control.select_option(value=option["value"])


async def _set_range(control, target, value):
    from decimal import Decimal
    from backend.control_model import range_error
    details = await control.evaluate("el => ({type:el.type,disabled:el.disabled,value:el.value,min:el.min,max:el.max,step:el.step})")
    if details.get("type") != "range":
        raise ValueError(f'"{target}" is not a native slider.')
    if details["disabled"]:
        raise ValueError(f'"{target}" is disabled in the current form state. Its current value is {details["value"]}. '
                         + ("The requested value is already present; use a value assertion instead of setting this field."
                            if str(details["value"]) == str(value) else "Choose a form state that enables it before changing its value."))
    if error := range_error({"name": target, "constraints": details}, value):
        raise ValueError(error)
    minimum, maximum = Decimal(details["min"] or "0"), Decimal(details["max"] or "100")
    increment, desired = Decimal(details["step"] or "1"), Decimal(value)
    from_low = int((desired - minimum) / increment)
    from_high = int((maximum - desired) / increment)
    count = min(from_low, from_high)
    if count > 200:
        raise ValueError(f'"{target}" needs more than 200 keyboard increments. Choose a supported boundary or a closer value.')
    await control.press("Home" if from_low <= from_high else "End")
    for _ in range(count):
        await control.press("ArrowUp" if from_low <= from_high else "ArrowDown")
    if Decimal(await control.input_value()) != desired:
        raise AssertionError(f'"{target}" did not reach the requested slider value {value}.')


async def _execute(page, step, target_origin, entry=None):
    action = step["action"]
    target = step.get("target", "")
    if action == "navigate":
        destination = normalize_target_url(target)
        if urlsplit(destination).netloc != urlsplit(target_origin).netloc:
            raise ValueError("Navigation leaves the authorized website.")
        await page.goto(destination, wait_until="domcontentloaded")
        return
    if action == "check_url":
        if step["value"] not in page.url:
            raise AssertionError(f'URL does not contain "{step["value"]}".')
        return
    if action == "check_page_title":
        if step["value"].lower() not in (await page.title()).lower():
            raise AssertionError(f'Page title does not contain "{step["value"]}".')
        return
    if action == "press_escape":
        await page.keyboard.press("Escape")
        return
    if action == "check_finding" or action == "check_accessibility_issue":
        from backend.site_analysis import analyze_site, classify

        location = step.get("location") or "current"
        destination = normalize_target_url(page.url if location == "current" else urljoin(target_origin, location))
        if urlsplit(destination).netloc != urlsplit(target_origin).netloc:
            raise ValueError("Finding recheck leaves the authorized website.")
        report = await analyze_site(destination, max_pages=1, max_depth=0)
        matching = [item for item in report["issues"] if item["url"] == destination and (
            item["rule"] == step.get("rule") if action == "check_finding" else
            item["title"].casefold() == step["target"].casefold())]
        if entry is not None:
            entry.update(scanId=report["scan"]["id"], pagesChecked=len(report["pages"]),
                         toolId=(matching[0]["toolId"] if matching else
                                 "accessibility_audit" if action == "check_accessibility_issue" else
                                 classify(step["rule"])[2]))
            if matching:
                entry["finding"] = matching[0]
        if matching:
            raise AssertionError(f'{len(matching)} matching finding(s) remain: {matching[0]["observed"]}')
        if not report["pages"] or report["pages"][0]["status"] == "unreachable":
            raise AssertionError("The page could not be inspected for the finding recheck.")
        return
    if action == "goto":
        heading = page.get_by_role("heading", name=target, exact=True).first
        try:
            await heading.wait_for(state="visible", timeout=1500)
        except Exception:
            await (await _control(page, target, entry=entry)).click()
    elif action in ("click", "confirm_click"):
        control = await _control(page, target, entry=entry)
        opens_tab = await control.evaluate("el => el.getAttribute('target') === '_blank' || el.getAttribute('role') === 'option'")
        before = set(page.context.pages)
        fixture_delete = action == "click" and re.fullmatch(r"(?:Delete|Remove) QA-Agent-[0-9a-f]{12}(?:-edited)?", target) is not None
        def accept_fixture_dialog(dialog):
            asyncio.create_task(dialog.accept())
        if fixture_delete:
            page.on("dialog", accept_fixture_dialog)
        try:
            await control.click()
        finally:
            if fixture_delete:
                page.remove_listener("dialog", accept_fixture_dialog)
        if opens_tab:
            deadline = time.monotonic() + 2
            while len(page.context.pages) == len(before) and time.monotonic() < deadline:
                await asyncio.sleep(0.05)
        new_pages = [item for item in page.context.pages if item not in before]
        if new_pages:
            await new_pages[-1].wait_for_load_state("domcontentloaded")
            return new_pages[-1]
    elif action == "double_click":
        await (await _control(page, target)).dblclick()
    elif action == "type":
        control = await _control(page, target, field=True, entry=entry)
        kind = await control.evaluate("el => ({tag: el.tagName.toLowerCase(), type: el.type})")
        if kind["tag"] == "select":
            await _select_option(control, target, step["value"])
            if entry is not None:
                entry["actionCorrection"] = "Selected an observed dropdown option instead of typing."
        elif kind["type"] == "range":
            await _set_range(control, target, step["value"])
            if entry is not None:
                entry["actionCorrection"] = "Set the slider using its observed range and keyboard controls."
        else:
            await control.fill(step["value"])
    elif action == "clear":
        await (await _control(page, target, field=True)).fill("")
    elif action == "select":
        await _select_option(await _control(page, target, field=True, entry=entry), target, step["value"])
    elif action == "set_range":
        await _set_range(await _control(page, target, field=True, entry=entry), target, step["value"])
    elif action in ("check", "uncheck"):
        control = await _control(page, target, field=True)
        await (control.check() if action == "check" else control.uncheck())
    elif action == "press":
        await (await _control(page, target, field=True)).press(step["value"])
    elif action == "hover":
        await (await _control(page, target)).hover()
    elif action in ("wait_for", "check_visible", "check_hidden"):
        deadline = time.monotonic() + 5
        while True:
            visible = await _visible(page.get_by_text(target, exact=True)) or await _visible(page.get_by_label(target, exact=True))
            if bool(visible) == (action != "check_hidden"):
                break
            if time.monotonic() >= deadline:
                raise AssertionError(f'Expected "{target}" to be {"hidden" if action == "check_hidden" else "visible"}; checked exact text and accessible labels.')
            await asyncio.sleep(0.1)
    elif action in ("check_enabled", "check_disabled", "check_checked", "check_unchecked"):
        labelled = await _visible(page.get_by_label(target, exact=True))
        control = labelled[0] if len(labelled) == 1 else await _control(page, target, field=action in ("check_checked", "check_unchecked"))
        value = await (control.is_enabled() if "enabled" in action or "disabled" in action else control.is_checked())
        expected = action in ("check_enabled", "check_checked")
        if value != expected:
            raise AssertionError(f'Control "{target}" is not {action.removeprefix("check_")}.')
    elif action in ("check_valid", "check_invalid"):
        control = await _control(page, target, field=True)
        state = await control.evaluate("el => ({supported: 'validity' in el, valid: el.validity?.valid, message: el.validationMessage})")
        if not state["supported"]:
            raise AssertionError(f'Control "{target}" does not support HTML field validation.')
        if state["valid"] != (action == "check_valid"):
            raise AssertionError(f'Expected "{target}" to be {action.removeprefix("check_")}. {state.get("message") or "The browser reports this field is valid."}')
    elif action in ("check_text", "check_contains", "check_value"):
        if action == "check_value":
            control = await _control(page, target, field=True)
            actual = await control.input_value()
        else:
            labelled = await _visible(page.get_by_label(target, exact=True))
            control = labelled[0] if len(labelled) == 1 else await _control(page, target, field=True)
            actual = await control.input_value() if await control.evaluate("el => el.matches('input, textarea, select')") else await control.inner_text()
        expected = step["value"]
        if (actual != expected if action != "check_contains" else expected not in actual):
            raise AssertionError(f'Expected "{target}" to {action.removeprefix("check_")} "{expected}", found "{actual}".')
    else:
        raise ValueError(f"Unsupported action: {action}")


def step_name(step):
    action = step["action"]
    target = step.get("target", "")
    value = step.get("value", "")
    templates = {
        "goto": f"Go to {target}", "navigate": f"Open URL {target}",
        "click": f"Click {target}", "double_click": f"Double click {target}",
        "confirm_click": f'Click {target} and confirm "{value}"',
        "type": f"Type into {target}", "clear": f"Clear {target}",
        "select": f"Select {value} from {target}", "check": f"Check {target}",
        "set_range": f"Set {target} to {value}",
        "uncheck": f"Uncheck {target}", "press": f"Press {value} in {target}",
        "press_escape": "Press Escape", "hover": f"Hover over {target}",
        "wait_for": f"Wait for {target}", "check_visible": f"Check {target} is visible",
        "check_hidden": f"Check that {target} is hidden",
        "check_enabled": f"Check that {target} is enabled",
        "check_disabled": f"Check that {target} is disabled",
        "check_checked": f"Check that {target} is checked",
        "check_unchecked": f"Check that {target} is unchecked",
        "check_valid": f"Check that {target} is valid",
        "check_invalid": f"Check that {target} is invalid",
        "check_text": f"Check that {target} has text {value}",
        "check_value": f"Check that {target} equals {value}" if value else f"Check that {target} is empty",
        "check_contains": f"Check that {target} contains {value}",
        "check_page_title": f"Check that page title contains {value}",
        "check_url": f"Check that URL contains {value}",
        "check_finding": (f'Check that {RECHECKS[step["rule"]]}' if step.get("location") == "current" and step.get("rule") in RECHECKS
                          else f'Check that finding {step.get("rule", "")} on {step.get("location", "")} is resolved'),
        "check_accessibility_issue": f'Check that accessibility issue "{target}" is absent',
    }
    return templates.get(action, action)


async def run_structured_test(steps, *, target_url, headless=None, variant="original", use_saved_session=False, storage_state=None, visual_test_id=None, setup_steps=None, cleanup_steps=None, record_guards=None):
    from backend.target_policy import assert_target_allowed, protect_context

    steps = validate_steps(steps)
    setup_steps = validate_steps(setup_steps) if setup_steps else []
    cleanup_steps = validate_steps(cleanup_steps) if cleanup_steps else []
    parts = urlsplit(normalize_target_url(target_url))
    if parts.hostname in ("127.0.0.1", "localhost") and parts.port == 5173 and variant in ("changed", "flaky"):
        query = dict(parse_qsl(parts.query, keep_blank_values=True))
        query["variant"] = variant
        target_url = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))
    target_url = await assert_target_allowed(target_url)
    if use_saved_session and not isinstance(storage_state, dict):
        raise ValueError("Set up a saved session for this website before running an authenticated test.")
    if headless is None:
        headless = os.getenv("QA_HEADLESS", "false").lower() in ("true", "1", "yes")
    started = datetime.now(timezone.utc)
    start_tick = time.monotonic()
    log = []
    cleanup_blocked = False
    pending_guards = {(guard["phase"], guard["index"], guard["name"]) for guard in record_guards or []}
    result = {"status": "passed", "targetUrl": target_url, "usedSavedSession": use_saved_session,
              "startedAt": started.isoformat(), "generatedSteps": steps, "steps": log,
              "visual": None, "accessibility": {"initial": [], "final": []}}
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=headless, slow_mo=max(0, min(2000, float(os.getenv("QA_SLOW_MO", "0")))))
        context = await browser.new_context(storage_state=storage_state if use_saved_session else None)
        await protect_context(context, target_url)
        page = await context.new_page()
        page.set_default_timeout(5000)
        await context.tracing.start(screenshots=True, snapshots=True)
        async def perform(items, phase):
            nonlocal page, cleanup_blocked
            for index, step in enumerate(items):
                tick = time.monotonic()
                entry = {"name": step_name(step), "action": step["action"], "phase": phase, "status": "passed", "durationMs": 0}
                log.append(entry)
                async def handle_dialog(dialog):
                    accepted = step["action"] == "confirm_click" and dialog.type == "confirm" and dialog.message == step.get("value")
                    entry.setdefault("dialogs", []).append({"type": dialog.type, "message": dialog.message, "accepted": accepted})
                    if accepted:
                        await dialog.accept()
                    else:
                        await dialog.dismiss()
                dialog_page = page
                if step["action"] == "confirm_click":
                    dialog_page.on("dialog", handle_dialog)
                try:
                    for guard in record_guards or []:
                        if guard["phase"] == phase and guard["index"] == index:
                            name = guard["name"]
                            if await page.get_by_text(name, exact=True).count() or await page.get_by_label(name, exact=True).count():
                                cleanup_blocked = True
                                raise ValueError(f'A record named "{name}" already exists on the page. Choose a different name or use {{{{fixture_name}}}}. Submission and cleanup were stopped to protect the existing record.')
                            pending_guards.discard((phase, index, name))
                    next_page = await _execute(page, step, target_url, entry)
                    if step["action"] == "confirm_click" and any(not item["accepted"] for item in entry.get("dialogs", [])):
                        raise ValueError("The native confirmation did not match the approved message. It was dismissed without approval.")
                    if next_page is not None:
                        page = next_page
                except Exception as error:
                    entry["status"] = "failed"
                    message = str(error)
                    for item in [*setup_steps, *steps, *cleanup_steps]:
                        if item["action"] in {"type", "press"} and item.get("value"):
                            message = message.replace(item["value"], "[redacted]")
                    entry["errorMessage"] = message[:2000]
                    raise
                finally:
                    if step["action"] == "confirm_click":
                        dialog_page.remove_listener("dialog", handle_dialog)
                    entry["durationMs"] = round((time.monotonic() - tick) * 1000)

        try:
            await page.goto(target_url, wait_until="domcontentloaded")
            await perform(setup_steps, "setup")
            await perform(steps, "test")
            if visual_test_id:
                from backend.visual_regression import check_visual
                result["visual"] = await check_visual(page, test_id=visual_test_id, target_url=target_url, variant=variant)
                if result["visual"]["status"] in ("changed", "incompatible"):
                    raise AssertionError(result["visual"].get("reason") or
                        f'Visual regression: {result["visual"]["changedPercent"]}% of screenshot pixels changed.')
        except Exception as error:
            result["status"] = "failed"
            result["errorMessage"] = str(error)
            screenshot_dir = ARTIFACTS / "screenshots"
            screenshot_dir.mkdir(parents=True, exist_ok=True)
            name = f"failure-{uuid.uuid4()}.png"
            try:
                await page.screenshot(path=str(screenshot_dir / name), full_page=True)
                result["screenshot"] = {"urlPath": f"/screenshots/{name}"}
            except Exception:
                pass
        finally:
            try:
                if cleanup_blocked or pending_guards:
                    result["cleanupSkipped"] = "Cleanup skipped because a fixed record name already existed or the test stopped before verifying that name was unused."
                else:
                    await perform(cleanup_steps, "cleanup")
            except Exception as error:
                result["cleanupError"] = str(error)[:300]
                result["status"] = "failed"
                if not result.get("errorMessage"):
                    result["errorMessage"] = f'Cleanup failed: {error}'
            try:
                if result["status"] == "failed":
                    trace_dir = ARTIFACTS / "traces"
                    trace_dir.mkdir(parents=True, exist_ok=True)
                    trace_name = f"{uuid.uuid4()}.zip"
                    await context.tracing.stop(path=str(trace_dir / trace_name))
                    result["trace"] = {"urlPath": f"/traces/{trace_name}"}
                else:
                    await context.tracing.stop()
            except Exception:
                pass
            await browser.close()
    finished = datetime.now(timezone.utc)
    result.update(finishedAt=finished.isoformat(), durationMs=round((time.monotonic() - start_tick) * 1000))
    return result
