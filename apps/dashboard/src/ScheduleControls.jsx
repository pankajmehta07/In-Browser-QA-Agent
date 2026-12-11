import { useEffect, useState } from "react";
import { Clock3, Plus, RefreshCw, Trash2 } from "lucide-react";
import { apiRequest, jsonRequest } from "./api.js";
import "./schedule-controls.css";

export function ScheduleControls({ selectedIds, tests }) {
  const [owner, setOwner] = useState(false);
  const [schedules, setSchedules] = useState([]);
  const [name, setName] = useState("");
  const [intervalMinutes, setIntervalMinutes] = useState(1440);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [catalog, setCatalog] = useState([]);

  async function refresh() { setSchedules(await apiRequest("/schedules")); }
  useEffect(() => {
    apiRequest("/session").then(session => {
      if (session.role !== "owner") return;
      setOwner(true);
      apiRequest('/tests?catalog=true').then(result => setCatalog(Array.isArray(result) ? result : result.items || [])).catch(() => {});
      return refresh();
    }).catch(() => {});
  }, []);
  if (!owner) return null;

  async function change(work) {
    setBusy(true);
    setError("");
    try { await work(); await refresh(); }
    catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }
  async function create(event) {
    event.preventDefault();
    await change(async () => {
      await apiRequest("/schedules", jsonRequest("POST", { name, intervalMinutes, testIds: selectedIds }));
      setName("");
    });
  }
  const labels = new Map([...catalog, ...tests].map(test => [test.id, test.name]));
  return <section className="schedule-section" aria-label="Scheduled suites">
    <div className="schedule-heading"><div><Clock3 size={19} /><h2>Scheduled suites</h2></div><button type="button" className="icon-button" aria-label="Refresh schedules" title="Refresh schedules" onClick={() => change(async () => {})} disabled={busy}><RefreshCw size={16} /></button></div>
    <form className="schedule-create" onSubmit={create}>
      <label>Schedule name<input value={name} onChange={event => setName(event.target.value)} placeholder="e.g. Daily smoke tests" maxLength={120} required /></label>
      <label>Repeat<select value={intervalMinutes} onChange={event => setIntervalMinutes(Number(event.target.value))}><option value={60}>Hourly</option><option value={360}>Every 6 hours</option><option value={1440}>Daily</option><option value={10080}>Weekly</option></select></label>
      <button type="submit" disabled={busy || !selectedIds.length}><Plus size={16} />Schedule {selectedIds.length ? `${selectedIds.length} selected` : "selected"}</button>
    </form>
    {error && <p className="form-error" role="alert">{error}</p>}
    {schedules.length ? <div className="schedule-list">{schedules.map(schedule => <div key={schedule.id} className="schedule-row">
      <div><strong>{schedule.name}</strong><small>{schedule.testIds.map(id => labels.get(id) || "Removed test").join(", ")}</small><small>{schedule.enabled ? `Next run ${new Date(schedule.nextRunAt).toLocaleString()}` : "Paused"}{schedule.lastJobId ? ` · Last trigger ${new Date(schedule.lastTriggeredAt).toLocaleString()} (${schedule.lastJobStatus || "unknown"})` : ""}</small></div>
      <button className="secondary-button" type="button" disabled={busy} onClick={() => change(() => apiRequest(`/schedules/${schedule.id}`, jsonRequest("PATCH", { enabled: !schedule.enabled })))}>{schedule.enabled ? "Pause" : "Resume"}</button>
      <button className="icon-button danger-icon" type="button" disabled={busy} aria-label={`Delete schedule ${schedule.name}`} title="Delete schedule" onClick={() => change(() => apiRequest(`/schedules/${schedule.id}`, { method: "DELETE" }))}><Trash2 size={16} /></button>
    </div>)}</div> : <p className="schedule-empty">No scheduled suites.</p>}
  </section>;
}
