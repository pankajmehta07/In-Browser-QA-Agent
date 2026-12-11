import test from "node:test";
import assert from "node:assert/strict";
import { canAccess } from "../src/authorization.js";

test("viewers cannot run or edit; testers cannot manage members or provider settings", () => {
  assert.equal(canAccess("viewer", "GET", "/runs"), true);
  assert.equal(canAccess("viewer", "POST", "/jobs"), false);
  assert.equal(canAccess("tester", "POST", "/jobs"), true);
  assert.equal(canAccess("tester", "PUT", "/members/person"), false);
  assert.equal(canAccess("tester", "POST", "/ai/check"), false);
  assert.equal(canAccess("owner", "POST", "/ai/check"), true);
  assert.equal(canAccess("unknown", "GET", "/runs"), false);
});
