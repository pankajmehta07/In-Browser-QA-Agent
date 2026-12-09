# Feature-parity implementation progress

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

PR publication/merge is separate from implementation. Branch 2 is stacked on
branch 1; branch 3 is stacked on branch 2; branch 4 is stacked on branch 3;
branch 5 is stacked on branch 4.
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

## Remaining implementation, in agreed order

| Order | Work |
| --- | --- |
| 6 | Rules-first parsing, LLM fallback and grounded workflow generation. |
| 7 | Encrypted origin-scoped browser sessions, credential references and target policy. |
| 8 | Durable jobs, progress, cancellation, idempotency and restart handling. |
| 9 | Core dashboard wiring to FastAPI, including library operations and metrics. |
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

The shared dashboard still uses Express. Saved-plan endpoints now apply target
paths, variables, and repeats, but saved-session execution is explicitly blocked
until PR 7. Version-two plans can be saved and explicitly run through the
existing opt-in saved-plan endpoints; the LLM preview continues to produce
version-one drafts. No production database migrations, live provider tests or
external active probes were performed.
