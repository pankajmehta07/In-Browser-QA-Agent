import React, { useEffect, useRef, useState } from "react";
import { Check, MessageSquare, Pencil, Play, Plus, Save, Trash2, X } from "lucide-react";
import { API_BASE_URL, apiRequest, jsonRequest } from "./api.js";
import "./agent-v2.css";

const actions = ["click", "type", "clear", "select", "set_range", "check", "uncheck", "press", "hover", "check_visible", "check_hidden", "check_text", "check_contains", "check_value", "check_enabled", "check_disabled", "check_checked", "check_unchecked", "check_valid", "check_invalid"];

export function DraftRunResult({ initialJob }) {
  const [job, setJob] = useState(initialJob), [error, setError] = useState("");
  const resultPanel = useRef(null);
  useEffect(() => {
    if (["completed", "failed", "cancelled"].includes(job?.status)) resultPanel.current?.scrollIntoView({ block: "nearest" });
  }, [job?.status]);
  useEffect(() => {
    let stopped = false, timer;
    setJob(initialJob); setError("");
    async function poll() {
      try {
        const latest = await apiRequest(`/jobs/${initialJob.id}`);
        if (stopped) return;
        setJob(latest); setError("");
        if (!["completed", "failed", "cancelled"].includes(latest.status)) timer = window.setTimeout(poll, 1200);
      } catch (failure) {
        if (!stopped) { setError(failure.message); timer = window.setTimeout(poll, 3000); }
      }
    }
    poll();
    return () => { stopped = true; window.clearTimeout(timer); };
  }, [initialJob.id]);
  const result = job?.result;
  return <section className="av2-draft-result" ref={resultPanel} aria-label="Draft execution result">
    <strong role="status">Experimental run: {result?.status || job?.status || "queued"}</strong>
    <p>{result?.expectationConfirmed ? "The expected outcome has a recorded source; this trial did not publish the case." : "The expected outcome is unconfirmed. This result is not a verified website bug or proof of correctness."}</p>
    {(job?.errorMessage || result?.errorMessage || error) && <p role="alert">{job?.errorMessage || result?.errorMessage || error}</p>}
    {result?.steps?.length > 0 && <ol>{result.steps.map((step, i) => <li key={i}><span>{step.phase}: {step.name}</span><strong>{step.status}</strong>{step.error && <p>{step.error}</p>}</li>)}</ol>}
    {result?.screenshot?.urlPath?.startsWith("/screenshots/") && <a href={`${API_BASE_URL}${result.screenshot.urlPath}`} target="_blank" rel="noreferrer">Failure screenshot</a>}
    {result?.savedRunId && <small>Run history ID: {result.savedRunId}</small>}
    {["queued", "running"].includes(job?.status) && <button className="secondary-button" onClick={async () => {
      try { setJob(await apiRequest(`/jobs/${initialJob.id}`, { method: "DELETE" })); } catch (failure) { setError(failure.message); }
    }}>Cancel trial</button>}
  </section>;
}

function GroundedEditor({ testCase, session, onClose, onSave }) {
  const [draft, setDraft] = useState(() => structuredClone(testCase.draft));
  const [confirmExpected, setConfirmExpected] = useState(false), [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const dialog = useRef(null);
  useEffect(() => { const previous = document.activeElement; dialog.current.showModal(); return () => previous?.focus(); }, []);
  const phases = [["setupSteps", "Setup"], ["steps", "Test"], ["assertions", "Assertions"], ["cleanupSteps", "Cleanup (optional)"]];
  const change = (phase, rows) => setDraft(current => ({ ...current, [phase]: rows, evidence: [...new Set([...current.evidence, ...rows.map(step => step.stateId)])] }));
  return <dialog className="av2-dialog" ref={dialog} onCancel={event => { if (busy) event.preventDefault(); else onClose(); }} aria-labelledby="av2-editor-title">
    <header><h2 id="av2-editor-title">Review grounded test</h2><button className="icon-button" aria-label="Close editor" title="Close" disabled={busy} onClick={onClose}><X size={18} /></button></header>
    <form onSubmit={async event => { event.preventDefault(); setBusy(true); setError(""); try { await onSave({ ...draft, confirmExpected }); onClose(); } catch (failure) { setError(failure.message); } finally { setBusy(false); } }}>
      <fieldset disabled={busy}><label>Test name<input required value={draft.name} onChange={e => setDraft({ ...draft, name: e.target.value })} /></label>
        <label>Expected result<textarea required value={draft.expected} onChange={e => setDraft({ ...draft, expected: e.target.value })} /></label>
        <label>Outcome classification<select aria-label="Outcome classification" value={draft.outcomeClass || "unspecified"} onChange={e => setDraft({ ...draft, outcomeClass: e.target.value })}>
          <option value="unspecified">Unspecified</option><option value="navigation_rendering">Navigation / rendering</option><option value="native_validation">Native validation</option><option value="field_state">Field state</option><option value="persistence_mutation">Persistence / mutation</option>
        </select></label>
        <label className="av2-check"><input type="checkbox" checked={confirmExpected} onChange={e => setConfirmExpected(e.target.checked)} />I confirm this expected outcome as a tester requirement</label>
        {phases.map(([phase, title]) => <section key={phase}><header><h3>{title}</h3><button type="button" className="secondary-button" title={`Add ${title} step`} aria-label={`Add ${title} step`} onClick={() => {
          const state = session.graph.states[0]; if (!state?.controls.length) return;
          change(phase, [...draft[phase], { stateId: state.id, controlRef: state.controls[0].id, action: phase === "assertions" ? "check_visible" : "click", value: "", recordBinding: "" }]);
        }}><Plus size={16} /></button></header>
          {draft[phase].map((step, index) => {
            const state = session.graph.states.find(s => s.id === step.stateId);
            const control = state?.controls.find(c => c.id === step.controlRef);
            const update = patch => change(phase, draft[phase].map((row, i) => i === index ? { ...row, ...patch } : row));
            return <div className="av2-step" key={index}>
              <label>State<select value={step.stateId} onChange={e => { const next = session.graph.states.find(s => s.id === e.target.value); update({ stateId: next.id, controlRef: next.controls[0]?.id || "" }); }}>{session.graph.states.map(s => <option key={s.id} value={s.id}>{s.title || s.url} · {s.id.slice(0, 6)}</option>)}</select></label>
              <label>Control<select value={step.controlRef} onChange={e => update({ controlRef: e.target.value })}>{(state?.controls || []).map(c => <option key={c.id} value={c.id}>{c.name} ({c.role})</option>)}</select></label>
              <label>Action<select value={step.action} onChange={e => update({ action: e.target.value })}>{actions.filter(action => phase !== "assertions" || action.startsWith("check_")).map(action => <option key={action} value={action}>{action.replaceAll("_", " ")}</option>)}</select></label>
              <label>Value{step.action === "select" && control?.tag === "select" ? <select aria-label={`${title} step ${index + 1} value`} value={control.options.find(o => [o.value, o.label, o.ref].includes(step.value))?.ref || step.value} onChange={e => update({ value: e.target.value })}><option value="">Choose observed option</option>{control.options.filter(option => !option.disabled).map(o => <option key={o.ref || o.value} value={o.ref || o.value}>{o.label}</option>)}</select> : <input aria-label={`${title} step ${index + 1} value`} type={control?.type === "date" && ["type", "check_value"].includes(step.action) ? "date" : "text"} value={step.value} onChange={e => update({ value: e.target.value })} />}</label>
              <label>Record binding<input value={step.recordBinding || ""} onChange={e => update({ recordBinding: e.target.value })} /></label>
              {phase === "assertions" && ["list", "table", "grid"].includes(control?.role) && ["check_visible", "check_hidden"].includes(step.action) && <label>Exact record outcome binding<input value={step.recordOutcomeBinding || ""} onChange={e => update({ recordOutcomeBinding: e.target.value })} /></label>}
              <button type="button" className="icon-button" title="Remove step" aria-label={`Remove ${title} step ${index + 1}`} onClick={() => change(phase, draft[phase].filter((_, i) => i !== index))}><Trash2 size={16} /></button>
            </div>;
          })}
        </section>)}
        <details><summary>Bindings and prerequisites</summary><label>Test data JSON<textarea defaultValue={JSON.stringify(draft.testData, null, 2)} onBlur={e => { try { const data = JSON.parse(e.target.value); if (!Array.isArray(data)) throw new Error(); setDraft(current => ({ ...current, testData: data })); setError(""); } catch { setError("Test data must be a JSON array of name/value bindings."); } }} /></label><label>Prerequisites<textarea value={draft.prerequisites.join("\n")} onChange={e => setDraft({ ...draft, prerequisites: e.target.value.split("\n").filter(Boolean) })} /></label></details>
      </fieldset>{error && <p role="alert">{error}</p>}<footer><button className="secondary-button" type="button" disabled={busy} onClick={onClose}>Cancel</button><button type="submit" className="primary-action" disabled={busy || !!error}><Save size={16} />Save draft</button></footer>
    </form>
  </dialog>;
}

export function AgentV2Evidence({ session, generationActive, onReload, onPublished, onRunTest, onRunSuite, onRefine }) {
  const [editor, setEditor] = useState(null), [review, setReview] = useState(null), [allowWrites, setAllowWrites] = useState(false), [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const [reviewMode, setReviewMode] = useState("publish"), [draftJobs, setDraftJobs] = useState({});
  const requestId = useRef(null);
  const dialog = useRef(null);
  useEffect(() => { setDraftJobs({}); setReview(null); setEditor(null); setError(""); }, [session.id]);
  useEffect(() => { if (review) { const previous = document.activeElement; dialog.current.showModal(); return () => previous?.focus(); } }, [review]);
  const reviewDraft = review?.draft || review;
  const firstReviewStep = reviewDraft && [...reviewDraft.setupSteps, ...reviewDraft.steps, ...reviewDraft.assertions][0];
  const restoration = session.graph.states.find(s => s.id === firstReviewStep?.stateId)?.path || [];
  async function publish() {
    setBusy(true); setError("");
    try {
      if (reviewMode === "draft") {
        const job = await apiRequest(`/agent/sessions/${session.id}/cases/${review.id}/run-draft`, jsonRequest("POST", {
          reviewed: true, reviewedDraft: review.draft, allowWrites, requestId: requestId.current }));
        setDraftJobs(current => ({ ...current, [review.id]: job })); setReview(null); await onReload();
      } else {
        await apiRequest(`/agent/sessions/${session.id}/cases/${review.id}/publish`, jsonRequest("POST", { reviewed: true, allowWrites }));
        setReview(null); await onReload(); await onPublished();
      }
    }
    catch (failure) { setError(failure.message); } finally { setBusy(false); }
  }
  return <div className="pa-evidence-body av2-evidence">
    <section><details><summary>Evidence diagnostics</summary>
      <p>{session.coverage?.observedStates ?? session.graph.states.length} structural states; {session.graph.states.length} observation snapshots; {session.actionCount || 0} / {session.options?.maxActions || 60} attempted interactions.</p>
      {session.graph.states.map(state => <div key={state.id}><strong>{state.title || "Observed page"} ({state.id.slice(0, 6)})</strong>
        {state.observationMetadata?.settled === false && <p>Page structure did not settle within two seconds.</p>}
        {state.observationMetadata?.frames?.map((frame, i) => <p key={i}>Frame {frame.frame ?? i}: {frame.beforeFiltering} candidates; {frame.afterFiltering} visible; {frame.retained} retained; {frame.omittedByCap} controls omitted by the frame cap; {frame.omittedHidden} hidden or outside the active dialog.</p>)}
        {state.controls.filter(control => control.unnamed || control.omittedOptions).map(control => <p key={control.id}>{control.name || "Unnamed control"} ({control.role}){control.unnamed ? ": accessible name missing" : ""}{control.omittedOptions ? `; ${control.omittedOptions} options omitted` : ""}</p>)}
      </div>)}
      {session.contextDiagnostics?.map((item, i) => <p key={i}>{item.role}: {item.payloadBytes} request bytes; {item.omittedControls} controls omitted from model context.</p>)}
      {session.pending?.reasonCode && <p>Permission restriction: {session.pending.reasonCode}</p>}
    </details></section>
    <section><div className="pa-section-heading"><strong>State map</strong><span>{session.graph.states.length} states · {session.graph.edges.length} transitions</span></div>
      <ul className="av2-states">{session.graph.states.map(state => <li key={state.id}><details><summary>{state.title || "Observed page"} · {state.id.slice(0, 6)}</summary><p>{state.url}</p><p>{state.controls.length} controls{state.truncated ? " · observation truncated" : ""}</p>{state.controls.map(control => <div key={control.id}><strong>{control.name}</strong><small>{control.role}{control.disabled ? " · disabled" : ""}</small>{control.options?.length > 0 && <p>{control.options.map(o => `${o.label}${o.disabled ? " (disabled)" : ""}`).join(", ")}</p>}</div>)}</details></li>)}</ul>
      <p className="pa-muted">Partial coverage · {session.coverage?.mappedPages || 0} pages mapped · {session.cases.length} drafts · No automatic execution</p>
      <details><summary>Skipped states and blocked requests ({session.graph.skipped.length})</summary>{session.graph.skipped.map((item, index) => <p key={index}>{item.reason} {item.url}</p>)}</details>
    </section>
    <section><div className="pa-section-heading"><strong>Model activity</strong><span>{session.usage.length} decisions</span></div><ul className="av2-models">{session.usage.map((item, index) => <li key={index}><strong>{item.role}</strong><span>{item.model}</span><small>{item.cacheHit ? "cached" : `${(item.inputTokens || 0) + (item.outputTokens || 0)} tokens · ${item.latencyMs || 0} ms`}</small></li>)}</ul></section>
    <section><div className="pa-section-heading"><strong>Draft tests</strong><span>{session.cases.length}</span></div>{session.cases.map(testCase => <article className="pa-case" key={testCase.id}><div><strong>{testCase.name}</strong><span className={testCase.status === "ready" ? "pa-ready" : "pa-needs-input"}>{testCase.status.replaceAll("_", " ")}</span></div><p>{testCase.expected}</p><small>Expectation: {testCase.expectationSource.replaceAll("_", " ")}</small><p>{testCase.setupSteps.length} setup · {testCase.steps.length} test · {testCase.assertions.length} assertions · {testCase.cleanupSteps.length} cleanup</p>
      {testCase.warnings?.length > 0 && <ul aria-label="Assertion review findings">{testCase.warnings.map((warning, i) => <li key={i}>{warning.message || warning}</li>)}</ul>}
      <details><summary>Critic and evidence</summary><p>Verdict: {testCase.critic?.decision || "Not reviewed by a critic"}</p>{testCase.critic?.reasons.map((reason, i) => <p key={i}>{reason}</p>)}<p>Evidence: {testCase.evidence.join(", ")}</p>{testCase.reasons.map((reason, i) => <p key={i}>{reason}</p>)}</details>
      <div className="pa-case-actions">{onRefine && <button type="button" className="icon-button secondary-button" title="Refine in conversation" aria-label={`Refine ${testCase.name} in conversation`} disabled={generationActive || busy || Boolean(session.pending)} onClick={() => onRefine(testCase)}><MessageSquare size={16} aria-hidden="true" /></button>}<button className="primary-action" disabled={generationActive || busy} onClick={() => { requestId.current = crypto.randomUUID(); setReviewMode("draft"); setReview(testCase); setAllowWrites(false); setError(""); }}><Play size={15} />Run draft</button><button className="secondary-button" disabled={generationActive || busy} onClick={() => setEditor(testCase)}><Pencil size={15} />Edit</button><button className="secondary-button" disabled={generationActive || busy} onClick={() => { setReviewMode("publish"); setReview(testCase); setAllowWrites(false); setError(""); }}><Check size={15} />Save to Test Library</button>{testCase.savedTestId && <button className="secondary-button" onClick={async () => { try { const tests = await apiRequest("/tests"); const saved = tests.find(t => t.id === testCase.savedTestId); if (!saved) throw new Error("Published test was removed."); await onRunTest(saved, session.useSavedSession); } catch (failure) { setError(failure.message); } }}><Play size={15} />Run saved test</button>}</div>
      {(draftJobs[testCase.id] || testCase.lastDraftRun) && <DraftRunResult initialJob={draftJobs[testCase.id] || testCase.lastDraftRun} />}
    </article>)}{session.cases.some(c => c.savedTestId) && <button className="primary-action" disabled={busy || generationActive} onClick={() => onRunSuite(session.cases.filter(c => c.savedTestId).map(c => c.savedTestId), session.targetUrl, session.useSavedSession)}><Play size={16} />Run reviewed suite</button>}</section>
    {error && <p role="alert">{error}</p>}
    {editor && <GroundedEditor testCase={editor} session={session} onClose={() => setEditor(null)} onSave={async changes => { await apiRequest(`/agent/sessions/${session.id}/cases/${editor.id}`, jsonRequest("PUT", changes)); await onReload(); }} />}
    {review && <dialog ref={dialog} className="av2-dialog" aria-labelledby="av2-review-title" onCancel={event => { if (busy) event.preventDefault(); else setReview(null); }}>
      <h2 id="av2-review-title">{reviewMode === "draft" ? "Run draft" : "Publish reviewed test"}</h2><h3>{reviewDraft.name}</h3><p>{reviewDraft.expected}</p>
      {reviewMode === "draft" && !["tester_requirement", "native_constraint"].includes(reviewDraft.expectationSource) && <p role="status">Unconfirmed expected outcome. This experimental trial will not confirm a website bug or publish the case.</p>}
      {restoration.length > 0 && <p>Includes {restoration.length} navigation replay steps before setup.</p>}
      <ol>{[...restoration, ...reviewDraft.setupSteps, ...reviewDraft.steps, ...reviewDraft.assertions, ...reviewDraft.cleanupSteps].map((step, index) => {
        const state = session.graph.states.find(s => s.id === step.stateId);
        const control = state?.controls.find(c => c.id === step.controlRef);
        const value = control?.options?.find(o => [o.value, o.ref].includes(step.value))?.label || step.value;
        return <li key={index}>{index < restoration.length ? "Navigation replay: " : ""}{step.action} - {control?.name || "Unknown control"} - {control?.record || "No existing record"}{value ? ` - Value: ${value}` : ""}{step.recordBinding ? ` - Binding: ${step.recordBinding}` : ""}</li>;
      })}</ol>
      <label className="av2-check"><input type="checkbox" checked={allowWrites} onChange={e => setAllowWrites(e.target.checked)} />Authorize these reviewed actions to submit data on the configured staging origin</label>
      <p>{reviewMode === "draft" ? "This trial runs an immutable snapshot without saving a Test Library entry. Cleanup is optional." : "Publication does not run the test. Cleanup is optional. The model critic is advisory."}</p>
      {error && <p role="alert">{error}</p>}<footer><button className="secondary-button" disabled={busy} onClick={() => setReview(null)}>Cancel</button><button className="primary-action" disabled={busy} onClick={publish}>{reviewMode === "draft" ? <Play size={16} /> : <Save size={16} />}{reviewMode === "draft" ? "Run this draft" : "Publish reviewed test"}</button></footer>
    </dialog>}
  </div>;
}
