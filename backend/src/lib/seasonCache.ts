import prisma from '../db';

/**
 * One cached season from `SeasonCache`, read without ever asking AniList: the
 * callers (the Sonarr auto-add, the subtitle report) must never start a cold
 * fetch, since AniList's budget is shared with every viewer. Freshness is not
 * checked - a stale row is still the best answer they can have.
 *
 * **Reads the `''` format key**, the unfiltered season: SQLite treats NULLs in a
 * primary key as distinct, so `routes/anime.ts` stores it under an empty string.
 * The `'TV'` row would silently drop every TV_SHORT.
 *
 * `cached: false` (no row) is distinct from a row holding `[]`: the second
 * means "we asked and there is nothing yet". A corrupt row reads as cached and
 * empty, never as an error, so one bad row cannot fail a report or a push.
 */
export async function readCachedSeason(
  season: string,
  year: number,
  logPrefix: string
): Promise<{ cached: boolean; entries: unknown[] }> {
  const rows = (await prisma.$queryRawUnsafe(
    `SELECT data
       FROM   "SeasonCache"
       WHERE  season = ?
       AND    year   = ?
       AND    format = ?
       LIMIT  1`,
    season,
    year,
    ''
  )) as Array<{ data: string }>;

  if (rows.length === 0) return { cached: false, entries: [] };
  try {
    const parsed = JSON.parse(rows[0].data);
    return { cached: true, entries: Array.isArray(parsed) ? parsed : [] };
  } catch {
    console.warn(`[${logPrefix}] unparseable SeasonCache row for ${season} ${year}`);
    return { cached: true, entries: [] };
  }
}
