import React, { useState } from 'react';
import { Check, Play, Send, StopCircle } from 'lucide-react';
import { apiRequest, jsonRequest } from './api.js';

export function NativeCliReview({ pending, busy, onRespond }) {
  const [feedback, setFeedback] = useState('');
  const [override, setOverride] = useState(false);
  const rejected = pending.review.status === 'rejected';
  const respond = decision => onRespond({ decision, feedback, planDigest: pending.planDigest, overrideRejected: override });
  return <div className="pa-prompt">
    <strong>CLI plan review: {pending.review.status}</strong>
    <p>{pending.review.reason}</p>
    <ul>{pending.review.issues.map((issue, index) => <li key={index}>{issue}</li>)}</ul>
    <ol>{pending.steps.map((step, index) => <li key={index}><b>{step.action}</b> {step.target}{step.value ? `: ${step.value}` : ''}</li>)}</ol>
    {rejected && <label className="pa-check"><input type="checkbox" checked={override} onChange={event => setOverride(event.target.checked)} />Override this judge rejection</label>}
    <div className="pa-prompt-actions">
      <button type="button" className="secondary-button" disabled={busy} onClick={() => respond('stop')}><StopCircle size={16} />Stop</button>
      <button type="button" className="primary-action" disabled={busy || (rejected && !override)} onClick={() => respond('approve')}><Play size={16} />Approve plan</button>
    </div>
    <label>Revision feedback<textarea rows={2} maxLength={1500} value={feedback} onChange={event => setFeedback(event.target.value)} /></label>
    <button type="button" className="secondary-button" disabled={busy || !feedback.trim()} onClick={() => respond('revise')}><Send size={16} />Request revision</button>
  </div>;
}

export function NativeCliEvidence({ session }) {
  const [inspected, setInspected] = useState('');
  const [acknowledged, setAcknowledged] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function acknowledge() {
    if (busy || inspected !== session.id) return;
    setBusy(true); setError('');
    try {
      await apiRequest('/agent/sessions/' + session.id + '/acknowledge-scope', jsonRequest('POST', {
        inspected: true, expectedUpdatedAt: session.updatedAt,
      }));
      setAcknowledged(session.id);
    } catch (failure) { setError(failure.message); } finally { setBusy(false); }
  }
  return <div className="pa-evidence-body">
    <section className="pa-evidence-section"><h2>Native CLI execution</h2>
      <p>{session.stage} · {session.actionCount} / {session.options.maxActions} actions</p>
      <p className="pa-muted">{session.currentUrl || session.targetUrl}</p>
      {session.summary && <p>{session.summary}</p>}
      {session.error && <p role="alert">{session.error}</p>}
      {session.nativeFailure && <dl>
        <dt>Failed stage</dt><dd>{session.nativeFailure.stage}</dd>
        <dt>Diagnostic</dt><dd>{session.nativeFailure.code} ({session.nativeFailure.errorType})</dd>
        <dt>Recommended action</dt><dd>{session.nativeFailure.recommendation}</dd>
      </dl>}
      {(session.blockedRequests || []).length > 0 && <details><summary>Blocked requests ({session.blockedRequests.length})</summary><ul>{session.blockedRequests.map((request, index) => <li key={index}>{request.method} {request.url}: {request.reason}</li>)}</ul></details>}
      {session.uncertainAction && <p role="alert">Action completion is uncertain. Inspect the website before starting another run.</p>}
      {(session.uncertainAction || session.pendingAction) && !['queued', 'running', 'waiting_for_user', 'waiting_for_provider'].includes(session.status) &&
        (session.scopeAcknowledgement || acknowledged === session.id ? <p role="status">Inspection acknowledged. The previous action will not be replayed.</p> :
          <div className="pa-prompt">
            <label className="pa-check"><input type="checkbox" checked={inspected === session.id} onChange={event => setInspected(event.target.checked ? session.id : '')} />I inspected the website and reconciled this action.</label>
            <button type="button" className="secondary-button" disabled={busy || inspected !== session.id} onClick={acknowledge}><Check size={16} />Acknowledge inspection</button>
            {error && <p role="alert">{error}</p>}
          </div>)}
      <ol>{session.nativeActions.map((action, index) => <li key={index}><strong>{action.action} {action.target}</strong><p>{action.status}{action.duration_ms != null ? ` · ${action.duration_ms} ms` : ''}</p>{action.diagnostic && <p>{action.diagnostic}</p>}</li>)}</ol>
    </section>
  </div>;
}
