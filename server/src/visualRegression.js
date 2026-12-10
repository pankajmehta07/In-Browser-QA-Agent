import fs from "node:fs/promises";
import crypto from "node:crypto";
import path from "node:path";
import { fileURLToPath } from "node:url";
import pixelmatch from "pixelmatch";
import { PNG } from "pngjs";

const dataDirectory = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "data");
const visualDirectory = path.join(dataDirectory, "visual");
const allowedId = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function comparePngBuffers(baselineBuffer, currentBuffer) {
  const baseline = PNG.sync.read(baselineBuffer);
  const current = PNG.sync.read(currentBuffer);
  if (baseline.width !== current.width || baseline.height !== current.height) {
    return { status: "incompatible", changedPixels: null, changedPercent: null, diffBuffer: null };
  }
  const diff = new PNG({ width: baseline.width, height: baseline.height });
  const changedPixels = pixelmatch(baseline.data, current.data, diff.data, baseline.width, baseline.height, {
    threshold: 0.1,
    includeAA: false,
  });
  const rawPercent = (changedPixels / (baseline.width * baseline.height)) * 100;
  const changedPercent = Math.round(rawPercent * 100) / 100;
  return {
    status: rawPercent > 0.5 ? "changed" : "matched",
    changedPixels,
    changedPercent,
    diffBuffer: PNG.sync.write(diff),
  };
}

export async function checkVisualRegression(page, { testId, targetUrl, variant = "original" }) {
  if (!allowedId.test(testId)) throw new Error("A saved test ID is required for visual comparison.");
  await fs.mkdir(visualDirectory, { recursive: true });
  const key = `${testId}-${variant}`;
  const baselinePath = path.join(visualDirectory, `${key}-baseline.png`);
  const metadataPath = path.join(visualDirectory, `${key}.json`);
  const currentName = `${key}-${crypto.randomUUID()}-current.png`;
  const currentPath = path.join(visualDirectory, currentName);
  const currentBuffer = await page.screenshot({ animations: "disabled", caret: "hide" });
  await fs.writeFile(currentPath, currentBuffer);
  const currentUrl = `/visual/${currentName}`;
  const baselineUrl = `/visual/${key}-baseline.png`;

  let metadata;
  try {
    metadata = JSON.parse(await fs.readFile(metadataPath, "utf8"));
  } catch (error) {
    if (error.code !== "ENOENT") throw error;
  }
  if (!metadata) {
    await fs.writeFile(baselinePath, currentBuffer);
    await fs.writeFile(metadataPath, JSON.stringify({ targetUrl, variant, createdAt: new Date().toISOString() }));
    return { status: "baseline_created", baselineUrl, currentUrl, changedPercent: 0 };
  }
  if (metadata.targetUrl !== targetUrl) {
    return { status: "incompatible", reason: "The saved test URL changed. Create a new visual baseline.", baselineUrl, currentUrl };
  }
  const comparison = comparePngBuffers(await fs.readFile(baselinePath), currentBuffer);
  if (comparison.status === "incompatible") {
    return { status: "incompatible", reason: "The screenshot dimensions changed.", baselineUrl, currentUrl };
  }
  const diffName = `${key}-${crypto.randomUUID()}-diff.png`;
  await fs.writeFile(path.join(visualDirectory, diffName), comparison.diffBuffer);
  return { status: comparison.status, changedPixels: comparison.changedPixels, changedPercent: comparison.changedPercent, baselineUrl, currentUrl, diffUrl: `/visual/${diffName}` };
}

export async function resetVisualBaseline(testId, variant = "original") {
  if (!allowedId.test(testId) || !["original", "changed", "flaky"].includes(variant)) throw new Error("Invalid visual baseline key.");
  const key = `${testId}-${variant}`;
  await Promise.all([`${key}-baseline.png`, `${key}.json`].map((name) => fs.rm(path.join(visualDirectory, name), { force: true })));
}
