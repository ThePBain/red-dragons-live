#!/usr/bin/env python3
"""Every test, one command:   python3 test.py   (--quick: the ones every publish runs; --strict: a skipped
test or a missing suite fails, as it does before every publish)

  lint              python3 lint.py            unused imports, Python 3.9 compatibility, every script parses
  leak lint         python3 lint_leaks.py      team-specific words in the app's code may only go down (leaks_baseline.json)
  odds model        node test_odds.js          live odds on real games
  live feed         node test_livefeed.js      one fetch per folder, pace, stale copies, doubleheaders (web/livefeed.js)
  scorer mode       node test_scorer.js        typed-in entries give the same odds as the feed
  tagger math       node test_stats.js         shifts, ice time, possession, faceoffs
  storage           node test_store.js         the phone's saved state (web/store.js) and the move from the old keys
  feed readers      python3 test_feeds.py      all four readers agree on every saved game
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
  screens           python3 test_screens.py    every page renders in headless Chrome (RDL_TEST_SITE=<dir> for another site)
  publishing        python3 test_publish.py    publish, retry, rollback, hold, sync, backup, against a fake GitHub
  alert contract    python3 test_alert_contract.py  the contract between the goal alerts and the app
  brand             python3 test_brand.py      the app's name comes only from design/brand.json; the build fails closed
  icons             python3 test_icons.py      the app icons and logo mark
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
    ("scorer mode", [NODE, "test_scorer.js"], HERE, True),
    ("tagger math", [NODE, "test_stats.js"], HERE, True),
    ("storage", [NODE, "test_store.js"], HERE, True),
    ("feed readers", [PY, "test_feeds.py"], HERE, True),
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
    ("goal alerts", [PY39, "test_tracker.py"], ALERT_TESTS, True),  # goal alerts are published with the site
]


UNITTEST = {"test_publish.py", "test_feeds.py", "test_standings.py", "test_ncaa.py", "test_registry.py", "test_games.py",
            "test_league_pages.py",
            "test_tools.py", "test_screens.py", "test_tracker.py",
            "test_design_colors.py", "test_design_tokens.py", "test_alert_contract.py", "test_brand.py",
            "test_icons.py"}


def skipped(out):
    """How many tests a suite skipped, and why (unittest's "OK (skipped=2)" and its verbose reasons)."""
    n = sum(int(x) for x in re.findall(r"skipped=(\d+)", out))
    why = sorted(set(re.findall(r"skipped '([^']*)'", out)))
    return n, why


def run(quick=False, strict=False):
    """strict (every publish): a skipped test or a missing suite is a failure, not a pass. Something
    the publish depends on that couldn't be checked hasn't been checked."""
    failed = []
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
        r = subprocess.run(cmd + verbose, cwd=cwd, capture_output=True, text=True)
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
    return not failed


if __name__ == "__main__":
    sys.exit(0 if run(quick="--quick" in sys.argv, strict="--strict" in sys.argv) else 1)
