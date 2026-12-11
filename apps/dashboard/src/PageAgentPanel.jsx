import React, { useEffect, useRef, useState } from 'react';
import { Check, MessageSquare, Pencil, Play, Plus, RefreshCw, Save, Square } from 'lucide-react';
import { apiRequest, jsonRequest } from './api.js';
import VoiceInput from './VoiceInput.jsx';
import './native-page-agent.css';

const active = row => row && ['queued', 'running', 'cancelling'].includes(row.jobStatus);
const readMemory = key => { try { return sessionStorage.getItem(key) || ''; } catch { return ''; } };
const remember = (key, value) => { try { sessionStorage.setItem(key, value); } catch { /* Status remains in server history. */ } };
const readable = text => String(text || '').replaceAll('_', ' ');

function useTrackedSession(identity) {
  const [row, setRow] = useState(null), [error, setError] = useState(''), [version, setVersion] = useState(0);
  useEffect(() => {
    let disposed = false, timer;
    setRow(null); setError('');
    if (!identity) return;
    async function poll() {
      try {
        const value = await apiRequest(`/page-agent/${encodeURIComponent(identity)}`);
        if (disposed) return;
        setRow(value);
        if (active(value)) timer = setTimeout(poll, 1500);
      } catch (failure) { if (!disposed) setError(`${failure.message} Monitoring stopped; no request was resubmitted.`); }
    }
    poll();
    return () => { disposed = true; clearTimeout(timer); };
  }, [identity, version]);
  return { row, setRow, error, reconnect: () => setVersion(value => value + 1) };
}

export default function PageAgentPanel({ Dialog, onPublished }) {
  const [configuration, setConfiguration] = useState(null), [sessions, setSessions] = useState([]);
  const [goal, setGoal] = useState(''), [mode, setMode] = useState('legacy'), [critic, setCritic] = useState(false);
  const [identity, setIdentity] = useState(() => readMemory('browserqa.agent.session'));
  const [trialId, setTrialId] = useState(() => readMemory('browserqa.agent.trial'));
  const [refineId, setRefineId] = useState(() => readMemory('browserqa.agent.refinement'));
  const [feedback, setFeedback] = useState(''), [allowRefine, setAllowRefine] = useState(false);
  const [changeGoal, setChangeGoal] = useState(false), [nextGoal, setNextGoal] = useState(''), [messages, setMessages] = useState([]);
  const [trials, setTrials] = useState([]), [consent, setConsent] = useState(null), [editText, setEditText] = useState('');
  const [adaptiveTrial, setAdaptiveTrial] = useState(false), [scopeText, setScopeText] = useState('');
  const [busy, setBusy] = useState(false), [error, setError] = useState(''), [notice, setNotice] = useState('');
  const working = useRef(false), appliedRefinement = useRef(''), source = useTrackedSession(identity), trial = useTrackedSession(trialId), refinement = useTrackedSession(refineId);
  const row = source.row, running = active(row) || active(trial.row) || active(refinement.row);
  const belongs = trial.row?.trialOf?.sessionId === identity;
  const feedbackBelongs = refinement.row?.refineOf?.sessionId === identity;

  async function perform(action) {
    if (working.current) return;
    working.current = true; setBusy(true); setError(''); setNotice('');
    try { await action(); } catch (failure) { setError(failure.message); }
    finally { working.current = false; setBusy(false); }
  }
  async function refresh() {
    const config = await apiRequest('/page-agent/configuration');
    setConfiguration(config);
    if (config.enabled) setSessions(await apiRequest('/page-agent'));
  }
  useEffect(() => {
    let disposed = false;
    apiRequest('/page-agent/configuration').then(async config => {
      if (disposed) return;
      setConfiguration(config);
      if (config.enabled) { const values = await apiRequest('/page-agent'); if (!disposed) setSessions(values); }
    }).catch(failure => { if (!disposed) setError(failure.message); });
    return () => { disposed = true; };
  }, []);
  useEffect(() => {
    let disposed = false;
    setTrials([]);
    if (identity && row && !active(row)) apiRequest(`/page-agent/${identity}/trials`)
      .then(values => { if (!disposed) setTrials(values); }).catch(failure => { if (!disposed) setError(failure.message); });
    return () => { disposed = true; };
  }, [identity, row?.jobStatus, trial.row?.jobStatus]);
  useEffect(() => {
    if (feedbackBelongs && refinement.row.stage === 'applied' && appliedRefinement.current !== refineId) {
      appliedRefinement.current = refineId; source.reconnect();
    }
  }, [feedbackBelongs, refinement.row?.stage, refineId]);
  useEffect(() => {
    let disposed = false;
    setMessages([]);
    if (identity && row) apiRequest(`/page-agent/${identity}/messages`).then(values => { if (!disposed) setMessages(values); })
      .catch(failure => { if (!disposed) setError(failure.message); });
    return () => { disposed = true; };
  }, [identity, row?.revision, refinement.row?.stage]);

  function select(value) {
    setIdentity(value); remember('browserqa.agent.session', value); setError(''); setNotice('');
  }
  function requestDiscovery(event) {
    event.preventDefault();
    setError('');
    setConsent({ kind: 'create', key: crypto.randomUUID(), target: configuration.target,
      body: { goal: goal.trim(), mode, confirmPageRead: true, allowAI: mode === 'llm',
              options: { profile: critic ? 'planner_critic' : 'planner_only' } } });
  }
  function caseAction(kind, entry) {
    setError('');
    setFeedback(''); setAllowRefine(false); setChangeGoal(false); setNextGoal(row.goal);
    setAdaptiveTrial(false);
    setScopeText(JSON.stringify({ version: 1, profile: 'browse', navigationOrigins: [new URL(row.target).origin],
      apiOrigins: [], readPosts: [], writes: [], useSavedSession: false }, null, 2));
    if (kind === 'edit') setEditText(JSON.stringify(entry.draft, null, 2));
    setConsent({ kind, id: row.id, revision: row.revision, caseId: entry.id, key: crypto.randomUUID(), name: entry.draft.name });
  }
  async function confirm() {
    if (consent.kind === 'create') {
      const options = jsonRequest('POST', consent.body);
      options.headers = { ...options.headers, 'Idempotency-Key': consent.key, 'Expected-Target': consent.target };
      const created = await apiRequest('/page-agent', options);
      select(created.id); source.setRow(created); setConsent(null);
      setNotice('Discovery queued.'); await refresh(); return;
    }
    const path = `/page-agent/${consent.id}/cases/${encodeURIComponent(consent.caseId)}`;
    const body = { confirm: true, expectedRevision: consent.revision };
    if (consent.kind === 'refine') {
      if (!allowRefine || !feedback.trim()) throw new Error('Enter feedback and confirm AI refinement.');
      const options = jsonRequest('POST', { ...body, message: feedback.trim(), allowAI: true,
        ...(changeGoal ? { goal: nextGoal.trim(), confirmGoalChange: true } : {}) });
      options.headers['Idempotency-Key'] = consent.key;
      const child = await apiRequest(path + '/refine', options);
      setRefineId(child.id); remember('browserqa.agent.refinement', child.id); refinement.setRow(child);
      setConsent(null); setNotice('Feedback queued against the selected draft. No browser execution was requested.'); return;
    }
    if (consent.kind === 'edit') {
      let draft;
      try { draft = JSON.parse(editText); } catch { throw new Error('Draft definition must be valid JSON. Your changes are retained.'); }
      const updated = await apiRequest(path, jsonRequest('PUT', { ...body, draft }));
      source.setRow(updated); setConsent(null); setNotice('Draft updated. Previous trial results and published tests are unchanged.'); return;
    }
    if (consent.kind === 'publish') {
      await apiRequest(path + '/publish', jsonRequest('POST', body));
      setConsent(null); setNotice('Reviewed test saved to Test Library. It has not been run.');
      await onPublished?.(); return;
    }
    const options = jsonRequest('POST', body);
    if (adaptiveTrial) {
      let authorization;
      try { authorization = JSON.parse(scopeText); } catch { throw new Error('Authorization scope must be valid JSON.'); }
      options.body = JSON.stringify({ ...body, authorization });
    }
    options.headers['Idempotency-Key'] = consent.key;
    const created = await apiRequest(path + (adaptiveTrial ? '/adaptive' : '/trial'), options);
    setTrialId(created.id); remember('browserqa.agent.trial', created.id); trial.setRow(created);
    setConsent(null); setNotice('Experimental trial queued without saving a test.');
  }
  async function stop(value, tracked) {
    const updated = await apiRequest(`/page-agent/${value.id}/cancel`, jsonRequest('POST', { confirm: true }));
    tracked.setRow(updated); tracked.reconnect();
  }
  async function resume() {
    const updated = await apiRequest(`/page-agent/${row.id}/resume`, jsonRequest('POST',
      { confirm: true, acknowledgeUncertain: consent?.kind === 'resume' }));
    source.setRow(updated); source.reconnect(); setConsent(null);
  }

  return <section className="agent-workspace" aria-label="Page Agent workspace">
    <header className="page-header"><h1>Page Agent</h1><button className="secondary-button" disabled={busy} onClick={() => perform(refresh)}><RefreshCw size={16} />Refresh</button></header>
    {error && !consent && <p role="alert" className="error-banner">{error}</p>}
    {notice && <p role="status" className="fast-notice">{notice}</p>}
    {!configuration?.ready && <p role="status">{configuration?.enabled ? configuration.reason || 'Checking authorized target...' : 'Page Agent is disabled in the service configuration.'}</p>}
    <div className="agent-columns">
      <aside className="agent-conversations" aria-label="Conversations">
        <h2>Conversations</h2>
        <button className="secondary-button" onClick={() => select('')} disabled={busy}><Plus size={16} />New conversation</button>
        <ul>{sessions.filter(item => !['trial', 'adaptive', 'refinement'].includes(item.operation)).map(item => <li key={item.id}>
          <button aria-pressed={identity === item.id} className="agent-conversation secondary-button" onClick={() => select(item.id)}><strong>{item.goal}</strong><span>{readable(item.jobStatus)} / {item.caseCount} drafts</span></button>
        </li>)}</ul>
        {!sessions.length && <p>No saved conversations.</p>}
      </aside>
      <div className="agent-content">
        {!identity && <form className="agent-goal fast-fields" onSubmit={requestDiscovery}>
          <label>Testing goal<textarea aria-label="Testing goal" required maxLength={2000} value={goal} onChange={event => setGoal(event.target.value)} /></label>
          <VoiceInput disabled={busy || running} onApply={setGoal} />
          <fieldset className="agent-mode"><legend>Mode</legend>{[['legacy', 'Legacy'], ['llm', 'LLM']].map(([value, label]) => <label key={value}><input type="radio" name="agent-mode" value={value} checked={mode === value} onChange={() => setMode(value)} />{label}</label>)}</fieldset>
          {mode === 'llm' && <label className="fast-checkbox"><input type="checkbox" checked={critic} onChange={event => setCritic(event.target.checked)} />Advisory critique</label>}
          <p className="agent-target">{configuration?.target || 'No authorized target'}</p>
          <button disabled={busy || !configuration?.ready || !goal.trim()}><Play size={16} />Discover tests</button>
        </form>}
        {source.error && <p role="alert">{source.error}<button className="secondary-button" onClick={source.reconnect}><RefreshCw size={16} />Reconnect</button></p>}
        {identity && !row && !source.error && <p role="status">Loading conversation...</p>}
        {row && <>
          <section className="agent-progress" aria-label="Discovery progress">
            <h2>{row.goal}</h2><p className="agent-target">{row.target}</p>
            <div className="agent-status"><span className="status-badge" data-state={row.jobStatus}>{readable(row.jobStatus)}</span><span>{readable(row.stage)}</span><span>{row.actionCount} / {row.options.maxActions} actions</span><span>{row.budgetTokens.toLocaleString()} tokens</span></div>
            {row.reason && <p>{readable(row.reason)}</p>}
            {active(row) && <button className="secondary-button" disabled={busy} onClick={() => perform(() => stop(row, source))}><Square size={16} />Stop discovery</button>}
            {!active(row) && row.status !== 'completed' && <button className="secondary-button" disabled={busy} onClick={() => row.journal && ['reserved', 'dispatched'].includes(row.journal.status)
              ? setConsent({ kind: 'resume' }) : perform(resume)}><Play size={16} />Continue discovery</button>}
            {!!row.questions?.length && <ul>{row.questions.map((text, index) => <li key={index}>{text}</li>)}</ul>}
            <details><summary>Observation diagnostics ({row.states?.length || 0})</summary><ul>{row.states?.map(state => <li key={state.id}><strong>{state.title || state.url}</strong><pre>{JSON.stringify(state.metadata, null, 2)}</pre></li>)}</ul><pre>{JSON.stringify(row.evidenceDiagnostics || [], null, 2)}</pre></details>
            <details><summary>Activity and model usage</summary><ol>{row.events?.map((event, index) => <li key={index}>{readable(event.code)} / {event.stage}</li>)}</ol><pre>{JSON.stringify(row.usage, null, 2)}</pre></details>
            {!!messages.length && <section aria-label="Conversation feedback"><h3>Feedback</h3><ol>{messages.map((message, index) => <li key={index}><strong>{message.role === 'user' ? 'You' : 'Agent'}</strong><p>{message.content}</p></li>)}</ol></section>}
            {feedbackBelongs && <section aria-label="Draft refinement"><h3>Draft refinement</h3><p>{readable(refinement.row.jobStatus)} / {readable(refinement.row.reason)}</p>
              {refinement.error && <p role="alert">{refinement.error}</p>}
              {refinement.row.refinement?.summary && <p>{refinement.row.refinement.summary}</p>}
              {active(refinement.row) && <button className="secondary-button" disabled={busy} onClick={() => perform(() => stop(refinement.row, refinement))}><Square size={16} />Stop refinement</button>}
              {!active(refinement.row) && refinement.row.status === 'partial' && <button className="secondary-button" disabled={busy} onClick={() => perform(async () => {
                await apiRequest(`/page-agent/${refineId}/resume`, jsonRequest('POST', { confirm: true, acknowledgeUncertain: false })); refinement.reconnect();
              })}><RefreshCw size={16} />Continue refinement</button>}
            </section>}
          </section>
          <section className="agent-drafts" aria-label="Draft tests"><h2>Draft tests <span>{row.cases?.length || 0}</span></h2>
            {!row.cases?.length && <p>No grounded drafts are available yet.</p>}
            {row.cases?.map(entry => {
              const evidence = belongs && trial.row.trialOf.caseId === entry.id && trial.row.trialOf.revision === row.revision
                ? trial.row : trials.find(value => value.trialOf?.caseId === entry.id && value.trialOf.revision === row.revision);
              return <article key={entry.id} className="agent-draft">
              <div className="agent-draft-heading"><h3>{entry.draft.name}</h3><span className="status-badge" data-state={entry.status}>{readable(entry.status)}</span></div>
              <p>{entry.draft.expected}</p><p className="agent-basis">{readable(entry.draft.expectationSource)} / {evidence?.trialResult ? `Experimental trial: ${evidence.trialResult.status}` : 'Not executed'}</p>
              <div className="agent-draft-actions">
                <button disabled={busy || running} onClick={() => caseAction('trial', entry)}><Play size={16} />Run draft</button>
                <button className="secondary-button agent-icon" aria-label={`Edit ${entry.draft.name}`} title="Edit draft" disabled={busy || running} onClick={() => caseAction('edit', entry)}><Pencil size={17} /></button>
                <button className="secondary-button agent-icon" aria-label={`Refine ${entry.draft.name}`} title="Refine draft" disabled={busy || running} onClick={() => caseAction('refine', entry)}><MessageSquare size={17} /></button>
                <button className="secondary-button agent-icon" aria-label={`Save ${entry.draft.name} to Test Library`} title="Save to Test Library" disabled={busy || running} onClick={() => caseAction('publish', entry)}><Save size={17} /></button>
              </div>
              <details><summary>Steps and review</summary><pre>{JSON.stringify(entry.draft, null, 2)}</pre>
                {!!entry.errors?.length && <ul>{entry.errors.map((text, index) => <li key={index}>{text}</li>)}</ul>}
                <ul>{entry.advisories?.map(item => <li key={item.code}>{item.message}</li>)}</ul>
                {entry.critic && <pre>{JSON.stringify(entry.critic, null, 2)}</pre>}
              </details>
            </article>; })}
          </section>
          <section aria-label="Draft trial evidence" className="agent-trial"><h2>Trial evidence</h2>
            {trial.error && <p role="alert">{trial.error}<button className="secondary-button" onClick={trial.reconnect}><RefreshCw size={16} />Reconnect trial</button></p>}
            {belongs && <><p>{readable(trial.row.jobStatus)} / {trial.row.trialResult?.status || 'pending'} / experimental</p>
              {active(trial.row) && <button className="secondary-button" disabled={busy} onClick={() => perform(() => stop(trial.row, trial))}><Square size={16} />Stop trial</button>}
              <ol>{trial.row.trialResult?.steps?.map((step, index) => <li key={index}><strong>{readable(step.action)}: {step.target}</strong><p>{step.status} / {step.actual}</p></li>)}</ol>
              {trial.row.reason && <p>{readable(trial.row.reason)}</p>}</>}
            <ul>{trials.map(item => <li key={item.id}><button className="secondary-button" onClick={() => { setTrialId(item.id); remember('browserqa.agent.trial', item.id); }}><Check size={16} />Trial {item.id.slice(0, 8)} / {item.trialResult?.status || item.jobStatus}</button></li>)}</ul>
            {!belongs && !trials.length && <p>No recorded trials.</p>}
          </section>
        </>}
      </div>
    </div>
    {consent && <Dialog title={consent.kind === 'create' ? 'Authorize discovery' : consent.kind === 'trial' ? 'Run unsaved draft' : consent.kind === 'publish' ? 'Save reviewed test' : consent.kind === 'resume' ? 'Review uncertain action' : consent.kind === 'refine' ? 'Refine draft' : 'Edit draft'}
      busy={busy} onCancel={() => { setConsent(null); setError(''); }} onConfirm={() => perform(consent.kind === 'resume' ? resume : confirm)}>
      {consent.kind === 'create' && <><p>{consent.target}</p><p>Anonymous, same-origin read-only inspection. No credentials, submissions or external writes.</p>{consent.body.allowAI && <p>Redacted DOM evidence and your goal will be sent to the configured AI provider within the existing token limits.</p>}</>}
      {consent.kind === 'trial' && <><p>{consent.name}</p><p>No Test Library entry is created. Unconfirmed outcomes do not establish application bugs.</p>
        {configuration?.adaptiveEnabled && <label className="fast-checkbox"><input type="checkbox" checked={adaptiveTrial} onChange={event => setAdaptiveTrial(event.target.checked)} />State-aware trial</label>}
        {adaptiveTrial ? <><p>Authorize the declared origins, field changes and exact request payloads below. Declared creation requests may change staging data. Existing-record edits, payments and messaging remain protected.</p>
          <label className="agent-edit-label">Authorization scope<textarea className="agent-json" value={scopeText} onChange={event => setScopeText(event.target.value)} spellCheck={false} /></label></>
          : <p>Anonymous read-only inspection only. No target submissions are permitted.</p>}</>}
      {consent.kind === 'publish' && <><p>{consent.name}</p><p>Confirm the expected outcome and exact steps. Publication creates a reviewed Test Library definition; it does not execute it. Unsupported or ambiguous targets remain blocked.</p></>}
      {consent.kind === 'resume' && <p>The previous browser action has an uncertain outcome. Confirm you have inspected the website state. That action will not be automatically replayed.</p>}
      {consent.kind === 'edit' && <label className="agent-edit-label">Draft definition<textarea className="agent-json" value={editText} onChange={event => setEditText(event.target.value)} spellCheck={false} /></label>}
      {consent.kind === 'refine' && <div className="fast-fields"><p>{consent.name}</p>
        <label>Changes requested<textarea maxLength={2000} value={feedback} onChange={event => setFeedback(event.target.value)} /></label>
        <VoiceInput disabled={busy} onApply={setFeedback} />
        <label className="fast-checkbox"><input type="checkbox" checked={allowRefine} onChange={event => setAllowRefine(event.target.checked)} />Allow AI refinement</label>
        <p>Use this conversation's saved evidence and remaining token allowance. Published tests and authorization stay unchanged. No browser test will run.</p>
        <label className="fast-checkbox"><input type="checkbox" checked={changeGoal} onChange={event => setChangeGoal(event.target.checked)} />Change conversation goal</label>
        {changeGoal && <label>New conversation goal<textarea maxLength={2000} value={nextGoal} onChange={event => setNextGoal(event.target.value)} /></label>}
      </div>}
      {error && <p role="alert" className="error-banner">{error}</p>}
    </Dialog>}
  </section>;
}
