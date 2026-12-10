import fs from "node:fs/promises";
import crypto from "node:crypto";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { extractAccessibilitySnapshot } from "./accessibility.js";
import { resolveButton, resolveField } from "./resolver.js";
import { getBrowserStartUrl } from "./targetUrl.js";
import { getReadyAuthProfile, restoreAuthCookies, saveAuthCookies } from "./authProfile.js";
import { checkVisualRegression } from "./visualRegression.js";
import { analyzeSite } from "./siteAnalyzer.js";
import { activeChecks, classifyFinding } from "./analysisReport.js";
import { isDemoTarget } from "./targetUrl.js";
import { instructionForFinding } from "./findingInstructions.js";
import { assertTargetAllowed, protectContext } from "./targetPolicy.js";

const currentFilePath = fileURLToPath(import.meta.url);
const currentDirectory = path.dirname(currentFilePath);
const screenshotsDirectory = path.join(currentDirectory, "..", "data", "screenshots");
const tracesDirectory = path.join(currentDirectory, "..", "data", "traces");

export function getBrowserLaunchOptions(environment = process.env) {
  const isCi = parseBoolean(environment.CI, false);
  const headless = parseBoolean(environment.QA_HEADLESS, isCi);
  const defaultSlowMo = isCi ? 0 : 300;
  const configuredSlowMo = Number(environment.QA_SLOW_MO);
  const hasValidSlowMo =
    environment.QA_SLOW_MO !== undefined &&
    Number.isFinite(configuredSlowMo) &&
    configuredSlowMo >= 0;

  return {
    headless,
    slowMo: hasValidSlowMo ? configuredSlowMo : defaultSlowMo,
  };
}

function parseBoolean(value, fallback) {
  if (value === undefined) {
    return fallback;
  }

  return ["1", "true", "yes", "on"].includes(
    String(value).trim().toLowerCase(),
  );
}

export async function runHardcodedLoginTest() {
  const startedAt = new Date();
  const browser = await chromium.launch(getBrowserLaunchOptions());

  const page = await browser.newPage();

  const steps = [];

  try {
    await page.goto(getBrowserStartUrl());

    await runStep(steps, "Open login page", async () => {
      await expect(page.getByRole("heading", { name: "Login" })).toBeVisible();
    });

    await runStep(steps, "Type email", async () => {
      await page.getByLabel("Email", { exact: true }).fill("user@example.com");
    });

    await runStep(steps, "Type password", async () => {
      await page.getByLabel("Password", { exact: true }).fill("password123");
    });

    await runStep(steps, "Click Login", async () => {
      await page.getByRole("button", { name: "Login" }).click();
    });

    await runStep(steps, "Check Dashboard is visible", async () => {
      await expect(page.getByText("Dashboard")).toBeVisible();
    });

    await runStep(steps, "Click Settings", async () => {
      await page.getByRole("button", { name: "Settings" }).click();
    });

    await runStep(
      steps,
      "Check email field contains user@example.com",
      async () => {
        await expect(
          page.getByLabel("Email", { exact: true }),
        ).toHaveValue("user@example.com");
      },
    );

    const finishedAt = new Date();

    return {
      status: "passed",
      startedAt,
      finishedAt,
      durationMs: finishedAt - startedAt,
      steps,
    };
  } catch (error) {
    const finishedAt = new Date();

    return {
      status: "failed",
      startedAt,
      finishedAt,
      durationMs: finishedAt - startedAt,
      errorMessage: error.message,
      steps,
    };
  } finally {
    await browser.close();
  }
}

export async function runStructuredTest(stepsToRun, options = {}) {
  const first = stepsToRun[0];
  if (!options.targetUrl && ['goto', 'navigate'].includes(first?.action) && /^https?:\/\//i.test(first.target)) {
    options = { ...options, targetUrl: first.target };
  }
  await assertTargetAllowed(options.targetUrl || getBrowserStartUrl());
  const startedAt = new Date();
  const session = await openBrowserSession(options);
  const page = session.page;
  const abort = () => session.close().catch(() => {});
  options.signal?.addEventListener("abort", abort, { once: true });
  let activePage = page;

  const steps = [];
  let initialAccessibilitySnapshot = [];
  let visual = null;
  let tracing = false;

  try {
    await protectContext(page.context(), options.targetUrl || getBrowserStartUrl());
    await page.context().tracing.start({ screenshots: true, snapshots: true, sources: false });
    tracing = true;
    await page.goto(getBrowserStartUrl(options.targetUrl, options.variant));

    initialAccessibilitySnapshot = await extractAccessibilitySnapshot(page);

    for (const step of stepsToRun) {
      options.signal?.throwIfAborted();
      const nextPage = await executeStructuredStep(activePage, steps, step);
      if (nextPage) activePage = nextPage;
    }

    if (options.visualTestId) {
      visual = await checkVisualRegression(activePage, {
        testId: options.visualTestId,
        targetUrl: options.targetUrl,
        variant: options.variant,
      });
      if (visual.status === "changed" || visual.status === "incompatible") {
        throw new Error(visual.reason || `Visual regression: ${visual.changedPercent}% of screenshot pixels changed.`);
      }
    }

    const finalAccessibilitySnapshot = await extractAccessibilitySnapshot(activePage);
    await page.context().tracing.stop();
    tracing = false;
    const finishedAt = new Date();

    return {
      status: "passed",
      targetUrl: getBrowserStartUrl(options.targetUrl, options.variant),
      usedSavedSession: Boolean(options.useSavedSession),
      startedAt,
      finishedAt,
      durationMs: finishedAt - startedAt,
      generatedSteps: stepsToRun,
      steps,
      visual,
      accessibility: {
        initial: initialAccessibilitySnapshot,
        final: finalAccessibilitySnapshot,
      },
    };
  } catch (error) {
    const evidencePage = [...page.context().pages()].reverse().find((candidate) => !candidate.isClosed()) || activePage;
    const finalAccessibilitySnapshot = await extractAccessibilitySnapshot(evidencePage);
    const screenshot = await captureFailureScreenshot(evidencePage);
    let trace = null;
    if (tracing && !page.isClosed()) {
      try {
        await fs.mkdir(tracesDirectory, { recursive: true });
        const name = `${crypto.randomUUID()}.zip`;
        await page.context().tracing.stop({ path: path.join(tracesDirectory, name) });
        trace = { urlPath: `/traces/${name}` };
        tracing = false;
      } catch { /* A closed browser may not have a usable trace. */ }
    }
    const finishedAt = new Date();

    return {
      status: "failed",
      targetUrl: getBrowserStartUrl(options.targetUrl, options.variant),
      usedSavedSession: Boolean(options.useSavedSession),
      startedAt,
      finishedAt,
      durationMs: finishedAt - startedAt,
      generatedSteps: stepsToRun,
      errorMessage: error.message,
      steps,
      visual,
      screenshot,
      trace,
      accessibility: {
        initial: initialAccessibilitySnapshot,
        final: finalAccessibilitySnapshot,
      }
    };
  } finally {
    if (tracing) await page.context().tracing.stop().catch(() => {});
    options.signal?.removeEventListener("abort", abort);
    await session.close();
  }
}

async function openBrowserSession(options) {
  if (options.useSavedSession) {
    const profile = await getReadyAuthProfile(options.targetUrl, options.authRoot);
    if (!profile) throw new Error("No saved browser session exists for this website.");
    if (profile.encrypted) {
      const browser = await chromium.launch(getBrowserLaunchOptions());
      const context = await browser.newContext({ storageState: profile.storageState });
      return { page: await context.newPage(), close: () => browser.close() };
    }

    const context = await chromium.launchPersistentContext(profile.directory, {
      ...getBrowserLaunchOptions(),
      channel: profile.channel === "chromium" ? undefined : profile.channel,
    });
    try {
      await restoreAuthCookies(context, options.targetUrl, options.authRoot);
    } catch (error) {
      await context.close();
      throw error;
    }
    return {
      page: context.pages()[0] || await context.newPage(),
      close: async () => {
        try {
          await saveAuthCookies(context, options.targetUrl, options.authRoot);
        } finally {
          await context.close();
        }
      },
    };
  }

  const browser = await chromium.launch(getBrowserLaunchOptions());
  const context = await browser.newContext();
  return { page: await context.newPage(), close: () => browser.close() };
}

async function executeStructuredStep(page, steps, step) {
  if (step.action === "navigate") {
    await runStep(steps, `Open URL ${step.target}`, async () => {
      if (new URL(step.target).origin !== new URL(page.url()).origin) throw new Error("Navigation leaves the authorized website.");
      await assertTargetAllowed(step.target);
      await page.goto(step.target, { waitUntil: "domcontentloaded" });
    });
    return;
  }
  if (step.action === "check_url") {
    await runStep(steps, `Check that URL contains ${step.value}`, async () => {
      await expect.poll(() => page.url()).toContain(step.value);
    });
    return;
  }
  if (step.locator) {
    await runStep(steps, `${step.action}: ${step.target}`, async () => {
      const observed = new URL(step.locator.url);
      const actual = new URL(page.url());
      observed.hash = "";
      actual.hash = "";
      if (observed.href !== actual.href) throw new Error(`This control was observed on ${observed.href}, but the browser is on ${actual.href}. Reobserve this workflow before running it.`);
      const locator = step.locator.selector ? page.locator(step.locator.selector) : page.getByRole(step.locator.role, { name: step.locator.name, exact: true });
      if (step.action === "check_hidden" && await locator.count() === 0) return;
      await expect(locator, `Expected one observed control "${step.target}". Inspect the page and edit this step.`).toHaveCount(1);
      if (step.action === "click" || step.action === "goto") await locator.click();
      else if (step.action === "type") await locator.fill(step.value);
      else if (step.action === "clear") await locator.fill("");
      else if (step.action === "double_click") await locator.dblclick();
      else if (step.action === "select") await locator.selectOption({ label: step.value });
      else if (step.action === "check") await locator.check();
      else if (step.action === "uncheck") await locator.uncheck();
      else if (step.action === "hover") await locator.hover();
      else if (step.action === "press") await locator.press(step.value);
      else if (step.action === "check_visible" || step.action === "wait_for") await expect(locator).toBeVisible();
      else if (step.action === "check_hidden") await expect(locator).toBeHidden();
      else if (step.action === "check_text") await expect(locator).toHaveText(step.value);
      else if (step.action === "check_contains") await expect(locator).toContainText(step.value);
      else if (step.action === "check_value") await expect(locator).toHaveValue(step.value);
      else if (step.action === "check_enabled") await expect(locator).toBeEnabled();
      else if (step.action === "check_disabled") await expect(locator).toBeDisabled();
      else if (step.action === "check_checked") await expect(locator).toBeChecked();
      else if (step.action === "check_unchecked") await expect(locator).not.toBeChecked();
      else throw new Error(`Unsupported grounded action ${step.action}`);
    });
    return;
  }
  if (step.action === "check_finding") {
    await runStep(steps, instructionForFinding({ rule: step.rule })?.slice(0, -1) || `Recheck ${step.rule}`, async () => {
      const currentUrl = page.url();
      const currentLocation = `${new URL(currentUrl).pathname}${new URL(currentUrl).search}`;
      const expectedLocation = step.location === "current" ? currentLocation : step.location;
      if (currentLocation !== expectedLocation) {
        throw new Error(`This finding belongs to ${step.location}, but the browser is on ${currentLocation}.`);
      }
      const { toolId } = classifyFinding(step.rule);
      const requiresActive = activeChecks.some((check) => check.id === toolId);
      if (requiresActive && !isDemoTarget(currentUrl)) {
        throw new Error("External active findings need a site-specific, authorized scenario.");
      }
      const report = await analyzeSite(currentUrl, {
        mode: requiresActive ? "active" : "passive",
        issueLimit: Number.MAX_SAFE_INTEGER,
        maxPages: 1,
      });
      const tool = report.toolResults.find((item) => item.toolId === toolId);
      if (!tool || !["passed", "failed"].includes(tool.status)) {
        throw new Error(`${tool?.label || toolId} could not complete its recheck: ${tool?.skippedReason || report.limitations.join(" ")}`);
      }
      const matching = report.issues.filter((issue) => issue.rule === step.rule && issue.location === expectedLocation);
      if (matching.length) {
        const finding = matching[0];
        const error = new Error(`${matching.length} matching finding(s) remain on ${expectedLocation}: ${finding.observed}`);
        error.finding = {
          rule: finding.rule,
          title: finding.title,
          url: finding.url,
          observed: finding.observed,
          evidence: finding.evidence,
          expected: finding.expected,
          recommendation: finding.recommendation,
        };
        throw error;
      }
      return { toolId, scanId: report.scan.id, pagesChecked: report.summary.pages };
    });
    return;
  }

  if (step.action === "check_accessibility_issue") {
    await runStep(steps, `Check that accessibility issue "${step.target}" is absent`, async () => {
      const result = await new AxeBuilder({ page }).analyze();
      const matching = result.violations.filter((violation) => violation.help.toLowerCase() === step.target.toLowerCase());
      if (matching.length) throw new Error(`${matching[0].nodes.length} affected element(s) remain: ${matching[0].help}`);
      return { toolId: "accessibility_audit", pagesChecked: 1 };
    });
    return;
  }

  if (step.action === "goto") {
    await runStep(steps, `Go to ${step.target}`, async () => {
      if (/^https?:\/\//i.test(step.target)) {
        if (new URL(step.target).origin !== new URL(page.url()).origin) throw new Error("Navigation leaves the authorized website.");
        await assertTargetAllowed(step.target);
        await page.goto(step.target);
        return;
      }
      const { locator, ...resolution } = await resolveButton(page, step.target);
      if (locator) { await locator.click(); return resolution; }
      await expect(page.getByRole("heading", { name: step.target, exact: true })).toBeVisible();
    });

    return;
  }

  if (step.action === "type") {
    await runStep(steps, `Type into ${step.target}`, async () => {
      const { locator, ...resolution } = await resolveField(page, step.target);
      await locator.fill(step.value);
      return resolution;
    });

    return;
  }

  if (step.action === "clear") {
    await runStep(steps, `Clear ${step.target}`, async () => {
      const { locator, ...resolution } = await resolveField(page, step.target);
      await locator.clear();
      return resolution;
    });

    return;
  }

  if (step.action === "click") {
    await runResolvedClickStep(page, steps, step);
    return;
  }

  if (step.action === "double_click") {
    await runStep(steps, `Double click ${step.target}`, async () => {
      await (await findTarget(page, step.target)).dblclick();
    });

    return;
  }

  if (step.action === "select") {
    await runStep(steps, `Select ${step.value} from ${step.target}`, async () => {
      await (await findTarget(page, step.target)).selectOption({ label: step.value });
    });

    return;
  }

  if (step.action === "check" || step.action === "uncheck") {
    const verb = step.action === "check" ? "Check" : "Uncheck";

    await runStep(steps, `${verb} ${step.target}`, async () => {
      const locator = await findTarget(page, step.target);

      if (step.action === "check") {
        await locator.check();
      } else {
        await locator.uncheck();
      }
    });

    return;
  }

  if (step.action === "press") {
    await runStep(steps, `Press ${step.value} in ${step.target}`, async () => {
      await (await findTarget(page, step.target)).press(step.value);
    });

    return;
  }

  if (step.action === "press_escape") {
    await runStep(steps, "Press Escape", async () => {
      await page.keyboard.press("Escape");
    });

    return;
  }

  if (step.action === "hover") {
    await runStep(steps, `Hover over ${step.target}`, async () => {
      await (await findTarget(page, step.target)).hover();
    });

    return;
  }

  if (step.action === "wait_for") {
    let foundPage;
    await runStep(steps, `Wait for ${step.target}`, async () => {
      await expect.poll(async () => {
        for (const candidatePage of [...page.context().pages()].reverse()) {
          if (candidatePage.isClosed()) continue;
          for (const locator of targetCandidates(candidatePage, step.target)) {
            if (await locator.first().isVisible().catch(() => false)) {
              foundPage = candidatePage;
              return true;
            }
          }
        }
        return false;
      }, { timeout: 15_000, message: `Waiting for "${step.target}" to become visible` }).toBe(true);
    });

    return foundPage;
  }

  if (step.action === "check_visible") {
    await runStep(steps, `Check ${step.target} is visible`, async () => {
      await expect(await findTarget(page, step.target)).toBeVisible();
    });

    return;
  }

  if (step.action === "check_hidden") {
    await runStep(steps, `Check ${step.target} is hidden`, async () => {
      await expect(await findTarget(page, step.target, { allowMissing: true })).toBeHidden();
    });

    return;
  }

  if (step.action === "check_contains") {
    await runStep(
      steps,
      `Check ${step.target} contains ${step.value}`,
      async () => {
        const locator = await findTarget(page, step.target);
        const isFormControl = await locator.evaluate((element) =>
          ["INPUT", "TEXTAREA", "SELECT"].includes(element.tagName),
        );

        if (isFormControl) {
          await expect(locator).toHaveValue(new RegExp(escapeRegExp(step.value)));
        } else {
          await expect(locator).toContainText(step.value);
        }
      },
    );

    return;
  }

  if (step.action === "check_page_title") {
    await runStep(steps, `Check page title contains ${step.value}`, async () => {
      await expect(page).toHaveTitle(new RegExp(escapeRegExp(step.value)));
    });

    return;
  }

  if (step.action === "check_text") {
    await runStep(steps, `Check ${step.target} has text ${step.value}`, async () => {
      await expect(await findTarget(page, step.target)).toHaveText(step.value);
    });

    return;
  }

  if (step.action === "check_value") {
    await runStep(steps, `Check ${step.target} equals ${step.value}`, async () => {
      await expect(await findTarget(page, step.target)).toHaveValue(step.value);
    });

    return;
  }

  const stateMatchers = {
    check_enabled: ["enabled", (locator) => expect(locator).toBeEnabled()],
    check_disabled: ["disabled", (locator) => expect(locator).toBeDisabled()],
    check_checked: ["checked", (locator) => expect(locator).toBeChecked()],
    check_unchecked: ["unchecked", (locator) => expect(locator).not.toBeChecked()],
  };

  if (stateMatchers[step.action]) {
    const [state, assertion] = stateMatchers[step.action];
    await runStep(steps, `Check ${step.target} is ${state}`, async () => {
      await assertion(await findTarget(page, step.target));
    });

    return;
  }

  throw new Error(`Unsupported action: ${step.action}`);
}

async function findTarget(page, target, options = {}) {
  const candidates = targetCandidates(page, target);
  if (options.allowMissing) {
    for (const candidate of candidates) {
      if (await candidate.count()) return candidate.first();
    }
    return page.getByText(target, { exact: true }).first();
  }
  return waitForVisibleCandidate(candidates, target);
}

async function waitForVisibleCandidate(candidates, target) {
  let visibleCandidate;
  try {
    await expect.poll(async () => {
      for (const candidate of candidates) {
        if (await candidate.first().isVisible().catch(() => false)) {
          visibleCandidate = candidate.first();
          return true;
        }
      }
      return false;
    }, { timeout: 10_000, intervals: [100, 250, 500] }).toBe(true);
  } catch {
    throw new Error(`Unable to find target "${target}" within 10 seconds`);
  }
  return visibleCandidate;
}

function targetCandidates(page, target) {
  return [
    page.getByLabel(target, { exact: true }),
    page.getByRole("heading", { name: target, exact: true }),
    page.getByRole("textbox", { name: target, exact: true }),
    page.getByRole("combobox", { name: target, exact: true }),
    page.getByRole("checkbox", { name: target, exact: true }),
    page.getByRole("radio", { name: target, exact: true }),
    page.getByRole("button", { name: target, exact: true }),
    page.getByRole("link", { name: target, exact: true }),
    page.getByPlaceholder(target, { exact: true }),
    page.getByText(target, { exact: true }),
    page.getByText(target, { exact: false }),
  ];
}

function escapeRegExp(value) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

async function runStep(steps, name, action) {
  const startedAt = new Date();

  try {
    const details = await action();

    const finishedAt = new Date();

    steps.push({
      name,
      status: "passed",
      durationMs: finishedAt - startedAt,
      ...(details || {}),
    });
  } catch (error) {
    const finishedAt = new Date();

    steps.push({
      name,
      status: "failed",
      durationMs: finishedAt - startedAt,
      errorMessage: error.message,
      ...(error.finding ? { finding: error.finding } : {}),
    });

    throw error;
  }
}

async function captureFailureScreenshot(page) {
  await fs.mkdir(screenshotsDirectory, { recursive: true });

  const filename = `failure-${Date.now()}.png`;
  const absolutePath = path.join(screenshotsDirectory, filename);

  await page.screenshot({
    path: absolutePath,
    fullPage: true
  });

  return {
    filename,
    urlPath: `/screenshots/${filename}`,
    absolutePath
  };
}

async function runResolvedClickStep(page, steps, step) {
  const startedAt = new Date();
  const exactLink = page.getByRole("link", { name: step.target, exact: true }).and(page.locator(':visible'));
  const exactOption = page.getByRole("option", { name: step.target, exact: true }).and(page.locator(':visible'));
  const exactButton = page.getByRole("button", { name: step.target, exact: true }).first();
  let directLocator = null;
  let directRole = null;
  if (!(await exactButton.count())) {
    if (await exactLink.count()) {
      directLocator = (await resolveButton(page, step.target)).locator;
      if (!directLocator) throw new Error(`Ambiguous link target "${step.target}"`);
      directRole = 'link';
    } else if (await exactOption.count() === 1) { directLocator = exactOption; directRole = 'option'; }
  }
  if (directLocator) {
    await runStep(steps, `Click ${step.target}`, async () => {
      await directLocator.click();
      return { selectorUsed: `role=${directRole}[name="${step.target}"]`, resolutionStrategy: 'exact_role_match', confidence: 1 };
    });
    return;
  }
  const resolution = await resolveButton(page, step.target);

  if (!resolution.locator) {
    const finishedAt = new Date();

    steps.push({
      name: `Click ${step.target}`,
      status: "failed",
      durationMs: finishedAt - startedAt,
      selectorUsed: null,
      wasHealed: false,
      oldSelector: resolution.oldSelector,
      newSelector: null,
      resolutionStrategy: resolution.resolutionStrategy,
      confidence: resolution.confidence,
      estimatedCostUsd: resolution.estimatedCostUsd,
      resolutionAttempts: resolution.attempts,
      errorMessage: `Unable to resolve button "${step.target}"`
    });

    throw new Error(`Unable to resolve button "${step.target}"`);
  }

  try {
    await resolution.locator.click();
  } catch (error) {
    steps.push({
      name: `Click ${step.target}`,
      status: "failed",
      durationMs: new Date() - startedAt,
      selectorUsed: resolution.selectorUsed,
      wasHealed: resolution.wasHealed,
      oldSelector: resolution.oldSelector,
      newSelector: resolution.newSelector,
      resolutionStrategy: resolution.resolutionStrategy,
      confidence: resolution.confidence,
      resolutionAttempts: resolution.attempts,
      errorMessage: error.message,
    });
    throw error;
  }

  const finishedAt = new Date();

  steps.push({
    name: `Click ${step.target}`,
    status: "passed",
    durationMs: finishedAt - startedAt,
    selectorUsed: resolution.selectorUsed,
    wasHealed: resolution.wasHealed,
    oldSelector: resolution.oldSelector,
    newSelector: resolution.newSelector,
    resolutionStrategy: resolution.resolutionStrategy,
    confidence: resolution.confidence,
    estimatedCostUsd: resolution.estimatedCostUsd,
    resolutionAttempts: resolution.attempts
  });
}
