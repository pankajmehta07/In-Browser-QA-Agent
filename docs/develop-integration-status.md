# Develop integration stack

Baseline: `b7f6d28` (PR #50). Prototype source: `63a90e3` plus the
uncommitted source manifest captured on 2026-12-09. Source worktrees and
application databases are not modified by this integration.

Merged historical PRs are not proof that their changes reached develop.
The reviewed action, lifecycle, demo, AI, planning, session, job, and
dashboard work is being reconciled with the current CLI/provider/judge
implementation in new focused draft PRs.

## Published delivery checkpoint

As of 2026-12-10, slices 1-24 have implementations with the
capability boundaries below. No PR has been merged by this integration work.
External evaluation/deployment acceptance remains pending; the complete
prototype has not been migrated or enabled in develop. Slice 24 is readiness
tooling and a private template, not an actual deployment or approved cutover.

| Slice | Draft PR | Base |
| --- | --- | --- |
| 1 | [#51](https://github.com/fuseai-fellowship/In-Browser-QA-Agent/pull/51) | develop |
| 2 | [#52](https://github.com/fuseai-fellowship/In-Browser-QA-Agent/pull/52) | slice 1 |
| 3 | [#53](https://github.com/fuseai-fellowship/In-Browser-QA-Agent/pull/53) | slice 2 |
| 4 | [#54](https://github.com/fuseai-fellowship/In-Browser-QA-Agent/pull/54) | slice 3 |
| 5 | [#55](https://github.com/fuseai-fellowship/In-Browser-QA-Agent/pull/55) | slice 4 |
| 6 | [#56](https://github.com/fuseai-fellowship/In-Browser-QA-Agent/pull/56) | slice 5 |
| 7 | [#57](https://github.com/fuseai-fellowship/In-Browser-QA-Agent/pull/57) | slice 6 |
| 8 | [#58](https://github.com/fuseai-fellowship/In-Browser-QA-Agent/pull/58) | slice 7 |
| 9 | [#59](https://github.com/fuseai-fellowship/In-Browser-QA-Agent/pull/59) | slice 8 |
| 10 | [#60](https://github.com/fuseai-fellowship/In-Browser-QA-Agent/pull/60) | slice 9 |
| 11 | [#61](https://github.com/fuseai-fellowship/In-Browser-QA-Agent/pull/61) | slice 10 |
| 12 | [#62](https://github.com/fuseai-fellowship/In-Browser-QA-Agent/pull/62) | slice 11 |
| 13 | [#63](https://github.com/fuseai-fellowship/In-Browser-QA-Agent/pull/63) | slice 12 |
| 14 | [#64](https://github.com/fuseai-fellowship/In-Browser-QA-Agent/pull/64) | slice 13 |
| 15 | [#65](https://github.com/fuseai-fellowship/In-Browser-QA-Agent/pull/65) | slice 14 |
| 16 | [#66](https://github.com/fuseai-fellowship/In-Browser-QA-Agent/pull/66) | slice 15 |
| 17 | [#67](https://github.com/fuseai-fellowship/In-Browser-QA-Agent/pull/67) | slice 16 |
| 18 | [#68](https://github.com/fuseai-fellowship/In-Browser-QA-Agent/pull/68) | slice 17 |
| Provider fix | [#69](https://github.com/fuseai-fellowship/In-Browser-QA-Agent/pull/69) | slice 18 |
| 19 | [#70](https://github.com/fuseai-fellowship/In-Browser-QA-Agent/pull/70) | provider fix |
| 20 | [#71](https://github.com/fuseai-fellowship/In-Browser-QA-Agent/pull/71) | slice 19 |
| 21 | [#72](https://github.com/fuseai-fellowship/In-Browser-QA-Agent/pull/72) | slice 20 |
| 22 | [#73](https://github.com/fuseai-fellowship/In-Browser-QA-Agent/pull/73) | slice 21 |
| 23 | [#74](https://github.com/fuseai-fellowship/In-Browser-QA-Agent/pull/74) | slice 22 |
| 24 | Release-readiness draft | slice 23 |

Slice 16 adds selected-draft conversational feedback, optional explicitly confirmed
goal updates, scoped message history, checkpointed proposals, and atomic revision
checks. Refinements share the original session's remaining token allowance;
they do not execute browsers, reset budgets or revise published plans. The full
backend run passed 462 tests, followed by four focused PostgreSQL refinement
checks and 25 FastAPI dashboard/gateway checks. See
[conversation refinement](conversation-refinement.md) for deployment and limits.

Slice 17 adds opt-in voice-file transcription with explicit transmission consent,
editable transcript previews, no automatic execution, bounded PCM-only audio,
and shared daily accounting. File upload is supported; live microphone capture
and compressed formats are not. The full local backend run passed 469 tests
including isolated PostgreSQL and owned Chromium fixtures. All 26 FastAPI
dashboard/gateway checks, both dashboard production builds and Compose validation
passed. See [voice workflows](voice-workflows.md). All three CI jobs for slices
15 and 16 passed. No live provider request, deployment or release gate is implied.

Slice 18 adds separately authorized, revision-pinned scheduled native suites,
expiring consent, occurrence limits, atomic admission, no catch-up bursts,
and cancellation/expiry checks at execution checkpoints. It inherits the native
saved-plan runtime rather than the adaptive browser transport. Failed or uncertain
occurrences pause instead of automatically replaying. Saved sessions are not
loaded. See [scheduled suites](scheduled-suites.md). Final verification is
478 passing full-backend tests followed by seven focused PostgreSQL/worker checks
and three contract/API checks. All 27 dashboard/gateway checks passed in the final
serial run with desktop/mobile captures inspected, both production builds and
Compose validation passed. The concurrent-load UI run had cold-navigation
timeouts; the serial run passed without relaxed timeouts or added retries.
All three CI jobs for slice 17 passed. Production unattended acceptance is not
claimed.

Slice 19 adds opt-in private native-run traces/final viewport captures and
digest-checked, run-ID-only downloads. On-demand comparisons require the same
test revision, target and viewport; pixel differences do not establish bugs or
promote a baseline. Four focused artifact/API checks, ten native browser checks
and the dashboard artifact flow/build passed. See [private evidence](protected-artifacts.md).

Slice 20 adds expiring digest-bound definition previews, selected atomic/idempotent
imports, conservative legacy mapping and bounded text-only workbooks. Source
UUIDs/history are preserved without overwriting native records; source history
is archived separately and native revisions start at 1. Six focused parser/API/
PostgreSQL checks and the selected-import dashboard flow passed. No actual source
data was imported. See [reviewed imports](reviewed-imports.md).

Slice 21 adds opt-in access-JWT verification, fixed issuer/audience/team/algorithm,
bounded JWKS refresh, backend roles and an explicitly provisioned fresh-database
binding checked by API and worker. Its isolation unit is a dedicated deployment,
database, credentials and artifact volume per team, not shared multi-tenant native
tables. Six focused signed-token/API/binding tests passed. No real IdP, tenant
database or production BFF was provisioned. See [hosted access](hosted-identity.md).

Slice 22 refreshes the opt-in workspace with compact navigation, light/dark
appearance, verified-role display and structured execution diagnostics. Existing
data, consent and API semantics remain unchanged; preferences store UI settings
only. Thirty-one dashboard/gateway tests passed across the serial run and the
additional dark-agent regression, with desktop/mobile
captures inspected. The concurrent-load run had a cold-navigation timeout, not
masked by longer timeouts. See [workspace refresh](dashboard-refresh.md).

Slice 23 provides frozen controlled fixtures/runtime hashes, a 216-trial equal-
budget matrix, zero-model inventory/restoration smoke, explicitly opted-in live
drafting/collection and a human-labelled evaluation reporter. Five report tests
and the eight-app real-browser smoke passed. These are synthetic foundation
checks, not live model accuracy or human-labelled acceptance. See
[controlled evaluation](controlled-evaluation.md).

Slice 24 adds a non-root, read-only private deployment template, structured DB
connection escaping/TLS and a fail-closed offline release checklist. Missing
evaluation, CI, matching digests/commits, named review or deployed evidence cannot
approve cutover. The checklist does not authenticate a reviewer or deploy anything;
underlying evidence requires independent human inspection. See
[release readiness](release-readiness.md). Hosted configuration, real human-labelled
held-out outcomes and deployed runtime acceptance remain required. The 80%
executability and improved-detection gates remain unmeasured; nothing has been
enabled by default or released by the tests above.

Final slice-24 cumulative backend verification passed 507 tests with real Chromium
and isolated PostgreSQL 18. The repeated eight-app smoke observed all fixtures,
with eight root-restoration revisits and zero model calls/live tokens. These
results do not constitute held-out accuracy or deployed acceptance. Both existing
and standalone private Compose configurations validated; the original 275-file
prototype manifest was unchanged. Final frontend/image checks are recorded in
the release-readiness draft's verification section.

A separate provider-endpoint correction normalizes the configured trailing API
suffix before passing it to the pinned SDK, which already supplies that suffix
in resource paths. A mocked HTTP path regression reproduced the previous default
and proxy 404s. Text-cache keys are versioned forward so old endpoint-derived
entries are not reused; no published plan or observation digest is rewritten.

Slice 13 adds scoped, fenced conversation storage, immutable observation/edge
records, initial/restoration/interaction action journals, zero-model legacy
discovery, budgeted LLM drafts and optional advisory critique. Model stage and
malformed-decision checkpoints survive provider pauses; uncertain browser actions
require acknowledgment and are not replayed. Session/Explorer-half and daily AI
reservations share one atomic transaction. The new operator API is opt-in.
The dependent slice 14 connects draft trials, publication and conversation UI;
this is not unrestricted functional testing or an unfamiliar-site accuracy claim. See
[Page Agent sessions](page-agent-sessions.md) for migration and permission limits.

Slices 12 and 13 CI passed all three jobs. Slice 13's final full local run passed
441 tests; focused branch/restoration, deadline, action
budget, correction/provider pause, real-worker/Chromium/PostgreSQL and atomic
session-budget checks also passed. A final cumulative run includes those added
regressions. All 17 existing FastAPI dashboard/gateway tests and the default
dashboard production build passed; Compose validation passed. No live provider
request, production migration or external website probe was used.

Slice 14 adds revision-checked draft editing, separately confirmed unsaved
anonymous trials, experimental results and restricted lossless native-plan
publication. Trial admission and publication are atomic and idempotent; editing
a draft cannot change a pinned trial or existing library definition. Ambiguous
targets, unsupported bindings, target writes and unconfirmed publication outcomes
remain blocked. See [workspace setup and boundaries](page-agent-workspace.md).
All 23 FastAPI dashboard/gateway browser checks pass, including mobile fit,
modal focus, reload without resubmission and retained conflict edits. Desktop
and mobile captures were inspected. The first cumulative backend run passed
445 tests; the final cumulative run passed 446, including the draft-action API
regression and intentionally failing experimental hypothesis. Both dashboard
build modes passed. One concurrent-load dashboard rerun timed out on initial
navigation; the serial rerun passed all 23 checks without retries or relaxed
timeouts. Evidence/option omissions are exposed without leaking private payloads.
The final focused Page Agent suite passed all 31 tests after those diagnostic
updates. All new commits use the existing contributor identity without generated
co-author trailers. The original 275-file source manifest remains unchanged.

Slice 15 adds separately enabled state-aware trials, immutable intent digests,
fresh semantic binding, three counted refresh attempts, exact origin/body POST
authorization, one-use dispatch permits and encrypted saved-session opt-in.
It does not grant ownership from creation receipts or allow existing-record
edits/deletes/cleanup. Autonomous v3 discovery and broader fixture ownership
remain follow-on work, not claimed complete by this bounded runtime slice.
The full local suite passed 455 tests; nine focused policy/browser/PostgreSQL
runtime checks and all 24 FastAPI UI/gateway checks passed. The added API scope
regression is checked separately. No live model quota or external writes were
used. See [scoped experiments](adaptive-experiments.md) for exact boundaries.

Current cumulative local verification at slice 11: 413 Python tests with real
Chromium and isolated PostgreSQL 18, 17 FastAPI dashboard/gateway checks, 11
existing dashboard save/delete checks, 7 API contract checks, 6 Express/server
checks, and 25 demo browser checks passed. Both production builds and Compose
configuration validation passed. Desktop/mobile captures were inspected.
The opt-in FastAPI dashboard build and 20 additional native CLI/router regression
checks also passed. Browser fixtures block third-party traffic and serialize
dashboard files; legacy fixtures explicitly select the Express backend.
Provider calls and dashboard API responses in UI tests were mocked. These
results do not establish deployed-worker acceptance or unfamiliar-site accuracy.
CI now installs Chromium before browser tests and checks stacked PR bases.

Slices 9-11 add bounded unauthenticated passive observations, persisted partial
evidence, a separately authorized exact-endpoint GET error probe, scoped
one-rule passive rechecks, optional advisory review and text-only XLSX export.
They do not implement arbitrary active probes, login testing, form submissions,
full accessibility conformance, or general Page Agent discovery. Reviews never
decide pass/fail or confirm business requirements. Old/query-sensitive evidence
does not gain implicit recheck eligibility. See the
[Site Analysis workspace guide](site-analysis-workspace.md) for setup and limits.

The older [feature parity log](feature-parity-progress.md) is historical; its
feature-branch numbers, baseline, and test counts are not this stack's status.
Use this file and each new PR's verification section for the current delivery.

## Merge order

1. Browser actions (`integration/01-browser-actions`), restoring #40.
2. Test lifecycle, restoring #41.
3. Demo workflows, restoring #42.
4. Shared AI accounting/cache, reconciling #44 with #50.
5. Workflow planning, reconciling #45 with #50.
6. Encrypted target sessions, restoring #46.
7. Durable jobs, restoring #47.
8. Opt-in FastAPI dashboard, restoring #48.
9. Persisted passive Site Analysis.
10. Explicitly authorized active checks.
11. Site Analysis workspace, evidence-linked review, rechecks, export.
12. Generic observed-state/control discovery and recovery.
13. Durable legacy/LLM Page Agent orchestration.
14. Conversation workspace, editing, unsaved trials, publication.
15. Opt-in adaptive authorization and journalled execution.
16. Conversational draft refinement and goal handoff.
17. Voice workflows.
18. Scheduled suites.
19. Protected traces and visual comparisons.
20. Reviewed legacy/workbook imports.
21. Optional hosted authentication and team isolation.
22. Dashboard refresh and compact navigation.
23. Controlled generalization evaluation.
24. Runtime acceptance, deployment, and reviewed backend cutover.

## Review and retargeting

The first draft targets develop. Each dependent draft targets its immediate
predecessor. After a predecessor merges, retarget the next PR to develop,
reconcile squash/history changes, inspect its isolated diff, and rerun its
tests. Do not merge the last branch into develop to bypass individual review.
Do not delete predecessor branches until dependent PRs have been retargeted.

Each PR records its current test results and limitations. Historical results
in feature documentation are not current verification. No provider quota,
application database migration, external write probe, or historical-data import
is part of automated integration testing. Preserve native CLI/API behavior,
relational storage, current migrations, and existing Docker entrypoints.

## Browser-action compatibility

Stored version-one `goto` remains an exact heading assertion, even though the
native CLI now supports navigation with the same action name. Stored plans must
not gain additional clicks merely because the CLI changed. Version-two plans
use explicit same-origin `navigate` for navigation. PR #50's provider router,
judge, interactive CLI, and natural-language parser are retained.

## Initial dependency audit

The baseline `npm ci` reported 11 vulnerabilities (2 moderate, 8 high,
1 critical). Dependency upgrades require separate review; no automatic audit
rewrite is applied during feature restoration. Backend cutover is not approved
by a passing mocked test suite alone.
