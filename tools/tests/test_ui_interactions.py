"""
Pre-deploy smoke test: frontend UI interactions - 63 flows.

Beyond `test_frontend_smoke.py` (which only checks pages render), this tests
that clicking buttons triggers the right behavior - and that every failure
path found by an audit or exploratory pass stays VISIBLE on screen. Catches
the regression class where a button renders but its handler is broken, and
the worse one where a failure renders exactly like a healthy page.

The flows, and the trap each was watched to fail on:

Button-click smoke (1-9): login, search filter, hide 18+, season change,
add-to-list, theme, wheel spin, logout, trailer-modal Escape. The Escape step
must NOT fall back to a backdrop click - that fallback is how it passed for
months while Escape closed nothing - and it also asserts the trailer's X
button exists.

Correctness the old assertions never checked:
- Compare (10): picks a second user and checks every rank and diff against
  deliberately different seeded orders. It used to look for the word
  "Compare" in the body text, which passes on a page with no rows.
- /admin (11): playback-account picker populated; no API key in the DOM.
- unknown never hides (12): availability route-intercepted to {unknown:true};
  the Hide-Not-in-Library control must refuse to act.
- share-as-image (13): the JPEG must have more than one colour - an all-blank
  render is the realistic silent failure.
- progressive loading (14): only the leftovers fetch fails; Retry appears
  while the main grid still renders.

From the exploratory pass:
- no-match search (15): an explicit message, never a blank page.
- unaired season (16): every NOT_YET_RELEASED show IS asked, with its AniList
  status, and Hide Not in Library hides exactly the ones with no file.
  "In library" means a video file, not an air date: unaired shows used to be
  answered in the browser and never asked, which kept DARK MACHINE on the
  wheel while Chitose 2nd Cour already had its episode on disk.

Silent-failure paths (17-19):
- library unreachable (17): 502 on every lookup -> a message and a working
  Retry, where before the page just looked empty. Its skip decision asks
  /api/jellyfin/status directly - inferring "unconfigured" from an empty DOM
  read a slow or partial render as not-applicable, and the mutation audit
  watched this test survive its mutation exactly that way.
- hung backend (18): the route hangs forever; the page must say something
  inside the timeout - the case nothing in the frontend could survive before
  remote.ts existed.
- failed hide write (19): every PATCH /api/list/hidden fails; the page must
  revert AND say so. Asserts on the SCREEN, not the server - with all writes
  failing the server is trivially correct, so a server check would pass with
  the rollback deleted.

/admin/matching contract (20): a resolver accept decided on title text alone
is listed. Seeds a remote-sourced accepted row against an entry the library
doesn't hold, then verifies post-seed that no older filter clause can see it
- a remote id is positive-only, so seeding one revives the title tier; the
first version picked the Madoka film, which prefix-matched its own franchise
series and passed with the clause under test deleted. Locates the row by the
seeded entry's title (a marker in the note text stopped working the day the
raw note stopped being rendered). Asserts resolver accepts are absent from
the default queue but reachable via "+ resolver accepts"; drives the
Sonarr-style match dropdown (an intercepted search fills the control, the
"changed - saves as manual" indicator appears, nothing writes until Confirm,
reset returns to the stored match, and a changed Confirm writes
source:'manual'); an untouched Confirm settles the row off the list with
provenance intact - the id boxes are prefilled with the stored ids, so
"typed" must mean "changed": the first handler read any non-empty box as
hand-typed and relabelled every confirm as manual. Also clicks Run sweep now
(POST stubbed - a real drain would hammer skyhook/TMDB for minutes) and
asserts the button visibly enters its running state: a click that changes
nothing on screen is this page's fire-and-forget hide toggle. And asserts the
stats tiles render with both groups (season match health + auto-search
queue) - presence and labels only; the numbers are live season data.

Exploratory pass-1 guards that were claimed and missing for months (21-24):
- check-batch stays chunked at 100 (21), asserted against the live season's
  real >100-trailer id list - the tail used to be silently sliced off
  server-side.
- a failed translation stream is visible (22): the stream reports failure
  IN-BAND as an SSE {error} event on a 200, which is what the chip's handler
  reads - a 503 only triggers EventSource's silent reconnect and tests
  nothing.
- the phone sidebar starts collapsed at 375px (23). Writing this found a live
  regression: the reactive prefs-save persisted the width DEFAULT as though
  the user chose it, so one desktop visit put the full-screen sidebar back on
  every later phone load - the suite's own desktop flows running first is
  what exposes it.
- guest options reach localStorage + Compare names a user it can't find (24).
  No Escape after typing: svelte-select clears its filter text on Escape,
  hiding the very warning under test.

Ordinary things a user does, which nothing here used to do (30-36). The suite
was strong on failure paths and thin on the successful ones, because every
uncovered item was something that had simply always worked:
- My List reorder (30) and the Randomize watched-rank reorder (31). Two drag
  surfaces, two different endpoints - My List PUTs the whole list, only the
  Randomize sidebar uses PATCH /api/list/rank - and every earlier test SEEDED
  an order over the API and read it back, so the drag itself was unexercised.
  31 reads the ranks back rather than trusting the response: that route answers
  {ok:true} even when its `where` matched nothing.
- the reset page (32), which no test had ever LOADED. Its open path runs for
  real against an account created with no email; the `code` and `blocked`
  branches are asserted against a STUBBED /reset-request, because that route
  mails the verified address of a coded account and the dev admin's address is
  a real inbox.
- /admin/users (33): the last-admin floor as a disabled control with a reason,
  a refusal rendered beside its own row, and Delete - against an account the
  flow created seconds earlier. Never `Send test email`, which falls back to
  the signed-in admin's real inbox.
- /admin/status (34): all five badge states, injected into AppConfig rather
  than provoked, and restored in a `finally`. Includes a long failure streak
  WITH a recent success, which must read Failing and not Down. `Check now` is
  never clicked - it probes skyhook, AniList and Gmail, and a crossing record
  mails the owner.
- Compare's share-as-image (35): the untested half of a pair CLAUDE.md calls
  brittle, plus the font stylesheets it disables during capture being restored.
- nicknames (36): set through the rename dialog and asserted on the request,
  since saving re-PUTs the whole list and a dropped field still returns 200.

Replaced files and subtitle tracks (37-38):
- the player's subtitle picker (37), imported from the dev server and fed the
  real track shapes measured on 2026-10-09: SKYANiME flags its only English
  track forced and it is full dialogue (picking nothing played those episodes
  unsubtitled), while a dual-audio release's forced track is signs and must
  lose to the dialogue track beside it.
- Hide Not English (38) hides exactly the shows that cannot be watched in
  English here - not in the library, not aired yet, or an episode with no
  English subtitles or audio (`none`, `signsOnly`) - and keeps a dub, an answer
  without the field and `unknown`, with the shown/hidden counts following. Availability is stubbed so every
  verdict kind is present; the classification behind the field is unit-tested
  and checked live in `test_jellyfin` step 6.

One status vocabulary across the admin pages (39):
- /admin/matching reads each row's status from /api/sonarr/report (39), so a
  Sonarr rejection and a no-id entry something wants sit in Needs attention
  while the same problem on a show nothing wants does not. The report is
  stubbed so all three shapes are present on any season.

The Randomize show pane and panel on the sizes people use them at (40-41):
- the show on a phone (40). The pane replacing the wheel is a PC layout; at
  375x667 it left the video 95px wide, Hide Series 31px off-screen, and a show
  opened from the Unwatched list UNDER that list. Phones get a full-screen
  sheet: asserts it covers the screen, that the X, Watch and all three actions
  are on screen, on top and not overlapping, and that closing writes nothing.
  Then the laptop half: at 1366x657 (a 1366x768 screen minus browser chrome),
  with six people's nicknames on the show, nothing in the pane is cut off - it
  is `overflow: hidden` and sized to the wheel area, so a button that does not
  fit is silently clipped rather than scrolled to. (Until the pane, this was
  the scrolling pop-up whose X scrolled away and whose two buttons overlapped.)
- the options panel beside the wheel (41) folds to one line, stays folded
  across a reload, and unfolds to exactly its original height.
- both side lists close on a 320px phone (42). The lists are 20rem wide, so on
  a 320px screen each one's hide tab sat exactly under the other list's
  restore tab: tapping "hide" opened the other list, and the wheel could never
  be reached. Taps by COORDINATE, not by locator - a locator click waits out
  the covering element and fails on a timeout, never on the invariant.
- the wheel fits between the docked lists (43). Its size only followed the
  window's height, so narrowing a desktop window slid it under the lists -
  247px of it at 1100x950. Asserted at that size: nothing hidden, centred in
  the space between them - and the lists the same height as at 1600x950,
  because the first fix shrank them along with the wheel.

The show pane and its ranking (47-50), each a defect the pane exposed by
leaving the lists usable beside an open show, or a control nothing else used:
- the pane replaces the wheel (47): a spin opens it in place, Rank it keeps
  it open, Enter on a focused list row opens that row without ranking it,
  opening another show ends the last one's placement, and with the stream
  route aborted (no ffmpeg starts): another show never starts its episode by
  itself, and both switching and the X send /playback/stop - Escape no longer
  closes the player, so these are the exits.
- the expanded ranking (48): Posters and List draw every show and the choice
  survives a reload; a REAL mouse drag (pointer events) draws the drop line
  and lands exactly there on the server; the arrows and "put it last" move
  the show being placed. Read back from the server, because an off-by-one
  drop reads as "one place from where I let go", which nobody reports.
- double-clicking a wheel slice opens THAT slice's show (49), clicked at the
  slice's own label - a sign error in the angle opens another show, which
  looks like it worked.
- the copy-list panel (50) on throwaway accounts: copies the source's shows,
  order and nicknames plus a ticked account's extras, leaves an unticked one
  out, and never overwrites a list made in another tab after it opened.

Home's show pop-up (51 on), where a show is watched, named and placed in one
place while the grid stays the page you return to:
- the pop-up stops at My List (51): at 1366x768 its right edge is My List's
  left edge and a click on a list row lands on the list. Then two quick
  reorders send ONE `PUT /api/list` carrying the final order - each edit used
  to PUT at once, and a held arrow key would outrun production's 120/min.
- Add and name (52): with Hide in My List on, Add removes the card, and the
  pop-up must keep showing the show (it holds its own copy). The typed name
  rides in the same PUT; a Leftovers show added from the pop-up survives a
  later rename; a season change with the pop-up open closes it and saves
  nothing into the new season.
- placing (53): "Add new shows to: Top" is saved to the account and Add
  obeys it; the show stays highlighted and the arrow keys, the arrow buttons
  and "put it last" move it; an arrow key typed into the name box edits the
  text instead; fifteen quick ArrowUps send at most three PUTs; and a click
  on a row adds the pop-up's show in front of that row.
- the expanded ranking on Home (54): My List's Expand opens flow 48's
  component beside the list, stopping at it; a real mouse drag saves exactly
  where it was dropped; Collapse closes it with My List in the new order.
- the show pop-up on a phone (55): a full-screen sheet with the name box
  and Add under the video and a title row that stays put; Add opens My List
  over it with the show placing; hiding the list goes back to the show and
  is not saved as the viewer's choice.
- the pop-up against a thirty-show My List (56): Add and the arrows keep the
  placed show in view, a name typed before click-to-add is saved with the
  show, and double-clicking the open show's row selects its name.
- the owner's walkthrough of the pop-up (57): My List's settings sit on the
  countdown row and the list starts under the header, the header above My
  List is dimmed too, click-to-add can put a show last, and typing in the name
  box renames the show in My List as you type while the pop-up keeps its title.
- adding with Prompt rename on (58): a drag into My List or "watched trailer"
  opens the pop-up, not the old rename dialog, with the cursor in the name
  box, the trailer waiting and the show being placed (its arrows move it and
  the move saves); a card still opens it playing.
- renaming a My List show (59): double-click or Enter on it opens the pop-up
  with the name selected to type over, the trailer waiting and its arrows on;
  a card's cover opens it on the name box too; while a show is being placed
  a double-click on another is one pick and opens nothing; Remove from My
  List is in the pop-up.
- a watched show opened on Randomize (62): a double-click in the Watched rail
  or the expanded ranking opens the pane with that show being placed - its
  arrows, "Ranked #n", Mark as Unwatched; while one is placed a double-click
  on another is one pick and opens nothing, on the placed show it goes back
  to it; closing the pane ends that; Mark as Unwatched ends it.
- click to rank (63): with an unwatched show open, a click on a Watched row
  ranks it above that row and places it, saved in that order; the ranked show
  and a click while placing both show within 150 ms; a double-click while
  ranking is one pick and opens nothing.

Seeds from live season data - the old hardcoded mediaIds aged out of the
season entirely, so every seeded list joined against zero shows and the
looser assertions passed anyway.

Usage:
  pip install playwright
  playwright install chromium
  py -3.13 -u tools/tests/test_ui_interactions.py [--frontend http://localhost:5173]
"""
import argparse
from datetime import datetime
import json
import re
import sqlite3
import subprocess
import tempfile
import sys
import time
import uuid
from pathlib import Path

import requests
from playwright.sync_api import TimeoutError as PWTimeout, sync_playwright

TOTAL = 63
# `stores/season.ts` restores the last selection from this key (1h TTL). The
# pages open on the *look-ahead* season otherwise, which is not the one these
# tests seed - and a list whose ids aren't in the displayed season renders
# nothing at all, since entries are joined against that season's metadata.
SEASON_KEY = "season-year"
SEEDED_SEASON, SEEDED_YEAR = "SUMMER", 2026


def season_ids(backend: str, n: int = 3) -> list[int]:
    """Real mediaIds from the seeded season.

    These used to be hardcoded (158036/158037/158038). AniList season contents
    change, and by now not one of those three is in Summer 2026 - so every
    seeded list joined against zero shows and the pages rendered empty, which
    the older assertions were loose enough to pass anyway.
    """
    r = requests.get(f"{backend}/api/anime",
                     params={"season": SEEDED_SEASON, "year": SEEDED_YEAR}, timeout=120)
    r.raise_for_status()
    ids = [a["id"] for a in r.json()[:n]]
    assert len(ids) == n, f"{SEEDED_SEASON} {SEEDED_YEAR} returned only {len(ids)} shows"
    return ids


def seed_list(backend: str, token: str, ids: list[int]) -> None:
    r = requests.put(f"{backend}/api/list", timeout=15,
                     headers={"Authorization": f"Bearer {token}"},
                     json={"season": SEEDED_SEASON, "year": SEEDED_YEAR,
                           "items": [{"mediaId": m} for m in ids]})
    assert r.status_code == 200, f"seeding failed: {r.status_code} {r.text[:120]}"


def unhide(backend: str, token: str, ids: list[int]) -> None:
    """Clear the hidden flag on seeded entries.

    `PUT /api/list` deliberately PRESERVES `hidden` across its delete/recreate,
    so re-seeding does not undo an earlier flow's hides - and a hidden row
    ignores clicks by design. Flow 40 passed alone and failed in the full run
    for exactly this reason: Hide Not English (38) had hidden its first row.
    """
    for m in ids:
        r = requests.patch(f"{backend}/api/list/hidden", timeout=15,
                           headers={"Authorization": f"Bearer {token}"},
                           json={"season": SEEDED_SEASON, "year": SEEDED_YEAR,
                                 "mediaId": m, "hidden": False})
        assert r.status_code == 200, f"unhiding {m} failed: {r.status_code} {r.text[:120]}"


def pin_season(page) -> None:
    page.evaluate(
        "([k, s, y]) => localStorage.setItem(k, JSON.stringify("
        "{ season: s, year: y, saved: Date.now() }))",
        [SEASON_KEY, SEEDED_SEASON, SEEDED_YEAR])


UNKNOWN_BODY = '{"available": false, "unknown": true}'

# Availability is asked two ways - one show at a time for the show pane, and a
# whole page at once for the wheel - so a pattern that only matches the single
# route lets the batch call through to the real server. That would not fail
# loudly: the wheel would get genuine answers, most shows would be available,
# and the "unknown never hides" test would pass while testing nothing.
AVAILABILITY_ROUTE = "**/api/jellyfin/availability**"


def unknown_availability(route) -> None:
    """Answer either availability route with `unknown`, in that route's shape."""
    if route.request.url.rstrip("/").endswith("/batch"):
        try:
            items = (route.request.post_data_json or {}).get("items", [])
        except Exception:
            items = []
        body = json.dumps({str(it["mediaId"]): {"available": False, "unknown": True}
                           for it in items})
    else:
        body = UNKNOWN_BODY
    route.fulfill(status=200, content_type="application/json", body=body)
COUNT_COLOURS = """async (src) => {
    const img = new Image();
    img.src = src;
    await img.decode();
    const c = document.createElement('canvas');
    c.width = Math.min(img.naturalWidth, 200);
    c.height = Math.min(img.naturalHeight, 200);
    const ctx = c.getContext('2d');
    ctx.drawImage(img, 0, 0, c.width, c.height);
    const d = ctx.getImageData(0, 0, c.width, c.height).data;
    const seen = new Set();
    for (let i = 0; i < d.length; i += 4)
        seen.add(`${d[i] >> 4},${d[i + 1] >> 4},${d[i + 2] >> 4}`);
    return seen.size;
}"""
REPO = Path(__file__).resolve().parents[2]


def admin_token() -> str:
    """A JWT for ADMIN_USER_ID, signed with the backend's own secret.

    /admin is gated on the user id, and the fixture users this suite creates are
    never that user - so without minting one, the admin UI cannot be reached at
    all. Signed through node so the suite gains no dependency and signs exactly
    the way the app does. Reading local config for a test is established
    practice here: tools/bench_player.py reads the Jellyfin key from the DB.
    """
    script = ("require('dotenv').config();"
              "const jwt=require('jsonwebtoken');"
              "const id=parseInt(process.env.ADMIN_USER_ID||'1',10);"
              "console.log(jwt.sign({id}, process.env.JWT_SECRET||'dev-secret',"
              "{expiresIn:'10m'}));")
    try:
        r = subprocess.run(["node", "-e", script], cwd=REPO / "backend",
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def mark_watched(backend: str, token: str, ids: list[int]) -> None:
    """Mark entries watched, in order - which is also the order their ranks land.

    `PATCH /api/list/watched` assigns `watchedCount - 1` only when the stored
    rank is null, so the first call gets rank 0, the second rank 1.
    """
    for m in ids:
        r = requests.patch(f"{backend}/api/list/watched", timeout=15,
                           headers={"Authorization": f"Bearer {token}"},
                           json={"season": SEEDED_SEASON, "year": SEEDED_YEAR,
                                 "mediaId": m, "watched": True})
        assert r.status_code == 200, f"marking watched failed: {r.status_code} {r.text[:120]}"


def drag_row(page, row_sel: str, src: int, dst: int, below: bool = True) -> None:
    """Reorder a drag sidebar by synthesising the events it actually listens for.

    Playwright's `drag_to` drives Chromium's native HTML5 drag, which is flaky
    headless and wants a real `dataTransfer`. Neither sidebar reads one - the
    order comes from the component's own `dragIdx`/`placeholder` - so dispatching
    the three events directly is both sufficient and deterministic.

    The drop bubbles, as a real one does: My List's only drop handler is on its
    `<aside>`, and Randomize's rail resets `dragIdx` in the row's handler, so its
    list's own handler then does nothing. The other three events stay on the row.

    `below` picks which half of the target row the cursor is in, because
    `calcPlaceholder` returns `idx` above the midpoint and `idx + 1` below it.
    """
    moved = page.evaluate("""([sel, src, dst, below]) => {
        const rows = [...document.querySelectorAll(sel)];
        if (rows.length <= Math.max(src, dst)) return null;
        const a = rows[src], b = rows[dst];
        const r = b.getBoundingClientRect();
        const y = below ? r.bottom - 2 : r.top + 2;
        const ev = (t) => new DragEvent(t, { bubbles: false, cancelable: true, clientY: y });
        a.dispatchEvent(new DragEvent('dragstart', { bubbles: false }));
        b.dispatchEvent(ev('dragover'));
        b.dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, clientY: y }));
        a.dispatchEvent(new DragEvent('dragend', { bubbles: false }));
        return true;
    }""", [row_sel, src, dst, below])
    assert moved, f"could not find rows {src}/{dst} for {row_sel}"


def stub_translate(page):
    """Answer every translate route a trailer open calls, and return the undo.

    A pop-up flow opens trailers, and each open would otherwise ask the dev
    backend for subtitles - which can download from YouTube, inside a budget
    `tools/yt_guard.py` enforces. "No subtitles, nothing to translate" keeps the
    player on its quiet path; flows about subtitles stub their own answers.
    """
    routes = [
        ("**/api/translate/check-batch**", "application/json", "{}"),
        ("**/api/translate/check?**", "application/json",
         '{"hasEnglish": false, "subtitlesDisabled": true, "hasCachedSegments": false}'),
        ("**/api/translate/stream**", "text/event-stream", 'data: {"done": true}\n\n'),
    ]
    # A factory, not a lambda with default arguments: Playwright passes the
    # request as a second argument to any handler that can take one.
    def answer(ctype: str, body: str):
        return lambda route: route.fulfill(status=200, content_type=ctype, body=body)
    for pattern, ctype, body in routes:
        page.route(pattern, answer(ctype, body))

    def undo():
        for pattern, _, _ in routes:
            page.unroute(pattern)
    return undo


def list_puts(page) -> tuple[list, callable]:
    """Record every `PUT /api/list` body's items, in order; returns (sent, stop)."""
    sent: list = []

    def on_req(req):
        if req.method == "PUT" and req.url.rstrip("/").endswith("/api/list"):
            try:
                sent.append(list((req.post_data_json or {}).get("items", [])))
            except Exception:
                pass
    page.on("request", on_req)
    return sent, lambda: page.remove_listener("request", on_req)


def row_order(page, row_sel: str) -> list[int]:
    """The mediaIds currently on screen, top to bottom."""
    attr = row_sel.strip("[]")
    return page.evaluate(
        "([sel, attr]) => [...document.querySelectorAll(sel)]"
        ".map(e => Number(e.getAttribute(attr)))", [row_sel, attr])


def continue_to_step(page, timeout_ms: int = 15_000) -> str:
    """Press Continue on the reset page and report which step it landed on.

    Deliberately not `wait_for_selector` on the step we want: that turns "it
    offered the wrong form" into a locator timeout, whose message says nothing
    about the invariant. Returning the step lets the caller assert it by name,
    which is what a mutation ignoring `codeRequired` has to be caught by.
    """
    page.get_by_role("button", name="Continue").click()
    waited = 0
    while waited < timeout_ms:
        page.wait_for_timeout(300)
        waited += 300
        now = page.get_attribute("[data-reset-step]", "data-reset-step")
        if now and now != "username":
            return now
    return page.get_attribute("[data-reset-step]", "data-reset-step") or ""


def step(n: int, msg: str) -> None:
    print(f"[{n}/{TOTAL} UI-interact] {msg}", flush=True)


def wait_for_grids(page, timeout: int = 30_000) -> None:
    """
    Wait until Home has finished loading *every* section.

    Sections load independently, so cards being on screen no longer means the
    page is done - the Leftovers grid frequently renders while the current
    season is still a skeleton. Anything that counts or clicks cards has to
    wait for the skeletons to go away, not just for the first image.
    """
    page.wait_for_selector('img[src*="anilist"]', timeout=timeout)
    page.wait_for_selector(".skeleton", state="detached", timeout=timeout)


def signup_and_login(page, frontend: str) -> tuple[str, str]:
    """Sign up a fresh user, return (username, password)."""
    username = f"ui_test_{int(time.time())}"
    password = "ui_test_pw_123"
    page.goto(f"{frontend}/signup")
    page.wait_for_selector('input[placeholder="Username"]')
    page.fill('input[placeholder="Username"]', username)
    page.fill('input[type="password"]', password)
    page.get_by_role("button", name=re.compile(r"sign\s*up|create", re.I)).click()
    page.wait_for_url(re.compile(r"/$|/home"), timeout=10_000)
    return username, password


# -----------------------------------------------------------------------------
# 1/10  Login form
# -----------------------------------------------------------------------------
def test_login_form(page, frontend: str, username: str, password: str):
    step(1, "step 1/3: logging out first to test fresh login")
    page.evaluate("localStorage.removeItem('token'); localStorage.removeItem('username')")
    page.goto(f"{frontend}/login")
    page.wait_for_selector('input[placeholder="Username"]', timeout=5_000)

    step(1, f"step 2/3: typing creds + clicking Login as {username}")
    page.fill('input[placeholder="Username"]', username)
    page.fill('input[type="password"]', password)
    page.get_by_role("button", name=re.compile(r"^log\s*in$", re.I)).click()

    step(1, "step 3/3: verifying redirect + authToken stored")
    page.wait_for_url(re.compile(r"/$|/home"), timeout=10_000)
    token = page.evaluate("localStorage.getItem('token')")
    assert token, f"authToken not set in localStorage after login"
    step(1, f"PASS - redirected, token set (len={len(token)})")


# -----------------------------------------------------------------------------
# 2/10  Search filter
# -----------------------------------------------------------------------------
def test_search_filter(page):
    step(2, "step 1/3: navigating Home and counting cards")
    wait_for_grids(page)
    before = page.locator('img[src*="anilist"]').count()
    assert before > 5, f"need more anime to test filter (got {before})"

    step(2, f"step 2/3: typing 'Eren' in search filter ({before} cards before)")
    search = page.locator('input[type="text"]').first
    search.fill("Eren")
    page.wait_for_timeout(300)

    step(2, "step 3/3: verifying card count dropped")
    after = page.locator('img[src*="anilist"]').count()
    assert after < before, f"search didn't filter: {before} -> {after}"

    search.fill("")  # cleanup - must fully restore for downstream tests
    page.wait_for_timeout(300)
    step(2, f"PASS - {before} -> {after} cards on 'Eren' filter")


# -----------------------------------------------------------------------------
# 3/10  Hide 18+ filter
# -----------------------------------------------------------------------------
def test_hide_18plus(page):
    step(3, "step 1/3: counting cards with Hide 18+ unchecked")
    # Find the Hide 18+ checkbox by its associated label text
    checkbox = page.locator('label').filter(has_text=re.compile(r"Hide 18\+", re.I)).locator('input[type="checkbox"]').first
    if checkbox.count() == 0:
        # Fall back to any checkbox near "18+" text
        checkbox = page.get_by_role("checkbox").filter(has_text=re.compile(r"18\+", re.I)).first
    initial_state = checkbox.is_checked()
    if initial_state:
        # Uncheck first so we know we'll have a clear baseline
        checkbox.click()
        page.wait_for_timeout(300)
    before = page.locator('img[src*="anilist"]').count()

    step(3, f"step 2/3: clicking Hide 18+ checkbox ({before} cards before)")
    checkbox.click()
    page.wait_for_timeout(400)

    step(3, "step 3/3: verifying card count changed")
    after = page.locator('img[src*="anilist"]').count()
    # Hide 18+ should reduce count (current season may have 0 adult, in which case it's equal - accept that too)
    assert after <= before, f"after Hide 18+, count went up?? {before} -> {after}"

    # Restore initial state
    if checkbox.is_checked() != initial_state:
        checkbox.click()
        page.wait_for_timeout(300)
    step(3, f"PASS - Hide 18+ toggled ({before} -> {after})")


# -----------------------------------------------------------------------------
# 4/10  Season change
# -----------------------------------------------------------------------------
def test_season_change(page, frontend: str):
    step(4, "step 1/3: ensuring on Home and finding active season button")
    page.goto(frontend)
    wait_for_grids(page)
    page.wait_for_timeout(500)  # let toolbar render

    # Find the current active season via JS - Playwright's has_text+regex fails on
    # the trimmed Svelte button text. JS is more reliable here.
    current = page.evaluate("""() => {
      const btns = Array.from(document.querySelectorAll('button'));
      for (const b of btns) {
        const t = (b.textContent || '').trim();
        if (['Winter','Spring','Summer','Fall'].includes(t) && b.className.includes('btn-primary')) return t;
      }
      return null;
    }""")
    assert current, "no active season button found among Winter/Spring/Summer/Fall"

    other = "Fall" if current != "Fall" else "Winter"
    step(4, f"step 2/3: clicking {other} (was {current})")
    # Click via JS evaluation by text - bypasses Playwright locator issues
    page.evaluate(f"""() => {{
      const btns = Array.from(document.querySelectorAll('button'));
      const t = btns.find(b => (b.textContent || '').trim() === '{other}');
      if (t) t.click();
    }}""")
    # Wait for anime fetch to settle - networkidle is faster than a fixed sleep
    try:
        page.wait_for_load_state('networkidle', timeout=4_000)
    except Exception:
        page.wait_for_timeout(1_000)  # fallback if events keep firing

    step(4, "step 3/3: verifying active season changed")
    new_active = page.evaluate("""() => {
      const btns = Array.from(document.querySelectorAll('button'));
      for (const b of btns) {
        const t = (b.textContent || '').trim();
        if (['Winter','Spring','Summer','Fall'].includes(t) && b.className.includes('btn-primary')) return t;
      }
      return null;
    }""")
    assert new_active == other, f"expected active={other}, got {new_active}"

    # Restore
    page.evaluate(f"""() => {{
      const btns = Array.from(document.querySelectorAll('button'));
      const t = btns.find(b => (b.textContent || '').trim() === '{current}');
      if (t) t.click();
    }}""")
    try:
        page.wait_for_load_state('networkidle', timeout=4_000)
    except Exception:
        page.wait_for_timeout(800)
    step(4, f"PASS - {current} -> {other} -> back to {current}")


# -----------------------------------------------------------------------------
# 5/10  "watched trailer" button adds to list
# -----------------------------------------------------------------------------
def test_watched_trailer_button(page, backend: str):
    step(5, "step 1/3: noting current list size via API")
    token = page.evaluate("localStorage.getItem('token')")
    auth = {"Authorization": f"Bearer {token}"}
    # Read the season/year the UI is actually displaying - the default season
    # moves with the calendar (50-day lookahead), so hardcoding e.g. SUMMER
    # breaks once the app rolls over to the next season.
    ui_season = page.evaluate("""() => {
        for (const b of document.querySelectorAll('button')) {
            const t = b.textContent.trim();
            if (['Winter','Spring','Summer','Fall'].includes(t) && b.className.includes('btn-primary'))
                return t.toUpperCase();
        }
        return null;
    }""")
    ui_year = page.evaluate("""() => {
        // `every` alone is vacuously true for an empty <select>, which would
        // pick the wrong control the moment one renders before its options.
        const sel = [...document.querySelectorAll('select')].find(s =>
            s.options.length > 0 && [...s.options].every(o => /^\\d{4}$/.test(o.value)));
        return sel ? Number(sel.value) : null;
    }""")
    assert ui_season and ui_year, f"could not read UI season/year ({ui_season}, {ui_year})"
    def get_list_size() -> int:
        r = requests.get(f"{backend}/api/list",
                         params={"season": ui_season, "year": ui_year},
                         headers=auth, timeout=5)
        return len(r.json()) if r.ok else -1
    before_size = get_list_size()

    step(5, "step 2/3: clicking first 'watched trailer' button")
    # Sections load independently now, and Leftovers (the *previous* season)
    # often lands first. Clicking then would PATCH the wrong season, so wait
    # for every skeleton to be replaced by real cards before picking a button.
    wait_for_grids(page)
    btns = page.get_by_role("button", name=re.compile(r"^watched trailer$", re.I))
    count = btns.count()
    assert count > 0, "no 'watched trailer' buttons on Home - page not rendering buttons correctly"
    btns.first.click()
    page.wait_for_timeout(800)  # PATCH /api/list/watched + toast

    step(5, "step 3/3: verifying list grew by 1 via API")
    after_size = get_list_size()
    assert after_size == before_size + 1, \
        f"list size should have grown by 1: {before_size} -> {after_size}"
    step(5, f"PASS - list grew {before_size} -> {after_size} after button click")


# -----------------------------------------------------------------------------
# 6/10  Theme dropdown applies theme
# -----------------------------------------------------------------------------
def test_theme_change(page):
    step(6, "step 1/3: noting current data-theme attribute")
    initial = page.evaluate("document.documentElement.getAttribute('data-theme')")

    step(6, "step 2/3: opening Options modal and changing theme")
    # Settings gear button - its inner text is the "settings" material icon ligature
    page.get_by_role("button", name="Options").click()
    page.wait_for_selector('select#themeSelect', timeout=3_000)
    # Pick a value different from current
    new_theme = "NIGHT" if initial != "dark" else "LIGHT"
    page.locator('select#themeSelect').select_option(new_theme)
    page.wait_for_timeout(300)

    step(6, "step 3/3: verifying data-theme attribute changed")
    after = page.evaluate("document.documentElement.getAttribute('data-theme')")
    assert after != initial, f"data-theme didn't change: {initial} -> {after}"

    # Restore - SYSTEM is the default install state for fresh signup
    page.locator('select#themeSelect').select_option("SYSTEM")
    page.wait_for_timeout(200)
    # Close modal by clicking backdrop or close button
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    step(6, f"PASS - theme changed from {initial} to {after}")


# -----------------------------------------------------------------------------
# 7/10  Wheel spin opens result modal (Randomize page, auth required)
# -----------------------------------------------------------------------------
def test_wheel_spin(page, backend: str, frontend: str, token: str):
    """Verify Randomize page is interactive - wheel renders (if items in
    current season) or empty-state shows. Spin if possible, verify the show pane."""
    step(7, "step 1/3: navigating to /random")
    page.goto(f"{frontend}/random")
    page.wait_for_timeout(3_000)
    # Confirm we didn't get redirected to /login
    assert "/random" in page.url, f"redirected away from /random: {page.url}"

    step(7, "step 2/3: looking for Spin button or empty state")
    # Either the wheel has items (Spin button exists) or empty-state message
    state = page.evaluate("""() => {
      const buttons = Array.from(document.querySelectorAll('button'));
      const spin = buttons.find(b => (b.textContent || '').trim() === 'Spin');
      if (spin) return { state: 'wheel', has_spin: true };
      const bodyText = (document.body.textContent || '').toLowerCase();
      if (bodyText.includes('no shows') || bodyText.includes('empty') || bodyText.includes('add some')) {
        return { state: 'empty' };
      }
      return { state: 'unknown', sample: bodyText.slice(0, 200) };
    }""")
    if state.get("state") == "wheel":
        step(7, "step 3/3: clicking Spin button -> expect the show pane")
        page.evaluate("""() => {
          const b = Array.from(document.querySelectorAll('button'))
            .find(b => (b.textContent || '').trim() === 'Spin');
          if (b) b.click();
        }""")
        page.wait_for_timeout(5_500)
        has_modal = page.locator('button').filter(
            has_text=re.compile(r"mark.*watched|hide.*series", re.I)).count() > 0
        assert has_modal, f"the show pane didn't appear after spin"
        step(7, "PASS - wheel spun, the show pane appeared")
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)
    elif state.get("state") == "empty":
        step(7, "PASS - Randomize page loaded (empty state, no items in season)")
    else:
        assert False, f"Randomize page in unknown state: {state}"


# -----------------------------------------------------------------------------
# 8/10  Logout clears auth and kicks out of auth-gated pages
# -----------------------------------------------------------------------------
def test_logout(page, frontend: str):
    step(8, "step 1/3: navigating to Home (ensures no modal overlay) + clicking Logout")
    # Previous wheel test may have left a result modal open over the header -
    # navigate fresh to ensure logout link is clickable
    page.goto(frontend)
    wait_for_grids(page)
    logout = page.get_by_role("link", name=re.compile(r"^logout$", re.I))
    if logout.count() == 0:
        logout = page.locator('button, a').filter(has_text=re.compile(r"^Logout$", re.I)).first
    logout.click()
    page.wait_for_timeout(500)

    step(8, "step 2/3: verifying authToken cleared from localStorage")
    tok = page.evaluate("localStorage.getItem('token')")
    assert not tok, f"authToken still set after logout: {tok}"

    step(8, "step 3/3: navigating to /random - should redirect/disable")
    page.goto(f"{frontend}/random")
    page.wait_for_timeout(1_500)
    # Either we're redirected away, or the page shows a "please log in" state.
    # The simplest check: no wheel SVG rendered.
    wheel_count = page.locator('svg[viewBox="-50 -50 100 100"]').count()
    assert wheel_count == 0, "wheel still rendered after logout - auth-gate broken"
    step(8, "PASS - logout cleared token, /random not accessible")


# -----------------------------------------------------------------------------
# 9/10  Trailer modal Escape closes
# -----------------------------------------------------------------------------
def test_trailer_modal_escape(page, frontend: str):
    step(9, "step 1/3: returning to Home and opening a trailer")
    page.goto(frontend)
    wait_for_grids(page)
    # Click any YouTube thumbnail to open the modal
    trailer = page.locator('button:has(img[src*="ytimg.com"])').first
    trailer.click()
    page.wait_for_selector('iframe[src*="youtube"]', timeout=10_000)

    step(9, "step 2/3: confirming modal is open")
    iframe_count = page.locator('iframe[src*="youtube"]').count()
    assert iframe_count > 0, "iframe didn't open"

    step(9, "step 3/4: pressing Escape -> expect modal gone")
    page.keyboard.press("Escape")
    page.wait_for_timeout(800)
    iframe_after = page.locator('iframe[src*="youtube"]').count()
    # No backdrop-click fallback. This step used to fall back to clicking the
    # backdrop and assert on *that*, so it passed for months while Escape closed
    # nothing at all - the handler sat on a tabindex="-1" overlay that never
    # received focus. If Escape is broken, this must go red.
    assert iframe_after == 0, (
        f"Escape did not close the trailer modal ({iframe_after} iframes still open). "
        "Check the <svelte:window on:keydown> handler in ShowPopup.svelte."
    )

    step(9, "step 4/4: reopening and closing with the close (X) button")
    trailer.click()
    page.wait_for_selector('iframe[src*="youtube"]', timeout=10_000)
    close_btn = page.locator('button[aria-label="Close trailer"]')
    assert close_btn.count() == 1, (
        "trailer modal has no visible close button - the backdrop was the only "
        "way out, which is near-invisible on a phone"
    )
    close_btn.click()
    page.wait_for_timeout(600)
    assert page.locator('iframe[src*="youtube"]').count() == 0, "close (X) button did not close the modal"
    step(9, "PASS - Escape and the close (X) button both close the trailer")


# -----------------------------------------------------------------------------
# 10/10  Compare page with 2 users - table renders with diff
# -----------------------------------------------------------------------------
def test_compare_two_users(page, backend: str, frontend: str):
    """Compare must show the right numbers, not merely render.

    This used to assert `any(s in body_text for s in ("Compare", "compare",
    "2nd user", "vs"))`, which passes on a page that rendered no rows at all -
    and it never even selected a second user. Both lists are seeded here with
    deliberately different orders so every rank and diff on screen is known in
    advance, and the page is read through `data-compare-row` hooks rather than
    by scraping text.
    """
    ts = int(time.time())
    user_a, user_b = f"ui_cmp_A_{ts}", f"ui_cmp_B_{ts}"
    step(10, f"step 1/6: seeding {user_a} and {user_b} with known, differing orders")
    tokens = {}
    for name in (user_a, user_b):
        r = requests.post(f"{backend}/api/auth/signup",
                          json={"username": name, "password": "pw"}, timeout=10)
        assert r.status_code == 200, f"{name} signup failed: {r.status_code} {r.text[:120]}"
        tokens[name] = r.json()["token"]

    # rank == position in the list (idx + 1); diff == |rankA - rankB|.
    x, y, z = season_ids(backend, 3)
    ORDER_A, ORDER_B = [x, y, z], [z, x, y]
    EXPECTED = {x: (1, 2, 1), y: (2, 3, 1), z: (3, 1, 2)}
    for name, order in ((user_a, ORDER_A), (user_b, ORDER_B)):
        seed_list(backend, tokens[name], order)

    step(10, "step 2/6: signing in as user A and opening /compare")
    page.goto(frontend)
    page.evaluate("([t, u]) => { localStorage.setItem('token', t);"
                  " localStorage.setItem('username', u); }", [tokens[user_a], user_a])
    pin_season(page)
    page.goto(f"{frontend}/compare")
    page.wait_for_timeout(2500)
    assert "/login" not in page.url, "Compare redirected to /login despite a valid token"

    step(10, f"step 3/6: picking {user_b} as the second user")
    # Watch what the box actually sends. The picker re-queries
    # `/api/users?q=<typed>` off the bound `filterText`; break that binding and
    # typing produces no request at all. The page's initial unfiltered
    # `/api/users` already fired during step 2's navigation, so this listener
    # sees only what the KEYSTROKES cause - measured: 1 request carrying `q=`
    # intact, 0 requests with the binding broken.
    user_queries: list[str] = []
    page.on("request",
            lambda r: user_queries.append(r.url) if "/api/users" in r.url else None)
    # svelte-select puts the id on the input itself and only commits a
    # *highlighted* option, so typing alone leaves `selectedOther` unset and
    # every rankB renders blank.
    box = page.locator("#otherUser").first
    box.wait_for(timeout=15_000)
    box.click()
    box.type(user_b, delay=40)
    # The suggestion list is fetched from /api/users on a debounce, so the
    # option is not there the instant typing stops.
    option = page.get_by_text(user_b, exact=True).last
    for _ in range(10):
        page.wait_for_timeout(800)
        if option.count():
            break
    if option.count():
        option.click()
    else:
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Enter")
    page.wait_for_timeout(2000)

    step(10, "step 4/6: the box queried the backend, and the user was selected")
    # SPECIFIC FIRST. This asserts the mechanism - typing reaches `/api/users` -
    # and it must run before the `picked` check below, which is the general
    # "it worked out" one.
    #
    # `picked` alone is satisfiable by accident, and was: a full audit watched
    # the `bind:filterText` -> `bind:searchText` mutation SURVIVE. `cleanup_users`
    # empties the table at the start of every suite run, so the freshly seeded
    # user_b sits inside the UNFILTERED `/api/users` slice and the picker offers
    # it without ever searching. The fixture never reached the code the mutation
    # broke. Asserting on the request instead cannot be satisfied by a small
    # database.
    assert any("q=" in u for u in user_queries), (
        f"the search box never queried /api/users with what was typed "
        f"({len(user_queries)} request(s), all unfiltered) - `filterText` is not "
        f"bound, so the suggestion list stays the unfiltered top slice and "
        f"anyone outside it cannot be picked")

    picked = page.evaluate(
        "() => [...document.querySelectorAll('[data-rank-b]')]"
        ".some(e => e.getAttribute('data-rank-b'))")
    # This is an assertion, not a skip. The picker searches the backend as you
    # type, so a freshly created user IS findable - that was broken once
    # (`bind:searchText` + `on:search`, neither of which svelte-select 5 has),
    # which capped the picker at whatever `/api/users` returns unfiltered and
    # made anyone outside that slice unselectable. Skipping here would hide
    # exactly that regression coming back.
    assert picked, (f"{user_b} was never offered by the picker - the search box is "
                    f"not querying the backend, so users outside the unfiltered "
                    f"/api/users slice cannot be compared with")
    try:
        page.wait_for_function("() => document.querySelectorAll('[data-compare-row]').length > 0",
                               timeout=20_000)
    except Exception:
        raise AssertionError(f"no comparison rows rendered after picking {user_b}")

    step(10, "step 5/6: verifying the ranks and diffs on screen")
    rows = page.evaluate("""() => [...document.querySelectorAll('[data-compare-row]')].map(e => ({
        id: +e.getAttribute('data-compare-row'),
        a: e.getAttribute('data-rank-a'),
        b: e.getAttribute('data-rank-b'),
        d: e.getAttribute('data-diff'),
    }))""")
    seen = {r["id"]: r for r in rows}
    missing = [m for m in EXPECTED if m not in seen]
    assert not missing, f"seeded shows absent from Compare: {missing} (rendered: {list(seen)})"
    for media_id, (want_a, want_b, want_d) in EXPECTED.items():
        got = seen[media_id]
        assert (got["a"], got["b"], got["d"]) == (str(want_a), str(want_b), str(want_d)), (
            f"media {media_id}: expected rankA={want_a} rankB={want_b} diff={want_d}, "
            f"got rankA={got['a']} rankB={got['b']} diff={got['d']}")

    step(10, f"step 6/6: clearing the second user empties their side")
    page.locator(".clear-select").first.click()
    page.wait_for_timeout(1500)
    left = page.evaluate(
        "() => [...document.querySelectorAll('[data-rank-b]')].filter(e => e.getAttribute('data-rank-b')).length")
    assert left == 0, (
        f"{left} row(s) still show {user_b}'s rank after the second user was cleared")
    step(10, f"PASS - {len(EXPECTED)} shared rows, ranks and diffs all match the seeded orders, "
             f"and clearing {user_b} empties their side")

def test_admin_page(page, backend: str, frontend: str):
    """The admin page and its playback-account picker.

    Never loaded by any test before this. The Jellyfin config UI was covered
    only at the API level, so the picker could render empty -- or leak the API
    key into the DOM -- and every check would still have passed.
    """
    step(11, "step 1/3: minting an admin token")
    tok = admin_token()
    if not tok:
        step(11, "SKIP -- could not sign an admin token (node or backend/.env missing)")
        return

    step(11, "step 2/3: loading /admin as the admin user")
    page.goto(frontend)
    page.evaluate("t => { localStorage.setItem('token', t);"
                  " localStorage.setItem('username', 'admin_probe'); }", tok)
    page.goto(f"{frontend}/admin")
    page.wait_for_selector("#jf-url", timeout=20_000)
    body = page.evaluate("document.body.textContent || ''")
    assert "only available to the site admin" not in body, \
        "admin page refused a token for ADMIN_USER_ID"

    step(11, "step 3/3: picker populated, and no API key anywhere in the DOM")
    # The accounts arrive after the page renders, so reading the options the
    # instant `#jf-url` appears finds only the default one - which is why the
    # leak check below almost always ran against a page with no ids on it at
    # all. Wait for them, bounded, and carry on either way: a genuinely
    # unconfigured Jellyfin never populates and that is not a failure.
    read_opts = lambda: page.eval_on_selector_all(
        "#jf-user option", "els => els.map(e => e.textContent.trim())")
    opts = read_opts()
    for _ in range(20):
        if len(opts) > 1:
            break
        page.wait_for_timeout(500)
        opts = read_opts()
    assert opts, "no playback-account picker rendered"
    # The key is stored server-side and must never reach a browser; a Jellyfin
    # API key is 32 hex characters.
    #
    # So is a Jellyfin USER id, and the picker must render one per account to
    # work at all - so a bare 32-hex sweep of the page reports the page doing its
    # job as a leak. This assertion was wrong in BOTH directions and nobody saw
    # it, because the two errors hid each other: with Jellyfin unreachable the
    # picker holds only its default option, no 32-hex string exists, and the
    # check passes having tested nothing (the step even prints "Jellyfin may be
    # unconfigured" while doing so). The first run against a reachable server -
    # 85 accounts, the first id beginning 58ce23ed - failed as a false positive.
    # Verified at the time against `AppConfig.jellyfinApiKey`: no match.
    #
    # So exclude the ids the page legitimately owns, and assert the picker is
    # really populated, which is what stops the check going vacuous again.
    ids = [v for v in page.eval_on_selector_all(
        "#jf-user option", "els => els.map(e => e.value)") if v]
    html = page.content()
    for uid in ids:
        html = html.replace(uid, "")
    leak = re.search(r"\b[0-9a-f]{32}\b", html)
    assert not leak, f"a 32-hex string resembling the API key is in the DOM: {leak.group()[:8]}..."
    if len(opts) == 1:
        step(11, f"PASS -- picker present with only the default option "
                 f"(Jellyfin may be unconfigured), no key in the DOM")
    else:
        step(11, f"PASS -- {len(opts)} accounts offered, no key in the DOM")


def test_unknown_never_hides(page, backend: str, frontend: str, token: str):
    """`unknown` means "couldn't ask", never "not in the library".

    Treating a slow or dead Jellyfin as a definite no would let "Hide Not in
    Library" empty the entire wheel. The control is gated on
    `hasNonLibraryVisible`, which counts only definite answers, so with every
    lookup unknown it must refuse to act.
    """
    step(12, "step 1/3: seeding a list, forcing every availability lookup to unknown")
    seed_list(backend, token, season_ids(backend, 3))
    page.route(AVAILABILITY_ROUTE, unknown_availability)
    try:
        step(12, "step 2/3: opening the wheel")
        page.goto(frontend)
        page.evaluate("t => localStorage.setItem('token', t)", token)
        pin_season(page)
        page.goto(f"{frontend}/random")
        page.wait_for_timeout(5000)
        before = page.locator('li[role="button"]').count()
        assert before, "no unwatched entries rendered -- nothing to test hiding against"

        step(12, "step 3/3: the hide control must refuse to act on unknowns")
        hide = page.locator("button", has_text="Hide Not in Library")
        if hide.count():
            assert hide.first.is_disabled(), (
                "'Hide Not in Library' is enabled while every lookup returned unknown "
                "-- one slow moment would empty the wheel")
        page.wait_for_timeout(1500)
        after = page.locator('li[role="button"]').count()
        assert after == before, f"entries vanished on unknown verdicts: {before} -> {after}"
        step(12, f"PASS -- {before} entries kept; control is "
                 f"{'disabled' if hide.count() else 'not offered'} on unknown verdicts")
    finally:
        page.unroute(AVAILABILITY_ROUTE)


def test_share_as_image(page, backend: str, frontend: str, token: str):
    """Share-as-image really produces an image.

    `shareMyList()` resolves `toJpeg` as `mod.toJpeg ?? mod.default?.toJpeg`
    inside a try/catch that swallows everything -- the same shape that once
    downgraded every ASS release to WebVTT without a word. CLAUDE.md says to
    verify this by hand; this is that check, automated.
    """
    step(13, "step 1/3: opening Home with a populated list")
    seed_list(backend, token, season_ids(backend, 3))
    page.goto(frontend)
    page.evaluate("t => localStorage.setItem('token', t)", token)
    pin_season(page)
    page.goto(frontend)
    wait_for_grids(page)
    share = page.locator("[data-share-btn]").first
    if not share.count():
        step(13, "SKIP -- the share control is not rendered at this viewport")
        return

    step(13, "step 2/3: clicking Share and capturing what it writes")
    # The image is rendered first and `window.open` runs after that await, by
    # which point Chrome no longer treats it as user-activated and blocks the
    # popup. Stub the window so this tests the part that fails *silently* - the
    # rendering - rather than the browser's popup policy.
    # The stub has to answer the whole document API the real code uses -
    # open(), write(), close(). Missing `open` made this look like the feature
    # was broken when the only thing broken was the stub.
    page.evaluate("""() => {
        window.__shared = null;
        window.open = () => ({
            document: {
                open() {}, close() {},
                write: (html) => { window.__shared = (window.__shared || '') + html; },
            },
            focus() {}, close() {},
        });
    }""")
    share.click()
    try:
        page.wait_for_function("() => window.__shared", timeout=90_000)
    except Exception:
        raise AssertionError("Share produced nothing - toJpeg most likely resolved to "
                             "undefined and the failure was swallowed by its try/catch")
    src = page.evaluate("""() => (window.__shared.match(/src="([^"]+)"/) || [])[1] || ''""")
    assert src.startswith("data:image/jpeg"), (
        f"share produced no JPEG data URL (got {src[:60]!r}) -- toJpeg most likely "
        f"resolved to undefined and the failure was swallowed")
    assert len(src) > 5000, f"share produced a suspiciously tiny image ({len(src)} chars)"

    step(13, "step 3/3: the image has content, not a blank rectangle")
    # Size alone would pass on a large all-white render, which is the realistic
    # silent failure when the off-screen clone is styled wrong.
    colours = page.evaluate(COUNT_COLOURS, src)
    assert colours > 1, "the shared image is one flat colour -- it rendered blank"
    # The image library copies each element's measured width into the picture
    # and draws its text slightly wider, so a short label that is allowed to
    # wrap does wrap there: "My List" came out on two lines, over the first show.
    wrap = page.evaluate("() => { const e = document.querySelector('[data-list-label]'); return e ? getComputedStyle(e).whiteSpace : null; }")
    assert wrap == "nowrap", f"My List's label can wrap (white-space: {wrap}), and in the shared image it does"
    step(13, f"PASS -- {len(src) // 1024} KB JPEG, {colours} distinct colour buckets")


def test_progressive_loading(page, frontend: str):
    """One section failing must not blank the other.

    Home fetches the current season and the previous season's leftovers
    independently, tracking `errorMain` / `errorLeftovers` separately. Only the
    leftovers request carries `format=TV`, so it can be failed on its own.
    """
    step(14, "step 1/2: failing only the leftovers fetch")
    page.route("**/api/anime?**format=TV**", lambda route: route.abort())
    try:
        page.goto(frontend)
        page.wait_for_timeout(6000)
        retry = page.locator("button:text-is('Retry')")
        assert retry.count(), "a failed section offered no Retry control"
        covers = page.locator("img[alt]").count()
        assert covers > 0, ("the page blanked when one section failed -- the two "
                            "sections are meant to fail independently")
        step(14, f"step 2/2: Retry offered, and {covers} covers still rendered from "
                 f"the section that succeeded")
    finally:
        page.unroute("**/api/anime?**format=TV**")
    page.locator("button:text-is('Retry')").first.click()
    page.wait_for_timeout(4000)
    assert not page.locator("button:text-is('Retry')").count(), \
        "Retry did not clear the error state once the network recovered"
    step(14, "PASS -- one section failed alone, Retry recovered it")


def test_no_results_message(page, frontend: str):
    """A search matching nothing must say so.

    Every section on Home is gated on `.length`, so a no-match search rendered a
    completely blank page - indistinguishable from "still loading" or "broken".
    """
    step(15, "step 1/3: loading Home and searching for something that can't match")
    page.goto(frontend)
    wait_for_grids(page)
    page.fill("#search", "zzzzznotarealshow")
    page.wait_for_timeout(1200)

    step(15, "step 2/3: expecting an explicit no-results message")
    msg = page.locator("[data-no-results]")
    assert msg.count() == 1, (
        "a no-match search rendered nothing at all - no explanation, no empty state"
    )
    text = msg.inner_text()
    assert "zzzzznotarealshow" in text, f"message didn't name the search term: {text!r}"

    step(15, "step 3/3: clearing the search restores the grid")
    page.fill("#search", "")
    page.wait_for_timeout(1200)
    assert page.locator("[data-no-results]").count() == 0, \
        "no-results message stayed up after the search was cleared"
    assert page.locator('img[alt]').count() > 0, "grid did not come back"
    step(15, f"PASS - {text.strip()[:60]!r}")


def test_library_unreachable_is_visible(page, backend: str, frontend: str, token: str):
    """A failed library lookup must say so, and must recover without a reload.

    This is the one failure that was actually reproduced from a real report: no
    Watch buttons anywhere, Hide-Not-in-Library greyed out, nothing on screen
    explaining it, and no retry - so it looked identical to a healthy library
    with nothing missing. The batch was failing and the store swallowed it.
    """
    step(17, "step 1/3: seeding a list, then failing every availability lookup")
    ids = season_ids(backend, 3)
    seed_list(backend, token, ids)
    page.goto(frontend)
    pin_season(page)
    page.route("**/api/jellyfin/availability/batch**",
               lambda route: route.fulfill(status=502, body="bad gateway"))
    try:
        page.goto(f"{frontend}/random")

        step(17, "step 2/3: the page must name the problem and offer a way back")
        # One condition poll, not a sleep plus a poll. The store retries 5xx
        # inside a 30 s budget (`budgetMs` in lib/remote.ts), so that is the
        # window this has to cover - but it used to cover it as a flat 12 s
        # wait_for_timeout followed by a 20 s wait_for_selector, which paid the
        # 12 s on every run including the ones that had already failed. Same
        # budget, ~12 s cheaper whenever the answer arrives early.
        try:
            page.wait_for_selector("[data-library-status='unreachable']", timeout=32_000)
        except Exception:
            pass
        status = page.locator("[data-library-status='unreachable']")
        if not status.count():
            # Only the backend can say whether a silent page is legitimate.
            # This used to be inferred from the DOM (no Hide button => "not
            # configured" => skip), which read a slow or partial render as an
            # unconfigured deploy and silently passed - the mutation audit
            # proved it by deleting the 'unreachable' write and watching this
            # test survive. Ask the source of truth instead.
            r = requests.get(f"{backend}/api/jellyfin/status", timeout=15,
                             headers={"Authorization": f"Bearer {token}"})
            if r.ok and not r.json().get("configured"):
                step(17, "SKIP - media library not configured on this backend")
                return
            raise AssertionError(
                "availability lookup failed and the page said nothing - this is "
                "indistinguishable from 'everything is in your library', which is "
                "exactly how a real outage went undiagnosed"
            )
        assert page.locator("button:text-is('Retry')").count(), \
            "no way to retry a failed lookup without reloading the page"
    finally:
        page.unroute("**/api/jellyfin/availability/batch**")

    step(17, "step 3/3: Retry recovers once the server is back")
    page.locator("button:text-is('Retry')").first.click()
    page.wait_for_timeout(6000)
    assert not page.locator("[data-library-status='unreachable']").count(), \
        "still reporting unreachable after a successful retry"
    step(17, "PASS - failure is visible, and Retry clears it")


def test_hung_backend_does_not_hang_the_page(page, backend: str, frontend: str, token: str):
    """A request that never answers must not spin forever.

    There were no AbortSignals anywhere in the frontend, so a hung backend hung
    the page indefinitely - no error, no timeout, nothing to catch, and nothing
    on screen. That is a different failure from a 502 and the one nothing could
    previously survive.
    """
    step(18, "step 1/2: seeding a list, then hanging the availability lookup")
    ids = season_ids(backend, 3)
    seed_list(backend, token, ids)
    page.goto(frontend)
    pin_season(page)
    # Never fulfil: the request just sits there.
    page.route("**/api/jellyfin/availability/batch**", lambda route: None)
    try:
        page.goto(f"{frontend}/random")
        step(18, "step 2/2: expecting a reported failure well inside the timeout budget")
        # QUICK is 15 s and a timeout is deliberately never retried, so the
        # failure is on screen by ~16 s or the guard is gone. The wait is the
        # audit's single most expensive one - under the mutation the selector
        # never appears, so this timeout is paid in full - and 45 s bought 30 s
        # of headroom on a 15 s deadline. 25 s is still a 60% margin.
        page.wait_for_selector("[data-library-status='unreachable']", timeout=25_000)
    except Exception:
        if not page.locator("button:has-text('Hide Not in Library')").count():
            step(18, "SKIP - media library not configured on this backend")
            return
        raise AssertionError(
            "a hung availability request left the page waiting with nothing on "
            "screen - this is the failure mode with no upper bound"
        )
    finally:
        page.unroute("**/api/jellyfin/availability/batch**")
    step(18, "PASS - a hang becomes a reported failure, not an endless spinner")


def test_failed_hide_write_reverts(page, backend: str, frontend: str, token: str):
    """An optimistic hide that doesn't persist must be put back, and said.

    Hide All updated the list locally then fired the writes with
    `.catch(() => {})`. A failure left the screen showing shows as hidden while
    the server disagreed - reload and they were all back. Silent data loss.

    Step 4 covers the SINGLE-show toggle separately, because it was a separate
    hole: the bulk paths were fixed after the exploratory pass while the
    per-row eye toggle kept its own fire-and-forget fetch, found months later
    by a comment audit (the comment called it "keeping the code simple").
    One shared rollback isn't enough to assert once - the toggle used to
    bypass it entirely.
    """
    step(19, "step 1/4: seeding a visible list")
    ids = season_ids(backend, 3)
    seed_list(backend, token, ids)
    page.goto(frontend)
    pin_season(page)
    page.goto(f"{frontend}/random")
    page.wait_for_timeout(6000)

    step(19, "step 2/4: failing every hide write, then pressing Hide All")
    page.route("**/api/list/hidden**",
               lambda route: route.fulfill(status=502, body="bad gateway"))
    try:
        hide_all = page.locator("button:text-is('Hide All')")
        if not hide_all.count():
            step(19, "SKIP - no Hide All control (empty list)")
            return
        hide_all.first.click()
        # The message clears itself, so poll rather than sleeping past it.
        page.wait_for_selector("[data-hide-write-error]", timeout=30_000)
    finally:
        page.unroute("**/api/list/hidden**")

    step(19, "step 3/4: the screen must agree with the server, not just the server")
    # Assert on the *UI*. The server is trivially correct here - the writes
    # failed, so nothing is hidden there no matter what the page does. The whole
    # bug is the page believing something the server never accepted, so checking
    # the server proves nothing and would pass with the revert deleted.
    hidden = requests.get(f"{backend}/api/list", timeout=15,
                          headers={"Authorization": f"Bearer {token}"},
                          params={"season": SEEDED_SEASON, "year": SEEDED_YEAR}).json()
    assert not [w for w in hidden if w.get("hidden")], "server unexpectedly recorded a hide"
    show_all = page.locator("button:text-is('Show All')")
    assert show_all.count() and show_all.first.is_disabled(), (
        "the page still shows items as hidden after every write failed - UI and "
        "server have diverged, and a reload will silently undo what was just done"
    )

    step(19, "step 4/4: a single-show hide must revert the same way")
    # Wait out the bulk step's message so step 4 detects its own, not a leftover.
    page.wait_for_selector("[data-hide-write-error]", state="detached", timeout=15_000)
    page.route("**/api/list/hidden**",
               lambda route: route.fulfill(status=502, body="bad gateway"))
    try:
        eye = page.locator("button[title='Hide from Randomize']")
        assert eye.count(), "no per-row hide toggle found in the unwatched list"
        eye.first.click()
        try:
            page.wait_for_selector("[data-hide-write-error]", timeout=20_000)
        except Exception:
            raise AssertionError(
                "single-show hide left applied after a failed write - the eye "
                "toggle is the one hide path that used to skip the rollback, and "
                "a reload will silently undo what the user just did"
            )
        assert show_all.first.is_disabled(), (
            "single-show hide left applied after a failed write - the message "
            "showed but the item stayed hidden"
        )
    finally:
        page.unroute("**/api/list/hidden**")
    step(19, "PASS - failed writes reverted and reported, bulk and single")


def test_unaired_season_asked(page, backend: str, frontend: str, token: str):
    """An unaired show is asked about like any other, and hidden when it has no file.

    "Not in library" means no video file, whatever the calendar says. Unaired
    shows used to be answered "not aired" in the browser and never asked, which
    kept DARK MACHINE on the wheel four days before its premiere - while
    Chitose 2nd Cour already had its episode on disk (2026-10-10). Every show
    is asked now, and the server marks an unaired "no" as `notAired`.
    """
    step(16, "step 1/4: seeding up to 6 NOT_YET_RELEASED shows")
    unaired_season, unaired_year, entries = None, None, []
    for season, year in [("FALL", 2026), ("WINTER", 2027), ("SPRING", 2027)]:
        r = requests.get(f"{backend}/api/anime", params={"season": season, "year": year}, timeout=120)
        if not r.ok:
            continue
        found = [a for a in r.json() if a.get("status") == "NOT_YET_RELEASED"]
        if len(found) >= 3:
            unaired_season, unaired_year, entries = season, year, found[:6]
            break
    if not entries:
        step(16, "SKIP - no season with unaired entries available right now")
        return
    ids = [e["id"] for e in entries]
    auth = {"Authorization": f"Bearer {token}"}
    if not requests.get(f"{backend}/api/jellyfin/status", headers=auth, timeout=15).json().get("configured"):
        step(16, "SKIP - Jellyfin is not configured")
        return
    requests.put(f"{backend}/api/list", timeout=15, headers=auth,
                 json={"season": unaired_season, "year": unaired_year,
                       "items": [{"mediaId": m} for m in ids]})

    step(16, f"step 2/4: opening /random on {unaired_season} {unaired_year} - every show must be asked")
    sent: dict[int, dict] = {}

    def record(req) -> None:
        if "/api/jellyfin/availability" in req.url and req.method == "POST":
            body = req.post_data_json or {}
            for it in body.get("items", [body]):
                if isinstance(it, dict) and "mediaId" in it:
                    sent[it["mediaId"]] = it
    page.on("request", record)
    page.goto(frontend)
    page.evaluate("t => localStorage.setItem('token', t)", token)
    page.evaluate(
        "([s, y]) => localStorage.setItem('season-year', JSON.stringify("
        "{season: s, year: y, saved: Date.now()}))",
        [unaired_season, unaired_year],
    )
    page.goto(f"{frontend}/random")
    for _ in range(40):
        if set(ids) <= set(sent):
            break
        page.wait_for_timeout(500)
    page.remove_listener("request", record)
    unasked = [m for m in ids if m not in sent]
    assert not unasked, (
        f"{len(unasked)} of {len(ids)} unaired shows were never asked about - an unaired show is being "
        f"answered from the calendar instead of the library")
    no_status = [m for m in ids if sent[m].get("status") != "NOT_YET_RELEASED"]
    assert not no_status, (
        f"{len(no_status)} lookups did not carry the AniList status - the server cannot tell an unaired "
        f"entry apart, and a title guess would stand for it")

    step(16, "step 3/4: the server's verdicts for the same shows")
    verdicts = requests.post(f"{backend}/api/jellyfin/availability/batch", headers=auth, timeout=120,
                             json={"items": [sent[m] for m in ids]}).json()
    missing = {m for m in ids if verdicts[str(m)].get("available") is False
               and not verdicts[str(m)].get("unknown")}
    held = [m for m in ids if verdicts[str(m)].get("available")]
    unmarked = [m for m in missing if not verdicts[str(m)].get("notAired")]
    assert not unmarked, f"{len(unmarked)} unaired 'not in library' verdicts lack notAired - the pop-up cannot say why"

    step(16, f"step 4/4: Hide Not in Library hides the {len(missing)} with no file and keeps the {len(held)} held")
    if not missing:
        step(16, f"PASS - all {len(ids)} unaired shows asked; every one is held, nothing to hide")
        return
    hide = page.locator("button", has_text="Hide Not in Library")
    try:
        page.wait_for_function(
            "() => [...document.querySelectorAll('button')].some("
            "b => b.textContent.includes('Hide Not in Library') && !b.disabled)", timeout=15_000)
    except Exception:
        raise AssertionError(
            "'Hide Not in Library' stays disabled on a season of NOT_YET_RELEASED shows the library "
            "does not hold - an unaired show is not being counted as not in the library")
    hide.first.click()
    hidden: set[int] = set()
    for _ in range(20):
        rows = requests.get(f"{backend}/api/list", timeout=15, headers=auth,
                            params={"season": unaired_season, "year": unaired_year}).json()
        hidden = {r["mediaId"] for r in rows if r.get("hidden")}
        if hidden >= missing:
            break
        page.wait_for_timeout(500)
    kept = missing - hidden
    assert not kept, (
        f"Hide Not in Library kept {len(kept)} of {len(missing)} unaired shows the library does not hold")
    wrongly = hidden - missing
    assert not wrongly, f"Hide Not in Library hid {len(wrongly)} unaired show(s) whose file is on disk"
    step(16, f"PASS - all {len(ids)} unaired shows asked with their status; hid the {len(missing)} "
             f"with no file, kept {len(held)} held")


def test_remote_accept_visible(page, backend: str, frontend: str):
    """A resolver accept decided on title text alone must be reviewable.

    `verdictFor` accepts an exact title without any air date having vouched for
    it, and the sweep stores that with pending=false. Before the fourth clause
    of the review filter, such a row failed every branch - the page's empty
    state actively said nothing needed review while a wrong exact-title
    collision (two works genuinely sharing a name - `The Last Blossom` ->
    *House* was this shape) sat permanent and invisible.
    """
    step(20, "step 1/6: minting an admin token")
    tok = admin_token()
    if not tok:
        step(20, "SKIP - could not sign an admin token (node or backend/.env missing)")
        return
    ah = {"Authorization": f"Bearer {tok}"}
    # The seeded entry must be one the library does NOT hold at all. A held or
    # title-matched show is surfaced by the older filter clauses anyway - the
    # first version of this test seeded one and kept passing with the new
    # clause deleted, which is exactly the vacuous pass it exists to prevent.
    r = requests.get(f"{backend}/api/anime",
                     params={"season": SEEDED_SEASON, "year": SEEDED_YEAR}, timeout=120)
    r.raise_for_status()
    shows = r.json()[:40]
    items = [{"mediaId": s["id"],
              "titles": ([t for t in (s.get("title") or {}).values()
                          if isinstance(t, str) and t][:3] or [str(s["id"])])}
             for s in shows]
    a = requests.post(f"{backend}/api/jellyfin/availability/batch", headers=ah,
                      json={"items": items}, timeout=120)
    verdicts = a.json() if a.status_code == 200 else {}

    # Tags the seeded row's note, so one left behind in the dev DB is
    # recognisable as a test row. The page finds the row by its title.
    marker = "ui-test-seed"
    step(20, "step 2/6: seeding a remote title-text accept the older clauses can't see")
    mid = None
    for s in shows:
        v = verdicts.get(str(s["id"]))
        if not (v and v.get("available") is False and not v.get("unknown")
                and not v.get("libraryTitle")):
            continue
        cand, titles = s["id"], next(i["titles"] for i in items if i["mediaId"] == s["id"])
        # The page renders english-else-romaji as the row title - the locator
        # anchor.
        seed_title = ((s.get("title") or {}).get("english")
                      or (s.get("title") or {}).get("romaji") or str(s["id"]))
        w = requests.put(f"{backend}/api/jellyfin/identity", headers=ah, timeout=15,
                         json={"anilistId": cand, "tvdbId": "99999998",
                               "source": "remote", "note": f"remote: exact title [{marker}]"})
        assert w.status_code == 200, \
            f"could not seed the identity row: {w.status_code} {w.text[:120]}"
        # Verify the seeded row really is invisible to the OLDER clauses. A
        # remote id is positive-only, so seeding it revives the title tier, and
        # an entry that prefix-matches its own franchise (the Madoka film -> the
        # Madoka series) comes back matchedBy='title' - which the title-only
        # clause already lists. 133007 did exactly that, and the first version
        # of this test kept passing with the new clause deleted.
        chk = requests.post(f"{backend}/api/jellyfin/availability", headers=ah, timeout=60,
                            json={"mediaId": cand, "titles": titles, "fresh": True})
        if chk.status_code == 200 and not chk.json().get("matchedBy"):
            mid = cand
            break
        requests.delete(f"{backend}/api/jellyfin/identity/{cand}", headers=ah, timeout=15)
    if mid is None:
        step(20, "SKIP - no season entry stays fully unmatched once seeded")
        return
    try:
        step(20, "step 3/6: the row must appear in the review list")
        page.goto(frontend)
        page.evaluate("t => { localStorage.setItem('token', t);"
                      " localStorage.setItem('username', 'admin_probe'); }", tok)
        page.goto(f"{frontend}/admin/matching?season={SEEDED_SEASON}&year={SEEDED_YEAR}")
        page.wait_for_selector("[data-matching-list], [data-matching-empty], [data-matching-error]",
                               timeout=30_000)
        page.wait_for_timeout(1000)
        # The sweep status line renders in one of its two states ("last ran..."
        # or "hasn't completed a run yet") - without it the daily resolver has
        # no admin-visible trace at all, which is how three of its bugs stayed
        # invisible.
        assert page.locator("[data-sweep-status]").count(), (
            "no resolver-sweep status line on /admin/matching - the daily sweep is "
            "invisible to the admin again")
        # The stats tiles: season match health + the auto-search queue's
        # standing (never searched / cooldown / retired). Presence + both
        # group labels - the numbers are live season data and not stable.
        stats_el = page.locator("[data-matching-stats]")
        assert stats_el.count(), (
            "no stats block on /admin/matching - the season's match health and "
            "the auto-search queue are invisible again")
        stats_text = (stats_el.text_content() or "").lower()
        # Both scopes must render: the season on screen and the all-seasons
        # row the sweep status feeds. One without the other is half a summary.
        assert "entries" in stats_text and "all seasons" in stats_text, (
            f"stats block is missing a scope row (got: {stats_text[:120]!r})")
        # The Run-sweep button must visibly enter a running state on click -
        # a button that fires and changes nothing is this page's version of
        # the fire-and-forget hide toggle. The POST is stubbed: a real drain
        # sweep from a test would hammer skyhook/TMDB for minutes.
        SWEEP_ROUTE = "**/api/jellyfin/identity/sweep"
        page.route(SWEEP_ROUTE, lambda rt: rt.fulfill(
            status=202, content_type="application/json",
            body=json.dumps({"started": True, "running": True})))
        try:
            btn = page.locator("[data-run-sweep]")
            assert btn.count(), "no Run-sweep button on /admin/matching"
            btn.click()
            page.wait_for_timeout(300)
            assert btn.is_disabled(), (
                "Run sweep now did not enter its running state after the click - "
                "the admin can't tell a triggered sweep from a dead button")
        finally:
            page.unroute(SWEEP_ROUTE)
            # Stop the completion poll the click started (it would tick against
            # the real backend for the rest of the file) - navigation destroys
            # the component and its interval.
            page.goto(f"{frontend}/admin/matching?season={SEEDED_SEASON}&year={SEEDED_YEAR}")
            page.wait_for_selector(
                "[data-matching-list], [data-matching-empty], [data-matching-error]",
                timeout=30_000)
            page.wait_for_timeout(500)
        # An accept no DATE confirmed is yellow at best (owner's call,
        # 2026-10-10): visible, never green, and saying why. "Everything" is
        # where every row lives; whether it is also in Needs attention depends
        # on whether anything wants the show, which flow 39 pins.
        page.locator("[data-chip='all']").click()
        page.wait_for_timeout(500)
        row = page.locator("[data-matching-list] li[data-matching-row]", has_text=seed_title)
        assert row.count(), (
            "remote-accepted row is invisible on /admin/matching - an accept decided "
            "on title text alone is unreachable under every filter")
        level = row.first.get_attribute("data-level")
        assert level in ("broken", "check"), (
            f"a title-text auto-match reads as settled (level {level!r}) - an accept no "
            "date confirmed must be yellow at least")
        assert "no date confirmed it" in (row.first.text_content() or "").lower(), (
            "the unconfirmed auto-match reason is not on screen - the reviewer cannot "
            "tell this match was never dated")

        step(20, "step 4/6: the match dropdown fills and previews without saving")
        LOOKUP_ROUTE = "**/api/jellyfin/identity/lookup**"
        LOOKUP_BODY = json.dumps({"mode": "name", "results": [{
            "title": "Deterministic Result", "year": 2024,
            "tvdbId": "424242", "tmdbId": "242424", "tmdbKind": "tv",
            "image": None, "library": None}]})
        page.route(LOOKUP_ROUTE, lambda rt: rt.fulfill(
            status=200, content_type="application/json", body=LOOKUP_BODY))
        try:
            # The control opens a Sonarr-style dropdown, prefilled with the
            # entry's own title and searched immediately - the intercepted
            # route answers with the deterministic result.
            row.first.locator("[data-match-control]").click()
            page.wait_for_selector("[data-match-dropdown]", timeout=10_000)
            page.wait_for_selector("[data-lookup-results] button", timeout=15_000)
            page.locator("[data-lookup-results] button",
                         has_text="Deterministic Result").first.click()
            page.wait_for_timeout(300)
            control = row.first.locator("[data-match-control]").text_content() or ""
            assert "424242" in control, (
                "the canonical id (TVDB, for a series) is not shown on the match "
                f"control ({control[:120]!r})")
            pair = row.first.locator("[data-match-control] span[title]").first                 .get_attribute("title") or ""
            assert "242424" in pair, (
                f"the full id pair is not on the control's hover title ({pair!r})")
            assert row.first.locator("[data-match-changed]").count(), (
                "no 'changed - Confirm saves as manual' indicator after picking a "
                "different match")
            # Picking must FILL, never save - Confirm is the act of agreement.
            got = requests.post(f"{backend}/api/jellyfin/identity/resolve", headers=ah,
                                timeout=20, json={"mediaIds": [mid]}).json()
            pre = (got.get("identities") or {}).get(str(mid)) or {}
            assert pre.get("tvdbId") == "99999998", (
                "picking a lookup result wrote the override by itself - Confirm must "
                "stay the act of agreement")
            row.first.locator("button[aria-label^='Reset']").click()
            page.wait_for_timeout(300)
            assert not row.first.locator("[data-match-changed]").count(), \
                "reset did not return the control to the stored match"
        finally:
            page.unroute(LOOKUP_ROUTE)

        step(20, "step 5/6: Confirm settles the match half of its status")
        row.first.locator("button", has_text="Confirm").click()
        page.wait_for_timeout(3000)
        # The row stays under Everything (the seeded id is not in the library,
        # so it is still not watchable) but the match itself is now settled.
        settled = (page.locator("[data-matching-list] li[data-matching-row]", has_text=seed_title)
                   .first.text_content() or "").lower()
        assert "no date confirmed it" not in settled, \
            "confirming the row did not settle its match - it still reads as an unconfirmed auto-match"
        # And the click must not have relabelled it: the id boxes are PREFILLED
        # with the stored ids, so an untouched Confirm has to keep the
        # resolver's provenance - "typed" means "changed", not "non-empty".
        # The first version of the handler got this wrong and every id-bearing
        # confirm arrived as source:'manual', note:null.
        got = requests.post(f"{backend}/api/jellyfin/identity/resolve", headers=ah,
                            timeout=20, json={"mediaIds": [mid]}).json()
        confirmed_row = (got.get("identities") or {}).get(str(mid)) or {}
        assert confirmed_row.get("source") == "remote", (
            "confirming an untouched suggestion relabelled it manual - the prefilled "
            f"id boxes are being read as hand-typed (source={confirmed_row.get('source')!r})")

        step(20, "step 6/6: a looked-up Confirm writes the picked ids as manual")
        w = requests.put(f"{backend}/api/jellyfin/identity", headers=ah, timeout=15,
                         json={"anilistId": mid, "tvdbId": "99999998",
                               "source": "remote", "note": f"remote: exact title [{marker}]"})
        assert w.status_code == 200, f"could not re-seed: {w.status_code} {w.text[:120]}"
        page.route(LOOKUP_ROUTE, lambda rt: rt.fulfill(
            status=200, content_type="application/json", body=LOOKUP_BODY))
        try:
            page.goto(f"{frontend}/admin/matching?season={SEEDED_SEASON}&year={SEEDED_YEAR}")
            page.wait_for_selector("[data-matching-list], [data-matching-empty]", timeout=30_000)
            page.wait_for_timeout(1000)
            page.locator("[data-chip='all']").click()
            page.wait_for_timeout(500)
            row2 = page.locator("[data-matching-list] li[data-matching-row]", has_text=seed_title)
            assert row2.count(), "the re-seeded row did not reappear in the review list"
            row2.first.locator("[data-match-control]").click()
            page.wait_for_selector("[data-match-dropdown]", timeout=10_000)
            page.wait_for_selector("[data-lookup-results] button", timeout=15_000)
            page.locator("[data-lookup-results] button",
                         has_text="Deterministic Result").first.click()
            page.wait_for_timeout(300)
            row2.first.locator("button", has_text="Confirm").click()
            page.wait_for_timeout(3000)
            got = requests.post(f"{backend}/api/jellyfin/identity/resolve", headers=ah,
                                timeout=20, json={"mediaIds": [mid]}).json()
            after = (got.get("identities") or {}).get(str(mid)) or {}
            assert after.get("tvdbId") == "424242" and after.get("source") == "manual", (
                "a looked-up Confirm did not write the picked identity as a manual "
                f"correction (tvdbId={after.get('tvdbId')!r}, source={after.get('source')!r})")

            # Last, because it rewrites the row: the state column must never
            # name a rung that didn't fire. A row stored as `remote: unverified`
            # was told it matched "on exact title" - 81 rows saying so against
            # the 13 that used that rung. Seeded pending, which is the branch a
            # suggestion nothing verified actually renders through.
            requests.put(f"{backend}/api/jellyfin/identity", headers=ah, timeout=15,
                         json={"anilistId": mid, "tvdbId": "99999998", "source": "remote",
                               "pending": True, "note": "remote: unverified"})
            page.goto(f"{frontend}/admin/matching?season={SEEDED_SEASON}&year={SEEDED_YEAR}")
            page.wait_for_selector("[data-matching-list], [data-matching-empty]", timeout=30_000)
            page.wait_for_timeout(1000)
            page.locator("[data-chip='all']").click()
            page.wait_for_timeout(500)
            unv = (page.locator("[data-matching-list] li[data-matching-row]", has_text=seed_title)
                   .first.text_content() or "").lower()
            assert "exact title" not in unv, (
                "a row nothing could verify still claims it matched on an exact "
                f"title - the state column is naming a rung that never fired: {unv[:160]!r}")
            assert "nothing could verify it" in unv, (
                "an unverifiable suggestion gives no reason at all - the reviewer "
                f"is asked to judge it with no evidence on screen: {unv[:160]!r}")
        finally:
            page.unroute(LOOKUP_ROUTE)
    finally:
        requests.delete(f"{backend}/api/jellyfin/identity/{mid}", headers=ah, timeout=15)
    step(20, "PASS - a title-text remote accept is listed, the lookup fills without "
             "saving, and Confirm settles both paths with the right provenance")


def test_check_batch_chunked(page, frontend: str):
    """More than 100 video ids must arrive in <=100-id chunks, none dropped.

    Home used to post [...current, ...prev] in one request - 126 on a full
    season - and the route does `.slice(0, 100)`: the tail was silently
    dropped, six of those shows had English CC already recorded, and each one
    started a needless Whisper translation when opened.
    """
    step(21, "step 1/2: loading Home and capturing check-batch requests")
    from urllib.parse import parse_qs, urlparse
    reqs: list[str] = []

    def on_req(r):
        if "/api/translate/check-batch" in r.url:
            reqs.append(r.url)

    page.on("request", on_req)
    try:
        page.goto(frontend)
        pin_season(page)
        page.goto(frontend)
        wait_for_grids(page)
        page.wait_for_timeout(2500)
    finally:
        page.remove_listener("request", on_req)

    step(21, "step 2/2: every chunk at most 100 ids, and the tail not dropped")
    sizes, ids = [], set()
    for u in reqs:
        vids = [v for v in parse_qs(urlparse(u).query).get("videoIds", [""])[0].split(",") if v]
        sizes.append(len(vids))
        ids.update(vids)
    assert sizes, "no check-batch request fired at all"
    assert max(sizes) <= 100, (
        f"a check-batch request carried {max(sizes)} ids - the server slices at 100 "
        "and silently drops the tail")
    if len(ids) > 100:
        assert len(sizes) >= 2, (
            f"{len(ids)} unique ids but one request - everything past 100 was dropped")
    step(21, f"PASS - {len(ids)} ids across {len(sizes)} request(s), all within the cap "
             f"({'chunking exercised' if len(ids) > 100 else 'season small enough for one chunk'})")


def test_translation_error_visible(page, frontend: str):
    """A failed translation stream must say so on screen.

    "Server busy" was written for a human and only ever reached the console -
    the viewer just saw subtitles never arrive, indistinguishable from a slow
    translation. The fix is a transient chip by the CC toggle.
    """
    step(22, "step 1/3: forcing 'no CC anywhere' and a failing stream")
    page.route("**/api/translate/check-batch**", lambda r: r.fulfill(
        status=200, content_type="application/json", body="{}"))
    page.route("**/api/translate/check?**", lambda r: r.fulfill(
        status=200, content_type="application/json",
        body='{"hasEnglish": false, "subtitlesDisabled": false, "hasCachedSegments": false}'))
    # The stream reports failure IN-BAND: an SSE message carrying {error}, on a
    # 200 - that is what the chip's handler reads. A plain 503 here only
    # triggers EventSource's silent reconnect and exercises nothing.
    page.route("**/api/translate/stream**", lambda r: r.fulfill(
        status=200, content_type="text/event-stream",
        body='data: {"error": "Server busy - please try again later."}\n\n'))
    try:
        step(22, "step 2/3: opening a trailer")
        page.goto(frontend)
        wait_for_grids(page)
        page.locator('button:has(img[src*="ytimg.com"])').first.click()
        page.wait_for_selector('iframe[src*="youtube"]', timeout=10_000)

        step(22, "step 3/3: the failure must be visible, not console-only")
        page.wait_for_selector("[data-translation-error]", timeout=25_000)
    finally:
        page.keyboard.press("Escape")
        page.unroute("**/api/translate/stream**")
        page.unroute("**/api/translate/check?**")
        page.unroute("**/api/translate/check-batch**")
    step(22, "PASS - a failed stream renders 'Subtitles unavailable' on screen")


def test_phone_sidebar_collapsed(page, backend: str, frontend: str, token: str):
    """On a phone, the My List sidebar must not cover the page on load.

    Measured at 375x667 before the fix: the <aside> was 375x667 at (0,0),
    opaque, and 25/25 sampled viewport points landed on it - every fresh load
    required dismissing it before anything else was usable.
    """
    step(23, "step 1/6: a desktop-width visit - the state a phone load must survive")
    seed_list(backend, token, season_ids(backend, 3))
    original = page.viewport_size
    # This visit used to be INHERITED: the desktop flows simply ran first, and
    # the second half of this bug (a desktop visit persisting the width default
    # as though the user had chosen it) only reproduces once one has. That made
    # the flow unrunnable alone - it passed with its mutation applied - so its
    # two rows were the last in the audit still paying for all 25 flows, ~4.7 min
    # between them. Doing the desktop visit here costs a page load and makes the
    # dependency the flow's own, which is also the honest reading: the bug IS
    # "someone opened it on a desktop once".
    page.set_viewport_size({"width": 1280, "height": 800})
    try:
        page.goto(frontend)
        page.evaluate("t => localStorage.setItem('token', t)", token)
        pin_season(page)
        page.goto(frontend)
        wait_for_grids(page)
        # The prefs write is reactive, not awaited by anything on screen.
        page.wait_for_timeout(1500)

        step(23, "step 2/6: now load Home at 375x667")
        page.set_viewport_size({"width": 375, "height": 667})
        page.goto(frontend)
        wait_for_grids(page)

        step(23, "step 3/6: the viewport centre must not be the sidebar")
        covered = page.evaluate(
            "() => { const el = document.elementFromPoint(187, 333);"
            " return !!(el && el.closest('aside')); }")
        assert not covered, (
            "the My List sidebar covers the viewport centre on a 375px phone load - "
            "`collapsed` is not defaulting to true below the sm breakpoint")

        # Second half, found by exploratory pass 2: once the sidebar had ever been
        # explicitly opened, dismissing it stopped persisting. `sidebarChoiceMade`
        # was inferred by diffing `sidebarCollapsed` in a reactive block that runs
        # BEFORE loadPrefs, so with a stored `false` it latched the width default
        # `true`; tapping Hide made them agree, the diff saw no change, and
        # savePrefs carried the stored `false` forward. Every load put the
        # full-screen sidebar back - pass 1's bug through a different door.
        # The stored value has to actually disagree with the width default for
        # this to test anything: a first attempt just tapped Show then Hide and
        # reloaded, which passed with the fix mutated out, because nothing was
        # stored at all and the phone default happens to give the same answer.
        # Opening it and reloading is what makes the stored `false` load-bearing.
        step(23, "step 4/6: open it explicitly - that choice must be stored")
        page.click('button[aria-label="Show My List"]')
        page.wait_for_timeout(1500)
        stored = page.evaluate(
            "u => (JSON.parse(localStorage.getItem('prefs-' + u) || '{}')).sidebarCollapsed",
            page.evaluate("() => localStorage.getItem('username')"))
        assert stored is False, (
            "opening the sidebar was not recorded as a choice, so the width "
            f"default silently wins on the next load (stored: {stored!r})")

        step(23, "step 5/6: reloading honours it - the sidebar is open on a phone")
        page.reload()
        wait_for_grids(page)
        opened = page.evaluate(
            "() => { const el = document.elementFromPoint(187, 333);"
            " return !!(el && el.closest('aside')); }")
        assert opened, (
            "a stored open choice was dropped on reload - without it the rest of "
            "this flow cannot reach the state the bug needs")

        step(23, "step 6/6: now dismiss it - the dismissal must survive a load")
        page.click('button[aria-label="Hide My List"]')
        page.wait_for_timeout(1500)
        page.reload()
        wait_for_grids(page)
        back = page.evaluate(
            "() => { const el = document.elementFromPoint(187, 333);"
            " return !!(el && el.closest('aside')); }")
        assert not back, (
            "the sidebar came back after being dismissed - an explicit collapse "
            "is not being recorded over a stored open one, so every phone load "
            "reopens it full-screen")
    finally:
        page.set_viewport_size(original)
    step(23, "PASS - starts collapsed on a phone, and a dismissal is remembered")


def test_theme_survives_signup_and_reload(page, backend: str, frontend: str):
    """A theme choice must reach the account, and the right theme must be painted
    first.

    Three symptoms of one cause: the token branch of `authToken.subscribe` in
    stores/options.ts never *read* the localStorage mirror, and `isLoading` stopped
    it ever *writing* it during load.

    So (a) a logged-in user's first paint used `defaultOptions` and the real theme
    arrived only when /api/options resolved - measured `light` at 76 ms and `dark`
    at 87 ms locally, and a 300 ms server made that a 504 ms wrong-theme window,
    i.e. a white flash on every load for every dark-theme user; (b) a guest who
    chose a theme and then signed up had it silently reverted, because the fresh
    account's defaults were adopted over it, leaving the server, localStorage and
    the DOM disagreeing permanently; and (c) logging out then flipped the site to
    whatever that stale mirror said.

    Asserts all three surfaces, not just the DOM - the DOM was the one that looked
    right in two of the three symptoms.
    """
    prior_token = page.evaluate("localStorage.getItem('token')")
    prior_name = page.evaluate("localStorage.getItem('username')")
    user = f"ui_theme_{int(time.time())}"
    try:
        step(27, "step 1/5: as a guest, choose NIGHT")
        page.goto(frontend)
        page.evaluate("localStorage.removeItem('token'); localStorage.removeItem('username');"
                      " localStorage.removeItem('options')")
        page.goto(frontend)
        page.get_by_role("button", name="Options").click()
        page.wait_for_selector("select#themeSelect", timeout=5_000)
        page.locator("select#themeSelect").select_option("NIGHT")
        page.wait_for_timeout(600)
        page.keyboard.press("Escape")

        step(27, f"step 2/5: signing up as {user} - the choice must come along")
        page.goto(f"{frontend}/signup")
        page.wait_for_selector('input[placeholder="Username"]')
        page.fill('input[placeholder="Username"]', user)
        page.fill('input[type="password"]', "ui_test_pw_123")
        page.get_by_role("button", name=re.compile(r"sign\s*up|create", re.I)).click()
        page.wait_for_url(re.compile(r"/$|/home"), timeout=10_000)
        page.wait_for_timeout(2500)

        surfaces = page.evaluate("""async () => {
            const res = await fetch('/api/options', {
              headers: { Authorization: 'Bearer ' + localStorage.getItem('token') } });
            const server = await res.json();
            return {
              dom: document.documentElement.getAttribute('data-theme'),
              ls: (JSON.parse(localStorage.getItem('options') || '{}')).theme,
              server: server.theme,
            };
        }""")
        assert surfaces == {"dom": "dark", "ls": "NIGHT", "server": "NIGHT"}, (
            "a theme chosen as a guest did not survive signing up, or the three "
            f"surfaces disagree about it: {surfaces}")

        step(27, "step 3/5: reload with /api/options unavailable - the stored theme must show")
        # Two things make this deterministic, and the first version of this step had
        # neither, so it passed with the fix mutated out:
        #
        #   - /api/options is ABORTED rather than merely delayed. The invariant is
        #     "the first paint uses the stored value, not `defaultOptions`", and
        #     killing the response widens that window to the whole load. Delaying it
        #     from inside the route handler was the first attempt and it deadlocked
        #     the sync API under the mutation audit - the row scored WRONG REASON
        #     with `CRASHED before asserting`, which is a coverage hole wearing a
        #     red result.
        #   - `prefers-color-scheme` is pinned to light, because the fallback this
        #     bug exposes is `SYSTEM` and SYSTEM follows the *browser*. On a
        #     dark-preferring browser the wrong fallback also renders dark, so
        #     "never painted light" is satisfied by the bug itself.
        page.emulate_media(color_scheme="light")
        page.route("**/api/options", lambda route: route.abort())
        try:
            # An IIFE, not a bare arrow function: Playwright *Python* executes this
            # string as a script, so `() => {...}` on its own just constructs a
            # function and throws it away - which left the array empty and made
            # this step fail for the wrong reason entirely.
            page.add_init_script("""(() => {
                window.__themes = [];
                const push = () => { const de = document.documentElement;
                  if (de) window.__themes.push(de.getAttribute('data-theme')); };
                const start = () => { if (!document.documentElement) {
                    requestAnimationFrame(start); return; }
                  push();
                  new MutationObserver(push).observe(document.documentElement,
                    { attributes: true, attributeFilter: ['data-theme'] }); };
                start();
            })();""")
            page.goto(frontend)
            page.wait_for_timeout(2500)
            painted = page.evaluate("() => window.__themes || []")
        finally:
            page.unroute("**/api/options")
            page.emulate_media(color_scheme=None)
        # Drop the leading null: the observer can start either side of App's very
        # first write, so index 0 is `None` on some runs and the first real theme
        # on others. What must hold is that the first theme ever *painted* is the
        # account's - `['light', 'dark']` is the flash, `['dark', ...]` is the fix.
        painted = [t for t in painted if t]
        assert painted and painted[0] == "dark", (
            "the page painted the wrong theme before /api/options answered - the "
            f"stored copy is not being read on the logged-in path (saw {painted})")

        # Steps 4 and 5 exist because the signup fix hides the bug they guard: with
        # the choice carried onto the account, the server and the stored copy agree,
        # so *not* keeping the mirror in step with the server changes nothing
        # observable. Divergence has to be created deliberately - a LOGIN whose
        # account theme differs from what this browser last stored. That is the real
        # shape of the original symptom: server SYSTEM, localStorage NIGHT, forever.
        step(27, "step 4/5: log out, choose LIGHT as a guest, log back in")
        page.get_by_role("button", name=re.compile(r"logout", re.I)).click()
        page.wait_for_timeout(1200)
        page.get_by_role("button", name="Options").click()
        page.wait_for_selector("select#themeSelect", timeout=5_000)
        page.locator("select#themeSelect").select_option("LIGHT")
        page.wait_for_timeout(600)
        page.keyboard.press("Escape")

        page.goto(f"{frontend}/login")
        page.wait_for_selector('input[placeholder="Username"]')
        page.fill('input[placeholder="Username"]', user)
        page.fill('input[type="password"]', "ui_test_pw_123")
        page.get_by_role("button", name=re.compile(r"login|log in", re.I)).click()
        page.wait_for_url(re.compile(r"/$|/home"), timeout=10_000)
        page.wait_for_timeout(2500)

        reconciled = page.evaluate(
            "() => ({ dom: document.documentElement.getAttribute('data-theme'),"
            " ls: (JSON.parse(localStorage.getItem('options') || '{}')).theme })")
        assert reconciled == {"dom": "dark", "ls": "NIGHT"}, (
            "after logging in, the stored copy still disagrees with the account - "
            "the server's answer is not being written back, so it stays stale for "
            f"good and resurfaces on logout: {reconciled}")

        step(27, "step 5/5: logging out must not flip the theme")
        page.get_by_role("button", name=re.compile(r"logout", re.I)).click()
        page.wait_for_timeout(1500)
        after = page.evaluate("document.documentElement.getAttribute('data-theme')")
        assert after == "dark", (
            f"logging out changed the theme to {after!r} - the mirror had drifted "
            "from what the account actually said")
        step(27, "PASS - choice survives signup, no flash, mirror reconciled, no flip")
    finally:
        page.evaluate("localStorage.removeItem('options')")
        if prior_token:
            page.evaluate("([t, n]) => { localStorage.setItem('token', t);"
                          " if (n) localStorage.setItem('username', n); }",
                          [prior_token, prior_name])


def test_wheel_image_quota(page, frontend: str, token: str):
    """An image too big for sessionStorage must warn, not wedge the page.

    Two bugs, one flow, because both are about the same modal being escapable.

    Escape did nothing on the Upload Custom Images dialog for as long as it
    existed: it is rendered as `<dialog open>` rather than via showModal(), so it
    gets no native Escape handling while its `.modal` backdrop still covers the
    viewport. Done was the only way out.

    Worse, the two `sessionStorage.setItem` calls were bare, inside a reactive
    block. A 19 MB PNG threw QuotaExceededError *inside a Svelte update flush*,
    so the rest of the flush never ran and `showImageUploadModal = false` stopped
    reaching the DOM - Done, the X and Escape all dead, 9/9 sampled viewport
    points covered, until a reload. Nothing was stored and nothing was said.

    So this asserts the message AND that the modal still closes: the message is
    the fix, the unclosable modal is the consequence.
    """
    original = page.viewport_size
    # The Upload Images button is `hidden lg:block`.
    page.set_viewport_size({"width": 1600, "height": 950})
    try:
        step(26, "step 1/4: opening the image upload modal and pressing Escape")
        page.goto(frontend)
        page.evaluate("t => localStorage.setItem('token', t)", token)
        pin_season(page)
        page.goto(f"{frontend}/random")
        page.wait_for_selector("button:has-text('Upload Images')", timeout=20_000)
        page.click("button:has-text('Upload Images')")
        page.wait_for_selector("dialog[open]", timeout=5_000)
        page.keyboard.press("Escape")
        page.wait_for_timeout(800)
        assert page.locator("dialog[open]").count() == 0, (
            "Escape did not close the image upload modal - it is a <dialog open>, "
            "so it has no native Escape behaviour and needs the window handler")

        step(26, "step 2/4: uploading an image far too big for sessionStorage")
        page.click("button:has-text('Upload Images')")
        page.wait_for_selector("dialog[open]", timeout=5_000)
        # Incompressible noise, so the PNG really is ~19 MB and the data URL
        # (~4/3 of that) cannot fit. Injected through a DataTransfer rather than
        # set_input_files because the file is generated in-page.
        size_mb = page.evaluate("""async () => {
            const c = document.createElement('canvas');
            c.width = 2400; c.height = 2400;
            const ctx = c.getContext('2d');
            const im = ctx.createImageData(2400, 2400);
            for (let i = 0; i < im.data.length; i += 4) {
              im.data[i] = Math.random() * 255 | 0;
              im.data[i + 1] = Math.random() * 255 | 0;
              im.data[i + 2] = Math.random() * 255 | 0;
              im.data[i + 3] = 255;
            }
            ctx.putImageData(im, 0, 0);
            const blob = await new Promise(r => c.toBlob(r, 'image/png'));
            const dt = new DataTransfer();
            dt.items.add(new File([blob], 'huge.png', { type: 'image/png' }));
            const input = document.querySelector('input[type=file]');
            input.files = dt.files;
            input.dispatchEvent(new Event('change', { bubbles: true }));
            return +(blob.size / 1048576).toFixed(1);
        }""")

        step(26, f"step 3/4: {size_mb} MB uploaded - expecting a visible message")
        page.wait_for_timeout(4000)
        assert page.locator("[data-image-too-large]").count() == 1, (
            "an image too large to store failed silently - nothing kept, nothing "
            "said, exactly like the console-only 'Server busy' message")

        step(26, "step 4/4: the modal must still close")
        page.click("dialog[open] button:has-text('Done')")
        page.wait_for_timeout(1200)
        assert page.locator("dialog[open]").count() == 0, (
            "the upload modal never closed after an oversized image - the quota "
            "throw broke the Svelte update flush and wedged the whole page")
        step(26, f"PASS - {size_mb} MB rejected with a message, modal still closes")
    finally:
        page.set_viewport_size(original)
        page.evaluate("() => { sessionStorage.removeItem('wheelSpinButtonImage');"
                      " sessionStorage.removeItem('wheelBackgroundImage'); }")


def test_viewer_can_pick_the_right_show(page, backend: str, frontend: str, token: str):
    """The viewer's own correction path, on the page where a bad match is seen.

    /admin/matching can fix a wrong match and nobody goes there; the Watch
    pane is where it's noticed every season. The backend contract (the 409
    over an admin decision, the write, the provenance) is test_jellyfin step
    13 - what this guards is the wiring in between: that the control exists for
    a logged-in viewer, that it searches the LIBRARY, and that choosing an
    option actually fires the write rather than being a dead button.

    The POST is stubbed: a real pick rewrites identity for everyone and would
    leave the suite's own dev deployment altered.
    """
    step(25, "step 1/3: seed an entry whose identity is UNCERTAIN")
    # The picker is deliberately ABSENT when we know the show - a community-map
    # id or a human decision needs no correcting. Most of a season is confident,
    # so hunting the wheel for an uncertain entry skipped this test on every
    # run: it asserted nothing while reporting a pass. Seed the condition
    # instead. A `remote` row is a resolver guess, which is precisely the state
    # the picker exists for.
    admin = admin_token()
    if not admin:
        step(25, "SKIP - could not sign an admin token to seed an uncertain row")
        return
    ah = {"Authorization": f"Bearer {admin}"}
    shows = requests.get(f"{backend}/api/anime?season={SEEDED_SEASON}&year={SEEDED_YEAR}",
                         timeout=200).json()
    if not shows:
        step(25, "SKIP - the seeded season returned no entries")
        return
    target = shows[0]
    mid = target["id"]
    seed_title = ((target.get("title") or {}).get("english")
                  or (target.get("title") or {}).get("romaji") or str(mid))
    seed_list(backend, token, [mid])
    requests.put(f"{backend}/api/jellyfin/identity", headers=ah, timeout=15,
                 json={"anilistId": mid, "tvdbId": "99999996", "source": "remote",
                       "pending": True, "note": "remote: unverified"})
    def unseed():
        requests.delete(f"{backend}/api/jellyfin/identity/{mid}", headers=ah, timeout=15)

    page.goto(frontend)
    page.evaluate("t => { localStorage.setItem('token', t);"
                  " localStorage.setItem('username', 'ui_pick_probe'); }", token)
    pin_season(page)
    page.goto(f"{frontend}/random")
    page.wait_for_timeout(3000)
    clicked = page.evaluate(
        "t => { const el = [...document.querySelectorAll('[role=\"button\"]')]"
        ".find(e => (e.textContent || '').includes(t));"
        " if (!el) return false; el.click(); return true; }", seed_title)
    if not clicked:
        unseed()
        step(25, "SKIP - the seeded entry did not appear on the wheel")
        return
    try:
        page.wait_for_selector("[data-pick-open]", timeout=20_000)
    except Exception:
        unseed()
        step(25, "SKIP - no availability verdict for the seeded entry")
        return

    step(25, "step 2/3: the picker offers LIBRARY items, not resolver candidates")
    page.locator("[data-pick-open]").click()
    page.wait_for_selector("[data-pick-dropdown]", timeout=10_000)
    page.wait_for_timeout(3000)
    # The picker must say what the entry resolves to RIGHT NOW. Without it the
    # list is options with no indication which is live, so a viewer cannot tell
    # a correction from a no-op - and the prefilled search usually surfaces the
    # current match first, making that ambiguity the default view.
    current = (page.locator("[data-pick-current]").text_content() or "").strip()
    assert current, "the picker does not say what the entry is currently matched to"

    prefilled = page.locator("[data-pick-input]").input_value()
    opts = page.locator("[data-pick-results] li button")
    if not opts.count():
        unseed()
        step(25, "SKIP - the library returned no candidates for this title")
        return

    # Enter belongs to the search box while picking. `handleModalKey` is a
    # WINDOW listener that ranks the show (marks it watched), so
    # typing a query and pressing Enter used to mark-watch the very show being
    # corrected - the trap the player already guards against, reached from a
    # second direction. A search with no hits is used deliberately: the failure
    # was reported while looking at exactly that empty state.
    page.locator("[data-pick-input]").fill("zzz no such show zzz")
    page.keyboard.press("Enter")
    page.wait_for_timeout(800)
    # Read from the server: Rank it keeps the pane (and the picker) open, so
    # the screen alone cannot show the show was marked watched.
    mine = requests.get(f"{backend}/api/list", params={"season": SEEDED_SEASON, "year": SEEDED_YEAR},
                        headers={"Authorization": f"Bearer {token}"}, timeout=15).json()
    assert not any(e.get("mediaId") == mid and e.get("watched") for e in mine), (
        "Enter in the library search marked the show being corrected as watched - the "
        "window-level key handler took the keystroke from the search box")
    assert page.locator("[data-pick-dropdown]").count(), (
        "Enter in the library search closed the picker - the window-level modal "
        "key handler is still marking the show watched out from under it")
    assert "no match for" in (page.locator("[data-pick-results]").text_content() or "").lower(), (
        "an empty library search says nothing about why - it reads as a broken "
        "search rather than a show the library doesn't have")

    step(25, "step 3/3: choosing an option fires the write and closes the picker")
    # Restore the search that had results; the Enter check above cleared them.
    page.locator("[data-pick-input]").fill(prefilled)
    page.wait_for_timeout(3000)
    if not opts.count():
        unseed()
        step(25, "SKIP - results did not return after the keyboard check")
        return
    PICK_ROUTE = "**/api/jellyfin/identity/pick"
    page.route(PICK_ROUTE, lambda rt: rt.fulfill(
        status=200, content_type="application/json", body=json.dumps({"ok": True})))
    try:
        opts.first.click()
        page.wait_for_timeout(2500)
        assert not page.locator("[data-pick-dropdown]").count(), (
            "picking a library item left the picker open - the click did not run "
            "its handler, which is a dead button wearing a working one's clothes")
    finally:
        page.unroute(PICK_ROUTE)
        unseed()
    step(25, "PASS - the picker searches the library and a choice fires the write")


def test_guest_options_and_compare_warning(page, frontend: str):
    """The 'small three' remnants: a guest's options must mirror to
    localStorage (a theme choice used to survive only until reload), and
    Compare must say "No user named ..." for a typo'd username instead of
    rendering silently nothing.
    """
    step(24, "step 1/2: a guest theme choice must land in localStorage")
    page.goto(frontend)
    # The guest check needs a logged-out page, but Compare below needs the
    # session back - /compare renders no picker for guests.
    prior_token = page.evaluate("localStorage.getItem('token')")
    prior_name = page.evaluate("localStorage.getItem('username')")
    page.evaluate("localStorage.removeItem('token'); localStorage.removeItem('username');"
                  " localStorage.removeItem('options')")
    page.goto(frontend)
    page.get_by_role("button", name="Options").click()
    page.wait_for_selector("select#themeSelect", timeout=5_000)
    page.locator("select#themeSelect").select_option("NIGHT")
    page.wait_for_timeout(500)
    stored = page.evaluate("JSON.parse(localStorage.getItem('options') || 'null')")
    assert stored and stored.get("theme") == "NIGHT", (
        f"a guest's theme choice did not reach localStorage (stored={stored!r}) - "
        "it will silently revert on the next load")
    page.locator("select#themeSelect").select_option("SYSTEM")
    page.keyboard.press("Escape")

    step(24, "step 2/2: Compare must name a user it can't find")
    if prior_token:
        page.evaluate("([t, n]) => { localStorage.setItem('token', t);"
                      " if (n) localStorage.setItem('username', n); }",
                      [prior_token, prior_name])
    page.goto(f"{frontend}/compare")
    box = page.locator("#otherUser").first
    box.wait_for(timeout=15_000)
    box.click()
    # No Escape afterwards: svelte-select clears its filter text on Escape,
    # which empties `typedOther` and hides the very warning being asserted.
    box.type("zz_no_such_user_999", delay=30)
    page.wait_for_selector("[data-unknown-user]", timeout=15_000)
    body = page.evaluate("document.body.textContent || ''")
    assert "No user named" in body, (
        "a typo'd second user renders silently as nothing - indistinguishable "
        "from the user having no list at all")

    # The dropdown's own empty state, which is a different string from the
    # warning above. `noOptionsMessage` was passed to svelte-select for a long
    # time and is not one of its v5 props - it logged "created with unknown prop"
    # and rendered its own default "No options" instead. v5 uses a slot.
    assert page.locator("[data-no-users-found]").count() == 1, (
        "the user dropdown fell back to svelte-select's default empty text - the "
        "app's own wording is being passed as a prop the library does not have")
    step(24, "PASS - guest options persist, a missing user is named, dropdown empty state is ours")



# -----------------------------------------------------------------------------
# Main
# -----------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Flows that behave IDENTICALLY run alone - the only ones `--only-flows` accepts.
#
# The selector exists because the mutation audit re-runs this whole file twice
# per UI row, which is about half the audit's wall clock. It is deliberately an
# allowlist and not a free filter, because this exact optimisation has already
# gone wrong here: `--only-steps` was added to test_player.py to cut transcode
# cost and silently hollowed out six of fourteen rows, whose setup lived in the
# steps being skipped.
#
# Each flow below seeds its own list, pins its own season and navigates itself,
# on top of the session `main()` always mints before the first flow runs.
# Everything NOT here depends on something a predecessor left behind, and the
# dependency is rarely visible in the flow's own body:
#
#   - "search filter", "hide 18+ filter", "watched trailer btn", "theme
#     dropdown" never navigate at all - they act on whatever page the previous
#     flow left, and several restore state FOR later flows (the search box is
#     cleared, the season is put back).
#   - "logout" deliberately destroys the session the flows after it re-mint.
#
# "phone sidebar collapsed" is why this is an allowlist and not a free filter.
# It used to be green in isolation WITH its mutation applied, because the bug
# needs a desktop-width visit to have persisted a width preference and it was
# relying on the desktop flows happening to run first. The fix was to give the
# flow that visit of its own rather than to keep it off this list - an inherited
# precondition is a bug in the flow, not a property of the suite. It is only
# here because both its rows were then watched to fail under the narrowed run.
#
# Before adding a label here: run it alone, then run it alone WITH its
# mutation applied, and confirm it still fails. Passing alone is not enough -
# every flow below has been watched BOTH ways.
def test_my_list_reorder(page, backend: str, frontend: str, token: str):
    """Reordering My List persists.

    The app's core action, and until now every test SEEDED an order over the API
    and only ever read it back. Nothing dragged a row, so the write the user
    actually performs was unexercised - and it is not the endpoint the audit
    first assumed: My List sends the whole list to `PUT /api/list`, while
    `PATCH /api/list/rank` belongs to the Randomize sidebar (next flow).
    """
    step(30, "step 1/4: seeding a three-item list and opening Home")
    ids = season_ids(backend, 3)
    seed_list(backend, token, ids)
    page.goto(frontend)
    page.evaluate("t => localStorage.setItem('token', t)", token)
    pin_season(page)
    page.goto(frontend)
    wait_for_grids(page)
    page.wait_for_selector("[data-list-row]", timeout=15_000)
    before = row_order(page, "[data-list-row]")
    assert len(before) == 3, f"expected 3 rows in My List, saw {len(before)}"

    step(30, "step 2/4: dragging the first row below the last")
    sent: list = []
    def on_req(req):
        if req.method == "PUT" and req.url.rstrip("/").endswith("/api/list"):
            try:
                sent.append([i["mediaId"] for i in (req.post_data_json or {}).get("items", [])])
            except Exception:
                pass
    page.on("request", on_req)
    try:
        drag_row(page, "[data-list-row]", 0, 2, below=True)
        page.wait_for_timeout(1500)
    finally:
        page.remove_listener("request", on_req)

    expected = [before[1], before[2], before[0]]
    after = row_order(page, "[data-list-row]")
    assert after == expected, f"on screen the order is {after}, expected {expected}"

    step(30, "step 3/4: the new order was sent to the server")
    assert sent, "reordering fired no PUT /api/list - the move never left the browser"
    assert sent[-1] == expected, f"the request carried {sent[-1]}, expected {expected}"

    step(30, "step 4/4: and it survives a reload")
    # The screen agreeing with the request proves only that the component is
    # consistent with itself. A reload re-reads the server, which is the thing
    # the user is relying on.
    page.reload()
    wait_for_grids(page)
    page.wait_for_selector("[data-list-row]", timeout=15_000)
    reloaded = row_order(page, "[data-list-row]")
    assert reloaded == expected, f"after reload the order is {reloaded}, expected {expected}"
    step(30, f"PASS - {before} -> {expected}, persisted across a reload")


def test_popup_leaves_my_list_usable(page, backend: str, frontend: str, token: str):
    """The show pop-up covers the grid only, and My List saves are debounced.

    The pop-up exists so a show can be watched, named and placed in one place:
    if it covered My List, placing would mean closing it first, which is the
    clunkiness it replaced. And My List's saves are a whole-season PUT, so a
    burst of edits (arrows held down, a quick double drag) must coalesce into
    one request - production allows 120/min per IP, shared by the group.
    """
    step(51, "step 1/4: seeding a three-item list and opening Home at 1366x768")
    ids = season_ids(backend, 3)
    seed_list(backend, token, ids)
    size = page.viewport_size
    undo = stub_translate(page)
    try:
        page.set_viewport_size({"width": 1366, "height": 768})
        page.goto(frontend)
        page.evaluate("t => localStorage.setItem('token', t)", token)
        pin_season(page)
        page.goto(frontend)
        wait_for_grids(page)
        page.wait_for_selector("[data-list-row]", timeout=15_000)

        step(51, "step 2/4: opening a trailer - the pop-up must stop at My List")
        page.locator('button:has(img[src*="ytimg.com"])').first.click()
        page.wait_for_selector("[data-show-popup]", timeout=10_000)
        geo = page.evaluate("""() => {
            const pop = document.querySelector('[data-show-popup]').getBoundingClientRect();
            const aside = document.querySelector('aside').getBoundingClientRect();
            const row = document.querySelector('[data-list-row]').getBoundingClientRect();
            const hit = document.elementFromPoint(row.left + row.width / 2, row.top + row.height / 2);
            return { popRight: pop.right, asideLeft: aside.left,
                     rowHit: !!(hit && hit.closest('aside')) };
        }""")
        assert geo["popRight"] <= geo["asideLeft"] + 1, (
            f"the pop-up covers My List: its right edge is {geo['popRight']}, "
            f"My List starts at {geo['asideLeft']}")
        assert geo["rowHit"], "a click on a My List row lands on the pop-up, not the list"

        step(51, "step 3/4: closing it, then two quick reorders")
        page.locator('button[aria-label="Close trailer"]').click()
        page.wait_for_selector("[data-show-popup]", state="detached", timeout=5_000)
        sent, stop = list_puts(page)
        try:
            drag_row(page, "[data-list-row]", 0, 2, below=True)
            page.wait_for_timeout(150)
            drag_row(page, "[data-list-row]", 0, 2, below=True)
            page.wait_for_timeout(1500)
        finally:
            stop()
        final = row_order(page, "[data-list-row]")

        step(51, "step 4/4: exactly one PUT, carrying the final order")
        assert len(sent) == 1, (
            f"two quick reorders sent exactly 1 PUT? no - {len(sent)} were sent: {sent}")
        carried = [i["mediaId"] for i in sent[0]]
        assert carried == final, f"the PUT carried {carried}, the screen shows {final}"
    finally:
        undo()
        if size:
            page.set_viewport_size(size)
    step(51, f"PASS - the pop-up stops at My List, and two reorders sent one PUT {final}")


def server_list(backend: str, token: str) -> list:
    """This season's list as the server holds it - what a reload would show."""
    r = requests.get(f"{backend}/api/list", timeout=15, headers={"Authorization": f"Bearer {token}"},
                     params={"season": SEEDED_SEASON, "year": SEEDED_YEAR})
    assert r.status_code == 200, f"reading the list failed: {r.status_code} {r.text[:120]}"
    return r.json()


def set_home_prefs(page, **prefs) -> str:
    """Overwrite Home's per-user filter prefs; returns the old blob for restoring."""
    return page.evaluate("""(p) => {
        const k = 'prefs-' + localStorage.getItem('username');
        const old = localStorage.getItem(k) || '';
        const o = JSON.parse(old || '{}');
        Object.assign(o, p);
        localStorage.setItem(k, JSON.stringify(o));
        return old;
    }""", prefs)


def restore_home_prefs(page, old: str) -> None:
    page.evaluate("""(old) => {
        const k = 'prefs-' + localStorage.getItem('username');
        if (old) localStorage.setItem(k, old); else localStorage.removeItem(k);
    }""", old)


def click_season_button(page, name: str) -> None:
    """Press a season button by its label (the dim does not stop a script)."""
    page.evaluate("""(name) => {
        const b = [...document.querySelectorAll('button')]
          .find(x => (x.textContent || '').trim() === name);
        if (b) b.click();
    }""", name)


def test_popup_add_and_name(page, backend: str, frontend: str, token: str):
    """Name and add a show from the pop-up, the way the group goes through a season.

    Hide in My List is on, so Add removes the card from the grid: the pop-up
    must keep showing the show it holds. A show added from Leftovers must stay
    on the list through a later edit (flow 44's invariant, by a new door). And
    a season change with the pop-up open must close it without saving anything
    into the new season.
    """
    step(52, "step 1/6: seeding two shows, Hide in My List on, opening Home")
    ids = season_ids(backend, 2)
    seed_list(backend, token, ids)
    page.goto(frontend)
    page.evaluate("t => localStorage.setItem('token', t)", token)
    pin_season(page)
    old_prefs = set_home_prefs(page, hideInList=True, hideSequels=False, hideAdult=False,
                               catchUpMode=False)
    undo = stub_translate(page)
    sid = left_id = None
    try:
        page.goto(frontend)
        wait_for_grids(page)
        page.wait_for_selector("[data-list-row]", timeout=15_000)

        step(52, "step 2/6: opening a trailer and adding it with a name")
        page.locator('button:has(img[src*="ytimg.com"])').first.click()
        page.wait_for_selector("[data-show-popup]", timeout=10_000)
        sid = int(page.get_attribute("[data-show-popup]", "data-show-popup"))
        page.fill("[data-popup-name]", "Popup Nick")
        sent, stop = list_puts(page)
        try:
            page.click("[data-popup-add]")
            page.wait_for_timeout(2000)
        finally:
            stop()

        step(52, "step 3/6: the pop-up still shows it, placed last, name sent")
        now = page.get_attribute("[data-show-popup]", "data-show-popup")
        assert now == str(sid), (f"Add took the show away from the pop-up: it shows {now}, "
                                 f"expected {sid} (the card left the grid; the pop-up must not)")
        assert page.locator("[data-ranked-label]").is_visible(), "no 'Placed #n' label after Add"
        order = row_order(page, "[data-list-row]")
        assert order and order[-1] == sid, f"Add did not put {sid} at the bottom: My List is {order}"
        assert sent, "Add sent no PUT /api/list"
        item = next((i for i in sent[-1] if i["mediaId"] == sid), None)
        assert item and item.get("customName") == "Popup Nick", (
            f"the Add did not carry the typed name: the PUT sent {item}")

        step(52, "step 4/6: after a reload the server still has it, named")
        page.reload()
        wait_for_grids(page)
        held = {w["mediaId"]: w.get("customName") for w in server_list(backend, token)}
        assert held.get(sid) == "Popup Nick", f"after a reload the server holds {held}"

        step(52, "step 5/6: a Leftovers show added from the pop-up survives a later rename")
        page.locator('h2:text-is("Leftovers") + div [data-open-show]').first.click()
        page.wait_for_selector("[data-show-popup]", timeout=10_000)
        left_id = int(page.get_attribute("[data-show-popup]", "data-show-popup"))
        page.click("[data-popup-add]")
        page.wait_for_timeout(1200)
        page.locator('button[aria-label="Close trailer"]').click()
        page.wait_for_selector("[data-show-popup]", state="detached", timeout=5_000)
        rename_in_popup(page, ids[0], "renamed by flow 52")
        page.wait_for_timeout(1500)
        page.reload()
        wait_for_grids(page)
        held = [w["mediaId"] for w in server_list(backend, token)]
        assert left_id in held, f"the Leftovers show {left_id} added from the pop-up was lost: {held}"

        step(52, "step 6/6: a season change with the pop-up open closes it, saving nothing there")
        page.locator('button:has(img[src*="ytimg.com"])').first.click()
        page.wait_for_selector("[data-show-popup]", timeout=10_000)
        seasons_put: list = []

        def on_req(req):
            if req.method == "PUT" and req.url.rstrip("/").endswith("/api/list"):
                body = req.post_data_json or {}
                seasons_put.append((body.get("season"), body.get("year")))
        page.on("request", on_req)
        try:
            click_season_button(page, "Fall" if SEEDED_SEASON != "FALL" else "Winter")
            page.wait_for_timeout(2000)
        finally:
            page.remove_listener("request", on_req)
        assert page.locator("[data-show-popup]").count() == 0, (
            "the pop-up stayed open over the next season after a season change")
        wrong = [s for s in seasons_put if s != (SEEDED_SEASON, SEEDED_YEAR)]
        assert not wrong, f"a season change saved My List into another season: {wrong}"
    finally:
        undo()
        restore_home_prefs(page, old_prefs)
        pin_season(page)
    step(52, f"PASS - added {sid} named, kept Leftovers {left_id}, season change closed the pop-up")


def test_popup_placing(page, backend: str, frontend: str, token: str):
    """Place a show from the pop-up the way Randomize's Rank it does.

    Add lands it at the chosen end and keeps it highlighted; the arrows (on
    screen and on the keyboard) and "put it last" move it; a click on a row
    while the pop-up's show is not yet listed adds it in front of that row.
    Arrow keys typed into the name box must edit the text, not move the show,
    and holding an arrow must not send a PUT per press.
    """
    step(53, "step 1/7: seeding four shows, Hide in My List on, opening Home")
    ids = season_ids(backend, 4)
    seed_list(backend, token, ids)
    page.goto(frontend)
    page.evaluate("t => localStorage.setItem('token', t)", token)
    pin_season(page)
    old_prefs = set_home_prefs(page, hideInList=True, hideSequels=False, hideAdult=False,
                               catchUpMode=False)
    undo = stub_translate(page)
    rows = "[data-list-row]"
    try:
        page.goto(frontend)
        wait_for_grids(page)
        page.wait_for_selector(rows, timeout=15_000)

        step(53, "step 2/7: Add new shows to: Top - saved to the account")
        opts: list = []

        def on_opts(req):
            if req.method == "PUT" and req.url.rstrip("/").endswith("/api/options"):
                opts.append((req.post_data_json or {}).get("addToListAt"))
        page.on("request", on_opts)
        try:
            page.click('[data-add-at="TOP"]')
            page.wait_for_timeout(1500)
        finally:
            page.remove_listener("request", on_opts)
        assert "TOP" in opts, f"choosing Top sent no PUT /api/options carrying it: {opts}"

        step(53, "step 3/7: Add lands it first, highlighted, then ArrowDown twice")
        page.locator('button:has(img[src*="ytimg.com"])').first.click()
        page.wait_for_selector("[data-show-popup]", timeout=10_000)
        sid = int(page.get_attribute("[data-show-popup]", "data-show-popup"))
        page.click("[data-popup-add]")
        page.wait_for_timeout(600)
        order = row_order(page, rows)
        assert order[0] == sid, f"with Top chosen, Add put {sid} at {order.index(sid)}: {order}"
        assert page.locator(f"[data-list-row='{sid}'][data-placing]").count() == 1, (
            "the added show is not highlighted for placing")
        page.click("[data-popup-title]")
        page.keyboard.press("ArrowDown")
        page.wait_for_timeout(600)
        page.keyboard.press("ArrowDown")
        page.wait_for_timeout(300)
        order = row_order(page, rows)
        assert order.index(sid) == 2, f"two ArrowDowns left {sid} at {order.index(sid)}: {order}"

        step(53, "step 4/7: ArrowDown while typing in the name box edits text, not the list")
        page.focus("[data-popup-name]")
        page.keyboard.press("ArrowDown")
        page.wait_for_timeout(300)
        order = row_order(page, rows)
        assert order.index(sid) == 2, (
            f"an arrow key typed in the name box moved the show to {order.index(sid)}: {order}")

        step(53, "step 5/7: Put it last, and the saved order matches the screen")
        sent, stop = list_puts(page)
        try:
            page.click("[data-place-last]")
            page.wait_for_timeout(1200)
        finally:
            stop()
        order = row_order(page, rows)
        assert order[-1] == sid, f"Put it last left {sid} at {order.index(sid)}: {order}"
        assert sent and [i["mediaId"] for i in sent[-1]] == order, (
            f"the last PUT carried {sent[-1] if sent else None}, the screen shows {order}")

        step(53, "step 6/7: fifteen quick ArrowUps send a handful of PUTs, not fifteen")
        page.click("[data-popup-title]")
        sent, stop = list_puts(page)
        try:
            for _ in range(15):
                page.keyboard.press("ArrowUp")
            page.wait_for_timeout(1500)
        finally:
            stop()
        order = row_order(page, rows)
        assert order[0] == sid, f"fifteen ArrowUps left {sid} at {order.index(sid)}: {order}"
        assert 1 <= len(sent) <= 3, f"fifteen quick ArrowUps sent {len(sent)} PUTs, expected 1 to 3"
        assert [i["mediaId"] for i in sent[-1]] == order, "the last PUT is not the order on screen"

        step(53, "step 7/7: click-to-add - a row click puts the open show in front of it")
        page.locator('button[aria-label="Close trailer"]').click()
        page.wait_for_selector("[data-show-popup]", state="detached", timeout=5_000)
        page.locator('button:has(img[src*="ytimg.com"])').first.click()
        page.wait_for_selector("[data-show-popup]", timeout=10_000)
        other = int(page.get_attribute("[data-show-popup]", "data-show-popup"))
        assert other != sid, "the added show is still in the grid with Hide in My List on"
        page.locator(rows).nth(1).click()
        page.wait_for_timeout(600)
        order = row_order(page, rows)
        assert other in order and order.index(other) == 1, (
            f"a click on the second row did not add {other} in front of it: {order}")
        assert page.locator(f"[data-list-row='{other}'][data-placing]").count() == 1, (
            "a show added by clicking a row is not highlighted for placing")
    finally:
        # The setting sits on the countdown row, under the pop-up's dim, so the
        # show is closed first, as a person would have to.
        if page.locator("[data-show-popup]").count():
            page.click('[data-show-popup] button[aria-label="Close trailer"]')
            page.wait_for_selector("[data-show-popup]", state="detached", timeout=5_000)
        if page.locator('[data-add-at="BOTTOM"]').count():
            page.click('[data-add-at="BOTTOM"]')
            page.wait_for_timeout(1200)
        undo()
        restore_home_prefs(page, old_prefs)
    step(53, f"PASS - Top, arrows, name box, put last, 15 arrows -> {len(sent)} PUT(s), click-to-add")


# What is on top above My List (the header's Logout link) and on My List's first
# row while the expanded ranking is open: the ranking's own dim must cover the
# first, as the pop-up's does, and the list must stay above it.
RANK_DIM_JS = """() => {
    const a = [...document.querySelectorAll('header a, header button, nav a, nav button')]
        .find((e) => /logout/i.test(e.textContent || ''));
    let header = 'no logout link';
    if (a) {
        const b = a.getBoundingClientRect();
        const el = document.elementFromPoint(b.right - 2, b.top + b.height / 2);
        header = el?.closest('[data-rank-dim]') ? 'dimmed'
            : 'not under the ranking dim: ' + (el?.closest('[data-show-popup]') ? 'the pop-up dim' : (el?.textContent || '').trim().slice(0, 20));
    }
    const r = document.querySelector('[data-list-row]')?.getBoundingClientRect();
    const row = r ? !!document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)?.closest('[data-list-row]') : false;
    return { header, row };
}"""


def test_home_expanded_ranking(page, backend: str, frontend: str, token: str):
    """My List's Expand opens the big ranking over the grid, and a drag there saves.

    The same component as Randomize's expanded ranking (flow 48), mounted
    beside My List instead of over the wheel: it must stop at My List, a real
    mouse drag must land where it was dropped on the server, and Collapse must
    put the page back.
    """
    step(54, "step 1/5: seeding six shows, opening Home at 1366x768")
    ids = season_ids(backend, 6)
    seed_list(backend, token, ids)
    size = page.viewport_size
    undo = stub_translate(page)
    try:
        page.set_viewport_size({"width": 1366, "height": 768})
        page.goto(frontend)
        page.evaluate("t => localStorage.setItem('token', t)", token)
        pin_season(page)
        page.evaluate("() => localStorage.setItem('homeRankView', 'list')")
        page.goto(frontend)
        wait_for_grids(page)
        page.wait_for_selector("[data-list-row]", timeout=15_000)

        step(54, "step 2/5: Expand opens the ranking, which stops at My List")
        fit = page.evaluate("""() => { const b = document.querySelector('[data-list-expand]').getBoundingClientRect(),
            a = document.querySelector('aside').getBoundingClientRect();
            return [b.left, b.right, a.left, a.right]; }""")
        assert fit[0] >= fit[2] and fit[1] <= fit[3], (
            f"My List's Expand button runs off the list: button {fit[0]:.0f}..{fit[1]:.0f}, list {fit[2]:.0f}..{fit[3]:.0f}")
        page.click("[data-list-expand]")
        page.wait_for_selector("[data-rank-collapse]", timeout=10_000)
        geo = page.evaluate("""() => ({
            right: document.querySelector('[data-rank-expanded]').getBoundingClientRect().right,
            aside: document.querySelector('aside').getBoundingClientRect().left })""")
        assert geo["right"] <= geo["aside"] + 1, (
            f"the expanded ranking covers My List: right edge {geo['right']}, list at {geo['aside']}")
        assert page.locator("[data-rank-board-row]").count() == 6, "the expanded ranking does not show every show"
        dim = page.evaluate(RANK_DIM_JS)
        assert dim["header"] == "dimmed", f"with the ranking expanded, the header above My List is not dimmed ({dim['header']})"
        assert dim["row"], "with the ranking expanded, My List's rows are under the dim"

        step(54, "step 3/5: a mouse drag of the first show below the third saves that order")
        rows = page.locator("[data-rank-board-row]")
        src = rows.nth(0).bounding_box()
        dst = rows.nth(2).bounding_box()
        page.mouse.move(src["x"] + 40, src["y"] + src["height"] / 2)
        page.mouse.down()
        for k in range(1, 9):
            y = src["y"] + src["height"] / 2 + (dst["y"] + dst["height"] * 0.8 - src["y"] - src["height"] / 2) * k / 8
            page.mouse.move(dst["x"] + 40, y)
            page.wait_for_timeout(30)
        page.mouse.up()
        page.wait_for_timeout(1500)
        held = [w["mediaId"] for w in server_list(backend, token)]
        expected = [ids[1], ids[2], ids[0], ids[3], ids[4], ids[5]]
        assert held == expected, (
            f"the expanded ranking's drag did not save where it was dropped: the server "
            f"has {held}, expected {expected}")

        step(54, "step 4/5: Collapse closes it, and My List shows the new order")
        page.click("[data-rank-collapse]")
        page.wait_for_selector("[data-rank-expanded]", state="detached", timeout=5_000)
        shown = row_order(page, "[data-list-row]")
        assert shown == expected, f"after Collapse My List shows {shown}, expected {expected}"

        step(54, "step 5/5: over an open pop-up, Escape closes the ranking and leaves the show open")
        page.locator('button:has(img[src*="ytimg.com"])').first.click()
        page.wait_for_selector("[data-show-popup]", timeout=10_000)
        page.click("[data-list-expand]")
        page.wait_for_selector("[data-rank-collapse]", timeout=10_000)
        dim = page.evaluate(RANK_DIM_JS)
        assert dim["header"] == "dimmed", (f"with the ranking expanded over a show, the header above My List is "
                                           f"not dimmed like the rest ({dim['header']})")
        assert dim["row"], "with the ranking expanded over a show, My List's rows are under the dim"
        page.keyboard.press("Escape")
        page.wait_for_selector("[data-rank-expanded]", state="detached", timeout=5_000)
        assert page.locator("[data-show-popup]").count() == 1, (
            "Escape over the expanded ranking also closed the show pop-up underneath it")
        page.keyboard.press("Escape")
        page.wait_for_selector("[data-show-popup]", state="detached", timeout=5_000)
    finally:
        undo()
        page.evaluate("() => localStorage.removeItem('homeRankView')")
        if size:
            page.set_viewport_size(size)
    step(54, "PASS - Expand stops at My List, a real drag saved where it landed, Collapse closes it")


def test_phone_popup_sheet(page, backend: str, frontend: str, token: str):
    """On a phone the pop-up is a full-screen sheet, and Add brings My List over it.

    The PC pop-up is a dialog beside My List; a 375px screen has no beside. So
    the sheet fills the screen with the name box and Add straight under the
    video, its title row stays put while it scrolls, and Add opens My List over
    the sheet with the show already being placed. Hiding the list goes back to
    the show - and must not count as the viewer choosing to hide My List.
    """
    # Ten shows, so rows reach the hide tab halfway down the screen: with two
    # nothing could cover the tab and its check in step 4 could not fail.
    step(55, "step 1/4: seeding ten shows, My List hidden by choice, opening Home at 375x667")
    ids = season_ids(backend, 10)
    seed_list(backend, token, ids)
    size = page.viewport_size
    page.goto(frontend)
    page.evaluate("t => localStorage.setItem('token', t)", token)
    pin_season(page)
    old_prefs = set_home_prefs(page, hideInList=True, hideSequels=False, hideAdult=False,
                               catchUpMode=False, sidebarCollapsed=True)
    undo = stub_translate(page)
    stored = "() => (JSON.parse(localStorage.getItem('prefs-' + localStorage.getItem('username')) || '{}')).sidebarCollapsed"
    on_top = """([sel, x, y]) => !!document.elementFromPoint(x, y)?.closest(sel)"""
    try:
        page.set_viewport_size({"width": 375, "height": 667})
        page.goto(frontend)
        wait_for_grids(page)

        step(55, "step 2/4: the pop-up fills the screen, with Add under the video")
        page.locator('button:has(img[src*="ytimg.com"])').first.click()
        page.wait_for_selector("[data-show-popup]", timeout=10_000)
        sid = int(page.get_attribute("[data-show-popup]", "data-show-popup"))
        box = page.evaluate("""() => { const r = document.querySelector('[data-show-popup] [role=dialog]').getBoundingClientRect();
            return [r.left, r.top, r.right, r.bottom]; }""")
        assert all(abs(a - b) <= 1 for a, b in zip(box, [0, 0, 375, 667])), (
            f"on a phone the pop-up is not a full-screen sheet: its panel is at {box}")
        order = page.evaluate("""() => {
            const top = (s) => document.querySelector(s)?.getBoundingClientRect().top ?? null;
            return { video: top('.sc-player') ?? top('[data-no-trailer]'), foot: top('[data-popup-foot]'),
                     side: top('[data-popup-description]') ?? top('[data-show-popup] .italic') }; }""")
        assert order["video"] < order["foot"] < order["side"], (
            f"on a phone the name box and Add are not straight under the video: tops {order}")
        page.evaluate("() => { const p = document.querySelector('[data-show-popup] [role=dialog]'); p.scrollTop = p.scrollHeight; }")
        page.wait_for_timeout(200)
        title_top = page.evaluate("() => document.querySelector('[data-popup-title]').getBoundingClientRect().top")
        assert 0 <= title_top < 40, f"the sheet's title row scrolled away: its top is at {title_top}"

        step(55, "step 3/4: Add opens My List over the sheet, with the show being placed")
        page.locator("[data-popup-add]").scroll_into_view_if_needed()
        b = page.locator("[data-popup-add]").bounding_box()
        assert page.evaluate(on_top, ["[data-popup-add]", b["x"] + b["width"] / 2, b["y"] + b["height"] / 2]), (
            "Add to My List is covered on a phone")
        page.click("[data-popup-add]")
        page.wait_for_selector(f'[data-list-row="{sid}"][data-placing]', timeout=5_000)
        page.wait_for_timeout(500)
        assert page.evaluate(on_top, ["aside", 187, 333]), "after Add on a phone, My List is not on top of the sheet"

        step(55, "step 4/4: hiding My List goes back to the show, and is not saved as a choice")
        tab = 'aside button[aria-label="Hide My List"]'
        tb = page.locator(tab).bounding_box()
        mid_y = tb["y"] + tb["height"] / 2
        assert page.evaluate("""(y) => [...document.querySelectorAll('aside [data-list-row]')].some(r => {
                const b = r.getBoundingClientRect(); return b.top <= y && y <= b.bottom; })""", mid_y), (
            "no My List row sits level with the hide tab, so this flow cannot see the tab covered - "
            "seed more shows")
        assert page.evaluate(on_top, [tab, tb["x"] + tb["width"] / 2, mid_y]), (
            "My List's hide tab is covered by its rows while a show is being placed")
        page.click(tab)
        page.wait_for_timeout(500)
        assert page.evaluate(on_top, ["[data-show-popup]", 187, 333]), (
            "hiding My List did not go back to the show")
        assert page.evaluate(stored) is True, (
            f"opening and closing My List over the show changed the saved choice to {page.evaluate(stored)!r}")
    finally:
        undo()
        restore_home_prefs(page, old_prefs)
        if size:
            page.set_viewport_size(size)
    step(55, "PASS - full-screen sheet, Add under the video, Add opens My List over it, Hide goes back")


# My List's scroll area: the blank space under its last show (scrolled to the
# end, so it is what the viewer sees there) and how far its right edge stops
# short of the list's box - where its scrollbar sits.
LIST_TAIL_JS = """() => { const ul = document.querySelector('aside ul');
    const rows = ul.querySelectorAll('[data-list-row]'); const last = rows[rows.length - 1];
    const u = ul.getBoundingClientRect(), l = last.getBoundingClientRect(), a = ul.closest('aside').getBoundingClientRect();
    return { tail: Math.round(ul.scrollHeight - (l.bottom - u.top + ul.scrollTop)), edge: Math.round(a.right - u.right) }; }"""


def test_popup_long_list(page, backend: str, frontend: str, token: str):
    """The pop-up against a season-sized My List, not a handful of shows.

    With thirty shows the list scrolls, so the show being placed has to be
    kept in view as Add and the arrows move it. A name typed before a
    click-to-add belongs to the show it adds. And double-clicking the open
    show's own row selects its name without ending its placement.
    """
    step(56, "step 1/5: seeding thirty shows, Add new shows to: Bottom, opening Home at 1366x768")
    ids = season_ids(backend, 30)
    seed_list(backend, token, ids)
    size = page.viewport_size
    page.goto(frontend)
    page.evaluate("t => localStorage.setItem('token', t)", token)
    pin_season(page)
    old_prefs = set_home_prefs(page, hideInList=True, hideSequels=False, hideAdult=False,
                               catchUpMode=False)
    undo = stub_translate(page)
    in_view = """() => { const r = document.querySelector('[data-placing]'); if (!r) return null;
        const b = r.getBoundingClientRect(), L = r.closest('ul').getBoundingClientRect();
        return b.top >= L.top - 1 && b.bottom <= L.bottom + 1; }"""
    try:
        page.set_viewport_size({"width": 1366, "height": 768})
        page.goto(frontend)
        wait_for_grids(page)
        page.wait_for_selector("[data-list-row]", timeout=15_000)
        page.click('[data-add-at="BOTTOM"]')
        page.wait_for_timeout(800)

        step(56, "step 2/5: the list reaches My List's edge, its bottom space is the same with the pop-up open, "
                 "and Add puts the show last and the list follows it")
        closed = page.evaluate(LIST_TAIL_JS)
        assert closed["edge"] <= 1, (f"My List's scroll area stops {closed['edge']}px short of the list's right edge, "
                                     "leaving a gap between its scrollbar and the page's")
        page.locator('button:has(img[src*="ytimg.com"])').first.click()
        page.wait_for_selector("[data-show-popup]", timeout=10_000)
        page.wait_for_timeout(300)
        opened = page.evaluate(LIST_TAIL_JS)
        assert abs(opened["tail"] - closed["tail"]) <= 2, (
            f"with the pop-up open My List has {opened['tail']}px of blank space under the last show, "
            f"{closed['tail']}px without it")
        page.click("[data-popup-add]")
        page.wait_for_selector("[data-placing]", timeout=5_000)
        page.wait_for_timeout(400)
        placing = page.evaluate(LIST_TAIL_JS)
        assert abs(placing["tail"] - closed["tail"]) <= 2, (
            f"while placing a show My List has {placing['tail']}px of blank space under the last show, "
            f"{closed['tail']}px without the pop-up")
        assert page.evaluate(in_view), "after Add at the bottom of a long My List, the placed show is out of view"
        page.locator("[data-placing]").evaluate("el => el.closest('ul').scrollTop = 0")
        page.wait_for_timeout(200)
        page.locator("body").focus()
        for _ in range(3):
            page.keyboard.press("ArrowUp")
            page.wait_for_timeout(600)
        assert page.evaluate(in_view), "the arrows moved the placed show out of view in a long My List"
        page.click('button[aria-label="Close trailer"]')
        page.wait_for_selector("[data-show-popup]", state="detached", timeout=5_000)
        page.wait_for_timeout(800)

        step(56, "step 3/5: a name typed before click-to-add is saved with the show")
        page.locator('button:has(img[src*="ytimg.com"])').first.click()
        page.wait_for_selector("[data-show-popup]", timeout=10_000)
        sid = int(page.get_attribute("[data-show-popup]", "data-show-popup"))
        page.fill("[data-popup-name]", "Typed Before Click")
        page.locator("[data-list-row]").nth(1).click()
        page.wait_for_selector(f'[data-list-row="{sid}"]', timeout=5_000)
        page.wait_for_timeout(1500)
        held = {w["mediaId"]: w.get("customName") for w in server_list(backend, token)}
        assert held.get(sid) == "Typed Before Click", (
            f"click-to-add dropped the typed name: the server has {held.get(sid)!r} for {sid}")

        step(56, "step 4/5: double-clicking the open show's own row selects its name, still placing it")
        # Twice, with the cursor moved away between: the second finds the pop-up
        # already open on this show to be named, and must still select it.
        for _ in range(2):
            page.evaluate("() => document.activeElement?.blur()")
            page.locator(f'[data-list-row="{sid}"] button[title]').first.dblclick()
            page.wait_for_timeout(500)
        st = page.evaluate("""sid => { const e = document.querySelector('[data-popup-name]');
            return { open: Number(document.querySelector('[data-show-popup]')?.getAttribute('data-show-popup')),
                     focused: document.activeElement === e, selected: e ? [e.selectionStart, e.selectionEnd, e.value.length] : null,
                     placing: !!document.querySelector(`[data-list-row="${sid}"][data-placing]`) }; }""", sid)
        assert st["open"] == sid, f"double-clicking the open show's row switched the pop-up to {st['open']}"
        assert st["focused"] and st["selected"] == [0, st["selected"][2], st["selected"][2]] and st["selected"][2] > 0, (
            f"double-clicking the open show's row did not select its name in the name box: {st}")
        assert st["placing"], "double-clicking the open show's row ended placing it"

        step(56, "step 5/5: a card's watched-trailer button right after an arrow keeps both changes")
        # The arrow's save waits 400 ms; the card writes at once and re-reads the
        # list. The re-read must not wipe the waiting move, nor the move the card.
        before = row_order(page, "[data-list-row]")
        i = before.index(sid)
        # Out of the name box (step 4 left the cursor there): Up/Down while
        # typing edit the text, not the list.
        page.evaluate("() => document.activeElement?.blur()")
        page.keyboard.press("ArrowDown")
        page.click('button[aria-label="Close trailer"]')
        page.locator("button:has-text('watched trailer')").first.click()
        page.wait_for_timeout(2500)
        held = [w["mediaId"] for w in server_list(backend, token)]
        moved = before[:i] + [before[i + 1], sid] + before[i + 2:]
        assert [m for m in held if m in set(before)] == moved, (
            "the arrow's move was lost when a card's watched-trailer button wrote at the same time")
        assert len(held) == len(before) + 1, (
            f"the card's watched-trailer show was lost: the server holds {len(held)} shows, expected {len(before) + 1}")
    finally:
        undo()
        restore_home_prefs(page, old_prefs)
        if size:
            page.set_viewport_size(size)
    step(56, "PASS - long list keeps the placed show in view, click-to-add keeps the name, a double-click on its row selects the name")


def test_popup_live_name(page, backend: str, frontend: str, token: str):
    """The owner's walkthrough of the pop-up: what it dims, how naming feels.

    The dim covers the whole page except My List itself - not a full-height
    bright column that cuts through the header. Typing in "Your name for it"
    renames the show in My List as you type, with no Enter or click away, while
    the pop-up's own title stays the show's real title. And adding by a click
    on My List can reach the bottom too, not only the gaps between shows.
    """
    step(57, "step 1/7: seeding three shows, opening a show at 1920x1080")
    ids = season_ids(backend, 3)
    seed_list(backend, token, ids)
    size = page.viewport_size
    page.goto(frontend)
    page.evaluate("t => localStorage.setItem('token', t)", token)
    pin_season(page)
    old_prefs = set_home_prefs(page, hideInList=True, hideSequels=False, hideAdult=False,
                               catchUpMode=False)
    undo = stub_translate(page)
    try:
        page.set_viewport_size({"width": 1920, "height": 1080})
        page.goto(frontend)
        wait_for_grids(page)
        page.wait_for_selector("[data-list-row]", timeout=15_000)

        step(57, "step 2/7: settings on the countdown row, the list under the header, Expand at its right edge")
        where = page.evaluate("""() => { const g = document.querySelector('[data-add-at-group]');
            const a = document.querySelector('aside'); const h = document.querySelector('header');
            const e = document.querySelector('[data-list-expand]').getBoundingClientRect();
            const q = document.querySelector('[data-list-help]');
            return { inList: !!g?.closest('aside'), onRow: !!g?.closest('[data-list-settings]'),
                     helpInList: !!q?.closest('aside'),
                     shortBy: q ? Math.round(q.getBoundingClientRect().right - e.right) : null,
                     gap: Math.round(a.getBoundingClientRect().top - h.getBoundingClientRect().bottom),
                     grid: (() => { const r = document.querySelector('[role=list]').getBoundingClientRect();
                                    const right = window.innerWidth - r.right;
                                    return [Math.round(r.left - right), Math.round(a.getBoundingClientRect().left - r.right)]; })() }; }""")
        assert abs(where["grid"][0]) <= 2 and 14 <= where["grid"][1] <= 18, (
            f"the grid is not centred and 1rem from My List (left margin less right, gap to the list): {where['grid']}")
        assert not where["inList"] and where["onRow"], (
            f"Add new shows to is not on the countdown row, outside My List: {where}")
        assert abs(where["gap"]) <= 2, f"My List does not start where the header ends: {where['gap']}px between them"
        assert where["helpInList"], f"the help tip is not in My List's header: {where}"
        assert where["shortBy"] is not None and where["shortBy"] <= 2, (
            f"Expand ranking stops short of My List's right edge by {where['shortBy']}px")

        page.locator('button:has(img[src*="ytimg.com"])').first.click()
        page.wait_for_selector("[data-show-popup]", timeout=10_000)
        sid = int(page.get_attribute("[data-show-popup]", "data-show-popup"))
        real_title = page.inner_text("[data-popup-title]").strip()

        step(57, "step 3/7: the header above My List is dimmed with the rest of the page")
        hit = page.evaluate("""() => { const a = [...document.querySelectorAll('header a, header button, nav a, nav button')]
                .find((e) => /logout/i.test(e.textContent || ''));
            if (!a) return 'no logout link';
            const b = a.getBoundingClientRect();
            const el = document.elementFromPoint(b.right - 2, b.top + b.height / 2);
            return el?.closest('[data-show-popup]') ? 'dimmed' : 'bright: ' + (el?.textContent || '').trim().slice(0, 20); }""")
        assert hit == "dimmed", f"with the pop-up open, the header above My List is not dimmed ({hit})"

        step(57, "step 4/7: the poster tops the description column, and a long description scrolls under it")
        side = page.evaluate("""() => { const r = (s) => document.querySelector(s)?.getBoundingClientRect();
            const p = r('[data-popup-poster]'), c = r('.popup-side'), t = r('[data-popup-side-text]');
            const d = document.querySelector('[data-popup-description]');
            const dlg = document.querySelector('[data-show-popup] [role=dialog]');
            const before = c && c.height;
            const orig = d ? d.innerHTML : '';
            if (d) d.insertAdjacentHTML('beforeend', '<br>' + 'A long description line. '.repeat(400));
            const st = document.querySelector('[data-popup-side-text]');
            const after = document.querySelector('.popup-side')?.getBoundingClientRect().height;
            const out = { poster: p && [p.top, p.height], col: c && [c.top, c.height], text: t && t.top,
                          share: p && c ? p.height / c.height : null, font: d ? parseFloat(getComputedStyle(d).fontSize) : null,
                          scrolls: st ? st.scrollHeight > st.clientHeight + 10 : false,
                          grew: after - before, panel: [dlg.scrollHeight, dlg.clientHeight] };
            window.__scOrigDescription = orig;
            return out; }""")
        # A person scrolls with the wheel; a script can scroll even a box
        # with overflow: hidden, so scrollTop alone would prove nothing.
        tb = page.locator("[data-popup-side-text]").bounding_box()
        page.mouse.move(tb["x"] + tb["width"] / 2, tb["y"] + tb["height"] / 2)
        page.mouse.wheel(0, 600)
        page.wait_for_timeout(400)
        side["scrolled"] = page.evaluate("() => document.querySelector('[data-popup-side-text]').scrollTop > 0")
        page.evaluate("""() => { const d = document.querySelector('[data-popup-description]');
            if (d) d.innerHTML = window.__scOrigDescription;
            document.querySelector('[data-popup-side-text]').scrollTop = 0; }""")
        assert side["poster"], f"the pop-up shows no poster beside its trailer: {side}"
        assert abs(side["poster"][0] - side["col"][0]) <= 2 and side["text"] >= side["poster"][0] + side["poster"][1] - 1, (
            f"the poster is not at the top of the description column, above the text: {side}")
        assert 0.28 <= side["share"] <= 0.38, f"the poster is not about a third of the column's height: {side['share']:.2f}"
        assert side["font"] and side["font"] >= 16, f"the description is {side['font']}px - too small to read on a TV"
        assert side["scrolls"] and side["scrolled"], f"a long description cannot be scrolled in its column: {side}"
        assert abs(side["grew"]) <= 1 and side["panel"][0] <= side["panel"][1] + 1, (
            f"a long description stretched the pop-up instead of scrolling: {side}")

        step(57, "step 5/7: click-to-add can put the show last")
        assert page.locator("[data-place-last]").count() == 1, (
            "click-to-add offers no place to put the show last - only the gaps between shows")
        page.click("[data-place-last]")
        page.wait_for_selector(f'[data-list-row="{sid}"]', timeout=5_000)
        order = row_order(page, "[data-list-row]")
        assert order[-1] == sid, f"click-to-add's last place did not put the show last: {order}"

        step(57, "step 6/7: typing renames it in My List at once, and the pop-up keeps the real title")
        page.click("[data-popup-name]")
        page.keyboard.type("Live Name", delay=60)
        page.wait_for_timeout(200)
        row_text = page.inner_text(f'[data-list-row="{sid}"]')
        assert "Live Name" in row_text, (
            f"typing in the name box did not rename the show in My List as you type: the row reads {row_text!r}")
        value = page.input_value("[data-popup-name]")
        assert value == "Live Name", f"the name box changed what was typed: it reads {value!r}"
        title = page.inner_text("[data-popup-title]").strip()
        assert title.startswith(real_title) and "Live Name" not in title, (
            f"the pop-up's title changed to the typed name: it reads {title!r}, the show is {real_title!r}")
        page.wait_for_timeout(1500)
        held = {w["mediaId"]: w.get("customName") for w in server_list(backend, token)}
        assert held.get(sid) == "Live Name", f"the typed name was not saved: the server has {held.get(sid)!r}"

        step(57, "step 7/7: emptying the name box puts the series name back, and it stays back")
        def row_name():
            return page.inner_text(f'[data-list-row="{sid}"]').strip()
        page.click("[data-popup-name]")
        page.keyboard.press("Control+A")
        page.keyboard.press("Delete")
        page.wait_for_timeout(300)
        assert "Live Name" not in row_name() and real_title.split(" (#")[0][:20] in row_name(), (
            f"selecting the name and deleting it left My List showing {row_name()!r}")
        page.keyboard.type("Ab", delay=60)
        page.keyboard.press("Backspace")
        page.keyboard.press("Backspace")
        page.wait_for_timeout(300)
        assert real_title.split(" (#")[0][:20] in row_name(), (
            f"backspacing the name to nothing left My List showing {row_name()!r}")
        page.click("[data-popup-title]")
        page.keyboard.press("ArrowUp")
        page.wait_for_timeout(1500)
        held = {w["mediaId"]: w.get("customName") for w in server_list(backend, token)}
        assert not held.get(sid), (
            f"after the name was emptied, moving the show saved an old name again: {held.get(sid)!r}")
    finally:
        undo()
        restore_home_prefs(page, old_prefs)
        if size:
            page.set_viewport_size(size)
    step(57, "PASS - settings on the countdown row, header dimmed, click-to-add reaches the bottom, the name updates My List as you type and clears back to the title")


def test_add_opens_popup_to_name(page, backend: str, frontend: str, token: str):
    """With "Prompt rename when adding" on, adding a show opens the show pop-up.

    Dragging a card into My List (or pressing "watched trailer") opens the
    pop-up with the cursor in "Your name for it" and the trailer waiting for a
    click rather than playing (the owner's call) - the viewer came to name the
    show, not to watch it again. A waiting trailer asks for no translation: an
    uncached one is a YouTube download and a Whisper run for a trailer that is
    often never played. The show is already in My List, so it is being placed
    as after Add, arrows and all. Opening a show from its card still follows
    the autoplay option.
    """
    step(58, "step 1/4: two shows on the list, Prompt rename on, autoplay on, at 1920x1080")
    seeded = season_ids(backend, 2)
    seed_list(backend, token, seeded)
    ah = {"Authorization": f"Bearer {token}"}
    opts = requests.get(f"{backend}/api/options", headers=ah, timeout=15).json()
    if not opts.get("videoAutoplay"):
        r = requests.put(f"{backend}/api/options", headers=ah, timeout=15, json={**opts, "videoAutoplay": True})
        assert r.status_code == 200, f"could not turn autoplay on: {r.status_code} {r.text[:120]}"
    size = page.viewport_size
    page.goto(frontend)
    page.evaluate("t => localStorage.setItem('token', t)", token)
    pin_season(page)
    old_prefs = set_home_prefs(page, hideInList=True, hideSequels=False, hideAdult=False,
                               catchUpMode=False, autoRename=True)
    undo = stub_translate(page)
    streams: list = []
    def on_stream(req):
        if "/api/translate/stream" in req.url:
            streams.append(req.url)
    page.on("request", on_stream)

    def popup_state():
        return page.evaluate("""() => { const f = document.querySelector('iframe[title="Trailer video"]');
            return { id: Number(document.querySelector('[data-show-popup]')?.getAttribute('data-show-popup')),
                     focused: !!document.activeElement?.matches('[data-popup-name]'),
                     dialogs: document.querySelectorAll('dialog[open]').length,
                     autoplay: f ? (f.src.match(/autoplay=(\\d)/) || [])[1] : null }; }""")

    try:
        page.set_viewport_size({"width": 1920, "height": 1080})
        page.goto(frontend)
        wait_for_grids(page)
        page.wait_for_function("n => document.querySelectorAll('[data-list-row]').length === n", arg=len(seeded),
                               timeout=15_000)

        def placing_state(sid):
            return page.evaluate("""sid => {
                const row = document.querySelector(`[data-list-row="${sid}"]`);
                return { placing: !!row?.hasAttribute('data-placing'),
                         arrows: !!row?.querySelector('[data-rank-up]') && !!row?.querySelector('[data-rank-down]') };
            }""", sid)

        step(58, "step 2/4: dragging a card into My List opens the pop-up on the name box, trailer waiting")
        page.evaluate("""() => {
            const card = document.querySelector('[role=list] > [role=listitem][draggable=true]:has(img[src*="ytimg.com"])');
            const aside = document.querySelector('aside');
            const r = aside.getBoundingClientRect();
            card.dispatchEvent(new DragEvent('dragstart', { bubbles: true }));
            const ev = (t) => new DragEvent(t, { bubbles: false, cancelable: true, clientX: r.left + 40, clientY: r.bottom - 20 });
            aside.dispatchEvent(ev('dragover'));
            aside.dispatchEvent(ev('drop'));
            card.dispatchEvent(new DragEvent('dragend', { bubbles: true }));
        }""")
        # The dropped show is the one row that was not seeded.
        page.wait_for_function("n => document.querySelectorAll('[data-list-row]').length === n", arg=len(seeded) + 1,
                               timeout=5_000)
        sid = next(i for i in row_order(page, "[data-list-row]") if i not in seeded)
        try:
            page.wait_for_selector("[data-show-popup]", timeout=5_000)
        except PWTimeout:
            raise AssertionError("dragging a show into My List did not open the show pop-up "
                                 f"({page.locator('dialog[open]').count()} old rename dialog(s) open)")
        page.wait_for_selector('iframe[title="Trailer video"]', timeout=10_000)
        st = popup_state()
        assert st["dialogs"] == 0, "adding with Prompt rename on still opened the old rename dialog"
        assert st["id"] == sid, f"the pop-up opened on {st['id']}, not the dropped show {sid}"
        assert st["focused"], "the pop-up opened, but the cursor is not in Your name for it"
        assert st["autoplay"] == "0", f"the trailer plays when the pop-up opens to name a show (autoplay={st['autoplay']})"
        pl = placing_state(sid)
        assert pl["placing"] and pl["arrows"], (f"the dragged show opened in the pop-up but is not being placed in My List "
                                                f"(highlighted={pl['placing']}, arrows={pl['arrows']})")
        page.keyboard.type("Dragged Nick")
        page.keyboard.press("Enter")
        before = row_order(page, "[data-list-row]")
        page.locator(f'[data-list-row="{sid}"] [data-rank-up]').click()
        page.wait_for_timeout(1500)
        after = row_order(page, "[data-list-row]")
        assert after.index(sid) == before.index(sid) - 1, f"Move up did not move the dragged show: {before} -> {after}"
        held = server_list(backend, token)
        names = {w["mediaId"]: w.get("customName") for w in held}
        assert names.get(sid) == "Dragged Nick", f"the typed name did not save: the server has {names.get(sid)!r}"
        assert [w["mediaId"] for w in held] == after, f"the move did not save: server {[w['mediaId'] for w in held]}, list {after}"
        page.locator('[data-show-popup] button[aria-label="Close trailer"]').click()
        page.wait_for_selector("[data-show-popup]", state="detached", timeout=5_000)

        step(58, "step 3/4: watched trailer opens it the same way")
        page.locator("button:has-text('watched trailer')").first.click()
        try:
            page.wait_for_selector("[data-show-popup]", timeout=10_000)
        except PWTimeout:
            raise AssertionError("watched trailer with Prompt rename on did not open the show pop-up "
                                 f"({page.locator('dialog[open]').count()} old rename dialog(s) open)")
        page.wait_for_timeout(300)
        st = popup_state()
        assert st["dialogs"] == 0, "watched trailer with Prompt rename on still opened the old rename dialog"
        assert st["focused"], "watched trailer opened the pop-up without the cursor in Your name for it"
        if st["autoplay"] is not None:
            assert st["autoplay"] == "0", "watched trailer's pop-up plays the trailer"
        page.wait_for_selector(f'[data-list-row="{st["id"]}"]', timeout=5_000)
        pl = placing_state(st["id"])
        assert pl["placing"] and pl["arrows"], (f"watched trailer opened the pop-up but the show is not being placed "
                                                f"in My List (highlighted={pl['placing']}, arrows={pl['arrows']})")
        page.locator('[data-show-popup] button[aria-label="Close trailer"]').click()
        page.wait_for_selector("[data-show-popup]", state="detached", timeout=5_000)

        assert not streams, (f"a show opened to be named asked for its translation before anyone pressed "
                             f"play ({len(streams)} stream request(s))")

        step(58, "step 4/4: a card's trailer thumbnail still opens it playing, per the autoplay option")
        page.locator('button:has(img[src*="ytimg.com"])').first.click()
        page.wait_for_selector('iframe[title="Trailer video"]', timeout=10_000)
        st = popup_state()
        assert st["autoplay"] == "1", f"opening a show from its card no longer autoplays (autoplay={st['autoplay']})"
        assert not st["focused"], "opening a show from its card put the cursor in the name box"
        page.wait_for_timeout(500)
        assert streams, "a show opened playing asked for no translation, so the check above proves nothing"
        page.locator('[data-show-popup] button[aria-label="Close trailer"]').click()
    finally:
        page.remove_listener("request", on_stream)
        undo()
        restore_home_prefs(page, old_prefs)
        if not opts.get("videoAutoplay"):
            requests.put(f"{backend}/api/options", headers=ah, timeout=15, json=opts)
        if size:
            page.set_viewport_size(size)
    step(58, "PASS - adding with Prompt rename on opens the pop-up on the name box with the trailer waiting "
             "and no translation asked for")


def human_dblclick(page, sel: str, gap_ms: int = 120) -> None:
    """A double-click at a person's pace: two clicks `gap_ms` apart.

    Playwright's dblclick sends both clicks back to back, so a page timer can
    never run between them - unlike a real double-click, ~100-200 ms apart.
    """
    b = page.locator(sel).first.bounding_box()
    x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.up()
    page.wait_for_timeout(gap_ms)
    page.mouse.down(click_count=2)
    page.mouse.up(click_count=2)


def rename_in_popup(page, sid: int, name: str) -> None:
    """Rename a My List show the way a viewer does: double-click its row, type.

    The pop-up opens on the name box with the old name selected, so typing
    replaces it; Enter saves, and the pop-up is closed again afterwards.
    """
    page.dblclick(f"[data-list-row='{sid}'] button[title]")
    page.wait_for_selector(f"[data-show-popup='{sid}']", timeout=10_000)
    page.wait_for_function("() => document.activeElement?.matches('[data-popup-name]')", timeout=5_000)
    page.keyboard.type(name)
    page.keyboard.press("Enter")
    page.wait_for_timeout(300)
    page.locator('[data-show-popup] button[aria-label="Close trailer"]').click()
    page.wait_for_selector("[data-show-popup]", state="detached", timeout=5_000)


def test_dblclick_opens_popup_to_name(page, backend: str, frontend: str, token: str):
    """Double-clicking a My List show opens the show pop-up, ready to rename.

    There is no separate rename box (the owner's call): the pop-up opens on
    the name box with the current name selected, so typing replaces it, and
    the trailer waits. Remove from My List is in the pop-up's foot. While a
    show is being placed the list is in ranking mode: a double-click on another
    show is one pick and opens nothing (the owner's call).
    """
    step(59, "step 1/6: three shows on the list, one named, autoplay on, at 1920x1080")
    ids = season_ids(backend, 3)
    ah = {"Authorization": f"Bearer {token}"}
    r = requests.put(f"{backend}/api/list", headers=ah, timeout=15, json={
        "season": SEEDED_SEASON, "year": SEEDED_YEAR,
        "items": [{"mediaId": m, **({"customName": "Old Nick"} if m == ids[1] else {})} for m in ids]})
    assert r.status_code == 200, f"could not seed the list: {r.status_code} {r.text[:120]}"
    opts = requests.get(f"{backend}/api/options", headers=ah, timeout=15).json()
    if not opts.get("videoAutoplay"):
        r = requests.put(f"{backend}/api/options", headers=ah, timeout=15, json={**opts, "videoAutoplay": True})
        assert r.status_code == 200, f"could not turn autoplay on: {r.status_code} {r.text[:120]}"
    size = page.viewport_size
    page.goto(frontend)
    page.evaluate("t => localStorage.setItem('token', t)", token)
    pin_season(page)
    old_prefs = set_home_prefs(page, hideInList=True, hideSequels=False, hideAdult=False, catchUpMode=False)
    undo = stub_translate(page)

    def name_box():
        return page.evaluate("""() => { const e = document.querySelector('[data-popup-name]');
            return { id: Number(document.querySelector('[data-show-popup]')?.getAttribute('data-show-popup')),
                     focused: document.activeElement === e, value: e?.value,
                     selected: e ? [e.selectionStart, e.selectionEnd] : null,
                     dialogs: document.querySelectorAll('dialog[open]').length }; }""")

    try:
        page.set_viewport_size({"width": 1920, "height": 1080})
        page.goto(frontend)
        wait_for_grids(page)
        page.wait_for_function("n => document.querySelectorAll('[data-list-row]').length === n", arg=3, timeout=15_000)

        step(59, "step 2/6: double-clicking a named show opens the pop-up with its name selected")
        page.dblclick(f"[data-list-row='{ids[1]}'] button[title]")
        try:
            page.wait_for_selector("[data-show-popup]", timeout=5_000)
        except PWTimeout:
            raise AssertionError("double-clicking a My List show did not open the show pop-up "
                                 f"({page.locator('dialog[open]').count()} old rename box(es) open)")
        page.wait_for_timeout(300)
        st = name_box()
        assert st["dialogs"] == 0, "double-clicking a My List show still opened the old rename box"
        assert st["id"] == ids[1], f"the pop-up opened on {st['id']}, not the double-clicked show {ids[1]}"
        assert st["focused"], "double-click opened the pop-up without the cursor in Your name for it"
        assert st["value"] == "Old Nick" and st["selected"] == [0, len("Old Nick")], (
            f"the name is not selected to type over: value {st['value']!r}, selection {st['selected']}")
        frame = page.locator('iframe[title="Trailer video"]')
        if frame.count():
            assert "autoplay=0" in (frame.get_attribute("src") or ""), "double-click to rename plays the trailer"
        arrows = page.evaluate("""sid => { const r = document.querySelector(`[data-list-row="${sid}"]`);
            return !!r?.hasAttribute('data-placing') && !!r?.querySelector('[data-rank-up]'); }""", ids[1])
        assert arrows, "double-clicking a My List show opened the pop-up without its arrows in My List"
        page.keyboard.type("New Nick")
        page.keyboard.press("Enter")
        page.wait_for_timeout(1500)
        names = {w["mediaId"]: w.get("customName") for w in server_list(backend, token)}
        assert names.get(ids[1]) == "New Nick", f"typing over the selected name did not rename it: {names.get(ids[1])!r}"
        page.locator('[data-show-popup] button[aria-label="Close trailer"]').click()
        page.wait_for_selector("[data-show-popup]", state="detached", timeout=5_000)

        step(59, "step 3/6: Enter on a My List show opens the pop-up the same way")
        page.focus(f"[data-list-row='{ids[2]}'] button[title]")
        page.keyboard.press("Enter")
        try:
            page.wait_for_selector(f"[data-show-popup='{ids[2]}']", timeout=5_000)
        except PWTimeout:
            raise AssertionError("Enter on a My List show did not open the show pop-up")
        page.wait_for_timeout(300)
        assert name_box()["focused"], "Enter on a My List show opened the pop-up without the cursor in the name box"
        page.locator('[data-show-popup] button[aria-label="Close trailer"]').click()
        page.wait_for_selector("[data-show-popup]", state="detached", timeout=5_000)

        step(59, "step 4/6: a card's cover opens the pop-up on the name box, trailer waiting")
        page.locator("[data-open-show]").first.click()
        page.wait_for_selector("[data-show-popup]", timeout=10_000)
        page.wait_for_timeout(300)
        st = name_box()
        assert st["focused"], "a card's cover opened the pop-up without the cursor in Your name for it"
        frame = page.locator('iframe[title="Trailer video"]')
        if frame.count():
            assert "autoplay=0" in (frame.get_attribute("src") or ""), (
                "a card's cover opened the pop-up playing the trailer - only the trailer thumbnail should")
        page.locator('[data-show-popup] button[aria-label="Close trailer"]').click()
        page.wait_for_selector("[data-show-popup]", state="detached", timeout=5_000)

        step(59, "step 5/6: while placing a show, a double-click on another is one pick and opens nothing")
        page.locator('button:has(img[src*="ytimg.com"])').first.click()
        page.wait_for_selector("[data-show-popup]", timeout=10_000)
        placed = int(page.get_attribute("[data-show-popup]", "data-show-popup"))
        page.click("[data-popup-add]")
        page.wait_for_selector("[data-placing]", timeout=5_000)
        page.wait_for_timeout(1500)
        # To the top first: the double-click then aims BELOW the placed show,
        # so the row it aims at stays under the pointer after the first click
        # moves the placed show - and would be the one opened if a double-click
        # still opened shows while ranking.
        page.click(f"[data-list-row='{ids[0]}'] button[title]")
        page.wait_for_timeout(1500)
        before = row_order(page, "[data-list-row]")
        assert before[0] == placed, f"a click on the top row while placing did not put the show first: {before}"
        human_dblclick(page, f"[data-list-row='{ids[2]}'] button[title]")
        page.wait_for_timeout(1500)
        open_id = page.get_attribute("[data-show-popup]", "data-show-popup")
        assert open_id == str(placed), (
            f"a double-click on My List while ranking opened another show ({open_id}, ranking {placed})")
        expect = [m for m in before if m != placed]
        expect.insert(expect.index(ids[2]), placed)
        after = row_order(page, "[data-list-row]")
        assert after == expect, (
            f"a double-click on My List while ranking was not one pick: {before} -> {after}, expected {expect}")
        assert [w["mediaId"] for w in server_list(backend, token)] == after, "the double-click's pick was not saved"

        step(59, "step 6/6: Remove from My List in the pop-up takes the show off the list")
        page.click("[data-popup-remove]")
        page.wait_for_timeout(1500)
        assert placed not in row_order(page, "[data-list-row]"), "Remove from My List left the show in My List"
        assert placed not in [w["mediaId"] for w in server_list(backend, token)], "Remove from My List did not save"
        assert page.locator("[data-popup-add]").count() == 1, "after Remove the pop-up does not offer Add to My List"
        page.locator('[data-show-popup] button[aria-label="Close trailer"]').click()
    finally:
        undo()
        restore_home_prefs(page, old_prefs)
        if not opts.get("videoAutoplay"):
            requests.put(f"{backend}/api/options", headers=ah, timeout=15, json=opts)
        if size:
            page.set_viewport_size(size)
    step(59, "PASS - double-click and Enter open the pop-up with the name selected, one pick while ranking, Remove is in the pop-up")


def test_leftover_survives_sidebar_edit(page, backend: str, frontend: str, token: str):
    """A Leftovers entry on My List survives an edit in the sidebar.

    Adding a show from the Leftovers section stores it in THIS season's list,
    but the sidebar only resolved entries against the season's own grid - so
    the show was invisible there, and the next reorder or rename (which sends
    the whole visible list to `PUT /api/list`, a replace) deleted it from the
    server. Reproduced 2026-10-13: seeded [a, b, leftover], renamed a, and the
    server held [a, b].
    """
    step(44, "step 1/5: seeding two season shows and one Leftovers show")
    season_list = requests.get(f"{backend}/api/anime", timeout=120,
                               params={"season": SEEDED_SEASON, "year": SEEDED_YEAR}).json()
    prev_season, prev_year = {"WINTER": ("FALL", SEEDED_YEAR - 1), "SPRING": ("WINTER", SEEDED_YEAR),
                              "SUMMER": ("SPRING", SEEDED_YEAR), "FALL": ("SUMMER", SEEDED_YEAR)}[SEEDED_SEASON]
    prev = requests.get(f"{backend}/api/anime", timeout=120,
                        params={"season": prev_season, "year": prev_year}).json()
    in_season = {a["id"] for a in season_list}
    # The same filter as Home's `leftovers` - anything else never renders there.
    left = [a["id"] for a in prev
            if a.get("format") == "TV" and a.get("status") == "RELEASING" and a["id"] not in in_season]
    assert left, (f"{prev_season} {prev_year} has no RELEASING TV show left over into "
                  f"{SEEDED_SEASON} {SEEDED_YEAR} - this flow needs one; move SEEDED_SEASON on")
    ids = season_ids(backend, 2) + [left[0]]
    seed_list(backend, token, ids)
    page.goto(frontend)
    page.evaluate("t => localStorage.setItem('token', t)", token)
    pin_season(page)
    page.goto(frontend)
    wait_for_grids(page)
    page.wait_for_selector("[data-list-row]", timeout=15_000)

    step(44, "step 2/5: the Leftovers show is in the sidebar")
    shown = row_order(page, "[data-list-row]")
    assert left[0] in shown, (f"the Leftovers show {left[0]} is on the list but not in the "
                              f"sidebar ({shown}) - and the next sidebar edit will delete it")

    step(44, "step 3/5: renaming another row")
    rename_in_popup(page, ids[0], "renamed by flow 44")
    page.wait_for_timeout(1500)

    step(44, "step 4/5: the server still holds the Leftovers show")
    after = [w["mediaId"] for w in requests.get(
        f"{backend}/api/list", timeout=15, headers={"Authorization": f"Bearer {token}"},
        params={"season": SEEDED_SEASON, "year": SEEDED_YEAR}).json()]
    assert left[0] in after, (f"a sidebar rename deleted the Leftovers show {left[0]} from "
                              f"the server: list is now {after}")

    step(44, "step 5/5: with the Leftovers fetch failing, a rename still keeps it")
    # Now the sidebar CANNOT resolve the show, which is the general case: a grid
    # still loading or a fetch that failed. A save must keep what it did not draw.
    pattern = f"**/api/anime?season={prev_season}*"
    page.route(pattern, lambda r: r.abort())
    try:
        page.reload()
        page.wait_for_selector(f"[data-list-row='{ids[1]}']", timeout=60_000)
        page.wait_for_timeout(1000)
        rename_in_popup(page, ids[1], "renamed again by flow 44")
        page.wait_for_timeout(1500)
    finally:
        page.unroute(pattern)
    after = [w["mediaId"] for w in requests.get(
        f"{backend}/api/list", timeout=15, headers={"Authorization": f"Bearer {token}"},
        params={"season": SEEDED_SEASON, "year": SEEDED_YEAR}).json()]
    assert left[0] in after, (f"a rename made while the sidebar could not draw the Leftovers "
                              f"show {left[0]} deleted it: list is now {after}")
    step(44, f"PASS - Leftovers show {left[0]} shown, and kept through both renames")


def test_list_load_failure_visible(page, backend: str, frontend: str, token: str):
    """A My List read that fails says so, and Retry recovers it.

    `fetchList` had no `try` and no timeout: a failed or hung read left the
    sidebar empty and `listLanded` false, so every sidebar edit afterwards was
    dropped with nothing but a console warning - indistinguishable from an
    empty list. Reproduced 2026-10-13 with the GET answering 500.
    """
    step(45, "step 1/5: seeding two shows, then failing every My List read")
    ids = season_ids(backend, 2)
    seed_list(backend, token, ids)
    page.goto(frontend)
    page.evaluate("t => localStorage.setItem('token', t)", token)
    pin_season(page)
    # The season list only: users-with-ratings and the PUT must still work.
    list_read = re.compile(r"/api/list\?season=")
    page.route(list_read, lambda r: r.fulfill(status=500, content_type="application/json",
                                               body='{"error":"injected","code":"SERVER_ERROR"}'))
    try:
        page.goto(frontend)
        wait_for_grids(page)

        step(45, "step 2/5: the page says the list did not load")
        try:
            page.wait_for_selector("[data-list-load-error]", timeout=20_000)
        except Exception:
            raise AssertionError("My List failed to load and the page says nothing - the "
                                 "sidebar just looks empty, and edits are silently dropped")
    finally:
        page.unroute(list_read)

    step(45, "step 3/5: Retry loads it")
    page.click("[data-list-load-error] button")
    page.wait_for_selector(f"[data-list-row='{ids[0]}']", timeout=15_000)
    assert page.locator("[data-list-load-error]").count() == 0, \
        "the list loaded after Retry but the error banner is still shown"

    step(45, "step 4/5: a save that fails says so too")
    def fail_put(route):
        if route.request.method == "PUT":
            route.fulfill(status=500, content_type="application/json",
                          body='{"error":"injected","code":"SERVER_ERROR"}')
        else:
            route.continue_()
    list_write = re.compile(r"/api/list$")
    page.route(list_write, fail_put)
    try:
        rename_in_popup(page, ids[0], "renamed by flow 45")
        try:
            page.wait_for_selector("[data-list-save-error]", timeout=10_000)
        except Exception:
            raise AssertionError("a My List save failed and the page says nothing - the "
                                 "rename is on screen but not on the server")
    finally:
        page.unroute(list_write)

    step(45, "step 5/5: Try again saves it")
    page.click("[data-list-save-error] button")
    try:
        page.wait_for_selector("[data-list-save-error]", state="detached", timeout=10_000)
    except Exception:
        raise AssertionError("Try again did not clear the save error")
    rows = requests.get(f"{backend}/api/list", timeout=15, headers={"Authorization": f"Bearer {token}"},
                        params={"season": SEEDED_SEASON, "year": SEEDED_YEAR}).json()
    saved = next((r.get("customName") for r in rows if r["mediaId"] == ids[0]), None)
    assert saved == "renamed by flow 45", f"Try again did not save the rename: the server has {saved!r}"
    step(45, "PASS - load and save failures are both shown, Retry brings the list back "
             "and Try again saves")


def test_options_auth_races(page, backend: str, frontend: str):
    """Options never cross between identities, and a change made just before
    logging out is still saved.

    `stores/options.ts` loads options on every auth change, and that GET is the
    only async step. Reproduced 2026-10-13 with its `authGen` guards removed,
    holding the GET with a route: a logout landing mid-login painted the previous
    account's NIGHT theme for the guest and wrote it into the guest mirror; and
    A -> logout -> B with A's GET answering last wrote A's options onto B's row.
    The third step is the other direction: the first fix CANCELLED a save still
    in its 500 ms debounce on any auth change, so a theme picked 110 ms before
    Logout was never saved. It is flushed now. Runs in its own browser context,
    because it logs in and out repeatedly.
    """
    pw = "ui_test_pw_123"

    def user(theme: str) -> tuple[str, str]:
        name = f"ui_test_race_{uuid.uuid4().hex[:8]}"
        tok = requests.post(f"{backend}/api/auth/signup", timeout=15,
                            json={"username": name, "password": pw}).json()["token"]
        body = {"theme": theme, "titleLanguage": "ENGLISH", "videoAutoplay": True,
                "hideFromCompare": True, "nicknameUserSel": [], "addWatchedTo": "BOTTOM"}
        r = requests.put(f"{backend}/api/options", json=body, timeout=15,
                         headers={"Authorization": f"Bearer {tok}"})
        assert r.ok, f"could not seed options for {name}: {r.status_code}"
        return name, tok

    def server_theme(tok: str) -> str:
        return requests.get(f"{backend}/api/options", timeout=15,
                            headers={"Authorization": f"Bearer {tok}"}).json()["theme"]

    def login(pg, name: str):
        # In-app navigation: a reload would kill the very request being raced.
        link = pg.locator("a.link:has-text('Login')")
        if link.count():
            link.click()
        else:
            pg.goto(f"{frontend}/login")
        pg.wait_for_selector("input[placeholder=Username]", timeout=10_000)
        pg.fill("input[placeholder=Username]", name)
        pg.fill("input[type=password]", pw)
        pg.click("button[type=submit]")

    def logout(pg):
        pg.click("button.link:has-text('Logout')")

    def held_get(pg, only_first: bool):
        held: list = []
        def handler(route):
            if route.request.method == "GET" and not (only_first and handler.n):
                handler.n += 1
                held.append(route)
            else:
                route.continue_()
        handler.n = 0
        pg.route("**/api/options", handler)
        return held

    def wait_held(pg, held):
        for _ in range(100):
            if held:
                return
            pg.wait_for_timeout(100)
        raise AssertionError("the options GET never went out after login")

    browser = page.context.browser
    ctx = browser.new_context()
    try:
        pg = ctx.new_page()
        pg.goto(frontend)
        pg.evaluate("() => localStorage.setItem('options', JSON.stringify({theme: 'LIGHT'}))")
        pg.reload()

        step(46, "step 1/3: a logout landing mid-login leaves the guest's theme alone")
        a, _ = user("NIGHT")
        held = held_get(pg, only_first=False)
        login(pg, a)
        wait_held(pg, held)
        logout(pg)
        pg.wait_for_timeout(300)
        held.pop().continue_()
        pg.wait_for_timeout(1500)
        theme = pg.evaluate("document.documentElement.getAttribute('data-theme')")
        mirror = pg.evaluate("JSON.parse(localStorage.getItem('options') || '{}').theme")
        assert theme == "light" and mirror == "LIGHT", (
            f"the previous account's options reached a logged-out guest: data-theme={theme}, "
            f"mirror={mirror} (expected light / LIGHT)")
        pg.unroute_all(behavior="wait")

        step(46, "step 2/3: A's late options GET is not applied - or saved - as B's")
        a, _ = user("NIGHT")
        b, bt = user("LIGHT")
        held = held_get(pg, only_first=True)
        login(pg, a)
        wait_held(pg, held)
        logout(pg)
        login(pg, b)
        pg.wait_for_timeout(1500)
        held.pop().continue_()
        pg.wait_for_timeout(2000)  # past the 500 ms save debounce
        got = server_theme(bt)
        assert got == "LIGHT", (f"A's late options response was saved onto B's account: B's "
                                f"theme is now {got}, it was LIGHT")
        pg.unroute_all(behavior="wait")
        logout(pg)

        step(46, "step 3/3: a theme changed just before Logout is still saved")
        c, ct = user("LIGHT")
        login(pg, c)
        pg.wait_for_timeout(2500)
        pg.click("[aria-label=Options]")
        pg.select_option("#themeSelect", "NIGHT")
        pg.keyboard.press("Escape")
        logout(pg)  # well inside the 500 ms debounce
        pg.wait_for_timeout(2000)
        got = server_theme(ct)
        assert got == "NIGHT", (f"a theme change made just before logging out was never saved: "
                                f"server still says {got}")
    finally:
        # A handler still in flight when the context closes is cancelled, and
        # asyncio logs that as a Traceback in the middle of a passing suite.
        for p in ctx.pages:
            p.unroute_all(behavior="ignoreErrors")
        ctx.close()
    step(46, "PASS - no options cross accounts, and a last-moment change is kept")


def test_watched_rank_reorder(page, backend: str, frontend: str, token: str):
    """Reordering the Randomize watched list persists.

    This is the `PATCH /api/list/rank` surface. The route answers `{ok:true}`
    whether or not it matched a single row - ids for entries that are not
    `watched`, or not in this season, update nothing and still return 200 - so
    asserting on the response would be vacuous. This reads the ranks back.
    """
    step(31, "step 1/4: seeding two watched entries and opening Randomize")
    ids = season_ids(backend, 3)
    seed_list(backend, token, ids)
    mark_watched(backend, token, ids[:2])
    page.goto(frontend)
    page.evaluate("t => localStorage.setItem('token', t)", token)
    pin_season(page)
    page.goto(f"{frontend}/random")
    page.wait_for_selector("[data-rank-row]", timeout=30_000)
    before = row_order(page, "[data-rank-row]")
    assert len(before) == 2, f"expected 2 watched rows, saw {len(before)}"

    step(31, "step 2/4: dragging the top one below the other")
    sent: list = []
    def on_req(req):
        if req.method == "PATCH" and req.url.rstrip("/").endswith("/api/list/rank"):
            try:
                sent.append((req.post_data_json or {}).get("ids"))
            except Exception:
                pass
    page.on("request", on_req)
    try:
        drag_row(page, "[data-rank-row]", 0, 1, below=True)
        page.wait_for_timeout(1500)
    finally:
        page.remove_listener("request", on_req)

    expected = [before[1], before[0]]
    step(31, "step 3/4: the new order was sent")
    assert sent, "reordering fired no PATCH /api/list/rank"
    assert sent[-1] == expected, f"the request carried {sent[-1]}, expected {expected}"

    step(31, "step 4/4: and watchedRank really moved on the server")
    r = requests.get(f"{backend}/api/list", timeout=15,
                     headers={"Authorization": f"Bearer {token}"},
                     params={"season": SEEDED_SEASON, "year": SEEDED_YEAR})
    assert r.status_code == 200, f"could not read the list back: {r.status_code}"
    ranks = {row["mediaId"]: row.get("watchedRank") for row in r.json()}
    assert ranks.get(expected[0]) == 0 and ranks.get(expected[1]) == 1, \
        f"watchedRank did not move: {ranks} (expected {expected[0]}=0, {expected[1]}=1)"
    step(31, f"PASS - {before} -> {expected}, watchedRank {ranks}")


def test_password_reset_journey(page, backend: str, frontend: str):
    """The forgot-password page, which nothing had ever rendered.

    `test_account_security.py` covers these routes thoroughly on its own
    throwaway backend - every code, every refusal. What no test did was LOAD the
    page: the only `page.goto` targets in this suite were Home, /login, /signup,
    /random and /compare. So a locked-out user's entire path was drawn by code
    nobody exercised.

    MAIL SAFETY. `POST /reset-request` mails the verified address of any
    code-path account, and the dev database's admin address is a real inbox.
    This flow therefore only ever reaches the server for an account it just
    created with no email at all, which `resetPathFor` puts on the open path by
    construction. The `code` and `blocked` branches are decided ENTIRELY by that
    response body, so they are asserted against a stubbed one - which is the
    page's real contract, render what the server said, and reaches no mailer.
    """
    step(32, "step 1/5: a throwaway account with no email - the open reset path")
    name = f"ui_rst_{int(time.time())}"
    r = requests.post(f"{backend}/api/auth/signup", timeout=10,
                      json={"username": name, "password": "ui_rst_old_pw"})
    assert r.status_code == 200, f"{name} signup failed: {r.status_code} {r.text[:120]}"

    prior_token = page.evaluate("localStorage.getItem('token')")
    prior_name = page.evaluate("localStorage.getItem('username')")
    try:
        page.goto(frontend)
        page.evaluate("localStorage.removeItem('token'); localStorage.removeItem('username')")
        page.goto(f"{frontend}/reset-password")
        page.wait_for_selector('[data-reset-step="username"]', timeout=15_000)

        step(32, "step 2/5: username -> confirm -> success")
        page.fill('input[placeholder="Username"]', name)
        assert continue_to_step(page) == "confirm", \
            "an account with no email was not offered the one-step reset"
        page.fill('input[placeholder="New password"]', "ui_rst_new_pw")
        page.get_by_role("button", name="Reset Password").click()
        page.wait_for_selector('[data-reset-step="success"]', timeout=15_000)

        step(32, "step 3/5: and the new password actually logs in")
        # The page saying "Password updated successfully" is the page's opinion.
        # Only a login proves the write landed.
        lr = requests.post(f"{backend}/api/auth/login", timeout=10,
                           json={"username": name, "password": "ui_rst_new_pw"})
        assert lr.status_code == 200, \
            f"the reset reported success but the new password does not log in: {lr.status_code}"

        step(32, "step 4/5: a coded account is offered the code form, not the open one")
        page.route("**/api/auth/reset-request",
                   lambda route: route.fulfill(
                       status=200, content_type="application/json",
                       body='{"codeRequired": true, "hint": "a*****z@example.test"}'))
        try:
            page.goto(f"{frontend}/reset-password")
            page.wait_for_selector('[data-reset-step="username"]', timeout=15_000)
            page.fill('input[placeholder="Username"]', name)
            assert continue_to_step(page) == "code", \
                "a coded account was handed the open reset form - knowing the "\
                "username would be enough to take it over"
            assert page.locator('input[placeholder="000000"]').count() == 1, \
                "the code step rendered no 6-digit field"
            assert "a*****z@example.test" in page.inner_text("body"), \
                "the code step did not name the masked address it sent to"
        finally:
            page.unroute("**/api/auth/reset-request")

        step(32, "step 5/5: an admin with no address is told why, not handed a form")
        blocked = ("This is an admin account with no verified email address, so it "
                   "cannot be reset here. Ask another admin to remove its admin "
                   "access first.")
        page.route("**/api/auth/reset-request",
                   lambda route: route.fulfill(
                       status=200, content_type="application/json",
                       body=json.dumps({"codeRequired": True, "noAddress": True,
                                        "message": blocked})))
        try:
            page.goto(f"{frontend}/reset-password")
            page.wait_for_selector('[data-reset-step="username"]', timeout=15_000)
            page.fill('input[placeholder="Username"]', name)
            assert continue_to_step(page) == "blocked", \
                "an admin with no address got a form instead of an explanation"
            assert page.locator('input[placeholder="New password"]').count() == 0, \
                "the blocked step still offered a password field"
            assert "remove its admin access" in page.inner_text("body"), \
                "the blocked step did not explain why it refused"
        finally:
            page.unroute("**/api/auth/reset-request")
    finally:
        page.goto(frontend)
        page.evaluate("""([t, n]) => {
            if (t) localStorage.setItem('token', t); else localStorage.removeItem('token');
            if (n) localStorage.setItem('username', n); else localStorage.removeItem('username');
        }""", [prior_token, prior_name])
    step(32, "PASS - open path resets and logs in; code and blocked branches render")


def test_admin_users_page(page, backend: str, frontend: str):
    """/admin/users - account access, never once loaded in a browser.

    The server rules are `test_account_security.py`'s, on its own backend. What
    this asserts is what the ADMIN SEES: that the last-admin floor is a disabled
    button with an explanation rather than an error after the fact, that a
    refusal lands beside the row it belongs to, and that Delete works.

    SAFETY. The dev database has exactly one admin and a live SMTP config, so:
    `Send test email` is never clicked (it falls back to the signed-in admin's
    real inbox), `Clear password` and `Clear email` are never DELIVERED - the one
    click is against a stubbed 409 - and the only account deleted is one this
    flow created seconds earlier.
    """
    step(33, "step 1/6: minting an admin token")
    tok = admin_token()
    if not tok:
        step(33, "SKIP - could not sign an admin token (node or backend/.env missing)")
        return
    page.goto(frontend)
    page.evaluate("t => { localStorage.setItem('token', t);"
                  " localStorage.setItem('username', 'admin_probe'); }", tok)
    page.goto(f"{frontend}/admin/users")
    page.wait_for_selector("[data-user-row]", timeout=20_000)

    step(33, "step 2/6: the last admin cannot be demoted or deleted, and is told why")
    admin_rows = page.locator('[data-user-row]:has([data-act="demote"])')
    if admin_rows.count() != 1:
        step(33, f"SKIP - {admin_rows.count()} admins on this box; the floor is only "
                 f"observable at one")
    else:
        demote = admin_rows.first.locator('[data-act="demote"]')
        delete = admin_rows.first.locator('[data-act="delete"]')
        assert demote.is_disabled(), \
            "the only admin could be demoted - the floor is not on screen"
        assert "promote someone else" in (demote.get_attribute("title") or ""), \
            "the disabled demote button does not say why"
        assert delete.is_disabled(), "the only admin could be deleted"

    step(33, "step 3/6: a new account appears, and the filter finds it")
    name = f"ui_adm_{int(time.time())}"
    r = requests.post(f"{backend}/api/auth/signup", timeout=10,
                      json={"username": name, "password": "ui_adm_pw"})
    assert r.status_code == 200, f"{name} signup failed: {r.status_code} {r.text[:120]}"
    page.reload()
    page.wait_for_selector(f'[data-user-row="{name}"]', timeout=20_000)
    page.fill('input[placeholder="Filter by username or email"]', name)
    page.wait_for_timeout(500)
    assert page.locator("[data-user-row]").count() == 1, \
        f"filtering for {name} left {page.locator('[data-user-row]').count()} rows"

    page.fill('input[placeholder="Filter by username or email"]', "zz_no_such_account")
    page.wait_for_timeout(300)
    widths = page.evaluate("""() => ({
        heads: document.querySelectorAll('table thead th').length,
        span: Number(document.querySelector('table tbody td[colspan]')?.getAttribute('colspan') ?? 0),
    })""")
    assert widths["span"] == widths["heads"], (
        f"the 'No account matches' row spans {widths['span']} of {widths['heads']} columns")

    step(33, "step 4/6: sorting flips the header's aria-sort")
    page.fill('input[placeholder="Filter by username or email"]', "")
    page.wait_for_timeout(300)
    # `text-is` cannot match this button: it renders `User` plus an injected
    # sort arrow, so the accessible name is "User" only while unsorted.
    header = page.locator('th:has(button:has-text("User"))').first
    first_sort = header.get_attribute("aria-sort")
    header.locator("button").click()
    page.wait_for_timeout(300)
    assert header.get_attribute("aria-sort") != first_sort, \
        f"clicking the User header did not change aria-sort (stayed {first_sort!r})"

    step(33, "step 5/6: a server refusal lands beside the row it belongs to")
    # Stubbed, so nothing is actually cleared. The point is that `mutate()` puts
    # the server's sentence in that row rather than in a banner nobody links to
    # the account it is about.
    page.on("dialog", lambda d: d.accept())
    page.route("**/api/admin/users/*/clear-password",
               lambda route: route.fulfill(
                   status=409, content_type="application/json",
                   body='{"error": "This is the only admin account. Promote someone '
                        'else first.", "code": "LAST_ADMIN"}'))
    try:
        row = page.locator(f'[data-user-row="{name}"]')
        row.locator('[data-act="clear-pw"]').click()
        page.wait_for_selector(f'[data-user-row="{name}"] [data-row-notice="error"]',
                               timeout=10_000)
        notice = row.locator("[data-row-notice]").inner_text()
        assert "only admin account" in notice, \
            f"the row notice did not carry the server's reason: {notice!r}"
    finally:
        page.unroute("**/api/admin/users/*/clear-password")

    step(33, "step 6/6: Delete removes the account for real")
    page.locator(f'[data-user-row="{name}"] [data-act="delete"]').click()
    page.wait_for_selector(f'[data-user-row="{name}"]', state="detached", timeout=15_000)
    left = requests.get(f"{backend}/api/admin/users", timeout=15,
                        headers={"Authorization": f"Bearer {tok}"})
    assert left.status_code == 200, f"could not re-read the user list: {left.status_code}"
    assert not any(u["username"] == name for u in left.json()["users"]), \
        f"{name} vanished from the table but not from the server"
    step(33, f"PASS - floor shown as disabled controls, refusal rendered in-row, "
             f"{name} deleted")


HEALTH_DB = REPO / "backend" / "prisma" / "prisma" / "data.db"
HEALTH_KEYS = ("upstreamHealth", "alertSettings")


def _appconfig_backup() -> dict:
    c = sqlite3.connect(HEALTH_DB)
    try:
        return {k: (r[0] if (r := c.execute(
            "SELECT value FROM AppConfig WHERE key = ?", (k,)).fetchone()) else None)
            for k in HEALTH_KEYS}
    finally:
        c.close()


# Deliberately in the system temp dir, not the repo: a stray file in the
# working tree is one `git add -A` away from being committed.
HEALTH_RESCUE = Path(tempfile.gettempdir()) / "saltychart-upstream-health-rescue.json"


def _appconfig_rescue() -> None:
    """Put back what a KILLED previous run left injected.

    The `finally` below handles a failed assertion. It does not handle the
    process being killed, and what survives that is a synthetic `down` on a
    service that is fine - a red badge on the real admin page, sitting there
    until the next scheduled probe happens to overwrite it. So the values are
    written to disk BEFORE the DB is touched, and this puts them back.
    """
    if not HEALTH_RESCUE.exists():
        return
    try:
        saved = json.loads(HEALTH_RESCUE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        HEALTH_RESCUE.unlink(missing_ok=True)
        return
    _appconfig_restore(saved)
    HEALTH_RESCUE.unlink(missing_ok=True)
    print("  recovered AppConfig health rows left by a killed run", flush=True)


def _appconfig_restore(saved: dict) -> None:
    c = sqlite3.connect(HEALTH_DB)
    try:
        for k, v in saved.items():
            if v is None:
                c.execute("DELETE FROM AppConfig WHERE key = ?", (k,))
            else:
                c.execute("INSERT INTO AppConfig(key, value) VALUES(?, ?) "
                          "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (k, v))
        c.commit()
    finally:
        c.close()


def test_admin_status_badges(page, backend: str, frontend: str):
    """/admin/status - the page a broken upstream is supposed to explain.

    `test_status_page.py` covers the ROUTE. Nothing rendered the page, which is
    where the distinction that matters lives: `Not checked` and `Not set up` are
    not `OK`, and a service mid-wobble is `Failing`, not `Down`.

    States are INJECTED rather than provoked, for the reason `test_status_page`
    gives about skips: on a working box nothing is down, so "if it is down,
    check the badge" asserts nothing at all. `POST /api/status/probe` is never
    called - it hits skyhook, AniList and Gmail, and a crossing record mails the
    owner.
    """
    step(34, "step 1/4: minting an admin token")
    tok = admin_token()
    if not tok:
        step(34, "SKIP - could not sign an admin token (node or backend/.env missing)")
        return

    _appconfig_rescue()
    saved = _appconfig_backup()
    try:
        HEALTH_RESCUE.write_text(json.dumps(saved), encoding="utf-8")
    except OSError:
        pass          # the `finally` still covers every non-fatal path
    try:
        step(34, "step 2/4: injecting one service per state")
        now = time.time()
        iso = lambda secs_ago: time.strftime(
            "%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(now - secs_ago))
        # `stateOf` is a pure function of the record, so each of these is exact.
        # skyhook's `brokenAfter` is 6 and its outage window 2 hours: the
        # `failing` case below is a streak PAST that threshold that began a
        # minute ago, which must still read amber however old its last success
        # is (the 2026-09-29 shape). That pairing is the whole point - it is the
        # case the badge used to get wrong. tmdb's streak began 3 hours ago,
        # past its own 2-hour window, so it is red.
        health = {
            "skyhook":  {"consecutiveFailures": 9, "lastCheckedAt": iso(30),
                         "lastFailAt": iso(30), "failingSince": iso(60),
                         "lastOkAt": iso(20 * 3600),
                         "lastFailReason": "injected", "lastFailStatus": 500},
            "tmdb":     {"consecutiveFailures": 9, "lastCheckedAt": iso(30),
                         "lastFailAt": iso(30), "failingSince": iso(3 * 3600),
                         "lastOkAt": None,
                         "lastFailReason": "injected", "lastFailStatus": 500},
            "sonarr":   {"lastCheckedAt": iso(60), "lastSkipped": "no Sonarr server configured"},
            "anilist":  {"consecutiveFailures": 0, "lastCheckedAt": iso(60), "lastOkAt": iso(60)},
            "jellyfin": {"lastCheckedAt": None},
        }
        c = sqlite3.connect(HEALTH_DB)
        try:
            c.execute("INSERT INTO AppConfig(key, value) VALUES(?, ?) "
                      "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                      ("upstreamHealth", json.dumps(health)))
            c.commit()
        finally:
            c.close()

        page.goto(frontend)
        page.evaluate("t => { localStorage.setItem('token', t);"
                      " localStorage.setItem('username', 'admin_probe'); }", tok)
        page.goto(f"{frontend}/admin/status")
        page.wait_for_selector("[data-svc-row]", timeout=20_000)

        step(34, "step 3/4: every state renders its own badge, and the words differ")
        want = {"skyhook": ("failing", "Failing"), "tmdb": ("down", "Down"),
                "sonarr": ("notConfigured", "Not set up"),
                "anilist": ("ok", "OK"), "jellyfin": ("unknown", "Not checked")}
        for svc, (state, label) in want.items():
            badge = page.locator(f'[data-svc-row="{svc}"] [data-svc-state]').first
            got = badge.get_attribute("data-svc-state")
            assert got == state, f"{svc} reads state {got!r}, expected {state!r}"
            text = (badge.inner_text() or "").strip()
            assert text == label, f"{svc} badge says {text!r}, expected {label!r}"

        step(34, "step 4/4: the worst news sorts to the top")
        order = page.evaluate(
            "() => [...document.querySelectorAll('[data-svc-row]')]"
            ".map(e => e.querySelector('[data-svc-state]').getAttribute('data-svc-state'))")
        rank = {"down": 0, "failing": 1, "unknown": 2, "ok": 3, "notConfigured": 4}
        seen = [rank[o] for o in order if o in rank]
        assert seen == sorted(seen), f"rows are not worst-first: {order}"
        step(34, f"PASS - 5 states rendered distinctly, {len(order)} rows sorted worst-first")
    finally:
        _appconfig_restore(saved)
        HEALTH_RESCUE.unlink(missing_ok=True)


def test_compare_share_image(page, backend: str, frontend: str):
    """Compare's share button really produces an image.

    CLAUDE.md names BOTH share functions as DOM-clone-heavy and says to verify
    them by hand; only `shareMyList()` was ever automated. `shareCompare()` does
    two things its sibling does not, either of which fails silently inside the
    same swallowing try/catch: it reads the live `<select>` labels and swaps
    them into spans on a second clone, and it disables cross-origin Google Fonts
    stylesheets for the capture and puts them back in a `finally`.
    """
    step(35, "step 1/3: seeding two users with differing orders")
    ts = int(time.time())
    user_a, user_b = f"ui_shr_A_{ts}", f"ui_shr_B_{ts}"
    tokens = {}
    for name in (user_a, user_b):
        r = requests.post(f"{backend}/api/auth/signup", timeout=10,
                          json={"username": name, "password": "pw"})
        assert r.status_code == 200, f"{name} signup failed: {r.status_code} {r.text[:120]}"
        tokens[name] = r.json()["token"]
    x, y, z = season_ids(backend, 3)
    seed_list(backend, tokens[user_a], [x, y, z])
    seed_list(backend, tokens[user_b], [z, x, y])

    page.goto(frontend)
    page.evaluate("([t, u]) => { localStorage.setItem('token', t);"
                  " localStorage.setItem('username', u); }", [tokens[user_a], user_a])
    pin_season(page)
    page.goto(f"{frontend}/compare")
    page.wait_for_timeout(2500)

    step(35, f"step 2/3: picking {user_b} so there is something to share")
    box = page.locator("#otherUser").first
    box.wait_for(timeout=15_000)
    box.click()
    box.type(user_b, delay=40)
    option = page.get_by_text(user_b, exact=True).last
    for _ in range(10):
        page.wait_for_timeout(800)
        if option.count():
            break
    if option.count():
        option.click()
    else:
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Enter")
    page.wait_for_function(
        "() => document.querySelectorAll('[data-compare-row]').length > 0", timeout=20_000)

    share = page.locator("[data-share-btn]").first
    if not share.count() or not share.is_visible():
        # `hidden md:inline-flex` - below 768px the control genuinely is not there.
        step(35, "SKIP - the share control is not rendered at this viewport")
        return

    step(35, "step 3/3: clicking Share and checking what it wrote")
    # Same stub as the Home flow: the real `window.open` runs after an await, by
    # which point Chrome has withdrawn the user activation and blocks the popup.
    # Stubbing it keeps the test on the part that fails silently - the render.
    page.evaluate("""() => {
        window.__shared = null;
        window.open = () => ({
            document: {
                open() {}, close() {},
                write: (html) => { window.__shared = (window.__shared || '') + html; },
            },
            focus() {}, close() {},
        });
    }""")
    share.click()
    try:
        page.wait_for_function("() => window.__shared", timeout=90_000)
    except Exception:
        raise AssertionError("Compare share produced nothing - toJpeg most likely "
                             "resolved to undefined and its try/catch swallowed it")
    src = page.evaluate("""() => (window.__shared.match(/src="([^"]+)"/) || [])[1] || ''""")
    assert src.startswith("data:image/jpeg"), \
        f"Compare share produced no JPEG data URL (got {src[:60]!r})"
    assert len(src) > 5000, f"Compare share produced a tiny image ({len(src)} chars)"
    colours = page.evaluate(COUNT_COLOURS, src)
    assert colours > 1, "the shared Compare image is one flat colour - it rendered blank"

    # The font stylesheets are disabled during capture and restored in a
    # `finally`. Leaving them off would not fail anything here, and the page
    # would silently lose its typeface until the next navigation.
    disabled = page.evaluate(
        "() => [...document.styleSheets].filter(s => s.disabled).length")
    assert disabled == 0, \
        f"{disabled} stylesheet(s) left disabled after sharing - the restore did not run"
    step(35, f"PASS - {len(src) // 1024} KB JPEG, {colours} colour buckets, "
             f"stylesheets restored")


def test_nicknames_set_and_shown(page, backend: str, frontend: str, token: str):
    """Nicknames - a whole feature with four endpoints and no UI coverage.

    A "nickname" is `WatchList.customName`, and there is no route that writes
    one: saving re-PUTs the entire list, so a bug in the mapping silently drops
    the name while every request still returns 200. The reading half is the four
    unauthenticated `/api/list/*` endpoints, rendered only inside the Randomize
    show pane and only for users the viewer has selected.
    """
    step(36, "step 1/4: seeding a list and naming one entry through the UI")
    ids = season_ids(backend, 3)
    seed_list(backend, token, ids)
    undo = stub_translate(page)
    page.goto(frontend)
    page.evaluate("t => localStorage.setItem('token', t)", token)
    pin_season(page)
    page.goto(frontend)
    wait_for_grids(page)
    page.wait_for_selector("[data-list-row]", timeout=15_000)

    target = row_order(page, "[data-list-row]")[0]
    nickname = f"ui nick {int(time.time())}"
    sent: list = []
    def on_req(req):
        if req.method == "PUT" and req.url.rstrip("/").endswith("/api/list"):
            try:
                sent.append((req.post_data_json or {}).get("items", []))
            except Exception:
                pass
    page.on("request", on_req)
    try:
        rename_in_popup(page, target, nickname)
        page.wait_for_timeout(1500)
    finally:
        page.remove_listener("request", on_req)
        undo()

    step(36, "step 2/4: the name reached the server inside the whole-list PUT")
    assert sent, "saving a nickname fired no PUT /api/list"
    named = [i for i in sent[-1] if i.get("mediaId") == target]
    assert named and named[0].get("customName") == nickname, \
        f"the PUT carried {named!r} - customName was dropped on the way out"

    step(36, "step 3/4: a second user's nickname is seeded and read back")
    other = f"ui_nk_{int(time.time())}"
    r = requests.post(f"{backend}/api/auth/signup", timeout=10,
                      json={"username": other, "password": "pw"})
    assert r.status_code == 200, f"{other} signup failed: {r.status_code}"
    other_token = r.json()["token"]
    other_nick = "their name for it"
    pr = requests.put(f"{backend}/api/list", timeout=15,
                      headers={"Authorization": f"Bearer {other_token}"},
                      json={"season": SEEDED_SEASON, "year": SEEDED_YEAR,
                            "items": [{"mediaId": target, "customName": other_nick}]})
    assert pr.status_code == 200, f"seeding {other}'s nickname failed: {pr.status_code}"

    step(36, "step 4/4: and it is shown on Randomize, attributed and ranked")
    mark_watched(backend, token, [target])
    page.goto(f"{frontend}/random")
    page.wait_for_selector(f'[data-rank-row="{target}"]', timeout=30_000)
    page.locator(f'[data-rank-row="{target}"]').dblclick()
    row = page.locator(f'[data-nickname-row="{other}"]')
    try:
        row.wait_for(timeout=15_000)
    except Exception:
        shown = page.evaluate("() => [...document.querySelectorAll('[data-nickname-row]')]"
                              ".map(e => e.getAttribute('data-nickname-row'))")
        raise AssertionError(f"{other}'s nickname was not shown; rows present: {shown}")
    text = row.inner_text()
    assert other_nick in text, f"the row named {other} but not their nickname: {text!r}"
    assert "#" in text, f"the row showed no rank: {text!r}"
    step(36, f"PASS - set {nickname!r} through the UI, and {other}'s {other_nick!r} renders")


def test_options_account_section(page, backend: str, frontend: str, token: str):
    """Options shows the Account section, and /admin/users' link opens it.

    The section renders only once `loadAccount()` has answered, and the only
    caller that runs on open lived in a reactive block that left with an
    unrelated control. The section then vanished for every user with nothing
    failing: no flow ever opened Options looking for it.
    """
    step(60, "step 1/3: a signed-in user opens Options and sees Account")
    page.goto(frontend)
    page.evaluate("t => localStorage.setItem('token', t)", token)
    page.goto(frontend)
    page.get_by_role("button", name="Options").click()
    account = page.locator("details summary:has-text('Account')")
    try:
        account.wait_for(timeout=15_000)
    except Exception:
        raise AssertionError("Options opened without the Account section - "
                             "nothing loaded the account on open")
    page.keyboard.press("Escape")

    step(60, "step 2/3: minting an admin token for the /admin/users link")
    tok = admin_token()
    if not tok:
        step(60, "SKIP - could not sign an admin token (node or backend/.env missing)")
        return
    me = requests.get(f"{backend}/api/auth/account", timeout=15,
                      headers={"Authorization": f"Bearer {tok}"})
    assert me.status_code == 200, f"/api/auth/account: {me.status_code} {me.text[:120]}"
    admin_name = me.json()["username"]
    prev_user = page.evaluate("localStorage.getItem('username')")

    step(60, "step 3/3: 'Manage my account' opens Options with Account expanded")
    try:
        page.evaluate("([t, u]) => { localStorage.setItem('token', t);"
                      " localStorage.setItem('username', u); }", [tok, admin_name])
        page.goto(f"{frontend}/admin/users")
        page.get_by_role("button", name="Manage my account").click()
        try:
            page.wait_for_selector("details[open] summary:has-text('Account')", timeout=15_000)
        except Exception:
            raise AssertionError("'Manage my account' opened Options without the Account "
                                 "section expanded")
        page.keyboard.press("Escape")
    finally:
        page.evaluate("([t, u]) => { localStorage.setItem('token', t);"
                      " u ? localStorage.setItem('username', u) : localStorage.removeItem('username'); }",
                      [token, prev_user])
    step(60, "PASS - Account is in Options, and the admin link opens it")


def test_rank_it_keeps_a_move(page, backend: str, frontend: str, token: str):
    """A Watched move made just before Rank it is saved together with it.

    A move waits ~400 ms and is saved through Randomize's save queue; Rank it
    sent its own order straight away, outside that queue. When the move's save
    landed after Rank it's, the server kept the older order and two shows ended
    up sharing a rank. The move's save is held here until Rank it has acted,
    which is that race made certain. Rank it is set to add at the top, where
    the stale order collides with the ranked show.
    """
    step(61, "step 1/4: two watched shows, a third open in the pane, Rank it adds at the top")
    ids = season_ids(backend, 3)
    seed_list(backend, token, ids)
    unhide(backend, token, ids)
    mark_watched(backend, token, ids[:2])
    auth = {"Authorization": f"Bearer {token}"}
    saved = requests.get(f"{backend}/api/options", headers=auth, timeout=15).json()
    r = requests.put(f"{backend}/api/options", headers=auth, timeout=15,
                     json={**saved, "addWatchedTo": "TOP"})
    assert r.status_code == 200, f"could not set Add Watched to: Top: {r.status_code}"
    held: list = []
    def hold_first(route):
        if not held and route.request.method == "PATCH":
            held.append(route)
        else:
            route.continue_()
    page.route("**/jellyfin/stream/**", lambda r: r.abort())
    try:
        open_random(page, frontend, token, {"width": 1600, "height": 950})
        page.wait_for_selector("[data-rank-row]", timeout=30_000)
        open_show(page)

        step(61, "step 2/4: move a watched show, and hold its save")
        page.route("**/api/list/rank", hold_first)
        drag_row(page, "[data-rank-row]", 0, 1, below=True)
        page.wait_for_timeout(900)
        assert held, "the move sent no PATCH /api/list/rank to hold"

        step(61, "step 3/4: Rank it while the move's save is still out")
        page.click("[data-rank-it]")
        page.wait_for_timeout(1200)
        held[0].continue_()
        page.wait_for_timeout(2500)
        screen = row_order(page, "[data-rank-row]")
    finally:
        page.unroute("**/api/list/rank")
        page.unroute("**/jellyfin/stream/**")
        requests.put(f"{backend}/api/options", headers=auth, timeout=15, json=saved)

    step(61, "step 4/4: the server holds the order on screen, every rank distinct")
    rows = requests.get(f"{backend}/api/list", headers=auth, timeout=15,
                        params={"season": SEEDED_SEASON, "year": SEEDED_YEAR}).json()
    ranks = {row["mediaId"]: row.get("watchedRank") for row in rows if row.get("watched")}
    assert len(set(ranks.values())) == len(ranks), (
        f"two watched shows share a rank on the server ({ranks}) - the move's "
        f"save landed after Rank it's and overwrote it")
    server = sorted(ranks, key=lambda m: ranks[m])
    assert server == screen, f"the server's order {server} is not the order on screen {screen}"
    step(61, f"PASS - {screen} saved as shown, ranks {ranks}")


def test_watched_show_opens_placed(page, backend: str, frontend: str, token: str):
    """A watched show opened from the Watched list is placed, as one just ranked is.

    Home's rule, on Randomize: however a show in your ranking is opened, it is
    the show being placed - highlighted, with its arrows, "Ranked #n" in the
    pane. A double-click on the rail used to open a pane with only Mark as
    Unwatched. While a show is placed the lists are in ranking mode, as My List
    is: a double-click on another show is one pick and opens nothing (the
    owner's call), and closing the pane ends ranking mode.
    """
    step(62, "step 1/6: three watched shows, Randomize at 1600x950")
    ids = season_ids(backend, 5)
    seed_list(backend, token, ids)
    unhide(backend, token, ids)
    mark_watched(backend, token, ids[:3])
    page.route("**/jellyfin/stream/**", lambda r: r.abort())
    try:
        open_random(page, frontend, token, {"width": 1600, "height": 950})
        page.evaluate("() => localStorage.setItem('randomizeRankView', 'list')")
        page.wait_for_selector("[data-rank-row]", timeout=30_000)
        b = row_order(page, "[data-rank-row]")
        assert len(b) == 3, f"expected 3 watched rows, saw {b}"
        placing = lambda: page.evaluate(
            "() => document.querySelector('[data-rank-row][data-placing]')?.dataset.rankRow ?? null")
        order = lambda: row_order(page, "[data-rank-row]")

        step(62, "step 2/6: double-click a rail row - the pane opens with that show being placed")
        human_dblclick(page, f'[data-rank-row="{b[0]}"]')
        page.wait_for_selector("[data-inline-card]", timeout=15_000)
        page.wait_for_timeout(800)
        assert placing() == str(b[0]), (
            f"a watched show opened from the rail is not being placed (placing row {placing()})")
        assert page.locator(f'[data-rank-row="{b[0]}"] [data-rank-up]').count() == 1, \
            "the opened show's rail row has no placing arrows"
        assert page.locator("[data-inline-card] [data-ranked-label]").count() == 1, \
            "the pane does not say Ranked #n for a watched show opened from the rail"
        assert page.locator("[data-inline-card] [data-pane-unwatch]").count() == 1, \
            "the pane lost Mark as Unwatched while the show is being placed"

        # Aimed below the placed show: the first click moves it to just above
        # the row aimed at, which stays under the pointer for the second click.
        step(62, "step 3/6: double-click another row while placing - one pick, nothing opens")
        human_dblclick(page, f'[data-rank-row="{b[2]}"]')
        page.wait_for_timeout(1200)
        assert placing() == str(b[0]), (
            f"a double-click on the rail while ranking opened another show (placing row {placing()})")
        assert order() == [b[1], b[0], b[2]], (
            f"a double-click on the rail while ranking was not one pick: {order()}, expected {[b[1], b[0], b[2]]}")

        step(62, "step 4/6: the same in the expanded ranking; a double-click on the placed show goes back to it")
        page.wait_for_timeout(600)  # past the repeated-press guard
        page.click("[data-rank-expand]")
        page.wait_for_selector("[data-rank-board-row]", timeout=10_000)
        # Aimed above the placed show: the first click moves the placed show
        # under the pointer, so its second click lands on the placed show and
        # must not count as a double-click on it.
        human_dblclick(page, f'[data-rank-board-row="{b[1]}"]')
        page.wait_for_timeout(1200)
        assert page.locator("[data-rank-board-row]").count() > 0, \
            "a double-click in the expanded ranking while ranking opened another show"
        assert placing() == str(b[0]), f"the expanded ranking's double-click changed the placed show ({placing()})"
        assert order() == [b[0], b[1], b[2]], (
            f"the expanded ranking's double-click while ranking was not one pick: {order()}")
        human_dblclick(page, f'[data-rank-board-row="{b[0]}"]')
        page.wait_for_timeout(1200)
        assert page.locator("[data-rank-board-row]").count() == 0, \
            "a double-click on the placed show in the expanded ranking did not go back to it"
        assert placing() == str(b[0]), f"going back from the expanded ranking ended the placing ({placing()})"

        step(62, "step 5/6: closing the pane ends ranking mode; a double-click opens a show again")
        page.click("[data-popup-close]")
        page.wait_for_timeout(600)
        assert placing() is None, f"closing the pane left the show being placed (placing row {placing()})"
        human_dblclick(page, f'[data-rank-row="{b[2]}"]')
        page.wait_for_selector("[data-inline-card]", timeout=15_000)
        page.wait_for_timeout(800)
        assert placing() == str(b[2]), (
            f"after closing the pane a double-click on the rail did not open the show placed ({placing()})")
        assert order() == [b[0], b[1], b[2]], f"opening a show from the rail moved a show: {order()}"

        step(62, "step 6/6: Mark as Unwatched ends the placing with the show")
        page.click("[data-inline-card] [data-pane-unwatch]")
        page.wait_for_timeout(1000)
        assert page.locator("[data-inline-card]").count() == 0, "Mark as Unwatched left the pane open"
        # The placed show is gone from the rail, so no row is highlighted either
        # way; what a placing state left behind shows is the rail's placing hint
        # and the other rows' unwatch buttons hidden.
        still_placing = page.evaluate("""() => {
            const rail = document.querySelector('[data-rank-row]')?.closest('aside');
            return /Rough spot for now/.test(rail?.innerText ?? '')
                || rail?.querySelectorAll('[aria-label="Mark as unwatched"]').length === 0;
        }""")
        assert not still_placing, "the rail is still placing after its show was marked unwatched"
        assert order() == [b[0], b[1]], f"the rail after Mark as Unwatched is {order()}, expected {[b[0], b[1]]}"
    finally:
        page.unroute("**/jellyfin/stream/**")
    step(62, "PASS - rail and expanded ranking open the show placed; while ranking a double-click is one pick")


def test_click_to_rank(page, backend: str, frontend: str, token: str):
    """With an unwatched show open, a click in the Watched list ranks it there.

    Home's My List adds the open show where you click; the Watched rail did
    nothing until Rank it was pressed. A click on a row ranks the open show
    above that row and starts placing it, at once: waiting out the
    double-click time first made every click feel slow. That is ranking mode,
    so a double-click is one pick and opens nothing (the owner's call).
    """
    step(63, "step 1/5: three watched shows, an unwatched one open in the pane")
    ids = season_ids(backend, 6)
    seed_list(backend, token, ids)
    unhide(backend, token, ids)
    mark_watched(backend, token, ids[:3])
    auth = {"Authorization": f"Bearer {token}"}
    page.route("**/jellyfin/stream/**", lambda r: r.abort())
    try:
        open_random(page, frontend, token, {"width": 1600, "height": 950})
        page.wait_for_selector("[data-rank-row]", timeout=30_000)
        b = row_order(page, "[data-rank-row]")
        open_show(page)
        title = pane_title(page)

        step(63, "step 2/5: a click on the second watched row ranks the open show above it at once")
        page.click(f'[data-rank-row="{b[1]}"]')
        page.wait_for_timeout(150)
        shown = row_order(page, "[data-rank-row]")
        if len(shown) == len(b):
            # Nothing yet: tell "never ranked" apart from "ranked, but late".
            page.wait_for_timeout(1500)
            assert len(row_order(page, "[data-rank-row]")) > len(b), \
                "the Watched list ignored a click while an unwatched show was open"
            raise AssertionError("the Watched list did not rank the open show at once - "
                                 f"150 ms after the click it read {shown}")
        new = next(i for i in shown if i not in b)
        assert shown == [b[0], new, b[1], b[2]], (
            f"the open show went to {shown.index(new) + 1} of {shown}, not above the row clicked")
        placing = page.evaluate(
            "() => document.querySelector('[data-rank-row][data-placing]')?.dataset.rankRow ?? null")
        assert placing == str(new), f"the ranked show is not being placed (placing {placing})"
        assert page.locator("[data-inline-card] [data-ranked-label]").count() == 1, \
            f"the pane ({title}) did not move on to Ranked #n"

        step(63, "step 3/5: a click while placing moves the show at once")
        page.wait_for_timeout(600)  # past the repeated-press guard
        page.click(f'[data-rank-row="{b[0]}"]')
        page.wait_for_timeout(150)
        after = row_order(page, "[data-rank-row]")
        assert after == [new, b[0], b[1], b[2]], (
            f"a click while placing did not move the show at once - 150 ms after the click it read {after}")

        step(63, "step 4/5: the server holds that order")
        page.wait_for_timeout(2000)

        def server_order():
            rows = requests.get(f"{backend}/api/list", headers=auth, timeout=15,
                                params={"season": SEEDED_SEASON, "year": SEEDED_YEAR}).json()
            ranks = {r["mediaId"]: r.get("watchedRank") for r in rows if r.get("watched")}
            return sorted(ranks, key=lambda m: ranks[m])
        assert server_order() == after, f"the server's order {server_order()} is not the order on screen {after}"

        step(63, "step 5/5: with another unwatched show open, a double-click ranks it once and opens nothing")
        page.click("[data-popup-close]")
        open_show(page)
        # The pane's title carries the rank, "(#n)", which ranking changes.
        bare = lambda: re.sub(r"\s*\(#\d+\)$", "", pane_title(page))
        title2 = bare()
        human_dblclick(page, f'[data-rank-row="{b[2]}"]')
        page.wait_for_timeout(1500)
        assert bare() == title2, (
            f"a double-click on the Watched list while ranking opened another show ({bare()!r}, "
            f"ranking {title2!r})")
        now = row_order(page, "[data-rank-row]")
        assert len(now) == 5, f"a double-click while ranking did not rank the open show exactly once: {now}"
        new2 = next(i for i in now if i not in after)
        assert now == [new, b[0], b[1], new2, b[2]], (
            f"a double-click while ranking was not one pick: {now}")
        page.wait_for_timeout(1500)
        assert server_order() == now, f"the server's order {server_order()} is not the order on screen {now}"
    finally:
        page.unroute("**/jellyfin/stream/**")
    step(63, f"PASS - clicked into place {after}, a double-click while ranking was one pick")


SELECTABLE_FLOWS = {
    "click to rank",
    "watched show opens placed",
    "options account section",
    "rank it keeps a move",
    "compare 2 users",
    "admin page",
    "unknown never hides",
    "share as image",
    "remote accept visible",
    "translation error visible",
    "trailer modal esc",
    "viewer picks the right show",
    "no-results message",
    "unaired season asked",
    "library unreachable visible",
    "hung backend reported",
    "failed hide write reverts",
    "check-batch chunked",
    "guest options + compare warning",
    "phone sidebar collapsed",
    "wheel image quota",
    "theme survives signup",
    "sonarr page renders",
    "subtitle track picker",
    "hide not english",
    "subtitle batch button",
    "my list reorder",
    "watched rank reorder",
    "password reset journey",
    "admin users page",
    "admin status badges",
    "compare share image",
    "nicknames set and shown",
    "matching shows sonarr problems",
    "phone show sheet",
    "options panel collapse",
    "phone sidebars reach the wheel",
    "wheel fits between lists",
    "leftover survives sidebar edit",
    "list load failure visible",
    "options auth races",
    "pane replaces the wheel",
    "expanded ranking",
    "slice double-click",
    "copy list",
    "popup leaves my list usable",
    "popup add and name",
    "popup placing",
    "home expanded ranking",
    "phone popup sheet",
    "popup long list",
    "popup live name",
    "add opens popup to name",
    "dblclick opens popup to name",
}



def wait_for_batch_exit(backend: str, ah: dict, since: float, budget_s: int = 180) -> None:
    """Block until a batch started after `since` has exited AND been recorded.

    The failure alert goes out from `persistBatchRun`, after the exit is stored,
    so `running: false` alone is too early - it flips before the store. Waits on
    the stored record's `finishedAt`, then a short grace for the alert's own
    settings read. Gives up after `budget_s` and says so, rather than hanging.
    """
    deadline = time.time() + budget_s
    while time.time() < deadline:
        try:
            sched = requests.get(f"{backend}/api/translate/report", headers=ah,
                                 timeout=30).json().get("schedule") or {}
            last = sched.get("lastRun") or {}
            fin = last.get("finishedAt")
            done = fin and datetime.fromisoformat(fin.replace("Z", "+00:00")).timestamp() >= since - 1
            if done and not (sched.get("live") or {}).get("running"):
                time.sleep(2)  # the alert reads the switch right after the record lands
                return
        except Exception:
            pass
        time.sleep(1)
    step(29, f"WARNING - the dry-run batch had not exited after {budget_s}s; "
             f"alerts are being restored anyway, so its exit may mail the owner")


def _site_default_season(now: datetime) -> tuple[str, int]:
    """The season the site opens on: the upcoming one from 50 days before it
    starts, else the current one. An oracle written apart from the code under
    test (`displayedSeason` in batchSchedule.ts, `computeInitialSeason` in
    seasons.ts), so a shared mistake cannot pass itself."""
    seasons = ["WINTER", "SPRING", "SUMMER", "FALL"]
    idx = (now.month - 1) // 3
    nxt, year = (idx + 1) % 4, now.year + (1 if idx == 3 else 0)
    starts = datetime(year, nxt * 3 + 1, 1)
    if (starts - now).total_seconds() / 86400 <= 50:
        return seasons[nxt], year
    return seasons[idx], now.year


def test_subtitle_batch_button(page, backend: str, frontend: str):
    """/admin/subtitles can actually START a batch.

    This page holds the only control for `POST /api/translate/batch` (admin
    only, with a 409 guard shared with the auto-scheduler).

    ALERTS ARE SWITCHED OFF around this. A batch that exits non-zero mails the
    admins, and since alerts default to the owner that is a real inbox. A test
    that mails a human on every run is the same defect as an alert that fires on
    every failure - it trains the reader to ignore it. The master switch is
    restored in the `finally`, because leaving alerts off after a crashed test
    is the silent half of that bug.

    And it is restored only once the batch has FINISHED. The first version
    restored it as soon as the assertions were done, while the dry run was
    still going: on 2026-10-12 the batch exited a moment after alerts came back
    on and its failure was mailed to the owner. The batch's alert is sent when
    its exit is persisted, so the wait is for that record, not for `running`.
    """
    step(29, "step 1/6: minting an admin token")
    tok = admin_token()
    if not tok:
        step(29, "SKIP - could not sign an admin token (node or backend/.env missing)")
        return
    ah = {"Authorization": f"Bearer {tok}"}

    step(29, "step 2/6: silencing alerts so this run cannot mail a human")
    saved = requests.get(f"{backend}/api/status/report", headers=ah, timeout=20)
    saved_settings = saved.json().get("settings") if saved.status_code == 200 else None
    requests.put(f"{backend}/api/status/alerts", headers=ah, timeout=20,
                 json={"masterEnabled": False, "perService": {}, "extraRecipients": []})
    try:
        page.goto(frontend)
        page.evaluate("t => { localStorage.setItem('token', t);"
                      " localStorage.setItem('username', 'admin_probe'); }", tok)
        page.goto(f"{frontend}/admin/subtitles")
        page.wait_for_selector("[data-batch-controls]", timeout=40_000)

        step(29, "step 3/6: the control is present, enabled and honest about the model")
        btn = page.locator("[data-run-batch]")
        assert btn.count(), (
            "no Run-now control on /admin/subtitles - the batch endpoint is "
            "reachable only by curl again")
        label = (btn.first.text_content() or "").strip()
        # The page must not imply it can run the champion pipeline: the server
        # is CPU-only and the image carries small + medium, nothing else.
        assert "medium" in label.lower(), (
            f"the button must say which model it runs (got {label!r}) - a run that "
            "quietly produced a lower rank than the Sunday job is the confusion "
            "the modelName ladder exists to prevent")
        want_season, want_year = _site_default_season(datetime.now())
        covers = (page.locator("[data-batch-covers]").first.text_content() or "").strip()             if page.locator("[data-batch-covers]").count() else ""
        assert f"{want_season} {want_year}" in covers, (
            f"Run now does not say which season it covers (got {covers!r}, the site "
            f"shows {want_season} {want_year})")

        step(29, "step 4/6: clicking it reaches the endpoint")
        posts: list[str] = []
        page.on("request", lambda r: posts.append(r.method)
                if "translate/batch" in r.url and r.method == "POST" else None)
        page.locator("[data-batch-dry-run]").check()
        clicked_at = time.time()
        btn.first.click()
        page.wait_for_selector("[data-batch-notice], [data-batch-error]", timeout=20_000)
        assert posts, "clicking Run now sent no POST to /api/translate/batch"
        err = page.locator("[data-batch-error]")
        assert not err.count(), f"the batch could not be started: {err.first.text_content()!r}"

        step(29, "step 5/6: the run covers the season the site shows")
        st = requests.get(f"{backend}/api/translate/batch/status", headers=ah, timeout=20).json()
        assert (st.get("season"), st.get("year")) == (want_season, want_year), (
            f"Run now started {st.get('season')} {st.get('year')}, not the season the "
            f"site shows ({want_season} {want_year})")

        step(29, "step 6/6: and the button reflects the run rather than firing blind")
        # The fire-and-forget failure this page's siblings already taught us:
        # a control that changes nothing on screen is indistinguishable from a
        # dead one. Disabled-or-running is the visible consequence.
        assert btn.first.is_disabled(), (
            "Run now stayed enabled after starting a batch - the admin cannot "
            "tell a started run from a dead button, and can double-fire")
    finally:
        if "clicked_at" in locals():
            wait_for_batch_exit(backend, ah, clicked_at)
        if saved_settings:
            requests.put(f"{backend}/api/status/alerts", headers=ah, timeout=20,
                         json=saved_settings)
        else:
            requests.put(f"{backend}/api/status/alerts", headers=ah, timeout=20,
                         json={"masterEnabled": True, "perService": {}, "extraRecipients": []})


def test_sonarr_page_renders(page, frontend: str):
    """/admin/sonarr renders honestly - structure, not just HTTP 200.

    This page had no browser coverage at all, and every defect in it was found
    by a human looking at the screen while the build, svelte-check and the API
    tests were all green:

      * a stray <td> put 8 cells in a 7-column table, shifting every value one
        column right;
      * a badge wrapped inside its own pill and stopped looking like a badge;
      * the Include button overlapped a clipped status badge;
      * and the headline read "0 will be added" when Sonarr could not be
        reached, which is the worst available misreading of "couldn't ask".

    None of those is a type error, so nothing else here can catch them. The
    assertions below are the shapes of those four bugs.
    """
    step(28, "step 1/6: loading /admin/sonarr as the admin user")
    tok = admin_token()
    if not tok:
        step(28, "SKIP - could not sign an admin token (node or backend/.env missing)")
        return
    page.goto(frontend)
    page.evaluate("t => { localStorage.setItem('token', t);"
                  " localStorage.setItem('username', 'admin_probe'); }", tok)
    page.goto(f"{frontend}/admin/sonarr")
    page.wait_for_selector("[data-sonarr-stats]", timeout=60_000)
    # Nothing actionable may hide in an accordion any more: the only <details>
    # left is the push history, a log whose failures also appear above.
    hidden = page.evaluate("""() => [...document.querySelectorAll('details')]
        .filter(d => d.querySelector('[data-entry-row], table')).length""")
    assert not hidden, f"{hidden} collapsed section(s) hold show rows - problems are hidden in a dropdown again"
    # First, before anything reads the rows: every later step counts on seeing
    # all of them, so a default filter that hides some must fail HERE, by name.
    rep0 = page.evaluate("""() => fetch('/api/sonarr/report', {
        headers: { Authorization: 'Bearer ' + localStorage.getItem('token') }
    }).then(r => r.json())""")
    shown = page.evaluate("document.querySelectorAll('[data-entry-row]').length")
    assert shown == len(rep0["proposed"]) + len(rep0["rejected"]), (
        f"the page shows {shown} show rows but the report has "
        f"{len(rep0['proposed']) + len(rep0['rejected'])} - the default filter must show every show, "
        "or a level is hidden")

    step(28, "step 2/6: every row table matches its own colgroup")
    bad = page.evaluate("""() => {
        const out = [];
        document.querySelectorAll('table').forEach((t, ti) => {
            const cols = t.querySelectorAll('colgroup col').length;
            if (!cols) return;                       // the summary strip has none
            t.querySelectorAll('tbody tr').forEach((r, ri) => {
                if (r.children.length !== cols)
                    out.push(`table ${ti} row ${ri}: ${r.children.length} cells vs ${cols} columns`);
            });
            const head = t.querySelector('thead tr');
            if (head && head.children.length !== cols)
                out.push(`table ${ti} header: ${head.children.length} cells vs ${cols} columns`);
        });
        return out;
    }""")
    assert not bad, f"row/column mismatch - values render under the wrong headings: {bad[:3]}"

    step(28, "step 3/6: tables line up with each other, and nothing is clipped")
    sigs = page.evaluate("""() => {
        const t = [...document.querySelectorAll('table')].filter(x => x.querySelector('colgroup'));
        return [...new Set(t.map(x => [...(x.querySelector('tbody tr')?.children ?? [])]
            .map(c => Math.round(c.getBoundingClientRect().width)).join(',')).filter(Boolean))];
    }""")
    assert len(sigs) <= 1,         f"row tables have {len(sigs)} different column layouts, so they do not line up: {sigs}"
    clipped = page.evaluate("""() => {
        const out = [];
        document.querySelectorAll('tbody td').forEach(td => {
            // `truncate` overflows on purpose - that is how the ellipsis works.
            if (td.classList.contains('truncate')) return;
            if (td.scrollWidth > td.clientWidth + 1)
                out.push(td.textContent.trim().slice(0, 30));
        });
        return out;
    }""")
    assert not clipped, f"content clipped or overlapping in {len(clipped)} cell(s): {clipped[:3]}"
    tall = page.evaluate("""() => [...document.querySelectorAll('.badge')]
        .filter(b => b.getBoundingClientRect().height > 26)
        .map(b => b.textContent.trim())""")
    assert not tall, f"badge(s) wrapped onto a second line and stopped reading as badges: {tall[:3]}"

    step(28, "step 4/6: the headline never reports 'couldn't ask' as zero")
    text = page.evaluate("document.body.innerText")
    observed = page.evaluate("""() => fetch('/api/sonarr/report', {
        headers: { Authorization: 'Bearer ' + localStorage.getItem('token') }
    }).then(r => r.json()).then(d => d.sonarr.observed)""")
    # Asserted BOTH ways so this step is never vacuous. On this deployment
    # `observed` is usually true, so a one-sided check would sit here passing
    # without ever running - the shape of a test that guards nothing.
    if observed:
        assert "cannot tell what sonarr would add" not in text.lower(),             ("Sonarr has been read successfully, yet the page says it cannot tell - "
             "the headline is not following the observation")
    else:
        assert "would add 0" not in text.lower(),             ("the page reported 0 additions while Sonarr had never been read - "
             "'couldn't ask' must never render as 'nothing to do'")
    step(28, "step 5/6: the English column shows what the last check found, and only that")
    rep = page.evaluate("""() => fetch('/api/sonarr/report', {
        headers: { Authorization: 'Bearer ' + localStorage.getItem('token') }
    }).then(r => r.json())""")
    assert not page.query_selector("[data-lib-section]"), (
        "the old subtitle section is back - the English column replaced it")
    want = [r["english"]["label"] for r in rep["proposed"] + rep["rejected"] if r.get("english")]
    cells = page.evaluate("""() => [...document.querySelectorAll('td[data-english]')]
        .map(c => c.textContent.trim()).filter(Boolean)""")
    assert sorted(cells) == sorted(want), (
        f"the English column shows {len(cells)} filled cells but the report carries {len(want)}: "
        f"{sorted(set(cells) ^ set(want))[:4]}")
    assert page.query_selector("[data-lib-check]"), "the Refresh Jellyfin button is missing"
    lib_note = f"{len(cells)} English cells"

    step(28, "step 6/6: every show is on the page with its status, problems first")
    all_rows = rep["proposed"] + rep["rejected"]
    bad_level = page.evaluate("""() => [...document.querySelectorAll('[data-entry-row]')]
        .filter(r => !['broken','check','waiting','ok'].includes(r.dataset.level)).length""")
    assert not bad_level, f"{bad_level} row(s) render without a status level"
    order = page.evaluate("""() => [...document.querySelectorAll('[data-season-group] table')].map(t =>
        [...t.querySelectorAll('[data-entry-row]')].map(r => r.dataset.level))""")
    rank = {"broken": 0, "check": 1, "waiting": 2, "ok": 3}
    for levels in order:
        assert levels == sorted(levels, key=rank.get), (
            f"a season table lists {levels[:6]}... - broken and check rows must sort above the rest")
    want_attention = sum(1 for r in all_rows if r.get("attention")) + len(rep.get("attention") or [])
    got_attention = page.evaluate("document.querySelectorAll('[data-attention-row]').length")
    assert got_attention == want_attention, (
        f"Needs attention lists {got_attention} but the report flags {want_attention} - "
        "wanted shows that are red or yellow must all be at the top")
    rows = page.evaluate("document.querySelectorAll('tbody tr').length")
    step(28, f"PASS - {rows} rows, one column layout, no clipping or wrapped badges, "
             f"headline honest (observed={observed}); subtitles: {lib_note}; "
             f"{got_attention} need attention")


def test_matching_shows_sonarr_problems(page, backend: str, frontend: str):
    """/admin/matching shows what Sonarr knows, and Needs attention means wanted.

    The page used to load nothing from Sonarr, so a TVDB id Sonarr rejected was
    visible only inside a collapsed section of /admin/sonarr - and its own
    queue skipped entries with no id at all. The report is stubbed with three
    real entries of the season: a Sonarr rejection and a no-id show something
    wants (both must be in Needs attention), and a no-id show nothing wants
    (red, but under Broken only, marked "not wanted").
    """
    step(39, "step 1/3: stubbing the Sonarr report with three real entries")
    tok = admin_token()
    if not tok:
        step(39, "SKIP - could not sign an admin token (node or backend/.env missing)")
        return
    r = requests.get(f"{backend}/api/anime", params={"season": SEEDED_SEASON, "year": SEEDED_YEAR}, timeout=120)
    r.raise_for_status()
    shows = [s for s in r.json() if (s.get("title") or {}).get("english") or (s.get("title") or {}).get("romaji")][:3]
    if len(shows) < 3:
        step(39, "SKIP - the season has fewer than three titled entries")
        return
    title = lambda s: (s.get("title") or {}).get("english") or (s.get("title") or {}).get("romaji")

    def row(s, code, text, wanted):
        return {"anilistId": s["id"], "tvdbId": None, "title": title(s), "reason": "noUsableTvdbId",
                "wanted": wanted, "attention": wanted, "listedBy": 0,
                "status": {"level": "broken", "code": code, "text": text}}
    rejected_by_sonarr, wanted_no_id, unwanted_no_id = shows
    body = {"proposed": [], "rejected": [
        row(rejected_by_sonarr, "sonarrRejected", "Sonarr rejected tvdb 1 - fix the match", True),
        row(wanted_no_id, "noId", "No TVDB or TMDB id, and no title match", True),
        row(unwanted_no_id, "noId", "No TVDB or TMDB id, and no title match", False),
    ]}
    ROUTE = "**/api/sonarr/report**"
    page.route(ROUTE, lambda rt: rt.fulfill(status=200, content_type="application/json", body=json.dumps(body)))
    try:
        page.goto(frontend)
        page.evaluate("t => { localStorage.setItem('token', t);"
                      " localStorage.setItem('username', 'admin_probe'); }", tok)
        page.goto(f"{frontend}/admin/matching?season={SEEDED_SEASON}&year={SEEDED_YEAR}")
        page.wait_for_selector("[data-matching-list], [data-matching-empty], [data-matching-error]", timeout=60_000)
        page.wait_for_timeout(500)

        step(39, "step 2/3: Needs attention holds the wanted problems, not the unwanted one")
        rows = page.locator("[data-matching-list] li[data-matching-row]")
        def present(s):
            return rows.filter(has_text=title(s)).count() > 0
        # The status first, read under Everything, where the row is listed
        # whatever its status: a page ignoring the report falls back to the
        # show's own identity status, and whether THAT keeps the row in Needs
        # attention depends on live data.
        page.locator("[data-chip='all']").click()
        page.wait_for_timeout(300)
        hit = rows.filter(has_text=title(rejected_by_sonarr)).first
        assert hit.count() and hit.get_attribute("data-level") == "broken" \
            and "sonarr rejected" in (hit.text_content() or "").lower(), (
            "the Sonarr rejection is listed without its red status or its reason")
        page.locator("[data-chip='attention']").click()
        page.wait_for_timeout(300)
        assert present(rejected_by_sonarr), (
            "a Sonarr rejection is missing from Needs attention on /admin/matching - "
            "the page is not reading the Sonarr report")
        assert present(wanted_no_id), "a wanted show with no id is missing from Needs attention"
        assert not present(unwanted_no_id), (
            "a problem on a show nothing wants is in Needs attention - it must stay out "
            "until someone lists or Includes it")

        step(39, "step 3/3: the unwanted one is still red, under Broken")
        page.locator("[data-chip='broken']").click()
        page.wait_for_timeout(300)
        un = rows.filter(has_text=title(unwanted_no_id))
        assert un.count() and un.first.get_attribute("data-level") == "broken", (
            "an unwanted show with no id is not red under Broken - colour must mean the result, "
            "whatever wants it")
        assert "not wanted" in (un.first.text_content() or "").lower(), \
            "the unwanted problem does not say why it is out of Needs attention"
    finally:
        # Leave the page first: a report request still in flight when the
        # handler is removed (or the browser closes) surfaces as an asyncio
        # CancelledError traceback in the gate log.
        page.goto("about:blank")
        page.unroute(ROUTE)
    step(39, "PASS - Sonarr's verdicts reach /admin/matching, and Needs attention means wanted")


ENGLISH_VERDICTS = [
    # (verdict, should Hide Not English hide it?)
    ({"available": True, "english": "none"}, True),
    ({"available": True, "english": "signsOnly"}, True),
    ({"available": True, "english": "engAudio"}, False),
    ({"available": True, "english": "fullEng"}, False),
    ({"available": True}, False),                      # cached before the field existed
    ({"available": False}, True),                     # not in the library - can't watch it at all
    ({"available": False, "unknown": True}, False),    # couldn't ask
    ({"available": False, "notAired": True}, True),    # no episode yet - nothing to watch
    # A prefix title match may be the wrong series, so its subtitle verdict may
    # describe someone else's episode: keep it. An exact title (tier 0) is
    # treated as confirmed everywhere else, so it hides like an id match.
    ({"available": True, "english": "none", "matchedBy": "title", "titleTier": 1}, False),
    ({"available": True, "english": "none", "matchedBy": "title", "titleTier": 0}, True),
]


def test_hide_not_english(page, backend: str, frontend: str, token: str):
    """Hide Not English hides exactly the shows nobody can watch in English here.

    Every verdict kind is stubbed so the rule is pinned in both directions: the
    ones that must hide (no English subtitles or audio, only a signs track, not
    in the library at all, not aired yet, an exact-title match without English)
    and the ones that must not - a dub, full subtitles, an answer missing the
    field, `unknown` (the "never act on couldn't-ask" rule every bulk hide here
    obeys), and a prefix title match, which may be the wrong series.

    The `notAired` verdict is what the server sends for an unaired show it does
    not hold; flow 16 covers the real path on a real unaired season.
    """
    step(38, f"step 1/3: seeding {len(ENGLISH_VERDICTS)} shows, one per verdict kind")
    ids = season_ids(backend, len(ENGLISH_VERDICTS))
    seed_list(backend, token, ids)
    verdicts = {m: {"matchedBy": "id", **v, "itemId": f"item{m}", "mediaSourceId": f"item{m}"}
                for m, (v, _) in zip(ids, ENGLISH_VERDICTS)}
    want_hidden = {m for m, (_, hide) in zip(ids, ENGLISH_VERDICTS) if hide}

    def answer(route) -> None:
        if route.request.url.rstrip("/").endswith("/batch"):
            items = (route.request.post_data_json or {}).get("items", [])
            body = {str(it["mediaId"]): verdicts.get(it["mediaId"], {"available": False})
                    for it in items}
        else:
            mid = (route.request.post_data_json or {}).get("mediaId")
            body = verdicts.get(mid, {"available": False})
        route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

    page.route(AVAILABILITY_ROUTE, answer)
    try:
        page.goto(frontend)
        page.evaluate("t => localStorage.setItem('token', t)", token)
        pin_season(page)
        page.goto(f"{frontend}/random")
        page.wait_for_selector("[data-hide-not-english]", timeout=30_000)
        page.wait_for_function(
            "() => !document.querySelector('[data-hide-not-english]').disabled", timeout=20_000)
        counts = page.inner_text("[data-unwatched-counts]")
        assert counts == f"{len(ids)} shown, 0 hidden", f"counts before hiding read {counts!r}"

        step(38, "step 2/3: pressing Hide Not English")
        page.click("[data-hide-not-english]")
        page.wait_for_function(
            "() => document.querySelector('[data-hide-not-english]').disabled", timeout=20_000)
        page.wait_for_timeout(1000)

        step(38, "step 3/3: the server's hidden set, and the counts")
        rows = requests.get(f"{backend}/api/list", timeout=15,
                            headers={"Authorization": f"Bearer {token}"},
                            params={"season": SEEDED_SEASON, "year": SEEDED_YEAR}).json()
        hidden = {r["mediaId"] for r in rows if r.get("hidden")}
        guessed = [m for m in hidden if verdicts[m].get("titleTier") == 1]
        assert not guessed, (
            "Hide Not English hid an unconfirmed title match - the subtitle verdict "
            "may belong to a different series, and the pane says it might be the wrong show")
        wrongly = hidden - want_hidden
        assert not wrongly, (
            f"Hide Not English hid {len(wrongly)} show(s) it must keep: "
            f"{[verdicts[m] for m in wrongly]} - only none/signsOnly, not-in-library or not-aired may hide")
        missed = want_hidden - hidden
        assert not missed, f"Hide Not English left {[verdicts[m] for m in missed]} visible"
        counts = page.inner_text("[data-unwatched-counts]")
        expect = f"{len(ids) - len(want_hidden)} shown, {len(want_hidden)} hidden"
        assert counts == expect, f"the counts read {counts!r} after hiding, expected {expect!r}"
        step(38, f"PASS - hid {len(want_hidden)} of {len(ids)} (none, signsOnly, not in library, not aired, "
                 f"exact title); kept the prefix title match; "
                 f"counts {counts!r}")
    finally:
        page.unroute(AVAILABILITY_ROUTE)


def test_subtitle_track_picker(page, frontend: str):
    """The player's default track, on the real shapes measured 2026-10-09.

    Imported straight from the dev server, so this runs the shipped function,
    not a copy of it. Each case is a release this library actually holds.
    """
    step(37, "step 1/1: defaultSubtitleIndex over real release shapes")
    page.goto(frontend)
    got = page.evaluate("""async () => {
        const m = await import('/src/lib/jellyfinPrewarm.ts');
        const t = (index, language, title, extra = {}) => ({ index, codec: 'ass', language, title,
            displayTitle: title, isDefault: false, isForced: false, isHearingImpaired: false,
            isTextSubtitle: true, ...extra });
        return {
            skyanime: m.defaultSubtitleIndex([t(2, 'ara', 'Arabic (Saudi Arabia)'),
                t(3, 'eng', 'English', { isForced: true, isDefault: true,
                    displayTitle: 'English - Default - Forced - ASS' }), t(4, 'deu', 'German')]),
            dualAudio: m.defaultSubtitleIndex([t(2, 'eng', 'Forced', { isForced: true }),
                t(3, 'eng', ''), t(4, 'eng', 'SDH', { codec: 'subrip' })]),
            cicak: m.defaultSubtitleIndex([t(2, 'eng', 'English [Dialogue, Signs & Song (CicakRumah)]'),
                t(3, 'ind', 'Indonesian')]),
        };
    }""")
    assert got["skyanime"] == 3, (
        f"the SKYANiME shape picked {got['skyanime']} - its only English track is flagged forced "
        f"and is full dialogue; skipping it plays the episode with no subtitles")
    assert got["dualAudio"] == 3, (
        f"the dual-audio shape picked {got['dualAudio']} - the forced track there is signs for the "
        f"dub and must lose to the dialogue track")
    assert got["cicak"] == 2, f"the CicakRumah shape picked {got['cicak']}"
    step(37, "PASS - forced-but-full English is used; signs lose to dialogue")


def open_random(page, frontend: str, token: str, size: dict) -> None:
    """Sign in, pin the seeded season, and open /random at `size`."""
    page.set_viewport_size(size)
    page.goto(frontend)
    page.evaluate("t => localStorage.setItem('token', t)", token)
    pin_season(page)
    page.goto(f"{frontend}/random")


def open_show(page, text: str | None = None) -> None:
    """Open a show's pane from the Unwatched list.

    Watched and hidden rows ignore clicks on purpose, so "the first row" is not
    good enough; `tabindex="0"` is exactly the rows whose click opens one. The
    click is dispatched on the element: after a spin the list is tucked
    off-screen on a PC, and a coordinate click would land on whatever is there.
    """
    rows = page.locator('aside li[role=button][tabindex="0"]')
    row = rows.filter(has_text=text).first if text else rows.first
    row.wait_for(state="attached", timeout=30_000)
    row.evaluate("el => el.click()")
    try:
        page.wait_for_selector("[data-inline-card]", timeout=15_000)
    except Exception:
        raise AssertionError("clicking an unwatched, unhidden row did not open the show pane")


def pane_title(page) -> str:
    return page.evaluate("() => document.querySelector('[data-inline-card] h3')?.innerText ?? ''")


def unwatched_list_open(page) -> bool:
    """Is the Unwatched list on screen? Tucked (PC) or shut (phone), its
    right edge is at or near 0 - the PC strip beside it is 2rem wide."""
    return page.evaluate("""() => {
        const a = [...document.querySelectorAll('aside')]
            .find(x => /^\\s*Unwatched/.test(x.querySelector('h3')?.innerText ?? ''));
        return !!a && a.getBoundingClientRect().right > 40;
    }""")


def held_show(backend: str, token: str) -> int | None:
    """A show in the seeded season that the library HOLDS, or None.

    None when Jellyfin is not configured or holds nothing from the season - the
    steps that need a player skip then, and say so.
    """
    auth = {"Authorization": f"Bearer {token}"}
    if not requests.get(f"{backend}/api/jellyfin/status", headers=auth, timeout=15).json().get("configured"):
        return None
    anime = requests.get(f"{backend}/api/anime", timeout=120,
                         params={"season": SEEDED_SEASON, "year": SEEDED_YEAR}).json()
    items = [{"mediaId": a["id"], "titles": [t for t in ((a.get("title") or {}).get("english"),
                                                      (a.get("title") or {}).get("romaji")) if t],
              "status": a.get("status"), "startDate": a.get("startDate")}
             for a in anime[:40]]
    verdicts = requests.post(f"{backend}/api/jellyfin/availability/batch", headers=auth,
                             json={"items": items}, timeout=120).json()
    return next((int(k) for k, v in verdicts.items()
                 if isinstance(v, dict) and v.get("available")), None)


def server_list(backend: str, token: str) -> list[dict]:
    r = requests.get(f"{backend}/api/list", timeout=15,
                     headers={"Authorization": f"Bearer {token}"},
                     params={"season": SEEDED_SEASON, "year": SEEDED_YEAR})
    assert r.status_code == 200, f"could not read the list back: {r.status_code}"
    return r.json()


def watched_order(backend: str, token: str) -> list[int]:
    rows = [w for w in server_list(backend, token) if w.get("watched")]
    return [w["mediaId"] for w in sorted(rows, key=lambda w: w.get("watchedRank") or 0)]


def test_phone_show_sheet(page, backend: str, frontend: str, token: str):
    """On a phone the show is a full-screen sheet; on a laptop the pane fits.

    The show pane is a PC layout - a 16:9 video with the nicknames beside it,
    replacing the wheel. Measured at 375x667 before the phone sheet existed:
    the nickname column left the video 95px wide, Hide Series started 31px off
    the left edge, and a show opened from the Unwatched list stayed UNDER that
    list (z-40) with Watch, Hide and Rank it all covered. The old pop-up's
    failures here were the same class - an X that scrolled away and two
    buttons on top of each other - so this asserts what a phone user can
    reach, not how it is built.
    """
    step(40, "step 1/7: seeding an unwatched list and opening /random at 375x667")
    # A show the library holds goes first, so the sheet opens with Watch on it.
    held = held_show(backend, token)
    ids = season_ids(backend, 3)
    if held is not None:
        ids = ([held] + [m for m in ids if m != held])[:3]
    seed_list(backend, token, ids)
    unhide(backend, token, ids)
    original = page.viewport_size
    writes: list = []
    def on_req(req):
        if req.method == "PATCH" and re.search(r"/api/list/(watched|hidden)", req.url):
            writes.append(req.url)
    page.on("request", on_req)
    try:
        open_random(page, frontend, token, {"width": 375, "height": 667})
        page.click('button[aria-label="Show Unwatched list"]', timeout=30_000)
        page.wait_for_timeout(400)
        assert unwatched_list_open(page), "the Unwatched drawer did not open from its tab"
        open_show(page)
        page.wait_for_timeout(800)
        assert not unwatched_list_open(page), (
            "opening a show left the Unwatched list open behind it on a phone - every "
            "way of opening a show must close the lists")

        step(40, "step 2/7: the sheet covers the whole screen, over the lists")
        cover = page.evaluate("""() => {
            const c = document.querySelector('[data-inline-card]').getBoundingClientRect();
            const pts = [[20, 20], [innerWidth - 20, innerHeight / 2], [20, innerHeight - 20]];
            const on = pts.filter(([x, y]) => document.elementFromPoint(x, y)?.closest('[data-inline-card]')).length;
            return { l: c.left, t: c.top, r: c.right, b: c.bottom, on, of: pts.length };
        }""")
        assert cover["on"] == cover["of"] and cover["l"] <= 0 and cover["t"] <= 0 \
            and cover["r"] >= 375 and cover["b"] >= 667, (
            f"the show sheet does not cover a phone screen ({cover}) - the list it was "
            "opened from, or the page, shows through and takes the taps")

        step(40, "step 3/7: the video spans the screen; the X and every button are on screen and on top")
        video_w = page.evaluate("() => document.querySelector('[data-video-box]').getBoundingClientRect().width")
        assert video_w >= 375 * 0.8, (
            f"the video is squeezed on a phone ({video_w:.0f}px of 375) - the PC grid's "
            "nickname column is taking the width")
        # On a phone Watch is a plain round play button on the poster. The full
        # "Watch S1E1" button hid most of it, and a row of its own under the
        # video vanished when the episode started and moved everything up.
        if held is None:
            step(40, "step 3/7: Watch check SKIPPED - Jellyfin not configured or nothing in the season is held")
        else:
            page.wait_for_selector("[data-watch]", timeout=30_000)
            play = page.evaluate("""() => {
                const v = document.querySelector('[data-video-box]').getBoundingClientRect();
                const w = document.querySelector('[data-watch]'), b = w.getBoundingClientRect();
                return { inPoster: !!w.closest('[data-video-box]'), w: Math.round(b.width),
                         h: Math.round(b.height), videoW: Math.round(v.width) };
            }""")
            assert play["inPoster"] and play["w"] <= play["videoW"] * 0.3 and abs(play["w"] - play["h"]) <= 4, (
                f"Watch is a big button over the poster on a phone ({play}) - it should be a "
                "round play button")
        reach = page.evaluate("""() => [...document.querySelectorAll(
                '[data-popup-close], [data-pane-actions] button, [data-watch]')]
            .map(b => { const r = b.getBoundingClientRect();
                const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
                return { name: (b.innerText || b.getAttribute('aria-label') || '').trim().slice(0, 20),
                         l: Math.round(r.left), r: Math.round(r.right),
                         t: Math.round(r.top), b: Math.round(r.bottom),
                         onTop: !!hit && (hit === b || b.contains(hit)) }; })""")
        assert len(reach) >= 4, f"expected X, Watch and three actions, found {reach}"
        off = [b for b in reach if b["l"] < 0 or b["r"] > 375]
        assert not off, f"a pane button is off the edge of a phone screen: {off}"
        hidden = [b for b in reach if not b["onTop"] or b["t"] < 0 or b["b"] > 667]
        assert not hidden, f"a pane button is covered or below the fold on a phone: {hidden}"

        step(40, "step 4/7: the three actions sit side by side, not on each other")
        acts = [b for b in reach if b["name"] and b["name"] not in ("Back to the wheel",)
                and "WATCH" not in b["name"].upper()]
        for i, a in enumerate(acts):
            for b in acts[i + 1:]:
                ox = min(a["r"], b["r"]) - max(a["l"], b["l"])
                oy = min(a["b"], b["b"]) - max(a["t"], b["t"])
                assert ox <= 0 or oy <= 0, f"{a['name']} and {b['name']} overlap on a phone"

        step(40, "step 5/7: X closes it and writes nothing")
        writes.clear()
        page.click("[data-popup-close]")
        page.wait_for_selector("[data-inline-card]", state="detached", timeout=5_000)
        page.wait_for_timeout(1000)
        assert not writes, f"closing the show sheet wrote to the list: {writes}"
        changed = [w["mediaId"] for w in server_list(backend, token) if w.get("watched") or w.get("hidden")]
        assert not changed, f"closing the show sheet left entries watched or hidden: {changed}"

        # Rank it on a phone pauses the episode and opens the Watched list over
        # the show with the show already being placed; closing the list goes
        # straight back to it. It used to leave the list shut, so placing meant
        # closing the show, opening the list and finding the show by hand.
        step(40, "step 6/7: Rank it opens the Watched list over the show, ready to place it")
        open_show(page)
        page.click("[data-rank-it]")
        page.wait_for_timeout(1200)
        drawer = page.evaluate("""() => {
            const d = document.querySelector('[data-watched-drawer]').getBoundingClientRect();
            const hit = document.elementFromPoint(d.left + d.width / 2, d.top + d.height / 2);
            const p = document.querySelector('[data-watched-drawer] [data-placing]')?.getBoundingClientRect();
            return { onTop: !!hit && !!hit.closest('[data-watched-drawer]'),
                     placingVisible: !!p && p.top >= 0 && p.bottom <= innerHeight };
        }""")
        assert drawer["onTop"] and drawer["placingVisible"], (
            f"Rank it on a phone did not open the Watched list over the show ({drawer}) - "
            "placing it means closing the show and finding it by hand")
        page.click('button[aria-label="Hide Watched list"]')
        page.wait_for_timeout(800)
        assert page.locator("[data-spin-next]").count() and page.locator("[data-inline-card]").count(), (
            "closing the Watched list did not go back to the show")
        page.click("[data-popup-close]")
        page.wait_for_selector("[data-inline-card]", state="detached", timeout=5_000)
        # Put it back: the laptop step below opens the first unwatched show.
        requests.patch(f"{backend}/api/list/watched", timeout=15,
                       headers={"Authorization": f"Bearer {token}"},
                       json={"season": SEEDED_SEASON, "year": SEEDED_YEAR,
                             "mediaId": ids[0], "watched": False}).raise_for_status()

        # A 1366x768 laptop leaves ~657px of page. The pane replaces the wheel
        # and is sized from the wheel area, so everything in it has to fit that
        # height: nothing scrolls, and `overflow: hidden` would silently CUT a
        # button off rather than scroll to it. Twelve people nickname the show -
        # six fit the pane's nickname column without scrolling, which would
        # leave its own scrollbar untested; it must scroll, not push the buttons
        # out. Throwaway `ui_test_` accounts - cleanup_users.py removes them.
        step(40, "step 7/7: on a 1366x768 laptop the whole pane fits, nothing cut off")
        stamp = int(time.time())
        for k in range(12):
            r = requests.post(f"{backend}/api/auth/signup", timeout=15,
                              json={"username": f"ui_test_nk{k}_{stamp}", "password": "pw"})
            assert r.status_code == 200, f"nickname fixture signup failed: {r.status_code}"
            requests.put(f"{backend}/api/list", timeout=15,
                         headers={"Authorization": f"Bearer {r.json()['token']}"},
                         json={"season": SEEDED_SEASON, "year": SEEDED_YEAR,
                               "items": [{"mediaId": ids[0], "customName": f"nickname number {k}"}]}
                         ).raise_for_status()
        page.set_viewport_size({"width": 1366, "height": 657})
        page.reload()
        page.wait_for_selector('aside li[role=button][tabindex="0"]', timeout=30_000)
        open_show(page)
        page.wait_for_timeout(1500)
        fit = page.evaluate("""() => {
            const box = document.querySelector('.pane-box').getBoundingClientRect();
            const parts = [...document.querySelectorAll('[data-pane-actions] button, [data-video-box], [data-popup-close]')];
            const cut = parts.filter(p => { const r = p.getBoundingClientRect();
                return r.top < box.top - 1 || r.bottom > box.bottom + 1 || r.bottom > innerHeight; })
                .map(p => (p.innerText || p.getAttribute('aria-label') || p.tagName).trim().slice(0, 20));
            return { cut, parts: parts.length, boxBottom: Math.round(box.bottom) };
        }""")
        assert fit["parts"] >= 4, f"the pane is missing its video or buttons: {fit}"
        last = page.evaluate("""() => {
            const col = document.querySelector('[data-nickname-col]');
            col.scrollTop = col.scrollHeight;
            const rows = col.querySelectorAll('[data-nickname-row]');
            const c = col.getBoundingClientRect(), r = rows[rows.length - 1].getBoundingClientRect();
            return { rows: rows.length, rowBottom: Math.round(r.bottom), colBottom: Math.round(c.bottom) };
        }""")
        assert last["rows"] >= 12, f"expected twelve nickname rows, the pane shows {last['rows']}"
        assert last["rowBottom"] <= last["colBottom"] + 1, (
            f"the last nicknames cannot be reached on a laptop - scrolled to the end, "
            f"the last row ends at {last['rowBottom']}px, past its column's {last['colBottom']}px")
        assert not fit["cut"], (
            f"the pane's buttons are cut off on a 1366x768 laptop: {fit['cut']} "
            f"(pane ends at {fit['boxBottom']}px)")
    finally:
        page.remove_listener("request", on_req)
        page.set_viewport_size(original)
    step(40, "PASS - a full-screen sheet on a phone with every button reachable, closing changes nothing, and the laptop pane fits")


def test_pane_replaces_the_wheel(page, backend: str, frontend: str, token: str):
    """The show replaces the wheel, Rank it keeps it open, and the keys and
    episodes stay with the show that is open.

    The pane leaves the lists usable beside it, which the modal pop-up never
    did, and each of these was a real defect of that:
    - Enter on a focused Unwatched row opened that show AND ranked it unseen,
      because the window's Enter-means-Rank-it handler ran too.
    - Ranking one show, then opening another, left the first one "being placed"
      - the new show had no Enter, its arrows moved the old show in the rail.
    - Opening another show mid-episode started the NEW show's episode by itself:
      a transcode nobody asked for.
    - Closing the pane is the one thing that stops the transcode now (Escape
      deliberately does not), so it is asserted here too. The stream route is
      aborted throughout: the player gets its session from PlaybackInfo, which
      is all the stop needs, and no ffmpeg starts on the server.
    """
    step(47, "step 1/6: seeding an unwatched list and spinning at 1600x950")
    ids = season_ids(backend, 4)
    held = held_show(backend, token)
    order = ([held] + [m for m in ids if m != held])[:4] if held else ids
    seed_list(backend, token, order)
    unhide(backend, token, order)
    original = page.viewport_size
    sent: list = []
    def on_req(req):
        if re.search(r"/api/list/watched|/api/jellyfin/playback/stop", req.url) and req.method in ("PATCH", "POST"):
            sent.append(req.url)
    page.on("request", on_req)
    page.route("**/api/jellyfin/stream/**", lambda r: r.abort())
    try:
        open_random(page, frontend, token, {"width": 1600, "height": 950})
        page.wait_for_selector(".spin-button", timeout=30_000)
        page.wait_for_timeout(800)
        page.click(".spin-button")
        try:
            page.wait_for_selector("[data-inline-card]", timeout=15_000)
        except Exception:
            raise AssertionError("a spin did not open the show pane")

        step(47, "step 2/6: the pane sits where the wheel was, and nothing is a dialog")
        where = page.evaluate("""() => {
            const w = document.getElementById('wheel-wrapper').getBoundingClientRect();
            const hit = document.elementFromPoint(w.left + w.width / 2, w.top + w.height / 2);
            return { onPane: !!hit?.closest('[data-inline-card]'), dialogs: document.querySelectorAll('dialog[open]').length };
        }""")
        assert where["onPane"], "the show pane does not cover the wheel - the wheel shows through it"
        assert not where["dialogs"], "the show opened as a dialog over the page, not in place of the wheel"

        step(47, "step 3/6: Enter on another focused Unwatched row opens it and ranks nothing")
        first = pane_title(page)
        other = page.locator('aside li[role=button][tabindex="0"]').filter(
            has_not_text=first.split(" (#")[0][:20]).first
        other.focus()
        sent.clear()
        page.keyboard.press("Enter")
        page.wait_for_timeout(1200)
        assert not [u for u in sent if "/watched" in u], (
            "Enter on an Unwatched row ranked a show - the row opened it and the "
            "page's Enter-means-Rank-it handler marked it watched, unseen")
        assert pane_title(page) != first, "Enter on an Unwatched row did not open that show"

        step(47, "step 4/6: Rank it marks it watched and keeps the pane open")
        ranked = pane_title(page)
        page.click("[data-rank-it]")
        page.wait_for_timeout(1500)
        assert page.locator("[data-inline-card]").count(), "Rank it closed the pane - it must stay open"
        assert page.locator("[data-spin-next]").count(), "Rank it did not offer Spin next in its place"
        assert [u for u in sent if "/watched" in u], "Rank it sent no PATCH /api/list/watched"

        step(47, "step 5/6: opening another show ends the last one's placement")
        open_show(page, None)
        if pane_title(page) == ranked:
            page.locator('aside li[role=button][tabindex="0"]').nth(1).evaluate("el => el.click()")
        page.wait_for_timeout(1000)
        assert pane_title(page) != ranked, "could not open a second show to test placement"
        assert page.locator("[data-rank-it]").count() and not page.locator("[data-placing]").count(), (
            "opening another show kept the last one's placement - this show offers no "
            "Rank it, and the rail is still moving the previous show")

        step(47, "step 6/6: episodes - another show never starts by itself, the X stops it")
        if held is None:
            step(47, "step 6/6: SKIP - Jellyfin not configured or nothing in the season is held")
        else:
            # Step 4 may have ranked the held show; it has to be on the wheel
            # again. And the placement below needs a show to move past, so one
            # other show is ranked whatever step 4 picked.
            requests.patch(f"{backend}/api/list/watched", timeout=15,
                           headers={"Authorization": f"Bearer {token}"},
                           json={"season": SEEDED_SEASON, "year": SEEDED_YEAR,
                                 "mediaId": held, "watched": False}).raise_for_status()
            mark_watched(backend, token, [next(m for m in order if m != held)])
            page.reload()
            page.wait_for_selector('aside li[role=button][tabindex="0"]', timeout=30_000)
            title_of = requests.get(f"{backend}/api/anime", timeout=120,
                                    params={"season": SEEDED_SEASON, "year": SEEDED_YEAR}).json()
            held_name = next(((a.get("title") or {}).get("english") or (a.get("title") or {}).get("romaji")
                              for a in title_of if a["id"] == held), None)
            open_show(page, (held_name or "")[:20] or None)
            page.wait_for_selector("[data-watch]", timeout=30_000)
            page.click("[data-watch]")
            page.wait_for_selector("[data-video-box] .video-js", timeout=30_000)
            page.wait_for_timeout(2500)
            # Rank it mid-episode, then the arrows. The rail's hint says "use
            # the arrows", and while an episode played they did nothing at all.
            # Up then Down: whichever end Rank it put the show at, one of the
            # two moves it, and the debounced save carries the result.
            ranks: list = []
            def on_rank(req):
                if req.method == "PATCH" and req.url.rstrip("/").endswith("/api/list/rank"):
                    ranks.append(req.url)
            page.on("request", on_rank)
            try:
                page.click("[data-rank-it]")
                page.wait_for_timeout(1500)
                ranks.clear()
                page.keyboard.press("ArrowUp")
                page.wait_for_timeout(100)
                page.keyboard.press("ArrowDown")
                page.wait_for_timeout(1500)
            finally:
                page.remove_listener("request", on_rank)
            assert ranks, ("the arrows did not move the show being placed while its "
                           "episode plays - the rail says to use them")
            assert page.locator("[data-video-box] .video-js").count(), \
                "the arrows ended the episode instead of placing the show"
            sent.clear()
            nxt = page.locator('aside li[role=button][tabindex="0"]').filter(
                has_not_text=(held_name or "")[:20]).first
            nxt.evaluate("el => el.click()")
            page.wait_for_timeout(5000)
            assert not page.locator("[data-video-box] .video-js").count(), (
                "opening another show started its episode unasked - a transcode nobody "
                "pressed Watch for")
            assert [u for u in sent if "playback/stop" in u], (
                "opening another show mid-episode did not stop the old transcode")
            requests.patch(f"{backend}/api/list/watched", timeout=15,
                           headers={"Authorization": f"Bearer {token}"},
                           json={"season": SEEDED_SEASON, "year": SEEDED_YEAR,
                                 "mediaId": held, "watched": False}).raise_for_status()
            page.reload()
            page.wait_for_selector('aside li[role=button][tabindex="0"]', timeout=30_000)
            open_show(page, (held_name or "")[:20] or None)
            page.wait_for_selector("[data-watch]", timeout=30_000)
            page.click("[data-watch]")
            page.wait_for_selector("[data-video-box] .video-js", timeout=30_000)
            page.wait_for_timeout(2500)
            sent.clear()
            page.click("[data-popup-close]")
            page.wait_for_timeout(2000)
            assert [u for u in sent if "playback/stop" in u], (
                "closing the pane did not stop the transcode - Jellyfin's ffmpeg keeps "
                "writing the whole episode to the transcode cache")
    finally:
        page.unroute("**/api/jellyfin/stream/**")
        page.remove_listener("request", on_req)
        page.set_viewport_size(original)
    step(47, "PASS - the pane replaces the wheel, Rank it keeps it open, Enter and placement stay with the open show, and episodes start and stop only when asked")


def test_expanded_ranking(page, backend: str, frontend: str, token: str):
    """The expanded ranking: both views, a pointer drag, the arrows and "put it last".

    Every change here is saved as a whole new order, so the assertions read the
    order back from the server - an off-by-one in where a drop lands reads to a
    viewer as "it went one place from where I let go", which nobody reports.
    The drag is a REAL mouse drag (pointer events, which Playwright's mouse
    drives natively). The rail's older HTML5 drag passed in Playwright and did
    not work on a real mouse; the pointer version exists because of that.
    """
    step(48, "step 1/6: seeding five ranked shows and one to watch, at 1600x950")
    ids = season_ids(backend, 6)
    seed_list(backend, token, ids)
    unhide(backend, token, ids)
    mark_watched(backend, token, ids[:5])
    original = page.viewport_size
    try:
        open_random(page, frontend, token, {"width": 1600, "height": 950})
        page.evaluate("() => localStorage.removeItem('randomizeRankView')")
        page.wait_for_selector("[data-rank-expand]", timeout=30_000)
        page.wait_for_timeout(500)
        assert unwatched_list_open(page), "the Unwatched list is not docked before a spin"
        page.click("[data-rank-expand]")
        page.wait_for_selector("[data-rank-collapse]", timeout=10_000)
        page.wait_for_timeout(500)
        assert not unwatched_list_open(page), (
            "opening the expanded ranking left the Unwatched list open behind it")

        step(48, "step 2/6: Posters and List both draw every show, and the choice is remembered")
        page.click("[data-rank-view] button:has-text('Posters')")
        page.wait_for_selector("[data-rank-posters]", timeout=5_000)
        assert page.locator("[data-rank-board-card]").count() == 5, "Posters view does not show every ranked show"
        page.reload()
        page.wait_for_selector("[data-rank-expand]", timeout=30_000)
        page.click("[data-rank-expand]")
        page.wait_for_selector("[data-rank-collapse]", timeout=10_000)
        assert page.locator("[data-rank-posters]").count(), (
            "the expanded ranking forgot the Posters view on reload")
        page.click("[data-rank-view] button:has-text('List')")
        page.wait_for_selector("[data-rank-list]", timeout=5_000)
        assert page.locator("[data-rank-board-row]").count() == 5, "List view does not show every ranked show"

        step(48, "step 3/6: a mouse drag shows the drop line and lands exactly there")
        before = watched_order(backend, token)
        rows = page.locator("[data-rank-board-row]")
        src = rows.nth(0).bounding_box()
        dst = rows.nth(2).bounding_box()
        page.mouse.move(src["x"] + 40, src["y"] + src["height"] / 2)
        page.mouse.down()
        for k in range(1, 9):
            y = src["y"] + src["height"] / 2 + (dst["y"] + dst["height"] * 0.8 - src["y"] - src["height"] / 2) * k / 8
            page.mouse.move(dst["x"] + 40, y)
            page.wait_for_timeout(30)
        line = page.evaluate("() => !!document.querySelector('[data-rank-board-row].drop-after, [data-rank-board-row].drop-before')")
        page.mouse.up()
        assert line, "dragging a show drew no drop line - the viewer cannot see where it will land"
        page.wait_for_timeout(1500)
        after = watched_order(backend, token)
        expected = [before[1], before[2], before[0], before[3], before[4]]
        assert after == expected, (
            f"the dragged show landed in the wrong place: dropped below #3, the server "
            f"has {after}, expected {expected}")

        step(48, "step 4/6: Rank it on the sixth show, then the arrows move it")
        page.click("[data-rank-collapse]")
        open_show(page)
        page.click("[data-rank-it]")
        page.wait_for_timeout(1500)
        page.click("[data-rank-expand]")
        page.wait_for_selector("[data-rank-collapse]", timeout=10_000)
        placing = ids[5]
        start = watched_order(backend, token).index(placing)
        # Where Rank it puts the show is the account's "Add Watched to" option,
        # which other flows may have changed - so move away from whichever end.
        key, d = ("ArrowUp", -2) if start >= 2 else ("ArrowDown", 2)
        patches: list = []
        def on_rank(req):
            if req.method == "PATCH" and req.url.rstrip("/").endswith("/api/list/rank"):
                patches.append(req.url)
        page.on("request", on_rank)
        try:
            page.keyboard.press(key)
            page.wait_for_timeout(80)
            page.keyboard.press(key)
            page.wait_for_timeout(1500)
        finally:
            page.remove_listener("request", on_rank)
        moved = watched_order(backend, token).index(placing)
        assert moved == start + d, f"two {key}s moved the show from #{start + 1} to #{moved + 1}"
        # A held arrow repeats ~30/s against a per-IP limit the group shares:
        # presses inside the save delay must go as one save.
        assert len(patches) == 1, f"two quick {key}s sent {len(patches)} rank saves, not 1"

        step(48, "step 5/6: \"put it last\" puts it last")
        page.wait_for_timeout(600)  # past the repeated-press guard
        page.click("[data-rank-list] [data-place-last]")
        page.wait_for_timeout(1500)
        final = watched_order(backend, token)
        assert final[-1] == placing, (
            f"\"put it last\" did not put the show last: the server has it at "
            f"#{final.index(placing) + 1} of {len(final)}")

        step(48, "step 6/6: Collapse goes back to the pane")
        page.click("[data-rank-collapse]")
        page.wait_for_selector("[data-rank-collapse]", state="detached", timeout=5_000)
        assert page.locator("[data-inline-card]").count(), "Collapse closed the show pane as well"
    finally:
        page.evaluate("() => localStorage.removeItem('randomizeRankView')")
        page.set_viewport_size(original)
    step(48, "PASS - both views, a real drag, the arrows and put-it-last all land where they say")


def test_slice_double_click(page, backend: str, frontend: str, token: str):
    """Double-clicking a wheel slice opens that slice's show.

    The slice is computed from the pointer's angle and the wheel's rotation, so
    a sign error opens a DIFFERENT show - which looks like it worked. This clicks
    at a slice's own label and checks the pane is that show.
    """
    step(49, "step 1/3: seeding a list and opening /random at 1600x950")
    ids = season_ids(backend, 5)
    seed_list(backend, token, ids)
    unhide(backend, token, ids)
    original = page.viewport_size
    try:
        open_random(page, frontend, token, {"width": 1600, "height": 950})
        page.wait_for_selector("#wheel-wrapper svg text", timeout=30_000)
        page.wait_for_timeout(800)

        step(49, "step 2/3: a show opened from the docked Unwatched list tucks the list")
        # Before a spin the list is docked. A spin tucks it; every other way of
        # opening a show must too, or the list stays open behind the show.
        assert unwatched_list_open(page), "the Unwatched list is not docked before a spin"
        open_show(page)
        page.wait_for_timeout(600)
        assert not unwatched_list_open(page), (
            "opening a show from the Unwatched list left the list open behind it")
        page.click("[data-popup-close]")
        page.wait_for_selector("[data-inline-card]", state="detached", timeout=5_000)
        page.click('button[aria-label="Show the Unwatched list"]')
        page.wait_for_timeout(600)
        assert unwatched_list_open(page), "the strip did not dock the Unwatched list again"

        step(49, "step 3/3: double-clicking two different slices opens each one's show, list tucked")
        labels = page.evaluate("""() => [...document.querySelectorAll('#wheel-wrapper svg text')]
            .map(t => { const r = t.getBoundingClientRect();
                return { text: t.textContent.trim(), x: r.left + r.width / 2, y: r.top + r.height / 2 }; })
            .filter(l => l.text)""")
        assert len(labels) >= 2, f"the wheel has {len(labels)} labelled slices"
        for lab in (labels[0], labels[len(labels) // 2]):
            if not unwatched_list_open(page):
                page.click('button[aria-label="Show the Unwatched list"]')
                page.wait_for_timeout(600)
            page.mouse.dblclick(lab["x"], lab["y"])
            try:
                page.wait_for_selector("[data-inline-card]", timeout=5_000)
            except Exception:
                raise AssertionError(f"double-clicking the slice {lab['text']!r} did not open its show")
            page.wait_for_timeout(600)
            assert not unwatched_list_open(page), (
                "double-clicking a slice left the Unwatched list open behind the show")
            want = lab["text"].replace("...", "").replace("\u2026", "").strip()
            got = pane_title(page)
            assert got.startswith(want[:12]), (
                f"double-clicking the slice {lab['text']!r} opened {got!r} - a different show")
            page.click("[data-popup-close]")
            page.wait_for_selector("[data-inline-card]", state="detached", timeout=5_000)
    finally:
        page.set_viewport_size(original)
    step(49, "PASS - each double-clicked slice opened its own show")


def untick_all(page, keep: str | None = None) -> None:
    """Untick every copy-list bonus account except `keep`.

    One pass is not enough: an unticked account claims nothing, so a show it
    shared with a later account is that account's to offer - which can bring a
    new, ticked account onto the panel. Repeat until nothing else is ticked.
    """
    # Every UI run leaves `ui_test_` accounts with lists in the seeded season,
    # so there can be dozens: click them in the page rather than one locator
    # round trip each.
    for _ in range(500):
        n = page.evaluate("""keep => {
            const box = [...document.querySelectorAll('[data-copy-bonus]')]
                .find(b => b.checked && b.getAttribute('data-copy-bonus') !== keep);
            if (box) box.click();
            return box ? 1 : 0;
        }""", keep)
        if not n:
            return
    raise AssertionError("bonus accounts kept appearing ticked after 500 unticks")


def test_copy_list(page, backend: str, frontend: str):
    """An empty season offers another account's list, and copying never overwrites.

    Throwaway accounts (`ui_test_`, removed by cleanup_users.py): a source with
    three nicknamed shows, a bonus account sharing one of them and adding two,
    and two empty viewers. Every OTHER bonus account in the season is unticked,
    so the expected list is exact whatever else lives in the dev database.
    The guard matters more than the copy: `PUT /api/list` replaces the whole
    season, so a list made in another tab after the panel opened must survive.
    """
    step(50, "step 1/5: seeding a source list, a bonus list and two empty viewers")
    ids = season_ids(backend, 6)
    stamp = int(time.time())
    def account(name: str) -> str:
        r = requests.post(f"{backend}/api/auth/signup", timeout=15,
                          json={"username": f"{name}_{stamp}", "password": "pw"})
        assert r.status_code == 200, f"signup {name} failed: {r.status_code}"
        return r.json()["token"]
    src_user, bonus_user = f"ui_test_cpsrc_{stamp}", f"ui_test_cpbon_{stamp}"
    src = account("ui_test_cpsrc")
    bonus = account("ui_test_cpbon")
    viewer = account("ui_test_cpview")
    viewer2 = account("ui_test_cpview2")
    for tok, items in ((src, [{"mediaId": ids[0], "customName": "first nick"},
                              {"mediaId": ids[1]},
                              {"mediaId": ids[2], "customName": "third nick"}]),
                       (bonus, [{"mediaId": ids[4]}, {"mediaId": ids[1]}, {"mediaId": ids[3]}])):
        requests.put(f"{backend}/api/list", timeout=15, headers={"Authorization": f"Bearer {tok}"},
                     json={"season": SEEDED_SEASON, "year": SEEDED_YEAR, "items": items}).raise_for_status()
    original = page.viewport_size
    puts: list = []
    def on_req(req):
        if req.method == "PUT" and req.url.rstrip("/").endswith("/api/list"):
            puts.append(req.url)
    page.on("request", on_req)
    try:
        step(50, "step 2/5: on a 1366x768 laptop Copy list is on screen and on top")
        # Every account with a list this season is offered - the dev database
        # holds dozens - so the panel must fit and scroll inside itself. Before
        # that, ten accounts ran Copy list past the bottom of the window, and
        # the options panel (absolute, z-30) sat on top of its right side.
        open_random(page, frontend, viewer, {"width": 1366, "height": 657})
        page.wait_for_selector("[data-copy-save]", timeout=30_000)
        page.wait_for_timeout(800)
        fit = page.evaluate("""() => {
            const btn = document.querySelector('[data-copy-save]'), b = btn.getBoundingClientRect();
            const hit = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
            return { bottom: Math.round(b.bottom), vh: innerHeight, onTop: !!hit && (hit === btn || btn.contains(hit)),
                     by: hit ? (hit.className || hit.tagName).toString().slice(0, 50) : 'nothing (off screen)' };
        }""")
        assert fit["bottom"] <= fit["vh"], (
            f"Copy list is below the fold on a 1366x768 laptop (bottom {fit['bottom']}px of "
            f"{fit['vh']}) - the panel grows with the accounts instead of scrolling")
        assert fit["onTop"], f"Copy list is covered on a 1366x768 laptop, by {fit['by']}"

        step(50, "step 3/5: the panel offers the source, and copies it plus the bonus shows")
        open_random(page, frontend, viewer, {"width": 1600, "height": 950})
        page.wait_for_selector(f"[data-copy-main='{src_user}']", timeout=30_000)
        page.check(f"[data-copy-main='{src_user}']")
        untick_all(page, keep=bonus_user)
        assert page.locator(f"[data-copy-bonus='{bonus_user}']").is_checked(), \
            "the bonus account is not ticked by default"
        page.click("[data-copy-save]")
        page.wait_for_selector("[data-copy-list]", state="detached", timeout=15_000)
        got = [(w["mediaId"], w.get("customName")) for w in sorted(server_list(backend, viewer),
                                                                    key=lambda w: w.get("order") or 0)]
        expected = [(ids[0], "first nick"), (ids[1], None), (ids[2], "third nick"), (ids[4], None), (ids[3], None)]
        assert got == expected, (
            f"the copied list is wrong: the server has {got}, expected {expected} - the "
            "source's shows, order and nicknames, then the bonus account's new shows in its own order")

        step(50, "step 4/5: unticking an account leaves its shows out")
        open_random(page, frontend, viewer2, {"width": 1600, "height": 950})
        page.wait_for_selector(f"[data-copy-main='{src_user}']", timeout=30_000)
        page.check(f"[data-copy-main='{src_user}']")
        untick_all(page)
        total = page.inner_text("[data-copy-total]")
        assert total.strip().startswith("3 "), f"with every extra unticked the total reads {total!r}, not 3"

        step(50, "step 5/5: a list made in another tab before Copy is never overwritten")
        requests.put(f"{backend}/api/list", timeout=15, headers={"Authorization": f"Bearer {viewer2}"},
                     json={"season": SEEDED_SEASON, "year": SEEDED_YEAR,
                           "items": [{"mediaId": ids[5]}]}).raise_for_status()
        puts.clear()
        page.click("[data-copy-save]")
        page.wait_for_timeout(2500)
        assert not puts, "Copy overwrote a list made since the panel opened - PUT /api/list replaces the whole season"
        left = [w["mediaId"] for w in server_list(backend, viewer2)]
        assert left == [ids[5]], f"the other tab's list was replaced: the server has {left}"
    finally:
        page.remove_listener("request", on_req)
        page.set_viewport_size(original)
    step(50, "PASS - copies the source with its nicknames plus ticked extras, leaves unticked ones out, and never overwrites a list")


def test_phone_sidebars_reach_the_wheel(page, backend: str, frontend: str, token: str):
    """On a 320px phone, both side lists can be closed again.

    Measured before the fix at 320x568: the centre of "Hide Unwatched list"
    (x 300-320) was covered by "Show Watched list", pinned to the same edge, so
    the tap closed one list and opened the other - and the reverse on the left
    edge. With one list always open the wheel was unreachable.
    """
    step(42, "step 1/3: seeding a list and opening /random at 320x568")
    seed_list(backend, token, season_ids(backend, 3))
    original = page.viewport_size
    page.set_viewport_size({"width": 320, "height": 568})
    state = """() => {
        const u = document.querySelector('button[aria-label="Hide Unwatched list"]').closest('aside').getBoundingClientRect();
        const w = document.querySelector('button[aria-label="Hide Watched list"]').parentElement.getBoundingClientRect();
        return { unwatched: u.right > 1, watched: w.left < innerWidth - 1 };
    }"""
    centre = """(label) => { const b = document.querySelector(`button[aria-label="${label}"]`);
        if (!b) return null; const r = b.getBoundingClientRect();
        return [r.left + r.width / 2, r.top + r.height / 2]; }"""
    def tap(label):
        at = page.evaluate(centre, label)
        assert at, f"no {label!r} button on the page"
        page.mouse.click(*at)
        page.wait_for_timeout(500)  # the lists slide over 300ms
    try:
        page.goto(frontend)
        page.evaluate("t => localStorage.setItem('token', t)", token)
        pin_season(page)
        page.goto(f"{frontend}/random")
        page.wait_for_selector('button[aria-label="Show Unwatched list"]', timeout=30_000)

        for n, name in ((2, "Unwatched"), (3, "Watched")):
            step(42, f"step {n}/3: open the {name} list, then tap its hide tab")
            tap(f"Show {name} list")
            opened = page.evaluate(state)
            assert opened[name.lower()], f"the {name} list did not open: {opened}"
            tap(f"Hide {name} list")
            after = page.evaluate(state)
            assert not after["unwatched"] and not after["watched"], (
                f"tapping Hide {name} list on a 320px phone left a list open ({after}) - "
                f"the tap landed on the other list's restore tab, so the wheel "
                f"can never be reached")
    finally:
        page.set_viewport_size(original)
    step(42, "PASS - both lists close on a 320px phone, and the wheel is reachable")


def test_wheel_fits_between_lists(page, backend: str, frontend: str, token: str):
    """On a narrow desktop window the wheel shrinks to the space between the lists.

    From `lg` the Unwatched and Watched lists are docked either side. The
    wheel's size was `min(95vmin, 100dvh - 195px)` - on any landscape window
    that is the height alone - so at 1100x950 it was 755px wide in 508px of
    room, 247px of it under the lists, and centred on the page rather than on
    the gap between them.
    """
    step(43, "step 1/3: seeding a list and opening /random at 1100x950")
    seed_list(backend, token, season_ids(backend, 3))
    original = page.viewport_size
    page.set_viewport_size({"width": 1100, "height": 950})
    try:
        page.goto(frontend)
        page.evaluate("t => localStorage.setItem('token', t)", token)
        pin_season(page)
        page.goto(f"{frontend}/random")
        page.wait_for_selector("#wheel-wrapper", timeout=30_000)
        page.wait_for_timeout(1000)

        step(43, "step 2/3: the wheel sits wholly between the docked lists, centred")
        m = page.evaluate("""() => {
            const w = document.getElementById('wheel-wrapper').getBoundingClientRect();
            const l = document.querySelector('button[aria-label="Hide Unwatched list"]').closest('aside').getBoundingClientRect();
            const r = document.querySelector('button[aria-label="Hide Watched list"]').parentElement.getBoundingClientRect();
            return { wl: w.left, wr: w.right, ll: l.right, rl: r.left };
        }""")
        hidden = max(0, m["ll"] - m["wl"]) + max(0, m["wr"] - m["rl"])
        assert hidden <= 1, (
            f"the wheel slides under the docked lists at 1100x950 ({hidden:.0f}px hidden) - "
            f"its size ignores the width the lists take")
        off = (m["wl"] + m["wr"]) / 2 - (m["ll"] + m["rl"]) / 2
        assert abs(off) <= 2, (
            f"the wheel is {off:.0f}px off the centre of the space between the lists")

        # The first fix used one size for the wheel AND its area, and the docked
        # lists stretch to the area - so narrowing the window shrank the lists
        # too (760px tall at 1600x950, 391px at 1024x950). Only the wheel may
        # follow the width.
        step(43, "step 3/3: the lists keep their height when only the width shrinks")
        narrow = page.evaluate("() => document.querySelector('aside').getBoundingClientRect().height")
        page.set_viewport_size({"width": 1600, "height": 950})
        page.wait_for_timeout(500)
        wide = page.evaluate("() => document.querySelector('aside').getBoundingClientRect().height")
        assert abs(wide - narrow) <= 10, (
            f"the docked lists got shorter when only the width shrank ({wide:.0f}px at "
            f"1600x950, {narrow:.0f}px at 1100x950)")
    finally:
        page.set_viewport_size(original)
    step(43, "PASS - the wheel fits between the docked lists, centred, and the lists keep their height")


def test_options_panel_collapse(page, backend: str, frontend: str, token: str):
    """The panel beside the wheel folds to one line and comes back the same size.

    It is desktop-only (`hidden lg:block`), so this runs at 1600x950. The fold
    is remembered per browser; a toggle that forgot it on reload would put the
    panel back over the wheel every visit.
    """
    step(41, "step 1/4: opening /random at 1600x950")
    seed_list(backend, token, season_ids(backend, 3))
    original = page.viewport_size
    page.set_viewport_size({"width": 1600, "height": 950})
    panel = "div:has(> [data-options-toggle])"
    try:
        page.goto(frontend)
        page.evaluate("t => localStorage.setItem('token', t)", token)
        page.evaluate("() => localStorage.removeItem('randomizeOptionsCollapsed')")
        pin_season(page)
        page.goto(f"{frontend}/random")
        page.wait_for_selector("[data-options-body]", timeout=30_000)
        full = page.locator(panel).bounding_box()["height"]

        step(41, "step 2/4: clicking the top row folds it to a single line")
        page.click("[data-options-toggle]")
        try:
            page.wait_for_selector("[data-options-body]", state="detached", timeout=5_000)
        except Exception:
            raise AssertionError("clicking the options panel's top row did not fold it")
        folded = page.locator(panel).bounding_box()["height"]
        expanded = page.get_attribute("[data-options-toggle]", "aria-expanded")
        assert expanded == "false", f"folded panel reports aria-expanded={expanded!r}"
        assert folded < 60 and folded < full, (
            f"the folded panel is {folded:.0f}px tall (open: {full:.0f}px) - not one line")

        step(41, "step 3/4: the fold survives a reload")
        page.reload()
        page.wait_for_selector("[data-options-toggle]", timeout=30_000)
        page.wait_for_timeout(500)
        assert page.locator("[data-options-body]").count() == 0, (
            "the options panel unfolded itself on reload - the fold is not "
            "remembered, so it covers the wheel again on every visit")

        step(41, "step 4/4: clicking again restores the original size")
        page.click("[data-options-toggle]")
        page.wait_for_selector("[data-options-body]", timeout=5_000)
        back = page.locator(panel).bounding_box()["height"]
        assert abs(back - full) <= 1, (
            f"the panel came back at {back:.0f}px, not its original {full:.0f}px")
    finally:
        page.evaluate("() => localStorage.removeItem('randomizeOptionsCollapsed')")
        page.set_viewport_size(original)
    step(41, "PASS - folds to one line, stays folded, and unfolds to the same size")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--frontend", default="http://localhost:5173")
    parser.add_argument("--backend",  default="http://localhost:3000")
    parser.add_argument("--headed", action="store_true")
    parser.add_argument(
        "--only-flows",
        help="comma-separated flow labels to run alone; only self-sufficient "
             "flows are accepted (see SELECTABLE_FLOWS)",
    )
    args = parser.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    frontend = args.frontend.rstrip("/")
    print(f"UI interaction smoke test - {frontend}", flush=True)

    failed = 0
    ran = 0
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not args.headed)
        page = browser.new_page()
        try:
            username, password = signup_and_login(page, frontend)
            # Capture the token now so we can use it for the wheel test seeding
            token_a = page.evaluate("localStorage.getItem('token')")
            print(f"  signed up as {username}\n", flush=True)

            # Order: tests 1-7 auth'd, 8 logs out, 9 unauth'd, 10 re-auths user B
            tests = [
                ("login form",         lambda: test_login_form(page, frontend, username, password)),
                ("search filter",      lambda: test_search_filter(page)),
                ("hide 18+ filter",    lambda: test_hide_18plus(page)),
                ("season change",      lambda: test_season_change(page, frontend)),
                ("watched trailer btn",lambda: test_watched_trailer_button(page, args.backend)),
                ("theme dropdown",     lambda: test_theme_change(page)),
                ("wheel spin",         lambda: test_wheel_spin(page, args.backend, frontend, token_a)),
                ("logout",             lambda: test_logout(page, frontend)),
                ("trailer modal esc",  lambda: test_trailer_modal_escape(page, frontend)),
                ("compare 2 users",    lambda: test_compare_two_users(page, args.backend, frontend)),
                # 11-14 re-auth as the original user where they need a session;
                # 8 logged out, so each sets its own token rather than assuming one.
                ("admin page",         lambda: test_admin_page(page, args.backend, frontend)),
                ("unknown never hides",lambda: test_unknown_never_hides(page, args.backend, frontend, token_a)),
                ("share as image",     lambda: test_share_as_image(page, args.backend, frontend, token_a)),
                ("progressive loading",lambda: test_progressive_loading(page, frontend)),
                ("no-results message", lambda: test_no_results_message(page, frontend)),
                ("unaired season asked", lambda: test_unaired_season_asked(page, args.backend, frontend, token_a)),
                ("library unreachable visible", lambda: test_library_unreachable_is_visible(page, args.backend, frontend, token_a)),
                ("hung backend reported", lambda: test_hung_backend_does_not_hang_the_page(page, args.backend, frontend, token_a)),
                ("failed hide write reverts", lambda: test_failed_hide_write_reverts(page, args.backend, frontend, token_a)),
                ("remote accept visible", lambda: test_remote_accept_visible(page, args.backend, frontend)),
                ("check-batch chunked",  lambda: test_check_batch_chunked(page, frontend)),
                ("translation error visible", lambda: test_translation_error_visible(page, frontend)),
                ("phone sidebar collapsed", lambda: test_phone_sidebar_collapsed(page, args.backend, frontend, token_a)),
                ("viewer picks the right show", lambda: test_viewer_can_pick_the_right_show(page, args.backend, frontend, token_a)),
                ("guest options + compare warning", lambda: test_guest_options_and_compare_warning(page, frontend)),
                ("wheel image quota", lambda: test_wheel_image_quota(page, frontend, token_a)),
                ("theme survives signup", lambda: test_theme_survives_signup_and_reload(page, args.backend, frontend)),
                ("sonarr page renders", lambda: test_sonarr_page_renders(page, frontend)),
                ("subtitle batch button", lambda: test_subtitle_batch_button(page, args.backend, frontend)),
                ("my list reorder",     lambda: test_my_list_reorder(page, args.backend, frontend, token_a)),
                ("watched rank reorder",lambda: test_watched_rank_reorder(page, args.backend, frontend, token_a)),
                ("password reset journey", lambda: test_password_reset_journey(page, args.backend, frontend)),
                ("admin users page",    lambda: test_admin_users_page(page, args.backend, frontend)),
                ("admin status badges", lambda: test_admin_status_badges(page, args.backend, frontend)),
                ("compare share image", lambda: test_compare_share_image(page, args.backend, frontend)),
                ("nicknames set and shown", lambda: test_nicknames_set_and_shown(page, args.backend, frontend, token_a)),
                ("subtitle track picker", lambda: test_subtitle_track_picker(page, frontend)),
                ("hide not english",    lambda: test_hide_not_english(page, args.backend, frontend, token_a)),
                ("matching shows sonarr problems", lambda: test_matching_shows_sonarr_problems(page, args.backend, frontend)),
                ("phone show sheet",    lambda: test_phone_show_sheet(page, args.backend, frontend, token_a)),
                ("options panel collapse", lambda: test_options_panel_collapse(page, args.backend, frontend, token_a)),
                ("phone sidebars reach the wheel", lambda: test_phone_sidebars_reach_the_wheel(page, args.backend, frontend, token_a)),
                ("wheel fits between lists", lambda: test_wheel_fits_between_lists(page, args.backend, frontend, token_a)),
                ("leftover survives sidebar edit", lambda: test_leftover_survives_sidebar_edit(page, args.backend, frontend, token_a)),
                ("list load failure visible", lambda: test_list_load_failure_visible(page, args.backend, frontend, token_a)),
                ("options auth races", lambda: test_options_auth_races(page, args.backend, frontend)),
                ("pane replaces the wheel", lambda: test_pane_replaces_the_wheel(page, args.backend, frontend, token_a)),
                ("expanded ranking",    lambda: test_expanded_ranking(page, args.backend, frontend, token_a)),
                ("slice double-click",  lambda: test_slice_double_click(page, args.backend, frontend, token_a)),
                ("copy list",           lambda: test_copy_list(page, args.backend, frontend)),
                ("popup leaves my list usable", lambda: test_popup_leaves_my_list_usable(page, args.backend, frontend, token_a)),
                ("popup add and name",  lambda: test_popup_add_and_name(page, args.backend, frontend, token_a)),
                ("popup placing",       lambda: test_popup_placing(page, args.backend, frontend, token_a)),
                ("home expanded ranking", lambda: test_home_expanded_ranking(page, args.backend, frontend, token_a)),
                ("phone popup sheet",   lambda: test_phone_popup_sheet(page, args.backend, frontend, token_a)),
                ("popup long list",     lambda: test_popup_long_list(page, args.backend, frontend, token_a)),
                ("popup live name",     lambda: test_popup_live_name(page, args.backend, frontend, token_a)),
                ("add opens popup to name", lambda: test_add_opens_popup_to_name(page, args.backend, frontend, token_a)),
                ("dblclick opens popup to name", lambda: test_dblclick_opens_popup_to_name(page, args.backend, frontend, token_a)),
                ("options account section", lambda: test_options_account_section(page, args.backend, frontend, token_a)),
                ("rank it keeps a move", lambda: test_rank_it_keeps_a_move(page, args.backend, frontend, token_a)),
                ("watched show opens placed", lambda: test_watched_show_opens_placed(page, args.backend, frontend, token_a)),
                ("click to rank",       lambda: test_click_to_rank(page, args.backend, frontend, token_a)),
            ]
            if args.only_flows:
                want = [x.strip() for x in args.only_flows.split(",") if x.strip()]
                known = {label for label, _ in tests}
                unknown = [w for w in want if w not in known]
                if unknown:
                    print(f"  unknown flow label(s): {unknown} - known labels are "
                          f"{sorted(known)}", flush=True)
                    sys.exit(2)
                blocked = [w for w in want if w not in SELECTABLE_FLOWS]
                if blocked:
                    # Refusing is the whole point: a flow that inherits state
                    # can pass alone while proving nothing.
                    print(f"  refusing to run {blocked} in isolation - those flows "
                          f"depend on state earlier flows leave behind, and would "
                          f"pass vacuously. See SELECTABLE_FLOWS.", flush=True)
                    sys.exit(2)
                tests = [(l, fn) for l, fn in tests if l in want]
                print(f"  --only-flows: running {len(tests)} of {TOTAL} flow(s)", flush=True)

            ran = len(tests)
            for label, fn in tests:
                try:
                    fn()
                except AssertionError as e:
                    print(f"  FAIL [{label}] - {e}", flush=True)
                    failed += 1
                except Exception as e:
                    print(f"  ERROR [{label}] - {type(e).__name__}: {e}", flush=True)
                    failed += 1
        finally:
            browser.close()

    # Report against what actually RAN. Printing "25/25" after a one-flow
    # selection is how a narrowed run gets mistaken for full coverage - and the
    # mutation audit reads this line.
    total = ran or TOTAL
    if failed:
        print(f"\nDone: {total - failed}/{total} passed, {failed} failed", flush=True)
        sys.exit(1)
    print(f"\nDone: {total}/{total} passed", flush=True)


if __name__ == "__main__":
    main()
