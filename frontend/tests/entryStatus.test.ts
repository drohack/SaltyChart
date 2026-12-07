// Run: npm run test:unit
//
// /admin/sonarr and /admin/matching read the server's status through these
// helpers, so a show's chip counts, its "Fix match" link and its premiere
// countdown come out the same on both pages.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  anilistDateToMs,
  countChips,
  fixesByMatch,
  matchingHref,
  type Level,
} from '../src/lib/entryStatus.ts';

const row = (level: Level, wanted?: boolean | null) => ({ status: { level }, wanted });

test('countChips counts every chip in one pass, attention only for wanted problems', () => {
  const rows = [
    row('broken', true),
    row('broken', false), // a problem nothing wants keeps its level, not attention
    row('check', null), // unknown wanted counts as wanted
    row('waiting', true),
    row('ok', true),
  ];
  assert.deepEqual(countChips(rows), { attention: 2, broken: 2, check: 1, waiting: 1, ok: 1, all: 5 });
  assert.deepEqual(countChips([]), { attention: 0, broken: 0, check: 0, waiting: 0, ok: 0, all: 0 });
});

test('fixesByMatch looks at the main code and every also, never at an ok row', () => {
  assert.equal(fixesByMatch({ level: 'broken', code: 'noId', text: '' }), true);
  assert.equal(fixesByMatch({ level: 'broken', code: 'noVideo', text: '' }), false);
  assert.equal(
    fixesByMatch({ level: 'broken', code: 'noVideo', text: '', also: [{ level: 'check', code: 'guess', text: '' }] }),
    true
  );
  assert.equal(fixesByMatch({ level: 'ok', code: 'guess', text: '' }), false);
});

test('matchingHref carries the season only when it has both halves', () => {
  assert.equal(matchingHref('FALL', 2026), '/admin/matching?season=FALL&year=2026');
  assert.equal(matchingHref(null, 2026), '/admin/matching');
  assert.equal(matchingHref('FALL', null), '/admin/matching');
});

test('anilistDateToMs reads a partial date as the earliest day it could mean', () => {
  assert.equal(anilistDateToMs({ year: 2026, month: 10, day: 14 }), Date.UTC(2026, 9, 14));
  assert.equal(anilistDateToMs({ year: 2026, month: 10 }), Date.UTC(2026, 9, 1));
  assert.equal(anilistDateToMs({ year: 2026, month: null, day: null }), Date.UTC(2026, 0, 1));
  assert.equal(anilistDateToMs({ year: null }), null);
  assert.equal(anilistDateToMs(null), null);
});
