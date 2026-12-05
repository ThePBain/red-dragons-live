#!/usr/bin/env python3
"""Publish changes automatically: run every minute (LaunchAgent com.pbain.rink-publish). Also keeps
an eye on GitHub's scheduled jobs and starts the goal alerts on a game day if GitHub hasn't
(cloudwatch.py), and runs the health check from the Mac (cloud/health.py --mac: hourly, and through the
game-day note's window), so neither waits on GitHub's schedule.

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
SOURCES = [
    "web/*", "export_site.py", "feeds.py", "ratings.py", "cloud/*", "tools/live_odds.js",
    "games/*/shifts-*.json", "games/*/clockmap.json", "sheets/*.json", "data/ratings.json",
]
ALERT_SOURCES = ["tracker.py", "config.json", "feeds/*.json"]     # in the goal-alert tracker's folder (paths.TRACKER)


def sources():
    """Every pattern the site is built from: this copy's files, and the alert tracker's wherever this
    copy keeps it (paths.TRACKER: alerts/ here, not a fixed home folder)."""
    sys.path.insert(0, HERE)
    import paths
    tracker = paths.TRACKER if os.path.isabs(paths.TRACKER) else os.path.join(HERE, paths.TRACKER)
    return SOURCES + [os.path.join(tracker, p) for p in ALERT_SOURCES]


def signature():
    files = sorted({p for pat in sources() for p in glob.glob(pat if os.path.isabs(pat) else os.path.join(HERE, pat))
                    if os.path.isfile(p)})
    h, newest = hashlib.sha1(), 0.0
    for p in files:
        st = os.stat(p)
        h.update(f"{p}:{st.st_size}:{st.st_mtime_ns}".encode())
        newest = max(newest, st.st_mtime)
    return h.hexdigest(), newest


def notify(title, message):
    sys.path.insert(0, HERE)
    import update
    update.notify(title, message)


def health(spawn=subprocess.Popen):
    """Start the health check (cloud/health.py --mac) in the background when it's due: hourly, and every
    minute of a game's note window until the note is out. It runs on its own, so a slow network never
    holds up publishing; it takes a lock, so two never overlap."""
    sys.path.insert(0, os.path.join(HERE, "cloud"))
    import health as h
    if not h.mac_due():
        return None
    return spawn([sys.executable, os.path.join(HERE, "cloud", "health.py"), "--mac"], cwd=HERE,
                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def main():
    # GitHub's scheduled jobs: start the goal alerts on a game day if GitHub hasn't (cloudwatch.py)
    try:
        sys.path.insert(0, HERE)
        import cloudwatch
        cloudwatch.check(notify=notify)
    except Exception as e:                       # never in the way of publishing
        try:
            import cloudwatch
            cloudwatch.log(f"cloud watch failed: {e}")
        except Exception:
            pass
    try:
        health()
    except Exception as e:                       # never in the way of publishing
        try:
            import cloudwatch
            cloudwatch.log(f"health check couldn't start: {e}")
        except Exception:
            pass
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
