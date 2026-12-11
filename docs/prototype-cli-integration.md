# Full Prototype and Native CLI

## What Changed

The earlier integration preserved a narrower FastAPI workspace, not the full
local prototype. This branch imports the prototype source, including local UI
polish and uncommitted feature work, while preserving `python-services/`.
The original checkout, database and secrets are not changed or uploaded.

Default: `apps/dashboard/src/entry.jsx` loads `main.jsx`, including
`workspace-polish.css`. The optional `VITE_DASHBOARD_BACKEND=fastapi` workspace
and its CSS are isolated. `express` retains the earlier compatibility UI.

## Local Setup

1. Install Node 22+ and Python 3.12; create and activate a virtual environment.
2. Run `npm ci` and `pip install -r backend/requirements-dev.txt -r python-services/requirements.txt`.
3. Run `python -m playwright install chromium`.
4. Start a dedicated prototype PostgreSQL database with `docker compose -f compose.prototype.yaml up -d`.
5. Set `DATABASE_URL` for that database, `QA_HEADLESS=true`, and the existing
   provider configuration from root `.env.example`. Do not commit `.env`.
6. Run `npm run dev:server`, `npm run dev:dashboard`, and `npm run dev:target`
   in separate terminals. Default ports: 4000, 5174 and 5173 respectively.

`VITE_API_URL` overrides the default prototype API address. Remove
`VITE_DASHBOARD_BACKEND=fastapi` when using the full prototype.
`deploy/Dockerfile.prototype` builds the combined Python backend with Chromium.
Root `docker-compose.yaml` runs the Python `api` with a dedicated `prototype-db`,
separate from the native API's `postgres` schema. The Express runtime and its
Dockerfile have been removed. Existing configuration, keys and artifacts have
compatibility fallbacks; read [runtime layout](runtime-layout.md) before moving
local data. Container targets must be reachable and satisfy the existing origin
and HTTPS policies; host-loopback targets are not container-loopback targets.

**Separate databases are mandatory.** The prototype `DATABASE_URL` schema and
native CLI `DB_*` schema are not interchangeable. Do not point them at the same
database. Existing records are not automatically migrated or overwritten.

## Native CLI in Page Agent

Choose **CLI agent: proposer + judge** and explicitly authorize the site in the
dashboard. The starting URL defines the session's origin; CLI web mode does not
require an `AGENT_ALLOWED_ORIGINS` entry. This does not expand the session to
other origins or change other Page Agent modes' write authorization. Hosted
deployments still enforce `ALLOWED_TARGET_ORIGINS` and public-destination checks.
The web mode starts anonymously; saved-login support remains in the original
Page Agent modes.

The native proposer receives current DOM evidence, the native judge reviews
the proposal, and Page Agent presents Approve, Stop and Request revision.
Rejected judgments require explicit acknowledgment to override. Navigation
and dialog changes return to fresh observation through the native CLI loop.
Inputs are masked in persisted plans; no typed values are printed by web hooks.
Provider roles and standalone terminal approval behavior are unchanged.

The adapter reserves against the prototype daily/session ledger, journals
before dispatch, and caps the native run at 30 interactions (including opening
the target). Existing per-plan and planning-turn limits remain in force.
Same-origin writes require an approved plan; cross-origin requests, downloads
and detected high-impact operations are blocked. This conservative mode may
block legitimate CDN/API dependencies; it does not claim universal support.
The bridge reuses the native empty-storage origin guard: HTTPS is required
except loopback HTTP; redirects and WebSockets are refused, and service
workers are blocked. No saved authentication is loaded by this mode.

Use a **single API process** for this opt-in local CLI bridge. The live browser
and pending approval are process-affine. A restart marks it interrupted, keeps
any uncertain action journal and never automatically repeats a submission.
The original v2/v3 durable recovery remains unchanged. CLI actions are execution
evidence, not automatically published test drafts or proof of a business requirement.

Standalone commands remain `npm run cli -- --help` and the native CLI options
documented under `python-services/`. `npm run dev:native-api` retains the native API.

## Verification

CI retains native tests/migrations and adds full prototype tests against a
separate PostgreSQL service, original dashboard browser tests, production
builds, and a real Chromium CLI-bridge fixture with only model replies mocked.
No live LLM calls or external writes are required by these checks.
The inherited npm dependency audit still requires separate remediation;
successful builds do not imply a clean dependency-security audit.
