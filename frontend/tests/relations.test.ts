// Run: npm run test:unit
//
// Home's relation badges and its "Hide sequels" toggle. The edges are a real
// AniList answer (Qualidea Code, SUMMER 2016, from SeasonCache): spin-offs are
// its only family links, and AniList spells them `SPIN_OFF`.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { relationTags, isSequel, TAG_LABELS } from '../src/lib/relations.ts';

const qualideaCode = {
  id: 21557,
  isAdult: false,
  relations: {
    edges: [
      { relationType: 'ADAPTATION', node: { id: 97522 } },
      { relationType: 'ADAPTATION', node: { id: 124514 } },
      { relationType: 'SPIN_OFF', node: { id: 97941 } },
      { relationType: 'SPIN_OFF', node: { id: 93466 } },
      { relationType: 'SPIN_OFF', node: { id: 96149 } },
      { relationType: 'SPIN_OFF', node: { id: 95446 } },
      { relationType: 'OTHER', node: { id: 118566 } },
    ],
  },
};

test('a spin-off gets its badge and is hidden by Hide sequels', () => {
  assert.deepEqual(relationTags(qualideaCode.relations), ['SPIN_OFF'],
    'AniList sends SPIN_OFF and the grid did not recognise it');
  assert.equal(TAG_LABELS.SPIN_OFF, 'Spin-off');
  assert.equal(isSequel(qualideaCode), true, 'Hide sequels kept a show whose family links are spin-offs');
});

test('adaptations and other links are not family', () => {
  const adaptationOnly = { relations: { edges: qualideaCode.relations.edges.filter((e) => e.relationType !== 'SPIN_OFF') } };
  assert.deepEqual(relationTags(adaptationOnly.relations), []);
  assert.equal(isSequel(adaptationOnly), false, 'an adaptation link made a show read as a sequel');
  assert.equal(isSequel({ relations: null }), false);
});

test('each family kind is tagged once, in the order the edges list them', () => {
  const rel = { edges: [{ relationType: 'SEQUEL' }, { relationType: 'PREQUEL' }, { relationType: 'SEQUEL' }, null] };
  assert.deepEqual(relationTags(rel), ['SEQUEL', 'PREQUEL']);
});
