// Run: npm run test:unit
//
// Every list and pane names a show through these two functions - Home's grid,
// My List and pop-up, Randomize's wheel, lists and pane, the expanded ranking
// and Compare - so the title-language option means the same thing everywhere.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { displayTitle, titleIn } from '../src/lib/titles.ts';

const full = { english: 'Frieren', romaji: 'Sousou no Frieren', native: 'native-frieren' };

test('titleIn picks the chosen language', () => {
  assert.equal(titleIn(full, 'ENGLISH'), 'Frieren');
  assert.equal(titleIn(full, 'ROMAJI'), 'Sousou no Frieren');
  assert.equal(titleIn(full, 'NATIVE'), 'native-frieren');
});

test('a missing title falls back to English, then romaji, then native', () => {
  assert.equal(titleIn({ romaji: 'R', native: 'N' }, 'ENGLISH'), 'R');
  assert.equal(titleIn({ native: 'N' }, 'ENGLISH'), 'N');
  assert.equal(titleIn({ english: 'E', native: 'N' }, 'ROMAJI'), 'E');
  assert.equal(titleIn({ english: 'E', romaji: 'R' }, 'NATIVE'), 'E');
  assert.equal(titleIn({ romaji: 'R' }, 'NATIVE'), 'R');
});

test('an empty title counts as missing', () => {
  assert.equal(titleIn({ english: '', romaji: 'R' }, 'ENGLISH'), 'R');
});

test('no titles at all is an empty string, not a crash', () => {
  assert.equal(titleIn(undefined, 'ENGLISH'), '');
  assert.equal(titleIn(null, 'ROMAJI'), '');
  assert.equal(titleIn({}, 'NATIVE'), '');
});

test('displayTitle prefers the viewer\'s own name for the show', () => {
  assert.equal(displayTitle({ customName: 'Elf lady', title: full }, 'ENGLISH'), 'Elf lady');
  assert.equal(displayTitle({ customName: '', title: full }, 'ROMAJI'), 'Sousou no Frieren');
  assert.equal(displayTitle({ customName: null, title: full }, 'ENGLISH'), 'Frieren');
  assert.equal(displayTitle(undefined, 'ENGLISH'), '');
});
