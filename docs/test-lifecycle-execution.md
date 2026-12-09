# Saved-plan lifecycle execution

PR 3 builds on the storage/provenance and version-two action PRs. It extends
the explicit saved-plan execution path in `python-services/`. The shared
dashboard still uses Express until the later dashboard integration PR.

## Reviewed execution and preflight

Existing saved-plan endpoints still require an enabled `ENABLE_SAVED_PLAN_RUNS`
flag, explicit execution consent, and a pinned revision. No ad hoc URL override,
new public route, schema migration, or automatic retry is added.

Before opening any browser, preflight validates the stored configuration,
repeat count, variables, operator browser settings, and target origin. Selected
suites preflight every definition before executing the first case. The current
test is checked for existence, but execution uses its selected historical
snapshot, not a later edit.

`configuration.target_url` may select a path/query within the operator's
`TARGET_APP_URL` origin. It cannot authorize another origin. Changed/flaky demo
variants add the corresponding query parameter only for localhost/127.0.0.1
on port 5173. Other targets must use the original variant. These checks are
not a complete network/redirect/subresource sandbox; target-policy work remains
separate.

PR 7 adds [secure target sessions](secure-target-sessions.md). A definition
requesting `use_saved_session: true` now loads encrypted, origin-scoped state
after explicit operator configuration; disabled/missing/expired state fails
preflight instead of silently running without authentication. Each iteration
still uses a fresh browser context; authenticated repeats reload saved state.

## Variables and record names

Bind non-secret test data through `configuration.variables`, for example
`{"project_name": "Rudra"}`. The literal placeholder `{{project_name}}` may occur
in any setup, test, or cleanup target/value. Binding preserves spaces and does
not modify actions or the immutable saved snapshot. The bound plan is validated
again, including action requirements and size limits.

- Custom literal names and named variables are supported; no fixture placeholder
  is mandatory. Missing variables, malformed/nested placeholders, and invalid
  bound plans stop execution before browser activity.
- `{{fixture_name}}` is optional. When referenced but not supplied, it receives a
  unique `QA-Agent-<12 hex characters>` name per iteration. Setup/test/cleanup in
  that iteration share it. Supplying a value preserves the tester's chosen name.
- Effective bindings are saved with results for debugging. They and definition
  snapshots are visible through APIs; do not store credentials/tokens here. The
  later secret/session integration must use encrypted references.
- Fixture metadata tracks the binding source and cleanup-step outcome. It does
  **not** prove that a record was created, owned, or removed: creation status is
  explicitly `not_verified`. A unique name is not proof of ownership.

## Repeats and outcomes

`reruns` is the number of explicitly requested executions, from 1 through 5.
They are repeat runs, not automatic healing/retries. Each executes setup, test,
and optional cleanup in a new browser. Repeats can perform writes multiple times;
review test data and cleanup accordingly.

All passed means `passed`; all failed means `failed`; mixed passed/failed means
`flaky`. Assertion or cleanup failure does not silently discard the other
iterations. Each selected test saves one aggregate record with its child runs,
original definition/revision, bindings, and actual run count. Metrics therefore
count saved test executions rather than double-counting their child iterations.
Suites count flaky tests separately; a flaky suite is not presented as a clean
pass.

A persistence error never replays website actions. An unexpected interruption
stops subsequent repeats/cases and returns 503 with unknown execution state,
`safeToRetry: false`, and any completed repeat results. These partial results
are **not persisted**; clients must not interpret them as a saved overall pass.
Durable job/restart handling remains PR 8. Cancellation closes the active browser
and stops future actions, including cleanup/repeats; completed writes cannot be
undone automatically.

## Optional cleanup and evidence

Cleanup remains editable and optional. When omitted, it is `not_configured`,
not a test failure. Records may remain. Only reviewed cleanup instructions run;
there is no inferred automatic deletion. The tester is responsible for ensuring
that authored cleanup targets disposable records; binding metadata is not an
existing-record protection/approval system.

On normal setup/test failure, skip remaining main steps and attempt configured
cleanup within the approved origin. `test_status`, `cleanup_status`, and
`cleanup_error` distinguish the main outcome from cleanup problems. A cleanup
failure makes the overall execution fail without erasing the primary evidence.

With existing screenshot capture enabled, the failing step is captured before
cleanup changes the page. Cleanup failures have their own evidence entry. The
first failure remains the primary run-linked screenshot. Capture failures do not
overwrite the assertion or prevent cleanup. Compatibility DTOs expose evidence
metadata, not arbitrary filesystem paths. Additional artifact-download and
trace/visual support remains later work.

## Visible execution

Set these in the terminal/environment that launches the FastAPI service, then
restart that service:

```powershell
$env:QA_HEADLESS = "false"
$env:QA_SLOW_MO = "150"
```

Headless remains the shared service's default for CI/deployment compatibility.
`QA_HEADLESS` accepts `true`/`false`; `QA_SLOW_MO` accepts integer milliseconds
0-2000. These are operator settings, not arbitrary client execution options.
The visible browser opens on the backend machine, not a remote dashboard user's
computer. Windows/macOS use their native display. Headed Linux needs a display
or installed Xvfb; fallback uses display :99 without leaving a stale global
DISPLAY for the next repeat. Parallel headed Linux sessions should use a shared
operator-managed display; independent display allocation is not added here.

## Verification

Run the normal Python suite and enable both existing opt-in test groups for
full verification: `MIGRATION_TEST_ADMIN_DSN` for an isolated disposable
PostgreSQL server and `RUN_PLAN_BROWSER_TESTS=1` for loopback Chromium fixtures.
Do not point migration tests at the application's database.

The tests exercise variable binding, custom/generated names, fresh storage,
repeat classification, suite-wide preflight, cancellation, persistence failure,
partial results, headed settings, optional cleanup, failure-before-cleanup
screenshots, immutable snapshots, and aggregate PostgreSQL readback. Provider
responses are mocked and no external write probes are used.
