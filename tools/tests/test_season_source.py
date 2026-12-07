"""
Do the subtitle batch scripts get their season list from our backend?

Why this exists: `backend/scripts/batch_translate.py` (the server's Wednesday
run) and `tools/local_translate.py` (the Sunday GPU run) must not query
AniList themselves: such a request bypasses the backend's AniList pacing and
its `SeasonCache`, while AniList's budget is shared with every viewer. Both
call `translate_stream.fetch_season`, which reads `/api/anime`: a cached
season costs AniList nothing, and an uncached one is fetched by the backend
under its own throttle.

Needs the dev backend on :3000 with the season cached (run_all warms it). No
YouTube, no translation.

Usage:
  py -3.13 -u tools/tests/test_season_source.py [--backend http://localhost:3000]
"""

import argparse
import io
import os
import sys
from contextlib import redirect_stdout
from datetime import date

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "backend", "scripts"))
import translate_stream as ts  # noqa: E402

fails = 0


def check(name, ok, detail=""):
    global fails
    fails += not ok
    print(f"  {'PASS  ' if ok else 'FAIL: '}{name}{('  - ' + detail) if detail and not ok else ''}", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", default="http://localhost:3000")
    # The calendar season: run_all warms it, so this asks AniList nothing.
    today = date.today()
    ap.add_argument("--season", default=("WINTER", "SPRING", "SUMMER", "FALL")[(today.month - 1) // 3])
    ap.add_argument("--year", type=int, default=today.year)
    args = ap.parse_args()

    print("-- neither script asks AniList itself --", flush=True)
    for rel in ("backend/scripts/batch_translate.py", "tools/local_translate.py"):
        src = open(os.path.join(ROOT, rel), encoding="utf-8").read()
        check(f"{rel} sends no request to graphql.anilist.co",
              "graphql.anilist.co" not in src)
        check(f"{rel} gets its season from fetch_season", "fetch_season(" in src)

    print(f"-- fetch_season matches /api/anime for {args.season} {args.year} --", flush=True)
    direct = requests.get(f"{args.backend}/api/anime",
                          params={"season": args.season, "year": args.year}, timeout=200)
    if direct.status_code != 200 or not direct.json():
        print(f"  SKIP - /api/anime {args.season} {args.year} answered {direct.status_code} "
              f"with {len(direct.json() or []) if direct.ok else 0} entries; warm the cache", flush=True)
        return 1
    got = ts.fetch_season(args.backend, args.season, args.year)
    want = [e["id"] for e in direct.json()]
    check("the same entries, in the same order", [e.get("id") for e in got] == want,
          f"got {len(got)}, want {len(want)}")
    sample = next((e for e in got if e.get("trailer")), {})
    check("entries carry what the filters read",
          all(k in sample for k in ("title", "isAdult", "format", "trailer", "relations")),
          f"keys {sorted(sample)}")

    print("-- a backend that does not answer is said, not raised --", flush=True)
    out = io.StringIO()
    with redirect_stdout(out):
        got = ts.fetch_season("http://127.0.0.1:9", args.season, args.year)
    check("an unreachable backend gives an empty list", got == [], repr(got)[:80])
    check("and prints an ERROR line naming the season", "[ERROR]" in out.getvalue()
          and args.season in out.getvalue(), out.getvalue()[:160])

    print(f"Done: {'all passed' if not fails else f'{fails} failed'}", flush=True)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
