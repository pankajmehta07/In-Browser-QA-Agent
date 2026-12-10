# Optional hosted identity and team boundary

Hosted mode is opt-in (`ENABLE_HOSTED_IDENTITY=true`). It accepts signed OAuth
access JWTs from one configured issuer/audience, not ID tokens or local operator
tokens. It uses the fixed RS256 allowlist and required issuer, audience, expiry,
issued-at, subject, client, token ID, team and role claims. Token lifetime is at
most one hour. `typ` must be `at+jwt`. Verification follows the resource-server
profile in [RFC 9068](https://www.rfc-editor.org/rfc/rfc9068.html) and uses
[PyJWT validation](https://pyjwt.readthedocs.io/en/stable/api.html), not a custom
signature implementation. Provider-specific claim mapping belongs in the IdP.

Configure `OIDC_ISSUER`, same-origin HTTPS `OIDC_JWKS_URL`, `OIDC_AUDIENCE` and
`HOSTED_TEAM_ID`. `JOB_SCOPE`, `AI_USAGE_SCOPE` and `SESSION_SCOPE` must all equal
the team identifier. JWKS retrieval is bounded, has no credentials or redirects,
caches keys for five minutes, and rate-limits refresh attempts. Provider outage,
bad configuration, an unknown key, wrong team or missing binding fails closed.
JWT query parameters, user-selected issuers, `jku` URLs and caller-selected
databases are never used. Short-lived bearer tokens remain reusable until expiry;
instant logout/revocation requires the external BFF/IdP policy.

## Isolation model

This version supports **one team per dedicated deployment/database**, not pooled
multi-tenant tables. Give each team a separate database role, database, session
encryption keys, artifact volume and worker deployment. Do not mount another
team's artifact storage. Deployments must not share global tests/runs tables.
This boundary is deliberate: the existing native tables are not all tenant-keyed.

Apply migration `0016_hosted_binding.sql` to a fresh dedicated database, then
provision its immutable application binding manually using an administration role:

```powershell
python -m stores.hosted_binding --team team-one --confirm-database dedicated_team_database
```

The command refuses a wrong database confirmation, another team's binding, or a
nonempty unbound application database. It does not run at startup or migrate
existing data. Runtime roles need SELECT on the binding, not permission to
modify it. The API checks it before protected handlers; the worker checks it
before claiming work. Existing local deployments retain their original operator
mode with hosted identity disabled. Import existing authorized definitions only
after a separate reviewed migration into the bound deployment.

## Roles and browser boundary

- Viewer: allowlisted read-only workspace metadata/results, not private artifacts.
- Editor: viewer reads plus definition CRUD; no job admission or browser execution.
- Executor: viewer reads plus explicitly authorized job/discovery/trial operations;
  no imports, schedule administration, private artifacts or library publication.
- Admin: team administration and private debug evidence. This is not cross-team
  or infrastructure administration.

Unknown paths are denied to non-admin roles. Backend checks are authoritative;
client-side disabled controls are not an authorization boundary. `/health` is the
only anonymous liveness endpoint. `/identity` reports role/team and a hashed
subject, never a token or email.

A production same-origin OIDC BFF/reverse proxy must perform login, keep its
session in secure HttpOnly cookies, enforce CSRF/origin protections, and pass a
short-lived access token to the private API. Do not put tokens into localStorage,
VITE variables or URLs. The loopback Vite development gateway intentionally
remains a local-operator tool and is not an OIDC login implementation. No hosted
IdP, public proxy or production database has been provisioned or accepted here.
Live login, role mapping, key rotation, tenant infrastructure separation, TLS,
revocation and operational audit/retention require deployment acceptance.
