import { createHash } from "node:crypto";
import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { normalizeTargetUrl } from "./targetUrl.js";
import { readSecret, storeSecret } from "./secretStore.js";

const currentDirectory = path.dirname(fileURLToPath(import.meta.url));
export const DEFAULT_AUTH_ROOT = path.join(currentDirectory, "..", "data", "auth");
const browserChannels = new Set(["chrome", "chromium"]);

export function authProfilePaths(targetUrl, root = DEFAULT_AUTH_ROOT) {
  const origin = new URL(normalizeTargetUrl(targetUrl)).origin;
  const id = createHash("sha256").update(origin).digest("hex").slice(0, 24);

  return {
    origin,
    directory: path.join(root, id),
    markerPath: path.join(root, `${id}.ready.json`),
    cookiesPath: path.join(root, id, "session-cookies.json"),
  };
}

export async function getReadyAuthProfile(targetUrl, root = DEFAULT_AUTH_ROOT) {
  const paths = authProfilePaths(targetUrl, root);
  if (root === DEFAULT_AUTH_ROOT) {
    const saved = await readSecret(`session:${paths.origin}`);
    if (saved) return { ...paths, encrypted: true, channel: "chromium", storageState: saved };
  }

  try {
    const marker = JSON.parse(await fs.readFile(paths.markerPath, "utf8"));
    const directory = await fs.stat(paths.directory);
    if (marker.origin !== paths.origin || !browserChannels.has(marker.channel) || !directory.isDirectory()) {
      return null;
    }
    return { ...paths, channel: marker.channel };
  } catch (error) {
    if (error.code === "ENOENT" || error instanceof SyntaxError) return null;
    throw error;
  }
}

export async function markAuthProfileReady(targetUrl, channel, root = DEFAULT_AUTH_ROOT) {
  if (!browserChannels.has(channel)) throw new Error("Unsupported browser channel.");

  const paths = authProfilePaths(targetUrl, root);
  await fs.mkdir(root, { recursive: true });
  await fs.writeFile(
    paths.markerPath,
    JSON.stringify({ origin: paths.origin, channel, createdAt: new Date().toISOString() }, null, 2),
    { mode: 0o600 },
  );
  return paths;
}

export async function saveAuthCookies(context, targetUrl, root = DEFAULT_AUTH_ROOT) {
  if (root === DEFAULT_AUTH_ROOT) {
    const origin = new URL(normalizeTargetUrl(targetUrl)).origin;
    await storeSecret(`session:${origin}`, await context.storageState());
    return;
  }
  const { cookiesPath } = authProfilePaths(targetUrl, root);
  await fs.writeFile(cookiesPath, JSON.stringify(await context.cookies()), { mode: 0o600 });
}

export async function restoreAuthCookies(context, targetUrl, root = DEFAULT_AUTH_ROOT) {
  if (root === DEFAULT_AUTH_ROOT) {
    const origin = new URL(normalizeTargetUrl(targetUrl)).origin;
    const state = await readSecret(`session:${origin}`);
    if (state) {
      await context.addCookies(state.cookies || []);
      await context.addInitScript(origins => {
        const state = origins.find(item => item.origin === location.origin);
        for (const entry of state?.localStorage || []) localStorage.setItem(entry.name, entry.value);
      }, state.origins || []);
      return;
    }
  }
  const { cookiesPath } = authProfilePaths(targetUrl, root);
  try {
    const cookies = JSON.parse(await fs.readFile(cookiesPath, "utf8"));
    if (!Array.isArray(cookies)) throw new Error("Saved session cookies are invalid.");
    const now = Date.now() / 1000;
    const validCookies = cookies.filter((cookie) => cookie.expires === -1 || cookie.expires > now);
    if (validCookies.length) await context.addCookies(validCookies);
  } catch (error) {
    if (error.code !== "ENOENT") throw error;
  }
}
