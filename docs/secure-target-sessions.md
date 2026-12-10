# Secure target authentication reuse

PR 7: `feature/secure-target-sessions`, stacked on `feature/workflow-planning`.
This extends `python-services/`; it does not copy the prototype backend, change
dashboard routing, or implement hosted/team authentication.

## What is available

- Encrypted PostgreSQL browser-state and credential records, scoped by the
  operator namespace and exact authorized origin.
- Explicit local operator setup, status and revocation commands.
- Saved-plan execution uses the stored state only when
  `configuration.use_saved_session` is true. Default runs remain fresh.
- Instruction preview accepts `useSavedSession: true`, without sending state or
  current field values to the LLM.
- Protected metadata-only HTTP status and revocation. There is no HTTP credential
  upload, plaintext state download, or API for displaying a stored password.

There is one current session and one credential record per scope/origin. Saving
a replacement creates a new opaque reference and invalidates the previous one.
Credentials are consumed only by explicitly requested operator login setup, not
inserted into test plans, bindings, run history, AI prompts or traces.

## Deployment gate and schema

1. Back up the database and rehearse the migration on a disposable copy.
2. Install `python-services/requirements.txt` (adds pinned `cryptography`).
3. Review `0006_target_sessions.sql`, then run the existing explicit migration
   procedure from [database migrations](database-migrations.md). No migration runs
   automatically at startup; existing migrations remain unchanged.
4. Configure encryption, allowed origins, scope, TTL and operator token privately.
5. Enable sessions only behind TLS/private access with the operator header in place.

Migration 0006 is additive and stores only UUID, scope, origin, record type,
ciphertext and timestamps. Fresh-install SQL includes the same table. No legacy
plaintext sessions are imported and no application database is changed by tests.

## Private configuration

The service does not automatically load `python-services/.env.example`. Supply
these settings through the existing deployment environment or private secret
manager. Do not commit keys, state exports or passwords.

| Setting | Behavior |
| --- | --- |
| `ENABLE_TARGET_SESSIONS` | Defaults to `false`; enabling it activates operator authentication across FastAPI. |
| `SESSION_ENCRYPTION_KEYS` | Required Fernet keys, comma-separated, newest first; at most five. No generated or development fallback key. |
| `SESSION_ADMIN_TOKEN` | Required bearer token of at least 32 characters; generate a high-entropy random value privately. |
| `SESSION_ALLOWED_ORIGINS` | Required comma-separated exact origins, no wildcard, path, query, credentials or fragment. |
| `SESSION_SCOPE` | Operator-owned namespace, default `service`; not a tenant identity or per-user authorization boundary. |
| `SESSION_TTL_SECONDS` | Default 3600; allowed range 60..86400. No automatic lifetime refresh. |

External origins require HTTPS. Plain HTTP is accepted only for `localhost`,
`127.0.0.1` and `::1`. Scheme, hostname and port must match; localhost aliases
are different origins. The Compose target `http://target-app:5173` is deliberately
not automatically authorized for credentials. Use an explicitly configured HTTPS
endpoint or a desktop loopback target. Compose only passes settings through; it
does not enable the feature or supply secrets.

Use `python -m core.session_setup keygen` privately to generate a key. It prints
the key once because the operator explicitly requested it. Do not run that command
in CI/shared logs. Store it outside the database in the deployment secret manager.
Generate a separate random bearer token; never reuse the encryption key as a token.

When enabled, ALL FastAPI HTTP routes except exact `/health` require:

```text
Authorization: Bearer <private operator token>
```

Missing token configuration fails closed with 503; absent/wrong headers return
401 before route handling. Status/revocation stay disabled while the feature is
off. This opt-in is a single-operator access boundary, not the later OIDC/team RBAC
feature. The existing dashboard does not yet attach this token. Do not expose the
token in frontend code; use an operator client or a trusted backend proxy. Protect
database and service ports and use TLS rather than transmitting bearer headers
over an exposed plain-HTTP endpoint.

PR 8 also uses this operator token when `ENABLE_BACKGROUND_JOBS=true`, even if
target sessions are off. See [background jobs](background-jobs.md) for its separate
worker and explicit recovery/cancellation behavior.

## Set up a browser session

Run from `D:\ML_Projects\In_Browser_QA_Agent-fuse-ui\python-services`, with the
private settings and existing database connection environment already configured.
The example origin must appear in `SESSION_ALLOWED_ORIGINS`.

```powershell
..\.venv\Scripts\python.exe -m core.session_setup capture http://127.0.0.1:5173/ --authorized
```

A fresh headed browser opens. Log in manually as the intended staging test
account, then press Enter in the terminal to capture its state and close the
browser. Only do so after verifying the intended account/page. The command saves
encrypted cookies/localStorage directly in PostgreSQL; no plaintext state file
is written. It returns metadata and an opaque reference, not the state.

This is a desktop operator workflow. Linux/Docker headed mode may need a visible
desktop/VNC/display arrangement; Xvfb alone is not a screen the operator can see.
It is not a long-running Page Agent browser waiting for conversational input.

Optional credential reference setup:

```powershell
..\.venv\Scripts\python.exe -m core.session_setup credential http://127.0.0.1:5173/ --authorized
```

Username and password are prompted without echo in a private interactive terminal,
not accepted in CLI arguments. Use the returned credential UUID explicitly:

```powershell
..\.venv\Scripts\python.exe -m core.session_setup capture http://127.0.0.1:5173/ --authorized --credential-reference <credential-uuid> --username-field Email --password-field Password --submit Login
```

Those explicit control names authorize local login filling/submission. There is
no AI guessing of login controls. Complete any supported same-origin manual steps
and confirm capture. Do not use shared real-user passwords or production accounts.

## Check and revoke

```powershell
..\.venv\Scripts\python.exe -m core.session_setup status http://127.0.0.1:5173/ --authorized
..\.venv\Scripts\python.exe -m core.session_setup revoke http://127.0.0.1:5173/ --authorized --reference <session-or-credential-uuid>
```

HTTP clients with the operator bearer header can call `GET /sessions/status` and
`DELETE /sessions/{reference}`. The target is always the server's `TARGET_APP_URL`,
not a caller-selected target. Scope/origin checks apply to deletion, including
credential references. Status includes metadata only. `available` means an
unexpired stored row exists, NOT that its key decrypts or the website accepts it;
`authenticationVerified` is always false. Execution validates decryption and state
again. Cookie/server-side expiry can require capture before the configured TTL.

Revocation prevents subsequent loads; it cannot undo website changes, log out a
remote account, or remove credentials already loaded into an in-flight browser.
Every repeat reloads the session. A failure before the initial load starts no
browser; an interruption after completed repeats preserves the existing partial
execution semantics and must not be retried automatically. Durable jobs/cancellation
remain PR 8. Revoke the credential and session references separately when needed.
An interrupted database write may still complete in its worker thread. Check
status before repeating capture or credential setup; cancellation is not rollback.

## Encryption and isolation boundaries

Fernet authenticated encryption protects the stored payload; its envelope binds
scope, exact origin, record kind, opaque reference and expiry. Changing ciphertext
or copying it to different metadata fails closed. Keys remain outside PostgreSQL.
See the [official Fernet documentation](https://cryptography.io/en/latest/fernet/).

The first configured key encrypts new captures; older configured keys can decrypt
unexpired records. Recapture under a new key, revoke old references or wait for
expiry before retiring old keys. This PR does not provide a bulk re-encryption
command. Losing all matching keys requires new capture. Never auto-generate keys
on restart. Expired encrypted rows/backups may remain until an operator applies a
retention policy; revocation is not guaranteed erasure from backups or memory.

State is strict and bounded to 256 KiB before encryption: exact-host cookies and
one origin's localStorage. Parent-domain cookies, foreign state, unsupported
properties and malformed payloads are refused. IndexedDB, sessionStorage and
partitioned cookies are not supported. Broad-domain/SSO authentication needs a
separately reviewed policy, not a relaxed wildcard.

Authenticated browser contexts block service workers, downloads and WebSockets.
Requests are fetched without redirect following, and redirect responses are
refused, including same-origin redirects. Requests to other schemes/hosts/ports
are blocked; this matters because cookies themselves are not port-scoped.
Choose the final canonical URL rather than a redirecting alias. Cross-origin
fonts/CDNs, SSO redirects, WebSocket apps, streaming responses and slow requests
may not work in this strict mode (a request has a 10-second fetch deadline).

These controls are NOT a full OS/network sandbox. The authorized site can execute
scripts, access its own state and make same-origin requests with that account's
privileges. Use trusted staging targets, least-privileged disposable accounts and
network egress controls where required. Existing un-authenticated browser paths
are unchanged. Saved session reuse is not authorization for destructive probing.

State is never put in returned execution results or definition snapshots, and
authenticated navigation omits title/URL/exception details from routine logs.
Screenshots of an authenticated page may still contain private application data;
keep evidence access private and review retention. No automatic traces are added
during credential entry. Do not put credentials into plans, variables, URL queries
or prose; this integration does not universally detect/redact caller-supplied
secrets or scrub existing records and logs.

Short session-store database transactions run in a thread to avoid mixing
Psycopg's Windows selector-loop requirement with Playwright's subprocess loop.
There is no plaintext fallback, key in the database, automatic migration or
unaccounted provider call in this path.

## Verification

Tests use mocked credentials/provider boundaries, disposable local Chromium
documents and isolated PostgreSQL 18 databases. They cover encryption/tampering,
expiry/scope/reference binding, key rotation, status secrecy, revocation,
configuration defaults, global operator access, setup cleanup, authenticated
repeats, fresh-context isolation and blocked cross-port requests/redirects/
WebSockets. No external login, live provider or production database is used.
The manual headed login, deployed proxy/TLS configuration, real SSO and combined
Docker runtime are separate operator acceptance checks.
