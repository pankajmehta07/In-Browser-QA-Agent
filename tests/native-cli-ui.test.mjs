import { before, after, test } from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import { chromium, expect } from '@playwright/test';
let vite, browser, url;

test('native startup failure exposes safe diagnostics without misleading terminal controls', async t => {
  const context = await browser.newContext(); t.after(() => context.close());
  const page = await context.newPage();
  const session = { id: 'startup-failure', agentVersion: 4, goal: 'Inspect Add User', targetUrl: 'http://target-app:5173/',
    status: 'failed', stage: 'launch_browser', cases: [], events: [], nativeActions: [],
    actionCount: 0, options: { maxActions: 30 }, coverage: { status: 'partial' }, pending: null,
    error: 'The browser runtime could not start.',
    nativeFailure: { code: 'cli_browser_unavailable', stage: 'launch_browser', errorType: 'Error',
      recommendation: 'Install Playwright Chromium in the API environment.' } };
  await page.route('https://fonts.googleapis.com/**', route => route.abort());
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/health')) return route.fulfill({ json: { ok: true } });
    if (path.endsWith('/auth/status')) return route.fulfill({ json: { enabled: false, authenticated: true, user: { role: 'owner' } } });
    if (path.endsWith('/agent/sessions') && route.request().method() === 'POST') return route.fulfill({ json: session });
    return route.fulfill({ json: [] });
  });
  await page.goto(url);
  await page.getByRole('button', { name: 'Page Agent', exact: true }).click();
  await page.getByLabel('Agent mode', { exact: true }).selectOption('native_cli');
  await page.getByLabel('Testing goal', { exact: true }).fill(session.goal);
  await page.getByLabel('I own or am authorized to inspect this website').check();
  await page.getByRole('button', { name: 'Start exploring' }).click();
  await expect(page.getByText(session.error, { exact: true })).toBeVisible();
  await expect(page.getByText(session.nativeFailure.recommendation, { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Cancel', exact: true })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Retry', exact: true })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Approve plan', exact: true })).toHaveCount(0);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('tab', { name: 'Evidence and tests', exact: true }).click();
  await expect(page.getByText(session.nativeFailure.recommendation, { exact: true })).toBeVisible();
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
});
before(async () => {
  vite = await createServer({ configFile: fileURLToPath(new URL('../apps/dashboard/vite.config.js', import.meta.url)),
    root: fileURLToPath(new URL('../apps/dashboard', import.meta.url)), define: { 'import.meta.env.VITE_API_URL': JSON.stringify('/api') },
    logLevel: 'silent', server: { host: '127.0.0.1', port: 0 } });
  await vite.listen(); url = `http://127.0.0.1:${vite.httpServer.address().port}`;
  browser = await chromium.launch({ headless: true });
});
after(async () => { await browser?.close(); await vite?.close(); });
test('inspection acknowledgement releases a native scope without execution or publication', async t => {
  const context = await browser.newContext(); t.after(() => context.close());
  const page = await context.newPage(), writes = [];
  const session = { id: 'uncertain', agentVersion: 4, goal: 'Inspect uncertain action', targetUrl: 'https://example.test/',
    status: 'interrupted', stage: 'executing', cases: [], events: [], nativeActions: [{ action: 'click', target: 'Create', status: 'failed' }],
    actionCount: 1, options: { maxActions: 30 }, coverage: { status: 'partial' }, updatedAt: 'current-evidence',
    uncertainAction: true, pendingAction: { action: 'click', target: 'Create' }, pending: null };
  await page.route('https://fonts.googleapis.com/**', route => route.abort());
  await page.route('**/api/**', route => {
    const request = route.request(), path = new URL(request.url()).pathname;
    if (request.method() !== 'GET') writes.push({ path, body: request.postDataJSON() });
    if (path.endsWith('/health')) return route.fulfill({ json: { ok: true } });
    if (path.endsWith('/auth/status')) return route.fulfill({ json: { enabled: false, authenticated: true, user: { role: 'owner' } } });
    if (path.endsWith('/agent/sessions') && request.method() === 'POST') return route.fulfill({ json: session });
    if (path.endsWith('/acknowledge-scope')) return route.fulfill({ json: { ...session, scopeAcknowledgement: { actionCount: 1 } } });
    return route.fulfill({ json: [] });
  });
  await page.goto(url);
  await page.getByRole('button', { name: 'Page Agent', exact: true }).click();
  await page.getByLabel('Agent mode', { exact: true }).selectOption('native_cli');
  await page.getByLabel('Testing goal', { exact: true }).fill(session.goal);
  await page.getByLabel('I own or am authorized to inspect this website').check();
  await page.getByRole('button', { name: 'Start exploring' }).click();
  const acknowledge = page.getByRole('button', { name: 'Acknowledge inspection', exact: true });
  await expect(acknowledge).toBeDisabled();
  await page.getByRole('checkbox', { name: 'I inspected the website and reconciled this action.', exact: true }).check();
  await acknowledge.click();
  await expect(page.getByText('Inspection acknowledged. The previous action will not be replayed.', { exact: true })).toBeVisible();
  assert.equal(writes.length, 2);
  assert.deepEqual(writes[1].body, { inspected: true, expectedUpdatedAt: 'current-evidence' });
  assert.ok(writes[1].path.endsWith('/acknowledge-scope'));
});

test('full prototype exposes native CLI review, revision and execution without publishing', async t => {
  const context = await browser.newContext(); t.after(() => context.close());
  const page = await context.newPage(); const writes = []; let submitted;
  let session = { id: 'cli-session', agentVersion: 4, goal: 'Verify login', targetUrl: 'http://127.0.0.1:5173/',
    status: 'waiting_for_user', stage: 'review', cases: [], events: [], nativeActions: [{ action: 'goto',
      target: 'http://127.0.0.1:5173/contact', status: 'failed', duration_ms: 10000,
      diagnostic: 'Navigation timed out. The agent can reconsider from fresh page evidence.' }], actionCount: 2,
    options: { maxActions: 30 }, coverage: { status: 'partial' },
    pending: { id: 'review-one', kind: 'cli_review', planDigest: 'bound-plan',
      steps: [{ action: 'click', target: 'Login' }], review: { status: 'approved', reason: 'Observed control', issues: [] } } };
  await page.route('https://fonts.googleapis.com/**', route => route.abort());
  await page.route('**/api/**', route => {
    const request = route.request(), path = new URL(request.url()).pathname;
    if (request.method() !== 'GET') writes.push({ path, body: request.postDataJSON() });
    if (path.endsWith('/auth/status')) return route.fulfill({ json: { enabled: false, authenticated: true, user: { role: 'owner' } } });
    if (path.endsWith('/health')) return route.fulfill({ json: { ok: true } });
    if (path.endsWith('/agent/sessions') && request.method() === 'POST') { submitted = request.postDataJSON(); return route.fulfill({ json: session }); }
    if (path.endsWith('/respond')) {
      session = { ...session, pending: { ...session.pending, id: 'review-two' } };
      return route.fulfill({ json: session });
    }
    if (path.endsWith('/agent/sessions/cli-session')) return route.fulfill({ json: session });
    return route.fulfill({ json: [] });
  });
  await page.goto(url);
  await page.getByRole('button', { name: 'Page Agent', exact: true }).click();
  await page.getByLabel('Agent mode', { exact: true }).selectOption('native_cli');
  await expect(page.getByLabel('Use saved login session')).toBeDisabled();
  await page.getByLabel('Testing goal', { exact: true }).fill('Verify login');
  await page.getByLabel('I own or am authorized to inspect this website').check();
  await page.getByRole('button', { name: 'Start exploring' }).click();
  await expect(page.getByRole('button', { name: 'Approve plan', exact: true })).toBeVisible();
  await expect(page.getByText('Navigation timed out. The agent can reconsider from fresh page evidence.', { exact: true })).toBeVisible();
  await expect(page.getByText('Action completion is uncertain. Inspect the website before starting another run.', { exact: true })).toHaveCount(0);
  assert.equal(submitted.agentMode, 'native_cli');
  assert.equal(writes.length, 1);
  await page.getByLabel('Revision feedback', { exact: true }).fill('Check the error message too');
  await page.getByRole('button', { name: 'Request revision' }).click();
  await expect.poll(() => writes.length).toBe(2);
  assert.deepEqual(writes[1].body.answer, { decision: 'revise', feedback: 'Check the error message too', planDigest: 'bound-plan', overrideRejected: false });
  assert.ok(writes.every(write => !write.path.includes('publish') && write.path !== '/api/tests'));
  await page.setViewportSize({ width: 390, height: 844 });
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
});
