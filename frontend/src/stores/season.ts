import { writable, type Writable } from 'svelte/store';

// ---------------------------------------------------------------------------
// Global Season / Year store shared by all pages
// ---------------------------------------------------------------------------

import { computeInitialSeason, type Season } from '../lib/seasons';

export { SEASONS, currentSeason, nextSeasonInfo, computeInitialSeason, type Season } from '../lib/seasons';

const STORAGE_KEY = 'season-year';
// Persisted value expires after CACHE_TTL_MS to ensure we eventually return
// to the real “current” season when users revisit after a longer break.
//
// This is NOT coupled to the backend's SeasonCache TTL, whatever an earlier
// version of this comment said - it told you to keep the two in sync and named
// the backend's as 1 h, when `SEASON_TTL_SECONDS` in routes/anime.ts is 6 h, so
// obeying it would have changed which season the app opens on for no reason.
// The two answer different questions: this one decides which season is
// *remembered* for a returning visitor; the backend's decides how often AniList
// is re-asked, and serve-stale means its value costs a viewer no latency.
//
// Note the expiry runs from the last *visit*, not the last explicit choice - the
// subscriber below rewrites `saved` on every load. That is intentional: any gap
// longer than an hour still expires it, which is most returning visits.
const CACHE_TTL_MS = 60 * 60 * 1000; // 1 hour

// ---------------------------------------------------------------------------
// Force-reset helper for hard reload (Ctrl + F5)
// ---------------------------------------------------------------------------

if (typeof window !== 'undefined') {
  window.addEventListener('keydown', (e) => {
    if (
      (e.ctrlKey && (e.key === 'F5' || e.keyCode === 116)) ||       // Ctrl+F5
      (e.ctrlKey && e.shiftKey && (e.key === 'R' || e.key === 'r')) // Ctrl+Shift+R
    ) {
      try {
        sessionStorage.setItem('forceSeasonReset', '1');
      } catch {
        /* ignore */
      }
    }
  });
}

// Attempt to restore the last selection from localStorage (browser-only).
interface Persisted {
  season: Season;
  year: number;
  saved: number; // epoch ms
}

function loadPersisted(): { season: Season; year: number } | null {
  if (typeof localStorage === 'undefined') return null;
  // If a hard-reload flag was set, clear and skip immediately
  if (typeof sessionStorage !== 'undefined' && sessionStorage.getItem('forceSeasonReset')) {
    try {
      localStorage.removeItem(STORAGE_KEY);
    } catch {/* ignore */}
    sessionStorage.removeItem('forceSeasonReset');
    return null;
  }
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const { season, year, saved } = JSON.parse(raw) as Partial<Persisted>;

    const now = Date.now();
    if (typeof saved === 'number' && now - saved > CACHE_TTL_MS) {
      // Expired - clear so next load uses current season
      localStorage.removeItem(STORAGE_KEY);
      return null;
    }

    if (
      (season === 'WINTER' || season === 'SPRING' || season === 'SUMMER' || season === 'FALL') &&
      typeof year === 'number' &&
      Number.isFinite(year)
    ) {
      return { season, year } as { season: Season; year: number };
    }
  } catch {
    /* ignore malformed data */
  }
  return null;
}

const initial = loadPersisted() ?? computeInitialSeason();

export const seasonYear: Writable<{ season: Season; year: number }> = writable(initial);

// Persist changes so the selection survives navigation / reloads.
if (typeof localStorage !== 'undefined') {
  seasonYear.subscribe((val) => {
    try {
      const payload: Persisted = { ...val, saved: Date.now() } as Persisted;
      localStorage.setItem(STORAGE_KEY, JSON.stringify(payload));
    } catch {
      /* quota or other errors - ignore */
    }
  });
}

// There was a `getCurrentSeasonFromAPI()` here that fetched the current season
// by calling graphql.anilist.co DIRECTLY from the browser. It was deleted, not
// because it was broken but because it was invisible: the backend never sees
// that request, so every AniList control we have is blind to it - the pacing,
// the budget floor, the per-key cooldowns, the page-count guard. It had no
// callers and a comment asking people not to wire it up, which is a worse
// safeguard than not having the function.
//
// If the need returns, route it through `/api/anime`. `computeInitialSeason()`
// (lib/seasons.ts) derives the season from the browser clock and needs no network at all.
