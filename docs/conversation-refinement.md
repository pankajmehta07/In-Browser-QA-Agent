# Conversational draft refinement

The opt-in Page Agent workspace offers Refine beside each draft. Select a
completed conversation, describe the requested changes, and explicitly allow
AI refinement. This queues one revision-checked feedback job, using saved DOM
evidence rather than opening the website again. Publication is not required.

Feedback revises only the selected draft. Changing the conversation goal requires
separate confirmation; neither operation expands browser authorization. Run draft
remains a separate confirmed action. Existing library definitions, pinned trials,
and other drafts are unchanged.

Apply migration `0013_agent_messages.sql` through the existing reviewed migration
process before enabling this workspace version. Feedback and assistant summaries
are scoped to the conversation. They are persisted text: do not enter credentials
or private data. Literal password steps are refused for provider refinement.

The existing workflow model receives bounded feedback, the current draft, up to
four recent messages, and compacted saved evidence. Required draft targets must
fit the evidence budget. Deterministic validation rejects invented references.
One conversation's refinements share its remaining session token allowance and
the existing atomic daily allowance, including after the discovery deadline.
Each feedback job has its own bounded processing deadline, not a fresh token
allowance. Provider pauses do not apply an incomplete proposal.

The model proposal is checkpointed before application. A concurrent edit causes
a revision conflict and retains the proposal for review instead of overwriting
the newer draft. Reloading monitors the existing job; it does not resubmit
feedback. A provider-valid, grounded proposal is still not proof of a business
requirement or of successful execution.
