# Durable background jobs

PR 8: `feature/durable-background-jobs`, stacked on `feature/secure-target-sessions`.
This adds an opt-in PostgreSQL queue and a separate worker. It does not replace
the synchronous endpoints or switch the dashboard away from Express.

## Supported work

- `run`: one saved test at an explicitly reviewed revision.
- `suite`: up to ten unique saved tests, each pinned to a reviewed revision.
- `workflow_preview`: read-only observation and rules/LLM draft generation.

Site scans, Page Agent conversations and schedules are later ports; unsupported
job kinds are rejected, not accepted as placeholder successes. Preview jobs do
not save or execute generated tests and do not wait for conversational input.

## Setup and worker runtime

1. Back up and rehearse the additive `0007_background_jobs.sql` migration on an
   isolated copy. Apply it explicitly using the existing migration procedure.
   API/worker startup never applies migrations.
2. Supply the existing DB, target and optional provider/session environment.
3. Set `ENABLE_BACKGROUND_JOBS=true` for the API and worker. It defaults to false.
4. Configure a private high-entropy `SESSION_ADMIN_TOKEN` of at least 32 characters.
   This reuses PR 7's operator gate: either jobs or sessions being enabled requires
   the bearer header on ALL non-health FastAPI HTTP routes.
5. Start the FastAPI service and a separate worker against the same database,
   `JOB_SCOPE` and exact `TARGET_APP_URL`.

| Setting | Default / limits |
| --- | --- |
| `JOB_SCOPE` | `service`; operator namespace, not tenant identity. |
| `JOB_LEASE_SECONDS` | 60; integer 30..300. |
| `JOB_POLL_SECONDS` | 2; integer 1..30. |
| `ENABLE_SAVED_PLAN_RUNS` | Must be enabled to submit and execute run/suite jobs. |
| `ENABLE_INSTRUCTION_PREVIEW` | Must be enabled to submit and execute preview jobs. |

Use Linux Docker/WSL for the worker. The existing async Psycopg persistence needs
a selector loop on native Windows, while Playwright subprocesses need a proactor
loop. The command refuses that unsupported combination with an explanation.
Unit/queue/browser component tests on Windows do not prove a deployed Linux worker.

Example Docker commands from the Fuse repository root, after private environment,
authorized targets and migrations are configured:

```powershell
docker compose build python-services
docker compose up -d postgres python-services target-app
docker compose run --rm python-services python -m core.job_worker
```

For an already configured Linux/WSL Python environment, from `python-services/`:

```bash
python -m core.job_worker
python -m core.job_worker --once
```

`--once` processes at most one available queued job. Empty queues exit normally.
No worker is automatically spawned by API startup and no daemon was started by
the PR's tests. A worker processes one active job per operator namespace; extra
workers use PostgreSQL claim fencing rather than executing the same queue row.
Do not change target aliases/paths between API and worker: the exact target URL
is pinned and a changed value stops execution for review.

The bearer token is never a frontend Vite variable. Use a trusted operator client
or backend proxy over private/TLS access. The current dashboard does not yet send
the token or poll these endpoints; that wiring remains a separate PR.

## Submit, inspect and cancel

`POST /jobs` requires an `Idempotency-Key` header (1..128 ASCII letters/digits or
`_.:-`). Use a stable, unique key for one exact reviewed operation. Repeating it
returns the same job, including after disconnect/restart; using it for changed
work returns 409. Duplicate submission does not reload a deleted revision.

Headers:

```text
Authorization: Bearer <private operator token>
Idempotency-Key: reviewed-project-suite-001
Content-Type: application/json
```

Run request:

```json
{
  "kind": "run",
  "tests": [{"test_id": "<saved-test-uuid>", "revision": 1}],
  "confirm_execution": true
}
```

Use `kind: suite` with up to ten unique selections. Every revision is loaded and
validated before enqueueing; the job stores complete pinned snapshots, not a
pointer to mutable latest definitions. Editing or deleting the library entry
does not silently change queued work. Pinned job data is capped at 1 MiB.

Read-only generation request:

```json
{
  "kind": "workflow_preview",
  "instruction": "Inspect the login page and prepare a reviewed workflow",
  "confirm_page_read": true,
  "allow_ai": true,
  "use_saved_session": false
}
```

The server supplies the target; client target/scope overrides are rejected.
Strict boolean consent is required. Workflow jobs use existing AI budgets, cache,
redaction and error diagnostics. No website write steps run during preview.

Submission returns 202, the job ID and a `Location: /jobs/{id}` status URL:

| Endpoint | Behavior |
| --- | --- |
| `GET /jobs?limit=50` | Bounded operator-scoped list; maximum 100. |
| `GET /jobs/{id}` | Status, bounded progress/checkpoints and final result. |
| `POST /jobs/{id}/cancel` | Requires `{"confirm": true}`. |
| `POST /jobs/{id}/resume` | Requires explicit confirmation and the recovery rules below. |

List/detail omit pinned payloads, request hashes and worker lease tokens. Progress
records the unit/repeat and last step STARTED, not a step pass. The last 50 progress
events are retained; completed test units link to persisted `saved_run_id` values.
Saved run results include `background_job.id` and `unit` for correlation when a
run commit succeeded but the worker did not checkpoint its response.

`completed` means processing finished; the result's QA status can still be failed,
flaky, needs input or incomplete. Read the result rather than treating a completed
job as a passing test. No raw exception text is stored as a worker error.

## Cancellation and recovery

Queued cancellation is immediate. Running cancellation becomes `cancelling` and
is checked before steps/repeats and on the heartbeat (at most five seconds between
heartbeats, excluding infrastructure delay). The worker cancels the task and
attempts browser cleanup. No later cleanup/write action is deliberately started
after the worker observes cancellation. An already issued browser or database
operation may still complete; cancellation does not undo website changes.

Worker claims and progress/finalization are fenced by owner token and an unexpired
database lease. A stale owner cannot renew or overwrite recovered jobs. Queue
claims serialize active work per namespace; this is not a global lock across
independently configured operator scopes or an atomic transaction with a website.

On worker polling/start, expired running/cancelling jobs become `interrupted`.
They are NOT automatically put back in the queue. Database/provider connection
recovery never means automatic replay of an uncertain website action. Queued jobs
survive restarts and can be claimed normally.

Explicit recovery options:

- Interrupted/failed read-only previews can be resumed with `{"confirm": true}`,
  at most three times. An in-flight provider request may already have consumed
  budget; inspect safe diagnostics and respect provider retry delays.
- An interrupted suite with untouched tests can resume with
  `{"confirm": true, "skip_uncertain": true}` after reviewing site state/history.
  Completed tests are skipped, uncertain started tests are marked
  `skipped_uncertain`, and only pending tests execute. The final QA status remains
  incomplete when uncertain tests were skipped.
- An uncertain single run is not replayable through resume. Reconcile site state,
  review the test and submit a separately confirmed operation with a new key.
  Cancelled jobs are not resumable. Repeated resumes are bounded to three.

Do not make an integration client silently generate a fresh key after a timeout.
Keep idempotency rows for the required retry horizon: deleting them removes that
duplicate-request protection. No automatic retention/deletion policy is installed.

This is not an exactly-once guarantee for external effects. A crash can occur
after a website write or run-history commit but before the checkpoint. The job
preserves uncertainty and requires review. Recovery cannot terminate a partitioned
process instantaneously or prove what the website committed. Use disposable
staging data and never run external write probes in CI.

## Data and verification boundaries

Jobs persist in the existing PostgreSQL database, including reviewed test snapshots
and draft results. These are private QA data, not encrypted secret storage. Never
put real passwords/API keys in instructions or test variables. Saved browser state
and credential values stay in the PR 7 encrypted store and are not copied into job
payloads; session policy is rechecked at execution. Evidence can contain private
application data and remains under existing evidence access controls.

Tests cover contracts/consent, duplicates and conflicts, pinned revisions, queue
claim races, lease expiry and stale-owner fencing, progress, explicit resume,
cancellation, provider diagnostics and a real local browser write followed by
cancellation. PostgreSQL tests use isolated databases; provider calls and legacy
run persistence in the cancellation browser fixture are mocked. No production
migration or live provider/external write test is performed. Full Linux worker
image deployment, proxy/TLS configuration and process-kill acceptance remain
operator acceptance work; unit failure simulation is not proof of all crash modes.
