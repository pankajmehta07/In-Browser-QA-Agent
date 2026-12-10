# Page Agent discovery foundations

Slice 12 ports the prototype's isolated observation, control contracts, grounding
and frontier bookkeeping into `python-services/core/`. It does not replace the
native CLI, existing parser, audit API or saved plan resolver. Conversation
storage, orchestration and dashboard integration follow in dependent slices.

Discovery requires `ENABLE_PAGE_AGENT=true`, an exact `AGENT_ALLOWED_ORIGINS`
allowlist and, for owned literal loopback fixtures, `AGENT_ALLOW_LOOPBACK=true`.
Enabling it also enables the existing operator gate on non-health API routes.
Defaults remain disabled. This slice exposes no browser-control REST endpoint.

The anonymous observer uses the existing pinned read-only transport, with
per-hop origin/DNS/address checks, no cookies/credentials, blocked writes,
downloads, popup navigation and WebSockets. It does not inherit the prototype's
local-mode network bypass. Saved sessions, declared POST reads and write mode
are rejected rather than silently authorized. A network-isolated worker is still
required; GET semantics alone cannot prove an arbitrary application has no side
effects. Only use authorized staging sites.

The inventory retains up to 200 visible controls per same-origin frame, native
form/option contracts, same-origin frames and open Shadow DOM. Unnamed and
nonsemantic candidates remain diagnostic evidence, not automatically permitted
actions. Structural state keys preserve routes, queries, hash tabs, options and
constraint changes while ignoring volatile paragraph/status text for grouping.
Immutable snapshot identities remain separate; equivalent revisions retain the
first canonical restoration path. Two structural samples 200 ms apart settle an
observation, bounded by two seconds, without global network-idle requirements.

Targets prefer unique test IDs, labels and role/name before browser-derived
paths. Every dispatch rechecks live semantic identity, permission metadata and
uniqueness. A stale-control exception is raised before dispatch. Attempted
interactions and restoration visits reserve the observer's bounded allowance
before validation; orchestration must additionally persist session-wide counters
and an uncertain-action journal before dispatch/restart.

Frontier entries offer at most three other states and eight controls per state.
Depth means interaction length along a canonical path; a leaf does not terminate
other branches. Deduplication includes state/control route identity and concrete
option identity, not only a control name. The port corrects prototype rules that
previously collapsed same-named sibling links and stopped after one option.

Model-visible payloads are capped at 18 KB, explicitly report compaction, omit
raw selectors/private names/option values, and derive reference enums and
state/control pairing checks from the exact final payload. Unoffered references
cannot authorize an action. Oversized required context fails closed. Explorer
calls, malformed-decision correction limits, durable recovery and shared token
allocation are orchestration responsibilities in the next slice.

Tests use pure graph fixtures and owned local Chromium servers, including frames,
shadow controls, typeless openers, stale controls and denied HTTP writes. They do
not establish arbitrary website support, mutation authorization or held-out
generalization accuracy.
