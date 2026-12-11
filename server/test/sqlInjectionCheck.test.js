import assert from "node:assert/strict";
import { createServer } from "node:http";
import test from "node:test";
import { runSqlInjectionCheck } from "../src/sqlInjectionCheck.js";

async function withServer(handler, run) {
  const server = createServer(handler);
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  try { await run(`http://127.0.0.1:${server.address().port}`); }
  finally { await new Promise((resolve) => server.close(resolve)); }
}

test("error-only response to the quote probe is reported as potential SQL injection", async () => {
  const requests = [];
  await withServer((request, response) => {
    const url = new URL(request.url, "http://localhost");
    requests.push({ method: request.method, path: url.pathname, q: url.searchParams.get("q") });
    if (url.searchParams.get("q")?.includes("'")) {
      response.writeHead(500, { "content-type": "text/plain" });
      response.end("SQL syntax error near quote");
    } else response.end("Search results");
  }, async (origin) => {
    const result = await runSqlInjectionCheck({ sqlUrl: `${origin}/search?q=book`, sqlParameter: "q", authorizedOrigin: origin });
    assert.equal(result.findings[0]?.rule, "sql_injection_error_indicator");
    assert.match(result.coverageNote, /error-based/i);
    assert.deepEqual(requests.map((request) => request.method), ["GET", "GET", "GET"]);
    assert.ok(requests.every((request) => request.path === "/search"));
    assert.ok(!JSON.stringify(result).includes("SQL syntax error near quote"));
  });
});

test("ordinary response or existing database error does not become a vulnerability claim", async () => {
  await withServer((request, response) => response.end("SQL syntax error already present"), async (origin) => {
    const result = await runSqlInjectionCheck({ sqlUrl: `${origin}/search?q=book`, sqlParameter: "q", authorizedOrigin: origin });
    assert.equal(result.findings.length, 0);
    assert.match(result.coverageNote, /not rule out/i);
  });
});

test("a database name in quote-specific search results is not treated as a SQL error", async () => {
  await withServer((request, response) => {
    const value = new URL(request.url, "http://localhost").searchParams.get("q");
    response.end(value.includes("'") ? "Article about PostgreSQL" : "Search results");
  }, async (origin) => {
    const result = await runSqlInjectionCheck({ sqlUrl: `${origin}/search?q=book`, sqlParameter: "q", authorizedOrigin: origin });
    assert.equal(result.findings.length, 0);
  });
});

test("redirects are not followed by the SQL injection probe", async () => {
  let requests = 0;
  await withServer((request, response) => {
    requests += 1;
    response.writeHead(302, { location: "/elsewhere" });
    response.end();
  }, async (origin) => {
    const result = await runSqlInjectionCheck({ sqlUrl: `${origin}/search?q=book`, sqlParameter: "q", authorizedOrigin: origin });
    assert.equal(result.applicable, false);
    assert.equal(requests, 1);
  });
});
