# Python Runtime Layout

The Express backend, its scripts/tests and npm workspace have been removed.
The full dashboard still calls `backend.app:app`; the native Python CLI/API and
both React applications are retained. Node is needed for frontend tooling and
JavaScript/browser tests, not for a backend worker.

## Locations

| Resource | Current location | Compatibility fallback |
| --- | --- | --- |
| Prototype configuration | Root `.env` | `server/.env` |
| SQL schema | `backend/migrations/001_initial.sql` | No fallback needed; identical SQL |
| Runtime artifacts | Root `data/`, or `QA_DATA_DIR` | `server/data/` reads |
| Local encryption key | `data/encryption.key` | Existing `server/data/encryption.key` |

Process environment wins over root `.env`; legacy settings only fill missing
values. New artifacts are written under `QA_DATA_DIR` (relative paths are resolved
against the project root). Old screenshot/trace/visual URLs remain supported.
Visual comparison reuses old baselines; reset removes matching current and
legacy baseline files so an old baseline cannot silently reappear.

An existing local key is never replaced automatically. Conflicting current and
legacy key files fail closed unless an operator explicitly configures the key.
Hosted deployments still require `ENCRYPTION_KEY`. Never delete an old key merely
to fix a startup error: it may be needed to decrypt stored credentials.

## Existing Installations

Stop active browser jobs before copying runtime data. From the project root:

```powershell
python -m backend.migrate_layout
python -m backend.migrate_layout --apply
```

The first command is a dry run. Apply preflights all conflicts, creates files
exclusively, verifies content hashes and retains every original. It refuses
symlinked sources and does not overwrite a different destination file. Re-running
is safe when existing copies match. Resolve conflicts manually; do not discard
secrets or artifacts. With custom `QA_DATA_DIR`, the utility still copies to root
`data/`; choose the configured directory deliberately before deployment.

This copies files only. It does not alter database schemas, rewrite saved plans,
replace native CLI tables, import old JSON records, or migrate another checkout.
`npm run db:import` remains a separate explicit one-time JSON import.

## Fresh Installations

Copy `.env.example` to root `.env`, configure PostgreSQL and the existing provider,
then follow the root README. `server/` is not required in a fresh checkout.
Existing ignored `server/data/` or `server/.env` can remain as local rollback
copies; their presence does not mean Express is still running.

## Containers and Tests

`deploy/Dockerfile.prototype` copies the Python backend including its SQL schema.
`Dockerfile.frontend` installs only frontend workspaces and browser-test tooling.
Root Compose uses a Python `api` service with a dedicated `prototype-db`; native
`python-services` retains its separate `postgres` service and schema. Never reuse
the native database volume for the prototype. Existing native volumes are not
deleted or migrated by this cleanup. `compose.prototype.yaml` remains the simpler
database-only setup for host development.

CI runs Python backend/CLI suites, PostgreSQL checks, UI browser tests and builds.
The Express-only test scripts are removed rather than presented as Python tests.
Historical integration documents may mention removed Express paths; this document
and the root README describe the current runtime.
