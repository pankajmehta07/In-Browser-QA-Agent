import assert from "node:assert/strict";
import test from "node:test";
import {
  DEFAULT_TARGET_URL,
  getBrowserStartUrl,
  isDemoTarget,
  normalizeTargetUrl,
} from "../src/targetUrl.js";

test("normalizes an HTTP or HTTPS target URL", () => {
  assert.equal(normalizeTargetUrl(" https://example.com/path?view=1#section "), "https://example.com/path?view=1");
  assert.equal(normalizeTargetUrl(), DEFAULT_TARGET_URL);
});

test("rejects unsafe or incomplete website addresses", () => {
  for (const value of ["example.com", "file:///tmp/test", "javascript:alert(1)", "https://user:pass@example.com/", ""]) {
    assert.throws(() => normalizeTargetUrl(value), /valid HTTP or HTTPS website URL/);
  }
});

test("applies DOM variants only to the local demo website", () => {
  assert.equal(getBrowserStartUrl(DEFAULT_TARGET_URL, "changed"), "http://127.0.0.1:5173/?variant=changed");
  assert.equal(getBrowserStartUrl("https://example.com/?variant=customer", "changed"), "https://example.com/?variant=customer");
  assert.equal(isDemoTarget("http://localhost:5173/"), true);
  assert.equal(isDemoTarget("https://example.com/"), false);
});
