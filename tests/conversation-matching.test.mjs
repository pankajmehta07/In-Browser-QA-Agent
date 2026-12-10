import test from "node:test";
import assert from "node:assert/strict";
import { matchingConversations } from "../apps/dashboard/src/conversationMatching.js";

test("matching goals reuse drafts without mixing websites, modes or authentication", () => {
  const old = { id: "old", goal: "Test the Projects Page", targetUrl: "http://localhost:5173/", draftCount: 11, useSavedSession: true, updatedAt: "2026-11-20" };
  const sessions = [old, { ...old, id: "new", updatedAt: "2026-11-21" },
    { ...old, id: "other-goal", goal: "Test Tasks Page" }, { ...old, id: "different-scope", goal: "Test only Project deletion" },
    { ...old, id: "other-url", targetUrl: "http://localhost:5173/tasks" },
    { ...old, id: "other-mode", agentVersion: 2 }, { ...old, id: "other-auth", useSavedSession: false },
    { ...old, id: "empty", draftCount: 0 }];
  assert.deepEqual(matchingConversations(sessions, "http://localhost:5173", " test Projects Page! ", "legacy", true).map(s => s.id), ["new", "old"]);
});
