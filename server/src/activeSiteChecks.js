import { isDemoTarget } from "./targetUrl.js";

function issue(rule, severity, title, observed, expected, recommendation, evidence) {
  return { rule, severity, title, observed, expected, recommendation, evidence };
}

export async function runActiveDemoCheck(id, { browser, targetUrl }) {
  if (!isDemoTarget(targetUrl)) throw new Error("Active checks are limited to the local demo target until external-site guardrails are validated.");
  const context = await browser.newContext();
  const page = await context.newPage();
  const actionsLog = [];
  const findings = [];
  page.setDefaultTimeout(5000);

  async function signIn() {
    actionsLog.push({ action: "fill", target: "Email", value: "demo account" });
    await page.getByRole("textbox", { name: /^(Email|Work Email)$/ }).fill("user@example.com");
    actionsLog.push({ action: "fill", target: "Password", value: "[redacted]" });
    await page.getByLabel("Password").fill("password123");
    actionsLog.push({ action: "click", target: "Login / Sign In" });
    await page.getByRole("button", { name: /^(Login|Sign In)$/ }).click();
    await page.getByRole("button", { name: "Dashboard" }).waitFor();
  }

  try {
    await page.goto(targetUrl, { waitUntil: "domcontentloaded" });
    if (id === "form_validator") {
      const email = page.getByRole("textbox", { name: /^(Email|Work Email)$/ });
      actionsLog.push({ action: "fill", target: "Email", value: "empty" });
      await email.fill("");
      const isRequired = await email.evaluate((element) => element.required);
      actionsLog.push({ action: "click", target: "Login / Sign In", inputs: "empty" });
      await page.getByRole("button", { name: /^(Login|Sign In)$/ }).click();
      const remainsOnLogin = await page.getByRole("heading", { name: "Login" }).isVisible();
      const invalid = await email.evaluate((element) => !element.validity.valid);
      if (!isRequired || !remainsOnLogin || !invalid) findings.push(issue("form_required_field", "Major", "Login form accepts missing required data", "An empty login submission did not show required-field validation.", "Empty required fields block submission.", "Mark required fields and show actionable validation feedback.", `required=${isRequired}; invalid=${invalid}; loginVisible=${remainsOnLogin}`));
    } else if (id === "button_click_checker") {
      await signIn();
      actionsLog.push({ action: "click", target: "QA Playground" });
      await page.getByRole("button", { name: "QA Playground" }).click();
      const counter = page.getByLabel("Counter value");
      const before = Number(await counter.textContent());
      actionsLog.push({ action: "click", target: "Increment counter" });
      await page.getByRole("button", { name: "Increment counter" }).click();
      const after = Number(await counter.textContent());
      if (after !== before + 1) findings.push(issue("button_no_effect", "Major", "Button did not update its state", `Counter changed from ${before} to ${after}.`, "The counter increases by one.", "Inspect the button handler and state update.", `Counter before=${before}, after=${after}`));
    } else if (id === "login_flow_checker") {
      await signIn();
    } else if (id === "session_persistence_checker") {
      await signIn();
      actionsLog.push({ action: "reload", target: "Current page" });
      await page.reload({ waitUntil: "domcontentloaded" });
      const retained = await page.getByRole("button", { name: "Dashboard" }).isVisible().catch(() => false);
      if (!retained) findings.push(issue("session_lost_on_reload", "Major", "Session is lost on reload", "The user returned to Login after reloading.", "A signed-in session survives a page reload.", "Persist authenticated state with a secure server-managed session and restore it during app startup.", `Dashboard visible after reload: ${retained}`));
    } else {
      throw new Error(`Unknown active check: ${id}`);
    }
    return { findings, actionsLog };
  } finally {
    await context.close();
  }
}
