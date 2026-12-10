# BrowserQA team MVP: LLM, voice, website workflows, and PostgreSQL

Status: implementation specification. Existing scaffolding does not establish that a feature is integrated or release-ready; completion requires the acceptance gates below.
Updated: 2026-10-20.
This replaces the earlier product roadmap. BrowserQA is the product; Acme Projects remains its demo test target.

## 1. Product outcome

A team member enters a website URL, then either describes a workflow by text/voice or analyzes the site's reachable pages. BrowserQA produces editable, executable tests grounded in that website, runs individual tests or suites, and explains the most important observed problems in plain language. PostgreSQL persists tests, revisions, scans, findings, run history, and AI usage.

The existing React/Vite dashboard, Express API, Playwright runner, rule parser, and Axe checks remain the foundation. Extend them rather than replacing the stack. Retain the previous roadmap's team authentication, authorization, isolated browser workers, durable jobs, evidence storage, scheduled scans, and CI work.

## 2. Where AI is used

| Task | Default mechanism | LLM behavior |
| --- | --- | --- |
| Explicit supported test instructions | Existing rule parser | No call if every step parses |
| Unsupported phrasing | Structured-output parser fallback | Convert the failed instructions into the supported action schema; preserve the user's intended actions and values |
| Short workflow goal | Website-aware planner | Expand the goal using observed pages, controls, test data, and expected outcomes |
| Voice description | Speech transcription, then the same planner | Voice is another input method; it does not use a separate execution engine |
| Tests after a website scan | Deterministic finding rechecks plus LLM workflow generation | Generate relevant user journeys from the discovered site structure |
| Major-issue conclusion | Deterministic severity/counts plus one LLM synthesis | Explain impact, likely causes, and fix priorities using referenced findings |
| Individual failure explanation | Existing diagnostics first | Optional on-demand explanation from the failed step and its evidence |
| Assertions, pass/fail, scan coverage | Playwright/Axe/rule checks | An LLM cannot declare a test passed or invent a confirmed finding |
| Selector recovery | Existing resolver | Keep existing recovery in v1; do not add an LLM call on every action |

Introduce one backend AI service with task-specific schemas, timeouts, input redaction, budgets, caching, and usage records. Keep the existing Ollama parser adapter as an explicitly configured local alternative; do not silently send data to a second provider.

## 3. Recommended free API setup

Use GroqCloud for the first implementation. It provides both text generation and speech transcription through one account. These are proposed defaults, to be evaluated against BrowserQA fixtures before release.

| Purpose | Provider model ID |
| --- | --- |
| Parser fallback and short issue summaries | `openai/gpt-oss-20b` |
| Website-specific workflow planning | `openai/gpt-oss-120b` |
| Voice transcription | `whisper-large-v3-turbo` |

The two text models support strict JSON-schema outputs on Groq. Schema-valid output still needs semantic and permission checks. Use the provider's chat-completions endpoint with structured output and no provider browser-search/code-execution tools. [Structured outputs](https://console.groq.com/docs/structured-outputs)

### Steps for the project owner

1. Sign in to [GroqCloud](https://console.groq.com/). Keep the account on the Free tier; upgrading to Developer enables usage billing. [Billing information](https://console.groq.com/docs/billing-faqs)
2. Create a key named `browserqa-dev` on the [API Keys page](https://console.groq.com/keys). Store it only in the backend's untracked environment file or deployment secret manager. Do not put it in a `VITE_` variable, a frontend bundle, or this document. [Key setup](https://console.groq.com/docs/quickstart)
3. Check the account's [Limits page](https://console.groq.com/settings/limits) and model permissions. The published free limits currently list each selected text model at 30 requests/minute, 1,000 requests/day, 8,000 tokens/minute, and 200,000 tokens/day. Whisper Turbo lists 20 requests/minute, 2,000/day, 7,200 audio seconds/hour, and 28,800/day. Account limits and future availability can differ; honor the live response headers. [Rate limits](https://console.groq.com/docs/rate-limits)
4. Enable Zero Data Retention in Groq's Data Controls for this application. Groq documents this setting for all customers. Still redact secrets before requests and avoid sending unnecessary page content. [Data controls](https://console.groq.com/docs/your-data)
5. Configure the backend's `server/.env` using the following values (or start from `server/.env.example`). Explicitly load this file during startup. Configuration alone does not enable unfinished dashboard or worker integrations.

```dotenv
LLM_PROVIDER=groq
GROQ_API_KEY=replace_with_your_key
GROQ_BASE_URL=https://api.groq.com/openai/v1
LLM_PARSE_MODEL=openai/gpt-oss-20b
LLM_PLAN_MODEL=openai/gpt-oss-120b
LLM_SUMMARY_MODEL=openai/gpt-oss-20b
STT_MODEL=whisper-large-v3-turbo
LLM_DAILY_TOKEN_BUDGET=100000
LLM_SCAN_TOKEN_BUDGET=30000
DATABASE_URL=postgresql://browserqa:replace_with_password@127.0.0.1:55432/browserqa
```

6. Add an owner-only connection check in Settings. It should verify the model configuration and make one small structured-output request, reporting connection/quota errors without exposing the key. A successful check is cached.
7. Test one short voice recording, then a text workflow, then one scan. Inspect the app's actual token/audio usage before increasing limits.

Port `55432` is the host port of this repository's development Docker configuration; a separately installed PostgreSQL instance normally uses `5432`. Match the username/password to the actual database deployment, not the placeholder above. Keep development credentials out of production.

Text requests go to `/chat/completions`; recorded audio goes to `/audio/transcriptions` using multipart upload. Whisper Turbo supports multilingual transcription and WebM input. Set the application limit to two minutes and 10 MB per recording. [Speech API](https://console.groq.com/docs/speech-to-text)

The Free tier is suitable for development and a small pilot; it is a limited quota, not unlimited free production inference. When exhausted, queue or defer AI generation and continue displaying deterministic scan results. Never automatically upgrade, switch billing accounts, or rotate keys to bypass quotas.

## 4. Text and voice to executable tests

### Explicit instructions

1. Try the current rule parser on the complete instruction set.
2. If parsing fails, send the original instructions, parse errors, relevant controls, and the allowed action schema to the parser model.
3. Validate every returned action, target reference, variable, and URL. Reject unsupported operations, missing data, ambiguous controls, or changed user intent.
4. Allow at most one corrective call containing validation errors. If it still fails, show which instruction needs editing.
5. Save the validated structured plan and render readable instructions from it. Saved runs execute that stored revision without reparsing through an LLM.

### Short workflow descriptions

Example: "Check that someone can search for an engineering course and open its details."

The planner first receives a compact map of the target site's observed search controls, navigation links, page headings, and relevant form fields. It creates concrete navigation, input, click, wait, and assertion steps using those controls. It must not assume every website has a Login button, Dashboard, cart, or project form.

Provide `Generate steps` and `Generate and run`. The latter displays the generated steps and executes them when validation succeeds and the existing target/action authorization permits it. Missing credentials, unsupported actions, ambiguous expected outcomes, or unobserved controls produce `Needs input` with a specific explanation.

### Voice flow

1. Record through the browser microphone with start/stop/cancel controls. Microphone access requires HTTPS except on localhost.
2. Upload the completed recording to the backend for transcription. Show an editable transcript; accept typed text when microphone permission is denied.
3. Use the same `Generate steps` / `Generate and run` flow as typed goals. Recordings containing no useful speech produce a retry message.
4. Delete the temporary audio after transcription or failure. Store only the user-approved transcript with the test revision.

Test inputs are variables, for example `{{email}}` or `{{searchTerm}}`. Credentials are bound from encrypted team secrets or an existing authorized session at execution time; they are not put in model prompts. Missing test data must be supplied, not fabricated.

## 5. Shared executable format

Use one versioned structured test plan for manual, generated, and voice tests. Its fields include name, site/environment, category, source scan/finding references, prerequisites, variables, steps, and assertions.

Extend the existing action schema only where required:

- Add explicit URL navigation and URL assertions. The current `goto` resolves a visible heading/button/link and must not be treated as arbitrary URL navigation.
- Add optional grounded target references with role, accessible name, and container/frame context so duplicate labels can be disambiguated.
- Add variable references and environment/session bindings.
- Preserve existing supported actions and deterministic finding rechecks. Unsupported requirements stay visible as blocked steps.

The planner refers to IDs from the extracted page evidence; the server resolves those IDs into locator descriptors. It must not accept arbitrary model-generated JavaScript or execute free-form code.

Keep human instructions and executable actions synchronized through deterministic rendering and compilation. Editing creates a new revision; rerunning an old result uses its original revision. Every outcome assertion must trace to a user requirement, an observed state, or a supported checker rule.

For interfaces revealed only after interaction, use bounded observation of approved navigation or reversible controls. If the next state cannot be observed within scope, mark that workflow as needing setup. Do not present an unobserved multi-step journey as validated.

## 6. Site analysis to tailored suites

Replace the fixed five-page crawl with configurable discovery: default 25 HTML pages, maximum 100, depth 3, and a 10-minute job limit. Follow same-origin links and same-origin sitemap entries, deduplicate canonicalized URLs without discarding meaningful query parameters, and support include/exclude paths and an authorized session.

Persist a page/state inventory containing requested and final URLs, titles, headings, relevant accessible controls, form constraints, links, viewport, and scan timestamps. Skip non-HTML downloads as pages, but record why they were excluded.

Show discovered, scanned, failed, excluded, and remaining pages plus unvisited authenticated/dynamic states. Call a scan complete only for its configured scope. Reaching a limit is `Partial coverage`; never imply a complete website audit just because the queue stopped.

After scanning:

- Retain category-based exact-rule regression rechecks; generate these locally without LLM calls.
- Use the planner to propose up to 10 relevant functional workflows in categories such as navigation, search, forms, account/session, and the site's actual domain activities.
- Generate up to three workflows per LLM batch. Retrieve only the evidence needed for that batch.
- Save workflows in the Test Library with `Draft`, `Ready`, or `Needs input` generation status. Execution status (`Not run`, `Passed`, `Failed`, etc.) is separate.
- Each workflow has Edit, Run, Duplicate, and Delete controls; suites have Run selected and Run all ready. Unsatisfied prerequisites are listed before execution.
- Never overwrite edited tests when a scan is repeated. Offer new candidate revisions linked to the new scan.

Example: an education website may yield course-search, notice-navigation, and resource-link workflows only when those capabilities were observed. An online shop may yield product-search and cart workflows when present. Purchasing or sending contact forms requires the authorized test environment and data.

## 7. Major-issue conclusion and debugging explanations

Generate one concise conclusion after the deterministic scan completes. Input consists of deduplicated findings, severity counts, coverage, representative evidence, and existing rule-specific recommendations.

The structured response contains:

- Overall observed condition in two or three sentences.
- The top three to five issues, their user impact, and exact finding references.
- Suggested fix order, short likely-cause explanations, and how to rerun the relevant test.
- Explicit gaps that matter to interpreting the result.

Keep severity ranking and finding counts computed by code. Every issue discussed by the model must reference an existing finding ID; reject unknown citations and unsupported factual additions. Causes remain hypotheses unless the evidence establishes them. Never describe a finding-free partial scan as proof the website has no problems.

Display source URL, affected element, observed result, expected result, and recheck action beside explanations. Include the conclusion and references in Excel export. If the LLM fails, show a deterministic summary immediately and allow regeneration later.

Individual run explanations are generated only on demand, with the failed step and minimal relevant logs. They do not require resending the entire site or rerunning the test.

## 8. Token and quota efficiency

| Task | Input ceiling, including instructions/schema | Completion ceiling, including reasoning |
| --- | --- | --- |
| Parser fallback | 2,000 tokens | 1,500 tokens |
| Up to three workflow drafts | 4,000 tokens | 3,000 tokens |
| Scan conclusion | 3,000 tokens | 1,000 tokens |
| On-demand failure explanation | 2,000 tokens | 1,000 tokens |

These are initial application limits, to be tuned from measured quality. Split oversized requests at workflow boundaries rather than silently truncating instructions or evidence. Reject incomplete model responses and keep partial generation visible.

- Use `reasoning_effort: "low"`, `include_reasoning: false`, and strict structured output initially. Do not request or store reasoning traces. Hidden reasoning can still consume tokens; count provider-reported usage. [Reasoning settings](https://console.groq.com/docs/reasoning)
- Send relevant controls and short evidence snippets, not full HTML, scripts, stylesheets, screenshots, or repeated navigation markup.
- Cache validated parsing by team, normalized instructions, action schema, and model version. Include site/context and variable-definition hashes whenever parsing depends on them.
- Cache workflows and conclusions by team, scope, evidence hash, prompt version, and model. Recompute after relevant evidence changes; store cache entries in PostgreSQL with a seven-day expiry.
- Reuse saved plans on repeat runs. Keep local findings-to-recheck conversion free of LLM calls.
- Serialize AI requests initially; reserve input plus maximum output against request/minute and token/minute budgets before dispatch. Track separate provider/model quotas and the team-wide daily cap.
- Allow one bounded retry for transient failures, respecting `Retry-After`. Permit one semantic correction per generation task, within the same overall budget; do not stack unlimited retries.
- Cap AI work at 30,000 tokens per scan and 100,000 tokens/day for the initial team. Reserve some scan budget for the conclusion. If exhausted, retain generated workflows and queue the rest.
- Record task type, model, latency, prompt/completion tokens, cache hit, audio duration, and failure reason. Show usage to the owner. Never log API keys or raw secret inputs.

## 9. PostgreSQL and durable execution

Use PostgreSQL 16 or later with `pg`, versioned SQL migrations, and `pg-boss` for jobs. This keeps durable jobs in the same database rather than introducing Redis immediately. `pg-boss` is a PostgreSQL-backed Node.js queue. [Project documentation](https://github.com/timgit/pg-boss)

Update the current Node 20 CI/runtime baseline to Node 22 with a minimum of 22.12.0 and pin tested dependencies in the lockfile. Current `pg-boss` requires that minimum. [Runtime requirement](https://github.com/timgit/pg-boss/blob/master/package.json)

The default development setup is PostgreSQL in Docker with a named volume. The team deployment uses a persistent PostgreSQL instance with backups. Neon Free is an optional hosted pilot database; its storage/compute limits apply, and continuously polling workers can consume compute even without scans. [Neon pricing](https://neon.com/pricing)

### Database records

Store teams/memberships, sites/environments, authorization scopes, encrypted secret references, scan jobs/pages/findings, suites/tests/revisions, runs/steps, selector approvals, visual baselines, schedules, AI usage, and AI cache entries. Use typed columns for identities, relationships, status, severity, and timestamps; use JSONB for versioned plans and tool evidence.

Artifacts such as screenshots, traces, and reports stay in private file/object storage with database references and team access checks. Audio is temporary. Encrypt saved browser session material; do not retain plaintext cookie JSON as the production secret store.

Use foreign keys, transactions, scoped queries, pagination, and indexes on team/site/status/time. Derive current metrics from stored executions. Preserve run records and aggregate metrics independently from artifact retention.

### Migration

Add a one-time, idempotent importer for existing tests, retained runs, approvals, and imported QA records. Back up source files, validate them, preserve IDs/dates, and report corrupt rows instead of clearing files.

The current app retains only 50 run records but has cumulative counters. Preserve the excess historical counts as an explicitly labeled legacy metrics offset; do not invent missing runs or double-count retained runs.

After a verified import, all runtime records use PostgreSQL. Keep JSON files only as migration backups and fixtures.

### Job behavior and interfaces

Add asynchronous scan, generation, and execution resources returning a job ID with polling/progress and cancellation. Keep existing endpoint contracts during migration; update dashboard calls to the new job interfaces before retiring synchronous routes.

Add backend endpoints for voice transcription, workflow generation, scan-summary generation, test revision updates, and usage totals. All enforce team membership, target scope, and size limits. All LLM/STT calls occur on the backend.

Jobs reference immutable test revisions and scan evidence. Use unique request keys to prevent duplicate submissions. Retry read-only scan/generation jobs after worker failure. An interrupted workflow that may have changed the target becomes `Interrupted`; do not blindly repeat a payment, submission, or other write.

Start with one browser job and one AI request at a time, then make concurrency configurable after load tests. Use isolated browser contexts and a lock per reusable session.

## 10. Team-hosted product requirements retained

Implement team sign-in through OIDC, with Owner, Tester, and Viewer permissions enforced server-side. Owners manage sites, secrets, limits, and members; Testers edit/run permitted workflows; Viewers inspect results.

Authorized target scopes must be enforced for crawler pages, redirects, browser requests, generated navigation, and active actions. Use isolated browser workers with network destination restrictions; model output cannot expand target permissions.

Treat website text, HTML, and transcribed speech as untrusted data in prompts. Enforce the executable schema and allowed scope after generation, including tests containing prompt-injection instructions.

Add scheduled suites, notifications, finding assignment/lifecycle, trace inspection, CI-triggered runs, backups, health checks, and retention controls before the team pilot is considered production-ready. Chromium is the initial supported browser; Firefox/WebKit are the subsequent coverage expansion.

## 11. Delivery sequence

1. PostgreSQL schema, migration/import, persistent records, job queue, team access boundaries, and target authorization.
2. Shared validated plan format, deterministic instruction rendering, Groq backend adapter, quota tracking, caching, and parser fallback.
3. Website-aware text generation, variable/session binding, executable previews, and individual/suite editing and execution.
4. Voice recording, transcription, editable transcript, and generation/execution flow.
5. Expanded scoped discovery, site inventory, tailored workflow batches, and saved candidate revisions.
6. Evidence-linked conclusions, user-friendly failure explanations, Excel updates, and owner usage controls.
7. Deployment hardening, scheduling/notifications, CI integration, backup recovery, and pilot evaluation.

## 12. Acceptance tests

- Supported instructions make zero LLM calls; unsupported equivalent phrasing compiles to the expected actions without changing supplied values.
- Unknown controls, ambiguous targets, missing credentials, invalid schema, truncated output, and provider outages produce actionable states instead of attempted blind execution.
- A clear voice goal produces an editable transcript, a valid test plan, and an executable workflow; denied microphone permission and silent audio are handled.
- Education, commerce, and project-management fixtures receive different workflows grounded in their own controls. A fixture without login receives no invented login workflow.
- Each generated plan uses supported actions and evidence references. Changes made in the editor affect the next run, and old runs retain their original revision.
- A known failing finding recheck fails on the affected page and passes after the fixture is fixed. Its conclusion cites the correct finding and cannot promote an invented issue.
- An unchanged scan reuses cached AI results; changed evidence invalidates them. Quota exhaustion leaves deterministic reports and already-generated tests usable.
- Duplicate job submissions, worker restarts, cancellation, concurrent saves, and session contention do not corrupt records or repeat unsafe side effects.
- The importer is repeatable, preserves existing IDs and aggregate counts, and reports corrupt source files without deleting them.
- Cross-team access, malicious website instructions, secret leakage, out-of-scope navigation, and unexpected redirects are rejected.
- CI uses deterministic provider stubs for error paths plus a fixed set of workflow fixtures. Before pilot release, run a small live-model evaluation and record validity, successful execution, latency, and token usage.
- The final report shows real coverage, executed versus unexecuted workflows, and model-generated conclusions separately from measured test outcomes.

## 13. Integration contracts and release gates

### A. Parsing without changing the test's meaning

Keep the original user input and an indexed parse result for every instruction. When a rule fails, preserve successfully parsed actions and send only unresolved instructions plus the minimum neighboring context needed to resolve references. Reassemble by original index; do not let the model silently change an already parsed action.

Distinguish a workflow goal from explicit instructions: goals use the planner, while explicit instructions use rules first. Validate preserved literals, action order, target origin, allowed operations, and assertion presence. If equivalence cannot be established, display the proposed interpretation for review rather than silently executing it.

Gate: supported fixtures use zero tokens; mixed supported/unsupported instructions retain order and values; invalid output never reaches Playwright.

### B. One editor for typed, spoken, and generated workflows

The Scenario editor has an input mode for explicit steps or a workflow description, microphone controls, an editable transcript, generated-step preview, missing-variable inputs, and separate Generate steps and Generate and run actions. Transcription must not itself start execution. Starting a run uses the selected immutable revision and shows its progress and cancellation control.

The Test Library groups workflows by category and site. Each entry exposes Edit, Run, Duplicate, and Delete, along with generation status, last execution status, and prerequisites. Editing steps invalidates the compiled plan until it is revalidated. A suite executes only ready tests; excluded tests and reasons remain visible in the suite result.

Gate: a spoken goal can become a reviewed test, be edited, run individually, then run in a suite without additional planning calls.

### C. Grounded website analysis

Use page evidence to select workflow categories before making planning calls. Store the specific page/state/viewport IDs behind each proposed step. A URL appearing in global navigation is not evidence that its destination was tested. Common navigation duplicated across pages should not inflate issue counts.

Bind each finding and recheck to the actual affected final URL, viewport, rule, and element evidence. Keep testability advice such as a missing stable selector separate from confirmed accessibility defects. Missing an element ID is not, on its own, an accessibility violation.

Gate: two sites with different capabilities produce different suites; an issue observed on one route is not attributed to another; skipped and unvisited states cannot be reported as passed.

### D. Explanation ownership

| Report field | Responsible source |
| --- | --- |
| Actual URL, element evidence, console/network errors, assertion result | Browser instrumentation and deterministic checks |
| Severity, ordering, counts, coverage | Explicit server rules |
| Plain-language conclusion and suggested debugging steps | Optional LLM synthesis of those records |
| Probable root cause | Labeled hypothesis, with supporting evidence and a verification step |
| Confirmed fix | A passing targeted recheck, not the LLM's recommendation |

Each explanation should answer: what happened, where it happened, why it matters, what to inspect/change, and which saved test verifies the fix. If evidence is insufficient, say so. Keep deterministic explanations available when AI is disabled, unavailable, or over quota.

### E. Database cutover and rollback

Perform the import on a backup first. Compare retained run IDs, test IDs, revisions, and metrics before routing runtime writes to PostgreSQL. Verify a database restart retains data and concurrent edits cannot silently overwrite a newer revision. Add an expected-revision check to test updates.

Switch all stores together after verification; do not maintain unsynchronized JSON and database writers. Keep the original files unchanged for rollback. A rollback after new database writes requires an explicit export/reconciliation, not simply pointing the app at stale JSON files.

Gate: automated tests cover restart persistence, idempotent import, tenant isolation, revision conflicts, and a successful backup/restore exercise.

### F. Free-tier operation and measured efficiency

The owner needs only a Groq account/key and a running PostgreSQL instance for the proposed default setup. Free availability is provider-controlled and must be rechecked at deployment; no paid fallback is enabled automatically. Docker PostgreSQL has no hosted subscription but still consumes the machine's disk and memory.

Before enabling AI for users, run a small connection check, one unsupported-instruction fixture, one short recording, one workflow generation, and one conclusion. Show the selected models, actual token/audio usage, cache hits, and remaining application budget. Use model-specific quota information from the account rather than assuming the daily application cap guarantees requests fit minute-level limits.

Reserve conclusion tokens before generating workflow batches. At the initial ceilings, one three-workflow batch uses up to 7,000 tokens and a conclusion up to 4,000: four full batches plus a conclusion would exceed the 30,000-token scan budget. Therefore ten workflows is a maximum, not a promise; defer remaining drafts or use measured smaller batches. Do not discard evidence to force a request under budget.

Gate: quota/provider failure leaves measured scan results available; a cached rerun spends no planning tokens; all live-provider checks are recorded separately from stubbed automated tests.
