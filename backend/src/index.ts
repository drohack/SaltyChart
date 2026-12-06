import dotenv from 'dotenv';
import { safeErrorText } from './lib/safeError';
// Load env variables FIRST so later imports (Prisma client) see final value.
// backend/.env provides DATABASE_URL for local dev; Docker injects it via env.
dotenv.config();

if (!process.env.DATABASE_URL) {
  console.error('[FATAL] DATABASE_URL is not set.');
  // Copy .env.example. Prisma resolves this against the schema's directory, so
  // it means backend/prisma/prisma/data.db - spelling that path here would nest
  // one level deeper still.
  console.error('[FATAL] Create backend/.env containing: DATABASE_URL=file:./prisma/data.db');
  process.exit(1);
}

// In production, refuse to boot on a missing or insecure default JWT_SECRET -
// otherwise tokens would be signed with the publicly-known 'dev-secret' and
// anyone could forge an admin token. Dev keeps the fallback for convenience.
if (
  process.env.NODE_ENV === 'production' &&
  (!process.env.JWT_SECRET || process.env.JWT_SECRET === 'dev-secret')
) {
  console.error('[FATAL] JWT_SECRET is unset or the insecure dev default in production.');
  console.error('[FATAL] Set a strong, secret JWT_SECRET in the environment before starting.');
  process.exit(1);
}

// Backstop: a single rejected promise or thrown async error (e.g. a bad request
// body reaching Prisma) must not hard-kill the whole process for every user.
// Logged through `safeErrorText`: whatever lands here was not caught by code
// that knew what it called, and an escaped axios error prints its request
// headers - the Jellyfin or Sonarr key - when logged as an object.
process.on('unhandledRejection', (reason) => {
  console.error('[unhandledRejection]', safeErrorText(reason));
});
process.on('uncaughtException', (err) => {
  console.error('[uncaughtException]', safeErrorText(err));
});

// ---------------------------------------------------------------------------
// Networking tweaks
// ---------------------------------------------------------------------------
// In certain production environments (e.g. Docker on hosts with broken or
// fire-walled IPv6 connectivity) Node may resolve an IPv6 address for a remote
// service, attempt to connect, then fall back to IPv4 after several seconds.
// This manifests as a ~6-7 s delay on the first outgoing HTTP request even
// though the target service (AniList API in our case) is fast and reachable.
//
// To avoid the stall we instruct Node’s DNS resolver to prefer IPv4 addresses
// while still returning IPv6 when no v4 is available.  The same behaviour can
// be achieved via the environment variable:
//   NODE_OPTIONS=--dns-result-order=ipv4first
// Adding it programmatically here keeps the container self-contained and
// requires no additional deployment changes.
//
// Reference: https://nodejs.org/api/dns.html#dnspromisessetdefaultresultorderorder
import dns from 'node:dns';

try {
  // Supported since Node 18.  Guarded so local older runtimes don’t crash.
  // eslint-disable-next-line @typescript-eslint/ban-ts-comment
  // @ts-ignore - `setDefaultResultOrder` is available at runtime.
  if (typeof dns.setDefaultResultOrder === 'function') {
    dns.setDefaultResultOrder('ipv4first');
  }
} catch {
  /* noop */
}

import express from 'express';
// Before any router exists: rejected async handlers reach the error handler.
import './lib/asyncErrors';
import cors from 'cors';
import compression from 'compression';
import helmet from 'helmet';
import rateLimit from 'express-rate-limit';

import animeRouter from './routes/anime';
import authRouter from './routes/auth';
import listRouter from './routes/list';
import publicListRouter from './routes/publicList';
import usersRouter from './routes/users';
import adminUsersRouter from './routes/adminUsers';
import optionsRouter from './routes/options';
import translateRouter, { startBatch, batchStatus, recycleTranslateDaemon, checkLocalRunSilence, recordBatchStarted, readBatchStartedAt } from './routes/translate';
import statusRouter from './routes/status';
import { runDueProbes } from './lib/upstreamProbes';
import jellyfinRouter from './routes/jellyfin';
import sonarrRouter, { runSonarrSnapshot, runScheduledPushIfDue } from './routes/sonarr';
import { requestLibraryCheck } from './routes/jellyfin';
import { ensureAnilistTvdbMap } from './lib/anilistTvdbMap';
import { scheduledJobsAllowed, alreadyRanToday } from './lib/scheduling';
import {
  getNextSeasonInfo,
  BATCH_DAY_OF_WEEK,
  BATCH_SCHEDULER_HOUR_START,
  BATCH_SCHEDULER_HOUR_END,
} from './lib/batchSchedule';
import { loadIdentityOverrides } from './lib/seriesIdentity';
import { runScheduledYtDlpUpdate } from './lib/ytdlpUpdate';
import { ADMIN_USER_ID } from './middleware/auth';
import { ensureSetupCode } from './lib/setupCode';
import { getJellyfinConfig, triggerSweep } from './routes/jellyfin';
import { getFilmIndex } from './lib/jellyfinFilmIndex';
import { jellyfinApi } from './lib/jellyfinApi';
import prisma from './db';

const PORT = process.env.PORT ? Number(process.env.PORT) : 3000;

const app = express();

// How many proxy hops sit in front of us, so `req.ip` is the real client and
// every rate limiter counts per visitor.
//
// **This number tracks the deployment.** The chain is
// `internet -> Nginx Proxy Manager -> the frontend nginx container -> here`,
// hence 2: trust both and take the leftmost X-Forwarded-For entry. Adding
// Cloudflare in front, or removing the frontend nginx, changes it.
//
// It was `'loopback'`, which was wrong and silently so: the frontend nginx is a
// separate container on the salty-net bridge, so our peer is 172.x.x.x and
// never 127.0.0.1. Express therefore ignored the X-Forwarded-For header nginx
// sets, and `req.ip` was the nginx container's address for every request from
// every visitor on earth - making generalLimiter, authLimiter and
// publicListLimiter single GLOBAL buckets. Any stranger could lock everyone out
// of login with 20 requests a minute, and a per-IP brute-force guard on reset
// codes would really have been a global one anybody could exhaust.
//
// Trusting hops is only safe because the backend is `expose`d, not published:
// nothing outside the Docker network can reach :3000 to forge the header.
app.set('trust proxy', 2);

app.use(cors());
app.use(helmet());

// ----------------------------------------------------------------------------
// Rate limiting
// ----------------------------------------------------------------------------

// General limiter: 120 requests per minute per IP. Disabled in dev so the
// parallel pre-deploy test suite doesn't trip it. Defined before the translate
// mount below so those routes are covered too.
const _isDev = process.env.NODE_ENV === 'development' || !process.env.NODE_ENV;
const generalLimiter = rateLimit({
  windowMs: 60_000,
  max: 120,
  message: { error: 'Too many requests, please slow down.', code: 'RATE_LIMITED' },
  standardHeaders: true,
  legacyHeaders: false,
  skip: () => _isDev,
});

// Register SSE translate route BEFORE compression middleware.
// compression() wraps response streams and buffers them internally,
// which prevents SSE from streaming in real-time to the browser. The rate
// limiter doesn't buffer responses, so it's safe (and necessary) here - the
// unthrottled /check-batch loop otherwise lets a client fan out YouTube hits.
app.use('/api/translate', generalLimiter, translateRouter);

// The Jellyfin router is also registered BEFORE compression(): its /stream/*
// proxy pipes HLS segments, which compression() would buffer. It carries its
// own limiters (120/min JSON endpoints, 600/min stream) and JSON parser
// because the global ones below don't apply to this early mount.
app.use('/api/jellyfin', jellyfinRouter);

app.use(compression());

app.use(generalLimiter);
app.use(express.json());

// -----------------------------------------------------------------------------
// Runtime schema bootstrap - all environments. Production does NOT run
// `prisma migrate`; this raw-SQL path creates tables, adds missing columns,
// builds indexes and drops retired tables idempotently on every startup.
// -----------------------------------------------------------------------------
async function ensureDatabaseSchema() {
  // Re-use the singleton Prisma instance so we keep a single connection pool
  // across the entire application.
  try {
    // Increase SQLite in-memory page cache (~8 MB) to reduce disk I/O on slow
    // volumes.  Negative value expresses size in kibibytes.
    try {
      await prisma.$queryRawUnsafe('PRAGMA cache_size = -8000;'); // 8 MiB (returns new size)
    } catch (e) {
      console.warn('[DB] Failed to set PRAGMA cache_size', e);
    }

    // Switch to WAL journal for concurrent reads while a write is in progress
    // and relax fsync guarantees from FULL (default) to NORMAL.  On typical
    // home-server HDDs this cuts small write transactions from >3 s down to
    // a few milliseconds without risking corruption in practice.
    try {
      // Some PRAGMA statements (e.g., journal_mode) *return* the resulting mode
      // which makes Prisma complain when called via `$executeRaw*`.  We switch
      // to `$queryRawUnsafe` and simply ignore the returned rows so the call
      // works both locally and in production.
      await prisma.$queryRawUnsafe("PRAGMA journal_mode = WAL;");
      await prisma.$queryRawUnsafe("PRAGMA synchronous = NORMAL;");
    } catch (e) {
      console.warn('[DB] Failed to tune SQLite performance', e);
    }
    // -------------------------- User table ---------------------------
    const userRows: Array<{ name: string }> =
      await prisma.$queryRaw`SELECT name FROM sqlite_master WHERE type='table' AND name='User' LIMIT 1;`;
    if (userRows.length === 0) {
      console.log('[DB] Creating User table');
      await prisma.$executeRawUnsafe(`
        CREATE TABLE IF NOT EXISTS "User" (
          "id"        INTEGER PRIMARY KEY AUTOINCREMENT,
          "username"  TEXT    NOT NULL UNIQUE,
          "password"  TEXT    NOT NULL,
          "createdAt" DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
      `);
      console.log('[DB] User table created');
    }

    // ---- Account security columns -----------------------------------------
    // Additive only. `AuthCode` below deliberately carries no foreign key:
    // SQLite cannot add one to an existing table without rebuilding it, and a
    // user delete clears these rows explicitly instead.
    const userColumns: Array<{ name: string }> = await prisma.$queryRaw`PRAGMA table_info('User');`;
    const addUserColumn = async (name: string, ddl: string) => {
      if (userColumns.some((c) => c.name === name)) return;
      console.log(`[DB] Adding User.${name} column`);
      await prisma.$executeRawUnsafe(`ALTER TABLE "User" ADD COLUMN ${ddl}`);
    };
    await addUserColumn('email', `"email" TEXT`);
    await addUserColumn('emailVerifiedAt', `"emailVerifiedAt" DATETIME`);
    await addUserColumn('isAdmin', `"isAdmin" BOOLEAN NOT NULL DEFAULT 0`);
    await addUserColumn('sonarrTrusted', `"sonarrTrusted" BOOLEAN NOT NULL DEFAULT 0`);
    await addUserColumn('tokenVersion', `"tokenVersion" INTEGER NOT NULL DEFAULT 0`);

    await prisma.$executeRawUnsafe(`
      CREATE TABLE IF NOT EXISTS "AuthCode" (
        "id"         INTEGER PRIMARY KEY AUTOINCREMENT,
        "userId"     INTEGER  NOT NULL,
        "purpose"    TEXT     NOT NULL,
        "codeHash"   TEXT     NOT NULL,
        "sentTo"     TEXT,
        "expiresAt"  DATETIME NOT NULL,
        "attempts"   INTEGER  NOT NULL DEFAULT 0,
        "consumedAt" DATETIME,
        "createdAt"  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
      );
    `);
    await prisma.$executeRawUnsafe(
      `CREATE INDEX IF NOT EXISTS "AuthCode_userId_purpose_idx" ON "AuthCode" ("userId", "purpose")`
    );
    // For databases that already have the table from before `sentTo` existed.
    const codeColumns: Array<{ name: string }> =
      await prisma.$queryRaw`PRAGMA table_info('AuthCode');`;
    if (!codeColumns.some((c) => c.name === 'sentTo')) {
      console.log('[DB] Adding AuthCode.sentTo column');
      await prisma.$executeRawUnsafe(`ALTER TABLE "AuthCode" ADD COLUMN "sentTo" TEXT`);
    }

    // Bootstrap admin-ness onto the column.
    //
    // Guarded on "no admin exists at all", so it runs once on an existing
    // database and never again. That guard is the whole point: without it,
    // every restart would silently re-promote ADMIN_USER_ID, and demoting that
    // account from /admin/users would undo itself on the next deploy.
    const adminRows: Array<{ n: number | bigint }> =
      await prisma.$queryRaw`SELECT COUNT(*) AS n FROM "User" WHERE "isAdmin" = 1;`;
    if (Number(adminRows[0]?.n ?? 0) === 0) {
      const promoted = await prisma.$executeRawUnsafe(
        `UPDATE "User" SET "isAdmin" = 1 WHERE "id" = ${ADMIN_USER_ID}`
      );
      if (promoted > 0) {
        console.log(`[DB] Bootstrapped admin onto user id ${ADMIN_USER_ID}`);
      } else {
        // Nobody to promote - a genuinely fresh database. Print a claim code so
        // the first admin is whoever can read this log, rather than whoever
        // signs up first. On a public domain that difference is the whole
        // point; see lib/setupCode.ts.
        console.log(
          `[SETUP] No admin account exists yet. Open /admin, sign in, and enter ` +
            `this code to claim admin: ${ensureSetupCode()}`
        );
        console.log('[SETUP] The code changes every restart and is never stored.');
      }
    }

    const rows: Array<{ name: string }> = await prisma.$queryRaw`SELECT name FROM sqlite_master WHERE type='table' AND name='WatchList' LIMIT 1;`;
    const tableMissing = rows.length === 0;

    if (tableMissing) {
      console.log('[DB] Creating WatchList table');

      await prisma.$executeRawUnsafe(`
        CREATE TABLE IF NOT EXISTS "WatchList" (
          "id"        INTEGER PRIMARY KEY AUTOINCREMENT,
          "userId"    INTEGER NOT NULL,
          "season"    TEXT    NOT NULL,
          "year"      INTEGER NOT NULL,
          "mediaId"   INTEGER NOT NULL,
          "order"     INTEGER NOT NULL,
          "customName" TEXT,
          "watched"    BOOLEAN NOT NULL DEFAULT 0,
          "hidden"     BOOLEAN NOT NULL DEFAULT 0,
          "watchedAt" DATETIME,
          "createdAt" DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
          FOREIGN KEY ("userId") REFERENCES "User"("id") ON DELETE RESTRICT ON UPDATE CASCADE
        );
      `);

      await prisma.$executeRawUnsafe(`
        CREATE UNIQUE INDEX IF NOT EXISTS "WatchList_userId_season_year_mediaId" 
        ON "WatchList" ("userId", "season", "year", "mediaId");
      `);

      console.log('[DB] WatchList table created');
    }
    // SeasonCache is created in its own standalone block below so fresh
    // and existing DBs take the same path.

    // ----------------------- SeasonCache table -----------------------
    const cacheRows: Array<{ name: string }> =
      await prisma.$queryRaw`SELECT name FROM sqlite_master WHERE type='table' AND name='SeasonCache' LIMIT 1;`;
    if (cacheRows.length === 0) {
      console.log('[DB] Creating SeasonCache table');
      await prisma.$executeRawUnsafe(`
        CREATE TABLE IF NOT EXISTS "SeasonCache" (
          "season"    TEXT    NOT NULL,
          "year"      INTEGER NOT NULL,
          "format"    TEXT,
          "data"      TEXT    NOT NULL,
          "updatedAt" DATETIME NOT NULL,
          PRIMARY KEY ("season", "year", "format")
        );
      `);
    }

    // Column migrations (run regardless of table creation)
    const columns: Array<{ name: string }> = await prisma.$queryRaw`PRAGMA table_info('WatchList');`;
    const hasCustom = columns.some((c) => c.name === 'customName');
    if (!hasCustom) {
      console.log('[DB] Adding customName column');
      await prisma.$executeRawUnsafe(`ALTER TABLE "WatchList" ADD COLUMN "customName" TEXT`);
    }

    const hasWatched = columns.some((c) => c.name === 'watched');
    if (!hasWatched) {
      console.log('[DB] Adding watched column');
      await prisma.$executeRawUnsafe(`ALTER TABLE "WatchList" ADD COLUMN "watched" BOOLEAN NOT NULL DEFAULT 0`);
    }

    const hasWatchedAt = columns.some((c) => c.name === 'watchedAt');
    if (!hasWatchedAt) {
      console.log('[DB] Adding watchedAt column');
      await prisma.$executeRawUnsafe(`ALTER TABLE "WatchList" ADD COLUMN "watchedAt" DATETIME`);
    }

    const hasWatchedRank = columns.some((c) => c.name === 'watchedRank');
    if (!hasWatchedRank) {
      console.log('[DB] Adding watchedRank column');
      await prisma.$executeRawUnsafe(`ALTER TABLE "WatchList" ADD COLUMN "watchedRank" INTEGER`);

      // Seed existing watched rows so oldest watched gets rank 0,1,... per season/year
      await prisma.$executeRawUnsafe(`
        WITH ranked AS (
          SELECT id,
                 ROW_NUMBER() OVER (PARTITION BY userId, season, year ORDER BY watchedAt) - 1 AS rnk
          FROM   WatchList
          WHERE  watched = 1 AND watchedAt IS NOT NULL
        )
        UPDATE WatchList SET watchedRank = (SELECT rnk FROM ranked WHERE ranked.id = WatchList.id)
        WHERE id IN (SELECT id FROM ranked);
      `);
    }

    const hasHidden = columns.some((c) => c.name === 'hidden');
    if (!hasHidden) {
      console.log('[DB] Adding hidden column');
      await prisma.$executeRawUnsafe(`ALTER TABLE "WatchList" ADD COLUMN "hidden" BOOLEAN NOT NULL DEFAULT 0`);
    }
    // -------------------------- Settings table ---------------------------
    const settingsRows: Array<{ name: string }> =
      await prisma.$queryRaw`SELECT name FROM sqlite_master WHERE type='table' AND name='Settings' LIMIT 1;`;
    if (settingsRows.length === 0) {
      console.log('[DB] Creating Settings table');
      await prisma.$executeRawUnsafe(`
        CREATE TABLE IF NOT EXISTS "Settings" (
          "userId" INTEGER NOT NULL PRIMARY KEY,
          "theme" TEXT NOT NULL DEFAULT 'SYSTEM',
          "titleLanguage" TEXT NOT NULL DEFAULT 'ENGLISH',
          "videoAutoplay" BOOLEAN NOT NULL DEFAULT 1,
          "hideFromCompare" BOOLEAN NOT NULL DEFAULT 0,
          "nicknameUserSel" TEXT,
          "addWatchedTo" TEXT NOT NULL DEFAULT 'BOTTOM',
          "addToListAt" TEXT NOT NULL DEFAULT 'BOTTOM',
          "subtitlePrefs" TEXT,
          FOREIGN KEY("userId") REFERENCES "User"("id") ON DELETE CASCADE
        );
      `);
    }

    // Column migration for Settings: nicknameUserSel
    if (settingsRows.length > 0) {
      const settingCols: Array<{ name: string }> = await prisma.$queryRaw`PRAGMA table_info('Settings');`;
      const hasNickSel = settingCols.some((c) => c.name === 'nicknameUserSel');
      if (!hasNickSel) {
        console.log('[DB] Adding nicknameUserSel column');
      await prisma.$executeRawUnsafe(`ALTER TABLE "Settings" ADD COLUMN "nicknameUserSel" TEXT`);
      }

      // Column migration for Settings: addWatchedTo
      const hasAddWatchedTo = settingCols.some((c) => c.name === 'addWatchedTo');
      if (!hasAddWatchedTo) {
        console.log('[DB] Adding addWatchedTo column');
        await prisma.$executeRawUnsafe(`ALTER TABLE "Settings" ADD COLUMN "addWatchedTo" TEXT NOT NULL DEFAULT 'BOTTOM'`);
      }

      // Column migration for Settings: addToListAt
      const hasAddToListAt = settingCols.some((c) => c.name === 'addToListAt');
      if (!hasAddToListAt) {
        console.log('[DB] Adding addToListAt column');
        await prisma.$executeRawUnsafe(`ALTER TABLE "Settings" ADD COLUMN "addToListAt" TEXT NOT NULL DEFAULT 'BOTTOM'`);
      }

      // Column migration for Settings: subtitlePrefs
      const hasSubtitlePrefs = settingCols.some((c) => c.name === 'subtitlePrefs');
      if (!hasSubtitlePrefs) {
        console.log('[DB] Adding subtitlePrefs column');
        await prisma.$executeRawUnsafe(`ALTER TABLE "Settings" ADD COLUMN "subtitlePrefs" TEXT`);
      }
    }

    // ----------------------------------------------------------------
    // Seed missing Settings rows for existing users
    // ----------------------------------------------------------------
    try {
      const missingUserIds: Array<{ id: number }> = await prisma.$queryRaw`
        SELECT id FROM "User" WHERE id NOT IN (SELECT userId FROM "Settings");
      `;
      if (missingUserIds.length > 0) {
        console.log(`[DB] Inserting default Settings for ${missingUserIds.length} user(s)`);
        for (const { id } of missingUserIds) {
          await prisma.$executeRawUnsafe(
            `INSERT INTO "Settings" ("userId", "theme", "titleLanguage", "videoAutoplay", "hideFromCompare", "nicknameUserSel") VALUES (${id}, 'SYSTEM', 'ENGLISH', 1, 0, '[]');`
          );
        }
      }
    } catch (err) {
      console.warn('[DB] Failed to seed default Settings rows', err);
    }
    // ----------------------- SubtitleCache table -------------------------
    // Caches translated subtitles and English-subtitle check results per YouTube video.
    // - hasEnglishSubs: cached result of /check (null = not checked); negatives
    //   re-checked after 7 days via lastEnCheckAt (added below)
    // - segments: JSON array of {start, end, text} objects (null = not translated)
    // - modelName: Whisper model that produced the segments - drives the
    //   rank-based upgrade in lib/subtitleReport.ts (uploads only ever upgrade)
    // - subtitlesDisabled: true if a user dismissed our subtitles
    // - hasBurnedInSubs: OCR-detected burned-in subs (added below); frontend
    //   defaults the overlay off for those
    const subtitleCacheRows: Array<{ name: string }> = await prisma.$queryRaw`
      SELECT name FROM sqlite_master WHERE type='table' AND name='SubtitleCache' LIMIT 1;
    `;
    if (subtitleCacheRows.length === 0) {
      console.log('[DB] Creating SubtitleCache table');
      await prisma.$executeRawUnsafe(`
        CREATE TABLE IF NOT EXISTS "SubtitleCache" (
          "id"              INTEGER PRIMARY KEY AUTOINCREMENT,
          "videoId"         TEXT NOT NULL,
          "mediaId"         INTEGER,
          "modelName"       TEXT NOT NULL DEFAULT 'small',
          "hasEnglishSubs"  BOOLEAN,
          "hasBurnedInSubs" BOOLEAN,
          "segments"        TEXT,
          "createdAt"       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
      `);
      await prisma.$executeRawUnsafe(`
        CREATE UNIQUE INDEX IF NOT EXISTS "idx_subtitlecache_videoid"
        ON "SubtitleCache" ("videoId");
      `);
    }

    // Add subtitlesDisabled column if missing (non-destructive migration)
    try {
      const scCols: Array<{ name: string }> = await prisma.$queryRaw`
        PRAGMA table_info('SubtitleCache');
      `;
      if (!scCols.some((c) => c.name === 'subtitlesDisabled')) {
        console.log('[DB] Adding subtitlesDisabled column to SubtitleCache');
        await prisma.$executeRawUnsafe(
          `ALTER TABLE "SubtitleCache" ADD COLUMN "subtitlesDisabled" BOOLEAN DEFAULT 0`
        );
      }
      if (!scCols.some((c) => c.name === 'hasBurnedInSubs')) {
        console.log('[DB] Adding hasBurnedInSubs column to SubtitleCache');
        await prisma.$executeRawUnsafe(
          `ALTER TABLE "SubtitleCache" ADD COLUMN "hasBurnedInSubs" BOOLEAN`
        );
      }
      // lastEnCheckAt: when /check last asked YouTube. Used to decide when to
      // re-check a cached "no English CC" result so newly-added YouTube CC
      // gets picked up without re-checking on every play.
      if (!scCols.some((c) => c.name === 'lastEnCheckAt')) {
        console.log('[DB] Adding lastEnCheckAt column to SubtitleCache');
        await prisma.$executeRawUnsafe(
          `ALTER TABLE "SubtitleCache" ADD COLUMN "lastEnCheckAt" DATETIME`
        );
      }
    } catch (err) {
      console.warn('[DB] Failed to add SubtitleCache columns', err);
    }

    // --------------------- AppConfig table ---------------------
    // Server-wide key/value config (Jellyfin URL + API key set via the admin
    // page, plus the cached AniList->TVDB map). Mirrored in schema.prisma like
    // the other runtime-created tables.
    try {
      await prisma.$executeRawUnsafe(`
        CREATE TABLE IF NOT EXISTS "AppConfig" (
          "key"   TEXT NOT NULL PRIMARY KEY,
          "value" TEXT NOT NULL
        );
      `);
    } catch (err) {
      console.warn('[DB] Failed to create AppConfig table', err);
    }

    // --------------------- SeriesIdentity table ---------------------
    // Our own AniList -> TVDB/TMDB overrides. Deliberately an override *layer*,
    // not a copy of the community map: that map already answers 94% of TV
    // correctly, so duplicating its 7,179 rows would add a staleness problem and
    // no reach. Rows exist only for corrections, confirmations of title-only
    // matches, and entries the map has never covered.
    try {
      await prisma.$executeRawUnsafe(`
        CREATE TABLE IF NOT EXISTS "SeriesIdentity" (
          "anilistId" INTEGER NOT NULL PRIMARY KEY,
          "tvdbId"    TEXT,
          "tmdbId"    TEXT,
          "tmdbKind"  TEXT,
          "source"    TEXT NOT NULL DEFAULT 'manual',
          "confirmed" BOOLEAN NOT NULL DEFAULT false,
          "rejected"  BOOLEAN NOT NULL DEFAULT false,
          "pending"   BOOLEAN NOT NULL DEFAULT false,
          "matchedTitle" TEXT,
          "candidates" TEXT,
          "note"      TEXT,
          "year"      INTEGER,
          "updatedAt" DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
      `);
    } catch (err) {
      console.warn('[DB] Failed to create SeriesIdentity table', err);
    }
    // The Sonarr auto-add's two tables. Mirrored in schema.prisma, but this is
    // the path production actually runs.
    //
    // `SonarrInclude` is the force-include overlay - the only direction of
    // override the feature has, because "never add this" is Sonarr's own
    // Import List Exclusion and duplicating it here would be two records of
    // one intent.
    try {
      await prisma.$executeRawUnsafe(`
        CREATE TABLE IF NOT EXISTS "SonarrInclude" (
          "anilistId" INTEGER NOT NULL PRIMARY KEY,
          "tvdbId"    INTEGER NOT NULL,
          "acknowledgedUnverified" BOOLEAN NOT NULL DEFAULT false,
          "note"      TEXT,
          "addedBy"   TEXT,
          "createdAt" DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
      `);
    } catch (err) {
      console.warn('[DB] Failed to create SonarrInclude table', err);
    }
    // CREATE TABLE IF NOT EXISTS does nothing to a table that already exists,
    // so a column added later needs its own ALTER. Throws harmlessly once the
    // column is there, which is why it has its own swallowed try.
    try {
      await prisma.$executeRawUnsafe(
        `ALTER TABLE "SonarrInclude" ADD COLUMN "acknowledgedUnverified" BOOLEAN NOT NULL DEFAULT false`
      );
    } catch {
      /* already present */
    }
    // `SonarrPush` IS the one-and-done guarantee: a row with status 'pushed' or
    // 'alreadyHeld' means we never consider that tvdbId again, so a series
    // deleted later - by Maintainerr, by a human, for any reason - stays gone.
    // `lib/sonarrPush.ts` explains why that record replaced the Custom List it
    // used to poll. Keyed on tvdbId, so a corrected identity is a different id
    // and pushes fresh; that is the only intended second attempt.
    try {
      await prisma.$executeRawUnsafe(`
        CREATE TABLE IF NOT EXISTS "SonarrPush" (
          "tvdbId"         INTEGER NOT NULL PRIMARY KEY,
          "anilistId"      INTEGER,
          "title"          TEXT NOT NULL DEFAULT '',
          "status"         TEXT NOT NULL,
          "sonarrSeriesId" INTEGER,
          "pushedAt"       DATETIME,
          "attempts"       INTEGER NOT NULL DEFAULT 0,
          "lastAttemptAt"  DATETIME,
          "lastError"      TEXT
        );
      `);
    } catch (err) {
      console.warn('[DB] Failed to create SonarrPush table', err);
    }
    // The Custom List era's table. Dropped rather than left behind: its only
    // column that mattered (`goneAt`) encoded a suppression that no longer
    // exists, and a stale table with plausible-looking rows is exactly what a
    // later reader would try to use.
    try {
      await prisma.$executeRawUnsafe(`DROP TABLE IF EXISTS "SonarrSeen"`);
    } catch (err) {
      console.warn('[DB] Failed to drop legacy SonarrSeen table', err);
    }
    // `rejected` must be its own column, not inferred from "confirmed with no
    // ids": confirming a good title match also leaves the id boxes empty, so the
    // two states are indistinguishable without it - and guessing wrong means the
    // Reject button silently does nothing while looking like it worked.
    try {
      await prisma.$executeRawUnsafe(
        `ALTER TABLE "SeriesIdentity" ADD COLUMN "rejected" BOOLEAN NOT NULL DEFAULT false`
      );
    } catch {
      /* already present */
    }
    // `pending` marks a row whose ids are a *suggestion* - written by the remote
    // resolver when it wasn't confident enough to act. The ids are recorded so a
    // human can approve them in one click, but they are NOT used for matching:
    // an id here is authoritative in both directions, so a fuzzy search writing
    // one unreviewed could both invent a Watch button and hide a show you own.
    try {
      await prisma.$executeRawUnsafe(
        `ALTER TABLE "SeriesIdentity" ADD COLUMN "pending" BOOLEAN NOT NULL DEFAULT false`
      );
    } catch {
      /* already present */
    }
    // The identity's release year, from the source that named it (TMDB via the
    // sweep, or the admin lookup). Display only - matching never reads it. It
    // exists because unheld gap entries have no other local source of a date,
    // and a match control reading "Title TMDB 128386" with no year made the
    // admin look the show up elsewhere to know what they were confirming.
    try {
      await prisma.$executeRawUnsafe(
        `ALTER TABLE "SeriesIdentity" ADD COLUMN "year" INTEGER`
      );
    } catch {
      /* already present */
    }
    // Which resolver decided the row. Rows stamped below RESOLVER_VERSION are
    // re-resolved by the sweep's regrade pass, which is how a matcher change
    // reaches rows already stored: the main sweep never re-asks an entry that
    // already carries an id, so before this a better ladder fixed only NEW
    // lookups and left every old suggestion exactly as it was.
    try {
      await prisma.$executeRawUnsafe(
        `ALTER TABLE "SeriesIdentity" ADD COLUMN "resolverVersion" INTEGER`
      );
    } catch {
      /* already present */
    }
    // What the resolver saw, so a reviewer can judge without re-searching.
    try {
      await prisma.$executeRawUnsafe(`ALTER TABLE "SeriesIdentity" ADD COLUMN "matchedTitle" TEXT`);
    } catch {
      /* already present */
    }
    // Every candidate the lookup returned, as JSON, so the review page can offer
    // a picker. A search returns one result most of the time and up to twenty for
    // a franchise name - and those are precisely the rows a human needs to
    // disambiguate, so throwing away all but the winner made review harder
    // exactly where it mattered.
    try {
      await prisma.$executeRawUnsafe(`ALTER TABLE "SeriesIdentity" ADD COLUMN "candidates" TEXT`);
    } catch {
      /* already present */
    }

    // --------------------- Drop the Plex subtitle cache ---------------------
    // Held WebVTT extracted from Plex media parts, which existed only because
    // Plex had no endpoint to serve a subtitle track - Jellyfin does, so the
    // extraction and its cache are gone. Purely derived data: dropping it
    // reclaims the space and loses nothing.
    try {
      await prisma.$executeRawUnsafe(`DROP TABLE IF EXISTS "PlexSubtitle";`);
    } catch (err) {
      console.warn('[DB] Failed to drop PlexSubtitle table', err);
    }

    // --------------------- Performance indexes ---------------------
    // CREATE INDEX IF NOT EXISTS is idempotent - runs on every startup, only
    // actually builds the index on first boot after deploy. Indexes match the
    // Prisma schema declarations.
    try {
      await prisma.$executeRawUnsafe(
        `CREATE INDEX IF NOT EXISTS "WatchList_userId_idx" ON "WatchList" ("userId");`
      );
      await prisma.$executeRawUnsafe(
        `CREATE INDEX IF NOT EXISTS "WatchList_season_year_idx" ON "WatchList" ("season", "year");`
      );
      await prisma.$executeRawUnsafe(
        `CREATE INDEX IF NOT EXISTS "Settings_hideFromCompare_idx" ON "Settings" ("hideFromCompare");`
      );
    } catch (err) {
      console.warn('[DB] Failed to create performance indexes', err);
    }
  } catch (err) {
    console.error('[DB] Failed to ensure schema', err);
  }
}

// Ensure DB schema first, then start server
ensureDatabaseSchema().then(() => {
  // ----------------------------------------------------------------------------
  // Routes
  // ----------------------------------------------------------------------------

  app.get('/api/health', (_, res) => {
    res.json({ status: 'ok' });
  });

  app.use('/api/anime', animeRouter);
  // Auth limiter: 20 req/min on /api/auth in prod (brute-force protection).
  // Disabled in dev so smoke tests / rapid signups don't trip it.
  const isDev = process.env.NODE_ENV === 'development' || !process.env.NODE_ENV;
  const authLimiter = rateLimit({
    windowMs: 60_000,
    max: 20,
    message: { error: 'Too many requests, please slow down.', code: 'RATE_LIMITED' },
    standardHeaders: true,
    legacyHeaders: false,
    skip: () => isDev,
  });

  app.use('/api/auth', authLimiter, authRouter);
  app.use('/api/list', listRouter);
  app.use('/api/public-list', publicListRouter);
  // Mounted after compression() and the global generalLimiter, with no limiter
  // of its own: every route is admin-only and nothing polls it (the Custom List
  // Sonarr used to poll is gone), so a dedicated limiter would be a knob nobody
  // ever turns.
  app.use('/api/sonarr', sonarrRouter);
  app.use('/api/users', usersRouter);
  // Account administration - promote, demote, reset, delete. Admin-gated
  // throughout, and deliberately separate from the public /api/users, which is
  // an unauthenticated username autocomplete.
  app.use('/api/admin/users', adminUsersRouter);
  // Admin-only, and deliberately NOT /api/health: that one says this process
  // is alive, this one says whether everything it depends on is answering.
  app.use('/api/status', statusRouter);
  // User-specific UI preferences
  app.use('/api/options', optionsRouter);
  // Note: /api/translate and /api/jellyfin are registered before compression()
  // middleware (see above)

  // The one place an error nobody caught is answered. `lib/asyncErrors` routes
  // rejected async handlers here; without both, a throw outside a handler's own
  // try left the request hanging until the client gave up.
  app.use((err: any, _req: express.Request, res: express.Response, next: express.NextFunction) => {
    if (res.headersSent) return next(err);
    // body-parser's own errors carry the status they mean (400 malformed JSON,
    // 413 too large) - those are the caller's mistake, not ours.
    const status = typeof err?.status === 'number' && err.status >= 400 && err.status < 500 ? err.status : 500;
    if (status >= 500) console.error('[server] unhandled error:', safeErrorText(err));
    res.status(status).json(
      status === 500
        ? { error: 'Something went wrong on the server', code: 'SERVER_ERROR' }
        : { error: 'Bad request', code: 'BAD_REQUEST' },
    );
  });

  // Does this process do the server's work, or is it someone's dev copy? Every
  // timer below that acts OUTSIDE this process is gated on it - see
  // `lib/scheduling.ts` for the 2am batch that made the rule necessary.
  const runScheduledJobs = scheduledJobsAllowed();

  app.listen(PORT, () => {
    console.log(`Backend listening on http://localhost:${PORT}`);
    // Said out loud at every boot, because a scheduled job that is silent
    // unless it acts is indistinguishable from one that never ran - and the
    // whole point here is that in dev they never run.
    console.log(
      runScheduledJobs
        ? '[scheduler] scheduled jobs ENABLED (NODE_ENV=production)'
        : `[scheduler] scheduled jobs disabled - not production (NODE_ENV=${process.env.NODE_ENV ?? 'unset'}). ` +
          'Batch, Sonarr push, sweeps, probes, yt-dlp update and alert timers will not fire.',
    );
    // Warm the AniList->TVDB map after the server is up, never during a
    // request: it's a 7.5MB download and availability lookups must not wait
    // on it. Failure is fine - matching falls back to titles alone.
    //
    // This was already the intent, but `resolveAvailability` awaited the same
    // function, so a viewer's request joined this download whenever the stored
    // copy had gone stale. It doesn't any more; the refresh lives entirely
    // here.
    void ensureAnilistTvdbMap();
    // ...and on a timer, so a long-running process doesn't rely on a restart to
    // pick up new entries. The check is conditional (If-None-Match), so an
    // unchanged file costs a 304.
    setInterval(() => void ensureAnilistTvdbMap(true), 24 * 60 * 60 * 1000).unref();
    // Our own overrides - a handful of rows, read on every availability lookup,
    // so they load once here rather than being queried per show.
    void loadIdentityOverrides();
    // Warm the film index NOW, not on the sweep's 90-second delay and never on
    // a viewer's request. On a restart the persisted copy answers anyway; the
    // case this covers is a genuinely fresh deployment (no AppConfig row yet),
    // where any movie lookup inside the sweep delay paid for the whole
    // 6,638-item fetch - the "first person pays" window, narrowed to first-ever
    // boot and now closed.
    void (async () => {
      try {
        const cfg = await getJellyfinConfig();
        if (cfg) await getFilmIndex(await jellyfinApi(cfg));
      } catch {
        /* degraded, not broken: films report as not held until it loads */
      }
    })();

    // Fill in the ids no community map has, by asking Jellyfin's own metadata
    // providers. On a timer for the same reason as the map refresh: an id is a
    // permanent fact, so finding one shouldn't wait for someone to press a
    // button (though /admin/matching now HAS the button, for draining a
    // backlog - triggerSweep in routes/jellyfin.ts is the shared entry).
    // Delayed at boot so it never competes with the first page load, and
    // bounded per run - see `runRemoteIdentitySweep`.
    const sweep = async () => {
      try {
        const cfg = await getJellyfinConfig();
        if (!cfg) return;
        // Re-warm the film index daily (6h TTL, so the sweep's run refreshes
        // it off the request path). The boot-time warm above covers a fresh
        // process; this keeps a long-running one from ever refreshing under a
        // viewer's request.
        await getFilmIndex(await jellyfinApi(cfg)).catch(() => undefined);
        await triggerSweep('scheduled');
      } catch (err: any) {
        console.warn('[identity] sweep could not start:', err?.message ?? err);
      }
    };
    if (runScheduledJobs) {
      setTimeout(() => void sweep(), 90_000).unref();
      setInterval(() => void sweep(), 24 * 60 * 60 * 1000).unref();
    }

    // Cache what Sonarr holds, so the push knows what not to add again and the
    // admin page can render without waiting on a 2,324-series, ~15 s read.
    //
    // HOURLY is plenty now. Under the Custom List this job was load-bearing and
    // hopeless - it was meant to catch deletions before Sonarr's ~5 minute
    // Import List Sync re-added them, which it could never do. Nothing depends
    // on its timeliness any more: a series is added once and a terminal
    // `SonarrPush` row keeps it that way whether or not this ever runs again.
    //
    // Delayed at boot for the same reason as the identity sweep: it must never
    // compete with the first page load. Skipped entirely when Sonarr is not
    // configured - `runSonarrSnapshot` reports that rather than throwing.
    const sonarrSnapshot = async () => {
      try {
        const status = await runSonarrSnapshot();
        if (!status.ok && status.error !== 'Sonarr is not configured') {
          console.warn(`[sonarr] snapshot did not complete: ${status.error ?? status.skipped}`);
        }
      } catch (err: any) {
        console.warn('[sonarr] snapshot could not run:', err?.message ?? err);
      }
    };
    if (runScheduledJobs) {
      setTimeout(() => void sonarrSnapshot(), 120_000).unref();
      setInterval(() => void sonarrSnapshot(), 60 * 60 * 1000).unref();
    }

    // Add whatever is pending. **Does nothing at all unless `sonarrPushEnabled`
    // is true**, which is checked inside `runScheduledPush` rather than here, so
    // the switch is read fresh on every run and flipping it takes effect without
    // a restart.
    //
    // DAILY, not hourly. Adding is idempotent by construction and a series that
    // waits a day loses nothing - the air window is 14 days wide. A slower job
    // is also a smaller blast radius for anything that turns out to be wrong,
    // which is the right trade for the one thing here that writes.
    //
    // Runs 10 minutes after the first snapshot so it has a held set to work
    // from; without one it refuses, which would make every boot's first run a
    // no-op that looks like a failure.
    // **Always logs exactly one line, including when it does nothing.** A daily
    // job that is silent unless it acts is indistinguishable from a job that
    // never ran - which made the timer itself unverifiable. One line a day is
    // not noise, and "paused" or "nothing to add" is the answer you want when
    // you are wondering why nothing appeared in Sonarr.
    const sonarrPush = async () => {
      try {
        const result = await runScheduledPushIfDue();
        // Still exactly one line, including the skip. The 12-minute boot run
        // means this fires on every deploy, so "already ran today" is the
        // NORMAL answer on a busy day - and a silent skip would make the job
        // unverifiable again, which is what the one-line rule exists for.
        const outcome =
          'skipped' in result
            ? 'already ran today'
            : !result.ran
              ? (result.reason ?? 'did not run')
              : `${result.pushed} added, ${result.failed} failed` +
                (result.deferred ? `, ${result.deferred} left for the next run` : '');
        console.log(`[sonarr] scheduled push: ${outcome}`);
      } catch (err: any) {
        console.warn('[sonarr] scheduled push could not run:', err?.message ?? err);
      }
      // The daily library check rides on the same schedule: it fills the
      // English column on /admin/sonarr and asks Jellyfin to refresh any series
      // whose files Sonarr replaced. Once a day is enough - the Refresh Jellyfin
      // button covers "I just changed something". One line, like the push.
      const check = requestLibraryCheck('schedule');
      console.log(`[library] scheduled check: ${check.status}`);
    };
    if (runScheduledJobs) {
      setTimeout(() => void sonarrPush(), 720_000).unref();
      setInterval(() => void sonarrPush(), 24 * 60 * 60 * 1000).unref();
    }

    // Keep yt-dlp current. The reasoning is in lib/ytdlpUpdate.ts; the short
    // version is that YouTube breaks old copies on its own schedule, not on our
    // deploy schedule, and the breakage hides behind SubtitleCache.
    //
    // Delayed 5 minutes rather than run at boot: a restart is exactly when
    // viewers are most likely to be waiting on something, and this competes for
    // the same CPU. It is never awaited by anything on a request path.
    const ytDlpUpdate = () => runScheduledYtDlpUpdate(recycleTranslateDaemon);
    if (runScheduledJobs) {
      setTimeout(() => void ytDlpUpdate(), 300_000).unref();
      setInterval(() => void ytDlpUpdate(), 24 * 60 * 60 * 1000).unref();
    }

    // Has the Sunday GPU run gone quiet? Reasoning at checkLocalRunSilence.
    // Ten minutes after boot, then daily; one log line every time.
    if (runScheduledJobs) {
      setTimeout(() => void checkLocalRunSilence(), 600_000).unref();
      setInterval(() => void checkLocalRunSilence(), 24 * 60 * 60 * 1000).unref();
    }

    // Are the upstream services still answering? The SWEEP runs every 15
    // minutes, but each service decides for itself whether it is due - a
    // third-party API is checked daily, because that is the rate at which an
    // API actually changes, while Jellyfin and Sonarr are our own boxes and are
    // checked every 15. A service that has just failed is re-checked in minutes
    // instead, so a real breakage is confirmed and mailed the same hour rather
    // than taking `brokenAfter` days. Reasoning at CONFIRM_RETRY_MS.
    //
    // Last of the boot jobs at 15 min: nothing waits on it, and it should not
    // compete with the library warm or the identity sweep for a cold start.
    // Log when it DID something, and otherwise only every few hours.
    //
    // "A scheduled job that is silent unless it acts is indistinguishable from
    // one that never ran" is the rule the daily jobs follow, and it is right for
    // them - but this fires every 15 minutes, and most firings have nothing to
    // do because a third-party probe is only due daily. Applied literally it
    // printed `0 run ... 7 not due` four times an hour and became the only thing
    // visible in the log, drowning the identity sweep it sits next to. The
    // heartbeat keeps silence unambiguous without that.
    const PROBE_HEARTBEAT_MS = 6 * 60 * 60 * 1000;
    let lastProbeLog = 0;
    const probeSweep = async () => {
      try {
        const summary = await runDueProbes();
        const didSomething = !summary.includes(': 0 run');
        if (didSomething || Date.now() - lastProbeLog >= PROBE_HEARTBEAT_MS) {
          console.log(summary);
          lastProbeLog = Date.now();
        }
      } catch (err: any) {
        console.warn(`[upstream] probe sweep failed: ${err?.message ?? err}`);
      }
    };
    if (runScheduledJobs) {
      setTimeout(() => void probeSweep(), 900_000).unref();
      setInterval(() => void probeSweep(), 15 * 60 * 1000).unref();
    }
  });

  // ----------------------------------------------------------------------------
  // Batch translation scheduler (medium model, server-side fallback)
  // Runs on Wednesdays 2am-4am, within 50 days of the next season start.
  // The local GPU large-v3 script (Sunday 5am, no window gate) runs first
  // and covers all 3 seasons - this batch only translates what large-v3
  // hasn't cached yet. 50 days gives medium a chance to catch up on anything
  // the local script missed without starting too aggressively early.
  // ----------------------------------------------------------------------------
  // The window, the threshold and the season arithmetic all live in
  // `lib/batchSchedule.ts`, because `/admin/subtitles` describes this schedule
  // and a second copy would eventually name a night the job does not run.

  async function checkBatchSchedule() {
    const now = new Date();
    const hour = now.getHours();

    // Only start new batches on the right day of week, between 2am-4am.
    // Deliberately the cheap synchronous gates first: this runs hourly, and
    // ~167 of the 168 checks in a week stop here without touching the database.
    if (now.getDay() !== BATCH_DAY_OF_WEEK) return;
    if (hour < BATCH_SCHEDULER_HOUR_START || hour >= BATCH_SCHEDULER_HOUR_END) return;

    // Batch already running (from the Options modal or a previous scheduler
    // spawn)? startBatch() flips batchStatus.running for BOTH paths, so this
    // now also catches the scheduler's own in-flight run.
    if (batchStatus.running) {
      console.log('[batch-scheduler] Batch already running, skipping');
      return;
    }

    // Is the next season within range?
    const next = getNextSeasonInfo(now);
    if (!next) return;

    // Already ran tonight? This used to be a module-local `let`, which a restart
    // wiped - so a deploy landing inside the 2-4am window started a SECOND
    // night's worth of sequential YouTube downloads, the volume the bot wall
    // watches. The stamp lives in AppConfig now, and `alreadyRanToday` keeps the
    // local-clock rule in one place (`lib/scheduling.ts`).
    try {
      if (alreadyRanToday(now, await readBatchStartedAt())) return;
    } catch (err: any) {
      console.warn('[batch-scheduler] could not read the last start, not starting:', err?.message ?? err);
      return;
    }

    // Stamp BEFORE spawning, and refuse to start if the stamp cannot be written
    // - the same order `checkLocalRunSilence` uses. Failing closed is right
    // here: skipping one Wednesday costs a week's delay on trailers the Sunday
    // GPU run mostly covers, while starting unguarded is the doubled-download
    // case this whole guard exists to prevent.
    try {
      await recordBatchStarted(now);
    } catch (err: any) {
      console.warn('[batch-scheduler] could not record the start, not starting:', err?.message ?? err);
      return;
    }

    // Start the batch via the shared helper so batchStatus is set (keeps the
    // 409 guard and /batch/status honest). Output is captured into batchStatus.log.
    console.log(`[batch-scheduler] Starting batch for ${next.season} ${next.year} (${next.daysUntil} days until season)`);
    startBatch(['--cutoff', '10'], { season: next.season, year: next.year, trigger: 'scheduled' });
  }

  // Run the check immediately on startup (in case server starts during batch window)
  // then hourly after that.
  // Inside the guard with the timers it describes. Announcing a schedule that
  // was never registered is the same lie as a switch that does nothing.
  if (runScheduledJobs) {
    setTimeout(() => void checkBatchSchedule(), 10_000); // 10s after startup
    setInterval(() => void checkBatchSchedule(), 60 * 60 * 1000); // every hour
    console.log('[batch-scheduler] Scheduled hourly check (Wed 2am-4am, within 50 days of the NEXT season; batch covers the displayed season)');
  }

  // Graceful shutdown so Prisma disconnects cleanly and no zombie handles.
  const signals: NodeJS.Signals[] = ['SIGTERM', 'SIGINT'];
  signals.forEach((sig) =>
    process.on(sig, async () => {
      console.log(`\n[Server] ${sig} received - shutting down`);
      await prisma.$disconnect();
      process.exit(0);
    })
  );
});
