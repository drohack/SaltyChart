// Run: npm run test:unit
//
// A ranked list's row does two things: a click places the show being placed,
// a double-click opens that row's show. A double-click starts with a click, so
// the click must wait out the double-click time and the double-click cancel it
// - or opening a show first moves the one being placed.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createSingleClick, createClickPair } from '../src/lib/singleClick.ts';

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

test('a click runs once the double-click time has passed', async () => {
  const c = createSingleClick(40);
  let ran = 0;
  c.click(1, () => ran++);
  assert.equal(ran, 0, 'the click ran before a second click could arrive');
  await wait(70);
  assert.equal(ran, 1, 'the click never ran');
});

test('a double-click cancels its first click', async () => {
  const c = createSingleClick(40);
  let ran = 0;
  c.click(1, () => ran++);
  c.click(2, () => ran++); // the second click of the double-click
  c.cancel(); // the dblclick handler
  await wait(70);
  assert.equal(ran, 0, "a double-click's first click still ran");
});

test('a second single click replaces the first', async () => {
  const c = createSingleClick(40);
  const ran: string[] = [];
  c.click(1, () => ran.push('a'));
  c.click(1, () => ran.push('b'));
  await wait(70);
  assert.deepEqual(ran, ['b'], 'a second click left the first one waiting too');
});

// The other way round: a click acts at once, and the second click of a
// double-click takes it back and names the show the double-click was for.
test('a second click inside the double-click time undoes the first and returns its show', () => {
  const pair = createClickPair<string>(1000);
  let undone = 0;
  pair.first('A', () => undone++);
  assert.equal(pair.second(), 'A', 'the double-click did not get the first click\'s show');
  assert.equal(undone, 1, 'the first click was not taken back');
  assert.equal(pair.second(), null, 'one first click answered two second clicks');
});

test('a second click after the double-click time undoes nothing', async () => {
  const pair = createClickPair<string>(20);
  let undone = 0;
  pair.first('A', () => undone++);
  await wait(40);
  assert.equal(pair.second(), null);
  assert.equal(undone, 0, 'a slow second click took back a finished first click');
});
