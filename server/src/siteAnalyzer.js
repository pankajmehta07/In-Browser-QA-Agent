import crypto from "node:crypto";
import { chromium } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { normalizeTargetUrl } from "./targetUrl.js";
import { activeChecks, buildCategorySuites, classifyFinding, isSupportedFindingRule, passiveChecks } from "./analysisReport.js";
import { runAdditionalPassiveCheck } from "./additionalSiteChecks.js";
import { runActiveDemoCheck } from "./activeSiteChecks.js";
import { isDemoTarget } from "./targetUrl.js";
import { runExternalActiveCheck, validateExternalActiveScope } from "./externalActiveChecks.js";
import { runSqlInjectionCheck } from "./sqlInjectionCheck.js";
import { instructionForFinding } from "./findingInstructions.js";
import { extractPageInventory } from "./pageInventory.js";
import { assertTargetAllowed, protectContext } from "./targetPolicy.js";
import { restoreAuthCookies } from "./authProfile.js";

const severityOrder = { Critical: 0, Major: 1, Minor: 2 };
const pageLimit = 25;

async function readAcrossNavigation(page, read) {
  for (let attempt = 0; attempt < 3; attempt += 1) {
    try {
      return await read();
    } catch (error) {
      if (
        !/execution context was destroyed|most likely because of a navigation/i.test(
          error.message,
        ) ||
        attempt === 2
      ) {
        throw error;
      }
      await page.waitForLoadState("domcontentloaded", { timeout: 5000 });
      await page.waitForTimeout(200);
    }
  }
}

export function rankFindings(findings) {
  return [...findings].sort(
    (a, b) =>
      (severityOrder[a.severity] ?? 3) - (severityOrder[b.severity] ?? 3) ||
      Number(b.rule === "sql_injection_error_indicator") - Number(a.rule === "sql_injection_error_indicator"),
  );
}

export function createFinding({
  rule,
  severity,
  title,
  url,
  observed,
  expected,
  recommendation,
  evidence,
}) {
  const page = new URL(url);
  const location = `${page.pathname}${page.search}`;
  const classification = classifyFinding(rule);
  const deviceProfile = ["horizontal_overflow", "touch_target_small"].includes(rule) ? "mobile_390x844" : "desktop_1280x800";
  const instruction = instructionForFinding({ rule, title });
  const canRecheck = Boolean(instruction) && isSupportedFindingRule(rule) && (passiveChecks.some((check) => check.id === classification.toolId) || isDemoTarget(url));
  return {
    id: crypto.randomUUID(),
    rule,
    category: classification.category,
    categoryLabel: classification.label,
    toolId: classification.toolId,
    deviceProfile,
    networkProfile: "unthrottled",
    fingerprint: `${classification.toolId}|${deviceProfile}|${location}|${rule}`,
    rootCause: {
      assessment: rule === "sql_injection_error_indicator"
        ? "Possible cause: This parameter may be inserted into a database query without parameter binding. The error signal alone does not confirm exploitability."
        : rule === "axe:image-alt"
        ? "Possible cause: An image on this page has no useful alternative text."
        : `Possible cause: ${classification.cause}`,
      confidence: "hypothesis",
      verification: rule === "sql_injection_error_indicator"
        ? "Inspect server logs for these three requests and review the query construction for this parameter in a controlled environment. Do not rely on the response signature alone."
        : `Inspect ${evidence} on ${location} and confirm the cause in the page markup.`,
    },
    severity,
    title,
    url,
    location,
    observed,
    expected,
    recommendation,
    evidence,
    suite: {
      name: `${title} regression`,
      cases: canRecheck ? [{
        name: `Recheck ${title}`,
        steps: [instruction],
        expected,
        url,
      }] : [],
    },
  };
}

export async function analyzeSite(requestedUrl, { mode = "passive", activeScope, issueLimit = 100, maxPages = pageLimit, maxDepth = 3, includePaths = [], excludePaths = [], useSavedSession = false, signal, onProgress = () => {} } = {}) {
  if (!["passive", "active"].includes(mode)) throw new Error("Scan mode must be passive or active.");
  const targetUrl = normalizeTargetUrl(requestedUrl);
  await assertTargetAllowed(targetUrl);
  maxPages = Math.max(1, Math.min(Number(maxPages) || pageLimit, 100));
  maxDepth = Math.max(0, Math.min(Number(maxDepth) || 3, 10));
  const deadline = Date.now() + 600000;
  const inventory = [];
  const excluded = [];
  const depths = new Map([[targetUrl, 0]]);
  const externalScope = mode === "active" && !isDemoTarget(targetUrl) ? validateExternalActiveScope(targetUrl, activeScope) : null;
  const origin = new URL(targetUrl).origin;
  const startedAt = new Date().toISOString();
  const scanId = crypto.randomUUID();
  const findings = [];
  const pages = [];
  const limitations = [
    maxPages === 1 ? "This recheck inspects only the target page." : `Passive checks inspect up to ${maxPages} same-origin pages within depth ${maxDepth}.`,
    "Business rules, authenticated journeys, hidden states, and data correctness require manual or scripted tests.",
    "Passive security checks cover observable transport, response policies, and exposed content. They do not prove or rule out injection, access-control flaws, CSRF, or vulnerable dependencies.",
  ];
  if (externalScope) limitations.push("External Active mode runs only approved checks. The optional SQL probe tests one specified GET parameter for an error signature; a clean result does not rule out SQL injection. Forms are not submitted. Login and session checks need a dedicated scripted journey.");
  else if (mode === "active") limitations.push("Demo Active mode uses allowlisted interactions on the local target.");
  else limitations.push("Interaction checks require explicit Active mode.");
  const pending = [targetUrl];
  const seen = new Set();
  const toolResults = [...passiveChecks, ...activeChecks].map((check) => ({
    toolId: check.id, category: check.category, label: check.label, mode: check.mode,
    status: "skipped", pagesChecked: 0, findings: [], actionsLog: [],
    skippedReason: check.mode === "active" ? (mode !== "active" ? "Requires Active mode." : externalScope ? "Not selected in the approved scope." : "Available only on the local demo target.") : "No eligible page was inspected.",
  }));
  const markCheck = (toolId, status = "passed") => {
    const result = toolResults.find((item) => item.toolId === toolId);
    result.pagesChecked += 1;
    result.skippedReason = null;
    if (status === "errored" || (status === "failed" && result.status !== "errored") || result.status === "skipped") result.status = status;
  };
  async function runCheck(id, page, response, url) {
    try {
      const results = await runAdditionalPassiveCheck(id, { page, response, url });
      findings.push(...results.map((result) => createFinding({ ...result, url })));
      const localHttp = id === "ssl_audit" && page.url().startsWith("http://") && isDemoTarget(targetUrl);
      markCheck(id, localHttp ? "not_applicable" : results.length ? "failed" : "passed");
      if (localHttp) toolResults.find((item) => item.toolId === id).coverageNote = "Local HTTP demo has no TLS certificate to inspect.";
    } catch (error) {
      markCheck(id, "errored");
      limitations.push(`${id} could not finish on ${url}: ${error.message.slice(0, 150)}`);
    }
  }
  const browser = await chromium.launch({ headless: true });
  const abort = () => browser.close().catch(() => {});
  signal?.addEventListener("abort", abort, { once: true });

  try {
    const context = await browser.newContext({
      viewport: { width: 1280, height: 800 },
    });
    await protectContext(context, targetUrl, { readOnly: mode === "passive" });
    if (useSavedSession) await restoreAuthCookies(context, targetUrl);
    if (maxPages > 1) {
      const sitemap = await context.newPage();
      try {
        await sitemap.goto(`${origin}/sitemap.xml`, { timeout: 5000, waitUntil: "domcontentloaded" });
        const urls = await sitemap.locator("url > loc").allTextContents();
        for (const value of urls.slice(0, 500)) {
          const url = new URL(value.trim());
          if (url.origin === origin && !depths.has(url.href)) { pending.push(url.href); depths.set(url.href, 1); }
        }
      } catch { /* A sitemap is optional; linked pages remain discoverable. */ }
      finally { await sitemap.close(); }
    }
    await context.addInitScript(() => {
      window.__qaPerformance = { lcp: null, cls: 0 };
      try {
        new PerformanceObserver((list) => {
          for (const entry of list.getEntries()) window.__qaPerformance.lcp = Math.round(entry.startTime);
        }).observe({ type: "largest-contentful-paint", buffered: true });
        new PerformanceObserver((list) => {
          for (const entry of list.getEntries()) if (!entry.hadRecentInput) window.__qaPerformance.cls += entry.value;
        }).observe({ type: "layout-shift", buffered: true });
      } catch {
        // Older browsers can still provide navigation timing and transfer size.
      }
    });
    const page = await context.newPage();
    page.setDefaultTimeout(10000);
    const consoleErrors = [];
    const failedRequests = [];
    page.on("pageerror", (error) => consoleErrors.push(error.message));
    page.on("console", (message) => {
      if (message.type() === "error") consoleErrors.push(message.text());
    });
    page.on("requestfailed", (request) => {
      if (request.url().startsWith(origin)) failedRequests.push(request.url());
    });

    while (pending.length && pages.length < maxPages && Date.now() < deadline) {
      signal?.throwIfAborted();
      let url = pending.shift();
      if (seen.has(url)) continue;
      seen.add(url);
      const depth = depths.get(url) || 0;
      const pathname = new URL(url).pathname;
      if (depth > maxDepth || (includePaths.length && !includePaths.some(prefix => pathname.startsWith(prefix))) || excludePaths.some(prefix => pathname.startsWith(prefix))) {
        excluded.push({ url, reason: depth > maxDepth ? "Depth limit" : "Path filter" });
        continue;
      }
      onProgress({ scanned: pages.length, remaining: pending.length, url });
      const checksAtStart = new Map(toolResults.map((check) => [check.toolId, check.pagesChecked]));
      consoleErrors.length = 0;
      failedRequests.length = 0;
      await page.setViewportSize({ width: 1280, height: 800 });

      let response;
      try {
        response = await page.goto(url, {
          waitUntil: "domcontentloaded",
          timeout: 15000,
        });
        await page.waitForLoadState("load", { timeout: 5000 }).catch(() => {});
        await page.waitForTimeout(500);
      } catch (error) {
        markCheck("dead_link_checker", "failed");
        if (/ERR_CERT_|certificate/i.test(error.message)) {
          markCheck("ssl_audit", "failed");
          findings.push(createFinding({
            rule: "ssl_certificate_error", severity: "Critical", title: "TLS certificate rejected",
            url, observed: "Chromium rejected the site's certificate during navigation.",
            expected: "The browser accepts a valid certificate for this hostname.",
            recommendation: "Renew or replace the certificate and verify its hostname and trust chain.",
            evidence: error.message.slice(0, 300),
          }));
        }
        findings.push(
          createFinding({
            rule: "page_unreachable",
            severity: "Critical",
            title: "Page could not be opened",
            url,
            observed: error.message.slice(0, 300),
            expected: "The page loads without a navigation error.",
            recommendation:
              "Check the route, server availability, redirects, and response logs.",
            evidence: "Playwright navigation failed.",
          }),
        );
        pages.push({ url, status: "unreachable", title: "" });
        continue;
      }

      url = page.url();
      const contentType = response?.headers()["content-type"]?.toLowerCase() || "";
      if (contentType && !contentType.includes("text/html") && !contentType.includes("application/xhtml+xml")) {
        excluded.push({ url, reason: "Non-HTML resource" });
        limitations.push(`Skipped non-HTML resource ${url} (${contentType.split(";")[0]}).`);
        continue;
      }

      const status = response?.status() ?? null;
      try {
        const title = await readAcrossNavigation(page, () => page.title());
        inventory.push(await readAcrossNavigation(page, () => extractPageInventory(page)));
        pages.push({ url: page.url(), status, title });
        markCheck("dead_link_checker", status && status >= 400 ? "failed" : "passed");
        if (status && status >= 400) {
          findings.push(
            createFinding({
              rule: "http_error",
              severity: status >= 500 ? "Critical" : "Major",
              title: `Page returns HTTP ${status}`,
              url,
              observed: `The browser received HTTP ${status}.`,
              expected: "The route responds successfully.",
              recommendation:
                "Repair the route or remove links to it until it is available.",
              evidence: `Navigation response: ${status}`,
            }),
          );
          continue;
        }

        const links = await readAcrossNavigation(page, () =>
          page
            .locator("a[href]")
            .evaluateAll((elements) => elements.map((element) => element.href)),
        );
        for (const link of links) {
          try {
            const next = new URL(link);
            next.hash = "";
            if (
              next.origin !== origin ||
              !["http:", "https:"].includes(next.protocol)
            )
              continue;
            if (/\b(logout|signout|delete|remove)\b/i.test(next.pathname))
              continue;
            const normalized = next.toString();
            if (
              !seen.has(normalized) &&
              !pending.includes(normalized) &&
              pending.length < 500
            )
              { pending.push(normalized); depths.set(normalized, depth + 1); }
          } catch {
            /* Ignore malformed links. */
          }
        }

        if (!title.trim()) {
          findings.push(
            createFinding({
              rule: "missing_title",
              severity: "Minor",
              title: "Page has no title",
              url,
              observed: "The document title is empty.",
              expected: "The page has a descriptive title.",
              recommendation:
                "Set a unique, descriptive document title for this route.",
              evidence: "document.title is empty.",
            }),
          );
        }
        await runCheck("seo_metadata_checker", page, response, url);
        if (!title.trim()) toolResults.find((item) => item.toolId === "seo_metadata_checker").status = "failed";
        await runCheck("ssl_audit", page, response, url);
        await runCheck("security_headers_audit", page, response, url);
        await runCheck("security_content_audit", page, response, url);
        await runCheck("performance_audit", page, response, url);

        try {
          const axe = await new AxeBuilder({ page }).analyze();
          markCheck("accessibility_audit", axe.violations.length ? "failed" : "passed");
          for (const violation of axe.violations) {
            const severity =
              violation.impact === "critical"
                ? "Critical"
                : violation.impact === "serious"
                  ? "Major"
                  : "Minor";
            findings.push(
              createFinding({
                rule: `axe:${violation.id}`,
                severity,
                title: violation.help,
                url,
                observed: violation.id === "image-alt"
                  ? `${violation.nodes.length} image(s) lack an appropriate text alternative.`
                  : `${violation.nodes.length} element(s) fail ${violation.id}.`,
                expected: violation.id === "image-alt"
                  ? "Informative images have meaningful alternative text; decorative images use an empty alt attribute."
                  : violation.description,
                recommendation: violation.id === "image-alt"
                  ? 'Add meaningful alt text to informative images, or alt="" to decorative images.'
                  : violation.nodes[0]?.failureSummary || `Resolve the ${violation.id} accessibility rule.`,
                evidence: violation.nodes
                  .slice(0, 3)
                  .map((node) => node.target.join(" "))
                  .join(", "),
              }),
            );
          }
        } catch {
          markCheck("accessibility_audit", "errored");
          if (
            !limitations.includes(
              "Accessibility rules could not run on every scanned page.",
            )
          ) {
            limitations.push(
              "Accessibility rules could not run on every scanned page.",
            );
          }
        }

        await page.setViewportSize({ width: 390, height: 844 });
        await page.waitForTimeout(150);
        const overflow = await readAcrossNavigation(page, () =>
          page.evaluate(
            () => document.documentElement.scrollWidth - window.innerWidth,
          ),
        );
        if (overflow > 4) {
          findings.push(
            createFinding({
              rule: "horizontal_overflow",
              severity: "Major",
              title: "Content overflows a mobile viewport",
              url,
              observed: `The page extends ${overflow}px beyond a 390px viewport.`,
              expected:
                "The page fits a 390px viewport without horizontal scrolling.",
              recommendation:
                "Constrain wide elements and provide responsive wrapping or a deliberate scroll container.",
              evidence: `document scrollWidth exceeds innerWidth by ${overflow}px.`,
            }),
          );
        }
        markCheck("responsive_layout_checker", overflow > 4 ? "failed" : "passed");
        await runCheck("touch_target_checker", page, response, url);

        if (consoleErrors.length) {
          findings.push(
            createFinding({
              rule: "console_error",
              severity: "Major",
              title: "Browser reports console errors",
              url,
              observed: `${consoleErrors.length} error(s) were recorded while loading this page.`,
              expected: "The page loads without browser errors.",
              recommendation:
                "Trace the first error to its script or resource and fix the underlying failure.",
              evidence: consoleErrors.slice(0, 2).join(" | ").slice(0, 350),
            }),
          );
        }
        markCheck("console_watcher", consoleErrors.length ? "failed" : "passed");
        if (failedRequests.length) {
          findings.push(
            createFinding({
              rule: "failed_request",
              severity: "Major",
              title: "Same-origin requests failed",
              url,
              observed: `${failedRequests.length} request(s) failed while loading this page.`,
              expected: "Required same-origin resources load successfully.",
              recommendation:
                "Inspect the network response and fix the missing or unreachable resource.",
              evidence: failedRequests.slice(0, 3).join(" | ").slice(0, 350),
            }),
          );
        }
        markCheck("network_monitor", failedRequests.length ? "failed" : "passed");
      } catch (error) {
        for (const check of toolResults.filter((item) => passiveChecks.some((passive) => passive.id === item.toolId))) {
          if (check.pagesChecked === checksAtStart.get(check.toolId)) markCheck(check.toolId, "errored");
        }
        if (!pages.some((entry) => entry.url === page.url())) {
          pages.push({ url, status: "unstable", title: "" });
        }
        findings.push(
          createFinding({
            rule: "page_unstable",
            severity: "Major",
            title: "Page changed during analysis",
            url,
            observed:
              "The page navigated while its content was being inspected.",
            expected:
              "The page remains available long enough to inspect its content.",
            recommendation:
              "Check automatic redirects and rerun the analysis on the destination URL.",
            evidence: error.message.slice(0, 300),
          }),
        );
      }
    }
    await context.close();
    if (mode === "active" && isDemoTarget(targetUrl)) {
      for (const check of activeChecks) {
        if (check.id === "sql_injection_checker") {
          toolResults.find((item) => item.toolId === check.id).skippedReason = "Select an exact read-only GET parameter in the external Active scope.";
          continue;
        }
        try {
          const result = await runActiveDemoCheck(check.id, { browser, targetUrl });
          findings.push(...result.findings.map((item) => ({ ...createFinding({ ...item, url: targetUrl }), actionsLog: result.actionsLog })));
          const tool = toolResults.find((item) => item.toolId === check.id);
          tool.actionsLog = result.actionsLog;
          markCheck(check.id, result.findings.length ? "failed" : "passed");
        } catch (error) {
          markCheck(check.id, "errored");
          limitations.push(`${check.id} could not finish: ${error.message.slice(0, 150)}`);
        }
      }
    }
    if (externalScope) {
      for (const check of activeChecks) {
        const action = check.id === "form_validator" ? "form_validation" : check.id === "button_click_checker" ? "button_click" : check.id === "sql_injection_checker" ? "sql_injection" : null;
        const tool = toolResults.find((item) => item.toolId === check.id);
        if (!action) {
          tool.skippedReason = "A site-specific test account and scripted journey are required.";
          continue;
        }
        if (!externalScope.allowedActions.includes(action)) continue;
        try {
          const result = action === "sql_injection"
            ? await runSqlInjectionCheck(externalScope)
            : await runExternalActiveCheck(check.id, { browser, targetUrl, scope: externalScope });
          tool.actionsLog = result.actionsLog;
          tool.coverageNote = result.coverageNote;
          markCheck(check.id, result.applicable ? (result.findings.length ? "failed" : action === "sql_injection" ? "inconclusive" : "passed") : "not_applicable");
          findings.push(...result.findings.map((item) => ({ ...createFinding({ ...item, url: action === "sql_injection" ? externalScope.sqlUrl : targetUrl }), actionsLog: result.actionsLog })));
        } catch (error) {
          markCheck(check.id, "errored");
          limitations.push(`${check.id} could not finish: ${error.message.slice(0, 150)}`);
        }
      }
    }
  } finally {
    signal?.removeEventListener("abort", abort);
    await browser.close();
  }

  const issues = rankFindings(findings).slice(0, issueLimit);
  for (const result of toolResults) {
    result.findings = issues.filter((issue) => issue.toolId === result.toolId).map((issue) => issue.id);
    if (result.findings.length && result.status !== "errored") result.status = "failed";
  }
  const suites = buildCategorySuites(issues);
  const selectedActiveIds = externalScope
    ? externalScope.allowedActions.map((action) => action === "form_validation" ? "form_validator" : action === "button_click" ? "button_click_checker" : "sql_injection_checker")
    : mode === "active" ? activeChecks.filter((check) => check.id !== "sql_injection_checker").map((check) => check.id) : [];
  return {
    schemaVersion: 2,
    scan: { id: scanId, config: { deviceProfile: "desktop_1280x800", testedViewports: ["1280x800", "390x844"], networkProfile: "unthrottled", mode, toolsSelected: [...passiveChecks.map((check) => check.id), ...selectedActiveIds], authSessionUsed: useSavedSession, ...(externalScope ? { authorizedOrigin: externalScope.authorizedOrigin, allowedActions: externalScope.allowedActions } : {}) } },
    targetUrl,
    startedAt,
    finishedAt: new Date().toISOString(),
    pages,
    inventory,
    coverage: { status: pending.length || excluded.some(item => item.reason === "Depth limit") ? "partial" : "complete_for_scope",
      discovered: seen.size + pending.filter(url => !seen.has(url)).length,
      scanned: pages.length, failed: pages.filter(item => item.status === "unreachable" || Number(item.status) >= 400).length,
      excluded, remaining: pending.length, maxPages, maxDepth, authenticated: useSavedSession },
    issues,
    suites,
    toolResults,
    limitations,
    summary: {
      pages: pages.length,
      critical: issues.filter((issue) => issue.severity === "Critical").length,
      major: issues.filter((issue) => issue.severity === "Major").length,
      minor: issues.filter((issue) => issue.severity === "Minor").length,
      suites: suites.length,
    },
  };
}
