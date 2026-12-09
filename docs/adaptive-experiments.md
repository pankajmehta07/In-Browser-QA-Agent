# Scoped state-aware experiments

Slice 15 adds an opt-in adaptive trial path without changing legacy discovery,
published plans or the default backend. Enable both `ENABLE_PAGE_AGENT` and
`ENABLE_ADAPTIVE_AGENT` only on an authorized staging worker. All origins must
also belong to the operator's exact `AGENT_ALLOWED_ORIGINS` allowlist. No new
models, token ceilings, external CI probes or automatic backend cutover are added.

The Run draft dialog offers State-aware trial when enabled. The explicit scope
contains navigation/API origins, optional exact read-only POST rules, optional
exact creation POST rules and optional use of an existing encrypted target
session. `browse` cannot contain creation rules. `workflow` alone grants no
requests. Existing-record edits/deletes, credential entry, uploads, payments,
messaging and unobserved/ambiguous controls remain protected. Saved authentication
uses the existing encrypted setup, exact-origin validation and expiration rules;
it never sends credentials to a model or foreign dependency.

Example scope for an owned staging fixture:

```json
{
  "version": 1,
  "profile": "workflow",
  "navigationOrigins": ["https://staging.example"],
  "apiOrigins": [],
  "readPosts": [],
  "writes": [{
    "endpoint": "https://staging.example/api/items",
    "payload": {"name": "Disposable QA sample"},
    "purpose": "create"
  }],
  "useSavedSession": false
}
```

The operator must know that declared creation/read endpoints really have the
specified staging semantics. A URL, HTTP method or model opinion cannot prove
that. This is not authorization to probe arbitrary third-party endpoints.
Rules require exact query-free endpoints and exact JSON or URL-encoded payloads;
duplicate form fields, credentials and unsupported bodies are refused. The
original wire encoding is preserved. No arbitrary GraphQL or POST exception is
inferred. Only a freshly validated form interaction arms one exact request;
background requests and unmatched payloads are blocked, even in workflow mode.
Permits are consumed before transport and never retried automatically.

All requests use DNS-pinned transport with private-address validation at every
destination. GET/HEAD redirects are bounded to ten hops within the declared
scope. POST redirects are not followed: a server may already have changed data,
so the outcome remains uncertain. Cookies are forwarded only for an explicitly
approved saved session on the original exact origin; Authorization headers,
foreign cookies and target Set-Cookie responses are not replayed. Dependencies
outside the declared scope are blocked rather than assumed public/safe.

An adaptive job pins an immutable test intent and digest derived from the
reviewed draft, including expected outcomes and concrete data. It resolves exact
semantic names/roles against fresh observations before every step and observes
after each action, option change and submission. Up to three counted rebinding
attempts can refresh missing evidence; no model call, new action, guessed selector,
scope expansion or weakened assertion is permitted. Ambiguity stays blocked.
Existing published plans retain their deterministic execution path.

Future record outcomes use an observed list/table container and a concrete exact
record name, not a fabricated future selector. A creation response is evidence,
not proof of fixture ownership. This version deliberately grants no record-edit
or cleanup authority from a matching name or response receipt. Independent
fixture ownership and broader autonomous v3 discovery remain follow-on work;
this slice is a bounded state-aware execution path, not universal website support.

Each initial navigation, action, assertion and recovery reserves the existing
action allowance through the fenced session journal. Destination observations
precede persisted transitions. Provider budgets are unchanged; runtime binding
makes zero model calls. Cancellation keeps the last saved checkpoint. Interrupted
adaptive experiments cannot resume/replay; a new experiment requires new explicit
confirmation. Results include permitted-request digests, status/response digests,
blocked dependencies and authentication diagnostics, never raw bodies/cookies.
Hypothesis failures remain experimental, not confirmed application bugs.

API: `POST /page-agent/{session}/cases/{case}/adaptive` with confirmation,
`expectedRevision`, `authorization` and `Idempotency-Key`. Admission and immutable
evidence pinning are atomic; conflicting keys/revisions cannot create a second
operation. Existing edit, basic trial and publication endpoints are unchanged.
All validation/browser/database tests use owned fixtures; no external write was
performed during integration.
