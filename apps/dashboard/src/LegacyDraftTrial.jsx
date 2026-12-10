import React, { useEffect, useRef, useState } from "react";
import { Play } from "lucide-react";
import { apiRequest, jsonRequest } from "./api.js";
import { DraftRunResult } from "./AgentV2Evidence.jsx";

export function LegacyDraftTrial({ session, testCase, disabled, children }) {
  const [review, setReview] = useState(null), [job, setJob] = useState(null);
  const [busy, setBusy] = useState(false), [error, setError] = useState(""), [authorized, setAuthorized] = useState(false);
  const dialog = useRef(null), requestId = useRef(null);
  useEffect(() => {
    if (!review) return;
    const previous = document.activeElement;
    dialog.current.showModal();
    return () => previous?.focus();
  }, [review]);
  async function run() {
    setBusy(true); setError("");
    try {
      const queued = await apiRequest(`/agent/sessions/${session.id}/cases/${testCase.id}/run-draft`, jsonRequest("POST", {
        reviewed: true, reviewedDraft: review, requestId: requestId.current, allowWrites: authorized,
      }));
      setJob(queued); setReview(null);
    } catch (failure) { setError(failure.message); } finally { setBusy(false); }
  }
  return <>
    <div className="pa-case-actions pa-draft-toolbar" role="group" aria-label={`Actions for ${testCase.name}`}>
    <button type="button" className="primary-action" title="Run draft without saving to Test Library" disabled={disabled || busy || testCase.status !== "ready"} onClick={() => {
      requestId.current = crypto.randomUUID(); setReview(structuredClone(testCase)); setAuthorized(false); setError("");
    }}><Play size={15} />Run draft</button>
    {children}
    </div>
    {(job || testCase.lastDraftRun) && <DraftRunResult initialJob={job || testCase.lastDraftRun} />}
    {review && <dialog ref={dialog} className="av2-dialog" aria-label="Run legacy draft" onCancel={event => { if (busy) event.preventDefault(); else setReview(null); }}>
      <h2>Run draft</h2><h3>{review.name}</h3><p>{review.expected}</p>
      {[["Setup", "setupSteps"], ["Test", "steps"], ["Cleanup (optional)", "cleanupSteps"]].map(([label, key]) => <section key={key}>
        <strong>{label}</strong><ol>{(review[key] || []).map((step, i) => <li key={i}>{step.action} - {step.target}{step.value ? ` - ${/password|secret|token/i.test(step.target || "") ? "[private value]" : step.value}` : ""}</li>)}</ol>
      </section>)}
      <label className="av2-check"><input type="checkbox" checked={authorized} onChange={event => setAuthorized(event.target.checked)} />Authorize these reviewed browser interactions on this staging website</label>
      <p>This trial does not save a Test Library entry. Run history is retained. Website changes may remain if cleanup is omitted.</p>
      {error && <p role="alert">{error}</p>}
      <footer><button type="button" className="secondary-button" disabled={busy} onClick={() => setReview(null)}>Cancel</button>
        <button type="button" className="primary-action" disabled={busy || disabled} onClick={run}><Play size={16} />Run this draft</button></footer>
    </dialog>}
  </>;
}
