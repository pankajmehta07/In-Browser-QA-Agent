const allowedActions = new Set(["form_validation", "button_click", "sql_injection"]);
const unsafeButtonName = /\b(delete|remove|archive|purchase|buy|pay|checkout|send|submit|save|create|invite|publish|upload|transfer|confirm|logout|sign out)\b/i;

export function validateExternalActiveScope(targetUrl, scope) {
  const origin = new URL(targetUrl).origin;
  if (!scope || scope.authorized !== true || scope.approved !== true || scope.authorizedOrigin !== origin) {
    throw new Error("Confirm authorization for the exact website origin before an external Active scan.");
  }
  if (!Array.isArray(scope.allowedActions) || !scope.allowedActions.length || scope.allowedActions.some((action) => !allowedActions.has(action))) {
    throw new Error("Select at least one supported external Active check.");
  }
  const actions = [...new Set(scope.allowedActions)];
  const buttonName = typeof scope.buttonName === "string" ? scope.buttonName.trim() : "";
  const expectedText = typeof scope.expectedText === "string" ? scope.expectedText.trim() : "";
  if (actions.includes("button_click") && (!buttonName || buttonName.length > 100 || !expectedText || expectedText.length > 160 || unsafeButtonName.test(buttonName))) {
    throw new Error("Choose one harmless non-submit button and a visible result to verify.");
  }
  let sqlUrl = "";
  let sqlParameter = "";
  if (actions.includes("sql_injection")) {
    sqlUrl = typeof scope.sqlUrl === "string" ? scope.sqlUrl.trim() : "";
    sqlParameter = typeof scope.sqlParameter === "string" ? scope.sqlParameter.trim() : "";
    let candidate;
    try { candidate = new URL(sqlUrl); } catch { throw new Error("Enter an exact URL with a GET parameter for the SQL injection check."); }
    if (!["http:", "https:"].includes(candidate.protocol) || candidate.origin !== origin || candidate.username || candidate.password || candidate.hash || sqlUrl.length > 2048 || !sqlParameter || sqlParameter.length > 100 || candidate.searchParams.getAll(sqlParameter).length !== 1) {
      throw new Error("The SQL injection check needs one named GET parameter on the same approved origin.");
    }
    if (/\b(?:delete|remove|logout|signout|unsubscribe|purchase|pay|transfer|create|update)\b/i.test(candidate.pathname)) {
      throw new Error("Choose a read-only GET endpoint for the SQL injection check.");
    }
  }
  return { authorizedOrigin: origin, allowedActions: actions, buttonName, expectedText, sqlUrl, sqlParameter };
}

function finding(rule, severity, title, observed, expected, recommendation, evidence) {
  return { rule, severity, title, observed, expected, recommendation, evidence };
}

export async function runExternalActiveCheck(id, { browser, targetUrl, scope }) {
  const context = await browser.newContext();
  const page = await context.newPage();
  const actionsLog = [];
  const blockedWrites = [];
  const blockedOrigins = [];
  page.setDefaultTimeout(5000);
  try {
    await page.goto(targetUrl, { waitUntil: "domcontentloaded", timeout: 15000 });
    if (new URL(page.url()).origin !== scope.authorizedOrigin) throw new Error("The page redirected outside the approved origin.");

    if (id === "form_validator") {
      const result = await page.evaluate(() => {
        const controls = [...document.querySelectorAll("form input[required], form textarea[required], form select[required]")]
          .filter((element) => !element.disabled && element.type !== "hidden" && element.type !== "checkbox" && element.type !== "radio")
          .slice(0, 30);
        return controls.map((element) => {
          const previous = element.value;
          element.value = "";
          const invalidWhenEmpty = !element.validity.valid;
          element.value = previous;
          return { name: element.getAttribute("aria-label") || element.name || element.id || element.tagName.toLowerCase(), invalidWhenEmpty };
        });
      });
      actionsLog.push({ action: "inspect", target: `${result.length} required form controls; no submission` });
      if (!result.length) return { findings: [], actionsLog, applicable: false, coverageNote: "No required form controls were found; custom submit validation was not exercised." };
      const unprotected = result.filter((control) => !control.invalidWhenEmpty);
      return {
        findings: unprotected.length ? [finding("form_required_field", "Major", "Required field accepts an empty value", `${unprotected.length} required control(s) remained valid when empty.`, "Required fields reject empty values.", "Review the native validation rules for these fields.", unprotected.map((control) => control.name).join(", ").slice(0, 300))] : [],
        actionsLog,
        applicable: true,
        coverageNote: "Native required-field constraints only; forms were not submitted.",
      };
    }

    if (id !== "button_click_checker") throw new Error(`Unsupported external Active check: ${id}`);
    const button = page.getByRole("button", { name: scope.buttonName, exact: true });
    if (await button.count() !== 1) throw new Error("The approved button name did not identify exactly one control.");
    const safe = await button.evaluate((element) => element.tagName === "BUTTON" && element.type === "button" && !element.closest("form") && !element.disabled);
    if (!safe) throw new Error("The approved control must be an enabled, non-submit button outside a form.");
    const expected = page.getByText(scope.expectedText, { exact: false }).first();
    if (await expected.isVisible().catch(() => false)) {
      return { findings: [], actionsLog, applicable: false, coverageNote: "Expected result was already visible before clicking, so the effect cannot be verified." };
    }
    await context.route("**/*", async (route) => {
      const method = route.request().method();
      if (new URL(route.request().url()).origin !== scope.authorizedOrigin) {
        blockedOrigins.push(route.request().url());
        await route.abort();
      } else if (!["GET", "HEAD"].includes(method)) {
        blockedWrites.push(method);
        await route.abort();
      } else {
        await route.continue();
      }
    });
    actionsLog.push({ action: "click", target: scope.buttonName });
    await button.click();
    const changed = await expected.waitFor({ state: "visible", timeout: 2500 }).then(() => true).catch(() => false);
    actionsLog.push({ action: "verify visible text", target: scope.expectedText });
    if (blockedWrites.length || blockedOrigins.length) {
      if (blockedWrites.length) actionsLog.push({ action: "block network write", target: `${blockedWrites.length} request(s)` });
      if (blockedOrigins.length) actionsLog.push({ action: "block outside origin", target: `${blockedOrigins.length} request(s)` });
      return { findings: [], actionsLog, applicable: false, coverageNote: "A network write or outside-origin request was blocked; this button needs a dedicated scripted test." };
    }
    return {
      findings: changed ? [] : [finding("button_no_effect", "Major", "Approved button did not show the expected result", `The text "${scope.expectedText}" did not become visible after clicking "${scope.buttonName}".`, "The approved button produces its expected visible result.", "Inspect the button handler and its UI state change in a test environment.", `Clicked exact button name: ${scope.buttonName}; expected visible text: ${scope.expectedText}`)],
      actionsLog,
      applicable: true,
      coverageNote: "One explicitly approved non-submit button was clicked; network writes were blocked.",
    };
  } finally {
    await context.close();
  }
}
