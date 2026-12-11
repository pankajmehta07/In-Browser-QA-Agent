# Page Agent Reliability Follow-Up

## Implemented

- Job lifecycle status remains compatible. The additive `outcome` report separates
  drafts, attempted trials, executed checks, passes, failures, blockers and uncertain
  actions. A model saying complete does not establish full website coverage.
- Adaptive sessions retain explicit stop reasons for resource limits, exhausted
  planning cycles and missing next actions. Blocked preconditions are not counted
  as application assertion failures. Objective execution uses actual run evidence.
- Branch-local repeats, depth stops and denied inspections no longer immediately
  end other discovery. Attempt records and bounded progress participate in planning
  context/cache fingerprints, even when the visible DOM has not changed.
- Fresh v3 target binding accepts unique Unicode NFC/case/whitespace equivalents,
  preserving roles, containers, live identity and policy checks. It does not guess
  synonyms or rewrite published test intent. `bindingRetries` identifies this recovery.
- Legacy and v2 drafts gain the same conversation feedback entry point as v3.
  Revisions use saved evidence, existing budgets and queued workers; provider waits
  resume only the feedback request. No browser is opened to revise a draft.
- Revisions retain history, detach publication links and invalidate old trial results.
  They never update the already published test or run automatically. Changed expected
  outcomes remain hypotheses pending review; deterministic validation still applies.

## Compatible Interfaces

The existing `POST /agent/sessions/{id}/cases/{caseId}/refine` endpoint now also
accepts legacy/v2 drafts. Send `feedback` and the case's `feedbackDigest` in the
existing `intentDigest` request field. V3 continues using its pinned `intentDigest`.
Stale requests return a conflict. The existing job pipeline returns queued work.
Session responses add `outcome` and case-level `feedbackDigest`; no migration or
published plan/digest rewrite is required. Draft-run fingerprints are stored outside
the immutable execution plan. Old first-revision trial links remain readable;
unfingerprinted trial results are not attached to subsequent feedback revisions.

## Verification and Boundaries

Regression coverage includes drafts-only/blocked/failed/uncertain outcomes,
resource limits, repeated branches, cache progress, Unicode/ambiguous targets,
legacy/v2 feedback, stale revisions, provider waits and published-plan preservation.
A PostgreSQL test exercises HTTP -> queued worker -> revision -> session reporting.
Browser tests cover the feedback composer, desktop/mobile fit and partial reporting.

This is the first reliability milestone, not completion of every roadmap item.
True alternative-workflow replanning, broader widget/credential support, a unified
cross-engine authorization experience, durable native CLI browser ownership and
human-labelled held-out generalization evaluation remain follow-ups. Existing token,
action and time ceilings are unchanged. Native CLI plan review remains explicit.
No live model benchmark or universal website compatibility claim is made.
