# Page Agent workspace and unsaved trials

Slice 14 connects the opt-in FastAPI dashboard to durable Page Agent sessions.
Use `VITE_DASHBOARD_BACKEND=fastapi` with the reviewed private local gateway;
the default Express dashboard and existing saved plans are unchanged. Apply
migrations through 0012 explicitly before enabling this feature. See
[session setup](page-agent-sessions.md) for the existing worker, operator-token
and exact-origin requirements. This is a single-operator staging workflow, not
hosted team isolation or unrestricted website testing.

## Workflow

Create a conversation with a testing goal and choose Legacy or LLM mode.
Legacy performs zero-provider discovery and observed smoke drafts. LLM mode
requires separate confirmation that redacted DOM evidence and the goal may be
sent to the configured provider. Advisory critique is optional. Reopening a
conversation loads its saved drafts; it does not regenerate them or call a model.
Goal-driven conversational refinement is still a separate slice, not implemented
by the JSON draft editor.

The workspace shows discovery stages, counts, omissions, provider usage and
saved draft errors/advisories. Stop requests cancellation through the existing
queue. Reconnect resumes monitoring only. Provider/correction and uncertain
discovery recovery retain the session contract; they do not automatically submit
a second job. The scope confirmation dialog uses the returned target and backend
rejects a changed operator target.

Each draft supports three independent actions:

- Edit the draft definition without changing existing trials or published tests.
  The complete versioned schema is retained; edits are validated against saved
  evidence and use an expected session revision. Stale edits return conflict
  rather than overwriting a newer draft. JSON/validation errors retain editor text.
  Edits clear obsolete critique and execution flags, not immutable observations.
- Run the pinned draft without saving anything to Test Library. This creates a
  separate durable, idempotent, explicitly confirmed experimental trial. Its
  case and evidence are immutable copies, so later source edits cannot change
  what ran. Trial evidence records phases, actions, predicates and actual outcomes.
- Save a reviewed supported draft to Test Library without executing it. Repeated
  publication of the exact same draft returns the existing definition, not a
  duplicate. Later edits do not silently revise it. Deleting that definition
  retains its history and publication identity; retry cannot resurrect it.

## Permissions and execution

Trials use the same anonymous pinned GET-only browser transport as discovery,
not the legacy unrestricted instruction runner. They restore the observed path,
validate live identity and permission before interactions, and re-observe after
them. Form submissions, credential/file controls, unsafe record interactions,
bindings requiring fixture ownership and unsupported targets are rejected.
No new mutation authority comes from a model verdict or an expected outcome.

Native assertions can run without publishing. Hypotheses may be tried
experimentally, but their failure is never labeled a confirmed application bug.
Changed structures or unknown outcomes produce inconclusive saved evidence,
not guessed selectors or weakened assertions. This slice does not implement
adaptive replanning, authenticated workflows or creation/cleanup of test records.

Every trial has the same bounded options as its source and a fresh explicitly
authorized experiment allowance. Navigation, restoration, checks and failed
attempts consume its persisted action budget. It makes zero provider calls and
does not raise daily/session token ceilings. The source discovery allowance is
not reset. Results retain per-trial counters rather than being merged into a
misleading single discovery total.

An action journal is saved before dispatch. Cancellation retains the last
checkpoint. An interrupted trial cannot resume or replay; inspect its evidence
and explicitly confirm a new experiment if appropriate. A failed assertion ends
the remaining case, including optional cleanup, without gaining write permission.

## Publication boundaries

Publication is an explicit, lossless conversion to the existing version-two
native plan schema, not a new selector-healing path. It requires unique,
unredacted main-frame accessible names, supported actions/option labels, a
query-free unchanged operator target, and deterministically valid reviewed
expectations. Frame-specific references, ambiguous names, unresolved hypotheses,
record bindings and unsupported conversions are rejected with an explanation.
Runtime uniqueness is still checked by the existing native executor; observed
names are not a guarantee that the application has not changed.

The library stores source session/revision/draft digest metadata. Existing
versioned definition/history triggers remain authoritative. Publication itself
does not run the browser. Subsequent library execution requires the separate
existing reviewed saved-plan consent and policy; it is not an anonymous-trial
permission bypass. Do not treat a successful experimental predicate as validated
business requirements or broad functional coverage.

## Added endpoints

- `PUT /page-agent/{id}/cases/{caseId}`: confirmation, `expectedRevision`, `draft`.
- `POST /page-agent/{id}/cases/{caseId}/trial`: confirmation, `expectedRevision`,
  `Idempotency-Key`; returns a new session/job ID.
- `GET /page-agent/{id}/trials`: scoped experiment history.
- `POST /page-agent/{id}/cases/{caseId}/publish`: confirmation and
  `expectedRevision`; atomic definition/publication record.

The existing session/status/cancel endpoints also track trials. Private DOM
snapshots and raw locators are not exposed in the dashboard. Provider and API
responses are mocked in UI tests; real browser/worker/database fixtures use owned
local pages and disposable databases, including denied writes and an intentionally
failed hypothesis. No production migrations or live provider quota are used.
