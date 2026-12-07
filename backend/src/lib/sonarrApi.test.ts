import { test } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import { snapshotView, snapshotSeries, testSonarr, type SnapshotStatus } from './sonarrApi';

const base: SnapshotStatus = { at: '2026-10-10T00:00:00Z', ok: true, seriesCount: 2 };

test('snapshotView: only an ok snapshot that recorded a held set counts as observed', () => {
  // Without a held set every series in the library looks like a new candidate,
  // so "could not ask" must never read as "Sonarr holds nothing".
  assert.equal(snapshotView(null).observed, false, 'no snapshot at all is not an observation');
  assert.equal(snapshotView({ ...base, ok: false, heldIds: [1] }).observed, false, 'a failed snapshot is not an observation');
  assert.equal(snapshotView(base).observed, false, 'an ok snapshot with no held set is not an observation');
  const v = snapshotView({ ...base, heldIds: [1, 2], excludedIds: [3], taggedIds: [2] });
  assert.equal(v.observed, true, 'an ok snapshot with a held set is an observation');
  assert.deepEqual([...v.held], [1, 2]);
  assert.deepEqual([...v.excluded], [3]);
  assert.deepEqual([...v.tagged], [2]);
});

test('snapshotSeries: ours first, then the season-held series, missing lists read as empty', () => {
  const s = (sonarrId: number) => ({
    sonarrId, tvdbId: sonarrId * 10, title: `S${sonarrId}`, titleSlug: null, qualityProfileId: null, episodeFileCount: 0,
  });
  assert.deepEqual(snapshotSeries(null), []);
  assert.deepEqual(
    snapshotSeries({ ...base, ours: [s(1)], seasonHeld: [s(2)] }).map((x) => x.sonarrId),
    [1, 2],
    'the library check must cover the season-held series as well as ours'
  );
  assert.deepEqual(snapshotSeries({ ...base, seasonHeld: [s(2)] }).map((x) => x.sonarrId), [2]);
});

test('testSonarr reports the HTTP status of a refusal', async () => {
  // The status probe records its result once, itself; without the status a
  // refused key reads as a bare "did not answer".
  const server = http.createServer((_req, res) => {
    res.writeHead(401, { 'Content-Type': 'application/json' });
    res.end('{"message":"Unauthorized"}');
  });
  await new Promise<void>((r) => server.listen(0, '127.0.0.1', r));
  try {
    const { port } = server.address() as AddressInfo;
    const res = await testSonarr({ url: `http://127.0.0.1:${port}`, apiKey: 'wrong' }, { record: false });
    assert.equal(res.ok, false);
    assert.equal(res.status, 401, 'a refused Sonarr key came back without its 401');
  } finally {
    server.close();
  }
});
