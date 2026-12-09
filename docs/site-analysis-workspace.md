# Site Analysis workspace

Integration slice 11 connects the opt-in FastAPI dashboard to persisted scans,
separately authorized GET probes, exact-rule rechecks, advisory model review and
workbook export. Express, native audit/comparison, CLI and saved plans retain
their existing behavior. This is not a default runtime cutover.

Compose passes the analysis settings to the Python service with disabled/empty
defaults. It does not start workers, apply migrations or configure a production
dashboard authentication gateway. Supply the same reviewed settings to a worker
started outside that service environment.

## Setup

Review/apply additive migration 0010 after 0001-0009 using the existing migration
guide. It adds nullable review metadata without rewriting historical reports.
Use the private gateway in [the workspace guide](dashboard-fastapi-core.md), API
and a separate Linux/WSL worker. See [passive scans](passive-site-analysis.md) and
[authorized probes](authorized-site-probes.md) for scope settings.

The UI reads `/site-analysis/configuration` and requires confirmation before
queuing a check. New requests include the displayed `expected_scan_origin`;
scope changes between consent and admission are rejected. The worker also
checks its pinned full target against operator configuration before dispatch.
Configuration readiness is not proof of connectivity or authorization for writes.

Saved reports show partial evidence, coverage restrictions, request/byte counts,
job stages and cancellation. Tab storage remembers only a selected job ID;
PostgreSQL retains evidence. Reconnect/reload never resubmits work. Stopping is
not rollback; a completed operation need not mean a completed or passing test.

## Exact-rule rechecks

New observations use `observation_format:2`, with query-sensitive hashed identity
and explicit recheck eligibility. Historical reports retain their original
identities and do not gain implicit eligibility. Only query-free, fragment-free
observations of supported deterministic rules offer Recheck. Redacted URLs must
not silently reconstruct query-sensitive pages. Security probes are not replayed.

The request pins a reference rather than supplying a selector or URL:

```json
{
  "kind": "site_scan",
  "confirm_page_read": true,
  "expected_scan_origin": "https://your-authorized-staging.example",
  "recheck": {"scan_id": "00000000-0000-0000-0000-000000000001", "revision": 2, "finding_id": "observed-finding-id"}
}
```

Admission resolves same-scope evidence and validates revision, rule, eligibility,
origin and read-route policy. Execution pins one page and one rule, bounded by
30 seconds, 50 HTTP attempts and 2 MiB, without model calls or generated selectors.
It retains source provenance and reports `observed_again`,
`not_observed_on_recheck`, or `inconclusive`. Blocked/redirected evidence cannot
establish absence. Even a clean re-observation is not a business-test pass.

## Optional advisory review

`ENABLE_SCAN_REVIEW=false` by default. Enabling it uses the existing summary
model, shared daily ceiling, provider cooldown and validated cache. Opening a
report makes no provider call. Request AI review asks for explicit consent before
transmitting bounded finding evidence, never screenshots or raw page bodies.

`POST /site-analysis/{id}/review` requires `allowAI:true` and `expectedRevision`.
At most ten priority-sorted findings are included, with omissions reported.
Unknown/duplicate citations are rejected even when the model response matches its
schema. Empty evidence gets a deterministic zero-token response. Evidence
fingerprint and revision affect cache identity. Atomic persistence rejects a
review when its evidence revision changes mid-request.

Reviews are unverified suggestions, not requirements, exploit confirmation or
pass/fail decisions. Citation validation cannot prove free-text reasoning correct.
Observed reports remain unchanged; stale reviews are labeled. Quota responses
retain retry guidance, without automatic UI retries or enlarged budgets.

## Workbook export

Authenticated `GET /site-analysis/{id}/workbook` returns `.xlsx` worksheets for
Findings, Pages and Limitations, including report/job state and evidence revision.
Current advisory summaries are labeled. Fixed UUID-based filenames and bounded
stored evidence avoid caller-supplied paths. Every cell is inline text, even if it
starts with `=`; no formulas, macros, hyperlinks or external relationships are
generated. Structured XML/ZIP APIs add no production dependency.

Evidence paths may identify records; treat exports as private. This is a fixed
report writer, not a general-purpose spreadsheet engine. Production Excel
rendering remains manual acceptance work.

## Verification and limits

Local Chromium fixtures cover saved reports, consent, diagnostics, pinned
rechecks, opt-in review, workbook downloads, reload recovery and mobile bounds.
UI fixtures block third-party traffic, including external fonts, and run serially;
navigation and action timeouts are separate. Desktop/mobile captures are inspected.
Backend tests cover shared budgets/cache/invalid citations, cooldowns, revision
races, workbook XML safety, recheck scope and PostgreSQL review binding.

Model replies and dashboard API boundaries are mocked. No external probe/write,
production migration, live provider check or deployed-worker acceptance is claimed.
Full accessibility conformance, advanced website interfaces, team isolation and
held-out generalization remain separate release gates.
