// Run: npm run test:unit
//
// postJson sends the account and reset forms' POSTs. What it must get right is
// which failures reach the form as the server's own words: a 5xx such as
// "Email is not set up on this server" is an answer to show, not "couldn't
// reach the server", and none of these requests may be sent twice - one sends
// mail, another spends a one-time code. Served by a real local HTTP server.
import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import { apiFetch, postJson, ApiError } from '../src/lib/remote.ts';

const hits: Record<string, number> = {};
let seen: { auth?: string; body?: string } = {};
let server: http.Server;
let base = '';

before(async () => {
  server = http.createServer((req, res) => {
    const path = req.url ?? '';
    hits[path] = (hits[path] ?? 0) + 1;
    let body = '';
    req.on('data', (c) => (body += c));
    req.on('end', () => {
      seen = { auth: req.headers.authorization, body };
      const json = (status: number, value: unknown) => {
        res.writeHead(status, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify(value));
      };
      if (path === '/ok') json(200, { hint: 'a***@b.c' });
      else if (path === '/refused') json(400, { error: 'That code is not correct.', code: 'INVALID_CODE' });
      else if (path === '/mail-down') json(503, { error: 'Email is not set up on this server.', code: 'SMTP_NOT_CONFIGURED' });
      else if (path === '/proxy-page') {
        res.writeHead(502, { 'Content-Type': 'text/html' });
        res.end('<html>Bad Gateway</html>');
      } else json(404, {});
    });
  });
  await new Promise<void>((r) => server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
});

after(() => server.close());

test('a success hands back the parsed body and sends the JSON and token', async () => {
  const r = await postJson(`${base}/ok`, { code: '123456' }, { token: 'tok' });
  assert.deepEqual(r, { ok: true, status: 200, data: { hint: 'a***@b.c' } });
  assert.equal(seen.auth, 'Bearer tok');
  assert.equal(seen.body, '{"code":"123456"}');
});

test('no token means no Authorization header at all', async () => {
  await postJson(`${base}/ok`, {});
  assert.equal(seen.auth, undefined);
});

test('a 4xx refusal is an answer carrying its message and code', async () => {
  const r = await postJson(`${base}/refused`, {});
  assert.equal(r.ok, false);
  assert.equal(r.status, 400);
  assert.equal(r.data.code, 'INVALID_CODE');
});

test('a 5xx is an answer too, sent once, with the server message intact', async () => {
  const r = await postJson(`${base}/mail-down`, {});
  assert.equal(r.ok, false);
  assert.equal(r.status, 503);
  assert.equal(r.data.error, 'Email is not set up on this server.');
  assert.equal(hits['/mail-down'], 1, 'a 5xx was retried - this POST may send mail');
});

test('a body that is not JSON gives data null, not a throw', async () => {
  const r = await postJson(`${base}/proxy-page`, {});
  assert.equal(r.status, 502);
  assert.equal(r.data, null);
});

test('without the option apiFetch still throws on a 5xx', async () => {
  await assert.rejects(
    apiFetch(`${base}/mail-down`, {}, { retries: 0 }),
    (e: unknown) => e instanceof ApiError && e.kind === 'http' && e.status === 503
  );
});

test('no answer at all throws an unreachable ApiError', async () => {
  const dead = http.createServer();
  await new Promise<void>((r) => dead.listen(0, '127.0.0.1', r));
  const port = (dead.address() as AddressInfo).port;
  await new Promise<void>((r) => dead.close(() => r()));
  await assert.rejects(
    postJson(`http://127.0.0.1:${port}/ok`, {}),
    (e: unknown) => e instanceof ApiError && e.unreachable
  );
});
