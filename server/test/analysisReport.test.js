import assert from "node:assert/strict";
import test from "node:test";
import { buildCategorySuites, classifyFinding, passiveChecks } from "../src/analysisReport.js";
import { createFinding, rankFindings } from "../src/siteAnalyzer.js";

test("classifies findings by the check that produced them", () => {
  assert.equal(classifyFinding("axe:image-alt").toolId, "accessibility_audit");
  assert.equal(classifyFinding("horizontal_overflow").category, "responsive");
  assert.equal(classifyFinding("failed_request").category, "network");
  assert.ok(passiveChecks.every((check) => check.mode === "passive"));
  assert.equal(classifyFinding("security_header_weak_script_policy").toolId, "security_headers_audit");
  assert.equal(classifyFinding("ssl_password_form_insecure_action").toolId, "ssl_audit");
  assert.equal(createFinding({ rule: "security_header_weak_script_policy", severity: "Major", title: "Weak script policy", url: "https://example.com/", observed: "Policy allows eval", expected: "No eval", recommendation: "Tighten policy", evidence: "script-src unsafe-eval" }).suite.cases.length, 1);
});

test("groups runnable rechecks by category while keeping higher risk suites first", () => {
  const issue = (rule, severity) => createFinding({
    rule, severity, title: rule, url: "https://example.com/a",
    observed: `${rule} observed`, expected: `${rule} resolved`,
    recommendation: `Fix ${rule}`, evidence: `Evidence for ${rule}`,
  });
  const issues = rankFindings([
    issue("missing_title", "Minor"),
    issue("axe:image-alt", "Major"),
    issue("axe:label", "Major"),
    issue("page_unreachable", "Critical"),
  ]);
  const suites = buildCategorySuites(issues);
  assert.deepEqual(suites.map((suite) => suite.severity), ["Critical", "Major", "Minor"]);
  assert.equal(suites.find((suite) => suite.category === "accessibility").cases.length, 2);
  assert.ok(suites.every((suite) => suite.cases.every((item) => item.findingId && item.url)));
});
