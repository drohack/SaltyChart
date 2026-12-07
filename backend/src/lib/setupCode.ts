/**
 * The first-run admin claim code.
 *
 * On a database with no admin at all, every boot first promotes the account
 * whose id is `ADMIN_USER_ID` (default 1), if one exists (`ensureDatabaseSchema`
 * in index.ts). Only when there is no such account does it print this code,
 * which `/admin` asks for. Being able to read `docker logs saltychart-backend`
 * proves you own the box, which is the right bar for claiming it.
 *
 * So the code decides the first admin only while that id is unused. On a fresh
 * or empty-restored database, claim it before anyone signs up: whoever takes id
 * 1 first is promoted at the next restart, code or no code.
 *
 * **In memory only, regenerated every boot.** Never written to the database, so
 * it cannot leak from a backup, and a restart invalidates any code someone
 * scrolled past. Break-glass recovery works the same way: with every admin
 * gone, a restart promotes the `ADMIN_USER_ID` account if it still exists, and
 * prints a code only if it does not.
 */

import crypto from 'crypto';

let code: string | null = null;

/**
 * Create the code if there isn't one, and return it.
 *
 * 8 hex characters from `crypto.randomBytes` - not a 6-digit code, because this
 * one has no attempt cap behind it and no rate limit worth the name; it is
 * guarded by being unguessable rather than by being short-lived.
 */
export function ensureSetupCode(): string {
  if (!code) code = crypto.randomBytes(4).toString('hex');
  return code;
}

/** Called once an admin exists, so a stale code cannot be replayed. */
export function clearSetupCode(): void {
  code = null;
}

/**
 * Constant-time comparison against the live code.
 *
 * `timingSafeEqual` throws on a length mismatch, so the lengths are checked
 * first - and returning early on that is fine, since the length is not secret.
 * `unknown` because the input is a request body field: `Buffer.from` throws on a
 * number, which would turn a malformed claim into a 500.
 */
export function verifySetupCode(input: unknown): boolean {
  if (!code || typeof input !== 'string' || !input) return false;
  const a = Buffer.from(input);
  const b = Buffer.from(code);
  if (a.length !== b.length) return false;
  return crypto.timingSafeEqual(a, b);
}
