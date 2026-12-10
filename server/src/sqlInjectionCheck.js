import { assertTargetAllowed } from "./targetPolicy.js";

const sqlErrors = [
  /SQL syntax(?: error)?/i,
  /SQLSTATE\[[A-Z0-9]+\]/i,
  /(?:MySQL|MariaDB|PostgreSQL|SQLite|Microsoft SQL Server|ODBC SQL).{0,80}(?:error|exception|syntax)/i,
  /(?:error|exception|syntax).{0,80}(?:MySQL|MariaDB|PostgreSQL|SQLite|Microsoft SQL Server|ODBC SQL)/i,
  /ORA-\d{5}:/i,
  /unclosed quotation mark after the character string/i,
];

async function readLimited(response) {
  const reader = response.body?.getReader();
  if (!reader) return "";
  const decoder = new TextDecoder();
  let body = "";
  try {
    while (body.length < 65_536) {
      const { done, value } = await reader.read();
      if (done) break;
      body += decoder.decode(value, { stream: true });
    }
  } finally {
    await reader.cancel().catch(() => {});
  }
  return body.slice(0, 65_536);
}

async function request(url) {
  const response = await fetch(url, {
    method: "GET",
    redirect: "manual",
    signal: AbortSignal.timeout(8000),
    headers: { accept: "text/html,application/json,text/plain" },
  });
  return { status: response.status, body: await readLimited(response) };
}

export async function runSqlInjectionCheck({ sqlUrl, sqlParameter, authorizedOrigin }) {
  const target = new URL(sqlUrl);
  if (target.origin !== authorizedOrigin || target.searchParams.getAll(sqlParameter).length !== 1) {
    throw new Error("The SQL probe must use one approved parameter on the authorized origin.");
  }
  await assertTargetAllowed(target.href);
  const original = target.searchParams.get(sqlParameter);
  const variants = [original, `${original}qa_control`, `${original}'`];
  const actionsLog = [];
  const responses = [];
  for (const [index, value] of variants.entries()) {
    const url = new URL(target);
    url.searchParams.set(sqlParameter, value);
    const response = await request(url);
    responses.push(response);
    actionsLog.push({ action: "GET", target: `${target.pathname} — ${["baseline", "control", "quote probe"][index]}`, status: response.status });
    if (response.status >= 300 && response.status < 400) {
      return { findings: [], actionsLog, applicable: false, coverageNote: "The endpoint redirected; no redirect was followed and SQL injection was not assessed." };
    }
  }
  const [baseline, control, probe] = responses;
  if (baseline.status >= 400 || control.status >= 400 || [403, 429].includes(probe.status)) {
    return { findings: [], actionsLog, applicable: false, coverageNote: "The endpoint or protection layer rejected a comparison request; SQL injection was not assessed." };
  }
  const indicator = sqlErrors.find((pattern) => pattern.test(probe.body) && !pattern.test(baseline.body) && !pattern.test(control.body));
  const findings = indicator ? [{
    rule: "sql_injection_error_indicator",
    severity: "Major",
    title: "Potential SQL injection error on a GET parameter",
    observed: `Only the quote probe for parameter "${sqlParameter}" produced a recognizable database error. This is an indication, not a confirmed exploit.`,
    expected: "Unexpected input is handled without exposing database errors or altering query structure.",
    recommendation: "Review this parameter's server-side query construction. Use parameterized queries and verify the behavior in a controlled test environment.",
    evidence: `Parameter: ${sqlParameter}; baseline HTTP ${baseline.status}; control HTTP ${control.status}; probe HTTP ${probe.status}; database error signature observed only in probe. Response bodies were not retained.`,
  }] : [];
  return {
    findings,
    actionsLog,
    applicable: true,
    coverageNote: findings.length
      ? "One authorized GET parameter showed an error-based SQL injection indicator; manual confirmation is required."
      : "No error-based SQL injection indication in this one GET parameter. This does not rule out SQL injection or test other inputs, forms, or authenticated routes.",
  };
}
