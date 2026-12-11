import express from "express";
import multer from "multer";
import { ai, aiConfig, aiUsage, transcribeAudio } from "./aiService.js";
import { enqueueJob, cancelJob, getJob } from "./jobService.js";
import { getRecord, listRecords, query } from "./database.js";
import { defaultTeam } from "./config.js";
import { listTestRevisions, saveTest } from "./testStore.js";
import { normalizeTargetUrl, isDemoTarget } from "./targetUrl.js";
import { validateExternalActiveScope } from "./externalActiveChecks.js";
import { explainFailedRun } from "./failureExplanation.js";
import { createSchedule, listSchedules, setScheduleEnabled, removeSchedule } from "./schedules.js";

export const productRouter = express.Router();
const route = fn => (req, res, next) => Promise.resolve(fn(req, res)).catch(next);
const invalid = message => Object.assign(new Error(message), { statusCode: 400 });
const missing = () => Object.assign(new Error("Record not found."), { statusCode: 404 });

productRouter.get("/ai/status", route(async (_req, res) => {
  const config = aiConfig();
  res.json({ ...await aiUsage(), models: { parse: config.parseModel, workflow: config.planModel, summary: config.summaryModel, voice: process.env.STT_MODEL || "whisper-large-v3-turbo" } });
}));
productRouter.get("/members", route(async (_req, res) => {
  const members = await query("SELECT subject,email,role FROM members WHERE team_id=$1 ORDER BY email", [defaultTeam]);
  res.json(members.rows);
}));
productRouter.post("/members", route(async (req, res) => {
  const email = String(req.body?.email || "").trim().toLowerCase();
  const role = req.body?.role;
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) || !["tester", "viewer"].includes(role)) throw invalid("Enter an email and choose Tester or Viewer.");
  const result = await query("INSERT INTO members(team_id,subject,email,role) VALUES($1,$2,$3,$4) ON CONFLICT(team_id,subject) DO UPDATE SET role=$4 RETURNING subject,email,role", [defaultTeam, `invite:${email}`, email, role]);
  res.status(201).json(result.rows[0]);
}));
productRouter.delete("/members/:subject", route(async (req, res) => {
  const subject = decodeURIComponent(req.params.subject);
  const result = await query("DELETE FROM members WHERE team_id=$1 AND subject=$2 AND role<>'owner'", [defaultTeam, subject]);
  if (!result.rowCount) throw missing();
  res.json({ removed: subject });
}));
productRouter.post("/ai/check", route(async (_req, res) => {
  const result = await ai.generate({ task: "connection", model: aiConfig().parseModel, input: { request: "Return ok true." },
    schema: { type: "object", properties: { ok: { type: "boolean" } }, required: ["ok"], additionalProperties: false } });
  res.json(result);
}));
const audio = multer({ storage: multer.memoryStorage(), limits: { fileSize: 10 * 1024 * 1024, files: 1, fields: 1 } });
productRouter.post("/voice/transcribe", audio.single("audio"), route(async (req, res) => {
  if (!req.file || !/^(audio|video)\/(webm|mp4|ogg|mpeg|wav)/.test(req.file.mimetype)) throw invalid("Upload a supported audio recording.");
  res.json(await transcribeAudio(req.file.buffer, req.file.mimetype, Number(req.body.duration)));
}));
productRouter.post("/jobs", route(async (req, res) => {
  const { kind, input = {}, requestKey } = req.body || {};
  if (!["scan", "workflow", "summary", "run", "suite"].includes(kind)) throw invalid("Choose scan, workflow, summary, run, or suite.");
  if (!input || typeof input !== "object" || Array.isArray(input)) throw invalid("Job input must be an object.");
  if (requestKey && (typeof requestKey !== "string" || requestKey.length > 100)) throw invalid("Invalid request key.");
  if (["scan", "workflow"].includes(kind) && !input.scanId) input.targetUrl = normalizeTargetUrl(input.targetUrl);
  if (kind === "scan") {
    if (input.mode && !["passive", "active"].includes(input.mode)) throw invalid("Invalid analysis mode.");
    if (input.mode === "active" && !isDemoTarget(input.targetUrl)) validateExternalActiveScope(input.targetUrl, input.activeScope);
  }
  if (kind === "workflow" && input.goal && (typeof input.goal !== "string" || input.goal.length > 1500)) throw invalid("Describe one workflow in 1,500 characters or fewer.");
  if (kind === "suite" && input.testIds && !Array.isArray(input.testIds)) throw invalid("testIds must be an array.");
  res.status(202).json(await enqueueJob(kind, input, requestKey));
}));
productRouter.get("/jobs/:id", route(async (req, res) => {
  const job = await getJob(req.params.id);
  if (!job) throw missing();
  const { input, queueId, ...publicJob } = job;
  res.json(publicJob);
}));
productRouter.delete("/jobs/:id", route(async (req, res) => res.json(await cancelJob(req.params.id))));
productRouter.get("/scans", route(async (_req, res) => res.json((await listRecords("scan", 100)).map(report => ({
  id: report.scan.id, targetUrl: report.targetUrl, startedAt: report.startedAt, summary: report.summary,
})))));
productRouter.get("/scans/:id", route(async (req, res) => {
  const report = await getRecord("scan", req.params.id);
  if (!report) throw missing();
  res.json(report);
}));
productRouter.post("/runs/:id/explain", route(async (req, res) => {
  const saved = await getRecord("run", req.params.id);
  if (!saved) throw missing();
  if (saved.result?.status !== "failed") throw invalid("Choose a failed run to explain.");
  res.json(await explainFailedRun(saved.result));
}));
productRouter.get("/schedules", route(async (_req, res) => res.json(await listSchedules())));
productRouter.post("/schedules", route(async (req, res) => res.status(201).json(await createSchedule(req.body))));
productRouter.patch("/schedules/:id", route(async (req, res) => res.json(await setScheduleEnabled(req.params.id, req.body?.enabled))));
productRouter.delete("/schedules/:id", route(async (req, res) => { await removeSchedule(req.params.id); res.status(204).end(); }));
productRouter.get("/tests/:id/revisions", route(async (req, res) => res.json(await listTestRevisions(req.params.id))));
productRouter.post("/tests/:id/duplicate", route(async (req, res) => {
  const original = await getRecord("test", req.params.id);
  if (!original) throw missing();
  res.status(201).json(await saveTest({ ...original, name: `${original.name} (copy)` }));
}));
productRouter.use((error, _req, res, _next) => {
  res.status(error.statusCode || (error.code === "LIMIT_FILE_SIZE" ? 413 : 400)).json({
    code: error.code || "REQUEST_FAILED", errorMessage: error.message,
  });
});
