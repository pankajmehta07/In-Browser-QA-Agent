# Separately authorized site probes

Integration slice 10 adds one narrow security-check capability: a baseline GET
and a single-quote query variant on an exact operator-approved endpoint. It
reuses the scan transport, durable jobs, scoped evidence and cancellation from
slice 9. It does not enable general penetration testing, login attempts, form
submissions, record mutations or arbitrary button clicking.

## Enable explicitly

Review/apply migration 0009 using the existing migration procedure. Preserve all
existing migrations. In addition to passive-scan settings and operator access,
configure API and worker privately with:

```dotenv
ENABLE_ACTIVE_CHECKS=true
SCAN_PROBE_ENDPOINTS={"https://your-authorized-staging.example/search":["q"]}
```

The JSON map contains exact endpoint origins/paths and all permitted query
parameter names, not wildcards. Public accessibility does not authorize a probe.
Only use owned or explicitly authorized staging systems with synthetic data.
Never include credentials, real personal data or confidential values in URLs.
Sensitive query parameter names are rejected; that is supplementary validation,
not a general-purpose secret detector. The private job payload retains the
reviewed URL; public reports omit query values and raw response text.

Submit through the existing authenticated `POST /jobs` contract, with a fresh
Idempotency-Key for the exact reviewed request:

```json
{
  "kind": "site_probe",
  "confirm_page_read": true,
  "probe": {
    "check": "sql_error_probe",
    "url": "https://your-authorized-staging.example/search?q=synthetic",
    "parameter": "q",
    "authorized": true
  }
}
```

Scope is checked at admission and before every HTTP hop. Redirects cannot expand
the endpoint or change the reviewed baseline/variant data. Shared transport
checks still deny private/link-local/multicast destinations, cross-origin hops,
cookies, proxy environment settings, downloads and non-GET/HEAD methods. A
separate local-fixture permission remains necessary for literal loopback targets.
No SQL operators, extraction, writes, timing attacks or authentication attempts
are generated. At most two logical reads (plus bounded redirects) run within
30 seconds, 22 total HTTP attempts and 1 MiB decoded response data.

## Interpret outcomes

- `potential_issue`: a known database-error pattern appeared only in the quote
  variant. This is a review candidate, not confirmed exploitability or a proven
  business defect. Raw errors/database identifiers are not saved.
- `no_error_indicator`: neither variant exposed the selected error patterns.
  This is not a security pass and does not prove SQL injection is absent.
- `inconclusive`: the baseline was already faulty, a response was not comparable,
  permission was revoked, a dependency was blocked, or transport was unavailable.

Reports checkpoint before the baseline and between variants. Read them via
`GET /site-analysis/{job-id}` and monitor/cancel using existing job endpoints.
Interrupted probes are never automatically replayed or resumed. A new probe is
a distinct authorized operation, not an automatic retry.

Tests use mocked transports and an owned loopback HTTP fixture only. They cover
consent, endpoint/parameter scope, redirect expansion, permission revocation,
cookie exclusion, differential outcomes, safe evidence, queue isolation and
PostgreSQL fencing. No probe is run against an external site in CI. Other active
checks remain unsupported until they receive equivalent authorization, execution
and regression coverage. Runtime/network isolation and held-out evaluation are
still release prerequisites.
