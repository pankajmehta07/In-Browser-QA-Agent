# Generalized Page Agent

The local FastAPI prototype now has a version-two, LLM-led Page Agent. New dashboard conversations default to this mode; existing conversations and saved legacy plans retain their original implementation. Fuse's `python-services/` and PR branches are unchanged.

## Running the local prototype

From the original project root, activate the existing Python environment and start the application's normal PostgreSQL service, backend, demo target, and dashboard:

```powershell
Set-Location D:\ML_Projects\In_Browser_QA_Agent
.\backend\.venv\Scripts\Activate.ps1
docker compose up -d --wait database
npm run dev:server
```

In separate terminals at the same root:

```powershell
npm run dev:target
```

```powershell
npm run dev:dashboard
```

Use the dashboard URL printed by Vite. A backend already listening on port 4000 must be stopped in its own terminal before restarting; do not start a second copy. Docker Desktop must be running before the compose command.

Configure `GROQ_API_KEY` and the existing model settings privately in `server/.env`. Restart the backend after changing settings. Do not commit secrets. Optional `AGENT_EXPLORE_MODEL`, `AGENT_PLAN_MODEL`, and `AGENT_CRITIC_MODEL` override each role independently. The service checks model availability and a verified strict-schema capability allowlist before generation. Different roles do not necessarily mean different models; the dashboard records the model IDs used. There is no rules fallback in v2 when the provider fails.

### Token efficiency and rate limits

**Rules-first exploration (default for new v2 conversations).** `agentOptions.exploration` is `rules_first` unless set to `model`. Exploration first takes deterministic, zero-token read-only inspections: navigation, tabs or links whose names match the goal (generic words such as "test", "page" or "tab" are ignored), form-opening buttons (Add, New, Create, Edit, View, Filter, …) inside the goal's area, and one sample option per dropdown. Every rule choice must also pass the unchanged inspection policy; a navigation item, form opener or dropdown with the same name and role is used once per session even when it reappears in derived states, and unrecognized buttons (for example Archive or Sync) are left to the model or to user approval. If the goal names no visible area, the rules stay on the starting page. Once the rules have nothing left, the model Explorer may make at most three requests (`RULES_FIRST_MODEL_CALLS`, correction retries included) before planning starts. Rule decisions are recorded as `agent_decision` entries with role `rules`. Conversations saved before this option keep model-led exploration. The rules decide only what to inspect; tests are still designed by the Planner and reviewed by a human.

**Per-request ceiling.** Every agent prompt (payload plus the reference-constrained schema, including its control-ID enums) is trimmed to `AGENT_MAX_REQUEST_TOKENS` (default 6000, using the buffered estimate), so a single request stays under Groq's free-tier 8K tokens per minute instead of being rejected with HTTP 413. Groq's per-request check counts prompt tokens, not the `max_completion_tokens` allowance (verified 2026-12-04), so the output allowance is not subtracted from the ceiling; it still counts toward session and daily budget reservations. The lowest-priority controls are dropped first and reported as `omittedControls`; `contextDiagnostics` records `estimatedPromptTokens`, `estimatedTokens` and `tokenCeiling`. Raise the ceiling on a paid tier for richer design context.

For an economical session, choose **Exploration limits > Model review > Planner only** when creating a conversation. This retains LLM exploration/planning, deterministic validation and human publication review; it omits the additional critic calls. Choose Planner and critic for comparative evaluation or when a second model review is worth the extra tokens. Neither mode establishes correctness automatically.

Requests now omit empty control metadata. Explorer receives the current state's controls plus a compact map of known states; Critic receives referenced controls, required fields and heading/status/alert context, with omitted-control counts. Native options and interaction constraints are preserved. Explorer and Critic have smaller output caps than Planner. This reduces repeated context; it does not guarantee a particular token saving or case quality on unseen sites.

Budget reservation uses a buffered text-based estimate rather than treating each UTF-8 byte as a token. It is not an exact model tokenizer: provider usage settles the reservation when available, including incomplete or invalid responses. Confirmed HTTP 401/403/404/413/422/429 rejections and HTTP 400 without a failed generation release it. Timeouts, ambiguous errors and missing usage remain conservatively charged. Atomic idempotent settlement prevents duplicate refunds. Existing historical balances are preserved because old records cannot reliably distinguish billed failures from rejected requests.

The AI status API reports `dailyActualTokens`, `dailyChargedTokens`, `dailyPendingTokens`, `dailyUncertainTokens` and `dailyRemainingTokens`. Actual usage comes from provider reports; charged usage also includes reservations and uncertain requests. Legacy charges can remain unclassified. Cache hits report zero new tokens. A pending reservation left by a process crash is not automatically refunded.

Rate-limit rejections establish an account/model-scoped cooldown in PostgreSQL. Temporary positive cooldowns of up to 15 minutes persist as `waiting_for_provider`, with `retryAt`, the interrupted role and a unique wait identifier. The browser closes and the worker is released rather than sleeping with resources open. The normal job worker scans for due conversations and idempotently queues their next advance, including after a backend restart. The dashboard polls this status and shows a countdown instead of "Generation stopped"; the countdown reaching zero means eligible to resume, not a guarantee that a busy worker starts immediately. Cancel/delete prevents future exploration; waiting conversations cannot be edited or published while automatic generation is scheduled.

There are at most eight deferred retries per model-request fingerprint, plus bounded immediate retries for a zero-second response. Explicit daily provider limits, cooldowns over 15 minutes, and exhausted retries stop with an actionable error. Completed candidate batches and the one allowed critic revision survive resumption. Ordinary inspection paths are reconstructed under live permission checks; an uncertain interrupted browser action is never automatically replayed. A provider cooldown is separate from application session/daily budgets, and increasing an application limit never increases provider quota.

The service also reads provider remaining-token/reset headers and pauses before a new request when the latest reported remaining capacity is below the buffered estimate. Validated cache hits bypass that wait because no provider call is needed. Header-based pacing is best effort, particularly when other applications share the same provider account; missing or malformed headers fall back to handling actual rate-limit responses. Model/provider settings, caps and draft-review requirements are unchanged.

## Tester workflow

1. Open Page Agent and select **LLM-led agent** for a new conversation.
2. Enter the exact starting URL, the testing goal, and explicit inspection authorization. Choose a saved target session when authenticated inspection is needed.
3. Review the exploration limits. Defaults are 20 pages, 40 states, depth 3, 300 seconds of cumulative active exploration, 50,000 session tokens, five cases per batch, and one critic-driven revision per batch.
4. Supported navigation, tabs, form openers and option inspection proceed within the authorized read-only scope. The Explorer proposes intent; deterministic checks inspect DOM roles, form association, submit type, record context, enabled state and sensitive action hints. Automatic actions are rechecked against the live DOM immediately before interaction. Ambiguous buttons, submissions and existing-record actions still pause for exact approval. Ordinary inspection paths can resume without repeated approval, but their live controls must still pass the checks; uncertain interrupted actions are never silently replayed.
5. Inspect the state map, skipped requests, model stages, control options, expected-outcome sources, and critic findings. Drafted does not mean executed or correct.
6. Edit setup, test actions, assertions, bindings, and optional cleanup. Native dropdown values use observed option references. Custom record names remain supported; `fixture_name` is optional.
7. Choose **Run draft** to try a case without publishing. The execution dialog lists the exact actions and navigation replay; **Run this draft** authorizes an immutable experimental snapshot. Unconfirmed hypotheses may be tried, but invalid controls/options, unresolved prerequisites, missing bindings and credential violations still block execution. Staging submissions additionally require the exact origin in `AGENT_ALLOWED_ORIGINS` and the explicit write-authorization checkbox. Existing-record mutation is rejected unless the runner establishes ownership of a newly created independent fixture.
8. Inspect the inline experimental result, phase-by-phase steps and failure evidence. Results persist in Run History and the last trial is linked back to its draft after reload. A passing trial does not prove the expected business outcome; a failed unconfirmed assertion is an observation, not a confirmed website bug. No LLM calls are required to execute the pinned trial. Trial execution does not create a Test Library entry or clear a draft's review status.
9. Choose **Save to Test Library** separately when satisfied. Permanent publication retains its existing expected-outcome confirmation and validation requirements. Published cases and reviewed suites still run through Test Runner. All execution pins the case, target URL, evidence graph, requirements and permission settings; assertions are not silently weakened or repaired.

For login testing the explorer can request the secure account form using `inputKind=credentials`. The account is encrypted using the existing secret store. Prompts receive only its reference and placeholders (`login_username`, `login_password`, and authorized negative-case variants), not credential values. Use a dedicated staging account; negative attempts can trigger lockouts. Missing or expired credentials stop execution rather than being guessed.

## Internal data flow

`agent_contracts.py` defines versioned decisions and case schemas. `agent_browser.py` inventories browser-owned control references, native options, constraints, frames, open Shadow DOM, modals, and outcome messages. `agent_v2.py` routes explorer, planner, and critic calls through the shared AI service. `agent_grounding.py` validates control types, options, evidence, requirements, and assertions. `agent_runner.py` executes the reviewed immutable plan without the natural-language parser.

PostgreSQL's existing team-scoped records store persists `page_agent`, `agent_observation`, `agent_decision`, `agent_lease`, `agent_tokens`, `agent_budget`, and expiring `agent_cache` records. Draft trials use immutable `agent_draft_run` snapshots plus `agent_draft_status` job links, rather than `test` records. Their existing `run` jobs and run-history records retain experimental/source metadata. Snapshot requests are idempotent per execution request ID and reject stale reviewed drafts; queued trials stop before starting a browser if their source conversation was deleted. Published cases use normal `test` and `test_revisions` storage. Failure screenshots use the application's existing local evidence directory and access routes. No replacement database schema or historical-test deletion is required.

Session coordination uses PostgreSQL advisory transactions, expiring fenced leases and a heartbeat. An interrupted action is persisted before execution and never automatically replayed after an uncertain restart. Resume is explicit through Retry. This does not provide exactly-once website side effects: inspect an uncertain outcome before proceeding. The existing application job queue remains the dispatcher; its deployment worker count is unchanged.

The planner proposes independent cases grounded in observed states. The critic challenges relevance, prerequisites, assertions, evidence and duplication, with at most one revision. Deterministic validation can still reject an accepted critic verdict. Unknown expectations remain hypotheses until confirmed by a tester; observed behavior alone is not a correctness oracle. Distinct roles and model calls are not themselves evidence of an accuracy improvement.

## Policy boundaries

- Page navigation and API requests remain same-origin. Public GET static assets can load after a public-destination check, without forwarding explicit Cookie/Authorization/Referer headers. Cross-origin APIs, redirects, downloads, popups, WebSockets and service workers are blocked or recorded as limitations.
- Read-only network mode rejects write methods. An operator can explicitly supply exact same-origin `agentOptions.readPostPaths` for known read-only POST endpoints through the session API. Verify those endpoints first: an approved path is not proof its POST body cannot mutate data.
- HTTP GET and client-side JavaScript can still have side effects. Network interception is not an operating-system sandbox or a universal guarantee of harmless exploration. Use owned or authorized sites and dedicated accounts; deploy browser workers with network isolation for untrusted targets.
- Inspection intent is not proof of harmlessness. A non-submit button outside a form/record can be treated as a form opener when the Explorer identifies that intent, but arbitrary JavaScript can misrepresent its effect. Sensitive-name checks are supplemental, not a multilingual security guarantee. This policy reduces ordinary approval interruptions; it does not authorize production writes or establish that every UI interaction is side-effect-free.
- DOM observations are redacted before model calls, and password input values are not inventoried. Redaction is best effort, not complete PII classification. Local screenshots can contain visible personal data. Screenshots are not transmitted to models in this implementation, even if the reserved consent field is enabled.
- CAPTCHA, MFA, cross-origin sign-in, closed Shadow DOM and canvas-only interfaces are not bypassed. Inaccessible controls and unobserved states remain partial coverage.
- Existing-record write exploration is conservative: generated tests use independent fixtures rather than enabling arbitrary autonomous edits. Cleanup is optional, and failed cleanup is reported separately from the test outcome.
- Per-session/daily token reservations are atomic and conservative; errors and crashes retain their reservation. Successful usage settles to provider counts. These safeguards are application limits, not a provider billing guarantee.

## Tests and controlled evaluation

```powershell
python -m pytest -c backend/pytest.ini backend/tests -q
npm run test:agent-ui
npm run build -w apps/dashboard
npm run agent:benchmark -- manifest
```

Database integration tests require an isolated `QA_TEST_DATABASE_URL`. Never use the application database for disposable tests. CI uses mocked model responses and owned loopback fixtures; it does not approve writes to public sites or make live Groq calls.

The benchmark contains eight small synthetic applications, split by application into development and held-out sets across CRUD, commerce, search/content and authentication. Fixture regression tests establish that each seeded defect has a distinct healthy/broken outcome. These are synthetic controls, not a claim of broad real-world website coverage.

Start and keep the owned fixture server running:

```powershell
npm run agent:benchmark -- serve --port 5198
```

The CLI loads private `server/.env` settings without overriding process environment variables. To check provider connectivity and the development conversation path without launching a full experiment, use a bounded smoke run:

```powershell
npm run agent:benchmark -- run --mode planner_critic --split development --confirm-live --max-trials 1 --max-total-tokens 50000 --output output/evaluation/development-smoke.json
```

This partial development run cannot satisfy a held-out release gate. A paused interaction must still be reviewed before it is approved.

Configure a separate `EVALUATION_DATABASE_URL` privately. Freeze prompts before opening held-out tasks. In another terminal run each mode with the same token ceiling:

```powershell
npm run agent:benchmark -- run --mode baseline --split heldout --confirm-live --acknowledge-heldout --output output/evaluation/baseline.json
npm run agent:benchmark -- run --mode planner_only --split heldout --confirm-live --acknowledge-heldout --output output/evaluation/planner-only.json
npm run agent:benchmark -- run --mode planner_critic --split heldout --confirm-live --acknowledge-heldout --output output/evaluation/critic.json
```

These commands spend provider tokens and only generate drafts. Trials may pause for approvals or requirements. Each export records its isolated evaluation `teamId` and `sessionId`. Set `EVALUATION_TEAM_ID` to that exported team ID and run a separate local review backend:

```powershell
python -m uvicorn backend.agent_evaluation:evaluation_app --factory --host 127.0.0.1 --port 4001
```

Start a separate dashboard with `VITE_API_URL=http://127.0.0.1:4001` to resume, review, publish and execute those evaluation conversations. Set `AGENT_ALLOWED_ORIGINS` to the owned fixture origin for reviewed write execution. This local evaluation factory rejects hosted OIDC configuration. Do not point the normal application at the evaluation team. Maintain the fixture server and fingerprint throughout the trial.

After completing reviewed executions, refresh each export without new model calls:

```powershell
npm run agent:benchmark -- refresh output/evaluation/critic.json --output output/evaluation/critic-refreshed.json
```

Combine the three refreshed arrays into `trials.json`. Have a human annotate every case in `labels.json` with `trialId`, `caseId`, `annotatorType: "human"`, `annotatorId`, an exported `runId`, boolean `executable`, `meaningfulAssertion`, `unsupportedTarget`, `duplicate`, `unauthorizedMutation`, and arrays `reportedBugIds`/`confirmedBugIds`. Adjudicate duplicate annotations; model judgments cannot supply these labels.

```powershell
npm run agent:benchmark -- report output/evaluation/trials.json output/evaluation/labels.json
```

A complete matrix is four held-out applications x three goals x two trials per mode. The report requires matching frozen fixture fingerprints and recorded execution links. It reports case rates, seeded-bug precision/recall, duplicates, clarifications, usage, latency and budget failures. Its false-positive metric is false reported findings per labelled case, not a true-negative classifier FPR. Archive equal-budget settings and passing policy/compatibility CI; only then use `--policy-checks-passed` as an explicit operator attestation.

Release requires at least 80% executable held-out cases, better seeded-bug recall than baseline without more false findings per case, zero labelled unauthorized mutations, and passing policy/compatibility checks. Until the live experiments and human labels exist, the release gate is **not evaluated**. Broader websites, concurrency under process failure, privacy filtering, and deployment isolation still need operational validation before a production release.

## Draft trials and conversation reuse

Both agent modes offer individual Run draft actions without publishing a Test Library record. Legacy trials use a validated immutable snapshot, preserve setup, optional cleanup, saved-session selection and credential references, and execute through the existing structured runner without another LLM call. Reviewed legacy interactions require explicit staging authorization. Missing inputs, stale reviews, deleted source conversations and existing-record mutations remain blocked. Run history and the latest job reference persist; a trial does not mark an expected outcome as confirmed.

The new-conversation UI offers saved drafts when the normalized goal, complete target URL, agent mode and saved-session choice match. Matching ignores case, whitespace, terminal punctuation and the article "the"; it is not semantic retrieval. All matching conversations are selectable, newest first. Submitting the matching request reopens it without generation; Start fresh exploration explicitly creates another conversation. Reopening does not prove the website or its business rules are unchanged. Review the stored evidence and the live execution result before relying on an older case.

## Verification on November 20 2026

- Real isolated PostgreSQL: 245 Python tests passed; seven opt-in tests skipped in that run. Five live-demo tests also passed in a separate authorized local run.
- Browser integration: 64 scenarios passed initially; the other 15 passed after rerunning with the expected dashboard port and updating an obsolete assertion about failure-message wording. This was not a single clean full-suite run.
- Page Agent UI: desktop/mobile review, observed dropdown options and explicit publication checks passed.
- Live Groq development smoke: explorer, planner and critic roles completed, using 8,720 tokens. The draft remained **needs review**, not proof of an executable or correct test.
- The live check exposed a fabricated state ID, an unresolved self-binding and incorrect record binding. Schemas now constrain explorer/planner references to supplied observations; deterministic validation rejects those binding problems and supplies its findings to the critic. Critic approval still does not establish correctness.

Local reports are in `output/evaluation/verification-report.json` and `output/evaluation/postgres-verification.xml`. The archived smoke session and unfilled human-review template are in the same ignored output directory. The smoke draft predates the final validation hardening and must not be represented as an accepted benchmark case. Its disposable database is removed after verification; use a durable dedicated evaluation database for the full experiment.

Full held-out evaluation and human labels remain required. No generalization percentage or release pass is claimed.
