import { AsyncLocalStorage } from "node:async_hooks";
import fs from "node:fs/promises";
import pg from "pg";
import { databaseUrl, defaultTeam } from "./config.js";
const context = new AsyncLocalStorage();
let pool;
let initialized;
export const teamId = () => context.getStore()?.teamId || defaultTeam;
export const withTeam = (id, callback) => context.run({ teamId: id }, callback);
export const getPool = () => pool ||= new pg.Pool({ connectionString: databaseUrl, max: 8, idleTimeoutMillis: 1000 });
export async function initializeDatabase() {
  initialized ||= (async () => {
    const client = await getPool().connect();
    try {
      await client.query("SELECT pg_advisory_lock(845923)");
      await client.query(await fs.readFile(new URL("../migrations/001_initial.sql", import.meta.url), "utf8"));
      await client.query("INSERT INTO teams(id,name) VALUES($1,$2) ON CONFLICT DO NOTHING", [defaultTeam, "BrowserQA"]);
    } finally {
      await client.query("SELECT pg_advisory_unlock(845923)");
      client.release();
    }
  })();
  return initialized;
}
export async function query(sql, values = []) {
  await initializeDatabase();
  return getPool().query(sql, values);
}
export async function transaction(callback) {
  await initializeDatabase();
  const client = await getPool().connect();
  try {
    await client.query("BEGIN");
    const value = await callback(client);
    await client.query("COMMIT");
    return value;
  } catch (error) {
    await client.query("ROLLBACK");
    throw error;
  } finally { client.release(); }
}
export async function ensureTeam(client = getPool()) {
  await client.query("INSERT INTO teams(id,name) VALUES($1,$1) ON CONFLICT DO NOTHING", [teamId()]);
}
export async function putRecord(kind, id, data, client) {
  if (!client) return transaction(connection => putRecord(kind, id, data, connection));
  await ensureTeam(client);
  await client.query(`INSERT INTO records(team_id,kind,id,status,site_url,data,created_at)
    VALUES($1,$2,$3,$4,$5,$6,COALESCE($7::timestamptz,now()))
    ON CONFLICT(team_id,kind,id) DO UPDATE SET data=EXCLUDED.data,status=EXCLUDED.status,site_url=EXCLUDED.site_url,updated_at=now()`,
  [teamId(), kind, id, data.status || null, data.targetUrl || null, data, data.createdAt || data.savedAt || null]);
  return data;
}
export async function listRecords(kind, limit = 1000) {
  return (await query("SELECT data FROM records WHERE team_id=$1 AND kind=$2 ORDER BY created_at DESC,id LIMIT $3", [teamId(), kind, limit])).rows.map(row => row.data);
}
export async function getRecord(kind, id) {
  return (await query("SELECT data FROM records WHERE team_id=$1 AND kind=$2 AND id=$3", [teamId(), kind, id])).rows[0]?.data || null;
}
export async function deleteRecord(kind, id) {
  return Boolean((await query("DELETE FROM records WHERE team_id=$1 AND kind=$2 AND id=$3", [teamId(), kind, id])).rowCount);
}
export async function closeDatabase() {
  if (pool) await pool.end();
  pool = null; initialized = null;
}
