# Home show pop-up + My List placing - Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On Home, one click opens a show in a pop-up over the grid (trailer, description, nickname box, Add) while My List stays live beside it with Randomize-style placing, a Top/Bottom setting, click-to-add, and an expanded ranking view.

**Architecture:** The trailer player moves out of `AnimeGridTranslate.svelte` (one copy per grid section) into `TrailerPlayer.svelte`, hosted once by a new `ShowPopup.svelte` that Home owns. `WatchListSidebar.svelte` stays the single owner of list order and names: the pop-up asks it to add/rename through exported functions, and every change still flows out as its existing `update` event into Home's `mergeSidebarUpdate`, now saved through a debounced, one-at-a-time `queueListSave`. Placing reuses `lib/rankPlacement.ts` and Randomize's visuals; `RankingExpanded.svelte` is generalised and mounted on Home.

**Tech Stack:** Svelte 4 + Vite + Tailwind/DaisyUI, Express + Prisma/SQLite (raw-SQL schema), node --test (frontend unit), Playwright (`tools/tests/test_ui_interactions.py`), `tools/tests/mutation_audit.py`.

**Spec:** `docs/superpowers/specs/2026-12-04-home-show-popup-design.md`

## Global Constraints

- Logged-in users only for every list control; a guest still gets the pop-up with the trailer and description, no name box, no Add.
- The grid stays home base. No "Next show" button.
- Pop-up covers everything LEFT of My List, never My List itself; X, Escape (not while `document.fullscreenElement`), or a click on the dimmed area closes it.
- Keep every existing path working: drag from grid, drag to reorder, double-click/Enter rename dialog, "watched trailer" (still adds at bottom), "watched 1st ep", share as image, phone collapse.
- Keep these test handles: `button:has(img[src*="ytimg.com"])` opens the trailer; exactly one `button[aria-label="Close trailer"]`; the player wrapper keeps class `sc-player`; `button[title="Fullscreen"]`; `[data-translation-error]`; `[data-list-row]`; `#watchlist-custom-name` (the dialog).
- Setting: `Settings.addToListAt` TEXT NOT NULL DEFAULT `'BOTTOM'`, values `TOP` | `BOTTOM`; store key `addToListAt`.
- Saves: `queueListSave` debounce **400 ms**, one request in flight, latest list wins.
- Expanded-ranking view key on Home: `homeRankView` (Randomize keeps `randomizeRankView`).
- ASCII only in code, comments and docs (HTML entities for glyphs).
- **Browser tests must never make the dev backend download from YouTube**: every new UI flow routes `**/api/translate/stream*` and `**/api/translate/check*` to stubs (as flow 22 does), and opens a trailer at most once per flow. The YouTube iframe itself is fine.
- No `git commit`/`git push` without the owner saying so; commit steps below are where a commit WOULD go - ask first.

## Review Focus

1. **The open show leaves the grid on Add** (Hide in My List on): the pop-up must keep showing it - it holds its own `show` object, not a card reference. Test in Task 5.
2. **Arrow keys while typing a nickname** must edit text, not move the show. Test in Task 6.
3. **A season change or list reload while the pop-up is open** must close it and end placing, never save into the new season. Test in Task 5.
4. **Holding an arrow key** must not send one PUT per press (production limit 120/min per IP, shared by the group). Test in Task 4.
5. **Leftovers show opened in the pop-up and added** must land in this season's list and survive the next edit (flow 44's invariant). Test in Task 5.

---

### Task 1: Measure the layout baseline (no code)

**Files:** none (results go in the task report to the owner).

- [ ] **Step 1:** `py -3.13 tools/tests/kill_stale.py`, then start `cd backend && npm run dev` and `cd frontend && npm run dev` (background, output to task output).
- [ ] **Step 2:** Log in with a test account in Playwright; on Home at 375x667, 768x1024, 1024x768, 1366x768, 1920x1080 record via `browser_evaluate`: `main` width, grid column count, `aside` left/width, area left of the aside (`aside.getBoundingClientRect().left`), and anything with `scrollWidth > clientWidth`.
- [ ] **Step 3:** Report the table to the owner. Anything broken today becomes an explicit item in Task 8, not a silent fix.

### Task 2: `insertAt` in rankPlacement

**Files:**
- Modify: `frontend/src/lib/rankPlacement.ts`
- Test: `frontend/tests/rankPlacement.test.ts`

**Interfaces:**
- Produces: `insertAt<T>(list: T[], item: T, index: number): T[]` - returns a new array with `item` in front of what is now at `index`; `index` clamped to `[0, list.length]`; input never mutated.

- [ ] **Step 1: Failing tests** in `rankPlacement.test.ts`:
  - `insertAt(abcd, 'x', 0)` -> `['x','a','b','c','d']` (top)
  - `insertAt(abcd, 'x', 4)` -> `[...abcd,'x']` (bottom)
  - `insertAt(abcd, 'x', 2)` -> `['a','b','x','c','d']` (in front of row 2, the click-to-add case)
  - `insertAt(abcd, 'x', -3)` -> top; `insertAt(abcd, 'x', 99)` -> bottom
  - input not mutated
- [ ] **Step 2:** `npm --prefix frontend run test:unit` -> FAIL (`insertAt` not exported).
- [ ] **Step 3:** Implement `insertAt`; update the file header comment (it is no longer Randomize-only).
- [ ] **Step 4:** `npm --prefix frontend run test:unit` -> PASS.
- [ ] **Step 5:** Mutation row in `mutation_audit.py` (`path=RANK_LIB`, `test=T_FE_UNIT`): clamp upper bound to `list.length - 1`; `expect` a substring of the bottom-insert assertion message. Run `py -3.13 -u tools/tests/mutation_audit.py --only <n>` -> CAUGHT.
- [ ] **Step 6:** Commit point (ask).

### Task 3: `addToListAt` setting (backend + store)

**Files:**
- Modify: `backend/prisma/schema.prisma` (Settings), `backend/src/index.ts` (CREATE TABLE + column migration beside `addWatchedTo`), `backend/src/routes/options.ts` (DEFAULT_OPTIONS, PUT destructure, validate `TOP|BOTTOM` else `'BOTTOM'`, raw UPDATE), `frontend/src/stores/options.ts` (`Options.addToListAt: AddWatchedPosition`, default `'BOTTOM'`)
- Test: `tools/tests/test_api_smoke.py` (the options round-trip that already sends `addWatchedTo`)

**Interfaces:**
- Produces: `$options.addToListAt: 'TOP' | 'BOTTOM'`, persisted per account via `/api/options`, localStorage for guests (existing store mechanics).

- [ ] **Step 1: Failing test:** extend the options round-trip in `test_api_smoke.py` to PUT `addToListAt: "TOP"` and assert GET returns `"TOP"`; PUT `"SIDEWAYS"` and assert stored `"BOTTOM"`.
- [ ] **Step 2:** Run `py -3.13 -u tools/tests/test_api_smoke.py` -> FAIL at that step.
- [ ] **Step 3:** Implement the four files. `npx prisma generate` (see root CLAUDE.md Troubleshooting if EPERM). Restart the dev backend.
- [ ] **Step 4:** Re-run -> PASS; `cd backend && npx tsc --noEmit` clean.
- [ ] **Step 5:** Mutation row: drop `addToListAt` from the raw UPDATE (`test=T_SMOKE`). Run it against a freshly restarted backend -> CAUGHT. Restart the backend again after.
- [ ] **Step 6:** Commit point (ask).

### Task 4: Extract `TrailerPlayer`, host `ShowPopup` shell on Home, `queueListSave`

Behaviour-preserving move plus the new host. After this task the trailer opens in the pop-up frame (left of My List), and nothing else is new yet.

**Files:**
- Create: `frontend/src/components/TrailerPlayer.svelte` - moved verbatim from `AnimeGridTranslate.svelte`: translation/subtitle state, `openModal` body (renamed `start()` and run `onMount`), `startTranslation`, `stopTranslation`, tick, fullscreen, `onMessage`, `onIframeLoad`, CC/settings cluster, cue layer, the `.sc-player` styles. `closeModal`'s cleanup becomes `onDestroy`.
- Create: `frontend/src/components/ShowPopup.svelte` - backdrop region + panel + X (`aria-label="Close trailer"`), Escape handler, body-scroll lock, mounts `<TrailerPlayer>` keyed on the video id.
- Modify: `frontend/src/components/AnimeGridTranslate.svelte` - remove the modal and player code; thumbnail button and cover dispatch `open` with the show.
- Modify: `frontend/src/pages/Home.svelte` - `let openShow: any = null`; every `<AnimeGrid>` gets `on:open={(e) => openShow = e.detail}`; render `<ShowPopup>`; add `queueListSave()`; sidebar `on:update` calls it instead of `saveList()`; the save-error banner's "Try again" calls `saveList()` directly (unchanged).
- Modify: `tools/tests/mutation_audit.py` - re-point every `AnimeGridTranslate.svelte` row whose anchor moved (fullscreen cover style, `.sc-player:fullscreen iframe`, CC toggle, translation-error call, Escape line, `aria-label="Close trailer"`) to the new file; keep each `find` text identical where the line itself is unchanged.
- Modify: `tools/tests/test_ui_interactions.py` flow 9 message text that names `AnimeGridTranslate.svelte`.

**Interfaces:**
- Produces `TrailerPlayer` props: `videoId: string`, `mediaId: number | undefined`, `prefetchedSubs: Map<string, boolean>`, `prefetchComplete: boolean`; exports `pause(): boolean` (posts `pauseVideo`, returns whether it was playing per `videoPlaying`) and `play(): void` (`playVideo`).
- Produces `ShowPopup` props: `show: any | null`, `loggedIn: boolean`, `prefetchedSubs`, `prefetchComplete`; event `close`; exports `pauseTrailer(): boolean`, `resumeTrailer(): void`. Root carries `data-show-popup={show.id}`.
- Produces AnimeGrid event `open` (detail: the show object).
- Produces in Home: `queueListSave(): void` - snapshot is the current `watchList` at send time; 400 ms debounce; if a save is in flight, mark pending and send once it settles; on failure `listError = 'save'` (existing) and `fetchList()`.
- Positioning (ShowPopup root): `fixed z-[45] top-0 bottom-0 left-0` with `right` = the aside's width when logged in from `sm` up (read `asideWidth` passed from Home via `bind:clientWidth` on a wrapper or `getBoundingClientRect` on open + resize), `right-0` for guests and below `sm`. Sidebar is `z-40`: raise it to `z-50` only while `openShow` is set so it stays clickable above the dim.

- [ ] **Step 1:** Run the existing flows that pin this code first and confirm they pass on master: `py -3.13 -u tools/tests/test_ui_interactions.py --only-flows "trailer modal esc,translation error visible,check-batch chunked,my list reorder,nicknames set and shown"` and `py -3.13 -u tools/tests/test_subtitle_paths.py` (note: subtitle_paths opens real trailers; check `py -3.13 tools/yt_guard.py` budget first and run it once).
- [ ] **Step 2: Failing test** - new flow `"popup leaves my list usable"` (add to `SELECTABLE_FLOWS` and `tests`): stub translate routes; open first TV thumbnail; assert `[data-show-popup]` exists, its `getBoundingClientRect().right <= aside.getBoundingClientRect().left + 1` at 1366x768, and `elementFromPoint` at the centre of the first `[data-list-row]` is inside `aside`. Then close the pop-up, drag-reorder twice within 300 ms via `drag_row`, and assert exactly 1 PUT arrives within 1.5 s of the last drag, carrying the final order (debounce). Run -> FAIL (no `data-show-popup`).
- [ ] **Step 3:** Implement the files above.
- [ ] **Step 4:** Re-run Step 1's flows + the new flow -> all PASS; `cd frontend && npm run build` (zero a11y warnings) and `npm run check`.
- [ ] **Step 5:** Re-run the moved mutation rows (`--only` with their numbers) against a freshly restarted dev backend -> all CAUGHT. Add a row for the debounce: replace the 400 ms timer with an immediate send; `expect` the new flow's "exactly 1 PUT" message.
- [ ] **Step 6:** Commit point (ask).

### Task 5: Pop-up content - description, nickname box, Add / Placed #n

**Files:**
- Modify: `frontend/src/components/ShowPopup.svelte`
- Modify: `frontend/src/components/WatchListSidebar.svelte` (exports only, no visuals yet)
- Modify: `frontend/src/pages/Home.svelte`
- Test: `tools/tests/test_ui_interactions.py`

**Interfaces:**
- Consumes: `insertAt` (Task 2), `$options.addToListAt` (Task 3), `queueListSave` (Task 4).
- Produces `WatchListSidebar` exports: `addShow(item: any, index: number | 'TOP' | 'BOTTOM'): void` (uses `insertAt`, no-op if present, dispatches `update`, then dispatches `placed` with `item.id`); `setName(id: number, name: string): void` (trims; empty deletes; dispatches `update`).
- Produces `ShowPopup` additional props: `inList: boolean`, `customName: string | null`, `rank: number | null` (1-based), `placing: boolean`, `nicknames: Array<{ userName: string; nickname: string; rank: number }>`; events `add` (detail `{ name: string }`), `rename` (detail `{ name: string }`).
- Home state: `placingId: number | null`; `on:placed={(e) => placingId = e.detail}`; ShowPopup `on:add` -> `sidebarRef.addShow(openShow, $options.addToListAt)` then, if name non-empty, `sidebarRef.setName(...)`; `on:rename` -> `sidebarRef.setName(...)`; closing the pop-up, opening another show, or a season change sets `placingId = null` and `openShow = null` (season change).
- Nicknames: `GET /api/list/nicknames?mediaId=` via `apiJson` (QUICK), filtered by `$nicknameSelected` and not the current user, request-id guarded; section hidden when empty.

Layout (PC, from `sm`): grid like Randomize's `.pane-grid` - title row (`customName ?? title`, `(#rank)` when in list, English/romaji line, X); video cell 16:9 container-query; description column `minmax(14rem, 1fr)` scrolling; foot row: label "Your name for it" + `input[data-popup-name]` + primary `button[data-popup-add]` "Add to My List" or `span[data-ranked-label]` "Placed #n". No trailer -> cover image + "No trailer yet". Guest -> foot row hidden.

Name box rules: prefilled with `customName`; Enter -> `add` if not in list, else `rename`; blur -> `rename` only when in list and value changed; Add sends the typed name.

- [ ] **Step 1: Failing test** - flow `"popup add and name"`: stub translate routes; enable Hide in My List; note the first TV card's id; open its thumbnail; type `Popup Nick` in `[data-popup-name]`; click `[data-popup-add]`; assert within 2 s: `[data-show-popup]` still shows that id (Review Focus 1), `[data-ranked-label]` visible, `[data-list-row=<id>]` exists at the last position (default BOTTOM), and the last `PUT /api/list` body has that id with `customName: "Popup Nick"`. Reload: row and name persist. Then open a Leftovers show, Add it, rename another row through the dialog, reload, assert the Leftovers show is still listed (Review Focus 5). Then open a show, switch season, assert `[data-show-popup]` gone and no PUT was sent for the new season (Review Focus 3).
- [ ] **Step 2:** Run `--only-flows "popup add and name"` -> FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Re-run -> PASS; also `"my list reorder,nicknames set and shown,leftover survives sidebar edit,list load failure visible"` -> PASS. Build clean.
- [ ] **Step 5:** Mutation rows: (a) `addShow` ignores the TOP/BOTTOM argument (always end) - caught in Task 6's TOP check, so add it there; (b) the Add handler drops the typed name -> expect the `customName` assertion message; (c) the season-change reset removed -> expect the Review Focus 3 message.
- [ ] **Step 6:** Commit point (ask).

### Task 6: My List placing mode, click-to-add, Top/Bottom toggle

**Files:**
- Modify: `frontend/src/components/WatchListSidebar.svelte`
- Modify: `frontend/src/pages/Home.svelte`
- Test: `tools/tests/test_ui_interactions.py`

**Interfaces:**
- Consumes: `moveIndex`, `nudgeTarget`, `insertAt`.
- Produces `WatchListSidebar` props `openId: number | null`, `placingId: number | null`, `openShow: any | null` (for click-to-add); export `nudge(d: number): void`; existing `update`/`placed` events.
- Home: window keydown while `openShow`: ArrowUp/ArrowDown -> `sidebarRef.nudge(-1|1)` when `placingId` set AND focus is not in `input, textarea, select, [contenteditable]` AND not inside the iframe (Review Focus 2).

Visuals (copy from `WatchedRankingSidebar.svelte`): open row gets `data-open` and `ring-2 ring-inset ring-primary`; placing row gets `data-placing`, `bg-primary/20`, `button[data-rank-up]`/`[data-rank-down]` `btn-xs btn-square btn-outline btn-primary` with `click|stopPropagation`; other rows show the 4px `before:` insert bar on hover and are `cursor-pointer`; hint line "Click the show it beats, or use the arrows."; trailing `li[data-place-last]` "Put it last"; `NUDGE_GUARD_MS = 500` click guard; open row scrolled into view (`scrollIntoView({block:'nearest'})`) on open and after each nudge. Click on a row: if `openShow` not in list -> `addShow(openShow, i)` (click-to-add); else if placing -> `moveIndex(list, placingIdx, i)`; double-click still renames. Drag behaviour unchanged.

Header: a `join` toggle `button[data-add-at="TOP"|"BOTTOM"]` labelled "Add new shows to: Top | Bottom", bound to `$options.addToListAt`, beside "Prompt rename when adding". `shareMyList` must hide `[data-add-at]`, `[data-place-last]`, the hint and the up/down buttons in the clone.

- [ ] **Step 1: Failing test** - flow `"popup placing"`: stub translate routes; seed 4 shows via `PUT /api/list`; open a 5th show's pop-up; click `[data-add-at="TOP"]` (assert `PUT /api/options` carries `addToListAt: "TOP"`); click Add -> row index 0; click page body outside inputs, press ArrowDown twice -> index 2; focus `[data-popup-name]`, press ArrowDown -> index still 2 (Review Focus 2); click `[data-place-last]` -> last; wait 600 ms -> last PUT order matches screen; press ArrowUp 15 times fast -> at most 3 PUTs (Review Focus 4). Then close, open a 6th show, click the second `[data-list-row]` -> the 6th lands at index 1 with `data-placing`.
- [ ] **Step 2:** Run -> FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Re-run -> PASS, plus `"my list reorder,share as image,phone sidebar collapsed"`. Manually: real mouse in Chrome - hover bar, click-to-add, drag still works; share image has no toggle/placing chrome (root CLAUDE.md check 5).
- [ ] **Step 5:** Mutation rows: click-to-add disabled; arrow handler ignores the input-focus check; `addShow` ignores TOP; `nudge` off by one. Each run -> CAUGHT.
- [ ] **Step 6:** Commit point (ask).

### Task 7: Expanded ranking on Home

**Files:**
- Modify: `frontend/src/components/RankingExpanded.svelte` (props `viewKey = 'randomizeRankView'`, `showSpinNext = true`; Spin next renders only when `showSpinNext`)
- Modify: `frontend/src/components/WatchListSidebar.svelte` (`button[data-list-expand]` "Expand", `hidden lg:inline-flex`, dispatches `expand`)
- Modify: `frontend/src/pages/Home.svelte`
- Test: `tools/tests/test_ui_interactions.py`

**Interfaces:**
- Home: `rankExpanded: boolean`; `openRanking()` -> `pausedByExpand = popupRef?.pauseTrailer() ?? false`, `rankExpanded = true`; `collapseRanking()` -> `rankExpanded = false`, `if (pausedByExpand) popupRef.resumeTrailer()`. RankingExpanded mounted in the same left-of-aside frame as the pop-up (above it), `list={sidebarList}`, `placingId`, `viewKey="homeRankView"`, `showSpinNext={false}`, `on:update` -> reorder `watchList` to the id order then `queueListSave()`; `on:view` -> collapse and open that show; Escape collapses.

- [ ] **Step 1: Failing test** - flow `"home expanded ranking"` at 1366x768: seed 6 shows; click `[data-list-expand]`; assert `[data-rank-expanded]` right edge <= aside left; drag (pointer events, as flow 48 does) the 1st item to the end; wait 600 ms; PUT order matches; Collapse -> gone. Also assert Randomize's flow 48 still passes.
- [ ] **Step 2:** Run -> FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** `--only-flows "home expanded ranking,expanded ranking"` -> PASS.
- [ ] **Step 5:** Mutation row: Home's `on:update` from RankingExpanded doesn't save -> CAUGHT.
- [ ] **Step 6:** Commit point (ask).

### Task 8: Phone sheet and drawer-over-sheet

**Files:**
- Modify: `frontend/src/components/ShowPopup.svelte` (below `sm`: fixed inset-0, z-60, sticky title row, stacked video -> name+button -> description -> nicknames, scrolls)
- Modify: `frontend/src/components/WatchListSidebar.svelte` (`overShow: boolean` prop -> `z-[65]` below `sm`; its hide tab calls a `closeDrawer` event when `overShow`)
- Modify: `frontend/src/pages/Home.svelte`
- Plus anything Task 1 found broken at 768/1024, each named in the report.

**Interfaces:**
- Home: on `add` below 640px: `pausedByAdd = popupRef.pauseTrailer()`, `sidebarCollapsed = false` (not persisted as a user choice), `overShow = true`; on the drawer's close: `sidebarCollapsed = true`, `overShow = false`, `if (pausedByAdd) popupRef.resumeTrailer()`.

- [ ] **Step 1: Failing test** - flow `"phone popup sheet"` at 375x667: open a show; assert `[data-show-popup]` covers the viewport (rect 0,0,375,667) and `[data-popup-add]` is reachable (`elementFromPoint` hits it after `scrollIntoView`); tap Add -> `aside` visible and on top at the centre, with `[data-placing]` row; tap Hide My List -> `[data-show-popup]` on top again; `prefs-<user>.sidebarCollapsed` unchanged.
- [ ] **Step 2:** Run -> FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Re-run + `"phone sidebar collapsed"` -> PASS. Re-measure Task 1's five sizes and report before/after.
- [ ] **Step 5:** Mutation row: `overShow` z-index raise removed -> CAUGHT.
- [ ] **Step 6:** Commit point (ask).

### Task 9: Docs and final verification

**Files:**
- Modify: `frontend/CLAUDE.md` (Home section: pop-up, placing, Top/Bottom, click-to-add, expanded ranking, phone sheet; "The trailer player" section now names `TrailerPlayer.svelte` / `ShowPopup.svelte` and drops "(the modal in `AnimeGridTranslate.svelte`)"), `backend/CLAUDE.md` (Settings columns list gains `addToListAt`), `README.md` Feature highlights, `tools/tests/README.md` (new flows), root `CLAUDE.md` only where it names the trailer modal's file.
- Grep for stale names: `rg -n "openModal|the modal in .AnimeGridTranslate|trailer modal" --glob '!node_modules'` and fix comments/docs that now lie.

- [ ] **Step 1:** Update the docs above; `py -3.13 tools/tests/test_audit_anchors.py` -> PASS.
- [ ] **Step 2:** `npm --prefix frontend run test:unit`, `cd frontend && npm run build` (zero a11y warnings), `cd backend && npx tsc --noEmit` -> clean.
- [ ] **Step 3:** Owner walkthrough on the real dev site (their browser): the session flow end to end at their usual window size.
- [ ] **Step 4:** Clean up Playwright screenshots; stop dev servers.
- [ ] **Step 5:** Before any push, and only when the owner says push: `py -3.13 -u tools/tests/run_all.py --skip-burned-in` once.
