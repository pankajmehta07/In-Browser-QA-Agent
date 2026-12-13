# Native CLI HTTP Browsing and Diagnostics

## Target App IDs (#81)

The Docker target URL, `http://target-app:5173`, is not a secure browser context.
Chromium may expose `crypto.getRandomValues` there without exposing
`crypto.randomUUID`. Activity recording previously crashed after Add User,
and project/task creation used the same unsupported call.

Target-app records now use a shared ID helper: native randomUUID when available,
random UUID bytes otherwise, and a timestamp/counter/random fallback if Web
Crypto is entirely absent. These are local UI record IDs, not security tokens.
Existing persisted IDs and records are not rewritten.

## Anonymous CLI Scope (#82)

Dashboard native CLI sessions start anonymously. They no longer pass empty
storage through the saved-credential validator, which deliberately rejects
non-localhost HTTP origins. Anonymous HTTP(S) browser scope is validated
separately and still restricts requests to the exact approved origin.

Saved credentials retain their original HTTPS/loopback restrictions. Explicit
authorization, hosted private-network restrictions, plan approval, write
permits, redirect restrictions and resource ceilings remain unchanged.

## Failure Reporting

Native sessions may include optional `nativeFailure` fields:
`code`, `stage`, `errorType`, `message`, and `recommendation`.
Failures are classified locally; raw provider/browser exceptions, API keys,
typed values and prompts are not included in this diagnostic object.

The dashboard shows the failed stage and remediation. Startup failures are
failed, deliberate stops are cancelled, and uncertain dispatched actions remain
interrupted with their pending-action marker. An absent final outcome is not
reported as completed. Stopped native sessions do not offer Retry or Cancel.

Provider failures raised during dashboard planning now reach the bridge instead
of being swallowed as successful completion. Standalone CLI error handling is
unchanged. Judge unavailability still follows the existing manual-review path.

## Regressions

- Target browser tests use a DNS-mapped insecure Docker hostname and also disable
  Web Crypto entirely, checking creation, activity, reload persistence and errors.
- Native bridge tests check safe startup/provider errors and terminal outcomes.
- Real Chromium checks cover anonymous HTTP execution, plan approval, denied
  background writes, exact-origin isolation and saved-credential restrictions.
- Dashboard browser tests cover desktop/mobile diagnostics and stopped controls.

Model responses in browser regressions are controlled fixtures, not live provider
calls. Passing these tests does not establish generalization to arbitrary sites.
