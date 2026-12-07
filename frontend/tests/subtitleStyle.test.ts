// Run: npm run test:unit
//
// The trailer overlay and the subtitle settings preview both paint a cue from
// these, so a wrong answer here is wrong in both places at once.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { hexToRgb, textBorderStyle } from '../src/lib/subtitleStyle.ts';

test('hexToRgb splits #rrggbb into decimal channels', () => {
  assert.equal(hexToRgb('#000000'), '0, 0, 0');
  assert.equal(hexToRgb('#ffffff'), '255, 255, 255');
  assert.equal(hexToRgb('#1a2B3c'), '26, 43, 60');
});

test('every textBorder option the settings panel offers has a shadow, except none', () => {
  for (const b of ['light', 'medium', 'heavy', 'drop-shadow', 'glow']) {
    assert.match(textBorderStyle(b), /^text-shadow: .+;$/, b);
  }
  assert.equal(textBorderStyle('none'), '');
});

test('an unknown textBorder paints no shadow rather than a broken declaration', () => {
  assert.equal(textBorderStyle('sparkles'), '');
});
