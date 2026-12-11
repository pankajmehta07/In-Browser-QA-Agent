import assert from "node:assert/strict";
import { createServer } from "node:http";
import test from "node:test";
import { chromium } from "@playwright/test";
import { runAdditionalPassiveCheck } from "../src/additionalSiteChecks.js";

test("security content findings redact possible secrets", async () => {
  const site = createServer((request, response) => {
    response.setHeader("content-type", "text/html");
    response.setHeader("set-cookie", "session=very-secret-cookie-value; Path=/");
    response.end('<html><head><title>Test</title></head><body><button style="width:20px;height:20px">Tap</button><p>Traceback (most recent call last)</p><script>const api_key = "very-secret-value-12345";</script></body></html>');
  });
  await new Promise((resolve) => site.listen(0, "127.0.0.1", resolve));
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    const url = `http://127.0.0.1:${site.address().port}/`;
    const response = await page.goto(url);
    const content = await runAdditionalPassiveCheck("security_content_audit", { page, response, url });
    assert.ok(content.some((item) => item.rule === "security_content_secret"));
    assert.ok(content.some((item) => item.rule === "security_content_stack"));
    assert.ok(!JSON.stringify(content).includes("very-secret-value-12345"));

    const headers = await runAdditionalPassiveCheck("security_headers_audit", { page, response, url });
    assert.ok(headers.some((item) => item.rule === "security_header_content_security_policy"));
    const cookieFinding = headers.find((item) => item.rule === "security_header_cookie_flags");
    assert.ok(cookieFinding);
    assert.match(cookieFinding.observed, /HttpOnly, SameSite/);
    assert.ok(!JSON.stringify(headers).includes("very-secret-cookie-value"));
    const targets = await runAdditionalPassiveCheck("touch_target_checker", { page, response, url });
    assert.equal(targets[0].rule, "touch_target_small");
  } finally {
    await browser.close();
    await new Promise((resolve) => site.close(resolve));
  }
});

test("metadata and performance checks return evidence from a loaded page", async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage();
    await page.goto("data:text/html,<html><head><title>Sample</title></head><body><h1>Sample</h1></body></html>");
    const metadata = await runAdditionalPassiveCheck("seo_metadata_checker", { page, url: page.url() });
    assert.ok(metadata.some((item) => item.rule === "missing_meta_description"));
    assert.ok(metadata.every((item) => item.evidence));
    const performance = await runAdditionalPassiveCheck("performance_audit", { page, url: page.url() });
    assert.ok(Array.isArray(performance));
  } finally {
    await browser.close();
  }
});

test("security headers flag weakened script policy and disabled HSTS, but not nonce-protected inline code", async () => {
  const page = { url: () => "https://example.com/account" };
  const response = (csp, hsts) => ({ headers: () => ({ "content-security-policy": csp, "strict-transport-security": hsts, "x-content-type-options": "nosniff", "referrer-policy": "strict-origin-when-cross-origin", "x-frame-options": "DENY" }), headersArray: async () => [] });
  const weak = await runAdditionalPassiveCheck("security_headers_audit", { page, response: response("default-src 'self'; script-src * 'unsafe-eval' 'unsafe-inline'", "max-age=0"), url: page.url() });
  assert.equal(weak.find((item) => item.rule === "security_header_weak_script_policy")?.severity, "Major");
  assert.match(weak.find((item) => item.rule === "security_header_weak_script_policy")?.observed || "", /unsafe-eval/);
  assert.equal(weak.find((item) => item.rule === "security_header_hsts_disabled")?.severity, "Major");

  const guarded = await runAdditionalPassiveCheck("security_headers_audit", { page, response: response("default-src 'self'; script-src 'self' 'nonce-random123' 'unsafe-inline'", "max-age=31536000"), url: page.url() });
  assert.ok(!guarded.some((item) => item.rule === "security_header_weak_script_policy" || item.rule === "security_header_hsts_disabled"));
});

test("password forms sent to HTTP are critical; safe HTTPS actions and local development are not", async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage();
    await page.setContent('<form action="http://example.com/login?token=private"><input type="password"></form>');
    const securePage = { url: () => "https://example.com/login", evaluate: (fn, arg) => page.evaluate(fn, arg) };
    const leaked = await runAdditionalPassiveCheck("ssl_audit", { page: securePage, url: securePage.url() });
    assert.equal(leaked.find((item) => item.rule === "ssl_password_form_insecure_action")?.severity, "Critical");
    assert.ok(!JSON.stringify(leaked).includes("token=private"));

    await page.setContent('<form action="/login"><input type="password"></form>');
    const publicHttp = { url: () => "http://example.com/login", evaluate: (fn, arg) => page.evaluate(fn, arg) };
    const insecure = await runAdditionalPassiveCheck("ssl_audit", { page: publicHttp, url: publicHttp.url() });
    assert.ok(insecure.some((item) => item.rule === "ssl_password_form_http" && item.severity === "Critical"));
    const localHttp = { url: () => "http://127.0.0.1:5173/login", evaluate: (fn, arg) => page.evaluate(fn, arg) };
    const local = await runAdditionalPassiveCheck("ssl_audit", { page: localHttp, url: localHttp.url() });
    assert.ok(!local.some((item) => item.rule === "ssl_password_form_http"));

    await page.setContent('<form action="https://example.com/login"><input type="password"></form>');
    const secure = await runAdditionalPassiveCheck("ssl_audit", { page: securePage, url: securePage.url() });
    assert.ok(!secure.some((item) => item.rule.startsWith("ssl_password_form_")));

    await page.setContent('<form action="http://["><input type="password"></form>');
    const malformed = await runAdditionalPassiveCheck("ssl_audit", { page: securePage, url: securePage.url() });
    assert.ok(!malformed.some((item) => item.rule === "ssl_password_form_insecure_action"));
  } finally {
    await browser.close();
  }
});
