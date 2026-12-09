# Expiring scheduled suites

Scheduled suites are opt-in in the FastAPI Test Library. They reuse the native
saved-plan executor and fenced background queue. They do not schedule Page Agent
discovery, regenerate plans, use models, or change published definitions.

Apply migration `0014_suite_schedules.sql` through the reviewed migration process.
Enable `ENABLE_SCHEDULED_SUITES`, `ENABLE_BACKGROUND_JOBS`, and
`ENABLE_SAVED_PLAN_RUNS` only on a private operator deployment. Configure a strong
`SESSION_ADMIN_TOKEN`. Start the existing worker in Linux Docker/WSL. No separate
cron process is needed: each worker poll admits due occurrences transactionally.
The feature remains disabled by default and the Express dashboard is unchanged.

Select up to five current reviewed revisions, choose Schedule selected, and
authorize their repeated setup, test, and cleanup actions on the displayed
operator target. This consent includes the consequences of the reviewed actions;
public access to a website is not permission to change its records. Use only
authorized testing environments and disposable data. The scheduler inherits the
native saved-plan runner's permission/locator behavior; it is not the hardened
adaptive Page Agent transport or an authorization system for arbitrary websites.
Encrypted saved sessions and more than one repeat per test are not supported by
this slice. Do not place credentials or sensitive data in saved instructions.

Defaults are one-minute initial delay, hourly cadence, 24-hour consent lifetime,
and at most three occurrences. Limits are 20 enabled schedules per operator
namespace, five tests per suite, 24 occurrences, seven-day lifetime, and hourly
minimum cadence. Times are stored and compared in PostgreSQL; the UI displays
the browser's local timezone. An occurrence may be delayed by another active job.

Each occurrence copies the pinned snapshots to a durable suite job, with a unique
schedule/occurrence key. Concurrent workers cannot admit duplicate occurrences.
Queue admission and the schedule counter advance in the same transaction.
Downtime does not produce catch-up bursts: the next due time is based on the
latest admission, not the number of missed intervals. Only one occurrence per
schedule may remain queued or active.

Changing/deleting a selected definition, changing the operator target, consent
expiry, cancellation, or reaching the run cap stops further admission. Failed,
flaky, cancelled, interrupted or uncertain occurrences pause the schedule for
review; there is no automatic replay or automatic reauthorization. Create a new
schedule with new consent after investigating. A past passing occurrence is not
proof that future website behavior or test data is unchanged.

Before browser execution and each native execution checkpoint, the worker checks
the schedule's live consent, expiry, target, revisions and pinned payload. Cancel
schedule also cancels its queued job or requests cancellation of its running job.
An already dispatched action may finish; cancellation cannot undo it. Runtime
worker leases and uncertain-test handling remain unchanged. Disabling the feature
blocks scheduled execution; explicit cancellation remains available through the
operator API while the background queue is enabled.

The operator API adds configuration/list/create and confirmed cancellation under
`/schedules`. Creation requires `Expected-Target`, `Idempotency-Key`, current
test/revision selections and `confirmRepeatedExecution: true`. Idempotent response
retries never renew expired/cancelled consent. List responses omit plan snapshots.
Schedule IDs/occurrences are included in persisted run provenance and existing
job history. No schedule is imported or enabled automatically.

Verification uses disposable PostgreSQL, concurrent tick/worker tests, an owned
Chromium fixture, mocked persistence/provider boundaries, and browser consent and
reload tests. Live unattended production acceptance, hosted tenant isolation,
and cron/calendar time-zone policies remain outside this delivery.
