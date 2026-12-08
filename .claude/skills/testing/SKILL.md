---
name: testing
description: Running SaltyChart's test suites - the pre-deploy gate (run_all.py), the mutation audit, AniList rate-limit rules while testing, what each test file covers, and how to write a mutation row worth its cost. Load before running or changing any test.
---

# Testing SaltyChart

The prohibitions that must hold whether or not this file is loaded are in the
root `CLAUDE.md`; everything below is the detail behind them.

### Is the suite load-bearing? `tools/tests/mutation_audit.py`

A passing suite says nothing about what it would *catch*. This breaks one
invariant at a time and checks that the test guarding it actually fails:

```bash
py -3.13 -u tools/tests/mutation_audit.py           # every mutation
py -3.13 -u tools/tests/mutation_audit.py --only 3  # one, while iterating
py -3.13 -u tools/tests/mutation_audit.py --list    # the table
```

**Not** part of `run_all.py` - it edits tracked source and is slow. It refuses
to start on a dirty tree (it reverts with `git checkout --`, which would
otherwise eat uncommitted work) and restores everything in a `finally`. A row
may edit several files (`extra`), because a guard can legitimately live at more
than one layer; all of them are reverted.

What it established, each the hard way:

- **Red is not the same as covered.** Its first version counted any failing test
  as a catch and reported 10/10 - while four mutations were failing at an
  unrelated step and one had no assertion guarding it at all. Every row now
  declares the substring its failure output must contain; a red run that doesn't
  name the invariant is `WRONG REASON` and counted as a hole.
- **Red for the right *words* is still not enough.** Row 7 once "caught" its
  mutation with `only 0 of 12 sampled frames changed` - which is exactly what
  the *unmutated* build produced, because step 8 was broken. A row is only
  meaningful if the test is also known to **pass on clean code**; verify both
  directions when adding or repairing one.
- **Two real holes existed.** The Jellyfin API key stopped being stripped from
  the URL handed to browsers (`test_jellyfin` passed 10/10), and the
  AniList->TVDB match tier was disabled so every match silently fell back to
  fuzzy titles (10/10 again). Both are failure classes that have already
  happened in this repo.
- **A mutant must type-check, or it audits the compiler.** `if (false &&
  library)` narrows `library` to `null` inside the dead block, ts-node refuses
  to compile the file (TS18047), and node --test reports the whole test file as
  `ERR_TEST_FAILURE` without running one assertion - red, wrong reason, and the
  guard itself never exercised. The fix was a mutant that compiles clean
  (`tvdbId = tvdbId ?? null`) and was watched to fail naming its invariant.
- **A test that infers "not applicable" from the screen will skip exactly when
  it matters.** The library-unreachable flow decided "Jellyfin isn't
  configured" from an empty DOM (no status chip, no Hide button) and skipped -
  but a slow or broken render on a *configured* backend looks identical, so the
  full-audit run watched its mutation survive while the 55 other rows caught.
  Skip decisions now ask `/api/jellyfin/status` directly; only the backend can
  say which kind of nothing the page is showing - the same lesson `unknown`
  availability already taught, one layer up.
- **Six of fourteen rows once audited nothing.** `--only-steps` was added to cut
  transcode cost and quietly hollowed out what it was optimising: steps other
  steps depend on sat inside `want()` blocks, so selecting a later step skipped
  its setup and the run died before asserting. Anything a later step needs must
  be on the unconditional path. A crash is now reported as `CRASHED before
  asserting - <exception>` rather than the ambiguous `(no FAIL line)`, which is
  the difference between "unguarded invariant" and "broken harness".
- **The dirty-tree guard was itself broken for a while.** `dirty_paths()`
  stripped the whole `git status --porcelain` output, which removes the leading
  space from the *first* line only - so `l[3:]` ate a character of that path and
  it matched nothing. Whichever file sorted first was silently unprotected, and
  it reverted uncommitted work in `jellyfin.ts`. Don't strip porcelain output.
- **Settling is health, not a sleep or a PID.** Editing a backend file restarts
  ts-node-dev and so does reverting it. A fixed sleep raced it; watching for a
  new PID was worse, because a revert landing mid-restart is folded into the
  same cycle and the PID never changes again. It now waits for consecutive
  healthy `/api/health` replies after a grace period.

- **An audit run can leave the dev backend serving a mutated build after the file
  is reverted.** Seen right after a 6-row run: `list.ts` was clean in git and on
  disk, both fixes present, `/api/health` 200 - and `test_api_smoke` still failed
  step 14 with the *pre-fix* behaviour. ts-node-dev had restarted 12 times and
  settled on a stale compile. Touching the file to force one more reload fixed it
  and the test went green with no source change. So when a test fails immediately
  after an audit, **check the process before believing the diff**: the same
  stale-backend shape the drain scripts produce.
- **Vite needs the same care on a frontend revert.** `restore()` used to wait
  only for backend files, so the next row edited Randomize milliseconds after
  the previous row's `git checkout`. Two CSS-only rows in a row (the phone
  sheet's, 2026-10-20) then SURVIVED every time through the audit - the page
  was served the clean file - while each was caught run alone or by hand. A
  frontend revert now waits its row's `settle` too: ~6 s per UI row, a few
  minutes on a full audit, against holes that were not there.
- **A `T_FE_UNIT` (or `T_UNIT`) row's `expect` must be an assertion message,
  never a test's name.** node's TAP output prints `# Subtest: <name>` for
  every test, passing or not, so a name matches a red run whatever made it red.
  Found 2026-10-20: 45 of the 122 `T_UNIT` rows still name a test this way -
  each needs its assertion given a message and the row pointed at it.

**Add a row whenever you add a test.** A test nobody has watched fail is a test
nobody should trust - and one that has only been watched to fail, never to pass,
is barely better.

**A silently degraded dependency is the hardest thing here to test, and the
cheapest thing to get wrong.** skyhook began answering 400 to axios's default
`User-Agent`; `skyhookShow`'s bare `catch` turned every failure into an empty
result and **cached it**, so the entire TVDB evidence tier was dead - the
season-premiere rung could not fire, `hasUndatedFutureSeason` was always false,
and the cross-provider merge had no id to merge on. Nothing failed: "could not
ask" and "no schedule exists" were the same value. The unit tests that now hold
it do not test the header (no network offline); they test the part that made the
outage permanent - **a failed lookup is not cached**, a successful one is. When
you wrap an upstream call in a `catch`, the test to write is "does a failure
stay distinguishable from an empty answer, and does it get retried".

**Writing a row that is worth its cost.** The rule above says nothing about
price, so one session took the table from 58 rows to 73 by adding every row at
whatever layer its test happened to live. What that cost, and what to do about
it:

A row costs what its **mutant** run costs, which is not what the test costs
normally - and the two differ in opposite directions depending on the test.
`test_jellyfin` and `test_player` call `fail()`, which `sys.exit(1)`s at the
guarded step, so a caught row pays only as far as its own assertion.
`test_ui_interactions` catches per flow and **runs all 50 regardless**, so an
un-narrowed UI row pays the whole suite every time. That asymmetry, not the
nominal cost of each test, is why narrowing mattered enormously for UI rows and
not at all for Jellyfin ones. Measured per row on a full audit:

| test | per row (mutant run) | note |
|---|---|---|
| `T_UNIT` / `T_REPLAY` | ~2-6 s | offline - compiles the file itself, never waits on a dev server |
| `T_JELLYFIN` | ~13 s | exits at the guarded step; a *clean* 14-step run is 60-90 s |
| `T_UI` with `flows=(...)` | ~3-37 s | one self-sufficient flow - the only way to write a UI row |
| `T_NEGATIVE` | ~10-30 s | |
| `T_UI`, no `flows` | **~175 s** (at 36; 50 now, unmeasured) | all 50 flows; nothing stops early. No row does this any more |
| `player(...)` | minutes | real transcodes; keep the step list narrow |

- **Pin the invariant at the cheapest layer that can see it.** `classifyMatch`'s
  film rule is a unit row; the same rule at the route is a 90 s one. Guarding
  both needs a reason beyond "a guard can live at more than one layer".
- **Name the flow on a `T_UI` row** (`flows=("remote accept visible",)`). Only
  labels in that file's `SELECTABLE_FLOWS` are allowed, because a flow that
  inherits state from its predecessors passes alone while proving nothing.
  All 59 UI rows now name one; the un-narrowed default remains only so that
  forgetting is slow rather than wrong.
- **An inherited precondition is a bug in the flow, not a reason to keep it off
  the allowlist.** `phone sidebar collapsed` was the standing counter-example -
  green in isolation *with its mutation applied*, because the second half of the
  bug needs a desktop-width visit and it was relying on the desktop flows
  happening to run first. Giving it that visit of its own took its two rows from
  142 s each to 4 s and made the dependency explicit instead of ordinal. Ask
  which the flow is before excluding it.
- **`expect` must be producible by exactly one assertion in that test.** Three
  rows once shared `override did not change the verdict`, which the Jellyfin
  test prints from three different checks - any of them would have scored a
  catch. `test_audit_anchors.py` now fails on an ambiguous one.
- **Mutate the guard, not the feature.** The candidate-merge row first disabled
  merging outright; the mutation worth having is the *dangerous* direction
  (merge on title), because that is what the test forbids.
- **A mutant can survive because the fixture never reaches it.** The merge test
  passed an empty map and hit an early return, so the mutation sailed through
  green. Check the fixture actually exercises the line you changed.
- **A mutant can fail on the wrong assertion.** The unheld-film row failed on a
  happy-path check until its cases were reordered specific-first - red, and
  proving nothing about the guard.

A duplicate `expect` between two rows is a smell, not a verdict: two rows that
mutate *different* code and are caught by one detector are both pulling their
weight (the notify half and the persist half of the identity cache-bust). The
problem is a string so generic that the wrong assertion can satisfy it.

### How often to run what

| when | what | cost |
|---|---|---|
| every push to master | `run_all.py --skip-burned-in` | ~6.5 min (re-measured 2026-09-21, 23 checks) |
| after touching `tools/tests/`, or the code a row anchors to | `mutation_audit.py --only N` for the affected rows | 1-3 min |
| monthly, or before a large release | full `mutation_audit.py` | the run prints its own time - see below |
| before subtitle work, when the GPU is free | `run_all.py` *with* burned-in | + GPU time |
| before a release, or after reworking Home/Randomize/Compare or a modal | an exploratory pass - `tools/tests/EXPLORATORY.md` | ~1 h, an agent in a browser |

The exploratory pass is the one that is **not** a script. Everything above
asserts a mechanism in isolation from a clean load, which is why the first pass
found a phone layout that hides the entire grid behind the My List panel, an
Escape key that closes nothing, and a "Server busy" message written for a human
that only ever reached the console. Its findings log doubles as the record of
what has already been looked at; anything it finds twice belongs in `run_all.py`
with a mutation row.

`run_all.py` is the deploy gate: push to master builds and ships, so it runs
every time. **That is a statement about pushes, not about work sessions - do
not run it as an end-of-task ritual.** A change is verified by its own
targeted tests plus the cheap static battery (tsc, frontend build,
svelte-check, `npm run test:unit` in backend and frontend, `test_audit_anchors.py`); the full suite
runs once, immediately before a push. It takes **~6.5 min** with
`--skip-burned-in` (re-measured 2026-09-21 at 23 checks: a 35 s parallel
phase plus 353 s of sequential checks) and `test_player`
starts real transcodes on the box that also serves Plex and Jellyfin - an
agent ran it three times in one evening during which nothing was deployed,
which is exactly the load this schedule exists to avoid. The audit is **not** a gate - it edits tracked source, restarts the
backend twice per row (353 rows as of 2026-12-07) and starts real transcodes, which is not
something to do casually on a box that also serves Plex and Jellyfin. **It
times itself**: a full run ends with `N rows, M min, measured <date>`, and that
line is the only figure worth quoting. Last measured: **335 rows in 84 min**
(2026-12-07). Earlier points on the same curve: 253 rows in 53 min
(2026-10-13), 252 rows in 54 min the same day, 86 rows in 21 min
(2026-08-06), 74 rows in 19 min (2026-08-05), down from 47 min at 73 rows the same
night.

**A mutant's side effects are real, because the dev backend is not a
sandbox.** It has the server's SMTP credentials, the owner's account row, and
the live AniList, Jellyfin, Sonarr and skyhook. An audit breaks guards on
purpose, so whatever a broken guard lets out of the process goes out for real.
On 2026-10-13 the full audit's `/api/anime forwards any format to AniList` row
did what it exists to prove is possible: junk reached AniList, its 400s crossed
the health threshold, and the owner was mailed "AniList is not responding" while
production was fine. The agent running the audit knew that row talks to AniList
and never asked what it would trip downstream; it learned about the mail from
another session's fix. `alertAdmins` now refuses outside production (row "a dev
backend mails the owner"), which closes that one door. So, before a full run or
any row you have not run before:

- read what its mutant sends outside the process - upstream requests, mail,
  Sonarr or Jellyfin writes - and what that trips here: health counters, the
  persisted backoff map, cooldowns;
- never start the dev backend with `NODE_ENV=production` to "match prod" - that
  reopens every gate at once: the mail, the Sonarr push, the timers;
- afterwards, search the backend's output for `[alerts] not production`. Each
  line is an alert the gate stopped, and a question about which row caused it.
  The gate is checked BEFORE the master switch, so a line means "this
  process tried", not "this would have reached an inbox": the first full run
  behind it logged two, both the fake "Sunday subtitle run failed" verdict
  `test_local_run_report.py` posts with the switch turned off.

**Don't start an audit straight after `run_all.py`.** The first attempt at that
86-row run wedged at row 34 - the first row that edits a backend *route* file,
so the first real `ts-node-dev` restart - seconds after the player test's four
transcodes. `wait_for_backend` gave up at 90 s, and every backend row after it
reported `WRONG REASON: backend unreachable` while the offline rows kept
passing. The supervisor process survived; the server child it manages did not
respawn. Re-running on a quiet box gave 0 wedges.

That run is why `wait_for_backend` no longer just warns. One timeout still only
warns - a slow restart is a finding the row's own test reports better than a
crash would - but **three consecutive timeouts abort the run**
(`MAX_CONSECUTIVE_WEDGES`). Each row waits twice, on apply and on revert, so
three means the *next* row is failing too and the server is gone rather than
slow. The alternative is what happened here: ~20 further minutes manufacturing
~50 coverage holes that did not exist, which is not weak evidence but
confident wrong evidence. `finally` still restores every mutated file, and an
`_aborting` flag stops `restore()`'s own wait from re-raising the abort from
inside that `finally`. Proven by pointing `_healthy()` at a dead port: 3
warnings, one abort, one row graded of two selected, tree clean.

If it happens: kill the `ts-node-dev` pair, restart `npm run dev`, and re-run.
Where those 28 minutes went, all of it measured rather than estimated:

| change | saved |
|---|---|
| the last 12 UI rows narrowed to one flow (142 s each to 3-37 s) | ~21 min |
| `phone sidebar collapsed` made self-sufficient, so its 2 rows narrow too | ~4.5 min |
| offline rows (unit + replay) no longer wait on a backend they never call | ~3.4 min |
| two `wait_for_timeout` sleeps replaced by condition polls | ~30 s |

Two hand-written estimates lived here
for months - ~35 min (true at 18 rows) and ~118 min (arithmetic, never a
stopwatch) - which is the "quoted a measurement in prose" rot this file warns
about, committed in this file. Measured on a full audit:
Jellyfin peaked at 314% CPU (ffmpeg, three cores) and the host at 45% of twelve.

The trigger for the audit is not a calendar, it is **"I changed a test, or the
code a row points at"** - that is exactly when a row rots, and `--only N` makes
checking one cheap. `test_audit_anchors.py` covers the rot that is detectable
without running anything, on every push; a real audit is still the only way to
find a row whose test has become vacuous.

**(!) AniList rate limit while testing.** Requests are **anonymous, so the limit
is per IP** - AniList documents 90 req/min but has been **degraded to 30** for a
long time, and the whole home network shares one public IP. There is no API key
to raise it; only an OAuth token would give a per-user budget, and nothing here
has one. Three facts from their docs that the code now depends on:

- `X-RateLimit-Limit` / `X-RateLimit-Remaining` come back on **every** response,
  not just 429s. That is the real budget, and it is what pacing decisions read.
- `Retry-After` (seconds) and `X-RateLimit-Reset` (Unix seconds) come back **on
  a 429**.
- Exceeding the limit earns a **one-minute timeout**. There is also a separate,
  undocumented **burst limiter**.

**The biggest cost by far was never the request cadence - it was that one
refresh cost 100 requests instead of 3.** `Page.pageInfo` does not describe the
*filtered* result set for this query. Measured against the live API for SPRING
2026, which really holds ~113 entries:

```
pageInfo: { total: 5000, lastPage: 100, hasNextPage: true, perPage: 50 }
media returned on page 1: 50
```

`fetchSeasonFromAniList` read `lastPage` and fetched **100 pages per season key
per refresh**, about 97 of them empty. Six cache keys is ~600 requests against a
shared 30/min budget, so a single honest "warm once at the start" could not
finish inside the limit, and a mutation audit logged **219 live 429s**. Every
earlier fix here - the TTL, the per-key cooldowns, the budget floor, persisting
the cache across restarts - was tuning the frequency of an operation that was
33x too expensive, which is why none of them ever ended the storm.

Paging now stops on a **short page** (fewer items than `perPage`), the only
signal that tracks the filtered set, with a 20-page cap so a wrong answer
upstream can never do this again. `hasNextPage` is deliberately not consulted:
it is true on page 1 of a 3-page season and stays true. **Don't reintroduce a
count-based stop condition without re-measuring `pageInfo` first.**

It stayed invisible for weeks because the log line said only `AniList 429
(attempt 1/2), waiting 60s`. Naming the key and page in that line
(`AniList 429 for SPRING-2026 p52`) made it obvious immediately - a season with
three pages has no page 52. **A progress line that can't identify what it is
about is not a progress line.**

**The bug that cost the most before that was retrying too soon, not asking too
often.** The backoff used to wait `15s * attempt` when a 429 carried no headers,
so all three attempts landed *inside* the 60 s lockout: the request spent 90 s
failing and returned an error anyway. A cold season load was measured hanging
over three minutes on a window that showed 13 of 30 requests still available.

Restarts are **not** the driver, and blaming them sent one session down the
wrong path. The season data persists in SQLite and the per-key cooldowns persist
in `AppConfig`, so a restart costs a SQLite read and nothing upstream. What
actually sets the floor is arithmetic: a stale row is due for revalidation on
every request, `markFailed` holds it off for `DEFAULT_LOCKOUT_MS` (60 s), so
**each stale key re-attempts once a minute for the whole run** regardless of how
many times the process restarted. Five stale keys across a 19-minute audit is
~95 refresh attempts. The budget floor cannot save you either:
`BUDGET_FRESH_MS` is 60 s, so any reading older than a minute is treated as "the
window rolled over, go ahead" - which is exactly the state each expired cooldown
lands in.

Rules of thumb:
- **Warm before a run, and *wait* for it.** `tools/tests/warm_cache.py` fetches
  the previous, current and next season in both format variants; `run_all.py`
  and `mutation_audit.py` both call it before their first test. A test run must
  never provoke a live AniList 429 - the 429/backoff logic is unit-tested
  (`anilistRateLimit`), off the network. warm_cache **retries rather than
  shrugging** - honouring `Retry-After`, up to `PER_KEY_BUDGET_S` (8 min) per
  key - and if a key still can't be fetched, **both runners refuse to start**.
  That is deliberate: a missing season doesn't make the suite fail, it makes it
  *pass vacuously*, because every fixture joins against an empty list and every
  assertion is trivially satisfied. That has already happened here once, when
  hardcoded fixture mediaIds aged out of the season and every seeded list
  silently matched nothing.
- **Warming reads `SeasonCache.updatedAt` from SQLite, and it has to.** The API
  cannot answer "is this fresh": `/api/anime` serves an expired row *instantly*
  while revalidating behind it, so a 200 in 40 ms means a row exists, not that
  it is warm. warm_cache used to time the response and call anything under
  0.5 s "already warm" - it reported six keys warm while two were 27 h past a
  6 h TTL, which is how a run that had supposedly warmed still spent its whole
  length refreshing.
- **Warming asks the backend's TTL question, not a stricter one.** A first
  attempt demanded every key stay fresh for the entire run (`age + headroom <
  TTL`). Nothing can deliver that: there is no force-refresh path on the route,
  and a row inside the TTL is never refreshed however often you GET it. Warming
  sat waiting 8 minutes for an event that could not happen. It now refreshes
  what the backend considers expired and merely *reports* a key that will
  expire mid-run, which since the paging fix costs one 3-request refresh.
- Don't wipe `SeasonCache` more than once or twice per hour.
- When a season request suddenly takes minutes, check the backend console for
  `AniList 429` lines before suspecting the code - each one names the wait and
  which header produced it. `curl -i` the endpoint and read `X-RateLimit-Remaining`
  rather than guessing.
- Remember `format=TV` is a **separate cache key** from no-format, so Home's
  leftovers call and its main call are two independent fetches per season.
- Controls in place, all of which survive a restart because restarts are what
  generate the load:
  - **Backoff that matches the lockout** (`lib/anilistRateLimit.ts`, unit
    tested): `Retry-After` first, `X-RateLimit-Reset` second with a floor so a
    past timestamp can't cause an instant retry, otherwise a flat 60 s. Attempts
    are capped at **2** - waits are a full window each now, so attempts multiply
    directly into how long a request hangs. Raising that cap without redoing the
    arithmetic re-creates the original bug.
  - **Budget-aware background refresh** - `AppConfig.anilistRateLimit` holds the
    last observed `remaining`; below a floor of 8, optional refreshes stand down.
    A stale row is already being served, so standing down costs a viewer nothing.
  - **Per-key failure cooldown** - `AppConfig.anilistBackoff` maps a season key
    to the time it may next be asked about. Without it a failed refresh re-fired
    on the very next request and on every restart, which is what turned one 429
    into a storm. A blocking fetch inside a cooldown returns `503 UPSTREAM_ERROR`
    immediately instead of holding the connection open.
  - Cold fetches coalesced per season; expired rows served stale while
    refreshing in the background.
- The TTL is a flat **6 hours**, bounded on both sides. Pinning a finished
  season for *days* on the grounds that it "cannot change" is a guess about
  AniList's data that is not ours to make - entries do get added and corrected
  after a season ends. But the original flat *hour* set the background-refresh
  frequency that fed every 429 storm here: the mutation audit grew from 18
  rows (~35 min, inside 1 h) to 57 (~90 min, outside it), and its last half
  hour re-fired a stale refresh on each of its ~114 backend restarts.
  Serve-stale means the TTL adds no viewer latency at any value - it only
  sets how often AniList gets asked - so 6 h buys ~6x less upstream traffic
  for one visible cost: a newly added show takes up to ~6 h to appear.
- **Nothing in the frontend may call `graphql.anilist.co`.** A request the
  backend never sees is invisible to every control above, so none of them apply
  to it. `stores/season.ts` used to export `getCurrentSeasonFromAPI()`, which
  did exactly that; it had no callers and a comment asking people not to wire it
  up, and it was deleted, because an unused hazard plus a warning is a weaker
  safeguard than no hazard. Route any future need through `/api/anime`;
  `computeInitialSeason()` derives the season from the browser clock with no
  network at all.

Suite includes:
| File | Covers |
|---|---|
| `test_season_lookahead.py` | 50-day next-season cutover logic (`LOOKAHEAD_DAYS`; regression for the "X days till" bug, and for the 76->50 move itself), and the server batch's `displayed_season` against the same dates |
| `test_translate_filters.py` | the server batch skips spin-offs (AniList spells it `SPIN_OFF`) and keeps unrelated shows, over real `SeasonCache` rows |
| `test_api_smoke.py` | 15 happy-path API steps: health, auth, list CRUD (PUT/GET/watched/hidden/rank), anime + cache hit, public-list endpoints, options round-trip, /api/users, that un-watching clears `watchedRank` so a re-watch appends rather than reviving it, and (15) that an unranked watched show sorts LAST on `/api/public-list` (SQLite sorts NULLs first) |
| `test_api_negative.py` | 12 negative paths: signup missing/dup, password reset round-trip, missing/malformed JWT, validation errors (incl. a junk `?format=` on `/api/anime`), /translate/check shape, admin endpoint auth gates, a **correctly signed JWT carrying no `id`** (401, not a hang), and (12) a throw inside an async handler being **answered** - `items: [null]` is a 400, a non-string password a coded error - because Express 4 left those requests hanging until `lib/asyncErrors` |
| `test_frontend_smoke.py` | 5 frontend routes render (Playwright) including auth-gated pages |
| `test_ui_interactions.py` | 50 flows (the newest four guard Randomize's show pane, which replaced the pop-up: it replaces the wheel, Rank it keeps it open, Enter on a list row ranks nothing, another show ends the last one's placement and never starts its episode by itself, and switching and the X both stop the transcode - flow 47, stream aborted; the expanded ranking's two views, a real pointer drag, arrows and put-it-last read back from the server - flow 48; a double-clicked slice opening its own show - flow 49; the copy-list panel, which never overwrites a list made in another tab - flow 50. Before them: options never cross accounts on a login/logout race, and a change made just before Logout is still saved - flow 46; a My List that fails to load or save says so, and Retry recovers it - flow 45; before that: a show added from Leftovers is drawn in My List's sidebar and survives a rename, even with the Leftovers fetch failing - flow 44, after one rename deleted it from the server; and before that: the Randomize wheel fits between the docked lists on a narrow desktop window; both side lists close again on a 320px phone, where each hide tab sat under the other list's restore tab; the Randomize show is a full-screen sheet on a phone with the X and every button on screen and not overlapping, and nothing in the pane is cut off on a 1366x768 laptop (flow 40, which tested the old pop-up until the pane replaced it); and the options panel beside the wheel folds, stays folded across a reload, and unfolds to its old size): nine button-click smoke (login -> modal Escape), then one guard per silent-failure class found by the audits and exploratory passes - Compare ranks checked against seeded orders, no API key in /admin's DOM, `unknown`/`notAired` never hide, share-image has real content, per-section progressive loading, a visible unreachable-library / hung-backend / failed-hide-rollback, the /admin/matching resolver-accept + match-dropdown + Run-sweep-button contract, check-batch chunking, in-band translation errors, the phone sidebar default (and that a dismissal of it is remembered), guest options, an oversized wheel image warning instead of wedging the page, a theme choice surviving signup with no wrong-theme first paint, the viewer's library picker (its write stubbed - a real pick rewrites identity for everyone), and **/admin/subtitles' Run-now button** reaching `POST /api/translate/batch` and disabling itself - with alerts switched off around it, because a batch exiting non-zero mails the owner and a test that mails a human on every run trains them to ignore it. Seeds from live season data. Every flow's history and the trap it was watched to fail on: the file's docstring The newest guards **/admin/sonarr**, which had no browser coverage at all: every defect in it - a stray `<td>` putting 8 cells in a 7-column table, a badge wrapping inside its pill, an Include button overlapping a clipped badge, and a headline reading "0 will be added" when Sonarr could not be reached - was found by a person looking, with tsc, svelte-check and the API tests all green. It asserts the SHAPES of those four: cells match the colgroup, every row table shares one column layout, nothing is clipped or wrapped, and the headline never reports "couldn't ask" as zero (checked in both directions so the step is never vacuous). |
| `test_subtitle_paths.py` | Subtitle Paths B/C/D - YouTube CC, Whisper overlay, CC toggle persistence. Path B also pins that the **fullscreen button exists and works while YouTube CC is active** and that Escape in fullscreen leaves the modal alone (it exits via the button, because a synthetic Escape is not the browser's leave-fullscreen gesture) - the fullscreen button was once wrapped in the `!hasEnglishSubs` gate with `allowfullscreen` gone from the iframe, so YouTube-CC trailers had no fullscreen at all. Its mutation row (`T_SUBS`) hides the button for exactly those viewers. The overlay is found by `.sc-subtitle`; the layout-class selector it replaced matched nothing after the cue was re-laid-out, and Path C failed on a clean build |
| `test_burned_in_detection.py` | Whisper large-v3 + OCR burned-in detection (Eren=yes, Sparks=no) - needs GPU |
| `test_match_replay.py` | Replays the shipping `matchSeries` (community-map ids only) over a frozen 8-season corpus - 945 real AniList entries x a 2,271-series library snapshot - and diffs every verdict against a committed baseline, in seconds with no network. Twelve real false positives asserted by name, and a named assertion matching no corpus entry is itself a failure. Fixtures are gitignored (they inventory the media library; this repo is public), so the test SKIPs where they haven't been built. Scope, privacy, and the re-baseline procedure: the file's docstring |
| `test_jellyfin.py` | 14 steps: auth/admin gates, `?token=` paths, availability shape, the stream proxy **refusing every non-`/videos/` path** (a fresh signup once read `/Auth/Keys` through it) + manifest credential-leak assertion, subtitle fetch and caching headers, no credential in `transcodingUrl`, at least one `matchedBy == "id"` (the id tier proven alive), a two-path round trip through the override table (an unheld id AND an outright rejection both flip a show to unavailable, invalidation proven in the persisted blob), films never falling through to series titles, Confirm keeping provenance, the admin lookup returning named, cross-walked, natively-TVDB picks, a viewer pick that corrects a match but is refused (409) over an admin's decision, and (step 14) a dead item id answering 404 `ITEM_GONE` rather than 502 plus the viewer library check throttling a second call. Live steps auto-skip when Jellyfin is unconfigured; cleanup always in a `finally`. Step-by-step history: the file's docstring |
| `test_player.py` | 10 steps driving the real player: pre-warm without an early stream, playback advances, one subtitle menu with a plain-English default, `[`/`]` speed steps with the bar hidden, burned-in subtitles verified in the pixels, 480p in exactly one restart, closing the show pane stopping the transcode (Escape no longer closes the player). Steps 1/2/3/5 are unconditional setup, step 8 reloads before the subtitles-off pass, step 9 stubs an `AbortError` - why each rule exists is in the file's docstring. Auto-skips when Jellyfin is unconfigured or nothing in the season is in the library |
| `test_sonarr.py` | 13 steps on the Sonarr auto-add. This feature WRITES to someone's media server, so the assertions are about the **contract** and above all the **guards**, never which shows are in it. Step 1: **every route must 401 unauthenticated** - there is no public route at all now (the Custom List's `GET /list` was the one, and it went with the list). Step 5 is the one that matters most: it **pauses explicitly**, runs a real `POST /push`, and asserts the `SonarrPush` rows are byte-identical before and after - reading the rows, not the response body, because a guard that wrote first and reported `paused` afterwards would sail through a body check (a hide-rollback test here once checked the server, which is trivially correct when every write fails). It restores the previous setting, and a crash leaves it PAUSED, the safe direction. Steps 2-4: plan shape, **positive integer** tvdbIds (`Identity.tvdbId` is a string, so a missing `Number()` ships a quoted id the lookup misses), **no duplicate tvdbIds** (several AniList ids map to one TVDB id and `resolveIdentity` does not dedupe - no live collisions when measured, so only a prospective assertion can catch it), and query params that 400 rather than silently falling back. Steps 6-7 cross-check the filter against live season data and prove the **air window** is what bounds the plan rather than the identity gate - without it a broken identity lookup looks exactly like a working air-date filter. Step 8: **`/report` must degrade rather than fail** - with Sonarr unreachable it still returns the whole candidate side with `sonarr.observed: false`, since an outage is exactly when someone opens the page - plus `history.pushed` may only count rows whose status is `pushed`, which is written solely on a 201 from Sonarr. Step 9: every row graded, zero `weak` among candidates, and an unverified include refused with 409. Step 10: a fresh snapshot's `ours` must equal its marker-tagged set (two independent computations), then the library check's totals must add up and one series must match a direct Jellyfin read. Step 11: a throwaway non-admin account lists a rule-skipped show - it must stay off the auto-add list until an admin trusts the account, then appear; everything is put back in a `finally`. Step 6 exempts forced rows (they carry `monitor`), except that a forced MOVIE still fails. Step 12: every row has one status, `attention` is exactly wanted-and-red-or-yellow, and every open failure is on a row or in `attention`. Step 13: for the admin's own list, each aired show is re-asked with `fresh` and the report re-read - the rows it calls not `watchable` must be exactly what Randomize's `isNotEnglish` (ported line for line) hides, and every one red. **A successful add is not covered** - it needs write credentials and changes a real library, so it is a manual step (push one with `cap: 1`, check Sonarr's UI, push again and confirm the second run is a no-op). Auto-skips (exit 0) on a cold season cache - these endpoints are forbidden from fetching one - and skips everything after step 1 if it cannot mint an admin token |
| `frontend npm run test:unit` | Pure frontend helpers via `node --test` with type stripping (`frontend/tests`): the reorder arithmetic on Home and Randomize (`rankPlacement` - every drag, arrow and put-it-last saves what it returns), the save queue both pages send ranked lists through (`saveQueue`: debounce, one in flight, latest wins), the title-language fallback (`titles`), the relation badges and Hide sequels (`relations`), the copy-list rules (`copyList`), the admin pages' shared status counts and links (`entryStatus`), `postJson`'s answer-or-throw contract, the trailer subtitle styling (`subtitleStyle`) and the relative times every admin page prints (`time`). Offline; audit rows use `T_FE_UNIT` |
| `backend npm run test:unit` | Pure helpers via `node --test`: `jellyfinApi` (a logged axios error never carries the API key; the auth header's `DeviceId`; the ESM SDK loads under CommonJS; the typed `DeviceProfile` is byte-identical to the hand-written one), `remoteIdentity` (the acceptance ladder and `pickCandidate` against the real measured pairs, `baseTitles` ordering, defensive premiere parsing, the miss-retry tiers incl. the >2y retirement, `retryStateFor`'s cooldown flip, `planSweep`'s cap/cooldown/retired selection incl. the drain override), `seriesIdentity` (the precedence ladder, `needsRemoteLookup`, and `needsRegrade` - stale-by-version, never a human decision, self-terminating; `isDateVerified`'s rung list), `skyhookIdentity` (`titleRelated` floors, season-premiere-only verification, undated-future-season, degrade-to-empty), the cross-provider candidate merge (id reference only - the title-merge mutant was watched to fuse two of Echo's three films), `jellyfinFilmIndex` (the coalescing raced and was watched to fail), `animeMatch` (Unicode guards, positive-only guessed ids, the removed contains-tier's four pairs, `classifyMatch`'s four-way partition incl. the unheld-film category error), `libraryPick` (the viewer picker's ranking, and that an id-less library item is never offered), `anilistRateLimit` (the 60 s lockout arithmetic - the headerless rung was watched to fail at 15 s). Also covered, one file each: `alertSettings`, `anilistTvdbMap`, `authCodes`, `batchSchedule`, `downloadHealth`, `entryStatus`, `libraryAudit`, `mapLimit`, `safeError`, `scheduling`, `sonarrApi`, `sonarrPush`, `sonarrSelect`, `subtitleAlerts`, `subtitleCheck`, `subtitleReport`, `upstreamHealth`, `upstreamProbes`, `ytdlpUpdate` - plus `upstreamHealth.store`, the one file that runs against a real throwaway SQLite file (its own process, DATABASE_URL set before `db` loads), because the double outage mail of 2026-10-21 lived in the storage round trip - 28 files, 392 tests on 2026-12-06. Every assertion's story is commented at the assertion in its `.test.ts` |
| `test_rate_limits.py` | Every limiter skips on a dev server (`isDevEnv` in `backend/src/lib/rateLimits.ts`), so **not one is exercised** by anything else here - a limiter set to `max: 1` would lock everyone out and the suite would stay green. Boots a second backend in production mode on :3999 with its own throwaway SQLite file (two backends on one DB caused real lock contention mid-suite), exceeds 20/min on `/api/auth/login`, and asserts `429` + `{ code: 'RATE_LIMITED' }` + `RateLimit-*` headers |
| `test_account_security.py` | The account and admin guards, on a backend it boots itself with an **empty** database. Not steps in `test_api_negative.py`, and the reason is load-bearing: these assertions attempt destructive admin actions, which are refused while the guards hold - and SUCCEED under a mutation run. Against the dev server that meant the real admin's password reset to "taken_over", its email cleared, and a fixture left promoted; the audit reverts source, never data, so nothing put it back. An empty DB is also the only place the `[SETUP]` first-run claim flow exists at all. Covers: the claim code is printed, required, and single-use; signing up confers nothing; an admin with no verified email has no reset path by either door; promotion needs a verified email on the target; a verified address closes the open reset while an address-less account keeps it; an admin's email cannot be cleared; the last admin survives demote and delete; a password change kills existing tokens, on the `?token=` routes too; `/api/jellyfin/status` reports `isAdmin` for a promoted admin and not for a demoted one; and an abandoned email change keeps the confirmed address (the window that once left an admin with no reset path mid-change). **Always rebuilds `dist/`** - reusing it graded a pre-fix build and reported a bug that was already fixed - and **refuses to start on an occupied port**, after a leftover backend answered every request from a different database |
| `test_audit_anchors.py` | Cheap doc-rot checks (seven, ~1.5 s, no servers): EXPLORATORY citations, every mutation anchor resolving exactly once, no no-op rows, every row's `flows` label being selectable, no `expect` another assertion could satisfy, every nested guide section pointed at from the root, and the root guide's size budget. The two original ones: (1) **`EXPLORATORY.md` cites nothing dead** - every referenced file exists, and no `file.ext:NN` line references, which move silently (one did, within an hour of being written). It cannot check the prose, so a pass here does not mean the charter is accurate - see the doc-sync rule above. (2) Every `mutation_audit.py` row still matches its source. A row whose anchor text has moved reports `SKIP`, which is easy to lose in a long audit and means that invariant is silently unaudited - batching the availability lookups moved the `unknown`-never-hides guard into another file and its row went on pointing at code that no longer existed. Runs in ~1.5 s with no servers, so it sits on every push instead of waiting for the next audit. **Catches only the cheap half**: six rows were once vacuous while every anchor resolved perfectly, and only a real audit run finds that |
| `test_yt_guard.py` | The enforced YouTube budget, offline and sub-second, with state redirected to a temp file so the test can neither spend nor reset the real budget. Every matcher decision is pinned because every one was wrong once and found by blocking a person mid-work: the guard's first version blocked `curl raw.githubusercontent.com/yt-dlp/...`, blocked `echo "yt-dlp wiki FAQ"`, silently could not gate `ytimg.com`, and could not see `curl .../api/translate/stream` - the very loop it was built to stop. Also the four budget gates at exactly their caps, cooldown on a block, strike-based tightening (halve caps, double cooldown, floors, week-old strikes expire), `--clear` keeping strike history, and that the **live** `.claude/settings.json` pre-filter reaches every invocation sample - the first `--selftest` compared samples against this file's own token list, a tautology that stayed green while four patterns were unreachable, so a fixture of the grep as it shipped now pins that it could NOT reach `local_translate.py`, and the live check FAILS on a checkout whose grep is not widened (that is the point). Three mutation rows: the off-by-one loosening of the burst cap, the return to substring matching, and `prefilter_reaches` answering yes to everything |
| `test_status_page.py` | `/api/status` - the upstream service status page. Forces a real probe of every configured service, so it is also the only check that would notice a probe query going stale (the AniList one shipped selecting only `pageInfo` and got a 400). Every route 401s unauthenticated and 403s for a signed-up non-admin; `/report` names every registered service and gives each a server-decided state; **a service that is not set up reads `notConfigured`, never `down`**, and after a forced probe nothing probeable is still `unknown`; the alert settings round-trip, with a malformed address dropped rather than stored. Lives in the sequential group and backs up both AppConfig keys |
| `test_candidate_separation.py` | The queue rule on `/admin/matching`: a multi-candidate row may leave the review queue only when the entry's own premiere date SEPARATED the candidates. The logic is unit-tested off the network in `seriesIdentity.test.ts`; this covers the half a unit test cannot - that the verdict reaches the page, over real stored rows. Three checks, and the second is the one that would catch a silent break: sending NO `dates` must settle NOTHING, so a field hardcoded `true` or computed from something other than the date cannot sail through the third. That third re-derives every settled row INDEPENDENTLY (exactly one candidate inside 31 days, no undated sibling, and that candidate the one stored) - an invariant, not a count, because counts go stale every season. Also pins `Cyborg 009: Nemesis`, which exists twice in TVDB with one copy undated and must never be settled. Needs the backend running; ~5 s. |
| `test_download_hold.py` | The production twin of the guard. After the daemon reports a `botwall` failure, `/stream` must refuse a cache miss with the friendly message and a `holdUntil` - without asking the daemon for anything - and must record nothing, because a refusal is not an attempt; `/check-batch` must queue nothing and say so in `X-Check-Queue: held` (the header exists so the assertion is non-vacuous with no daemon running - the mutant's `no-daemon` is how it was watched to fail); `/check` must answer from cache only with `hasEnglish: null` and write no row. Backs up `AppConfig.subtitleDownloadHealth`, injects a bot wall "just now", requests a never-existing id, asserts, restores in a `finally`. Runs in `run_all`'s **sequential** group because it mutates shared backend state. Three route rows (`hold.hold && !hold.hold` on stream and check - type-checks where `false &&` would narrow - and the inverted hold on check-batch), each costing at most one harmless YouTube "unavailable". The asymmetry that a plain 403 must NOT hold is a `T_UNIT` row on `downloadHealth.test.ts` |
| `test_season_source.py` | Needs the dev backend with the calendar season cached. Both batch scripts get their season through `translate_stream.fetch_season`, which reads `/api/anime`, so AniList is asked only under the backend's pacing and `SeasonCache`. Pins that neither script names `graphql.anilist.co`, that the list equals `/api/anime`'s entry for entry with the fields the filters read, and that an unreachable backend gives `[]` and an `[ERROR]` line naming the season |
| `test_run_verdict.py` | Offline. Both batch scripts used to count download errors, print them per season, and fall off the end of `main()` with exit 0 - the Sunday GPU run logged `FALL 2026: 3 translated, 46 errors` four Sundays running while Task Scheduler showed `lastResult=0x0`. `run_verdict` is the missing half; this pins the case that shipped (46 of 49 -> exit 2 and the stale-yt-dlp remedy in the final `Done:` line), what must NOT fail a run (two private trailers, 3 of 49, nothing to do, 2 of 3 under `RUN_FAIL_MIN`), both threshold edges (3 of 6 exactly at the ratio passes; 4 of 6 fails), the bot-wall abort code 3, `classify_error`'s phrase-over-status rule, and that `yt_guard.BLOCK_SIGNS` is the imported container tuple. Also: the **three-valued CC check** - `classify_check_exception` on exception classes named like `youtube_transcript_api`'s (defined in the test, so no package needed), then `check_subtitles` itself driven through a fake module that blocks (a timeout is `null`, never `false`) or raises `IpBlocked`, plus a SKIP-not-PASS check that `DEFINITIVE_NO_CC` names exist in the installed package; **`MODEL_RANK` parity** with `lib/subtitleReport.ts` through ts-node (node missing is a FAIL, the gate needs it) and an AST check that neither batch script assigns its own copy; and `ensure_ytdlp_current` retrying exactly once without `--break-system-packages` when pip says `no such option` (monkeypatched `subprocess.run`, restored in `finally`). Four mutation rows: the impossible comparison that makes a run unable to fail, the classifier calling every failure a definitive no, `large-v3-split` demoted to tie plain `large-v3`, and the retry removed |
| `test_local_run_report.py` | The Sunday run's self-report route. The server could not see that job at all - a failed run uploads nothing, so it looked like a quiet week - and `local_translate.py` now ends by posting its verdict to `POST /local-run`. Pins the gates (401, 403 for a throwaway non-admin, 400 on a malformed body), a real failed verdict round-tripping into `/report.schedule.lastLocalRun` with counts and breakdown, and the `reportedAt` stamp. Mutation row drops `requireAdmin` from the route: the admin page repeats whatever is stored, so an open route lets any account paint a failed month green |
| `test_svelte_check.py` | **`vite build` does not type-check `.svelte` script blocks** - a reference to an identifier that no longer exists compiles and ships, then throws at runtime inside a `try/catch` that degrades quietly. That shipped three times in one day (a deleted `let preparing`; a `.default` unwrapped twice; a renamed `repaintJassub` - the last two silently downgraded every ASS release to WebVTT). `svelte-check` catches all three. A **ratchet** that is now a clean gate: it started at 7 pre-existing errors, all fixed on 2026-10-13, so BASELINE is 0. Never raise it. It has already paid for itself twice over: typing an `apiJson<string[]>` call in Compare made it notice that `suggestions` had been declared `string[]` while every write put `{ value, label }` in and every read used `.value` - declaring it honestly cleared the new error *and* the two standing ones |

Final line on success: `Pre-deploy: 25/25 passed - ready to build` (24/24 with
`--skip-burned-in`). On failure:
`Pre-deploy: FAILED at step X - DO NOT deploy`. A run that can't warm the season
cache stops before step 1 with
`Pre-deploy: FAILED before step 1 - ... the suite would test against missing data`,
and exits non-zero.

---
