# Private deployment and release acceptance

Slice 24 supplies a standalone private Compose template, a non-root Linux image,
explicit PostgreSQL TLS configuration, an offline evidence checklist and this
runbook. It does not deploy services, provision an identity provider, migrate a
real database, approve generalization accuracy or switch the default dashboard.

## Isolation and prerequisites

Use one dedicated database, runtime user, Compose project and protected evidence
volume per team. Shared-table multi-tenancy is not supported. The external
database must enforce TLS; the template sets `verify-full` and mounts an explicit
CA. Connection values use psycopg's structured escaping, including passwords
with spaces or quotes. Local defaults are unchanged when TLS variables are unset.

The template publishes only `127.0.0.1:8000`, not a public dashboard, database or
development server. Supply a reviewed same-origin BFF/reverse proxy with HTTPS,
OIDC login, secure HttpOnly cookies, CSRF protection and body/rate/time limits.
The BFF must forward verified access tokens, not a shared administrator token.
It is external infrastructure, not implemented by this template. Do not expose
the Vite development proxy or the Express compatibility server as hosted login.
Health is liveness only; it does not prove database access or worker readiness.

Copy `deploy/hosted.env.example` outside Git, restrict access and replace every
placeholder. Do not commit keys, token-bearing URLs or database credentials.
Set `BROWSERQA_HOSTED_ENV_FILE` and `BROWSERQA_DB_CA_FILE` to absolute protected
paths. Set `BROWSERQA_IMAGE` to a reviewed tag while building, then the deployed
registry digest. Use a separate migration principal; runtime roles must not
create tables, change the hosted binding or access another team's database.

```powershell
docker compose -p browserqa-team-example -f deploy/compose.hosted.yaml config --quiet
docker compose -p browserqa-team-example -f deploy/compose.hosted.yaml build api
```

Do not combine this file with the development Compose file: merged port lists
can accidentally preserve public development listeners. No `up` command is run
by the readiness tool. The image uses read-only root storage, bounded temporary
storage/resources and a private evidence volume. Chromium's application browser
configuration is unchanged; these settings are not proof of a fully sandboxed
browser. Restrict outbound networking through a reviewed egress gateway/firewall
and validate private-address, DNS and redirect denials in that environment.
Container resource values are initial template bounds, not load-tested capacity.
Configure protected volume backups, encryption, quota and artifact retention.
No automatic file garbage collector is supplied.

## Rehearse before admission

1. Record the exact reviewed Git commit, container digest and environment revision.
   Build the opt-in dashboard with `VITE_DASHBOARD_BACKEND=fastapi`; serve its
   static output behind the reviewed BFF. Keep the existing backend available.
2. Back up and restore into a new isolated database and restore private artifacts
   separately. Follow [migration rehearsal](database-migrations.md). Inspect
   schema and readbacks; never apply migrations during application startup.
3. For a new hosted team, explicitly bind a fresh database using
   `python -m stores.hosted_binding --team TEAM --confirm-database EXACT_DB`.
   Run it with a separate provisioning principal. Binding nonempty or already
   differently bound databases is refused. Do not relabel an existing database
   to evade this check. See [hosted identity](hosted-identity.md).
4. Verify real viewer/editor/executor/admin tokens, expiry, invalid audience,
   foreign team, missing token and fail-closed key/database errors. Verify API
   and worker cannot use a differently bound database or another team's volume.
5. Enable only reviewed features in the protected configuration. Against an
   explicitly owned test target, observe a queued job complete, cancellation,
   expired lease recovery and interrupted submission review without replay.
   Test denied writes, credential origin restrictions, revoked saved sessions,
   private artifact access and actual evidence readback. Mocked CI alone does
   not satisfy these deployed observations. Do not use public accessibility as
   authorization for test submissions.
6. Rehearse rollback: stop new admission, cancel/quiesce jobs, preserve uncertain
   action journals and restore prior application routing/image/configuration.
   Do not replay interrupted submissions or destructively downgrade additive
   migrations. Restore live data only after explicit reconciliation approval.

## Offline acceptance checklist

First complete [controlled evaluation](controlled-evaluation.md), including live
equal-budget trials, matching actual executions, human labels and independent
policy/compatibility review. Its reporter must return `releaseGate: passed` for
the same reviewed commit. Synthetic smoke and unit-test annotations cannot meet
this requirement. The 80% executability and improved-detection thresholds have
not been measured for this delivery.

Create a private JSON acceptance record (not a committed approval) with:

```json
{
  "version": 1,
  "reviewedCommit": "EXACT_40_CHARACTER_COMMIT",
  "evaluationDigest": "CANONICAL_SHA256_OF_REVIEWED_EVALUATION_JSON",
  "reviewer": "NAMED_HUMAN_REVIEWER",
  "approveCutover": false,
  "ci": {
    "commit": "EXACT_40_CHARACTER_COMMIT",
    "reference": "REVIEWED_CI_RUN_REFERENCE",
    "policy": false,
    "compatibility": false,
    "builds": false
  },
  "runtime": {}
}
```

Each required runtime entry must be an object with `passed: true` and a private
reviewable `reference`, not just a checkbox. Required keys are
`pinnedImageObserved`, `hostedLoginObserved`, `teamIsolationObserved`,
`workerExecutionObserved`, `leaseRecoveryObserved`, `cancellationObserved`,
`targetAuthorizationObserved`, `savedSessionRevocationObserved`,
`privateArtifactAccessObserved`, `backupRestoreObserved`, `rollbackRehearsed`.
Use `core.controlled_evaluation.digest` on the parsed evaluation JSON for the
canonical digest (sorted keys, ASCII JSON, compact separators, SHA-256).

```powershell
$env:PYTHONPATH = 'python-services'
python -m core.release_readiness
python -m core.release_readiness --evaluation PRIVATE_REPORT.json --acceptance PRIVATE_REVIEW.json
```

Missing/default evidence exits 2 with `cutoverApproved: false`. Malformed input
exits 1; the complete checklist exits 0. The tool checks fingerprints, commit,
digest, explicit approval and evidence references. It reads bounded files only,
does not contact a provider/database/website and never changes flags or routing.
JSON reviewer attestations are not cryptographic identity or independent proof:
the release owner must inspect the underlying trials, CI and runtime evidence,
authenticate the approver and reject fabricated/stale attestations. Do not turn
this self-attested checklist into an unattended deployment authorization service.

After acceptance, switch routing manually in a limited approved rollout; monitor
errors, queue/lease health, budget use and denied operations. Keep rollback ready.
No automatic backend cutover or production acceptance is claimed by this stack.
