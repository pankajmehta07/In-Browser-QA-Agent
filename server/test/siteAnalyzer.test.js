import assert from "node:assert/strict";
import { createServer } from "node:http";
import test from "node:test";
import { analyzeSite, createFinding, rankFindings } from "../src/siteAnalyzer.js";
import { parseInstruction } from "../src/parser.js";

test("findings are ranked by descending severity and include a regression suite", () => {
  const make = (severity) => createFinding({
    rule: "missing_title", severity, title: `${severity} issue`, url: "https://example.com/dashboard",
    observed: "The check failed.", expected: "The check passes.",
    recommendation: "Repair the element.", evidence: "Observed in Chromium.",
  });
  const ranked = rankFindings([make("Minor"), make("Critical"), make("Major")]);
  assert.deepEqual(ranked.map((finding) => finding.severity), ["Critical", "Major", "Minor"]);
  assert.equal(ranked[0].suite.cases.length, 1);
  assert.deepEqual(parseInstruction(ranked[0].suite.cases[0].steps.join("\n")), [
    { action: "check_finding", rule: "missing_title", location: "current" },
  ]);
  assert.equal(ranked[0].location, "/dashboard");
  assert.equal(ranked[0].deviceProfile, "desktop_1280x800");
  assert.match(ranked[0].fingerprint, /desktop_1280x800/);
});

test("an authorized SQL probe finding stays visible ahead of same-severity header findings", () => {
  const sql = createFinding({ rule: "sql_injection_error_indicator", severity: "Major", title: "Potential SQL injection", url: "https://example.com/search?q=x", observed: "SQL error", expected: "No error", recommendation: "Review query", evidence: "Probe only" });
  const header = createFinding({ rule: "security_header_content_security_policy", severity: "Major", title: "Missing CSP", url: "https://example.com/", observed: "Absent", expected: "Present", recommendation: "Set CSP", evidence: "Header absent" });
  assert.equal(rankFindings([header, sql])[0].rule, "sql_injection_error_indicator");
});

test("external active findings do not claim to have a runnable generic scenario", () => {
  const finding = createFinding({
    rule: "form_required_field", severity: "Major", title: "Missing validation",
    url: "https://example.com/login", observed: "Submitted empty form",
    expected: "Submission is blocked", recommendation: "Add validation", evidence: "Form accepted empty input",
  });
  assert.deepEqual(finding.suite.cases, []);
});

test("approved Active scan runs one SQL error probe and labels it as potential", async () => {
  const requests = [];
  const server = createServer((request, response) => {
    const url = new URL(request.url, "http://localhost");
    if (url.pathname === "/search") {
      requests.push(url.searchParams.get("q"));
      response.setHeader("content-type", "text/html");
      response.end(url.searchParams.get("q")?.includes("'") ? "SQL syntax error near quote" : "Search results");
      return;
    }
    response.setHeader("content-type", "text/html");
    response.end('<html lang="en"><head><title>Test</title></head><body><h1>Test</h1></body></html>');
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  try {
    const origin = `http://127.0.0.1:${server.address().port}`;
    const report = await analyzeSite(`${origin}/`, { mode: "active", maxPages: 1, activeScope: { authorized: true, approved: true, authorizedOrigin: origin, allowedActions: ["sql_injection"], sqlUrl: `${origin}/search?q=book`, sqlParameter: "q" } });
    const issue = report.issues.find((item) => item.rule === "sql_injection_error_indicator");
    assert.equal(issue?.category, "security");
    assert.match(issue?.rootCause.assessment || "", /query|database/i);
    assert.equal(issue?.url, `${origin}/search?q=book`);
    assert.equal(issue?.suite.cases.length, 0);
    assert.equal(report.toolResults.find((item) => item.toolId === "sql_injection_checker")?.status, "failed");
    assert.deepEqual(requests, ["book", "bookqa_control", "book'"]);
  } finally {
    await new Promise((resolve) => server.close(resolve));
  }
});

test("scans a page, ranks detected problems, and drafts an issue suite", async () => {
  const server = createServer((request, response) => {
    response.setHeader("content-type", "text/html");
    response.end('<html><body><div style="width:900px">Wide content</div><img src="/missing.png"></body></html>');
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  try {
    const report = await analyzeSite(`http://127.0.0.1:${server.address().port}/`);
    assert.equal(report.summary.pages, 1);
    assert.ok(report.issues.some((issue) => issue.rule === "missing_title"));
    assert.ok(report.issues.some((issue) => issue.rule === "horizontal_overflow"));
    assert.equal(report.issues.find((issue) => issue.rule === "horizontal_overflow").deviceProfile, "mobile_390x844");
    assert.ok(report.issues.some((issue) => issue.rule === "axe:image-alt"));
    assert.equal(report.summary.suites, report.suites.length);
    assert.ok(report.suites.every((suite) => suite.findingIds.length > 0));
    assert.ok(report.issues.every((issue) => issue.category && issue.toolId && issue.rootCause?.assessment));
    assert.equal(report.scan.config.mode, "passive");
    assert.equal(report.toolResults.find((item) => item.toolId === "accessibility_audit").status, "failed");
    assert.equal(report.toolResults.find((item) => item.toolId === "responsive_layout_checker").status, "failed");
    assert.equal(report.toolResults.length, 16);
    assert.equal(report.toolResults.find((item) => item.toolId === "security_headers_audit").status, "failed");
    assert.equal(report.toolResults.find((item) => item.toolId === "form_validator").status, "skipped");
    assert.ok(report.issues.every((issue) => issue.suite.cases.length === 1));
    assert.ok(report.issues.every((issue) => ["check_finding", "check_accessibility_issue"].includes(parseInstruction(issue.suite.cases[0].steps.join("\n"))[0].action)));
    assert.ok(report.issues.every((issue, index) => index === 0 ||
      rankFindings(report.issues)[index].id === issue.id));
  } finally {
    await new Promise((resolve) => server.close(resolve));
  }
});

test("site analysis surfaces a weak enforced script policy as a ranked, recheckable security risk", async () => {
  const server = createServer((_request, response) => {
    response.setHeader("content-type", "text/html");
    response.setHeader("content-security-policy", "default-src 'self'; script-src 'unsafe-eval'");
    response.end('<html lang="en"><head><title>Test</title></head><body><h1>Test</h1></body></html>');
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  try {
    const report = await analyzeSite(`http://127.0.0.1:${server.address().port}/`, { maxPages: 1 });
    const issue = report.issues.find((item) => item.rule === "security_header_weak_script_policy");
    assert.equal(issue?.category, "security");
    assert.equal(issue?.severity, "Major");
    assert.equal(issue?.suite.cases.length, 1);
    assert.equal(parseInstruction(issue.suite.cases[0].steps[0])[0].rule, issue.rule);
    assert.equal(report.toolResults.find((item) => item.toolId === "security_headers_audit").status, "failed");
  } finally {
    await new Promise((resolve) => server.close(resolve));
  }
});

test("continues analysis when a page navigates after DOM content loads", async () => {
  const server = createServer((request, response) => {
    response.setHeader("content-type", "text/html");
    if (request.url === "/destination") {
      setTimeout(() => response.end("<html><head><title>Destination</title></head><body>Ready</body></html>"), 650);
      return;
    }
    response.end('<html><head><title>Redirecting</title></head><body><script>setTimeout(() => location.href = "/destination", 400)</script></body></html>');
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  try {
    const report = await analyzeSite(`http://127.0.0.1:${server.address().port}/`);
    assert.equal(report.summary.pages, 1);
    assert.equal(report.pages[0].title, "Destination");
    assert.ok(!report.issues.some((issue) => issue.rule === "page_unstable"));
  } finally {
    await new Promise((resolve) => server.close(resolve));
  }
});

test("a targeted analysis does not attribute linked-page findings to the target", async () => {
  const server = createServer((request, response) => {
    response.setHeader("content-type", "text/html");
    response.end(request.url === "/other"
      ? '<html lang="en"><head><title>Other</title></head><body><img src="/missing.png"></body></html>'
      : '<html lang="en"><head><title>Target</title></head><body><a href="/other">Other page</a></body></html>');
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  try {
    const report = await analyzeSite(`http://127.0.0.1:${server.address().port}/`, { maxPages: 1 });
    assert.equal(report.pages.length, 1);
    assert.equal(report.pages[0].url, `http://127.0.0.1:${server.address().port}/`);
    assert.ok(!report.issues.some((issue) => issue.rule === "axe:image-alt"));
  } finally {
    await new Promise((resolve) => server.close(resolve));
  }
});

test("linked image resources are not audited as web pages", async () => {
  const server = createServer((request, response) => {
    if (request.url === "/photo.jpg") {
      response.setHeader("content-type", "image/jpeg");
      response.end(Buffer.from([0xff, 0xd8, 0xff, 0xd9]));
      return;
    }
    response.setHeader("content-type", "text/html");
    response.end('<html lang="en"><head><title>Resources</title></head><body><a href="/photo.jpg">Photo</a></body></html>');
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  try {
    const report = await analyzeSite(`http://127.0.0.1:${server.address().port}/`);
    assert.equal(report.pages.length, 1);
    assert.ok(!report.issues.some((issue) => issue.location === "/photo.jpg"));
  } finally {
    await new Promise((resolve) => server.close(resolve));
  }
});

test("image-alt findings explain the likely markup issue on the affected route", () => {
  const finding = createFinding({
    rule: "axe:image-alt", severity: "Major", title: "Images must have alternative text",
    url: "https://example.com/e-resources", observed: "1 image lacks an alternative.",
    expected: "Images have alt text.", recommendation: "Add alt text.", evidence: 'img[decoding="async"]',
  });
  assert.match(finding.rootCause.assessment, /image/i);
  assert.match(finding.rootCause.verification, /\/e-resources/);
  assert.match(finding.rootCause.verification, /img\[decoding/);
});
