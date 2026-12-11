// Node utilities used to build an absolute path to saved screenshots.
import path from "node:path";
import { fileURLToPath } from "node:url";

// Express exposes the REST API; CORS lets the dashboard call it from port 5174.
import express from "express";
import cors from "cors";
import { initializeDatabase, closeDatabase } from "./database.js";
import { startJobs, stopJobs } from "./jobService.js";
import { startSchedules, stopSchedules } from "./schedules.js";
import { productRouter } from "./productRoutes.js";
import { installAuthorization } from "./authorization.js";
import { hosted } from "./config.js";

// Application modules keep parsing, execution, analysis, and storage separate.
import { deleteTest, listTests, saveTest, updateTest } from "./testStore.js";
import { runHardcodedLoginTest, runStructuredTest } from "./runner.js";
import { parseInstructionWithFallback } from "./instructionParser.js";
import { explainFailure } from "./rootCause.js";
import { getRunMetrics, listRuns, saveRun } from "./runStore.js";
import { auditAccessibility } from "./accessibilityAudit.js";
import { listApprovals, saveApproval } from "./approvalStore.js";
import { isDemoTarget, normalizeTargetUrl } from "./targetUrl.js";
import { getReadyAuthProfile } from "./authProfile.js";
import { analyzeSite } from "./siteAnalyzer.js";
import { validateExternalActiveScope } from "./externalActiveChecks.js";
import { parseQaWorkbook } from "./workbookImport.js";
import { loadQaImports, saveQaImport } from "./qaImportStore.js";
import { resetVisualBaseline } from "./visualRegression.js";
import {
  badGateway,
  badRequest,
  conflict,
  gatewayTimeout,
  notFound,
  sendApiError,
  serviceUnavailable,
} from "./apiError.js";

// ---------------------------------------------------------------------------
// Server setup
// ---------------------------------------------------------------------------

const app = express();
const port = Number(process.env.PORT) || 4000;

// ES modules do not provide __dirname, so derive it from import.meta.url.
const currentFilePath = fileURLToPath(import.meta.url);
const currentDirectory = path.dirname(currentFilePath);
const screenshotsDirectory = path.join(currentDirectory, "..", "data", "screenshots");
const tracesDirectory = path.join(currentDirectory, "..", "data", "traces");
const visualDirectory = path.join(currentDirectory, "..", "data", "visual");

// Parse JSON bodies, allow requests from the dashboard, and expose screenshots.
const localDashboardOrigin = /^http:\/\/(?:127\.0\.0\.1|localhost):\d+$/;
const allowedOrigin = origin => hosted ? origin === process.env.APP_ORIGIN : localDashboardOrigin.test(origin);
app.use((request, response, next) => {
  const origin = request.get("Origin");
  if (origin && !allowedOrigin(origin)) {
    response.status(403).json({ status: "failed", code: "ORIGIN_NOT_ALLOWED", errorMessage: "This API is available only to a local dashboard." });
    return;
  }
  next();
});
app.use(cors({ credentials: true, origin: (origin, callback) => callback(null, Boolean(origin && allowedOrigin(origin))) }));
installAuthorization(app);
app.use(express.json());
app.use(productRouter);
app.use("/screenshots", express.static(screenshotsDirectory));
app.use("/traces", express.static(tracesDirectory));
app.use("/visual", express.static(visualDirectory));

// ---------------------------------------------------------------------------
// Service health and the original hardcoded test
// ---------------------------------------------------------------------------

// The dashboard uses this lightweight endpoint to display backend status.
app.get("/health", (request, response) => {
  response.json({
    ok: true,
    service: "in-browser-qa-agent-server",
  });
});

let analysisInProgress = false;
app.post("/analyze-site", async (request, response) => {
  if (analysisInProgress) {
    sendApiError(response, conflict("ANALYSIS_IN_PROGRESS", "A website analysis is already running."));
    return;
  }
  try {
    const targetUrl = parseTargetUrl(request.body?.targetUrl);
    const mode = request.body?.mode ?? "passive";
    if (!["passive", "active"].includes(mode)) {
      throw badRequest("INVALID_SCAN_MODE", "mode must be passive or active", { field: "mode" });
    }
    const activeScope = request.body?.activeScope;
    if (mode === "active" && !isDemoTarget(targetUrl)) {
      try {
        validateExternalActiveScope(targetUrl, activeScope);
      } catch (error) {
        throw badRequest("INVALID_ACTIVE_SCOPE", error.message, { field: "activeScope" });
      }
    }
    analysisInProgress = true;
    response.json(await analyzeSite(targetUrl, { mode, activeScope }));
  } catch (error) {
    sendApiError(response, error);
  } finally {
    analysisInProgress = false;
  }
});

app.get("/qa-imports", async (request, response) => {
  try {
    response.json(await loadQaImports());
  } catch (error) {
    sendApiError(response, error);
  }
});

app.post(
  "/qa-imports/:kind",
  express.raw({ type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", limit: "8mb" }),
  async (request, response) => {
    try {
      const imported = await parseQaWorkbook(request.body, request.params.kind, request.query.fileName);
      await saveQaImport(imported);
      response.status(201).json({ kind: imported.kind, fileName: imported.fileName, count: imported.records.length });
    } catch (error) {
      sendApiError(response, error);
    }
  },
);

app.get("/auth-session", async (request, response) => {
  try {
    const targetUrl = parseTargetUrl(request.query.targetUrl);
    const profile = await getReadyAuthProfile(targetUrl);
    response.json({ available: Boolean(profile), origin: new URL(targetUrl).origin });
  } catch (error) {
    sendApiError(response, error);
  }
});

// Kept as a simple baseline: it bypasses the natural-language parser.
app.post("/run-hardcoded-test", async (request, response) => {
  try {
    const result = await runHardcodedLoginTest();

    response.json(result);
  } catch (error) {
    sendApiError(response, error);
  }
});

// ---------------------------------------------------------------------------
// Run one natural-language scenario
// ---------------------------------------------------------------------------

app.post("/run-instruction", async (request, response) => {
  try {
    // Defaults make variant and reruns optional for API clients.
    const { instruction, variant = "original", reruns = 1, targetUrl: requestedTargetUrl, useSavedSession = false, visualTestId } =
      request.body || {};

    // Return a client error before parsing or opening a browser.
    if (typeof instruction !== "string" || !instruction.trim()) {
      throw badRequest(
        "INSTRUCTION_REQUIRED",
        "instruction is required",
        { field: "instruction" },
      );
    }

    const targetUrl = parseTargetUrl(requestedTargetUrl);
    await assertReadySession(targetUrl, useSavedSession);
    if (visualTestId) {
      const savedTest = (await listTests()).find((test) => test.id === visualTestId);
      if (!savedTest || !savedTest.visual || savedTest.instruction !== instruction || parseTargetUrl(savedTest.targetUrl) !== targetUrl) {
        throw badRequest("INVALID_VISUAL_TEST", "Visual checks require the matching saved test and target URL.");
      }
    }

    // Convert constrained English into validated structured actions.
    const parsedInstruction = await parseRequestedInstruction(instruction, { targetUrl, useSavedSession });
    const generatedSteps = parsedInstruction.steps;

    // Coerce the requested rerun count and keep it inside the safe 1-5 range.
    const runCount = Math.max(1, Math.min(Number(reruns) || 1, 5));
    const runResults = [];

    // Each rerun gets a fresh Playwright browser execution.
    for (let index = 0; index < runCount; index += 1) {
      const result = await runStructuredTest(generatedSteps, { variant, targetUrl, useSavedSession, visualTestId });

      // Enrich raw execution data with human-readable diagnostics.
      const resultWithAudit = {
        ...result,
        targetUrl,
        runNumber: index + 1,
        rootCause: explainFailure(result),
        accessibilityAudit: auditAccessibility(
          result.accessibility?.final || [],
        ),
        parser: parsedInstruction.metadata,
      };

      runResults.push(resultWithAudit);
    }

    // Mixed pass/fail outcomes become flaky; consistent outcomes stay as-is.
    const finalResult = classifyRerunResults(runResults);

    // Persist the complete result before returning it to the dashboard.
    const savedRun = await saveRun(finalResult);

    response.json({
      ...finalResult,
      savedRunId: savedRun.id,
    });
  } catch (error) {
    sendApiError(response, error);
  }
});

// ---------------------------------------------------------------------------
// Run history
// ---------------------------------------------------------------------------

// Return all saved run summaries and their nested result details.
app.get("/runs", async (request, response) => {
  try {
    const runs = await listRuns();
    response.json(runs);
  } catch (error) {
    sendApiError(response, error);
  }
});

app.get("/run-metrics", async (request, response) => {
  try {
    response.json(await getRunMetrics());
  } catch (error) {
    sendApiError(response, error);
  }
});

// Find one saved run by the UUID passed in the URL.
app.get("/runs/:id", async (request, response) => {
  try {
    const runs = await listRuns();
    const run = runs.find((item) => item.id === request.params.id);

    if (!run) {
      throw notFound("RUN_NOT_FOUND", "Run not found", {
        runId: request.params.id,
      });
    }

    response.json(run);
  } catch (error) {
    sendApiError(response, error);
  }
});

// ---------------------------------------------------------------------------
// Human approval and healing memory
// ---------------------------------------------------------------------------

// List previous approve/reject decisions made in the dashboard.
app.get("/approvals", async (request, response) => {
  try {
    const approvals = await listApprovals();
    response.json(approvals);
  } catch (error) {
    sendApiError(response, error);
  }
});

// Save a decision about a selector healing such as Login -> Sign In.
app.post("/approvals", async (request, response) => {
  try {
    const {
      runId,
      stepName,
      oldSelector,
      newSelector,
      oldTarget,
      newTarget,
      decision,
      confidence,
      strategy
    } = request.body || {};

    if (!runId || !stepName || !decision) {
      throw badRequest(
        "APPROVAL_FIELDS_REQUIRED",
        "runId, stepName, and decision are required",
        { fields: ["runId", "stepName", "decision"] },
      );
    }

    if (!["approved", "rejected"].includes(decision)) {
      throw badRequest(
        "INVALID_APPROVAL_DECISION",
        'decision must be either "approved" or "rejected"',
        { field: "decision", allowedValues: ["approved", "rejected"] },
      );
    }

    // The approval store can later reuse approved oldTarget/newTarget mappings.
    const savedApproval = await saveApproval({
      runId,
      stepName,
      oldSelector,
      newSelector,
      oldTarget,
      newTarget,
      decision,
      confidence,
      strategy
    });

    response.json(savedApproval);
  } catch (error) {
    sendApiError(response, error);
  }
});

// ---------------------------------------------------------------------------
// Saved test library
// ---------------------------------------------------------------------------

// Return reusable named scenarios shown in the Test Library view.
app.get("/tests", async (request, response) => {
  try {
    const tests = await listTests();
    response.json(tests);
  } catch (error) {
    sendApiError(response, error);
  }
});

// Save the instruction text plus its preferred DOM variant and rerun count.
app.post("/tests", async (request, response) => {
  try {
    const { name, instruction, variant = "original", reruns = 1, targetUrl: requestedTargetUrl, requirementId = "", visual = false } =
      request.body || {};

    if (
      typeof name !== "string" ||
      !name.trim() ||
      typeof instruction !== "string" ||
      !instruction.trim()
    ) {
      throw badRequest(
        "TEST_FIELDS_REQUIRED",
        "name and instruction are required",
        { fields: ["name", "instruction"] },
      );
    }

    const targetUrl = parseTargetUrl(requestedTargetUrl);
    const parsed = await parseRequestedInstruction(instruction, { targetUrl });

    const tests = await listTests();
    const normalizedName = name.trim().toLowerCase();
    const existingTest = tests.find(
      (test) => test.name.trim().toLowerCase() === normalizedName,
    );

    if (existingTest) {
      throw conflict(
        "TEST_NAME_CONFLICT",
        "A saved test with this name already exists.",
        { testId: existingTest.id, name: existingTest.name },
      );
    }

    const savedTest = await saveTest({
      name: name.trim(),
      instruction,
      targetUrl,
      variant,
      reruns,
      requirementId: String(requirementId).trim().slice(0, 100),
      visual: visual === true,
      plan: { steps: parsed.steps, prerequisites: [], variables: [], instruction },
      generationStatus: "ready",
    });

    response.json(savedTest);
  } catch (error) {
    sendApiError(response, error);
  }
});

app.put("/tests/:id", async (request, response) => {
  try {
    const tests = await listTests();
    const existing = tests.find((test) => test.id === request.params.id);
    if (!existing) throw notFound("TEST_NOT_FOUND", "Test not found", { testId: request.params.id });

    const { name, instruction, variant = "original", reruns = 1, targetUrl: requestedTargetUrl, requirementId = "", visual = false } = request.body || {};
    if (typeof name !== "string" || !name.trim() || typeof instruction !== "string" || !instruction.trim()) {
      throw badRequest("TEST_FIELDS_REQUIRED", "name and instruction are required", { fields: ["name", "instruction"] });
    }
    const targetUrl = parseTargetUrl(requestedTargetUrl);
    const parsed = existing.instruction === instruction && existing.plan
      ? { steps: existing.plan.steps } : await parseRequestedInstruction(instruction, { targetUrl });
    const duplicate = tests.find((test) => test.id !== existing.id && test.name.trim().toLowerCase() === name.trim().toLowerCase());
    if (duplicate) throw conflict("TEST_NAME_CONFLICT", "A saved test with this name already exists.", { testId: duplicate.id, name: duplicate.name });

    if (existing.instruction !== instruction || existing.targetUrl !== targetUrl || existing.variant !== variant || existing.visual !== (visual === true)) {
      await resetVisualBaseline(existing.id, existing.variant || "original");
      if (variant !== existing.variant) await resetVisualBaseline(existing.id, variant);
    }

    const updated = await updateTest(existing.id, {
      name: name.trim(), instruction, targetUrl, variant, reruns,
      requirementId: String(requirementId).trim().slice(0, 100), visual: visual === true,
      plan: existing.instruction === instruction && existing.targetUrl === targetUrl ? existing.plan :
        { steps: parsed.steps, prerequisites: [], variables: [], instruction },
      generationStatus: existing.instruction === instruction ? existing.generationStatus : "ready",
    }, request.body.expectedRevision);
    response.json(updated);
  } catch (error) {
    sendApiError(response, error);
  }
});

app.delete("/tests/:id/visual-baseline", async (request, response) => {
  try {
    const test = (await listTests()).find((item) => item.id === request.params.id);
    if (!test) throw notFound("TEST_NOT_FOUND", "Test not found", { testId: request.params.id });
    await resetVisualBaseline(test.id, request.query.variant || test.variant || "original");
    response.json({ status: "passed" });
  } catch (error) {
    sendApiError(response, error);
  }
});

// Remove one saved test by UUID; return 404 when it does not exist.
app.delete("/tests/:id", async (request, response) => {
  try {
    const deleted = await deleteTest(request.params.id);

    if (!deleted) {
      throw notFound("TEST_NOT_FOUND", "Test not found", {
        testId: request.params.id,
      });
    }

    response.json({
      status: "passed",
      deletedId: request.params.id,
    });
  } catch (error) {
    sendApiError(response, error);
  }
});

// ---------------------------------------------------------------------------
// Saved regression-suite execution
// ---------------------------------------------------------------------------

app.post("/run-test-suite", async (request, response) => {
  try {
    const { testIds = [], variant = "original", reruns = 1, targetUrl: requestedTargetUrl, useSavedSession = false } =
      request.body || {};

    if (!Array.isArray(testIds)) {
      throw badRequest(
        "INVALID_TEST_IDS",
        "testIds must be an array of saved test IDs.",
        { field: "testIds" },
      );
    }

    const savedTests = await listTests();
    const fallbackTargetUrl = parseTargetUrl(requestedTargetUrl);

    const missingTestIds = testIds.filter(
      (testId) => !savedTests.some((test) => test.id === testId),
    );

    if (missingTestIds.length > 0) {
      throw notFound(
        "TESTS_NOT_FOUND",
        "One or more requested tests were not found.",
        { testIds: missingTestIds },
      );
    }

    // An empty ID list means "run every saved test".
    const selectedTests =
      testIds.length > 0
        ? savedTests.filter((test) => testIds.includes(test.id))
        : savedTests;

    if (selectedTests.length === 0) {
      throw notFound(
        "TESTS_NOT_FOUND",
        "No saved tests found for the suite.",
      );
    }

    if (useSavedSession) {
      for (const test of selectedTests) {
        await assertReadySession(parseTargetUrl(test.targetUrl || fallbackTargetUrl), true);
      }
    }

    const suiteStartedAt = new Date().toISOString();
    const suiteResults = [];

    // Run saved tests sequentially so browser sessions do not interfere.
    for (const test of selectedTests) {
      const targetUrl = parseTargetUrl(test.targetUrl || fallbackTargetUrl);
      const parsedInstruction = await parseRequestedInstruction(
        test.instruction,
        { targetUrl, useSavedSession },
      );
      const generatedSteps = parsedInstruction.steps;
      const runCount = Math.max(1, Math.min(Number(reruns) || 1, 5));
      const runResults = [];

      // Apply the same rerun, root-cause, and accessibility flow as one test.
      for (let index = 0; index < runCount; index += 1) {
        const result = await runStructuredTest(generatedSteps, { variant, targetUrl, useSavedSession, visualTestId: test.visual ? test.id : undefined });

        runResults.push({
          ...result,
          targetUrl,
          runNumber: index + 1,
          rootCause: explainFailure(result),
          accessibilityAudit: auditAccessibility(
            result.accessibility?.final || [],
          ),
          parser: parsedInstruction.metadata,
        });
      }

      const finalTestResult = classifyRerunResults(runResults);

      // Store a compact test-level record while retaining the full result.
      suiteResults.push({
        id: test.id,
        name: test.name,
        instruction: test.instruction,
        targetUrl,
        status: finalTestResult.status,
        flaky: finalTestResult.flaky || false,
        durationMs: finalTestResult.durationMs,
        generatedSteps,
        parser: parsedInstruction.metadata,
        result: finalTestResult,
      });
    }

    const suiteFinishedAt = new Date().toISOString();

    // Aggregate individual statuses into suite-level totals.
    const passedCount = suiteResults.filter(
      (test) => test.status === "passed",
    ).length;

    const failedCount = suiteResults.filter(
      (test) => test.status === "failed",
    ).length;

    const flakyCount = suiteResults.filter(
      (test) => test.status === "flaky" || test.flaky,
    ).length;

    const suiteStatus =
      failedCount > 0 ? "failed" : flakyCount > 0 ? "flaky" : "passed";

    // Build the object displayed by the dashboard's Suite Summary component.
    const suiteResult = {
      status: suiteStatus,
      startedAt: suiteStartedAt,
      finishedAt: suiteFinishedAt,
      durationMs:
        new Date(suiteFinishedAt).getTime() -
        new Date(suiteStartedAt).getTime(),
      type: "suite",
      testCount: suiteResults.length,
      passedCount,
      failedCount,
      flakyCount,
      variant,
      usedSavedSession: Boolean(useSavedSession),
      targetUrl: selectedTests.length === 1 ? suiteResults[0].targetUrl : null,
      reruns: Math.max(1, Math.min(Number(reruns) || 1, 5)),
      tests: suiteResults,
      rootCause:
        suiteStatus === "passed"
          ? null
          : {
              title: "Test suite contains failing or flaky tests",
              summary:
                "At least one saved test did not pass during the suite run.",
              likelyCause:
                "One or more workflows may have a broken selector, changed UI text, flaky behavior, or unsupported instruction.",
              recommendation:
                "Open the failing test result, inspect the failed step, and approve healing if the DOM change is intentional.",
              evidence: suiteResults
                .map((test) => `${test.name}: ${test.status}`)
                .join(", "),
            },
    };

    // A suite is stored in the same run history as an individual scenario.
    const savedRun = await saveRun(suiteResult);

    response.json({
      ...suiteResult,
      savedRunId: savedRun.id,
    });
  } catch (error) {
    sendApiError(response, error);
  }
});

// Return JSON for unknown API routes instead of Express's default HTML page.
app.use((request, response) => {
  sendApiError(
    response,
    notFound("ENDPOINT_NOT_FOUND", "API endpoint not found", {
      method: request.method,
      path: request.path,
    }),
  );
});

// Express forwards malformed JSON and middleware failures here.
app.use((error, request, response, next) => {
  sendApiError(response, error);
});

// Start accepting HTTP requests only after every route has been registered.
await initializeDatabase();
await startJobs();
startSchedules();
const httpServer = app.listen(port, hosted ? process.env.HOST || "127.0.0.1" : "127.0.0.1", () => {
  console.log(`QA Agent server running at http://127.0.0.1:${port}`);
});
for (const signal of ["SIGINT", "SIGTERM"]) process.once(signal, async () => {
  httpServer.close();
  stopSchedules();
  await stopJobs();
  await closeDatabase();
  process.exit(0);
});

// ---------------------------------------------------------------------------
// Shared rerun classification
// ---------------------------------------------------------------------------

// Collapse one or more executions into one final passed/failed/flaky result.
function classifyRerunResults(runResults) {
  const statuses = runResults.map((result) => result.status);
  const uniqueStatuses = new Set(statuses);

  if (runResults.length === 1) {
    return runResults[0];
  }

  // Every rerun passed.
  if (uniqueStatuses.size === 1 && uniqueStatuses.has("passed")) {
    return {
      ...runResults[runResults.length - 1],
      status: "passed",
      flaky: false,
      runs: runResults,
    };
  }

  // Every rerun failed in a consistent way.
  if (uniqueStatuses.size === 1 && uniqueStatuses.has("failed")) {
    return {
      ...runResults[runResults.length - 1],
      status: "failed",
      flaky: false,
      runs: runResults,
    };
  }

  // Any mixture of pass/fail statuses is treated as flaky behavior.
  return {
    ...runResults[runResults.length - 1],
    status: "flaky",
    flaky: true,
    runs: runResults,
    rootCause: {
      title: "Flaky behavior detected",
      summary:
        "The same instruction produced mixed pass/fail results across reruns.",
      likelyCause:
        "The test may depend on timing, async UI updates, animations, or nondeterministic app state.",
      recommendation:
        "Stabilize the UI wait condition or add a more reliable assertion before treating this as a regression.",
      evidence: statuses
        .map((status, index) => `Run ${index + 1}: ${status}`)
        .join(", "),
    },
  };
}

function parseTargetUrl(value) {
  try {
    return normalizeTargetUrl(value);
  } catch (error) {
    throw badRequest("INVALID_TARGET_URL", error.message, { field: "targetUrl" });
  }
}

async function assertReadySession(targetUrl, useSavedSession) {
  if (typeof useSavedSession !== "boolean") {
    throw badRequest("INVALID_AUTH_OPTION", "useSavedSession must be a boolean.", { field: "useSavedSession" });
  }
  if (useSavedSession && !(await getReadyAuthProfile(targetUrl))) {
    throw badRequest("AUTH_SESSION_NOT_FOUND", "No saved browser session exists for this website. Run npm run auth:setup first.", { field: "targetUrl" });
  }
}

// Parser errors describe invalid client input, not server failures.
async function parseRequestedInstruction(instruction, options = {}) {
  try {
    return await parseInstructionWithFallback(instruction, options);
  } catch (error) {
    const details = {
      instruction,
      ruleParserError: error.ruleParserError,
      ...error.details,
    };

    if (error.code === "SLM_INVALID_RESPONSE") {
      throw badGateway(error.code, error.message, details);
    }

    if (error.code === "SLM_UNAVAILABLE") {
      throw serviceUnavailable(error.code, error.message, details);
    }

    if (error.code === "SLM_TIMEOUT") {
      throw gatewayTimeout(error.code, error.message, details);
    }

    throw badRequest(
      "UNSUPPORTED_INSTRUCTION",
      error.message,
      details,
    );
  }
}
