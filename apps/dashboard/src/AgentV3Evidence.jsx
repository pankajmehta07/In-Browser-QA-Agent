import React, { useEffect, useRef, useState } from "react";
import { Check, MessageSquare, Pencil, Play, Plus, Save, Trash2, X } from "lucide-react";
import { API_BASE_URL, apiRequest, jsonRequest } from "./api.js";
import { DraftRunResult } from "./AgentV2Evidence.jsx";
import "./agent-v3.css";

const ACTIONS = ["click", "type", "clear", "select", "set_range", "check", "uncheck", "press", "hover", "scroll", "check_visible", "check_hidden", "check_text", "check_contains", "check_value", "check_enabled", "check_disabled", "check_checked", "check_unchecked", "check_valid", "check_invalid", "check_url", "check_title", "check_count"];
const PHASES = [["setupSteps", "Setup"], ["steps", "Test"], ["assertions", "Assertions"], ["cleanupSteps", "Cleanup (optional)"]];

function IntentEditor({ testCase, onClose, onSave }) {
  const [draft, setDraft] = useState(structuredClone(testCase.draft));
  const [confirmExpected, setConfirmExpected] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const dialog = useRef(null);
  useEffect(() => { const prior = document.activeElement; dialog.current.showModal(); return () => prior?.focus(); }, []);
  function update(phase, index, patch) { setDraft(current => ({ ...current, [phase]: current[phase].map((step, i) => i === index ? { ...step, ...patch } : step) })); }
  return <dialog ref={dialog} className="av3-editor" aria-labelledby="av3-edit-title" onCancel={event => { if (busy) event.preventDefault(); else onClose(); }}>
    <form onSubmit={async event => { event.preventDefault(); setBusy(true); setError(""); try { await onSave({ ...draft, confirmExpected }); onClose(); } catch (failure) { setError(failure.message); } finally { setBusy(false); } }}>
      <header><h2 id="av3-edit-title">Edit adaptive test</h2><button type="button" className="icon-button" aria-label="Close editor" title="Close editor" onClick={onClose} disabled={busy}><X size={18} /></button></header>
      <label>Test name<input required value={draft.name} onChange={e => setDraft({ ...draft, name: e.target.value })} /></label>
      <label>Expected result<textarea required value={draft.expected} onChange={e => setDraft({ ...draft, expected: e.target.value })} /></label>
      <label className="av3-check"><input type="checkbox" checked={confirmExpected} onChange={e => setConfirmExpected(e.target.checked)} />Confirm this expected result as a requirement</label>
      {PHASES.map(([phase, label]) => <fieldset key={phase}><legend>{label}</legend>{draft[phase].map((step, index) => <div className="av3-step" key={index}>
        <label>Action<select value={step.action} onChange={e => update(phase, index, { action: e.target.value })}>{ACTIONS.filter(action => phase !== "assertions" || action.startsWith("check_")).map(action => <option key={action}>{action}</option>)}</select></label>
        <label>Control name<input value={step.target.name} onChange={e => update(phase, index, { target: { ...step.target, name: e.target.value } })} /></label>
        <label>Role<input value={step.target.role} onChange={e => update(phase, index, { target: { ...step.target, role: e.target.value } })} /></label>
        <label>Value<input value={step.value} onChange={e => update(phase, index, { value: e.target.value })} /></label>
        <label>Container name<input value={step.target.containerName} onChange={e => update(phase, index, { target: { ...step.target, containerName: e.target.value } })} /></label>
        <label>Container role<input value={step.target.containerRole} onChange={e => update(phase, index, { target: { ...step.target, containerRole: e.target.value } })} /></label>
        <label>Record binding<input value={step.recordBinding} onChange={e => update(phase, index, { recordBinding: e.target.value })} /></label>
        <button type="button" className="icon-button danger-icon" title={`Remove ${label} step ${index + 1}`} aria-label={`Remove ${label} step ${index + 1}`} onClick={() => setDraft({ ...draft, [phase]: draft[phase].filter((_, i) => i !== index) })}><Trash2 size={16} /></button>
      </div>)}<button className="secondary-button" type="button" onClick={() => setDraft({ ...draft, [phase]: [...draft[phase], { action: phase === "assertions" ? "check_visible" : "click", target: { name: "", role: "", containerName: "", containerRole: "" }, value: "", recordBinding: "" }] })}><Plus size={15} />Add step</button></fieldset>)}
      <label>Unresolved prerequisites<textarea value={draft.prerequisites.join("\n")} onChange={e => setDraft({ ...draft, prerequisites: e.target.value.split("\n").filter(Boolean) })} /></label>
      <label>Test data<textarea defaultValue={JSON.stringify(draft.testData, null, 2)} onBlur={e => { try { const values = JSON.parse(e.target.value); if (!Array.isArray(values)) throw new Error(); setDraft(current => ({ ...current, testData: values })); setError(""); } catch { setError("Test data must be a JSON array of name/value bindings."); } }} /></label>
      {error && <p role="alert">{error}</p>}<footer><button type="button" className="secondary-button" disabled={busy} onClick={onClose}>Cancel</button><button className="primary-action" disabled={busy || Boolean(error)}><Save size={16} />{busy ? "Saving" : "Save draft"}</button></footer>
    </form>
  </dialog>;
}

export function AgentV3Evidence({ session, generationActive, onReload, onPublished, onRefine }) {
  const [editor, setEditor] = useState(null), [error, setError] = useState(""), [busy, setBusy] = useState(false), [jobs, setJobs] = useState({});
  useEffect(() => { setEditor(null); setJobs({}); setError(""); }, [session.id]);
  const draftVersions = session.cases.map(testCase => `${testCase.id}:${testCase.intentDigest}`).join("|");
  useEffect(() => { setJobs({}); }, [draftVersions]);
  async function command(testCase, kind) {
    setBusy(true); setError("");
    try {
      if (kind === "run-draft") {
        const job = await apiRequest(`/agent/sessions/${session.id}/cases/${testCase.id}/run-draft`, jsonRequest("POST", { reviewed: true, reviewedDraft: testCase.draft, requestId: crypto.randomUUID() }));
        setJobs(current => ({ ...current, [testCase.id]: job }));
      } else {
        await apiRequest(`/agent/sessions/${session.id}/cases/${testCase.id}/publish`, jsonRequest("POST", { reviewed: true }));
        await onPublished();
      }
      await onReload();
    } catch (failure) { setError(failure.message); } finally { setBusy(false); }
  }
  return <div className="av3-evidence">
    <section><div className="pa-section-heading"><strong>Objective coverage</strong><span>{session.coverage?.executedCases || 0} executed cases</span></div>
      <ul>{session.objectives?.map(objective => <li key={objective.id}><span>{objective.text}</span><small>{objective.status}</small></li>)}</ul>
      <p className="pa-muted">{session.coverage?.mappedPages || 0} pages · {session.coverage?.observedStates || 0} observations · {session.actionCount || 0}/{session.options.maxActions} actions</p>
    </section>
    <section><details><summary>Connection and scope</summary><p>{session.authorization.profile === "workflow" ? "Authorized workflows" : "Browsing and search"}</p>{session.authorization.navigationOrigins.map(origin => <p key={origin}>{origin}</p>)}
      {session.preflight?.authenticationRequired && <p role="status">Authentication is required by an observed response.</p>}
      {session.preflight?.blockedDependencies?.map((item, i) => <p key={i}>{item.reason}: {item.url}</p>)}
      {session.graph.skipped.map((item, i) => <p key={i}>{item.reason}</p>)}
    </details></section>
    <section><div className="pa-section-heading"><strong>Draft tests</strong><span>{session.cases.length}</span></div>
      {session.cases.map(testCase => <article className="pa-case" key={testCase.id}><div><strong>{testCase.name}</strong><span className={testCase.lastRun?.status === "passed" ? "pa-ready" : "pa-needs-input"}>{testCase.lastRun?.status || testCase.runStatus || testCase.status.replaceAll("_", " ")}</span></div>
        <p>{testCase.expected}</p><small>Expectation: {testCase.expectationSource.replaceAll("_", " ")}</small>
        {testCase.reasons.map((reason, i) => <p key={i}>{reason}</p>)}
        {testCase.warnings?.length > 0 && <ul aria-label="Assertion review findings">{testCase.warnings.map((warning, i) => <li key={i}>{warning.message}</li>)}</ul>}
        <div className="pa-draft-toolbar"><button className="primary-action" disabled={busy || generationActive} onClick={() => command(testCase, "run-draft")}><Play size={16} />Run draft</button>
          <button className="icon-button" title="Edit adaptive test" aria-label={`Edit ${testCase.name}`} disabled={busy || generationActive} onClick={() => setEditor(testCase)}><Pencil size={16} /></button>
          <button className="icon-button" title="Refine in conversation" aria-label={`Refine ${testCase.name} in conversation`} disabled={busy || generationActive || Boolean(session.pending)} onClick={() => onRefine(testCase)}><MessageSquare size={16} /></button>
          <button className="icon-button" title="Save to Test Library" aria-label={`Save ${testCase.name} to Test Library`} disabled={busy || generationActive} onClick={() => command(testCase, "publish")}><Save size={16} /></button></div>
        <details><summary>Steps and critique</summary>{PHASES.map(([phase, label]) => <div key={phase}><strong>{label}</strong><ol>{testCase.draft[phase].map((step, i) => <li key={i}>{step.action} · {step.target.name || "Page"}{step.value ? ` · ${step.value}` : ""}</li>)}</ol></div>)}{testCase.critic?.reasons.map((reason, i) => <p key={i}>{reason}</p>)}</details>
        {testCase.revisionHistory?.length > 0 && <details><summary>Previous draft versions ({testCase.revisionHistory.length})</summary>{testCase.revisionHistory.map((revision, i) => <div key={i}><strong>Version {i + 1}: {revision.draft.name}</strong><p>{revision.feedback}</p><p>{revision.draft.expected}</p><ol>{[...revision.draft.setupSteps, ...revision.draft.steps, ...revision.draft.assertions, ...revision.draft.cleanupSteps].map((step, index) => <li key={index}>{step.action}: {step.target.name || "Page"}{step.value ? ` - ${step.value}` : ""}</li>)}</ol>{revision.lastRun && <small>Previous run: {revision.lastRun.status}</small>}</div>)}</details>}
        {testCase.lastRun && <div className="av3-result"><strong>Experimental run: {testCase.lastRun.status}</strong><p>{testCase.lastRun.expectationConfirmed ? "Requirement-linked outcome" : "Unconfirmed expectation"}</p>
          <ol>{testCase.lastRun.steps.map((step, i) => <li key={i}><span>{step.phase}: {step.name}</span><small>{step.status} · {step.durationMs} ms</small>{step.error && <p>{step.error}</p>}</li>)}</ol>
          {testCase.lastRun.trace && <a href={`${API_BASE_URL}${testCase.lastRun.trace.urlPath}`}><Check size={14} />Download trace</a>}
        </div>}
        {(jobs[testCase.id] || testCase.lastDraftRun) && <DraftRunResult initialJob={jobs[testCase.id] || testCase.lastDraftRun} />}
      </article>)}
    </section>
    <section><details><summary>Runtime journal ({session.journal?.length || 0})</summary>{session.journal?.map(entry => <p key={entry.id}>{entry.action} {entry.target} · {entry.status}</p>)}</details></section>
    <section><details><summary>DOM observation diagnostics</summary>{session.graph.states.map(state => <div key={state.id}><strong>{state.title || state.url}</strong>
      {state.observationMetadata?.settled === false && <p>Page did not settle within the observation limit.</p>}
      {state.observationMetadata?.frames?.map((frame, i) => <p key={i}>{frame.retained} controls retained; {frame.omittedByCap} omitted by cap.</p>)}
      {state.controls.filter(control => control.unnamed || control.candidateOnly || control.omittedOptions).map(control => <p key={control.id}>{control.name || "Unnamed control"}: {control.candidateOnly ? "non-semantic candidate" : control.omittedOptions ? `${control.omittedOptions} options omitted` : "accessible name missing"}</p>)}
    </div>)}{session.contextDiagnostics?.map((item, i) => <p key={i}>{item.role}: {item.payloadBytes} bytes; {item.omittedControls} omitted controls.</p>)}</details></section>
    <section><details><summary>Model usage</summary>{session.usage.map((item, i) => <p key={i}>{item.role}: {item.model} · {item.cacheHit ? "cached" : `${(item.inputTokens || 0) + (item.outputTokens || 0)} tokens`}</p>)}</details></section>
    {error && <p role="alert">{error}</p>}
    {editor && <IntentEditor testCase={editor} onClose={() => setEditor(null)} onSave={async changes => { await apiRequest(`/agent/sessions/${session.id}/cases/${editor.id}`, jsonRequest("PUT", changes)); await onReload(); }} />}
  </div>;
}
