# Expanded target demo workflows

PR 4 ports the prototype's project-management test surface into
`apps/target-app/`. It is stacked on `feature/test-lifecycle-execution`.
It does not switch the QA dashboard to FastAPI, change database schemas, or
implement Page Agent, real authentication, or saved browser sessions.

## Run locally

From the repository root:

```powershell
npm ci
npm run dev -w apps/target-app -- --host 127.0.0.1 --port 5173 --strictPort
```

Open `http://127.0.0.1:5173/`. Sign in as `user@example.com` with the public demo
password `password123`. Wrong passwords and emails not present in the seeded
workspace are rejected. The built-in member emails below use the same demo
password. Use only disposable data, never actual credentials or customer data.

## Workflows and seeded records

| Surface | Available interactions |
| --- | --- |
| Dashboard | Project/task/member totals, project overview, recent activity and project creation shortcut. |
| Projects | Create, edit, delete with optional confirmation, owner dropdown, status dropdown, progress slider, status filter, workspace search and project-specific tasks. |
| Tasks | Create, edit, delete, completion checkbox, project/assignee/priority/status dropdowns, native due-date field, project/status filters and configurable ordering. |
| Users | Add, edit, remove, search, role filter and duplicate-email rejection. Renames update project/task references; removal unassigns tasks and reassigns projects. |
| Settings | Persisted compact view, completed-task visibility, deletion confirmations, start page and task order. |
| Profile | Editable name, job title and email. |
| QA Playground | Text, textarea, priority selection, checkbox, counter, hover response, disabled control and reset. |
| Billing | Existing simulated plan switching and payment-method notice retained; no payment is processed. |

Stable initial project IDs are `project-qa`, `project-a11y`, and
`project-checkout`, with names QA Agent MVP, Accessibility Review, and Checkout
Redesign. Initial tasks `task-1`, `task-2`, and `task-3` reference those projects
respectively. Dates initially are blank; the date field accepts ISO
`YYYY-MM-DD` values. No past/future-date business restriction is imposed.

Seeded members are Alice Johnson (`alice@example.com`, Admin), Ramesh Thapa
(`ramesh@example.com`, Developer), Maya Chen (`maya@example.com`, QA Engineer),
and Jordan Lee (`jordan@example.com`, Designer). The default demo account is
also an Admin. In the simulated non-admin UI, project/member administration,
settings/profile access, task deletion and assigning new tasks to Admins are
restricted. Existing Admin assignees can remain when editing a task.

Project progress is editable only for In progress. Not Started sets it to 0;
Complete sets it to 100. These are disabled-control states, not failures to
work around by typing into the slider. Native selects must be operated with
`select`, not `type`; native dates accept `type` with an ISO value. Deletion
of a project also deletes its tasks after the reviewed confirmation.

## Persistence and security boundary

All demo data lives in the browser's **localStorage**, scoped to the exact
scheme/host/port. Keys are `acme-projects`, `acme-tasks`, `acme-users`,
`acme-profile`, `acme-settings`, `acme-activity`, `acme-plan`,
`acme-signed-in-email`, and `browserqa-theme`. Logout removes the signed-in
marker but keeps workspace records. Reload preserves those records.

This app has no application backend. It does not hash passwords, issue secure
server sessions, enforce server-side authorization, send invitations, or
store its records in PostgreSQL. Client-side role checks and the sign-in marker
can be changed through browser tools. They are QA fixtures, not a security
boundary. Real QA-service authentication remains the separate PR 20 work.

Reset only this demo origin's site data in browser tools for a fresh seed.
Fresh Playwright contexts receive independent seeded data. A new headless
context does not inherit a user's normal Chrome login; saved-session reuse
remains PR 7. Test definitions and run history belong to the QA service and
are separate from these browser-local demo records.

## Regression fixtures and verification

```powershell
npx playwright install chromium
npm run test:workspace -w apps/target-app
npm run build -w apps/target-app
npm run build -w apps/dashboard
npm test
npm run test:requests -w apps/dashboard
npm run test:api -w apps/dashboard
```

`playwright.config.cjs` starts a separate loopback Vite server on port 5183,
fails if that port is occupied, and stops it after the tests. Each test uses an
isolated browser context; it never edits the normal demo origin or app database.
CommonJS test/config files avoid the installed older Playwright ESM-loader
startup issue on Node 24; CI continues to use Node 22. No dependency or lockfile
upgrade is required for this port.

The suite covers CRUD and reference cleanup, reload, real dropdown/date/range
contracts, login errors/logout, simulated roles, search/filtering, preferences,
profile, Billing, Playground, and original/changed/flaky DOM fixtures. Flaky
fixture branches are tested deterministically, including the intentional
non-submitting Delete decoy. This is not a production delete action.

Native modal dialogs provide inert background content, initial focus, bounded
Tab traversal, Escape close and restored trigger focus. Screenshots/layout
checks cover 375px, 1024px and 1440px views, including light/dark Tasks and the
task editor. Reports, screenshots, traces, build files, localStorage and
runtime logs stay ignored. No live LLM calls or external write probes are used.

The frontend CI job runs this suite after installing Chromium. Existing CI
branch filters apply: stacked PRs targeting feature branches require local
verification until retargeted to `develop`.
