import test from "node:test";
import assert from "node:assert/strict";
import crypto from "node:crypto";
import { startJobs, stopJobs, enqueueJob } from "../src/jobService.js";
import { closeDatabase, withTeam, getRecord, query } from "../src/database.js";

test("durable jobs retain errors and repeated request keys do not create duplicate jobs", async () => {
  const team = `job-test-${crypto.randomUUID()}`;
  await startJobs();
  try {
    await withTeam(team, async () => {
      const first = await enqueueJob("summary", { scanId: "missing" }, "unique");
      const second = await enqueueJob("summary", { scanId: "missing" }, "unique");
      assert.equal(first.id, second.id);
      let job;
      for (let i = 0; i < 40; i++) {
        job = await getRecord("job", first.id);
        if (job.status === "failed") break;
        await new Promise(resolve => setTimeout(resolve, 250));
      }
      assert.equal(job.status, "failed");
      assert.equal(job.errorMessage, "Scan not found.");
    });
  } finally {
    await stopJobs();
    await query("DELETE FROM records WHERE team_id=$1", [team]);
    await closeDatabase();
  }
});
