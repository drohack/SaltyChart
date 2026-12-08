# SaltyChart - Monorepo Overview

This repository contains the _two_ production images that make up the
SaltyChart deployment:

1. **`backend/`** - Express + TypeScript REST API
2. **`frontend/`** - Svelte + Vite **SPA** that consumes the API

Both are built and orchestrated locally with **Docker Compose**.  Each package
is fully independent - it ships its own `package.json`, lock-file and
configuration.  Keeping them isolated avoids the usual confusion that comes
with "mega" root-level configuration files while still allowing a single
Git repository.

```
.
├── backend         # Express API & Prisma SQLite database
│   ├── Dockerfile
│   ├── package.json
│   └── src/ ...
├── frontend        # Svelte + Tailwind single-page app
│   ├── Dockerfile  # multi-stage - dev & prod
│   ├── package.json
│   └── src/ ...
├── docker-compose.yml  # `docker compose up --build`
└── README.md       # you are here
```

---

## Quick start (developer machine)

### Docker (production-like)

```bash
docker compose up --build
open http://localhost:8085
```

### Local dev (no Docker, Windows)

```bash
# One-time setup
cp backend/.env.example backend/.env   # provides DATABASE_URL for ts-node-dev
pip install youtube-transcript-api     # enables YouTube English CC detection

# Terminal 1 - backend (port 3000)
cd backend && npm install && npm run dev

# Terminal 2 - frontend (port 5173)
cd frontend && npm install && npm run dev
```

`DATABASE_URL` is required - the server exits with `[FATAL]` on startup without
it. The `.env` file keeps it in place across ts-node-dev hot-reloads. SQLite DB
lives at `backend/prisma/prisma/data.db`.

If port 3000 is already in use: `netstat -ano | grep ':3000'` then `taskkill /PID <pid> /F`.

**Copy production's trailer subtitles into the dev DB** before testing trailers
locally. A dev backend that has not seen a trailer downloads it from YouTube,
which spends the repo's YouTube budget on work production already did.
`tools/pull_prod_subtitles.py` copies production's finished translations and
its YouTube-caption verdicts instead, and never asks production for anything
it has not already cached:

```bash
# Once per 7 days: a production admin token, kept OUTSIDE the repo.
# On the production site, DevTools console: copy(localStorage.getItem('token'))
# then paste it into %USERPROFILE%\.saltychart-prod.tok (notepad, not Get-Clipboard
# after copying this line - the clipboard then holds the command, not the token).
py -3.13 -u tools/pull_prod_subtitles.py --dry-run --season WINTER:2027 --season FALL:2026
py -3.13 -u tools/pull_prod_subtitles.py --season WINTER:2027 --season FALL:2026
```

With no `--season` it copies production's default pair (current + next). Pick
the season Home opens on plus the one before it (Leftovers). Re-runs skip what
is already local at an equal or better model, and requests are paced under
production's 120/min per-IP limit (`PACE_S` in the script).

---

## Environment variables

Set in `backend/.env` for local dev, and in the `environment:` block of
`docker-compose.yml` for the server (which reads them from an untracked `.env`
beside it). **A variable added to only one of those two places is the classic
mistake** - the container simply never sees it.

| variable | required | what it does |
|---|---|---|
| `DATABASE_URL` | **yes** | SQLite path. The server exits `[FATAL]` without it. |
| `JWT_SECRET` | **yes in production** | Signs session tokens. Production refuses to boot if it is unset or left as the publicly-known `dev-secret`. |
| `ADMIN_USER_ID` | no (default `1`) | **Bootstrap only.** Names the account that becomes admin on a database that has no admin yet. After that, admin-ness lives on the `User.isAdmin` column and is changed from *Admin -> Users*. |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_USER` / `SMTP_PASS` / `SMTP_FROM` | no | Outgoing mail for password-reset and email-verification codes. Without them the app runs normally and only the routes that mail a code (the coded reset and adding an email) refuse, saying so plainly. Setup notes and one important Gmail trap are in `backend/.env.example`. |

## Who is the admin

- **An existing database**: on first start after upgrading, whichever account
  matches `ADMIN_USER_ID` is promoted once. That is the same account that was
  admin before, so nothing changes hands - and the promotion is guarded on "no
  admin exists at all", so it never runs again and cannot silently undo a later
  demotion.
- **A fresh or emptied database**: nobody is promoted. The backend prints a
  one-time code to its log under `[SETUP]`, and `/admin` shows a claim form
  instead of the usual tabs. Sign in, paste the code, and that account becomes
  the first admin. **Claim it before anyone else signs up**: until an admin
  exists, every restart promotes whichever account holds `ADMIN_USER_ID`
  (default 1), so a stranger who signs up first would become admin at the next
  restart.

  ```bash
  docker logs saltychart-backend | grep SETUP
  ```

  The code lives in memory only and changes on every restart, so it cannot leak
  from a database backup. If every admin account is ever lost, restart the
  backend: it promotes the `ADMIN_USER_ID` account if that still exists, and
  prints a new code if it does not.

Afterwards, promoting and demoting is done on **Admin -> Users**. Promoting
someone requires a verified email on their account, and the last admin can never
be demoted or deleted, so the site cannot end up with no way in.

---

## Feature highlights

SaltyChart is under active development. The list below summarises key
additions so new contributors are not caught off-guard. Grouping is rough
chronological order; all features listed are live.

**Home: watch, name and rank a show in one place**
- Click a show's trailer or cover and it opens beside My List: the trailer
  (with our subtitles), the poster and description in large type for a TV,
  other people's nicknames, a box for
  your own name for it and **Add to My List**. The grid stays where it was.
  Once the show is in My List, typing in that box renames it there as you type,
  and its My List row has arrows to move it, however you opened it. The
  trailer plays when you clicked the trailer; any other way, the cursor is
  in the name box and the trailer waits for you.
- Dragging a show into My List (or pressing "watched trailer") still works.
  With "Prompt rename when adding" on, it opens the same view for that show,
  ready to type its name, with the trailer waiting until you play it and the
  arrows on its My List row to move it.
- Double-click a show in My List to rename it: the same view opens with its
  name selected, so you can type straight over it. **Remove from My List** is
  there too. While a show is being placed, a double-click on another show
  just places it there - close the show first to open a different one.
- Add puts the show at the top or bottom of My List - your choice, saved to
  your account ("Add new shows to", beside the season countdown) - and keeps
  it highlighted while you move it with the arrows (or the arrow keys) or click
  the show it beats, all while the trailer keeps playing. A click on a My List row adds the open show right
  above that row instead (or under the last row, to add it last).
- **Expand ranking** (PC, the same button as on Randomize) shows your whole
  list at once beside My List, for dragging a long list into order; it pauses the trailer and Collapse picks it back up.
- On a phone the show fills the screen, and Add pauses the trailer and opens
  My List over it with the show ready to place.

**Progressive Home loading**
- The season toolbar and section headers render immediately; each section
  (current season vs. Leftovers) pops in as soon as its own fetch lands, with
  shimmer skeleton cards holding the layout in the meantime - no more
  all-or-nothing spinner on a cold cache.
- Cover images blur-up: a tiny low-res cover shows instantly and the full
  quality image fades in when downloaded.
- The backend now fetches AniList pages in parallel on a cold load, cutting
  multi-page season fetches to a fraction of the previous latency.

**Jellyfin integration (optional)**
- The site admin points SaltyChart at a Jellyfin server on the **/admin**
  page (URL + API key, tested with one click). The key is stored server-side
  and never sent to browsers. Viewers never need a Jellyfin account or login.
- The same page picks a **playback account** - Jellyfin applies its policy per
  account, so streaming needs one. Use a dedicated account (library access, no
  bitrate or rating limit; it needn't be an administrator) rather than a real
  person's: it keeps playback off their profile, and tightening their policy
  later can't quietly degrade playback for everyone. Nothing is written to its
  watch history either way - SaltyChart never reports progress. If left unset,
  an administrator is used.
- On the Randomize page, the rolled show's poster carries a **Watch** button
  with the season and episode it will start on, playing in that same box through
  the backend - when the series is found in your library. Matching goes by **id first** - a
  show is identified before it is looked for - and falls back to English *and*
  Japanese titles only when no id exists anywhere. It is season-aware, and picks
  the episode by air date, so a "Part 2" or a mid-season cour opens where it
  actually starts. A match no id confirms says **Might be the wrong show**
  (hover for the library title it matched), and the poster says "Not in
  library" otherwise.
- If the media server can't be reached, the page **says so and offers Retry**
  rather than just showing no Watch buttons - which used to look exactly like
  "none of these are in your library". Bulk Hide/Show changes that the server
  refuses are put back on screen with a note, instead of appearing to work and
  vanishing on the next reload.
- **A show we can identify but don't have is now reported as missing, not
  guessed at.** Previously, if the id said a series wasn't in the library, a
  fuzzy title match could still put a Watch button on it - which is how *Pokémon
  Concierge* offered episode 109 of season 20 of *Pokémon*, and a 2026 *Nanoha*
  offered the 2004 one. Measured across two years of shows, that mistake happened
  12 times and is now impossible.
- Admins get a **Matching** tab under Admin to review and permanently correct any
  match that was made by title alone, so a bad one is fixed once instead of
  coming back whenever the cache expires.
- **Shows the community id map has never covered now get identified automatically.**
  Roughly a third of a season - films, shorts, specials - has no entry in the
  public AniList->TVDB mapping, so nothing could recognise them. SaltyChart now
  looks them up through your own Jellyfin's metadata providers and records what it
  finds, checking each answer against the show's real air date before trusting it.
  It runs quietly in the background and re-checks upcoming seasons every couple of
  days, since new entries appear as a show approaches airing. Anything it isn't
  sure about still shows a Watch button, marked as unconfirmed, and is listed on
  the Matching tab for a one-click confirm.
- **Films are matched against your films.** Previously a movie could only be
  compared against TV series, so *The Last Blossom* offered you *House* and
  *Demon Slayer: Infinity Castle* offered the television show. Now a film either
  finds the actual film - seven you already own became watchable - or honestly
  reports that it isn't in the library.
- Matches confirmed by an AniList->TVDB id chain are shown plainly; ones found
  only by title similarity are marked **unconfirmed match**, so a
  same-name-different-show mix-up is visible before you press play.
- The in-page player is **video.js**, so it comes with a proper control bar,
  speed menu, fullscreen and the usual hotkeys. The one thing added on top is
  what the media servers' own players can't do: `]` / `[` step playback speed
  by **+/-0.10x** (they're locked to 0.25x steps), shown as a VLC-style corner
  flash.
- **Subtitles are drawn into the video by Jellyfin**, using libass and the
  episode's own fonts, so signs, songs and karaoke appear where the release put
  them rather than being flattened to plain text at the bottom of the screen.
  They are part of the picture, so they can't fail to appear on their own, and
  playback no longer has to wait for them. Tracks are chosen from a menu in the
  control bar, defaulting to plain English dialogue rather than an SDH or
  signs-only track.
- **A quality menu** sits next to it: *Auto* (the file's own quality), 1080p,
  720p or 480p - for when the connection can't keep up. Changing either the
  track or the quality restarts the stream where you left off, which takes a
  second or so; that's how every Jellyfin client works, because the choice is
  baked into what the server sends.
- The player loads itself ahead of time: the video code is fetched quietly when
  you open the Randomize page, and a show's playback details when it opens -
  so pressing **Watch** only has to start the stream. Skipped entirely
  on metered or 2G connections.

**Sonarr auto-add (optional)**
- SaltyChart can add each season's **new** anime to Sonarr by itself: TV and
  TV Short only, first seasons only (nothing with a prequel or parent), from
  14 days before each show's own premiere.
- **Each series is added once, and only once.** If you or Maintainerr delete it
  later, it stays deleted - there is no list for Sonarr to re-read and no way
  for it to come back. The only thing that gets a second attempt is a series
  whose TVDB id was wrong and has since been corrected.
- **Off by default.** Nothing is added until an admin turns it on, and the
  admin page shows the exact plan first - what would be added, what you already
  have, what was filtered out and why, and a size estimate.
- Series land in your chosen root folder and quality profile with season 1
  monitored and **no search triggered**, so episodes arrive over RSS as they
  air rather than as a burst of downloads.
- Everything it adds is tagged (`anime` + `saltychart` by default) so
  **Maintainerr** can scope its cleanup to exactly these shows. SaltyChart
  itself can add but never delete or modify - cleanup stays Maintainerr's job.
- Set up on **/admin** (Connection): Sonarr URL + API key, then root folder and
  quality profile picked from what your Sonarr actually offers. Pick a profile
  that **allows upgrades** (here, *Anime Dual Audio (720p)*): one that does not
  keeps whatever arrives first, and for a new show that is often a raw with no
  English subtitles. The dropdown marks those profiles and warns.

**The admin area (site admin only)**
- **/admin** - Connection: Jellyfin and Sonarr credentials, tested with one
  click, keys stored server-side and never sent back to a browser.
- **/admin/matching** - review and correct how AniList entries were matched to
  your library. A correction is remembered permanently.
- **One status per show on both admin pages**: red = can't work until you act
  (no id, Sonarr rejected it, aired with no video, no English on episode 1),
  yellow = probably fine but unverified, blue = not aired yet (with a countdown),
  green = nothing to do. **Needs attention** lists every red or yellow show that
  something wants - the auto-add rules, a trusted user's list, or an Include -
  with the reason printed beside it; nothing is tucked into a dropdown. Red, plus
  anything not aired yet, is exactly what Randomize's *Hide Not English* hides,
  and with *On my list* on the page says how many that is, so the two counts
  match.
- **/admin/sonarr** - what the auto-add is about to do and what it has already
  done, with a *Add now* button and a pause switch. Every wanted show is in its
  season's table, worst first; what a rule skipped is in its own open section. An **English** column on
  every show Sonarr holds says whether it has English subtitles, a dub, or both
  - green when every episode does, red (with a count) when some or none do - read
  from Jellyfin's own tracks, so a signs-only track does not count. **Refresh
  Jellyfin** (top of the page) is for after you change a series in Sonarr: it
  finds episodes Sonarr replaced that Jellyfin has not picked up yet (they cannot
  play until it does), asks Jellyfin to rescan just those series, and updates the
  column. It also runs once a day on its own, so Sonarr's "Update Library"
  connection can stay off.
- **Lists drive Sonarr too.** Any show on a trusted user's list for the current
  or next season is added to Sonarr even when the auto-add rules would skip it
  (a sequel, an ONA) - a sequel downloads only its new season. Trust an account
  with the **Adds to Sonarr** toggle on /admin/users; admins always count, and
  new signups never do until you say so.
- **Replaced episodes heal themselves in the player.** When Sonarr upgrades a
  file, Jellyfin gives the episode a new id; Randomize's show pane notices and
  points *Watch* at the new one instead of opening a black player. Series whose
  Jellyfin listing hid them from SaltyChart (17 on this server) now show their
  Watch button.
- **/admin/status** - whether the outside services SaltyChart depends on are
  still answering: YouTube, TVDB, TMDB, AniList, the id map, Jellyfin, Sonarr,
  email and PyPI. Each row shows its state, when it last worked, and the exact
  failure if it is not working. An email goes out once a service has been
  failing continuously for a while - 10 minutes for most, 2 hours for TVDB,
  TMDB and AniList, so a short block or a burst of errors during a sweep never
  mails - and, if you opt in per service, once when it recovers. A status code
  like 400 or 403 means the service is up and refusing us: it changed what it
  accepts, or it is blocking our address. The same page turns those alerts on
  or off, per service, and takes extra recipients; the SMTP connection itself
  is set on the server. It also holds a **scheduled maintenance window** - by
  default the Unraid appdata backup's own schedule (`0 5 18 */3 *`, 05:00 on
  the 18th of Jan/Apr/Jul/Oct, America/Chicago, 150 minutes), which stops every
  container in turn. A Jellyfin or Sonarr outage inside it is not mailed; if
  the service is still down when the window closes, the mail goes out then.
  The page shows the next window's date, so a mistyped schedule is visible.
- **/admin/subtitles** - the state of trailer subtitles: how many trailers we
  have translated and at what quality, which have YouTube captions or burned-in
  subs, when the batch next runs, and a per-trailer table for this season and
  next. It leads with a red banner when trailer downloads have failed three
  times running for a reason that is about *us* - a 403 or a bot wall - with the
  one hint that matters: a 403 there is an out-of-date yt-dlp, not an
  authentication problem. A video YouTube no longer has does not count towards
  that, because an old season can lose five trailers in a row without anything
  being wrong. There is also a warning line while YouTube is rate-limiting the
  server, and the Sunday GPU run's own last report. The same events email the
  **owner** - the first admin with a verified address - plus any extra
  recipients set on `/admin/status`, once per state change: broken, recovered, a
  failed batch, a failed or silent Sunday run. The actions are starting a run
  (the server's `medium` batch; the GPU champion cannot run there), turning our
  subtitles off for a trailer, and clearing a bad translation.

**Version badge in header**
- A small `?` at the top-right of the SaltyChart logo shows the deployed
  version (the `YYYYMMDD-<sha>` image tag) in a tooltip on hover - `dev`
  when running outside a CI-built image.

**Compare redesign (card layout, mobile-first)**
- Cards replace the old 4-column grid - one anime per row with cover, title,
  and a `[your rank | diff badge | other rank]` strip.
- Sticky username bar pins to viewport top while cards scroll.
- Unified controls block: season header + 2-column user grid (you + 2nd user)
  with pre/post-watch selectors and combobox in one place.
- Default sort is now your ranking (`rankA`) instead of difference.
- Mobile layout matches desktop aesthetically; desktop shares ~75% of
  Home's grid width (`calc(100vw - 40rem)` at 2cols breakpoint).
- Custom nicknames take visual priority over canonical titles (primary
  weight, up to 2-line clamp).

**Randomize enhancements**
- **The rolled show replaces the wheel** instead of popping up over the page:
  the poster is the video's cover until you press Watch, the episode plays in
  the same box, and other people's nicknames sit beside it. On a phone it opens
  as a full-screen sheet, with a round play button on the poster. However a show is opened - a spin, a click in the
  Unwatched list, a slice - the lists close behind it. Escape doesn't close a
  playing episode - the X does.
- **Rank it** marks the show watched without closing it (the episode keeps
  playing) and starts placing it in the Watched list: use the arrows, or click
  the show it beats. On a phone, Rank it pauses the episode and slides the
  Watched list open over it; closing the list goes back to the episode.
  Double-click a show in the Watched list (or the expanded ranking) to open it
  the same way, already being placed, with Mark as Unwatched beside it. With
  an unwatched show open, click a show in the Watched list to rank the open
  one right above it, without pressing Rank it. While a show is being ranked,
  a double-click on another just places it there; close the show to open a
  different one.
  **Expand ranking** shows the whole Watched list at once
  over the wheel, as posters or a list - drag any show to a new place, click
  the space after the last show to put one last.
- Double-click a slice of the wheel to open that show without spinning.
- **Copy a trailer list** - if you have no list for the season, Randomize offers
  to copy someone else's: pick whose shows, order and nicknames to start from,
  and the shows other people ranked that it lacks are added at the bottom
  (untick a person to leave theirs out). Handy when the group ranked trailers on
  one account and you are doing the 1st episodes on yours.
- The Unwatched list says how many shows are on the wheel and how many are
  hidden ("12 shown, 4 hidden").
- **Hide Not English** hides every show you cannot watch in English: ones not
  in the library (everything **Hide Not in Library** does - "in the library"
  means a video file is there, aired or not), plus ones whose
  episode has no English subtitles (or only a signs-and-songs track) and no
  English audio. A show it cannot get an answer for is never hidden, and
  neither is one matched only by the start of its title, which may be the
  wrong series.
- "Nicknames from" auto-checks users who have rankings for the current
  season/year (via `GET /api/list/users-with-ratings`), re-running whenever
  season or year changes.
- The options panel beside the wheel ("Add Watched to" + "Nicknames from")
  folds to a single line from its top row, and remembers that in the browser.
- Season row left-aligned to match Home and Compare.

**Hide from Wheel** - right-click a show in *My List* -> **Hide from Randomize**.
Persists the `WatchList.hidden` boolean and is toggled via
`PATCH /api/list/hidden`.

**Bulk list replace** - `PUT /api/list` can replace an entire season's list
in one request. Powers the CSV importer and third-party integrations.

**Nickname sharing** - Randomize's show pane and Compare show friends' custom
nicknames + ranks. Endpoints:
`GET /api/list/users-with-nicknames`, `GET /api/list/nicknames?mediaId=`,
`GET /api/list/users-with-ratings?season=&year=`, `GET /api/list/user-ratings?username=&season=&year=`.

**Nickname user filter** - Randomize's own **Nicknames from** panel (desktop)
lets you choose whose nicknames are displayed; it auto-checks everyone with
entries for the season.

**Real-time subtitle translation** - click a Japanese trailer and get live
English subtitles streamed via SSE. If the video has YouTube English CC
(manual or auto-generated), those are shown instead - they're higher quality.
When no English CC exists, the app suppresses YouTube's Japanese CC and
streams Whisper-translated subtitles. Translations cached in the database so
repeat plays are instant (~50ms). On page load the app batch-checks all
trailers against the cache (`/api/translate/check-batch`) so the CC decision
is instant when the user clicks play. Persistent Python daemon (`small` model,
chunked) handles on-demand requests. Short videos (<=30s) skip chunking. 
Concurrent requests are deduplicated and limited to 2. Subtitles sync to YouTube's playback position (pause, scrub). All transcription
uses `word_timestamps=True` so segment start/end times align to actual word
boundaries rather than Whisper's coarser segment estimates - eliminates the
"subtitle appears before speech" issue. Users can dismiss subtitles via the CC
toggle and the preference persists for all users.

**Pre-translation pipeline** - two tiers:
- **Local GPU** (`tools/local_translate.py`): runs every Sunday at 5am via
  Windows Scheduled Task ("SaltyChart Translate"). No window gate - always runs
  and caches new trailers for all 3 seasons. Uses the **split pipeline**:
  Demucs vocal isolation -> `large-v3` Japanese transcription -> LLM translation
  (`qwen3.5:9b` via Ollama), tagged `large-v3-split`.
- **Server batch** (`backend/scripts/batch_translate.py`, `medium` int8 CPU):
  runs automatically on Wednesdays 2-4am when within 50 days of a season start,
  covering **only the displayed season** (one season's downloads per run keeps
  it off YouTube's bot wall; `--all-seasons` restores the old sweep). Fallback
  only - skips anything already cached at higher quality. Stops at 10am.

Both scripts detect model rank and never downgrade a higher-quality translation.

**Local GPU translation** (`tools/local_translate.py`) - the highest-quality
tier, benchmarked as the bake-off winner. Pipeline: best-quality audio -> Demucs
vocal separation (removes music/SFX so Whisper hallucinates less) -> `large-v3`
Japanese transcription -> natural English translation by a local LLM
(`qwen3.5:9b` via Ollama, started and stopped automatically). Falls back to
end-to-end Whisper translate if Ollama is unavailable. Automatic burned-in
subtitle detection: OCR frames compared to the translated segments via hybrid
fuzzy + semantic matching (sentence-transformers); burned-in videos are flagged
so the frontend defaults subtitles off.

**Per-user subtitle settings** - font size, family, position, text/bg color,
opacity, text outline. Settings popup via gear icon next to the CC button.
Stored per-user in the Settings table. The size and position you pick are
treated as "at a full-size desktop player" and scale down with the player, so
the same settings stay readable and correctly placed on a phone.

**Fullscreen trailers with subtitles** - the trailer player has its own
fullscreen button, and our subtitles and controls stay on screen in fullscreen.
(YouTube's own fullscreen button is turned off, because it fullscreens only its
iframe and would leave the subtitles behind.)

**Auth improvements**
- Login page links directly to Sign Up and Password Reset.
- Sign Up page links back to Login.
- **Password reset takes one of two paths, decided by whether the account has a
  verified email.** No email set: the original username-only reset, unchanged -
  enter username, confirm, set a new password. Email set: a 6-digit code is
  emailed and entered on the same page. Adding an address in
  *Options -> Account* is how you opt in; it only counts once you confirm a code
  sent to it.
- **Admin accounts can only be reset by code**, never through the username-only
  form, because the admin pages hold the Jellyfin and Sonarr credentials. An
  admin with no verified address has no self-service reset at all - another
  admin removes their admin access first.
- **Admin -> Users** manages accounts: promote, demote, clear a password or an
  email (the owner then sets a new one - an admin never sets one), delete. An
  admin's password can be cleared only if that admin has a verified email, and an
  admin's email can never be cleared. Admins are peers, except that the last one
  cannot be removed and promoting someone requires a verified email.
- Changing your password (also in *Options -> Account*) signs out every other
  device.
- Sending mail needs SMTP configured - see *Environment variables* below.
  Without it the coded paths refuse rather than failing silently.

**Season default look-ahead**
- On first load the app now defaults to the *upcoming* season if it starts
  within 50 days (roughly six weeks into the current season),
  so users land on next-season trailers rather than what's already airing.
- Fixed the "X days until next season" countdown which was miscalculating
  season start dates (was using Mar/Jun/Sep/Dec instead of Apr/Jul/Oct/Jan).

**Performance & hardening**
- DB indexes on `WatchList(userId)`, `WatchList(season, year)`,
  `Settings(hideFromCompare)` - created idempotently at startup in
  `ensureDatabaseSchema()`.
- Rate limit (60 req/min per IP) on the four unauthenticated
  `/api/list/*` endpoints (`users-with-nicknames`, `users-with-ratings`,
  `user-ratings`, `nicknames`); global 120 req/min limiter covers the rest;
  20 req/min on `/api/auth`.
- All error responses use a unified shape: `{ error: 'message', code: 'CODE_NAME' }`.
  Codes include `BAD_REQUEST`, `UNAUTHORIZED`, `INVALID_CREDENTIALS`,
  `INVALID_TOKEN`, `USER_NOT_FOUND`, `USER_EXISTS`, `ADMIN_REQUIRED`,
  `BATCH_RUNNING`, `RATE_LIMITED`, `UPSTREAM_ERROR`, `SERVER_ERROR`, `FORBIDDEN`
  (the stream proxy refusing a non-video path). An error nothing caught is
  answered with `SERVER_ERROR` rather than left hanging.
- `dom-to-image-more` is bundled as a lazy chunk (previously a CDN import).

These features are fully documented in the contributor guides - `CLAUDE.md` at
the repo root, with the backend route contracts, matching internals and schema
in `backend/CLAUDE.md` and the per-surface UI detail in `frontend/CLAUDE.md`.
Remember to update them when expanding the API or database schema.

The **frontend** Vite dev-server proxies all `/api/*` requests to the **backend**
container, so no additional environment configuration is required.

---

## Deployment (automatic - push to master)

Deploys are handled by CI + an Unraid pull script. **Pushing to `master` is
deploying**; there is no manual build/transfer step.

1. **Run the pre-deploy suite locally** (CI can't run Playwright/GPU tests):

   ```bash
   # 0. Kill stale ts-node-dev / vite processes from prior sessions
   py -3.13 tools/tests/kill_stale.py

   # 1. Backend + frontend dev servers must be running (npm run dev in each)
   # Backend on :3000, Vite frontend strictly on :5173 (strictPort=true)
   py -3.13 -u tools/tests/run_all.py

   # Expect the final line: "Pre-deploy: 25/25 passed - ready to build"
   # (24/24 with --skip-burned-in - use it if no CUDA)
   ```

2. **Push to `master`.** The `deploy` workflow
   (`.github/workflows/deploy.yml`) typechecks the backend, builds the
   frontend, then builds & pushes both images to GHCR:
   `ghcr.io/drohack/saltychart-{backend,frontend}`, tagged `latest` plus an
   immutable `YYYYMMDD-<shortsha>` for rollback. The push is atomic - a
   failed backend build never publishes a frontend-only update.

3. **The server updates itself.** The `update_saltychart` User Script on
   Unraid (cron, every 10 min; reference copy at
   `tools/unraid/update_saltychart.sh`) runs `docker compose pull` and, only
   when a new image arrived, backs up the DB (existing
   `backup_saltychart_db` script), runs `docker compose up -d`, prunes old
   images, and logs to `/mnt/user/appdata/saltychart/update.log`.

A code change is typically live ~15 minutes after the push (CI ~5 min + poll
interval). The SQLite DB is bind-mounted from
`/mnt/user/appdata/saltychart/prisma`, which deploys never touch.

**Schema changes need no manual step.** `ensureDatabaseSchema()` runs on every
start and adds columns, tables and indexes idempotently - production never runs
`prisma migrate`. The update script backs the DB up before applying any new
image, so the rollback path is unchanged.

**A new environment variable does need one**, because compose reads it from the
untracked `.env` next to the server's `docker-compose.yml`. Add the value there,
then `docker compose up -d`. The variables themselves are already declared in the
compose file with empty defaults, so a missing one degrades rather than breaking
the container: unset `SMTP_*` simply means the routes that mail a code (the coded reset
and adding an email) refuse and say why.

### The base image (why deploys are small)

The backend's heavy layers - python3, ffmpeg, pip deps, and the ~2 GB of
pre-downloaded Whisper models - live in a separate **pinned base image**,
`ghcr.io/drohack/saltychart-backend-base:vN`, built from
`backend/Dockerfile.base`. `backend/Dockerfile` builds `FROM` that pinned
tag, so a routine deploy only transfers ~100 MB of app layers.

To update the base (a model change, a new system package - **not** yt-dlp,
which is upgraded in the app image on every deploy and again daily at runtime;
rebuilding the base for it is the procedure that let it age for six months):

1. Edit `backend/Dockerfile.base`.
2. Run the **build-base** workflow (GitHub -> Actions -> build-base -> Run
   workflow) with the next version, e.g. `v2`.
3. Bump the `FROM ...saltychart-backend-base:v2` line in
   `backend/Dockerfile` and push - that one deploy pulls the full base once,
   then deploys are small again.

### Rollback

Every deploy leaves an immutable tag and a fresh DB backup. GHCR keeps the
**last 10** versions of each image (CI prunes older ones after each deploy),
so the rollback window is the last 10 deploys:

```bash
# On the server: pin compose to the previous tag...
vi /mnt/user/appdata/saltychart/docker-compose.yml
#   image: ghcr.io/drohack/saltychart-backend:YYYYMMDD-abc1234  (and frontend)
docker compose up -d
# ...and if data must rewind, run the restore_saltychart_db User Script.
```

(Return to `:latest` afterwards or the auto-updater won't pick up new
deploys for the pinned service.)

---

### Offline fallback (manual tar deploy)

If GitHub/GHCR is unavailable, the old manual path still works:

```bash
# Build locally (backend needs the base image present or pullable)
docker build -t saltychart-backend:$(date +%Y%m%d) ./backend
docker build -t saltychart-frontend:$(date +%Y%m%d) ./frontend
docker save -o saltychart_$(date +%Y%m%d).tar \
  saltychart-backend:$(date +%Y%m%d) saltychart-frontend:$(date +%Y%m%d)

# Transfer + load
scp saltychart_YYYYMMDD.tar <user>@<unraid-ip>:/mnt/user/SHARE/user/drohackfiles/
ssh <user>@<unraid-ip> docker load -i /mnt/user/SHARE/user/drohackfiles/saltychart_YYYYMMDD.tar

# Point /mnt/user/appdata/saltychart/docker-compose.yml at the loaded tags,
# then Docker -> Compose -> Compose Down / Compose Up in the Unraid GUI.
```

---

## Backup and Restore database

On the Unraid server there's some user scripts to backup the database.
Reference copies live in `tools/unraid/` - if you edit them, update the
server's User Scripts to match. The live DB is the bind mount at
`/mnt/user/appdata/saltychart/prisma/data.db` (**not** the legacy
`saltychart_db` docker volume, which went stale in April 2026 and whose
backups silently contained April data until this was caught in July).

Backup - every month, save 3 (also runs before every auto-deploy swap):
   In the Unraid WebUI go to Settings -> User Scripts
   "backup_saltychart_db" snapshots the live DB via the SQLite online-backup
   API (through the backend container) to /mnt/user/backup/saltychart/

Restore - run from a terminal when needed (it prompts for confirmation):
   "restore_saltychart_db" restores the most recent backup into the live
   data dir, stopping/starting the backend around the swap. The replaced DB
   is kept as data.db.pre-restore.
   For a specific backup: `bash ./restore_saltychart_db/script saltychart_db_2026-07-09_22-53-41.tar.gz`
