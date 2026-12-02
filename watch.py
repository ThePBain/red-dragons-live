#!/usr/bin/env python3
# Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
"""Publish changes automatically: run every minute (LaunchAgent com.pbain.rink-publish).

If anything the site is built from changed (app code, your tags, stat sheets, ratings, the
alert tracker) and nothing has changed for SETTLE seconds, rebuild and push the site.
Phones pick the new version up by themselves (the app checks version.json).
"""
import glob
import hashlib
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, ".publish-state.json")
SETTLE = 15
HOME = os.path.expanduser("~")
SOURCES = [
    "web/*", "export_site.py", "feeds.py", "ratings.py", "cloud/*", "tools/live_odds.js",
    "games/*/shifts-*.json", "games/*/clockmap.json", "sheets/*.json", "data/ratings.json",
    HOME + "/cortland-tracker/tracker.py", HOME + "/cortland-tracker/config.json", HOME + "/cortland-tracker/feeds/*.json",
]


def signature():
    files = sorted({p for pat in SOURCES for p in glob.glob(pat if pat.startswith("/") else os.path.join(HERE, pat))
                    if os.path.isfile(p)})
    h, newest = hashlib.sha1(), 0.0
    for p in files:
        st = os.stat(p)
        h.update(f"{p}:{st.st_size}:{st.st_mtime_ns}".encode())
        newest = max(newest, st.st_mtime)
    return h.hexdigest(), newest


def main():
    lock = os.path.join(HERE, ".update.lock")
    if os.path.exists(lock):
        sys.path.insert(0, HERE)
        import update
        if not update.lock_is_stale(lock):
            return                               # a full update is running; it publishes too
    sig, newest = signature()
    state = {}
    try:
        state = json.load(open(STATE))
    except (OSError, ValueError):
        pass
    if state.get("sig") == sig:
        return
    if time.time() - newest < SETTLE:
        return                                   # still being edited; next minute
    r = subprocess.run([sys.executable, os.path.join(HERE, "update.py"), "--quick"], cwd=HERE)
    if r.returncode == 0:
        # the signature from BEFORE the build: anything saved during it still counts as new
        json.dump({"sig": sig, "at": time.time()}, open(STATE, "w"))


if __name__ == "__main__":
    main()
