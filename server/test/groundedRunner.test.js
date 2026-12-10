import test from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import { runStructuredTest } from "../src/runner.js";

test("grounded actions reject controls from another observed URL", async () => {
  process.env.QA_HEADLESS = "true";
  process.env.QA_SLOW_MO = "0";
  const server = http.createServer((_req, res) => res.end('<html><body><button>Continue</button></body></html>')).listen(0, "127.0.0.1");
  await new Promise(resolve => server.once("listening", resolve));
  const url = `http://127.0.0.1:${server.address().port}`;
  try {
    const result = await runStructuredTest([{ action: "click", target: "Continue", locator: { role: "button", name: "Continue", url: `${url}/another-page` } }], { targetUrl: url });
    assert.equal(result.status, "failed");
    assert.match(result.errorMessage, /observed on/);
    assert.match(result.trace?.urlPath || "", /^\/traces\//);
  } finally { await new Promise(resolve => server.close(resolve)); }
});
