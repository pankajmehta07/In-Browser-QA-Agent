import crypto from "node:crypto";
import { putRecord, listRecords } from "./database.js";
export async function saveApproval(approval) {
  const record = { ...approval, id: crypto.randomUUID(), savedAt: new Date().toISOString() };
  return putRecord("approval", record.id, record);
}
export const listApprovals = () => listRecords("approval");
export async function findApprovedMapping(oldTarget) {
  return (await listApprovals()).find(item => item.decision === "approved" && String(item.oldTarget || "").trim().toLowerCase() === String(oldTarget || "").trim().toLowerCase());
}
