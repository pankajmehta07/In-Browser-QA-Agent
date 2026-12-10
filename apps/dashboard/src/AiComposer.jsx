import React, { useEffect, useRef, useState } from "react";
import { Mic, Square, Sparkles, Play, X, LoaderCircle, ArrowRight } from "lucide-react";
import { apiRequest, jsonRequest } from "./api.js";
import { runJob } from "./jobClient.js";
import "./ai-workflows.css";

export function AiComposer({ targetUrl, useSavedSession, onGenerated, disabled }) {
  const [goal, setGoal] = useState("");
  const [status, setStatus] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [recording, setRecording] = useState(false);
  const [job, setJob] = useState(null);
  const recorder = useRef(null);
  const timer = useRef(null);
  useEffect(() => {
    apiRequest("/ai/status").then(setStatus).catch(error => setError(error.message));
    return () => {
      clearTimeout(timer.current);
      if (recorder.current) {
        recorder.current.onstop = null;
        recorder.current.stream.getTracks().forEach(track => track.stop());
      }
    };
  }, []);

  async function record() {
    setError("");
    try {
      if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) throw new Error("Voice recording is unavailable. Use HTTPS or type your workflow.");
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const media = new MediaRecorder(stream);
      recorder.current = media;
      const chunks = [];
      const started = Date.now();
      media.ondataavailable = event => { if (event.data.size) chunks.push(event.data); };
      media.onstop = async () => {
        clearTimeout(timer.current);
        stream.getTracks().forEach(track => track.stop());
        setRecording(false);
        setBusy(true);
        try {
          const form = new FormData();
          form.append("audio", new Blob(chunks, { type: media.mimeType }), "workflow.webm");
          form.append("duration", String(Math.min(120, (Date.now() - started) / 1000)));
          const response = await apiRequest("/voice/transcribe", { method: "POST", body: form });
          setGoal(response.text);
        } catch (error) { setError(error.message); }
        finally { setBusy(false); }
      };
      media.start();
      setRecording(true);
      timer.current = setTimeout(() => { if (media.state === "recording") media.stop(); }, 119000);
    } catch (error) { setError(error.message); }
  }
  function cancelRecording() {
    clearTimeout(timer.current);
    if (recorder.current) {
      recorder.current.onstop = null;
      if (recorder.current.state === "recording") recorder.current.stop();
      recorder.current.stream.getTracks().forEach(track => track.stop());
    }
    setRecording(false);
  }
  async function generate(run) {
    setBusy(true); setError("");
    try {
      const result = await runJob("workflow", { targetUrl, goal, useSavedSession }, setJob);
      if (!result.tests?.length) throw new Error("No executable workflow was generated.");
      await onGenerated(result.tests[0], run);
    } catch (error) { setError(error.message); }
    finally { setBusy(false); setJob(null); }
  }
  return <section className="ai-composer" aria-label="AI workflow composer">
    <div className="ai-heading"><h3><Sparkles size={17} />Workflow assistant</h3><span>{status?.configured ? "AI connected" : "AI is not configured."}</span></div>
    <label htmlFor="workflow-goal">Workflow description</label>
    <textarea id="workflow-goal" rows={3} maxLength={1500} value={goal} onChange={event => setGoal(event.target.value)} disabled={busy || recording} />
    <div className="ai-actions">
      {recording ? <><button className="secondary-button" onClick={() => recorder.current.stop()}><Square size={16} />Stop recording</button><button className="icon-button" onClick={cancelRecording} aria-label="Cancel recording" title="Cancel recording"><X size={16} /></button></> :
        <button className="icon-button" onClick={record} disabled={busy || disabled || !status?.configured} aria-label="Record workflow" title="Record workflow"><Mic size={18} /></button>}
      <button className="secondary-button" onClick={() => generate(false)} disabled={busy || recording || disabled || !goal.trim() || !status?.configured}><Sparkles size={16} />Generate steps</button>
      <button className="secondary-button" onClick={() => generate(true)} disabled={busy || recording || disabled || !goal.trim() || !status?.configured}><Play size={16} />Generate and run</button>
    </div>
    {busy && <div className="ai-feedback" role="status"><LoaderCircle size={16} className="spin" />{job ? `Workflow ${job.status}` : "Processing audio"}{job && <button onClick={() => apiRequest(`/jobs/${job.id}`, { method: "DELETE" }).catch(error => setError(error.message))}>Cancel</button>}</div>}
    {error && <p className="ai-error" role="alert">{error}</p>}
    <details className="ai-setup"><summary>AI configuration and usage</summary>
      <p>{status?.configured ? `${(status.today || []).reduce((total, row) => total + (row.budgetTokens || 0), 0).toLocaleString()} / ${status.dailyBudget.toLocaleString()} tokens reserved today` : "Set GROQ_API_KEY in server/.env and restart the backend."}</p>
      {status?.models && <dl>{Object.entries(status.models).map(([task, model]) => <div key={task}><dt>{task}</dt><dd>{model}</dd></div>)}</dl>}
      <button className="secondary-button" disabled={!status?.configured || busy} onClick={async () => {
        setBusy(true); setError("");
        try { await apiRequest("/ai/check", jsonRequest("POST", {})); setStatus(await apiRequest("/ai/status")); }
        catch (error) { setError(error.message); }
        finally { setBusy(false); }
      }}>Check connection</button>
    </details>
  </section>;
}

export function ScanConclusion({ report, onSelectFinding, onReviewed, disabled }) {
  const [reviewing, setReviewing] = useState(false);
  const [reviewError, setReviewError] = useState("");
  const currentReport = useRef(report?.scan?.id);
  currentReport.current = report?.scan?.id;
  useEffect(() => { setReviewError(""); }, [report?.scan?.id]);
  const conclusion = report?.conclusion;
  if (!conclusion) return null;
  async function reviewEvidence() {
    const identity = report.scan.id;
    setReviewing(true); setReviewError("");
    try { onReviewed(await runJob("summary", { scanId: report.scan.id })); }
    catch (error) { if (currentReport.current === identity) setReviewError(error.message); }
    finally { setReviewing(false); }
  }
  return <section className="scan-conclusion" aria-label="Analysis conclusion">
    <h2>Analysis conclusion</h2>
    <span>{conclusion.source === "llm" ? "Evidence-linked AI review" : "Measured findings summary"}</span>
    <p>{conclusion.overview}</p>
    <ol>{conclusion.priorities?.map(priority => <li key={priority.findingId}>
      <strong>{priority.impact}</strong><p>{priority.solution}</p>
      <details><summary>Evidence and possible cause</summary><p>{priority.likelyCause}</p><p>{report.issues?.find(issue => issue.id === priority.findingId)?.evidence}</p><code>{priority.findingId}</code></details>
      {onSelectFinding && <button type="button" className="secondary-button" onClick={() => onSelectFinding(priority.findingId)}>Inspect finding<ArrowRight size={15} /></button>}
    </li>)}</ol>
    {conclusion.concerns?.length > 0 && <section className="scan-concerns" aria-label="AI concerns requiring verification"><h3>Further investigation</h3>
      <ul>{conclusion.concerns.map((concern, index) => <li key={index}><span className="scan-hypothesis">Unverified hypothesis</span><h4>{concern.title}</h4><p>{concern.impact}</p>
        <strong>Next verification</strong><p>{concern.verification}</p><details><summary>Observed evidence</summary>{concern.evidence?.map(item => <div key={item.id}><strong>{item.kind}: {item.details?.name || item.details?.title || item.id}</strong><p>{item.url}</p><code>{JSON.stringify(item.details)}</code></div>)}</details>
      </li>)}</ul></section>}
    {conclusion.limitations?.length > 0 && <details><summary>AI review limitations</summary><ul>{conclusion.limitations.map((note, index) => <li key={index}>{note}</li>)}</ul></details>}
    {conclusion.context && <p className="pa-muted">Context omitted: {conclusion.context.omittedEvidence} evidence records, {conclusion.context.omittedFindings} findings.</p>}
    {conclusion.context?.groupedFindings > 0 && <p className="pa-muted">Repeated findings grouped for review: {conclusion.context.groupedFindings}.</p>}
    {conclusion.metadata && <p className="pa-muted">{conclusion.metadata.model || "Configured summary model"}{conclusion.metadata.cacheHit ? " (cached)" : `: ${(conclusion.metadata.inputTokens || 0) + (conclusion.metadata.outputTokens || 0)} tokens`}</p>}
    {conclusion.aiReviewReason && <p role="status">{conclusion.aiReviewReason}</p>}
    {onReviewed && <button type="button" className="secondary-button" disabled={disabled || reviewing} onClick={reviewEvidence}>{reviewing ? <LoaderCircle size={16} className="spin" /> : <Sparkles size={16} />}Review saved evidence</button>}
    {reviewing && <p role="status">Reviewing saved scan evidence...</p>}
    {reviewError && <p className="ai-error" role="alert">{reviewError}</p>}
    {report.coverage && <p>Coverage: {report.coverage.status?.replaceAll("_", " ")}</p>}
    {report.aiNotice && <p role="status">{report.aiNotice}</p>}
  </section>;
}

export function SavedScans({ report, onSelect }) {
  const [scans, setScans] = useState([]);
  const [error, setError] = useState("");
  useEffect(() => { apiRequest("/scans").then(setScans).catch(error => setError(error.message)); }, [report?.scan?.id]);
  return <div className="form-field"><label htmlFor="saved-scans">Saved analysis</label>
    <select id="saved-scans" value={report?.scan?.id || ""} onChange={async event => {
      if (!event.target.value) return;
      try { onSelect(await apiRequest(`/scans/${event.target.value}`)); setError(""); }
      catch (error) { setError(error.message); }
    }}><option value="">Select an analysis</option>{scans.map(scan => <option key={scan.id} value={scan.id}>{scan.targetUrl} - {new Date(scan.startedAt).toLocaleString()}</option>)}</select>
    {error && <p role="alert">{error}</p>}
  </div>;
}
