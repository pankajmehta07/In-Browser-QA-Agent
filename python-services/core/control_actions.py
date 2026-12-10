"""Exact, control-aware actions for reviewed version-two saved plans."""

import asyncio
import re
import time
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

from playwright.async_api import expect

from parser.models import StepExecutionResult


TIMEOUT = 5000


def _origin(url):
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Navigation requires an HTTP(S) URL without credentials")
    return parsed.scheme, parsed.hostname.lower(), parsed.port or (443 if parsed.scheme == "https" else 80)


async def _scope(page):
    dialogs = page.get_by_role("dialog").or_(page.get_by_role("alertdialog"))
    visible = [dialogs.nth(index) for index in range(await dialogs.count())
               if await dialogs.nth(index).is_visible()]
    if len(visible) > 1:
        raise ValueError("Multiple dialogs are open; close or identify the intended dialog before continuing")
    return visible[0] if visible else page


async def _find(scope, target, *, hidden=False, action=None):
    strategies = []
    if action in {"click", "double_click", "confirm_click"}:
        interactive = scope.get_by_role("button", name=target, exact=True).or_(
            scope.get_by_role("link", name=target, exact=True))
        strategies.append((interactive, f'interactive-name="{target}"'))
    strategies.append((scope.get_by_label(target, exact=True), f'label="{target}"'))
    roles = scope.get_by_role("button", name=target, exact=True, include_hidden=hidden)
    for role in ("link", "textbox", "combobox", "checkbox", "radio", "slider", "spinbutton", "heading"):
        roles = roles.or_(scope.get_by_role(role, name=target, exact=True, include_hidden=hidden))
    strategies.append((roles, f'accessible-name="{target}"'))
    strategies.append((scope.get_by_text(target, exact=True), f'text="{target}"'))
    deadline = time.monotonic() + TIMEOUT / 1000
    while True:
        for locator, selector in strategies:
            matches = [locator.nth(index) for index in range(await locator.count())
                       if hidden or await locator.nth(index).is_visible()]
            if len(matches) > 1:
                raise ValueError(f'"{target}" matches multiple controls; use a unique accessible name')
            if matches:
                return matches[0], selector
        if hidden:
            return None, f'text="{target}"'
        if time.monotonic() >= deadline:
            raise ValueError(f'No visible control named "{target}" was found in the current page or dialog')
        await asyncio.sleep(0.05)


async def _details(locator):
    return await locator.evaluate("""el => ({
        tag: el.tagName.toLowerCase(), type: el.type || '', editable: el.isContentEditable,
        min: el.min || '', max: el.max || '', step: el.step || '',
        options: el.tagName === 'SELECT' ? [...el.options].map(o => ({
            label: o.label, value: o.value, disabled: o.disabled || !!o.closest('optgroup[disabled]')
        })) : []
    })""")


def _choices(info):
    return ", ".join(option["label"] for option in info["options"] if not option["disabled"])[:1500]


async def _confirm(page, locator, message):
    seen = []

    async def handle(dialog):
        matched = not seen and dialog.type == "confirm" and dialog.message == message
        seen.append(matched)
        if matched:
            await dialog.accept()
        else:
            await dialog.dismiss()

    page.on("dialog", handle)
    try:
        await locator.click(timeout=TIMEOUT)
    finally:
        page.remove_listener("dialog", handle)
    if seen != [True]:
        raise ValueError("The expected confirmation did not appear or its message differed; it was not approved")


async def _click_without_confirmation(page, locator, *, double=False):
    dialogs = []

    async def dismiss(dialog):
        dialogs.append(dialog.type)
        await dialog.dismiss()

    page.on("dialog", dismiss)
    try:
        if double:
            await locator.dblclick(timeout=TIMEOUT)
        else:
            await locator.click(timeout=TIMEOUT)
    finally:
        page.remove_listener("dialog", dismiss)
    if dialogs:
        raise ValueError("An unexpected dialog was dismissed; use confirm_click with its exact confirmation message")


async def _perform(page, step, expected_origin):
    action, target, value = step.action, step.target, step.value
    if _origin(page.url) != expected_origin:
        raise ValueError("The page left the configured origin; no action was performed")
    if action == "navigate":
        if _origin(target) != expected_origin:
            raise ValueError("Navigation outside the configured origin is not allowed")
        response = await page.goto(target, wait_until="domcontentloaded", timeout=15000)
        if _origin(page.url) != expected_origin:
            raise ValueError("Navigation redirected outside the configured origin")
        if response is not None and response.status >= 400:
            raise ValueError(f"Navigation returned HTTP {response.status}")
        return {}
    if action == "check_url":
        await expect(page).to_have_url(re.compile(re.escape(value)), timeout=TIMEOUT)
        return {}
    if action == "check_page_title":
        await expect(page).to_have_title(re.compile(re.escape(value)), timeout=TIMEOUT)
        return {}
    if action == "press_escape":
        await page.keyboard.press("Escape")
        return {}

    scope = await _scope(page)
    if action == "goto":
        await expect(scope.get_by_role("heading", name=target, exact=True)).to_be_visible(timeout=TIMEOUT)
        return {"selector_used": f'role=heading[name="{target}"]'}
    locator, selector = await _find(scope, target, hidden=action == "check_hidden", action=action)
    if action == "check_hidden":
        if locator is not None:
            await expect(locator).to_be_hidden(timeout=TIMEOUT)
        return {"selector_used": selector}

    info = await _details(locator)
    mutations = {"type", "clear", "click", "double_click", "confirm_click", "select", "set_range", "check", "uncheck", "press"}
    if action in mutations and not await locator.is_enabled():
        raise ValueError(f'"{target}" is disabled in the current form state; update its prerequisite fields first')

    if action in {"type", "clear"}:
        if info["tag"] == "select":
            raise ValueError(f'"{target}" is a dropdown; use select. Available options: {_choices(info)}')
        if not (info["editable"] or info["tag"] == "textarea" or
                (info["tag"] == "input" and info["type"] not in {"range", "checkbox", "radio", "file", "button", "submit", "reset", "hidden", "image", "color"})):
            raise ValueError(f'"{target}" is not an editable text/date field; use its appropriate control action')
        if not await locator.is_editable():
            raise ValueError(f'"{target}" is read-only in the current form state')
        await locator.fill("" if action == "clear" else value, timeout=TIMEOUT)
    elif action == "select":
        if info["tag"] != "select":
            raise ValueError(f'"{target}" is not a native dropdown')
        options = [option for option in info["options"] if not option["disabled"]
                   and value in (option["label"], option["value"])]
        if len(options) != 1:
            raise ValueError(f'Choose one valid option for "{target}". Available options: {_choices(info)}')
        await locator.select_option(value=options[0]["value"], timeout=TIMEOUT)
    elif action == "set_range":
        if info["tag"] != "input" or info["type"] != "range":
            raise ValueError(f'"{target}" is not a native range slider')
        try:
            number = Decimal(value)
            minimum, maximum = Decimal(info["min"] or "0"), Decimal(info["max"] or "100")
            increment = None if info["step"] == "any" else Decimal(info["step"] or "1")
            valid = (number.is_finite() and minimum <= number <= maximum and
                     (increment is None or (increment > 0 and (number - minimum) % increment == 0)))
        except (InvalidOperation, ValueError):
            valid = False
        if not valid:
            raise ValueError(f'"{target}" requires a value within its min/max bounds and aligned to its step')
        await locator.evaluate("""(el, value) => {
            Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, value);
            el.dispatchEvent(new Event('input', {bubbles: true}));
            el.dispatchEvent(new Event('change', {bubbles: true}));
        }""", value)
        await expect(locator).to_have_js_property("valueAsNumber", float(number), timeout=TIMEOUT)
    elif action in {"check", "uncheck", "check_checked", "check_unchecked"}:
        if info["tag"] != "input" or info["type"] not in {"checkbox", "radio"}:
            raise ValueError(f'"{target}" is not a native checkbox or radio control')
        if action in {"check", "uncheck"}:
            await locator.set_checked(action == "check", timeout=TIMEOUT)
        else:
            await expect(locator).to_be_checked(checked=action == "check_checked", timeout=TIMEOUT)
    elif action == "click":
        await _click_without_confirmation(page, locator)
    elif action == "double_click":
        await _click_without_confirmation(page, locator, double=True)
    elif action == "confirm_click":
        await _confirm(page, locator, value)
    elif action == "press":
        await locator.press(value, timeout=TIMEOUT)
    elif action == "hover":
        await locator.hover(timeout=TIMEOUT)
    elif action in {"check_visible", "wait_for"}:
        await expect(locator).to_be_visible(timeout=TIMEOUT)
    elif action in {"check_enabled", "check_disabled"}:
        await expect(locator).to_be_enabled(enabled=action == "check_enabled", timeout=TIMEOUT)
    elif action in {"check_valid", "check_invalid"}:
        validity = await locator.evaluate("el => el.validity ? el.validity.valid : null")
        if validity is None:
            raise ValueError(f'"{target}" does not expose native form validity')
        if validity != (action == "check_valid"):
            raise ValueError(f'"{target}" does not have the expected native validation state')
    elif action == "check_value":
        if info["tag"] not in {"input", "textarea", "select"}:
            raise ValueError(f'"{target}" does not expose a native field value')
        await expect(locator).to_have_value(value, timeout=TIMEOUT)
    elif action == "check_text":
        await expect(locator).to_have_text(value, timeout=TIMEOUT)
    elif action == "check_contains":
        if info["tag"] in {"input", "textarea", "select"}:
            await expect(locator).to_have_value(re.compile(re.escape(value)), timeout=TIMEOUT)
        else:
            await expect(locator).to_contain_text(value, timeout=TIMEOUT)
    else:
        raise ValueError(f"Unsupported control action: {action}")
    return {"selector_used": selector, "resolution_strategy": "exact_accessible_control", "confidence": 1.0}


async def run_control_step(page, step, *, expected_origin):
    started = time.perf_counter()
    result = StepExecutionResult(1, step.action, step.target, step.value, "failed", 0)
    try:
        extra = await _perform(page, step, expected_origin)
        if _origin(page.url) != expected_origin:
            raise ValueError("The page left the configured origin; further actions were stopped")
        result.status = "passed"
        for key, value in extra.items():
            setattr(result, key, value)
    except Exception as exc:
        result.error = str(exc)
    result.duration_ms = int((time.perf_counter() - started) * 1000)
    return result
