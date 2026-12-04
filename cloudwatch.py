#!/usr/bin/env python3
"""The Mac keeps an eye on GitHub's scheduled jobs (watch.py calls check() every minute).

GitHub starts the goal-alert job every 15 minutes and the season job six times a day, but its
schedule can stop: after GitHub's Actions incident on Dec 2, 2026 none of our scheduled runs started
for most of a day. So, from the Mac:
  - On a Cortland game day, from 90 minutes before puck drop (the alert job waits up to 75 minutes for
    its window, which opens 20 minutes before) until 5 hours after, if no "Game alerts" run is queued
    or running, start one, the same way the season job does (gh workflow run alerts.yml). At most once
    every 20 minutes. It asks GitHub every 5 minutes; when GitHub can't be read it asks again the next
    minute and starts nothing until it can.
  - Once an hour, check when GitHub last started each scheduled job. If one has been quiet far longer
    than its schedule allows, send one message (and one more only after it has recovered and stopped
    again).
Never stops watch.py: every problem is logged (update.log) and skipped.
"""
import json
import os
import shutil
import subprocess
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = "ThePBain/red-dragons-live"
STATE = os.path.join(HERE, ".cloudwatch-state.json")
SEASON = os.path.join(HERE, "site", "data", "season.json")
LOG = os.path.join(HERE, "update.log")

LEAD = timedelta(minutes=90)        # start the alert job this long before puck drop
AFTER = timedelta(hours=5)          # the alert job's own window closes 5 h after the start
GAP = timedelta(minutes=20)         # never start alert jobs more often than this
ASK_EVERY = timedelta(minutes=5)    # during a game, ask GitHub this often whether the alert job is on
ACTIVE = {"queued", "in_progress", "waiting", "pending", "requested"}
# how long each scheduled job may go without starting before it counts as stopped
QUIET = {"season.yml": timedelta(hours=13),     # 6 runs a day; the longest gap is 11:45 PM -> 6:38 AM
         "alerts.yml": timedelta(hours=3)}      # every 15 minutes
NAMES = {"season.yml": "season update", "alerts.yml": "goal-alert"}
SILENCE_EVERY = timedelta(hours=1)


def log(msg):
    try:
        with open(LOG, "a") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")
    except OSError:
        pass


def _gh():
    return shutil.which("gh") or next((p for p in ("/opt/homebrew/bin/gh", "/usr/local/bin/gh") if os.path.exists(p)), None)


def gh(args, run=subprocess.run, timeout=60):
    """(ok, stdout) from the GitHub command line, or (False, why)."""
    exe = _gh()
    if not exe:
        return False, "gh isn't installed"
    try:
        r = run([exe] + args, capture_output=True, text=True, timeout=timeout)
    except Exception as e:
        return False, str(e)
    return (r.returncode == 0, r.stdout if r.returncode == 0 else (r.stderr or "").strip()[:200])


def _when(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def todays_game(season, now):
    """The Cortland game whose alert time covers `now` (aware datetime), else None."""
    for g in (season or {}).get("games") or []:
        if not g.get("start") or g.get("final") or g.get("tbd") or g.get("status") == "postponed":
            continue
        start = _when(g["start"])
        if start - LEAD <= now <= start + AFTER:
            return g
    return None


def runs(workflow, run=subprocess.run, n=20, timeout=60):
    ok, out = gh(["run", "list", "-R", REPO, "-w", workflow, "-L", str(n), "--json", "status,createdAt,event"], run, timeout)
    if not ok:
        return None, out
    try:
        return json.loads(out or "[]"), ""
    except ValueError as e:
        return None, f"unreadable answer ({e})"


def start_alerts(now, season, state, run=subprocess.run):
    """Start a goal-alert pass if today's game needs one and none is going. Returns what happened."""
    g = todays_game(season, now)
    if not g:
        return "no game"
    last = state.get("alerts_started")
    if last and now - _when(last) < GAP:
        return "started recently"
    asked = state.get("alerts_checked")
    if asked and now - _when(asked) < ASK_EVERY:
        return "checked recently"
    # a short wait: a failed read is asked again next minute, so a hung GitHub mustn't hold up watch.py's
    # publishing for a full minute every minute of the game
    found, why = runs("alerts.yml", run, timeout=20)
    if found is None:
        # a failed read says nothing about the alert job, so it doesn't count as this 5-minute look: the
        # next minute asks again, and nothing is started until a read works
        log(f"alert backup: couldn't ask GitHub about the alert job ({why}); asking again next minute")
        return "unknown"
    state["alerts_checked"] = now.isoformat()
    if any(r.get("status") in ACTIVE for r in found):
        return "running"
    ok, out = gh(["workflow", "run", "alerts.yml", "-R", REPO, "--ref", "main"], run)
    if not ok:
        log(f"alert backup: couldn't start the alert job ({out})")
        return "failed"
    state["alerts_started"] = now.isoformat()
    log(f"alert backup: no goal-alert job was running for {g.get('team') or g.get('opponent')} "
        f"({g['start'][11:16]}), so the Mac started one")
    return "started"


def silence(latest, now):
    """[(workflow, hours quiet)] for scheduled jobs quiet longer than QUIET allows. `latest`:
    {workflow: newest run's creation time (aware datetime) or None}."""
    out = []
    for wf, limit in QUIET.items():
        t = latest.get(wf)
        if t is not None and now - t > limit:
            out.append((wf, (now - t).total_seconds() / 3600))
    return out


def check_silence(now, state, run=subprocess.run, notify=None):
    last = state.get("silence_checked")
    if last and now - _when(last) < SILENCE_EVERY:
        return None
    state["silence_checked"] = now.isoformat()
    latest = {}
    for wf in QUIET:
        found, why = runs(wf, run, n=30)
        if found is None:
            log(f"schedule check: couldn't read {wf} runs ({why})")
            return None
        # only runs GitHub's schedule started count (ones started by hand or by the Mac would hide a
        # stopped schedule); none among the recent runs: quiet since at least the oldest of them
        times = [_when(r["createdAt"]) for r in found if r.get("createdAt")]
        sched = [_when(r["createdAt"]) for r in found if r.get("createdAt") and r.get("event") == "schedule"]
        latest[wf] = max(sched) if sched else (min(times) if times else None)
    quiet = silence(latest, now)
    told = set(state.get("silence_told") or [])
    new = [(wf, h) for wf, h in quiet if wf not in told]
    if new:
        msg = "; ".join(f"the {NAMES[wf]} job hasn't started in {h:.0f} hours" for wf, h in new)
        log(f"schedule check: {msg}")
        if notify:
            notify("Red Dragons Live: GitHub's schedule has stopped",
                   msg[0].upper() + msg[1:] + ". On game days the Mac starts the goal alerts itself; "
                   "pushing any change to the workflow files usually wakes the schedule up.")
    state["silence_told"] = sorted(wf for wf, _ in quiet)     # recovered jobs can be reported again
    return quiet


def check(now=None, run=subprocess.run, notify=None, season_path=None, state_path=None):
    now = now or datetime.now(timezone.utc)
    state_path = state_path or STATE
    try:
        state = json.load(open(state_path))
    except (OSError, ValueError):
        state = {}
    try:
        season = json.load(open(season_path or SEASON))
    except (OSError, ValueError):
        season = None
    result = {"alerts": start_alerts(now, season, state, run)}
    result["silence"] = check_silence(now, state, run, notify)
    with open(state_path, "w") as f:
        json.dump(state, f)
    return result
