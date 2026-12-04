#!/usr/bin/env python3
"""Daily health check for the published app (runs on GitHub's servers, see health.yml).

Sends a push alert to the private ops ntfy channel (NTFY_OPS_TOPIC; the goal-alert channel until that
secret exists), ONLY when something is wrong:
  - the site hasn't been rebuilt in 30 hours (the cloud job and the Mac have both stopped),
  - a build found less than it should (a school changed its page, a source stopped answering),
  - the game-alert job or the season job has been failing, or GitHub has stopped starting them,
  - GitHub Pages is serving an older site than the one published (a stuck deploy).
If the alert channel itself can't be reached, the job fails instead (GitHub emails about failed runs).
On a game day of the build's team (focus.json) it also sends one morning message: ready for tonight, or
what isn't. Messages name the app as the published site does (its manifest, from design/brand.json).
"""
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOPIC = os.environ.get("NTFY_OPS_TOPIC", "").strip() or os.environ.get("NTFY_TOPIC", "")   # ops channel first
REPO = os.environ.get("GITHUB_REPOSITORY", "")
TOKEN = os.environ.get("GITHUB_TOKEN", "")


def load(p, default=None):
    try:
        with open(os.path.join(ROOT, p)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def send(title, message, priority=3, tags=("warning",)):
    if not TOPIC or os.environ.get("DRY_RUN"):
        print(f"[would send] {title}\n{message}")
        return
    req = urllib.request.Request(f"https://ntfy.sh/{TOPIC}", data=message.encode(), method="POST",
                                 headers={"Title": title, "Priority": str(priority), "Tags": ",".join(tags),
                                          "Click": "https://thepbain.github.io/red-dragons-live/"})
    urllib.request.urlopen(req, timeout=20).read()


SITE_URL = "https://thepbain.github.io/red-dragons-live/"


def app_name():
    """The app's name as the published site shows it (manifest.json, filled in from design/brand.json at
    build), so these messages never carry an old name; "The app" if the manifest can't be read."""
    name = (load("manifest.json", {}) or {}).get("name")
    return name.strip() if isinstance(name, str) and name.strip() and "%BRAND_" not in name else "The app"


def alert_runs(workflow="alerts.yml"):
    """Conclusions of a workflow's runs in the last day (needs actions: read)."""
    if not (REPO and TOKEN):
        return []
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/actions/workflows/{workflow}/runs?per_page=40",
                                 headers={"Authorization": f"Bearer {TOKEN}", "Accept": "application/vnd.github+json"})
    try:
        runs = json.load(urllib.request.urlopen(req, timeout=20)).get("workflow_runs", [])
    except Exception as e:
        print(f"couldn't read the {workflow} runs: {e}")
        return []
    now = datetime.now(timezone.utc)
    return [r.get("conclusion") for r in runs
            if (now - datetime.fromisoformat(r["created_at"].replace("Z", "+00:00"))).total_seconds() < 86400]


# how long each scheduled job may go without GitHub starting it (the Mac checks the same, cloudwatch.py)
QUIET_HOURS = {"season.yml": ("season update", 13), "alerts.yml": ("goal-alert", 3)}


def schedule_quiet(workflow, now=None):
    """Hours since GitHub's schedule last started `workflow`, or None if unknown. Runs started by hand
    don't count; with none among the recent runs, at least as long as the oldest one listed."""
    if not (REPO and TOKEN):
        return None
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/actions/workflows/{workflow}/runs?per_page=30",
                                 headers={"Authorization": f"Bearer {TOKEN}", "Accept": "application/vnd.github+json"})
    try:
        runs = json.load(urllib.request.urlopen(req, timeout=20)).get("workflow_runs", [])
    except Exception as e:
        print(f"couldn't read the {workflow} runs: {e}")
        return None
    return quiet_hours(runs, now)


def quiet_hours(runs, now=None):
    now = now or datetime.now(timezone.utc)
    when = lambda r: datetime.fromisoformat(r["created_at"].replace("Z", "+00:00"))
    sched = [when(r) for r in runs if r.get("event") == "schedule" and r.get("created_at")]
    times = [when(r) for r in runs if r.get("created_at")]
    t = max(sched) if sched else (min(times) if times else None)
    return None if t is None else (now - t).total_seconds() / 3600


def channel_ok():
    """Is the alert channel answering? Reads the topic's recent messages (sends nothing). If ntfy
    can't be reached, this job fails instead, and GitHub emails the repo owner about a failed run."""
    if not TOPIC or os.environ.get("DRY_RUN"):
        return True
    try:
        urllib.request.urlopen(f"https://ntfy.sh/{TOPIC}/json?poll=1&since=1m", timeout=20).read()
        return True
    except Exception as e:
        print(f"the alert channel (ntfy) isn't answering: {e}")
        return False


def live_version_problem(published, published_at):
    """None if the live site is the published one. Pages normally deploys within a few minutes, so a
    difference only counts once the published commit is over 30 minutes old."""
    import time
    try:
        live = json.load(urllib.request.urlopen(f"{SITE_URL}version.json?check={int(time.time())}", timeout=20))
    except Exception as e:
        return f"The live site didn't answer ({e})."
    if live.get("v") == published.get("v"):
        return None
    if published_at and time.time() - published_at < 1800:
        return None
    return (f"GitHub Pages is serving an older site (built {live.get('built')}) than the one published "
            f"(built {published.get('built')}): the Pages deploy may be stuck.")


def published_time():
    """When the checked-out gh-pages commit was made (seconds), or None."""
    import subprocess
    r = subprocess.run(["git", "-C", ROOT, "log", "-1", "--format=%ct"], capture_output=True, text=True)
    return int(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else None


def main():
    problems = []
    if not channel_ok():
        sys.exit(1)
    v = load("version.json", {})
    built = v.get("built")
    if built:
        hours = (datetime.now() - datetime.fromisoformat(built)).total_seconds() / 3600
        if hours > 30:
            problems.append(f"The site hasn't been rebuilt in {hours:.0f} hours (cloud job and Mac both quiet).")
    h = load("data/health.json", {})
    for c in h.get("checks", []):
        if not c["ok"] and not c["name"].startswith("Today's game"):
            problems.append(f"{c['name']}: {c['detail']}")
    for wf, what in (("alerts.yml", "game-alert"), ("season.yml", "season update")):
        failed = sum(1 for r in alert_runs(wf) if r == "failure")
        if failed >= 2:
            problems.append(f"The {what} job failed {failed} times in the last day (Actions tab has the logs).")
    for wf, (what, limit) in QUIET_HOURS.items():
        quiet = schedule_quiet(wf)
        if quiet is not None and quiet > limit:
            problems.append(f"GitHub hasn't started the {what} job on its schedule in {quiet:.0f} hours (its schedule "
                            f"may have stopped; pushing a change to .github/workflows/{wf} usually restarts it).")
    if v and not os.environ.get("DRY_RUN"):
        p = live_version_problem(v, published_time())
        if p:
            problems.append(p)
    if problems:
        send(f"{app_name()} needs a look", "\n".join("• " + p for p in problems), priority=4)
    g = h.get("today_game")
    if g:
        game_checks = [c for c in h.get("checks", []) if c["name"].startswith("Today's game")]
        bad = [c for c in game_checks if not c["ok"]]
        hh, mm = int(g["start"][11:13]), g["start"][14:16]
        when = f"{(hh - 1) % 12 + 1}:{mm} {'PM' if hh >= 12 else 'AM'}"
        if bad:
            send(f"Game day: {g['opponent']} at {when}, not ready",
                 "\n".join(f"• {c['name'].replace(chr(39) + 's game: ', ' ')}: {c['detail']}" for c in bad), priority=4)
        else:
            send(f"Game day: {g['opponent']} at {when}", "Live stats feed found, odds ready, alerts on.",
                 priority=2, tags=("ice_hockey",))
    print("problems:", problems or "none")


if __name__ == "__main__":
    main()
