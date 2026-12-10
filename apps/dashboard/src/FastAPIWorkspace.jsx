import React, { useEffect, useRef, useState } from "react";
import { BookOpenCheck, Copy, FlaskConical, History, Menu, Pencil, Play, Plus, RefreshCw, Save, Shield, Sparkles, Square, Trash2, X, PanelLeftClose, PanelLeftOpen, Moon, Sun } from "lucide-react";
import SiteAnalysisPanel from "./SiteAnalysisPanel.jsx";
import PageAgentPanel from './PageAgentPanel.jsx';
import VoiceInput from './VoiceInput.jsx';
import SchedulePanel from './SchedulePanel.jsx';
import ArtifactPanel from './ArtifactPanel.jsx';
import ImportPanel from './ImportPanel.jsx';
import { apiRequest, jsonRequest, API_BASE_URL } from "./api.js";
import { dataRequest, definitionBody, deleteSelection, executionRequest, submitJob, terminalJob } from "./fastapi-client.js";
import "./native-base.css";
import "./native-theme.css";
import "./fastapi-workspace.css";
import './workspace-refresh.css';

const views = [["runner", "Test Runner", FlaskConical], ["analysis", "Site Analysis", Shield], ['agent', 'Page Agent', Sparkles], ["tests", "Test Library", BookOpenCheck], ["history", "Run History", History]];
const blank = () => ({ name: "", instruction: "", variant: "original", reruns: 1, plan: "",
  configuration: JSON.stringify({ category: "Manual", use_saved_session: false, variables: {}, expected_outcome: "" }, null, 2) });
const format = value => JSON.stringify(value, null, 2);
const definitionForm = test => ({ name: test.name, instruction: test.instruction, variant: test.variant, reruns: test.reruns,
  plan: test.plan ? format(test.plan) : "", configuration: format(test.configuration || {}) });
const actions = ["goto", "navigate", "type", "clear", "click", "double_click", "confirm_click", "select", "set_range", "check", "uncheck", "press", "press_escape", "hover", "wait_for", "check_visible", "check_hidden", "check_contains", "check_text", "check_value", "check_enabled", "check_disabled", "check_checked", "check_unchecked", "check_valid", "check_invalid", "check_url", "check_page_title"];
const emptyPlan = () => ({ schema_version: 2, setup: [], steps: [], cleanup: [] });
function parseObject(text) { try { const value = JSON.parse(text); return value && typeof value === "object" && !Array.isArray(value) ? value : null; } catch { return null; } }
const rememberedJob = () => { try { return sessionStorage.getItem("browserqa.fastapi.job") || ""; } catch { return ""; } };
const preference = (name, fallback) => { try { return localStorage.getItem('browserqa.workspace.' + name) || fallback; } catch { return fallback; } };
function unchanged(form, saved) {
  if (!saved) return false;
  try { return JSON.stringify(definitionBody(form)) === JSON.stringify({ name: saved.name, instruction: saved.instruction,
    variant: saved.variant, reruns: saved.reruns, plan: saved.plan, configuration: saved.configuration || {} }); }
  catch { return false; }
}

function Consent({ title, children, busy, onCancel, onConfirm }) {
  const ref = useRef(null);
  useEffect(() => {
    const previous = document.activeElement;
    ref.current.showModal();
    return () => { previous?.focus(); };
  }, []);
  return <dialog ref={ref} className="fast-consent" aria-labelledby="consent-title" onCancel={event => { event.preventDefault(); if (!busy) onCancel(); }}>
    <h2 id="consent-title">{title}</h2>{children}
    <div className="header-actions"><button className="secondary-button" disabled={busy} onClick={onCancel}>Cancel</button><button disabled={busy} onClick={onConfirm}>{busy ? "Submitting..." : "Confirm"}</button></div>
  </dialog>;
}

export default function FastAPIWorkspace() {
  const [compact, setCompact] = useState(() => preference('compact', 'false') === 'true');
  const [theme, setTheme] = useState(() => preference('theme', 'light') === 'dark' ? 'dark' : 'light');
  const [identity, setIdentity] = useState(null);
  const [view, setView] = useState("runner"), [mobile, setMobile] = useState(false);
  const [tests, setTests] = useState([]), [runs, setRuns] = useState([]), [metrics, setMetrics] = useState(null);
  const [selected, setSelected] = useState([]), [search, setSearch] = useState("");
  const [form, setForm] = useState(blank), [editing, setEditing] = useState(null), [revisions, setRevisions] = useState([]);
  const [error, setError] = useState(""), [notice, setNotice] = useState(""), [online, setOnline] = useState(false);
  const [busy, setBusy] = useState(false), [consent, setConsent] = useState(null), [preview, setPreview] = useState(null);
  const [job, setJob] = useState(null), [jobs, setJobs] = useState([]), [jobId, setJobId] = useState(rememberedJob);
  const [detail, setDetail] = useState(null), [resultRuns, setResultRuns] = useState([]), [polling, setPolling] = useState(true);
  const [watchVersion, setWatchVersion] = useState(0);
  const inFlight = useRef(false), loadedResult = useRef(null);
  const active = jobId && !terminalJob(job);
  useEffect(() => { try { localStorage.setItem('browserqa.workspace.compact', String(compact)); localStorage.setItem('browserqa.workspace.theme', theme); } catch {} }, [compact, theme]);
  useEffect(() => { let disposed = false; apiRequest('/identity').then(value => { if (!disposed) setIdentity(value); }).catch(() => {}); return () => { disposed = true; }; }, []);
  const change = (key, value) => { setForm(current => ({ ...current, [key]: value })); setPreview(null); };

  async function perform(action) {
    if (inFlight.current) return;
    inFlight.current = true; setBusy(true); setError(""); setNotice("");
    try { await action(); } catch (failure) { setError(failure.message); }
    finally { inFlight.current = false; setBusy(false); }
  }
  async function refresh() {
    const [library, history, totals] = await Promise.all([dataRequest("/tests"), dataRequest("/runs"), dataRequest("/metrics")]);
    if (!Array.isArray(library) || !Array.isArray(history)) throw new Error("Invalid library or history response.");
    setTests(library); setRuns(history); setMetrics(totals);
    setSelected(ids => ids.filter(id => library.some(row => row.id === id)));
  }
  async function refreshJobs() { const rows = await apiRequest("/jobs"); if (!Array.isArray(rows)) throw new Error("Invalid jobs response."); setJobs(rows); }
  useEffect(() => {
    let disposed = false;
    Promise.all([refresh(), dataRequest("/health")]).then(() => { if (!disposed) setOnline(true); })
      .catch(failure => { if (!disposed) setError(failure.message); });
    refreshJobs().catch(failure => { if (!disposed) setError(failure.message); });
    return () => { disposed = true; };
  }, []);
  useEffect(() => { try { if (jobId) sessionStorage.setItem("browserqa.fastapi.job", jobId); } catch { /* Browser storage may be disabled. */ } }, [jobId]);
  useEffect(() => {
    if (!jobId || !polling) return;
    let disposed = false, timer;
    async function poll() {
      try {
        const latest = await apiRequest(`/jobs/${encodeURIComponent(jobId)}`);
        if (disposed) return;
        setJob(latest);
        if (!terminalJob(latest)) { timer = setTimeout(poll, 1500); return; }
        if (loadedResult.current === latest.id) return;
        loadedResult.current = latest.id;
        if (latest.result?.preview) {
          setPreview(latest.result.preview);
          if (latest.result.preview.plan) setForm(current => ({ ...current, plan: format(latest.result.preview.plan),
            configuration: format({ ...(parseObject(current.configuration) || {}), generation_metadata: {
              ...(parseObject(current.configuration)?.generation_metadata || {}), parser: latest.result.preview.parser,
              coverage: latest.result.preview.coverage, job_id: latest.id, review_required: true } }) }));
        }
        const completed = latest.checkpoint?.units?.filter(unit => unit.saved_run_id) || [];
        const results = await Promise.all(completed.map(unit => dataRequest(`/runs/${unit.saved_run_id}`)));
        if (disposed) return;
        setResultRuns(results);
        if (latest.error_code) setError(`Operation ${latest.status}: ${latest.error_code}. Review job and website state before retrying.`);
        await refresh(); await refreshJobs();
      } catch (failure) {
        if (!disposed) { setError(`${failure.message} Progress monitoring stopped; no job was resubmitted.`); setPolling(false); }
      }
    }
    poll();
    return () => { disposed = true; clearTimeout(timer); };
  }, [jobId, polling, watchVersion]);

  async function save() {
    const body = definitionBody(form);
    const saved = await dataRequest(editing ? `/tests/${editing.id}` : "/tests", jsonRequest(editing ? "PUT" : "POST",
      editing ? { ...body, expectedRevision: editing.revision } : body));
    setEditing(saved); setForm(definitionForm(saved)); setNotice(`Saved revision ${saved.revision}.`);
    // A failed read after a successful write must not invite a duplicate save.
    try { await refresh(); } catch { setError("Saved successfully, but refresh failed. Refresh the library; do not save again."); }
  }
  async function edit(test) {
    setEditing(test); setPreview(null); setRevisions([]); setView("runner");
    setForm(definitionForm(test));
    setRevisions(await dataRequest(`/tests/${test.id}/revisions`));
  }
  async function confirm() {
    if (consent.kind === "delete") {
      const report = await deleteSelection(consent.ids);
      setSelected(report.failed.map(item => item.id));
      setNotice(`Deleted ${report.deleted.length} test(s). Run history is retained.`);
      if (report.failed.length) setError(`${report.failed.length} deletion(s) could not be confirmed. Inspect the library before retrying. ${report.failed[0].message}`);
      setConsent(null); await refresh(); return;
    }
    const body = consent.kind === "preview" ? { kind: "workflow_preview", instruction: form.instruction,
      confirm_page_read: true, allow_ai: true, use_saved_session: definitionBody(form).configuration.use_saved_session === true } : executionRequest(consent.tests);
    const created = await submitJob(body, consent.key);
    setJob(created); setJobId(created.id); setResultRuns([]); loadedResult.current = null; setPolling(true); setConsent(null); setView("runner");
    setNotice("Job submitted. Waiting for the configured worker.");
    try { await refreshJobs(); } catch { setError("Job submitted, but the jobs list could not refresh. Monitor the submitted job; do not submit again."); }
  }
  function requestRun(rows) { try { executionRequest(rows); setConsent({ kind: "run", tests: structuredClone(rows), key: crypto.randomUUID() }); } catch (failure) { setError(failure.message); } }
  const visible = tests.filter(row => `${row.name} ${row.instruction} ${row.configuration?.category || ""}`.toLowerCase().includes(search.toLowerCase()));
  const nav = id => { setView(id); setMobile(false); };

  return <main className="app-shell fast-workspace" data-theme={theme} data-compact={String(compact)}>
    <aside className={`app-sidebar ${mobile ? "open" : ""}`}>
      <div className="product-brand"><span><Sparkles size={18} /></span><div><strong>BrowserQA</strong><small>Agent Console</small></div></div>
      <button className="mobile-close icon-button" aria-label="Close navigation" onClick={() => setMobile(false)}><X size={20} /></button>
      <nav aria-label="QA Agent navigation">{views.map(([id, name, Icon]) => <button key={id} aria-label={name} aria-current={view === id ? 'page' : undefined} title={name} className={view === id ? "active" : ""} onClick={() => nav(id)}><Icon size={18} aria-hidden="true" /><span className="workspace-nav-label">{name}</span></button>)}</nav>
      <button type="button" className="workspace-nav-toggle secondary-button" aria-label={compact ? 'Expand navigation' : 'Collapse navigation'} title={compact ? 'Expand navigation' : 'Collapse navigation'} onClick={() => setCompact(value => !value)}>{compact ? <PanelLeftOpen size={18} /> : <PanelLeftClose size={18} />}<span className="workspace-nav-label">Compact navigation</span></button>
      <div className="sidebar-footer"><span className="environment-status">FastAPI workspace</span></div>
    </aside>
    {mobile && <button className="nav-backdrop" aria-label="Close navigation" onClick={() => setMobile(false)} />}
    <section className="app-workspace">
      <header className="topbar"><div><button className="mobile-menu icon-button" aria-label="Open navigation" onClick={() => setMobile(true)}><Menu size={20} /></button><strong>{views.find(row => row[0] === view)[1]}</strong></div><div className="workspace-toolbar"><span className="workspace-connection" data-online={String(online)}>{online ? "Backend connected" : "Backend unavailable"}</span>{identity?.role && <span className="workspace-role">{identity.role}</span>}<button type="button" className="icon-button" aria-label={theme === 'dark' ? 'Use light appearance' : 'Use dark appearance'} title={theme === 'dark' ? 'Use light appearance' : 'Use dark appearance'} onClick={() => setTheme(value => value === 'dark' ? 'light' : 'dark')}>{theme === 'dark' ? <Sun size={18} /> : <Moon size={18} />}</button></div></header>
      <div className="page-container">
        {error && <p className="error-banner" role="alert">{error}</p>}{notice && <p className="fast-notice" role="status">{notice}</p>}
        {view === "analysis" && <SiteAnalysisPanel Dialog={Consent} />}
        {view === 'agent' && <PageAgentPanel Dialog={Consent} onPublished={refresh} />}
        {view === "runner" && <section className="stat-grid" aria-label="All-time metrics">{[["Total runs", metrics?.totalRuns], ["Pass rate", metrics?.passRate == null ? null : `${metrics.passRate}%`], ["Healed runs", metrics?.healedRuns], ["Saved tests", metrics?.savedTests]].map(([label, value]) => <article className="stat-card" key={label}><div><p>{label}</p><strong>{value ?? "Not available"}</strong></div></article>)}</section>}
        {view === "runner" && <>
          <header className="page-header"><h1>Test Runner</h1><button className="secondary-button" disabled={busy || !!active} onClick={() => { setEditing(null); setForm(blank()); setPreview(null); setRevisions([]); }}><Plus size={16} />New test</button></header>
          <div className="runner-grid">
            <section className="surface composer-panel">
              <div className="surface-header"><h2>{editing ? `Revision ${editing.revision}` : "New scenario"}</h2></div>
              <fieldset className="fast-fields" disabled={busy || !!active}>
                <label>Test name<input value={form.name} onChange={e => change("name", e.target.value)} /></label>
                <label>Instructions<textarea aria-label="Instructions" value={form.instruction} onChange={e => change("instruction", e.target.value)} /></label>
                <VoiceInput disabled={busy || !!active} onApply={value => change('instruction', value)} />
                <div className="inline-fields"><label>Target DOM<select value={form.variant} onChange={e => change("variant", e.target.value)}>{["original", "changed", "flaky"].map(item => <option key={item}>{item}</option>)}</select></label><label>Repeat<select value={form.reruns} onChange={e => change("reruns", e.target.value)}>{[1, 2, 3, 4, 5].map(item => <option key={item}>{item}</option>)}</select></label></div>
                <ConfigurationEditor value={form.configuration} onChange={value => change("configuration", value)} />
                <PlanEditor value={form.plan} onChange={value => change("plan", value)} />
                <details><summary>Advanced definition</summary><label>Plan JSON<textarea aria-label="Plan JSON" className="fast-json" spellCheck={false} value={form.plan} onChange={e => change("plan", e.target.value)} /></label><label>Configuration JSON<textarea aria-label="Configuration JSON" className="fast-json" spellCheck={false} value={form.configuration} onChange={e => change("configuration", e.target.value)} /></label></details>
                <div className="header-actions"><button className="secondary-button" disabled={!form.name.trim() || !form.instruction.trim()} onClick={() => setConsent({ kind: "preview", key: crypto.randomUUID() })}><Sparkles size={16} />Generate plan</button><button onClick={() => perform(save)}><Save size={16} />{editing ? "Save revision" : "Save test"}</button></div>
              </fieldset>
              {editing && <div className="fast-fields"><button disabled={busy || !!active || !unchanged(form, editing)} onClick={() => requestRun([editing])}><Play size={16} />Run saved revision {editing.revision}</button></div>}
              {revisions.length > 0 && <details className="fast-fields"><summary>Revision history ({revisions.length})</summary>{revisions.map(row => <details key={row.revision}><summary>Revision {row.revision}</summary><pre>{format(row.snapshot)}</pre></details>)}</details>}
            </section>
            <section className="surface fast-evidence"><h2>Plan and execution evidence</h2>
              {preview && <><h3>Review required: {preview.status}</h3><p>Parser: {preview.parser?.source || "unknown"} · Coverage: {preview.coverage}</p>{preview.issues?.map((issue, index) => <p key={index} className="error-banner">{issue.phase} {issue.step} {issue.reason}</p>)}</>}
              <JobPanel job={job} busy={busy} polling={polling} onReconnect={() => { setJob(null); loadedResult.current = null; setPolling(true); }} onCancel={() => perform(async () => { setJob(await apiRequest(`/jobs/${jobId}/cancel`, jsonRequest("POST", { confirm: true }))); })} />
              {resultRuns.map(row => <RunEvidence key={row.id} row={row} />)}
              <h3>Recent operations</h3><button className="secondary-button" disabled={busy} onClick={() => perform(refreshJobs)}><RefreshCw size={16} />Refresh jobs</button>
              {jobs.map(row => <button className="fast-operation secondary-button" key={row.id} disabled={!!active && row.id !== jobId} onClick={() => { setJob(null); setJobId(row.id); loadedResult.current = null; setPolling(true); setWatchVersion(current => current + 1); }}><span>{row.kind}</span><span>{row.status} · {row.id.slice(0, 8)}</span></button>)}
            </section>
          </div>
        </>}
        {view === "tests" && <>
          <SchedulePanel selected={tests.filter(row => selected.includes(row.id))} Dialog={Consent} />
          <ImportPanel Dialog={Consent} onImported={refresh} />
          <header className="page-header"><h1>Test Library</h1><button className="secondary-button" disabled={busy} onClick={() => perform(refresh)}><RefreshCw size={16} />Refresh library</button></header>
          <div className="library-toolbar"><div className="search-box"><input aria-label="Search tests" placeholder="Search tests or categories" value={search} onChange={e => setSearch(e.target.value)} /></div><button disabled={busy || !!active || !selected.length} onClick={() => requestRun(tests.filter(row => selected.includes(row.id)))}><Play size={16} />Run selected ({selected.length})</button><button className="danger-button" disabled={busy || !selected.length} onClick={() => setConsent({ kind: "delete", ids: [...selected] })}><Trash2 size={16} />Delete selected ({selected.length})</button></div>
          <div className="fast-library"><table><thead><tr><th><input type="checkbox" aria-label="Select all visible tests" checked={visible.length > 0 && visible.every(row => selected.includes(row.id))} onChange={e => setSelected(current => e.target.checked ? [...new Set([...current, ...visible.map(row => row.id)])] : current.filter(id => !visible.some(row => row.id === id)))} /></th><th>Test</th><th>Revision</th><th>Category</th><th>Actions</th></tr></thead><tbody>{visible.map(row => <tr key={row.id}><td><input type="checkbox" aria-label={`Select ${row.name}`} checked={selected.includes(row.id)} onChange={e => setSelected(current => e.target.checked ? [...current, row.id] : current.filter(id => id !== row.id))} /></td><td>{row.name}</td><td>{row.revision}</td><td>{row.configuration?.category}</td><td><div className="row-actions"><button className="icon-button" aria-label={`Edit ${row.name}`} title="Edit test" disabled={busy || !!active} onClick={() => perform(() => edit(row))}><Pencil size={16} /></button><button className="icon-button" aria-label={`Duplicate ${row.name}`} title="Duplicate test" disabled={busy} onClick={() => perform(async () => { await dataRequest("/tests", jsonRequest("POST", { name: `${row.name} (copy)`, instruction: row.instruction, variant: row.variant, reruns: row.reruns, plan: row.plan, configuration: row.configuration })); setNotice("Test duplicated."); try { await refresh(); } catch { setError("Duplicated successfully. Refresh the library; do not duplicate again."); } })}><Copy size={16} /></button><button className="icon-button" aria-label={`Run ${row.name}`} title="Run saved test" disabled={busy || !!active} onClick={() => requestRun([row])}><Play size={16} /></button></div></td></tr>)}</tbody></table>{!visible.length && <p className="fast-fields">No matching tests.</p>}</div>
        </>}
        {view === "history" && <><header className="page-header"><h1>Run History</h1><button className="secondary-button" onClick={() => perform(refresh)} disabled={busy}><RefreshCw size={16} />Refresh history</button></header><div className="history-layout"><section className="surface fast-evidence">{runs.map(row => <button className="fast-operation secondary-button" key={row.id} onClick={() => perform(async () => setDetail(await dataRequest(`/runs/${row.id}`)))}><span>{new Date(row.savedAt).toLocaleString()}</span><span>{row.status} · Revision {row.result?.testRevision ?? "legacy"}</span></button>)}{!runs.length && <p>No recorded runs.</p>}</section><section className="surface fast-evidence">{detail ? <RunEvidence row={detail} /> : <h2>Select a run</h2>}</section></div></>}
      </div>
    </section>
    {consent && <Consent title={consent.kind === "delete" ? "Delete selected tests?" : consent.kind === "preview" ? "Inspect page and generate a plan?" : "Execute reviewed revisions?"} busy={busy} onCancel={() => setConsent(null)} onConfirm={() => perform(confirm)}>
      {consent.kind === "run" ? <><p>Setup, test and optional cleanup actions may change website records. Cancellation cannot undo completed changes.</p><ul>{consent.tests.map(row => <li key={row.id}>{row.name} · Revision {row.revision}</li>)}</ul></> : consent.kind === "preview" ? <p>Open the operator-configured target and send compact, redacted observations to the configured AI provider. Generated steps will not run automatically.</p> : <p>Permanently remove {consent.ids.length} selected test(s). Saved run history remains.</p>}
      {error && <p role="alert">{error}</p>}
    </Consent>}
  </main>;
}

function ConfigurationEditor({ value, onChange }) {
  const config = parseObject(value);
  if (!config) return null;
  const update = (key, next) => onChange(format({ ...config, [key]: next }));
  return <>
    <label>Target URL<input type="url" value={config.target_url || ""} onChange={e => update("target_url", e.target.value || null)} /></label>
    <label>Category<input value={config.category || "Manual"} onChange={e => update("category", e.target.value)} /></label>
    <label>Requirement ID<input value={config.requirement_id || ""} onChange={e => update("requirement_id", e.target.value || null)} /></label>
    <label>Expected outcome<textarea aria-label="Expected outcome" value={config.expected_outcome || ""} onChange={e => update("expected_outcome", e.target.value)} /></label>
    <label className="fast-checkbox"><input type="checkbox" checked={config.use_saved_session === true} onChange={e => update("use_saved_session", e.target.checked)} />Use saved session</label>
  </>;
}

function PlanEditor({ value, onChange }) {
  const plan = value.trim() ? parseObject(value) : emptyPlan();
  if (!plan || ![1, 2].includes(plan.schema_version) || !["setup", "steps", "cleanup"].every(phase => Array.isArray(plan[phase] || []))) return null;
  const update = (phase, rows) => onChange(format({ ...plan, schema_version: 2, [phase]: rows }));
  return <div className="fast-plan">{[["setup", "Setup"], ["steps", "Test"], ["cleanup", "Cleanup (optional)"]].map(([phase, title]) => {
    const name = phase === "steps" ? "test" : phase;
    const rows = plan[phase] || [];
    return <section key={phase}><div className="fast-phase-heading"><h3>{title}</h3><button className="secondary-button" aria-label={`Add ${name} step`} onClick={() => update(phase, [...rows, { action: "check_visible", target: "" }])}><Plus size={16} /></button></div>
      {rows.map((step, index) => <div className="fast-plan-step" key={index}>
        <select aria-label={`${name} ${index + 1} action`} value={step.action} onChange={e => update(phase, rows.map((row, i) => i === index ? { ...row, action: e.target.value } : row))}>{actions.map(action => <option key={action} value={action}>{action.replaceAll("_", " ")}</option>)}</select>
        <input aria-label={`${name} ${index + 1} target`} placeholder="Target" value={step.target || ""} onChange={e => update(phase, rows.map((row, i) => i === index ? { ...row, target: e.target.value } : row))} />
        <input aria-label={`${name} ${index + 1} value`} placeholder="Value" value={step.value ?? ""} onChange={e => update(phase, rows.map((row, i) => i === index ? { ...row, value: e.target.value } : row))} />
        <button className="icon-button" aria-label={`Remove ${name} ${index + 1}`} title="Remove step" onClick={() => update(phase, rows.filter((_, i) => i !== index))}><Trash2 size={16} /></button>
      </div>)}
    </section>;
  })}</div>;
}

function JobPanel({ job, busy, polling, onReconnect, onCancel }) {
  if (!job && polling) return <p>No operation selected.</p>;
  return <section className="fast-job" aria-label="Job progress"><h3>Operation {job?.status || "unavailable"}</h3><p>{job?.id}</p><p>{job?.checkpoint?.stage || "Waiting for worker"}</p>
    {job?.checkpoint?.last_step && <p role="status">{job.checkpoint.last_step.phase} · Step {job.checkpoint.last_step.step} · {job.checkpoint.last_step.action}</p>}
    <ul>{job?.checkpoint?.units?.map((unit, index) => <li key={index}>Test {index + 1} · Revision {unit.revision} · {unit.state}{unit.status ? ` · ${unit.status}` : ""}</li>)}</ul>
    {job && !terminalJob(job) && <button className="secondary-button" disabled={busy || job.status === "cancelling"} onClick={onCancel}><Square size={16} />Cancel operation</button>}
    {!polling && <button className="secondary-button" disabled={busy} onClick={onReconnect}><RefreshCw size={16} />Reconnect progress</button>}
    {job?.result?.ai && <pre>{format(job.result.ai)}</pre>}
    {job?.result?.status && <p>QA outcome: {job.result.status}</p>}
    {["cancelled", "interrupted"].includes(job?.status) && <p>Website changes may already have occurred. Review history and website state; do not automatically replay.</p>}
  </section>;
}

function RunEvidence({ row }) {
  const result = row.result || {};
  return <article><h2>{row.status}</h2><p>Run {row.id} · Revision {result.testRevision ?? "legacy"}</p>{result.errorMessage && <p className="error-banner">{result.errorMessage}</p>}
    {result.cleanupStatus && <p>Cleanup: {result.cleanupStatus} {result.cleanupError}</p>}
    <ol className="fast-steps">{result.steps?.map((step, index) => <li key={index}><strong>{step.phase || "test"} · {step.name}</strong><span>{step.status}</span>{step.error && <p>{step.error}</p>}</li>)}</ol>
    <details><summary>Execution diagnostics</summary>{result.steps?.map((step, index) => <section className="execution-diagnostic" key={index}><h3>{step.name || step.action}</h3><dl>{[['Phase', step.phase], ['Target', step.target], ['Resolved target', step.selectorUsed], ['Strategy', step.resolutionStrategy], ['Confidence', step.confidence], ['Duration (ms)', step.durationMs], ['Healed', step.wasHealed]].filter(([, value]) => value != null).map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{String(value)}</dd></div>)}</dl>{step.resolutionAttempts?.length > 0 && <pre>{format(step.resolutionAttempts)}</pre>}</section>)}</details>
    <a className="secondary-button" href={`${API_BASE_URL}/compat/runs/${row.id}/screenshot`} target="_blank" rel="noreferrer">Failure screenshot</a>
    <ArtifactPanel row={row} />
    <details><summary>Recorded result</summary><pre>{format(result)}</pre></details>
  </article>;
}
