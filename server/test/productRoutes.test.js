import test from "node:test";
import assert from "node:assert/strict";
import express from "express";
import { productRouter } from "../src/productRoutes.js";
import { closeDatabase } from "../src/database.js";

test("AI status exposes configuration but not credentials; invalid jobs fail before dispatch", async () => {
  const app = express();
  app.use(express.json());
  app.use(productRouter);
  const server = app.listen(0, "127.0.0.1");
  await new Promise(resolve => server.once("listening", resolve));
  const url = `http://127.0.0.1:${server.address().port}`;
  try {
    const status = await fetch(`${url}/ai/status`).then(r => r.json());
    assert.equal(typeof status.configured, "boolean");
    assert.equal(status.models.parse, "openai/gpt-oss-20b");
    assert.equal("apiKey" in status, false);
    const invalid = await fetch(`${url}/jobs`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ kind: "shell", input: {} }) });
    assert.equal(invalid.status, 400);
    const missing = await fetch(`${url}/jobs/does-not-exist`);
    assert.equal(missing.status, 404);
  } finally {
    await new Promise(resolve => server.close(resolve));
    await closeDatabase();
  }
});
