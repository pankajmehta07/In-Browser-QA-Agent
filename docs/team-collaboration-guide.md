# Team collaboration guide

> **Backend migration update:** The file ownership and backend commands below describe the former Node implementation and are historical. New backend work belongs in `backend/` (Python/FastAPI), with tests in `backend/tests/`. Use `npm run test:python` and `npm run test:integration`; run `npm run db:import` only from the repository root when migrating old data. See [FastAPI backend](fastapi-migration.md) before assigning new work. The personal-repository branching instructions below still apply.

This guide is for Pankaj and Aradhya. Neev owns the shared baseline and reviews both contributions.

## Which repository and branch?

Use Neev's personal repository: `https://github.com/baduneev/in_browser_qa_agent.git`.

Start from its `collab/full-stack` branch. Do **not** clone, pull, or push the Fusemachines repository for this work. `origin` in your clone will point to Neev's personal repository, not Fusemachines. Each person pushes a separate feature branch and opens a pull request (PR) **into `collab/full-stack`**. Do not push directly to `collab/full-stack`.

```text
personal repo: collab/full-stack
                    |-- feature/pankaj-site-analysis
                    `-- feature/aradhya-workflow-execution
```

Neev: make sure both GitHub invitations have been accepted before they try to clone the private repository. Share this guide and the repository URL with them. Keep Fusemachines integration and any later PR into its `develop` branch under your review.

## First-time setup for both contributors

Use PowerShell. Install Git, Node.js 22.12 or newer, Docker Desktop, and a working Chromium installation for Playwright. In a folder where you want the project:

```powershell
git clone --branch collab/full-stack https://github.com/baduneev/in_browser_qa_agent.git
Set-Location in_browser_qa_agent
npm ci
Copy-Item server/.env.example server/.env
docker compose up -d --wait database
npx playwright install chromium
npm test -w server
```

If `git clone` says you do not have access, accept Neev's GitHub invitation and authenticate with your own GitHub account. If Docker is unavailable, arrange it before running database-backed tests. Leave `GROQ_API_KEY` blank unless you have your own key; automated tests use stubs and do not require a live LLM. Never commit `server/.env`, credentials, browser session files, or generated `server/data` files.

To run the application, open three PowerShell terminals in the repository root and run one command in each:

```powershell
npm run dev:server
npm run dev:target
npm run dev:dashboard
```

The dashboard is at `http://127.0.0.1:5174`, the demo target at `http://127.0.0.1:5173`, and the API at `http://127.0.0.1:4000`. Run `npm run db:import -w server` only if you have old local JSON records to migrate; a fresh clone does not need that import.

## Pankaj: site-analysis evidence

Your branch:

```powershell
git switch -c feature/pankaj-site-analysis
```

Your goal is to make scan results accurate and explainable. Work mainly in `server/src/siteAnalyzer.js`, `additionalSiteChecks.js`, `activeSiteChecks.js`, `externalActiveChecks.js`, `sqlInjectionCheck.js`, `targetPolicy.js`, and `targetUrl.js`, with matching tests in `server/test/`.

Checklist:

1. Verify each finding belongs to the exact page URL reported. Do not attribute a problem on a linked page to the starting URL.
2. Give each finding useful evidence (page URL, affected element or response, and the check that failed). Deduplicate repeated findings without hiding distinct affected pages.
3. Keep critical and major issues above minor issues. Make the explanation and suggested fix specific to the observed evidence, not a generic claim about the whole site.
4. Keep active and SQL-injection checks behind explicit authorized scope. Never broaden a scan to other origins or submit destructive payloads. Use local fixtures and mocks for automated security tests; do not probe a public site without permission.
5. Add or update tests for page attribution, duplicates, severity ordering, and active-scope refusal. Run the relevant tests and `npm test -w server`.

Done means a reviewer can open a finding, see why it exists on that exact URL, reproduce it on a permitted test page, and confirm that unrelated pages do not receive the same finding.

## Aradhya: natural-language workflow execution

Your branch:

```powershell
git switch -c feature/aradhya-workflow-execution
```

Your goal is to make ordinary workflow descriptions turn into safe, executable steps. Work mainly in `server/src/instructionParser.js`, `parser.js`, `resolver.js`, `runner.js`, `workflowPlan.js`, and `aiService.js`, with matching tests in `server/test/`.

Checklist:

1. Test the request: "Log in with the demo account and create a project named Rudra." The resulting steps must navigate to Projects, open the actual Create Project dialog, fill Project Name, submit with the actual Create Project button, and verify the result. Do not invent a "Save" button.
2. Keep deterministic parsing for supported instructions. Use the LLM fallback only when needed, validate its structured output before execution, and expose whether rules or an LLM produced the steps.
3. When a control cannot be resolved, report the failing step and visible candidates instead of pretending the workflow passed. Do not let a guessed action click an unrelated or destructive control.
4. Add or update tests for missing navigation, wrong button names, malformed LLM output, and a successful end-to-end demo workflow. Stub LLM responses in automated tests. Run the relevant tests and `npm test -w server`.

Done means the example runs against the local demo without manually inserting navigation steps, and a failure explains which step or control needs attention.

## How each person submits work

Before committing, update your feature branch from the latest personal baseline if Neev has merged other work. Do this with a clean worktree:

```powershell
git fetch origin
git merge origin/collab/full-stack
```

Resolve any conflicts, then run the tests again. Review what changed and stage only files related to your assignment. For example, use explicit file paths, not `git add -A` or `git add server/src server/test`:

```powershell
git status --short
git diff --check
git add -- server/src/siteAnalyzer.js server/test/siteAnalyzer.test.js
git diff --cached --name-only
git diff --cached --check
git commit -m "fix(analysis): ground findings in page evidence"
git push -u origin HEAD
```

That example is for Pankaj; Aradhya stages only the parser/runner files and tests actually changed and uses a message such as `fix(runner): navigate before project creation`. Neither person should stage `server/src/index.js`, migrations, CI, `package-lock.json`, or UI files without first agreeing with Neev. If those files really must change, explain why in the PR.

On GitHub, open a PR in **Neev's personal repository**:

- Base: `collab/full-stack`
- Compare: your own `feature/...` branch
- Include: what changed, how to test it, test results, and any remaining limitations.

Neev reviews and merges each PR. After a PR is merged, update your local baseline before starting another task:

```powershell
git switch collab/full-stack
git pull origin collab/full-stack
git switch -c feature/your-next-task
```

## Boundary with Fusemachines

The personal repository is the collaboration space. A merged personal PR does **not** automatically appear in Fusemachines. Neev decides which tested changes belong upstream, brings those changes to a Fusemachines feature branch, and opens a separate PR into Fusemachines `develop` according to that repository's rules. Do not share private Fusemachines code outside the approved team or make the personal repository public without permission.
