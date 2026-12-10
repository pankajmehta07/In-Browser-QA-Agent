import assert from 'node:assert/strict';
import { before, after, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { mkdir } from 'node:fs/promises';
import { createServer } from 'vite';
import { chromium, expect } from '@playwright/test';
import { blockForeignRequests } from './browser-fixture.mjs';

let server, browser, url;
const id = '33333333-3333-4333-8333-333333333333';
const trialId = '44444444-4444-4444-8444-444444444444';
const refinementId = '55555555-5555-4555-8555-555555555555';
before(async () => {
  server = await createServer({ configFile: false, root: fileURLToPath(new URL('../', import.meta.url)),
    define: { 'import.meta.env.VITE_DASHBOARD_BACKEND': JSON.stringify('fastapi') }, logLevel: 'silent',
    server: { host: '127.0.0.1', port: 0 } });
  await server.listen(); url = `http://127.0.0.1:${server.httpServer.address().port}`;
  browser = await chromium.launch({ headless: true });
});
after(async () => { await browser?.close(); await server?.close(); });

async function setup(t, viewport = { width: 1440, height: 1050 }, voice = false) {
  const context = await browser.newContext({ viewport, reducedMotion: 'reduce' });
  t.after(() => context.close());
  const page = await context.newPage(); page.setDefaultTimeout(5000);
  await blockForeignRequests(page, new URL(url).origin);
  const draft = { name: 'Search catalog results', category: 'search', expected: 'Results contain the requested item.',
    expectationSource: 'hypothesis', evidence: ['state-one'], steps: [{ stateId: 'state-one', controlRef: 'control-one', action: 'check_visible', value: '' }],
    assertions: [], setupSteps: [], cleanupSteps: [], prerequisites: [], testData: [], requirementId: '', outcomeClass: 'navigation_rendering' };
  const state = { writes: [], failEdit: false, row: { id, revision: 3, operation: 'discovery', goal: 'Test catalog search',
    target: 'https://staging.example/catalog', jobStatus: 'completed', status: 'completed', mode: 'llm', stage: 'done',
    reason: 'drafts_not_executed', options: { maxActions: 60 }, actionCount: 4, budgetTokens: 900,
    cases: [{ id: 'case-one', draft, status: 'needs_review', errors: ['Confirm the hypothesized outcome.'],
      advisories: [{ code: 'checks_only', message: 'This draft only checks the current page.' }], executed: false }],
    events: [{ code: 'malformed_decision_checkpointed', stage: 'explore' }], usage: [],
    states: [{ id: 'state-one', title: 'Catalog', metadata: { frames: [{ omittedByCap: 12 }] } }] }, child: null };
  await page.route('**/api/**', async route => {
    const request = route.request(), path = new URL(request.url()).pathname.replace('/api', '');
    const reply = value => route.fulfill({ contentType: 'application/json', body: JSON.stringify(value) });
    if (path === '/voice/configuration') return reply({ enabled: voice });
    if (path === '/voice/transcribe') {
      state.writes.push({ path, headers: request.headers() });
      return reply({ text: 'खोजी गर्नुहोस्', reviewRequired: true });
    }
    if (request.method() !== 'GET') state.writes.push({ path, body: request.postDataJSON(), headers: request.headers() });
    if (path === '/compat/health') return reply({ ok: true });
    if (path === '/compat/metrics') return reply({ totalRuns: 0, savedTests: 0 });
    if (['/compat/tests', '/compat/runs', '/jobs'].includes(path)) return reply([]);
    if (path === '/page-agent/configuration') return reply({ enabled: true, ready: true, target: state.row.target, adaptiveEnabled: true });
    if (path === '/page-agent' && request.method() === 'POST') return reply({ ...state.row, jobStatus: 'queued' });
    if (path === '/page-agent') return reply([{ ...state.row, caseCount: 1 }]);
    if (path.endsWith('/trials')) return reply(state.child ? [state.child] : []);
    if (path.endsWith('/messages')) return reply(state.messages || []);
    if (path.endsWith('/refine')) {
      state.row.cases[0].draft.name = 'Focused search assertions'; state.row.revision += 1;
      state.messages = [{ role: 'user', content: request.postDataJSON().message }, { role: 'assistant', content: 'Focused the search assertions.' }];
      state.refinement = { ...state.row, id: refinementId, operation: 'refinement', stage: 'applied',
        refineOf: { sessionId: id, caseId: 'case-one' }, refinement: { summary: 'Focused the search assertions.' } };
      return reply(state.refinement);
    }
    if (path.endsWith('/trial') || path.endsWith('/adaptive')) { state.child = { ...state.row, id: trialId, operation: 'trial', stage: 'trial',
      trialOf: { sessionId: id, caseId: 'case-one', revision: 3 }, trialResult: { classification: 'experimental', status: 'passed',
      steps: [{ phase: 'assertions', action: 'check_visible', target: 'Result', status: 'passed', actual: 'Observed predicate satisfied.' }] } }; return reply(state.child); }
    if (path.endsWith('/publish')) return reply({ testId: 'library-one', alreadyPublished: false });
    if (path.endsWith('/cases/case-one') && request.method() === 'PUT') {
      if (state.failEdit) return route.fulfill({ status: 409, contentType: 'application/json', body: JSON.stringify({ errorMessage: 'Draft changed; reload before saving.' }) });
      state.row.cases[0].draft = request.postDataJSON().draft; state.row.revision += 1; return reply(state.row);
    }
    if (path === '/page-agent/' + trialId) return reply(state.child);
    if (path === '/page-agent/' + refinementId) return reply(state.refinement);
    if (path === '/page-agent/' + id) return reply(state.row);
    return route.fulfill({ status: 404, body: '{}' });
  });
  await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 10000 });
  if (viewport.width < 780) await page.getByRole('button', { name: 'Open navigation' }).click();
  await page.getByRole('button', { name: 'Page Agent', exact: true }).click();
  return { page, state };
}

async function select(page) { await page.getByRole('button', { name: /Test catalog search.*completed/ }).click(); }

test('dark Page Agent keeps selected conversations legible and draft controls stable', async t => {
  const { page } = await setup(t); await select(page);
  await page.getByRole('button', { name: 'Use dark appearance', exact: true }).click();
  await expect(page.getByRole('button', { name: /Test catalog search.*completed/ })).toHaveCSS('background-color', 'rgb(48, 76, 64)');
  await expect(page.getByRole('button', { name: 'Run draft', exact: true })).toBeVisible();
  if (process.env.BROWSERQA_CAPTURE_UI === '1') {
    const directory = fileURLToPath(new URL('../../../output/playwright/', import.meta.url)); await mkdir(directory, { recursive: true });
    await page.screenshot({ path: directory + 'agent-dark-desktop.png', fullPage: true });
  }
});

test('voice consent produces an editable preview without submitting or overwriting instructions', async t => {
  const { page, state } = await setup(t, { width: 390, height: 844 }, true);
  await page.getByLabel('Testing goal', { exact: true }).fill('Original goal');
  await page.getByText('Voice input', { exact: true }).click();
  await page.getByLabel('Voice recording', { exact: true }).setInputFiles({ name: 'voice.wav', mimeType: 'audio/wav', buffer: Buffer.alloc(32044) });
  await expect(page.getByRole('button', { name: 'Transcribe', exact: true })).toBeDisabled();
  assert.equal(state.writes.length, 0);
  await page.getByLabel('Allow this audio to be sent for transcription').check();
  await page.getByRole('button', { name: 'Transcribe', exact: true }).click();
  await expect(page.getByLabel('Transcript preview', { exact: true })).toHaveValue('खोजी गर्नुहोस्');
  await expect(page.getByLabel('Testing goal', { exact: true })).toHaveValue('Original goal');
  await page.getByLabel('Transcript preview', { exact: true }).fill('');
  await expect(page.getByRole('button', { name: 'Use reviewed transcript', exact: true })).toBeDisabled();
  await page.getByLabel('Transcript preview', { exact: true }).fill('Reviewed search goal');
  await page.getByRole('button', { name: 'Use reviewed transcript', exact: true }).click();
  await expect(page.getByLabel('Testing goal', { exact: true })).toHaveValue('Reviewed search goal');
  assert.equal(await page.getByLabel('Voice recording', { exact: true }).inputValue(), '');
  assert.deepEqual(state.writes.map(row => row.path), ['/voice/transcribe']);
  assert.equal(state.writes[0].headers['x-voice-consent'], 'true');
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  if (process.env.BROWSERQA_CAPTURE_UI === '1') {
    const directory = fileURLToPath(new URL('../../../output/playwright/', import.meta.url));
    await mkdir(directory, { recursive: true });
    await page.screenshot({ path: directory + 'voice-mobile.png', fullPage: true });
  }
});

test('conversation and diagnostics load without provider requests', async t => {
  const { page, state } = await setup(t); await select(page);
  await expect(page.getByRole('button', { name: /Test catalog search.*completed/ })).toHaveCSS('display', 'grid');
  await expect(page.getByRole('heading', { name: 'Search catalog results' })).toBeVisible();
  await page.getByText('Observation diagnostics (1)', { exact: true }).click();
  await expect(page.getByText(/"omittedByCap": 12/)).toBeVisible();
  assert.equal(state.writes.length, 0);
  if (process.env.BROWSERQA_CAPTURE_UI === '1') {
    const directory = fileURLToPath(new URL('../../../output/playwright/', import.meta.url));
    await mkdir(directory, { recursive: true });
    await page.screenshot({ path: directory + 'agent-desktop.png', fullPage: true });
  }
});

test('discovery requests explicit scope and provider consent before queuing', async t => {
  const { page, state } = await setup(t);
  await page.getByLabel('Testing goal', { exact: true }).fill('Test catalog search');
  await page.getByLabel('LLM', { exact: true }).check();
  await page.getByRole('button', { name: 'Discover tests', exact: true }).click();
  await expect(page.getByRole('dialog')).toContainText('AI provider');
  assert.equal(state.writes.length, 0);
  await page.getByRole('button', { name: 'Confirm', exact: true }).click();
  await expect(page.getByRole('region', { name: 'Discovery progress' })).toBeVisible();
  assert.equal(state.writes[0].body.allowAI, true);
  assert.equal(state.writes[0].headers['expected-target'], state.row.target);
  assert.ok(state.writes[0].headers['idempotency-key']);
});

test('an unsaved experimental trial never creates a library entry and reload never resubmits', async t => {
  const { page, state } = await setup(t); await select(page);
  await page.getByRole('button', { name: 'Run draft', exact: true }).click();
  await expect(page.getByRole('dialog')).toContainText('No Test Library entry');
  assert.equal(state.writes.length, 0);
  await page.getByRole('button', { name: 'Confirm', exact: true }).click();
  await expect(page.getByRole('region', { name: 'Draft trial evidence' })).toContainText('experimental');
  await expect(page.getByText('Observed predicate satisfied.')).toBeVisible();
  assert.deepEqual(state.writes[0].body, { confirm: true, expectedRevision: 3 });
  assert.ok(state.writes[0].path.endsWith('/trial'));
  await page.reload(); await page.getByRole('button', { name: 'Page Agent', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Search catalog results' })).toBeVisible();
  assert.equal(state.writes.length, 1);
});

test('draft editing retains unsaved content after conflict and never republishes', async t => {
  const { page, state } = await setup(t); await select(page); state.failEdit = true;
  await page.getByRole('button', { name: 'Edit Search catalog results', exact: true }).click();
  const input = page.getByLabel('Draft definition');
  const edited = { ...state.row.cases[0].draft, name: 'Focused search case' };
  await input.fill(JSON.stringify(edited));
  await page.getByRole('button', { name: 'Confirm', exact: true }).click();
  await expect(page.getByRole('dialog')).toContainText('Draft changed');
  assert.equal(JSON.parse(await input.inputValue()).name, edited.name);
  assert.equal(state.writes.length, 1);
});

test('state-aware trial requires an explicit origin and request scope', async t => {
  const { page, state } = await setup(t); await select(page);
  await page.getByRole('button', { name: 'Run draft', exact: true }).click();
  await page.getByLabel('State-aware trial', { exact: true }).check();
  await expect(page.getByLabel('Authorization scope')).toBeVisible();
  assert.equal(state.writes.length, 0);
  await page.getByRole('button', { name: 'Confirm', exact: true }).click();
  await expect(page.getByRole('region', { name: 'Draft trial evidence' })).toContainText('experimental');
  assert.ok(state.writes[0].path.endsWith('/adaptive'));
  assert.equal(state.writes[0].body.authorization.profile, 'browse');
  assert.deepEqual(state.writes[0].body.authorization.writes, []);
});

test('conversation feedback refines a selected draft without execution or regeneration on reload', async t => {
  const { page, state } = await setup(t); await select(page);
  await page.getByRole('button', { name: 'Refine Search catalog results', exact: true }).click();
  await page.getByLabel('Changes requested', { exact: true }).fill('Focus on search result assertions.');
  assert.equal(state.writes.length, 0);
  await page.getByLabel('Allow AI refinement', { exact: true }).check();
  await page.getByRole('button', { name: 'Confirm', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Focused search assertions', exact: true })).toBeVisible();
  assert.equal(state.writes[0].body.message, 'Focus on search result assertions.');
  assert.equal(state.writes[0].body.expectedRevision, 3);
  assert.equal(state.writes[0].body.allowAI, true);
  assert.equal(state.writes[0].body.goal, undefined);
  assert.equal(state.writes.length, 1);
  await page.reload(); await page.getByRole('button', { name: 'Page Agent', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Focused search assertions', exact: true })).toBeVisible();
  assert.equal(state.writes.length, 1);
});

test('publication is separately confirmed and never executes the saved test', async t => {
  const { page, state } = await setup(t); await select(page);
  await page.getByRole('button', { name: 'Save Search catalog results to Test Library', exact: true }).click();
  await expect(page.getByRole('dialog')).toContainText('does not execute');
  assert.equal(state.writes.length, 0);
  await page.getByRole('button', { name: 'Confirm', exact: true }).click();
  await expect(page.getByRole('status')).toContainText('saved to Test Library');
  assert.ok(state.writes[0].path.endsWith('/publish'));
  assert.equal(state.writes.length, 1);
});

test('mobile drafts and editor fit and icon controls remain keyboard named', async t => {
  const { page } = await setup(t, { width: 390, height: 844 }); await select(page);
  const run = page.getByRole('button', { name: 'Run draft', exact: true }); await run.scrollIntoViewIfNeeded();
  const buttons = page.locator('.agent-draft-actions button');
  const boxes = await buttons.evaluateAll(nodes => nodes.map(node => { const r = node.getBoundingClientRect(); return { x: r.x, y: r.y, width: r.width, height: r.height }; }));
  assert.equal(new Set(boxes.map(box => box.y)).size, 1);
  assert.ok(boxes.every(box => box.x >= 0 && box.x + box.width <= 390 && box.height >= 44));
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  if (process.env.BROWSERQA_CAPTURE_UI === '1') {
    const directory = fileURLToPath(new URL('../../../output/playwright/', import.meta.url));
    await mkdir(directory, { recursive: true });
    await page.screenshot({ path: directory + 'agent-mobile.png', fullPage: true });
  }
  await page.getByRole('button', { name: 'Edit Search catalog results', exact: true }).click();
  await expect(page.getByLabel('Draft definition')).toBeFocused();
  await page.keyboard.press('Escape'); await expect(page.getByRole('dialog')).not.toBeVisible();
  await expect(page.getByRole('button', { name: 'Edit Search catalog results', exact: true })).toBeFocused();
});
