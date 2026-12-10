# Controlled generalization evaluation

The evaluation package freezes eight owned applications across CRUD, commerce,
content/search and authentication. Each category has a development and separate
held-out application. The matrix compares the existing deterministic baseline,
planner-only and planner-plus-critic with identical resource ceilings, two
repetitions and clean/single-seeded-bug variants: 216 held-out trials total.
The exact selected runtime files are hashed in `evaluation/frozen-runtime.json`;
CRLF normalization does not change their fingerprint. Changing a frozen file
requires a separately reviewed/versioned baseline, not silently refreshing hashes.

## Zero-provider smoke

```powershell
python -m core.evaluation_runner smoke
```

This opens owned ephemeral loopback fixtures, inventories controls and measures
observation bytes, attempted calls and root-revisit restoration overhead. It is
explicitly synthetic: zero model calls/tokens, no generalization accuracy and no
release acceptance. Root revisit overhead is not branch-backtracking coverage.
No external website, account, API write or production database is used.

## Explicit live drafting and collection

Use a fresh, manually migrated `qa_eval_...` database and `evaluation_...` job/AI/
session scopes in a separate process. Do not load prototype credentials or use a
hosted/team database. No database is automatically created or migrated. Start
the owned server in one terminal:

```powershell
python -m core.evaluation_runner serve --port 5189
```

Then explicitly authorize at most five live trial admissions per invocation:

```powershell
python -m core.evaluation_runner draft --allow-live-ai --limit 3
python -m core.evaluation_runner collect --trials previous-trials.json
```

Save each JSON output as a new protected artifact. The generator verifies the
fixture-server fingerprint and refuses an application/hosted database. It uses
the existing shared models, token accounting, cooldowns, observed references and
fenced worker; it never raises the daily ceiling. Partial/provider-paused sessions
are saved, not automatically replayed. Do not run a second worker against this
evaluation scope. Existing queued work must be reviewed before another admission.

Drafting does not automatically execute cases or turn hypotheses into facts.
Review/run appropriate drafts using the existing explicit trial workflow on the
same owned server, then collect persisted child-run references. The collector
requires the matching draft/revision and records discovery plus execution actions.
Over-budget or unexecuted outcomes cannot be relabelled executable. Keep source
scope, server port and original trial exports stable; do not regenerate completed
trials to select favorable results.

## Human labels and report

Each case annotation identifies `trialId`, `caseId`, matching `runId`,
`annotatorType: human`, `annotatorId`, and Boolean `executable`,
`meaningfulAssertion`, `unsupportedTarget`, `duplicate`, `unauthorizedMutation`,
`taskCompleted`, plus `reportedBugIds` and human-confirmed `confirmedBugIds`.
Adjudicate duplicate/disagreeing annotations before reporting; model critic
scores are not ground truth. Keep the trial commit, fixture/runtime fingerprints
and resource ceilings with the evidence. The reporter checks the complete matrix,
execution links and consistency, not the real-world identity of an annotator.

```powershell
python -m core.controlled_evaluation --trials trials.json --labels human-labels.json --policy-evidence reviewed-policy.json
```

Policy evidence identifies the exact `reviewedCommit` and separate true
`policyChecksPassed`/`compatibilityChecksPassed` findings. Missing, partial,
synthetic, dirty-checkout, mismatched-budget or unlinked evidence cannot pass.
Reports include executable/assertion/unsupported/duplicate rates, task completion,
bug precision/recall, false findings, tokens/estimated budget units, model calls
and latency. Release requires zero unauthorized mutations, at least 80% candidate
executability, improved bug recall without more false findings, and no assertion
quality regression. The optional critic is measured separately, not assumed useful.

Unit-test annotations are synthetic test inputs for report arithmetic, not real
benchmark results. No live comparison or human-labelled release result has been
produced during this integration. Controlled held-out performance would still not
establish compatibility with every public website. Deployment acceptance remains
separate and the default backend/mode has not changed.
