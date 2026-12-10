import http from "node:http";

// Private local-development gateway, not a production authentication boundary.
export function fastapiGateway({ target, token = "" }) {
  const upstream = new URL(target);
  if (upstream.protocol !== "http:" || !["127.0.0.1", "localhost", "[::1]"].includes(upstream.hostname)
      || upstream.username || upstream.password || upstream.pathname !== "/" || upstream.search || upstream.hash) {
    throw new Error("FastAPI gateway requires a fixed HTTP loopback origin.");
  }
  if (token && (token.length < 32 || /[\r\n]/.test(token))) throw new Error("Invalid private operator token configuration.");
  return { name: "local-fastapi-gateway", configureServer(server) {
    server.middlewares.use((request, response, next) => {
      if (!request.url?.startsWith("/api/")) return next();
      const fail = (status, errorMessage) => {
        response.writeHead(status, { "Content-Type": "application/json", "Cache-Control": "no-store" });
        response.end(JSON.stringify({ errorMessage }));
      };
      let host;
      try { host = new URL(`http://${request.headers.host}`); } catch { return fail(403, "Local gateway only."); }
      if (!["127.0.0.1", "::1", "::ffff:127.0.0.1"].includes(request.socket.remoteAddress)
          || !["127.0.0.1", "localhost", "[::1]"].includes(host.hostname)
          || (request.headers.origin && request.headers.origin !== host.origin)
          || (request.headers["sec-fetch-site"] && !["same-origin", "none"].includes(request.headers["sec-fetch-site"]))) return fail(403, "Local same-origin requests only.");
      const path = request.url.slice(4);
      const identityRead = request.method === 'GET' && path.split('?')[0] === '/identity';
      if ((!identityRead && !/^\/(compat\/(health|tests|runs|metrics|approvals)|jobs|schedules|artifacts|imports|site-analysis|page-agent|voice\/(configuration|transcribe)|sessions\/status)(\/|\?|$)/.test(path))
          || /%|\\|\.\./.test(path.split("?")[0])) return fail(404, "Unknown workspace endpoint.");
      if (!["GET", "POST", "PUT", "DELETE"].includes(request.method)) return fail(405, "Unsupported workspace method.");
      const voiceUpload = path === '/voice/transcribe' && request.method === 'POST';
      if (voiceUpload) {
        const length = request.headers['content-length'] || '';
        if (request.headers['x-voice-consent'] !== 'true') return fail(422, 'Audio transmission consent is required.');
        if (!/^audio\/wav(?:;|$)/i.test(request.headers['content-type'] || '')) return fail(415, 'PCM WAV audio only.');
        if (!/^\d+$/.test(length) || Number(length) < 44 || Number(length) > 1000000) return fail(413, 'Audio must be under 1 MB.');
      } else if (["POST", "PUT"].includes(request.method) && !/^application\/json(?:;|$)/i.test(request.headers["content-type"] || "")) return fail(415, "JSON requests only.");
      const headers = { "content-type": request.headers["content-type"] || "application/json" };
      if (request.headers["idempotency-key"]) headers["Idempotency-Key"] = request.headers["idempotency-key"];
      if (request.headers['expected-target']) headers['Expected-Target'] = request.headers['expected-target'];
      if (voiceUpload) { headers['Content-Length'] = request.headers['content-length']; headers['X-Voice-Consent'] = 'true'; }
      if (token) headers.Authorization = `Bearer ${token}`;
      const proxy = http.request(new URL(path, upstream), { method: request.method, headers }, remote => {
        // Forward the API contract, never backend cookies, redirects or CORS headers.
        if (remote.statusCode >= 300 && remote.statusCode < 400) { remote.resume(); return fail(502, "Backend redirects are not supported."); }
        const outputHeaders = { "Content-Type": remote.headers["content-type"] || "application/octet-stream",
          "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" };
        if (/^attachment; filename="site-analysis-[a-f0-9-]{36}\.xlsx"$/i.test(remote.headers["content-disposition"] || "")) outputHeaders["Content-Disposition"] = remote.headers["content-disposition"];
        if (/^attachment; filename="run-[a-f0-9-]{36}\.zip"$/i.test(remote.headers['content-disposition'] || '')) outputHeaders['Content-Disposition'] = remote.headers['content-disposition'];
        response.writeHead(remote.statusCode, outputHeaders);
        remote.pipe(response);
      });
      proxy.setTimeout(voiceUpload ? 45000 : 15000, () => proxy.destroy());
      proxy.on("error", () => { if (!response.headersSent) fail(502, "FastAPI is unavailable. Check the private backend and job status before retrying writes."); else response.destroy(); });
      request.on("aborted", () => proxy.destroy());
      request.pipe(proxy);
    });
  } };
}
