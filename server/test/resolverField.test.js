import assert from "node:assert/strict";
import test from "node:test";
import { chromium } from "@playwright/test";
import { resolveField } from "../src/resolver.js";

test("heals a uniquely renamed field without guessing between ambiguous fields", async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage();
    await page.setContent('<label for="work">Work Email</label><input id="work">');
    const resolved = await resolveField(page, "Email");
    assert.equal(resolved.wasHealed, true);
    assert.equal(resolved.resolutionStrategy, "accessibility_field_name_similarity");

    await page.setContent('<label for="work">Work Email</label><input id="work"><label for="personal">Personal Email</label><input id="personal">');
    await assert.rejects(resolveField(page, "Email"), /Unable to resolve field "Email" reliably/);
  } finally {
    await browser.close();
  }
});

test("resolves a generic field suffix only when the label is unique", async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage();
    await page.setContent('<label for="email">Email</label><input id="email">');
    const resolved = await resolveField(page, "Email field");
    assert.equal(resolved.wasHealed, true);
    assert.equal(await resolved.locator.count(), 1);

    await page.setContent('<label for="primary">Email</label><input id="primary"><label for="other">Email</label><input id="other">');
    await assert.rejects(resolveField(page, "Email field"), /Unable to resolve field/);
  } finally {
    await browser.close();
  }
});
