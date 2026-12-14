import React, { useEffect, useRef, useState } from 'react';
import { Check, Play, Send, StopCircle } from 'lucide-react';
import { apiRequest, jsonRequest } from './api.js';

function NativeCliInputValue({ sessionId, inputRef, fallback, live }) {
  const [input, setInput] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const revealController = useRef(null);
  useEffect(() => {
    revealController.current?.abort();
    setInput(null); setError(''); setBusy(false);
    if (!live || !sessionId || !inputRef) return undefined;
    const controller = new AbortController();
    setBusy(true);
    apiRequest(`/agent/sessions/${sessionId}/cli-inputs/${inputRef}`, {
      ...jsonRequest('POST', { revealSensitive: false }), cache: 'no-store', signal: controller.signal,
    }).then(value => {
      if (!controller.signal.aborted) setInput(value);
    }).catch(failure => {
      if (!controller.signal.aborted) setError(failure.message);
    }).finally(() => {
      if (!controller.signal.aborted) setBusy(false);
    });
    return () => { controller.abort(); revealController.current?.abort(); };
  }, [sessionId, inputRef, live]);
  useEffect(() => {
    const hide = () => {
      revealController.current?.abort(); setBusy(false);
      setInput(current => current?.sensitive ? { sensitive: true } : current);
    };
    window.addEventListener('blur', hide);
    return () => window.removeEventListener('blur', hide);
  }, []);
  async function reveal() {
    if (busy) return;
    if (input?.value !== undefined) { setInput({ sensitive: true }); return; }
    const controller = new AbortController();
    revealController.current = controller;
    setBusy(true); setError('');
    try {
      const value = await apiRequest(`/agent/sessions/${sessionId}/cli-inputs/${inputRef}`, {
        ...jsonRequest('POST', { revealSensitive: true }), cache: 'no-store', signal: controller.signal,
      });
      if (!controller.signal.aborted) setInput(value);
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure.message);
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }
  if (!live || !sessionId || !inputRef) return <span>{fallback ?? '[private input]'}</span>;
  return <span>
    <span>{input?.value ?? (busy ? 'Loading input...' : '[private input]')}</span>
    {input?.sensitive && <button type="button" className="secondary-button" disabled={busy}
      aria-pressed={input.value !== undefined} onClick={reveal}>{input.value !== undefined ? 'Hide' : 'Reveal'}</button>}
    {error && <span role="alert">{error}</span>}
  </span>;
}

export function NativeCliReview({ pending, busy, onRespond }) {
  const [feedback, setFeedback] = useState('');
  const [override, setOverride] = useState(false);
  const rejected = pending.review.status === 'rejected';
  const respond = decision => onRespond({ decision, feedback, planDigest: pending.planDigest, overrideRejected: override });
  return <div className="pa-prompt">
    <strong>CLI plan review: {pending.review.status}</strong>
    <p>{pending.review.reason}</p>
    <ul>{pending.review.issues.map((issue, index) => <li key={index}>{issue}</li>)}</ul>
    <p className="pa-muted">Input values are available only during this live CLI run. Sensitive fields require Reveal; saved history remains redacted.</p>
    <ol>{pending.steps.map((step, index) => <li key={index}><b>{step.action}</b> {step.target}{step.action === 'type' ?
      <>: <NativeCliInputValue sessionId={pending.sessionId} inputRef={step.inputRef} fallback={step.value} live /></> :
      step.value ? `: ${step.value}` : ''}</li>)}</ol>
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
      {session.nativeRecovery && <div role="status">
        <strong>{({
          replanning: 'Recovering: observing and replanning',
          awaiting_approval: 'Recovery plan awaiting approval',
          executing: 'Executing approved recovery plan',
          resumed: 'Execution resumed after recovery',
          finished: 'Recovery ended; see final outcome',
          exhausted: 'Recovery limit reached',
          stopped: 'Recovery stopped',
        })[session.nativeRecovery.status]}</strong>
        <p>{session.nativeRecovery.attempts} / {session.nativeRecovery.limit} recovery attempts used. {session.nativeRecovery.message}</p>
      </div>}
      {session.nativeFailure && <dl>
        <dt>Failed stage</dt><dd>{session.nativeFailure.stage}</dd>
        <dt>Diagnostic</dt><dd>{session.nativeFailure.code} ({session.nativeFailure.errorType})</dd>
        {session.nativeFailure.responseIssues?.length > 0 && <>
          <dt>Response format issues</dt><dd><ul>{session.nativeFailure.responseIssues.map((issue, index) =>
            <li key={index}>{issue.field}: {issue.code}</li>)}</ul></dd>
        </>}
        <dt>Recommended action</dt><dd>{session.nativeFailure.recommendation}</dd>
      </dl>}
      {session.nativeResponseFailures?.length > 0 && <details>
        <summary>Rejected AI responses</summary>
        <ul>{session.nativeResponseFailures.map((failure, index) => <li key={index}>
          <strong>{failure.code}</strong>: {failure.message}<p>{failure.recommendation}</p>
        </li>)}</ul>
      </details>}
      {(session.blockedRequests || []).length > 0 && <details><summary>Blocked requests ({session.blockedRequests.length})</summary><ul>{session.blockedRequests.map((request, index) => <li key={index}>{request.method} {request.url}: {request.reason}</li>)}</ul></details>}
      {session.uncertainAction && <p role="alert">Action completion is uncertain. Inspect the website before starting another run.</p>}
      {(session.uncertainAction || session.pendingAction) && !['queued', 'running', 'waiting_for_user', 'waiting_for_provider'].includes(session.status) &&
        (session.scopeAcknowledgement || acknowledged === session.id ? <p role="status">Inspection acknowledged. The previous action will not be replayed.</p> :
          <div className="pa-prompt">
            <label className="pa-check"><input type="checkbox" checked={inspected === session.id} onChange={event => setInspected(event.target.checked ? session.id : '')} />I inspected the website and reconciled this action.</label>
            <button type="button" className="secondary-button" disabled={busy || inspected !== session.id} onClick={acknowledge}><Check size={16} />Acknowledge inspection</button>
            {error && <p role="alert">{error}</p>}
          </div>)}
      <p className="pa-muted">Live input values are not saved. Passwords and other sensitive inputs remain masked until Reveal is selected.</p>
      <ol>{session.nativeActions.map((action, index) => <li key={index}><strong>{action.action} {action.target}</strong>
        {action.action === 'type' && <p>Input: <NativeCliInputValue key={action.inputRef || session.id} sessionId={session.id} inputRef={action.inputRef} fallback={action.value}
          live={['running', 'waiting_for_user'].includes(session.status)} /></p>}
        <p>{action.status}{action.duration_ms != null ? ` · ${action.duration_ms} ms` : ''}</p>{action.diagnostic && <p>{action.diagnostic}</p>}</li>)}</ol>
    </section>
  </div>;
}
