import assert from "node:assert/strict";
import { test } from "node:test";
import { createServer as createHttpServer } from "node:http";
import { createServer } from "vite";
import { fileURLToPath } from "node:url";

test("local FastAPI gateway injects private auth but refuses foreign origins and destinations", async t => {
  const seen = [];
  let consentTarget;
  const backend = createHttpServer((request, response) => {
    seen.push({ url: request.url, authorization: request.headers.authorization });
    consentTarget = request.headers['expected-target'];
    if (request.url.endsWith("/workbook")) response.setHeader("content-disposition", 'attachment; filename="site-analysis-11111111-1111-4111-8111-111111111111.xlsx"');
    if (request.url.endsWith("/unsafe")) response.setHeader("content-disposition", 'attachment; filename="private.env"');
    response.setHeader("content-type", "application/json"); response.end(JSON.stringify({ ok: true }));
  });
  await new Promise(resolve => backend.listen(0, "127.0.0.1", resolve));
  t.after(() => new Promise(resolve => backend.close(resolve)));
  const target = `http://127.0.0.1:${backend.address().port}`;
  const { fastapiGateway } = await import("../fastapi-proxy.js");
  const server = await createServer({ configFile: false, root: fileURLToPath(new URL("../", import.meta.url)),
    logLevel: "silent", plugins: [fastapiGateway({ target, token: "test-only-operator-token-32-characters" })],
    server: { host: "127.0.0.1", port: 0 } });
  await server.listen(); t.after(() => server.close());
  const url = `http://127.0.0.1:${server.httpServer.address().port}`;
  const ok = await fetch(`${url}/api/compat/tests`, { headers: { Authorization: "Bearer attacker" } });
  assert.equal(ok.status, 200);
  assert.deepEqual(seen[0], { url: "/compat/tests", authorization: "Bearer test-only-operator-token-32-characters" });
  assert.equal((await fetch(`${url}/api/jobs`, { headers: { Origin: "https://foreign.invalid" } })).status, 403);
  assert.equal((await fetch(`${url}/api/jobs`, { method: "POST", headers: { "content-type": "text/plain" }, body: "{}" })).status, 415);
  assert.equal((await fetch(`${url}/api/admin`)).status, 404);
  assert.equal(seen.length, 1);
  const workbook = await fetch(`${url}/api/site-analysis/11111111-1111-4111-8111-111111111111/workbook`);
  assert.match(workbook.headers.get("content-disposition"), /site-analysis-.*\.xlsx/);
  const unsafe = await fetch(`${url}/api/site-analysis/unsafe`);
  assert.equal(unsafe.headers.get("content-disposition"), null);
  const agent = await fetch(`${url}/api/page-agent`, { method: 'POST',
    headers: { 'Content-Type': 'application/json', 'Expected-Target': 'https://staging.example/' }, body: '{}' });
  assert.equal(agent.status, 200);
  assert.equal(consentTarget, 'https://staging.example/');
  const beforeVoice = seen.length;
  assert.equal((await fetch(`${url}/api/voice/transcribe`, { method: 'POST', headers: { 'Content-Type': 'audio/wav' }, body: Buffer.alloc(44) })).status, 422);
  assert.equal((await fetch(`${url}/api/voice/transcribe`, { method: 'POST', headers: { 'Content-Type': 'audio/wav', 'X-Voice-Consent': 'true' }, body: Buffer.alloc(1000001) })).status, 413);
  assert.equal(seen.length, beforeVoice);
  assert.equal((await fetch(`${url}/api/voice/transcribe`, { method: 'POST', headers: { 'Content-Type': 'audio/wav', 'X-Voice-Consent': 'true' }, body: Buffer.alloc(44) })).status, 200);
  assert.equal(seen.at(-1).url, '/voice/transcribe');
  const beforeIdentity = seen.length;
  assert.equal((await fetch(`${url}/api/identity`, { headers: { Authorization: 'Bearer attacker' } })).status, 200);
  assert.deepEqual(seen.at(-1), { url: '/identity', authorization: 'Bearer test-only-operator-token-32-characters' });
  assert.equal((await fetch(`${url}/api/identity/private`)).status, 404);
  assert.equal((await fetch(`${url}/api/identity`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' })).status, 404);
  assert.equal((await fetch(`${url}/api/identity`, { headers: { Origin: 'https://foreign.invalid' } })).status, 403);
  assert.equal(seen.length, beforeIdentity + 1);
  assert.throws(() => fastapiGateway({ target: "https://outside.invalid", token: "secret" }), /loopback/);
});
