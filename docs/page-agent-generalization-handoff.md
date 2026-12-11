# Page Agent: Generalization Handoff

## Task
Improve relevant, executable QA generation on unfamiliar, authorized websites. Diagnose the local implementation first; propose a prioritized, minimal fix plan before editing. Preserve legacy conversations, saved tests, optional cleanup, custom names, and safety checks. Optimize model usage, not the number of model calls.

## Repository and stack
- Work in `D:\ML_Projects\In_Browser_QA_Agent` (dirty local prototype; preserve unrelated changes).
- React/Vite dashboard: `apps/dashboard/src/`. FastAPI: `backend/`. Playwright controls Chromium; PostgreSQL persists conversations, observations, jobs, drafts, usage and runs.
- Separate Fuse worktree: `D:\ML_Projects\In_Browser_QA_Agent-fuse-ui`, using `python-services/`. Do not confuse or overwrite it with the prototype. New generalized-agent work is not fully ported there.
- Groq provider; configured parsing/summary model `openai/gpt-oss-20b`, planning model `openai/gpt-oss-120b`. These are hosted model identifiers, not OpenAI API calls. No model training/fine-tuning.

## Two implementations
**Legacy:** `page_discovery.py` uses name matching, predefined feature categories and form probes. `page_agent.py` combines these with LLM interpretation/generation and `qa_design.py` objectives/compilers. Familiar CRUD workflows can work well; fixed assumptions limit generalization.

**LLM-led v2:** `agent_v2.py`: goal -> browser observations -> Explorer decisions -> validated interactions -> persisted state graph -> Planner -> optional Critic -> deterministic validation -> editable drafts -> explicit trial/publication. Default limits: 20 pages, 40 states, depth 3, 300 seconds, 50,000 session tokens. Critic permits one repair; planner-only is supported. No rule-generated fallback when AI fails.

Playwright extracts evidence and executes; the Explorer chooses where to inspect. State IDs cover tabs/modals as well as URLs. Reviewed execution follows a pinned plan, not an LLM selecting every next action.

## Reported problems and current evidence
1. Broad goals such as "Test Projects Page" have produced irrelevant/shallow/duplicate cases, sometimes only visibility checks despite a functional-testing goal. Good earlier legacy drafts were not consistently reproduced. This is observed on the demo; there is no supplied external-site reproduction establishing one universal root cause.
2. Explorer previously returned unobserved references and stopped. Schemas now constrain supplied IDs, but state/control pairing, stale evidence and recovery still require investigation.
3. Discovery previously requested approval for ordinary navigation/form opening. Automatic inspection permissions were added; ambiguous/record-associated controls remain conservative. Verify behavior rather than assuming all over-prompting is fixed.
4. Repeated Explorer/Planner/Critic context caused provider rate limits and session-budget exhaustion before useful coverage. Compaction, caching, atomic accounting, resumable cooldowns and planner-only mode now mitigate this; quality/cost improvement is not benchmark-proven.
5. Repeating a goal previously started independent generation. UI now reopens normalized matching conversations by URL, mode and saved-session choice. This is text matching, not semantic memory or evidence freshness validation.

## Likely generalization bottlenecks: hypotheses to verify
- `agent_browser.py` inventories visible supported elements, caps 200 controls/frame and 50 native options. Model payload compaction can omit further controls. Important controls may disappear on dense pages.
- Names/roles/form/record context use DOM heuristics, not complete browser accessibility-name computation. Custom widgets, localization and unusual layouts may be misinterpreted.
- Supports same-origin frames and open Shadow DOM; cross-origin frames, closed roots and canvas-only UI are limitations. Lazy loading, pagination, nested menus and SPA timing need controlled tests.
- Private selectors may use IDs or positional DOM paths. Runtime inventory checks identity/type/uniqueness; changed layouts can stop execution. No unrestricted selector invention or automatic replanning.
- `agent_inspection.py` combines DOM metadata, model intent and English-sensitive-name checks. It may overblock benign controls; model intent alone must never authorize writes.
- Read-only network policy can block legitimate POST-based reads. Explicit operator-approved read exceptions exist; do not allow every POST. Read-only requests cannot guarantee arbitrary site JavaScript has no side effects.
- DOM evidence cannot establish business correctness. Unknown expectations need clarification or remain hypotheses; weak assertions must not be marked meaningful merely because a critic accepts them.

## Read these files first
`backend/agent_v2.py`, `agent_browser.py`, `agent_contracts.py`, `agent_grounding.py`, `agent_inspection.py`, `agent_runner.py`, `ai_service.py`, `agent_state.py`, `target_policy.py`; legacy: `page_agent.py`, `page_discovery.py`, `qa_design.py`; UI: `PageAgent.jsx`, `AgentV2Evidence.jsx`. Detailed context: `docs/generalized-page-agent.md`.

## Requested investigation and acceptance
Trace one failed unfamiliar-site goal end-to-end: observation -> decision -> transition -> draft -> validation -> execution. Distinguish missing evidence, exploration-policy failure, weak test design, locator failure and genuine application failure. Cite file/line evidence; label hypotheses. Prefer targeted fixes and regression tests over a rewrite or more models.

Evaluate controlled applications across CRUD/admin, commerce, content/search and authentication; reserve unseen fixtures. Measure executable-case rate, meaningful assertions, unsupported targets, duplicates, seeded-bug precision/recall, tokens and latency under equal budgets. Use human labels, not critic self-grading. Full held-out evaluation is not completed; unit/browser passes do not prove external-site generalization.

No live external write probes in CI. Require authorized staging scope and explicit reviewed execution. Keep credentials encrypted/out of prompts and logs; preserve origin restrictions, input validation and immutable run snapshots. Never bypass CAPTCHA/MFA or weaken assertions to make tests pass.
