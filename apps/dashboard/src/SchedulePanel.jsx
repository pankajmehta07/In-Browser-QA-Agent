import React, { useEffect, useRef, useState } from 'react';
import { CalendarClock, RefreshCw, Square } from 'lucide-react';
import { apiRequest, jsonRequest } from './api.js';
import { executionRequest } from './fastapi-client.js';

export default function SchedulePanel({ selected, Dialog }) {
  const [configuration, setConfiguration] = useState(null), [rows, setRows] = useState([]);
  const [pending, setPending] = useState(null), [busy, setBusy] = useState(false);
  const [error, setError] = useState(''), [notice, setNotice] = useState('');
  const [interval, setInterval] = useState(60), [lifetime, setLifetime] = useState(24), [maxRuns, setMaxRuns] = useState(3);
  const [confirmed, setConfirmed] = useState(false), working = useRef(false);
  async function refresh() { const list = await apiRequest('/schedules'); if (!Array.isArray(list)) throw new Error('Invalid schedule list.'); setRows(list); }
  useEffect(() => {
    let disposed = false;
    apiRequest('/schedules/configuration').then(async value => {
      if (disposed) return; setConfiguration(value);
      if (value?.enabled) { const list = await apiRequest('/schedules'); if (!Array.isArray(list)) throw new Error('Invalid schedule list.'); if (!disposed) setRows(list); }
    }).catch(failure => { if (!disposed) setError(failure.message); });
    return () => { disposed = true; };
  }, []);
  async function perform(action) {
    if (working.current) return;
    working.current = true; setBusy(true); setError(''); setNotice('');
    try { await action(); } catch (failure) { setError(failure.message); }
    finally { working.current = false; setBusy(false); }
  }
  function review() {
    setError('');
    try {
      const request = executionRequest(selected);
      if (selected.length > 5) throw new Error('Select up to five reviewed tests.');
      setConfirmed(false); setInterval(60); setLifetime(24); setMaxRuns(3);
      setPending({ key: crypto.randomUUID(), tests: request.tests,
        names: selected.map(row => `${row.name} / revision ${row.revision}`), target: configuration.target });
    } catch (failure) { setError(failure.message); }
  }
  async function confirm() {
    if (pending.cancel) {
      await apiRequest(`/schedules/${pending.cancel}/cancel`, jsonRequest('POST', { confirm: true }));
    } else {
      if (!confirmed) throw new Error('Explicitly authorize repeated execution of these reviewed revisions.');
      const request = jsonRequest('POST', { tests: pending.tests, confirmRepeatedExecution: true,
        intervalMinutes: Number(interval), lifetimeHours: Number(lifetime), maxRuns: Number(maxRuns) });
      request.headers['Idempotency-Key'] = pending.key; request.headers['Expected-Target'] = pending.target;
      await apiRequest('/schedules', request);
    }
    setPending(null); setNotice('Schedule updated.');
    try { await refresh(); } catch { setError('Schedule updated, but refresh failed. Refresh the list; do not submit again.'); }
  }
  if (!configuration?.enabled) return null;
  return <section className="fast-job" aria-label="Scheduled suites">
    <div className="header-actions"><h2>Scheduled suites</h2>
      <button type="button" className="secondary-button" disabled={busy || !selected.length} onClick={review}><CalendarClock size={16} />Schedule selected</button>
      <button type="button" className="icon-button" aria-label="Refresh schedules" title="Refresh schedules" disabled={busy} onClick={() => perform(refresh)}><RefreshCw size={16} /></button></div>
    {error && <p role="alert">{error}</p>}{notice && <p role="status">{notice}</p>}
    {rows.map(row => <div key={row.id} className="fast-operation"><span><strong>{row.tests?.map(test => `${test.name} / r${test.revision}`).join(', ') || row.id.slice(0, 8)}</strong><br />{row.target} / {row.interval_minutes} minutes<br />{row.reason.replaceAll('_', ' ')} / {row.run_count} of {row.max_runs}<br />Next: {new Date(row.next_at).toLocaleString()} / Expires: {new Date(row.expires_at).toLocaleString()}</span>
      {row.enabled && <button type="button" className="secondary-button" disabled={busy} onClick={() => setPending({ cancel: row.id })}><Square size={16} />Cancel schedule</button>}</div>)}
    {!rows.length && <p>No schedules.</p>}
    {pending && <Dialog title={pending.cancel ? 'Cancel scheduled suite?' : 'Authorize repeated execution?'} busy={busy} onCancel={() => setPending(null)} onConfirm={() => perform(confirm)}>
      {pending.cancel ? <p>Future occurrences and queued work will stop. An in-flight website action may finish and cannot be undone.</p> : <div className="fast-fields">
        <p>{pending.target}</p><ul>{pending.names.map(name => <li key={name}>{name}</li>)}</ul>
        <label>Interval (minutes)<input type="number" min="60" max="10080" value={interval} onChange={event => setInterval(event.target.value)} /></label>
        <label>Authorization lifetime (hours)<input type="number" min="1" max="168" value={lifetime} onChange={event => setLifetime(event.target.value)} /></label>
        <label>Maximum occurrences<input type="number" min="1" max="24" value={maxRuns} onChange={event => setMaxRuns(event.target.value)} /></label>
        <p>Each occurrence runs setup, test and cleanup from these pinned revisions on this target. Actions may change records. Cancellation cannot undo completed changes. The first occurrence is due in one minute.</p>
        <label className="fast-checkbox"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} />I authorize repeated execution within these limits</label>
      </div>}
      {error && <p role="alert">{error}</p>}
    </Dialog>}
  </section>;
}
