# Regression tests

Pre-deploy smoke + regression tests for SaltyChart. Run these before building
Docker images to catch site-breaking regressions.

The suite is **16 parallel checks** (no browser, no shared state) followed by
**7 sequential checks** - the three that mutate a backend `AppConfig` row and
restore it, then the four browser checks; 8 with the burned-in GPU test - so
**23/24** checks in total. Wall-clock varies with cache warmth and what Jellyfin
is doing: **~6.5 min** with `--skip-burned-in`, re-measured 2026-09-21 at 23
checks (a 35 s parallel phase, then 353 s of sequential checks - the player and
the UI flows are 159 s and 158 s of that, and nothing else exceeds 36 s). The UI
flows went to **175 s at 36 flows** later the same day (and 289 s at 55 flows, run alone on 2026-12-04), which is why that check's
own timeout is 480 s rather than the 180 s it sat at while the run took 158 s.

## One-shot pre-deploy

```bash
# 0. Start clean - kill stale ts-node-dev / vite processes from prior sessions
py -3.13 tools/tests/kill_stale.py

# 1. Backend + frontend dev servers (Vite is strictPort=true, always 5173)
cd backend && npm run dev          # terminal 1, port 3000
cd frontend && npm run dev         # terminal 2, port 5173

# 2. Run the full pre-deploy suite (default flags assume :3000 + :5173)
py -3.13 -u tools/tests/run_all.py

# Skip the GPU-heavy burned-in detection test
py -3.13 -u tools/tests/run_all.py --skip-burned-in
```

If frontend fails to start with `Port 5173 is in use`, run `kill_stale.py`
again - `strictPort: true` in `vite.config.ts` prevents falling through to
5174 so we never have to guess which port the test suite should target.

`run_all.py` also runs `cleanup_users.py` at startup: every run signs up fresh
throwaway users (`smoke_test_*`, `ui_test_*`, `fe_smoke_*`, ...) and nothing ever
deleted them - ~660 had accumulated, all auto-checked in Randomize's
"Nicknames from" panel like real people. It deletes by known prefixes plus the
10-digit epoch suffix every generated name carries, and never touches the
reused fixtures (`jf_test_fixture`, `player_*_fixture`, `plex_test_fixture`).

Final line is either `Pre-deploy: N/N passed - ready to build` or
`Pre-deploy: FAILED at step X - DO NOT deploy`. Two failures carry no step
number: `Pre-deploy: FAILED in parallel phase` (one of the concurrent checks
went red - its output tail is printed above) and `Pre-deploy: FAILED before
step 1` - `warm_cache.py` couldn't fetch a season key, and the run refuses to
start rather than pass vacuously against missing data.

## Individual tests

| File | What it covers | Needs | Duration |
|---|---|---|---|
| `test_season_lookahead.py` | 50-day next-season cutover logic (regression for "X days till" bug, and the 76->50 boundary move), and the server batch's `displayed_season` held to the same dates - pure Python | nothing | <1s |
| `test_translate_filters.py` | the server batch skips spin-offs (AniList's `SPIN_OFF`) and keeps unrelated shows - real `SeasonCache` rows, offline; fails if the cache has no example | local DB | <1s |
| `test_api_smoke.py` | 15 happy paths: health, auth, list CRUD (PUT/GET/watched/hidden/rank reorder), anime/AniList, anime cache latency, all 4 public-list endpoints, options round-trip, /api/users (Compare username picker), that un-watching clears `watchedRank` so a re-watch appends instead of reviving it, and that an unranked watched show sorts last on /api/public-list | backend running | ~15s |
| `test_api_negative.py` | 12 error paths/auth gates: signup missing-fields/dup, password reset round-trip, missing/malformed JWT, a correctly signed JWT carrying no `id` (must 401 fast, not hang), bad season and bad `format` validation, a throw inside an async handler answered rather than hung, /public-list nonexistent user, /translate/check shape, /check-batch shape, admin endpoints reject 401/403 | backend running | ~5s |
| `test_jellyfin.py` | 14 steps: `/api/jellyfin` auth + admin gates, `?token=` paths, availability shape incl. `matchedBy` and an id-tier liveness check, the stream proxy refusing every non-`/videos/` path, a manifest credential-leak assertion, a subtitle fetch, `Cache-Control` on subtitles/attachments, a well-formed WebVTT header, the config keep-on-empty round trip, the admin lookup (a name search offers id-bearing picks; a pasted `tvdb:<held id>` comes back named and cross-walked to TMDB), and the identity-override round trip (wrong id / rejection / unheld film all flip the verdict, Confirm keeps provenance, and the invalidation reaches the persisted blob), and a dead item id answering 404 `ITEM_GONE` plus the viewer library check being callable but throttled; live steps auto-skip when Jellyfin is unconfigured (set on /admin) | backend running | ~5s unconfigured, ~90s live |
| `backend npm run test:unit` | Title/id matching helpers via `node --test` - the Unicode normalisation guards and the known false positive | nothing | ~1s |
| `frontend npm run test:unit` | Pure frontend helpers via `node --test` with type stripping: the reorder arithmetic every drag, arrow and "put it last" saves on Home and Randomize (`rankPlacement`), the save queue both pages send ranked lists through (`saveQueue`: debounce, one in flight, latest wins), the title-language fallback (`titles`) and the copy-list rules (`copyList`) | nothing | ~1s |
| `backend npx tsc --noEmit` | Backend type-checks clean (same gate CI runs before building images) | nothing | <1 min |
| `test_yt_guard.py` | The enforced YouTube budget (`tools/yt_guard.py`): every matcher decision - the positives, the false positives that each blocked a person once (GitHub docs about yt-dlp, a prose mention, `pip install`, compiling our own script), and that the **live** `settings.json` pre-filter can reach every positive (a fixture of the grep as it shipped pins that it could NOT reach `local_translate.py`; the live check FAILS until the grep is widened) - plus the four budget gates, cooldown/strike/adaptive tightening, and that `--clear` keeps strike history. State goes to a temp file, never the real budget | nothing | <1s |
| `test_sonarr.py` | 13 steps on the Sonarr auto-add - the one feature that WRITES to a real media server, so the assertions are about the contract and the guards, never which shows are in the plan. Every route 401s unauthenticated; the pause switch is proven by reading the `SonarrPush` rows before and after a real `POST /push`, not the response body; tvdbIds are positive integers with no duplicates; `/report` degrades rather than failing when Sonarr is unreachable; step 9 fails if any proposed row grades `weak`; and step 10 runs the library check against live Sonarr and Jellyfin - totals add up, the audited set is exactly the marker-tagged series with files, and one series cross-checks against a direct Jellyfin read; step 11 proves an untrusted account's list adds nothing and a trusted one's does; step 12 that every row has one status and Needs attention adds up with no open failure left only in the history log; step 13 that on the admin's own list the rows the page calls not watchable are exactly what Randomize's Hide Not English hides. A successful add is deliberately NOT covered - it changes a real library | backend running | ~30-120s |
| `test_account_security.py` | The account and admin guards, on a backend it boots itself against an **empty** database. Separate from `test_api_negative.py` for a load-bearing reason: these assertions attempt destructive admin actions, which are refused while the guards hold and SUCCEED under a mutation run - against the dev server that once reset the real admin's password and cleared its email, and the audit reverts source, never data. An empty DB is also the only place the `[SETUP]` first-run claim flow exists. Also asserts `isAdmin` follows promotion/demotion and that a revoked token is refused on the `?token=` routes | boots its own backend | ~30-60s |
| `test_candidate_separation.py` | The queue rule on `/admin/matching`: a multi-candidate row may leave the review queue only when the entry's own premiere date SEPARATED the candidates. The logic is unit-tested off the network in `seriesIdentity.test.ts`; this covers the half a unit test cannot - that the verdict reaches the page, over real stored rows. Three checks, and the second is the one that would catch a silent break: sending NO `dates` must settle NOTHING, so a field hardcoded `true` or computed from something other than the date cannot sail through the third. That third re-derives every settled row INDEPENDENTLY (exactly one candidate inside 31 days, no undated sibling, and that candidate the one stored) - an invariant, not a count, because counts go stale every season. Also pins `Cyborg 009: Nemesis`, which exists twice in TVDB with one copy undated and must never be settled | backend running | ~5s |
| `test_download_hold.py` | While `AppConfig.subtitleDownloadHealth` records a bot wall: `/api/translate/stream` refuses a cache miss with the friendly message and `holdUntil`, `/check-batch` queues nothing (`X-Check-Queue: held`) and writes no verdict, `/check` answers from cache only (`hasEnglish: null`) and writes no row, and nothing is recorded for a refusal (a refusal is not an attempt). Sequential group: it mutates shared backend state. Injects the row and restores it in a `finally`; makes no YouTube request while the guard holds | backend running | ~2s |
| `test_status_page.py` | `/api/status` - the upstream service status page. Forces a real probe of every configured service, so it is also the only check that would notice a probe query going stale (the AniList one shipped selecting only `pageInfo` and got a 400). Every route 401s unauthenticated and 403s for a signed-up non-admin; `/report` names every registered service and gives each a server-decided state; **a service that is not set up reads `notConfigured`, never `down`**, and after a forced probe nothing probeable is still `unknown`; the alert settings round-trip, with a malformed address dropped rather than stored; rubbish input is coerced, never a 500. Forces one real probe per configured service, so it lives in the sequential group and backs up both AppConfig keys | backend running | ~10-60s |
| `test_season_source.py` | Both batch scripts get their season list from `translate_stream.fetch_season`, which reads our `/api/anime`: neither script names `graphql.anilist.co`, the list matches `/api/anime` entry for entry for the calendar season, and an unreachable backend is an empty list with an `[ERROR]` line, not a crash | backend (season cached) | ~2s |
| `test_run_verdict.py` | `translate_stream.run_verdict` - a batch run that mostly failed must exit non-zero and name the remedy. Pins the case that shipped silently (46 of 49 -> exit 2, "stale yt-dlp"), what must not fail a run (two private trailers; 3 of 49; nothing to do), both threshold edges, the bot-wall abort code, `classify_error`, the **three-valued CC check** (a blocked or timed-out `check_subtitles` is `null`, never `false`; driven through a fake `youtube_transcript_api` module, no network), **`MODEL_RANK` parity** between `translate_stream.py` and `lib/subtitleReport.ts` (via ts-node) plus an AST check that neither script redefines it, the pip `no such option` retry in `ensure_ytdlp_current`, and that `yt_guard.BLOCK_SIGNS` is the imported `BOT_WALL_SIGNS`, not a copy | nothing, node + ts-node | ~2s |
| `test_local_run_report.py` | `POST /api/translate/local-run` - the Sunday run's self-report: 401 unauthenticated, 403 for a signed-up non-admin, 400 on a malformed body, 200 for an admin, and `/report.schedule.lastLocalRun` carries the exit code, line, counts and breakdown. Backs up and restores the stored report | backend running | ~5s |
| `frontend npm run build` | Frontend production build exits clean with zero a11y warnings | nothing | <1 min |
| `test_svelte_check.py` | Catches references to identifiers that no longer exist in `.svelte` script blocks - `vite build` compiles them clean and they throw at runtime. A ratchet against the pre-existing error baseline: fails only when the count rises | nothing | ~1 min |
| `test_rate_limits.py` | The rate limiters actually limit - every limiter is skipped in dev, so nothing else in the suite ever consults one. Boots a second production-mode backend on a spare port with a throwaway DB and hits it until it 429s | nothing (boots its own backend) | ~30s |
| `test_audit_anchors.py` | Every `mutation_audit.py` row still points at code that exists; `EXPLORATORY.md`, the three `CLAUDE.md` guides and `.claude/rules/*.md` cite no dead file paths or `file.ext:NN` line references; the guide split holds (root inside its size budget, every moved section still pointed at from the root, no stub grown back into a second copy); and every path-scoped rule is committable and carries `paths:` frontmatter. The cheap half of doc/anchor rot | nothing | ~2s |
| `test_match_replay.py` | Replays the shipping `matchSeries` over a frozen 8-season corpus and diffs every verdict against a committed baseline; twelve real false positives asserted by name. SKIPs where the (gitignored) fixtures haven't been built | fixtures built locally (else SKIP) | ~30s |
| `test_frontend_smoke.py` | Home/Login/SignUp/Randomize/Compare pages render with no console errors, auth-gated routes accessible after signup | backend + frontend | ~20s |
| `test_ui_interactions.py` | 63 flows: button-click smoke (login, search, hide 18+, season, watched-trailer, theme, wheel, logout, modal Escape, Compare with 2 users), the exploratory-pass guards (no-results message, every unaired show asked with its status, and Hide Not in Library hiding exactly the ones with no file, check-batch chunking, visible translation errors, phone sidebar collapsed, guest options + Compare's missing-user warning, an oversized wheel image warning instead of wedging the page, a theme choice surviving signup), admin page, unknown-never-hides, share-as-image, progressive loading, three silent-failure paths (unreachable library, hung backend, failed hide write), the /admin/matching review of a resolver title-text accept, and **seven ordinary actions a user performs that nothing used to** - reordering My List and the Randomize watched list (the two drag surfaces, two different endpoints), the password-reset page end to end, /admin/users, /admin/status badge states, Compare's share-as-image, and setting and displaying a nickname; plus Randomize starting exactly one library check per load, the player's subtitle picker on real release shapes (a forced-but-full English track is used), and Hide Not English hiding exactly the shows not in the library or with `none`/`signsOnly` episodes while keeping a dub, an unknown and an unaired show, and /admin/matching reading Sonarr's verdicts (a rejected id in Needs attention, an unwanted problem kept out); and the Randomize show pane on the sizes people use it at (a full-screen sheet on a phone with the close button and every action on screen and not overlapping, and nothing cut off on a 1366x768 laptop) plus the options panel's fold, both side lists closing again on a 320px phone, and the wheel fitting between the docked lists; and a show added from Leftovers surviving a My List rename, even with the Leftovers fetch failing; and a My List that fails to load or save saying so; and options never crossing accounts on a login/logout race, with a last-moment change still saved; and the show pane itself - it replaces the wheel, Rank it keeps it open, Enter and placement stay with the open show, another show never starts its episode by itself and every exit stops the transcode (stream aborted, no ffmpeg) - the expanded ranking's views, real mouse drag, arrows and put-it-last read back from the server, a double-clicked wheel slice opening its own show, and the copy-list panel copying, leaving unticked accounts out and never overwriting a list made in another tab; and Home's show pop-up - it stops at My List and My List stays usable, Add saves the typed name with the show, Top/Bottom, the placing arrows and keys (a held arrow sends one save), click-to-add, the expanded ranking beside My List with a real drag, and on a phone a full-screen sheet with My List opening over it; and the pop-up against a thirty-show list (the placed show kept in view, a typed name kept by click-to-add, a double-click on the open show's own row keeping it placed, a card button pressed right after an arrow keeping both changes), and the owner's walkthrough fixes (the header dimmed too, click-to-add reaching the bottom, the name box renaming My List as you type with the pop-up's title unchanged), and adding with Prompt rename on (a drag into My List or watched trailer) opening the pop-up on the name box with the trailer waiting and the show already being placed with its arrows, and double-clicking a My List show opening the pop-up with its name selected and its arrows (while another is placed, a double-click is one pick and opens nothing), a card's cover opening it on the name box with the trailer waiting, and Remove from My List in the pop-up; and Options showing the Account section, opened expanded by /admin/users' Manage my account; and a Watched move made just before Rank it saved together with it (the move's save held until Rank it has acted); and a watched show double-clicked in the Randomize rail or expanded ranking opening already placed, a double-click while one is placed being one pick that opens nothing, and closing the pane ending that; and a click on the Watched list ranking the open show right there, at once | backend + frontend | ~5 min |
| `test_subtitle_paths.py` | Subtitle Paths B/C/D - YouTube English CC (plus: the fullscreen button is there and works while YouTube CC is active, and Escape in fullscreen keeps the pop-up - the path that lost fullscreen once), Whisper overlay (`.sc-subtitle`), CC toggle persistence | backend + frontend + populated SubtitleCache | ~15s |
| `test_player.py` | 10 steps driving the **real Jellyfin player**, which nothing else does: the show pane's pre-warm fires and no stream starts early, playback actually advances, exactly one subtitle menu defaulting to plain English, `[`/`]` stepping 0.10 with the control bar hidden, burned-in subtitles verified in the pixels (12 frames sampled with subtitles on and off), the quality menu reaching 480p in one restart, closing the pane stopping the transcode. Skips when Jellyfin is unconfigured or nothing in the season is in the library | backend + frontend + Jellyfin | ~2 min |
| `test_burned_in_detection.py` | Whisper large-v3 + OCR + sentence-transformers burned-in detection: Eren=yes, Sparks=no | CUDA GPU, backend running | ~60s |

Run any individually with:
```
py -3.13 -u tools/tests/test_api_smoke.py
py -3.13 -u tools/tests/test_frontend_smoke.py --frontend http://localhost:5173
py -3.13 -u tools/tests/test_subtitle_paths.py --frontend http://localhost:5173
py -3.13 -u tools/tests/test_burned_in_detection.py
```

## Test video fixtures

`test_subtitle_paths.py` picks its two trailers at run time from what Home
renders, reading their state from the local `SubtitleCache`: one with
`hasEnglishSubs=1` (Path B) and one with `hasEnglishSubs=0`, cached Whisper
segments and no burned-in subs (Paths C/D). It used hardcoded ids until
2026-09-27, when Home rolled to a season that did not contain them and all
three paths timed out. If no rendered trailer qualifies it fails with
`FAIL [fixtures]` rather than skipping.

`test_burned_in_detection.py` still uses fixed video IDs that must exist in
`SubtitleCache` with the expected state:

| Video ID | Title | State needed |
|---|---|---|
| `EsQudPqDOQQ` | Eren the Southpaw | Burned-in subs (used by detection test) |
| `7ObipYqbOd8` | Sparks of Tomorrow | YouTube English CC, `hasEnglishSubs=1` |

If the local dev DB doesn't have these, populate via the live daemon (open the
trailer in the app once) or copy rows from the prod DB.

**Adding a test here?** It needs a `mutation_audit.py` row, and that row has a
price - see the `testing` skill (`.claude/skills/testing/SKILL.md`) for the
cost table and the rules that keep a row honest (name a UI flow, keep `expect`
unambiguous, mutate the guard rather than the feature).

## When to run

- **Before every deploy** - `run_all.py` is the gate.
- After any change to `backend/src/routes/*`, `frontend/src/components/TrailerPlayer.svelte`,
  `frontend/src/components/ShowPopup.svelte`, `frontend/src/components/AnimeGridTranslate.svelte`,
  `frontend/src/pages/Home.svelte`, `frontend/src/stores/season.ts`, `frontend/src/lib/seasons.ts`, or
  `tools/local_translate.py`.
- After any Whisper / sentence-transformers / Prisma version bump.
- After any change to the SubtitleCache or WatchList schema.

## What this suite cannot catch - `EXPLORATORY.md`

Every check here asks *"does this mechanism work?"* in isolation, from a clean
load, asserted by whoever wrote the feature. That shape can't see state going
stale across a sequence, a control nobody thought to assert on, a console error
where nothing is looking, or a layout that collapses at 390px.

`EXPLORATORY.md` is the charter for an agent driving a real browser as a user.
It is deliberately **not** automated - its output is a findings list, and
anything it finds twice should graduate into this suite with a
`mutation_audit.py` row. Read its *Traps* section before starting; several
plausible-looking "bugs" there are measurement artifacts.

The mutation audit itself is 352 rows (2026-12-07; the last full run measured
335 rows in 84 min the same day), and a full run **prints its own wall clock** on the last line
(`N rows, M min, measured <date>`) - quote that, never an estimate. It warms
the season cache once at the start, so a full run has to fit inside the 6 h
`SeasonCache` TTL or its later rows re-fetch against AniList mid-audit. A run
that logs a live `AniList 429` is a bug, not weather: the last one to do so was
spending 100 requests per season refresh on a season with three pages.

## Output format

All tests emit self-contained progress lines per the global CLAUDE.md
convention. Each line shows overall position so the Claude Code status bar
makes sense in isolation:

```
[parallel 1-16/23] running 16 independent checks concurrently...
[1/15 pre-deploy] PASS - backend tsc (1.8s)
[2/15 API-smoke] POST /api/auth/signup as smoke_test_1781202612885
[2/15 API-smoke] PASS - got JWT token
[1/2 EsQudPqDOQQ] step 3/4: frame 2/7 (13.1s): MATCH (fz=86% sem=86%)
```
