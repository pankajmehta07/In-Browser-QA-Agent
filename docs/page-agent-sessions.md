# Durable Page Agent sessions

Slice 13 adds opt-in, single-operator anonymous discovery and draft generation.
It does not execute drafts, publish plans, import historical prototype records,
authenticate on target websites, or permit submissions. Those capabilities need
their own reviewed authorization and compatibility work. Existing CLI, saved
plans, scans and published graph references are unchanged.

The dependent [workspace slice](page-agent-workspace.md) adds editing, anonymous
unsaved trials and restricted lossless publication; it does not enable target writes.

## Setup and API

Apply migration 0011 explicitly on a reviewed database. API startup never runs
migrations. Enable the background worker and `ENABLE_PAGE_AGENT`; configure
`AGENT_ALLOWED_ORIGINS`, `TARGET_APP_URL`, and the existing strong operator token.
Owned literal-loopback fixtures additionally need `AGENT_ALLOW_LOOPBACK=true`.
The worker runs in Linux Docker/WSL, consistent with existing background jobs.
Defaults remain disabled. The development gateway forwards only the fixed local
backend and private server-side operator token, never browser-supplied credentials.

- `GET /page-agent/configuration`: readiness and redacted operator target.
- `POST /page-agent`: `goal`, `mode` (`legacy` or `llm`), `confirmPageRead`,
  `allowAI` (required only for LLM mode), optional existing bounded `options`.
  Supply `Idempotency-Key` and the exact returned `Expected-Target` header.
  Queue admission and session creation are one transaction; submission does not
  run a browser in the API request.
- `GET /page-agent` and `GET /page-agent/{id}`: scoped status, drafts, diagnostics,
  token consumption and observation/transition summaries. Private snapshots,
  navigation queries, raw names, selectors and option values are not returned.
- `POST /page-agent/{id}/cancel`: `{ "confirm": true }`; retains saved evidence.
- `POST /page-agent/{id}/resume`: `{ "confirm": true,
  "acknowledgeUncertain": false }`. Interrupted/partial sessions resume at most
  three times. An uncertain browser action requires explicit acknowledgment;
  that action is not replayed. Provider cooldowns still apply. Session deadlines
  are wall-clock deadlines from admission and are never reset by resume or waits.

No arbitrary URL, selector, storage state, POST dependency or write consent is
accepted. The origin allowlist is operator-owned; public accessibility does not
authorize testing mutations. GET-only transport cannot prove a remote server is
side-effect-free: use authorized staging sites and network-isolated workers.

## Modes and checkpoints

Legacy mode performs bounded deterministic goal-relevant navigation/form-option
inspection, then creates observed-heading smoke drafts with explicit checks-only
advisories. It makes zero provider calls; it does not infer business requirements
or claim functional coverage. LLM mode uses the same deterministic inspection
policy, optionally proposes up to three model exploration decisions, generates
one bounded batch of up to five cases, and optionally critiques that batch.
The Critic is advisory and cannot clear grounding errors or authorize execution.
An original user goal is a requirement reference, not proof that a model's exact
assertion accurately reflects that requirement. Hypotheses still require review.

Each successful observation is committed before its edge; relational foreign
keys prevent edges to absent snapshots. Snapshots and edges are immutable through
the store. Session checkpoints use optimistic revisions plus the live queue lease;
cancelled/expired owners cannot overwrite evidence. Initial navigation, branch
restoration, failed attempts and recovery use the same persisted action allowance.
The action journal is saved before dispatch, marked immediately before browser
interaction and completed only after destination evidence and edge checkpoints.
A lost browser outcome remains uncertain rather than being retried automatically.

Malformed Explorer output checkpoints one correction before requesting it, at
most three corrective requests per session. Provider failure during correction
retains that exact compacted payload. Stale controls are re-observed at most three
times; no invented selectors or silent permission transfer. Planning and critique
have separate persisted stages: retrying one does not redo exploration or earlier
model stages. No provider wait loop holds an open browser after a failed request.

All model calls use existing shared models, temperature zero, deterministic
grounding, a total 18 KB request ceiling and the existing daily ledger. Session
and Explorer-half reservations are inside the same PostgreSQL transaction as the
daily reservation. Settlement adjusts both exactly once. Crashed/unsettled calls
conservatively retain their reservations. This is accounting, not guaranteed
model determinism or sufficient quota for every requested case. Evidence-fingerprint
caches are versioned and session-scoped; no semantic cross-conversation retrieval.

Private evidence is bounded to 512 KiB per observation and 8 MiB per session,
with a 1 MiB session checkpoint ceiling; oversized evidence stops rather than
being silently interpreted. Inventory and prompt omissions remain explicit.
Partial results, blocked infrastructure and unconfirmed expectations are not
confirmed application bugs. Generated cases have not been executed, even when
draft generation finishes. There is no held-out generalization result yet.

Tests use disposable PostgreSQL databases, mocked provider responses and owned
Chromium fixtures. No live model quota, external write probe, production migration
or existing user record is involved.
