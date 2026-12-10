# Evidence-linked Site Analysis

## What changed

New scans retain bounded semantic DOM evidence, not just a list of rule failures.
The existing summary model reviews page text, accessible control/form contracts,
constraints, observed HTTP failures and scanner restrictions together. It chooses
up to five measured-finding priorities and up to five further concerns, each with
actual evidence references and a measurable next verification scenario.

Measured findings and AI hypotheses remain separate. AI concerns never increase
the critical/major/minor counters, become executable checks automatically, change
the measured severity, or prove that a business requirement is correct. Proposed
verification steps require operator review and the appropriate authorization.

The scanner now reports same-origin resource HTTP errors (including script/API
responses), not only network-level failures. Access barriers and scanner-blocked
requests are coverage diagnostics. Console errors coinciding with blocked
dependencies are inconclusive, not automatically blamed on the application.
Within the same severity, measured operational failures rank before generic
configuration findings, so report limits do not favor early header/metadata noise.

## Data flow

1. Playwright performs the existing bounded crawl and authorized checks.
2. Shared DOM inventory extracts labels, roles, form relationships, constraints,
   descriptions and options. Same-origin frames/open Shadow DOM use the existing
   inventory support. No input values, raw HTML or screenshots enter this review.
3. Persist up to 1,000 semantic evidence records, with truncation diagnostics.
4. Group repeated measured rule/title/severity combinations. Keep actual findings
   unchanged in the report and expose a representative and occurrence count to AI.
5. Build at most 18 KB of redacted context, prioritizing network/form evidence and
   distributing selection across observed pages. Evidence omission is explicit.
6. Make one structured-output request through the existing shared AI service.
   Validate every returned finding/evidence reference and reject duplicates.
7. Persist the review alongside the original measurements. The UI and workbook
   distinguish measured priorities from unverified concerns.

Unknown finding/control references, schema failures, provider errors, timeouts,
or exhausted budgets cannot manufacture confirmed findings. Measured results
remain available with an explicit AI-review status/reason. Cancellation still
propagates rather than being converted into a successful scan.

## Cost and safety

Uses the existing `LLM_SUMMARY_MODEL`, shared atomic daily accounting, provider
cooldowns and cache. No new model, critic loop or higher daily limit is introduced.
Output is bounded at 2,200 tokens. Finding UUIDs are replaced with content-derived
references in the model request and mapped back to the current report afterward,
so equivalent evidence can reuse cached responses across scans.

Public page access does not authorize submissions. Passive scanning still blocks
writes; no LLM-driven clicks, submissions, probes, purchases or messages occur.
Existing Active checks retain their explicit authorization requirements. Service
workers/downloads and WebSockets are disabled in the passive browser context.
Browser routing is not an OS/network sandbox and GET requests can have side
effects; use authorized targets and isolated test accounts/environments.

URLs lose query strings, email addresses and recognizable secrets are redacted,
and long opaque tokens are removed before model context. This is not a guarantee
that all personal/sensitive information can be identified in arbitrary page text;
only scan content you are permitted to process with the configured provider.

## Boundaries and verification

Old scans remain readable and use the previous summary path if semantic evidence
is absent. **Review saved evidence** retries the AI stage without recrawling or
repeating authorized active checks. A fresh scan is needed for the richer review
on old records. Dynamic/authenticated
workflows, hidden states, canvas/closed Shadow DOM, API business correctness and
actual persistence need authorized execution (for example Page Agent), not a
passive assertion that everything works.

Tests use local controlled HTTP fixtures and mocked model outputs. They cover
HTTP 503 resources, policy-blocked POSTs, form semantics, redaction, reference
validation, grouping, cache reuse, provider failure, workbook separation and
desktop/mobile presentation. No live external mutation or model-quality benchmark
is claimed. Generalization precision/recall on unseen websites remains unmeasured.
