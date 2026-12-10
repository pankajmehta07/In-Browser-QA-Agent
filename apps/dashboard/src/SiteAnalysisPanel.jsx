import React, { useEffect, useRef, useState } from "react";
import { Download, Play, RefreshCw, Sparkles, Square } from "lucide-react";
import { API_BASE_URL, apiRequest, jsonRequest } from "./api.js";
import { submitJob, terminalJob } from "./fastapi-client.js";
import "./site-analysis.css";

const memoryKey = "browserqa.scan.job";
function remembered() { try { return sessionStorage.getItem(memoryKey) || ""; } catch { return ""; } }

export default function SiteAnalysisPanel({ Dialog }) {
  const [configuration, setConfiguration] = useState(null), [rows, setRows] = useState([]), [row, setRow] = useState(null);
  const [profile, setProfile] = useState("passive"), [maxPages, setMaxPages] = useState(3);
  const [probeUrl, setProbeUrl] = useState(""), [parameter, setParameter] = useState("q");
  const [jobId, setJobId] = useState(remembered), [job, setJob] = useState(null), [watch, setWatch] = useState(0);
  const [error, setError] = useState(""), [notice, setNotice] = useState(""), [busy, setBusy] = useState(false), [consent, setConsent] = useState(null);
  const working = useRef(false), selectedEvidence = useRef(jobId), active = jobId && !terminalJob(job);

  async function perform(action) {
    if (working.current) return;
    working.current = true; setBusy(true); setError(""); setNotice("");
    try { await action(); } catch (failure) { setError(failure.message); }
    finally { working.current = false; setBusy(false); }
  }
  async function refresh() {
    const config = await apiRequest("/site-analysis/configuration");
    setConfiguration(config);
    if (config.enabled) {
      const scans = await apiRequest("/site-analysis");
      if (!Array.isArray(scans)) throw new Error("Invalid scan history response.");
      setRows(scans);
    } else setRows([]);
  }
  useEffect(() => { let disposed = false;
    apiRequest("/site-analysis/configuration").then(async config => {
      if (disposed) return;
      setConfiguration(config);
      if (config.enabled) { const scans = await apiRequest("/site-analysis"); if (!disposed) setRows(scans); }
    }).catch(failure => { if (!disposed) setError(failure.message); });
    return () => { disposed = true; };
  }, []);
  useEffect(() => {
    if (!jobId) return;
    let disposed = false, timer;
    async function poll() {
      try {
        const latest = await apiRequest(`/jobs/${encodeURIComponent(jobId)}`);
        if (disposed) return;
        setJob(latest);
        if (latest.status !== "queued" && selectedEvidence.current === jobId) {
          try {
            const evidence = await apiRequest(`/site-analysis/${encodeURIComponent(jobId)}`);
            if (!disposed) setRow(evidence);
          } catch (failure) { if (failure.status !== 404) throw failure; }
        }
        if (!terminalJob(latest)) timer = setTimeout(poll, 1500);
        else if (latest.error_code && !disposed) setError(`Operation ${latest.status}: ${latest.error_code}. Saved evidence may be partial.`);
      } catch (failure) { if (!disposed) setError(`${failure.message} Monitoring stopped; no scan was resubmitted.`); }
    }
    poll();
    return () => { disposed = true; clearTimeout(timer); };
  }, [jobId, watch]);

  function requestScan(event) {
    event.preventDefault();
    const body = profile === "passive" ? { kind: "site_scan", confirm_page_read: true, scan: { max_pages: Number(maxPages) } }
      : { kind: "site_probe", confirm_page_read: true, probe: { check: "sql_error_probe", url: probeUrl, parameter, authorized: true } };
    body.expected_scan_origin = new URL(configuration.target).origin;
    setConsent({ kind: "scan", body, key: crypto.randomUUID(), target: configuration.target }); setError("");
  }
  async function confirm() {
    if (consent.kind === "review") {
      const result = await apiRequest(`/site-analysis/${consent.id}/review`, jsonRequest("POST", { allowAI: true, expectedRevision: consent.revision }));
      setRow(current => ({ ...current, review: result, review_report_revision: consent.revision }));
      setConsent(null); setNotice("Advisory review saved. Observed findings are unchanged."); return;
    }
    const created = await submitJob(consent.body, consent.key);
    try { sessionStorage.setItem(memoryKey, created.id); } catch { /* Tracking remains available in history. */ }
    setJob(created); setJobId(created.id); setWatch(value => value + 1); setConsent(null); setRow(null);
    selectedEvidence.current = created.id;
    setNotice("Operation queued for the configured worker.");
  }
  const report = row?.report, review = row?.review_report_revision === row?.revision ? row?.review : null;

  return <section className="analysis-workspace" aria-labelledby="analysis-title">
    <header className="page-header"><h1 id="analysis-title">Site Analysis</h1><button className="secondary-button" disabled={busy} onClick={() => perform(refresh)}><RefreshCw size={16} />Refresh scans</button></header>
    {error && <p role="alert" className="error-banner">{error}</p>}{notice && <p role="status" className="fast-notice">{notice}</p>}
    {configuration && !configuration.enabled && <p className="fast-notice">Site Analysis is disabled by the operator.</p>}
    {configuration?.reason && <p role="status">{configuration.reason}</p>}
    <form className="analysis-controls" onSubmit={requestScan}>
      <div><span className="analysis-label">Authorized target</span><strong className="analysis-target">{configuration?.target || "Not configured"}</strong></div>
      <fieldset className="analysis-profiles" disabled={busy || !!active || !configuration?.ready}><legend>Check profile</legend>
        <label><input type="radio" name="scan-profile" checked={profile === "passive"} onChange={() => setProfile("passive")} />Passive scan</label>
        <label><input type="radio" name="scan-profile" checked={profile === "probe"} disabled={!configuration?.activeEnabled} onChange={() => setProfile("probe")} />Authorized GET probe</label>
      </fieldset>
      {profile === "passive" ? <label className="analysis-number">Page limit<input type="number" min="1" max="10" required value={maxPages} disabled={busy || !!active} onChange={event => setMaxPages(event.target.value)} /></label>
        : <div className="analysis-probe-fields"><label>Approved GET URL<input type="url" required maxLength={2048} value={probeUrl} onChange={event => setProbeUrl(event.target.value)} /></label><label>Query parameter<input required value={parameter} maxLength={80} onChange={event => setParameter(event.target.value)} /></label></div>}
      <button disabled={busy || !!active || !configuration?.ready}><Play size={16} />{profile === "passive" ? "Scan site" : "Run authorized probe"}</button>
    </form>
    {jobId && <section className="analysis-progress" aria-label="Scan progress"><div><strong>Current operation</strong><span>{job?.status || "Connecting"}</span><small>{job?.checkpoint?.stage?.replaceAll("_", " ")}</small></div>
      <div className="header-actions"><button className="icon-button" type="button" title="Reconnect monitoring" aria-label="Reconnect scan monitoring" disabled={busy} onClick={() => setWatch(value => value + 1)}><RefreshCw size={17} /></button>
        {!terminalJob(job) && <button type="button" className="secondary-button" disabled={busy} onClick={() => perform(async () => setJob(await apiRequest(`/jobs/${jobId}/cancel`, jsonRequest("POST", { confirm: true }))))}><Square size={15} />Stop scan</button>}</div></section>}
    <div className="analysis-layout">
      <aside className="analysis-history" aria-label="Saved scans"><h2>Saved scans <span>{rows.length}</span></h2>
        {rows.map(scan => <button type="button" className={`history-item analysis-history-row ${row?.job_id === scan.job_id ? "selected" : ""}`} key={scan.job_id} aria-label={`Inspect scan ${scan.job_id.slice(0, 8)}`} disabled={busy} onClick={() => perform(async () => { selectedEvidence.current = scan.job_id; setRow(await apiRequest(`/site-analysis/${scan.job_id}`)); })}>
          <strong>{scan.target || scan.job_id.slice(0, 8)}</strong><span>{scan.job_status} · {scan.pages} pages · {scan.findings} findings</span></button>)}
        {!rows.length && <p>No saved scan evidence.</p>}
      </aside>
      <section className="analysis-report" aria-label="Scan evidence">
        {!report ? <h2>Select a scan</h2> : <>
          <header className="analysis-report-header"><div><h2>Observed evidence</h2><p><span className="analysis-status">{report.status}</span>Revision {row.revision} · {report.requests ?? 0} HTTP attempts · {report.bytes ?? 0} bytes</p></div>
            <div className="header-actions"><a className="secondary-button" download={`site-analysis-${row.job_id}.xlsx`} href={`${API_BASE_URL}/site-analysis/${row.job_id}/workbook`}><Download size={16} />Download workbook</a>
              <button className="secondary-button" disabled={busy || !configuration?.reviewEnabled} onClick={() => setConsent({ kind: "review", id: row.job_id, revision: row.revision })}><Sparkles size={16} />Request AI review</button></div></header>
          {review && <section className="analysis-review"><h3>Advisory review</h3><p>{review.review.summary}</p><p>{review.metadata?.budgetTokens ?? 0} budget tokens</p>
            <ul>{review.review.priorities.map(item => <li key={item.finding_id}><a href={`#finding-${item.finding_id}`}>{item.finding_id}</a><p>{item.rationale}</p><p>{item.next_check}</p></li>)}</ul></section>}
          {row.review && !review && <p role="status">The saved advisory review is outdated. Request a new review for this evidence revision.</p>}
          {report.outcome && <p role="status">Outcome: {report.outcome.replaceAll("_", " ")}</p>}
          <div className="analysis-findings">{report.findings.map(finding => <article key={finding.id} id={`finding-${finding.id}`}><div><span className={`analysis-severity ${finding.severity}`}>{finding.severity}</span><span>{finding.basis} · review candidate</span></div><h3>{finding.title}</h3><p>{finding.observed}</p><code>{finding.location}</code>
            {finding.recheckable && <div className="analysis-recheck"><button className="secondary-button" disabled={busy || !!active || !configuration?.ready} aria-label={`Recheck ${finding.title}`} onClick={() => setConsent({ kind: "scan", key: crypto.randomUUID(), target: finding.location, body: { kind: "site_scan", confirm_page_read: true, expected_scan_origin: new URL(configuration.target).origin, recheck: { scan_id: row.job_id, revision: row.revision, finding_id: finding.id } } })}><RefreshCw size={15} />Recheck</button></div>}
          </article>)}{!report.findings.length && <p>No observed findings. Coverage may remain partial.</p>}</div>
          <section className="analysis-diagnostics"><h3>Coverage and limitations</h3><ul>{report.limitations?.map((value, index) => <li key={index}>{value}</li>)}</ul><ul>{Object.entries(report.diagnostics || {}).map(([code, count]) => <li key={code}><code>{code}: {count}</code></li>)}</ul></section>
          <details><summary>Inspected pages ({report.pages.length})</summary><ul>{report.pages.map((page, index) => <li key={index}>{page.location} · {page.http_status ?? page.reason ?? "unobserved"}</li>)}</ul></details>
        </>}
      </section>
    </div>
    {consent && <Dialog title={consent.kind === "review" ? "Request advisory model review?" : "Confirm authorized website check?"} busy={busy} onCancel={() => setConsent(null)} onConfirm={() => perform(confirm)}>
      <p>{consent.kind === "review" ? "Send bounded finding evidence to the configured AI provider. Suggestions are unverified and do not change observed findings." : `Inspect ${consent.target} within the operator-approved scope. ${consent.body.kind === "site_probe" ? "This includes the exact reviewed baseline and quote variant on the approved GET endpoint." : "No forms or credentials will be submitted."}`}</p>
      {consent.body?.probe && <p className="analysis-target">{consent.body.probe.url} · {consent.body.probe.parameter}</p>}
      {error && <p role="alert" className="error-banner">{error}</p>}
    </Dialog>}
  </section>;
}
