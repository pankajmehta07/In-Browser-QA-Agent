import test from "node:test";
import assert from "node:assert/strict";
import crypto from "node:crypto";
import { withTeam, initializeDatabase, closeDatabase } from "../src/database.js";
import { saveTest, updateTest, listTests, deleteTest, listTestRevisions } from "../src/testStore.js";

test("PostgreSQL preserves revisions, concurrent writes, and team isolation", async () => {
  await initializeDatabase();
  const teamA = `test-${crypto.randomUUID()}`;
  const teamB = `test-${crypto.randomUUID()}`;
  try {
    await withTeam(teamA, async () => {
      const records = await Promise.all(Array.from({ length: 5 }, (_, i) => saveTest({ name: `Test ${i}`, instruction: "Click Login.", targetUrl: "https://example.com" })));
      assert.equal((await listTests()).length, 5);
      await updateTest(records[0].id, { name: "Changed", instruction: "Click Continue." });
      const revisions = await listTestRevisions(records[0].id);
      assert.equal(revisions.length, 2);
      assert.equal(revisions[0].instruction, "Click Continue.");
      await assert.rejects(updateTest(records[0].id, { name: "Stale" }, 1), /changed since/);
      await withTeam(teamB, async () => {
        assert.deepEqual(await listTests(), []);
        assert.equal(await updateTest(records[0].id, { name: "Intruder" }), null);
        assert.equal(await deleteTest(records[0].id), false);
      });
      await Promise.all(records.map(row => deleteTest(row.id)));
    });
  } finally {
    await closeDatabase();
  }
});
