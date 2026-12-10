import { isSupportedFindingRule } from "./analysisReport.js";

export const ACTION_DEFINITIONS = Object.freeze({
  goto: ["target"],
  navigate: ["target"],
  check_url: ["value"],
  type: ["target", "value"],
  clear: ["target"],
  click: ["target"],
  double_click: ["target"],
  select: ["target", "value"],
  check: ["target"],
  uncheck: ["target"],
  press: ["target", "value"],
  press_escape: [],
  hover: ["target"],
  wait_for: ["target"],
  check_visible: ["target"],
  check_hidden: ["target"],
  check_contains: ["target", "value"],
  check_page_title: ["value"],
  check_text: ["target", "value"],
  check_value: ["target", "value"],
  check_enabled: ["target"],
  check_disabled: ["target"],
  check_checked: ["target"],
  check_unchecked: ["target"],
  check_finding: ["rule", "location"],
  check_accessibility_issue: ["target"],
});

export function validateSteps(steps) {
  if (!Array.isArray(steps) || steps.length === 0) {
    throw new Error("At least one instruction is required.");
  }

  return steps.map((step, index) => validateStep(step, index));
}

export function validateStep(step, index = 0) {
  if (!step || typeof step !== "object" || Array.isArray(step)) {
    throw new Error(`Step ${index + 1} must be an object.`);
  }

  const requiredFields = ACTION_DEFINITIONS[step.action];

  if (!requiredFields) {
    throw new Error(`Step ${index + 1} uses unsupported action: ${step.action}`);
  }

  for (const field of requiredFields) {
    if (typeof step[field] !== "string" || !step[field].trim()) {
      throw new Error(
        `Step ${index + 1} (${step.action}) requires a non-empty ${field}.`,
      );
    }
  }

  if (step.action === "check_finding") {
    if (!isSupportedFindingRule(step.rule) || (step.location !== "current" && !step.location.startsWith("/"))) {
      throw new Error(`Step ${index + 1} uses an unknown finding rule or location.`);
    }
  }
  if (step.action === "navigate") {
    const url = new URL(step.target);
    if (!["https:", "http:"].includes(url.protocol) || url.username || url.password) throw new Error("Navigation requires an HTTP(S) URL without credentials.");
  }

  return {
    action: step.action,
    ...Object.fromEntries(
      requiredFields.map((field) => [field, step[field].trim()]),
    ),
  };
}
