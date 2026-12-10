import { ACTION_DEFINITIONS, validateSteps } from "./actionSchema.js";

const DEFAULT_BASE_URL = "http://127.0.0.1:11434";
const DEFAULT_MODEL = "qwen2.5-coder:1.5b";
const DEFAULT_TIMEOUT_MS = 15_000;

export class SlmParserError extends Error {
  constructor(code, message, details) {
    super(message);
    this.name = "SlmParserError";
    this.code = code;
    this.details = details;
  }
}

export function getSlmConfig(environment = process.env) {
  const configuredTimeout = Number(environment.SLM_TIMEOUT_MS);

  return {
    enabled: parseBoolean(environment.SLM_ENABLED, false),
    baseUrl: environment.SLM_BASE_URL || DEFAULT_BASE_URL,
    model: environment.SLM_MODEL || DEFAULT_MODEL,
    timeoutMs:
      Number.isFinite(configuredTimeout) && configuredTimeout > 0
        ? configuredTimeout
        : DEFAULT_TIMEOUT_MS,
  };
}

export async function parseWithSlm(
  instruction,
  {
    environment = process.env,
    fetchImpl = globalThis.fetch,
  } = {},
) {
  const config = getSlmConfig(environment);

  if (!config.enabled) {
    throw new SlmParserError(
      "SLM_DISABLED",
      "The SLM parser fallback is disabled.",
    );
  }

  if (typeof fetchImpl !== "function") {
    throw new SlmParserError(
      "SLM_UNAVAILABLE",
      "No HTTP client is available for the SLM parser.",
    );
  }

  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), config.timeoutMs);
  const startedAt = performance.now();

  try {
    const response = await fetchImpl(buildChatUrl(config.baseUrl), {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        model: config.model,
        stream: false,
        messages: [
          {
            role: "user",
            content: buildSlmPrompt(instruction),
          },
        ],
        options: { temperature: 0 },
      }),
      signal: controller.signal,
    });

    if (!response.ok) {
      throw new SlmParserError(
        "SLM_UNAVAILABLE",
        `The SLM service returned HTTP ${response.status}.`,
        { statusCode: response.status },
      );
    }

    let payload;

    try {
      payload = await response.json();
    } catch {
      throw new SlmParserError(
        "SLM_INVALID_RESPONSE",
        "The SLM service did not return valid JSON.",
      );
    }

    const content = payload?.message?.content ?? payload?.response;

    if (typeof content !== "string" || !content.trim()) {
      throw new SlmParserError(
        "SLM_INVALID_RESPONSE",
        "The SLM response did not contain generated content.",
      );
    }

    return {
      steps: parseSlmOutput(content),
      model: config.model,
      provider: "ollama",
      latencyMs: Math.round(performance.now() - startedAt),
    };
  } catch (error) {
    if (error instanceof SlmParserError) {
      throw error;
    }

    if (controller.signal.aborted || error?.name === "AbortError") {
      throw new SlmParserError(
        "SLM_TIMEOUT",
        `The SLM parser exceeded its ${config.timeoutMs}ms timeout.`,
        { timeoutMs: config.timeoutMs },
      );
    }

    throw new SlmParserError(
      "SLM_UNAVAILABLE",
      "The SLM parser service could not be reached.",
    );
  } finally {
    clearTimeout(timeout);
  }
}

export function parseSlmOutput(rawOutput) {
  const cleaned = rawOutput
    .trim()
    .replace(/^```(?:json)?\s*/i, "")
    .replace(/\s*```$/i, "");
  const arrayStart = cleaned.indexOf("[");
  const arrayEnd = cleaned.lastIndexOf("]");

  if (arrayStart === -1 || arrayEnd < arrayStart) {
    throw new SlmParserError(
      "SLM_INVALID_RESPONSE",
      "The SLM response did not contain a JSON step array.",
    );
  }

  try {
    const parsed = JSON.parse(cleaned.slice(arrayStart, arrayEnd + 1));
    return validateSteps(parsed);
  } catch (error) {
    if (error instanceof SlmParserError) {
      throw error;
    }

    throw new SlmParserError(
      "SLM_INVALID_RESPONSE",
      `The SLM generated invalid test steps: ${error.message}`,
    );
  }
}

export function buildSlmPrompt(instruction) {
  const actionRules = Object.entries(ACTION_DEFINITIONS)
    .map(([action, fields]) => `- ${action}: requires ${fields.join(" and ")}`)
    .join("\n");

  return `You are a QA instruction parser.
Convert the user instruction into a JSON array of browser test steps.

Allowed actions and required fields:
${actionRules}

Rules:
- Return only the JSON array. Do not use markdown or add an explanation.
- Every step must contain an action and all fields required by that action.
- Keep UI target names concise. Use visible labels such as "Email" or "Login".
- Preserve literal values exactly as written by the user.
- Do not invent actions that the user did not request.

Example:
[
  {"action":"goto","target":"Login"},
  {"action":"type","target":"Email","value":"user@example.com"},
  {"action":"click","target":"Login"},
  {"action":"check_visible","target":"Dashboard"}
]

User instruction:
${instruction}`;
}

function buildChatUrl(baseUrl) {
  return `${baseUrl.replace(/\/$/, "")}/api/chat`;
}

function parseBoolean(value, fallback) {
  if (value === undefined) {
    return fallback;
  }

  return ["1", "true", "yes", "on"].includes(
    String(value).trim().toLowerCase(),
  );
}
