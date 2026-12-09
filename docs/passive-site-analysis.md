# Persisted passive Site Analysis

Integration slice 9 extends `python-services/` without replacing `/audit`,
`/audit/compare`, the native CLI, saved plans, or the default Express dashboard.
It is opt-in and depends on the durable job worker from slice 7.

## Operator setup

Review and apply additive migration 0008 using the existing migration guide.
Never apply migrations automatically at API startup. Back up application data
before an operator-approved migration; integration tests use disposable databases.

Configure the API and worker with the same `TARGET_APP_URL`, `JOB_SCOPE`, strong
private `SESSION_ADMIN_TOKEN`, and these non-secret settings:

```dotenv
ENABLE_BACKGROUND_JOBS=true
ENABLE_SITE_ANALYSIS=true
SCAN_ALLOWED_ORIGINS=https://your-authorized-staging.example
SCAN_ALLOW_LOOPBACK=false
```

The target must match an exact operator-authorized origin. Loopback fixtures
additionally require `SCAN_ALLOW_LOOPBACK=true`; private DNS resolutions for
public hostnames remain denied. Private LAN/container targets are not supported
by this slice. Do not relax address validation to make those deployments work.
The Linux Docker/WSL worker requirement remains unchanged. Enabling Site Analysis
also protects all non-health API routes with the existing operator access gate.

Submit a reviewed read-only scan through `POST /jobs` with an `Idempotency-Key`
and operator bearer credential supplied privately:

```json
{
  "kind": "site_scan",
  "confirm_page_read": true,
  "scan": {"max_pages": 3, "max_seconds": 60, "max_requests": 100, "max_bytes": 8388608}
}
```

No URL override, saved credentials, provider consent, generated selectors,
submission, or explicit test execution is accepted by this contract. Limits are
strict: 1-10 pages, 5-180 seconds, 1-400 HTTP attempts, 1 KiB-32 MiB decoded
response bytes. Failed attempts and redirect hops consume allowance. Defaults
do not increase existing AI budgets; this operation makes no model calls.

`GET /jobs/{id}` monitors progress. `POST /jobs/{id}/cancel` with `confirm:true`
requests cancellation. `GET /site-analysis` lists scoped scan summaries;
`GET /site-analysis/{id}` returns the last persisted report plus job state.
Evidence may not exist until a worker claims the job. A completed operation can
have a partial report; it does not mean the website passed testing.

## Evidence and safety boundaries

- Save an initial report and each inspected page under the job's live fenced
  lease. Cancellation, lease expiry and restart cannot overwrite it with stale
  worker results. Interrupted scans are not automatically replayed or resumed;
  review the partial evidence and submit a distinct scan if needed.
- All browser HTTP reads use validated IP-pinned transport, original Host/TLS
  SNI, no environment proxy, and no request or response-cookie replay. Every
  redirect destination is checked before dispatch, up to ten hops. Redirected
  main documents are explicitly re-navigated before their scripts run. Resource
  redirects are currently unsupported and reported rather than guessed.
- Block non-GET/HEAD methods, cross-origin dependencies, private/link-local
  addresses, service workers, WebSockets, downloads and popup navigation.
  Supplemental unsafe-route filtering is not proof that arbitrary GET endpoints
  have no side effects. Use owned/authorized staging sites and network-isolated
  workers; this is not a hardened browser sandbox or a penetration-testing tool.
- Never persist input values, page text, raw exceptions or query/fragment values.
  Location paths can still identify records; treat stored evidence as private.
  Names, scripts and observed page content are data, not execution instructions.

The bounded observations currently cover main-document HTTP status, empty title,
document language, DOM accessible-name hints, missing image alt attributes,
desktop horizontal overflow, loading/transport limitations and authentication
hints. They are observed facts or review candidates, not confirmed business bugs.
The accessible-name heuristic is not an Axe/WCAG conformance audit.

Coverage is explicitly partial: no authentication, submissions, full accessibility
engine, mobile scan, nested-frame extraction, closed Shadow DOM, hash-route
discovery, active/security probes or business-outcome assertions. Resource blocks
can change rendering, so layout findings require contextual review. Native audit
functionality remains available separately. The dashboard is added in slice 11.

## Verification

Unit tests cover consent, old job-hash compatibility, bounded reservations,
IP/SNI/Host handling, cookie exclusion, origin/address checks and every-hop
redirect validation. Local Chromium fixtures cover a bounded crawl, redirects,
denied writes, query omission, cancellation and retained partial evidence.
Isolated PostgreSQL tests cover fresh migration, scope isolation, durable
readback and stale/cancelled-worker fencing. No live provider or external write
probe is used. Held-out generalization and deployed runtime acceptance remain
separate release gates; these tests do not establish them.
