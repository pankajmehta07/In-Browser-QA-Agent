import { validateSteps } from "./actionSchema.js";
import { instructionForFinding } from "./findingInstructions.js";

export function renderSteps(steps) {
  const templates = {
    goto: s => `Go to ${s.target}`, navigate: s => `Open URL ${s.target}`, check_url: s => `Check that URL contains ${s.value}`,
    type: s => `Type ${s.value} into ${s.target}`, clear: s => `Clear ${s.target}`,
    click: s => `Click ${s.target}`, double_click: s => `Double click ${s.target}`,
    select: s => `Select ${s.value} from ${s.target}`, check: s => `Check ${s.target}`, uncheck: s => `Uncheck ${s.target}`,
    press: s => `Press ${s.value} in ${s.target}`, press_escape: () => "Press Escape",
    hover: s => `Hover over ${s.target}`, wait_for: s => `Wait for ${s.target}`,
    check_visible: s => `Check that ${s.target} is visible`, check_hidden: s => `Check that ${s.target} is hidden`,
    check_contains: s => `Check that ${s.target} contains ${s.value}`, check_page_title: s => `Check that page title contains ${s.value}`,
    check_text: s => `Check that ${s.target} has text ${s.value}`, check_value: s => `Check that ${s.target} equals ${s.value}`,
    check_enabled: s => `Check that ${s.target} is enabled`, check_disabled: s => `Check that ${s.target} is disabled`,
    check_checked: s => `Check that ${s.target} is checked`, check_unchecked: s => `Check that ${s.target} is unchecked`,
    check_finding: s => instructionForFinding({ rule: s.rule })?.replace(/\.$/, "")
      || `Check that finding ${s.rule} on ${s.location} is resolved`,
    check_accessibility_issue: s => `Check that accessibility issue "${s.target}" is absent`,
  };
  return steps.map(step => {
    const text = templates[step.action]?.(step);
    if (!text) throw new Error(`Cannot render action ${step.action}`);
    return `${text}.`;
  }).join("\n");
}

export function validateWorkflow(draft, inventory) {
  if (!draft.name?.trim() || !draft.steps?.length || draft.steps.length > 30) throw new Error("A workflow needs a name and 1-30 steps.");
  const observations = new Map(inventory.flatMap(page => (page.controls || []).map(control => [control.id, { ...control, url: page.url }])));
  const origins = new Set(inventory.map(page => new URL(page.url).origin));
  const prerequisites = [...(draft.prerequisites || [])];
  const steps = validateSteps(draft.steps).map((step, index) => {
    const source = draft.steps[index];
    if (step.action === "navigate") {
      if (!origins.has(new URL(step.target).origin) || !inventory.some(page => page.url === step.target)) throw new Error("Navigation must use an observed page.");
    } else if (step.target && !["check_accessibility_issue", "check_finding"].includes(step.action)) {
      const control = observations.get(source.targetRef);
      if (!control || control.name !== step.target) throw new Error(`Unknown observed control: ${step.target}`);
      if (control.ambiguous) prerequisites.push(`Disambiguate "${step.target}" on ${control.url}.`);
      return { ...step, targetRef: source.targetRef, locator: { role: control.role, name: control.name, url: control.url, selector: control.selector || null } };
    }
    return step;
  });
  if (!steps.some(step => step.action.startsWith("check_"))) prerequisites.push("Add an assertion describing the expected outcome.");
  const variables = [...new Set(JSON.stringify(steps).matchAll(/\{\{([A-Za-z]\w*)\}\}/g).map(match => match[1]))];
  return { version: 1, name: draft.name.trim(), category: draft.category || "Workflow", steps, variables, prerequisites: [...new Set(prerequisites)],
    status: prerequisites.length || variables.length ? "needs_input" : "ready", instruction: renderSteps(steps) };
}

export function bindVariables(steps, values) {
  return steps.map(step => Object.fromEntries(Object.entries(step).map(([key, value]) => [key, typeof value === "string" ? value.replace(/\{\{([A-Za-z]\w*)\}\}/g, (_, name) => {
    if (typeof values[name] !== "string" || !values[name]) throw new Error(`Supply a value for ${name}.`);
    return values[name];
  }) : value])));
}
