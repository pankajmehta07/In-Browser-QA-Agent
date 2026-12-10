# Shared AI provider service

## Current develop reconciliation (2026-12-09)

The multi-provider router, proposer/judge selection, structured-response validation,
and CLI revision behavior from PR #50 are retained. Native completions reserve and
settle through the same PostgreSQL ledger using `cli_completion`, `cli_proposer`,
and `cli_judge` task labels. Judge calls retain their no-fallback policy. Each router
operation is accounted once; it is not also passed through Groq generation.

Apply migration 0005 before using native AI calls. A missing ledger fails closed,
rather than bypassing the daily ceiling. No prompts, secrets, or raw provider error
messages are stored by the native accounting adapter. Response-less failures and
cancellation retain their conservative reservation. Usage describes the returned
provider response; provider-internal retry/fallback charges are not independently
observable and are not claimed to be an exact vendor bill.

The shared structured-generation/cache API remains available for workflow and
analysis features. Its Groq status is distinct from the CLI's selected provider;
an absent Groq key does not remove the CLI's other configured providers.

PR 5 (`feature/shared-ai-service`) builds on `feature/demo-workflow-parity`.
It extends Fuse's `python-services/`, not the prototype's `backend/` store.
No provider calls run during import, application startup or status checks.
Local verification uses mocked provider HTTP responses only.

## What is integrated

- `core/ai_service.py` owns Groq configuration, bounded requests, structured
  output validation, metadata, errors and the shared application budget.
- `stores/ai_store.py` uses shared PostgreSQL for durable usage and expiring cache
  entries. There is no in-memory production fallback when accounting is down.
- Instruction interpretation and resolver Tier 4 both use this service.
  Their existing caller return contracts remain intact. The instruction entry
  point retains its five version-one actions; rules-first workflow planning and
  expanded generation are PR 6, not silently enabled here.
- Instruction preview reports the actual model, cache use, latency and token
  accounting. Preview still returns a reviewable draft, never executes it.
- Explicit `/instructions/run` retains its existing execution behavior. Provider
  failures occur before generated steps run; its error responses are now sanitized.

Summary and voice model settings are reserved for their later feature ports;
this PR does not add summary workflows or transcription. The Express dashboard
is not switched to Python. Dashboard wiring remains PR 9.

## Configuration

See `python-services/.env.example` for non-secret example values. Merge these
settings into the existing service environment; do not overwrite an existing
DB configuration or copy credentials from the prototype into commits.

| Variable | Behavior |
| --- | --- |
| `GROQ_API_KEY` | Server-side credential; an empty key prevents provider calls. |
| `GROQ_BASE_URL` | Trusted operator-configured HTTPS endpoint, default Groq OpenAI-compatible API; credentials, query and fragment forbidden. Never accept an endpoint from a browser request. |
| `LLM_PARSE_MODEL` | Parse/resolver/connection-check model. |
| `LLM_PLAN_MODEL` | Instruction/workflow model. |
| `LLM_SUMMARY_MODEL` | Reserved summary model. |
| `STT_MODEL` | Reserved transcription model, default `whisper-large-v3-turbo`. |
| `GROQ_MODEL` | Legacy fallback for blank/missing text-model overrides; retained for compatibility. |
| `LLM_DAILY_TOKEN_BUDGET` | Application-enforced allowance, default 100,000 tokens per operator scope and UTC day; zero blocks new provider requests. It is not the provider's token allocation. |
| `LLM_CACHE_TTL_SECONDS` | Default 3,600; 0 disables caching, maximum 86,400. |
| `LLM_TIMEOUT_SECONDS` | Per-provider-call timeout, default 40; range 1-120. |
| `AI_USAGE_SCOPE` | Stable operator namespace, default `service`. Share it across workers of the same service. Not a user-selectable tenant ID or an authorization boundary. |
| `ENABLE_AI_DIAGNOSTICS` | Default false. Enables status and explicit connection-check endpoints. |

Without overrides or a legacy model, the defaults are `openai/gpt-oss-20b` for
parse/summary and `openai/gpt-oss-120b` for workflows. Model availability and
provider quotas must be checked with the operator's provider account. No quota
or price is inferred from a model name.

Compose passes the above AI settings into the Python service. Its existing
`GROQ_MODEL` default remains compatible; explicit task-model values take priority.
Changing the root `.env` requires recreating the Python container. It does not
change the dashboard's Express routing. Host Uvicorn does not load `.env` unless
you pass `--env-file` or export variables in that process.
The Python build context excludes private `.env` files and local virtualenvs;
inject production credentials at runtime, never bake them into an image.

## Migration and safe startup

Migration `0005_ai_accounting.sql` adds `ai_daily_usage`, `ai_requests`, and
`ai_response_cache` without changing existing plans, tests, runs or revisions.
Fresh-install SQL has matching additive tables. Applied migration files 0001-0004
are unchanged. Nothing runs migrations automatically on startup.

Follow [Database Migrations](database-migrations.md): inspect, back up, rehearse
against an isolated restored database, then explicitly apply after approval.
From `python-services/`, with the intended DB variables already configured:

```powershell
python -m stores.migrations status
# Only after the documented backup/rehearsal and operator approval:
python -m stores.migrations apply
```

Use the migration guide's Compose equivalents for container networking. Do not
point this service or its tests at the prototype database by accident. If tables
or permissions are missing, AI fails closed with `ai_storage_unavailable`, rather
than making unaccounted provider requests. API and CLI now both require this
accounting database for provider calls.

For an isolated host API after configuration/migration, run from `python-services/`:

```powershell
python -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

Use another unused port if 8000 is occupied. Keep the API private or behind
upstream authentication; the diagnostics flag and consent field are not access
control. Hosted authentication and team isolation remain PR 20.

## Accounting and cache behavior

Before network access, an atomic PostgreSQL upsert reserves an estimated input
allowance plus the explicit output limit. Concurrent workers share that limit.
Estimates use serialized byte length plus overhead, not a model-specific tokenizer.
After the response, reported provider usage replaces the reservation, even if
the output fails validation. Usage exceeding the estimate is recorded honestly
and blocks subsequent calls if the allowance is exhausted; this is not a hard
provider-billing guarantee.

When usage is unknown after failure, timeout or cancellation, the reservation
remains charged conservatively and is marked estimated. A crashed process may
leave a reservation pending; it is not automatically released while provider
consumption is unknown. Settlement is idempotent and applies to the original
UTC day, even when completion occurs after midnight. Recovery orchestration and
duplicate-job handling are PR 8. No automatic provider retry is enabled.

Status aggregates the entire day's rows, not a truncated record list. It reports
pending reservations separately from total budget use. The usage ledger stores
task, model, counts, timestamps and safe error codes, never prompt text or keys.
It is application telemetry, not a provider invoice or live quota query.

Cache identity includes task, model, endpoint, a hash of the provider credential,
prompt, complete output schema, output limit and operator scope. Cached output
is validated again, including caller semantic checks. Invalid entries are
discarded; expired entries are ignored and bounded expiry cleanup runs on writes.
Cache hits consume zero new budget tokens. Valid cache hits may remain available
after new-call budget exhaustion. Checks deliberately bypass cache so they test
the current provider connection, not a previous success.

Common secret fields, configured provider keys, bearer/provider token patterns,
and URL userinfo/query/fragment data are redacted before provider access. Requests
changed by redaction, and responses containing detected secrets, are not cached.
This is not universal secret detection: callers must provide compact authorized
observations, exclude input values/credentials, and avoid verbose SDK logging.
Credential references and encrypted browser sessions belong to PR 7. Redacted
credentials are not usable login data; never invent replacement credentials.

Validated non-sensitive output can still contain authorized page data. Cache data
is not encrypted by this PR; protect PostgreSQL, backups and database permissions.
This service-level cache is not tenant-isolated yet; do not enable it as a public
multi-tenant service before PR 20's access controls.

## Diagnostics and actionable errors

With diagnostics explicitly enabled in the service environment:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/ai/status
Invoke-RestMethod -Method Post http://127.0.0.1:8000/ai/check -ContentType application/json -Body '{"allowAI":true}'
```

GET is local telemetry only. POST makes one bounded, budgeted provider request
after explicit consent, rejects extra request fields, and never accepts a key
or model override from the browser. A positive result confirms only that model's
small JSON request, not all future model capabilities or remaining quota.

Failures retain HTTP status, `errorMessage`, and an `ai` object containing safe
`code`, `providerStatus`, and `retryAfterSeconds` fields. Provider bodies and
exception strings are not forwarded. Rate limits preserve bounded Retry-After
seconds; 413 specifically asks for smaller context/batches, not another key.

| Code | Operator/tester action |
| --- | --- |
| `ai_configuration`, `ai_credentials` | Check server-side model/key configuration and permissions. |
| `ai_daily_budget` | Increase the self-imposed allowance or wait for UTC reset; distinguish it from provider quota. |
| `ai_rate_limit` | Respect Retry-After and the provider's own account limits. |
| `ai_request_too_large` | Reduce page context, history, generation batch or output limit. |
| `ai_model_unavailable`, `ai_request_rejected` | Review endpoint/model availability and supported request options. |
| `ai_timeout`, `ai_connection`, `ai_provider_unavailable` | Check connectivity/provider health; retry only explicitly. |
| `ai_invalid_output` | Review/simplify the generation request; malformed or truncated output is not accepted/cached. |
| `ai_storage_unavailable` | Check migrations, DB connectivity and runtime permissions before retrying. |

## Verification

Provider tests use `httpx.MockTransport`; no real key or provider call is needed.
Regular unit discovery skips PostgreSQL/browser checks unless explicitly enabled:

```powershell
$env:PYTHONPATH = 'python-services'
python -X utf8 -m unittest discover -s python-services/tests -v
```

The migration CI job also runs `test_ai_store_postgres.py` against disposable
PostgreSQL 18. Its concurrency, double settlement, cross-day completion,
accounting overrun, cache expiry/restart and rollback checks create/drop uniquely
named databases. Never set `MIGRATION_TEST_ADMIN_DSN` to a shared/application cluster.
Browser fixtures remain local; no external write probes run in CI.

Local acceptance passed 277 Python tests (including real PostgreSQL 18 and
Chromium checks), 25 demo browser tests, 20 existing Node/dashboard tests, both
frontend builds, and Compose configuration validation with a placeholder DB
password. No application database or live AI account was used. This is not a
full Docker image/deployment validation; that remains PR 21. The existing
non-failing Starlette/httpx deprecation warning remains. One dashboard cold-start
page-load timeout passed on an isolated full rerun without frontend changes.
