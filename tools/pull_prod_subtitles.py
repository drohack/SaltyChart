"""Copy production's trailer subtitle cache into the local dev database.

Opening a trailer on a dev backend whose SubtitleCache lacks it starts a real
YouTube download (and a background caption check), which spends the repo's
YouTube budget (tools/yt_guard.py) on work production has already done. This
pulls production's answers instead.

It makes NO request that can reach YouTube, by construction:
  * which videos to copy comes from production's admin report
    (`GET /api/translate/report`), which is a database read;
  * a translation is fetched through `/api/translate/stream` ONLY for a row the
    report says already holds segments - a cache hit on production is served
    straight from its database. The first event must be `{"cached": true}`;
    anything else aborts the whole run at once rather than let production start
    a download for us.
  * caption verdicts (YouTube English CC yes/no, burned-in, our-subs-off) are
    copied from the report rows themselves - no request per video.

Local rows are never downgraded: a local translation from a higher-ranked model
(MODEL_RANK, the one definition in backend/scripts/translate_stream.py) keeps
its segments.

Auth: an admin JWT for production in a file (default ~/.saltychart-prod.tok,
outside the repo on purpose - this repo is public). Tokens last 7 days.

Usage:
  py -3.13 -u tools/pull_prod_subtitles.py --dry-run
  py -3.13 -u tools/pull_prod_subtitles.py --season FALL:2026 --season SUMMER:2026
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend" / "scripts"))
from translate_stream import MODEL_RANK  # noqa: E402  (stdlib-only module)

DEFAULT_SERVER = "http://192.168.1.2:8085"
DEFAULT_DB = ROOT / "backend" / "prisma" / "prisma" / "data.db"
DEFAULT_TOKEN_FILE = Path.home() / ".saltychart-prod.tok"
# Production's generalLimiter allows 120 requests/min per IP, and this PC may be
# the same IP the group browses from. ~100/min leaves them headroom; a 0.2 s
# pace ran into the limit 114 videos in.
PACE_S = 0.6
RATE_WAIT_S = 65


# Show titles are data in any script; a redirected stdout on Windows is cp1252
# and the first one outside it would kill the run mid-copy.
for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8", errors="replace")


def log(msg: str) -> None:
    print(msg, flush=True)


def get_json(url: str, token: str) -> dict:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=60) as res:
        return json.loads(res.read().decode("utf-8"))


class NotCached(Exception):
    """Production answered something other than a cache hit."""


def fetch_cached_segments(server: str, video_id: str) -> list[dict]:
    url = f"{server}/api/translate/stream?videoId={urllib.parse.quote(video_id)}"
    segments: list[dict] = []
    saw_cached = False
    with urllib.request.urlopen(url, timeout=30) as res:
        for raw in res:
            line = raw.decode("utf-8").strip()
            if not line.startswith("data:"):
                continue
            data = json.loads(line[5:].strip())
            if not saw_cached:
                if data.get("cached") is not True:
                    # Closing here is all we can do; it is why a row is only
                    # asked for when the report already showed its segments.
                    raise NotCached(f"first event was {data!r}, not a cache hit")
                saw_cached = True
                continue
            if data.get("done"):
                return segments
            if "error" in data:
                raise NotCached(f"server error: {data['error']}")
            segments.append(data)
    raise NotCached("stream ended without a done event")


def rank(model: str | None) -> int:
    return MODEL_RANK.get(model or "", -1)


def b(v) -> int | None:
    return None if v is None else (1 if v else 0)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--server", default=DEFAULT_SERVER, help="production URL (default %(default)s)")
    ap.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN_FILE,
                    help="file holding a production admin JWT (default %(default)s)")
    ap.add_argument("--db", type=Path, default=DEFAULT_DB, help="local SQLite file (default %(default)s)")
    ap.add_argument("--season", action="append", default=[],
                    help="SEASON:YEAR to copy, repeatable; default is the report's own (current + next)")
    ap.add_argument("--dry-run", action="store_true", help="report what would be copied, write nothing")
    args = ap.parse_args()
    server = args.server.rstrip("/")

    if not args.token_file.exists():
        log(f"FAIL: no token file at {args.token_file} - put a production admin JWT in it")
        return 2
    token = args.token_file.read_text(encoding="utf-8").strip()

    queries = [""]
    if args.season:
        queries = []
        for s in args.season:
            season, _, year = s.partition(":")
            queries.append(f"?season={season.upper()}&year={int(year)}")

    rows: dict[str, dict] = {}
    for qi, q in enumerate(queries, 1):
        label = q or "(current + next)"
        log(f"[report {qi}/{len(queries)}] step 1/1: reading {label}")
        try:
            rep = get_json(f"{server}/api/translate/report{q}", token)
        except urllib.error.HTTPError as e:
            log(f"FAIL: report {label} answered HTTP {e.code} - is the token an admin's, and current?")
            return 2
        for r in rep.get("rows", []):
            rows[r["videoId"]] = r
        log(f"[report {qi}/{len(queries)}] {len(rep.get('rows', []))} trailers")

    todo = [r for r in rows.values() if r.get("state") != "never"]
    log(f"Plan: {len(rows)} trailers seen, {len(todo)} with something production knows "
        f"({sum(1 for r in todo if (r.get('segmentCount') or 0) > 0)} translations)")

    db = sqlite3.connect(args.db)
    local = {v: (m, s) for v, m, s in db.execute(
        'SELECT "videoId", "modelName", "segments" IS NOT NULL AND "segments" != \'[]\' FROM "SubtitleCache"')}

    copied = flags = kept = errors = 0
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    for i, r in enumerate(todo, 1):
        vid = r["videoId"]
        tag = f"[{i}/{len(todo)} {vid}]"
        has_segments = (r.get("segmentCount") or 0) > 0
        segments_json = None
        model = r.get("modelName") or "small"
        if has_segments:
            lm, lhas = local.get(vid, (None, False))
            if lhas and rank(lm) >= rank(r.get("modelName")):
                log(f"{tag} already have {lm} locally (production: {r.get('modelName')})")
                kept += 1
                has_segments = False
                model = lm
            elif args.dry_run:
                log(f"{tag} would copy {r['segmentCount']} lines ({r.get('modelName')}) - {r.get('title')}")
            else:
                segs = None
                try:
                    for attempt in range(4):
                        try:
                            segs = fetch_cached_segments(server, vid)
                            break
                        except urllib.error.HTTPError as e:
                            if e.code != 429 or attempt == 3:
                                raise
                            wait = int(e.headers.get("Retry-After") or 0) or RATE_WAIT_S
                            log(f"{tag} production rate limit (429), waiting {wait}s then retrying")
                            time.sleep(wait)
                except NotCached as e:
                    log(f"FAIL {tag}: {e} - aborting so production starts nothing for us")
                    db.commit()
                    return 3
                except Exception as e:  # network trouble on one row is not a reason to stop
                    log(f"{tag} error: {e}")
                    errors += 1
                    continue
                segments_json = json.dumps(segs, ensure_ascii=False)
                log(f"{tag} copied {len(segs)} lines ({r.get('modelName')}) - {r.get('title')}")
                time.sleep(PACE_S)
        elif not args.dry_run:
            log(f"{tag} {r.get('state')} verdict - {r.get('title')}")

        if args.dry_run:
            continue
        en = b(r.get("hasEnglishSubs"))
        en_at = r.get("lastEnCheckAt") or (now if en is not None else None)
        db.execute(
            '''INSERT INTO "SubtitleCache"
                 ("videoId", "mediaId", "modelName", "hasEnglishSubs", "segments",
                  "subtitlesDisabled", "hasBurnedInSubs", "lastEnCheckAt")
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT("videoId") DO UPDATE SET
                 "mediaId" = COALESCE(excluded."mediaId", "mediaId"),
                 "modelName" = CASE WHEN excluded."segments" IS NOT NULL
                                    THEN excluded."modelName" ELSE "modelName" END,
                 "segments" = COALESCE(excluded."segments", "segments"),
                 "hasEnglishSubs" = COALESCE(excluded."hasEnglishSubs", "hasEnglishSubs"),
                 "subtitlesDisabled" = excluded."subtitlesDisabled",
                 "hasBurnedInSubs" = COALESCE(excluded."hasBurnedInSubs", "hasBurnedInSubs"),
                 "lastEnCheckAt" = COALESCE(excluded."lastEnCheckAt", "lastEnCheckAt")''',
            (vid, r.get("mediaId"), model, en, segments_json,
             1 if r.get("subtitlesDisabled") else 0, b(r.get("hasBurnedInSubs")), en_at),
        )
        if segments_json is not None:
            copied += 1
        else:
            flags += 1
        if i % 20 == 0:
            db.commit()
    db.commit()
    if args.dry_run:
        log(f"Done: dry run, nothing written ({len(todo)} trailers planned)")
    else:
        log(f"Done: {copied} translations copied, {flags} caption verdicts copied, "
            f"{kept} kept local, {errors} errors")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
