import assert from "node:assert/strict";
import test from "node:test";
import { validateExternalActiveScope } from "../src/externalActiveChecks.js";

const targetUrl = "https://staging.example.com/projects";
const scope = {
  authorized: true,
  approved: true,
  authorizedOrigin: "https://staging.example.com",
  allowedActions: ["form_validation", "button_click"],
  buttonName: "Show details",
  expectedText: "Details open",
};

test("external scope requires exact origin and explicit approval", () => {
  assert.deepEqual(validateExternalActiveScope(targetUrl, scope).allowedActions, scope.allowedActions);
  assert.throws(() => validateExternalActiveScope(targetUrl, { ...scope, approved: false }), /Confirm authorization/);
  assert.throws(() => validateExternalActiveScope(targetUrl, { ...scope, authorizedOrigin: "https://example.com" }), /Confirm authorization/);
});

test("external scope rejects unsupported or destructive actions", () => {
  assert.throws(() => validateExternalActiveScope(targetUrl, { ...scope, allowedActions: ["submit_form"] }), /supported/);
  assert.throws(() => validateExternalActiveScope(targetUrl, { ...scope, buttonName: "Delete project" }), /harmless/);
  assert.throws(() => validateExternalActiveScope(targetUrl, { ...scope, expectedText: "" }), /harmless/);
});

test("SQL injection scope requires one explicit same-origin GET parameter", () => {
  const targetUrl = "https://example.com/";
  const base = { authorized: true, approved: true, authorizedOrigin: "https://example.com", allowedActions: ["sql_injection"], sqlUrl: "https://example.com/search?q=books", sqlParameter: "q" };
  const approved = validateExternalActiveScope(targetUrl, base);
  assert.equal(approved.sqlParameter, "q");
  assert.equal(approved.sqlUrl, base.sqlUrl);
  assert.throws(() => validateExternalActiveScope(targetUrl, { ...base, sqlUrl: "https://other.example/search?q=books" }), /same approved origin|SQL injection/i);
  assert.throws(() => validateExternalActiveScope(targetUrl, { ...base, sqlUrl: "https://example.com/search" }), /parameter|SQL injection/i);
  assert.throws(() => validateExternalActiveScope(targetUrl, { ...base, sqlUrl: "https://example.com/search?q=1&q=2" }), /parameter|SQL injection/i);
});
