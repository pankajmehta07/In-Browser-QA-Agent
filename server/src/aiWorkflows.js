import { ai, aiConfig } from "./aiService.js";
import { ACTION_DEFINITIONS, validateSteps } from "./actionSchema.js";
import { renderSteps, validateWorkflow } from "./workflowPlan.js";
import { extractPageInventory } from "./pageInventory.js";
import { chromium } from "@playwright/test";
import { protectContext, assertTargetAllowed } from "./targetPolicy.js";
import { isDemoTarget } from "./targetUrl.js";

const string = { type: "string" };
const array = items => ({ type: "array", items });
const object = properties => ({ type: "object", properties, required: Object.keys(properties), additionalProperties: false });
export const stepSchema = object({ action: { type: "string", enum: Object.keys(ACTION_DEFINITIONS) }, target: string, value: string, rule: string, location: string, targetRef: string });
const workflowSchema = object({ name: string, category: string, prerequisites: array(string), steps: array(stepSchema) });
const workflowsSchema = object({ workflows: array(workflowSchema) });
const summarySchema = object({ overview: string, priorities: array(object({ findingId: string, impact: string, likelyCause: string, solution: string })), limitations: array(string) });

export async function parseWithAi(instruction, options = {}) {
  const inventory = options.inventory || (options.targetUrl ? await inspectForWorkflow(options.targetUrl, { useSavedSession: options.useSavedSession }) : []);
  const pages = selectWorkflowEvidence(inventory, instruction);
  const secrets = [];
  const namedValuesHidden = instruction.replace(/(\b(?:email|password|token|api key|secret)\s*:\s*)(\S+)/gi, (_, label, value) => {
    const index = secrets.push(value) - 1;
    return `${label}{{private_${index}}}`;
  });
  const sanitized = namedValuesHidden.replace(/(type )(.+?)( into (?:password|token|api key|secret)[^\n]*)/gi, (_, before, value, after) => {
    const index = secrets.push(value) - 1;
    return `${before}{{private_${index}}}${after}`;
  });
  const complex = /\b(?:create|add|assign|update|delete)\b/i.test(instruction) && /[.!?]|\b(?:and|then)\b/i.test(instruction);
  const demoProjectCreation = Boolean(options.targetUrl && isDemoTarget(options.targetUrl) && /\bcreat(?:e|ing)\b[^.!?]*\bproject\b/i.test(instruction));
  const result = await (options.service || ai).generate({ task: "parse", model: complex ? aiConfig().planModel : aiConfig().parseModel,
    input: { instruction: sanitized, error: options.ruleError?.slice(0, 300), actions: ACTION_DEFINITIONS, pages,
      requirements: `Produce the ordered browser actions needed to complete the user's goal. The browser already starts at the first page URL. Use exact observed control names. If login is requested, fill credentials then CLICK the observed Login/Sign in button; never click Show password. Infer prerequisite navigation to the relevant resource section before creating an item; for example, go to Projects before creating a project. For creation, enter the relevant section, click its create control, fill the name, click the actual form submit button, then check_visible for the created item. The 'check' action is ONLY for a real checkbox; outcome assertions use check_visible. Do not invent URLs, placeholder targets, unrelated actions, or success. Use empty strings for unused fields.${demoProjectCreation ? " In this demo, after login go to Projects, click Create Project to open the modal, fill Project Name, click Create Project again to submit the modal, then verify the new project. There is no button named Submit." : ""}` },
    schema: object({ steps: array(stepSchema) }), validate: value => validateParsedSteps(value.steps, pages, instruction, { demoProjectCreation }),
  });
  const steps = result.value.map(step => Object.fromEntries(Object.entries(step).map(([key, value]) => [key,
    typeof value === "string" ? value.replace(/\{\{private_(\d+)\}\}/g, (_, index) => secrets[Number(index)] ?? "") : value])));
  return { steps, metadata: { ...result.metadata, source: "llm" } };
}

function validateParsedSteps(steps, pages, instruction, options = {}) {
  const validated = validateSteps(steps);
  const controls = pages[0]?.controls || [];
  const first = validated[0];
  if (controls.length && ["goto", "click", "type", "check_visible"].includes(first.action) &&
    !controls.some(control => control.name.toLowerCase() === first.target.toLowerCase())) {
    throw new Error(`The first target "${first.target}" is not visible on the starting page. Use an exact observed control name or start with a known URL.`);
  }
  if (/\b(?:log\s*in|login|sign\s*in)\b/i.test(instruction)) {
    const submit = controls.find(control => control.role === "button" && /^(?:log\s*in|login|sign\s*in)$/i.test(control.name));
    if (submit && !validated.some(step => step.action === "click" && step.target.toLowerCase() === submit.name.toLowerCase())) {
      throw new Error(`The login workflow must click the observed "${submit.name}" button after entering credentials; clicking Show is not a login.`);
    }
  }
  for (const step of validated) {
    if (step.action === "check" && !controls.some(control => control.role === "checkbox" && control.name.toLowerCase() === step.target.toLowerCase()) &&
      !/\bcheckbox\b/i.test(instruction)) {
      throw new Error(`"${step.target}" is not a checkbox. Use check_visible for an outcome assertion.`);
    }
  }
  if (!/\b(?:show|reveal)\b/i.test(instruction) && validated.some(step => step.action === "click" && /^(?:show|reveal)$/i.test(step.target))) {
    throw new Error("The user did not ask to reveal a password; remove the unrelated Show click.");
  }
  const namedCreation = instruction.match(/\b(?:create|add)\b[^.!?]*?\b(?:named|called)\s+([\w-]+)/i);
  if (namedCreation && !validated.some(step => step.action === "type" && step.value.toLowerCase() === namedCreation[1].toLowerCase())) {
    throw new Error(`Creation of "${namedCreation[1]}" requires a type step that enters that exact name in the relevant field.`);
  }
  if (options.demoProjectCreation && !controls.some(control => control.role === "heading" && control.name === "Projects")) {
    const loginIndex = validated.findIndex(step => step.action === "click" && /^(?:log\s*in|login|sign\s*in)$/i.test(step.target));
    const projectsIndex = validated.findIndex(step => ["goto", "click"].includes(step.action) && step.target === "Projects");
    const createIndex = validated.findIndex(step => step.action === "click" && /\b(?:create|new)\b.*\bproject\b/i.test(step.target));
    if (projectsIndex <= loginIndex || createIndex < 0 || projectsIndex >= createIndex) {
      throw new Error("Go to Projects after login and before clicking Create Project; the project workflow needs its resource page.");
    }
    const nameIndex = validated.findIndex((step, index) => index > createIndex && step.action === "type" && step.target === "Project Name");
    const submitIndex = validated.findIndex((step, index) => index > nameIndex && step.action === "click" && step.target === "Create Project");
    if (nameIndex < 0 || submitIndex < 0) {
      throw new Error("Fill Project Name, then click the modal's Create Project button to submit; do not guess a Submit control.");
    }
  }
  return validated;
}

export async function inspectForWorkflow(targetUrl, options = {}) {
  await assertTargetAllowed(targetUrl);
  const browser = await chromium.launch({ headless: true });
  try {
    const context = await browser.newContext();
    await protectContext(context, targetUrl, { readOnly: true });
    if (options.useSavedSession) {
      const { restoreAuthCookies } = await import("./authProfile.js");
      await restoreAuthCookies(context, targetUrl);
    }
    const page = await context.newPage();
    await page.goto(targetUrl, { waitUntil: "domcontentloaded", timeout: 20000 });
    return [await extractPageInventory(page)];
  } finally { await browser.close(); }
}

export function selectWorkflowEvidence(inventory, goal = "") {
  const terms = goal.toLowerCase().split(/\W+/).filter(term => term.length > 3);
  const score = text => terms.filter(term => text.toLowerCase().includes(term)).length;
  const candidates = inventory.map(page => ({ url: page.url, title: page.title,
    controls: [...page.controls].sort((a, b) => score(b.name || "") - score(a.name || ""))
      .map(({ id, role, name, href, ambiguous }) => ({ id, role, name, href, ambiguous })) }))
    .sort((a, b) => score(`${b.title} ${b.controls[0]?.name}`) - score(`${a.title} ${a.controls[0]?.name}`));
  const selected = [];
  for (const page of candidates.slice(0, 6)) {
    const chosen = { ...page, controls: [] };
    selected.push(chosen);
    for (const control of page.controls.slice(0, 20)) {
      chosen.controls.push(control);
      if (Buffer.byteLength(JSON.stringify(selected)) > 5500) { chosen.controls.pop(); break; }
    }
    if (!chosen.controls.length) { selected.pop(); break; }
  }
  return selected;
}

export async function generateGoalWorkflow({ goal, targetUrl, inventory, service = ai }) {
  const parsed = await parseWithAi(goal, { targetUrl, inventory, service });
  const steps = parsed.steps;
  const instruction = renderSteps(steps);
  const variables = [...new Set(instruction.matchAll(/\{\{([A-Za-z]\w*)\}\}/g).map(match => match[1]))];
  const prerequisites = steps.some(step => step.action.startsWith("check_"))
    ? [] : ["Add an assertion describing the expected outcome."];
  const status = prerequisites.length || variables.length ? "needs_input" : "ready";
  return { workflows: [{
    version: 1, name: goal.trim().slice(0, 100), category: "Workflow", steps, instruction,
    variables, prerequisites, status,
  }], metadata: parsed.metadata };
}

export async function generateWorkflows({ goal, inventory, scanId, existingNames = [] }) {
  const compact = selectWorkflowEvidence(inventory, goal);
  const result = await ai.generate({ task: "workflow", model: aiConfig().planModel, scanId,
    schema: workflowsSchema, input: { goal: goal?.slice(0, 1500) || "Propose up to three different useful workflows for these observed pages.",
      pages: compact, existingNames, actions: ACTION_DEFINITIONS,
      rules: "Use observed targetRef IDs and exact names. navigate only to supplied page URLs. Include at least one grounded assertion. Put missing data in {{variables}}. State any unobserved state or expected outcome in prerequisites. At most 3 workflows, 15 steps each. Empty strings for unused fields." },
    validate: value => {
      if (!value.workflows.length || value.workflows.length > 3) throw new Error("Return 1-3 workflows.");
      return value.workflows.map(item => validateWorkflow(item, inventory));
    },
  });
  return { workflows: result.value, metadata: { ...result.metadata, observedPages: inventory.length, selectedPages: compact.length, selectedControls: compact.reduce((sum, page) => sum + page.controls.length, 0) } };
}

export function deterministicConclusion(report) {
  const issues = report.issues || [];
  return { source: "checks", overview: `${issues.length} finding(s) were observed across ${report.pages?.length || report.summary?.pages || 0} pages. Review the highest-severity findings first.`,
    priorities: issues.slice(0, 5).map(issue => ({ findingId: issue.id, impact: issue.title, likelyCause: issue.rootCause?.assessment || "Inspect the cited evidence.", solution: issue.recommendation })),
    limitations: report.limitations || [] };
}
export async function summarizeScan(report) {
  const findings = (report.issues || []).slice(0, 15).map(item => ({ id: item.id, title: item.title, severity: item.severity, url: item.url, observed: item.observed, recommendation: item.recommendation?.slice(0, 250) }));
  const response = await ai.generate({ task: "summary", model: aiConfig().summaryModel, scanId: report.scan?.id,
    schema: summarySchema, input: { findings, total: report.issues?.length || 0, coverage: report.coverage, limitations: report.limitations,
      instruction: "Summarize major observed problems in plain language. Use only cited finding IDs. Likely causes are hypotheses. Do not invent severity, causes or coverage. Return at most five priorities." },
    validate: value => {
      if (value.priorities.length > 5 || value.priorities.some(item => !findings.some(finding => finding.id === item.findingId))) throw new Error("Unknown finding reference in conclusion.");
      return value;
    } });
  return { ...response.value, source: "llm", metadata: response.metadata };
}
