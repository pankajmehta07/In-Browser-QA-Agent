import React, { useEffect, useState } from 'react';
import { FileInput, Upload } from 'lucide-react';
import { apiRequest, jsonRequest } from './api.js';

export default function ImportPanel({ Dialog, onImported }) {
  const [enabled, setEnabled] = useState(false), [file, setFile] = useState(null), [format, setFormat] = useState('legacy');
  const [team, setTeam] = useState('local'), [preview, setPreview] = useState(null), [selected, setSelected] = useState([]);
  const [confirm, setConfirm] = useState(false), [busy, setBusy] = useState(false), [error, setError] = useState(''), [notice, setNotice] = useState('');
  useEffect(() => { let disposed = false; apiRequest('/imports/configuration').then(value => { if (!disposed) setEnabled(value.enabled === true); }).catch(() => {}); return () => { disposed = true; }; }, []);
  function clear() { setPreview(null); setSelected([]); setError(''); setNotice(''); }
  async function prepare() {
    if (busy || !file) return; setBusy(true); clear();
    try {
      if (file.size > 2 * 1024 * 1024) throw new Error('Choose an export under 2 MiB.');
      const encoded = await new Promise((resolve, reject) => { const reader = new FileReader(); reader.onload = () => resolve(reader.result.slice(reader.result.indexOf(',') + 1)); reader.onerror = () => reject(new Error('File could not be read.')); reader.readAsDataURL(file); });
      setPreview(await apiRequest('/imports/preview', jsonRequest('POST', { format, source: encoded, sourceTeam: team })));
    } catch (failure) { setError(failure.message); } finally { setBusy(false); }
  }
  async function apply() {
    if (busy) return; setBusy(true); setError('');
    try {
      const result = await apiRequest(`/imports/${preview.id}/apply`, jsonRequest('POST', { confirm: true, digest: preview.digest, selected }));
      setConfirm(false); setSelected([]); setNotice(`${result.items.length} selected definitions accounted for. No tests executed.`);
      try { await onImported(); } catch { setError('Import completed, but the library could not refresh. Refresh it; do not submit again.'); }
    } catch (failure) { setError(failure.message); } finally { setBusy(false); }
  }
  if (!enabled) return null;
  return <details className="fast-job"><summary>Reviewed imports</summary><div className="fast-fields">
    <label>Import format<select value={format} disabled={busy} onChange={event => { setFormat(event.target.value); clear(); }}><option value="legacy">Legacy JSON export</option><option value="xlsx">Tests workbook</option></select></label>
    <label>Source team<input value={team} maxLength={80} disabled={busy} onChange={event => { setTeam(event.target.value); clear(); }} /></label>
    <label>Definition export<input type="file" accept={format === 'xlsx' ? '.xlsx' : '.json'} disabled={busy} onChange={event => { setFile(event.target.files?.[0] || null); clear(); }} /></label>
    <button type="button" className="secondary-button" disabled={busy || !file} onClick={prepare}><Upload size={16} />Preview upload</button>
    {preview && <><p>{preview.candidates.length} supported definitions / preview expires {new Date(preview.expiresAt).toLocaleString()}</p>
      <p>Workbooks require one Tests sheet with Name and Instructions columns. Unsupported records, sessions, approvals and artifact paths are excluded.</p>
      {preview.candidates.map(candidate => <div key={candidate.index}><label className="fast-checkbox"><input type="checkbox" disabled={busy} checked={selected.includes(candidate.index)} onChange={event => setSelected(current => event.target.checked ? [...current, candidate.index] : current.filter(index => index !== candidate.index))} />{candidate.definition.name}</label>
        <details><summary>Definition / {candidate.archivedRevisions} archived revisions</summary><pre>{JSON.stringify(candidate.definition, null, 2)}</pre></details></div>)}
      <button type="button" disabled={busy || !selected.length || selected.length > 100} onClick={() => setConfirm(true)}><FileInput size={16} />Import selected ({selected.length})</button></>}
    {error && <p role="alert">{error}</p>}{notice && <p role="status">{notice}</p>}
    {confirm && <Dialog title="Import reviewed definitions?" busy={busy} onCancel={() => setConfirm(false)} onConfirm={apply}>
      <p>Import {selected.length} selected definitions without running them. Existing IDs/history are never overwritten. Source history is archived separately; native definitions start at revision 1. No saved sessions, approvals, artifacts or execution authority are imported. Sensitive text already present in selected definitions/history remains sensitive.</p>
      {error && <p role="alert">{error}</p>}
    </Dialog>}
  </div></details>;
}
