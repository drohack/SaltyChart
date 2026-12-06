# Home: show pop-up + My List placing (design and plan)

## Context

On the main anime tab (Home, logged-in users only), getting through one show
takes too many steps and feels clunky: read the description on the card, open
the trailer pop-up, close it, drag the card into My List, then fill in a rename
pop-up that has no trailer in it. The goal is fewer clicks per show, ranking and
naming while the trailer is still playing (not fullscreen), and the same
ranking aids Randomize already has (placing highlight, up/down arrows, click
the show it beats, expanded ranking view) - working on every window size.

How the owner actually uses it (from the conversation):
- Filters on: Hide 18+, Hide sequels, Hide in My List. Goes top to bottom
  through TV and TV Short, sometimes OVA. Leftovers are browsed, not ranked.
- **The grid is home base and must stay.** "Hide sequels" is imperfect, so the
  group decides from the grid whether prequels, spin-offs and remakes count;
  shows with no trailer/description yet are easiest to spot and skip there;
  the grid also signals "right page" and mirrors AniList/AniChart.
- **No "Next show" button** - auto-advancing makes every show feel mandatory.
  With Hide in My List on, an added show leaves the grid and the next one is
  already at the top.

## Decisions (owner's)

- Layout: a **pop-up over the grid area only** - everything left of My List,
  grid dimmed behind it. My List stays live and usable beside it.
- **Add mirrors Randomize's Rank it**: Add puts the show at the top or bottom
  of My List, then it stays highlighted and is placed with arrows / arrow keys /
  click the show it beats / Put it last.
- A per-user setting **"Add new shows to: Top / Bottom"**, saved to the account
  (like Randomize's "Add Watched to"), shown on the page.
- **Click-to-add shortcut**: while the pop-up is open and its show is NOT in the
  list, clicking a My List row adds the show in front of that row (then it is
  highlighted and arrows can fine-tune).
- Emulate Randomize's expanded ranking ("big view") for long lists.

## Approaches considered

1. **Pop-up over the grid area, My List live beside it** - chosen. Big trailer,
   list visible for placing, grid untouched behind it.
2. Bigger full-page pop-up with a copy of My List inside - rejected: covers the
   page, duplicates the list, smallest trailer.
3. Card expands in place - rejected: trailer stays card-sized, grid reflows.
4. Show replaces the grid with Next/Prev (literal Randomize model) - rejected
   by the owner: the grid is where triage happens.

## Design

### The pop-up (`ShowPopup.svelte`, new, hosted ONCE by Home)
- Opens from the card's trailer thumbnail (as today) **and from the cover**
  (my call: lets a no-trailer show be named/added without dragging).
- Covers the area left of My List (including the empty left gutter, so it is
  not squeezed into the grid column at narrower widths); `z` above the grid,
  below the sidebar. Grid dimmed. X, Escape (fullscreen-aware, as today), or a
  click on the dimmed grid closes it; grid scroll position is untouched
  (body-scroll lock as today).
- Contents: title row (nickname or title, `(#n)` when in the list, English /
  romaji subtitle line, X); the **trailer** (16:9, as large as the cell allows -
  same container-query technique as Randomize's `.pane-video`) with our
  subtitle overlay, CC controls, settings and fullscreen unchanged; the
  **description** beside it, scrolling on its own; **other users' nicknames**
  only when there are any (same `/api/list/nicknames` + `nicknameSelected`
  store as Randomize); at the foot, **"Your name for it"** input and the
  primary button.
- Primary button: **Add to My List** when not in the list; once in the list it
  becomes a **"Placed #n"** label (Randomize's `data-ranked-label` style) and
  the show is in placing mode. Hide is NOT in the Home pop-up (Hide is a
  Randomize wheel concept).
- Name box: prefilled with the current nickname. Enter saves (and adds if not
  yet in the list); Add also saves whatever is typed; blur saves for a show
  already in the list (my call).
- No-trailer show: the video cell shows the cover with "No trailer yet".
- Phone (below `sm`): full-screen sheet like Randomize's (fixed, sticky title
  row, stacked: video, name + button, description, nicknames). Add pauses the
  trailer and opens the My List drawer over the sheet with the show placing;
  closing the drawer returns to the sheet and resumes what Add paused.

### My List while a show is open (`WatchListSidebar.svelte`)
- New props: `openId` (show in the pop-up) and `placingId`.
- The open show's row is highlighted and scrolled into view.
- Placing mode on that row: Randomize's treatment (`ring-2 ring-inset
  ring-primary bg-primary/20`, up/down `btn-xs` buttons, hover insert bar on
  other rows, hint line, `Put it last` row), plus arrow keys (not while focus
  is in the name box or an input).
- Click-to-add: open show not in list -> clicking a row inserts it before that
  row and starts placing.
- Header gains **"Add new shows to: Top / Bottom"** (a join toggle beside
  "Prompt rename when adding") and an **Expand** button (`lg` and up).
- Placing ends when the pop-up closes or another show opens (my call: on Home
  the grid is home base, and arrows meaning "move a show" on the grid would
  surprise).
- Kept as-is: drag from grid, drag to reorder, double-click/Enter rename
  dialog, share as image, phone collapse. `shareMyList()` constraints respected
  (first `ul`, `h3`, `data-share-btn`, the "Prompt rename" label text, `li`
  rows; the new toggle and placing UI must be hidden in the clone).

### Expanded ranking on Home
- Reuse `RankingExpanded.svelte` over the grid area (left of My List), opened
  from My List's Expand. Generalise it with props instead of Randomize-only
  bits: heading text, localStorage key (`homeRankView` vs `randomizeRankView`),
  `spinnext` optional (hidden when no listener / a `showSpinNext` prop).
  Opening it pauses the trailer if playing (YouTube `pauseVideo` via
  postMessage - `enablejsapi=1` is already on); Collapse resumes only what it
  paused.

### Saving
- Reorders and nickname edits go through a new **debounced (400 ms), one at a
  time** `queueListSave()` in Home, mirroring Randomize's `queueRankSave`,
  wrapping the existing `saveList()` (keeps `listLanded`, `mergeSidebarUpdate`,
  401 and `listError = 'save'` handling). PUT replaces the season, so
  coalescing to the latest list is exactly right. A failed save re-reads the
  list (`fetchList`) and shows the existing save-error banner.
- Every reorder uses `lib/rankPlacement.ts` (`moveIndex`, `nudgeTarget`). Add
  `insertAt(list, item, index)` there (pure, unit-tested) for top/bottom/before.

### New setting `addToListAt`
- `Settings.addToListAt TEXT NOT NULL DEFAULT 'BOTTOM'`: `schema.prisma`, raw
  SQL create + column migration in `ensureDatabaseSchema()`
  (`backend/src/index.ts`, next to `addWatchedTo`), `routes/options.ts`
  GET/PUT (validate TOP/BOTTOM), `stores/options.ts` (guest: localStorage).
- Applies to the pop-up's Add. The card's **"watched trailer"** button keeps
  adding at the bottom (unchanged; flagged to the owner as an open question
  below). Drag adds where dropped.

## Build order

1. **Measure first** (dev servers, real season data): Home at 375, 768, 1024,
   1366x768, 1920 - main/grid/sidebar widths, what is cut or squeezed. Record
   numbers; fix only what is actually broken.
2. Extract the trailer player from `AnimeGridTranslate.svelte` into
   `components/TrailerPlayer.svelte` (iframe, subtitle stream, cue layer, CC
   controls, settings, fullscreen - moved, not rewritten). Grid cards dispatch
   `open` with the show; Home renders the single `ShowPopup`. Update
   `mutation_audit.py` anchors/paths for every moved line and re-run those rows
   (the anchors pin source text: fullscreen cover, CC toggle, Escape handler,
   `aria-label="Close trailer"`, translation-error call).
3. `ShowPopup.svelte` layout (PC + phone sheet), name box, Add / Placed #n.
4. `rankPlacement.insertAt` + unit tests; `queueListSave` in Home.
5. `WatchListSidebar` placing mode, open-row highlight, click-to-add,
   Top/Bottom toggle, Expand; keep `shareMyList` clone clean.
6. `addToListAt` backend + store.
7. Generalise `RankingExpanded`, mount on Home; Randomize unchanged in behaviour.
8. Phone: sheet + drawer-over-sheet + pause/resume.
9. Docs: `frontend/CLAUDE.md` (Home section, trailer player section now
   names `TrailerPlayer.svelte`/`ShowPopup.svelte`), `backend/CLAUDE.md`
   (Settings column), `README.md` feature highlights, root `CLAUDE.md` Home
   page bullet if wording changes.

## Critical files

- `frontend/src/pages/Home.svelte` (host pop-up, `queueListSave`, wiring)
- `frontend/src/components/AnimeGridTranslate.svelte` (cards dispatch open;
  player moves out)
- `frontend/src/components/TrailerPlayer.svelte` (new, extracted)
- `frontend/src/components/ShowPopup.svelte` (new)
- `frontend/src/components/WatchListSidebar.svelte` (placing, toggle, expand)
- `frontend/src/components/RankingExpanded.svelte` (generalise props)
- `frontend/src/lib/rankPlacement.ts` (+ `insertAt`), `frontend/tests/`
- `frontend/src/stores/options.ts`, `backend/src/routes/options.ts`,
  `backend/src/index.ts`, `backend/prisma/schema.prisma`
- `tools/tests/test_ui_interactions.py`, `tools/tests/test_subtitle_paths.py`,
  `tools/tests/mutation_audit.py`

Reuse, not rebuild: Randomize's placing visuals and key handling
(`WatchedRankingSidebar.svelte`, `handleModalKey` in `Randomize.svelte`),
`queueRankSave` pattern, `rankPlacement.ts`, `RankingExpanded.svelte`,
`remote.ts` `apiFetch`, the options store/route pattern for `addWatchedTo`.

## Verification

- `npm run test:unit` (insertAt, moveIndex), `cd frontend && npm run build`
  (zero a11y warnings), `cd backend && npx tsc --noEmit`.
- Browser (Playwright, real season data, logged in) at 375, 768, 1024,
  1366x768, 1920: open from thumbnail and cover; trailer plays with subtitles;
  type name + Enter; Add -> highlighted at top/bottom per setting; arrows and
  arrow keys move it while the trailer keeps playing; click-to-add before a
  row; Put it last; Expand pauses / Collapse resumes; close returns to the
  same grid scroll spot with the added card gone (Hide in My List); reload ->
  order and nickname persisted; setting persisted on another browser.
  Real mouse checks (screenshot mid-interaction) - Playwright fakes HTML5 drag.
- Phone: sheet, Add opens drawer over it with the show placing, close resumes.
- New flows in `test_ui_interactions.py` (pop-up add+name+place persists via
  PUT order; click-to-add; setting round-trip; expand over grid; phone sheet),
  each with a mutation row watched to fail and pass. Update flows 9, 30, 36, 44
  and `test_subtitle_paths.py` selectors that the move touches.
- `shareMyList()` manually: image has no toggle/placing chrome.
- Network check: holding an arrow key sends a handful of PUTs, not dozens.
- `run_all.py` once, right before pushing (the deploy gate); no commit/push
  without the owner saying so.

## Open questions for the owner (raise during review)

- Should the card's "watched trailer" button also follow Top/Bottom? (Plan:
  leave it at bottom, unchanged.)
- Other users' nicknames in the pop-up: kept because the chosen sketch had
  them; shown only when any exist.
