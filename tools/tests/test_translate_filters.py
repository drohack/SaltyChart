"""
Pre-deploy unit test: which shows the server batch skips as family.

The server batch (backend/scripts/batch_translate.py, `is_sequel`) skips a show
with a sequel, prequel, side-story or spin-off link, and /admin/subtitles says
so. AniList spells the last one `SPIN_OFF`, so a filter that lists only
`SPINOFF` translates every spin-off. The Sunday GPU run
(tools/local_translate.py) translates every trailer and has no such filter.

Real data, offline: the cases are shows from the local SeasonCache whose ONLY
family link is a spin-off, so nothing else can make them read as family. No
backend, no network. Fails, rather than skips, when the cache holds no such
show - a test with nothing to check would read as a pass.

Usage:
  py -3.13 -u tools/tests/test_translate_filters.py
"""
import json
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "backend", "scripts"))
import batch_translate  # noqa: E402

DB = os.path.join(ROOT, "backend", "prisma", "prisma", "data.db")
OTHER_FAMILY = {"SEQUEL", "PREQUEL", "SIDE_STORY"}

fails = 0


def check(name, ok, detail=""):
    global fails
    fails += not ok
    print(f"  {'PASS  ' if ok else 'FAIL: '}{name}{('  - ' + detail) if detail and not ok else ''}", flush=True)


def edge_types(show: dict) -> set:
    return {(e or {}).get("relationType") for e in ((show.get("relations") or {}).get("edges") or [])}


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print("Batch family filter - real SeasonCache rows", flush=True)

    spin_only, unrelated = [], []
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        for (data,) in conn.execute("SELECT data FROM SeasonCache WHERE format = ''"):
            for show in json.loads(data):
                types = edge_types(show)
                if "SPIN_OFF" in types and not (types & OTHER_FAMILY):
                    spin_only.append(show)
                elif not types:
                    unrelated.append(show)
    finally:
        conn.close()

    check("the cache holds a show whose only family link is a spin-off", bool(spin_only),
          "nothing to test - load some seasons in the dev backend first")
    check("the cache holds a show with no links at all", bool(unrelated),
          "nothing to test - load some seasons in the dev backend first")

    missed = [s["id"] for s in spin_only if not batch_translate.is_sequel(s)]
    check(f"the batch skips all {len(spin_only)} spin-off-only shows", not missed,
          f"a spin-off was translated as a standalone show: {missed[:5]}")
    wrong = [s["id"] for s in unrelated if batch_translate.is_sequel(s)]
    check(f"the batch keeps all {len(unrelated)} shows with no links", not wrong,
          f"a show with no family links was skipped: {wrong[:5]}")

    print(f"\nDone: {'all passed' if not fails else f'{fails} failed'}", flush=True)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
