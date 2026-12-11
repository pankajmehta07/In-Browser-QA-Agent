# Page Agent exploration and outcome contracts

Applies to the local prototype's LLM-led agent. Legacy conversations, Fuse
branches and existing published plans are not migrated by these changes.

## Versions and defaults

- Agent REST version remains 2. New browser observations are version 3;
  decision prompts/cache fingerprints use prompt version 5.
- Defaults: 20 pages, 40 structural states, depth 3, 300 seconds, 60 attempted
  interactions (configurable 1-400), 50,000 session tokens, five cases per batch.
- A frame retains up to 200 controls and 50 options per native dropdown.
  Model context remains bounded to 18,000 encoded payload bytes. Schema and
  output tokens are accounted separately by the existing request estimator.
- Explorer reservations cannot exceed half the session token allowance. Daily,
  session and role charges settle atomically. Uncertain provider charges remain
  reserved. This does not guarantee enough capacity for all desired cases.

## Exploration and restart invariants

Depth is the number of interactions on the first-discovered canonical path,
not the total number of actions. Reaching one leaf does not discard other
branches. The Explorer receives the current observation and up to three earlier
frontier states, each with up to eight untried inspection controls, action
contracts, constraints and opaque option references.

Attempt identities include structural state, browser control identity, action
and value. Query strings, hash routes, tabs and different option values are not
deduplicated on the basis of a redacted URL. Snapshot IDs remain immutable;
equivalent structures can have several evidence revisions. Volatile paragraph
and status text does not create a structural state; table cells, record names,
constraints, selected/expanded/enabled states and available controls remain
meaningful. Canonical paths are retained, not replaced by later detours.

Before an interaction or path replay, the worker saves the action count and an
in-flight marker under its existing fenced lease. Failed attempts and replayed
steps consume allowance. Bootstrap/root page loads are not counted as control
interactions; the synthetic report counts root revisits separately. Replay
preflight checks the remaining allowance before starting a saved path.

A successful step checkpoints its path immediately. An observed transition's
destination is persisted before an edge is appended. A pre-dispatch
`StaleControlError` clears and checkpoints the marker, re-observes and requests
a new decision rather than guessing. At most three stale recoveries are
allowed. Other failures leave the marker uncertain; restart requires a tester
acknowledgment and does not automatically replay that interaction.

Reference enums and state/control pairing are built from the exact compacted
payload. A malformed decision gets one corrective request; at most three
corrections are allowed per session. The correction checkpoint is saved before
the request and survives provider cooldown/restart. Provider waits do not reset
action, correction, stale, elapsed-time or token accounting.

## Observation and permissions

New observations retain unnamed controls with diagnostics. Naming uses ARIA
references, associated labels, native submit/reset values and other DOM name
evidence. Nonsemantic clickables are candidates, not automatically authorized
controls. Same-origin frames and open Shadow DOM are inventoried. Closed roots,
canvas-only UI, CAPTCHA and cross-origin authenticated frames remain limitations.

Two structural samples 200 ms apart indicate settling, with a two-second bound.
This is not proof that all asynchronous content has finished. Counts before
filtering, after filtering, after caps and after model-context compaction expose
missing evidence instead of claiming complete coverage.

Modern resolution validates route, semantic identity, record context and
uniqueness. It prefers a unique test ID, associated label or role/name locator
identifying that same live node before a browser-derived path. Legacy
observations retain their original positional resolution contract. Changed
evidence never silently transfers a mutation approval.

Typeless buttons outside forms are not treated as effective submits. Safe
same-origin record links can be inspected; record mutations, ambiguous controls,
credentials and unsafe restoration remain protected. Reason codes distinguish
DOM, intent, origin, record and sensitive-name restrictions. Name matching is
supplementary, not the sole permission boundary.

Same-origin GET/HEAD redirects allow at most ten hops. Context routing checks
the first response; Chromium Fetch interception independently gates later
browser redirect requests, which Playwright context routing does not intercept.
Hosted public-address validation and credential restrictions apply before the
next hop. Cross-origin or mutation-method redirects, malformed destinations and
downloads remain blocked. Explicit read-only POST exceptions do not authorize
arbitrary POST requests or mutation redirects.

## Case quality and record outcomes

`outcomeClass` is optional and defaults to `unspecified`. Choices are
`navigation_rendering`, `native_validation`, `field_state`, and
`persistence_mutation`. Classification and critic acceptance are not evidence of
correctness or confirmation of a business requirement.

Empty substring assertions are deterministic errors. Empty value assertions
remain valid. Checks-only workflows, repeated preconditions, field echoes and
weak persistence assertions produce advisory findings beside drafts. These
findings do not force publication before an experimental run.

An optional assertion `recordOutcomeBinding` defaults to empty. It references
concrete test data (or the runtime-generated `fixture_name`) and checks exact
record visibility/absence inside an observed list/table/grid container. It does
not invent a selector for a future record and cannot grant mutation ownership.

Ownership requires collision-checked test data, a successfully completed
observed form submission, and a subsequent exact record verification. Merely
typing a name or finding an existing record does not authorize edits or cleanup.
Custom names and optional cleanup remain supported. Non-native submission
workflows lacking an observed submission contract cannot establish ownership
automatically; they need additional grounded support, not permissive guessing.

## Verification and release gates

Run the backend with a dedicated PostgreSQL test database (the credentials below
are disposable test-only values, not application credentials):

```powershell
docker run --detach --rm --name browserqa-corrections-tests --publish 127.0.0.1:55439:5432 --env POSTGRES_USER=qa --env POSTGRES_PASSWORD=qa-test-only --env POSTGRES_DB=qa_corrections postgres:17-alpine
$env:QA_TEST_DATABASE_URL = 'postgresql://qa:qa-test-only@127.0.0.1:55439/qa_corrections'
$env:QA_LIVE_DEMO = '1' # Requires the owned demo server on port 5173.
$env:QA_HEADLESS = 'true'
.\backend\.venv\Scripts\python.exe -m pytest -c backend/pytest.ini backend/tests -q -rs
node --test tests/agent-v2-ui.test.mjs tests/conversation-matching.test.mjs
npm run build -w apps/dashboard
npm run build -w apps/target-app
.\backend\.venv\Scripts\python.exe -m backend.measure_exploration
docker stop browserqa-corrections-tests
```

The measurement command uses isolated synthetic graphs and a scripted provider.
It reports coverage, request bytes/calls and restoration overhead, **not** live
model tokens, accuracy or a baseline improvement claim. No import-time module
substitution, persistent environment changes or live provider calls are used.

The existing `backend.agent_evaluation` harness retains the frozen eight-app
matrix and human-label requirement. Baseline, planner-only and planner-plus-
critic must use equal budgets, held-out applications and seeded bugs. Do not
change held-out fixtures to fit these corrections. Release remains pending
until policy/compatibility checks and human-labelled executions establish zero
unauthorized mutations, at least 80% executable held-out cases and improved bug
detection without increased false positives. Synthetic tests alone cannot meet
those quality gates.

### Local verification, November 23, 2026

- Full backend suite with isolated PostgreSQL and the owned demo enabled:
  **372 passed, 2 skipped**. The skipped checks consume live AI quota or open a
  visible browser. The existing Authlib deprecation warning remains.
- Additional targeted observation/outcome/fixture check: **18 passed**.
- Dashboard browser/conversation tests: **6 passed**, including legacy draft
  trials, modern draft trials, provider waits and desktop/mobile diagnostics.
- Dashboard and target production builds passed. The existing analysis-workbook
  chunk-size warning remains; no unrelated bundle refactor was performed.
- Synthetic exploration reached both forms in the branching fixture and all
  three branches of the hub fixture. Request/byte counts are not accuracy scores.
- The test database container was stopped after verification. Existing app
  databases, Fuse branches, published graphs and saved plan digests were not
  migrated. No live-model calls or external write probes were run.
- Held-out human-labelled release status: **not evaluated**.
