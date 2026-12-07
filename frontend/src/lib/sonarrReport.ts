/**
 * The rows of `GET /api/sonarr/report`, typed once for every page that reads
 * them (/admin/sonarr, its row component, /admin/matching).
 */
import type { EntryStatus } from './entryStatus';

export type Dated = { year?: number | null; month?: number | null; day?: number | null } | null;

/** The fields every report row carries - the server's `describe`, plus one status. */
export type ReportRow = {
  anilistId: number | null;
  tvdbId: number | null;
  title: string | null;
  format: string | null;
  /** AniList airing status (`RELEASING`, `NOT_YET_RELEASED`, ...). */
  airing: string | null;
  startDate: Dated;
  season: string | null;
  year: number | null;
  cover: string | null;
  episodes: number | null;
  /** The one status (lib/entryStatus.ts on the server). Never computed on a page. */
  status: EntryStatus;
  wanted: boolean;
  wantedBy: 'rules' | 'list' | 'include' | null;
  onMyList: boolean;
  attention: boolean;
  watchable: boolean | null;
  /** Not out yet - Randomize hides it, but it is not red for that. */
  unaired: boolean;
  grade: string;
  unverified: boolean;
  matchedTitle: string | null;
  gradeNote: string | null;
  /** From the last library check; null when Sonarr does not hold it or no check has seen it. */
  english?: { label: string; ok: boolean } | null;
  /** Trusted users with this on their list, when that is why it is on the list. */
  listedBy?: number;
};

export type Proposed = ReportRow & {
  tvdbId: number;
  title: string;
  state: string;
  /** `lastSeason` = a sequel; Sonarr monitors only the newest season. */
  monitor?: 'firstSeason' | 'lastSeason';
};

export type Rejected = ReportRow & {
  /** Null on a `noUsableTvdbId` row - that is the point of the row. */
  tvdbId: number | null;
  reason: string;
  parent: { title: string | null; tvdbId: number; held: boolean } | null;
};

/** A row as /admin/sonarr's tables draw it (`SonarrEntryRow`). */
export type EntryRow = ReportRow & {
  kind: 'proposed' | 'rejected';
  monitor?: 'firstSeason' | 'lastSeason';
  reason?: string;
  /** Premiere distance from its season's median, in days, and whether that is unusual. */
  offset?: number;
  outlier?: boolean;
};
