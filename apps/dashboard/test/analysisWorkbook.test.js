import assert from "node:assert/strict";
import test from "node:test";
import ExcelJS from "exceljs";
import { createAnalysisWorkbook } from "../src/analysisWorkbook.js";

const sample = {
  targetUrl: "https://example.com/",
  startedAt: "2026-10-16T10:00:00.000Z",
  finishedAt: "2026-10-16T10:01:00.000Z",
  pages: [{ url: "https://example.com/", status: 200, title: "Example" }],
  issues: [{
    id: "finding-1",
    severity: "Critical",
    category: "accessibility",
    categoryLabel: "Accessibility",
    toolId: "accessibility_audit",
    rule: "missing_name",
    title: "Button has no accessible name",
    url: "https://example.com/",
    location: "/",
    observed: "One unnamed button",
    evidence: "button#save",
    recommendation: "Give the button an accessible name.",
    rootCause: { assessment: "Possible cause: missing label." },
    expected: "The button has a descriptive name.",
    suite: {
      name: "Button accessibility regression",
      cases: [
        { name: "Confirm the fix", steps: ["Open the page", "Inspect the button"], expected: "The button is named." },
        { name: "Check nearby controls", steps: ["Inspect adjacent controls"], expected: "All controls are named." },
      ],
    },
  }],
  limitations: ["This scan does not submit forms."],
  scan: { id: "scan-1", config: { deviceProfile: "desktop_1280x800", networkProfile: "unthrottled", mode: "passive" } },
  toolResults: [{ label: "Accessibility", status: "failed", pagesChecked: 1, findings: ["finding-1"], skippedReason: null }],
  summary: { pages: 1, critical: 1, major: 0, minor: 0, suites: 1 },
};

test("AI concerns export separately as hypotheses, not measured findings", () => {
  const report = { ...sample, conclusion: { source: "llm", overview: "Review search", priorities: [],
    concerns: [{ title: "Search outcome", impact: "Not tested", verification: "Search a known item", status: "needs_verification",
      evidence: [{ id: "form", url: "https://example.com/", kind: "form", details: { name: "Search" } }] }] } };
  const workbook = createAnalysisWorkbook(report);
  assert.equal(workbook.getWorksheet("AI Concerns").getCell("A2").value, "needs_verification");
  assert.equal(workbook.getWorksheet("Findings").rowCount, 2);
});

test("analysis export preserves findings, test cases, pages, and coverage notes", async () => {
  const bytes = await createAnalysisWorkbook(sample).xlsx.writeBuffer();
  const workbook = new ExcelJS.Workbook();
  await workbook.xlsx.load(bytes);

  assert.deepEqual(workbook.worksheets.map((sheet) => sheet.name), [
    "Overview", "Findings", "Test Cases", "Pages", "Tools",
  ]);
  assert.equal(workbook.getWorksheet("Overview").getCell("B2").value, sample.targetUrl);
  assert.equal(workbook.getWorksheet("Overview").getCell("B16").value, sample.limitations[0]);
  assert.equal(workbook.getWorksheet("Findings").getCell("B2").value, "Critical");
  assert.equal(workbook.getWorksheet("Findings").getCell("C2").value, "Accessibility");
  assert.equal(workbook.getWorksheet("Findings").getCell("E2").value, sample.scan.config.deviceProfile);
  assert.equal(workbook.getWorksheet("Findings").getCell("M2").value, sample.issues[0].recommendation);
  assert.equal(workbook.getWorksheet("Findings").getCell("N2").value, sample.issues[0].rootCause.assessment);
  assert.equal(workbook.getWorksheet("Test Cases").rowCount, 3);
  assert.equal(workbook.getWorksheet("Test Cases").getCell("F2").value, "1. Open the page\n2. Inspect the button");
  assert.equal(workbook.getWorksheet("Pages").getCell("B2").value, 200);
  assert.equal(workbook.getWorksheet("Tools").getCell("B2").value, "failed");
});

test("analysis export remains valid with no findings", async () => {
  const workbook = new ExcelJS.Workbook();
  await workbook.xlsx.load(await createAnalysisWorkbook({
    ...sample,
    issues: [],
    summary: { ...sample.summary, critical: 0, suites: 0 },
  }).xlsx.writeBuffer());

  assert.equal(workbook.getWorksheet("Findings").rowCount, 1);
  assert.equal(workbook.getWorksheet("Test Cases").rowCount, 1);
  assert.equal(workbook.getWorksheet("Pages").rowCount, 2);
});

test("analysis export distinguishes AI conclusions from measured findings", () => {
  const workbook = createAnalysisWorkbook({ ...sample, conclusion: { source: "llm", overview: "A label needs attention.", priorities: [{ findingId: "finding-1", impact: "Unnamed control", likelyCause: "Missing label", solution: "Add a label" }], limitations: ["One page"] } });
  assert.equal(workbook.getWorksheet("Conclusion").getCell("A2").value, "finding-1");
});
