import test from 'node:test';
import assert from 'node:assert/strict';
import { pollSession } from '../src/sessionPolling.js';

test('polling waits for a response, stops at completion and ignores late responses', async () => {
  let next, resolve, signal;
  const updates = [];
  let scheduled = 0;
  const stop = pollSession({
    schedule: callback => { next = callback; scheduled += 1; return scheduled; }, unschedule() {},
    load: abortSignal => { signal = abortSignal; return new Promise(done => { resolve = done; }); },
    onUpdate: value => updates.push(value), onError: error => { throw error; },
  });
  const pending = next();
  assert.equal(scheduled, 1);
  resolve({ status: 'running' });
  await pending;
  assert.equal(scheduled, 2);
  const late = next();
  stop();
  assert.equal(signal.aborted, true);
  resolve({ status: 'completed' });
  await late;
  assert.deepEqual(updates, [{ status: 'running' }]);
  assert.equal(scheduled, 2);
});

test('terminal responses do not schedule another request', async () => {
  let next, scheduled = 0;
  pollSession({ schedule: callback => { next = callback; scheduled += 1; }, unschedule() {},
    load: async () => ({ status: 'completed' }), onUpdate() {}, onError() {} });
  await next();
  assert.equal(scheduled, 1);
});
