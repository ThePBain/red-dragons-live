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
"""
import os
import re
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

SUITES = [   # (name, command, cwd, quick?)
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
]
# checks that read today's real data (saved schedule pages, the box-score cache) and may need the network:
# useful to look at, never part of the gate (a date, a season turnover or one school's site being down
# must not stop a publish)
ONLINE = [
    ("standings (live data)", [PY, "test_standings_live.py"], HERE),
]
GUARD = os.path.join(HERE, "testenv")


def test_env(today=None, offline=True):
    """The environment every suite runs in: the network blocked (testenv/sitecustomize.py for Python,
    testenv/guard.js for node) and, to prove a suite doesn't depend on the date, a fixed day."""
    env = dict(os.environ)
    env["PYTHONPATH"] = GUARD + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["NODE_OPTIONS"] = f'--require "{os.path.join(GUARD, "guard.js")}" ' + env.get("NODE_OPTIONS", "")
    env.pop("RDL_TEST_OFFLINE", None)
    env.pop("RDL_TEST_TODAY", None)
    if offline:
        env["RDL_TEST_OFFLINE"] = "1"
    if today:
        env["RDL_TEST_TODAY"] = today
    return env


UNITTEST = {"test_publish.py", "test_feeds.py", "test_scoreboard.py", "test_standings.py", "test_ncaa.py", "test_registry.py", "test_games.py",
            "test_league_pages.py",
            "test_tools.py", "test_screens.py", "test_tracker.py",
            "test_design_colors.py", "test_design_tokens.py", "test_alert_contract.py", "test_brand.py",
            "test_icons.py", "test_cloud_health.py", "test_preview_publish.py", "test_update_rollback.py", "test_watch.py",
            "test_update_messages.py"}


def skipped(out):
    """How many tests a suite skipped, and why (unittest's "OK (skipped=2)" and its verbose reasons)."""
    n = sum(int(x) for x in re.findall(r"skipped=(\d+)", out))
    why = sorted(set(re.findall(r"skipped '([^']*)'", out)))
    return n, why


def run(quick=False, strict=False, today=None, online=False):
    """strict (every publish): a skipped test or a missing suite is a failure, not a pass. Something
    the publish depends on that couldn't be checked hasn't been checked. Every suite runs offline (see
    test_env); online adds the optional live-data checks after them, which never fail the run."""
    failed = []
    env = test_env(today)
    for name, cmd, cwd, is_quick in SUITES:
        if quick and not is_quick:
            continue
        if not os.path.exists(os.path.join(cwd, cmd[-1])):
            print(f"  {'FAIL' if strict else 'skip'} {name:14s} (not here: {os.path.join(cwd, cmd[-1])})")
            if strict:
                failed.append(name)
            continue
        t = time.time()
        verbose = ["-v"] if cmd[-1] in UNITTEST else []        # so skipped tests say why
        r = subprocess.run(cmd + verbose, cwd=cwd, capture_output=True, text=True, env=env)
        out = r.stdout + r.stderr
        n_skip, why = skipped(out)
        ok = r.returncode == 0 and not (strict and n_skip)
        note = f"  ({n_skip} skipped{': ' + '; '.join(why)[:200] if why else ''})" if n_skip else ""
        print(f"  {'ok  ' if ok else 'FAIL'} {name:14s} {time.time() - t:5.1f}s{note}")
        if not ok:
            failed.append(name)
            if r.returncode != 0:
                print("       " + out.strip().replace("\n", "\n       ")[-1500:])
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
                      today=_arg("--today"), online="--online" in sys.argv) else 1)
