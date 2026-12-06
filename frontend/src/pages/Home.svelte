<script lang="ts">
  // Extracted original App.svelte content
import SeasonSelect from '../components/SeasonSelect.svelte';
import AnimeGrid from '../components/AnimeGridTranslate.svelte';
import WatchListSidebar from '../components/WatchListSidebar.svelte';
import SkeletonGrid from '../components/SkeletonGrid.svelte';
import ShowPopup from '../components/ShowPopup.svelte';
import RankingExpanded from '../components/RankingExpanded.svelte';
import { authToken, userName } from '../stores/auth';
import { seasonYear } from '../stores/season';
import { get } from 'svelte/store';
import { onMount, tick } from 'svelte';

import type { Season } from '../stores/season';
import { nextSeasonInfo } from '../stores/season';
import { apiFetch, apiJson, QUICK, SEASON } from '../lib/remote';
import { options } from '../stores/options';


  // ------------------------------------------------------------------
  // Shared season/year state
  // ------------------------------------------------------------------

  let season: Season = get(seasonYear).season;
  let year: number = get(seasonYear).year;

  // Update global store whenever the local selection changes
  let _lastKey = `${season}-${year}`;
  $: {
    const key = `${season}-${year}`;
    if (key !== _lastKey) {
      _lastKey = key;
      seasonYear.set({ season, year });
    }
  }

  // ------------------------------------------------------------------
  // Countdown to next season (derived from the local clock - see nextSeasonInfo)
  // ------------------------------------------------------------------

  let daysUntilNext: number | null = null;
  let nextSeasonLabel: string = '';

  async function updateCountdown() {
    // AniList recently started to enforce stricter CORS checks which breaks
    // the direct client-side call we used previously.  Instead of attempting
    // the remote fetch (and spamming the console with 400 errors when it
    // fails) we now derive the countdown purely from the browser’s local
    // date.  This is *good enough* for the motivational banner shown on the
    // home page and avoids an otherwise unnecessary network round-trip.

    const today = new Date();
    const curSeason = ((): Season => {
      const m = today.getMonth();
      if (m <= 2) return 'WINTER';
      if (m <= 5) return 'SPRING';
      if (m <= 8) return 'SUMMER';
      return 'FALL';
    })();

    const curYear = today.getFullYear();
    const next = nextSeasonInfo(curSeason, curYear);
    const msPerDay = 86_400_000;
    daysUntilNext = Math.max(0, Math.ceil((next.starts.getTime() - today.getTime()) / msPerDay));
    nextSeasonLabel = `${next.season} ${next.year}`;
    }

  onMount(updateCountdown);

  let anime: any[] = [];
  let prevSeasonAnime: any[] = [];

  // Pre-fetch English sub status for all trailers. Populated after each season load.
  let prefetchedSubs = new Map<string, boolean>();
  // True once the batch has returned - the trailer player uses this to skip the 150ms
  // precheck race for videos not in the map (batch already said: no English CC).
  let prefetchComplete = false;
  // Incremented on every prefetch call; stale responses are discarded when they
  // don't match the latest ID (prevents rapid season-switching race condition).
  let _prefetchReqId = 0;

  /**
   * Server cap on `/api/translate/check-batch`, mirrored here so we chunk
   * instead of being silently truncated.
   *
   * This used to send every id in one request - 126 on a full season - and the
   * route does `.slice(0, 100)`. The tail was dropped with no error, so those
   * shows never learned they had English CC and each one started an
   * unnecessary Whisper translation when opened. Measured: 6 of the 26 dropped
   * ids had `hasEnglishSubs=1` already recorded in the DB.
   */
  const CHECK_BATCH_MAX = 100;

  function prefetchSubtitleStatus(current: any[], prev: any[]) {
    const reqId = ++_prefetchReqId;
    prefetchComplete = false;
    const ids = [...current, ...prev]
      .filter(a => a.trailer?.site === 'youtube')
      .map(a => a.trailer.id as string);
    if (ids.length === 0) { prefetchComplete = true; return; }

    const chunks: string[][] = [];
    for (let i = 0; i < ids.length; i += CHECK_BATCH_MAX) {
      chunks.push(ids.slice(i, i + CHECK_BATCH_MAX));
    }
    Promise.all(
      chunks.map(chunk =>
        apiJson<Record<string, boolean>>(`/api/translate/check-batch?videoIds=${chunk.join(',')}`,
          undefined, { timeoutMs: QUICK, label: 'check-batch' })
      )
    )
      .then((parts) => {
        // The staleness guard covers the whole set, not each chunk: a season
        // switch mid-flight must discard every part, or the map ends up a mix
        // of two seasons.
        if (reqId !== _prefetchReqId) return;
        prefetchedSubs = new Map(parts.flatMap(p => Object.entries(p)));
        prefetchComplete = true;
      })
      .catch((err) => {
        if (reqId !== _prefetchReqId) return;
        console.warn('[translate] check-batch failed, falling back to per-video checks:', err);
        prefetchComplete = true;
      });
  }

  $: tvAnime = anime.filter((a) => a.format === 'TV');
  $: tvShorts = anime.filter((a) => a.format === 'TV_SHORT');
  $: movies = anime.filter((a) => a.format === 'MOVIE');
  $: ovaOnaSpecial = anime.filter((a) => ['OVA', 'ONA', 'SPECIAL'].includes(a.format));

  $: leftovers = prevSeasonAnime.filter(
    (a) => a.format === 'TV' && a.status === 'RELEASING'
  );
  // Search query for filtering by title variants or user's custom names
  let searchQuery: string = '';

  $: tvAnimeFiltered = tvAnime.filter((a) => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return true;
    const t = a.title;
    // Match official titles
    if ([t.english, t.romaji, t.native].some(ts => ts?.toLowerCase().includes(q))) {
      return true;
    }
    // Match user's custom name if present in watchList
    const entry = watchListByMediaId.get(a.id);
    return entry?.customName?.toLowerCase().includes(q) ?? false;
  });

  $: tvShortsFiltered = tvShorts.filter((a) => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return true;
    const t = a.title;
    if ([t.english, t.romaji, t.native].some(ts => ts?.toLowerCase().includes(q))) {
      return true;
    }
    const entry = watchListByMediaId.get(a.id);
    return entry?.customName?.toLowerCase().includes(q) ?? false;
  });

  $: leftoversFiltered = leftovers.filter((a) => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return true;
    const t = a.title;
    if ([t.english, t.romaji, t.native].some(ts => ts?.toLowerCase().includes(q))) {
      return true;
    }
    const entry = watchListByMediaId.get(a.id);
    return entry?.customName?.toLowerCase().includes(q) ?? false;
  });

  $: ovaOnaSpecialFiltered = ovaOnaSpecial.filter((a) => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return true;
    const t = a.title;
    if ([t.english, t.romaji, t.native].some(ts => ts?.toLowerCase().includes(q))) {
      return true;
    }
    const entry = watchListByMediaId.get(a.id);
    return entry?.customName?.toLowerCase().includes(q) ?? false;
  });

  $: moviesFiltered = movies.filter((a) => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return true;
    const t = a.title;
    if ([t.english, t.romaji, t.native].some(ts => ts?.toLowerCase().includes(q))) {
      return true;
    }
    const entry = watchListByMediaId.get(a.id);
    return entry?.customName?.toLowerCase().includes(q) ?? false;
  });

  // Per-section loading: the current-season sections and the Leftovers
  // section each render as soon as their own fetch lands (no all-or-nothing
  // spinner). Errors are also per-section so one failed fetch doesn't blank
  // the other.
  let loadingMain = false;
  let loadingLeftovers = false;
  let errorMain = false;
  let errorLeftovers = false;
  let hideSequels = false;
  let hideInList = false;
let autoRename = false;
  // Hide adult (18+) content
  let hideAdult = true;

  // "Catch up on another user's ratings" filter - shows only trailers the
  // selected user has watched that the current user hasn't. Auto-disables
  // the three hide filters while active and restores them when deactivated.
  let catchUpMode = false;
  let catchUpUser: string | null = null;
  let availableCatchUpUsers: string[] = [];
  let otherUserRatedIds: Set<number> = new Set();
  let savedFilters: { hideSequels: boolean; hideInList: boolean; hideAdult: boolean } | null = null;

  // Persist user preferences in localStorage per user
  function prefsKey(user: string | null): string {
    return user ? `prefs-${user}` : 'prefs-guest';
  }

  /**
   * Whether the My List sidebar starts collapsed. Below `sm` the sidebar is
   * full-width, so an open one hides the whole grid - default to collapsed
   * there, and let a stored choice override it on any screen size.
   */
  let sidebarCollapsed = typeof window !== 'undefined' && window.innerWidth < 640;

  function loadPrefs(user: string | null) {
    try {
      const raw = localStorage.getItem(prefsKey(user));
      if (raw) {
        const obj = JSON.parse(raw);
        hideSequels = obj.hideSequels ?? hideSequels;
        hideInList = obj.hideInList ?? hideInList;
        autoRename = obj.autoRename ?? autoRename;
        hideAdult = obj.hideAdult ?? hideAdult;
        catchUpMode = obj.catchUpMode ?? false;
        catchUpUser = obj.catchUpUser ?? null;
        savedFilters = obj.savedFilters ?? null;
        // Only honour a stored value; absent means "use the width default"
        // rather than "open", so existing users on phones aren't handed the
        // full-screen sidebar just because they have an older prefs blob.
        if (typeof obj.sidebarCollapsed === 'boolean') sidebarCollapsed = obj.sidebarCollapsed;
      }
    } catch {}
  }

  /**
   * True once the user has actually toggled the sidebar. Only then may the state
   * be persisted: auto-saving the width default recorded a plain desktop visit
   * as "chose expanded", and the next phone load honoured that over the
   * small-screen default - the full-screen-sidebar bug, back for anyone who had
   * ever loaded Home on a desktop first.
   *
   * This is set by `onSidebarCollapse` below, from an event the sidebar
   * dispatches on the click. It used to be *inferred*, by diffing
   * `sidebarCollapsed` against its previous value in a reactive block, and that
   * was wrong whenever a stored value disagreed with the width default:
   *
   *   - the detector runs BEFORE `loadPrefs` (Svelte only reorders a reactive
   *     block when another block syntactically assigns one of its dependencies,
   *     and nothing assigns `sidebarCollapsed` outside a plain function), so it
   *     latched the width default;
   *   - `loadPrefs` then applied the stored value, and its `$$invalidate` could
   *     not re-run the detector - during the first pass `ready` is still false so
   *     nothing is marked dirty, and in a later pass `make_dirty` is reached from
   *     inside `$$.update()` and only ORs the bit without scheduling another
   *     pass.
   *
   * So on a phone with `sidebarCollapsed: false` stored, the detector held `true`
   * while the real value was `false`; tapping Hide made them agree, the diff saw
   * no change, and `savePrefs` rewrote the stored `false` - every load put the
   * full-screen sidebar back. Recording the choice where it happens removes the
   * ordering dependency instead of reshuffling it.
   */
  let sidebarChoiceMade = false;

  function onSidebarCollapse(next: boolean) {
    // Take the value from the event rather than reading the bound variable, so
    // this does not depend on when `bind:collapsed` flushes either.
    sidebarCollapsed = next;
    sidebarChoiceMade = true;
    savePrefs($userName);
  }

  function savePrefs(user: string | null) {
    try {
      const obj: Record<string, unknown> = {
        hideSequels, hideInList, autoRename, hideAdult, catchUpMode, catchUpUser, savedFilters,
      };
      if (sidebarChoiceMade) {
        obj.sidebarCollapsed = sidebarCollapsed;
      } else {
        // Carry an earlier session's explicit choice through untouched rather
        // than dropping it - this function rewrites the whole blob.
        const raw = localStorage.getItem(prefsKey(user));
        const prev = raw ? JSON.parse(raw) : null;
        if (prev && typeof prev.sidebarCollapsed === 'boolean') {
          obj.sidebarCollapsed = prev.sidebarCollapsed;
        }
      }
      localStorage.setItem(prefsKey(user), JSON.stringify(obj));
    } catch {}
  }

  // Load on mount and whenever user logs in/out
  onMount(() => loadPrefs($userName));

  $: if ($userName) {
    // Whenever the logged in user changes, reload prefs
    loadPrefs($userName);
  }

  // If not logged in, force Hide-in-MyList off (no list available)
  $: if (!$authToken) hideInList = false;

  // When user logs out clear any previously loaded list so grid no longer
  // shows greyed-out items.  (watchList is only fetched when a valid token is
  // present, therefore stale entries would otherwise stick around.)
  $: if (!$authToken && watchList.length) {
    watchList = [];
  }

  // Save whenever any preference changes (and user is logged in)
  $: if ($userName) {
    // dependencies
    hideSequels;
    hideInList;
    autoRename;
    hideAdult;
    catchUpMode;
    catchUpUser;
    savedFilters;
    sidebarCollapsed;
    savePrefs($userName);
  }

  // Toggle catch-up mode: when turning ON, save current filters and disable them.
  // When turning OFF, restore them.
  let _lastCatchUp = false;
  $: {
    if (catchUpMode !== _lastCatchUp) {
      if (catchUpMode) {
        savedFilters = { hideSequels, hideInList, hideAdult };
        hideSequels = false;
        hideInList = false;
        hideAdult = false;
      } else if (savedFilters) {
        hideSequels = savedFilters.hideSequels;
        hideInList = savedFilters.hideInList;
        hideAdult = savedFilters.hideAdult;
        savedFilters = null;
      }
      _lastCatchUp = catchUpMode;
    }
  }

  // Force catch-up off when not logged in (can't compare against anything)
  $: if (!$userName && catchUpMode) {
    catchUpMode = false;
    catchUpUser = null;
  }

  // The season-change block below is keyed on season+year only, so it would not
  // re-fetch on login - and `fetchCatchUpUsers` now skips guests. Pick the list
  // up when a user appears. Keyed on the name rather than on the list being
  // empty, because a season legitimately has no other users and comparing a
  // fresh array each pass would re-fire forever.
  let _catchUpFetchedFor: string | null = null;
  $: if ($userName && _catchUpFetchedFor !== $userName) {
    _catchUpFetchedFor = $userName;
    fetchCatchUpUsers();
  }

  // Fetch users who have rated trailers in current season/year
  async function fetchCatchUpUsers(): Promise<void> {
    // Catch-up is login-only (the reactive block above forces it off for a
    // guest), so asking for the user list while logged out spent a request on
    // the 60/min public limiter to populate a picker that is never shown.
    if (!$userName) {
      availableCatchUpUsers = [];
      return;
    }
    try {
      const res = await apiFetch(`/api/list/users-with-ratings?season=${season}&year=${year}`,
        undefined, { timeoutMs: QUICK, label: 'catch-up users' });
      if (res.ok) {
        let users: string[] = await res.json();
        if ($userName) users = users.filter((u) => u !== $userName);
        availableCatchUpUsers = users;
        // Clear selection if the previously-selected user isn't in this season
        if (catchUpUser && !users.includes(catchUpUser)) {
          catchUpUser = null;
        }
      }
    } catch (err) {
      console.error('Failed to fetch catch-up users:', err);
      availableCatchUpUsers = [];
    }
  }

  // Fetch the selected user's rated mediaIds for current season/year
  async function fetchOtherUserRatings(): Promise<void> {
    if (!catchUpUser) {
      otherUserRatedIds = new Set();
      return;
    }
    try {
      const url = `/api/list/user-ratings?username=${encodeURIComponent(catchUpUser)}&season=${season}&year=${year}`;
      const res = await apiFetch(url, undefined, { timeoutMs: QUICK, label: 'catch-up ratings' });
      if (res.ok) {
        const ids: number[] = await res.json();
        otherUserRatedIds = new Set(ids);
      }
    } catch (err) {
      console.error('Failed to fetch other user ratings:', err);
      otherUserRatedIds = new Set();
    }
  }

  // Re-fetch when selection changes
  $: {
    catchUpUser;
    season;
    year;
    fetchOtherUserRatings();
  }

  // watch list state
  let watchList: any[] = [];

  /** The show in the pop-up. Its own object, not a card: Add can hide the card. */
  let openShow: any = null;
  /**
   * False only when the trailer thumbnail opened the pop-up: that way in plays
   * the trailer (the autoplay option); every other way puts the cursor in the
   * name box, its name selected, and the trailer waits (the owner's rule).
   */
  let popupForNaming = false;

  /** The trailer thumbnail: the show, playing. */
  function openPopup(show: any) {
    popupForNaming = false;
    openShow = show;
  }

  /**
   * Every other way in - the cover, a My List row (double-click or Enter), the
   * expanded ranking, a show just added with Prompt rename on. The show's own
   * pop-up may already be open, so the cursor is put there directly rather
   * than only on opening.
   */
  async function openToName(show: any) {
    if (!show) return;
    popupForNaming = true;
    openShow = shownById.get(show.id) ?? show;
    await tick();
    popupRef?.focusNameBox();
  }

  function removeOpenShow() {
    if (!openShow) return;
    sidebarRef?.removeShow(openShow.id);
  }

  function closePopup() {
    closeDrawerOverShow(false);
    openShow = null;
    popupForNaming = false;
  }

  $: openEntry = openShow ? watchList.find((w) => w.mediaId === openShow.id) ?? null : null;
  /**
   * The show being placed: the open show, whenever it is in My List, however
   * the pop-up was opened - so its row always has the arrows (the owner's
   * rule). Add puts it there; closing or opening another show ends it.
   */
  $: placingId = openEntry ? openShow.id : null;
  $: openRank = openShow ? (() => {
    const i = sidebarList.findIndex((a: any) => a.id === openShow.id);
    return i >= 0 ? i + 1 : null;
  })() : null;

  /**
   * Up/Down move the show being placed while the pop-up is open - except while
   * typing (the name box, the search) and while focus is in the trailer, where
   * the keys belong to what has focus.
   */
  function handlePlacingKey(e: KeyboardEvent) {
    if (rankExpanded && e.key === 'Escape' && !document.fullscreenElement) {
      collapseRanking();
      return;
    }
    if (placingId == null) return;
    if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return;
    const el = document.activeElement as HTMLElement | null;
    if (el && (el.closest('input, textarea, select, [contenteditable]') || el.tagName === 'IFRAME')) return;
    e.preventDefault();
    sidebarRef?.nudge(e.key === 'ArrowUp' ? -1 : 1);
  }

  /**
   * The pop-up's show into My List with the name typed for it - by Add, Enter,
   * or a click on a My List row (click-to-add, which the name box knows
   * nothing about).
   */
  function addOpenShow(at: number | 'TOP' | 'BOTTOM') {
    if (!openShow || !sidebarRef) return;
    sidebarRef.addShow(openShow, at, popupRef?.typedName());
  }

  function addFromPopup() {
    if (!openShow) return;
    addOpenShow($options.addToListAt);
    // On a phone the sheet covers My List, so Add brings the list over it with
    // the show already being placed - as Randomize's Rank it does.
    if (viewportWidth < 640) {
      pausedByAdd = popupRef?.pauseTrailer() ?? false;
      drawerWasCollapsed = sidebarCollapsed;
      sidebarCollapsed = false;
      overShow = true;
    }
  }

  /** My List opened over the phone sheet by Add (see `addFromPopup`). */
  let overShow = false;
  let pausedByAdd = false;
  let drawerWasCollapsed = true;

  /** Back to the show: the list goes back to however the viewer left it, and nothing is saved as their choice. */
  function closeDrawerOverShow(resume: boolean) {
    if (!overShow) return;
    overShow = false;
    sidebarCollapsed = drawerWasCollapsed;
    if (resume && pausedByAdd) popupRef?.resumeTrailer();
    pausedByAdd = false;
  }
  /** My List's Expand: the whole list over the grid area, beside the list itself. */
  let rankExpanded = false;
  /** Only what Expand paused is resumed by Collapse - never a trailer the viewer paused. */
  let pausedByExpand = false;
  let popupRef: any;

  function openRanking() {
    pausedByExpand = popupRef?.pauseTrailer() ?? false;
    rankExpanded = true;
  }

  function collapseRanking() {
    if (pausedByExpand) popupRef?.resumeTrailer();
    dropRanking();
  }

  /** Shut the expanded ranking without resuming anything: another show is opening, or the season changed. */
  function dropRanking() {
    rankExpanded = false;
    pausedByExpand = false;
  }

  /** The big view emits the new id order; entries it could not draw keep their place at the end, as in `mergeSidebarUpdate`. */
  function applyExpandedOrder(ids: number[]) {
    const byId = new Map(watchList.map((w) => [w.mediaId, w]));
    const shown = new Set(ids);
    watchList = [
      ...ids.map((id) => byId.get(id)).filter(Boolean),
      ...watchList.filter((w) => !shown.has(w.mediaId))
    ];
    queueListSave();
  }

  function viewFromRanking(show: any) {
    if (show?.id === openShow?.id) collapseRanking();
    else {
      dropRanking();
      openToName(show);
    }
  }
  let sidebarWidth = 0;
  let viewportWidth = typeof window !== 'undefined' ? window.innerWidth : 0;
  // From sm up My List is a fixed column on the right; below it, a drawer.
  $: listInset = $authToken && viewportWidth >= 640 ? sidebarWidth : 0;

  let sidebarRef: any;

  // The five grid sections differ only in which shows they hold.
  $: gridProps = {
    hideSequels, hideInList, hideAdult, watchedIds, inListIds, otherUserRatedIds,
    catchUpMode: catchUpMode && catchUpUser != null,
    beforeListWrite: settleListSave
  };
  const onGridOpen = (e: CustomEvent) => openPopup(e.detail);
  const onGridOpenName = (e: CustomEvent) => openToName(e.detail);
  const onGridWatched = () => fetchList();
  /** A card's own button added its show on the server; with Prompt rename on, it opens to be named. */
  async function onGridAdded(e: CustomEvent) {
    await fetchList();
    if (autoRename) openToName(e.detail);
  }

  // Resolved against Leftovers too: an entry added from that section is stored
  // in THIS season's list, and looking it up in `anime` alone made it invisible
  // in the sidebar - and then deleted by the next sidebar edit, which saves only
  // what the sidebar shows (see `mergeSidebarUpdate`).
  $: shownById = new Map([...prevSeasonAnime, ...anime].map((a) => [a.id, a]));
  $: sidebarList = watchList
    .map((w) => {
      const a = shownById.get(w.mediaId);
      return a
        ? {
            ...a,
            customName: w.customName ?? null,
            watchedAt: w.watchedAt ?? null,
            watched: w.watched ?? Boolean(w.watchedAt)
          }
        : null;
    })
    .filter(Boolean);
  /**
   * The sidebar reports only the entries it renders, and `PUT /api/list`
   * REPLACES the season - so an entry the sidebar could not resolve (the
   * season's grid still loading, a fetch that failed, a show that is in
   * neither section) would be deleted by any reorder or rename. Keep those.
   */
  function mergeSidebarUpdate(current: any[], visible: any[]): any[] {
    const rendered = new Set(sidebarList.map((a: any) => a.id));
    // Never keep what `visible` already carries: `sidebarList` lags a show the
    // sidebar has only just added, and a show sent twice is a PUT the server
    // refuses.
    const sent = new Set(visible.map((v) => v.mediaId));
    const kept = current.filter((w) => !rendered.has(w.mediaId) && !sent.has(w.mediaId));
    return [...visible, ...kept];
  }

  // True once THIS season's list has loaded. Until then the sidebar is showing
  // nothing (or, before the reset below, the previous season's list under the
  // new season's heading), and a save would write that into the new season.
  let listLanded = false;
  /**
   * Shown above the grid. A list that failed to load looks exactly like an
   * empty one, and while it is unloaded every sidebar edit is skipped (see
   * `saveList`) - so without this, edits vanished with only a console line.
   * 'save' is the other half: the change is on screen but not on the server.
   */
  let listError: 'load' | 'save' | null = null;

  /**
   * PUT a season's whole list - this season's unless `target` names another
   * (a save still waiting when the season changed belongs to the old one).
   */
  async function saveList(target?: { season: Season; year: number; list: any[] }) {
    if (!$authToken) return;
    if (!target && !listLanded) {
      console.warn("[Home] saveList skipped - this season's list has not loaded yet");
      return;
    }
    const t = target ?? { season, year, list: watchList };
    const payload = t.list.map(({ mediaId, customName, watchedAt }) => ({ mediaId, customName, watchedAt }));

    try {
      // No retry: a PUT that timed out may still have landed, and the next
      // edit sends the whole list again anyway.
      const res = await apiFetch('/api/list', {
        method: 'PUT',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${$authToken}`
        },
        body: JSON.stringify({ season: t.season, year: t.year, items: payload })
      }, { timeoutMs: QUICK, retries: 0, label: 'save list' });
      if (res.status === 401) {
        // Expired/invalid token: clear auth so the UI reflects logged-out state.
        authToken.set(null);
        userName.set(null);
        return;
      }
      // apiFetch already throws on a 5xx; this sends a 4xx the same way.
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      if (listError === 'save') listError = null;
    } catch (err) {
      console.error('[Home] saveList failed', err);
      listError = 'save';
    }
  }


  /**
   * Save My List soon, once. The PUT is the whole season, so saving on every
   * edit would turn a held arrow key or a quick double drag into a burst of
   * them, against the per-IP `generalLimiter` the whole group shares.
   * Debounced 400 ms and never two in flight: whatever is in `watchList` when
   * the timer fires is what goes, so the latest order always wins.
   */
  const LIST_SAVE_DEBOUNCE_MS = 400;
  let _listSaveTimer: ReturnType<typeof setTimeout> | null = null;
  let _listSaving = false;
  let _listSavePending = false;

  function queueListSave(): void {
    if (_listSaveTimer) clearTimeout(_listSaveTimer);
    _listSaveTimer = setTimeout(flushListSave, LIST_SAVE_DEBOUNCE_MS);
  }

  async function flushListSave(): Promise<void> {
    _listSaveTimer = null;
    if (_listSaving) { _listSavePending = true; return; }
    _listSaving = true;
    try {
      await saveList();
    } finally {
      _listSaving = false;
      if (_listSavePending) {
        _listSavePending = false;
        flushListSave();
      }
    }
  }

  /**
   * Send any waiting My List edit now and wait until no save is running. The
   * grid's card buttons call this before they write: they PATCH, then re-read
   * the list, and a save still waiting out its debounce would either be
   * overwritten by that re-read or, built from the old list, delete their show.
   */
  async function settleListSave(): Promise<void> {
    if (_listSaveTimer) {
      clearTimeout(_listSaveTimer);
      await flushListSave();
    }
    while (_listSaving) await new Promise((r) => setTimeout(r, 50));
  }

  function prevSeasonYear(s: Season, y: number): { season: Season; year: number } {
    const order: Season[] = ['WINTER', 'SPRING', 'SUMMER', 'FALL'];
    const idx = order.indexOf(s);
    if (idx === 0) return { season: 'FALL', year: y - 1 };
    return { season: order[idx - 1], year: y };
  }

  // Discard stale responses when the user switches seasons mid-flight.
  let _mainReqId = 0;
  let _leftoversReqId = 0;
  let _mainLanded = false;

  async function fetchMainSeason() {
    const reqId = ++_mainReqId;
    loadingMain = true;
    errorMain = false;
    _mainLanded = false; // this season's list isn't in yet
    try {
      // A cold season can take minutes under AniList rate-limiting (see SEASON).
      const res = await apiFetch(`/api/anime?season=${season}&year=${year}`, undefined,
        { timeoutMs: SEASON, retries: 1, label: 'home season' });
      if (reqId !== _mainReqId) return;
      // Only assign on a successful array response. On an API error the body
      // is { error, code }; assigning that to `anime` makes the reactive
      // `anime.filter(...)` blocks throw and blank the page.
      const data = res.ok ? await res.json() : null;
      if (reqId !== _mainReqId) return;
      if (Array.isArray(data)) {
        anime = data;
        _mainLanded = true;
        // Fire the subtitle prefetch as soon as the main season is in - the
        // leftovers call re-runs it with both lists when it lands.
        prefetchSubtitleStatus(anime, prevSeasonAnime);
      } else {
        errorMain = true;
      }
    } catch (e) {
      if (reqId !== _mainReqId) return;
      console.error('[Home] main season fetch failed', e);
      errorMain = true;
    } finally {
      if (reqId === _mainReqId) {
        loadingMain = false;
        if ($authToken) fetchList();
      }
    }
  }

  async function fetchLeftovers() {
    const reqId = ++_leftoversReqId;
    loadingLeftovers = true;
    errorLeftovers = false;
    try {
      const prev = prevSeasonYear(season, year);
      const res = await apiFetch(`/api/anime?season=${prev.season}&year=${prev.year}&format=TV`,
        undefined, { timeoutMs: SEASON, retries: 1, label: 'home leftovers' });
      if (reqId !== _leftoversReqId) return;
      const data = res.ok ? await res.json() : null;
      if (reqId !== _leftoversReqId) return;
      if (Array.isArray(data)) {
        prevSeasonAnime = data;
        // Only once the main season is in: leftovers often lands first, and
        // prefetching then would pass the *previous* season's `anime` array.
        if (_mainLanded) prefetchSubtitleStatus(anime, prevSeasonAnime);
      } else {
        errorLeftovers = true;
      }
    } catch (e) {
      if (reqId !== _leftoversReqId) return;
      console.error('[Home] leftovers fetch failed', e);
      errorLeftovers = true;
    } finally {
      if (reqId === _leftoversReqId) loadingLeftovers = false;
    }
  }

  function fetchAnime() {
    // Two independent fetches - each section renders as soon as its own
    // data arrives.
    fetchMainSeason();
    fetchLeftovers();
  }

  async function fetchList(): Promise<void> {
    if (!$authToken) return;
    const key = `${season}-${year}`;
    try {
      const res = await apiFetch(`/api/list?season=${season}&year=${year}`, {
        headers: { Authorization: `Bearer ${$authToken}` }
      }, { timeoutMs: QUICK, label: 'my list' });
      if (key !== `${season}-${year}`) return; // the season changed mid-flight
      if (res.status === 401) {
        // Invalid or expired token: clear auth and exit
        authToken.set(null);
        userName.set(null);
        return;
      }
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      if (key !== `${season}-${year}`) return;
      watchList = data;
      listLanded = true;
      listError = null;
    } catch (err) {
      if (key !== `${season}-${year}`) return;
      console.error('[Home] my list fetch failed', err);
      // A list that did land stays editable; only a never-loaded one is fatal.
      if (!listLanded) listError = 'load';
    }
  }

  /**
   * Every filtered section is empty while both fetches have finished and at
   * least one of them returned something. Distinguishes "your search/filters
   * matched nothing" from "this season is still loading" and from "the fetch
   * failed" (which has its own per-section error + Retry).
   */
  $: noMatches =
    !loadingMain && !loadingLeftovers && !errorMain && !errorLeftovers &&
    (anime.length > 0 || prevSeasonAnime.length > 0) &&
    tvAnimeFiltered.length === 0 &&
    tvShortsFiltered.length === 0 &&
    leftoversFiltered.length === 0 &&
    ovaOnaSpecialFiltered.length === 0 &&
    moviesFiltered.length === 0;

  $: inListIds = new Set(watchList.map((w) => w.mediaId));
  // Map for O(1) custom-name lookup during search filtering
  $: watchListByMediaId = new Map(watchList.map((w) => [w.mediaId, w]));

  // Set of IDs already marked as watched (watched = true or watchedAt not null)
  $: watchedIds = new Set(
    watchList.filter((w) => w.watched || w.watchedAt != null).map((w) => w.mediaId)
  );


  // Keep track of the last (season,year) combo we fetched so we only hit the
  // network when it actually changes.
  let lastSeasonYearKey: string | null = null;

  // Reactive block will run on initial mount *and* whenever season/year
  // variables change via the bound SeasonSelect component.
  $: {
    const key = `${season}-${year}`;
    if (key !== lastSeasonYearKey) {
      // An edit still waiting to save belongs to the season it was made in:
      // send it there now, before the list below is reset for the new one.
      if (_listSaveTimer && lastSeasonYearKey && listLanded) {
        clearTimeout(_listSaveTimer);
        _listSaveTimer = null;
        const [oldSeason, oldYear] = lastSeasonYearKey.split('-');
        saveList({ season: oldSeason as Season, year: Number(oldYear), list: watchList });
      }
      lastSeasonYearKey = key;
      // The open show is this season's; it must not stay open over the next.
      closePopup();
      dropRanking();
      // The previous season's list must not be shown - or saved - as this one's.
      watchList = [];
      listLanded = false;
      listError = null;
      fetchAnime(); // no debounce needed - user interaction is limited
      fetchCatchUpUsers();
    }
  }
</script>

<!-- Logged in, the grid stays centred and stops 1rem short of My List, with
     a matching margin on the left (the owner's call: mirrored). The list's
     width is measured because it varies with the window; a fixed reserve
     left a gap beside it. Logged out there is no list to mirror. -->
<main
  class="box-border w-full mx-0 px-0 sm:px-4 flex flex-col gap-4
    {$authToken ? '' : 'sm:max-w-[calc(100vw-32rem)] 2cols:sm:max-w-[calc(100vw-40rem)] sm:mx-auto'}"
  style:padding-left={listInset ? `${listInset + 16}px` : null}
  style:padding-right={listInset ? `${listInset + 16}px` : null}
>
  <!-- Main content column -->
  <div class="flex-1 flex flex-col min-w-0">
    <!-- Season / Year selector + countdown -->
    <div class="flex items-end flex-wrap gap-3">
      <SeasonSelect
        bind:season
        bind:year
        bind:hideSequels
        bind:hideInList
        bind:hideAdult
        bind:searchQuery
        bind:catchUpMode
        bind:catchUpUser
        {availableCatchUpUsers}
        showSearch={true}
        showAdultToggle={true}
        showListToggle={$authToken != null}
        showCatchUpToggle={$authToken != null}
      />
      {#if daysUntilNext != null}
        <span class="text-sm opacity-70 whitespace-nowrap">
          {daysUntilNext} day{daysUntilNext === 1 ? '' : 's'} until {nextSeasonLabel}
        </span>
      {/if}
      <!-- My List's settings, on this row rather than in the list's header,
           which they crowded (the owner's call). Both are per user: Prompt
           rename in this page's prefs, Add new shows to on the account. -->
      {#if $authToken}
        <div class="ml-auto flex items-center flex-wrap gap-x-4 gap-y-1 text-sm" data-list-settings>
          <label class="flex items-center gap-2 select-none cursor-pointer whitespace-nowrap">
            <input type="checkbox" class="checkbox checkbox-sm" bind:checked={autoRename} />
            Prompt rename when adding
          </label>
          <div class="flex items-center gap-2" data-add-at-group>
            <span id="add-at-label" class="whitespace-nowrap">Add new shows to</span>
            <div class="join" role="group" aria-labelledby="add-at-label">
              {#each [['TOP', 'Top'], ['BOTTOM', 'Bottom']] as [value, label]}
                <button
                  type="button"
                  class="join-item btn btn-xs {$options.addToListAt === value ? 'btn-primary' : 'btn-outline'}"
                  aria-pressed={$options.addToListAt === value}
                  data-add-at={value}
                  on:click={() => ($options.addToListAt = value === 'TOP' ? 'TOP' : 'BOTTOM')}
                >{label}</button>
              {/each}
            </div>
          </div>
        </div>
      {/if}
    </div>
  {#if $authToken && listError === 'load'}
    <div class="alert alert-warning mt-2" data-list-load-error>
      <span>Couldn't load My List for {season} {year}, so changes to it are paused.</span>
      <button class="btn btn-sm" on:click={fetchList}>Retry</button>
    </div>
  {:else if $authToken && listError === 'save'}
    <div class="alert alert-warning mt-2" data-list-save-error>
      <span>Your last change to My List wasn't saved.</span>
      <button class="btn btn-sm" on:click={() => saveList()}>Try again</button>
    </div>
  {/if}
  {#if loadingMain}
    <h2 class="text-2xl font-bold mt-8 mb-4">TV</h2>
    <SkeletonGrid count={6} />
  {:else if errorMain}
    <div class="alert alert-error mt-8">
      <span>Couldn't load {season} {year} - AniList may be busy.</span>
      <button class="btn btn-sm" on:click={fetchMainSeason}>Retry</button>
    </div>
  {:else}
  {#if tvAnimeFiltered.length}
      <h2 class="text-2xl font-bold mt-8 mb-4">TV</h2>
      <AnimeGrid anime={tvAnimeFiltered} {...gridProps} on:open={onGridOpen} on:openname={onGridOpenName} on:watched={onGridWatched} on:added={onGridAdded} />
    {/if}

    {#if tvShortsFiltered.length}
      <h2 class="text-2xl font-bold mt-8 mb-4">TV Short</h2>
      <AnimeGrid anime={tvShortsFiltered} {...gridProps} on:open={onGridOpen} on:openname={onGridOpenName} on:watched={onGridWatched} on:added={onGridAdded} />
    {/if}

  {/if}

  {#if loadingLeftovers}
    <h2 class="text-2xl font-bold mt-8 mb-4">Leftovers</h2>
    <SkeletonGrid count={3} />
  {:else if errorLeftovers}
    <div class="alert alert-error mt-8">
      <span>Couldn't load the Leftovers section.</span>
      <button class="btn btn-sm" on:click={fetchLeftovers}>Retry</button>
    </div>
  {:else if leftoversFiltered.length}
      <h2 class="text-2xl font-bold mt-8 mb-4">Leftovers</h2>
      <AnimeGrid anime={leftoversFiltered} {...gridProps} on:open={onGridOpen} on:openname={onGridOpenName} on:watched={onGridWatched} on:added={onGridAdded} />
    {/if}

  {#if !loadingMain && !errorMain}
    {#if ovaOnaSpecialFiltered.length}
      <h2 class="text-2xl font-bold mt-8 mb-4">OVA / ONA / Special</h2>
      <AnimeGrid anime={ovaOnaSpecialFiltered} {...gridProps} on:open={onGridOpen} on:openname={onGridOpenName} on:watched={onGridWatched} on:added={onGridAdded} />
    {/if}

    {#if moviesFiltered.length}
      <h2 class="text-2xl font-bold mt-8 mb-4">Movies</h2>
      <AnimeGrid anime={moviesFiltered} {...gridProps} on:open={onGridOpen} on:openname={onGridOpenName} on:watched={onGridWatched} on:added={onGridAdded} />
    {/if}

    <!-- Every section above is gated on `.length`, so a search matching nothing
         rendered a completely blank page - indistinguishable from "still
         loading" or "the app is broken". Only shown once both fetches have
         settled, so it can't flash during a slow load. -->
    {#if noMatches}
      <p class="text-center opacity-60 my-12" data-no-results>
        {#if searchQuery.trim()}
          No series match &ldquo;{searchQuery.trim()}&rdquo; in {season} {year}.
        {:else}
          Nothing to show - every series in {season} {year} is hidden by the filters above.
        {/if}
      </p>
    {/if}
  {/if}
  </div>

  {#if $authToken}
    <WatchListSidebar
      bind:this={sidebarRef}
      list={sidebarList}
      season={season}
      year={year}
      user={$userName}
      bind:collapsed={sidebarCollapsed}
      on:collapse={(e) => onSidebarCollapse(e.detail)}
      bind:width={sidebarWidth}
      raised={openShow != null || rankExpanded}
      {openShow}
      {placingId}
      on:addat={(e) => addOpenShow(e.detail)}
      on:expand={openRanking}
      on:added={(e) => { if (autoRename) openToName(e.detail); }}
      on:name={(e) => openToName(e.detail)}
      {overShow}
      on:closedrawer={() => closeDrawerOverShow(true)}
      on:update={(e) => {
        watchList = mergeSidebarUpdate(watchList, e.detail);
        queueListSave();
      }}
    />
  {/if}
</main>

<ShowPopup
  bind:this={popupRef}
  covered={rankExpanded}
  forNaming={popupForNaming}
  show={openShow}
  loggedIn={$authToken != null && listLanded}
  rightInset={listInset}
  {prefetchedSubs}
  {prefetchComplete}
  inList={openEntry != null}
  customName={openEntry?.customName ?? null}
  rank={openRank}
  on:close={closePopup}
  on:add={addFromPopup}
  on:remove={removeOpenShow}
  on:rename={(e) => { if (openShow) sidebarRef?.setName(openShow.id, e.detail.name); }}
/>
{#if rankExpanded && $authToken}
  <!-- Above the pop-up, beside My List: the list stays live, and placing
       arrows in either place move the same show. The dim covers the whole
       page, header included, and My List is raised above it - as the
       pop-up's: one that stopped at the list's edge left the header above it
       bright (or half as dim, over a show). -->
  <div class="hidden lg:block fixed top-0 bottom-0 left-0 z-[46] p-4" style="right: {sidebarWidth}px;">
    <div class="fixed inset-0 bg-black/70" data-rank-dim></div>
    <div class="relative h-full">
    <RankingExpanded
      list={sidebarList}
      {placingId}
      videoPaused={pausedByExpand}
      viewKey="homeRankView"
      showSpinNext={false}
      on:update={(e) => applyExpandedOrder(e.detail)}
      on:collapse={collapseRanking}
      on:view={(e) => viewFromRanking(e.detail)}
    />
    </div>
  </div>
{/if}
<svelte:window bind:innerWidth={viewportWidth} on:keydown={handlePlacingKey} />
