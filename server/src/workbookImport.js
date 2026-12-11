import readExcelFile from "read-excel-file/node";
import { badRequest } from "./apiError.js";

const text = (value) => value == null ? "" : String(value).trim();

export async function parseQaWorkbook(buffer, kind, fileName) {
  if (!["test-cases", "defects"].includes(kind)) {
    throw badRequest("INVALID_IMPORT_KIND", "Choose test-cases or defects.");
  }
  if (!Buffer.isBuffer(buffer) || !buffer.length) {
    throw badRequest("EMPTY_WORKBOOK", "Choose a non-empty .xlsx workbook.");
  }

  let sheets;
  try {
    sheets = await readExcelFile(buffer);
  } catch {
    throw badRequest("INVALID_WORKBOOK", "The file could not be read as an .xlsx workbook.");
  }

  const records = kind === "test-cases"
    ? parseTestCases(sheets)
    : parseDefects(sheets);
  if (!records.length) {
    throw badRequest(
      "UNRECOGNIZED_WORKBOOK",
      kind === "test-cases"
        ? "No sheets with a Test Case ID and Scenario Description column were found."
        : "No Findings sheet with Severity and Finding columns was found.",
    );
  }
  return { kind, fileName: text(fileName).slice(0, 160), importedAt: new Date().toISOString(), records };
}

function headerIndex(row, name) {
  return row.findIndex((cell) => text(cell).toLowerCase() === name.toLowerCase());
}

export function parseTestCases(sheets) {
  const records = [];
  for (const sheet of sheets) {
    const headerRow = sheet.data.findIndex((row) =>
      headerIndex(row, "Test Case ID") >= 0 && headerIndex(row, "Scenario Description") >= 0,
    );
    if (headerRow < 0) continue;
    const header = sheet.data[headerRow];
    const column = (name) => headerIndex(header, name);
    for (const row of sheet.data.slice(headerRow + 1)) {
      const caseId = text(row[column("Test Case ID")]);
      const title = text(row[column("Scenario Description")]);
      if (!caseId || !title) continue;
      records.push({
        id: caseId,
        module: sheet.sheet.trim(),
        title,
        precondition: text(row[column("Pre Condition")]),
        steps: text(row[column("Steps to Execute")]),
        expected: text(row[column("Expected Result")]),
        actual: text(row[column("Actual Result")]),
        status: text(row[column("Status")]),
        comments: text(row[column("Misc (Comments)")]),
      });
    }
  }
  return records.slice(0, 5000);
}

export function parseDefects(sheets) {
  const records = [];
  for (const sheet of sheets) {
    const headerRow = sheet.data.findIndex((row) =>
      headerIndex(row, "Severity") >= 0 && headerIndex(row, "Finding") >= 0,
    );
    if (headerRow < 0) continue;
    const header = sheet.data[headerRow];
    const column = (name) => headerIndex(header, name);
    for (const row of sheet.data.slice(headerRow + 1)) {
      const title = text(row[column("Finding")]);
      if (!title) continue;
      records.push({
        id: text(row[column("ID")]) || String(records.length + 1),
        severity: text(row[column("Severity")]),
        title,
        where: text(row[column("Where")]),
        observed: text(row[column("What happens")]),
        expected: text(row[column("Expected")]),
        status: text(row[column("Status")]),
      });
    }
  }
  return records.slice(0, 5000);
}
