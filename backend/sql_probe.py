import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

from backend.target_policy import assert_target_allowed


SQL_ERRORS = [re.compile(pattern, re.I) for pattern in (
    r"SQL syntax(?: error)?", r"SQLSTATE\[[A-Z0-9]+\]",
    r"(?:MySQL|MariaDB|PostgreSQL|SQLite|Microsoft SQL Server|ODBC SQL).{0,80}(?:error|exception|syntax)",
    r"(?:error|exception|syntax).{0,80}(?:MySQL|MariaDB|PostgreSQL|SQLite|Microsoft SQL Server|ODBC SQL)",
    r"ORA-\d{5}:", r"unclosed quotation mark after the character string",
)]


async def _request(url):
    async with httpx.AsyncClient(timeout=8, follow_redirects=False) as client:
        async with client.stream("GET", url, headers={"accept": "text/html,application/json,text/plain"}) as response:
            chunks = bytearray()
            async for chunk in response.aiter_bytes():
                chunks.extend(chunk[:max(0, 65_536 - len(chunks))])
                if len(chunks) >= 65_536:
                    break
            return {"status": response.status_code, "body": chunks.decode("utf-8", errors="replace")}


async def run_sql_injection_check(sql_url, sql_parameter, authorized_origin, *, requester=None):
    parts = urlsplit(sql_url)
    origin = f"{parts.scheme}://{parts.netloc}"
    parameters = parse_qsl(parts.query, keep_blank_values=True)
    if origin != authorized_origin or sum(key == sql_parameter for key, _ in parameters) != 1:
        raise ValueError("The SQL probe must use one approved parameter on the authorized origin.")
    await assert_target_allowed(sql_url)
    original = next(value for key, value in parameters if key == sql_parameter)
    actions, responses = [], []
    for label, value in (("baseline", original), ("control", original + "qa_control"), ("quote probe", original + "'")):
        query = urlencode([(key, value if key == sql_parameter else old) for key, old in parameters])
        url = urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))
        response = await (requester or _request)(url)
        responses.append(response)
        actions.append({"action": "GET", "target": f"{parts.path} - {label}", "status": response["status"]})
        if 300 <= response["status"] < 400:
            return {"findings": [], "actionsLog": actions, "applicable": False,
                    "coverageNote": "The endpoint redirected; no redirect was followed and SQL injection was not assessed."}
    baseline, control, probe = responses
    if baseline["status"] >= 400 or control["status"] >= 400 or probe["status"] in (403, 429):
        return {"findings": [], "actionsLog": actions, "applicable": False,
                "coverageNote": "The endpoint or protection layer rejected a comparison request; SQL injection was not assessed."}
    indicator = next((pattern for pattern in SQL_ERRORS if pattern.search(probe["body"])
                      and not pattern.search(baseline["body"]) and not pattern.search(control["body"])), None)
    findings = [{
        "rule": "sql_injection_error_indicator", "severity": "Major",
        "title": "Potential SQL injection error on a GET parameter",
        "observed": f'Only the quote probe for parameter "{sql_parameter}" produced a recognizable database error. This is an indication, not a confirmed exploit.',
        "expected": "Unexpected input is handled without exposing database errors or altering query structure.",
        "recommendation": "Review this parameter's server-side query construction. Use parameterized queries and verify in a controlled test environment.",
        "evidence": f"Parameter: {sql_parameter}; baseline HTTP {baseline['status']}; control HTTP {control['status']}; probe HTTP {probe['status']}; database error signature observed only in probe. Response bodies were not retained.",
    }] if indicator else []
    return {"findings": findings, "actionsLog": actions, "applicable": True,
            "coverageNote": "One authorized GET parameter showed an error-based SQL injection indicator; manual confirmation is required." if indicator
            else "No error-based SQL injection indication in this one GET parameter. This does not rule out SQL injection in other inputs or authenticated routes."}
