"""
Pre-deploy test runner.

Runs every check in dependency order, stops on first failure, and prints
self-contained progress so the status bar shows where we are at any moment:
  [12/15 pre-deploy] running test_frontend_smoke.py ...

Usage:
  py -3.13 -u tools/tests/run_all.py [--skip-burned-in]

Exits 0 if all green ("ready to build"), 1 on first failure.

Prerequisites:
  - Backend running at http://localhost:3000 (npm run dev in backend/)
  - Frontend running at http://localhost:5173 (Vite strictPort=true)
  - Burned-in test additionally needs CUDA GPU; skip with --skip-burned-in
"""
import argparse
import concurrent.futures
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import warm_cache

REPO = Path(__file__).resolve().parents[2]
TESTS = REPO / "tools" / "tests"


def _kill_tree(proc: subprocess.Popen) -> None:
    """Kill a child AND its descendants. With shell=True (the npm/npx shims)
    proc is cmd.exe, and killing it alone leaves node running."""
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        proc.kill()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass


def step(n: int, total: int, msg: str) -> None:
    print(f"[{n}/{total} pre-deploy] {msg}", flush=True)


def _capture(label: str, cmd: list[str], cwd: Path | None, timeout: int,
             env_extra: dict | None = None) -> tuple[bool, float, str]:
    """Run a command and capture all output. Returns (ok, elapsed, output).
    Used for parallel runs where we can't stream output (would interleave)."""
    import os
    env = {**os.environ, **(env_extra or {}), "PYTHONUNBUFFERED": "1"}
    use_shell = sys.platform == "win32" and cmd[0] in ("npm", "npx")
    spawn_cmd: list[str] | str = " ".join(f'"{a}"' if " " in a else a for a in cmd) if use_shell else cmd
    t0 = time.time()
    try:
        proc = subprocess.run(
            spawn_cmd, cwd=cwd or REPO, env=env, shell=use_shell,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as e:
        return False, time.time() - t0, f"TIMEOUT after {timeout}s\n{e.stdout or ''}"
    elapsed = time.time() - t0
    return proc.returncode == 0, elapsed, (proc.stdout or "") + (proc.stderr or "")


def run(n: int, total: int, label: str, cmd: list[str], cwd: Path | None = None,
        timeout: int = 300, env_extra: dict | None = None) -> bool:
    """Run a subprocess, streaming its stdout through with a prefix.
    Returns True if exit code 0."""
    step(n, total, f"running {label} ...")
    import os
    env = {**os.environ, **(env_extra or {}), "PYTHONUNBUFFERED": "1"}
    t0 = time.time()
    # On Windows, npm/npx are .cmd shims - Popen with a list fails to find them
    # unless shell=True. Convert the list to a properly-quoted string.
    use_shell = sys.platform == "win32" and cmd[0] in ("npm", "npx")
    spawn_cmd: list[str] | str = " ".join(f'"{a}"' if " " in a else a for a in cmd) if use_shell else cmd
    proc = subprocess.Popen(
        spawn_cmd, cwd=cwd or REPO, env=env, shell=use_shell,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
    )
    def pump() -> None:
        # Already-progress lines from child are well-formed (have their own
        # prefix). Pass through verbatim so the status bar sees them.
        for line in proc.stdout:
            sys.stdout.write(line)
            sys.stdout.flush()

    # The read runs on a thread so the timeout can actually fire: reading
    # stdout on this thread blocked until the child exited, and only THEN was
    # wait(timeout) reached - so a hung check hung the deploy gate for ever.
    reader = threading.Thread(target=pump, daemon=True)
    reader.start()
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        reader.join(timeout=5)
        step(n, total, f"FAIL - {label} TIMEOUT after {timeout}s (killed)")
        return False
    reader.join(timeout=5)
    elapsed = time.time() - t0
    if proc.returncode != 0:
        step(n, total, f"FAIL - {label} exit {proc.returncode} after {elapsed:.1f}s")
        return False
    step(n, total, f"PASS - {label} ({elapsed:.1f}s)")
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-burned-in", action="store_true",
                        help="Skip the GPU-heavy burned-in detection test")
    parser.add_argument("--frontend", default="http://localhost:5173",
                        help="Frontend URL (Vite strictPort=true -> always 5173)")
    parser.add_argument("--backend", default="http://localhost:3000")
    args = parser.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    # Sweep out the previous runs' throwaway users before creating this run's.
    # Left alone they accumulate (~90 at one point), and every one shows up
    # auto-checked in Randomize's "Nicknames from" panel like a real person.
    try:
        import cleanup_users
        cleanup_users.cleanup()
    except Exception as e:
        print(f"cleanup_users: skipped ({e})", flush=True)

    # Warm the season cache first. Several checks below read `/api/anime`, and
    # a cold key is 8-12 AniList requests against a 30/min per-IP limit - start
    # cold and the run can trip the limiter before its first assertion.
    warmed, warm_failed = warm_cache.warm(args.backend)
    if warm_failed:
        # Refuse rather than run. A missing season doesn't make the suite fail -
        # it makes it pass vacuously, because every fixture joins against an
        # empty list and every assertion is trivially satisfied. A green run
        # that proved nothing is worse than no run.
        print(f"\nPre-deploy: FAILED before step 1 - {warm_failed} season key(s) "
              f"could not be fetched, so the suite would test against missing "
              f"data. DO NOT deploy.", flush=True)
        # sys.exit, not `return`: __main__ calls main() without inspecting its
        # return value, so returning a code here would print "FAILED" and then
        # exit 0 - the one outcome worse than failing.
        sys.exit(1)

    # The independent checks: no browser, no shared state, so they run in
    # parallel. The rate-limit check boots its own backend on a spare port.
    parallel_checks: list[tuple[str, list[str], Path | None, int]] = [
        ("backend tsc",      ["npx", "tsc", "--noEmit"],     REPO / "backend",  60),
        ("frontend build",   ["npm", "run", "build"],         REPO / "frontend", 60),
        ("season lookahead", ["py", "-3.13", "-u", str(TESTS / "test_season_lookahead.py")], None, 10),
        ("batch filter",     ["py", "-3.13", "-u", str(TESTS / "test_translate_filters.py")], None, 20),
        ("API smoke",        ["py", "-3.13", "-u", str(TESTS / "test_api_smoke.py"),
                              "--backend", args.backend],     None, 60),
        ("API negative",     ["py", "-3.13", "-u", str(TESTS / "test_api_negative.py"),
                              "--backend", args.backend],     None, 30),
        ("Jellyfin API",     ["py", "-3.13", "-u", str(TESTS / "test_jellyfin.py"),
                              "--backend", args.backend],     None, 180),
        # The auto-add is the one thing here that writes to Sonarr, and an add
        # cannot be taken back - so its selection is asserted on every push.
        ("Sonarr auto-add",  ["py", "-3.13", "-u", str(TESTS / "test_sonarr.py"),
                              "--backend", args.backend],     None, 120),
        # The queue rule is unit-tested off the network; this covers the half a
        # unit test cannot - that the verdict reaches the page, over real rows.
        ("candidate sep",    ["py", "-3.13", "-u", str(TESTS / "test_candidate_separation.py"),
                              "--backend", args.backend],     None, 60),
        ("title match",      ["npm", "run", "test:unit"],     REPO / "backend",  60),
        # Pure frontend helpers (node --test, no servers): Randomize's reorder
        # arithmetic and the copy-list rules, which decide what is saved.
        ("frontend unit",    ["npm", "run", "test:unit"],     REPO / "frontend", 60),
        # `vite build` does not type-check .svelte script blocks, so a reference
        # to a deleted identifier compiles and ships. This is the only check
        # that catches it.
        ("svelte-check",     ["py", "-3.13", "-u", str(TESTS / "test_svelte_check.py")], None, 600),
        # Every limiter skips on a dev server (`isDevEnv`), so none of them is ever
        # consulted by the rest of this suite. This one boots its own
        # production-mode backend on a spare port to prove they actually limit.
        ("rate limits",      ["py", "-3.13", "-u", str(TESTS / "test_rate_limits.py")], None, 180),
        # Same trick, different reason: these assertions attempt destructive admin
        # actions, which are refused while the guards hold but SUCCEED under a
        # mutation run - and against the dev server that meant the real admin's
        # password reset and email cleared, with nothing to put them back. An
        # empty database is also the only place the first-run claim flow exists.
        ("account security",  ["py", "-3.13", "-u", str(TESTS / "test_account_security.py")], None, 240),
        # A mutation-audit row that no longer matches its source SKIPs, which is
        # easy to lose in a ~90-minute run and means that invariant is quietly
        # unaudited. Catching it costs a second and no servers, so it belongs on
        # every push rather than waiting for the next audit.
        ("audit anchors",    ["py", "-3.13", "-u", str(TESTS / "test_audit_anchors.py")], None, 30),
        # Offline, sub-second. The YouTube budget guard: every matcher decision
        # was wrong once and found by blocking a person; this pins all of them.
        ("yt guard",         ["py", "-3.13", "-u", str(TESTS / "test_yt_guard.py")], None, 30),
        # Offline. A batch run that mostly failed must exit non-zero and say why;
        # four Sunday runs with 46/49 failures once exited 0.
        ("run verdict",      ["py", "-3.13", "-u", str(TESTS / "test_run_verdict.py")], None, 30),
        # Both batch scripts read their season list from our /api/anime, never
        # from AniList directly, where the backend's pacing cannot see them.
        ("season source",    ["py", "-3.13", "-u", str(TESTS / "test_season_source.py")], None, 240),
        # The live corpus check is too slow to gate a push (numbers in
        # test_match_replay.py's docstring). This replays the same shipping
        # matcher over frozen fixtures in seconds, and asserts twelve real
        # false positives BY NAME rather than by a summary count.
        ("match replay",     ["py", "-3.13", "-u", str(TESTS / "test_match_replay.py")], None, 120),
    ]
    # Sequential: the browser checks, so they don't fight over the dev server
    # or share stale state - and, first, the two checks that MUTATE global
    # backend state (an AppConfig row each) and restore it. In the parallel
    # group a concurrent /stream or /check from another test could land inside
    # the injected bot-wall window and fail for a reason nobody was testing.
    sequential_checks: list[tuple[str, list[str], Path | None, int]] = [
        # The production twin of the guard: /stream, /check and /check-batch must
        # refuse new YouTube work while YouTube is refusing us. Injects a bot-wall
        # failure into AppConfig.subtitleDownloadHealth and restores it; makes no
        # YouTube request while the guard holds.
        ("download hold",    ["py", "-3.13", "-u", str(TESTS / "test_download_hold.py")], None, 60),
        # The Sunday run's self-report route: stored, surfaced in /report, and
        # admin-only (the admin page repeats whatever is stored). Overwrites and
        # restores AppConfig.subtitleLocalRunStatus.
        ("local-run report", ["py", "-3.13", "-u", str(TESTS / "test_local_run_report.py")], None, 90),
        # The upstream status page. Sequential for the same reason: it rewrites
        # AppConfig.upstreamHealth and alertSettings and restores both. It also
        # forces a probe run, so it makes one real call to each configured
        # service - which is the point, and why it is not in the parallel group.
        ("service status",   ["py", "-3.13", "-u", str(TESTS / "test_status_page.py")], None, 240),
        ("frontend smoke",  ["py", "-3.13", "-u", str(TESTS / "test_frontend_smoke.py"),
                             "--frontend", args.frontend],     None, 120),
        # 36 flows, measured 175 s on a quiet box (2026-09-21; 46 now, not
        # re-timed - re-measure before trusting the headroom). The budget was
        # 180 s against a 158 s run and seven new flows walked it to the edge -
        # a timeout here reads as a hard DO NOT deploy, so the headroom is
        # deliberate rather than tight.
        ("UI interactions", ["py", "-3.13", "-u", str(TESTS / "test_ui_interactions.py"),
                             "--backend", args.backend, "--frontend", args.frontend], None, 480),
        ("subtitle paths",  ["py", "-3.13", "-u", str(TESTS / "test_subtitle_paths.py"),
                             "--backend", args.backend, "--frontend", args.frontend], None, 120),
        ("Jellyfin player", ["py", "-3.13", "-u", str(TESTS / "test_player.py"),
                             "--backend", args.backend, "--frontend", args.frontend], None, 300),
    ]
    if not args.skip_burned_in:
        sequential_checks.append(("burned-in detection",
                                  ["py", "-3.13", "-u", str(TESTS / "test_burned_in_detection.py")],
                                  None, 300))

    total = len(parallel_checks) + len(sequential_checks)
    print(f"Pre-deploy suite - {total} checks", flush=True)
    print(f"  backend={args.backend} frontend={args.frontend}\n", flush=True)

    # -- Parallel phase --------------------------------------------------------
    # The dev backend is single-threaded, and this phase used to submit every
    # check at once - four of which spawn their own multi-core builds (`tsc`,
    # `vite build`, `svelte-check`, and account security's `npm run build`). On
    # a 16-core box that starved the very server the API checks were talking
    # to: three of them failed with a 5 s read timeout while the backend was
    # healthy and answered in 2 ms as soon as the phase finished. Measured over
    # five gate runs, every parallel-phase failure was this or the equally
    # load-sensitive cache-latency bar - none was a real defect.
    #
    # Two changes, both "stop competing with ourselves": cap the pool at half
    # the cores, and let the checks that TALK to the dev backend start first so
    # they are finished before the builds reach full tilt. They are a package -
    # with a worker per check everything starts at t=0 and the order means
    # nothing.
    #
    # Half the cores, and not more, is the measured setting. There are 6
    # backend-touching checks and ~5 that spawn a compiler, so the cap has to be
    # tight enough that the second group waits:
    #
    #   workers | API smoke | worst /api/health | outcome
    #   16      |   13.6 s  | blew the 5 s bar  | failed 3 of 5 runs
    #   12      |   10.0 s  | 0.51 s            | passed once
    #    8      | 2.1-6.5 s | 0.46 s            | passed twice
    #
    # 12 looks free and is not: its first wave still contains every build, so
    # the API checks barely improve and it resembles the configuration that
    # failed far more than the one that did not. At 8 the light checks are done
    # in seconds and the builds queue behind them.
    #
    # The phase duration is deliberately NOT in that table. Two runs of the
    # identical 8-worker config measured 48.5 s and 25.1 s - the uncapped
    # baseline was 29.4 s - so it is dominated by run-to-run variance in
    # `frontend build` and the cap costs nothing measurable. An earlier version
    # of this comment quoted the 48.5 s as a ~19 s price for the cap, which was
    # one noisy sample read as a trend. Measured 2026-09-21 on a 16-core box.
    TALKS_TO_BACKEND = ("season lookahead", "API smoke", "API negative",
                        "Jellyfin API", "Sonarr auto-add", "candidate sep")
    parallel_checks.sort(key=lambda c: 0 if c[0] in TALKS_TO_BACKEND else 1)
    n_parallel = len(parallel_checks)
    n_workers = min(n_parallel, max(4, (os.cpu_count() or 8) // 2))
    print(f"[parallel 1-{n_parallel}/{total}] running {n_parallel} independent checks, "
          f"{n_workers} at a time...", flush=True)
    t0 = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=n_workers) as ex:
        futures = {ex.submit(_capture, lbl, cmd, cwd, to): (lbl, i)
                   for i, (lbl, cmd, cwd, to) in enumerate(parallel_checks, 1)}
        results: dict[int, tuple[str, bool, float, str]] = {}
        # These run concurrently, so their own output can't be streamed without
        # interleaving into nonsense - which left the status bar frozen on one
        # line for the ~30s the phase takes. Announce each completion instead:
        # the line names what finished, what is still outstanding, and how far
        # through the whole suite we are, so it stands alone.
        done_n = 0
        for f in concurrent.futures.as_completed(futures):
            label, i = futures[f]
            ok, elapsed, output = f.result()
            results[i] = (label, ok, elapsed, output)
            done_n += 1
            pending = [futures[g][0] for g in futures if not g.done()]
            still = f"waiting on {', '.join(sorted(pending)[:3])}" if pending else "all in"
            print(f"[parallel {done_n}/{n_parallel} of {total} pre-deploy] "
                  f"{'ok' if ok else 'FAILED'}: {label} ({elapsed:.1f}s) - {still}",
                  flush=True)

    # Print results in deterministic order (i=1..N) so output is readable
    any_failed = False
    for i in sorted(results):
        label, ok, elapsed, output = results[i]
        if ok:
            print(f"[{i}/{total} pre-deploy] PASS - {label} ({elapsed:.1f}s)", flush=True)
        else:
            print(f"[{i}/{total} pre-deploy] FAIL - {label} after {elapsed:.1f}s", flush=True)
            # Tail the failure output for debugging
            tail = "\n".join(output.splitlines()[-30:])
            print(f"--- output tail for {label} ---", flush=True)
            print(tail, flush=True)
            print("--- end ---", flush=True)
            any_failed = True
    parallel_elapsed = time.time() - t0
    print(f"[parallel] completed in {parallel_elapsed:.1f}s\n", flush=True)
    if any_failed:
        print(f"Pre-deploy: FAILED in parallel phase - DO NOT deploy", flush=True)
        sys.exit(1)

    # -- Sequential phase ------------------------------------------------------
    for j, (label, cmd, cwd, to) in enumerate(sequential_checks, 1):
        step_n = n_parallel + j
        if not run(step_n, total, label, cmd, cwd=cwd, timeout=to):
            print(f"\nPre-deploy: FAILED at step {step_n} ({label}) - DO NOT deploy", flush=True)
            sys.exit(1)

    print(f"\nPre-deploy: {total}/{total} passed - ready to build", flush=True)


if __name__ == "__main__":
    main()
