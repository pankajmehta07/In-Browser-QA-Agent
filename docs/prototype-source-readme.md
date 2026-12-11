# In-Browser QA Agent

## Run the current workspace

Use Node.js 22.12+, Python 3.11+, and Docker Desktop. From the repository root:

```powershell
npm ci
docker compose up -d --wait database
python -m venv backend/.venv
backend/.venv/Scripts/python.exe -m pip install -r backend/requirements-dev.txt
$env:PATH = "$(Resolve-Path backend/.venv/Scripts);$env:PATH"
python -m playwright install chromium
npm run dev:server
```

On macOS/Linux use `backend/.venv/bin/python` for the pip command and add `backend/.venv/bin` to `PATH`. Run `npm run db:import` from the repository root only when migrating older JSON records. In two more terminals, run `npm run dev:target` and `npm run dev:dashboard`. Open the dashboard at <http://127.0.0.1:5174>. The demo website runs at <http://127.0.0.1:5173>; FastAPI runs at <http://127.0.0.1:4000>. Database records persist in the Docker `browserqa_data` volume.

The backend API, background jobs, scheduler, browser runner, scanner, AI endpoints, workbook imports, artifact serving, and hosted OIDC routes now execute in FastAPI. There is no Node worker or proxy on port 4001. Node/npm remain necessary to develop and build the two React/Vite frontends and to run the Playwright integration tests, not to serve the API. Legacy JavaScript server source and tests are retained for comparison during migration; `npm run test:legacy` is optional and is not the current backend test suite. See [migration notes](docs/fastapi-migration.md) for verification and remaining parity risks.

Run `npm run test:python`, `node --test apps/dashboard/test/*.test.js`, `npm run test:integration`, and both app builds to verify the workspace. The scanner, saved runs, and rule parser work without an AI key.

### Free Groq setup

1. Create a free [GroqCloud](https://console.groq.com/) account and API key at [API Keys](https://console.groq.com/keys). Check the live [limits](https://console.groq.com/settings/limits) and enable Zero Data Retention in Data Controls if the scanned material is sensitive.
2. Copy `server/.env.example` to `server/.env` and set `GROQ_API_KEY` there. This file is ignored by Git. Leave the key out of frontend `VITE_` settings.
3. Keep `openai/gpt-oss-20b` for instruction fallback and issue summaries, `openai/gpt-oss-120b` for site-specific workflow drafts, and `whisper-large-v3-turbo` for voice transcription. These defaults can be changed in `server/.env`.
4. Restart the backend, open Test Runner, expand **AI configuration and usage**, and select **Check connection**. Describe a workflow or record up to two minutes of speech, review the resulting instructions, then save or run the test. Scan a website on Site Analysis to see ranked findings and a conclusion. Supported finding rechecks are saved to the Test Library automatically; they still need to be run after a fix to verify it.

The backend caps daily and per-scan tokens and records usage in PostgreSQL. Free-tier model availability and quotas can change; the scan's measured findings remain available when AI is unavailable. Failed runs retain deterministic diagnostics and downloadable Playwright traces; **Explain failure** requests optional AI guidance from a minimal failure summary. No live-model result is claimed by the automated tests, which use provider stubs.

### Page Agent

The opt-in **Adaptive testing (v3)** mode adds upfront workflow scope, incremental
case generation, fresh DOM binding before each action, and automatic permitted
draft trials without publication. Existing modes remain available and v2 remains
the default. See [v3 usage, boundaries and evaluation status](docs/adaptive-page-agent-v3.md).

Open **Page Agent** in the dashboard, enter a page URL and a goal such as "test the Projects page," then start exploring. The agent records observed controls and reachable states, pauses for a saved login session or exact-record approval when needed, and uses the configured workflow LLM to draft tests. Conversations and draft edits persist in PostgreSQL; generated tests are not run automatically. Review each case's setup, assertion, expected result, and cleanup, then save it to Test Library. Published tests link back to the conversation. Run a case or the saved conversation suite from the Page Agent or Test Library.

When a goal names a tab, for example "Go to Projects tab and create all possible test cases," the agent opens that navigation item first and scopes discovery to its content and forms. It inspects create/edit forms and dropdown states without submitting them, then drafts separate groups for page navigation, creation/cancellation, editing, deletion, filters, and field validation where those features were observed. Merely drafting cases does not require changing existing records. Each case receives the navigation setup needed to return to the selected tab. Creation/edit/delete cases use disposable fixtures with cleanup; HTML validation assertions can check whether a required field is valid or invalid. The evidence panel shows the selected page and draft counts per feature. Generation checkpoints each feature and respects short provider rate-limit waits, so Retry can continue without regenerating completed groups. Coverage reflects observed features rather than a guarantee of every possible business rule.

For an authenticated page, capture a session with `npm run auth:setup` first. The demo app now persists its local login so a captured browser session can reopen it. For external staging sites, add the exact origin (for example, `https://staging.example.com`) to `AGENT_ALLOWED_ORIGINS` in `server/.env`, restart FastAPI, and confirm authorization in the Page Agent UI. Do not use this on a production site or a site you are not authorized to test. Unapproved exploration blocks HTTP writes; existing-record changes require a separate one-time approval naming the action and record. Cancel stops future actions but cannot reverse a change already made. A scan's coverage is partial, not a claim that all page states were exercised.

Owners can select ready tests in Test Library and schedule hourly, six-hourly, daily, or weekly suites. Schedules pin test revisions at creation, show their last job status, and can be paused, resumed, or removed. Recreate a schedule to pick up later test edits. Scheduled suites do not store credentials; tests needing input must be run with explicit setup.

### Site Analysis

Site Analysis now supports an [evidence-linked AI review](docs/site-analysis-intelligence.md)
of page/form contracts and measured failures. AI-raised concerns stay separate
from confirmed measurements; saved evidence can be reviewed without recrawling.

### Storage and deployment

Tests and their revisions, runs, metrics, scans, jobs, approvals, imported records, AI usage, cache entries, and encrypted job/session material use PostgreSQL. Screenshots, traces, and visual baselines remain local artifacts behind API authentication. Back up both the database and those artifact directories before deployment.

The local server listens only on loopback. Hosted mode requires OIDC settings, `APP_ORIGIN`, a 32-byte base64 `ENCRYPTION_KEY`, and explicit `ALLOWED_TARGET_ORIGINS` in `server/.env`. The hosted security boundary and operational rollout need a separate deployment review; do not expose the local development server publicly.

The detailed implementation and release checks live in [the product plan](docs/product-plan.md).

An explainable browser QA agent that converts constrained English instructions into Playwright browser tests, runs them in Chromium, self-heals broken selectors, explains failures, detects flaky behavior, captures failure screenshots, and stores test history.

This project is being developed as a Fusemachines AI Fellowship capstone project.

## Project Members

| Name | Email |
|---|---|
| Neev Badu | baduneev7@gmail.com |
| Pankaj Kumar Mehta | 123pankajmehta@gmail.com |
| Aradhya Dhungel | aradhyadhungelr@gmail.com |

## Project Overview

Modern web applications change frequently. Automated browser tests often fail because selectors become outdated, even when the actual functionality still works.

Example:

```html
<button id="login-button">Login</button>
```

may later become:

```html
<button id="sign-in-button">Sign In</button>
```

A traditional test may fail because it still expects the old selector. This project solves that problem by using a cost-aware self-healing selector resolver.

The system can:

1. Accept constrained English test instructions.
2. Convert them into structured JSON test steps.
3. Run those steps in a browser using Playwright.
4. Extract meaningful page structure using accessibility-style snapshots.
5. Heal broken selectors using a resolution ladder.
6. Explain failures in plain English.
7. Detect flaky tests using reruns.
8. Save run history and named tests.
9. Show failure screenshots and audit output in a dashboard.

## Core Idea

```text
Natural-language instruction
-> structured test steps
-> Playwright browser execution
-> selector resolution ladder
-> self-healing / failure explanation
-> dashboard result
```

## Tech Stack

| Layer | Technology |
|---|---|
| Target demo website | React + Vite |
| QA dashboard frontend | React + Vite |
| Backend server | FastAPI/Uvicorn (no Node worker) |
| Browser automation | Playwright + Chromium |
| API communication | REST API using fetch |
| Storage | PostgreSQL 17, with a one-time importer for older JSON records |
| Styling | Tailwind CSS v4 with app-specific component CSS |
| Instruction parsing | Rules first, then Groq structured output when configured; optional local Ollama adapter |
| Selector healing | Python Playwright accessible-name resolver with recovery evidence |
| AI/Vision fallback | Stubbed for future integration |

## Current Features

- Constrained natural-language test instructions
- Validated 24-action instruction schema
- Rule-based English-to-JSON parser
- Optional Qwen2.5-Coder 1.5B fallback for natural-language variations
- Parser provenance, model, and latency metadata for every run
- Playwright browser execution
- Accessibility snapshot extraction
- Cost-aware selector resolution ladder
- Self-healing selectors
- Approved selector memory
- Post-run semantic approval
- Root-cause explanation for failures
- Failure screenshot capture
- Flaky-test detection with reruns
- Saved run history
- Saved run detail view
- Saved named tests
- Requirement/finding keys on saved tests, searchable in the Test Library
- Opt-in screenshot baselines and pixel diffs for saved browser tests
- Accessibility and testability audit
- Vision/LLM fallback stub with estimated cost

## Project Structure

```text
.
├── apps/
│   ├── target-app/
│   │   ├── src/
│   │   │   ├── main.jsx
│   │   │   └── styles.css
│   │   ├── index.html
│   │   └── package.json
│   │
│   └── dashboard/
│       ├── src/
│       │   ├── main.jsx
│       │   └── styles.css
│       ├── index.html
│       └── package.json
│
├── server/
│   ├── src/
│   │   ├── accessibility.js
│   │   ├── accessibilityAudit.js
│   │   ├── approvalStore.js
│   │   ├── index.js
│   │   ├── parser.js
│   │   ├── resolver.js
│   │   ├── rootCause.js
│   │   ├── runStore.js
│   │   ├── runner.js
│   │   └── testStore.js
│   │
│   ├── data/
│   │   └── Local generated data ignored by Git
│   │
│   └── package.json
│
├── package.json
├── package-lock.json
├── .gitignore
└── README.md
```

## Main Components

### 1. Target Demo App

The target app is the website being tested.

Local URL:

```text
http://127.0.0.1:5173
```

It currently includes:

- Login page
- Dashboard, Projects, Users, Billing, Settings, and Profile pages
- QA Playground for form, keyboard, pointer, and state testing
- Text inputs, textareas, selects, checkboxes, enabled and disabled controls
- Modal forms, transient notices, search, and editable profile fields
- DOM variant selector
- Flaky behavior variant

Supported target variants:

```text
original -> Login button
changed  -> Sign In button
flaky    -> randomly Login/Delete behavior
```

Example URLs:

```text
http://127.0.0.1:5173
http://127.0.0.1:5173?variant=changed
http://127.0.0.1:5173?variant=flaky
```

### 2. Backend Server

The backend receives instructions, parses them, runs browser tests, resolves selectors, stores results, and serves screenshots.

Local URL:

```text
http://127.0.0.1:4000
```

Main endpoints:

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/health` | Check server health |
| POST | `/run-hardcoded-test` | Run initial hardcoded Playwright test |
| POST | `/run-instruction` | Run a natural-language instruction |
| GET | `/runs` | List saved test runs |
| GET | `/runs/:id` | Get one saved run detail |
| GET | `/approvals` | List semantic approval decisions |
| POST | `/approvals` | Save approve/reject decision |
| GET | `/tests` | List saved named tests |
| POST | `/tests` | Save a named test |

### 3. Dashboard

The dashboard is the main user interface.

Local URL:

```text
http://127.0.0.1:5174
```

The dashboard supports:

- Writing test instructions
- Selecting DOM variant
- Selecting rerun count
- Running tests
- Saving named tests
- Running saved tests
- Viewing generated steps
- Viewing execution logs
- Viewing selector healing details
- Approving/rejecting healed selector diffs
- Viewing root-cause explanation
- Viewing failure screenshots
- Viewing recent run history
- Opening saved run detail
- Viewing accessibility and testability audit results

### Site Analysis and QA Workbooks

Enter an HTTP(S) website URL in the dashboard and choose **Analyze site**. The
read-only scan checks up to five same-origin pages reachable through links for
HTTP/navigation errors, accessibility violations, JavaScript errors, failed
same-origin requests, missing page titles, and mobile horizontal overflow.
Findings are ordered Critical, Major, then Minor. Each finding includes evidence,
a recommended fix, a probable-root-cause hypothesis, and a runnable recheck
when the finding can be retested safely.
The dashboard can filter findings by category and inspect category-focused suites.
Each check reports passed, failed, skipped, errored, or not-applicable coverage separately.
The downloadable Excel report contains Overview, Findings, Test Cases, Pages, and
Tools worksheets. Passive findings and local-demo active findings include
one runnable, plain-language recheck such as `Check that every form field has an accessible label.`
The runner repeats the relevant site check and fails if the issue remains.
External active findings need a site-specific, authorized scenario and do not
receive a misleading generic test case.

The current scan uses an unthrottled desktop baseline plus a 390px responsive
check. Eleven passive checks run, covering availability, accessibility,
responsive layout, touch targets, browser/network errors, metadata, response
headers, exposed content patterns, and basic performance metrics. On the local
demo, **Active** runs four allowlisted checks (form validation, a safe button
action, login, and session persistence). For an external website, **Active**
requires exact-origin authorization, selected actions, and a final approval.
It can inspect native required-field constraints without submitting forms and
click one explicitly named non-submit button outside a form, verifying expected
visible text. Network writes and outside-origin requests are blocked during
that click. External login and session checks remain skipped until a dedicated
test account and scripted journey are configured. Use a test environment:
client-side changes and same-origin GET requests may still occur. This consent
flow records the user's claim of authorization; it does not prove ownership.
TLS is
not applicable to the local HTTP demo; public HTTP pages are reported as
unencrypted. Device/network presets and comprehensive business-flow testing
are not implemented yet. Root-cause text is a hypothesis to verify against
the evidence, not a confirmed diagnosis.

Authenticated journeys, button-driven SPA screens, business rules, and data
correctness still need explicit test scenarios.

### From Finding to Regression Test

Open a finding in Site Analysis and choose **Prepare test** on its runnable
recheck. BrowserQA opens the Test Runner with the instruction, target URL, and
a stable finding key. Run it to reproduce the failure, then save it for
regression testing after the fix. The key remains searchable in the Test
Library. The step records which analyzer check ran and its scan ID.

For visual regression, enable **Compare final screen with saved baseline** and
save a named test. Run that saved test from the library. Its first successful
run establishes the baseline for that test and DOM variant. Later runs capture
the final viewport at the same dimensions and report the changed-pixel
percentage, with baseline/current/diff images. More than 0.5% changed pixels
fails the run. Use **Clear visual baseline** in the library to intentionally
establish a new baseline on the next run. This is pixel comparison with
anti-alias filtering, not AI-based semantic visual analysis; dynamic content
can create false positives. The baseline is local to the server, and the first
capture should be reviewed before relying on it.

## Local Setup

### Prerequisites

Install:

- Node.js 22.12+ for React/Vite tooling; Python 3.11+ and PostgreSQL 17 for the backend
- npm
- Git

### Install Dependencies

From the project root:

```powershell
npm install
```

### Install Playwright Chromium

```powershell
npx playwright install chromium
```

## Running The Project Locally

Open three separate terminals.

### Terminal 1: Target App

```powershell
npm run dev:target
```

Runs at:

```text
http://127.0.0.1:5173
```

### Terminal 2: Backend Server

```powershell
npm run dev:server
```

The deterministic parser is enabled by default and does not require a model.

To enable the optional local SLM fallback, install Ollama, pull the model selected
by the parser evaluation, and set the environment variables before starting the
server:

```powershell
ollama pull qwen2.5-coder:1.5b

$env:SLM_ENABLED="true"
$env:SLM_MODEL="qwen2.5-coder:1.5b"
$env:SLM_BASE_URL="http://127.0.0.1:11434"
$env:SLM_TIMEOUT_MS="15000"

npm run dev:server
```

The rule-based parser always runs first. Ollama is contacted only when the
instruction does not match the deterministic grammar. Model-generated steps
must pass the same action-schema validation as rule-generated steps before
Playwright can execute them.

Runs at:

```text
http://127.0.0.1:4000
```

Health check:

```powershell
Invoke-RestMethod -Method GET -Uri "http://127.0.0.1:4000/health"
```

### Local authenticated session

For a website that requires sign-in, create a dedicated local browser profile:

```powershell
npm run auth:setup -- https://www.tabflux.com/
```

The command opens a separate Chrome window. Complete Google sign-in and any
verification yourself, confirm the website shows your signed-in account, then
press Enter in the terminal. Close the setup command before running a test.
If Chrome is unavailable, add `--chromium` to use Playwright's Chromium.

In the dashboard, enter the same website URL, refresh the session status if
needed, enable **Use saved session**, and run the test. This is opt-in for each
run; ordinary tests still use isolated browsers. A saved profile is selected by
website origin, so a TABFlux session cannot be used for another target URL.

Browser profiles are stored in `server/data/auth/` and ignored by Git. They can
contain live login cookies: do not copy, upload, or commit them. Never place
passwords or verification codes in test instructions. Re-run the setup command
when the website's session expires. This local workflow is not a production
authentication or multi-user security model.

### Terminal 3: Dashboard

```powershell
npm run dev:dashboard
```

Runs at:

```text
http://127.0.0.1:5174
```

## Supported Instruction Format

The deterministic parser supports constrained English. When the optional SLM
fallback is enabled, the API can also interpret natural-language variations.

Example:

```text
Go to Login.
Type user@example.com into Email.
Type password123 into Password.
Click Login.
Check that Dashboard is visible.
Click Settings.
Check that Email contains user@example.com.
```

Supported sentence patterns:

| Category | Pattern | Example |
|---|---|---|
| Navigation | `Go to ...` | `Go to QA Playground.` |
| Input | `Type ... into ...` | `Type Smoke test into Scenario Name.` |
| Input | `Clear ...` | `Clear Scenario Name.` |
| Pointer | `Click ...` | `Click Add User.` |
| Pointer | `Double click ...` | `Double click Increment counter.` |
| Selection | `Select ... from ...` | `Select Critical from Priority.` |
| Checkbox | `Check ...` | `Check Requires approval.` |
| Checkbox | `Uncheck ...` | `Uncheck Weekly digest.` |
| Keyboard | `Press ... in ...` | `Press Enter in Search users.` |
| Pointer | `Hover over ...` | `Hover over Hover target.` |
| Synchronization | `Wait for ...` | `Wait for Hover detected.` |
| Assertion | `Check that ... is visible` | `Check that Dashboard is visible.` |
| Assertion | `Check that ... is hidden` | `Check that Missing panel is hidden.` |
| Assertion | `Check that ... contains ...` | `Check that Email contains user@example.com.` |
| Assertion | `Check that ... has text ...` | `Check that Counter value has text 2.` |
| Assertion | `Check that ... equals ...` | `Check that Job Title equals QA Lead.` |
| Assertion | `Check that ... is enabled` | `Check that Save Profile is enabled.` |
| Assertion | `Check that ... is disabled` | `Check that Archive scenario is disabled.` |
| Assertion | `Check that ... is checked` | `Check that Email reports is checked.` |
| Assertion | `Check that ... is unchecked` | `Check that Weekly digest is unchecked.` |

Every parsed step is checked against the action schema before Playwright is
started. Unsupported actions and missing fields therefore fail early instead
of reaching browser execution.

### Expanded Playground Scenario

```text
Go to Login.
Type user@example.com into Email.
Type password123 into Password.
Click Login.
Go to QA Playground.
Clear Scenario Name.
Type Checkout regression into Scenario Name.
Select Critical from Priority.
Check Requires approval.
Check that Requires approval is checked.
Type Validate the checkout flow into Test Notes.
Hover over Hover target.
Wait for Hover detected.
Double click Increment counter.
Check that Counter value has text 2.
Check that Archive scenario is disabled.
```

Generated test steps are represented as JSON objects such as:

```json
[
  {
    "action": "goto",
    "target": "Login"
  },
  {
    "action": "type",
    "target": "Email",
    "value": "user@example.com"
  },
  {
    "action": "click",
    "target": "Login"
  }
]
```

## Selector Resolution Ladder

The project uses a cost-aware selector resolution ladder.

```text
1. exact_role_match
2. approved_memory
3. accessibility_text_similarity
4. vision_llm_fallback stub
```

### Example Self-Healing Case

Instruction:

```text
Click Login.
```

Original DOM:

```html
<button id="login-button">Login</button>
```

Changed DOM:

```html
<button id="sign-in-button">Sign In</button>
```

Expected healing result:

```text
Old selector: role=button[name="Login"]
New selector: role=button[name="Sign In"]
Strategy: accessibility_text_similarity
Confidence: 0.91
Estimated cost: $0.0000
```

After the user approves the change, future runs can use:

```text
approved_memory
```

before falling back to text similarity again.

## Demo Scenarios

### 1. Normal Passing Test

Use:

```text
Target DOM: Original
Reruns: 1
```

Expected:

```text
Status: PASSED
Strategy: exact_role_match
Healed: false
```

### 2. Self-Healing Selector Test

Use:

```text
Target DOM: Changed
Reruns: 1
```

Instruction still says:

```text
Click Login.
```

Expected:

```text
Status: PASSED
Healed: true
Old selector: role=button[name="Login"]
New selector: role=button[name="Sign In"]
```

### 3. Root-Cause Failure Test

Change:

```text
Click Login.
```

to:

```text
Click Export.
```

Expected:

```text
Status: FAILED
Root-cause explanation appears
Failure screenshot appears
Vision/LLM fallback stub is shown as skipped
```

### 4. Flaky Test Detection

Use:

```text
Target DOM: Flaky
Reruns: 5
```

Expected:

```text
Status: FLAKY
Mixed pass/fail rerun results
```

### 5. Saved Tests And Run History

Expected:

```text
Save named test
Run saved test
View recent runs
Open saved run detail
```

## Local Data Storage

PostgreSQL stores the current tests, revisions, runs, metrics, scans, approvals, queue jobs, usage, and cache. The following legacy JSON files are imported once and retained as backups:

```text
server/data/runs.json
server/data/approvals.json
server/data/tests.json
server/data/screenshots/
```

The screenshot and visual directories still contain generated artifacts. The database uses the Docker named volume `browserqa_data`; back it up separately from these files.

## Git And GitHub Workflow

This project follows the Fusemachines AI Fellowship GitHub workflow.

### Branching

```text
main      -> stable branch, PR merge only
develop   -> integration branch
feature/* -> new features
bugfix/*  -> bug fixes
docs/*    -> documentation updates
```

### Daily Workflow

```powershell
git checkout develop
git pull origin develop
git checkout -b feature/short-task-name
```

Work and commit:

```powershell
git add .
git commit -m "feat(scope): short description"
```

Push:

```powershell
git push -u origin feature/short-task-name
```

Then open a Pull Request into:

```text
develop
```

### Commit Convention

Use Conventional Commits:

```text
feat: new feature
fix: bug fix
docs: documentation only
style: formatting only
refactor: code change without new feature/fix
chore: maintenance/config
test: tests
perf: performance improvement
```

Examples:

```text
feat(resolver): add approved selector memory
fix(run-store): handle empty runs file
docs(readme): add setup instructions
chore(repo): ignore generated server data
```

## Pull Request Checklist

Before opening a PR:

```text
- Pull latest develop
- Confirm branch name is lowercase and hyphenated
- Confirm commit messages follow Conventional Commits
- Confirm node_modules is not staged
- Confirm .env files are not staged
- Confirm generated server data is not staged
- Run the relevant local app/test manually
- Add screenshots for UI changes
- Write clear testing steps in the PR description
```

PR description should include:

```md
## What does this do?

Briefly explain the change.

## How to test

1. Run required services.
2. Open dashboard.
3. Perform the test steps.

## Screenshots

Add screenshots for UI changes.

## Related Issue

Link Trello/GitHub issue if available.
```

## Security Notes

Do not commit:

```text
.env
API keys
passwords
node_modules
dist
server/data/*.json
server/data/screenshots/
```

Groq API keys must be stored in the backend environment, never in source code.

## Current Limitations

- LLM parsing, website workflow generation, summaries, and voice transcription need a Groq key; CI tests use stubs.
- Generated workflows may need human input for credentials, ambiguous controls, and unobserved states.
- Team hosting still needs deployment review for network isolation, backup restoration, and operational access.
- Browser support is Chromium only.

## Planned Next Work

The local prototype includes a versioned LLM-led Page Agent alongside legacy conversations. See [Generalized Page Agent](docs/generalized-page-agent.md) for setup, model roles, grounded execution, permission boundaries, and the controlled human-labelled evaluation workflow. Held-out generalization results are not yet established.

- Expand target demo app with Users, Projects, Billing, and Profile pages.
- Add more realistic saved test cases.
- Add test suite runner.
- Add metrics dashboard.
- Add parser and resolver tests.
- Experiment with SLM/LLM parsing.
- Add real LLM or vision fallback if time allows.
- Improve documentation and final demo script.

## Team Task Ownership

| Member | Focus Area |
|---|---|
| Neev Badu | Core system, backend, resolver, runner, dashboard integration, GitHub workflow |
| Pankaj Kumar Mehta | SLM/LLM experiments, parser evaluation, metrics, research documentation |
| Aradhya Dhungel | Target app expansion, demo workflows, UI polish, demo documentation |

## AIF Engineering Reminder

This project should demonstrate not only a working AI/QA idea, but also professional engineering workflow:

```text
Clear code
Consistent commits
GitHub PR workflow
No secrets in repo
Useful documentation
Peer review
Measurable evaluation
```
