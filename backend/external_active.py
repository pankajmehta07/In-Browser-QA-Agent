from urllib.parse import urlsplit

from playwright.async_api import async_playwright

from backend.target_policy import protect_context


async def run_external_active_check(tool_id, target_url, scope):
    if tool_id not in ("form_validator", "button_click_checker"):
        raise ValueError(f"Unsupported external Active check: {tool_id}")
    actions = []
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        try:
            context = await browser.new_context()
            await protect_context(context, target_url, read_only=True)
            page = await context.new_page()
            page.set_default_timeout(5000)
            await page.goto(target_url, wait_until="domcontentloaded", timeout=15000)
            actual = urlsplit(page.url)
            if f"{actual.scheme}://{actual.netloc}" != scope["authorizedOrigin"]:
                raise ValueError("The page redirected outside the approved origin.")

            if tool_id == "form_validator":
                controls = await page.evaluate("""() => [...document.querySelectorAll('form input[required],form textarea[required],form select[required]')]
                    .filter(el => !el.disabled && !['hidden','checkbox','radio'].includes(el.type))
                    .slice(0,30).map(el => { const old = el.value; el.value = ''; const invalid = !el.validity.valid;
                      el.value = old; return {name: el.getAttribute('aria-label') || el.name || el.id || el.tagName.toLowerCase(), invalid}; })""")
                actions.append({"action": "inspect", "target": f"{len(controls)} required form controls; no submission"})
                if not controls:
                    return {"applicable": False, "findings": [], "actionsLog": actions,
                            "coverageNote": "No required form controls were found; custom submit validation was not exercised."}
                unprotected = [item["name"] for item in controls if not item["invalid"]]
                findings = [{"rule": "form_required_field", "severity": "Major",
                             "title": "Required field accepts an empty value",
                             "observed": f"{len(unprotected)} required control(s) remained valid when empty.",
                             "expected": "Required fields reject empty values.",
                             "recommendation": "Review the native validation rules for these fields.",
                             "evidence": ", ".join(unprotected)[:300]}] if unprotected else []
                return {"applicable": True, "findings": findings, "actionsLog": actions,
                        "coverageNote": "Native required-field constraints only; forms were not submitted."}

            button = page.get_by_role("button", name=scope["buttonName"], exact=True)
            if await button.count() != 1:
                raise ValueError("The approved button name did not identify exactly one control.")
            safe = await button.evaluate("el => el.tagName === 'BUTTON' && el.type === 'button' && !el.closest('form') && !el.disabled")
            if not safe:
                raise ValueError("The approved control must be an enabled, non-submit button outside a form.")
            expected = page.get_by_text(scope["expectedText"], exact=False).first
            if await expected.is_visible():
                return {"applicable": False, "findings": [], "actionsLog": actions,
                        "coverageNote": "Expected result was already visible before clicking, so the effect cannot be verified."}
            blocked = []

            async def guard(route):
                request = route.request
                url = urlsplit(request.url)
                if f"{url.scheme}://{url.netloc}" != scope["authorizedOrigin"] or request.method not in ("GET", "HEAD"):
                    blocked.append(request.url)
                    await route.abort()
                else:
                    await route.continue_()

            await context.route("**/*", guard)
            actions.append({"action": "click", "target": scope["buttonName"]})
            await button.click()
            try:
                await expected.wait_for(state="visible", timeout=2500)
                changed = True
            except Exception:
                changed = False
            actions.append({"action": "verify visible text", "target": scope["expectedText"]})
            if blocked:
                actions.append({"action": "blocked request", "target": f"{len(blocked)} request(s)"})
                return {"applicable": False, "findings": [], "actionsLog": actions,
                        "coverageNote": "A network write or outside-origin request was blocked; use a dedicated scripted test."}
            findings = [] if changed else [{"rule": "button_no_effect", "severity": "Major",
                "title": "Approved button did not show the expected result",
                "observed": f'The text "{scope["expectedText"]}" did not become visible after clicking "{scope["buttonName"]}".',
                "expected": "The approved button produces its expected visible result.",
                "recommendation": "Inspect the button handler and its UI state change in a test environment.",
                "evidence": f'Clicked exact button name: {scope["buttonName"]}; expected visible text: {scope["expectedText"]}'}]
            return {"applicable": True, "findings": findings, "actionsLog": actions,
                    "coverageNote": "One explicitly approved non-submit button was clicked; network writes were blocked."}
        finally:
            await browser.close()
