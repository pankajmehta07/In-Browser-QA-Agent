# Opt-in FastAPI core workspace

Integration slice 8 connects Test Runner, Test Library and Run History to Fuse's existing
`python-services/`, without copying the prototype backend or changing the default
Express workspace. It is stacked on `integration/07-durable-jobs` (PR #57).

## Prerequisites

- Review/apply migrations 0001 through 0007 using the existing migration guide.
  No new migration is introduced by this PR. Back up application data first.
- Configure the Python API's database and one authorized `TARGET_APP_URL`.
- Enable `ENABLE_BACKGROUND_JOBS=true`, `ENABLE_SAVED_PLAN_RUNS=true`, and,
  for generation, `ENABLE_INSTRUCTION_PREVIEW=true`.
- Configure `SESSION_ADMIN_TOKEN` privately (at least 32 characters). All non-health
  API routes are gated when jobs are enabled. The gateway needs the **same token**
  in its private `DASHBOARD_OPERATOR_TOKEN` environment variable.
- Start the Python API and separate Linux Docker/WSL worker described in
  [background jobs](background-jobs.md). Native Windows combined async PostgreSQL
  and Playwright worker execution is not supported. A queued job does not imply a
  worker is online. The UI does not start workers or apply migrations.
- Groq configuration/budget is required for non-rule generation. Session reuse is
  optional; capture a session with PR #56's operator tools, not by placing credentials
  in instructions, variables or configuration JSON.

## Start the local workspace

In a separate terminal, with the private gateway token supplied by your approved
local secret mechanism, run from the Fuse worktree:

```powershell
# Run from your checked-out repository root.
$env:VITE_DASHBOARD_BACKEND = 'fastapi'
$env:DASHBOARD_FASTAPI_URL = 'http://127.0.0.1:8000'
npm run dev:dashboard
```

Vite uses port 5174, or reports the next free port. `DASHBOARD_OPERATOR_TOKEN`
must already be present in this terminal's environment; it is not a `VITE_`
variable. Never put the token in the command line, committed files, URL, frontend
source, browser storage, or a `VITE_*` variable. Vite doesn't automatically load
`server/.env` or the Python service's environment. Set `VITE_API_URL` only to a
trusted same-origin gateway prefix, normally leave it unset (`/api`).

To return to the unchanged Express UI, clear the mode variable and restart Vite:

```powershell
Remove-Item Env:VITE_DASHBOARD_BACKEND
npm run dev:dashboard
```

FastAPI development mode binds to loopback by default. Do not override its host
with `--host 0.0.0.0`, expose it through a public tunnel, or treat the Vite gateway
as production authentication. It additionally rejects non-loopback sockets/hosts,
foreign origins/fetch sites, non-JSON writes, unsupported methods/routes, and
upstream redirects. Only the configured loopback HTTP backend receives the
operator credential; incoming Authorization/cookie headers are not forwarded.
API errors are returned through the existing JSON contract, not raw exception logs.

Production builds can include this UI using the same **non-secret** mode flag,
but static `vite preview` does not supply the credential gateway. A deployed
authenticated reverse proxy, authorization and runtime acceptance remain slices 21/24
work. Do not deploy this single-operator development gateway to a team network.

## Data flow and review boundaries

| Action | Backend contract | Behavior |
| --- | --- | --- |
| Load Library / History / metrics | `/compat/tests`, `/compat/runs`, `/compat/metrics` | Shared PostgreSQL data; metrics are all-time, not inferred from 50 recent runs. |
| Create / edit | POST `/compat/tests`, PUT `/compat/tests/{id}` | Retains plan/configuration/provenance; edit carries `expectedRevision`; conflict preserves the local form. |
| Revision history | GET `/compat/tests/{id}/revisions` | Read-only historical snapshots. No implicit restore or execution of an old revision. |
| Duplicate | POST `/compat/tests` | New identity with copied lifecycle/configuration; history is not duplicated. |
| Bulk delete | Confirmed individual DELETEs | Only the snapshotted selection; partial outcomes shown; unconfirmed IDs stay selected; run history retained. Not atomic. |
| Generate plan | POST `/jobs` (`workflow_preview`) | Explicit page-read/provider consent; compact observations; no automatic test execution or publication. |
| Run / selected suite | POST `/jobs` (`run` / `suite`) | Explicit review of names/revisions; 1-10 pinned definitions; setup/test/optional cleanup and saved-session selection come from stored configuration. |
| Monitor / cancel | GET `/jobs/{id}`, POST `/jobs/{id}/cancel` | Status/checkpoints and known run references; cancellation is not rollback. |
| View evidence | GET `/compat/runs/{id}` and screenshot endpoint | Phase steps, status, errors, cleanup result and recorded raw result. Screenshot access remains separately opt-in. |

The form includes setup/test/optional cleanup step editing and ordinary
configuration fields. Advanced definition JSON exposes the full versioned schema,
variables and metadata without dropping fields the editor does not otherwise
display. Invalid JSON or unsupported server contracts block saving. Generated
metadata retains parser source, partial coverage, review requirement and job ID.
Generation only observes the current page; discovery of later forms/states stays
in later Page Agent slices. A draft with issues requires tester correction, not a coverage claim.

Execution always uses a saved revision. Unsaved changes disable the composer run
button. Editing instructions never silently executes a newly generated or
outdated plan. After a successful write followed by failed refresh, the UI reports
the write as successful and asks for refresh instead of encouraging another write.

Each confirmation creates an idempotency key. Repeated submissions from that
same open confirmation use the same key. The UI does not automatically retry
writes, replay interrupted tests, or resume uncertain suites. A new confirmation
is a new operation: after ambiguous failures, inspect the job list/history/site
before submitting again. Job recovery rules remain PR #57's explicit operator flow.

Only the last selected job ID is stored in tab `sessionStorage`; backend
checkpoints/results remain in PostgreSQL. Reload reconnects via GET, not a new
POST. Other jobs can be opened from Recent operations. Network failures stop
monitoring with an explicit reconnect action. Leaving the UI does not cancel a job.
Job `completed` means processing finished; the separate QA outcome may be failed,
flaky or incomplete. Results load through persisted run IDs, not guessed outcomes.

## Verification

```powershell
npm test
npm run test:requests -w apps/dashboard
npm run test:api -w apps/dashboard
npm run test:fastapi -w apps/dashboard
npm run test:workspace -w apps/target-app
npm run build -w apps/dashboard
npm run build -w apps/target-app
```

Use the existing isolated PostgreSQL/Chromium Python suite as well. UI tests mock
API/provider boundaries; gateway tests use a real loopback HTTP backend. They
cover revision conflicts, preserved provenance, duplicate/bulk-delete behavior,
consent/pinned execution, reload without resubmission, cancellation, generation,
editable optional cleanup, completed-job QA outcomes and mobile dialog bounds.
No external write probe or live provider call runs in CI. Screenshots, when
requested with `BROWSERQA_CAPTURE_UI=1`, go under ignored `output/playwright/`.

Manual acceptance on the configured Linux worker is still required: save a
reviewed demo plan, generate without executing, run individual/selected cases,
cancel safely, reload progress, inspect failure/cleanup evidence, and verify the
saved session flow. This PR does not claim a deployed end-to-end acceptance run,
live Groq connectivity, team isolation, Site Analysis, Page Agent, schedules,
imports, visual baselines or default runtime cutover.
