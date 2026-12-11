import { parseInstruction } from "./parser.js";
import { parseWithSlm } from "./slmParser.js";
import { parseWithAi } from "./aiWorkflows.js";

export async function parseInstructionWithFallback(
  instruction,
  options = {},
) {
  const startedAt = performance.now();

  try {
    return {
      steps: parseInstruction(instruction),
      metadata: {
        source: "rule_based",
        latencyMs: Math.round(performance.now() - startedAt),
      },
    };
  } catch (ruleError) {
    if ((options.environment || process.env).LLM_PROVIDER === "groq" || (options.environment || process.env).GROQ_API_KEY) {
      const steps = [];
      const metadata = { source: "llm", inputTokens: 0, outputTokens: 0, fallbackReason: ruleError.message };
      for (const line of instruction.split(/\r?\n/).map(value => value.trim()).filter(Boolean)) {
        let known;
        try { known = parseInstruction(line); } catch { /* Only unresolved lines use inference. */ }
        if (known) { steps.push(...known); continue; }
        const result = await (options.parseAi || parseWithAi)(line, { ruleError: ruleError.message, targetUrl: options.targetUrl, useSavedSession: options.useSavedSession });
        steps.push(...result.steps);
        metadata.model = result.metadata.model;
        metadata.inputTokens += result.metadata.inputTokens || 0;
        metadata.outputTokens += result.metadata.outputTokens || 0;
      }
      return { steps, metadata: { ...metadata, latencyMs: Math.round(performance.now() - startedAt) } };
    }
    try {
      const slmResult = await parseWithSlm(instruction, options);

      return {
        steps: slmResult.steps,
        metadata: {
          source: "slm",
          provider: slmResult.provider,
          model: slmResult.model,
          latencyMs: slmResult.latencyMs,
          fallbackReason: ruleError.message,
        },
      };
    } catch (slmError) {
      if (slmError.code === "SLM_DISABLED") {
        throw ruleError;
      }

      slmError.ruleParserError = ruleError.message;
      throw slmError;
    }
  }
}
