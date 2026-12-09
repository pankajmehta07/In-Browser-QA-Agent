import React, { useState } from 'react';
import { Download, ScanLine } from 'lucide-react';
import { API_BASE_URL, apiRequest, jsonRequest } from './api.js';

export default function ArtifactPanel({ row }) {
  const [baseline, setBaseline] = useState(''), [report, setReport] = useState(null);
  const [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const artifacts = row.result?.artifacts;
  if (!artifacts) return null;
  async function compare() {
    if (busy) return; setBusy(true); setError(''); setReport(null);
    try { setReport(await apiRequest('/artifacts/compare', jsonRequest('POST', { baselineRunId: baseline.trim(), currentRunId: row.id, confirm: true }))); }
    catch (failure) { setError(failure.message); } finally { setBusy(false); }
  }
  return <section aria-label="Private run artifacts"><h3>Run artifacts</h3>
    <div className="header-actions">
      {artifacts.trace && <a className="secondary-button" href={`${API_BASE_URL}/artifacts/${row.id}/trace`}><Download size={16} />Download trace</a>}
      {artifacts.final && <a className="secondary-button" href={`${API_BASE_URL}/artifacts/${row.id}/final`} target="_blank" rel="noreferrer"><ScanLine size={16} />Final viewport</a>}
    </div>
    {artifacts.final && <div className="fast-fields"><label>Reference run ID<input value={baseline} onChange={event => setBaseline(event.target.value)} maxLength={36} /></label>
      <button type="button" className="secondary-button" disabled={busy || !baseline.trim()} onClick={compare}><ScanLine size={16} />Compare selected runs</button></div>}
    {error && <p role="alert">{error}</p>}
    {report && <p role="status">{report.changedPixels} of {report.totalPixels} pixels differ ({(report.changedRatio * 100).toFixed(2)}%). Visual difference, not a confirmed application bug.</p>}
  </section>;
}
