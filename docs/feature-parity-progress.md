# Feature-parity implementation progress

> Historical feature-branch log, retained for provenance. For the current
> develop-based draft PR stack, verification and pending slices, see
> [develop integration status](develop-integration-status.md). The PR numbers
> and counts below refer to the earlier feature stack, not the current delivery.

Source reference: the original working tree in `In_Browser_QA_Agent`, including
its uncommitted prototype features. Destination: Fuse's `python-services/` and
shared dashboard, based on develop `40a0da5`. Original source files and databases
were not replaced. This document reports implementation, not remote PR status.

## Completed local implementation

| Order | Branch | Deliverable |
| --- | --- | --- |
| 1 | `feature/test-configuration-provenance` | Validated configuration/provenance, additive migration 0003, API readback/partial edits, atomic revision history and upgrade tests. |
| 2 | `feature/browser-action-parity` | Version-two control contracts/engine, additive migration 0004, preserved version-one semantics, control-aware failures, local browser fixtures and CI coverage. |
| 3 | `feature/test-lifecycle-execution` | Bound variables/custom names, explicit repeats, optional cleanup diagnostics, pre-cleanup evidence, operator headed mode and aggregate history. Secure saved sessions still depend on PR 7. |
| 4 | `feature/demo-workflow-parity` | Expanded browser-local Projects, Tasks/due dates, Users, Settings, Profile and Playground; retained Billing; DOM variants, native dialogs, responsive fixes and isolated browser regressions. |
| 5 | `feature/shared-ai-service` | Shared Groq configuration, atomic PostgreSQL budgets/usage, expiring validated cache, safe diagnostics, migration 0005 and mocked-provider/database coverage. Existing AI call paths integrated; workflow expansion stays in PR 6. |
| 6 | `feature/workflow-planning` | All-or-nothing explicit-command rules, shared-LLM version-two workflow fallback, parser provenance, compact control contracts/options and current-state grounding with focused clarification. No execution or dashboard cutover. |
| 7 | `feature/secure-target-sessions` | Encrypted origin-scoped target sessions/credential references, explicit operator capture, protected status/revocation, authenticated preview/execution and strict request boundaries. Migration 0006; no hosted/team auth or dashboard cutover. |
| 8 | `feature/durable-background-jobs` | Durable run/suite/workflow-preview queue, idempotent admission, pinned snapshots, progress/run links, cancellation, fenced leases and explicit non-replay recovery. Migration 0007; separate Linux worker, no dashboard cutover. |
| 9 | `feature/dashboard-fastapi-core` | Opt-in FastAPI Test Runner/Library/History, lifecycle/configuration editing, pinned job execution/progress, revision conflicts, duplication/bulk deletion, all-time metrics and private loopback gateway. Express remains the default. |

PR publication/merge is separate from implementation. Branch 2 is stacked on
branch 1; branch 3 is stacked on branch 2; branch 4 is stacked on branch 3;
branch 5 is stacked on branch 4; branch 6 is stacked on branch 5;
branch 7 is stacked on branch 6; branch 8 is stacked on branch 7;
branch 9 is stacked on branch 8.
Review each against its immediate dependency and merge in order, retargeting
to `develop` only after dependencies
land and the resulting diff is reviewed. Do not force-push or overwrite develop.

Storage/runner implementations include unit, PostgreSQL, and local Chromium tests. Provider
calls are mocked and browser writes use disposable loopback fixtures. Database
tests use a separate PostgreSQL 18 container, not the application's database.
PR 3 verification passed 247 Python tests with database/browser checks enabled,
plus the existing three Node tests.
The installed FastAPI/Starlette test client emits an upstream httpx deprecation
warning. See [lifecycle execution](test-lifecycle-execution.md) for PR 3's behavior
and verification commands.

PR 4 adds frontend-only regression fixtures; no backend runtime or database
changes. See [target demo workflows](target-demo-workflows.md) for demo
credentials, browser-local persistence, simulated role limitations and tests.
Verification passed 25 target-app browser tests, 247 Python tests with database
and browser checks enabled, 20 existing Node/dashboard tests, and both frontend
builds. PostgreSQL tests used an isolated disposable container, now removed.

PR 5 verification passed 277 Python tests with PostgreSQL 18 and Chromium
enabled, 25 target-app browser tests, 20 existing Node/dashboard tests and both
frontend builds. Provider responses were mocked. Compose configuration was
validated with a non-secret placeholder, not a deployment or image-build test.
An existing dashboard test hit its four-second cold-start page-load timeout on
the first run; the complete isolated rerun passed without frontend changes.
See [shared AI service](shared-ai-service.md) for migration, accounting caveats,
private diagnostics and the boundary between application and provider quotas.

PR 6 verification passed all 292 Python tests with isolated PostgreSQL 18 and
Chromium enabled (no skipped tests), the three Node parser tests and both frontend
production builds. The disposable database container was removed after testing;
the application database and original prototype were not changed. Provider HTTP
responses were mocked. CI now runs the new read-only control-contract browser
fixture explicitly. The existing Starlette/httpx warning remains non-failing.
See [workflow preview](dashboard-instruction-preview.md) for grammar, provenance,
current-state limits and deferred discovery/session work.

PR 7 verification passed all 311 Python tests with isolated PostgreSQL 18 and
Chromium enabled, three Node parser tests, both frontend builds and a Compose
configuration check with a non-secret placeholder. No live credentials/provider
or external writes were used. See [secure target sessions](secure-target-sessions.md)
for migration 0006, operator setup, expiry/revocation, API gating and strict
redirect/WebSocket limitations. Manual headed login, deployed TLS/proxy access
and combined Docker runtime acceptance remain unverified.

PR 8 verification passed all 341 Python tests with isolated PostgreSQL 18 and
Chromium enabled, three Node parser tests, both frontend builds, and Compose
configuration validation with a non-secret placeholder. Database race/recovery
tests and the local browser cancellation fixture passed; provider boundaries were
mocked. No production migration or external write probe was performed. See
[background jobs](background-jobs.md) for explicit recovery, the Linux Docker/WSL
worker requirement, and remaining deployed-worker/process-kill acceptance checks.

## Remaining implementation, in agreed order

PR 9 verification passed 341 Python tests with isolated PostgreSQL 18 and Chromium,
30 dashboard/gateway browser tests in a serial run, three Node parser tests, and
25 target-app browser tests. Both frontend builds and Compose configuration
validation passed. Desktop/mobile screenshots were inspected. A combined browser
test run concurrent with a production build hit two cold-start page-load timeouts;
the complete serial rerun passed without changing the existing test timeouts.
The disposable PostgreSQL container was stopped/removed after verification.
Provider and dashboard API responses were mocked for UI tests; no live provider,
application migration or deployed Linux worker acceptance was performed. See
[FastAPI dashboard](dashboard-fastapi-core.md) for private gateway setup and limits.

| Order | Work |
| --- | --- |
| 10 | Persisted bounded multi-page passive site analysis. |
| 11 | Explicitly authorized active/security probes and evidence. |
| 12 | Site Analysis UI, rechecks, conclusions and workbook export. |
| 13 | Page discovery and observed control contracts. |
| 14 | Durable Page Agent orchestration, questions, permissions and QA planning. |
| 15 | Page Agent conversation workspace and draft editor/publication/execution. |
| 16 | Voice recording/transcription workflow. |
| 17 | Scheduled regression suites. |
| 18 | Trace downloads and visual baselines/diffs. |
| 19 | Reviewed workbook/legacy import writer. |
| 20 | Hosted authentication, roles and team isolation. |
| 21 | Docker/runtime integration, acceptance tests and default FastAPI cutover. |

## Current runtime boundary

The shared dashboard uses Express by default, with an opt-in FastAPI core workspace
described in [FastAPI dashboard](dashboard-fastapi-core.md). Saved-plan endpoints now apply target
paths, variables, and repeats. PR 7 adds opt-in encrypted saved-session execution
and operator access controls; it remains disabled by default. Version-two plans can be saved and explicitly run through the
existing opt-in saved-plan endpoints; instruction preview now produces review-only
version-two drafts through rules or shared AI. The native `/instructions/run`
helper retains its five-action version-one contract. No production database migrations, live provider tests or
external active probes were performed.
