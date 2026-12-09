# Rules-first workflow preview for review

Branch: `feature/workflow-planning`, stacked on `feature/shared-ai-service`.

`POST /compat/instructions/preview` inspects the operator-configured page and
returns a version-two draft or focused clarification issues. It NEVER fills,
clicks, submits, executes a generated plan, or saves a test.

## Request and configuration

```json
{
  "instruction": "Open the Projects tab and create a project named Rudra",
  "confirmPageRead": true,
  "allowAI": true
}
```

- Set `ENABLE_INSTRUCTION_PREVIEW=true`; it defaults to false.
- `TARGET_APP_URL` is operator controlled. Client URL overrides are rejected.
- Both consent fields must be actual boolean true, even for rules-only requests.
- Instructions are nonblank, at most 10,000 characters.
- Rules-only requests need no provider key or AI database migration.
- LLM fallback requires the PR 5 provider settings and migrated AI tables.
  Missing provider configuration is rejected before browser launch.
- The flag and consent are NOT authentication. Keep the API private or behind
  upstream access control and use only explicitly authorized staging pages.

## Rules first, without partial interpretation

The deterministic grammar accepts one fully quoted command per nonblank line:

```text
Type "Rudra" into "Project Name".
Click "Create Project".
```

Supported command forms are:
`Type "value" into "target"`, `Select "option" from "target"`,
`Set "range" to "number"`, and `Click`, `Clear`, `Check`, `Uncheck`,
`Hover`, `Go to`, `Check visible`, `Check enabled`, `Check disabled`
followed by a quoted target. A final period is optional. Command keywords are
case-insensitive; names and values retain their exact spelling.
`Go to "Projects"` retains the existing `goto` heading assertion: it DOES NOT
navigate. Use a click on an observed navigation button/link to propose navigation.

Every line must match and the complete plan must validate. A partially recognized
request goes to the LLM in full; no tail is silently discarded.
Valid explicit commands with missing/ambiguous controls instead require evidence
or correction, not a guessed rewrite.

## LLM fallback and provenance

Normal human requests use the shared PR 5 AI service, workflow model, accounting,
cache, schema validation and safe provider diagnostics. The workflow system prompt
is in `python-services/parser/workflow.py`, separate from the legacy native
instruction helper. It requires the entire requested intent, exact observed
controls/options, and clarification instead of invented credentials, Save buttons,
business expectations, unseen prerequisites, or cleanup.

The strict response is `{"plan": <version-two TestPlan or null>, "questions": []}`.
Unsupported/extra actions and malformed output reject the whole response; there
is no salvage of partial steps. A null plan requires at least one focused question.
Questions produce `needs_input`, even if a partial draft is present.

Responses include `status`, `reviewRequired: true`, `plan`, `issues`,
`parser`, and `coverage: current_page_only`. Parser metadata identifies
`source: rules | llm`, duration, actual model/usage and cache hits. Rules have
no model and zero token usage. This metadata is returned for the caller to retain;
preview does not persist a generation or automatically populate test provenance.

## Observation and validation

1. Open a fresh headless browser on the configured target.
2. Check its origin before and after observation.
3. Extract at most 100 visible named controls, 20 headings and a 200-character title.
4. Remove URL query/fragment; do not read field values or full body text.
5. Include field types, disabled/read-only state, native select labels/values and
   disabled options, plus observed min/max constraints.
6. Cap the provider control context at 20,000 serialized bytes and 20 options per
   control. Truncation is not evidence of absent controls/options.
7. Parse using rules or request the shared LLM under a 45-second outer deadline.
8. Validate schema and every setup/test/cleanup target against the observation.
9. Return the draft/issues and close the browser.

Distinct DOM controls are not collapsed merely because names/selectors coincide.
Disabled fieldsets and disabled optgroups are respected. Duplicate names require
clarification, not selection of the first match.

Dropdown actions require one enabled observed option; issues list valid labels.
Typing into a select or slider is rejected. Sliders require finite values within
observed min/max (native defaults 0..100). Date typing requires valid ISO
YYYY-MM-DD and observed min/max. These rules describe executable interactions,
not invented business requirements or a comprehensive constraint model.

Credential-labeled values and password-field values in returned plans are
replaced by an unresolved credential reference and require secure setup. Do not
put real credentials into instructions. This is not a credential vault or
universal secret detector: page names, option labels/values, URL paths and user
prose can contain sensitive information. The shared service performs additional
best-effort redaction; use disposable staging data.

## Honest current-state limits

Clicks, selects, keyboard actions, checkbox changes and navigation can invalidate
a snapshot. All following steps are conservatively flagged for another page-state
inspection, even when an earlier snapshot contains a matching name. This can
require extra review for benign state changes. Text entry is checked against the
observed field state, but its downstream JavaScript effects are not simulated.

Hidden-state assertions, actual navigation, Escape and confirm-click need
additional evidence and are not ready from this one snapshot. No unobserved page
is discovered automatically. A request to log in and create a project therefore
cannot become an approved end-to-end workflow from the login snapshot alone.

A draft is NOT a passing test, verified business expectation, exhaustive QA suite,
or proof that the model understood every user intention. All output still needs
human review. Prompt-injection resistance is layered minimization/validation,
not a guarantee. The page is untrusted data, never an instruction source.

Opening the page runs its scripts and can cause network/on-load effects. Origin
checks are NOT a network sandbox. No browser stays open for a review pause.
This PR does not add sessions, durable clarification conversations, active probes,
dashboard wiring, automatic save/run, database migrations or runtime cutover.
The native `/instructions/run` helper and existing version-one plans stay intact.

PR 7 adds opt-in `useSavedSession: true` to this request and encrypted login reuse.
See [secure target sessions](secure-target-sessions.md), including its global
operator bearer gate and stricter authenticated browser request policy.

## Verification

```powershell
Set-Location D:\ML_Projects\In_Browser_QA_Agent-fuse-ui\python-services
..\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -p test_workflow_planning.py -v
..\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -p test_instruction_preview.py -v
$env:RUN_PLAN_BROWSER_TESTS="1"
..\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -p test_workflow_browser.py -v
```

Tests cover all-or-nothing rules, human-language fallback, schema rejection, actual
shared-service caching with mocked HTTP, provenance, options/types/constraints,
credential placeholders, origin/configuration/consent/error handling and browser
cleanup. Real Chromium inspects a disposable local document. A separate fixture
verifies that preview leaves fields, records and localStorage unchanged.
No live provider calls or external write probes are used.
