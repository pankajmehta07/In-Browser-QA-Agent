import { expect, test } from "@playwright/test";

test("Conversation titles use readable theme text in selected and unselected rows", async ({ page }, testInfo) => {
  const sessions = ["Test Tasks Page", "Test Login Page"].map((goal, index) => ({ id: `contrast-${index}`, goal,
    targetUrl: "http://127.0.0.1:5173/", status: "completed", controls: [], cases: [], events: [], coverage: {} }));
  await page.route(/\/agent\/sessions(?:\/|$)/, route => {
    const path = new URL(route.request().url()).pathname;
    return route.fulfill({ json: path === "/agent/sessions" ? sessions : sessions.find(item => path.endsWith(item.id)) });
  });
  await page.goto(`http://127.0.0.1:${process.env.QA_TEST_DASHBOARD_PORT || 5174}/`);
  await page.getByRole("button", { name: "Page Agent", exact: true }).click();
  await page.locator(".pa-session-open").filter({ hasText: "Test Tasks Page" }).click();
  for (const theme of ["light", "dark"]) {
    await page.evaluate(theme => document.documentElement.dataset.theme = theme, theme);
    const ink = await page.locator(".pa-page").evaluate(el => getComputedStyle(el).color);
    for (const row of await page.locator(".pa-session-open").all()) {
      await expect(row.locator("strong")).toHaveCSS("color", ink);
      await row.hover();
      await expect(row.locator("strong")).toHaveCSS("color", ink);
    }
    await page.screenshot({ path: testInfo.outputPath(`conversation-${theme}.png`), fullPage: true });
  }
});

test("Login exploration asks for credentials and confirmed outcomes inline", async ({ page }, testInfo) => {
  let answered = false;
  const session = { id: "login-agent", goal: "Test Login Page", targetUrl: "http://127.0.0.1:5173/", status: "waiting_for_user",
    pending: { id: "credentials", kind: "question", purpose: "login_test_data", text: "Provide a dedicated test account and expected outcomes." },
    events: [], controls: [], cases: [], coverage: {} };
  await page.route(/\/agent\/sessions(?:\/|$)/, route => {
    if (route.request().method() === "POST") {
      expect(route.request().postDataJSON().answer).toMatchObject({ username: "user@example.com", password: "password123", successTarget: "Dashboard", errorTarget: "Invalid credentials", negativeAuthorized: true });
      answered = true;
      return route.fulfill({ json: { ...session, status: "completed", pending: null } });
    }
    return route.fulfill({ json: new URL(route.request().url()).pathname === "/agent/sessions" ? [session] : session });
  });
  await page.goto(`http://127.0.0.1:${process.env.QA_TEST_DASHBOARD_PORT || 5174}/`);
  await page.getByRole("button", { name: "Page Agent", exact: true }).click();
  await page.locator(".pa-session-open").filter({ hasText: "Test Login Page" }).click();
  await page.getByLabel("Valid username or email", { exact: true }).fill("user@example.com");
  await page.getByLabel("Valid password", { exact: true }).fill("password123");
  await expect(page.getByLabel("Valid password", { exact: true })).toHaveAttribute("type", "password");
  await page.getByLabel("Successful login shows", { exact: true }).fill("Dashboard");
  await page.getByLabel("Rejected login shows", { exact: true }).fill("Invalid credentials");
  await page.getByRole("checkbox", { name: /authorize negative login/ }).check();
  await page.screenshot({ path: testInfo.outputPath("login-question-desktop.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  if (await page.locator(".app-sidebar.open").count()) await page.locator(".app-sidebar.open").getByRole("button", { name: "Close navigation", exact: true }).click();
  await expect(page.locator(".app-sidebar")).not.toBeInViewport();
  await expect(page.locator(".pa-page")).toHaveJSProperty("scrollWidth", await page.locator(".pa-page").evaluate(el => el.clientWidth));
  await page.screenshot({ path: testInfo.outputPath("login-question-mobile.png"), fullPage: true });
  await page.getByRole("button", { name: "Prepare login cases", exact: true }).click();
  await expect(page.getByLabel("Valid password", { exact: true })).toHaveCount(0);
  expect(answered).toBe(true);
});

test("Draft editor offers a native due-date picker and saves ISO dates", async ({ page }, testInfo) => {
  let saved = false;
  const current = { id: "dates", goal: "Review task due date", status: "completed", events: [],
    controls: [{ name: "Due date", role: "textbox", tag: "input", type: "date", constraints: { min: "2026-01-01", max: "2027-12-31" } }],
    coverage: {}, cases: [{ id: "date-case", name: "Persist task due date", expected: "Saved date is retained", status: "ready",
      setupSteps: [], steps: [{ action: "type", target: "Due date", value: "2026-11-13" }], cleanupSteps: [] }] };
  await page.route(/\/agent\/sessions(?:\/|$)/, route => {
    if (route.request().method() === "PUT") {
      const draft = route.request().postDataJSON();
      expect(draft.steps[0].value).toBe("2026-12-15");
      expect(draft.steps[1]).toMatchObject({ action: "type", target: "Due date", value: "2026-12-16" });
      current.cases = [draft]; saved = true;
      return route.fulfill({ json: draft });
    }
    return route.fulfill({ json: new URL(route.request().url()).pathname === "/agent/sessions" ? [current] : current });
  });
  await page.goto(`http://127.0.0.1:${process.env.QA_TEST_DASHBOARD_PORT || 5174}/`);
  await page.getByRole("button", { name: "Page Agent", exact: true }).click();
  await page.locator(".pa-session-open").filter({ hasText: "Review task due date" }).click();
  await page.getByRole("button", { name: "Edit", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Edit draft test" });
  await expect(dialog.getByRole("button", { name: "Add Due date to Setup", exact: true })).toHaveCount(0);
  await expect(dialog.getByRole("button", { name: "Add Due date to Cleanup (optional)", exact: true })).toHaveCount(0);
  const input = dialog.getByLabel("Test step 1 value", { exact: true });
  await expect(input).toHaveAttribute("type", "date");
  await expect(input).toHaveAttribute("min", "2026-01-01");
  await expect(input).toHaveValue("2026-11-13");
  await input.fill("2026-12-15");
  await dialog.getByRole("button", { name: "Add Due date to Test", exact: true }).click();
  await dialog.getByLabel("Test step 2 value", { exact: true }).fill("2026-12-16");
  await page.screenshot({ path: testInfo.outputPath("date-editor-desktop.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(dialog).toHaveJSProperty("scrollWidth", await dialog.evaluate(el => el.clientWidth));
  await page.screenshot({ path: testInfo.outputPath("date-editor-mobile.png"), fullPage: true });
  await dialog.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(dialog).not.toBeVisible();
  expect(saved).toBe(true);
});

test("Page Agent pauses for permission and displays editable drafts", async ({ page }, testInfo) => {
  let current = null;
  await page.route(/\/agent\/sessions(?:\/|$)/, async route => {
    const url = new URL(route.request().url());
    const method = route.request().method();
    if (url.pathname === "/agent/sessions" && method === "GET") {
      return route.fulfill({ json: current ? [{ id: current.id, goal: current.goal, status: current.status }] : [] });
    }
    if (url.pathname === "/agent/sessions" && method === "POST") {
      current = { id: "agent-1", goal: "test Projects", targetUrl: "http://127.0.0.1:5173/projects",
        status: "waiting_for_user", events: [{ id: "e1", kind: "observation", text: "Found 3 controls." }],
        pending: { id: "p1", kind: "permission", text: "Allow Delete on Apollo?", action: "Delete", record: "Apollo" },
        controls: [{ id: "c1", name: "Create Project", role: "button" },
          { id: "owner", name: "Project Owner", role: "combobox", kind: "dropdown", dialog: "Create Project",
            options: [{ label: "Neev Badu", value: "neev" }, { label: "Maya Chen", value: "maya" }],
            allowedActions: ["select", "check_value"], purpose: "Choose the project's owner from existing team members." }],
        coverage: { status: "partial", skipped: [] }, cases: [] };
      return route.fulfill({ status: 201, json: current });
    }
    if (url.pathname.endsWith("/respond")) {
      current = { ...current, status: "completed", pending: null,
        targetPage: { name: "Projects", url: "http://127.0.0.1:5173/" },
        features: [{ id: "create", label: "Create and cancel" }],
        coverage: { status: "partial", draftedFeatures: 1, skipped: [] },
        events: [...current.events, { id: "e2", kind: "decision", text: "Denied: Delete on Apollo." }],
        cases: [{ id: "case-1", featureId: "create", name: "Create project", category: "Projects", expected: "Project appears",
          setupSteps: [], steps: [{ action: "click", target: "Create Project" },
            { action: "check_visible", target: "Create Project" }], cleanupSteps: [], status: "ready", reasons: [] }] };
      return route.fulfill({ json: current });
    }
    if (url.pathname.endsWith("/agent-1") && method === "GET") return route.fulfill({ json: current });
    return route.fulfill({ status: 404, json: { errorMessage: "Not mocked" } });
  });
  await page.goto(`http://127.0.0.1:${process.env.QA_TEST_DASHBOARD_PORT || 5174}/`);
  await page.getByRole("button", { name: "Page Agent" }).click();
  await page.getByRole("textbox", { name: "Website URL" }).fill("http://127.0.0.1:5173/projects");
  await page.getByLabel("Agent mode", { exact: true }).selectOption("legacy");
  await page.getByRole("textbox", { name: "Testing goal" }).fill("test Projects");
  await page.getByRole("button", { name: "Start exploring" }).click();
  await expect(page.getByText("Allow Delete on Apollo?")).toBeVisible();
  await page.getByRole("button", { name: "Deny" }).click();
  await expect(page.locator(".pa-case").getByText("Create project")).toBeVisible();
  await expect(page.getByRole("button", { name: "Save to Test Library" })).toBeVisible();
  await expect(page.locator(".pa-target-scope").getByText("Projects", { exact: true })).toBeVisible();
  await expect(page.getByText("1 / 1 features drafted")).toBeVisible();
  await expect(page.locator(".pa-feature-list").getByText("1 draft test")).toBeVisible();
  await page.locator(".pa-control-list summary").filter({ hasText: "Project Owner" }).click();
  await expect(page.getByText("Neev Badu, Maya Chen")).toBeVisible();
  await expect(page.getByText("Choose the project's owner from existing team members.")).toBeVisible();
  await expect(page.getByText("select, check_value", { exact: false })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("desktop.png"), fullPage: true });
});

test("Page Agent keeps composer and evidence reachable on mobile", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route(/\/agent\/sessions(?:\/|$)/, route => route.fulfill({ json: [] }));
  await page.goto(`http://127.0.0.1:${process.env.QA_TEST_DASHBOARD_PORT || 5174}/`);
  await page.getByRole("button", { name: "Open navigation" }).click();
  await page.getByRole("button", { name: "Page Agent" }).click();
  await expect(page.getByRole("textbox", { name: "Website URL" })).toBeVisible();
  await page.getByRole("tab", { name: "Evidence and tests" }).click();
  await expect(page.getByText("Nothing explored yet")).toBeVisible();
  await page.getByRole("tab", { name: "Conversation" }).click();
  await expect(page.getByRole("textbox", { name: "Testing goal" })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("mobile.png"), fullPage: true });
});

test("Draft review identifies exact fields and offers observed select options", async ({ page }, testInfo) => {
  const issues = [
    { code: "wrong_action", category: "correction", field: "step", group: "steps", stepIndex: 1, target: "Project Owner",
      message: "Test step 2: Project Owner is a dropdown. Choose an available option.", suggestedAction: "select",
      options: [{ label: "Neev Badu", value: "neev" }, { label: "Maya Chen", value: "maya" }] },
    { code: "wrong_form", category: "correction", field: "step", group: "steps", stepIndex: 2, target: "Save Project",
      message: "Test step 3: Use Create Project to submit the create form.", suggestedTarget: "Create Project", options: [] },
    { code: "missing_expected", category: "input", field: "expected", message: "Expected result: describe the successful outcome." },
  ];
  let current = { id: "review", goal: "Review Projects draft", status: "failed", error: "AI provider quota reached.", events: [], controls: [
    { id: "owner", name: "Project Owner", role: "combobox", tag: "select", options: issues[0].options }],
    coverage: { status: "partial" }, cases: [{ id: "draft", name: "Create project review", category: "Projects",
      expected: "", status: "needs_input", reasons: issues.map(issue => issue.message), inputIssues: issues,
      setupSteps: [], cleanupSteps: [], steps: [{ action: "click", target: "Create Project" },
        { action: "type", target: "Project Owner", value: "Test Owner" },
        { action: "click", target: "Save Project" }, { action: "check_visible", target: "Projects" }] }] };
  await page.route(/\/agent\/sessions(?:\/|$)/, async route => {
    const request = route.request();
    if (request.method() === "PUT") {
      const draft = request.postDataJSON();
      expect(draft.steps[1]).toMatchObject({ action: "select", target: "Project Owner", value: "maya" });
      expect(draft.steps[2].target).toBe("Create Project");
      current.cases = [{ ...draft, status: "ready", inputIssues: [], reasons: [] }];
      return route.fulfill({ json: current.cases[0] });
    }
    return route.fulfill({ json: new URL(request.url()).pathname === "/agent/sessions" ? [current] : current });
  });
  await page.goto(`http://127.0.0.1:${process.env.QA_TEST_DASHBOARD_PORT || 5174}/`);
  await page.getByRole("button", { name: "Page Agent" }).click();
  await page.locator(".pa-session-open").filter({ hasText: "Review Projects draft" }).click();
  await expect(page.getByText("Generation stopped", { exact: true })).toBeVisible();
  await expect(page.getByText("AI provider quota reached.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Edit", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Edit draft test" });
  await expect(dialog.getByRole("button", { name: /Add Due date to/ })).toHaveCount(0);
  await expect(dialog.getByText("Project Owner is a dropdown", { exact: false }).first()).toBeVisible();
  await expect(dialog.getByRole("combobox", { name: "Test step 2 value" })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("field-errors.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await dialog.getByRole("combobox", { name: "Test step 2 value" }).scrollIntoViewIfNeeded();
  await expect(dialog).toHaveJSProperty("scrollWidth", await dialog.evaluate(element => element.clientWidth));
  await page.screenshot({ path: testInfo.outputPath("mobile-field-review.png"), fullPage: true });
  await page.setViewportSize({ width: 1280, height: 800 });
  await dialog.getByRole("combobox", { name: "Test step 2 value" }).selectOption("maya");
  await dialog.getByRole("button", { name: "Use Create Project", exact: true }).click();
  await dialog.getByRole("textbox", { name: "Expected result", exact: true }).fill("Project appears in the list");
  await page.screenshot({ path: testInfo.outputPath("field-review.png"), fullPage: true });
  await dialog.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await expect(page.locator(".pa-case").getByText("Ready", { exact: true })).toBeVisible();
});

test("Page Agent confirms conversation deletion and returns to new exploration", async ({ page }) => {
  let deleted = false;
  const session = { id: "delete-me", goal: "Disposable conversation", targetUrl: "http://127.0.0.1:5173/",
    status: "completed", events: [], controls: [], cases: [], coverage: {} };
  await page.route(/\/agent\/sessions(?:\/|$)/, route => {
    const request = route.request();
    if (request.method() === "DELETE") { deleted = true; return route.fulfill({ json: { id: session.id, deleted: true } }); }
    return route.fulfill({ json: new URL(request.url()).pathname === "/agent/sessions" ? deleted ? [] : [session] : session });
  });
  await page.goto(`http://127.0.0.1:${process.env.QA_TEST_DASHBOARD_PORT || 5174}/`);
  await page.getByRole("button", { name: "Page Agent", exact: true }).click();
  await page.getByRole("button", { name: /Disposable conversation.*completed/ }).click();
  await page.getByRole("button", { name: "Delete conversation: Disposable conversation", exact: true }).click();
  const confirmation = page.getByRole("dialog", { name: "Delete conversation?" });
  await expect(confirmation.getByText(/Published tests and run history will be kept/)).toBeVisible();
  await confirmation.getByRole("button", { name: "Cancel", exact: true }).click();
  expect(deleted).toBe(false);
  await page.getByRole("button", { name: "Delete conversation: Disposable conversation", exact: true }).click();
  await confirmation.getByRole("button", { name: "Delete conversation", exact: true }).click();
  await expect(page.getByRole("textbox", { name: "Testing goal", exact: true })).toBeVisible();
  await expect(page.getByText("No conversations yet.")).toBeVisible();
  expect(deleted).toBe(true);
});
