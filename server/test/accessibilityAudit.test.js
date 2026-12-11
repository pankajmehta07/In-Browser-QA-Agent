import assert from "node:assert/strict";
import test from "node:test";
import { chromium } from "@playwright/test";
import { extractAccessibilitySnapshot } from "../src/accessibility.js";
import { auditAccessibility } from "../src/accessibilityAudit.js";

test("normal links without IDs are not reported as accessibility warnings", () => {
  const audit = auditAccessibility([
    { role: "link", name: "Home", selector: "a", tagName: "a" },
    { role: "link", name: "Home", selector: "a", tagName: "a" },
    { role: "textbox", name: "", selector: "input", tagName: "input" },
  ]);
  assert.equal(audit.warningCount, 0);
  assert.equal(audit.issueCount, 1);
  assert.equal(audit.status, "warning");
  assert.equal(audit.issues[0].rule, "missing_accessible_name");
});

test("an image alternative can name its parent link", async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const context = await browser.newContext();
    const page = await context.newPage();
    await page.setContent('<a href="/"><img src="logo.png" alt="Campus home"></a>');
    const snapshot = await extractAccessibilitySnapshot(page);
    assert.equal(snapshot.find((element) => element.role === "link")?.name, "Campus home");
    assert.equal(auditAccessibility(snapshot).issueCount, 0);
    assert.equal(auditAccessibility(snapshot).status, "passed");
  } finally {
    await browser.close();
  }
});
