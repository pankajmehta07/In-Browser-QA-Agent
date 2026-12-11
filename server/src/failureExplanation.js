import { ai, aiConfig } from "./aiService.js";

const field = { type: "string" };
const schema = { type: "object", additionalProperties: false,
  properties: { whatHappened: field, possibleCause: field, nextCheck: field, suggestedFix: field },
  required: ["whatHappened", "possibleCause", "nextCheck", "suggestedFix"] };

export async function explainFailedRun(run, service = ai) {
  if (run?.status !== "failed") throw new Error("Choose a failed run to explain.");
  const failed = run.steps?.find(step => step.status === "failed");
  const page = run.targetUrl ? new URL(run.targetUrl) : null;
  const input = {
    page: page ? `${page.origin}${page.pathname}` : "Unknown page",
    failedStep: String(failed?.name || "Execution failed before step logging").slice(0, 160),
    errorKind: /timeout/i.test(run.errorMessage || "") ? "Timeout" : /assert|expect/i.test(run.errorMessage || "") ? "Assertion" : "Execution error",
    diagnosticTitle: String(run.rootCause?.title || "Step execution failed").slice(0, 100),
    instruction: "Explain what is observed in plain language. Treat the cause as a hypothesis. Do not claim a fix is confirmed, invent page details, or repeat credentials. Give one concrete debugging check.",
  };
  const result = await service.generate({ task: "explain", model: aiConfig().summaryModel, input, schema,
    validate: value => {
      if (Object.values(value).some(text => !text.trim() || text.length > 500)) throw new Error("AI explanation is incomplete or too long.");
      return value;
    } });
  return { ...result.value, source: "llm", metadata: result.metadata };
}
