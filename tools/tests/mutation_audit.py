"""
Is the pre-deploy suite load-bearing, or does it just pass?

`Pre-deploy: 25/25 passed - ready to build` is the sentence the whole deploy
rests on, and a passing suite says nothing about what it would *catch*. This
breaks one invariant at a time and checks that the test guarding it actually
fails. A mutation that survives is a coverage hole, reported as one.

It found real holes the first time it was run by hand. Two of three mutations
shipped green: the Jellyfin API key stopped being stripped from the URL handed
to browsers (test_jellyfin passed 10/10; test_player failed with the unrelated
message "video never advanced"), and the AniList->TVDB match tier was disabled
so every match silently fell back to fuzzy titles (10/10 again). Both are
failure classes that have already happened in this repo.

Deliberately NOT part of run_all.py: it edits tracked source and is slow. It is
a periodic audit, not a deploy gate. Add a row here whenever you add a test -
a test nobody has watched fail is a test nobody should trust.

Two things about the table are load-bearing, not cosmetic. Rows are **sorted by
the file they edit**, because every switch back to a backend file restarts
ts-node-dev; and the player rows run a **single step** rather than the whole
player test,
because each step that switches stream costs a real transcode. Running this
without either of those pushed the Jellyfin server process to ~800% CPU.

Usage:
  py -3.13 -u tools/tests/mutation_audit.py                # every mutation
  py -3.13 -u tools/tests/mutation_audit.py --only 3       # one, while iterating
  py -3.13 -u tools/tests/mutation_audit.py --list         # just show the table

Needs the same running dev servers as the suite it audits.
"""
import argparse
import subprocess
import sys
import tempfile
import datetime
import time
from dataclasses import dataclass, field
from pathlib import Path

import warm_cache

REPO = Path(__file__).resolve().parents[2]
TESTS = REPO / "tools" / "tests"


def say(msg: str = "") -> None:
    print(msg, flush=True)


# Every other test here does this; this file never did, and it shows up in the
# one place nobody reads carefully - the status bar. Redirected stdout on
# Windows defaults to the locale codec (cp1252), so the em dashes and ellipses
# in these very messages were written as bytes no UTF-8 reader can decode, and
# every progress line arrived with a `?` in it. errors="replace" so a stray
# character from a child's output can never take the run down.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


@dataclass
class Mutation:
    """One invariant, the edit that breaks it, and the test that must notice."""
    name: str
    path: str                 # repo-relative
    find: str
    replace: str
    test: list[str]           # argv, run from REPO
    expect: str               # substring the FAILING output must contain
    guards: str               # what breaks in production if this goes unnoticed
    # Some invariants are enforced in more than one place, and breaking a single
    # site leaves the others still holding the line - the mutation then reads as
    # 'survived' when it was simply too narrow to change any behaviour.
    also: list[tuple[str, str]] = field(default_factory=list)
    # Same idea as `also`, but for sites in *other* files: (path, find, replace).
    # Needed because a guard can legitimately live at more than one layer - the
    # "never act on an `unknown` availability verdict" rule is enforced both
    # where server data enters the store and again in the page that consumes it.
    # Breaking either alone changes no behaviour, because the other still holds,
    # so the mutation reads as 'survived' while proving nothing. The answer is to
    # let the audit express the invariant, not to thin out a safety guard so a
    # single-file mutation can reach it.
    extra: list[tuple[str, str, str]] = field(default_factory=list)
    # Which test_ui_interactions flows this row needs, by their registry label.
    #
    # A T_UI row without this re-runs every browser flow (44) twice - about half
    # this audit's wall clock for rows that touch one screen. Naming the flow
    # cuts a ~110 s child to ~15 s.
    #
    # ONLY labels in that file's SELECTABLE_FLOWS allowlist are accepted, and
    # the test refuses anything else: a flow that inherits state from its
    # predecessors can pass alone while proving nothing, which is precisely how
    # `--only-steps` hollowed out six player rows. The default (no flows) is the
    # full suite, so forgetting this is slow rather than wrong.
    #
    # Never add one without watching the mutant fail UNDER THE NARROWED RUN.
    flows: tuple[str, ...] = ()
    settle: float = 6.0       # ts-node-dev / vite need a moment to reload
    env: dict = field(default_factory=dict)

    @property
    def paths(self) -> list[str]:
        """Every file this mutation edits, so all of them get reverted."""
        seen = [self.path] + [p for p, _, _ in self.extra]
        return list(dict.fromkeys(seen))


BACKEND_JF = "backend/src/routes/jellyfin.ts"
BACKEND_LIST = "backend/src/routes/list.ts"
BACKEND_LIBPICK = "backend/src/lib/libraryPick.ts"
BACKEND_MATCH = "backend/src/lib/animeMatch.ts"
BACKEND_IDENTITY = "backend/src/lib/seriesIdentity.ts"
BACKEND_REMOTE = "backend/src/lib/remoteIdentity.ts"
BACKEND_SONARR = "backend/src/lib/sonarrSelect.ts"
BACKEND_SONARR_PUSH = "backend/src/lib/sonarrPush.ts"
BACKEND_SONARR_ROUTE = "backend/src/routes/sonarr.ts"
BACKEND_SUBS = "backend/src/lib/subtitleReport.ts"
BACKEND_AUTHCODES = "backend/src/lib/authCodes.ts"
BACKEND_AUTH_ROUTE = "backend/src/routes/auth.ts"
BACKEND_ADMIN_USERS = "backend/src/routes/adminUsers.ts"
BACKEND_MIDDLEWARE = "backend/src/middleware/auth.ts"
PLAYER = "frontend/src/components/JellyfinPlayerModal.svelte"
ADMIN_MATCHING = "frontend/src/pages/AdminMatching.svelte"
ADMIN_SONARR = "frontend/src/pages/AdminSonarr.svelte"
BACKEND_LIBAUDIT = "backend/src/lib/libraryAudit.ts"
BACKEND_LIBCHECK = "backend/src/lib/libraryCheck.ts"
BACKEND_ENTRY_STATUS = "backend/src/lib/entryStatus.ts"
SONARR_ENTRY_ROW = "frontend/src/components/SonarrEntryRow.svelte"
PREWARM = "frontend/src/lib/jellyfinPrewarm.ts"
RANDOMIZE = "frontend/src/pages/Randomize.svelte"
RANKING_EXPANDED = "frontend/src/components/RankingExpanded.svelte"
COPY_PANEL = "frontend/src/components/CopyListPanel.svelte"
COPY_LIB = "frontend/src/lib/copyList.ts"
RANK_LIB = "frontend/src/lib/rankPlacement.ts"
TRAILER_PLAYER = "frontend/src/components/TrailerPlayer.svelte"
SHOW_POPUP = "frontend/src/components/ShowPopup.svelte"

PY = ["py", "-3.13", "-u"]
T_JELLYFIN = PY + [str(TESTS / "test_jellyfin.py")]
def player(*steps: int) -> list[str]:
    """The player test, limited to the steps guarding one invariant.

    A full run starts four real transcodes; a targeted one starts two. Across
    five player mutations that is the bulk of the audit's encode load, and none
    of those mutations touches the steps being skipped.
    """
    return PY + [str(TESTS / "test_player.py"),
                 "--only-steps", ",".join(str(s) for s in steps)]
T_NEGATIVE = PY + [str(TESTS / "test_api_negative.py")]
# Boots its own backend on an EMPTY database, so its destructive admin
# assertions cannot touch the dev account. Rows that break an admin guard
# belong here: against the dev server the same assertions succeeded and left
# the real admin's password reset and email cleared.
T_ACCTSEC = PY + [str(TESTS / "test_account_security.py")]
# Cheap (~15 s) and it `fail()`s at the guarded step, so a caught row pays only
# as far as its own assertion - the right layer for a purely server-side rule.
T_SMOKE = PY + [str(TESTS / "test_api_smoke.py")]
T_UI = PY + [str(TESTS / "test_ui_interactions.py")]
T_UNIT = ["npm", "run", "test:unit"]
# The frontend's pure helpers (node --test over frontend/tests). Offline like
# T_UNIT; `--prefix` runs the script in frontend/ from the repo root.
T_FE_UNIT = ["npm", "--prefix", "frontend", "run", "test:unit"]
T_REPLAY = PY + [str(TESTS / "test_match_replay.py")]
# Runs in about a second against no servers, so the doc rows below are the
# cheapest in the table.
T_ANCHORS = PY + [str(TESTS / "test_audit_anchors.py")]
T_YTGUARD = PY + [str(TESTS / "test_yt_guard.py")]
T_HOLD = PY + [str(TESTS / "test_download_hold.py")]
T_VERDICT = PY + [str(TESTS / "test_run_verdict.py")]
T_SUBS = PY + [str(TESTS / "test_subtitle_paths.py")]
T_STATUS = PY + [str(TESTS / "test_status_page.py")]
T_LOCALRUN = PY + [str(TESTS / "test_local_run_report.py")]
T_SONARR = PY + [str(TESTS / "test_sonarr.py")]
T_SEASONSRC = PY + [str(TESTS / "test_season_source.py")]
T_LOOKAHEAD = PY + [str(TESTS / "test_season_lookahead.py")]
T_FILTERS = PY + [str(TESTS / "test_translate_filters.py")]

MUTATIONS: list[Mutation] = [
    Mutation(
        name="the broken-downloads alert mails on every failure past the threshold",
        path="backend/src/lib/downloadHealth.ts",
        # An alert that fires on every failure is the alert that gets muted. The
        # edge is exactly the failure that takes the streak to BROKEN_AFTER.
        find="    crossed: streak === BROKEN_AFTER,",
        replace="    crossed: streak >= BROKEN_AFTER, /* mutation: mails on every failure */",
        test=T_UNIT,
        expect="the broken alert fires once, at the crossing, not on every failure after it",
        guards="a month-long outage produces one mail, not one per trailer per viewer",
    ),
    Mutation(
        name="an unverified admin address receives alerts",
        path="backend/src/lib/subtitleAlerts.ts",
        # The root rule: a verified email is what counts. An unverified address
        # could be anyone's, and it would be told when the server is degraded.
        find="    if (!r.email || !r.emailVerifiedAt) continue;",
        replace="    if (!r.email) continue; /* mutation: unverified addresses count */",
        test=T_UNIT,
        expect="an unverified admin address never receives an alert",
        guards="the same rule that keeps an unverified address from protecting an account",
    ),
    Mutation(
        name="the Sunday-run silence alert repeats every day",
        path="backend/src/lib/subtitleAlerts.ts",
        # Without the stamp the daily timer mails once a day for as long as the
        # task stays down - which is the volume that gets a rule created to bin it.
        find="  if (run.silentAlertedAt) return 'alreadyAlerted';",
        replace="  /* mutation: stamp ignored */",
        test=T_UNIT,
        expect="a silence already alerted is not alerted again",
        guards="once per silence; a new report clears the stamp and re-arms it",
    ),
    Mutation(
        name="a failed CC check is written as no-CC again",
        path="backend/src/lib/subtitleCheck.ts",
        # The original bug: `null !== undefined` is true, so a check that could
        # not find out was pinned as 0 with a fresh lastEnCheckAt for seven days.
        find="  return typeof v === 'boolean' ? (v ? 1 : 0) : null;",
        replace="  return v === undefined ? null : (v ? 1 : 0); /* mutation: null is written as 0 */",
        test=T_UNIT,
        expect="a null verdict from a failed check is not written as no-CC",
        guards="a transient IP block sent a video WITH English captions down the download "
               "path for a week",
    ),
    Mutation(
        name="an arbitrary failure kind is persisted to AppConfig",
        path="backend/src/lib/downloadHealth.ts",
        # `kind` arrives from a spawned process's JSON; everything else on that
        # path is bounded. Only the four known kinds may be stored.
        find="  return (FAIL_KINDS as readonly string[]).includes(k as string) ? (k as FailKind) : 'other';",
        replace="  return typeof k === 'string' ? (k as FailKind) : 'other'; /* mutation: any string stored */",
        test=T_UNIT,
        expect="an unknown failure kind is stored as other",
        guards="persisted config is not a place for an unbounded string from a child process",
    ),
    Mutation(
        name="an idle daemon is logged as busy after a yt-dlp upgrade",
        path="backend/src/lib/ytdlpUpdate.ts",
        # 'none' is the idle norm (the daemon exits after two quiet hours). Calling
        # it busy tells the operator the old version is still serving when it is not.
        find="    case 'none': return 'no daemon was running (not running is the idle norm), the next spawn imports it';",
        replace="    case 'none': return 'daemon busy with a translation, it keeps the old version until its next respawn'; /* mutation */",
        test=T_UNIT,
        expect="an idle daemon is not reported as busy",
        guards="the one daily log line must say which version the next translation uses",
    ),
    Mutation(
        name="a bot wall delivered as a 403 gets the stale-yt-dlp hint",
        path="backend/src/lib/downloadHealth.ts",
        # The daemon checks bot-wall phrases before the 403 status. The hint must
        # follow the same precedence or the admin page recommends the wrong remedy.
        find="  if (kind && kind !== 'forbidden') return false;",
        replace="  /* mutation: kind ignored */",
        test=T_UNIT,
        expect="a bot wall delivered as a 403 gets no stale-yt-dlp hint",
        guards="'upgrade yt-dlp' under a rate-limit banner sends someone down the wrong path",
    ),
    Mutation(
        name="check-batch queues live checks while YouTube is refusing us",
        path="backend/src/routes/translate.ts",
        # Inverting the hold makes every held id queue a live transcript-API call
        # - poking a blocked IP from the one door the hold was supposed to close.
        find="  const held = uncachedIds.length > 0 && (await shouldHoldDownloads()).hold;",
        replace="  const held = uncachedIds.length > 0 && !(await shouldHoldDownloads()).hold; /* mutation: hold inverted */",
        test=T_HOLD,
        expect="FAIL: check-batch queues nothing while holding",
        guards="the header is the observable; the daemon-down case reads no-daemon, not held",
    ),
    Mutation(
        name="/check makes a live YouTube call while holding",
        path="backend/src/routes/translate.ts",
        # `hold.hold && !hold.hold` is always false and type-checks (`false &&`
        # would narrow). The request falls through to a live check on a fake id.
        find="  if (hold.hold) return res.json({ ...cachedExtra, hasEnglish: null, holdUntil: hold.until });",
        replace="  if (hold.hold && !hold.hold) return res.json({ ...cachedExtra, hasEnglish: null, holdUntil: hold.until }); /* mutation */",
        test=T_HOLD,
        expect="FAIL: check answers from cache only while holding",
        guards="one more live request per modal open at a blocked IP",
    ),
    Mutation(
        name="the local-run report route drops its admin gate",
        path="backend/src/routes/translate.ts",
        # /admin/subtitles repeats whatever this route stores. Without the gate
        # any account could rewrite what the page says about the Sunday run -
        # including painting a failed month green.
        find="router.post('/local-run', express.json({ limit: '64kb' }), requireAuth, requireAdmin, async (req: AuthRequest, res: Response) => {",
        replace="router.post('/local-run', express.json({ limit: '64kb' }), requireAuth, async (req: AuthRequest, res: Response) => {  /* mutation */",
        test=T_LOCALRUN,
        expect="FAIL: local-run rejects a non-admin",
        guards="every write route in this router is admin-gated and each has a row; "
               "this one decides what the admin page reports",
    ),
    Mutation(
        name="a batch run that mostly failed exits 0 again",
        path="backend/scripts/translate_stream.py",
        # The original behaviour, restored: no error count ever fails a run. This
        # is the shape that let four Sunday runs with 46/49 failures report
        # lastResult=0x0 for a month.
        find="    if errors - gone >= RUN_FAIL_MIN and errors - gone > (attempted - gone) * RUN_FAIL_RATIO:",
        replace="    if errors > attempted:  # mutation: impossible, so a run can never fail",
        test=T_VERDICT,
        expect="FAIL: 46 of 49 failures is a failed run",
        guards="Task Scheduler and persistBatchRun both read the exit code; a run "
               "that cannot exit non-zero is a run whose failure nobody can see",
    ),
    Mutation(
        name="removed trailers count toward a failed run again",
        path="backend/scripts/translate_stream.py",
        # 2026-09-27: the same six removed trailers fail every Sunday while the
        # cache shrinks what is left to attempt, so they alone crossed 50% (6 of
        # 11) and mailed FAILED with nothing broken.
        find='    gone = kinds.get("unavailable", 0)',
        replace="    gone = 0  # mutation: a removed trailer is a failed download",
        test=T_VERDICT,
        expect="FAIL: six removed trailers of 11 is not a failed run",
        guards="a false FAILED every Sunday is how the real one gets ignored",
    ),
    Mutation(
        name="the failed-run remedy is taken from the removed trailers",
        path="backend/scripts/translate_stream.py",
        find='    counted = {k: n for k, n in kinds.items() if k != "unavailable"}',
        replace="    counted = kinds  # mutation: remedy may say nothing to fix",
        test=T_VERDICT,
        expect="FAIL: the remedy comes from a kind that counted",
        guards="a 403 run mixed with removed trailers would say 'nothing to fix "
               "here' instead of naming the stale yt-dlp",
    ),
    Mutation(
        name="yt-dlp's 'This video is not available' reads as a real failure",
        path="backend/scripts/translate_stream.py",
        # Four of the six removed trailers on 2026-09-27 used this wording and
        # were counted `other`, which also advanced downloadHealth's streak.
        find='    if "Video unavailable" in raw or "Private video" in raw or "This video is not available" in raw:',
        replace='    if "Video unavailable" in raw or "Private video" in raw:  # mutation',
        test=T_VERDICT,
        expect="FAIL: 'This video is not available' classifies unavailable",
        guards="the classifier feeds the verdict, the alert streak and the "
               "viewer's message; an unrecognised wording lies in all three",
    ),
    Mutation(
        name="the YouTube budget lets one call over the 10-minute cap through",
        path="tools/yt_guard.py",
        # An off-by-one on a budget is the classic silent loosening: nothing
        # errors, the guard just admits one more burst than it claims to.
        find="    if len(recent10) >= max10:",
        replace="    if len(recent10) > max10:  # mutation: one over the cap",
        test=T_YTGUARD,
        expect="FAIL: 10-min cap enforced at exactly the cap",
        guards="the burst cap is the gate that maps onto the run that tripped the IP "
               "block; a loose one is a documented number that isn't enforced",
    ),
    Mutation(
        name="a failed skyhook lookup is cached as an empty schedule",
        path="backend/src/lib/skyhookIdentity.ts",
        # The outage shape, restored. skyhook started answering 400 to axios's
        # default User-Agent; the bare catch made every failure an empty result
        # and this line pinned it for the process lifetime, so the whole TVDB
        # evidence tier was dead and nothing said a word.
        find="""  if (failed) return null;
  _showCache.set(tvdbId, { at: _now(), value: show });""",
        replace="""  _showCache.set(tvdbId, { at: _now(), value: show });  /* mutation: a 400 becomes permanent */
  if (failed) return null;""",
        test=T_UNIT,
        expect='a failed show lookup is not cached as "this show has no episodes"',
        guards="'could not ask' must never be cached as 'nothing to find' - the same "
               "rule the unknown-availability and empty-Sonarr-snapshot guards follow",
    ),
    Mutation(
        name="an unverified address can become the alert owner",
        path="backend/src/lib/subtitleAlerts.ts",
        # The same rule the password-reset path follows, for the same reason: a
        # typo in an address nobody confirmed would redirect every alert into a
        # black hole, permanently and silently - and the failure is invisible,
        # because an alert that is never delivered looks exactly like no alert
        # being needed.
        find="""    if (!r.email || !r.emailVerifiedAt) continue;
    if (!best || r.id < best.id) best = { id: r.id, email: r.email };""",
        replace="""    if (!r.email) continue;  /* mutation: unverified counts */
    if (!best || r.id < best.id) best = { id: r.id, email: r.email };""",
        test=T_UNIT,
        expect="an unverified address can never make someone the owner",
        guards="a verified address is the only thing that makes a recipient real; "
               "this is where every operational alert is addressed",
    ),
    Mutation(
        name="a service nobody has checked reports as working",
        path="backend/src/lib/upstreamHealth.ts",
        # The single most load-bearing rule on the status page, and the exact
        # shape of the outage it exists for: "we have not asked" rendered as
        # green is how skyhook stayed invisible for weeks. Same family as an
        # unreachable Sonarr reading "0 still to add".
        find="  if (!rec.lastCheckedAt) return 'unknown';",
        replace="  if (!rec.lastCheckedAt) return 'ok';  /* mutation: never asked reads as healthy */",
        test=T_UNIT,
        expect="a service nobody has checked reads unknown, never ok",
        guards="a status page that cannot say 'I do not know' is worse than none - "
               "it converts ignorance into false reassurance",
    ),
    Mutation(
        name="a service with no saved alert preference goes silent",
        path="backend/src/lib/alertSettings.ts",
        # Absence must mean ENABLED. If it meant off, every service added to the
        # registry later would arrive silent - the failure this feature exists
        # to end, reintroduced through its own settings file.
        find="  if (settings.perService[id] === false) return false;",
        replace="  if (settings.perService[id] !== true) return false; /* mutation: absent means off */",
        test=T_UNIT,
        expect="a service nobody has configured still alerts",
        guards="a new dependency must alert by default; opting out is a decision "
               "someone makes, not the state they inherit",
    ),
    Mutation(
        name="the outage email fires on every failure instead of once",
        path="backend/src/lib/upstreamHealth.ts",
        # The edge rule, per service. `>=` mails on every failure after the
        # third, which is how an alert becomes the noise that gets filtered.
        # The "once" rule moved from `=== brokenAfter` to a stored flag when the
        # quiet window arrived: the streak and the window can become true in
        # either order, so an equality can no longer express "exactly one mail".
        # Dropping the flag is the same bug in its new clothes.
        find="  const due = streak >= brokenAfter && lasted && !rec.downAlertedAt;",
        replace="  const due = streak >= brokenAfter && lasted;  /* mutation: mails on every failure */",
        test=T_UNIT,
        expect="the down alert fires once, at the crossing, not on every failure after it",
        guards="an alert that repeats is an alert that gets muted, and a muted "
               "alert is indistinguishable from the silence it replaced",
    ),
    Mutation(
        name="a failing service waits a full day to be re-checked",
        path="backend/src/lib/upstreamProbes.ts",
        # Removes the "confirm fast" half of "probe daily, confirm fast". With a
        # daily interval and a 3-failure threshold, a real outage would take
        # THREE DAYS to send one email - which is the season-scale blindness the
        # whole feature exists to end.
        find="  const wait = rec.consecutiveFailures > 0 ? CONFIRM_RETRY_MS : (spec.minProbeIntervalMs ?? DAY_MS);",
        replace="  const wait = spec.minProbeIntervalMs ?? DAY_MS;  /* mutation: no fast confirm */",
        test=T_UNIT,
        expect="a service that just failed is re-checked in minutes, not tomorrow",
        guards="probing daily is right because APIs break on a release cadence; it "
               "is only safe if a suspected break is confirmed in minutes",
    ),
    Mutation(
        name="a passive-only service gets probed anyway",
        path="backend/src/lib/upstreamProbes.ts",
        # YouTube is unprobed on purpose: its failure mode IS request volume,
        # so a synthetic request risks deepening the bot wall it exists to
        # detect. This is monitoring that causes the outage it watches for.
        find="  if (spec.passiveOnly) return false;",
        replace="  if (spec.passiveOnly && false) return false;  /* mutation: probe everything */",
        test=T_UNIT,
        expect="passive-only services are never due, and force cannot override that",
        guards="the one service whose failure mode IS request volume must never be "
               "probed; nothing else in the code stops a future edit adding one",
    ),
    Mutation(
        name="a service nobody set up is reported as broken",
        path="backend/src/lib/upstreamHealth.ts",
        # "Not set up" is a deliberate state. Painting it red puts a permanent
        # fault on the page for a service that does not exist, which trains the
        # reader to ignore the page - the same damage as painting it green.
        find="  if (rec.lastSkipped) return 'notConfigured';",
        replace="  if (rec.lastSkipped) return 'down';  /* mutation: unconfigured reads as broken */",
        test=T_STATUS,
        expect="a skipped service reads notConfigured, not down",
        guards="'nobody set this up', 'it is working' and 'it is broken' are three "
               "different answers; the whole page is about keeping them apart",
    ),
    Mutation(
        name="the status report drops its admin gate",
        path="backend/src/routes/status.ts",
        # The page names every service this deployment depends on, its failure
        # text and the addresses that get alerted. None of that is a viewer's
        # business, and a new router is exactly where a missing gate hides.
        find="router.get('/report', requireAuth, requireAdmin, async (_req: AuthRequest, res: Response) => {",
        replace="router.get('/report', requireAuth, async (_req: AuthRequest, res: Response) => {  /* mutation: no admin gate */",
        test=T_STATUS,
        expect="GET /report is 403 for a non-admin",
        guards="every route on this router is admin-only; the service topology and "
               "the alert recipient list are not viewer-facing",
    ),
    Mutation(
        name="the season premiere is skipped once the title already matched",
        path="backend/src/lib/remoteIdentity.ts",
        # The ordering bug, restored: rung A2 (`exact title`) short-circuited
        # past B0, so a date that agreed was never consulted. PSYREN and Sirotan
        # became Sonarr auto-add candidates graded `weak` while TVDB and AniList
        # agreed on the air date to the day.
        find="  if (input.tvdbSeasonDeltaMs != null && input.tvdbSeasonDeltaMs <= AIR_DATE_TOLERANCE_MS) {",
        replace="  if (!input.exact && input.tvdbSeasonDeltaMs != null && input.tvdbSeasonDeltaMs <= AIR_DATE_TOLERANCE_MS) {  /* mutation: title text wins again */",
        test=T_UNIT,
        expect="a season premiere outranks matching title text",
        guards="a date that agrees is the difference between dateVerified and weak, "
               "and weak is what keeps a correct match out of the Sonarr auto-add",
    ),
    Mutation(
        name="a split cour is demoted by its own Part 1 premiere",
        path="backend/src/lib/remoteIdentity.ts",
        # The tempting over-reach: let the season premiere REFUTE as well as
        # vouch. Measured over 8 aired seasons, all 27 known-correct entries it
        # would refute are sequels whose cour TVDB files as one season - Part 2
        # sits ~182d from its own Part 1. This mutant sends them to review.
        find="  if (input.exact && p == null) return { verdict: 'accept', rung: 'exact title' };",
        replace="  if (input.exact && p == null && input.tvdbSeasonDeltaMs == null) return { verdict: 'accept', rung: 'exact title' };  /* mutation: refutes too */",
        test=T_UNIT,
        expect="a season premiere that disagrees never demotes an exact title",
        guards="the rung may only upgrade; refuting costs 16% of correct sequels and "
               "buys nothing the audit could measure",
    ),
    Mutation(
        name="a re-decided row forgets whether its title matched exactly",
        path="backend/src/lib/remoteIdentity.ts",
        # The re-decide path recovers the row's own stored candidate instead of
        # re-searching for it. `exact` is the field that makes that safe: the
        # ladder branches on it, so losing it re-decides an exact-title accept
        # as something else entirely - silently, on a path built for speed.
        find="    exact: match.exact,",
        replace="    exact: false,  /* mutation: forgets the exact-title match */",
        test=T_UNIT,
        expect="the stored choice keeps `exact`, because the ladder branches on it",
        guards="a fast path that quietly decides differently from the slow one is "
               "worse than no fast path",
    ),
    Mutation(
        name="a sequel is judged by its parent series' air date",
        path="backend/src/lib/remoteIdentity.ts",
        # The original gate, restored: the lookup ran only when we HELD the
        # series and its episodes looked wrong, so a candidate about to accept on
        # title text alone never asked - the evidence existed upstream and was
        # simply never requested. The ladder cannot use what nobody fetched.
        find="  const needsSeasonDate = !dateAlreadyVouches;",
        replace="  const needsSeasonDate = false;  /* mutation: only rescues, never verifies */",
        test=T_UNIT,
        expect="the season premiere is FETCHED for a title-only accept",
        guards="the ladder half is useless without the fetch half; this is the one "
               "that actually reaches an unheld upcoming season",
    ),
    Mutation(
        name="a link is nested inside the match-control button",
        path="frontend/src/pages/AdminMatching.svelte",
        # Exactly how this shipped for a few hours: making stored ids verifiable
        # put an <a> inside the <button>. That is invalid HTML - an anchor is
        # interactive content and may not sit in a button - and it broke the
        # control for real, because the anchor's `stopPropagation` swallowed the
        # click. Pressing the middle of "change the match" opened TheTVDB in a
        # new tab instead of the picker. Nothing else catches it: the build was
        # clean, svelte-check was clean, and the id rendered correctly.
        find="                    {:else if selected[r.mediaId]?.tvdbId}TVDB {selected[r.mediaId]?.tvdbId}\n                    {:else if selected[r.mediaId]?.tmdbId}",
        replace="                    {:else if selected[r.mediaId]?.tvdbId}<ExternalIdLink id={selected[r.mediaId]?.tvdbId} label={`TVDB ${selected[r.mediaId]?.tvdbId}`} />\n                    {:else if selected[r.mediaId]?.tmdbId}",
        test=T_UI,
        flows=("remote accept visible",),
        expect="waiting for locator(\"[data-match-dropdown]\")",
        guards="an admin cannot change a wrong match at all, and the failure "
               "looks like a dead button rather than an error",
    ),
    Mutation(
        name="a bot wall is retried instead of aborting",
        path="backend/scripts/translate_stream.py",
        # The dangerous direction of the 403 retry, which is the one worth
        # guarding: retrying a bot wall deepens the exact block that aborting
        # exists to escape, and retrying a dead video spends a request that can
        # never succeed. The retry is narrow ON PURPOSE - `forbidden` only, one
        # extra attempt - because request volume is what tripped YouTube's IP
        # block before, and that block then prevents verifying anything.
        find='    return classify_error(msg) == "forbidden"',
        replace="    return True  # mutation: retry every failure kind",
        test=T_VERDICT,
        expect="FAIL: a bot wall is not retried",
        guards="doubling the requests made during a bot wall is how a soft "
               "block becomes a hard one",
    ),
    Mutation(
        name="a dead video counts as the download path breaking",
        path="backend/src/lib/downloadHealth.ts",
        # Measured on a real run: SUMMER 2026 failed FIVE trailers back to back,
        # every one a removed video (`Video unavailable` or `This video is not
        # available`) - old trailers taken down - against a
        # BROKEN_AFTER of 3. That would mail "the download path is broken" while
        # the same run downloaded 51 other trailers. A video that no longer
        # exists is a fact about that video, not about us.
        find="  return kind !== 'unavailable';",
        replace="  return true;  /* mutation: a dead video breaks the path */",
        test=T_UNIT,
        expect="a dead video is not evidence that downloading is broken",
        guards="an old season is enough to cry wolf, which is how a real "
               "download outage gets ignored when it finally arrives",
    ),
    Mutation(
        name="the red badge ignores the rule the email obeys",
        path="backend/src/lib/upstreamHealth.ts",
        # How the quiet window shipped: the ALERT gained it and `stateOf` kept
        # the streak-alone rule, so /admin/status painted a red Down badge for a
        # service the system had deliberately decided was fine and mailed
        # nothing about - skyhook, 66 ok and 16 failures in one evening, all
        # 500s. Two of this page's five states exist purely so a reader is never
        # misled; that was the page misleading them, and it contradicted the
        # guide's own "the page and the email cannot disagree".
        find="  if (rec.consecutiveFailures >= brokenAfter && failingLongEnough(streakStartedAt(rec), nowIso, windowMs)) {",
        replace="  if (rec.consecutiveFailures >= brokenAfter) {  /* mutation: badge ignores the window */",
        test=T_UNIT,
        expect="the BADGE means what the EMAIL means",
        guards="a red badge nobody was emailed about sends an admin hunting an "
               "outage that is not happening",
    ),
    Mutation(
        name="a burst of failures is called an outage",
        path="backend/src/lib/upstreamHealth.ts",
        # How it shipped: `crossed: streak === brokenAfter`, with no notion of
        # time. skyhook answered 66 calls and failed 16 in one evening - 19.5%,
        # every one a 500, while working fine - and the resolver drains at 300 ms
        # a call, so three in a row is 0.9 SECONDS. It mailed "not responding"
        # and "working again" one minute apart. Raising the threshold 3 -> 6 was
        # tuning; what separates flaky from dead is whether anything succeeded
        # recently.
        # Anchored on the ALERT's use of the shared rule; the badge's use is a
        # separate row, because the two sites failed independently once already.
        find="  const lasted = failingLongEnough(failingSince, nowIso, windowMs);",
        replace="  const lasted = true;  /* mutation: a streak is always an outage */",
        test=T_UNIT,
        expect="a burst of failures is not an outage while something just worked",
        guards="an alert that cries wolf during every drain is the alert that "
               "gets filtered into a folder nobody opens",
    ),
    Mutation(
        name="the outage clock times from the last success again",
        path="backend/src/lib/upstreamHealth.ts",
        # The first window's clock, restored. "Nothing has succeeded for ten
        # minutes" is already true on an idle server before anything fails,
        # because skyhook is probed daily - so on 2026-09-29 six 403s in two
        # seconds mailed "not responding" for a Cloudflare block that lifted
        # within minutes. Duration must be timed from the start of the streak.
        find="  const lasted = failingLongEnough(failingSince, nowIso, windowMs);",
        replace="  const lasted = failingLongEnough(rec.lastOkAt ?? '1970-01-01T00:00:00.000Z', nowIso, windowMs);  /* mutation: the old clock */",
        test=T_UNIT,
        expect="a burst is not an outage even when the last success was hours ago",
        guards="a daily-probed service mails an outage for every few-second block, "
               "which is the alert that trains its reader to ignore it",
    ),
    Mutation(
        name="recovery is announced for an outage nobody was told about",
        path="backend/src/lib/upstreamHealth.ts",
        # The pairing. Once "down" is no longer a single equality, reading
        # recovery off the streak announces "working again" for an outage that
        # was never reported - which is worse than silence, because it implies
        # the reader missed a first mail.
        find="    recovered: !!rec.downAlertedAt,",
        replace="    recovered: rec.consecutiveFailures >= brokenAfter,",
        test=T_UNIT,
        expect="recovery is announced only for an outage we actually reported",
        guards="an unpaired recovery mail reads as a missed outage mail",
    ),
    Mutation(
        name="the alert master switch governs nothing",
        path="backend/src/lib/subtitleAlerts.ts",
        # How the page actually shipped: /admin/status offered a master switch
        # and `alertAdmins` - the one funnel every alert goes through - never
        # read it. Switching alerts off kept mailing, which is worse than having
        # no switch: someone who turns it off and still receives mail cannot
        # tell a broken control from a broken service. Found when the deploy
        # gate's fake Sunday verdict landed in the owner's real inbox.
        find="    if (!settings.masterEnabled) {",
        replace="    if (false) {  /* mutation: the switch governs nothing */",
        test=T_UNIT,
        expect="the master switch on /admin/status actually stops the mail",
        guards="a setting that silently does nothing is believed, so the page "
               "would lie about who is being emailed",
    ),
    Mutation(
        name="a dev backend mails the owner",
        path="backend/src/lib/subtitleAlerts.ts",
        # How it was before: only the timers asked scheduledJobsAllowed, so an
        # alert raised on the request path mailed from any process with SMTP in
        # its .env. This audit's own `/api/anime forwards any format` row made
        # AniList answer 400 five times and the owner got "AniList is not
        # responding" while production was fine.
        find="    if (!(deps.production ?? scheduledJobsAllowed())) {",
        replace="    if (false) {  /* mutation: every process mails */",
        test=T_UNIT,
        expect="a dev backend never mails, whatever the settings say",
        guards="every test run that trips a health threshold mails the owner a "
               "false outage indistinguishable from a real one",
    ),
    Mutation(
        name="an undated sibling counts as refuted",
        path="backend/src/lib/seriesIdentity.ts",
        # The tempting simplification: treat a candidate with no premiere date
        # as one the date rules out, so the row settles anyway. `Cyborg 009:
        # Nemesis` exists TWICE in TVDB with one copy undated - nothing proves
        # they are the same show, which is why the resolver refuses to merge
        # them. "We do not know when it aired" is not evidence against it, the
        # same mistake as reading `unknown` availability as "not in the library".
        find="    if (!Number.isFinite(prem)) return false;",
        replace="    if (!Number.isFinite(prem)) continue;  /* mutation: undated means refuted */",
        test=T_UNIT,
        expect="an undated sibling settles nothing - the Cyborg 009: Nemesis shape",
        guards="a duplicate TVDB record would be silently pinned as the match, "
               "undoing the merge rule by a side door",
    ),
    Mutation(
        name="the queue settles a row whose stored pick the date refutes",
        path="backend/src/lib/seriesIdentity.ts",
        # Measured: 1 of 146 otherwise-separable rows had stored a candidate the
        # date refutes. Without this check that row leaves the review queue
        # looking settled, which is worse than looking unverified - nothing
        # downstream would ever question it again.
        find="  return (!!stored.tvdbId && winner.tvdbId === stored.tvdbId)",
        # `true ||` no longer compiles (TS2872, a constant-truthy left operand), and
        # a mutant that does not compile audits the compiler, not this guard.
        replace="  return !process.env.MUTATION_OFF || (!!stored.tvdbId && winner.tvdbId === stored.tvdbId)",
        test=T_UNIT,
        expect="a stored pick the date REFUTES is never settled",
        guards="settling a row on evidence that points at a DIFFERENT candidate "
               "pins a match its own date disagrees with",
    ),
    Mutation(
        name="a TMDB-only candidate can never be dated",
        path="backend/src/lib/remoteIdentity.ts",
        # The gate as it stood after the sequel fix: the season lookup needed a
        # TVDB id on the candidate itself, and half the search results carry only
        # a TMDB one. completeIdentityIds cross-walks them AFTER the verdict, so
        # the stored row showed a TVDB id the ladder was never allowed to use -
        # which reads as "TVDB does not know this season" rather than "we never
        # asked". Kizu darake Seijo S2 sat unverified while TVDB agreed to the day.
        find="    ?? crosswalkIds({ tmdbId: hit.tmdbId, tmdbKind: hit.tmdbKind })?.tvdbId",
        # A no-op operand rather than a deletion: the mutant must type-check,
        # or the row audits the compiler instead of the guard.
        replace="    ?? null  /* mutation: TMDB-only candidates stay undated */",
        test=T_UNIT,
        expect="a TMDB-only candidate is dated through the id cross-walk",
        guards="half of every search's results reach the season rung only through "
               "the cross-walk; without it they are decided on title text",
    ),
    Mutation(
        name="the cross-walk hands a film a TV series' seasons",
        path="backend/src/lib/anilistTvdbMap.ts",
        # TMDB numbers films and shows independently, so the same integer is two
        # different works. Dropping the namespace check dates a movie candidate
        # against a TV series' season premiere - a confident wrong answer, and the
        # same class as parsing themoviedb_id as a scalar.
        find="      if (input.tmdbKind && ref.kind !== input.tmdbKind) continue;",
        replace="      /* mutation: ignore the namespace */",
        test=T_UNIT,
        expect="a movie id must not borrow a TV series TVDB id",
        guards="a film dated against a series premiere is accepted as fact and "
               "never looks wrong on the page",
    ),
    Mutation(
        name="the CC check calls every failure a definitive no",
        path="backend/scripts/translate_stream.py",
        # The original bug, restored: check_subtitles swallowed every exception
        # as hasEnglish=False, and each write site pinned that as a verdict for
        # seven days - so one transient IP block sent a video WITH English CC
        # down the download path for a week.
        find="    return False if names & set(DEFINITIVE_NO_CC) else None",
        replace="    return False  # mutation: every failure is a verdict",
        test=T_VERDICT,
        expect="FAIL: an IP block is not a verdict",
        guards="the third answer is the whole fix; without it a blocked check is "
               "indistinguishable from a checked video with no CC",
    ),
    Mutation(
        name="the Python model rank drifts from the TypeScript one",
        path="backend/scripts/translate_stream.py",
        # The drift the consolidation exists to make impossible: three hand-synced
        # copies, one missing or mis-ranking large-v3-split, and that path treats
        # champion output as a downgrade target and reprocesses a season for nothing.
        find='    "large-v3-split": 6,',
        replace='    "large-v3-split": 5,  # mutation: ties plain large-v3',
        test=T_VERDICT,
        expect="FAIL: Python MODEL_RANK equals the TypeScript copy",
        guards="one definition per language, and a test that says when the two "
               "disagree, is the only thing standing between a Sunday upload and a "
               "Wednesday re-transcription of the same season",
    ),
    Mutation(
        name="an old pip's unknown-option refusal is accepted as a failed update",
        path="backend/scripts/translate_stream.py",
        # pip < 23.0.1 exits 2 on --break-system-packages. "Failing gracefully" here
        # means staying on the stale yt-dlp forever, which is the outage.
        find='        if r.returncode != 0 and "no such option" in (r.stderr or r.stdout).lower():',
        replace='        if r.returncode != 0 and "no such option" in "":  # mutation: never retries',
        test=T_VERDICT,
        expect="FAIL: an old pip's 'no such option' triggers exactly one retry without the flag",
        guards="the self-upgrade is what reaches the Sunday PC; a pip that refuses the "
               "flag would otherwise leave it stale with a polite log line",
    ),
    Mutation(
        name="the guard's pre-filter check says every command is reachable",
        path="tools/yt_guard.py",
        # The tautology, restored in a new costume: the first --selftest compared
        # samples against this file's own token list and stayed green while four
        # invocation patterns were unreachable by the real settings.json grep.
        find="    return pat.search(sample) is not None",
        replace='    return True  # mutation: every sample "reaches"',
        test=T_YTGUARD,
        expect="FAIL: the shipped pre-filter could not reach local_translate.py",
        guards="the pre-filter is hand-maintained in a gitignored file; this check is "
               "the only thing that notices when it and the matcher drift apart",
    ),
    Mutation(
        name="reordering My List silently does nothing",
        path="frontend/src/components/WatchListSidebar.svelte",
        # The app's core action, and until this flow existed every test SEEDED an
        # order over the API and only read it back - so a drag that moved nothing
        # would have been invisible. `move()` returning early is the whole bug:
        # no error, no request, and the row snaps back as if the drag missed.
        find="    if (!updated) return;\n    list = updated;",
        replace="    if (!updated || true) return;  /* mutation */\n    list = updated;",
        flows=("my list reorder",),
        test=T_UI,
        expect="on screen the order is",
        guards="reordering is the one thing this app is for; nothing else in the "
               "suite performs the drag a user performs",
    ),
    Mutation(
        name="a nickname is dropped on the way to the server",
        path="frontend/src/pages/Home.svelte",
        # Saving a nickname re-PUTs the WHOLE list, so dropping the field still
        # returns 200 and still renders correctly until the page is reloaded -
        # the shape that hides best. Asserting on the request body is the only
        # way to see it at the moment it happens.
        find="    const payload = t.list.map(({ mediaId, customName, watchedAt }) => ({ mediaId, customName, watchedAt }));",
        replace="    const payload = t.list.map(({ mediaId, watchedAt }) => ({ mediaId, watchedAt }));  /* mutation */",
        flows=("nicknames set and shown",),
        test=T_UI,
        expect="customName was dropped on the way out",
        guards="nicknames are the only user-authored text in the product, and the "
               "write is a whole-list replace that succeeds either way",
    ),
    Mutation(
        name="the last admin can be demoted from the page",
        path="frontend/src/pages/AdminUsers.svelte",
        # The backend still refuses (LAST_ADMIN), so this cannot actually lock
        # anyone out - which is exactly why it would go unnoticed. What it
        # destroys is the page's promise that a disabled control with a reason
        # beats an error after the click.
        # No trailing `/* mutation */` here, unlike the rows that edit a
        # `<script>` block: inside an element's attribute list Svelte is parsing
        # MARKUP, not JS, so a comment there is a syntax error. The component
        # then fails to compile, the page renders nothing, and the row "fails"
        # on a missing-selector timeout without ever exercising the guard.
        find="                    disabled={busy[row.id] || adminCount <= 1}",
        replace="                    disabled={busy[row.id]}",
        flows=("admin users page",),
        test=T_UI,
        expect="the only admin could be demoted",
        guards="the admin floor is the one mis-click that cannot be undone from "
               "inside the app; the UI is meant to prevent it being attempted",
    ),
    Mutation(
        name="Compare's share can no longer resolve toJpeg",
        path="frontend/src/lib/shareImage.ts",
        # The same mutation as the Home share row - both share buttons render
        # through this helper - graded by Compare's own flow. Share fails
        # silently inside a try/catch, so each caller needs a flow watching it.
        find="    const toJpeg = (mod.toJpeg ?? mod.default?.toJpeg) as (",
        replace="    const toJpeg = (mod.nope ?? mod.default?.nope) as (  /* mutation */",
        flows=("compare share image",),
        test=T_UI,
        expect="Compare share produced nothing",
        guards="Share fails silently by construction; the Compare half was the "
               "untested one of a pair the docs call brittle",
    ),
    Mutation(
        name="a coded account is offered the open reset form",
        path="frontend/src/pages/ResetPassword.svelte",
        # The server still refuses with CODE_REQUIRED, so nothing is actually
        # reset - but the page would be inviting anyone who knows a username to
        # try, and reporting the refusal as an error on a form that can never
        # succeed. That is the dead end this step exists to prevent.
        find="      if (data.codeRequired) {",
        replace="      if (false && data.codeRequired) {  /* mutation */",
        flows=("password reset journey",),
        test=T_UI,
        expect="a coded account was handed the open reset form",
        guards="the reset page is the whole recovery path for a locked-out user, "
               "and no test loaded it at all before this flow",
    ),
    Mutation(
        name="fullscreen is gated on YouTube CC again",
        path=TRAILER_PLAYER,
        # The regression this session shipped and an audit caught: the fullscreen
        # button sat inside `{#if !hasEnglishSubs}`, and with `allowfullscreen`
        # gone from the iframe that left YouTube-CC trailers with no fullscreen
        # at all. An inline style reproduces exactly that for the same viewers.
        #
        # The control is now an INVISIBLE COVER over YouTube's own fullscreen
        # button rather than a drawn one, so the anchor moved to the line that
        # positions it. The invariant is unchanged and so is the mutant: hide it
        # when YouTube has CC, and those viewers lose fullscreen entirely -
        # ours does nothing and theirs fullscreens the iframe, where our cues
        # and controls cannot be clicked.
        #
        # NOT `hidden={hasEnglishSubs}`, which was tried first and SURVIVED: the
        # UA stylesheet's `[hidden] { display: none }` loses to Tailwind's
        # `.flex { display: flex }` on the button itself, so the attribute was
        # set and the button stayed on screen. A mutant has to be watched fail.
        find='    style="right: 24px; bottom: 80px;"',
        replace='    style="right: 24px; bottom: 80px; {hasEnglishSubs ? \'display:none\' : \'\'}"',
        test=T_SUBS,
        expect="FAIL [B] - fullscreen button missing",
        guards="fullscreen is player chrome, not a subtitle control; Path A is the "
               "path with the most trailers on it and the one nothing else exercises",
    ),
    Mutation(
        name="our cue is not painted while fullscreen",
        path=TRAILER_PLAYER,
        # The half Path B structurally cannot see: its trailer has YouTube CC, so
        # there is no cue of ours to lose. On the Whisper path the cue IS ours,
        # and this is where it vanished repeatedly - the iframe winning the
        # fullscreen takeover leaves it unpainted, because only the fullscreen
        # element is rendered. Hiding the layer under `:fullscreen` reproduces
        # exactly what a viewer saw, and nothing else in the suite notices.
        find="  .sc-player:fullscreen iframe {",
        replace="  .sc-player:fullscreen .sc-cue-layer { display: none; }\n"
                "  .sc-player:fullscreen iframe {",
        test=T_SUBS,
        expect="our subtitle cue disappeared in fullscreen",
        guards="subtitles surviving fullscreen is the whole point of the takeover; "
               "windowed rendering passing says nothing about the fullscreen case",
    ),
    Mutation(
        name="the CC toggle goes dead while fullscreen",
        path=TRAILER_PLAYER,
        # The failure that cost the most to find, because every cheap check calls
        # it a pass: with YouTube's iframe fullscreen our controls were painted
        # above it and took no input, and BOTH a screenshot and
        # `document.elementFromPoint` reported them fine. Only clicking and
        # watching the cue move tells the two apart - so the mutant is a handler
        # that runs and does nothing, not a hidden or covered button.
        find="          subtitlesVisible = !subtitlesVisible;",
        replace="          if (isFullscreen) return;\n"
                "          subtitlesVisible = !subtitlesVisible;",
        test=T_SUBS,
        expect="CC toggle did nothing in fullscreen",
        guards="a control that is visible but inert is the exact bug this session "
               "shipped twice; visibility assertions are blind to it",
    ),
    Mutation(
        name="the rank write matches nothing",
        path="backend/src/routes/list.ts",
        # `PATCH /rank` answers {ok:true} whether or not it updated a row, so a
        # `where` that matches nothing is invisible from the response, from the
        # network tab, and from the screen - the page has already moved the row
        # locally. Only reading the ranks back can see it, which is why the flow
        # does not stop at asserting the request.
        find="      where: { userId: req.userId!, season, year: numericYear, mediaId, watched: true },",
        replace="      where: { userId: req.userId!, season, year: numericYear, mediaId: -1, watched: true },  // mutation",
        flows=("watched rank reorder",),
        test=T_UI,
        expect="watchedRank did not move",
        guards="a write that reports success and changes nothing is the worst "
               "shape of bug this codebase has; the route cannot report it",
    ),
    Mutation(
        name="a wobbling service is called Down again",
        path="backend/src/lib/upstreamHealth.ts",
        # Restores the bug this session fixed, from the page's side: skyhook
        # failing 16 of 66 calls in an evening while plainly working painted a
        # red Down badge and sent no email, so the page contradicted its own
        # alert. The route test cannot see it - only a rendered badge can.
        find="  if (rec.consecutiveFailures >= brokenAfter && failingLongEnough(streakStartedAt(rec), nowIso, windowMs)) {",
        replace="  if (rec.consecutiveFailures >= brokenAfter) {  // mutation",
        flows=("admin status badges",),
        test=T_UI,
        expect="reads state 'down', expected 'failing'",
        guards="Down and Failing are the difference between 'go look now' and "
               "'it is coping'; the page and the alert must never disagree",
    ),
    Mutation(
        name="the YouTube guard goes back to substring matching",
        path="tools/yt_guard.py",
        # The original bug, restored: matching the WORD anywhere blocked fetching
        # yt-dlp's own docs from GitHub and `echo "yt-dlp wiki FAQ"`. A guard that
        # blocks reading about itself gets routed around, and then protects nothing.
        find="    return bool(_HOST_RE.search(cmd) or _INVOKE_RE.search(cmd))",
        replace='    return "yt-dlp" in cmd.lower() or bool(_HOST_RE.search(cmd) or _INVOKE_RE.search(cmd))  # mutation',
        test=T_YTGUARD,
        expect="FAIL: matcher negative: GitHub docs about yt-dlp",
        guards="precision is what makes the guard survivable; every false positive it "
               "shipped with was found by blocking a person mid-work",
    ),
    Mutation(
        name="a plain 403 starts holding downloads like a bot wall",
        path="backend/src/lib/downloadHealth.ts",
        # The asymmetry is the design: a bot wall is YouTube saying "you", a 403
        # is the stale-yt-dlp signature that the daily updater may fix any minute.
        # Holding on a 403 would hide the recovery the health record exists to show.
        find="  if (h.lastFailKind !== 'botwall' || !h.lastFailAt) return null;",
        replace="  if (!h.lastFailAt) return null; /* mutation: every failure kind holds */",
        test=T_UNIT,
        expect="a forbidden (403) failure never holds downloads",
        guards="the 2026-09 outage was a 403; under this mutant the fix would have "
               "deployed and the site would have kept refusing viewers for 15 minutes "
               "after every failed attempt, indistinguishable from still-broken",
    ),
    Mutation(
        name="/stream ignores the bot-wall hold",
        path="backend/src/routes/translate.ts",
        # `hold.hold && !hold.hold` is always false and type-checks; `false &&`
        # would narrow and risk an unreachable-code diagnostic (the compiler
        # trap the account-security rows hit). Under this mutant the request falls
        # through to the daemon, which tries the fake id - one harmless YouTube
        # "unavailable" - so the row is also cheap to watch fail.
        find="  if (hold.hold) {",
        replace="  if (hold.hold && !hold.hold) { /* mutation: hold never applies */",
        test=T_HOLD,
        expect="FAIL: stream refused while holding",
        guards="without the gate every viewer who opens a trailer during a block "
               "sends one more request at a blocked IP - the production twin of the "
               "hand-retry loop tools/yt_guard.py exists to stop",
    ),
    Mutation(
        name="Jellyfin API key is no longer stripped from transcodingUrl",
        path=BACKEND_JF,
        find="""      for (const k of [...params.keys()]) {
        if (/^(api_?key|x-emby-token)$/i.test(k)) params.delete(k);
      }""",
        replace="      /* mutation: strip disabled */",
        test=T_JELLYFIN,
        expect="transcodingUrl containing a credential",
        guards="the server's Jellyfin credential is handed to every viewer's browser",
    ),
    Mutation(
        name="AniList->TVDB/TMDB id match tier disabled",
        path=BACKEND_JF,
        # Both ids, not just tvdbId. Nulling TVDB alone leaves the tier alive
        # through TMDB - measured: step 6 still found id matches, and the
        # mutation was caught by an unrelated assertion instead. A row that
        # fails for the wrong reason audits nothing.
        find="""    const identity = resolveIdentity(mediaId);""",
        replace="""    const identity = { ...resolveIdentity(mediaId), tvdbId: null, tmdbId: null }; /* mutation */""",
        test=T_JELLYFIN,
        expect="NONE by id",
        guards="every match silently degrades to fuzzy titles, which has already "
               "matched a 2026 show to a 2004 one",
    ),
    Mutation(
        name="a known id no longer rules out a title match",
        path=BACKEND_MATCH,
        # Removing the negative-evidence rule, i.e. restoring the fallback that
        # produced every remaining false positive. The replay names the pairs it
        # brings back rather than reporting a moved count.
        # This row and "a guessed id gains negative-evidence power" mutate the
        # same line in opposite directions, which is exactly right: one deletes
        # negative evidence, the other hands it to guesses. Both are wrong, in
        # ways that produce different bugs.
        find="    if (entry.idIsAuthoritative !== false) return null;",
        replace="    /* mutation: fall back to titles */",
        test=T_REPLAY,
        expect="franchise-sibling false positive is back",
        guards="a new work resolves to its franchise parent - Pokemon Concierge "
               "played episode 109 of season 20 of Pokemon",
    ),
    Mutation(
        name="a guessed id gains negative-evidence power",
        path=BACKEND_MATCH,
        # Resolver ids must be positive-only. Granting them both directions lets
        # an unverified TMDB guess delete a working title match - the same
        # false-positive class as the franchise siblings, from the other side.
        find="    if (entry.idIsAuthoritative !== false) return null;",
        replace="    return null; /* mutation */",
        test=T_UNIT,
        expect="positive-only",
        guards="an unverified guess suppresses a Watch button that works today",
    ),
    Mutation(
        name="the air-date gate stops rejecting absurd remote matches",
        path=BACKEND_REMOTE,
        # Without it, "5-Oku-nen Button Part 2" resolves to Babylon 5 (9,441 days
        # off) and "Star Wars: Visions Volume 3" to Star Wars Rebels (2,795).
        find="""    if (input.deltaMs <= AIR_DATE_TOLERANCE_MS) {
      return { verdict: 'accept', rung: `air date ${days(input.deltaMs)}d` };
    }""",
        replace="""    if (input.deltaMs >= 0) { /* mutation: everything within tolerance */
      return { verdict: 'accept', rung: `air date ${days(input.deltaMs)}d` };
    }""",
        test=T_UNIT,
        expect="should reject",
        guards="a TMDB search result decades away from the entry is written into "
               "the identity table as fact",
    ),
    Mutation(
        name="the Sonarr auto-add stops excluding unverified (pending) identities",
        path=BACKEND_SONARR,
        # Everywhere else a resolver guess is positive-only because a bad one
        # costs a Watch button that doesn't work. On this path it costs a whole
        # season of the wrong series on disk, so this is the ONE place the
        # identity filter is stricter than the site's.
        find="  if (!identity || identity.pending || identity.rejected) return null;",
        replace="  if (!identity || identity.rejected) return null; /* mutation */",
        test=T_UNIT,
        expect="an unverified guess must not download a season of the wrong series",
        guards="Sonarr grabs ~4.6 GB of a series we only guessed at, and nothing "
               "on the list says which rows were guesses",
    ),
    Mutation(
        name="the Sonarr auto-add's scope filter is replaced by the site's sequel predicate",
        path=BACKEND_SONARR,
        # The exact 'correction' a future contributor is most likely to make:
        # three other files in this repo test "has ANY of SEQUEL/PREQUEL/
        # SIDE_STORY", and reusing one here looks like removing a duplicate. It
        # silently shrinks the list to shows nobody ever continued, which no
        # count assertion would catch - the list just gets quietly smaller.
        find="    if (t === 'PREQUEL' || t === 'PARENT') return false;",
        replace="    if (t === 'PREQUEL' || t === 'PARENT' || t === 'SEQUEL' || t === 'SIDE_STORY') return false; /* mutation */",
        test=T_UNIT,
        expect="a first season that later got a sequel must still be auto-added",
        guards="every first season that has since spawned a sequel stops being "
               "auto-added - the majority of what the list exists to catch",
    ),
    Mutation(
        name="the Sonarr auto-add stops deduping by tvdbId",
        path=BACKEND_SONARR,
        # Seasons and split cours of one series share a TVDB id and
        # resolveIdentity does not dedupe. There were no live collisions when
        # this was measured, so only a prospective assertion can catch it.
        find="""    if (seen.has(tvdbId)) {
      drop('duplicateTvdbId');
      continue;
    }""",
        replace="    /* mutation: dedupe disabled */",
        test=T_UNIT,
        expect="a tvdbId must appear at most once in the list",
        guards="Sonarr is handed the same series twice in one list",
    ),
    Mutation(
        name="a series we already added is offered again once it is deleted",
        path=BACKEND_SONARR_PUSH,
        # The entire feature in one branch. Without the terminal check a series
        # deleted from Sonarr - by Maintainerr, by a human, for any reason -
        # becomes a candidate again on the next run and is re-added. That is the
        # re-add loop the Custom List had, rebuilt inside the push.
        find="""  if (prior && isTerminal(prior.status)) {
    return { action: 'skip', reason: prior.status === 'pushed' ? 'alreadyPushed' : 'alreadyHeld' };
  }""",
        replace="  /* mutation: push history ignored */",
        test=T_UNIT,
        expect="a series we already pushed is never pushed again",
        guards="every series you delete comes back on the next run, forever",
    ),
    Mutation(
        name="Sonarr saying the series already exists is recorded as a failure",
        path=BACKEND_SONARR_PUSH,
        # The held set comes from a cached snapshot, so a series added between
        # snapshots answers 400 "already been added". Filed as a failure it stays
        # retryable and is retried on every run for ever - the same infinite loop
        # arriving through the error path instead of the happy one.
        find=r"""  if (sonarrValidationMessages(res.body).some((m) => /already\s*(been\s*)?(added|exists)/i.test(m))) {
    return 'alreadyExists';
  }""",
        replace="  /* mutation: already-exists is just another failure */",
        test=T_UNIT,
        expect="Sonarr saying the series has already been added is not a failure",
        guards="a series Sonarr already holds is retried on every run for ever",
    ),
    Mutation(
        name="every skip is recorded, not just the ones Sonarr already holds",
        path=BACKEND_SONARR_PUSH,
        # Recording an EXCLUSION as terminal would outlive the decision behind
        # it: a Sonarr Import List Exclusion can be lifted there, and a row here
        # would keep refusing the series long after someone changed their mind.
        find="    if (s.reason !== 'alreadyHeld') continue;",
        replace="    /* mutation: every skip recorded */",
        test=T_UNIT,
        expect="a terminal row would outlive the human decision behind it",
        guards="lifting an exclusion in Sonarr silently does nothing, because we "
               "pinned our own permanent refusal the first time we saw it",
    ),
    Mutation(
        name="a series Sonarr no longer holds is still reported as an orphan",
        path=BACKEND_SONARR_PUSH,
        # An orphan is a deletion to make BY HAND - we have no delete verb. One
        # named for a series that is already gone asks someone to act on nothing,
        # which is how a real orphan later gets ignored.
        find="    if (!held.has(row.tvdbId)) continue;",
        replace="    /* mutation: gone series still count */",
        test=T_UNIT,
        expect="only a series still held can need deleting",
        guards="the page tells you to delete series that are not there, and the "
               "real ones stop being believed",
    ),
    Mutation(
        name="the run cap discards its overflow instead of deferring it",
        path=BACKEND_SONARR_PUSH,
        # `slice(0, 100)` on a 128-entry season once made a review page report
        # "nothing needs review" for a third of it. Same shape: a truncated plan
        # that reads as a complete one, so "all done" and "10 still waiting"
        # become indistinguishable.
        find="""    } else {
      plan.deferred.push(candidate);
    }""",
        replace="    }",
        test=T_UNIT,
        expect="the rest are deferred, not discarded",
        guards="anything past the cap vanishes silently and the page reports the "
               "run as complete",
    ),
    Mutation(
        name="the ours count includes every tagged series, not just our marker",
        path=BACKEND_SONARR_ROUTE,
        # The exact "simplification" the data invites, and the Custom List
        # version of this line really did make the mistake: it counted rows a
        # snapshot had merely observed, which on a library owned for months
        # claimed the whole thing. Only a 201 from Sonarr writes a `pushed` row,
        # and that is the only thing "we added N" may ever count.
        find="""            markerId === null
              ? []
              : snapshot.series.filter((s) => s.tags.includes(markerId)).map((s) => s.tvdbId),""",
        replace="""            snapshot.series.filter((s) => s.tags.length > 0).map((s) => s.tvdbId), /* mutation */""",
        test=T_SONARR,
        expect="only the marker tag may count, never a shared one",
        guards="the page claims credit for every series you already owned - `anime` "
               "alone is on 692 of them here, and two shows owned for years really "
               "did render as ours",
    ),
    Mutation(
        name="a Sonarr table row loses a cell and every value shifts a column",
        path=SONARR_ENTRY_ROW,
        # The bug as it happened: a stray <td> put 8 cells in a 7-column table,
        # so titles rendered under TVDB and dates under Eps. tsc, svelte-check
        # and the API tests were all green - it was found by a human looking at
        # the screen, which is why this page needed a browser flow at all. Every
        # row on the page now comes from this one component.
        find="  <td><StatusBadge status={row.status} /></td>\n",
        replace="",
        test=T_UI,
        flows=("sonarr page renders",),
        expect="values render under the wrong headings",
        guards="every column on the Sonarr page reads one cell off, so the ids, "
               "dates and states shown belong to the wrong field",
    ),
    Mutation(
        name="a force-include stops checking whether the identity is verified",
        path=BACKEND_SONARR,
        # This is the hole as it actually existed: the forced branch skipped
        # usableTvdbId entirely, so `tvdbId && !pending && !rejected` never
        # applied to overrides. 22 candidates carried a pending identity when it
        # was measured, among them Echo - offered a namesake 1,012 days from the
        # entry's premiere. Row 39 guards the automatic path and passes; this
        # guards the override, which is where the gap was.
        find="""      } else if (unverified && !forced.acknowledgedUnverified) {
        drop('unverifiedNotAcknowledged');""",
        replace="""      } else if (false) { /* mutation: unverified overrides wave through */
        drop('unverifiedNotAcknowledged');""",
        test=T_UNIT,
        expect="an unverified identity must not be force-included blindly",
        guards="one click on Include downloads a whole season of a series we only "
               "guessed at, with nothing on screen saying it was a guess",
    ),
    Mutation(
        name="the include endpoint stops refusing an unverified match",
        path=BACKEND_SONARR_ROUTE,
        # The server-side half. The UI asking is a courtesy; this 409 is the
        # guard, and it has to hold for a curl or a stale page too.
        find="  if (unverified && !acknowledge) {",
        replace="  if (false) { /* mutation: never ask */",
        test=T_SONARR,
        expect="expected 409 UNVERIFIED_MATCH",
        guards="any caller can pin an unverified identity onto the list without "
               "ever being told it was unverified",
    ),
    Mutation(
        name="the Sonarr push runs without being switched on",
        path=BACKEND_SONARR_ROUTE,
        # The master switch is the only thing between this feature and someone
        # else's disk. The test pauses explicitly and then checks the push ROWS,
        # not the response body - a guard that wrote first and reported "paused"
        # afterwards would sail through a body-only check.
        find="  return row?.value === 'true';",
        replace="  return true; /* mutation: always on */",
        test=T_SONARR,
        expect="the master switch ignored an explicit pause",
        guards="a deployment that was never switched on starts adding a season's "
               "worth of series to Sonarr on its own",
    ),
    Mutation(
        name="the admin gate comes off the Sonarr router",
        path=BACKEND_SONARR_ROUTE,
        # One `router.use` gates every route here. /report carries what Sonarr
        # holds and excludes, which is not a viewer's business, and /push
        # starts downloads.
        find="router.use(requireAuth, requireAdmin);",
        replace="/* mutation: router.use(requireAuth, requireAdmin); */",
        test=T_SONARR,
        expect="expected 401 unauthenticated",
        guards="the whole Sonarr library and exclusion list are served to anyone "
               "who asks",
    ),
    Mutation(
        name="the Sonarr auto-add's next season stops rolling into the next year",
        path=BACKEND_SONARR,
        # FALL -> WINTER is the only season step that changes the year, so this
        # is invisible for nine months and then serves WINTER of the year that
        # has already happened - an empty or stale second season, every Q4. The
        # same test pins the UTC-vs-local half of this function, which is what
        # caught the original bug.
        find="    year: nextIdx === 0 ? current.year + 1 : current.year,",
        replace="    year: current.year, /* mutation */",
        test=T_UNIT,
        expect="FALL is followed by WINTER of the NEXT year",
        guards="from October onwards the list's second season is the wrong year, "
               "so nothing upcoming is ever proposed",
    ),
    Mutation(
        name="a film we don't hold falls back to matching TV series",
        path=BACKEND_JF,
        # Restoring the category error: without the early return, a film id that
        # isn't in the film index drops through to title-matching a series-only
        # list. Measured at 26 wrong matches against 1 real one.
        find="""      if (!film) {
        const data = { available: false, matchedBy: 'id', idConfident };
        rememberAvailability(mediaId, data, 10 * 60 * 1000);
        return data;
      }""",
        replace="      if (!film) { /* mutation: fall through to series */ } else {",
        also=[("      rememberAvailability(mediaId, data, 60 * 60 * 1000);\n      return data;\n    }\n\n    const entry = {",
               "      rememberAvailability(mediaId, data, 60 * 60 * 1000);\n      return data;\n      }\n    }\n\n    const entry = {")],
        test=T_JELLYFIN,
        expect="fell through to a SERIES title match",
        guards="a film resolves to the television series of the same name - "
               "The Last Blossom played House",
    ),
    Mutation(
        name="an explicit rejection no longer suppresses the title match",
        path=BACKEND_JF,
        # This shipped broken and no test caught it: a rejection carries no ids,
        # so without the short-circuit it falls through to the title tier - the
        # very match being rejected. It looked fixed on screen (the row leaves
        # the review list) while the Watch button stayed.
        find="    if (identity.rejected) {",
        replace="    if (false) { /* mutation */",
        test=T_JELLYFIN,
        expect="a rejection with no ids",
        guards="Reject on /admin/matching saves a row, drops the entry from the "
               "list, and leaves the wrong Watch button on screen",
    ),
    Mutation(
        name="a recorded miss shadows the community map",
        path=BACKEND_IDENTITY,
        # Both halves of "check again later" were broken by the same bookkeeping
        # row. This half meant a pair added upstream could never take effect:
        # once we had looked and failed, our empty row answered first, forever.
        # Nothing observable goes wrong - the system just silently stops
        # improving, which is why it needs a test rather than a reader.
        find="  if (override && !isBookkeeping) {",
        replace="  if (override) { /* mutation */",
        test=T_UNIT,
        expect="shadow the community map",
        guards="identity quietly stops improving as the upstream map fills in",
    ),
    Mutation(
        name="a failed lookup retires an entry forever",
        path=BACKEND_IDENTITY,
        # The other half: the sweep filtered on \"has any identity row\", so one
        # empty search result took the entry out of scope permanently and the
        # retry tiering below it could never fire.
        find="  if (o?.tvdbId || o?.tmdbId) return false;           // we already have an id",
        replace="  if (o) return false; /* mutation */",
        test=T_UNIT,
        expect="re-examines an entry it previously failed on",
        guards="a show that gains a TVDB/TMDB record as it approaches airing is "
               "never looked at again",
    ),
    Mutation(
        name="concurrent cold film lookups each fetch the whole index",
        path="backend/src/lib/jellyfinFilmIndex.ts",
        # The whole guard is check-and-set with nothing awaited between. Making
        # the set unconditional recreates the race the first shape had (check,
        # await the persisted read, then assign): the availability batch's
        # concurrency pool starts one ~6,600-item scan per movie entry.
        find="  if (!_filmsInFlight) {",
        replace="  if (true) { /* mutation: every caller starts its own fetch */",
        test=T_UNIT,
        expect="share one in-flight fetch",
        guards="a cold wheel with two films fires duplicate full-library scans "
               "at Jellyfin - the stampede class this codebase keeps relearning",
    ),
    Mutation(
        name="a same-day double premiere opens on whichever episode came last",
        path="backend/src/lib/episodeMatch.ts",
        find="    if (delta < bestDelta || (delta === bestDelta && best !== null && earlier(e, best))) {",
        replace="    if (delta < bestDelta) { /* mutation: first-seen wins ties */",
        test=T_UNIT,
        expect="ties must go to the earlier episode even when",
        guards="Watch opens episode 2 of a double premiere whenever Jellyfin "
               "happens to list it first - order the API never promised",
    ),
    Mutation(
        name="specials win air-date ties against real episodes again",
        path="backend/src/lib/episodeMatch.ts",
        # Season 0 dates cluster around the seasons they ship with; without the
        # skip a special can sit exactly on the premiere date and beat E1.
        find="    if ((e.ParentIndexNumber ?? 0) < 1 || !e.PremiereDate) continue;",
        replace="    if (!e.PremiereDate) continue; /* mutation: specials compete */",
        test=T_UNIT,
        expect="season 0 must not compete for air-date ties",
        guards="Watch opens an OVA or recap instead of the season premiere for "
               "any show whose specials shipped alongside it",
    ),
    Mutation(
        name="check-batch is sent everything in one request again",
        path="frontend/src/pages/Home.svelte",
        # The route does .slice(0, 100): everything past position 100 is
        # silently dropped, those shows never learn they have English CC, and
        # each starts a needless Whisper translation when opened. Only
        # meaningful while current+prev trailers exceed 100 (the flow prints
        # the live count; 146 when this row was written).
        find="""    const chunks: string[][] = [];
    for (let i = 0; i < ids.length; i += CHECK_BATCH_MAX) {
      chunks.push(ids.slice(i, i + CHECK_BATCH_MAX));
    }""",
        replace="    const chunks: string[][] = [ids]; /* mutation: unchunked */",
        flows=("check-batch chunked",),
        test=T_UI,
        expect="the server slices at 100",
        guards="a third of a full season silently loses its known English CC "
               "and burns CPU re-translating trailers that never needed it",
    ),
    Mutation(
        name="a failed translation is console-only again",
        path=TRAILER_PLAYER,
        # "Server busy" was written for a human and only ever reached the
        # console; the viewer saw a trailer with no subtitles, identical to a
        # trailer that simply has none.
        find="          showTranslationError(withHoldHint(data.error, data.holdUntil));",
        replace="          /* mutation: console-only again */",
        flows=("translation error visible",),
        test=T_UI,
        expect="data-translation-error",
        guards="a struggling translation server is indistinguishable from "
               "subtitles that don't exist",
    ),
    Mutation(
        name="the phone sidebar opens over the whole page again",
        path="frontend/src/pages/Home.svelte",
        find="  let sidebarCollapsed = typeof window !== 'undefined' && window.innerWidth < 640;",
        replace="  let sidebarCollapsed = false; /* mutation */",
        flows=("phone sidebar collapsed",),
        test=T_UI,
        expect="covers the viewport centre on a 375px phone load",
        guards="every phone load starts behind a full-screen My List panel "
               "that has to be dismissed before anything is usable",
    ),
    Mutation(
        name="a desktop visit records itself as 'chose expanded'",
        path="frontend/src/pages/Home.svelte",
        # The subtler half of the same bug, found by the flow's realistic
        # ordering (desktop flows run before the phone one): the reactive
        # prefs-save persisted the width DEFAULT as though the user chose it,
        # so one desktop visit poisoned every later phone load.
        find="      if (sidebarChoiceMade) {",
        replace="      if (true) { /* mutation: default recorded as a choice */",
        flows=("phone sidebar collapsed",),
        test=T_UI,
        expect="covers the viewport centre on a 375px phone load",
        guards="anyone who ever opened Home on a desktop gets the full-screen "
               "sidebar back on every phone load, stored as their own choice",
    ),
    Mutation(
        name="a guest's options stop reaching localStorage",
        path="frontend/src/stores/options.ts",
        # The raw `localStorage.setItem` this used to anchor became `writeMirror`
        # when the load path started needing the same write. Anchored on the
        # *persist* call specifically - `writeMirror(resolved)` in the load path is
        # a different guard with its own row.
        find="    writeMirror(value);",
        replace="    /* mutation: guests lose options on reload */",
        flows=("guest options + compare warning",),
        test=T_UI,
        expect="did not reach localStorage",
        guards="a guest's theme and language choices silently revert on every "
               "reload",
    ),
    Mutation(
        name="a typo'd Compare user renders as silence again",
        path="frontend/src/pages/Compare.svelte",
        find="""    suggestionsFor === typedOther &&
    suggestions.length === 0;""",
        replace="""    suggestionsFor === typedOther &&
    false; /* mutation: never fires */""",
        flows=("guest options + compare warning",),
        test=T_UI,
        expect="data-unknown-user",
        guards="a typo leaves the previous user's ranks on screen under the "
               "wrong name, reading as what that person rated",
    ),
    Mutation(
        name="unaired shows no longer light Hide Not in Library",
        path="frontend/src/pages/Randomize.svelte",
        # An unaired show has no episode, so it is not in the library. This
        # rule was once the opposite (unaired shows were kept), and DARK
        # MACHINE, four days from its premiere, survived both hide buttons.
        find="          if (!info.unknown) recordAvailability(mediaId, info.available);",
        replace="          if (!info.unknown && !info.notAired) recordAvailability(mediaId, info.available); /* mutation */",
        flows=("unaired season asked",),
        test=T_UI,
        expect="stays disabled on a season of NOT_YET_RELEASED",
        guards="a show that has not aired stays on the wheel with nothing to watch",
    ),
    Mutation(
        name="Hide Not in Library keeps unaired shows again",
        path="frontend/src/pages/Randomize.svelte",
        # The button lights (the row above) but the click filters them back out.
        find="      const missing = visible.filter((it) => results.get(it.id)?.available === false);",
        replace="      const missing = visible.filter((it) => results.get(it.id)?.available === false && !results.get(it.id)?.notAired); /* mutation */",
        flows=("unaired season asked",),
        test=T_UI,
        expect="Hide Not in Library kept",
        guards="the button promises to hide unaired shows and then keeps every one",
    ),
    Mutation(
        name="Hide Not English keeps unaired shows again",
        path="frontend/src/pages/Randomize.svelte",
        find="    if (!info || info.unknown) return false;",
        replace="    if (!info || info.unknown || info.notAired) return false; /* mutation */",
        flows=("hide not english",),
        test=T_UI,
        expect="Hide Not English left",
        guards="a show premiering next week survives Hide Not English",
    ),
    Mutation(
        name="an unaired show the library lacks reads as broken on /admin/sonarr",
        path=BACKEND_ENTRY_STATUS,
        # Not out yet is not a problem - it keeps its countdown, not a red badge.
        find="  if (av && !av.unknown && !(f.unaired && !av.available)) {",
        replace="  if (av && !av.unknown) { /* mutation */",
        test=T_UNIT,
        expect="an unaired show the library lacks is not out yet, not broken",
        guards="every show premiering next week turns red as 'not in library'",
    ),
    Mutation(
        name="the availability lookup stops marking an unaired show",
        path=BACKEND_JF,
        find="  return withAiring(answer, isUnaired({ status, startDate }, Date.now()));",
        replace="  return withAiring(answer, false && isUnaired({ status, startDate }, Date.now())); /* mutation */",
        flows=("unaired season asked",),
        test=T_UI,
        expect="lack notAired",
        guards="the show pane says 'Not in library' for a show that simply is not out yet",
    ),
    Mutation(
        name="a notAired flag stored in the cache outlives the premiere",
        path=BACKEND_ENTRY_STATUS,
        # The flag is per request; the cache is shared and keyed by AniList id
        # alone. Trusting a stored flag is the same mistake as storing one: an
        # answer cached before the premiere keeps saying "not aired yet" after it.
        find="  return unaired && rest.available === false && !rest.unknown ? { ...rest, notAired: true } : rest;",
        replace="  return unaired && rest.available === false && !rest.unknown ? { ...rest, notAired: true } : (answer as any); /* mutation */",
        test=T_UNIT,
        expect="a flag stored by an older build is dropped once the entry has aired",
        guards="a show that premiered today still reads 'Not aired yet' from a cached answer",
    ),
    Mutation(
        name="every Confirm claims the human looked it up",
        path="frontend/src/pages/AdminMatching.svelte",
        # `chosen` (a picked lookup result) is the Confirm discriminator; its
        # predecessor inferred "hand-typed" from prefilled boxes and relabelled
        # every id-bearing confirm as source:'manual', note:null - wiping the
        # provenance the server-side merge exists to preserve. This recreates
        # that: an untouched confirm is dressed up as a manual correction.
        find="                  const changed = !sameIdentity(sel, baseline[r.mediaId] ?? null);",
        replace="                  const changed = !!sel; /* mutation: any selection reads as a correction */",
        flows=("remote accept visible",),
        test=T_UI,
        expect="relabelled it manual",
        guards="the review page's own Confirm button erases which rung of the "
               "ladder accepted every id it touches",
    ),
    Mutation(
        name="an id paste stops naming the library match",
        path=BACKEND_JF,
        # The preview is the feature: what the admin is agreeing to, named,
        # before Confirm writes it as permanent fact. Unnamed, the lookup is
        # the old raw id box with more steps.
        find="""      if (s) {
        library = { title: s.title };""",
        replace="""      if (s) {
        /* mutation: unnamed */""",
        test=T_JELLYFIN,
        expect="did not name the library match",
        guards="the admin confirms bare numbers again, which is exactly the "
               "blind agreement this control replaced",
    ),
    Mutation(
        name="the sweep stores half-filled identities again",
        path=BACKEND_REMOTE,
        # The remote search supplies TMDB only; a stored series row must take
        # its TVDB sibling from the held library item (or the map) at write
        # time, or every resolver row reads TMDB-flavoured to a Sonarr user
        # and the id redundancy the matcher relies on never materialises.
        # `if (false && library)` was the first version, and it never exercised
        # the guard: TS narrows `library` to null inside the dead block, the
        # file fails to COMPILE (TS18047 x3), and node --test reports the whole
        # test file as ERR_TEST_FAILURE without running one assertion - red for
        # the wrong reason. A mutant must type-check, or it audits the compiler.
        find="""  if (library) {
    tvdbId = tvdbId ?? library.tvdbId ?? null;""",
        replace="""  if (library) {
    tvdbId = tvdbId ?? null; /* mutation: half-filled */""",
        test=T_UNIT,
        expect="must take its tvdb id",
        guards="resolver rows stay TMDB-only forever; nulling one id space in "
               "a library edit silently disables the id tier for them",
    ),
    Mutation(
        name="the id cross-walk stops joining through the anilist key",
        path="backend/src/lib/anilistTvdbMap.ts",
        # Jellyfin's remote search returns TMDB ids only on this server, so the
        # cross-walk is the only thing that puts a TVDB id on a looked-up pick
        # (and vice versa for a pasted tvdb:). Without the join, an id paste
        # resolves to half an identity and nobody is told.
        find="      if (ref) return { tvdbId: wantTvdb, tmdbId: ref.id, tmdbKind: ref.kind };",
        replace="      /* mutation: no join */",
        test=T_UNIT,
        expect="a tvdb id must pick up its tmdb sibling from the map",
        guards="pasted ids and picked results carry only the id space they "
               "arrived in - corrections quietly lose their redundancy",
    ),
    Mutation(
        name="the id map refresh comes due after the alarm that watches it",
        path="backend/src/lib/anilistTvdbMap.ts",
        # The 2026-09-22 alert. /admin/status calls the map broken at 48h, and
        # this threshold decides when a boot bothers to refresh - the only
        # chance a deploy-on-push server gets, since every restart resets the
        # 24h timer in index.ts. Put it back above the alarm and the two clocks
        # stop overlapping: nothing refreshes the stamp and the alert stays lit
        # while upstream answers 200 throughout. Nothing else can see this -
        # each piece is correct alone, and no integration test waits 48h.
        find="export const REFRESH_AFTER_MS = 12 * 60 * 60 * 1000;",
        replace="export const REFRESH_AFTER_MS = 7 * 24 * 60 * 60 * 1000; /* mutation */",
        test=T_UNIT,
        expect="a refresh must come due",
        guards="a refresh threshold above MAP_STALE_MS, which guarantees the "
               "id-map alert fires and never clears on a server that restarts "
               "more often than daily",
    ),
    Mutation(
        name="map corroboration is ignored, so a looked-up entry ranks below an unlooked one",
        path="backend/src/lib/seriesIdentity.ts",
        # The 2026-09-22 gate failure. A stored resolver row shadows the
        # community map, so without this rung an entry the map ALSO names grades
        # `weak` - strictly worse than the same entry with no row at all, which
        # would fall through and grade `map`. That is how an unverified row
        # reached the Sonarr auto-add list.
        find="    if (identity.mapCorroborated) return 'map';",
        replace="    /* mutation: corroboration ignored */",
        test=T_UNIT,
        expect="two independent sources naming one id is stronger evidence",
        guards="looking an entry up making it look less certain than never "
               "having looked, and weak rows reaching the Sonarr auto-add list",
    ),
    Mutation(
        name="any map entry counts as corroboration, even one naming a different series",
        path="backend/src/lib/seriesIdentity.ts",
        # The dangerous direction, and the reason the check compares ids rather
        # than asking whether the map knows the entry. IGPX's map id (80391) no
        # longer resolves upstream at all while the resolver's (73011) matches
        # the premiere to a day - so a map entry that DISAGREES is a dispute the
        # review queue must keep, never a reason to call the row settled.
        find="      tvdbIdForAnilist(anilistId) === override.tvdbId",
        replace="      tvdbIdForAnilist(anilistId) !== null /* mutation: presence, not agreement */",
        test=T_UNIT,
        expect="an id the map CONTRADICTS is disputed, not corroborated",
        guards="a disputed id being blessed as map-grade and auto-added, which "
               "is the one direction that costs a wrong series",
    ),
    Mutation(
        name="recovery alerts default back to on",
        path="backend/src/lib/alertSettings.ts",
        # `perService` treats an absent key as ENABLED, so a service added next
        # year cannot break silently. Recovery is the deliberate opposite: most
        # services here keep serving from cache while down, so nothing waits on
        # the news that one is back, and mail saying what the reader already
        # knows is what trains them to ignore the sender. Flip the default and
        # every service starts announcing recovery again.
        find="  if (kind === 'recovered') return settings.perServiceRecovery[id] === true;",
        replace="  if (kind === 'recovered') return settings.perServiceRecovery[id] !== false; /* mutation */",
        test=T_UNIT,
        expect="an unconfigured service must not announce that it recovered",
        guards="every service silently opting itself back in to recovery mail",
    ),
    Mutation(
        name="a silenced service can still announce that it recovered",
        path="backend/src/lib/alertSettings.ts",
        # Order is the guard. `downAlertedAt` is stamped when the streak crosses
        # whether or not the mail was actually sent, so asking the recovery
        # switch first lets a service whose outage alerts are OFF send "working
        # again" for a break the reader was never told about - worse than either
        # switch alone, and nothing downstream would catch it.
        find="""  if (settings.perService[id] === false) return false;
  if (kind === 'recovered') return settings.perServiceRecovery[id] === true;""",
        replace="""  if (kind === 'recovered') return settings.perServiceRecovery[id] === true; /* mutation */
  if (settings.perService[id] === false) return false;""",
        test=T_UNIT,
        expect="you cannot be told it is fixed when you were never told it broke",
        guards="a recovery notice arriving for an outage that was deliberately "
               "silenced, which reads as the alerting being broken",
    ),
    Mutation(
        name="a dev backend runs the server's scheduled jobs",
        path="backend/src/lib/scheduling.ts",
        # 2026-09-23: a dev backend left running after a test run reached the
        # Wednesday 2-4am window, started the real FALL 2026 batch from a
        # Windows path, and mailed the owner at 2:21am. Nothing downstream can
        # catch this - the alert is byte-identical to a real production
        # failure, and the only tell was an NTSTATUS exit code the Linux
        # container cannot produce.
        find="  return env.NODE_ENV === 'production';",
        replace="  return true; /* mutation: every backend is production */",
        test=T_UNIT,
        expect="ts-node-dev is the case that mailed the owner at 2am",
        guards="someone's desktop doing the server's job on the server's "
               "schedule - spawning batches, writing to Sonarr, sending mail",
    ),
    Mutation(
        name="anything that is not development counts as production",
        path="backend/src/lib/scheduling.ts",
        # The fail-safe direction. The rate limiters ask "is this development or
        # unset" so an unexpected value keeps the limiter ON; this must ask "is
        # this production" so an unexpected value keeps the jobs OFF. Copying
        # the limiter's shape here inverts which side is safe, and the suite
        # really does boot backends under other NODE_ENV values.
        find="  return env.NODE_ENV === 'production';",
        replace="  return env.NODE_ENV !== 'development'; /* mutation: limiter shape */",
        test=T_UNIT,
        expect="must not be mistaken for production",
        guards="a staging or test backend quietly acquiring the production "
               "schedule because the check was written the limiter's way round",
    ),
    Mutation(
        name="the once-a-day guard stops recognising today",
        path="backend/src/lib/scheduling.ts",
        # The durable half of "once per day", shared by the Wednesday batch and
        # the Sonarr push. Neuter it and both are back to being enforced only by
        # a timer that every restart resets - which is how a deploy landing in
        # the 02:00-04:00 window started a second night of sequential YouTube
        # downloads. Nothing downstream can see it: the batch scheduler is a
        # non-exported closure and only registers in production.
        find="  return localDateKey(then) === localDateKey(now);",
        replace="  return false; /* mutation: nothing ever ran today */",
        test=T_UNIT,
        expect="the 02:05 run must still count at the 03:05 check",
        guards="a restart inside the batch window starting a second batch, and "
               "the daily Sonarr push running once per deploy instead",
    ),
    Mutation(
        name="the date key stops zero-padding",
        path="backend/src/lib/scheduling.ts",
        # The key is compared as a STRING, so `2026-9-5` and `2026-09-05` are
        # different days to the guard while being the same day to everyone else.
        # A single-digit month or day would silently let the job run twice for
        # 8 months of the year - and the window it protects is 2am, where nobody
        # is watching.
        find="    `${String(d.getMonth() + 1).padStart(2, '0')}-` +",
        replace="    `${d.getMonth() + 1}-` + /* mutation: no padding */",
        test=T_UNIT,
        expect="a single-digit month and day must pad",
        guards="a date key that compares unequal to itself across the "
               "single-digit months, silently disabling both daily guards",
    ),
    Mutation(
        name="a title-text remote accept reads as settled again",
        path=BACKEND_ENTRY_STATUS,
        # The resolver accepts an exact title without any air date vouching for
        # it, stored pending=false. Green would recreate the hole: a wrong
        # exact-title collision (two works genuinely sharing a name) becomes
        # permanent and nothing asks anyone to look. Yellow at least, by the
        # owner's call on 2026-10-10.
        find="        return { level: 'check', code: 'unconfirmedAuto', text: 'Auto-match on exact title - no date confirmed it' };",
        replace="        return { level: 'ok', code: 'unconfirmedAuto', text: 'Auto-match on exact title - no date confirmed it' }; /* mutation */",
        test=T_UNIT,
        expect="must be a check - nothing dated it",
        guards="everything the resolver accepts on a title string alone is "
               "invisible to the one page that could catch a wrong one",
    ),
    Mutation(
        name="a corrupt sweep-status row is served as a status",
        path=BACKEND_REMOTE,
        # Same contract as every persisted AppConfig blob: corrupt means
        # "no status", never garbage handed to the page as though it ran.
        find="""    return v && typeof v === 'object' && typeof v.finishedAt === 'number'
      ? (v as SweepStatus)
      : null;""",
        replace="    return v as SweepStatus; /* mutation: no shape guard */",
        test=T_UNIT,
        expect="a non-object must read as no-status",
        guards="a hand-edited or half-written cache row renders as a nonsense "
               "status line instead of the honest 'hasn't run yet'",
    ),
    Mutation(
        name="a two-year-old miss is retried forever",
        path=BACKEND_REMOTE,
        # The retirement rung: an entry that aired >2 years ago and is still
        # unknown upstream has been unknown its whole life - without this line
        # every permanent residue entry burns a lookup a month, forever.
        find="  if (startYear < thisYear - 2) return Infinity;",
        replace="  /* mutation: never retire */",
        test=T_UNIT,
        expect="must be retired",
        guards="the sweep budget is spent re-asking about lost causes monthly, "
               "and the status line's retired count silently reads zero",
    ),
    Mutation(
        name="a stored row is re-graded forever, or never",
        path=BACKEND_IDENTITY,
        # The version stamp is what makes a matcher fix reach rows already
        # decided AND stop once it has. Dropping the comparison re-resolves
        # every row on every sweep - unbounded provider traffic that never
        # converges - and is indistinguishable from working, since the rows do
        # get re-graded.
        find="  return (row.resolverVersion ?? 0) < currentVersion;",
        replace="  return true; /* mutation: always stale */",
        test=T_UNIT,
        expect="that is what makes the pass self-terminating",
        guards="every stored row is re-resolved on every sweep, forever, "
               "spending the whole budget re-deciding settled entries",
    ),
    Mutation(
        name="candidates merge on a matching title instead of an id cross-reference",
        path=BACKEND_REMOTE,
        # The guard, not the feature: merging the same show found in both
        # providers is right, but only on skyhook's own tmdbId cross-reference.
        # Collapsing same-titled candidates would fuse Echo's three different
        # films into one entity and destroy the date evidence that picks the
        # right one.
        find="""    const xref = c.tvdbId && !c.tmdbId ? tmdbForTvdb.get(String(c.tvdbId)) : undefined;
    if (!xref) {
      out.push(c);
      return;
    }
    const j = cands.findIndex(
      (o, k) => k !== i && !absorbed.has(k) && !o.tvdbId && o.tmdbId && String(o.tmdbId) === xref
    );""",
        replace="""    const j = cands.findIndex(
      (o, k) => k !== i && !absorbed.has(k) && o.matchedTitle === c.matchedTitle
    ); /* mutation: merge on title text */""",
        test=T_UNIT,
        expect="different works and must all survive",
        guards="two different works that share a title are fused into one "
               "candidate, taking the wrong id and the wrong date with it",
    ),
    Mutation(
        name="an unheld film falls back to title-matching TV series",
        path=BACKEND_MATCH,
        # classifyMatch is the one definition the admin panel's per-season row
        # and the sweep's all-seasons tally both count. Letting a film fall
        # through to the series list is the "The Last Blossom -> House"
        # category error, measured at 26 wrong matches against 1 right one.
        find="""  if (entry.tmdbKind === 'movie' && entry.tmdbId) {
    return heldFilmTmdbIds.has(String(entry.tmdbId)) ? 'id' : 'notHeld';
  }""",
        replace="  /* mutation: films fall through to the series list */",
        test=T_UNIT,
        expect="that is the House category error",
        guards="a film we don't hold is counted as a title match against an "
               "unrelated TV series, in both scopes of the admin panel",
    ),
    Mutation(
        name="provider popularity decides which candidate is offered",
        path=BACKEND_REMOTE,
        # The last rung of pickCandidate. Without date ordering here, TMDB's
        # popularity ranking picks the suggestion a human reviews - which is
        # how Echo was offered its 2023 namesake 1,012 days from the premiere
        # while the 2026 film 46 days away sat third in the list.
        find="    const dated = exacts.filter((c) => delta(c) != null).sort(byDelta);\n    return dated[0] ?? exacts[0];",
        replace="    return exacts[0]; /* mutation: provider order decides */",
        test=T_UNIT,
        expect="days from the premiere must be offered",
        guards="the review queue suggests whichever same-titled work is most "
               "popular rather than the one that could actually be it",
    ),
    Mutation(
        name="the manual drain obeys retry cooldowns like a scheduled run",
        path=BACKEND_REMOTE,
        # planSweep's one override: a human pressing Run sweep now is not the
        # daily budget. Without it the button is a no-op on exactly the state
        # it exists for - a backlog whose rows were all asked about recently.
        find="    cooldown++;\n    return !!opts?.ignoreCooldown;",
        replace="    cooldown++;\n    return false; /* mutation: drain obeys cooldown */",
        test=T_UNIT,
        expect="an admin pressing the button is not the daily budget",
        guards="the drain button silently skips every cooling entry, which after "
               "one sweep is the whole queue",
    ),
    Mutation(
        name="a retry cooldown never expires",
        path=BACKEND_REMOTE,
        # retryStateFor drives the per-row captions and the stats tiles on
        # /admin/matching. A cooldown that sticks reads as "the sweep will
        # never come back for this" on every miss, forever.
        find="""  return now < nextRetryAt
    ? { state: 'cooldown', lastLookupAt, nextRetryAt }
    : { state: 'eligible', lastLookupAt, nextRetryAt: null };""",
        replace="  return { state: 'cooldown', lastLookupAt, nextRetryAt }; /* mutation: cooldown never expires */",
        test=T_UNIT,
        expect="cooldown must expire, not stick",
        guards="the admin page tells the admin every miss is waiting on a "
               "retry that (per the page) never arrives",
    ),
    Mutation(
        name="Enter in the library search marks the show watched",
        path="frontend/src/pages/Randomize.svelte",
        # handleModalKey is a WINDOW listener, so the pane's Enter = "mark
        # watched" fires wherever the keystroke came from - including a text
        # box the viewer is typing a search into. The player already guards
        # against this; pick mode reached the same trap from another direction,
        # and it was found by using the feature, not by any test. Enter on any
        # focused text box is ALSO refused further down, so both guards come
        # off together; either alone changes nothing a viewer can see.
        find="  if (pickOpen) {",
        replace="  if (false) { /* mutation: modal keys ignore pick mode */",
        also=[("target?.closest?.('button, a, input, select, textarea, [role=\"button\"]')",
               "target?.closest?.('button, a, select, textarea, [role=\"button\"]') /* mutation */")],
        flows=("viewer picks the right show",),
        test=T_UI,
        expect="marked the show being corrected as watched",
        guards="typing a query and pressing Enter marks the very show being "
               "corrected as watched",
    ),
    Mutation(
        name="title text counts as date evidence",
        path=BACKEND_IDENTITY,
        # The rung list decides which resolver ids are settled enough to hide
        # the viewer's correction picker. Widening it to any accepted rung
        # would hide the control on exact-title and release-year accepts -
        # the Echo class, and the coincidental-sibling class - which are
        # precisely the rows a human should be able to correct.
        find="const DATE_RUNGS = ['remote: air date', 'remote: premiere date', 'remote: tvdb season premiere'];",
        replace="const DATE_RUNGS = ['remote: '];",
        test=T_UNIT,
        expect="isDateVerified",
        guards="a match accepted on title text alone is presented as settled, "
               "so no viewer is offered the chance to correct it",
    ),
    Mutation(
        name="a viewer can clear an admin's decision",
        path=BACKEND_JF,
        # The undo half of the same rule. Split from the pick row because
        # the two guards are separate code that can regress separately -
        # and because one shared anchor silently audited only this one.
        find="""  if (!viewerMayReplace(existing)) {
    return res.status(409).json({
      error: 'An admin has already settled this entry',
      code: 'ALREADY_SETTLED',
    });
  }
  // Nothing stored is not an error""",
        replace="  // Nothing stored is not an error",
        test=T_JELLYFIN,
        expect="a viewer cleared an admin's rejection",
        guards="any signed-up user can wipe an admin's Reject from the Watch "
               "pane, putting the wrong Watch button back for everyone",
    ),
    Mutation(
        name="a viewer pick can overwrite an admin's decision",
        path=BACKEND_JF,
        # The only identity endpoint any logged-in user can reach. Nothing else
        # guards confirmed/rejected rows - setIdentityOverride upserts
        # unconditionally, and before this endpoint existed only admin-gating
        # stood between a viewer and a deliberate Reject.
        # ANCHORED PAST THE GUARD on purpose: /identity/unpick carries a
        # byte-identical block, and the bare line matched THAT one - so this
        # row spent a run proving the unpick guard while its name claimed
        # pick, leaving pick unaudited. The audit found it; nothing else
        # could have.
        find="""  if (!viewerMayReplace(existing)) {
    return res.status(409).json({
      error: 'An admin has already settled this entry',
      code: 'ALREADY_SETTLED',
    });
  }
  try {""",
        replace="  try {",
        test=T_JELLYFIN,
        expect="a viewer overwrote an admin-confirmed row",
        guards="any signed-up user can silently undo an admin's Confirm or "
               "Reject from the show pane",
    ),
    Mutation(
        name="the picker offers library items that cannot be pinned",
        path=BACKEND_LIBPICK,
        # A pick is stored as an identity override and resolved by id, so a
        # library item carrying neither id cannot be pinned at all. Offering it
        # is a menu entry that silently changes nothing when clicked.
        find="    if (!s.tvdbId && !s.tmdbId) continue;",
        replace="    /* mutation: offer id-less items too */",
        test=T_UNIT,
        expect="must never be offered",
        guards="the viewer picker lists shows whose selection cannot take "
               "effect, so the correction appears to work and does nothing",
    ),
    Mutation(
        name="an unverifiable suggestion gives no reason on screen",
        path=BACKEND_ENTRY_STATUS,
        # The reviewer is asked to judge a match with the evidence that decided
        # it. Dropping the reason restores the bare word "unverified", which is
        # what the page said while 81 rows were ALSO being told, wrongly, that
        # they matched on an exact title.
        #
        # This guards the branch the harness can reach: an unheld pending row.
        # The sibling wording on HELD rows (the Bananya case) renders only for
        # a row whose id the library carries, which this test cannot seed -
        # stated so the gap isn't mistaken for coverage.
        find="    return { level: 'check', code: 'guess', text: `Auto-search guess, ${unverifiedBecause(f)}` };",
        replace="    return { level: 'check', code: 'guess', text: 'Auto-search guess, unverified' }; /* mutation */",
        flows=("remote accept visible",),
        test=T_UI,
        expect="gives no reason at all",
        guards="the page states a reason the match never used, which is the one "
               "thing its state column promises never to do",
    ),
    Mutation(
        name="the stats block silently disappears",
        path=ADMIN_MATCHING,
        # The tiles are the page's answer to "how much of this season is
        # actually handled" - a markup regression that drops them leaves the
        # page functional-looking and the question unanswerable.
        find='<div class="overflow-x-auto -my-1" data-matching-stats>',
        replace='<div class="hidden" data-matching-stats-mutated>',
        flows=("remote accept visible",),
        test=T_UI,
        expect="no stats block",
        guards="the season-health and auto-search-queue tiles can vanish "
               "without any test noticing",
    ),
    Mutation(
        name="the sweep trigger endpoint loses its admin gate",
        path=BACKEND_JF,
        # The manual sweep starts real provider traffic (skyhook + TMDB via
        # Jellyfin) - ungated, any logged-in user can drain someone else's
        # budget. NOTE: the mutant run really does 202 a sweep on the dev
        # backend; the revert's restart kills it within seconds, and the dev
        # DB's eligible queue is near-empty, so the leaked traffic is a few
        # calls at most.
        find="router.post('/identity/sweep', jellyfinLimiter, requireAuth, requireAdmin, async (_req, res) => {",
        replace="router.post('/identity/sweep', jellyfinLimiter, requireAuth, async (_req, res) => { /* mutation */",
        test=T_JELLYFIN,
        expect="identity/sweep: expected 403 ADMIN_REQUIRED",
        guards="any signed-up user can trigger unbounded drain sweeps against "
               "the shared providers",
    ),
    Mutation(
        name="the Run-sweep button silently does nothing",
        path=ADMIN_MATCHING,
        # The page's version of the fire-and-forget hide toggle: a click that
        # changes nothing on screen is indistinguishable from a working one.
        find="on:click={runSweep}",
        replace="on:click={() => {}}",
        flows=("remote accept visible",),
        test=T_UI,
        expect="did not enter its running state",
        guards="the admin's only manual sweep control can break without any "
               "test noticing - a dead button still looks clickable",
    ),
    Mutation(
        name="the release-year rung accepts TV candidates again",
        path=BACKEND_REMOTE,
        # The year rung exists because a film has no episodes to date. For a
        # series the year is nearly free - TMDB's Year-filtered search returns
        # same-year works - so ungating it writes a coincidental TV sibling
        # into the identity table as accepted fact, no human in the loop.
        find="  if (input.kind === 'movie' && input.yearDelta != null && input.yearDelta <= 1) {",
        replace="  if (input.yearDelta != null && input.yearDelta <= 1) { /* mutation */",
        test=T_UNIT,
        expect="year rung is for films only",
        guards="a same-year TV franchise sibling we don't hold becomes a stored "
               "id that is never re-examined - the air-date gate's failure "
               "class, minus the air date",
    ),
    Mutation(
        name="an exact title blind-accepts against a refuting premiere date",
        path=BACKEND_REMOTE,
        # The Echo bug restored: rung A2 used to be the whole of rung A - an
        # exact title accepted unconditionally, so TMDB's "Echo" (2023) was
        # written as fact for an anime premiering 2026-07-19, with the day that
        # refuted it (1,012d) sitting unread in the same search response.
        find="  if (input.exact && p == null) return { verdict: 'accept', rung: 'exact title' };",
        replace="  if (input.exact) return { verdict: 'accept', rung: 'exact title' }; /* mutation */",
        test=T_UNIT,
        expect="must not blind-accept",
        guards="a same-titled work years from the entry's premiere is stored as "
               "an accepted match - the Echo class",
    ),
    Mutation(
        name="a dated localized-title match stays queued forever",
        path=BACKEND_REMOTE,
        # Rung D0 is what resolves the queue rows title text never could: TMDB
        # holds the work under its localized English title, 0 days from the
        # AniList premiere. Neutering it re-strands all 14 measured cases.
        # `p <= -1` and not `if (false)`: p is an absolute delta so it can never
        # fire, but the branch stays reachable - TS drops null-narrowing inside
        # unreachable code and `if (false)` turns the mutation into a compile
        # error, which the audit would report as CRASHED rather than a catch.
        find="    if (p <= AIR_DATE_TOLERANCE_MS) return { verdict: 'accept', rung: `premiere date ${days(p)}d` };",
        replace="    if (p <= -1) return { verdict: 'accept', rung: `premiere date ${days(p)}d` }; /* mutation */",
        test=T_UNIT,
        expect="localized titles",
        guards="a work TMDB files under its English title can never leave the "
               "review queue, however perfectly its premiere date matches",
    ),
    Mutation(
        name="the pick takes TMDB's first exact title again",
        path=BACKEND_REMOTE,
        # The other half of the Echo bug: with two same-titled candidates the
        # winner was whichever TMDB ranked first (popularity), not the one the
        # premiere date vouches for - DIVE IN! shipped its 167d sibling while
        # the 16d one sat second in the list.
        find="  const datedExact = all.filter((c) => c.exact && within(c)).sort(byDelta);",
        replace="  const datedExact = all.filter((c) => c.exact); /* mutation */",
        test=T_UNIT,
        expect="the one the premiere date vouches for must win",
        guards="a title collision is decided by TMDB popularity instead of the "
               "entry's own premiere date",
    ),
    Mutation(
        name="baseTitles strips the subtitle before the season marker again",
        path=BACKEND_REMOTE,
        # The old ordering collapsed "Mission: Yozakura Family Season 2 Part 2"
        # straight to "Mission" - which TMDB answered with Mission: Impossible -
        # while the form that resolves on TVDB was never generated at all.
        find="""  let m = t;
  while (SEASON_MARKER.test(m)) m = m.replace(SEASON_MARKER, '');""",
        replace="""  let m = t.replace(SUBTITLE_SEPARATOR, '').trim(); /* mutation */
  while (SEASON_MARKER.test(m)) m = m.replace(SEASON_MARKER, '');""",
        test=T_UNIT,
        expect="markers are stripped BEFORE the subtitle",
        guards="a sequel with a subtitle searches as its bare franchise word and "
               "matches whatever is popular under it",
    ),
    Mutation(
        name="a mid-word colon or dash counts as a subtitle separator again",
        path=BACKEND_REMOTE,
        # Greedy separators are how "Re:Zero" became "Re" (-> RE: European
        # Stories), "Ouji-sama" split mid-word, and "5-Oku-nen" collapsed to
        # "5" (-> Babylon 5).
        find=r"const SUBTITLE_SEPARATOR = /(:\s|\s+[-\u2013\u2014]).*$/;",
        replace=r"const SUBTITLE_SEPARATOR = /\s*[:\-\u2013\u2014]\s*.*$/; /* mutation */",
        test=T_UNIT,
        expect="a separator must look like a separator",
        guards="search terms collapse to fragments like 'Re' and '5', which "
               "match unrelated popular works",
    ),
    Mutation(
        name="a collapsed base title relates to everything again",
        path="backend/src/lib/skyhookIdentity.ts",
        # Short search terms still reach here ("Q" and "mono" are full titles,
        # "Mission" a legitimate variant) - without the length floor a short
        # prefix relates to every similarly-titled work; the measurement that
        # shaped this watched a collapsed "Re" relate to "Re:Born".
        find="    if (shorter.length < MIN_RELATION_CHARS) continue;",
        replace="    if (false) continue; /* mutation */",
        test=T_UNIT,
        expect="never relate",
        guards="every skyhook search result sharing two letters with a "
               "collapsed base becomes date-checkable",
    ),
    Mutation(
        name="any weekly episode verifies a TVDB season again",
        path="backend/src/lib/skyhookIdentity.ts",
        # An AniList entry's start date is a season START, and a weekly series
        # has SOME episode within days of any date - the first pass of the
        # measurement 'verified' Natsume S7 against a Lego Friends mid-run
        # episode exactly this way.
        find="    if (e.seasonNumber <= 0 || e.episodeNumber !== 1 || !e.airDate) continue;",
        replace="    if (e.seasonNumber <= 0 || !e.airDate) continue; /* mutation */",
        test=T_UNIT,
        expect="must not verify",
        guards="any currently-airing series on TVDB date-verifies against any "
               "seasonal entry - the Lego Friends confound",
    ),
    Mutation(
        name="a held rejection ignores TVDB's undated future season",
        path=BACKEND_REMOTE,
        # The sequel-reject bug: held episodes are stale by construction for a
        # season nobody has grabbed, so Frieren S3 was rejected against its own
        # parent at 553d. While TVDB lists an undated future season, the honest
        # verdict is review, not reject.
        find="""    return input.tvdbHasUndatedFutureSeason
      ? { verdict: 'queue', rung: null }
      : { verdict: 'reject', rung: null };""",
        replace="    return { verdict: 'reject', rung: null }; /* mutation */",
        test=T_UNIT,
        expect="premature",
        guards="every unaired new season of a held show writes 'not this "
               "series' about its own parent - the Frieren S3 class",
    ),
    Mutation(
        name="identity writes tell no one - the availability cache goes stale",
        path=BACKEND_IDENTITY,
        # Every identity writer (admin PUT and the sweep's three call sites)
        # invalidates the cached availability through this one notify. Gutting
        # it recreates the persist gap: the correction looks applied (fresh
        # reads bypass the cache) but the on-disk blob keeps the old verdict,
        # and the next restart restores it.
        find="  notifyIdentityChanged(input.anilistId);",
        replace="  /* mutation: identity writes tell no one */",
        test=T_JELLYFIN,
        expect="stale availability verdict survives a restart",
        guards="an admin correction silently reverts on the next deploy or dev "
               "reload, for up to the entry's remaining TTL",
    ),
    Mutation(
        name="identity invalidation never reaches the persisted blob",
        path=BACKEND_JF,
        # The in-memory delete alone looked correct in every live check - the
        # persist call is what makes the correction survive a restart, and it
        # is the half that was originally missing.
        find="""  availabilityCache.delete(id);
  persistMapSoon(AVAILABILITY_KEY, availabilitySnapshot);
});""",
        replace="""  availabilityCache.delete(id);
  /* mutation: deletion never reaches the persisted blob */
});""",
        test=T_JELLYFIN,
        expect="stale availability verdict survives a restart",
        guards="boot restore resurrects the pre-correction verdict from disk - "
               "the exact failure the identity cache-bust exists to prevent",
    ),
    Mutation(
        name="Confirm wipes provenance again",
        path=BACKEND_IDENTITY,
        # The PUT handler merges onto the stored row so that confirming a
        # resolver suggestion keeps its source/note/candidates. Nulling the note
        # on every write is exactly what the handler used to do - one click of
        # Confirm erased which rung of the ladder accepted the id and relabelled
        # it a human decision.
        find="    note: patch.note !== undefined ? patch.note : existing.note,",
        replace="    note: patch.note ?? null, /* mutation */",
        test=T_UNIT,
        expect="Confirm must not wipe provenance",
        guards="the review page destroys its own evidence - every confirmed row "
               "reads as a hand-typed correction with no explanation",
    ),
    Mutation(
        name="identity overrides are ignored",
        path=BACKEND_IDENTITY,
        # Same line as "a recorded miss shadows the community map", mutated the
        # other way: that row makes the override win too often, this one stops
        # it winning at all.
        find="  if (override && !isBookkeeping) {",
        replace="  if (override && !isBookkeeping && Number.isNaN(1)) { /* mutation: ignored */",
        test=T_JELLYFIN,
        expect="a correction saved on",
        guards="the admin page appears to save a correction that never takes "
               "effect, which is worse than not offering one",
    ),
    Mutation(
        name="subtitles 'Off' stops sending subtitleStreamIndex=-1",
        path=BACKEND_JF,
        find="      ...(Number.isInteger(subtitleIndex) && subtitleIndex >= -1",
        replace="      ...(Number.isInteger(subtitleIndex) && subtitleIndex >= 0",
        test=player(8),
        expect="they are not being burned in",
        guards="Jellyfin picks a default track and burns it in, so subtitles stay "
               "on screen for a viewer who just turned them off",
    ),
    Mutation(
        name="a stream restart drops the requested quality",
        path=PLAYER,
        find="""        fresh: true,
        quality,
        subtitleIndex: activeSubIndex,""",
        replace="""        fresh: true,
        subtitleIndex: activeSubIndex,""",
        test=player(9),
        expect="the restart did not carry the new quality",
        guards="the quality menu selects a tier and changes nothing",
    ),
    Mutation(
        name="the abandoned session is never stopped on a restart",
        path=PLAYER,
        find="      if (abandoned && abandoned !== playSessionId) stopSession(abandoned);",
        replace="      /* mutation: orphan the old session */",
        test=player(9),
        expect="the abandoned session was never stopped",
        guards="every track or quality change leaves an ffmpeg writing a ~1 GB "
               "episode to the transcode cache for nobody",
    ),
    Mutation(
        name="an interrupted play() counts as autoplay-blocked",
        path=PLAYER,
        find="    if ((err as DOMException | undefined)?.name !== 'NotAllowedError') return;",
        replace="    if (false) return;",
        test=player(9),
        expect="big play button flashed",
        guards="a big play button flashes over a video that is already restarting",
    ),
    Mutation(
        name="the seek bar is not pinned during a rebuild",
        path=PLAYER,
        find="      player.addClass?.('sc-rebuilding');",
        replace="      /* mutation: no freeze */",
        test=player(9),
        expect="seek bar collapsed",
        guards="the played section collapses to zero mid-switch, so a viewer 10 "
               "minutes in appears to have lost their place",
    ),
    Mutation(
        name="the 429 backoff drops back inside AniList's lockout",
        path="backend/src/lib/anilistRateLimit.ts",
        find="    waitMs = DEFAULT_LOCKOUT_MS;",
        replace="    waitMs = 15_000 * attempt; /* mutation */",
        test=T_UNIT,
        expect="documented one-minute lockout",
        guards="every retry lands inside AniList's 60s timeout, so all attempts "
               "are spent failing and a cold season load hangs for minutes and "
               "then errors anyway - the exact bug this replaced",
        settle=0.0,  # a pure helper; no dev server involved
    ),
    Mutation(
        name="the JWT `id` guard is removed",
        path="backend/src/middleware/auth.ts",
        find="""  if (typeof payload?.id !== 'number') {
    return { ok: false, error: 'Invalid token', code: 'INVALID_TOKEN' };
  }

""",
        replace="",
        test=T_NEGATIVE,
        # Was "request hung". Since lib/asyncErrors the Prisma rejection this
        # causes is answered (a 500), so the test fails on the status instead -
        # an expect still waiting for the hang would read the row as SURVIVED.
        expect="expected 401 for a token with no id claim",
        guards="a signed token with no id is a 500 (before asyncErrors: a hang) instead of 401",
    ),
    Mutation(
        name="an `unknown` availability verdict is treated as a definite 'no'",
        # The guard moved when availability was batched. It is now in the store,
        # which drops `unknown` before any page sees it - so the old row, which
        # broke the filter in Randomize, mutated a site that can no longer
        # receive an `unknown` and survived while proving nothing. Break it
        # where the data actually arrives.
        path="frontend/src/stores/jellyfin.ts",
        find="""        if (!info?.unknown) {
          _availabilityCache.set(mediaId, info);
          out.set(mediaId, info);
        }""",
        replace="""        _availabilityCache.set(mediaId, info); /* mutation */
        out.set(mediaId, info);""",
        # The single-show path keeps its own copy of the rule, and it feeds the
        # same client cache - leaving it intact lets a pop-up refill the cache
        # with a definite answer and mask the mutation.
        also=[("      if (!data.unknown) _availabilityCache.set(mediaId, data);",
               "      _availabilityCache.set(mediaId, data); /* mutation */")],
        # And the page checks again on the way in. That second guard is real
        # defence in depth, not redundancy to be deleted - but it does mean the
        # store guard alone is unreachable: an `unknown` that gets past the
        # store is filtered here instead, so the wheel behaves correctly and the
        # mutation survives having changed nothing. Both layers have to go for
        # the invariant to be exercised at all.
        extra=[("frontend/src/pages/Randomize.svelte",
                "          if (!info.unknown) recordAvailability(mediaId, info.available);",
                "          recordAvailability(mediaId, info.available); /* mutation */")],
        flows=("unknown never hides",),
        test=T_UI,
        # The failure text, not the pass text - 'unknown verdicts' appears only
        # in the PASS line, so matching it reported a real catch as a hole.
        expect="is enabled while every lookup returned unknown",
        guards="one slow moment from Jellyfin empties the whole wheel, because "
               "'couldn't ask' gets recorded as 'not in the library'",
    ),
    Mutation(
        name="share-as-image can no longer resolve toJpeg",
        path="frontend/src/lib/shareImage.ts",
        find="    const toJpeg = (mod.toJpeg ?? mod.default?.toJpeg) as (",
        replace="    const toJpeg = (mod.nope ?? mod.default?.nope) as (  /* mutation */",
        flows=("share as image",),
        test=T_UI,
        expect="Share produced nothing",
        guards="Share silently does nothing - the failure is swallowed by its own "
               "try/catch, the same shape that downgraded every ASS release to WebVTT",
    ),
    Mutation(
        name="the Compare user search stops querying the backend",
        path="frontend/src/pages/Compare.svelte",
        find="          bind:filterText={otherInput}",
        replace="          bind:searchText={otherInput}",
        flows=("compare 2 users",),
        test=T_UI,
        # Was `never offered by the picker`, the flow's general "it worked out"
        # assertion - which a full audit watched this mutation SURVIVE, because
        # `cleanup_users` leaves the seeded user inside the unfiltered
        # `/api/users` slice and the picker finds it without ever searching.
        # The request-level assertion cannot be satisfied by a small database.
        expect="never queried /api/users with what was typed",
        guards="the second-user picker is capped at whatever /api/users returns "
               "unfiltered, so most users cannot be compared with at all",
    ),
    Mutation(
        name="the 8-bit ceiling is dropped from the DeviceProfile",
        path="backend/src/lib/jellyfinApi.ts",
        find="            Property: ProfileConditionValue.VideoBitDepth,",
        replace="            Property: ProfileConditionValue.VideoLevel, /* mutation */",
        test=T_UNIT,
        expect="8-bit ceiling stays",
        guards="Hi10P anime releases play as a black picture in Chrome",
        settle=0.0,
    ),
    Mutation(
        name="the device id stops matching ActiveEncodings",
        path="backend/src/lib/jellyfinApi.ts",
        find="export const DEVICE_ID = 'saltychart';",
        replace="export const DEVICE_ID = 'saltychart-x'; /* mutation */",
        test=T_UNIT,
        expect="device id ActiveEncodings",
        guards="closing the player stops telling Jellyfin to kill the transcode, "
               "silently, because the stop matches nothing",
        settle=0.0,
    ),
    Mutation(
        name="Auto loses its floor for the source's width",
        path="backend/src/lib/jellyfinApi.ts",
        find="  if (width >= 1920) return QUALITY_TIERS['1080p']!.bitrate;",
        replace="  if (width >= 0) return 0; /* mutation */",
        test=T_UNIT,
        expect="auto keeps a starved HEVC source",
        guards="a low-bitrate HEVC file (PSYREN S01E01) is re-encoded with no room "
               "for Jellyfin's own compensation and plays blocky",
        settle=0.0,
    ),
    Mutation(
        name="Auto loses its audio headroom",
        path="backend/src/lib/jellyfinApi.ts",
        find="export const AUDIO_HEADROOM = 256_000;",
        replace="export const AUDIO_HEADROOM = 0; /* mutation */",
        test=T_UNIT,
        expect="auto never budgets video below the source",
        guards="Jellyfin's audio share pushes the video budget under a high-bitrate "
               "source, and ResolutionNormalizer downscales it",
        settle=0.0,
    ),
    Mutation(
        name="a subtitle choice without mediaSourceId is passed on again",
        path=BACKEND_JF,
        find="  const subtitleStated = req.query.subtitleIndex !== undefined;",
        replace="  const subtitleStated = req.query.subtitleIndex === '__never__'; /* mutation */",
        test=T_JELLYFIN,
        expect="subtitleIndex without mediaSourceId answered",
        guards="Jellyfin silently drops the track choice and burns in the default "
               "track, which reads exactly like a broken subtitles-Off",
    ),
    Mutation(
        name="Auto sends the source's own bitrate as its ceiling again",
        path=BACKEND_JF,
        find="      autoTier({",
        replace="      ({ width: dims?.width || 1920, bitrate: dims?.bitrate || 8_000_000 }) ?? "
                "/* mutation */ autoTier({",
        test=T_JELLYFIN,
        expect="below the source's",
        guards="PSYREN S01E01 played at 960x540 and 376 kb/s: Jellyfin's audio share "
               "takes the budget under the source and it downscales",
    ),
    Mutation(
        name="requests can hang forever again (abort timeout removed)",
        path="frontend/src/lib/remote.ts",
        find="      const res = await fetch(path, { ...init, signal: AbortSignal.timeout(timeoutMs) });",
        replace="      const res = await fetch(path, { ...init }); /* mutation */",
        flows=("hung backend reported",),
        test=T_UI,
        expect="hung availability request left the page waiting",
        guards="a hung backend hangs the page indefinitely - no error, no timeout, "
               "nothing to catch, which is the failure mode with no upper bound",
    ),
    Mutation(
        name="a failed hide write no longer reverts",
        path="frontend/src/pages/Randomize.svelte",
        # Break the state revert only, leaving the message. Removing the whole
        # `revertHidden` call also removes the warning, so the test died waiting
        # for that instead of reaching the assertion about UI/server agreement -
        # red, but for the wrong reason, which proves nothing about the guard.
        find="    watchList = watchList.map((e) => (undo.has(e.mediaId) ? { ...e, hidden: back } : e));",
        replace="    /* mutation: no revert */",
        flows=("failed hide write reverts",),
        test=T_UI,
        expect="UI and server have diverged",
        guards="the screen shows shows as hidden while the server disagrees, so a "
               "reload silently undoes what the user just did - data loss, not "
               "just a missing message",
    ),
    Mutation(
        name="a failed single-show hide stops reverting",
        path="frontend/src/pages/Randomize.svelte",
        # The per-row eye toggle had its own fire-and-forget fetch for months
        # after the bulk paths gained the rollback - one shared revert helper
        # is not one shared guarantee, so this path gets its own row. The
        # mutant is type-valid on purpose (see row: half-filled identities -
        # a mutant that fails to compile audits the compiler).
        find="""    const failed = await writeHidden([item.id], targetHidden);
    if (failed.length) revertHidden(failed, !targetHidden, 1);""",
        replace="    void writeHidden([item.id], targetHidden); /* mutation: no single revert */",
        flows=("failed hide write reverts",),
        test=T_UI,
        expect="the eye toggle is the one hide path",
        guards="hiding one show from the list or pane looks applied, the server "
               "never saved it, and the next reload silently undoes it",
    ),
    Mutation(
        name="a failed library lookup goes back to being silent",
        path="frontend/src/stores/jellyfin.ts",
        find="  libraryStatus.set(failedChunks ? 'unreachable' : 'ok');",
        replace="  libraryStatus.set('ok'); /* mutation */",
        flows=("library unreachable visible",),
        test=T_UI,
        expect="the page said nothing",
        guards="a failed availability lookup renders exactly like a healthy library "
               "with nothing missing - the state a real outage was reported in, "
               "which cost four wrong theories and was never explained",
    ),
    Mutation(
        name="unaired shows are answered from the calendar again, never asked",
        path="frontend/src/stores/jellyfin.ts",
        # That hid DARK MACHINE from both hide buttons and would have hidden
        # Chitose 2nd Cour, whose episode was on disk before its premiere.
        find="  for (const e of entries) {\n    const cached = _availabilityCache.get(e.mediaId);",
        replace="  for (const e of entries) {\n    if (e.airing?.status === 'NOT_YET_RELEASED') { out.set(e.mediaId, { available: false, notAired: true }); continue; } /* mutation */\n    const cached = _availabilityCache.get(e.mediaId);",
        flows=("unaired season asked",),
        test=T_UI,
        expect="were never asked about",
        guards="a show whose file landed before the premiere is hidden as not in the library",
    ),
    Mutation(
        name="Escape stops closing the trailer modal",
        path=SHOW_POPUP,
        find="    if (show && !covered && e.key === 'Escape' && !document.fullscreenElement) close();",
        replace="    /* mutation: escape disabled */",
        flows=("trailer modal esc",),
        test=T_UI,
        expect="Escape did not close the trailer modal",
        guards="the only remaining exit is the backdrop, which is a thin strip on a "
               "phone - and the test that was meant to catch this used to fall back "
               "to a backdrop click and assert on that instead",
    ),
    Mutation(
        name="the trailer modal loses its close button",
        path=SHOW_POPUP,
        find='          aria-label="Close trailer"',
        replace='          aria-label="Close trailer mutated"',
        flows=("trailer modal esc",),
        test=T_UI,
        expect="trailer modal has no visible close button",
        guards="viewers who don't know Escape have to guess that the dark area "
               "around the video is clickable",
    ),
    Mutation(
        name="My List saves every edit at once again",
        path="frontend/src/pages/Home.svelte",
        # Each save is the whole season, so an edit-per-PUT sends a burst for a
        # held arrow key or a quick double drag. The queue's own rules are unit
        # tests (frontend/tests/saveQueue.test.ts); this pins Home using it.
        find="    listSaves.queue({ season, year, list: watchList });",
        replace="    void saveList({ season, year, list: watchList }); /* mutation: no queue */",
        flows=("popup leaves my list usable",),
        test=T_UI,
        expect="two quick reorders sent exactly 1 PUT",
        guards="production allows 120 requests/min per IP, shared by the group on "
               "one connection; a held arrow key outruns it",
    ),
    Mutation(
        name="My List's Try again does nothing",
        path="frontend/src/pages/Home.svelte",
        find="      <button class=\"btn btn-sm\" on:click={queueListSave}>Try again</button>",
        replace="      <button class=\"btn btn-sm\" on:click={() => {}}>Try again</button>",
        flows=("list load failure visible",),
        test=T_UI,
        expect="Try again did not clear the save error",
        guards="after a failed save the only way to keep the change is another edit",
    ),
    Mutation(
        name="the pop-up's Add drops the typed name",
        path="frontend/src/pages/Home.svelte",
        find="    sidebarRef.addShow(openShow, at, popupRef?.typedName());",
        replace="    sidebarRef.addShow(openShow, at);",
        flows=("popup add and name",),
        test=T_UI,
        expect="the Add did not carry the typed name",
        guards="naming while the trailer plays is half of why the pop-up exists; a "
               "dropped name still adds the show, so nothing else looks wrong",
    ),
    Mutation(
        name="the placed show is not kept in view in a long My List",
        path="frontend/src/components/WatchListSidebar.svelte",
        find="    if (r.top < L.top + 8 || r.bottom > L.bottom - 8) listEl.scrollTop += r.top - L.top - L.height / 2;",
        replace="    /* mutation: no keep-in-view */",
        flows=("popup long list",),
        test=T_UI,
        expect="after Add at the bottom of a long My List, the placed show is out of view",
        guards="a real season list scrolls; Add and the arrows would move the show out of sight",
    ),
    Mutation(
        name="the pop-up's dim stops at My List's edge again",
        path=SHOW_POPUP,
        find="    <div class=\"fixed inset-0 bg-black/70\" on:click={close}></div>",
        replace="    <div class=\"absolute inset-0 bg-black/70\" on:click={close}></div>",
        flows=("popup live name",),
        test=T_UI,
        expect="with the pop-up open, the header above My List is not dimmed",
        guards="a bright full-height column cuts through the header beside My List",
    ),
    Mutation(
        name="typing in the pop-up's name box no longer renames as you type",
        path=SHOW_POPUP,
        find="            on:input={() => { if (inList) rename(); }}",
        replace="            on:blur={() => { if (inList) rename(); }}",
        flows=("popup live name",),
        test=T_UI,
        expect="typing in the name box did not rename the show in My List as you type",
        guards="the owner asked for My List to follow the name box keystroke by keystroke",
    ),
    Mutation(
        name="the pop-up's title turns into the typed name",
        path=SHOW_POPUP,
        find="            {title}{#if inList && rank != null}",
        replace="            {customName || title}{#if inList && rank != null}",
        flows=("popup live name",),
        test=T_UI,
        expect="the pop-up's title changed to the typed name",
        guards="naming a show hides its real title, which is what you are naming",
    ),
    Mutation(
        name="click-to-add cannot put a show last",
        path="frontend/src/components/WatchListSidebar.svelte",
        find="  $: showLast = clickToAdd || placingInList;",
        replace="  $: showLast = placingInList;",
        flows=("popup live name",),
        test=T_UI,
        expect="click-to-add offers no place to put the show last",
        guards="a click on a row means in front of it, so the bottom is otherwise unreachable",
    ),
    Mutation(
        name="My List starts below the header",
        path="frontend/src/components/WatchListSidebar.svelte",
        find="    top-0 sm:top-[4.25rem] \\",
        replace="    top-0 sm:top-24 \\",
        flows=("popup live name",),
        test=T_UI,
        expect="My List does not start where the header ends",
        guards="a 28px gap between the header and My List, which the owner asked about",
    ),
    Mutation(
        name="My List settings off the countdown row",
        path="frontend/src/pages/Home.svelte",
        find=' text-sm" data-list-settings>',
        replace=' text-sm">',
        flows=("popup live name",),
        test=T_UI,
        expect="Add new shows to is not on the countdown row",
        guards="the list's settings crowding My List's header again",
    ),
    Mutation(
        name="Expand ranking short of My List's right edge",
        path="frontend/src/components/WatchListSidebar.svelte",
        find='  <div class="flex items-center justify-between gap-2">',
        replace='  <div class="flex items-center justify-between gap-2 mr-12">',
        flows=("popup live name",),
        test=T_UI,
        expect="Expand ranking stops short of My List's right edge",
        guards="Expand ranking ending short of the edge, beside the share and help icons",
    ),
    Mutation(
        name="grid back on a fixed reserve, a gap beside My List",
        path="frontend/src/pages/Home.svelte",
        find="    {$authToken ? '' : 'sm:max-w-[calc(100vw-32rem)] 2cols:sm:max-w-[calc(100vw-40rem)] sm:mx-auto'}\"",
        replace="    sm:max-w-[calc(100vw-32rem)] 2cols:sm:max-w-[calc(100vw-40rem)] sm:mx-auto\"",
        flows=("popup live name",),
        test=T_UI,
        expect="the grid is not centred and 1rem from My List",
        guards="the grid sized from a fixed reserve instead of My List's width, leaving a gap beside the list",
    ),
    Mutation(
        name="clearing a name re-seeds the old one",
        path="frontend/src/components/WatchListSidebar.svelte",
        find="  $: seedNames(list);",
        replace="  $: { customNames; seedNames(list); }",
        flows=("popup live name",),
        test=T_UI,
        expect="selecting the name and deleting it left My List showing",
        guards="an emptied name box leaving the old name in My List, and the next save writing it back",
    ),
    Mutation(
        name="pop-up poster not a third of its column",
        path="frontend/src/components/ShowPopup.svelte",
        find="    .popup-poster { height: 33%; width: 100%; }",
        replace="    .popup-poster { height: 60%; width: 100%; }",
        flows=("popup live name",),
        test=T_UI,
        expect="the poster is not about a third of the column's height",
        guards="the poster crowding out the description (the owner asked for a third)",
    ),
    Mutation(
        name="long description cannot be scrolled",
        path="frontend/src/components/ShowPopup.svelte",
        find="  .popup-side-text { flex: 1; min-width: 0; overflow-y: auto; }",
        replace="  .popup-side-text { flex: 1; min-width: 0; overflow: hidden; }",
        flows=("popup live name",),
        test=T_UI,
        expect="a long description cannot be scrolled in its column",
        guards="the end of a long description cut off under the poster with no way to reach it",
    ),
    Mutation(
        name="description back to small text",
        path="frontend/src/components/ShowPopup.svelte",
        find='class="text-base leading-relaxed break-words" data-popup-description',
        replace='class="text-sm leading-relaxed break-words" data-popup-description',
        flows=("popup live name",),
        test=T_UI,
        expect="too small to read on a TV",
        guards="a description too small to read when the page is cast to a TV",
    ),
    Mutation(
        name="drag-add with Prompt rename opens nothing to name",
        path="frontend/src/components/WatchListSidebar.svelte",
        find="    dispatch('added', $dragged);",
        replace="    void 0;",
        flows=("add opens popup to name",),
        test=T_UI,
        expect="dragging a show into My List did not open the show pop-up",
        guards="a drag into My List with Prompt rename on leaving the new show with no way to name it",
    ),
    Mutation(
        name="watched trailer add opens nothing to name",
        path="frontend/src/components/AnimeGridTranslate.svelte",
        find="        dispatch('added', show);",
        replace="        void 0;",
        flows=("add opens popup to name",),
        test=T_UI,
        expect="watched trailer with Prompt rename on did not open the show pop-up",
        guards="watched trailer with Prompt rename on adding the show with no way to name it",
    ),
    Mutation(
        name="a trailer opened to be named starts its subtitles anyway",
        path="frontend/src/components/TrailerPlayer.svelte",
        find="    if (autoplay === false) {",
        replace="    if (false) {",
        flows=("add opens popup to name",),
        test=T_UI,
        expect="asked for its translation before anyone pressed play",
        guards="a YouTube download and a Whisper run for every show named and never watched",
    ),
    Mutation(
        name="a listed show opened in the pop-up has no arrows",
        path="frontend/src/pages/Home.svelte",
        find="  $: placingId = openEntry ? openShow.id : null;",
        replace="  $: placingId = null;",
        flows=("dblclick opens popup to name",),
        test=T_UI,
        expect="double-clicking a My List show opened the pop-up without its arrows in My List",
        guards="the pop-up on a show in My List without the arrows to move it, however it was opened",
    ),
    Mutation(
        name="expanded ranking's dim back to stopping at My List",
        path="frontend/src/pages/Home.svelte",
        find='<div class="fixed inset-0 bg-black/70" data-rank-dim></div>',
        replace='<div class="absolute inset-0 bg-black/70" data-rank-dim></div>',
        flows=("home expanded ranking",),
        test=T_UI,
        expect="with the ranking expanded, the header above My List is not dimmed",
        guards="a bright column through the header above My List while the ranking is expanded",
    ),
    Mutation(
        name="My List not raised over the expanded ranking's dim",
        path="frontend/src/pages/Home.svelte",
        find="raised={openShow != null || rankExpanded}",
        replace="raised={openShow != null}",
        flows=("home expanded ranking",),
        test=T_UI,
        expect="with the ranking expanded, My List's rows are under the dim",
        guards="My List greyed out and unclickable while the ranking is expanded",
    ),
    Mutation(
        name="double-click on a My List show opens nothing",
        path="frontend/src/components/WatchListSidebar.svelte",
        find="            on:dblclick={() => nameRow(item)}",
        replace="            on:dblclick={() => {}}",
        flows=("dblclick opens popup to name",),
        test=T_UI,
        expect="double-clicking a My List show did not open the show pop-up",
        guards="renaming a My List show, which double-click is the way to",
    ),
    Mutation(
        name="Enter on a My List show opens nothing",
        path="frontend/src/components/WatchListSidebar.svelte",
        find="                e.preventDefault();\n                nameRow(item);",
        replace="                e.preventDefault();",
        flows=("dblclick opens popup to name",),
        test=T_UI,
        expect="Enter on a My List show did not open the show pop-up",
        guards="the keyboard way to rename a My List show",
    ),
    Mutation(
        name="a double-click's first click places the open show",
        path="frontend/src/lib/singleClick.ts",
        find="      }, ms);",
        replace="      }, 0);",
        flows=("dblclick opens popup to name",),
        test=T_UI,
        expect="double-clicking a show while placing another also moved it",
        guards="a double-click meant to rename one show moving the show being placed",
    ),
    Mutation(
        name="a double-click on a ranked list leaves its first click waiting",
        path="frontend/src/lib/singleClick.ts",
        find="      if (detail > 1) return;\n      cancel();",
        replace="      if (detail > 1) return;",
        test=T_FE_UNIT,
        expect="a second click left the first one waiting too",
        guards="two pending picks from one double-click, both moving the placed show",
    ),
    Mutation(
        name="a show opened from the Watched rail is not placed",
        path="frontend/src/pages/Randomize.svelte",
        find="    showModal = true;\n    placingId = item.id;",
        replace="    showModal = true;",
        flows=("watched show opens placed",),
        test=T_UI,
        expect="a watched show opened from the rail is not being placed",
        guards="the owner's rule that a ranked show acts the same however it is opened",
    ),
    Mutation(
        name="the Watched rail opens nothing while a show is placed",
        path="frontend/src/components/WatchedRankingSidebar.svelte",
        find="      if (first) dispatch('view', first);\n      return;\n    }\n    if (item == null) return;",
        replace="      if (first && placingId == null) dispatch('view', first);\n      return;\n    }\n    if (item == null) return;",
        flows=("watched show opens placed",),
        test=T_UI,
        expect="a double-click while placing did not open the other show",
        guards="a double-click on another Watched show doing nothing mid-placement",
    ),
    Mutation(
        name="the expanded ranking's double-click moves the placed show first",
        path="frontend/src/components/RankingExpanded.svelte",
        find="    if (list !== before) clicks.first(item, () => emit(before));",
        replace="    if (list !== before) clicks.first(item);",
        flows=("watched show opens placed",),
        test=T_UI,
        expect="the expanded ranking's double-click moved a show",
        guards="a double-click in the expanded ranking moving the show being placed",
    ),
    Mutation(
        name="the Watched list ignores a click while an unwatched show is open",
        path="frontend/src/pages/Randomize.svelte",
        find="          clickToRank={showModal && !!selected && !selectedWatched && placingId == null}\n",
        replace="",
        flows=("click to rank",),
        test=T_UI,
        expect="the Watched list ignored a click while an unwatched show was open",
        guards="click-to-rank, Home's click-to-add on the Watched list",
    ),
    Mutation(
        name="a click on the Watched list ranks the open show at Add Watched to",
        path="frontend/src/pages/Randomize.svelte",
        find="          const pos = at ?? ($options.addWatchedTo === 'TOP' ? 0 : watchedRank.length);",
        replace="          const pos = ($options.addWatchedTo === 'TOP' ? 0 : watchedRank.length);",
        flows=("click to rank",),
        test=T_UI,
        expect="not above the row clicked",
        guards="the open show landing where it was clicked, not at the list's end",
    ),
    Mutation(
        name="a double-click on the Watched list leaves the placed show moved",
        path="frontend/src/components/WatchedRankingSidebar.svelte",
        find="        list = before;\n        dispatch('update', list.map((it) => it.id));",
        replace="",
        flows=("watched show opens placed",),
        test=T_UI,
        expect="the double-click moved the placed show",
        guards="a double-click meant to open a show moving the one being placed",
    ),
    Mutation(
        name="click-to-rank shows nothing until the double-click time is up",
        path="frontend/src/components/WatchedRankingSidebar.svelte",
        find="    preview = at;\n    rankTimer",
        replace="    rankTimer",
        flows=("click to rank",),
        test=T_UI,
        expect="the Watched list did not show the open show at once",
        guards="a click on the Watched list feeling slow: the open show drawn at once",
    ),
    Mutation(
        name="a click while placing waits out the double-click time",
        path="frontend/src/components/WatchedRankingSidebar.svelte",
        find="      const before = list;\n      placeAt(at);",
        replace="      const before = list;\n      setTimeout(() => placeAt(at), 300);",
        flows=("click to rank",),
        test=T_UI,
        expect="a click while placing did not move the show at once",
        guards="a click while placing feeling slow: the move shown at once",
    ),
    Mutation(
        name="the rail keeps placing a show marked unwatched",
        path="frontend/src/pages/Randomize.svelte",
        find="      if (placingId === id) placingId = null; // nothing left to place",
        replace="",
        flows=("watched show opens placed",),
        test=T_UI,
        expect="the rail is still placing after its show was marked unwatched",
        guards="a placing state left pointing at a show no longer in the rail",
    ),
    Mutation(
        name="a way into the pop-up other than the trailer leaves its name unselected",
        path="frontend/src/pages/Home.svelte",
        find="    await tick();\n    popupRef?.focusNameBox();",
        replace="    await tick();",
        flows=("popup long list",),
        test=T_UI,
        expect="double-clicking the open show's row did not select its name",
        guards="a double-click to rename the show already open doing nothing",
    ),
    Mutation(
        name="the pop-up's Remove from My List does nothing",
        path=SHOW_POPUP,
        find="              on:click={() => dispatch('remove')}",
        replace="              on:click={() => {}}",
        flows=("dblclick opens popup to name",),
        test=T_UI,
        expect="Remove from My List left the show in My List",
        guards="the only way to take a show off My List",
    ),
    Mutation(
        name="a card's cover opens the pop-up playing, like the thumbnail",
        path="frontend/src/components/AnimeGridTranslate.svelte",
        find="          on:click={() => dispatch('openname', show)}",
        replace="          on:click={() => dispatch('open', show)}",
        flows=("dblclick opens popup to name",),
        test=T_UI,
        expect="a card's cover opened the pop-up without the cursor in Your name for it",
        guards="the trailer thumbnail being the only way in that plays the trailer",
    ),
    Mutation(
        name="My List's label can wrap in the share image",
        path="frontend/src/components/WatchListSidebar.svelte",
        find='<span class="text-sm opacity-70 whitespace-nowrap" data-list-label>',
        replace='<span class="text-sm opacity-70" data-list-label>',
        flows=("share as image",),
        test=T_UI,
        expect="My List's label can wrap",
        guards='"My List" drawn on two lines over the first show in the shared image',
    ),
    Mutation(
        name="My List's scrollbar back to 12px short of the page's",
        path="frontend/src/components/WatchListSidebar.svelte",
        find="{showLast ? 'pb-0' : 'pb-8'} -mr-3 pr-3\"",
        replace="{showLast ? 'pb-0' : 'pb-8'}\"",
        flows=("popup long list",),
        test=T_UI,
        expect="My List's scroll area stops",
        guards="a strip of grey between My List's scrollbar and the page's",
    ),
    Mutation(
        name="pop-up adds blank space under My List's last show",
        path="frontend/src/components/WatchListSidebar.svelte",
        find="{showLast ? 'pb-0' : 'pb-8'}",
        replace="pb-8",
        flows=("popup long list",),
        test=T_UI,
        expect="with the pop-up open My List has",
        guards="My List's bottom growing a bigger blank when a show is open than when none is",
    ),
    Mutation(
        name="pop-up opened to name a show autoplays",
        path="frontend/src/components/ShowPopup.svelte",
        find="autoplay={forNaming ? false : null}",
        replace="autoplay={null}",
        flows=("add opens popup to name",),
        test=T_UI,
        expect="the trailer plays when the pop-up opens to name a show",
        guards="the trailer starting while the viewer is naming a show they just added",
    ),
    Mutation(
        name="pop-up opened to name a show leaves the cursor out",
        path="frontend/src/components/ShowPopup.svelte",
        find="  export function focusNameBox() {\n    nameEl?.focus();\n    nameEl?.select();\n  }",
        replace="  export function focusNameBox() {}",
        flows=("add opens popup to name",),
        test=T_UI,
        expect="the cursor is not in Your name for it",
        guards="a pop-up opened to name a show without the cursor in the name box",
    ),
    Mutation(
        name="a card button no longer waits for My List's pending save",
        path="frontend/src/pages/Home.svelte",
        find="  const settleListSave = () => listSaves.flush();",
        replace="  const settleListSave = async () => {}; /* mutation: card buttons do not wait */",
        flows=("popup long list",),
        test=T_UI,
        # A queued save carries the list as it was when queued, so the late
        # PUT keeps the arrow's move and deletes the card's show.
        expect="the card's watched-trailer show was lost",
        guards="a My List edit made just before a card's button is overwritten - or the "
               "card's show is deleted by the late save",
    ),
    Mutation(
        name="a season change leaves the pop-up open",
        path="frontend/src/pages/Home.svelte",
        find="      closePopup();\n      dropRanking();\n",
        replace="      /* mutation: pop-up survives a season change */\n      dropRanking();\n",
        flows=("popup add and name",),
        test=T_UI,
        expect="the pop-up stayed open over the next season",
        guards="its Add would put last season's show into the new season's list",
    ),
    Mutation(
        name="click-to-add does nothing",
        path="frontend/src/components/WatchListSidebar.svelte",
        find="      dispatch('addat', i);",
        replace="      /* mutation: click-to-add off */",
        flows=("popup placing",),
        test=T_UI,
        expect="a click on the second row did not add",
        guards="the one-click way to add a show exactly where it goes",
    ),
    Mutation(
        name="arrow keys typed in the name box move the show",
        path="frontend/src/pages/Home.svelte",
        find="    if (el && (el.closest('input, textarea, select, [contenteditable]') || el.tagName === 'IFRAME')) return;",
        replace="    if (el && el.tagName === 'IFRAME') return;",
        flows=("popup placing",),
        test=T_UI,
        expect="an arrow key typed in the name box moved the show",
        guards="moving the caret in a nickname would silently reorder My List",
    ),
    Mutation(
        name="Add ignores Add new shows to: Top",
        path="frontend/src/components/WatchListSidebar.svelte",
        find="    addItemAt(item, index === 'TOP' ? 0 : index === 'BOTTOM' ? list.length : index, name);",
        replace="    addItemAt(item, index === 'TOP' || index === 'BOTTOM' ? list.length : index, name);",
        flows=("popup placing",),
        test=T_UI,
        expect="with Top chosen, Add put",
        guards="the setting would save and show, and do nothing",
    ),
    Mutation(
        name="My List's placing arrows move the show the wrong way",
        path="frontend/src/components/WatchListSidebar.svelte",
        find="    const to = nudgeTarget(i, d, list.length);",
        replace="    const to = nudgeTarget(i, -d, list.length);",
        flows=("popup placing",),
        test=T_UI,
        expect="two ArrowDowns left",
        guards="the arrows are the main way to place a show while the trailer plays",
    ),
    Mutation(
        name="a drag in Home's expanded ranking is never saved",
        path="frontend/src/pages/Home.svelte",
        find="      ...watchList.filter((w) => !shown.has(w.mediaId))\n    ];\n    queueListSave();",
        replace="      ...watchList.filter((w) => !shown.has(w.mediaId))\n    ];",
        flows=("home expanded ranking",),
        test=T_UI,
        expect="the expanded ranking's drag did not save where it was dropped",
        guards="the big view would show the new order and lose it on reload",
    ),
    Mutation(
        name="on a phone, Add's My List opens under the show sheet",
        path="frontend/src/components/WatchListSidebar.svelte",
        find="  class=\"fixed {overShow ? 'z-[65]' : raised ? 'z-50' : 'z-40'} \\",
        replace="  class=\"fixed {raised ? 'z-50' : 'z-40'} \\",
        flows=("phone popup sheet",),
        test=T_UI,
        expect="after Add on a phone, My List is not on top of the sheet",
        guards="a phone's Add would place the show in a list nobody can see",
    ),
    Mutation(
        name="My List's phone hide tab sits under its rows while placing",
        path="frontend/src/components/WatchListSidebar.svelte",
        find="    class=\"sm:hidden absolute z-10 left-0 top-1/2",
        replace="    class=\"sm:hidden absolute left-0 top-1/2",
        flows=("phone popup sheet",),
        test=T_UI,
        expect="My List's hide tab is covered by its rows while a show is being placed",
        guards="on a phone the only way back from the list to the show stops working",
    ),
    Mutation(
        name="Escape over Home's expanded ranking also closes the show",
        path=SHOW_POPUP,
        find="    if (show && !covered && e.key === 'Escape' && !document.fullscreenElement) close();",
        replace="    if (show && e.key === 'Escape' && !document.fullscreenElement) close();",
        flows=("home expanded ranking",),
        test=T_UI,
        expect="Escape over the expanded ranking also closed the show pop-up underneath it",
        guards="one key to leave the big view would also take the trailer away",
    ),
    Mutation(
        name="a no-match search renders nothing again",
        path="frontend/src/pages/Home.svelte",
        find="      <p class=\"text-center opacity-60 my-12\" data-no-results>",
        replace="      <p class=\"text-center opacity-60 my-12\" data-no-results-mutated>",
        flows=("no-results message",),
        test=T_UI,
        expect="no-match search rendered nothing at all",
        guards="searching for a show that isn't in this season shows a blank page, "
               "which reads as a broken site rather than an empty result",
    ),
    Mutation(
        name="the stored theme stops covering the gap before /api/options answers",
        path="frontend/src/stores/options.ts",
        # The mirror exists for exactly this, and only the *guest* branch ever read
        # it - so a logged-in user's first paint used `defaultOptions` and the real
        # theme arrived when the fetch did. Measured as a 504 ms white flash with a
        # 300 ms server, i.e. it scales with latency.
        find="    if (mirrored) options.set(mirrored);",
        replace="    /* mutation: no synchronous seed */",
        flows=("theme survives signup",),
        test=T_UI,
        expect="painted the wrong theme before /api/options answered",
        guards="every dark-theme user gets a white flash on every page load, as "
               "long as the server takes any time at all to answer",
    ),
    Mutation(
        name="the server's options stop being written back to localStorage",
        path="frontend/src/stores/options.ts",
        # The other half. Without it the stored copy never reconciles with the
        # account, so it stays whatever was last written as a guest - and the guest
        # branch reads it on logout, which is what flipped the site's theme.
        find="      writeMirror(resolved);",
        replace="      /* mutation: mirror left stale */",
        flows=("theme survives signup",),
        test=T_UI,
        expect="the stored copy still disagrees with the account",
        guards="localStorage drifts from the account for good, the two disagree "
               "silently, and logging out flips the site to the stale value",
    ),
    Mutation(
        name="signing up discards the theme chosen as a guest",
        path="frontend/src/pages/SignUp.svelte",
        # A brand-new account has no preferences, so "the server wins" - right for a
        # login on a new device - hands the user defaults nobody picked, and the
        # stored copy then disagrees with the server permanently.
        find="      const saved = await putOptions(data.token, get(options));",
        replace="      const saved = await putOptions(data.token, {} as any); /* mutation */",
        flows=("theme survives signup",),
        test=T_UI,
        expect="did not survive signing up",
        guards="anyone who sets up the site the way they like it before making an "
               "account has those choices thrown away the moment they sign up",
    ),
    Mutation(
        name="the Compare user dropdown falls back to svelte-select's wording",
        path="frontend/src/pages/Compare.svelte",
        # `noOptionsMessage="No users found"` sat here for a long time and is not
        # a prop of svelte-select 5 - the console said "created with unknown prop"
        # and the list rendered the library's own default "No options". The empty
        # state is a slot in v5.
        find='            <div class="empty" data-no-users-found>No users found</div>',
        replace='            <div class="empty">No options</div> <!-- mutation -->',
        flows=("guest options + compare warning",),
        test=T_UI,
        expect="fell back to svelte-select's default empty text",
        guards="a viewer searching for a teammate is told 'No options' by a "
               "library instead of being told no such user exists",
    ),
    Mutation(
        name="an explicit sidebar collapse stops being recorded",
        path="frontend/src/pages/Home.svelte",
        # The third door onto pass 1's full-screen-sidebar bug. `sidebarChoiceMade`
        # used to be inferred by diffing `sidebarCollapsed` in a reactive block
        # that runs before loadPrefs, so a stored value disagreeing with the width
        # default made the inference wrong and a dismissal was never persisted.
        # It is recorded at the click now.
        find="    sidebarChoiceMade = true;\n    savePrefs($userName);",
        replace="    savePrefs($userName); /* mutation: choice not recorded */",
        flows=("phone sidebar collapsed",),
        test=T_UI,
        expect="opening the sidebar was not recorded as a choice",
        guards="dismissing the full-screen sidebar on a phone stops sticking, so "
               "every load buries the grid again",
    ),
    Mutation(
        name="an oversized wheel image throws inside the update flush again",
        path="frontend/src/pages/Randomize.svelte",
        # The throw is the bug, not the lost image: it happens inside a Svelte
        # update flush, so the rest of the flush never runs and
        # `showImageUploadModal = false` stops reaching the DOM - Done, the X and
        # Escape all dead, whole viewport covered, until a reload.
        # Caught by the flow's message assertion (step 3). Its step-4 "the modal
        # must still close" check is defence for a partial fix - a catch that
        # rethrows, or one that guards only one of the two keys - and this mutant
        # never reaches it.
        find="""    try {
      if (value) sessionStorage.setItem(key, value);
      else sessionStorage.removeItem(key);
      return true;
    } catch (err) {
      console.warn(`[randomize] could not store ${key}:`, err);
      return false;
    }""",
        replace="""    if (value) sessionStorage.setItem(key, value);
    else sessionStorage.removeItem(key);
    return true; /* mutation: unguarded */""",
        flows=("wheel image quota",),
        test=T_UI,
        expect="an image too large to store failed silently",
        guards="picking a large photo silently keeps nothing, says nothing, and "
               "wedges the Randomize page behind a modal that no longer closes",
    ),
    Mutation(
        name="Escape stops closing the image upload modal",
        path="frontend/src/pages/Randomize.svelte",
        # It is a `<dialog open>`, not `showModal()`, so it has no native Escape
        # behaviour while its `.modal` backdrop still covers the viewport. Pass 1
        # fixed Escape on the trailer modal and the spin pop-up and missed this
        # third one entirely.
        find="  if (showImageUploadModal) {",
        replace="  if (showImageUploadModal && false) { /* mutation */",
        flows=("wheel image quota",),
        test=T_UI,
        expect="Escape did not close the image upload modal",
        guards="the one modal where being stuck matters most goes back to having "
               "exactly one way out, inconsistent with every other modal here",
    ),
    Mutation(
        name="an un-watched entry keeps its watchedRank",
        path=BACKEND_LIST,
        # Nothing else can clear it: the follow-up /rank PATCH filters on
        # `watched: true` and its `ids` array excludes the row just un-watched.
        # The stale value then wins the `watchedRank: null` guard on the next
        # re-watch. Pass 1 saw this state, failed to reproduce it, and withdrew
        # it as a harness artifact - it is reachable by one click.
        find="        watchedRank: isWatched ? undefined : null",
        replace="        watchedRank: undefined /* mutation */",
        test=T_SMOKE,
        expect="un-watching left watchedRank set on an unwatched row",
        guards="a re-watched show revives the rank it held last time instead of "
               "being appended, so `Add Watched to` is silently ignored and two "
               "entries can share a rank",
    ),
    Mutation(
        name="Home's Top/Bottom choice is never stored",
        path="backend/src/routes/options.ts",
        # The setting rides a raw UPDATE beside addWatchedTo because the column
        # is raw-SQL; leaving it out of that statement saves nothing and still
        # answers 200, so the toggle snaps back on the next page load.
        find="      addToListAt,\n      subtitlePrefs ? JSON.stringify(subtitlePrefs) : null,",
        replace="      'BOTTOM', /* mutation */\n      subtitlePrefs ? JSON.stringify(subtitlePrefs) : null,",
        test=T_SMOKE,
        expect="addToListAt TOP was not persisted",
        guards="Home's pop-up adds every show at the bottom no matter what the "
               "viewer chose",
    ),
    Mutation(
        name="un-watching leaves a hole in the ranking",
        path=BACKEND_LIST,
        # The other half: clearing the rank is not enough, because the append
        # computes `watchedCount - 1`, which is only sound while the surviving
        # ranks are dense. Un-watch the row at 0 without compacting and the next
        # mark-watched collides with the survivor still holding 1.
        find="    if (updated.count > 0 && !isWatched) {",
        replace="    if (updated.count > 0 && !isWatched && false) { /* mutation */",
        test=T_SMOKE,
        expect="two watched entries share a watchedRank",
        guards="two watched rows hold one rank, after which the ranking "
               "sidebar's comparator returns 0 for the pair and falls back to "
               "pre-watch order - the user's chosen ranking, silently replaced",
    ),
    # The contributor guide is three files now: the root, plus a nested guide
    # per service that Claude Code loads only when the work touches that
    # directory. That bought every session ~8k tokens and created one new way
    # to be wrong - a section moved out with no pointer left behind, or a
    # pointer to a file nobody created - which nothing but this would catch.
    #
    # Three of `check_guide_pointers`' checks have NO row here, deliberately.
    # The size budget and the stub-ratio check are thresholds, and no small
    # find/replace can cross either (growing the root past 45,000 characters
    # would mean a ~7,000-character `replace`). The gitignore check needs an
    # edit to `.gitignore` itself, which is not the file the row would name.
    # All three were proven by simulation instead - lower the constant, paste
    # filler under a stub, or drop the `!.claude/rules/` negation, and watch
    # the check fire. Say so rather than leaving them looking merely forgotten.
    Mutation(
        name="a moved section loses its pointer in the root guide",
        path="CLAUDE.md",
        find="### Database schema",
        replace="### Database schema (mutation)",
        test=T_ANCHORS,
        expect="no pointer in the root",
        guards="a subsystem's documentation is unreachable from the guide every "
               "session reads - it still exists, but only someone who already "
               "knew where to look would ever find it",
        settle=0.0,
    ),
    Mutation(
        name="the root guide points at a nested guide that does not exist",
        path="CLAUDE.md",
        find="`tvshow.nfo` rather than folder names are all in **`backend/CLAUDE.md`**.",
        # The name must still end in `CLAUDE.md`: the checker only treats a
        # citation as a guide pointer when it matches that suffix, so an
        # earlier `backend/GONE.md` was simply not seen as a pointer at all.
        replace="`tvshow.nfo` rather than folder names are all in **`backend/GONE-CLAUDE.md`**.",
        test=T_ANCHORS,
        expect="which is not in the repo",
        guards="a pointer to a missing file reads as 'this is documented "
               "elsewhere' and sends the reader looking for something that was "
               "never written - worse than no pointer at all",
        settle=0.0,
    ),
    Mutation(
        name="a path-scoped rule loses the frontmatter that scopes it",
        path=".claude/rules/tools.md",
        find='paths:\n  - "tools/**/*"',
        # Must not contain the literal `paths:` - an earlier replacement read
        # "# paths: removed by mutation", which left the string the check looks
        # for sitting in the frontmatter, so the check passed and the row
        # scored as not-caught.
        replace="# scope removed by mutation",
        test=T_ANCHORS,
        expect="no `paths:` frontmatter",
        guards="the rule loads in every session instead of only under tools/, "
               "which is the exact cost the move existed to avoid - and it "
               "fails silently, because a rule that loads too often still works",
        settle=0.0,
    ),
    Mutation(
        name="YouTube English CC stops outranking our own segments",
        path=BACKEND_SUBS,
        # Drop the rung and a trailer YouTube already captions falls through to
        # `translated` - or, with no segments cached, all the way to
        # `checkedNoSubs`, i.e. into the backlog. 83 of this deployment's 423
        # tracked trailers have English CC, so the admin page would invent
        # roughly that much work and someone would go re-translating videos the
        # pipeline deliberately skips.
        find="  if (row.hasEnglishSubs) return 'youtubeCc';",
        replace="  /* mutation: CC no longer outranks our segments */",
        test=T_UNIT,
        expect="reports youtubeCc, not backlog",
        guards="trailers YouTube already captions are counted as untranslated "
               "work, which is the one misreading that costs GPU hours",
    ),
    Mutation(
        name="a row with no English-CC verdict claims to have been checked",
        path=BACKEND_SUBS,
        # `never` is about evidence, not about a row existing. `PATCH /dismiss`
        # upserts, so /admin/subtitles' own "turn our subs off" button creates a
        # row carrying nothing but that toggle - found by driving the real page,
        # not by any test. Without this rung it renders as "checked, no YouTube
        # CC", which claims a check nobody ran.
        find="  if (row.hasEnglishSubs === null || row.hasEnglishSubs === undefined) return 'never';",
        replace="  /* mutation: a row existing counts as having been checked */",
        test=T_UNIT,
        expect="has never been checked",
        guards="the page claims a trailer was checked for English captions when "
               "nothing ever checked it - and its own subs toggle is what "
               "manufactures those rows",
    ),

    # ---------------------------------------------------------------------
    # Account security. These guard the chain that made a public deployment
    # dangerous: reset the admin's password with one unauthenticated POST,
    # log in, then read the stored Jellyfin key back out through
    # PUT /api/jellyfin/config + POST /config/test. Every row below is a
    # refusal, so a survivor means something is being ALLOWED.
    # ---------------------------------------------------------------------
    Mutation(
        name="an admin with no email falls back to the open reset",
        path=BACKEND_AUTHCODES,
        # The branch that makes the deploy close the hole on its own. Without
        # it, nothing changes until somebody remembers to configure an address -
        # and if they never do, never.
        find="  if (user.isAdmin) return 'adminNoAddress';",
        replace="  /* mutation: admins fall through to the open reset */",
        test=T_UNIT,
        expect="fell back to the OPEN reset",
        guards="anyone on the internet can reset the admin password, log in, and "
               "exfiltrate the Jellyfin API key via /config/test",
    ),
    Mutation(
        name="the unauthenticated reset stops refusing protected accounts",
        path=BACKEND_AUTH_ROUTE,
        # The pure predicate is tested above; this is the endpoint actually
        # calling it. Both matter - a correct rule nobody consults is not a rule.
        find="  if (!mayResetOpenly(user)) {",
        replace="  if (!mayResetOpenly(user) && !!process.env.MUTATION_OFF) {",
        # `&& !!process.env.MUTATION_OFF` rather than `&& false`: rows aimed at
        # test_account_security compile the backend for real, and TypeScript
        # marks a statically-false branch unreachable - which DISCARDS the
        # narrowing from the `if (!target) return` above it, so the build fails
        # with "possibly null" instead of the guard being removed. A build
        # failure is not this invariant going unnoticed. An env var the
        # compiler cannot fold keeps narrowing and never fires at runtime.
        test=T_ACCTSEC,
        expect="anonymous request reset an ADMIN password",
        guards="the takeover hole is reopened at the endpoint even though the "
               "rule that forbids it is still correct",
    ),
    Mutation(
        name="claim-admin stops checking the first-run setup code",
        path=BACKEND_AUTH_ROUTE,
        # Spec row #8 (2026-08-16 admin-account-security design). Step 4 sends
        # a wrong code of the RIGHT length, so the mutant cannot be caught by the
        # length check inside verifySetupCode instead of this call.
        find="  if (!code || !verifySetupCode(code)) {",
        replace="  if (!code || (!verifySetupCode(code) && !!process.env.MUTATION_OFF)) {",
        test=T_ACCTSEC,
        expect="a wrong setup code was accepted",
        guards="on a server with no admin yet, whoever signs up first can claim it "
               "without reading the backend log - a land-grab on a public domain",
    ),
    Mutation(
        name="claim-admin answers a non-string code with a 500",
        path=BACKEND_AUTH_ROUTE,
        find="  if (code !== undefined && typeof code !== 'string') {",
        replace="  if (code !== undefined && typeof code !== 'string' && !!process.env.MUTATION_OFF) {",
        test=T_ACCTSEC,
        expect="a non-string setup code was not refused as a bad request",
        guards="a malformed claim is reported as a server fault instead of a bad "
               "request (verifySetupCode now refuses it too, so this is a 403)",
    ),
    Mutation(
        name="requireAdmin stops reading the isAdmin column",
        path=BACKEND_MIDDLEWARE,
        # Admin-ness moved from an env id to a column. If this check degrades to
        # 'is authenticated', every admin route opens to every signed-up user -
        # and signup is open to the internet.
        find="  if (!req.user?.isAdmin) {",
        replace="  if (false) { /* mutation */",
        test=T_NEGATIVE,
        # Anchored on step 10, not on the later /api/admin/users check, because
        # step 10 fires FIRST and `fail()` exits - so the specific assertion
        # never ran and this row graded WRONG REASON. Step 10 is the better
        # anchor anyway: it sweeps the four `translate` routes converted from
        # inline id comparisons to this middleware, which is the half of that
        # change most likely to be wrong.
        expect="as non-admin: expected 403",
        guards="every admin route - Jellyfin config, Sonarr push, the user list, "
               "the translate batch and cache - is reachable by anyone who signs up",
    ),
    Mutation(
        name="the last admin can be demoted",
        path=BACKEND_ADMIN_USERS,
        # There is no root account by design (admins are peers), so this floor
        # is the only thing between a mis-click and an admin panel nobody can
        # open. The comment above the count is what makes this find unique - the
        # delete path below has a textually identical guard.
        find="        // Counted here, inside the transaction, against the live table.\n"
             "        const admins = await tx.user.count({ where: { isAdmin: true } });\n"
             "        if (admins <= 1) {",
        replace="        const admins = 99; /* mutation */\n        if (false) {",
        test=T_ACCTSEC,
        expect="the only admin was demoted",
        guards="the site is left with no admin at all, and no way back in short "
               "of editing the database by hand",
    ),
    Mutation(
        name="promotion no longer requires a verified email",
        path=BACKEND_ADMIN_USERS,
        # This is what makes "every admin is email-protected" true by
        # construction. Without it a promoted account can use neither the open
        # reset (admins are refused) nor the coded one (no address).
        find="        if (!target.emailVerifiedAt) {",
        replace="        if (!target.emailVerifiedAt && !!process.env.MUTATION_OFF) {",
        # `&& !!process.env.MUTATION_OFF` rather than `&& false`: rows aimed at
        # test_account_security compile the backend for real, and TypeScript
        # marks a statically-false branch unreachable - which DISCARDS the
        # narrowing from the `if (!target) return` above it, so the build fails
        # with "possibly null" instead of the guard being removed. A build
        # failure is not this invariant going unnoticed. An env var the
        # compiler cannot fold keeps narrowing and never fires at runtime.
        test=T_ACCTSEC,
        expect="was promoted to admin",
        guards="an admin is created who cannot recover their own account by any "
               "route, and only another admin can rescue them",
    ),
    Mutation(
        name="clearing an admin's email strands the account",
        path=BACKEND_ADMIN_USERS,
        # Four spaces, not six: the delete handler has a textually similar guard
        # one level deeper inside its transaction. Nothing here ever SETS a
        # credential - both admin actions clear one - so the only refusals worth
        # guarding are the two that would leave an account with no route back in.
        # Two-line: `if (target.isAdmin) {` appears twice in this file, and a
        # bare `str.replace` would mutate BOTH guards at once - passing for a
        # reason nobody chose. The second line pins the one this row is about.
        find="    if (target.isAdmin) {\n      return res.status(409).json({",
        replace="    if (target.isAdmin && !!process.env.MUTATION_OFF) {\n      return res.status(409).json({",
        # `&& !!process.env.MUTATION_OFF` rather than `&& false`: rows aimed at
        # test_account_security compile the backend for real, and TypeScript
        # marks a statically-false branch unreachable - which DISCARDS the
        # narrowing from the `if (!target) return` above it, so the build fails
        # with "possibly null" instead of the guard being removed. A build
        # failure is not this invariant going unnoticed. An env var the
        # compiler cannot fold keeps narrowing and never fires at runtime.
        test=T_ACCTSEC,
        expect="an admin's email was cleared",
        guards="an admin loses the address they recover through, and is blocked "
               "from the open reset as well, so the account cannot be entered again",
    ),
    Mutation(
        name="changing a password leaves other sessions alive",
        path=BACKEND_MIDDLEWARE,
        # Tokens live 7 days in localStorage and there is no revocation list, so
        # this comparison IS the logout. A missing `v` claim skips it on
        # purpose - scripts in tools/ sign bare `{ id }` tokens (grep `tools/`
        # for `jwt.sign`).
        find="  if (payload.v !== undefined && payload.v !== user.tokenVersion) {",
        replace="  if (false) { /* mutation */",
        test=T_ACCTSEC,
        expect="minted before the password change still works",
        guards="resetting a compromised password does not evict the attacker - "
               "their token keeps working for up to a week",
    ),
    Mutation(
        name="a verification code is not bound to the address it was sent to",
        path=BACKEND_AUTH_ROUTE,
        # The address rides on the code row, never on the request. Untie them and
        # the code stops being evidence about any particular address: anyone could
        # have one mailed to an inbox they own and submit it alongside a different
        # address, stamping emailVerifiedAt on something nobody can read - the
        # typo-lockout verification exists to prevent. It also erases the pending
        # state, so closing the modal loses a half-finished change silently.
        find="      sentTo: bindTo ?? null,",
        replace="      sentTo: null, /* mutation */",
        test=T_ACCTSEC,
        expect="no pending address reported",
        guards="an address can be marked verified without anyone proving they can "
               "read it, which is how a typo becomes a permanent lockout",
    ),
    Mutation(
        name="reset codes never expire",
        path=BACKEND_AUTHCODES,
        find="  if (now.getTime() >= row.expiresAt.getTime()) return 'expired';",
        replace="  /* mutation: codes live forever */",
        test=T_UNIT,
        expect="was still accepted",
        guards="a code read over someone's shoulder, or left in an old email, "
               "works for ever instead of ten minutes",
    ),
    Mutation(
        name="wrong guesses are unlimited",
        path=BACKEND_AUTHCODES,
        # The number that makes six digits defensible at all: five attempts per
        # issued code, and three codes an hour. Remove the cap and the whole
        # million-value space is reachable against one code.
        find="  if (row.attempts >= MAX_ATTEMPTS) return 'exhausted';",
        replace="  /* mutation: guess as often as you like */",
        test=T_UNIT,
        expect="wrong-guess cap was still accepted",
        guards="a six-digit reset code is brute-forced against a single issued "
               "code instead of costing a fresh request every five guesses",
    ),
    # --- the library check: subtitle audit + Jellyfin catch-up (2026-10-09) ---
    Mutation(
        name="a signs-only English track counts as full subtitles",
        path=BACKEND_LIBAUDIT,
        # The audit exists to find raws. A file whose only English track is the
        # forced signs track for a dub has no dialogue subtitles at all, and
        # counting it as subbed hides it from the one page that looks.
        find="  if (english.some((s) => !isSignsOnly(s, englishAudio))) return 'fullEng';",
        replace="  if (english.length) return 'fullEng'; /* mutation: any English track is subbed */",
        test=T_UNIT,
        expect="a forced-only English track was counted as full subtitles",
        guards="episodes with only signs-and-songs subtitles read as subbed on /admin/sonarr",
    ),
    Mutation(
        name="the forced flag alone makes a track signs-only",
        path=BACKEND_LIBAUDIT,
        # SKYANiME flags its only English track forced and it is full dialogue
        # (346 lines on Iron Wok Jan S01E06). Trusting the flag reported 11 fully
        # subbed episodes as signs-only on the first live run.
        find="  return !!s.isForced && fileHasEnglishAudio;",
        replace="  return !!s.isForced; /* mutation: the flag is decisive */",
        test=T_UNIT,
        expect="the flag alone is not signs-only",
        guards="fully subbed SKYANiME episodes are reported as missing subtitles",
    ),
    Mutation(
        name="a file Sonarr replaced is never reported stale",
        path=BACKEND_LIBAUDIT,
        # Stale is what drives the Jellyfin refresh. Without it the PANDOROBO
        # case - Jellyfin naming a file Sonarr deleted - reads as healthy and
        # every segment keeps 500ing until Jellyfin's own 12-hour scan.
        find="    const isStale = !!jellyfin && !jf;",
        replace="    const isStale = false; /* mutation: never stale */",
        test=T_UNIT,
        expect="the PANDOROBO case",
        guards="a replaced episode stays unplayable and nothing asks Jellyfin to refresh it",
    ),
    Mutation(
        name="the library check refreshes every series, not just stale ones",
        path=BACKEND_LIBCHECK,
        # The owner turned down Sonarr's per-import Jellyfin notification as too
        # much churn. Refreshing every series on every check is that, multiplied.
        find="    .filter((r) => r.state === 'stale' && r.jellyfinId)",
        replace="    .filter((r) => !!r.jellyfinId) /* mutation: refresh everything */",
        test=T_UNIT,
        expect="a library scan by another name",
        guards="every Randomize visit asks Jellyfin to rescan every series we added",
    ),
    Mutation(
        name="the library check is scoped on any applied tag instead of the marker",
        path=BACKEND_SONARR_ROUTE,
        # `anime` is applied too and sits on 692 series, most of which we never
        # added. The check would audit, and refresh, someone else's library.
        find="""          ours:
            markerId === null
              ? []
              : snapshot.series
                  .filter((s) => s.tags.includes(markerId))""",
        replace="""          ours:
            markerId === null
              ? []
              : snapshot.series
                  .filter((s) => s.tags.some((t) => allTagIds.includes(t))) /* mutation */""",
        test=T_SONARR,
        expect="the library check's scope drifted from the marker",
        guards="the subtitle audit and the Jellyfin refresh cover the whole `anime` library",
    ),
    Mutation(
        name="a dead Jellyfin item id is reported as an outage",
        path=BACKEND_JF,
        # Jellyfin mints a new id when it rescans a replaced file. Calling the
        # 404 "unreachable" kept the dead id cached for an hour and the player
        # black, with a message pointing at the wrong problem.
        find="    if (err?.response?.status === 404) {\n      const dropped",
        replace="    if (false) {\n      const dropped",
        test=T_JELLYFIN,
        expect="expected 404 ITEM_GONE",
        guards="a replaced episode stays unplayable for an hour behind a misleading error",
    ),
    Mutation(
        name="the player skips a forced English track even when it is the only one",
        path=PREWARM,
        # SKYANiME's only English track is flagged forced and is full dialogue;
        # excluding it played those episodes with no subtitles at all.
        find="    ? unforcedEnglish.length ? unforcedEnglish : english",
        replace="    ? unforcedEnglish /* mutation: forced is never used */",
        test=T_UI,
        flows=("subtitle track picker",),
        expect="skipping it plays the episode with no subtitles",
        guards="SKYANiME episodes play without subtitles in the SaltyChart player",
    ),
    Mutation(
        name="Hide Not English also hides dubs, unknowns and verdicts without the field",
        path=RANDOMIZE,
        # The dangerous direction: anything short of full subtitles hides. That
        # takes English-dubbed shows off the wheel and, worse, every show whose
        # verdict predates the field or could not be asked - the "never act on
        # couldn't-ask" rule broken through a new door.
        find="    return info.english === 'none' || info.english === 'signsOnly';",
        replace="    return info.english !== 'fullEng'; /* mutation */",
        test=T_UI,
        flows=("hide not english",),
        expect="only none/signsOnly, not-in-library or not-aired may hide",
        guards="Hide Not English empties the wheel of dubs and of every show it has no answer for",
    ),
    Mutation(
        name="the Unwatched hidden count counts the shown ones",
        path=RANDOMIZE,
        find="  $: unwatchedHiddenCount = unwatchedDetailed.filter((it) => it.hidden).length;",
        replace="  $: unwatchedHiddenCount = unwatchedDetailed.filter((it) => !it.hidden).length;",
        test=T_UI,
        flows=("hide not english",),
        expect="counts before hiding read",
        guards="the shown/hidden counts beside Unwatched lie about what the wheel holds",
    ),
    Mutation(
        name="availability verdicts stop saying whether the episode is English",
        path=BACKEND_JF,
        find="      english: episode.english,\n      episodeTitle: episode.title,",
        replace="      episodeTitle: episode.title,",
        test=T_JELLYFIN,
        expect="every fresh verdict must say what its episode offers an English speaker",
        guards="Hide Not English silently does nothing - every verdict reads as unknown",
    ),
    Mutation(
        name="dubs are only counted on episodes with no subtitles",
        path=BACKEND_LIBAUDIT,
        # The tempting shortcut - reuse the subtitle verdict - loses every dub on
        # a dual-audio release with full subtitles, which is exactly what the
        # Anime Dual Audio profile grabs. The Dub column would read 0 for them.
        find="    if (hasEnglishAudio(jf ? jf.streams : null, file)) dubbed++;",
        replace="    if (sub === 'engAudio') dubbed++; /* mutation */",
        test=T_UNIT,
        expect="a dual-audio release with full subtitles lost its dub in the count",
        guards="the English dub column on /admin/sonarr reads 0 for every dual-audio release",
    ),
    Mutation(
        name="the English column counts a signs-only episode as English",
        path=BACKEND_LIBAUDIT,
        # Green must mean every episode can be watched in English. A forced
        # signs track for a dub is not that, and counting it paints a series
        # with a raw-subbed episode green on /admin/sonarr.
        find="  const watchable = a.counts.fullEng + a.counts.engAudio;",
        replace="  const watchable = a.counts.fullEng + a.counts.engAudio + a.counts.signsOnly; /* mutation */",
        test=T_UNIT,
        expect="a signs-only episode counted as English in the column",
        guards="series with signs-only episodes show green in the English column",
    ),
    Mutation(
        name="a failed attempt stays flagged after its show is re-matched",
        path=BACKEND_SONARR_PUSH,
        # The bug as it shipped: "need attention" listed three failures for ids
        # no show used any more, so the badge never cleared after a fix.
        find="    const movedOn = now !== null && now !== row.tvdbId;",
        replace="    const movedOn = false; /* mutation */",
        test=T_UNIT,
        expect="a failure for an id the entry no longer resolves to still needs attention",
        guards="need attention on /admin/sonarr never clears after a corrected match",
    ),
    Mutation(
        name="a downloaded show Jellyfin has never seen is not scanned for",
        path=BACKEND_LIBCHECK,
        # A new show folder has no Jellyfin series to refresh, so only a library
        # scan finds it - without one it stays "not in the library" on Randomize
        # until Jellyfin's 12-hour scan (A Certain Dark Item, 2026-10-10).
        find="    .filter((r) => !r.jellyfinId && (r.audit?.episodes ?? 0) > 0)",
        replace="    .filter((r) => !r.jellyfinId && (r.audit?.episodes ?? 0) > 0 && false) /* mutation */",
        test=T_UNIT,
        expect="a downloaded show Jellyfin has no series for was not flagged for a library scan",
        guards="a newly added show stays unplayable on Randomize until Jellyfin's own scan",
    ),
    Mutation(
        name="a listed sequel is added monitoring season 1",
        path=BACKEND_SONARR,
        # firstSeason on a "Season 2" entry downloads the wrong season.
        find="          monitor: isFirstSeason(entry) ? 'firstSeason' : 'lastSeason',",
        replace="          monitor: 'firstSeason', /* mutation */",
        test=T_UNIT,
        expect="a listed sequel would download season 1 instead of the season that is airing",
        guards="a sequel someone listed downloads its first season instead of the new one",
    ),
    Mutation(
        name="untrusted accounts' lists start Sonarr downloads",
        path=BACKEND_SONARR_ROUTE,
        # Signup is open to anyone. Counting every account's list hands strangers
        # the ability to fill the owner's disk.
        find="      user: { OR: [{ isAdmin: true }, { sonarrTrusted: true }] },",
        replace="      /* mutation: every account counts */",
        test=T_SONARR,
        expect="an untrusted account's list put shows on the auto-add list",
        guards="anyone who signs up can make the server download shows",
    ),
    Mutation(
        name="a rule-skipped show counts as wanted",
        path=BACKEND_ENTRY_STATUS,
        # Needs attention is "something wants it". Counting every skipped sequel,
        # film and ONA floods the queue with shows nobody asked for - the noise
        # that makes a real problem easy to scroll past.
        find="  return !!f.rejectedReason && WANTED_REASONS.has(f.rejectedReason);",
        replace="  return !!f.rejectedReason; /* mutation */",
        test=T_UNIT,
        expect="it must stay out of Needs attention",
        guards="Needs attention fills with sequels and films nobody listed",
    ),
    Mutation(
        name="a missing id far from its premiere reads as broken",
        path=BACKEND_ENTRY_STATUS,
        # Map coverage is ~55% two months out; without the softening the next
        # season reads as half broken for problems that solve themselves.
        find="  const list = findings.map((x) => (waiting && ID_CODES.has(x.code) && x.level !== 'ok'",
        replace="  const list = findings.map((x) => (ID_CODES.has(x.code) && x.level !== 'ok' /* mutation */",
        test=T_UNIT,
        expect="inside the air window a missing id is broken",
        guards="every unaired show with no id yet reads as waiting even inside the "
               "air window, where Sonarr would act now",
    ),
    Mutation(
        name="a failed push is joined to its row by tvdbId only",
        path=BACKEND_SONARR_PUSH,
        # An entry re-matched to "no id" no longer carries the tvdbId its failure
        # was recorded under, so the failure dropped off its row.
        find="    (r) => (anilistId !== null && r.anilistId === anilistId) || (tvdbId !== null && r.tvdbId === tvdbId)",
        replace="    (r) => (tvdbId !== null && r.tvdbId === tvdbId) /* mutation */",
        test=T_UNIT,
        expect="join by AniList id",
        guards="a Sonarr failure vanishes from its show's row once the match changes",
    ),
    Mutation(
        name="/admin/matching ignores what Sonarr knows",
        path=ADMIN_MATCHING,
        # The page loaded nothing from Sonarr, so a rejected TVDB id lived only
        # in a collapsed section of the other page. Pinned on the status check,
        # not the membership one: under this mutant the row falls back to the
        # show's own identity status, and whether THAT keeps it in Needs
        # attention depends on live data. Only the Sonarr report ever says
        # "Sonarr rejected", so the flow reads the status first, under
        # Everything, where the row is listed whatever the data.
        find="          status: sonarrBy.get(s.id)?.status ?? i.status ?? { level: 'ok', code: 'matched', text: '' },",
        replace="          status: i.status ?? { level: 'ok', code: 'matched', text: '' }, /* mutation */",
        test=T_UI,
        flows=("matching shows sonarr problems",),
        expect="the Sonarr rejection is listed without its red status or its reason",
        guards="a TVDB id Sonarr rejected is invisible on the page where it gets fixed",
    ),
    Mutation(
        name="/admin/sonarr opens on a filter that hides shows",
        path=ADMIN_SONARR,
        # The redesign's promise: nothing hidden away by default.
        find="  let chip: Chip = 'all';",
        replace="  let chip: Chip = 'attention'; /* mutation */",
        test=T_UI,
        flows=("sonarr page renders",),
        expect="the default filter must show every show",
        guards="the page opens with most shows filtered out, which is the hidden-away "
               "layout it replaced",
    ),
    Mutation(
        name="the Sonarr report stops asking the library what Randomize asks",
        path=BACKEND_SONARR_ROUTE,
        # The 1:1 with Hide Not English holds because both read the same verdict.
        find="      avail = await availabilityFor(askable);",
        replace="      avail = new Map(); void availabilityFor; /* mutation */",
        test=T_SONARR,
        expect="Randomize would hide",
        guards="/admin/sonarr says a show is fine while Randomize hides it, the "
               "mismatch the owner reported (7 against 4)",
    ),
    Mutation(
        name="an aired show Sonarr never got reads as merely missing",
        path=BACKEND_ENTRY_STATUS,
        # Wanted, aired, not in Sonarr: the show the owner asked to be loud about.
        find="        if (f.wanted && (f.sonarrHeld === false || f.sonarrFiles === 0)) {",
        replace="        if (f.wanted && f.sonarrFiles === 0) { /* mutation */",
        test=T_UNIT,
        expect="must be broken (noVideo)",
        guards="an aired show Sonarr never added reads as a generic library gap with "
               "no hint to press Add now",
    ),
    Mutation(
        name="a signs-only first episode counts as English",
        path=BACKEND_ENTRY_STATUS,
        # Randomize hides signsOnly; the page must call it red too.
        find="    } else if (av.english && MISSING_STATES.has(av.english as SubState) && !uncertainTitleMatch(av)) {",
        # Written as a list lookup so the mutant still type-checks: a bare
        # `=== 'none'` narrows the type and the later `=== 'signsOnly'` becomes
        # TS2367, which fails the compile instead of the test.
        replace="    } else if (['none'].includes(av.english ?? '') && !uncertainTitleMatch(av)) { /* mutation */",
        test=T_UNIT,
        expect="signs-only is not English dialogue",
        guards="a show with only a signs track reads as watchable here while "
               "Randomize hides it",
    ),
    Mutation(
        name="a skyhook answer is reused for the life of the process again",
        path="backend/src/lib/skyhookIdentity.ts",
        # TVDB creates and dates a new season's record days after it was first
        # looked up; a memo that never expires answers "not found" to every retry.
        find="  return hit && _now() - hit.at < SKYHOOK_CACHE_TTL_MS ? hit.value : undefined;",
        replace="  return hit ? hit.value : undefined; /* mutation */",
        test=T_UNIT,
        expect="an expired empty search must be asked again",
        guards="a show TVDB adds after its first lookup stays not-found until a restart",
    ),
    Mutation(
        name="a failed skyhook search reads as nothing found",
        path="backend/src/lib/skyhookIdentity.ts",
        # The TVDB check must not bump a row's retry clock on an outage.
        find="""    return null;
  }
}

/** The show record, or an empty one""",
        replace="""    return []; /* mutation */
  }
}

/** The show record, or an empty one""",
        test=T_UNIT,
        expect="could-not-ask (null), not nothing-found",
        guards="a skyhook outage silently pushes every row it touched back by days",
    ),
    Mutation(
        name="the TVDB check swaps a stored TVDB id for another dated record",
        path=BACKEND_REMOTE,
        # A stored id may already be in Sonarr; a swap orphans it and adds a second series.
        find="    const own = f.records.find((r) => r.tvdbId === f.storedTvdbId);",
        replace="    const own = f.records[0]; /* mutation */",
        test=T_UNIT,
        expect="must never be swapped",
        guards="a show already added to Sonarr is orphaned and a second series added",
    ),
    Mutation(
        name="a TVDB fill keeps the old note beside a matching date",
        path=BACKEND_REMOTE,
        # Pan Dorobou: a TVDB id verified to the day still read `exact title`.
        find="    return { write: true, tvdbId: r.tvdbId, pending: false, note, via: 'date', record: r };",
        replace="    return { write: true, tvdbId: r.tvdbId, pending: false, note: null, via: 'date', record: r }; /* mutation */",
        test=T_UNIT,
        expect="a date fill must always rewrite the note to the date",
        guards="verified rows stay weak and yellow and never reach Sonarr",
    ),
    Mutation(
        name="TVDB's TMDB link is treated as verification",
        path=BACKEND_REMOTE,
        # A link proves two records are one show, not that the show is right.
        find="      write: true, tvdbId: linked.tvdbId, pending: !f.storedDateVerified, note: null, via: 'link', record: linked,",
        replace="      write: true, tvdbId: linked.tvdbId, pending: false, note: null, via: 'link', record: linked, /* mutation */",
        test=T_UNIT,
        expect="it must stay pending",
        guards="a title-only guess becomes settled because TVDB and TMDB agree with each other",
    ),
    Mutation(
        name="the TVDB check writes an exact title the date refutes",
        path=BACKEND_REMOTE,
        # Yu-Gi-Oh! Card Game The Chronicles: exact title, season dates 442 days apart.
        find="      && r.seasonDeltaMs == null && firstDelta(r) == null",
        replace="      /* mutation: dates ignored */",
        test=T_UNIT,
        expect="an exact title a date refutes must not be written",
        guards="a same-named show from another year gets its TVDB id",
    ),
    Mutation(
        name="the TVDB check appends every search result to the candidates again",
        path=BACKEND_REMOTE,
        # Appending turned settled rows into a false "N possible matches".
        find="""  if (i >= 0) {
    list[i] = {
      ...list[i],
      tvdbId: r.tvdbId,""",
        replace="""  if (i >= 99999) { /* mutation */
    list[i] = {
      ...list[i],
      tvdbId: r.tvdbId,""",
        test=T_UNIT,
        expect="must merge into the stored candidate",
        guards="every verified row reads as ambiguous and yellow",
    ),
    Mutation(
        name="a drain lifts retirement in the TVDB check",
        path=BACKEND_REMOTE,
        find="""    const after = retryAfterFor(r.startYear, thisYear);
    if (after === Infinity) return false;""",
        replace="""    const after = retryAfterFor(r.startYear, thisYear); /* mutation: retirement ignored */""",
        test=T_UNIT,
        expect="a drain never lifts retirement",
        guards="every press re-asks years-old shows no source has ever heard of",
    ),
    Mutation(
        name="a drain keeps the TVDB check's daily cap",
        path=BACKEND_REMOTE,
        # Run sweep now never cleared the backlog while this held.
        find="  const batch = opts.force\n",
        replace="  const batch = false /* mutation */\n",
        test=T_UNIT,
        expect="a drain lifts the caps and the cooldowns",
        guards="Run sweep now leaves the TVDB backlog where it was",
    ),
    Mutation(
        name="the community map replaces a dated row it disputes",
        path=BACKEND_REMOTE,
        # Dated films and OVAs where the map names a parent series (given, SHIBOYUGI).
        find="  if (!isDateVerified(ex.note)) return 'clear';",
        replace="  return 'clear'; /* mutation */",
        test=T_UNIT,
        expect="a dated row the map disputes is left alone",
        guards="a correct film or OVA match is thrown away for its parent series",
    ),
    Mutation(
        name="an unverified match is auto-added to Sonarr again",
        path=BACKEND_SONARR,
        find="    if (!identity.confident) {",
        replace="    if (false && !identity.confident) { /* mutation */",
        test=T_UNIT,
        expect="only a confident identity may be auto-added",
        guards="a show matched on title text alone downloads a whole season",
    ),
    Mutation(
        name="an unverified match the rules want drops out of Needs attention",
        path=BACKEND_ENTRY_STATUS,
        find="""  'noUsableTvdbId',
  'unverifiedMatch',""",
        replace="""  'noUsableTvdbId', /* mutation */""",
        test=T_UNIT,
        expect="an unverified match the rules want must be in Needs attention",
        guards="a held-back show waits silently instead of asking for a Confirm",
    ),
    Mutation(
        name="a list's restore tab covers the other list's hide tab on a 320px phone",
        path=RANDOMIZE,
        find="    {#if watchedCollapsed && unwatchedCollapsed}",
        replace="    {#if watchedCollapsed} <!-- mutation -->",
        flows=("phone sidebars reach the wheel",),
        test=T_UI,
        expect="tapping Hide Unwatched list on a 320px phone left a list open",
        guards="on a 320px phone one side list is always open and the wheel "
               "cannot be reached",
    ),
    Mutation(
        name="the wheel's size ignores the docked lists again",
        path=RANDOMIZE,
        find="      --wheel-size: min(var(--area-size), calc(100vw - 39rem - 14px - 2rem));",
        replace="      --wheel-size: var(--area-size); /* mutation */",
        flows=("wheel fits between lists",),
        test=T_UI,
        expect="the wheel slides under the docked lists at 1100x950",
        guards="narrowing a desktop window slides the wheel under the side lists",
    ),
    # -- Randomize's show pane, its ranking and the copy-list panel ----------
    Mutation(
        name="the phone's show sheet stops covering the screen",
        path=RANDOMIZE,
        # Without it the PC pane is squeezed into the wheel area, UNDER the
        # Unwatched list it was opened from (z-40), with every button covered.
        find="    .inline-card { position: fixed; inset: 0; z-index: 60; padding: 0; }",
        replace="    .inline-card { padding: 0; } /* mutation */",
        flows=("phone show sheet",),
        test=T_UI,
        expect="the show sheet does not cover a phone screen",
        guards="a show opened on a phone sits under the list it came from, "
               "with Watch, Hide and Rank it covered",
    ),
    Mutation(
        name="the phone's show sheet keeps the PC grid",
        path=RANDOMIZE,
        # The PC grid gives nicknames 14rem+, which at 375px left the video 95px
        # wide. (The buttons still fit: the phone rule makes them share the row.)
        find="    .pane-grid { display: flex; flex-direction: column; flex: none; }",
        replace="    .pane-grid { flex: none; } /* mutation */",
        flows=("phone show sheet",),
        test=T_UI,
        expect="the video is squeezed on a phone",
        guards="on a phone the video is a thumbnail and Hide Series is cut off "
               "the left edge",
    ),
    Mutation(
        name="many nicknames spill out of the pane on a laptop",
        path=RANDOMIZE,
        # Not scrolling, twelve nicknames spill out of their column - over the
        # buttons and past the pane's clipped edge - and the last ones can never
        # be read. (The buttons themselves stay put: every grid child has
        # `min-height: 0`. Dropping that alone is a no-op, since a scroll
        # container's automatic minimum height is already 0.)
        find="<div class=\"pg-nicks min-h-0 overflow-y-auto text-sm\" data-nickname-col>",
        replace="<div class=\"pg-nicks text-sm\" data-nickname-col>",
        flows=("phone show sheet",),
        test=T_UI,
        expect="the last nicknames cannot be reached on a laptop",
        guards="a show many people have nicknamed spills names over its "
               "buttons on a laptop, and the last ones cannot be read",
    ),
    Mutation(
        name="Rank it closes the pane",
        path=RANDOMIZE,
        find="    placingId = selected.id;\n    // On a PC the rail sits beside",
        replace="    placingId = selected.id; showModal = false; // mutation\n    // On a PC the rail sits beside",
        flows=("pane replaces the wheel",),
        test=T_UI,
        expect="Rank it closed the pane",
        guards="ranking a show mid-episode ends the episode",
    ),
    Mutation(
        name="Enter on a focused list row also ranks a show",
        path=RANDOMIZE,
        find="    if (e.defaultPrevented || target?.closest?.('button, a, input, select, textarea, [role=\"button\"]')) return;",
        replace="    void target; // mutation: no focus guard",
        flows=("pane replaces the wheel",),
        test=T_UI,
        expect="Enter on an Unwatched row ranked a show",
        guards="a keyboard user opening a show from the list marks it watched "
               "without ever seeing it",
    ),
    Mutation(
        name="opening another show keeps the last one being placed",
        path=RANDOMIZE,
        find="    if (placingId != null && placingId !== id) placingId = null;",
        replace="    if (false && placingId != null && placingId !== id) placingId = null; // mutation",
        flows=("pane replaces the wheel",),
        test=T_UI,
        expect="opening another show kept the last one's placement",
        guards="the next show has no Rank it, and its arrows move the previous "
               "show around the rail",
    ),
    Mutation(
        name="opening another show mid-episode starts its episode unasked",
        path=RANDOMIZE,
        find="    closePlayer();\n    endPlacementUnless(id);",
        replace="    endPlacementUnless(id); // mutation: player flag kept",
        flows=("pane replaces the wheel",),
        test=T_UI,
        expect="opening another show started its episode unasked",
        guards="clicking another show in the list starts a transcode nobody "
               "pressed Watch for",
    ),
    Mutation(
        name="an unmounted player no longer stops its transcode",
        path=PLAYER,
        # The pane's X, another show, Spin again, a season change - every way
        # out of an episode ends here. Jellyfin's ffmpeg otherwise writes the
        # whole episode to the transcode cache, which once filled the disk.
        find="    // out on a box that is also serving everyone else.\n    stopSession(playSessionId);\n  });",
        replace="    // out on a box that is also serving everyone else.\n    /* mutation: no stop */\n  });",
        flows=("pane replaces the wheel",),
        test=T_UI,
        expect="mid-episode did not stop the old transcode",
        guards="every episode left behind keeps an ffmpeg encoding to disk",
    ),
    Mutation(
        name="a dragged show lands one place off its drop line",
        path=RANKING_EXPANDED,
        find="  $: dropTo = lineAt ? lineAt.i + (lineAt.after ? 1 : 0) : -1;",
        replace="  $: dropTo = lineAt ? lineAt.i : -1; // mutation",
        flows=("expanded ranking",),
        test=T_UI,
        expect="the dragged show landed in the wrong place",
        guards="a show dropped below a line lands above it",
    ),
    Mutation(
        name="\"put it last\" puts the show second to last",
        path=RANKING_EXPANDED,
        find="            style=\"grid-row: span {listRows - (n % listRows)}\"\n"
             "            on:pointerenter={() => (hoverIdx = n)}\n"
             "            on:pointerleave={() => { if (hoverIdx === n) hoverIdx = -1; }}\n"
             "            on:click={(e) => clickItem(e, n)}></div>",
        replace="            style=\"grid-row: span {listRows - (n % listRows)}\"\n"
                "            on:pointerenter={() => (hoverIdx = n)}\n"
                "            on:pointerleave={() => { if (hoverIdx === n) hoverIdx = -1; }}\n"
                "            on:click={(e) => clickItem(e, n - 1)}></div>",
        flows=("expanded ranking",),
        test=T_UI,
        expect="\"put it last\" did not put the show last",
        guards="the worst show of the season can never be ranked last",
    ),
    Mutation(
        name="the expanded ranking forgets its view",
        path=RANKING_EXPANDED,
        find="    try { localStorage.setItem(viewKey, v); } catch",
        replace="    try { void viewKey; /* mutation */ } catch",
        flows=("expanded ranking",),
        test=T_UI,
        expect="the expanded ranking forgot the Posters view on reload",
        guards="the group's chosen view resets to List on every visit",
    ),
    Mutation(
        name="Randomize saves every rank move at once",
        path=RANDOMIZE,
        # The queue's own rules are unit tests (frontend/tests/saveQueue.test.ts);
        # this pins Randomize using it.
        find="    if ($authToken) rankSaves.queue({ season, year, ids: idOrder });",
        replace="    if ($authToken) void sendRankSave({ season, year, ids: idOrder }); /* mutation: no queue */",
        flows=("expanded ranking",),
        test=T_UI,
        expect="rank saves, not 1",
        guards="production allows 120 requests/min per IP, shared by the group on "
               "one connection; a held arrow key outruns it, and two saves in flight "
               "can land in either order",
    ),
    Mutation(
        name="double-clicking a wheel slice opens the mirrored slice",
        path=RANDOMIZE,
        find="    const screenDeg = (Math.atan2(dx, -dy) * 180) / Math.PI;",
        replace="    const screenDeg = (Math.atan2(-dx, -dy) * 180) / Math.PI; // mutation",
        flows=("slice double-click",),
        test=T_UI,
        expect="- a different show",
        guards="double-clicking a slice opens some other show, which looks "
               "like it worked",
    ),
    Mutation(
        name="Copy list overwrites a list made in another tab",
        path=COPY_PANEL,
        # PUT /api/list replaces the whole season.
        find="      if (mine.length) {",
        replace="      if (false && mine.length) { // mutation",
        flows=("copy list",),
        test=T_UI,
        expect="Copy overwrote a list made since the panel opened",
        guards="a list ranked on another device is wiped by a copy",
    ),
    Mutation(
        name="the options panel covers Copy list on a laptop",
        path=RANDOMIZE,
        # Found by the 2026-10-20 exploratory pass: centred in the whole area,
        # the copy card's right side sat under the options panel (z-30).
        find='        <div class="relative z-[31] w-full xl:pr-52">',
        replace='        <div class="w-full"><!-- mutation -->',
        flows=("copy list",),
        test=T_UI,
        expect="Copy list is covered on a 1366x768 laptop",
        guards="on a laptop the button that does the copy cannot be clicked",
    ),
    Mutation(
        name="the copy panel grows past the window instead of scrolling",
        path=COPY_PANEL,
        find="  .copy-card { max-height: calc(var(--area-size, 70vh) - 2rem); }",
        replace="  .copy-card { max-height: none; } /* mutation */",
        flows=("copy list",),
        test=T_UI,
        expect="Copy list is below the fold on a 1366x768 laptop",
        guards="with many accounts the Copy list button is off the bottom of "
               "the screen",
    ),
    Mutation(
        name="the arrows stop placing a show while its episode plays",
        path=RANDOMIZE,
        find="  if (showPlayer && placingId != null && (e.key === 'ArrowUp' || e.key === 'ArrowDown')",
        replace="  if (false && showPlayer && placingId != null && (e.key === 'ArrowUp' || e.key === 'ArrowDown')",
        flows=("pane replaces the wheel",),
        test=T_UI,
        expect="the arrows did not move the show being placed while its episode plays",
        guards="the rail says to use the arrows, and they do nothing until the "
               "episode is closed",
    ),
    Mutation(
        name="opening a show leaves the Unwatched list open behind it",
        path=RANDOMIZE,
        # Every way of opening a show closes the lists (the owner's rule). A
        # spin always did; a list row and a wheel slice did not.
        find="  $: if (showModal) closeListsForShow();",
        replace="  $: if (false && showModal) closeListsForShow();",
        flows=("slice double-click",),
        test=T_UI,
        expect="opening a show from the Unwatched list left the list open behind it",
        guards="a show opened without a spin sits beside an open list",
    ),
    Mutation(
        name="on a phone the drawers stay open behind the show",
        path=RANDOMIZE,
        find="      unwatchedCollapsed = true;\n      watchedCollapsed = true;\n    }\n  }",
        replace="      void 0; // mutation\n    }\n  }",
        flows=("phone show sheet",),
        test=T_UI,
        expect="opening a show left the Unwatched list open behind it on a phone",
        guards="closing the sheet on a phone lands back on a list instead of the "
               "wheel",
    ),
    Mutation(
        name="the expanded ranking leaves the Unwatched list open",
        path=RANDOMIZE,
        find="    closeListsForShow();\n    rankExpanded = true;",
        replace="    rankExpanded = true; // mutation",
        flows=("expanded ranking",),
        test=T_UI,
        expect="opening the expanded ranking left the Unwatched list open behind it",
        guards="the ranking overlay covers a list that is still open and "
               "clickable through its edge",
    ),
    Mutation(
        name="Watch is the full button over the poster on a phone",
        path=RANDOMIZE,
        # The owner's call: on a phone Watch is a round play button, so the
        # poster - how a show is recognised - is not hidden behind the full one.
        find="    const sync = () => (isPhone = mq.matches);",
        replace="    const sync = () => (isPhone = false && mq.matches);",
        flows=("phone show sheet",),
        test=T_UI,
        expect="Watch is a big button over the poster on a phone",
        guards="on a phone the Watch button hides most of the poster",
    ),
    Mutation(
        name="Rank it on a phone leaves the Watched list shut",
        path=RANDOMIZE,
        # The owner's ask: placing on a phone in one motion, not close the
        # show, open the list and find the show by hand.
        find="      unwatchedCollapsed = true;\n      watchedCollapsed = false;\n    }",
        replace="      unwatchedCollapsed = true;\n    } // mutation",
        flows=("phone show sheet",),
        test=T_UI,
        expect="Rank it on a phone did not open the Watched list over the show",
        guards="placing a show on a phone means closing it and finding it in the "
               "list by hand",
    ),
    Mutation(
        name="the Watched drawer opens under the phone's show sheet",
        path=RANDOMIZE,
        find="    .over-show { z-index: 65; }",
        replace="    .over-show { z-index: 40; } /* mutation */",
        flows=("phone show sheet",),
        test=T_UI,
        expect="Rank it on a phone did not open the Watched list over the show",
        guards="Rank it opens the list where nobody can see or reach it",
    ),
    Mutation(
        name="copy list repeats a show two accounts both ranked",
        path=COPY_LIB,
        find="    const fresh = list.entries.map((e) => e.mediaId).filter((id) => !seen.has(id));",
        replace="    const fresh = list.entries.map((e) => e.mediaId); // mutation",
        test=T_FE_UNIT,
        # Not the test's name: node prints "# Subtest: <name>" for every test,
        # passing or not, so a name would match a red run for any reason.
        expect="a later account offered a show an earlier list already holds",
        guards="the copied wheel holds the same show twice",
    ),
    Mutation(
        name="copy list saves an unticked account's shows",
        path=COPY_LIB,
        find="    if (excluded.has(list.user)) continue;",
        replace="    if (false && excluded.has(list.user)) continue; // mutation",
        test=T_FE_UNIT,
        expect="an unticked account's shows were saved anyway",
        guards="unticking an account in the copy panel does nothing",
    ),
    Mutation(
        name="a reorder lands one place below where it was dropped",
        path=RANK_LIB,
        find="  const dest = from < to ? to - 1 : to;",
        replace="  const dest = to; // mutation",
        test=T_FE_UNIT,
        expect="a show moved down landed ON the target index instead of in front of it",
        guards="every downward move in the rail and the expanded ranking lands "
               "one place too low",
    ),
    Mutation(
        name="a click-to-add lands one row below the clicked show",
        path=RANK_LIB,
        find="  return [...list.slice(0, at), item, ...list.slice(at)];",
        replace="  return [...list.slice(0, at + 1), item, ...list.slice(at + 1)]; // mutation",
        test=T_FE_UNIT,
        expect="a click-to-add did not land in front of the clicked row",
        guards="Home's pop-up adds a show in front of the My List row you click; "
               "off by one it lands behind it and nobody reports that as a bug",
    ),
    Mutation(
        name="the wheel area shrinks with the wheel, taking the lists with it",
        path=RANDOMIZE,
        find='style="min-height: var(--area-size);">',
        replace='style="min-height: var(--wheel-size);"><!-- mutation -->',
        flows=("wheel fits between lists",),
        test=T_UI,
        expect="the docked lists got shorter when only the width shrank",
        guards="narrowing a desktop window shrinks both side lists",
    ),
    Mutation(
        name="the options panel's fold is not remembered",
        path=RANDOMIZE,
        find="      localStorage.setItem(OPTIONS_COLLAPSED_KEY, optionsCollapsed ? '1' : '0');",
        replace="      /* mutation: fold not stored */",
        flows=("options panel collapse",),
        test=T_UI,
        expect="the options panel unfolded itself on reload",
        guards="the folded panel reappears over the wheel on every visit",
    ),
    Mutation(
        name="the options panel's top row stops folding it",
        path=RANDOMIZE,
        find="        on:click={toggleOptionsCollapsed}",
        # The comment goes INSIDE the braces: after them it is markup, the
        # component stops compiling, and the flow dies on a timeout instead.
        replace="        on:click={() => { /* mutation */ }}",
        flows=("options panel collapse",),
        test=T_UI,
        expect="did not fold it",
        guards="the panel beside the wheel can no longer be folded away",
    ),
    Mutation(
        name="the stream proxy forwards any Jellyfin path with the server's key",
        path=BACKEND_JF,
        # Found 2026-10-13: a fresh signup read /Auth/Keys through this route.
        find="  if (!STREAM_PATH.test(tail) || tail.includes('..')) {",
        replace="  if (false) { /* mutation: no path allowlist */",
        test=T_JELLYFIN,
        expect="the proxy is forwarding non-stream paths",
        guards="any account reads every Jellyfin API key, the user list and the server config",
    ),
    Mutation(
        name="the ?token= routes ignore tokenVersion",
        path=BACKEND_JF,
        find="  const check = await checkToken(token);\n  if (!check.ok) {",
        replace=("  const check = await checkToken(token);\n"
                 "  if (!check.ok && check.error === 'Session expired') return true; /* mutation */\n"
                 "  if (!check.ok) {"),
        test=T_ACCTSEC,
        expect="still accepts a token minted before the password change",
        guards="a session a password reset was meant to end keeps streaming for 7 days",
    ),
    Mutation(
        name="/status gates the admin shell on ADMIN_USER_ID again",
        path=BACKEND_JF,
        find="  const isAdmin = !!req.user?.isAdmin;",
        replace="  const isAdmin = req.userId === 1; /* mutation: the bootstrap id */",
        test=T_ACCTSEC,
        expect="the admin pages would stay locked",
        guards="a promoted admin sees no admin pages; a demoted one still does",
    ),
    Mutation(
        name="a viewer pick may overwrite an admin's unconfirmed override",
        path=BACKEND_IDENTITY,
        find="  return grade !== 'confirmed' && grade !== 'adminOverride';",
        replace="  return grade !== 'confirmed'; /* mutation */",
        test=T_UNIT,
        expect="an unconfirmed admin override is a human decision a viewer must not replace",
        guards="any logged-in account silently replaces an admin's saved match",
    ),
    Mutation(
        name="My List's sidebar only resolves the season's own grid",
        path="frontend/src/pages/Home.svelte",
        find="      const a = shownById.get(w.mediaId);",
        replace="      const a = anime.find((x) => x.id === w.mediaId); /* mutation */",
        flows=("leftover survives sidebar edit",),
        test=T_UI,
        expect="is on the list but not in the sidebar",
        guards="a show added from Leftovers vanishes from My List's sidebar",
    ),
    Mutation(
        name="a sidebar save drops the entries the sidebar did not draw",
        path="frontend/src/pages/Home.svelte",
        find="        watchList = mergeSidebarUpdate(watchList, e.detail);",
        replace="        watchList = e.detail; /* mutation */",
        flows=("leftover survives sidebar edit",),
        test=T_UI,
        expect="could not draw the Leftovers",
        guards="any reorder or rename while a grid is loading or failed deletes list entries",
    ),
    Mutation(
        name="a My List read that fails is not shown",
        path="frontend/src/pages/Home.svelte",
        find="      if (!listLanded) listError = 'load';",
        replace="      /* mutation */",
        flows=("list load failure visible",),
        test=T_UI,
        expect="My List failed to load and the page says nothing",
        guards="an unloaded list looks empty and every sidebar edit is silently dropped",
    ),
    Mutation(
        name="a My List save that fails is not shown",
        path="frontend/src/pages/Home.svelte",
        find="      console.error('[Home] saveList failed', err);\n"
             "      listError = 'save';",
        replace="      console.error('[Home] saveList failed', err); /* mutation */",
        flows=("list load failure visible",),
        test=T_UI,
        expect="a My List save failed and the page says nothing",
        guards="an edit shows on screen but never reached the server, with no sign of it",
    ),
    Mutation(
        name="an options GET for a previous identity is applied anyway",
        path="frontend/src/stores/options.ts",
        # Both checks: either one alone discards the stale response.
        find="      if (gen !== authGen) return;\n      if (res.ok)",
        replace="      if (res.ok) /* mutation */",
        also=[("    if (gen !== authGen) return;\n\n    if (resolved)",
               "    /* mutation */\n\n    if (resolved)")],
        flows=("options auth races",),
        test=T_UI,
        expect="the previous account's options reached a logged-out guest",
        guards="a logout mid-login shows the guest the last account's options, and an "
               "account switch can write one user's options onto another's row",
    ),
    Mutation(
        name="a debounced options save is dropped on logout",
        path="frontend/src/stores/options.ts",
        find="      pendingSave?.();\n",
        replace="      /* mutation */\n",
        flows=("options auth races",),
        test=T_UI,
        expect="a theme change made just before logging out was never saved",
        guards="an option changed in the last half-second before Logout is silently lost",
    ),
    Mutation(
        name="a rejected async handler is never answered again",
        path="backend/src/index.ts",
        find="import './lib/asyncErrors';",
        replace="/* mutation: import './lib/asyncErrors'; */",
        test=T_NEGATIVE,
        expect="a rejected async handler is never answered",
        guards="any throw outside a handler's try leaves the request hanging until the client gives up",
    ),
    Mutation(
        name="PUT /api/list accepts a null item",
        path=BACKEND_LIST,
        find="    if (typeof it !== 'number' && (it === null || typeof it !== 'object')) {",
        replace="    if (false) { /* mutation */",
        test=T_NEGATIVE,
        expect="items:[null] -> expected 400",
        guards="a malformed list save is a 500 (or, before asyncErrors, a hang) instead of a 400",
    ),
    Mutation(
        name="/api/anime forwards any format to AniList",
        path="backend/src/routes/anime.ts",
        find="  if (format && !ANILIST_FORMATS.has(String(format).toUpperCase())) {",
        replace="  if (false) { /* mutation */",
        test=T_NEGATIVE,
        expect="an unvalidated format reaches AniList",
        guards="junk ?format= values spend the shared AniList budget and grow the persisted backoff map",
    ),
    Mutation(
        name="the public post-watch list sorts unranked shows first",
        path="backend/src/routes/publicList.ts",
        find="          { watchedRank: { sort: 'asc', nulls: 'last' } },",
        replace="          { watchedRank: 'asc' }, /* mutation: SQLite NULLs first */",
        test=T_SMOKE,
        expect="must sort last, not first",
        guards="Compare shows a just-watched show at the top of one column and the bottom of the other",
    ),
    Mutation(
        name="the download-path alerts ignore YouTube's toggle on /admin/status",
        path="backend/src/lib/subtitleAlerts.ts",
        find="    if (deps.service && !alertsEnabledFor(settings, deps.service.id, deps.service.kind)) {",
        # Blanks the toggles rather than the condition: `if (false)` or
        # `&& false` stop the block's uses of `deps.service` from narrowing, the
        # file no longer compiles, and that reads as SURVIVED, not caught.
        replace=("    if (deps.service && !alertsEnabledFor({ ...settings, perService: {} },"
                 " deps.service.id, 'down')) { /* mutation: toggles ignored */"),
        test=T_UNIT,
        expect="switching a service off must stop its alerts",
        guards="switching YouTube's alerts off on /admin/status still mails every download-path break",
    ),
    Mutation(
        name="the crash backstop logs the raw error object",
        path="backend/src/lib/safeError.ts",
        find="  return [head || '(error with no message)', frames].filter(Boolean).join('\\n');",
        replace="  return require('util').inspect(err); /* mutation: serialises config.headers */",
        test=T_UNIT,
        expect="the API key must never reach a log line",
        guards="an escaped axios error prints the Jellyfin or Sonarr key into the backend log",
    ),
    Mutation(
        name="scheduled maintenance stops holding the outage mail",
        path="backend/src/lib/upstreamHealth.ts",
        # 2026-10-18: the quarterly appdata backup stopped Jellyfin 05:52-06:30
        # and mailed "Jellyfin is not responding" for a planned stop. Ignoring
        # the window puts that mail back.
        find="  const crossed = due && !inMaintenanceNow;",
        replace="  const crossed = due;  /* mutation: maintenance ignored */",
        test=T_UNIT,
        expect="no mail inside the window",
        guards="every quarterly backup mailing a false Jellyfin outage",
    ),
    Mutation(
        name="the maintenance window is read in the container's clock",
        path="backend/src/lib/alertSettings.ts",
        # The container runs in UTC and the server's crontab in local time, so
        # reading the cron in UTC opens the window five or six hours early and
        # holds mail for an outage the backup does not explain.
        find="      timeZone, hourCycle: 'h23', weekday: 'short',",
        replace="      timeZone: 'UTC', hourCycle: 'h23', weekday: 'short',  /* mutation: container clock */",
        test=T_UNIT,
        expect="the window is read in its own zone",
        guards="the window opening at the wrong hour, holding real outage mail and "
               "letting the backup's own stop mail anyway",
    ),
    Mutation(
        name="health writes overlap again",
        path="backend/src/lib/upstreamHealth.ts",
        # 2026-10-21: two records of one AniList failure both read the row
        # before either saved, so both crossed and the owner got the outage
        # mail twice in one minute. Offline, against a throwaway SQLite file.
        find="  return serialized(() => recordNow(id, ok, detail));",
        replace="  return recordNow(id, ok, detail); /* mutation: writes overlap */",
        test=T_UNIT,
        expect="two failures arriving together must announce the outage once",
        guards="every outage mailing once per concurrent failure - three for a season's three-page wave",
    ),
    Mutation(
        name="the AniList probe's fetch records its own result too",
        path="backend/src/routes/anime.ts",
        # The probe runner records every probe once; letting fetchAniListPage
        # record as well counts each probe twice - "10 failures in a row" that
        # were 5 - and was the other half of the double mail.
        find="      {}, 1, { record: false });",
        replace="      {}, 1); /* mutation: the probe's fetch records too */",
        test=T_UNIT,
        expect="the probe's own fetch recorded the failure",
        guards="every AniList probe counting twice in the health record",
    ),
    Mutation(
        name="Options stops loading the account when it opens",
        path="frontend/src/components/OptionsModal.svelte",
        # The Account section renders only once loadAccount() answers. This call
        # left with an unrelated control once, and the section was gone for
        # every user with nothing failing.
        find="    if ($authToken) loadAccount();\n    if (accountRequested) {",
        replace="    /* mutation */\n    if (accountRequested) {",
        flows=("options account section",),
        test=T_UI,
        expect="Options opened without the Account section",
        guards="nobody can add a recovery email or change their password from Options",
    ),
    Mutation(
        name="the batch scripts' season list comes back empty",
        path="backend/scripts/translate_stream.py",
        find="            return data if isinstance(data, list) else []",
        replace="            return []  # mutation",
        test=T_SEASONSRC,
        expect="the same entries, in the same order",
        guards="the subtitle batches translate nothing, reporting an empty season",
    ),
    Mutation(
        name="a Sonarr retry stores 1 attempt again",
        path="backend/src/lib/sonarrPush.ts",
        find="  return (prior?.attempts ?? 0) + 1;",
        replace="  return 1; /* mutation */",
        test=T_UNIT,
        expect="instead of counting to 3",
        guards="a show failing to add every day reads as tried once",
    ),
    Mutation(
        name="the skyhook probe records through its client too",
        path="backend/src/lib/skyhookIdentity.ts",
        # The probe loop records the result once, with its status. Recording in
        # the client as well counted each failed check twice, and the loop's
        # record then wiped the client's 403.
        find="encodeURIComponent(term)}`, { record: false });",
        replace="encodeURIComponent(term)}`); /* mutation */",
        test=T_UNIT,
        expect="each check is recorded twice",
        guards="a skyhook outage confirmed at twice the real failure count, without "
               "the 403 that names a block",
    ),
    Mutation(
        name="testSonarr drops the HTTP status",
        path="backend/src/lib/sonarrApi.ts",
        find="    return { ok: false, error: sonarrErrorInfo(err), ...(typeof status === 'number' ? { status } : {}) };",
        replace="    return { ok: false, error: sonarrErrorInfo(err) }; /* mutation */",
        test=T_UNIT,
        expect="came back without its 401",
        guards="a refused Sonarr key shows on /admin/status with no status code",
    ),
    Mutation(
        name="a fresh saved film index is refetched on every restart",
        path="backend/src/lib/jellyfinFilmIndex.ts",
        find="            ? { byTmdb: saved.byTmdb, expires: saved.at + FILM_TTL_MS }",
        replace="            ? { byTmdb: saved.byTmdb, expires: 0 } /* mutation */",
        test=T_UNIT,
        expect="was refetched on restart",
        guards="every restart re-lists the whole film library from Jellyfin",
    ),
    Mutation(
        name="a later series sharing a TVDB id wins the index",
        path="backend/src/lib/animeMatch.ts",
        find="    if (s.tvdbId && !byTvdb.has(String(s.tvdbId))) byTvdb.set(String(s.tvdbId), s);",
        replace="    if (s.tvdbId) byTvdb.set(String(s.tvdbId), s); /* mutation */",
        test=T_UNIT,
        expect="replaced the first",
        guards="the admin lookup names a different series than the one Watch plays",
    ),
    Mutation(
        name="alert recipients get their own looser address check",
        path="backend/src/lib/alertSettings.ts",
        find="  return v.length <= MAX_ADDRESS_LEN && looksLikeEmail(v);",
        replace="  return v.length <= MAX_ADDRESS_LEN && v.includes('@'); /* mutation */",
        test=T_UNIT,
        expect="the account email check rejects",
        guards="the alert list stores addresses the account email box refuses",
    ),
    Mutation(
        name="Rank it saves its order outside the move queue again",
        path="frontend/src/pages/Randomize.svelte",
        # Sent around the queue, Rank it's order can land before a move's save
        # that is still out, and the move's older order then wins.
        find="          rankSaves.queue({ season, year, ids: idOrder });\n          await rankSaves.flush();",
        replace="          await sendRankSave({ season, year, ids: idOrder }); /* mutation */",
        flows=("rank it keeps a move",),
        test=T_UI,
        expect="two watched shows share a rank on the server",
        guards="a Watched move made just before Rank it is undone on the next reload",
    ),
    Mutation(
        name="the no-match row on /admin/users spans a fixed 8 columns again",
        path="frontend/src/pages/AdminUsers.svelte",
        find="<td colspan={COLUMNS.length + 4} class=",
        replace="<td colspan=\"8\" class=",
        flows=("admin users page",),
        test=T_UI,
        expect="the 'No account matches' row spans",
        guards="the empty-filter row stops a column short of the table",
    ),
    Mutation(
        name="clearing Compare's second user keeps their rows",
        path="frontend/src/pages/Compare.svelte",
        find="      listB = null;\n      otherLoading = false;\n      return;",
        replace="      /* mutation */\n      otherLoading = false;\n      return;",
        flows=("compare 2 users",),
        test=T_UI,
        expect="rank after the second user was cleared",
        guards="after clearing the second user, Compare keeps showing their ranks",
    ),
    Mutation(
        name="the film list is asked for without the playback account",
        path="backend/src/lib/jellyfinFilmIndex.ts",
        find="      ...(userId ? { userId } : {}),\n      includeItemTypes: [BaseItemKind.Movie],",
        replace="      includeItemTypes: [BaseItemKind.Movie], /* mutation */",
        test=T_UNIT,
        expect="fetched without the playback account",
        guards="films Jellyfin lists as collection folders go missing from the index",
    ),
    Mutation(
        name="Run now covers the next calendar season, not the one the site shows",
        path="backend/src/lib/batchSchedule.ts",
        find="  const next = getNextSeasonInfo(now);",
        replace="  const next = upcomingSeason(now); /* mutation: always the next calendar season */",
        test=T_UNIT,
        expect="mid-October Run now picked a season the site does not show yet",
        guards="from mid-October a hand-started batch translates winter while the site shows fall",
    ),
    Mutation(
        name="Run now leaves the season to the script again",
        path="backend/src/routes/translate.ts",
        # The mutant passes a season the backend rejects (400 from /api/anime,
        # before any AniList call), on a dry run: nothing leaves the process.
        find="    : displayedSeason(new Date());",
        replace="    : { season: 'auto', year: 0 }; /* mutation */",
        test=T_UI,
        flows=("subtitle batch button",),
        expect="Run now started",
        guards="the page names a season the run does not cover",
    ),
    Mutation(
        name="a hand-run batch covers the next calendar season",
        path="backend/scripts/batch_translate.py",
        find="    if (starts - now).total_seconds() / 86400 <= LOOKAHEAD_DAYS:",
        replace="    if True:  # mutation: always the next calendar season",
        test=T_LOOKAHEAD,
        expect="batch script covers the wrong season",
        guards="a batch started without --season translates a season the site does not show",
    ),
    Mutation(
        name="the batch lets spin-offs through again",
        path="backend/scripts/batch_translate.py",
        find='SEQUEL_RELATIONS = {"SEQUEL", "PREQUEL", "SIDE_STORY", "SPIN_OFF", "SPINOFF"}',
        replace='SEQUEL_RELATIONS = {"SEQUEL", "PREQUEL", "SIDE_STORY", "SPINOFF"}  # mutation',
        test=T_FILTERS,
        expect="a spin-off was translated as a standalone show",
        guards="the batch spends downloads on spin-offs /admin/subtitles says it skips",
    ),
    Mutation(
        name="Hide Not English acts on a prefix title match",
        path="frontend/src/pages/Randomize.svelte",
        find="    if (info.matchedBy === 'title' && info.titleTier !== 0) return false;",
        replace="    /* mutation: prefix title matches are trusted */",
        test=T_UI,
        flows=("hide not english",),
        expect="Hide Not English hid an unconfirmed title match",
        guards="a show is hidden on the subtitle verdict of what may be a different series",
    ),
    Mutation(
        name="/admin/sonarr counts a prefix title match as not watchable",
        path="backend/src/lib/entryStatus.ts",
        find="  if (uncertainTitleMatch(av)) return null;",
        replace="  /* mutation: prefix title matches are trusted */",
        test=T_UNIT,
        expect="a prefix title match may be the wrong series",
        guards="the admin count of what Randomize hides stops matching what it hides",
    ),
    Mutation(
        name="/admin/sonarr marks a prefix title match red for English",
        path="backend/src/lib/entryStatus.ts",
        find="MISSING_STATES.has(av.english as SubState) && !uncertainTitleMatch(av)) {",
        replace="MISSING_STATES.has(av.english as SubState)) { /* mutation */",
        test=T_UNIT,
        expect="a prefix title match was marked noEnglish",
        guards="a row reads red although Randomize keeps the show",
    ),
    Mutation(
        name="Home stops recognising AniList's spin-off spelling",
        path="frontend/src/lib/relations.ts",
        find="  SPIN_OFF: 'Spin-off',",
        replace="  /* mutation: SPIN_OFF unrecognised */",
        test=T_FE_UNIT,
        expect="AniList sends SPIN_OFF and the grid did not recognise it",
        guards="spin-offs lose their badge and Hide sequels keeps them",
    ),
]


# Grouped by the file each row edits, so the audit stops bouncing between the
# backend and frontend dev servers - every switch back to a backend file costs a
# ts-node-dev restart. Enforced by sorting rather than by hand-ordering the list
# above, so adding a row in the wrong place cannot quietly undo it. Sorting by
# path also puts all `backend/` rows first, which is where the restarts are.
MUTATIONS.sort(key=lambda m: m.path)


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True)


def dirty_paths() -> list[str]:
    """Repo-relative paths with uncommitted changes.

    Do NOT strip the output. Porcelain lines are `XY PATH`, and an unstaged
    modification is `" M path"` - a leading space. Stripping the whole blob
    removes it from the *first* line only, so `l[3:]` then eats a character of
    that path: `backend/...` became `ackend/...`, matched nothing, and the
    dirty-tree guard silently stopped protecting whichever file sorted first.
    That is not hypothetical - it reverted uncommitted work in
    `backend/src/routes/jellyfin.ts` on the run that found this.
    """
    out = git("status", "--porcelain").stdout
    paths = []
    for line in out.splitlines():
        if len(line) < 4:
            continue
        path = line[3:]
        # Renames read `R  old -> new`; the new name is the one on disk.
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        paths.append(path.strip('"'))
    return paths


def apply(m: Mutation) -> bool:
    """Edit every site this mutation names. All-or-nothing.

    Nothing is written until every anchor has been located, because a partial
    application is the worst outcome available: the code is broken in one place,
    intact in another, and the run reports on a state nobody described.
    """
    edits: dict[str, str] = {}

    src = (REPO / m.path).read_text(encoding="utf-8")
    if m.find not in src:
        return False
    src = src.replace(m.find, m.replace, 1)
    for find, replace in m.also:
        if find not in src:
            return False
        src = src.replace(find, replace, 1)
    edits[m.path] = src

    for path, find, replace in m.extra:
        text = edits.get(path) or (REPO / path).read_text(encoding="utf-8")
        if find not in text:
            return False
        edits[path] = text.replace(find, replace, 1)

    for path, text in edits.items():
        (REPO / path).write_text(text, encoding="utf-8", newline="")
    return True


def _healthy() -> bool:
    try:
        import urllib.request
        with urllib.request.urlopen("http://localhost:3000/api/health", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


#: Time for ts-node-dev's watcher to notice a write. Measured at ~0.5 s; this
#: is generous because the audit is running tests at the same time.
WATCHER_GRACE_S = 2.0
#: Consecutive healthy polls required before calling it settled.
STABLE_POLLS = 3

#: How many consecutive timeouts mean the backend is DEAD rather than slow.
#:
#: Each row waits twice - once after apply, once after revert - so a single
#: genuinely slow row produces two. Three means the next row is failing too,
#: which is no longer transient. Measured on the run that motivated this: the
#: backend died at row 34 and every backend row after it reported
#: `WRONG REASON: backend unreachable`, so the run spent ~20 more minutes
#: manufacturing ~50 coverage holes that did not exist. At 3 it stops two rows
#: in.
MAX_CONSECUTIVE_WEDGES = 3
_consecutive_wedges = 0
#: Set once the abort has been decided. `restore()` waits for the backend too,
#: and it runs from a `finally`, so without this the abort raises a SECOND time
#: from inside that finally - which replaces the original exception with a copy
#: of itself and waits another 90s on a server already known to be gone.
_aborting = False


def wait_for_backend(timeout: float = 90.0) -> None:
    """Block until ts-node-dev has finished reloading and is serving again.

    A fixed sleep is a guess, and it was wrong in both directions: editing a
    backend file restarts the process and so does reverting it, so a row could
    start testing while the previous row's revert was still booting. Rows then
    failed with no FAIL line at all and were counted as coverage holes.

    Watching for a *new PID* was the obvious fix and it is wrong. Measured: on
    apply the PID changes within 0.5 s, but on a revert that lands while the
    first restart is still in flight, ts-node-dev folds both writes into one
    cycle and the PID never changes again. Waiting for a second change then
    burns the whole timeout and proceeds anyway - which is how an audit run
    reported 7/14 with `test_jellyfin` exiting in one second against a backend
    that was not up.

    So this asks the question that actually matters - "is it serving?" - rather
    than a proxy for it. The grace period matters as much as the polling: without
    it we sample the *old* process, get a 200 immediately, and conclude all is
    well before the restart has even begun.
    """
    global _consecutive_wedges, _aborting
    # The abort is already in flight; cleanup still needs its `git checkout --`,
    # but not another 90s wait on a server we know is gone.
    if _aborting:
        return
    time.sleep(WATCHER_GRACE_S)
    deadline = time.time() + timeout
    healthy_in_a_row = 0
    while time.time() < deadline:
        healthy_in_a_row = healthy_in_a_row + 1 if _healthy() else 0
        if healthy_in_a_row >= STABLE_POLLS:
            _consecutive_wedges = 0
            return
        time.sleep(0.5)

    # One timeout does NOT abort: a backend that came back slowly is a finding
    # the row's own test reports far more usefully than a crash here would.
    _consecutive_wedges += 1
    print(f"      (warning: backend did not come back within {timeout:.0f}s "
          f"- the next result may be unreliable)", flush=True)

    # Several in a row is a different thing entirely - the server is gone, not
    # slow, and every remaining row would be graded against nothing. That run
    # does not produce weak evidence, it produces CONFIDENT WRONG evidence: a
    # wall of `WRONG REASON: backend unreachable` that reads like a coverage
    # catastrophe. Stopping is the honest outcome, and `finally` still restores
    # every mutated file on the way out.
    if _consecutive_wedges >= MAX_CONSECUTIVE_WEDGES:
        _aborting = True
        raise SystemExit(
            f"\nABORTING: the backend has not answered for "
            f"{_consecutive_wedges} consecutive waits (~"
            f"{_consecutive_wedges * timeout / 60:.0f} min).\n"
            f"It is down, not slow, so every remaining row would report "
            f"WRONG REASON against a dead server.\n"
            f"Mutated files are restored. Fix the backend "
            f"(`npm run dev` in backend/, check for a wedged ts-node-dev pair) "
            f"and re-run.")


#: Tests that read the mutated file off disk and compile it themselves, never
#: talking to :3000. `npm run test:unit` is node --test over the .test.ts files;
#: the replay is pure and makes zero HTTP calls (asserted: no requests import).
OFFLINE_TESTS = (T_UNIT, T_FE_UNIT, T_REPLAY, T_YTGUARD, T_VERDICT, T_LOOKAHEAD, T_FILTERS)


def _is_offline(m: Mutation) -> bool:
    return any(m.test is t for t in OFFLINE_TESTS)


#: Set when a backend file was written or reverted and nobody waited for
#: ts-node-dev to come back. The wait is not skipped, it is DEFERRED to the next
#: row whose test actually needs the server - which is what makes it safe.
#:
#: Measured: 30 of 74 rows run an offline test against a backend file, and each
#: was paying ~7 s (a wait after apply and another after revert) for a restart
#: nothing in that row would ever read - 3.4 min of a 47 min audit. Skipping the
#: wait outright would be the old bug back (a row testing against a backend
#: that is still booting), hence the flag rather than a plain early return.
_backend_pending = False


def settle_after_edit(m: Mutation) -> None:
    """Wait for whichever dev server this row's TEST is about to talk to."""
    global _backend_pending
    edits_backend = any(p.startswith("backend/") for p in m.paths)
    if _is_offline(m):
        # Nothing this row runs reads the dev server, so the restart it just
        # triggered is somebody else's problem - recorded, not waited on.
        if edits_backend:
            _backend_pending = True
        return
    if not m.settle:
        return
    # `_backend_pending` matters even for a frontend-only mutation: a UI flow
    # talks to :3000 whatever file the row edited, so an offline row's deferred
    # restart has to be collected here or it lands mid-test.
    if edits_backend or _backend_pending:
        wait_for_backend()
        _backend_pending = False
    else:
        # Vite HMR keeps the same process and reloads far quicker than a
        # ts-node-dev restart, so a short sleep is honest here.
        time.sleep(m.settle)


def restore(m: Mutation, wait: bool = True) -> None:
    """Put every file this mutation touched back. `wait` is False for cleanup.

    Mid-run the wait is load-bearing - it stops one row's revert bleeding into
    the next row's test. In the final sweep nothing runs afterwards, so waiting
    there only adds a settle per file to the end of every audit.
    """
    global _backend_pending
    git("checkout", "--", *m.paths)
    if not any(p.startswith("backend/") for p in m.paths):
        # A frontend revert needs Vite to see it before the next row edits the
        # same file. Without this wait, the next CSS-only row on Randomize
        # (row 243 then 244) was served the CLEAN file and SURVIVED every time
        # through the audit, while caught by the same flow run alone.
        if wait and m.settle and not _is_offline(m):
            time.sleep(m.settle)
        return
    if wait and m.settle and not _is_offline(m):
        wait_for_backend()
    else:
        _backend_pending = True


def _describe(m: Mutation) -> str:
    """What this row is actually running, short enough for the status bar.

    The heartbeat used to read `test running 100s...`, which answers neither
    question a reader has at that moment: what is taking 100 seconds, and is
    100 the elapsed time or a limit. A player row legitimately sits there for
    two minutes doing real transcodes; a UI flow at 100 s is stuck.
    """
    if m.test is T_UNIT:
        return "backend unit suite"
    if m.test is T_FE_UNIT:
        return "frontend unit suite"
    if m.test is T_JELLYFIN:
        return "jellyfin, 13 live steps"
    if m.test is T_REPLAY:
        return "match replay (offline)"
    if m.test is T_NEGATIVE:
        return "api negative paths"
    if m.test is T_UI:
        return f"ui flow {m.flows[0]!r}" if m.flows else "ui, ALL flows (no `flows=` on this row)"
    if "test_player.py" in " ".join(m.test):
        steps = m.test[-1] if "--only-steps" in m.test else "all"
        return f"player, steps {steps} (real transcodes)"
    return Path(m.test[-1]).name


def run_test(m: Mutation, ctx: str = "") -> tuple[bool, str]:
    """True when the test PASSED (i.e. the mutation went unnoticed).

    The child's output is a diagnostic to scan afterwards, never progress to
    show - but a silent 110s child is a frozen status line (the status bar
    shows the last line of output, and a UI-suite row prints nothing for two
    minutes). So the child writes to a temp file and a heartbeat ticks here,
    carrying the row context because a bare "still running" is meaningless as
    the one visible line.
    """
    cwd = REPO / "backend" if m.test is T_UNIT else REPO
    cmd = list(m.test)
    if m.flows:
        cmd += ["--only-flows", ",".join(m.flows)]
    what = _describe(m)
    shell = sys.platform == "win32" and m.test[0] in ("npm", "npx")
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as sink:
        p = subprocess.Popen(cmd, cwd=cwd, stdout=sink, stderr=subprocess.STDOUT,
                             shell=shell, encoding="utf-8", errors="replace")
        t0 = time.time()
        while True:
            try:
                rc = p.wait(timeout=20)
                break
            except subprocess.TimeoutExpired:
                elapsed = time.time() - t0
                if elapsed > 900:
                    p.kill()
                    p.wait()
                    return False, "TIMED OUT"
                say(f"{ctx} {what} - {elapsed:.0f}s elapsed")
        sink.seek(0)
        return rc == 0, sink.read()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="run selected mutations by number: 3, or 3,7,12")
    ap.add_argument("--list", action="store_true", help="show the table and exit")
    args = ap.parse_args()

    if args.list:
        for i, m in enumerate(MUTATIONS, 1):
            say(f"{i:>2}. {m.name}\n     guards: {m.guards}")
        return 0

    # A mutation is reverted with `git checkout --`, which would also throw away
    # uncommitted work in the same file. Refuse rather than risk it.
    #
    # A LIST, not one number: the documented workflow is "--only N for the
    # affected rows" after touching code a row anchors to, and a change that
    # lands across several modules affects dozens. One row per invocation meant
    # re-warming the season cache and re-checking the tree for each, so the
    # practical choice became "one row or all of them". Validate before indexing -
    # the single-int version raised IndexError on an out-of-range number
    # before its own bounds check ran.
    chosen = MUTATIONS
    # The row NUMBERS behind `chosen`, so a partial run can still say which row
    # it is on. `--only` used to be printed verbatim in place of the number,
    # which was fine while it took one value and turned every progress line of
    # a multi-row run into `[1,2,3,4,55,61,.../74]` - unreadable in the one-line
    # status bar those labels exist for.
    chosen_nums = list(range(1, len(MUTATIONS) + 1))
    if args.only:
        try:
            idxs = [int(x) for x in args.only.split(",") if x.strip()]
        except ValueError:
            say("--only takes numbers: 3, or 3,7,12")
            return 2
        bad = [i for i in idxs if not (1 <= i <= len(MUTATIONS))]
        if bad or not idxs:
            say(f"--only must be 1..{len(MUTATIONS)} (got {bad or 'nothing'})")
            return 2
        chosen = [MUTATIONS[i - 1] for i in idxs]
        chosen_nums = idxs

    # Only the files this run will actually revert. Checking every row's target
    # blocked `--only 9` because some unrelated file had edits in it, which is a
    # guard being unhelpful rather than safe.
    dirty = dirty_paths()
    targets = {p for m in chosen for p in m.paths}
    clash = sorted(targets & set(dirty))
    if clash:
        say("Refusing to run: these files have uncommitted changes and would be "
            "reverted by this audit -")
        for c in clash:
            say(f"   {c}")
        say("\nCommit or stash them first.")
        return 2

    say(f"Mutation audit - {len(chosen)} mutation(s), each must be CAUGHT by its test")
    say("Servers must be running, same as the suite this audits.\n")

    # The run times itself so nobody has to estimate. Both docs carried a
    # figure for years - ~35 min in CLAUDE.md, ~118 min in the tests README -
    # and neither had ever been measured; one was true at 18 rows and the other
    # was arithmetic. A number a tool prints about itself cannot go stale.
    run_started = time.time()
    survived: list[str] = []
    # Warm before touching anything. The audit restarts the backend twice per
    # row, and a stale season key would re-fetch on the first request after each
    # restart - dozens of cold AniList fetches across a run, which is what kept
    # tripping the 30/min limit and made rows fail for reasons unrelated to the
    # invariant they were testing.
    #
    # INVARIANT: the audit's whole runtime must fit inside the season-cache TTL
    # (6 h, routes/anime.ts), because this warm happens ONCE. The runtime grows
    # every time a row is added, and this assumption has already broken
    # silently: 18 rows (~35 min) fit the old 1 h TTL, 57 rows (~90 min) did
    # not, and the last half hour of that run fired a stale background refresh
    # per restart into AniList's shared ~30/min budget - nothing failed, the
    # run just quietly became a 429 storm. Live tests must never provoke a 429;
    # the 429/backoff *logic* is unit-tested in anilistRateLimit without
    # touching the network. If the audit ever approaches the TTL, raise the
    # TTL case for re-warming here rather than letting it ride.
    _, warm_failed = warm_cache.warm()
    if warm_failed:
        # An audit against a missing season is worse than no audit: every row
        # would go red for the wrong reason, and rows that genuinely aren't
        # guarded would be indistinguishable from rows whose test never got to
        # run. That is precisely the "red is not the same as covered" mistake
        # this tool exists to detect, so it must not commit it itself.
        say(f"Refusing to run: {warm_failed} season key(s) could not be fetched, "
            f"so every row would fail for a reason unrelated to its invariant.")
        return 1

    skipped: list[str] = []
    try:
        for pos, (n, m) in enumerate(zip(chosen_nums, chosen), 1):
            # Every line below carries this: the status bar shows exactly one
            # line, and "caught in 112s" with no row number tells a reader
            # nothing about where the run is. A partial run needs both - which
            # row this is, and how far through the selection.
            ctx = (f"[{n}/{len(MUTATIONS)}]" if len(chosen) == len(MUTATIONS)
                   else f"[{n}/{len(MUTATIONS)} - {pos} of {len(chosen)}]")
            say(f"{ctx} {m.name}")
            if not apply(m):
                say(f"      {ctx} SKIP - anchor text not found; the code moved, update this row\n")
                skipped.append(m.name)
                continue
            try:
                settle_after_edit(m)
                t0 = time.time()
                passed, out = run_test(m, ctx)
            finally:
                restore(m)
            took = time.time() - t0
            if passed:
                say(f"      {ctx} SURVIVED in {took:.0f}s - nothing caught it")
                say(f"      would ship: {m.guards}\n")
                survived.append(m.name)
            elif m.expect and m.expect.lower() not in out.lower():
                # Red is not the same as covered, and conflating the two is the
                # exact mistake this audit exists to catch: a leaked credential
                # once turned a test red with the message "video never advanced"
                # - a real failure pointing at the wrong subsystem, which nobody
                # would have traced back. If no assertion names this invariant,
                # it is still a hole, however red the run looks.
                why = next((l for l in out.splitlines() if "FAIL" in l), "").strip()
                # Distinguish "the test asserted something else" from "the test
                # never got to assert at all". Both used to print
                # `(no FAIL line)`, which reads like a coverage hole and hides a
                # broken harness - five player rows were reported as holes for a
                # week because `--only-steps` skipped a step they depended on and
                # the run died on an UnboundLocalError.
                if not why and "Traceback (most recent call last)" in out:
                    crash = next((l.strip() for l in reversed(out.splitlines())
                                  if l.strip() and not l.startswith((" ", "\t"))), "")
                    why = f"CRASHED before asserting - {crash[:100]}"
                say(f"      {ctx} WRONG REASON in {took:.0f}s - red, but not because of "
                    f"this invariant")
                say(f"      expected to see: {m.expect!r}")
                say(f"      actually failed: {why[:140] or '(no FAIL line)'}")
                say(f"      still unguarded: {m.guards}\n")
                survived.append(f"{m.name}  [red for an unrelated reason]")
            else:
                hit = next((l for l in out.splitlines()
                            if m.expect.lower() in l.lower()), "").strip()
                say(f"      {ctx} caught in {took:.0f}s - {hit[:130]}\n")
    finally:
        # Belt and braces: restore what this run touched, including on Ctrl-C.
        #
        # `chosen`, NOT `MUTATIONS`. This looped over every row once, so a
        # `--only 1` run ran `git checkout --` across all thirteen target files
        # and destroyed uncommitted work in two of them that the run never even
        # touched. The dirty-tree check above is scoped to `chosen`; if this is
        # ever widened again, that guard silently stops covering it.
        for m in chosen:
            # No wait: nothing runs after this sweep, and waiting here added a
            # full settle per backend file to the end of every audit.
            restore(m, wait=False)

    total = len(chosen) - len(skipped)
    mins = (time.time() - run_started) / 60
    say(f"Done: {total - len(survived)}/{total} caught"
        + (f", {len(skipped)} skipped" if skipped else "")
        + f" - {len(chosen)} row(s) in {mins:.0f} min"
        + (" (full run)" if len(chosen) == len(MUTATIONS) else ""))
    if len(chosen) == len(MUTATIONS):
        # The only figure either doc should quote, and it re-measures itself
        # every time - see the note at run_started.
        say(f"   Quote this for a full audit: {len(chosen)} rows, {mins:.0f} min, "
            f"measured {datetime.date.today().isoformat()}.")
    for s in survived:
        say(f"   COVERAGE HOLE: {s}")
    return 1 if survived else 0


if __name__ == "__main__":
    sys.exit(main())
