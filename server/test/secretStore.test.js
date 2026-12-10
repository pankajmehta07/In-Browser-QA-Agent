import test from "node:test";
import assert from "node:assert/strict";
import { seal, unseal } from "../src/secretStore.js";

test("encrypted values are authenticated and bound to their workspace", () => {
  const key = Buffer.alloc(32, 7).toString("base64");
  const secret = seal({ password: "private" }, "team-a", key);
  assert.equal(JSON.stringify(secret).includes("private"), false);
  assert.deepEqual(unseal(secret, "team-a", key), { password: "private" });
  assert.throws(() => unseal(secret, "team-b", key));
});
