import { before, after, test } from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import { chromium, expect } from '@playwright/test';
let vite, browser, url;
before(async () => {
  vite = await createServer({ configFile: fileURLToPath(new URL('../apps/dashboard/vite.config.js', import.meta.url)),
    root: fileURLToPath(new URL('../apps/dashboard', import.meta.url)), define: { 'import.meta.env.VITE_API_URL': JSON.stringify('/api') },
    logLevel: 'silent', server: { host: '127.0.0.1', port: 0 } });
  await vite.listen(); url = `http://127.0.0.1:${vite.httpServer.address().port}`;
  browser = await chromium.launch({ headless: true });
});
after(async () => { await browser?.close(); await vite?.close(); });

async function open(t, changes = {}) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } }); t.after(() => context.close());
  const page = await context.newPage(); const writes = [];
  let session = { id: 'session', targetUrl: 'http://127.0.0.1:5173/', goal: 'Inspect login', status: 'completed', events: [], states: [], controls: [],
    coverage: { status: 'partial' }, cases: [{ id: 'one', name: 'Login smoke', category: 'Rendering', expected: 'Login visible', status: 'ready',
      feedbackDigest: 'revision-one', setupSteps: [], steps: [{ action: 'check_visible', target: 'Login' }], cleanupSteps: [] }],
    outcome: { status: 'drafts_ready', drafted: 1, executed: 0, passed: 0, failed: 0, blocked: 0, uncertain: 0, notExecuted: 1 }, ...changes };
  await page.route('https://fonts.googleapis.com/**', route => route.abort());
  await page.route('**/api/**', route => {
    const req = route.request(), path = new URL(req.url()).pathname;
    if (req.method() !== 'GET') writes.push({ path, body: req.postDataJSON() });
    if (path.endsWith('/auth/status')) return route.fulfill({ json: { enabled: false, authenticated: true, user: { role: 'owner' } } });
    if (path.endsWith('/health')) return route.fulfill({ json: { ok: true } });
    if (path.endsWith('/refine')) {
      session = { ...session, lastOperation: 'draft_refinement', summary: 'Selected draft revised.',
        cases: [{ ...session.cases[0], name: 'Focused login rendering', revision: 2, feedbackDigest: 'revision-two' }] };
      return route.fulfill({ json: session });
    }
    if (path.endsWith('/agent/sessions') && req.method() === 'GET') return route.fulfill({ json: [{ ...session, draftCount: 1 }] });
    if (path.endsWith('/agent/sessions/session')) return route.fulfill({ json: session });
    return route.fulfill({ json: [] });
  });
  await page.goto(url); await page.getByRole('button', { name: 'Page Agent', exact: true }).click();
  await page.getByRole('button', { name: /Inspect login.*completed/ }).click();
  return { page, writes };
}

test('legacy drafts support conversation feedback without execution or publication', async t => {
  const { page, writes } = await open(t);
  await expect(page.getByRole('heading', { name: 'Drafts only', exact: true })).toBeVisible();
  await expect(page.getByText('0 executed', { exact: true })).toBeVisible();
  await page.getByLabel('Draft feedback', { exact: true }).fill('Focus this test on rendering');
  await page.getByRole('button', { name: 'Send feedback', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Draft updated', exact: true })).toBeVisible();
  assert.equal(writes.length, 1);
  assert.equal(writes[0].path, '/api/agent/sessions/session/cases/one/refine');
  assert.equal(writes[0].body.intentDigest, 'revision-one');
  await page.setViewportSize({ width: 390, height: 844 });
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
});

test('a limit-stopped session is partial, not successful testing', async t => {
  const { page } = await open(t, { stopReason: 'action_limit', outcome: { status: 'partial', stopReason: 'action_limit', drafted: 1,
    executed: 0, passed: 0, failed: 0, blocked: 0, uncertain: 0, notExecuted: 1 } });
  await expect(page.getByRole('heading', { name: 'Partially tested', exact: true })).toBeVisible();
  await expect(page.getByText('Action budget exhausted', { exact: true })).toBeVisible();
  await expect(page.getByText('Testing completed within scope', { exact: true })).toHaveCount(0);
});

test('a previous revision does not hide a failed testing outcome', async t => {
  const { page } = await open(t, { lastOperation: 'draft_refinement', summary: 'Old revision summary.',
    outcome: { status: 'tests_failed', drafted: 1, executed: 1, passed: 0, failed: 1, blocked: 0, uncertain: 0 } });
  await expect(page.getByRole('heading', { name: 'Checks failed', exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Draft updated', exact: true })).toHaveCount(0);
});
