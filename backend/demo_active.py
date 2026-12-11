from playwright.async_api import async_playwright

from backend.target_policy import protect_context


async def run_demo_active_check(tool_id, target_url):
    actions = []
    findings = []
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        try:
            context = await browser.new_context()
            await protect_context(context, target_url)
            page = await context.new_page()
            page.set_default_timeout(5000)
            await page.goto(target_url, wait_until="domcontentloaded")

            async def sign_in():
                actions.append({"action": "fill", "target": "Email", "value": "demo account"})
                await page.get_by_role("textbox", name="Work Email" if "variant=changed" in target_url else "Email").fill("user@example.com")
                actions.append({"action": "fill", "target": "Password", "value": "[redacted]"})
                await page.get_by_label("Password").fill("password123")
                actions.append({"action": "click", "target": "Login / Sign In"})
                await page.get_by_role("button", name="Sign In" if "variant=changed" in target_url else "Login", exact=True).click()
                await page.get_by_role("button", name="Dashboard", exact=True).wait_for()

            def issue(rule, title, observed, expected, recommendation, evidence):
                findings.append({"rule": rule, "severity": "Major", "title": title, "observed": observed,
                                 "expected": expected, "recommendation": recommendation, "evidence": evidence})

            if tool_id == "form_validator":
                email = page.get_by_role("textbox", name="Work Email" if "variant=changed" in target_url else "Email")
                actions.append({"action": "fill", "target": "Email", "value": "empty"})
                await email.fill("")
                required = await email.evaluate("el => el.required")
                actions.append({"action": "click", "target": "Login / Sign In", "inputs": "empty"})
                await page.get_by_role("button", name="Sign In" if "variant=changed" in target_url else "Login", exact=True).click()
                login_visible = await page.get_by_role("heading", name="Login").is_visible()
                invalid = await email.evaluate("el => !el.validity.valid")
                if not (required and login_visible and invalid):
                    issue("form_required_field", "Login form accepts missing required data",
                          "An empty login submission did not show required-field validation.",
                          "Empty required fields block submission.", "Mark required fields and show validation feedback.",
                          f"required={required}; invalid={invalid}; loginVisible={login_visible}")
            elif tool_id == "button_click_checker":
                await sign_in()
                actions.append({"action": "click", "target": "QA Playground"})
                await page.get_by_role("button", name="QA Playground", exact=True).click()
                counter = page.get_by_label("Counter value")
                before = int(await counter.text_content())
                actions.append({"action": "click", "target": "Increment counter"})
                await page.get_by_role("button", name="Increment counter", exact=True).click()
                after = int(await counter.text_content())
                if after != before + 1:
                    issue("button_no_effect", "Button did not update its state", f"Counter changed from {before} to {after}.",
                          "The counter increases by one.", "Inspect the button handler and state update.",
                          f"Counter before={before}, after={after}")
            elif tool_id == "login_flow_checker":
                await sign_in()
            elif tool_id == "session_persistence_checker":
                await sign_in()
                actions.append({"action": "reload", "target": "Current page"})
                await page.reload(wait_until="domcontentloaded")
                retained = await page.get_by_role("button", name="Dashboard", exact=True).is_visible()
                if not retained:
                    issue("session_lost_on_reload", "Session is lost on reload", "The user returned to Login after reloading.",
                          "A signed-in session survives a page reload.", "Restore the authenticated state at app startup.",
                          f"Dashboard visible after reload: {retained}")
            else:
                raise ValueError(f"Unsupported demo Active check: {tool_id}")
            return {"findings": findings, "actionsLog": actions}
        finally:
            await browser.close()
