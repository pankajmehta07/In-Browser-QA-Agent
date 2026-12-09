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

These are local branches, not automatically published or merged PRs. Branch 2
is stacked on branch 1: review/merge 1 first. Until then, reviewing 2 against 1
shows only action-engine changes. After merge/rebase as appropriate, its final
integration target is `develop`. Do not force-push or overwrite develop.

Verification: 215 Python tests passed with PostgreSQL migration and Chromium
fixture tests enabled; the existing three Node tests also passed. Provider calls
were mocked and browser writes used disposable loopback fixtures. The test run
used a separate PostgreSQL 18 container, not the application's database. The
installed FastAPI/Starlette test client emits an upstream httpx deprecation warning.

## Remaining implementation, in agreed order

| Order | Work |
| --- | --- |
| 3 | Complete lifecycle: variable/custom-name binding, repeats, headed mode, fixture tracking and failure/cleanup evidence. Saved-session execution depends on the secure session store in 7; do not silently ignore an enabled session setting. |
| 4 | Updated demo app workflows and regression fixtures. |
| 5 | Shared AI provider settings, budgets, usage, cache and diagnostics. |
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

The shared dashboard still uses Express. Configuration storage is not yet
configuration execution: target/session/variable settings do not take effect in
the shared runner until their dedicated integration work. Version-two plans can
be saved and explicitly run through the existing opt-in saved-plan endpoints;
the LLM preview continues to produce version-one drafts. No production database
migrations, live provider tests or external active probes were performed.
