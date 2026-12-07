import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mapLimit } from './mapLimit';

test('mapLimit keeps input order and never runs more than the limit at once', async () => {
  let running = 0;
  let peak = 0;
  const delays = [30, 5, 20, 1, 10, 15, 2];
  const out = await mapLimit(delays, 3, async (ms) => {
    running++;
    peak = Math.max(peak, running);
    await new Promise((r) => setTimeout(r, ms));
    running--;
    return ms * 2;
  });
  assert.deepEqual(out, delays.map((d) => d * 2));
  assert.equal(peak, 3);
});

test('mapLimit on an empty list starts no workers', async () => {
  let called = 0;
  assert.deepEqual(await mapLimit([], 5, async () => ++called), []);
  assert.equal(called, 0);
});
