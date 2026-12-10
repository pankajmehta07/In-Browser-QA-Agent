import dns from "node:dns/promises";
import net from "node:net";
import { hosted } from "./config.js";
import { normalizeTargetUrl } from "./targetUrl.js";

export function isPrivateAddress(address) {
  const value = address.toLowerCase();
  if (value.includes(":")) return value === "::" || value === "::1" || value.startsWith("fc") || value.startsWith("fd") || value.startsWith("fe80:") || (value.startsWith("::ffff:") && isPrivateAddress(value.slice(7)));
  const parts = value.split(".").map(Number);
  return parts[0] === 0 || parts[0] === 10 || parts[0] === 127 || parts[0] >= 224 ||
    (parts[0] === 169 && parts[1] === 254) || (parts[0] === 172 && parts[1] >= 16 && parts[1] <= 31) ||
    (parts[0] === 192 && parts[1] === 168) || (parts[0] === 100 && parts[1] >= 64 && parts[1] <= 127);
}
export async function assertTargetAllowed(value) {
  const url = new URL(normalizeTargetUrl(value));
  if (!hosted) return url.toString();
  const approved = (process.env.ALLOWED_TARGET_ORIGINS || "").split(",").map(item => item.trim());
  if (!approved.includes(url.origin)) throw new Error("This website is not in the team's allowed target origins.");
  await assertPublicDestination(url);
  return url.toString();
}
async function assertPublicDestination(url) {
  const hostname = url.hostname.replace(/^\[|\]$/g, "");
  const addresses = net.isIP(hostname) ? [{ address: hostname }] : await dns.lookup(hostname, { all: true });
  if (!addresses.length || addresses.some(item => isPrivateAddress(item.address))) throw new Error("Private network destinations are blocked in hosted mode.");
}
export async function protectContext(context, targetUrl, { readOnly = false } = {}) {
  const origin = new URL(targetUrl).origin;
  await context.route("**/*", async route => {
    const request = route.request();
    try {
      const url = new URL(request.url());
      if (!["http:", "https:"].includes(url.protocol)) return route.abort();
      if (readOnly && !["GET", "HEAD", "OPTIONS"].includes(request.method())) return route.abort();
      if (hosted) await assertPublicDestination(url);
      if (request.isNavigationRequest() && url.origin !== origin) return route.abort();
      await route.continue();
    } catch { await route.abort(); }
  });
}
