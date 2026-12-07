import { test } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import { getFilmIndex, __setFilmIndexForTest } from './jellyfinFilmIndex';
import { jellyfinApi } from './jellyfinApi';

const api = {} as any;

test('concurrent cold callers share ONE film fetch', async () => {
  // The guard's whole job. Its first shape checked the in-flight promise, then
  // awaited the persisted-copy read, then assigned it - so two callers racing
  // through the cold path (the availability batch runs a concurrency-5 pool)
  // both passed the check and each started its own ~6,600-item Jellyfin scan.
  let fetches = 0;
  __setFilmIndexForTest({
    fetch: async () => {
      fetches++;
      await new Promise((r) => setTimeout(r, 30));
      return { '1': { itemId: 'a', title: 'A' } };
    },
    load: async () => null,
    save: async () => {},
  });
  const [x, y] = await Promise.all([getFilmIndex(api), getFilmIndex(api)]);
  assert.equal(
    fetches, 1,
    'two concurrent cold lookups must share one in-flight fetch - each starting ' +
    'its own full film scan is the stampede the guard exists to stop'
  );
  assert.deepEqual(x, y);
});

test('a persisted copy answers immediately while the refresh runs behind', async () => {
  let resolveFetch!: (v: Record<string, { itemId: string; title: string }>) => void;
  __setFilmIndexForTest({
    fetch: () => new Promise((r) => { resolveFetch = r; }),
    load: async () => JSON.stringify({ '2': { itemId: 'b', title: 'B' } }),
    save: async () => {},
  });
  const first = await getFilmIndex(api);
  assert.equal(first['2']?.itemId, 'b',
    'the stale persisted copy must answer without waiting on the refresh - ' +
    'a viewer sat on this await once, for the whole fetch');
  resolveFetch({ '3': { itemId: 'c', title: 'C' } });
});

test('a failed refresh degrades to an empty index, never a throw', async () => {
  __setFilmIndexForTest({
    fetch: async () => { throw new Error('jellyfin down'); },
    load: async () => null,
    save: async () => {},
  });
  const out = await getFilmIndex(api);
  assert.deepEqual(out, {}, 'no copy at all just means films report as not held');
});

test('a saved copy younger than the TTL answers without asking Jellyfin', async () => {
  // Every restart used to re-list the whole film library (~6,600 items, a
  // 120 s timeout) because the saved copy carried no age. Dev reloads, deploys
  // and the mutation audit's two restarts per row all paid it.
  let fetches = 0;
  const saved = (ageMs: number) => async () =>
    JSON.stringify({ at: Date.now() - ageMs, byTmdb: { '4': { itemId: 'd', title: 'D' } } });
  const fetch = async () => { fetches++; return { '5': { itemId: 'e', title: 'E' } }; };

  __setFilmIndexForTest({ fetch, load: saved(60 * 60 * 1000), save: async () => {} });
  assert.equal((await getFilmIndex(api))['4']?.itemId, 'd');
  assert.equal(fetches, 0, 'a film index saved an hour ago was refetched on restart');

  __setFilmIndexForTest({ fetch, load: saved(7 * 60 * 60 * 1000), save: async () => {} });
  assert.equal((await getFilmIndex(api))['4']?.itemId, 'd', 'an expired copy still answers first');
  await new Promise((r) => setImmediate(r));
  assert.equal(fetches, 1, 'a film index saved seven hours ago was not refreshed');

  fetches = 0;
  __setFilmIndexForTest({
    fetch, load: async () => JSON.stringify({ '6': { itemId: 'f', title: 'F' } }), save: async () => {},
  });
  assert.equal((await getFilmIndex(api))['6']?.itemId, 'f', 'a copy saved before it carried a time still answers');
  await new Promise((r) => setImmediate(r));
  assert.equal(fetches, 1, 'a copy with no saved time was treated as fresh');
});

test('the film list is asked for as the playback account', async () => {
  // Listed without a user, Jellyfin returned ten films as their collection
  // folders (BoxSet) instead of the films, so those films were never in the
  // index (measured 2026-12-06: 6,821 vs 6,831 with a TMDB id). The series
  // listing had the same gap and hid 17 shows.
  // The real fetch, over HTTP to a stand-in server: a fake fetch would prove
  // the user reaches the fetcher, not that the request carries it.
  const asked: URL[] = [];
  const server = http.createServer((req, res) => {
    asked.push(new URL(req.url ?? '/', 'http://x'));
    res.setHeader('Content-Type', 'application/json');
    res.end(JSON.stringify({
      Items: [{ Id: 'film1', Name: 'A Film', ProductionYear: 2026, ProviderIds: { Tmdb: '77' } }],
      TotalRecordCount: 1,
    }));
  });
  await new Promise<void>((r) => server.listen(0, '127.0.0.1', r));
  try {
    const { port } = server.address() as AddressInfo;
    const realApi = await jellyfinApi({ url: `http://127.0.0.1:${port}`, apiKey: 'test-key' });
    __setFilmIndexForTest({ load: async () => null, save: async () => {} });
    const index = await getFilmIndex(realApi, 'playback-user');
    const userIds = asked.map((u) => u.searchParams.get('userId') ?? u.searchParams.get('UserId'));
    assert.deepEqual(userIds, ['playback-user'], 'the film list was fetched without the playback account');
    assert.equal(index['77']?.itemId, 'film1', 'the answer to that request did not reach the index');
  } finally {
    server.close();
  }
});
