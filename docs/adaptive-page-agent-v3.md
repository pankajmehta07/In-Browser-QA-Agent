# Adaptive Page Agent v3

## Status

This is an opt-in local-prototype implementation, not a generalization release.
Choose **Adaptive testing (v3, opt-in)** in Page Agent. Existing conversations,
published v2 plans, legacy parsing, Site Analysis checks and Fuse branches retain
their existing paths. The default agent mode remains v2.

Start the project with its existing PostgreSQL service, Python backend, target
app and dashboard. Restart the backend after updating the source. In Test
Runner, **Open as adaptive testing goal** opens the same v3 composer with the
current target and instructions; it does not run or authorize anything by itself.

## Refine drafts in conversation

After generation, select a test under **Refine draft** in the conversation,
write **Draft feedback**, and send it. The speech-bubble action beside a draft
selects it and focuses that conversation input, including on mobile.

The existing planner revises only the selected draft using its current content,
previous feedback, confirmed requirements and retained DOM evidence. No new
browser exploration or execution is performed by refinement. Requests use the
same token ceilings, provider cooldowns and background-job recovery as generation.
If the evidence is insufficient, unresolved prerequisites remain for review.

Previous versions and their run results/publication links remain in draft history.
The revised version has no inherited passing result or publication link. Existing
Test Library entries are unchanged. Changed model expectations are hypotheses,
not automatically confirmed requirements. Run or save the revised version
explicitly. Stop active work or answer pending questions before sending feedback;
credentials still belong in encrypted credential setup, not conversation text.

This conversational revision path is available for adaptive v3 conversations;
legacy/v2 drafts retain their existing manual editing workflow.

API: `POST /agent/sessions/{sessionId}/cases/{caseId}/refine` accepts `feedback`
(1-1500 characters) and the current `intentDigest`. It queues a Page Agent job
and rejects stale drafts or active workers. Provider waits retain the request
and resume only refinement; no new exploration or automatic trial is started.

## Authorization and execution

- Browsing/search is the default scope. Workflow testing requires upfront
  authorization of the navigation and API origins. Hosted write origins also
  require the existing administrator allowlist.
- Additional origins are exact origins, not wildcards. Read-only POST exceptions
  are exact origin/path pairs, separately declared by an operator who has verified
  their behavior. A POST or GraphQL endpoint is not automatically classified safe.
- Discovery runs in a read-only browser. Each case gets a separate browser and
  starts at the target URL. Approved case execution uses its declared scope.
- Cases freeze semantic actions, data bindings, expected outcomes and predicates.
  Every runtime step re-observes the DOM and binds to one current semantic control.
  Recovery is limited to three same-intent refreshes per case. Renaming the
  intended control or changing actions/assertions requires an edited/reviewed
  case; published execution never invokes an LLM to repair its plan.
- Upfront scope can authorize automatic runs without publication. Saved library
  plans and explicit draft trials use the same executor. Missing prerequisites,
  secret bindings and policy/target failures remain blocking, with evidence.
  Adaptive execution currently supports one trial per run; the Repeat setting
  rejects values above one instead of silently repeating authorized writes.
- Existing records are not writable. Fixture ownership requires collision checks,
  a completed observed form submission, exact subsequent record verification and
  a stable observed record ID. Sites lacking that contract can still exercise
  creation/read checks but cannot silently authorize edit/delete cleanup.
- High-impact actions, uploads, unsafe navigation links and ambiguous unnamed
  controls remain unsupported rather than receiving blanket authorization.
  CAPTCHA, MFA, cross-origin authenticated frames, closed shadow roots,
  canvas-only UIs, WebSockets and service workers are not bypassed.

The browser permission layer is not an OS/network sandbox. GET requests and
client-side scripts can have side effects. Use dedicated accounts and authorized
targets, and isolate workers operationally before exposing them to untrusted
users or production environments.

## Observation, diagnostics and durability

V3 uses version-four snapshots with descriptions, form/search relationships,
container identity, validation messages, ARIA relationships and native Unicode
labels. Named region inspection retrieves additional controls without accepting
model-generated selectors. Existing 200-control/frame, 50-option and 18 KB model
context limits remain; omissions and unsettled observations are visible.

The runtime supports native fields/dates/selects, custom option lists, switches,
radio buttons, contenteditable inputs, bounded scrolling and URL/title/count
predicates. These contracts do not guarantee compatibility with every custom
widget. Custom option selection reserves two interaction attempts before opening.

Journal entries are persisted before dispatch. Stale pre-dispatch controls are
distinguished from uncertain post-dispatch errors. Interrupted trials with a
journal are not automatically restarted; idempotent job/snapshot identifiers
reconnect completed executions. Cancellation is checked between actions.

Run history retains experimental status, phases, assertions, policy failures,
redacted console/network diagnostics and local failure evidence. Non-sensitive
runs record traces. Tracing is discarded/disabled for credential-bearing or
saved-authentication runs rather than claiming that raw Playwright traces have
been sanitized. Screenshots are local and may contain personal information;
none are sent to a model.

Objectives distinguish proposed/partial/executed coverage. Executed is not proof
of correctness. Hypothesis assertion failures are observations, not confirmed
application defects. Critic verdicts are advisory; a batch permits at most one
critic-driven revision before its test intentions are frozen.

## Interfaces and budgets

The existing `POST /agent/sessions` accepts `agentMode: "llm_v3"`. `agentOptions`
retains existing limits and adds `autoRun` (true), `maxReplans` (3), and:

```json
{
  "authorization": {
    "version": 1,
    "profile": "browse",
    "navigationOrigins": ["https://staging.example.com"],
    "apiOrigins": ["https://api.example.com"],
    "readPostEndpoints": ["https://api.example.com/search"],
    "disposableRecordsOnly": true
  }
}
```

Use `workflow` only with permission to submit test data. Defaults remain 20 pages,
40 structural states, branch depth 3, 60 attempted interactions, 300 cumulative
seconds and 50,000 session tokens. V3 defaults to planner-only, using existing
configured models. Atomic shared budgets, provider cooldowns, leases and cache
accounting remain active. No session/daily limits have been raised.

Goal planning is incremental and LLM-led; deterministic validation/policy is
mandatory. Runtime binding refreshes and published execution require no model
calls. URL/title checks and case outcomes are not delegated to the critic.

## Evaluation and remaining release work

`backend/evaluation-baseline-v2.json` freezes the logical v2 implementation files.
The original eight applications and held-out fixture fingerprint are unchanged.
The benchmark adds `baseline_v2`, `adaptive_planner` and `adaptive_critic` modes.
V3 trials may execute only within the owned loopback fixture authorization.

With a separate evaluation database and the owned fixture server running:

```powershell
python -m backend.agent_evaluation run --mode baseline_v2 --split heldout --confirm-live --acknowledge-heldout --output output/evaluation/v2.json
python -m backend.agent_evaluation run --mode adaptive_planner --split heldout --confirm-live --acknowledge-heldout --output output/evaluation/v3-planner.json
python -m backend.agent_evaluation run --mode adaptive_critic --split heldout --confirm-live --acknowledge-heldout --output output/evaluation/v3-critic.json
python -m backend.agent_evaluation report output/evaluation/trials.json output/evaluation/labels.json --comparison adaptive
```

These commands consume provider quota. They have not been run as part of this
implementation. Refresh persisted execution links, combine exports and obtain
human annotations using the existing harness. Optional human `taskCompleted`
labels enable task-completion reporting. Adaptive reporting requires matching
baseline fingerprints and resource ceilings; reduced/mismatched budgets cannot
satisfy a complete comparison. Planner-only is the preselected adaptive release
candidate; critic metrics are reported separately, not selected post hoc.

Release remains **not evaluated** until complete human-labelled held-out trials
establish at least 80% executable cases, improved seeded-bug detection without
increased false findings, zero unauthorized mutations, and passing compatibility
and policy checks. Real public-site reliability, PostgreSQL restart/concurrency
verification and production worker isolation still require operational evidence.

## Local verification (2026-11-30)

- Full backend suite: 373 passed, 20 environment-dependent skips. The additional
  custom option/switch/scroll/sensitive-trace fixture also passed in its targeted
  browser run (three browser-observation tests passed).
- Dashboard browser/conversation suite: seven passed, with desktop/mobile
  screenshots inspected. Dashboard and target-app production builds passed.
- Owned local HTTP fixtures exercised search, redirected navigation, declared API
  POST exceptions, denied writes, disposable-record creation and owned cleanup.
  Model responses were mocked; these are execution/policy tests, not a measure of
  live model planning accuracy or generalization.
- Docker was unavailable. Isolated PostgreSQL checks, live-provider trials,
  human-labelled comparisons and the release gates remain pending.
- The dashboard build retains the existing large workbook-export chunk warning.
