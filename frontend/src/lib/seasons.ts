// The anime season calendar. Pure, with no import-time effects, so an admin
// page can use it without loading the season store (which persists the
// selection and installs the hard-reload listener when first imported).

export type Season = 'WINTER' | 'SPRING' | 'SUMMER' | 'FALL';

/**
 * How early to switch the default view to the upcoming season. 50 days puts
 * the cutover roughly six weeks into the airing season: earlier and you land on
 * a season where nothing has aired and nothing can be in the library yet, while
 * this still leaves a month and a half of trailer-browsing lead time.
 */
const LOOKAHEAD_DAYS = 50;

/** In calendar order, so an index steps through the year. */
export const SEASONS: readonly Season[] = ['WINTER', 'SPRING', 'SUMMER', 'FALL'];

// The anime "production" season for a date, by the common convention:
//   Winter : January - March  (0-2)
//   Spring : April  - June   (3-5)
//   Summer : July   - September (6-8)
//   Fall   : October - December (9-11)
export function currentSeason(date: Date = new Date()): Season {
  return SEASONS[Math.floor(date.getMonth() / 3)];
}

// Helper to compute next season start (anime industry boundaries: Jan/Apr/Jul/Oct)
export function nextSeasonInfo(
  season: Season,
  year: number
): { season: Season; year: number; starts: Date } {
  switch (season) {
    case 'WINTER':
      return { season: 'SPRING', year, starts: new Date(year, 3, 1) }; // 1 Apr
    case 'SPRING':
      return { season: 'SUMMER', year, starts: new Date(year, 6, 1) }; // 1 Jul
    case 'SUMMER':
      return { season: 'FALL', year, starts: new Date(year, 9, 1) }; // 1 Oct
    case 'FALL':
    default:
      return { season: 'WINTER', year: year + 1, starts: new Date(year + 1, 0, 1) }; // 1 Jan next yr
  }
}

// Returns the season to show by default: the upcoming season if within
// `lookaheadDays` of its start, otherwise the current season. Handles the
// cross-year case (FALL->WINTER) correctly.
export function computeInitialSeason(
  date: Date = new Date(),
  lookaheadDays: number = LOOKAHEAD_DAYS
): { season: Season; year: number } {
  const raw = currentSeason(date);
  const rawYear = date.getFullYear();
  const next = nextSeasonInfo(raw, rawYear);
  const daysUntil = (next.starts.getTime() - date.getTime()) / 86_400_000;
  if (daysUntil <= lookaheadDays) return { season: next.season, year: next.year };
  return { season: raw, year: rawYear };
}
