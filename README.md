# In-Browser QA Agent

BrowserQA is a Fusemachines AI Fellowship capstone: a React testing workspace
backed by Python/FastAPI, Playwright, existing LLM services and PostgreSQL.

## Architecture

```text
React dashboard -> FastAPI (backend/app.py) -> Playwright / LLM / PostgreSQL
Page Agent CLI mode -> native Python proposer / judge / approved action loop
Standalone CLI / native API -> python-services/ (retained independently)
```

Node runs frontend development/build tools and JavaScript/browser tests. There
is no Express API or Node backend worker. The retained
`VITE_DASHBOARD_BACKEND=express` value selects an older UI compatibility view,
not an Express server. The default full dashboard and optional native FastAPI
workspace are preserved.

## Features

- Test Runner: explicit natural-language steps, grounded resolution, execution
  diagnostics, healing review, reruns, screenshots and traces.
- Site Analysis: accessibility, deterministic checks and evidence-grounded LLM
  analysis, findings, workbook export and reviewed follow-up tests.
- Page Agent: legacy discovery, grounded LLM v2, adaptive v3 and native CLI
  proposer/judge mode; draft editing, conversational refinement and trials.
- Saved tests, history, optional cleanup, visual baselines, schedules, workbook
  imports, encrypted target sessions and authorization controls.

Experimental expectations and partial coverage are not proof of correctness.

## Local Setup

Requires Python 3.12, Node.js 22+, npm, PostgreSQL and Playwright Chromium.
From the project root in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
npm ci
python -m pip install -r backend/requirements-dev.txt -r python-services/requirements.txt
python -m playwright install chromium
Copy-Item .env.example .env
```

Configure root `.env` with `DATABASE_URL` and the existing provider key. Never
commit private configuration. Start a dedicated local prototype database:

```powershell
docker compose -f compose.prototype.yaml up -d
```

Default database host: `127.0.0.1:55432`, as shown in `.env.example`. Never use
the native CLI's separate `DB_*` database schema for the prototype.

In three separate terminals at the project root:

```powershell
npm run dev:server
```

```powershell
npm run dev:dashboard
```

```powershell
npm run dev:target
```

Activate the Python environment in terminals running Python commands. Default
addresses: API `http://127.0.0.1:4000`, dashboard `http://127.0.0.1:5174`, demo
`http://127.0.0.1:5173`. `VITE_API_URL` overrides the dashboard API address.

## Existing Installations

SQL now lives under `backend/migrations/`. Runtime files use root `data/` or
`QA_DATA_DIR`. Legacy `server/.env`, encryption keys, screenshot/trace URLs and
visual baselines remain readable. Do not delete old local data or keys.

```powershell
python -m backend.migrate_layout
python -m backend.migrate_layout --apply
```

The first command is a dry run. Apply refuses conflicts, verifies copies and
retains originals. It changes no database records. Read the [migration and
rollback rules](docs/runtime-layout.md). Old JSON records use the separate,
explicit `npm run db:import` command.

## Native CLI and API

```powershell
npm run cli -- --help
npm run dev:native-api
```

The native API starts on port 8000. Its configuration, native database and CLI
options remain under `python-services/`. Integrated CLI mode starts anonymously,
requires explicit website authorization and reviews each plan. It no longer
requires `AGENT_ALLOWED_ORIGINS`; hosted target restrictions still apply.

## Performance Boundaries

Conversation reads batch draft-status and job lookups; conversation lists and
provider-resume sweeps use compact database projections. Daily AI usage is
aggregated in PostgreSQL without the former 1000-record reporting cap. Budget
reservations, cooldowns and schema validation remain authoritative.

One generation worker and two bounded execution workers run in one API process.
Queue claims are atomic and scope-aware: overlapping origins, API dependencies
or credential bindings serialize; unknown scopes use a global reservation.
Native CLI approvals and uncertain actions retain their reservations. Selected
suites pin revisions before queueing, and coordination keys never grant permission.
Terminal native actions have an explicit inspection acknowledgement to release
their reservation without clearing the journal or retrying any action. Changed
action evidence invalidates an earlier acknowledgement. Exclusive-owner startup
marks orphaned running work interrupted/failed rather than replaying it.

Screenshot differences use native Pillow operations and run off the API event
loop. Workbook parsing is also offloaded, with existing upload limits retained.
Sequential jobs/suites may reuse Chromium, but each run has a fresh context;
native CLI execution keeps its existing runtime. Session polling is single-flight
and aborts on cleanup. Page Agent loads as a separate dashboard bundle.

New session checkpoints reference immutable, content-addressed observation
revisions in `agent_snapshots`. Unchanged observations are not rewritten. Snapshot
and checkpoint writes commit together; missing snapshots fail closed. Reads
hydrate the original session contract, including independent root controls.
Legacy inline and `graph-v1` records remain readable; published graphs, digests
and saved plans are not rewritten. Older code must hydrate the new storage format
before reading newly saved sessions; do not downgrade against these rows blindly.

Prompt version 6 can factor repeated observed control contracts into a lossless,
self-contained dictionary. Offered references, authorization and outcome evidence
are retained; context diagnostics report saved bytes. Identical in-flight model
requests share one reservation only within the same session budget domain, while
each caller still validates the result. Distinct requests retain atomic limits.
Expired AI/model caches are removed in bounded batches; reservations, journals,
observations, approvals and budget records are never cache-cleanup targets.

The library and history use optional cursor pagination, server-side search and
filters. Cross-page selection, schedules, pinned editing and full-suite execution
remain available. Existing unpaged REST responses and native API array responses
retain their original shape. Full run evidence is fetched only when selected.

Use one API process for native CLI conversations: a PostgreSQL runtime ownership
lock rejects a second API owner for the same team. Internal workers do not require
multiple Uvicorn processes. This pass does not increase token/action budgets or
claim measured unseen-website accuracy; production load and held-out evaluations
remain separate release requirements.

## Verification

```powershell
npm run test:unit
npm run test:native-python
npm run test:workspace-ui
npm run test:agent-ui
node --test tests/native-cli-ui.test.mjs
npm run test:analysis-ui
npm run build -w apps/dashboard
npm run build -w apps/target-app
npm run test:integration
```

Database checks require a disposable `QA_TEST_DATABASE_URL`. Native CLI browser
fixtures require `QA_RUN_CLI_BROWSER=1`. Live provider/evaluation runs are opt-in.

## Documentation

- [Combined UI/CLI setup](docs/prototype-cli-integration.md)
- [Runtime layout and Express removal](docs/runtime-layout.md)
- [Page Agent reliability](docs/page-agent-reliability.md)
- [Target demo workflows](docs/target-demo-workflows.md)
- [Native shared AI service](docs/shared-ai-service.md)
- [Native secure target sessions](docs/secure-target-sessions.md)

Older integration documents describe historical stages; this README and
`docs/runtime-layout.md` describe current startup and storage locations.

## Project Members

| Name | Email |
| --- | --- |
| Neev Badu | baduneev7@gmail.com |
| Pankaj Kumar Mehta | 123pankajmehta@gmail.com |
| Aradhya Dhungel | aradhyadhungelr@gmail.com |
