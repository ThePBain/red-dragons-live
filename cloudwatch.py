#!/usr/bin/env python3
"""The Mac keeps an eye on GitHub's scheduled jobs (watch.py calls check() every minute).

GitHub starts the goal-alert job every 15 minutes and the season job six times a day, but its
schedule can stop: after GitHub's Actions incident on Dec 2, 2026 none of our scheduled runs started
for most of a day. On a game day the alert runs start each other (alerts/README.md), so what's needed
is a first run, and a new one if a hand-over fails. So, from the Mac:
  - From 90 minutes before a game's puck drop (the alert job's window opens 20 minutes before) until
    5 hours after, if no game-day "Game alerts" run is queued or running (a test, dry or check run
    doesn't count: it never starts the next run), start one, the same way the season
    job does (gh workflow run alerts.yml). The games: the build team's (season.json), and, while app
    alerts are on (season.json has "push"), every game of a team that phones signed up for
    (scoreboard.json; the list of those teams comes from the database's push_teams, read with the
    app's public key every 30 minutes; when it can't be read, every game counts). At most once every
    20 minutes. It asks GitHub every 5 minutes; when GitHub can't be read it asks again the next
    minute and starts nothing until it can.
  - Once an hour, check when GitHub last started each scheduled job. If one has been quiet far longer
    than its schedule allows, send one message (and one more only after it has recovered and stopped
    again).
Never stops watch.py: every problem is logged (update.log) and skipped.
"""
import json
import os
import re
import shutil
import subprocess
import urllib.request
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
import league  # noqa: E402
import paths  # noqa: E402


def _repo():
    """owner/name of this copy's GitHub repository: GitHub's own setting, else this copy's origin (so
    nothing here names one repository). "" if neither is known."""
    r = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if r:
        return r
    try:
        url = subprocess.run(["git", "-C", HERE, "remote", "get-url", "origin"], capture_output=True, text=True,
                             timeout=10).stdout.strip()
    except Exception:
        url = ""
    m = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?/?$", url)
    return m.group(1) if m else ""


REPO = _repo()
STATE = os.path.join(HERE, ".cloudwatch-state.json")
SEASON = paths.site_data(os.path.join(HERE, "site"), "season.json", league=league.DEFAULT)
SCOREBOARD = paths.site_data(os.path.join(HERE, "site"), "scoreboard.json", league=league.DEFAULT)
SUPABASE = os.path.join(HERE, "supabase.json")      # the app's public database address and key
LOG = os.path.join(HERE, "update.log")

LEAD = timedelta(minutes=90)        # start the alert job this long before puck drop
AFTER = timedelta(hours=5)          # the alert job's own window closes 5 h after the start
GAP = timedelta(minutes=20)         # never start alert jobs more often than this
ASK_EVERY = timedelta(minutes=5)    # during a game, ask GitHub this often whether the alert job is on
ACTIVE = {"queued", "in_progress", "waiting", "pending", "requested"}
NOT_A_GAME_RUN = re.compile(r"\(\s*(test|dry|check)\s*\)\s*$", re.I)     # alerts.yml's run names: "Game alerts (test)"
# how long each scheduled job may go without starting before it counts as stopped
QUIET = {"season.yml": timedelta(hours=13),     # 6 runs a day; the longest gap is 11:45 PM -> 6:38 AM
         "alerts.yml": timedelta(hours=3)}      # every 15 minutes
NAMES = {"season.yml": "season update", "alerts.yml": "goal-alert"}
SILENCE_EVERY = timedelta(hours=1)
TEAMS_EVERY = timedelta(minutes=30)  # re-read which teams have app alerts on this often


def log(msg):
    try:
        with open(LOG, "a") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")
    except OSError:
        pass


def _gh():
    return shutil.which("gh") or next((p for p in ("/opt/homebrew/bin/gh", "/usr/local/bin/gh") if os.path.exists(p)), None)


def gh(args, run=subprocess.run, timeout=60):
    """(ok, stdout) from the GitHub command line, or (False, why). Runs in this copy's folder: when REPO is
    unknown ("-R" left empty), gh works out this copy's own repository from its git remotes, and with no
    GitHub remote it fails before asking GitHub anything, so it never reaches another repository."""
    exe = _gh()
    if not exe:
        return False, "gh isn't installed"
    try:
        r = run([exe] + args, capture_output=True, text=True, timeout=timeout, cwd=HERE)
    except Exception as e:
        return False, str(e)
    return (r.returncode == 0, r.stdout if r.returncode == 0 else (r.stderr or "").strip()[:200])


def _when(s):
    t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)      # scoreboard.json's starts are UTC


def todays_game(season, now, board=None, teams=None):
    """The game whose alert time covers `now` (aware datetime), else None: the build team's (season.json), then
    any game in `board` (scoreboard.json) of a team in `teams` (teams=None: any game at all)."""
    for g in (season or {}).get("games") or []:
        if not g.get("start") or g.get("final") or g.get("tbd") or g.get("status") == "postponed":
            continue
        start = _when(g["start"])
        if start - LEAD <= now <= start + AFTER:
            return g
    board = board or {}
    for part in (board.get("prev") or {}, board, board.get("next") or {}):
        for x in part.get("games") or []:
            if not isinstance(x, dict) or not x.get("start") or x.get("final"):
                continue
            if teams is not None and not ({x.get("home_id"), x.get("away_id")} & set(teams)):
                continue
            try:
                start = _when(x["start"])
            except ValueError:
                continue
            if start - LEAD <= now <= start + AFTER:
                return {"team": f"{x.get('away_name') or x.get('away')} at {x.get('home_name') or x.get('home')}",
                        "start": start.astimezone().isoformat()}          # the Mac's own time, for the log
    return None


def _push_teams(url, key, timeout=10):
    req = urllib.request.Request(url.rstrip("/") + "/rest/v1/rpc/push_teams", data=b"{}", method="POST",
                                 headers={"apikey": key, "Authorization": f"Bearer {key}",
                                          "Content-Type": "application/json", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"[]")


def subscribed_teams(state, now, fetch=None, config_path=None):
    """Teams with app alerts on (supabase/004's push_teams, open to the app's public key), read at most every
    30 minutes; None when the list can't be read (then every game counts, so a needed run is never missed)."""
    last = state.get("push_teams_at")
    if last and now - _when(last) < TEAMS_EVERY:
        return state.get("push_teams")
    state["push_teams_at"] = now.isoformat()
    try:
        with open(config_path or SUPABASE) as f:
            cfg = json.load(f)
        rows = (fetch or _push_teams)(cfg["url"], cfg["publishable_key"])
        state["push_teams"] = sorted({r["team"] for r in rows if isinstance(r, dict) and r.get("team")})
    except Exception as e:
        log(f"alert backup: couldn't read which teams have app alerts ({str(e)[:120]}); every game counts for now")
        state["push_teams"] = None
    return state["push_teams"]


def runs(workflow, run=subprocess.run, n=20, timeout=60):
    ok, out = gh(["run", "list", "-R", REPO, "-w", workflow, "-L", str(n), "--json", "status,createdAt,event,displayTitle"], run, timeout)
    if not ok:
        return None, out
    try:
        return json.loads(out or "[]"), ""
    except ValueError as e:
        return None, f"unreadable answer ({e})"


def start_alerts(now, season, state, run=subprocess.run, board=None, teams=None):
    """Start a goal-alert run if a game today needs one and none is going. Returns what happened."""
    g = todays_game(season, now, board, teams)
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
    if any(r.get("status") in ACTIVE and not NOT_A_GAME_RUN.search(str(r.get("displayTitle") or "")) for r in found):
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
            notify("GitHub's schedule has stopped",
                   msg[0].upper() + msg[1:] + ". On game days the Mac starts the goal alerts itself and each alert "
                   "run starts the next; pushing any change to the workflow files usually wakes the schedule up.")
    state["silence_told"] = sorted(wf for wf, _ in quiet)     # recovered jobs can be reported again
    return quiet


def _load(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def check(now=None, run=subprocess.run, notify=None, season_path=None, state_path=None, board_path=None,
          fetch=None, supabase_path=None):
    now = now or datetime.now(timezone.utc)
    state_path = state_path or STATE
    state = _load(state_path) or {}
    season = _load(season_path or SEASON)
    board = teams = None
    if (season or {}).get("push"):          # app alerts are on: the games of every team phones signed up for
        board = _load(board_path or SCOREBOARD)
        teams = subscribed_teams(state, now, fetch, supabase_path)
    result = {"alerts": start_alerts(now, season, state, run, board, teams)}
    result["silence"] = check_silence(now, state, run, notify)
    with open(state_path, "w") as f:
        json.dump(state, f)
    return result
