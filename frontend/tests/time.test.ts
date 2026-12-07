// Run: npm run test:unit
//
// Each admin page prints elapsed time in its own established wording, and the
// shared helper must reproduce every one of them exactly - a tab that started
// saying "2 h ago" where it said "2h ago" is a change nobody asked for.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { ago, inAbout } from '../src/lib/time.ts';

const MIN = 60_000;
const HOUR = 60 * MIN;
const DAY = 24 * HOUR;
const before = (ms: number) => Date.now() - ms;

test('spaced: /admin/matching', () => {
  assert.equal(ago(before(20_000)), 'just now');
  assert.equal(ago(before(5 * MIN)), '5 min ago');
  assert.equal(ago(before(3 * HOUR)), '3 h ago');
  assert.equal(ago(before(47 * HOUR)), '47 h ago');
  assert.equal(ago(before(5 * DAY)), '5 d ago');
});

test('compact: /admin/status drops the space before the unit', () => {
  assert.equal(ago(before(5 * MIN), 'compact'), '5 min ago');
  assert.equal(ago(before(3 * HOUR), 'compact'), '3h ago');
  assert.equal(ago(before(5 * DAY), 'compact'), '5d ago');
});

test('dated: /admin/sonarr switches to the date after 48 hours', () => {
  const t = before(5 * DAY);
  assert.equal(ago(new Date(before(3 * HOUR)).toISOString(), 'dated'), '3 h ago');
  assert.equal(ago(new Date(t).toISOString(), 'dated'), new Date(t).toLocaleDateString());
});

test('days: /admin/subtitles counts whole days, then months', () => {
  assert.equal(ago(before(5 * HOUR), 'days'), 'today');
  assert.equal(ago(before(DAY + HOUR), 'days'), '1 day ago');
  assert.equal(ago(before(12 * DAY + HOUR), 'days'), '12 days ago');
  assert.equal(ago(before(95 * DAY), 'days'), '3 months ago');
});

test('an ISO string and epoch ms give the same answer', () => {
  const t = before(3 * HOUR);
  assert.equal(ago(new Date(t).toISOString()), ago(t));
});

test('inAbout never says less than a minute', () => {
  assert.equal(inAbout(Date.now() + 10_000), 'in ~1 min');
  assert.equal(inAbout(Date.now() + 20 * MIN), 'in ~20 min');
  assert.equal(inAbout(Date.now() + 5 * HOUR), 'in ~5 h');
  assert.equal(inAbout(Date.now() + 3 * DAY), 'in ~3 d');
});
