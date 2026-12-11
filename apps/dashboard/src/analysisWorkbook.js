import ExcelJS from "exceljs";

const headerFill = { type: "pattern", pattern: "solid", fgColor: { argb: "FF173B2B" } };
const headerFont = { bold: true, color: { argb: "FFFFFFFF" } };
const rowFill = { type: "pattern", pattern: "solid", fgColor: { argb: "FFF3F8F5" } };
const severityColors = {
  Critical: { fill: "FFFBE4E4", text: "FF9E3030" },
  Major: { fill: "FFFFF0D8", text: "FF875B12" },
  Minor: { fill: "FFE8F1FA", text: "FF285F86" },
};

function addTable(workbook, name, columns, rows, severityColumn) {
  const sheet = workbook.addWorksheet(name, {
    views: [{ state: "frozen", ySplit: 1, showGridLines: false }],
  });
  sheet.columns = columns;
  sheet.autoFilter = { from: "A1", to: sheet.getCell(1, columns.length).address };
  sheet.getRow(1).height = 28;
  sheet.getRow(1).eachCell((cell) => {
    cell.fill = headerFill;
    cell.font = headerFont;
    cell.alignment = { vertical: "middle", wrapText: true };
  });

  rows.forEach((record, index) => {
    const row = sheet.addRow(record);
    row.height = name === "Test Cases" ? 90 : name === "Findings" ? 76 : 28;
    row.eachCell((cell) => {
      cell.alignment = { vertical: "top", wrapText: true };
      if (index % 2 === 1) cell.fill = rowFill;
    });
    if (severityColumn) {
      const cell = row.getCell(severityColumn);
      const colors = severityColors[cell.value];
      if (colors) {
        cell.fill = { type: "pattern", pattern: "solid", fgColor: { argb: colors.fill } };
        cell.font = { bold: true, color: { argb: colors.text } };
      }
    }
  });

  return sheet;
}

export function createAnalysisWorkbook(analysis) {
  const workbook = new ExcelJS.Workbook();
  workbook.creator = "BrowserQA";
  workbook.title = "Website Analysis";
  const issues = analysis.issues ?? [];
  const pages = analysis.pages ?? [];
  const summary = analysis.summary ?? {};

  const overview = workbook.addWorksheet("Overview", {
    views: [{ showGridLines: false }],
  });
  overview.columns = [{ width: 23 }, { width: 75 }];
  overview.mergeCells("A1:B1");
  overview.getCell("A1").value = "Website Analysis Report";
  overview.getCell("A1").fill = headerFill;
  overview.getCell("A1").font = { bold: true, size: 16, color: { argb: "FFFFFFFF" } };
  overview.getCell("A1").alignment = { vertical: "middle" };
  overview.getRow(1).height = 36;
  for (const [label, value] of [
    ["Target website", analysis.targetUrl],
    ["Scan ID", analysis.scan?.id ?? ""],
    ["Device", analysis.scan?.config?.deviceProfile ?? ""],
    ["Network", analysis.scan?.config?.networkProfile ?? ""],
    ["Mode", analysis.scan?.config?.mode ?? "passive"],
    ["Started", analysis.startedAt],
    ["Finished", analysis.finishedAt],
    ["Pages checked", summary.pages ?? pages.length],
    ["Critical issues", summary.critical ?? 0],
    ["Major issues", summary.major ?? 0],
    ["Minor issues", summary.minor ?? 0],
    ["Runnable suites", summary.suites ?? analysis.suites?.length ?? 0],
  ]) {
    const row = overview.addRow([label, value]);
    row.height = 25;
    row.getCell(1).font = { bold: true, color: { argb: "FF285A40" } };
    row.getCell(2).alignment = { wrapText: true, vertical: "middle" };
  }
  overview.addRow([]);
  const notesHeading = overview.addRow(["Coverage notes"]);
  notesHeading.getCell(1).font = { bold: true, color: { argb: "FF285A40" } };
  for (const note of analysis.limitations ?? []) {
    const row = overview.addRow(["", note]);
    row.height = 42;
    row.getCell(2).alignment = { wrapText: true, vertical: "top" };
  }

  addTable(workbook, "Findings", [
    { header: "Priority", key: "priority", width: 12 },
    { header: "Severity", key: "severity", width: 13 },
    { header: "Category", key: "category", width: 24 },
    { header: "Check", key: "toolId", width: 28 },
    { header: "Device", key: "device", width: 24 },
    { header: "Network", key: "network", width: 20 },
    { header: "Rule", key: "rule", width: 24 },
    { header: "Finding", key: "title", width: 38 },
    { header: "Page", key: "url", width: 48 },
    { header: "Location", key: "location", width: 25 },
    { header: "Observed", key: "observed", width: 48 },
    { header: "Evidence", key: "evidence", width: 48 },
    { header: "Recommended fix", key: "recommendation", width: 58 },
    { header: "Probable root cause", key: "rootCause", width: 58 },
    { header: "Expected result", key: "expected", width: 48 },
    { header: "Regression suite", key: "suite", width: 38 },
  ], issues.map((issue, index) => ({
    priority: index + 1,
    severity: issue.severity,
    category: issue.categoryLabel ?? issue.category ?? "",
    toolId: issue.toolId ?? "",
    device: issue.deviceProfile ?? analysis.scan?.config?.deviceProfile ?? "",
    network: issue.networkProfile ?? analysis.scan?.config?.networkProfile ?? "",
    rule: issue.rule,
    title: issue.title,
    url: issue.url,
    location: issue.location,
    observed: issue.observed,
    evidence: issue.evidence,
    recommendation: issue.recommendation,
    rootCause: issue.rootCause?.assessment ?? "",
    expected: issue.expected,
    suite: issue.suite?.cases?.length ? issue.suite.name : "Manual scenario needed",
  })), 2);

  addTable(workbook, "Test Cases", [
    { header: "Finding priority", key: "priority", width: 18 },
    { header: "Severity", key: "severity", width: 13 },
    { header: "Regression suite", key: "suite", width: 38 },
    { header: "Test case", key: "name", width: 38 },
    { header: "Page", key: "url", width: 48 },
    { header: "Steps", key: "steps", width: 80 },
    { header: "Expected result", key: "expected", width: 58 },
  ], issues.flatMap((issue, index) => (issue.suite?.cases ?? []).map((testCase) => ({
    priority: index + 1,
    severity: issue.severity,
    suite: issue.suite.name,
    name: testCase.name,
    url: issue.url,
    steps: (testCase.steps ?? []).map((step, stepIndex) => `${stepIndex + 1}. ${step}`).join("\n"),
    expected: testCase.expected,
  }))), 2);

  addTable(workbook, "Pages", [
    { header: "Page URL", key: "url", width: 72 },
    { header: "HTTP status", key: "status", width: 18 },
    { header: "Title", key: "title", width: 48 },
  ], pages.map((page) => ({
    url: page.url,
    status: page.status ?? "",
    title: page.title,
  })));

  addTable(workbook, "Tools", [
    { header: "Check", key: "label", width: 30 },
    { header: "Status", key: "status", width: 15 },
    { header: "Pages checked", key: "pagesChecked", width: 18 },
    { header: "Findings", key: "findings", width: 15 },
    { header: "Coverage note", key: "skippedReason", width: 60 },
    { header: "Actions attempted", key: "actionsLog", width: 60 },
  ], (analysis.toolResults ?? []).map((tool) => ({
    label: tool.label,
    status: tool.status,
    pagesChecked: tool.pagesChecked,
    findings: tool.findings?.length ?? 0,
    skippedReason: tool.skippedReason ?? tool.coverageNote ?? "",
    actionsLog: (tool.actionsLog ?? []).map((action) => `${action.action}: ${action.target}`).join("\n"),
  })));

  if (analysis.conclusion) {
    const conclusion = analysis.conclusion;
    addTable(workbook, "Conclusion", [
      { header: "Finding ID", key: "findingId", width: 35 },
      { header: "Impact", key: "impact", width: 45 },
      { header: "Possible cause (hypothesis)", key: "likelyCause", width: 55 },
      { header: "Suggested solution", key: "solution", width: 55 },
    ], conclusion.priorities || []);
    if (conclusion.concerns?.length) addTable(workbook, "AI Concerns", [
      { header: "Status (not a confirmed bug)", key: "status", width: 26 },
      { header: "Concern", key: "title", width: 45 },
      { header: "Possible impact", key: "impact", width: 55 },
      { header: "Next verification", key: "verification", width: 65 },
      { header: "Observed evidence", key: "evidenceText", width: 70 },
    ], conclusion.concerns.map(concern => ({ ...concern, status: "needs_verification",
      evidenceText: (concern.evidence || []).map(item => `${item.id}: ${item.url} ${JSON.stringify(item.details)}`).join("\n") })));
    overview.addRow(["Conclusion source", conclusion.source === "llm" ? "AI interpretation, not a test result" : "Deterministic checks"]);
    const row = overview.addRow(["Conclusion", conclusion.overview]);
    row.height = 80;
    row.getCell(2).alignment = { wrapText: true, vertical: "top" };
    overview.addRow(["Scope coverage", analysis.coverage?.status || "See coverage notes"]);
  }
  return workbook;
}
