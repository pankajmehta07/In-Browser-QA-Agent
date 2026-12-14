import React, { useCallback, useEffect, useRef, useState } from "react";
import { AlertTriangle, CalendarDays, Check, ChevronRight, Clock3, ExternalLink, FileText, LoaderCircle, MessageSquare, Pencil, Plus, Play, Save, Send, ShieldCheck, StopCircle, Trash2, X } from "lucide-react";
import { API_BASE_URL, apiRequest, jsonRequest } from "./api.js";
import "./page-agent.css";
import { AgentV2Evidence } from "./AgentV2Evidence.jsx";
import { AgentV3Evidence } from "./AgentV3Evidence.jsx";
import { V3Authorization, v3Options } from "./V3Authorization.jsx";
import { LegacyDraftTrial } from "./LegacyDraftTrial.jsx";
import { matchingConversations } from "./conversationMatching.js";
import { NativeCliEvidence, NativeCliReview } from "./NativeCliPanel.jsx";
import { SessionOutcome } from './SessionOutcome.jsx';
import { pollSession } from './sessionPolling.js';

const DEMO_URL = "http://127.0.0.1:5173/";
const STEP_ACTIONS = ["goto", "click", "confirm_click", "type", "clear", "select", "set_range", "check", "uncheck", "press", "press_escape", "hover", "double_click", "check_visible", "check_hidden", "check_text", "check_contains", "check_value", "check_enabled", "check_disabled", "check_checked", "check_unchecked", "check_valid", "check_invalid", "wait_for"];
const emptyStep = () => ({ action: "click", target: "", value: "", rule: "", location: "" });

function ProviderWait({ session }) {
  const [clock, setClock] = useState(Date.now());
  useEffect(() => {
    setClock(Date.now());
    const timer = window.setInterval(() => setClock(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [session.retryAt]);
  const seconds = Math.max(0, Math.ceil((session.retryAt || 0) - clock / 1000));
  return <div className="pa-progress pa-provider-wait" role="status">
    <Clock3 size={18} aria-hidden="true" />
    <div><strong>Waiting for provider</strong><p>{seconds > 0 ? <>Automatic resume in <time aria-live="off">{seconds} seconds</time>.</> : "Waiting for the worker to resume."}</p>
      <p>Saved evidence and drafts are retained. {session.waitingRole || "Generation"} resumes automatically.</p></div>
  </div>;
}

function optionMatches(options, value) {
  return options.some(option => option.value === value || option.label === value);
}

function outstandingIssues(draft) {
  return (draft.inputIssues || []).filter(issue => {
    if (issue.field === "expected") return !draft.expected?.trim();
    const step = draft[issue.group]?.[issue.stepIndex];
    if (!step) return issue.field !== "step";
    if (issue.code === "wrong_form" && issue.suggestedTarget) return step.target !== issue.suggestedTarget;
    if (issue.code === "invalid_option") return !optionMatches(issue.options || [], step.value);
    if (["wrong_action", "disabled_by_selection"].includes(issue.code) && issue.suggestedAction) {
      return step.action !== issue.suggestedAction || (issue.options?.length > 0 && !optionMatches(issue.options, step.value));
    }
    return true;
  });
}

function IssueList({ issues, onFix }) {
  if (!issues.length) return null;
  return <ul className="pa-input-issues">{issues.map((issue, index) => <li key={`${issue.code}-${issue.group}-${issue.stepIndex}-${index}`}>
    <strong>{issue.field === "expected" ? "Expected result" : issue.field === "step" ? `${({ setupSteps: "Setup", steps: "Test", cleanupSteps: "Cleanup" })[issue.group]} step ${issue.stepIndex + 1}: ${issue.target}` : "Test plan"}</strong>
    <p>{issue.message}</p>
    {issue.options?.length > 0 && <p><b>Valid options:</b> {issue.options.map(option => option.label).join(", ")}</p>}
    {onFix && (issue.suggestedTarget || issue.suggestedAction) && <button type="button" className="secondary-button" onClick={() => onFix(issue)}><Check size={14} />Use {issue.suggestedTarget || issue.suggestedAction}</button>}
  </li>)}</ul>;
}

function StepEditor({ label, group, steps, controls, issues, onChange }) {
  function update(index, key, value) {
    onChange(steps.map((step, stepIndex) => stepIndex === index ? { ...step, [key]: value } : step));
  }
  const dateFields = group === "steps" ? [...new Map(controls.filter(control => control.type === "date" && !control.disabled && !control.readonly).map(control => [control.name, control])).values()] : [];
  return <section className="pa-step-group"><div className="pa-section-heading"><strong>{label}</strong><div className="pa-step-tools">
    {dateFields.map(control => <button type="button" key={control.name} className="secondary-button" aria-label={`Add ${control.name} to ${label}`} title={`Add ${control.name}`} onClick={() => onChange([...steps, { ...emptyStep(), action: "type", target: control.name }])}><CalendarDays size={15} />{control.name}</button>)}
    <button type="button" className="secondary-button" onClick={() => onChange([...steps, emptyStep()])}><Plus size={15} />Add step</button></div></div>
    {steps.length === 0 && <span className="pa-muted">No {label.toLowerCase()}.</span>}
    {steps.map((step, index) => {
      const related = issues.filter(issue => issue.group === group && issue.stepIndex === index);
      const matching = controls.filter(control => control.name === step.target);
      const options = [...new Map((related.find(issue => issue.options?.length)?.options || matching.flatMap(control => control.options || [])).filter(option => !option.disabled).map(option => [option.value, option])).values()];
      const isDropdown = options.length > 0 && ["type", "select"].includes(step.action);
      const dateControl = matching.find(control => control.type === "date");
      const isDate = dateControl && ["type", "check_value"].includes(step.action);
      const dateValueValid = !step.value || (/^\d{4}-\d{2}-\d{2}$/.test(step.value) && Number.isFinite(Date.parse(`${step.value}T00:00:00Z`)) && new Date(`${step.value}T00:00:00Z`).toISOString().slice(0, 10) === step.value);
      const errorId = `${group}-${index}-issues`;
      return <div className={`pa-step-wrap ${related.length ? "pa-step-invalid" : ""}`} key={index}><div className="pa-step">
      <span className="pa-step-number">{index + 1}</span>
      <select aria-label={`${label} step ${index + 1} action`} aria-describedby={related.length ? errorId : undefined} value={step.action} onChange={event => update(index, "action", event.target.value)}>{STEP_ACTIONS.map(action => <option key={action}>{action}</option>)}</select>
      <input aria-label={`${label} step ${index + 1} target`} aria-describedby={related.length ? errorId : undefined} placeholder="Observed control name" value={step.target || ""} onChange={event => update(index, "target", event.target.value)} />
      {isDropdown ? <select aria-label={`${label} step ${index + 1} value`} aria-invalid={related.length > 0} aria-describedby={related.length ? errorId : undefined} value={options.find(option => option.value === step.value || option.label === step.value)?.value ?? "__choose_observed_option__"} onChange={event => onChange(steps.map((item, itemIndex) => itemIndex === index ? { ...item, action: "select", value: event.target.value } : item))}>
        <option value="__choose_observed_option__" disabled>{step.value ? `Choose option (was: ${step.value})` : "Choose an observed option"}</option>{options.map(option => <option value={option.value} key={option.value}>{option.label || "(empty option)"}</option>)}
      </select> : <input type={isDate && dateValueValid ? "date" : "text"} min={isDate ? dateControl.constraints?.min : undefined} max={isDate ? dateControl.constraints?.max : undefined} step={isDate ? dateControl.constraints?.step : undefined} required={isDate && step.action === "type"} aria-label={`${label} step ${index + 1} value`} aria-describedby={related.length ? errorId : undefined} placeholder={isDate ? "YYYY-MM-DD" : "Value (when needed)"} title={isDate ? `${step.target}: YYYY-MM-DD` : undefined} value={step.value || ""} onChange={event => update(index, "value", event.target.value)} />}
      <button type="button" className="icon-button" aria-label={`Remove ${label} step ${index + 1}`} onClick={() => onChange(steps.filter((_, stepIndex) => stepIndex !== index))}><X size={16} /></button>
    </div>{related.length > 0 && <div id={errorId} className="pa-inline-errors">{related.map((issue, issueIndex) => <p key={issueIndex}>{issue.message}</p>)}</div>}</div>;
    })}
  </section>;
}

function LoginTestData({ busy, onSubmit }) {
  const [data, setData] = useState({ username: "", password: "", successTarget: "", errorTarget: "", negativeAuthorized: false });
  return <form className="pa-login-data" autoComplete="off" onSubmit={event => { event.preventDefault(); onSubmit(data); }}>
    <label>Valid username or email<input required maxLength={200} autoComplete="off" value={data.username} onChange={event => setData({ ...data, username: event.target.value })} /></label>
    <label>Valid password<input required type="password" maxLength={200} autoComplete="new-password" value={data.password} onChange={event => setData({ ...data, password: event.target.value })} /></label>
    <label>Successful login shows<input required maxLength={200} placeholder="e.g. Dashboard" value={data.successTarget} onChange={event => setData({ ...data, successTarget: event.target.value })} /></label>
    <label>Rejected login shows<input required maxLength={200} placeholder="Exact visible error message" value={data.errorTarget} onChange={event => setData({ ...data, errorTarget: event.target.value })} /></label>
    <label className="pa-check"><input required type="checkbox" checked={data.negativeAuthorized} onChange={event => setData({ ...data, negativeAuthorized: event.target.checked })} />I authorize negative login attempts on this dedicated staging test account.</label>
    <button type="submit" className="primary-action" disabled={busy}>{busy ? <LoaderCircle size={16} className="spin" /> : <Check size={16} />}Prepare login cases</button>
  </form>;
}

function DraftEditor({ testCase, controls, generationActive, onClose, onSave }) {
  const [draft, setDraft] = useState(() => structuredClone(testCase));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function save(event) {
    event.preventDefault();
    if (generationActive) return;
    setBusy(true);
    setError("");
    try {
      const updated = await onSave(draft);
      if (updated?.status === "needs_input") { setDraft(updated); setError("Draft saved. Resolve the highlighted issues before publishing."); }
      else onClose();
    } catch (failure) { setError(failure.message); } finally { setBusy(false); }
  }
  const issues = outstandingIssues(draft);
  function applyFix(issue) {
    setDraft(current => ({ ...current, [issue.group]: current[issue.group].map((step, index) => index === issue.stepIndex ? {
      ...step, ...(issue.suggestedAction ? { action: issue.suggestedAction } : {}), ...(issue.suggestedTarget ? { target: issue.suggestedTarget } : {}),
    } : step) }));
  }
  return <div className="pa-dialog-backdrop" role="presentation" onMouseDown={event => { if (event.target === event.currentTarget) onClose(); }}><div className="pa-dialog" role="dialog" aria-modal="true" aria-label="Edit draft test">
    <header><div><span className="pa-kicker">Draft test</span><h2>Edit test case</h2></div><button type="button" className="icon-button" aria-label="Close editor" onClick={onClose}><X size={20} /></button></header>
    <form onSubmit={save}><IssueList issues={issues} onFix={applyFix} /><label>Test name<input required value={draft.name || ""} onChange={event => setDraft({ ...draft, name: event.target.value })} /></label>
      <label>Expected result<textarea required rows={2} aria-invalid={issues.some(issue => issue.field === "expected")} aria-describedby={issues.some(issue => issue.field === "expected") ? "pa-expected-error" : undefined} value={draft.expected || ""} onChange={event => setDraft({ ...draft, expected: event.target.value })} /></label>
      {issues.some(issue => issue.field === "expected") && <p id="pa-expected-error" className="pa-inline-errors">Describe the outcome you expect from this test.</p>}
      {[["Setup", "setupSteps"], ["Test", "steps"], ["Cleanup (optional)", "cleanupSteps"]].map(([label, key]) => <StepEditor key={key} label={label} group={key} controls={controls} issues={issues} steps={draft[key] || []} onChange={steps => setDraft({ ...draft, [key]: steps })} />)}
      {(draft.cleanupSteps || []).length === 0 && <p className="pa-muted">No cleanup is configured. Records created during the test may remain on the website.</p>}
      {error && <p className="pa-error" role="alert">{error}</p>}
      {generationActive && <p role="status" className="pa-muted">Generation has resumed. Your edits are kept here; save once it pauses or stops.</p>}
      <footer><button type="button" className="secondary-button" onClick={onClose}>Cancel</button><button type="submit" className="primary-action" disabled={busy || generationActive}>{busy ? <LoaderCircle size={16} className="spin" /> : <Save size={16} />}Save draft</button></footer>
    </form>
  </div></div>;
}

export function PageAgent({ initialSessionId, initialAdaptiveGoal, onPublished, onRunTest, onRunSuite }) {
  const [sessions, setSessions] = useState([]);
  const [session, setSession] = useState(null);
  const [url, setUrl] = useState(DEMO_URL);
  const [goal, setGoal] = useState("");
  const [questionAnswer, setQuestionAnswer] = useState("");
  const [authorized, setAuthorized] = useState(false);
  const [agentMode, setAgentMode] = useState("llm_v2");
  const [v3Scope, setV3Scope] = useState({ profile: "browse", navigation: "", api: "", readPosts: "", autoRun: true });
  const [limits, setLimits] = useState({ maxPages: 20, maxStates: 40, maxDepth: 3, maxActions: 60, timeoutSeconds: 300, tokenBudget: 50000, profile: "planner_critic" });
  const [useSavedSession, setUseSavedSession] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [editor, setEditor] = useState(null);
  const [mobileTab, setMobileTab] = useState("conversation");
  const [showComposer, setShowComposer] = useState(true);
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [refineCaseId, setRefineCaseId] = useState("");
  const [feedback, setFeedback] = useState("");
  const feedbackInput = useRef(null);
  useEffect(() => { setRefineCaseId(""); setFeedback(""); }, [session?.id]);

  function focusRefinement(testCase) {
    setRefineCaseId(testCase.id); setMobileTab("conversation");
    requestAnimationFrame(() => feedbackInput.current?.focus());
  }
  async function refineDraft(event) {
    event.preventDefault();
    const selected = session.cases.find(testCase => testCase.id === (refineCaseId || session.cases[0]?.id));
    if (!selected || !feedback.trim() || busy) return;
    setBusy(true); setError("");
    try {
      const updated = await apiRequest(`/agent/sessions/${session.id}/cases/${selected.id}/refine`, jsonRequest("POST", {
        feedback, intentDigest: selected.intentDigest || selected.feedbackDigest,
      }));
      setSession(updated); setFeedback(""); await refreshList();
    } catch (failure) { setError(failure.message); } finally { setBusy(false); }
  }

  const refreshList = useCallback(async () => {
    try { setSessions(await apiRequest("/agent/sessions")); } catch (failure) { setError(failure.message); }
  }, []);
  useEffect(() => { refreshList(); }, [refreshList]);
  useEffect(() => {
    if (!initialAdaptiveGoal) return;
    setUrl(initialAdaptiveGoal.targetUrl); setGoal(initialAdaptiveGoal.goal); setAgentMode("llm_v3");
    setLimits(current => ({ ...current, profile: "planner_only" })); setShowComposer(true);
  }, [initialAdaptiveGoal]);
  useEffect(() => {
    if (!session?.id || !["queued", "running", "waiting_for_provider"].includes(session.status)) return undefined;
    return pollSession({
      load: signal => apiRequest(`/agent/sessions/${session.id}`, { signal }),
      onUpdate: latest => {
        setSession(current => current?.id === latest.id ? latest : current);
        if (!["queued", "running", "waiting_for_provider"].includes(latest.status)) refreshList();
      },
      onError: failure => setError(failure.message),
    });
  }, [session?.id, session?.status, refreshList]);

  async function selectSession(id) {
    setError("");
    try { setSession(await apiRequest(`/agent/sessions/${id}`)); setShowComposer(false); setMobileTab("conversation"); }
    catch (failure) { setError(failure.message); }
  }
  useEffect(() => { if (initialSessionId) selectSession(initialSessionId); }, [initialSessionId]);
  const matches = matchingConversations(sessions, url, goal, agentMode, useSavedSession);
  async function start(event, fresh = false) {
    event.preventDefault();
    if (!fresh && matches.length) { await selectSession(matches[0].id); return; }
    setBusy(true); setError("");
    try {
      const created = await apiRequest("/agent/sessions", jsonRequest("POST", { targetUrl: url, goal, authorized, useSavedSession, ...(agentMode === "llm_v3" ? { agentMode, agentOptions: v3Options(url, limits, v3Scope) } : ["llm_v2", "native_cli"].includes(agentMode) ? { agentMode, agentOptions: agentMode === "native_cli" ? { ...limits, tokenBudget: 500000 } : limits } : {}) }));
      setSession(created); setShowComposer(false); setMobileTab("conversation");
      await refreshList();
    } catch (failure) { setError(failure.message); } finally { setBusy(false); }
  }
  async function respond(answer) {
    if (!session?.pending || busy) return;
    setBusy(true); setError("");
    try {
      const updated = await apiRequest(`/agent/sessions/${session.id}/respond`, jsonRequest("POST", { promptId: session.pending.id, answer }));
      setSession(updated);
      setQuestionAnswer("");
      await refreshList();
    } catch (failure) { setError(failure.message); } finally { setBusy(false); }
  }
  async function cancel() {
    if (!session || busy) return;
    setBusy(true); setError("");
    try { setSession(await apiRequest(`/agent/sessions/${session.id}/cancel`, jsonRequest("POST", {}))); await refreshList(); }
    catch (failure) { setError(failure.message); } finally { setBusy(false); }
  }
  async function deleteConversation() {
    if (!deleteTarget || busy) return;
    setBusy(true); setError("");
    try {
      await apiRequest(`/agent/sessions/${deleteTarget.id}`, { method: "DELETE" });
      if (session?.id === deleteTarget.id) { setSession(null); setEditor(null); setShowComposer(true); }
      setDeleteTarget(null);
      await refreshList();
    } catch (failure) { setError(failure.message); } finally { setBusy(false); }
  }
  async function retry() {
    if (!session || busy) return;
    setBusy(true); setError("");
    try { setSession(await apiRequest(`/agent/sessions/${session.id}/retry`, jsonRequest("POST", {}))); }
    catch (failure) { setError(failure.message); } finally { setBusy(false); }
  }
  async function saveDraft(draft) {
    const updated = await apiRequest(`/agent/sessions/${session.id}/cases/${draft.id}`, jsonRequest("PUT", draft));
    setSession(await apiRequest(`/agent/sessions/${session.id}`));
    return updated;
  }
  async function publish(testCase) {
    setBusy(true); setError("");
    try {
      await apiRequest(`/agent/sessions/${session.id}/cases/${testCase.id}/publish`, jsonRequest("POST", {}));
      setSession(await apiRequest(`/agent/sessions/${session.id}`));
      await onPublished();
    } catch (failure) { setError(failure.message); } finally { setBusy(false); }
  }
  async function runCase(testCase) {
    try {
      const tests = await apiRequest("/tests");
      const test = tests.find(item => item.id === testCase.savedTestId);
      if (!test) throw new Error("This saved test is no longer in the Test Library.");
      await onRunTest(test, session.useSavedSession);
    } catch (failure) { setError(failure.message); }
  }

  const generationActive = ["queued", "running", "waiting_for_provider"].includes(session?.status);
  const isExternal = (() => { try { const parsed = new URL(url); return !(new Set(["localhost", "127.0.0.1"]).has(parsed.hostname) && parsed.port === "5173"); } catch { return true; } })();
  return <div className="pa-page">
    <div className="pa-page-title"><div><span className="pa-kicker">Workspace / Explore</span><h1>Page Agent</h1><p>Discover page workflows and prepare targeted browser tests.</p></div><button type="button" className="primary-action" onClick={() => { setSession(null); setShowComposer(true); setError(""); }}><Plus size={17} />New conversation</button></div>
    <div className="pa-mobile-tabs" role="tablist" aria-label="Page Agent panels"><button type="button" role="tab" aria-selected={mobileTab === "conversation"} onClick={() => setMobileTab("conversation")}>Conversation</button><button type="button" role="tab" aria-selected={mobileTab === "evidence"} onClick={() => setMobileTab("evidence")}>Evidence and tests</button></div>
    <div className="pa-layout">
      <aside className="pa-sessions"><div className="pa-pane-head"><strong>Conversations</strong><span>{sessions.length}</span></div>{sessions.length === 0 && <p className="pa-muted">No conversations yet.</p>}{sessions.map(item => <div className={`pa-session-row ${session?.id === item.id ? "selected" : ""}`} key={item.id}><button type="button" className="pa-session-open" onClick={() => selectSession(item.id)}><MessageSquare size={17} /><span><strong>{item.goal}</strong><small>{item.targetUrl ? new URL(item.targetUrl).host : "Website"} · {(item.status || "queued").replaceAll("_", " ")}</small></span><ChevronRight size={16} /></button><button type="button" className="icon-button pa-session-delete" title="Delete conversation" aria-label={`Delete conversation: ${item.goal}`} disabled={busy} onClick={() => setDeleteTarget(item)}><Trash2 size={16} /></button></div>)}</aside>
      <section className={`pa-conversation ${mobileTab === "conversation" ? "mobile-active" : ""}`} aria-label="Conversation">
        {showComposer && matches.length > 0 && <div className="pa-prompt" role="status">
          <strong>Existing drafts for this request</strong>
          {matches.map(item => <button key={item.id} type="button" className="secondary-button" disabled={busy} onClick={() => selectSession(item.id)}><FileText size={15} />Open existing drafts ({item.draftCount})</button>)}
          <button type="button" className="secondary-button" disabled={busy || !goal.trim()} onClick={event => start(event, true)}><Plus size={15} />Start fresh exploration</button>
        </div>}
        <div className="pa-pane-head"><div><strong>{session ? session.goal : "New exploration"}</strong><small>{session?.targetUrl || "Choose a page and a goal"}</small></div>{session?.status === "failed" && session?.agentVersion !== 4 ? <button type="button" className="secondary-button" onClick={retry} disabled={busy}>Retry</button> : session && !["cancelled", "completed", "failed", "interrupted"].includes(session.status) && <button type="button" className="secondary-button" onClick={cancel} disabled={busy}><StopCircle size={15} />Cancel</button>}</div>
        {showComposer ? <form className="pa-composer" onSubmit={start}><label>Agent mode<select aria-label="Agent mode" value={agentMode} onChange={event => { setAgentMode(event.target.value); if (event.target.value === "native_cli") setUseSavedSession(false); if (event.target.value === "llm_v3") setLimits(current => ({ ...current, profile: "planner_only" })); }}><option value="llm_v3">Adaptive testing (v3, opt-in)</option><option value="llm_v2">LLM-led: Explorer, Planner, Critic</option><option value="legacy">Legacy conversations</option><option value="native_cli">CLI agent: proposer + judge</option></select></label>{["llm_v2", "llm_v3"].includes(agentMode) && <details><summary>Exploration limits</summary>{[["maxPages", "Pages"], ["maxStates", "States"], ["maxDepth", "Depth"], ["maxActions", "Interaction limit"], ["timeoutSeconds", "Seconds"], ["tokenBudget", "Token budget"]].map(([key, label]) => <label key={key}>{label}<input type="number" min={key === "maxDepth" ? 0 : key === "tokenBudget" ? 1000 : key === "timeoutSeconds" ? 10 : 1} max={({ maxPages: 200, maxStates: 400, maxDepth: 10, maxActions: 400, timeoutSeconds: 1800, tokenBudget: 500000 })[key]} value={limits[key]} onChange={event => setLimits({ ...limits, [key]: Number(event.target.value) })} /></label>)}<label>Model review<select aria-label="Model review" value={limits.profile} onChange={event => setLimits({ ...limits, profile: event.target.value })}><option value="planner_critic">Planner and critic</option><option value="planner_only">Planner only</option></select></label></details>}{agentMode === "llm_v3" && <V3Authorization value={v3Scope} onChange={setV3Scope} />}<label>Website URL<input type="url" required value={url} onChange={event => setUrl(event.target.value)} placeholder="https://staging.example.com/projects" /></label><label>Testing goal<textarea aria-label="Testing goal" required rows={4} value={goal} onChange={event => setGoal(event.target.value)} placeholder="Test the Projects page, including create, edit, delete, and edge cases." /></label><label className="pa-check"><input type="checkbox" disabled={agentMode === "native_cli"} checked={useSavedSession} onChange={event => setUseSavedSession(event.target.checked)} />Use saved login session</label>{(isExternal || ["llm_v2", "llm_v3", "native_cli"].includes(agentMode)) && <label className="pa-check"><input type="checkbox" required checked={authorized} onChange={event => setAuthorized(event.target.checked)} />I own or am authorized to inspect this website</label>}<p className="pa-muted">{agentMode === "native_cli" ? "The CLI proposer and judge review fresh DOM evidence. Plans require approval; this mode starts without saved credentials and is limited to the configured origin." : agentMode === "llm_v3" ? "Actions remain within this authorization. Existing non-test records and high-impact actions are excluded." : "Active discovery may open menus and forms. Existing-record changes require your approval. Tests will not run automatically."}</p><button type="submit" className="primary-action" disabled={busy || !goal.trim()}>{busy ? <LoaderCircle size={17} className="spin" /> : <Play size={17} />}Start exploring</button></form> : <div className="pa-feed" aria-live="polite">
          {(session?.events || []).map(event => <article key={event.id} className={`pa-event pa-event-${event.kind}`}><span className="pa-event-icon">{event.kind === "observation" ? <ShieldCheck size={17} /> : event.kind === "error" ? <AlertTriangle size={17} /> : <MessageSquare size={17} />}</span><div><div className="pa-event-meta"><strong>{event.kind === "observation" ? "Observed" : event.kind === "suggestion" ? "AI suggestion" : event.kind === "permission" ? "Permission needed" : event.kind}</strong><small>{event.createdAt ? new Date(event.createdAt).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : ""}</small></div><p>{event.text}</p>{event.url && <a href={event.url} target="_blank" rel="noreferrer">{event.url}<ExternalLink size={13} /></a>}</div></article>)}
          {session?.pending?.kind === "cli_review" ? <NativeCliReview key={session.pending.id} pending={session.pending} busy={busy} onRespond={respond} /> : session?.pending && <div className="pa-prompt"><strong>{session.pending.kind === "permission" ? "Confirm website action" : "Your input is needed"}</strong><p>{session.pending.text}</p>{session.pending.purpose === "login_test_data" ? <LoginTestData key={session.pending.id} busy={busy} onSubmit={respond} /> : <>{session.pending.kind === "permission" && <div className="pa-action-detail"><span>Action: <b>{session.pending.action}</b></span><span>Existing record: <b>{session.pending.record}</b></span></div>}{(session.pending.caseId || ([2, 3].includes(session.agentVersion) && !session.pending.options?.length)) && <label className="pa-answer-label">Expected result<textarea rows={2} maxLength={300} value={questionAnswer} onChange={event => setQuestionAnswer(event.target.value)} placeholder="Describe the outcome you expect" /></label>}<div className="pa-prompt-actions">{session.pending.kind === "permission" ? <><button type="button" className="secondary-button" disabled={busy} onClick={() => respond("deny")}>Deny</button><button type="button" className="primary-action" disabled={busy} onClick={() => respond("approve")}>Approve this action</button></> : (session.pending.caseId || (session.agentVersion === 2 && !session.pending.options?.length)) ? <><button type="button" className="secondary-button" disabled={busy} onClick={() => respond("skip")}>Skip for now</button><button type="button" className="primary-action" disabled={busy || !questionAnswer.trim()} onClick={() => respond(questionAnswer)}>Continue</button></> : (session.pending.options || []).map(option => <button type="button" key={option} className="secondary-button" disabled={busy} onClick={() => respond(option)}>{option}</button>)}</div></>}</div>}
          {session?.status === "waiting_for_provider" ? <ProviderWait session={session} /> : generationActive && <div className="pa-progress" role="status"><LoaderCircle size={17} className="spin" />{session?.agentVersion === 4 ? "CLI is observing, planning or executing approved actions." : "Generating cases. Draft editing will be available when generation pauses or stops."}</div>}
          {session?.status === "failed" && session.agentVersion !== 4 && <div className="pa-generation-stopped" role="status"><AlertTriangle size={18} /><div><strong>Generation stopped</strong><p>{session.error || "The agent could not finish this exploration."}</p><p>{session.cases?.length || 0} drafts are saved and can be edited now. Retry to continue generating the remaining cases.</p></div></div>}
          {session && ["completed", "cancelled", "failed"].includes(session.status) && <SessionOutcome session={session} />}
        </div>}
        {!showComposer && session && session.agentVersion !== 4 && session.cases.length > 0 && !session.pending && <form className="pa-draft-feedback" onSubmit={refineDraft}>
          <label>Refine draft<select aria-label="Draft to refine" value={refineCaseId || session.cases[0].id} onChange={event => setRefineCaseId(event.target.value)} disabled={busy || generationActive}>{session.cases.map(testCase => <option key={testCase.id} value={testCase.id}>{testCase.name}</option>)}</select></label>
          <label>Draft feedback<textarea ref={feedbackInput} required rows={3} maxLength={1500} value={feedback} onChange={event => setFeedback(event.target.value)} disabled={busy || generationActive} /></label>
          <button type="submit" className="primary-action" disabled={busy || generationActive || !feedback.trim()}><Send size={16} />Send feedback</button>
        </form>}
      </section>
      <aside className={`pa-evidence ${mobileTab === "evidence" ? "mobile-active" : ""}`} aria-label="Evidence and tests"><div className="pa-pane-head"><strong>Evidence and drafts</strong><small>{session?.coverage?.status || "No scan"}</small></div>
        {session?.agentVersion === 4 ? <NativeCliEvidence session={session} /> : session?.agentVersion === 3 ? <AgentV3Evidence session={session} generationActive={generationActive} onRefine={focusRefinement} onReload={() => selectSession(session.id)} onPublished={onPublished} /> : session?.agentVersion === 2 ? <AgentV2Evidence session={session} onRefine={focusRefinement} generationActive={generationActive} onReload={() => selectSession(session.id)} onPublished={onPublished} onRunTest={onRunTest} onRunSuite={onRunSuite} /> : !session ? <div className="pa-empty"><FileText size={26} /><strong>Nothing explored yet</strong><p>Start a conversation to see observed controls and test drafts.</p></div> : <div className="pa-evidence-body">
          {session.targetPage?.name && <section className="pa-target-scope"><span className="pa-kicker">Selected page</span><strong>{session.targetPage.name}</strong><small>{session.targetPage.url || session.targetUrl}</small></section>}
          {session.screenshot?.urlPath && <section><div className="pa-section-heading"><strong>Page screenshot</strong><span>Observed</span></div><img className="pa-screenshot" src={`${API_BASE_URL}${session.screenshot.urlPath}`} alt="Page state captured during exploration" /></section>}
          <section><div className="pa-section-heading"><strong>Discovered controls</strong><span>{session.controls?.length || 0}</span></div><div className="pa-control-list">{(session.controls || []).slice(0, 80).map(control => <details key={control.id}><summary><span>{control.kind || control.role}</span><strong>{control.name || "Unnamed"}</strong></summary><div className="pa-control-detail">{control.dialog && <p><b>Form:</b> {control.dialog}</p>}{control.options?.length > 0 && <p><b>Observed options:</b> {control.options.map(option => `${option.label}${option.disabled ? " (disabled)" : ""}`).join(", ")}</p>}{control.constraints && Object.entries(control.constraints).some(([, value]) => value != null && value !== "") && <p><b>Limits:</b> {Object.entries(control.constraints).filter(([, value]) => value != null && value !== "").map(([key, value]) => `${key}: ${value}`).join(", ")}</p>}{control.allowedActions && <p><b>Allowed actions:</b> {control.allowedActions.join(", ")}</p>}{control.purpose && <p><b>AI interpretation:</b> {control.purpose}</p>}{control.record && <p><b>Record:</b> {control.record}</p>}</div></details>)}</div></section>
          <section><div className="pa-section-heading"><strong>Test coverage plan</strong><span>{session.coverage?.draftedFeatures || 0} / {session.features?.length || 0} features drafted</span></div>
            <ul className="pa-feature-list">{(session.features || []).map(feature => {
              const count = (session.cases || []).filter(item => item.featureId === feature.id).length;
              return <li key={feature.id}><strong>{feature.label}</strong><span>{count ? `${count} draft ${count === 1 ? "test" : "tests"}` : "Pending"}</span></li>;
            })}</ul>
            <p className="pa-muted">Draft cases have not been executed. Coverage reflects observed features; business rules may need your input.</p>{(session.coverage?.skipped || []).map((item, index) => <p className="pa-skipped" key={index}>{typeof item === "string" ? item : `${item.control}: ${item.reason}`}</p>)}</section>
          <section><div className="pa-section-heading"><strong>Draft tests</strong><span>{session.cases?.length || 0}</span></div>
            {(session.cases || []).map(testCase => <article className="pa-case" key={testCase.id}>
              <div><strong>{testCase.name}</strong><span className={testCase.status === "ready" ? "pa-ready" : "pa-needs-input"}>{testCase.status === "ready" ? "Ready" : testCase.inputIssues?.length && !testCase.inputIssues.some(issue => issue.category === "input") ? "Needs correction" : "Needs input"}</span></div>
              <p>{testCase.expected || "Expected outcome not confirmed"}</p>
              {(testCase.warnings || []).map(warning => <p className="pa-muted" key={warning}>{warning}</p>)}
              {testCase.inputIssues?.length ? <IssueList issues={testCase.inputIssues} /> : testCase.reasons?.length > 0 && <ul>{testCase.reasons.map(reason => <li key={reason}>{reason}</li>)}</ul>}
              <small>{(testCase.setupSteps || []).length} setup · {(testCase.steps || []).length} test · {(testCase.cleanupSteps || []).length} cleanup steps</small>
              <LegacyDraftTrial key={`${session.id}:${testCase.id}`} session={session} testCase={testCase} disabled={generationActive || busy}>
                <button type="button" className="icon-button secondary-button" title="Refine in conversation" aria-label={`Refine ${testCase.name} in conversation`} disabled={generationActive || busy || Boolean(session.pending)} onClick={() => focusRefinement(testCase)}><MessageSquare size={17} aria-hidden="true" /></button>
                <button type="button" className="icon-button secondary-button" aria-label="Edit" disabled={generationActive} title={generationActive ? "Generation is active. Edit when it pauses or stops." : "Edit draft test"} onClick={() => setEditor(testCase)}><Pencil size={17} aria-hidden="true" /></button>
                {testCase.savedTestId ? <button type="button" className="icon-button secondary-button" aria-label="Run saved test" title="Run saved test" disabled={testCase.status !== "ready" || generationActive} onClick={() => runCase(testCase)}><Play size={17} aria-hidden="true" /></button> : <button type="button" className="icon-button secondary-button" aria-label="Save to Test Library" title="Save to Test Library" disabled={testCase.status !== "ready" || busy || generationActive} onClick={() => publish(testCase)}><Save size={17} aria-hidden="true" /></button>}
              </LegacyDraftTrial>
            </article>)}
            {(session.cases || []).some(item => item.savedTestId && item.status === "ready") && <button type="button" className="primary-action" onClick={() => onRunSuite(session.cases.filter(item => item.savedTestId && item.status === "ready").map(item => item.savedTestId), session.targetUrl, session.useSavedSession)}><Play size={15} />Run saved suite</button>}
          </section>
          {session.aiMetadata && <section className="pa-ai-usage"><strong>AI generation</strong><span>{session.aiMetadata.model || session.aiMetadata.source || "Connected provider"}</span>{session.aiMetadata.totalTokens != null && <span>{session.aiMetadata.totalTokens} tokens</span>}</section>}
        </div>}
      </aside>
    </div>{error && <div className="pa-error-banner" role="alert"><AlertTriangle size={17} />{error}<button type="button" aria-label="Dismiss error" onClick={() => setError("")}><X size={15} /></button></div>}
    {editor && <DraftEditor key={editor.id} testCase={editor} controls={session.controls || []} generationActive={generationActive} onClose={() => setEditor(null)} onSave={saveDraft} />}
    {deleteTarget && <div className="pa-dialog-backdrop"><section className="pa-dialog pa-delete-dialog" role="dialog" aria-modal="true" aria-labelledby="pa-delete-title"><h2 id="pa-delete-title">Delete conversation?</h2><p><strong>{deleteTarget.goal}</strong></p><p>This removes the conversation and its drafts, and stops further agent work. Published tests and run history will be kept. Completed website changes cannot be undone.</p><footer><button type="button" className="secondary-button" disabled={busy} onClick={() => setDeleteTarget(null)}>Cancel</button><button type="button" className="primary-action pa-delete-confirm" disabled={busy} onClick={deleteConversation}>{busy ? <LoaderCircle size={16} className="spin" /> : <Trash2 size={16} />}Delete conversation</button></footer></section></div>}
  </div>;
}
