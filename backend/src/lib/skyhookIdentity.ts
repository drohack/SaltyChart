// ---------------------------------------------------------------------------
// TVDB via skyhook - Sonarr's own keyless metadata proxy.
//
// Why this exists: Jellyfin's remote search fronts TMDB only on this server,
// so a resolved series row carried a TVDB id only when the library or the
// community map could cross-walk it - which is exactly what failed for 125
// stored rows, the population a Sonarr request flow needs. skyhook answers
// with TVDB ids natively AND with per-episode air dates for seasons nobody
// holds yet (Frieren's S3 is listed before it airs), which is the evidence
// class the held-library air-date gate cannot produce for an unaired season.
// Measured before building: 37/125 gap rows gain a date-verified TVDB id,
// 18 more an exact-title one, and the rejected-sequel class resolves.
//
// A hit here is by definition a show Sonarr can resolve - same service.
//
// TWO RULES, same as every remote source in this codebase:
//   1. Never on a viewer's request path. Sweep and admin lookup only.
//   2. This is someone else's free service, run for Sonarr installs. Calls are
//      paced, bounded per sweep run, and every failure degrades to "no data" -
//      if skyhook dies, resolution falls back to the Jellyfin/TMDB path.
// ---------------------------------------------------------------------------
import axios from 'axios';
import { recordUpstream } from './upstreamHealth';
import { normalizeTitle } from './animeMatch';
import { dayOf, premiereDelta } from './episodeMatch';

export interface SkyhookSeries {
  tvdbId: string;
  title: string;
  /** Series premiere, `yyyy-mm-dd`, when TVDB knows it. */
  firstAired: string | null;
}

export interface SkyhookEpisode {
  seasonNumber: number;
  episodeNumber: number;
  airDate: string | null;
}

const BASE = 'https://skyhook.sonarr.tv/v1/tvdb';
const TIMEOUT_MS = 15_000;
const PACE_MS = 300;

/**
 * skyhook **rejects axios's default `User-Agent` with a 400** (measured
 * 2026-09-20: `axios/1.x` and an empty UA both 400; `curl/8.0`, `Sonarr/4.0`
 * and this string all 200 on the same URL, same second). It is someone else's
 * free service and naming the caller is the polite thing to do anyway.
 *
 * This was not a hypothetical. Every skyhook request was failing, the bare
 * `catch` below turned each one into an empty result, and the empty result was
 * CACHED - so the whole TVDB evidence tier was silently dead: rung B0 could
 * never fire, `hasUndatedFutureSeason` was always false, and the cross-provider
 * candidate merge never had a `tmdbId` to merge on. Nothing failed loudly
 * because "no episodes" and "could not ask" were the same value.
 */
const USER_AGENT = 'SaltyChart/1.0 (+https://github.com/drohack/SaltyChart)';

type Fetcher = (url: string, opts?: { record?: boolean }) => Promise<any>;

let _lastCall = 0;
const defaultFetch: Fetcher = async (url, { record = true } = {}) => {
  // Self-pacing lives in the client so no caller can accidentally burst a
  // free public service.
  const wait = _lastCall + PACE_MS - Date.now();
  if (wait > 0) await new Promise((r) => setTimeout(r, wait));
  _lastCall = Date.now();
  try {
    const { data } = await axios.get(url, {
      timeout: TIMEOUT_MS,
      headers: { 'User-Agent': USER_AGENT, Accept: 'application/json' },
    });
    // Recorded HERE, at the transport, not in the callers: both of them catch
    // and degrade to an empty result, which is precisely how a 100% failure
    // rate looked like "this show has no schedule" for weeks.
    if (record) void recordUpstream('skyhook', true);
    return data;
  } catch (err: any) {
    if (record) {
      void recordUpstream('skyhook', false, {
        reason: err?.message ?? String(err),
        status: err?.response?.status ?? null,
      });
    }
    throw err;
  }
};

let _fetch: Fetcher = defaultFetch;
export function __setSkyhookFetchForTest(f: Fetcher | null): void {
  _fetch = f ?? defaultFetch;
}

/**
 * One show record: the episodes AND the TMDB id skyhook already hands us.
 *
 * The `tmdbId` was being downloaded and thrown away. It is the only *id-based*
 * cross-reference between the two providers available for free here, and
 * without it the same show found in TVDB and in TMDB stays two separate
 * candidates that look ambiguous but aren't. Merging them on matching titles
 * instead would be actively wrong - Echo's three candidates are all titled
 * exactly "Echo" and are three different films.
 */
export interface SkyhookShow {
  episodes: SkyhookEpisode[];
  /** TVDB's own TMDB cross-reference, when it has one. */
  tmdbId: string | null;
  /** The series title, so a caller holding only an id can apply `titleRelated`. */
  title: string | null;
}

/**
 * How long a skyhook answer is reused: 12 hours, empty answers included.
 *
 * Both caches were kept for the life of the process, and that was the bug: TVDB
 * creates and dates a new season's record in the days around its premiere, so
 * "not found" on Monday is routinely "found, aired today" by Wednesday - and a
 * backend that had not restarted kept answering Monday's "not found" to every
 * daily retry. PANDOROBO (tvdb 483116) is the case: a record that did not exist
 * when the entry was first looked up, dated to the AniList premiere once it did.
 * Within one sweep the dedupe still holds (a drain is minutes long), which is
 * all the memo was ever for.
 */
export const SKYHOOK_CACHE_TTL_MS = 12 * 60 * 60 * 1000;

let _now: () => number = () => Date.now();
/** Test clock for the expiry only - pacing keeps the real clock (`_lastCall`). */
export function __setSkyhookClockForTest(now: (() => number) | null): void {
  _now = now ?? (() => Date.now());
}

/** Per series, memoised - a sweep run asks about the same parent repeatedly. */
const _showCache = new Map<string, { at: number; value: SkyhookShow }>();
/**
 * Per search term, memoised for the same reason the shows are - and it matters
 * more than it looks. `baseTitles` strips season markers before searching, so
 * every sequel in a franchise searches the identical term: a drain over a few
 * hundred rows asked skyhook for "Black Clover" and its like again and again,
 * each one a fresh round trip 300 ms behind the last. The shows were cached
 * from the start and the searches simply never were.
 */
const _searchCache = new Map<string, { at: number; value: SkyhookSeries[] }>();
export function __clearSkyhookCachesForTest(): void {
  _showCache.clear();
  _searchCache.clear();
}

function fresh<T>(hit: { at: number; value: T } | undefined): T | undefined {
  return hit && _now() - hit.at < SKYHOOK_CACHE_TTL_MS ? hit.value : undefined;
}

/** Search results, or `[]` when skyhook could not be asked - see skyhookSearchOutcome. */
export async function skyhookSearch(term: string): Promise<SkyhookSeries[]> {
  return (await skyhookSearchOutcome(term)) ?? [];
}

/**
 * The status probe's search: how many series skyhook returns for `term`.
 * Paced like every call, but never cached, so a forced check really asks, and
 * never recorded, because the probe loop records the result once, with its
 * status. Throws what the request threw.
 */
export async function skyhookProbeSearch(term: string): Promise<number> {
  const data = await _fetch(`${BASE}/search/en/?term=${encodeURIComponent(term)}`, { record: false });
  return Array.isArray(data) ? data.length : 0;
}

/**
 * The search, telling "could not ask" (`null`) apart from "nothing found" (`[]`).
 *
 * The background TVDB pass needs the difference: a row it could not ask about
 * must keep its retry clock, or one skyhook outage silently pushes every row it
 * touched back by days.
 */
export async function skyhookSearchOutcome(term: string): Promise<SkyhookSeries[] | null> {
  const key = term.trim().toLowerCase();
  const cached = fresh(_searchCache.get(key));
  if (cached) return cached;
  try {
    const data = await _fetch(`${BASE}/search/en/?term=${encodeURIComponent(term)}`);
    if (!Array.isArray(data)) return [];
    const out: SkyhookSeries[] = [];
    for (const r of data) {
      const id = r?.tvdbId;
      if (id == null) continue;
      out.push({
        tvdbId: String(id),
        title: String(r?.title ?? ''),
        firstAired: dayOf(r?.firstAired),
      });
    }
    // Only a successful search is cached. A failure must stay retryable for the
    // same reason it does for shows: one 400 becoming permanent is how the
    // whole TVDB tier went quiet.
    _searchCache.set(key, { at: _now(), value: out });
    return out;
  } catch (err: any) {
    // Same rule as skyhookShow: an unreachable search is not an empty one.
    console.warn(
      `[skyhook] search ${JSON.stringify(term)} failed ` +
      `(${err?.response?.status ?? err?.code ?? err?.message})`
    );
    return null;
  }
}

/** The show record, or an empty one when skyhook could not be asked - see skyhookShowOutcome. */
export async function skyhookShow(tvdbId: string): Promise<SkyhookShow> {
  return (await skyhookShowOutcome(tvdbId)) ?? { episodes: [], tmdbId: null, title: null };
}

/** The show record, or `null` when skyhook could not be asked (never cached). */
export async function skyhookShowOutcome(tvdbId: string): Promise<SkyhookShow | null> {
  const hit = fresh(_showCache.get(tvdbId));
  if (hit) return hit;
  let show: SkyhookShow = { episodes: [], tmdbId: null, title: null };
  // A FAILED lookup is never cached and never silent. Both halves matter: the
  // cache turned one 400 into a permanent "this show has no episodes" for the
  // life of the process, and the silence is why a dead evidence tier looked
  // exactly like a catalogue of shows that happen to have no schedule.
  let failed = false;
  try {
    const data = await _fetch(`${BASE}/shows/en/${encodeURIComponent(tvdbId)}`);
    const raw = data?.episodes;
    const eps: SkyhookEpisode[] = Array.isArray(raw)
      ? raw
          .filter((e: any) => e && typeof e.seasonNumber === 'number' && typeof e.episodeNumber === 'number')
          .map((e: any) => ({
            seasonNumber: e.seasonNumber,
            episodeNumber: e.episodeNumber,
            airDate: dayOf(e.airDate),
          }))
      : [];
    show = {
      episodes: eps,
      tmdbId: data?.tmdbId != null ? String(data.tmdbId) : null,
      title: typeof data?.title === 'string' && data.title.trim() ? data.title.trim() : null,
    };
  } catch (err: any) {
    failed = true;
    show = { episodes: [], tmdbId: null, title: null };
    console.warn(
      `[skyhook] show ${tvdbId} lookup failed (${err?.response?.status ?? err?.code ?? err?.message}) - ` +
      'TVDB date evidence is unavailable for this entry'
    );
  }
  if (failed) return null;
  _showCache.set(tvdbId, { at: _now(), value: show });
  return show;
}

/** Kept for callers that only want dates - one fetch either way. */
export async function skyhookEpisodes(tvdbId: string): Promise<SkyhookEpisode[]> {
  return (await skyhookShow(tvdbId)).episodes;
}

/**
 * May this search result be date-checked at all?
 *
 * Normalized exact, or a prefix relation where the SHORTER side still carries
 * meaning. The floor originally existed because an earlier single-form version
 * of `baseTitles` collapsed "Re:Zero kara ..." to "Re", and a 2-char prefix
 * relates to everything ("Re:Born", in the measurement that shaped this).
 * `baseTitles` no longer produces that collapse - but the floor STAYS, because
 * genuinely short titles arrive regardless ("Q" and "mono" are full titles,
 * and "Mission" is a legitimate variant). Sharing a word is not a relation
 * either: "Lego Friends" vs "Natsume's Book of Friends" must fail here.
 */
const MIN_RELATION_CHARS = 5;
export function titleRelated(candidate: string | null | undefined, searched: string[]): boolean {
  const c = normalizeTitle(candidate ?? '');
  if (!c) return false;
  for (const s of searched) {
    const w = normalizeTitle(s ?? '');
    if (!w) continue;
    if (c === w) return true;
    const shorter = c.length <= w.length ? c : w;
    if (shorter.length < MIN_RELATION_CHARS) continue;
    if (c.startsWith(w) || w.startsWith(c)) return true;
  }
  return false;
}

/**
 * Distance from the entry premiere to the nearest SEASON PREMIERE (episode 1
 * of a season > 0), in ms. Episode-1-only is load-bearing: an AniList entry's
 * start date is a season start, and any weekly series has some mid-run episode
 * within days of any date - the first pass of the measurement "verified"
 * Natsume S7 against a Lego Friends episode that way. Season 0 is skipped for
 * the same reason `closestDatedEpisode` skips it: specials cluster around the
 * seasons they ship with.
 */
export function seasonPremiereDelta(episodes: SkyhookEpisode[], airDateMs: number | null): number | null {
  if (airDateMs == null) return null;
  let best: number | null = null;
  for (const e of episodes) {
    if (e.seasonNumber <= 0 || e.episodeNumber !== 1 || !e.airDate) continue;
    const d = premiereDelta(e.airDate, airDateMs);
    if (d == null) continue;
    if (best == null || d < best) best = d;
  }
  return best;
}

/**
 * Does TVDB list a season NEWER than its newest dated one, with no dates yet?
 * That is the Frieren-S3 shape: the season exists, its schedule doesn't - and
 * a held-library rejection of the parent is premature while it lasts. A dated
 * catalogue with holes behind the frontier (TVDB gaps happen) is NOT that.
 */
export function hasUndatedFutureSeason(episodes: SkyhookEpisode[]): boolean {
  let maxDated = 0;
  let maxSeason = 0;
  for (const e of episodes) {
    if (e.seasonNumber <= 0) continue;
    if (e.seasonNumber > maxSeason) maxSeason = e.seasonNumber;
    if (e.airDate && e.seasonNumber > maxDated) maxDated = e.seasonNumber;
  }
  return maxSeason > maxDated;
}
