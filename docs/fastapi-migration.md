# FastAPI backend

FastAPI in `backend/app.py` owns the API on port 4000. It does not start, call, or proxy a Node worker. Python Playwright handles browser runs and site scans. PostgreSQL stores tests, runs, scans, jobs, schedules, members, approvals, AI usage, and encrypted session records. Screenshots, traces, and visual baselines remain server-side files under `server/data/`.

React/Vite frontends still require Node.js to develop and build. The historical `server/src/*.js` implementation and `server/test/*.test.js` tests are retained for comparison only; they are not part of the running backend. The current backend test suite is `backend/tests`.

## Start locally

1. Create and activate a Python 3.11+ virtual environment at `backend/.venv`.
2. Install `backend/requirements-dev.txt` and Chromium with `python -m playwright install chromium`.
3. Start PostgreSQL with `docker compose up -d --wait database` and set `DATABASE_URL` through `server/.env` or the environment.
4. With the virtual environment active, start `npm run dev:server`. It runs Uvicorn directly. Start `npm run dev:target` and `npm run dev:dashboard` in separate terminals.
5. Check `http://127.0.0.1:4000/health`, then use the dashboard at `http://127.0.0.1:5174`.

If older JSON records need importing, run `npm run db:import` once from the repository root. It does not discard source files. `npm run auth:setup` captures an authorized browser session for authenticated tests. Keep `server/.env` and captured secrets out of Git.

## Verification

- `npm run test:python` checks API, storage, parser, scanner, runner, and jobs.
- `npm run test:integration` exercises the FastAPI API and real Chromium through the dashboard and demo app.
- `npm run build -w apps/target-app` and `npm run build -w apps/dashboard` check the frontends.
- `npm run test:legacy` runs historical Node tests only; failures there do not indicate that the FastAPI backend is running the Node code.

## Operational notes

The Python scanner performs passive checks by default. External Active checks require authorization for the exact origin and explicit allowed actions; writes are blocked for the approved button check. Local demo Active mode uses the demo account and redacts its password from the action log. The SQL error probe is opt-in and inconclusive when it sees no database error; it does not prove a site is free of injection.

Rule parsing runs first, with a configured Groq provider as fallback. AI is optional for deterministic scans and runs. Hosted OIDC and member roles require the environment settings in `server/.env.example`. No live-provider behavior is asserted by automated tests.

The migration preserved the API response contracts covered by the Python and browser suites. Before public deployment, perform a separate hosted-mode smoke test and review authorization, job restart behavior, rate limits, and external target allowlists against the deployment environment.
