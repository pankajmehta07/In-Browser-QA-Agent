import { putRecord, listRecords } from "./database.js";
export async function loadQaImports() {
  return Object.fromEntries((await listRecords("qa_import")).map(item => [item.kind, item]));
}
export async function saveQaImport(imported) {
  await putRecord("qa_import", imported.kind, imported);
  return loadQaImports();
}
