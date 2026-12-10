import { extractAccessibilitySnapshot } from "./accessibility.js";
import { findApprovedMapping } from "./approvalStore.js";

export async function resolveField(page, targetName) {
  const exact = page.getByLabel(targetName, { exact: true });
  const exactAttempt = { tier: "exact_label_match", status: "failed", confidence: 1, estimatedCostUsd: 0 };
  try {
    await exact.waitFor({ state: "visible", timeout: 3000 });
    exactAttempt.status = "passed";
    return {
      locator: exact,
      selectorUsed: `label="${targetName}"`,
      wasHealed: false,
      oldSelector: null,
      newSelector: `label="${targetName}"`,
      resolutionStrategy: "exact_label_match",
      confidence: 1,
      estimatedCostUsd: 0,
      resolutionAttempts: [exactAttempt],
    };
  } catch {
    // A changed accessible name may still identify the same form field.
  }

  const withoutType = targetName.trim().replace(/\s+(?:field|input|textbox)$/i, "");
  if (withoutType !== targetName.trim()) {
    const candidate = page.getByLabel(withoutType, { exact: true });
    if (await candidate.count() === 1 && await candidate.isVisible()) {
      return {
        locator: candidate,
        selectorUsed: `label="${withoutType}"`,
        wasHealed: true,
        oldSelector: `label="${targetName}"`,
        newSelector: `label="${withoutType}"`,
        resolutionStrategy: "generic_field_suffix",
        confidence: 1,
        estimatedCostUsd: 0,
        resolutionAttempts: [exactAttempt, { tier: "generic_field_suffix", status: "passed", confidence: 1, estimatedCostUsd: 0 }],
      };
    }
  }

  const expected = targetName.trim().toLowerCase().replace(/\s+/g, " ");
  const snapshot = await extractAccessibilitySnapshot(page);
  const candidates = snapshot
    .filter((item) => item.role === "textbox" && item.name)
    .map((item) => {
      const actual = item.name.trim().toLowerCase().replace(/\s+/g, " ");
      return {
        ...item,
        score: actual.startsWith(`${expected} `) || actual.endsWith(` ${expected}`) ? 0.85 : 0,
      };
    })
    .filter((item) => item.score >= 0.8)
    .sort((a, b) => b.score - a.score);

  if (candidates.length !== 1) {
    throw new Error(`Unable to resolve field "${targetName}" reliably`);
  }

  const candidate = candidates[0];
  const locator = page.getByRole("textbox", { name: candidate.name, exact: true });
  if (await locator.count() !== 1 || !(await locator.isVisible())) {
    throw new Error(`Unable to resolve field "${targetName}" reliably`);
  }

  return {
    locator,
    selectorUsed: `role=textbox[name="${candidate.name}"]`,
    wasHealed: true,
    oldSelector: `label="${targetName}"`,
    newSelector: `role=textbox[name="${candidate.name}"]`,
    resolutionStrategy: "accessibility_field_name_similarity",
    confidence: candidate.score,
    estimatedCostUsd: 0,
    resolutionAttempts: [exactAttempt, { tier: "accessibility_field_name_similarity", status: "passed", confidence: candidate.score, estimatedCostUsd: 0 }],
  };
}

export async function resolveButton(page, targetName) {
  const attempts = [];
  const dialog = page.getByRole("dialog").last();
  const root = await dialog.isVisible().catch(() => false) ? dialog : page;
  const links = root.getByRole("link", { name: targetName, exact: true }).and(root.locator(":visible"));
  if (await root.getByRole("button", { name: targetName, exact: true }).count() === 0 && await links.count()) {
    const destinations = await links.evaluateAll(elements => elements.map(element => element.getAttribute('href') ? new URL(element.getAttribute('href'), element.baseURI).href : null));
    const unique = !destinations.includes(null) && new Set(destinations).size === 1;
    return { locator: unique ? links.first() : null, selectorUsed: unique ? `role=link[name="${targetName}"]` : null,
      wasHealed: false, resolutionStrategy: unique ? "exact_role_match" : "unresolved", confidence: unique ? 1 : 0, estimatedCostUsd: 0, attempts: [] };
  }

  const exactAttempt = {
    tier: "exact_role_match",
    description: `Try exact button name "${targetName}"`,
    estimatedCostUsd: 0,
    confidence: 1,
    status: "failed",
  };

  try {
    const exactLocator = root.getByRole("button", { name: targetName, exact: true });
    if (await exactLocator.count() === 0) throw new Error("No button has that exact accessible name.");
    await exactLocator.waitFor({ state: "visible", timeout: 5000 });

    exactAttempt.status = "passed";

    attempts.push(exactAttempt);

    return {
      locator: exactLocator,
      selectorUsed: `role=button[name="${targetName}"]`,
      wasHealed: false,
      oldSelector: null,
      newSelector: `role=button[name="${targetName}"]`,
      resolutionStrategy: "exact_role_match",
      confidence: 1,
      estimatedCostUsd: 0,
      attempts,
    };
  } catch (error) {
    exactAttempt.errorMessage = error.message;
    attempts.push(exactAttempt);
  }

  if (/^(?:submit|save(?: changes)?)$/i.test(targetName.trim())) {
    const activeForm = root === page ? page.locator("form:has(:focus)") : root.locator("form");
    const submitControls = activeForm.locator('button[type="submit"], input[type="submit"]');
    const visible = [];
    for (let index = 0; index < await submitControls.count(); index++) {
      const candidate = submitControls.nth(index);
      if (await candidate.isVisible()) visible.push(candidate);
    }
    if (visible.length === 1) {
      const locator = visible[0];
      const name = ((await locator.innerText().catch(() => "")) || await locator.getAttribute("value") || "").trim();
      if (/^(?:(?:save|create|add|update|apply)\b|submit$|done$|finish$)/i.test(name)) {
        attempts.push({ tier: "unique_form_submit", status: "passed", confidence: 1, estimatedCostUsd: 0 });
        return { locator, selectorUsed: `visible submit control "${name}"`, wasHealed: true,
          oldSelector: `role=button[name="${targetName}"]`, newSelector: `visible submit control "${name}"`,
          resolutionStrategy: "unique_form_submit", confidence: 1, estimatedCostUsd: 0, attempts };
      }
    }
    if (visible.length) {
      const reason = visible.length > 1 ? "More than one submit button is visible." : "The submit button is not a safe save action.";
      attempts.push({ tier: "unique_form_submit", status: "failed", confidence: 0, estimatedCostUsd: 0, reason });
      return { locator: null, selectorUsed: null, wasHealed: false,
        oldSelector: `role=button[name="${targetName}"]`, newSelector: null,
        resolutionStrategy: "unresolved", confidence: 0, estimatedCostUsd: 0, attempts };
    }
  }

  const memoryAttempt = {
    tier: "approved_memory",
    description: `Check approved selector memory for "${targetName}"`,
    estimatedCostUsd: 0,
    confidence: 0,
    status: "failed",
  };

  const approvedMapping = await findApprovedMapping(targetName);

  if (approvedMapping) {
    const memoryLocator = root.getByRole("button", {
      name: approvedMapping.newTarget,
      exact: true,
    });
    const mappingIsUsable = await memoryLocator.count() === 1 && await memoryLocator.isVisible();
    memoryAttempt.status = mappingIsUsable ? "passed" : "failed";
    memoryAttempt.confidence = 1;
    memoryAttempt.approvedMapping = {
      oldTarget: approvedMapping.oldTarget,
      newTarget: approvedMapping.newTarget,
      savedAt: approvedMapping.savedAt,
    };

    attempts.push(memoryAttempt);
    if (mappingIsUsable) {
      return {
        locator: memoryLocator,
        selectorUsed: `role=button[name="${approvedMapping.newTarget}"]`,
        wasHealed: true,
        oldSelector: `role=button[name="${targetName}"]`,
        newSelector: `role=button[name="${approvedMapping.newTarget}"]`,
        resolutionStrategy: "approved_memory",
        confidence: 1,
        estimatedCostUsd: 0,
        attempts,
      };
    }
    memoryAttempt.errorMessage = `Approved replacement "${approvedMapping.newTarget}" is not visible in the current context.`;
  } else {
    attempts.push(memoryAttempt);
  }

  const accessibilityAttempt = {
    tier: "accessibility_text_similarity",
    description: `Search accessibility snapshot for a button similar to "${targetName}"`,
    estimatedCostUsd: 0,
    confidence: 0,
    status: "failed",
  };

  const snapshot = await extractAccessibilitySnapshot(page);
  const buttonCandidates = snapshot.filter(
    (element) => ["button", "link"].includes(element.role),
  );

  const scoredCandidates = buttonCandidates
    .map((candidate) => ({
      ...candidate,
      score: scoreButtonCandidate(targetName, candidate.name),
    }))
    .sort((a, b) => b.score - a.score);

  const bestCandidate = scoredCandidates[0];

  if (bestCandidate) {
    accessibilityAttempt.bestCandidate = {
      name: bestCandidate.name,
      selector: bestCandidate.selector,
      score: bestCandidate.score,
    };

    accessibilityAttempt.confidence = bestCandidate.score;
  }

  if (bestCandidate && bestCandidate.score >= 0.8) {
    const healedLocator = root.getByRole(bestCandidate.role, {
      name: bestCandidate.name,
      exact: true,
    });
    if (await healedLocator.count() === 1 && await healedLocator.isVisible()) {
      accessibilityAttempt.status = "passed";
      attempts.push(accessibilityAttempt);

      return {
        locator: healedLocator,
        selectorUsed: `role=${bestCandidate.role}[name="${bestCandidate.name}"]`,
        wasHealed: true,
        oldSelector: `role=button[name="${targetName}"]`,
        newSelector: `role=button[name="${bestCandidate.name}"]`,
        resolutionStrategy: "accessibility_text_similarity",
        confidence: bestCandidate.score,
        estimatedCostUsd: 0,
        attempts,
      };
    }
  }

  attempts.push(accessibilityAttempt);

  const visionAttempt = await simulateVisionFallback(targetName, snapshot);
  attempts.push(visionAttempt);

  return {
    locator: null,
    selectorUsed: null,
    wasHealed: false,
    oldSelector: `role=button[name="${targetName}"]`,
    newSelector: null,
    resolutionStrategy: "unresolved",
    confidence: 0,
    estimatedCostUsd: attempts.reduce(
      (total, attempt) => total + attempt.estimatedCostUsd,
      0,
    ),
    attempts,
  };
  function scoreButtonCandidate(expected, actual) {
    const normalizedExpected = normalizeText(expected);
    const normalizedActual = normalizeText(actual);

    if (normalizedExpected === normalizedActual) {
      return 1;
    }

    const knownPairs = new Map([
      ["login::sign in", 0.91],
      ["sign in::login", 0.91],
      ["log in::sign in", 0.91],

      ["add user::new user", 0.92],
      ["new user::add user", 0.92],

      ["create project::new project", 0.92],
      ["new project::create project", 0.92],

      ["save user::new user", 0.9],
      ["new user::save user", 0.9],

      ["save project::new project", 0.9],
      ["new project::save project", 0.9],

      ["save::save changes", 0.9],
      ["settings::settings", 1],
    ]);

    const pairKey = `${normalizedExpected}::${normalizedActual}`;

    if (knownPairs.has(pairKey)) {
      return knownPairs.get(pairKey);
    }

    if (
      normalizedActual.includes(normalizedExpected) ||
      normalizedExpected.includes(normalizedActual)
    ) {
      return 0.85;
    }

    return 0;
  }

  function normalizeText(value) {
    return value.trim().toLowerCase().replace(/\b(create|add)\s+new\b/g, "$1").replace(/\s+/g, " ");
  }
}

async function simulateVisionFallback(targetName, snapshot) {
  const visibleCandidates = snapshot
    .filter((element) => ["button", "link", "textbox"].includes(element.role))
    .slice(0, 8)
    .map((element) => `${element.role}: ${element.name}`)
    .join(", ");

  return {
    tier: "vision_llm_fallback",
    description: `Vision/LLM fallback would inspect the screenshot and page context to resolve "${targetName}".`,
    estimatedCostUsd: 0.004,
    confidence: 0,
    status: "skipped",
    reason: "No API key or multimodal model integration is configured yet.",
    promptPreview: {
      target: targetName,
      visibleCandidates,
    },
  };
}
