#!/usr/bin/env python3
# Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
"""Daily health check for Red Dragons Live (runs on GitHub's servers, see health.yml).

Sends a push alert to the same ntfy channel as the goal alerts, ONLY when something is wrong:
  - the site hasn't been rebuilt in 30 hours (the cloud job and the Mac have both stopped),
  - a build found less than it should (a school changed its page, a source stopped answering),
  - the game-alert job has been failing.
If the alert channel itself can't be reached, the job fails instead (GitHub emails about failed runs).
On a Cortland game day it also sends one morning message: ready for tonight, or what isn't.
"""
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOPIC = os.environ.get("NTFY_TOPIC", "")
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


def alert_runs():
    """Conclusions of the game-alert job's runs in the last day (needs actions: read)."""
    if not (REPO and TOKEN):
        return []
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/actions/workflows/alerts.yml/runs?per_page=40",
                                 headers={"Authorization": f"Bearer {TOKEN}", "Accept": "application/vnd.github+json"})
    try:
        runs = json.load(urllib.request.urlopen(req, timeout=20)).get("workflow_runs", [])
    except Exception as e:
        print(f"couldn't read the alert job's runs: {e}")
        return []
    now = datetime.now(timezone.utc)
    return [r.get("conclusion") for r in runs
            if (now - datetime.fromisoformat(r["created_at"].replace("Z", "+00:00"))).total_seconds() < 86400]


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
    runs = alert_runs()
    failed = sum(1 for r in runs if r == "failure")
    if failed >= 2:
        problems.append(f"The game-alert job failed {failed} times in the last day.")
    if problems:
        send("Red Dragons Live needs a look", "\n".join("• " + p for p in problems), priority=4)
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
