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
  await vite.listen(); url = 'http://127.0.0.1:' + vite.httpServer.address().port;
  browser = await chromium.launch({ headless: true });
});
after(async () => { await browser?.close(); await vite?.close(); });

test('library and history page on the server without losing selection or pinned editing', async t => {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  t.after(() => context.close());
  const page = await context.newPage();
  const tests = ['Alpha', 'Beta'].map((name, index) => ({ id: name.toLowerCase(), name, instruction: 'Click Login.',
    revision: index ? 6 : 1, category: 'Manual', targetUrl: 'https://example.test/', plan: { steps: [], prerequisites: [], variables: [] } }));
  const queries = [], details = [];
  let saved;
  await page.route('https://fonts.googleapis.com/**', route => route.abort());
  await page.route('**/api/**', route => {
    const request = route.request(), address = new URL(request.url()), path = address.pathname;
    if (path.endsWith('/tests') && request.method() === 'GET') {
      if (address.searchParams.get('catalog') === 'true') return route.fulfill({ json: { items: tests.map(({ id, name, revision }) => ({ id, name, revision })) } });
      queries.push(address.searchParams.get('q') || '');
      const query = address.searchParams.get('q'), cursor = address.searchParams.get('cursor');
      return route.fulfill({ json: { items: [query || cursor ? tests[1] : tests[0]], total: 2,
        filteredTotal: query ? 1 : 2, categories: ['Manual'], nextCursor: query || cursor ? null : 'second' } });
    }
    if (path.endsWith('/tests/beta') && request.method() === 'PUT') {
      saved = request.postDataJSON();
      return route.fulfill({ json: { ...tests[1], ...saved, revision: 7 } });
    }
    if (path.endsWith('/runs')) return route.fulfill({ json: { items: [{ id: address.searchParams.has('cursor') ? 'older' : 'newer',
      savedAt: '2026-12-11T00:00:00Z', status: 'passed', runCount: address.searchParams.has('cursor') ? 7 : 1, durationMs: 1 }], total: 2, filteredTotal: 2,
      nextCursor: address.searchParams.has('cursor') ? null : 'second' } });
    if (path.includes('/runs/')) { details.push(path.split('/').at(-1)); return route.fulfill({ json: { id: 'older', savedAt: '2026-12-10T00:00:00Z', result: { status: 'passed', steps: [] } } }); }
    if (path.endsWith('/run-metrics')) return route.fulfill({ json: { totalExecutions: 2, passedExecutions: 2, healedExecutions: 0 } });
    if (path.endsWith('/session')) return route.fulfill({ json: { role: 'owner' } });
    if (path.includes('/auth')) return route.fulfill({ json: { enabled: false, authenticated: true } });
    if (path.endsWith('/health')) return route.fulfill({ json: { ok: true } });
    return route.fulfill({ json: [] });
  });
  await page.goto(url);
  await page.getByRole('button', { name: 'Test Library', exact: true }).click();
  await page.getByRole('checkbox', { name: 'Select Alpha', exact: true }).check();
  await page.getByRole('button', { name: 'Next test page', exact: true }).click();
  await page.getByRole('checkbox', { name: 'Select Beta', exact: true }).check();
  await expect(page.getByText('2 selected', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Edit Beta', exact: true }).click();
  await page.getByRole('button', { name: 'Test Library', exact: true }).click();
  await page.getByRole('button', { name: 'Previous test page', exact: true }).click();
  await expect(page.getByRole('checkbox', { name: 'Select Alpha', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Test Runner', exact: true }).click();
  await page.getByRole('button', { name: 'Save changes', exact: true }).click();
  await expect.poll(() => saved?.expectedRevision).toBe(6);
  await page.getByRole('button', { name: 'Test Library', exact: true }).click();
  await page.getByRole('textbox', { name: 'Search saved tests', exact: true }).fill('Beta');
  await expect.poll(() => queries.includes('Beta')).toBe(true);
  await page.getByRole('button', { name: 'Run History', exact: true }).click();
  await page.getByRole('button', { name: 'Next run page', exact: true }).click();
  await expect(page.locator('.history-item')).toContainText('7 runs');
  await page.locator('.history-item').click();
  await expect.poll(() => details.includes('older')).toBe(true);
  await page.setViewportSize({ width: 390, height: 844 });
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1));
});
