import assert from "node:assert/strict";
import test from "node:test";
import { PNG } from "pngjs";
import { comparePngBuffers, resetVisualBaseline } from "../src/visualRegression.js";

function image(width, height, color) {
  const png = new PNG({ width, height });
  for (let offset = 0; offset < png.data.length; offset += 4) {
    png.data.set(color, offset);
  }
  return PNG.sync.write(png);
}

test("visual comparison matches identical screenshots", () => {
  const baseline = image(10, 10, [255, 255, 255, 255]);
  const result = comparePngBuffers(baseline, baseline);
  assert.equal(result.status, "matched");
  assert.equal(result.changedPixels, 0);
  assert.equal(result.changedPercent, 0);
  assert.ok(result.diffBuffer);
});

test("visual comparison flags meaningful changes", () => {
  const result = comparePngBuffers(
    image(10, 10, [255, 255, 255, 255]),
    image(10, 10, [0, 0, 0, 255]),
  );
  assert.equal(result.status, "changed");
  assert.equal(result.changedPercent, 100);
});

test("visual comparison rejects different viewport dimensions", () => {
  const result = comparePngBuffers(
    image(10, 10, [255, 255, 255, 255]),
    image(11, 10, [255, 255, 255, 255]),
  );
  assert.equal(result.status, "incompatible");
});

test("visual baseline key requires a saved test UUID", async () => {
  await assert.rejects(() => resetVisualBaseline("../outside"), /Invalid visual baseline key/);
});
