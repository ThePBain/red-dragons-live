#!/usr/bin/env python3
# Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
"""Every test in both projects, one command:   python3 ~/rink-tracker/test.py   (--quick: the fast ones)

  odds model        node test_odds.js          live odds on real games
  tagger math       node test_stats.js         shifts, ice time, possession, faceoffs
  feed readers      python3 test_feeds.py      all four readers agree on every saved game
  clock sync        python3 test_clocksync.py  score-bug clock cleaning on synthetic games
  goal alerts       test_tracker.py            ~/cortland-tracker (or ./cortland-tracker), under the Mac's Python 3.9
  lint              python3 lint.py            unused imports, Python 3.9 compatibility, every script parses
  site data         python3 check_site.py      the built data has the shape and sense the app expects
  tools             python3 test_tools.py      prediction log, publish comparison, health message
"""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
import paths
TRACKER = paths.TRACKER
if not os.path.exists(os.path.join(TRACKER, "test_tracker.py")):
    TRACKER = os.path.join(HERE, "cortland-tracker")    # the copy in the CS50 submission zip
PY39 = "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else sys.executable
NODE = next((p for p in ("/usr/local/bin/node", "/opt/homebrew/bin/node") if os.path.exists(p)), "node")
PY = sys.executable

SUITES = [   # (name, command, cwd, quick?)
    ("lint", [PY, "lint.py"], HERE, True),
    ("odds model", [NODE, "test_odds.js"], HERE, True),
    ("tagger math", [NODE, "test_stats.js"], HERE, True),
    ("feed readers", [PY, "test_feeds.py"], HERE, True),
    ("clock sync", [PY, "test_clocksync.py"], HERE, False),
    ("standings", [PY, "test_standings.py"], HERE, True),
    ("NCAA projection", [PY, "-W", "ignore", "test_ncaa.py"], HERE, True),
    ("site data", [PY, "check_site.py"], HERE, True),
    ("tools", [PY, "-W", "ignore", "test_tools.py"], HERE, True),
    ("screens", [PY, "test_screens.py"], HERE, True),
    ("goal alerts", [PY39, "test_tracker.py"], TRACKER, False),
]


def run(quick=False):
    failed = []
    for name, cmd, cwd, is_quick in SUITES:
        if quick and not is_quick:
            continue
        if not os.path.exists(os.path.join(cwd, cmd[-1])) and not cmd[-1].startswith("web/"):
            print(f"  skip {name:14s} (not here)")
            continue
        t = time.time()
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
        ok = r.returncode == 0
        print(f"  {'ok  ' if ok else 'FAIL'} {name:14s} {time.time() - t:5.1f}s")
        if not ok:
            failed.append(name)
            print("       " + (r.stdout + r.stderr).strip().replace("\n", "\n       ")[-1500:])
    print("all passed" if not failed else f"FAILED: {', '.join(failed)}")
    return not failed


if __name__ == "__main__":
    sys.exit(0 if run(quick="--quick" in sys.argv) else 1)
