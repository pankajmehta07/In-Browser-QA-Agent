# Develop integration stack

Baseline: `b7f6d28` (PR #50). Prototype source: `63a90e3` plus the
uncommitted source manifest captured on 2026-12-09. Source worktrees and
application databases are not modified by this integration.

Merged historical PRs are not proof that their changes reached develop.
The reviewed action, lifecycle, demo, AI, planning, session, job, and
dashboard work is being reconciled with the current CLI/provider/judge
implementation in new focused draft PRs.

## Published delivery checkpoint

As of 2026-12-09, slices 1-11 are implemented and published as drafts with the
capability boundaries below. No PR has been merged by this integration work.
Slices 12-24 below remain pending;
the complete prototype has not been migrated or enabled in develop.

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
