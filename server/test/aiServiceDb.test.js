import test from "node:test";
import assert from "node:assert/strict";
import crypto from "node:crypto";
import { createAiService } from "../src/aiService.js";
import { closeDatabase, initializeDatabase, query, withTeam } from "../src/database.js";

test("a real AI response settles its PostgreSQL usage reservation", async () => {
  await initializeDatabase();
  const team = `test-${crypto.randomUUID()}`;
  try {
    await withTeam(team, async () => {
      const service = createAiService({
        config: { apiKey: "test", baseUrl: "https://example.com", dailyBudget: 10000, scanBudget: 10000 },
        fetchImpl: async () => new Response(JSON.stringify({
          choices: [{ finish_reason: "stop", message: { content: '{"ok":true}' } }],
          usage: { prompt_tokens: 12, completion_tokens: 3 },
        }), { status: 200 }),
      });
      const schema = { type: "object", properties: { ok: { type: "boolean" } }, required: ["ok"], additionalProperties: false };
      assert.deepEqual((await service.generate({ task: "connection", model: "test-model", input: { request: crypto.randomUUID() }, schema })).value, { ok: true });
      const usage = (await query("SELECT status,input_tokens,output_tokens,reserved_tokens FROM ai_usage WHERE team_id=$1", [team])).rows[0];
      assert.deepEqual(usage, { status: "completed", input_tokens: 12, output_tokens: 3, reserved_tokens: 15 });
    });
  } finally {
    await query("DELETE FROM ai_usage WHERE team_id=$1", [team]);
    await query("DELETE FROM ai_cache WHERE team_id=$1", [team]);
    await query("DELETE FROM teams WHERE id=$1", [team]);
    await closeDatabase();
  }
});
