import crypto from "node:crypto";
import { conflict } from "./apiError.js";
import { transaction, teamId, ensureTeam, putRecord, listRecords, deleteRecord, query } from "./database.js";
export async function saveTest(test) {
  const saved = { ...test, id: crypto.randomUUID(), revision: 1, createdAt: new Date().toISOString(), updatedAt: new Date().toISOString() };
  return transaction(async client => {
    await putRecord("test", saved.id, saved, client);
    await client.query("INSERT INTO test_revisions(team_id,test_id,revision,data) VALUES($1,$2,1,$3)", [teamId(), saved.id, saved]);
    return saved;
  });
}
export async function updateTest(id, changes, expectedRevision) {
  return transaction(async client => {
    await ensureTeam(client);
    const row = (await client.query("SELECT data FROM records WHERE team_id=$1 AND kind='test' AND id=$2 FOR UPDATE", [teamId(), id])).rows[0];
    if (!row) return null;
    if (expectedRevision !== undefined && expectedRevision !== row.data.revision) {
      throw conflict("REVISION_CONFLICT", "This test changed since you opened it. Reload the latest revision before saving.");
    }
    const saved = { ...row.data, ...changes, id, createdAt: row.data.createdAt, updatedAt: new Date().toISOString(), revision: (row.data.revision || 1) + 1 };
    await putRecord("test", id, saved, client);
    await client.query("INSERT INTO test_revisions(team_id,test_id,revision,data) VALUES($1,$2,$3,$4)", [teamId(), id, saved.revision, saved]);
    return saved;
  });
}
export const listTests = () => listRecords("test");
export const deleteTest = id => deleteRecord("test", id);
export async function listTestRevisions(id) {
  return (await query("SELECT data FROM test_revisions WHERE team_id=$1 AND test_id=$2 ORDER BY revision DESC", [teamId(), id])).rows.map(row => row.data);
}
