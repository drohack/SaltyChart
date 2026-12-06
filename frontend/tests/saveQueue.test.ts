// Run: npm run test:unit
//
// createSaveQueue sends every ranked-list save on Home (My List's PUT) and on
// Randomize (the Watched order's PATCH). Each save replaces what the server
// holds, so the queue's whole job is order: a held arrow key must not become a
// burst of requests, and two saves must never be in flight to land in either
// order.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createSaveQueue } from '../src/lib/saveQueue.ts';

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** A send that records what it got and finishes only when told to. */
function gatedSend() {
  const sent: string[] = [];
  const gates: Array<() => void> = [];
  let inFlight = 0;
  let maxInFlight = 0;
  const send = (v: string) => new Promise<void>((resolve) => {
    sent.push(v);
    inFlight++;
    maxInFlight = Math.max(maxInFlight, inFlight);
    gates.push(() => { inFlight--; resolve(); });
  });
  return { send, sent, open: () => gates.shift()?.(), get maxInFlight() { return maxInFlight; } };
}

test('saves queued inside the delay go as one, carrying the latest', async () => {
  const sent: string[] = [];
  const q = createSaveQueue(async (v: string) => { sent.push(v); }, 20);
  q.queue('a');
  q.queue('b');
  q.queue('c');
  assert.deepEqual(sent, [], 'nothing goes before the delay');
  await wait(50);
  assert.deepEqual(sent, ['c']);
});

test('never two in flight, and only the latest waiting save follows', async () => {
  const s = gatedSend();
  const q = createSaveQueue(s.send, 5);
  q.queue('a');
  await wait(20);
  assert.deepEqual(s.sent, ['a']);
  q.queue('b');
  q.queue('c');
  await wait(20);
  assert.deepEqual(s.sent, ['a'], 'a second save went while the first was in flight');
  s.open();
  await wait(5);
  assert.deepEqual(s.sent, ['a', 'c']);
  s.open();
  await wait(20);
  assert.deepEqual(s.sent, ['a', 'c']);
  assert.equal(s.maxInFlight, 1);
});

test('flush sends a waiting save now and resolves once nothing is in flight', async () => {
  const s = gatedSend();
  const q = createSaveQueue(s.send, 10_000);
  q.queue('a');
  let settled = false;
  const done = q.flush().then(() => { settled = true; });
  await wait(5);
  assert.deepEqual(s.sent, ['a'], 'flush did not skip the delay');
  assert.equal(settled, false, 'flush resolved while its save was still in flight');
  s.open();
  await done;
  assert.equal(settled, true);
});

test('flush during a save waits for it, then sends what was queued meanwhile', async () => {
  const s = gatedSend();
  const q = createSaveQueue(s.send, 10_000);
  q.queue('a');
  void q.flush();
  await wait(5);
  q.queue('b');
  const done = q.flush();
  await wait(5);
  assert.deepEqual(s.sent, ['a']);
  s.open();
  await wait(5);
  assert.deepEqual(s.sent, ['a', 'b']);
  s.open();
  await done;
});

test('drop discards a waiting save', async () => {
  const sent: string[] = [];
  const q = createSaveQueue(async (v: string) => { sent.push(v); }, 10);
  q.queue('a');
  q.drop();
  await wait(30);
  assert.deepEqual(sent, []);
});

test('a send that throws does not stop the next save', async () => {
  const sent: string[] = [];
  const q = createSaveQueue(async (v: string) => {
    sent.push(v);
    if (v === 'a') throw new Error('boom');
  }, 5);
  const err = console.error;
  console.error = () => {};
  try {
    q.queue('a');
    await wait(20);
    q.queue('b');
    await wait(20);
  } finally {
    console.error = err;
  }
  assert.deepEqual(sent, ['a', 'b']);
});
