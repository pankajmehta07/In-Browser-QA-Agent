import assert from "node:assert/strict";
import test from "node:test";
import { getBrowserLaunchOptions } from "../src/runner.js";

test("uses visible slow browser defaults for local development", () => {
  assert.deepEqual(getBrowserLaunchOptions({}), {
    headless: false,
    slowMo: 300,
  });
});

test("uses headless full-speed defaults in CI", () => {
  assert.deepEqual(getBrowserLaunchOptions({ CI: "true" }), {
    headless: true,
    slowMo: 0,
  });
});

test("allows explicit browser launch overrides", () => {
  assert.deepEqual(
    getBrowserLaunchOptions({
      CI: "true",
      QA_HEADLESS: "false",
      QA_SLOW_MO: "125",
    }),
    {
      headless: false,
      slowMo: 125,
    },
  );
});

test("ignores invalid slow-motion values", () => {
  assert.deepEqual(
    getBrowserLaunchOptions({ CI: "true", QA_SLOW_MO: "invalid" }),
    {
      headless: true,
      slowMo: 0,
    },
  );
});
