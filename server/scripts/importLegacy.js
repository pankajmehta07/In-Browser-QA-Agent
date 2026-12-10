import fs from "node:fs/promises";
import { query, transaction, putRecord, teamId, closeDatabase } from "../src/database.js";
import { aggregateRunMetrics } from "../src/runStore.js";

async function read(name, fallback) {
  try { return JSON.parse(await fs.readFile(new URL(`../data/${name}`, import.meta.url), "utf8")); }
  catch (error) { if (error.code === "ENOENT") return fallback; throw new Error(`Cannot import ${name}: ${error.message}`); }
}
try {
  const tests = await read("tests.json", []), runs = await read("runs.json", []), approvals = await read("approvals.json", []);
  const metrics = await read("run-metrics.json", aggregateRunMetrics(runs)), imports = await read("qa-imports.json", {});
  for (const [name, value] of [["tests", tests], ["runs", runs], ["approvals", approvals]]) {
    if (!Array.isArray(value) || value.some(row => !row.id)) throw new Error(`Invalid ${name} file; no data imported.`);
  }
  const backup = new URL(`../data/legacy-backup-${Date.now()}/`, import.meta.url);
  await fs.mkdir(backup, { recursive: true });
  for (const file of ["tests.json", "runs.json", "approvals.json", "run-metrics.json", "qa-imports.json"]) {
    await fs.copyFile(new URL(`../data/${file}`, import.meta.url), new URL(file, backup)).catch(error => { if (error.code !== "ENOENT") throw error; });
  }
  await transaction(async client => {
    await client.query("SELECT pg_advisory_xact_lock(845925)");
    if ((await client.query("SELECT 1 FROM records WHERE team_id=$1 AND kind='migration' AND id='legacy'", [teamId()])).rowCount) return;
    for (const [kind, rows] of [["test", tests], ["run", runs], ["approval", approvals], ["qa_import", Object.values(imports)]]) {
      for (const source of rows) {
        const row = { ...source };
        if (kind === "run") row.metrics = aggregateRunMetrics([row]);
        if (kind === "test") row.revision = 1;
        const id = row.id || row.kind;
        const exists = (await client.query("SELECT 1 FROM records WHERE team_id=$1 AND kind=$2 AND id=$3", [teamId(), kind, id])).rowCount;
        if (!exists) await putRecord(kind, id, row, client);
        if (kind === "test") await client.query("INSERT INTO test_revisions(team_id,test_id,revision,data) VALUES($1,$2,1,$3) ON CONFLICT DO NOTHING", [teamId(), id, row]);
      }
    }
    const retained = aggregateRunMetrics(runs);
    await putRecord("legacy_metrics", "offset", Object.fromEntries(Object.keys(retained).map(key => [key, Math.max(0, (Number(metrics[key]) || 0) - retained[key])])), client);
    await putRecord("migration", "legacy", { completedAt: new Date().toISOString(), counts: { tests: tests.length, runs: runs.length, approvals: approvals.length } }, client);
  });
  console.log("Legacy import complete. Original files and backup preserved.");
} finally { await closeDatabase(); }
