import { Request, Response, NextFunction } from 'express';
import jwt from 'jsonwebtoken';
import bcrypt from 'bcryptjs';
import type { User } from '@prisma/client';
import prisma from '../db';
import { SALT_ROUNDS } from '../lib/authCodes';

/** Signing and verifying both read this one value; two copies could diverge. */
const JWT_SECRET = process.env.JWT_SECRET || 'dev-secret';

/** Sign a session token. `v` pins it to the current password generation. */
export function signToken(user: { id: number; tokenVersion: number }): string {
  return jwt.sign({ id: user.id, v: user.tokenVersion }, JWT_SECRET, { expiresIn: '7d' });
}

/**
 * Replace an account's password and end every session it has.
 *
 * The `tokenVersion` bump is what makes a reset actually lock out whoever had
 * the old password (see `checkToken`), so every write of a password goes
 * through here rather than remembering it. Returns the updated row, whose
 * version a fresh token must carry.
 */
export async function setPassword(id: number, plain: string): Promise<User> {
  return prisma.user.update({
    where: { id },
    data: { password: await bcrypt.hash(plain, SALT_ROUNDS), tokenVersion: { increment: 1 } },
  });
}

export interface AuthRequest extends Request {
  userId?: number;
  /**
   * The authenticated user's row, loaded by `requireAuth`.
   *
   * `requireAuth` already fetches it to confirm the account still exists, so
   * hanging it here makes `requireAdmin` free - before this, adding a DB-backed
   * admin check would have meant a second query on every admin request.
   */
  user?: User;
}

type TokenCheck =
  | { ok: true; user: User }
  | { ok: false; error: string; code: 'UNAUTHORIZED' | 'INVALID_TOKEN' | 'USER_NOT_FOUND' };

/**
 * Everything that makes a token a live session: signed, carrying an id, for an
 * account that still exists, at the account's current `tokenVersion`.
 *
 * Shared by `requireAuth` and the `?token=` routes in `routes/jellyfin.ts`
 * (`<video>`/`<img>`/`<track>` cannot send a header). Those used to stop at
 * `jwt.verify`, so a deleted account, or a session a password change was meant
 * to end, kept streaming for the token's remaining 7 days.
 */
export async function checkToken(token: string | undefined): Promise<TokenCheck> {
  if (!token) return { ok: false, error: 'No token', code: 'UNAUTHORIZED' };
  let payload: { id: number; v?: number };
  try {
    payload = jwt.verify(token, JWT_SECRET) as { id: number; v?: number };
  } catch {
    return { ok: false, error: 'Invalid token', code: 'INVALID_TOKEN' };
  }

  // A correctly signed token still need not carry an id, and Prisma rejects on
  // `{ id: undefined }` rather than returning null - inside an async middleware
  // with no catch that means Express never answers and the request hangs
  // forever instead of returning 401.
  if (typeof payload?.id !== 'number') {
    return { ok: false, error: 'Invalid token', code: 'INVALID_TOKEN' };
  }

  const user = await prisma.user.findUnique({ where: { id: payload.id } });
  if (!user) return { ok: false, error: 'User not found', code: 'USER_NOT_FOUND' };

  // Password changes bump `tokenVersion`, which is what makes a reset actually
  // end an attacker's session - tokens live 7 days in localStorage and there is
  // no revocation list, so without this a stolen session outlives the password
  // that was changed to stop it.
  //
  // **A token with no `v` claim skips the check** - it is not treated as v0.
  // Every token this server issues carries `v` (see `signToken`), so a stolen
  // session is still invalidated, which is the whole threat here. A claimless
  // token can therefore only come from something signing with JWT_SECRET
  // directly: the scripts in `tools/` that mint `{ id }` admin tokens
  // (test_jellyfin, test_sonarr, test_ui_interactions, test_api_negative,
  // sonarr_dryrun). Rejecting those buys nothing, because anything holding the
  // secret can forge any `v` it likes.
  //
  // Defaulting to 0 instead - the first version of this - looked equivalent and
  // was not: it worked only until the admin's password was changed once, and
  // then locked every one of those scripts out. Found when a mutation-audit run
  // bumped the dev admin to v1 and the whole suite started failing at step 12.
  if (payload.v !== undefined && payload.v !== user.tokenVersion) {
    return { ok: false, error: 'Session expired', code: 'INVALID_TOKEN' };
  }
  return { ok: true, user };
}

/**
 * Middleware to require a valid JWT and ensure the user exists in the database.
 */
export async function requireAuth(req: AuthRequest, res: Response, next: NextFunction) {
  const auth = req.headers.authorization;
  const check = await checkToken(auth?.startsWith('Bearer ') ? auth.slice(7) : undefined);
  if (!check.ok) return res.status(401).json({ error: check.error, code: check.code });
  req.userId = check.user.id;
  req.user = check.user;
  return next();
}

/**
 * The account that becomes admin on a database that has none yet.
 *
 * **This is a bootstrap value, not the policy.** Admin-ness lives on
 * `User.isAdmin`; `ensureDatabaseSchema()` sets it on this id once, when no
 * admin exists at all. It also stays the id the scripts in `tools/` sign
 * tokens for, so demoting that account would break them.
 */
export const ADMIN_USER_ID = parseInt(process.env.ADMIN_USER_ID || '1', 10);

/**
 * Require an admin account. Always used *after* `requireAuth`, which is what
 * loads `req.user` - on its own this would let an anonymous request through.
 *
 * Reads the column rather than comparing against `ADMIN_USER_ID`, so promoting
 * and demoting from `/admin/users` actually takes effect. Any inline copy of
 * this check that still compares ids is wrong in both directions: a promoted
 * admin gets 403, and a demoted one still passes.
 */
export function requireAdmin(req: AuthRequest, res: Response, next: NextFunction) {
  if (!req.user?.isAdmin) {
    return res.status(403).json({ error: 'Admin access required', code: 'ADMIN_REQUIRED' });
  }
  return next();
}
