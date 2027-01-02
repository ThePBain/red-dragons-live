#!/usr/bin/env python3
"""Every test, one command:   python3 test.py   (--quick: the ones every publish runs; --strict: a skipped
test or a missing suite fails, as it does before every publish)

The gate is hermetic: every suite runs with the network blocked (testenv/: connections to anything but
this computer fail at once), so a school's site or GitHub being down can't pass, fail or skip a test.
Suites that read today's date work from fixtures with a fixed day, so the calendar can't either: the
screens run on a frozen copy of the site's data with every page's clock at the moment it was taken, and
headless Chrome has no network (test_screens.py, testenv/chrome, which also runs a render that hangs once
more, so a busy computer can't fail a screen).
  python3 test.py --today 2027-02-25   run as if it were that day (proves no test depends on the date)
  python3 test.py --online             also run the optional checks of live data (not part of any publish)
  python3 test.py --timeout 1200       how long one suite may run, in seconds (default 900, or RDL_SUITE_TIMEOUT):
                                       one that runs longer is stopped (with what it started) and fails, so a
                                       hung suite can never hang a publish

  lint              python3 lint.py            unused imports, Python 3.9 compatibility, every script parses
  leak lint         python3 lint_leaks.py      team-specific words in the app's code may only go down (leaks_baseline.json)
  odds model        node test_odds.js          live odds on real games
  live feed         node test_livefeed.js      one fetch per folder, pace, stale copies, doubleheaders (web/livefeed.js)
  live feed light   node test_livefeed_light.js  what Scores and Tonight lean on: new-play notices, row pace, the clock
  scorer mode       node test_scorer.js        typed-in entries give the same odds as the feed
  tagger math       node test_stats.js         shifts, ice time, possession, faceoffs
  storage           node test_store.js         the phone's saved state (web/store.js) and the move from the old keys
  service worker    node test_sw.js            saved copies on bad signal, offline, updates (web/sw.js)
  feed readers      python3 test_feeds.py      all four readers agree on every saved game
  scoreboard        python3 test_scoreboard.py  the day's games from the schedules plus Sidearm's list; yesterday's and tomorrow's
  clock sync        python3 test_clocksync.py  score-bug clock cleaning on synthetic games
  standings         python3 test_standings.py  standings rules against the official tables
  NCAA projection   python3 test_ncaa.py       the NCAA projection against real results; schedule rows, playoff flags
  team registry     python3 test_registry.py   frozen team ids, exact name matching (registry/, ids.py)
  game records      python3 test_games.py      neutral game records, rosters, league.json, shared pregame rates
  league pages      python3 test_league_pages.py  every team's what-matters, conference pages and rule labels, build team unchanged
  tournament goldens python3 test_ncaa_tournament_golden.py  the NCAA projection inside the 2025-26 conference tournaments, byte for byte
  live folders      python3 test_livehost.py   each school's live-stats folder: the committed cache, refresh rules, never-fetch list
  site data         python3 check_site.py      the built data has the shape and sense the app expects; sizes, links
  tools             python3 test_tools.py      prediction log, publish comparison, health message
  design colors     test_design_colors.py      team-color contrast rules, under the Mac's Python 3.9
  design tokens     python3 test_design_tokens.py  generated design files match their sources; contrast
  screens           python3 test_screens.py    every page renders in headless Chrome, on a frozen copy of the data with a
                                               fixed clock and no network (RDL_TEST_SITE=site: today's real data instead)
  publishing        python3 test_publish.py    publish, retry, rollback, hold, sync, backup, against a fake GitHub
  alert contract    python3 test_alert_contract.py  the contract between the goal alerts and the app
  brand             python3 test_brand.py      the app's name comes only from design/brand.json; the build fails closed
  icons             python3 test_icons.py      the app icons and logo mark
  health check      python3 test_cloud_health.py  the daily health check's rules, with GitHub, the site and the channel faked
  preview           python3 test_preview_publish.py  the unlisted preview of next: never the published site, no alerts
  rollback          python3 test_update_rollback.py  rolling the site back from the Mac, the cloud and GitHub's website
  Mac watcher       python3 test_watch.py      the every-minute job: the tracker, the health check, never blocking a publish
  Mac messages      python3 test_update_messages.py  the Mac's messages name the app as brand.json does, and this copy's folder
  error reports     node test_errors.js        web/errors.js: off until configured, what a report holds, never throws
  alerts page       node test_alerts_page.js   web/alerts.js: goal alerts turned on and off team by team, against fakes
  Mac alert backup  python3 test_cloudwatch.py  the Mac's backup for the goal-alert job, on game days of any team with app alerts
  goal alerts       test_tracker.py            alerts/, under the Mac's Python 3.9
  golden tool       python3 test_golden.py     tools/golden.py's own logic on tiny files (the site golden build,
                                               python3 tools/golden.py --compare, takes a minute and isn't in the gate)
  golden replay     tools/golden.py --replay --compare   D3 women's engine output unchanged: update.py --cloud's build
                                               steps replayed offline from the recorded pages (fixtures/golden/http,
                                               data0), compared file by file (about 40 s; in --quick on the Mac only,
                                               so the Mac's publish runs it: its numbers are the Mac's Python 3.9's,
                                               and the cloud's publish runs on Linux)
  first load        python3 test_firstload.py  what a phone downloads before the first screen, 4 kinds of phone, on a
                                               busy Saturday: within 10% of fixtures/firstload/baseline.json
  old links         python3 test_oldlinks.py   every old address and saved phone state opens what it opened when
                                               recorded (fixtures/oldlinks/expected.json); push rows' team ids
  league            python3 test_league.py     the league files (league.py, registry/<league>/league.json): the modules'
                                               names still steer the code, RDL_LEAGUE never reaches a D3 women's run;
                                               paths per league, the name resolver, ids, time zones, the standings split
  league fence      python3 test_league_fence.py  a made-up league (fixtures/league-fence) built in a copy of the tree
                                               changes no file but its own (data/leagues/<league>/, site/data/<league>/)
  league build      python3 test_build_league.py  build_league.py on the made-up league: staging, completeness, swap, a
                                               failed build keeps the last good data; update.py's RDL_LEAGUES runs;
                                               leagues.json and today.json (the league index)
  features          python3 test_features.py   entitlements: features.py and web/features.js name and answer the same;
                                               the alert kinds go through them, the game's state unchanged
  clean data        (a full run, last)         the suites left data/, registry/ and sheets/ as git has them
                                               (git status --porcelain is empty): no suite writes tracked data
"""
import os
import re
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
import paths
TRACKER = paths.TRACKER
# the alert tracker's tests: next to the tracker that runs (the Mac's alerts/), else the repo's alerts/ (in
# the cloud the tracker runs from site/alerts, a copy of the same tracker.py without its tests)
ALERT_TESTS = TRACKER if os.path.exists(os.path.join(TRACKER, "test_tracker.py")) else os.path.join(HERE, "alerts")
PY39 = "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else sys.executable
NODE = next((p for p in ("/usr/local/bin/node", "/opt/homebrew/bin/node") if os.path.exists(p)), "node")
PY = sys.executable

MAC = "mac"  # quick? for a suite every publish runs on the Mac, not the cloud's (paths.CLOUD)
SUITES = [   # (name, command, cwd, quick?: True, False or MAC)
    ("lint", [PY, "lint.py"], HERE, True),
    ("leak lint", [PY, "lint_leaks.py"], HERE, True),
    ("odds model", [NODE, "test_odds.js"], HERE, True),
    ("live feed", [NODE, "test_livefeed.js"], HERE, True),
    ("live feed light", [NODE, "test_livefeed_light.js"], HERE, True),
    ("scorer mode", [NODE, "test_scorer.js"], HERE, True),
    ("tagger math", [NODE, "test_stats.js"], HERE, True),
    ("storage", [NODE, "test_store.js"], HERE, True),
    ("service worker", [NODE, "test_sw.js"], HERE, True),
    ("feed readers", [PY, "test_feeds.py"], HERE, True),
    ("scoreboard", [PY, "test_scoreboard.py"], HERE, True),
    ("clock sync", [PY, "test_clocksync.py"], HERE, True),
    ("standings", [PY, "test_standings.py"], HERE, True),
    ("NCAA projection", [PY, "-W", "ignore", "test_ncaa.py"], HERE, True),
    ("team registry", [PY, "-W", "ignore", "test_registry.py"], HERE, True),
    ("game records", [PY, "-W", "ignore", "test_games.py"], HERE, True),
    ("league pages", [PY, "-W", "ignore", "test_league_pages.py"], HERE, True),
    ("tournament goldens", [PY, "-W", "ignore", "test_ncaa_tournament_golden.py"], HERE, True),
    ("live folders", [PY, "test_livehost.py"], HERE, True),
    ("site data", [PY, "check_site.py"], HERE, True),
    ("tools", [PY, "-W", "ignore", "test_tools.py"], HERE, True),
    ("design colors", [PY39, "test_design_colors.py"], HERE, True),
    ("design tokens", [PY, "test_design_tokens.py"], HERE, True),
    ("screens", [PY, "test_screens.py"], HERE, True),
    ("publishing", [PY, "-W", "ignore", "test_publish.py"], HERE, True),
    ("alert contract", [PY, "test_alert_contract.py"], HERE, True),
    ("brand", [PY, "test_brand.py"], HERE, True),
    ("icons", [PY, "test_icons.py"], HERE, True),
    ("health check", [PY, "-W", "ignore", "test_cloud_health.py"], HERE, True),
    ("preview", [PY, "-W", "ignore", "test_preview_publish.py"], HERE, True),
    ("rollback", [PY, "-W", "ignore", "test_update_rollback.py"], HERE, True),
    ("Mac watcher", [PY, "-W", "ignore", "test_watch.py"], HERE, True),
    ("Mac messages", [PY, "-W", "ignore", "test_update_messages.py"], HERE, True),
    ("error reports", [NODE, "test_errors.js"], HERE, True),
    ("alerts page", [NODE, "test_alerts_page.js"], HERE, True),
    ("Mac alert backup", [PY, "-W", "ignore", "test_cloudwatch.py"], HERE, True),
    ("goal alerts", [PY39, "test_tracker.py"], ALERT_TESTS, True),  # goal alerts are published with the site
    ("golden tool", [PY, "test_golden.py"], HERE, True),
    ("golden replay", [PY, "tools/golden.py", "--replay", "--compare"], HERE, MAC),
    ("first load", [PY, "test_firstload.py"], HERE, True),
    ("old links", [PY, "test_oldlinks.py"], HERE, True),
    ("league", [PY, "-W", "ignore", "test_league.py"], HERE, True),
    ("league fence", [PY39, "test_league_fence.py"], HERE, True),
    ("league build", [PY39, "-W", "ignore", "test_build_league.py"], HERE, True),
    ("features", [PY39, "-W", "ignore", "test_features.py"], HERE, True),
]
# checks that read today's real data (saved schedule pages, the box-score cache) and may need the network:
# useful to look at, never part of the gate (a date, a season turnover or one school's site being down
# must not stop a publish)
ONLINE = [
    ("standings (live data)", [PY, "test_standings_live.py"], HERE),
]
GUARD = os.path.join(HERE, "testenv")
# how long one suite may run (seconds) before it's stopped and fails: far over the slowest (screens, a few
# minutes on a busy Mac), so only a hung suite reaches it. --timeout or RDL_SUITE_TIMEOUT changes it.
SUITE_TIMEOUT = 900


def test_env(today=None, offline=True):
    """The environment every suite runs in: the network blocked (testenv/sitecustomize.py for Python,
    testenv/guard.js for node) and, to prove a suite doesn't depend on the date, a fixed day."""
    env = dict(os.environ)
    env["PYTHONPATH"] = GUARD + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["NODE_OPTIONS"] = f'--require "{os.path.join(GUARD, "guard.js")}" ' + env.get("NODE_OPTIONS", "")
    env.pop("RDL_TEST_OFFLINE", None)
    env.pop("RDL_TEST_TODAY", None)
    env.pop("RDL_LEAGUE", None)         # the suites test D3 women's: a stray league choice never reaches them (league.py)
    env.pop("RDL_TEST_REGISTRY", None)  # the made-up test leagues: only a test that means to sets it (league.py)
    env.pop("RDL_LEAGUES", None)        # update.py's other leagues: a suite that runs update.py never crawls them
    env.pop("RDL_LEAGUE_STAGE", None)   # build_league.py's staging folder (paths.stage_dir)
    if offline:
        env["RDL_TEST_OFFLINE"] = "1"
    if today:
        env["RDL_TEST_TODAY"] = today
    return env


UNITTEST = {"test_publish.py", "test_feeds.py", "test_scoreboard.py", "test_standings.py", "test_ncaa.py", "test_registry.py", "test_games.py",
            "test_league_pages.py", "test_ncaa_tournament_golden.py",
            "test_tools.py", "test_screens.py", "test_tracker.py",
            "test_design_colors.py", "test_design_tokens.py", "test_alert_contract.py", "test_brand.py",
            "test_icons.py", "test_cloud_health.py", "test_preview_publish.py", "test_update_rollback.py", "test_watch.py",
            "test_update_messages.py", "test_golden.py", "test_firstload.py", "test_oldlinks.py", "test_league.py",
            "test_league_fence.py", "test_build_league.py", "test_features.py"}
# what a full run checks git still has as committed once the suites are done (DESIGN 12.1, gate cleanliness)
TRACKED_DATA = ("data/", "registry/", "sheets/")


def script_of(cmd):
    """The script a suite runs: its last .py or .js argument (options may follow it)."""
    return next((c for c in reversed(cmd) if c.endswith((".py", ".js"))), cmd[-1])


def skipped(out):
    """How many tests a suite skipped, and why (unittest's "OK (skipped=2)" and its verbose reasons)."""
    n = sum(int(x) for x in re.findall(r"skipped=(\d+)", out))
    why = sorted(set(re.findall(r"skipped '([^']*)'", out)))
    return n, why


def suite_timeout(timeout=None):
    """Seconds one suite may run: timeout, else RDL_SUITE_TIMEOUT, else SUITE_TIMEOUT."""
    return float(timeout or os.environ.get("RDL_SUITE_TIMEOUT") or SUITE_TIMEOUT)


def run_suite(cmd, cwd, env, timeout):
    """Run one suite: (exit code, its output). The exit code is None if it ran past timeout seconds: then it
    and everything it started (its own process group: headless Chrome, a server) are stopped, and the output
    is what it printed until then."""
    p = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         start_new_session=True)

    def stop():
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        out, err = p.communicate(timeout=timeout)
        return p.returncode, out + err
    except subprocess.TimeoutExpired:
        stop()
        try:
            out, err = p.communicate(timeout=30)
        except subprocess.TimeoutExpired as e:      # something outside its group still holds the output open
            dec = lambda b: b.decode("utf-8", "replace") if isinstance(b, bytes) else (b or "")
            out, err = dec(e.output), dec(e.stderr)
            p.kill()
            p.wait()
        return None, (out or "") + (err or "")
    except BaseException:                           # Ctrl-C: nothing of the suite's is left running
        stop()
        raise


def tracked_data_changes(root=HERE):
    """git status --porcelain of the tracked data (TRACKED_DATA) in root: "" when it's as committed, None when
    git can't say (not a git folder, no git)."""
    try:
        r = subprocess.run(["git", "status", "--porcelain", "--", *TRACKED_DATA], cwd=root, capture_output=True,
                           text=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def in_quick(is_quick, cloud=None):
    """Does a suite run in --quick (every publish)? MAC: on the Mac's publish, not the cloud's."""
    cloud = paths.CLOUD if cloud is None else cloud
    return is_quick is True or (is_quick == MAC and not cloud)


def run(quick=False, strict=False, today=None, online=False, timeout=None, clean=False):
    """strict (every publish): a skipped test or a missing suite is a failure, not a pass. Something
    the publish depends on that couldn't be checked hasn't been checked. Every suite runs offline (see
    test_env); online adds the optional live-data checks after them, which never fail the run. A suite
    that runs longer than timeout seconds (suite_timeout) is stopped and fails. clean (a full run of
    python3 test.py): after the suites, data/, registry/ and sheets/ must be as git has them committed,
    or the run fails ("clean data"), saying whether the suites changed them or they were changed before."""
    failed = []
    before = tracked_data_changes() if clean else None
    env = test_env(today)
    limit = suite_timeout(timeout)
    for name, cmd, cwd, is_quick in SUITES:
        if quick and not in_quick(is_quick):
            continue
        if not os.path.exists(os.path.join(cwd, script_of(cmd))):
            print(f"  {'FAIL' if strict else 'skip'} {name:14s} (not here: {os.path.join(cwd, script_of(cmd))})")
            if strict:
                failed.append(name)
            continue
        t = time.time()
        verbose = ["-v"] if cmd[-1] in UNITTEST else []        # so skipped tests say why
        code, out = run_suite(cmd + verbose, cwd, env, limit)
        n_skip, why = skipped(out)
        ok = code == 0 and not (strict and n_skip)
        note = f"  ({n_skip} skipped{': ' + '; '.join(why)[:200] if why else ''})" if n_skip else ""
        if code is None:
            note = f"  (timed out: still running after {limit:g} s, stopped)"
        print(f"  {'ok  ' if ok else 'FAIL'} {name:14s} {time.time() - t:5.1f}s{note}")
        if not ok:
            failed.append(name if code is not None else f"{name} (timed out)")
            if code != 0:
                print("       " + out.strip().replace("\n", "\n       ")[-1500:])
    if clean:
        after = tracked_data_changes()
        if after is None:
            print("  FAIL clean data      (git can't say whether data/, registry/ and sheets/ are as committed)")
            failed.append("clean data")
        elif after:
            why = ("the suites changed them" if after != before else
                   "changed before the suites ran: commit or undo that, then run the gate again")
            print(f"  FAIL clean data      ({why})\n       " + after.replace("\n", "\n       ")[:1500])
            failed.append("clean data")
        else:
            print("  ok   clean data      data/, registry/ and sheets/ as committed")
    print("all passed" if not failed else f"FAILED: {', '.join(failed)}")
    if online:
        live_checks(today)
    return not failed


def live_checks(today=None):
    """The optional checks of today's real data, with the network allowed. Their result is shown, never
    counted: they say whether the data looks right today, not whether the code may be published."""
    env = test_env(today, offline=False)
    for name, cmd, cwd in ONLINE:
        t = time.time()
        r = subprocess.run(cmd + ["-v"], cwd=cwd, capture_output=True, text=True, env=env)
        n_skip, why = skipped(r.stdout + r.stderr)
        state = "ok  " if r.returncode == 0 and not n_skip else ("skip" if r.returncode == 0 else "look")
        note = f"  ({'; '.join(why)[:200]})" if why else ""
        print(f"  {state} {name:14s} {time.time() - t:5.1f}s{note}  [optional, not part of the gate]")
        if r.returncode != 0:
            print("       " + (r.stdout + r.stderr).strip().replace("\n", "\n       ")[-1500:])


def _arg(flag):
    return sys.argv[sys.argv.index(flag) + 1] if flag in sys.argv[:-1] else None


if __name__ == "__main__":
    sys.exit(0 if run(quick="--quick" in sys.argv, strict="--strict" in sys.argv,
                      today=_arg("--today"), online="--online" in sys.argv, timeout=_arg("--timeout"),
                      clean="--quick" not in sys.argv) else 1)
