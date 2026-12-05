#!/usr/bin/env python3
"""Health check for the published app. One set of rules, run three ways so it never depends on GitHub's
schedule alone:

  python3 alerts/health.py              on GitHub once a day (health.yml), from the published site (gh-pages)
  python3 alerts/health.py --game-day   on GitHub on game days: every 20 minutes through the afternoon and
                                        evening (health.yml), and beside each goal-alert run's tracker
                                        (alerts.yml, with --wait: it looks each minute while the tracker runs)
  python3 cloud/health.py --mac         from the Mac: watch.py starts it every minute; it does a full check
                                        once an hour and reads the published site over the web, as phones do

It sends a push to the private ops ntfy channel (NTFY_OPS_TOPIC; on the Mac, ntfy_ops_topic in the alert
settings; the goal-alert channel until one exists), ONLY when something is wrong:
  - the site hasn't been rebuilt in 30 hours (the cloud job and the Mac have both stopped),
  - a build found less than it should (a school changed its page, a source stopped answering),
  - the game-alert job or the season job has been failing, or GitHub has stopped starting a scheduled job,
  - GitHub Pages is serving an older site than the one published (a stuck deploy), or the site is on hold,
  - phones hit a script error (only once error reports are set up: supabase/005_client_errors.sql).
Noise: a problem goes out the first time it's seen. While it stays the same it isn't repeated, except for a
weekly reminder; a new or changed problem goes out at once. The checks on GitHub and on the Mac each read
the channel's last 12 hours first, and read it again just before sending, so one of them telling you
counts for both. A problem you know about and can't fix goes in ops/known-problems.txt (on main), and
isn't told again.

On a game day of the build's team it sends one note 90 to 60 minutes before puck drop: ready (live stats
feed found, win chances ready, an alert run's tracker waiting for the game) or what isn't. It never sends
"ready" after puck drop: if no check could run before the game, it says so instead. If the alert channel
itself can't be reached, the daily GitHub job fails (GitHub emails about failed runs). Messages name the
app as the published site does (its manifest, from design/brand.json) and the team as the published
schedule does.
"""
import base64
import copy
import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOPIC = os.environ.get("NTFY_OPS_TOPIC", "").strip() or os.environ.get("NTFY_TOPIC", "")   # ops channel first
NTFY = "https://ntfy.sh"
TOKEN = os.environ.get("GITHUB_TOKEN", "")
MODE = "cloud"            # "cloud": GitHub, the published site checked out at ROOT; "mac": reads the live site

REMIND = {"mac": timedelta(days=7), "cloud": timedelta(days=8)}   # the Mac reminds first; GitHub a day later if it's off
HISTORY = "12h"                     # how far back ntfy.sh keeps a channel's messages
LEAD = timedelta(minutes=90)        # the game-day note goes out from 90 minutes before puck drop...
PLANNED = timedelta(minutes=60)     # ...and by 60 minutes before (a problem found earlier waits to here to clear)
LATE_FOR = timedelta(hours=3)       # after puck drop, "no check before the game" is still said up to this long
MAC_EVERY = timedelta(hours=1)      # the Mac's full check
QUIET_HOURS = {"season.yml": ("season update", 13), "alerts.yml": ("goal-alert", 3), "health.yml": ("daily health check", 30)}
MAC_SKIPS_QUIET = ("season.yml", "alerts.yml")     # on the Mac, cloudwatch.py already tells about these two
ACTIVE = ("queued", "in_progress", "waiting", "pending", "requested")
# an alert run counts as on only by its tracker (alerts.yml job "alerts", step "Follow today's games"): with
# nothing to follow the tracker stops within seconds, so one still running a minute after it started is
# waiting for a game or following one. The run being "in progress" proves nothing (this note's job is in it).
TRACKER_JOB = os.environ.get("HEALTH_TRACKER_JOB", "alerts")
TRACKER_STEP = os.environ.get("HEALTH_TRACKER_STEP", "Follow today's game")      # the start of the step's name
STARTUP = timedelta(seconds=60)
POLL = 60                           # beside the tracker: look this often (seconds)...
POLL_STARTING = 15                  # ...and this often while it's starting up, so a stopped run isn't held open
# before sending, wait this long (seconds, at random) and read the channel again: if the other checker sent
# the same thing meanwhile, don't. The Mac goes first; GitHub waits longer, so the two never both send.
CLAIM = {"mac": (0, 10), "cloud": (20, 40)}
SLEEP = time.sleep
KNOWN = "ops/known-problems.txt"    # problems the owner knows about and can't fix: not told (on main)
PHONE = "Phones "                   # how every phone error report's problem starts
PHONE_LINES = 3                     # at most this many phone error lines in a message
PHONE_TEXT = 100                    # characters of a phone's message shown (anyone can send one)


# ---------------------------------------------------------------- where things are
def _git(*a):
    try:
        r = subprocess.run(["git", "-C", ROOT, *a], capture_output=True, text=True, timeout=20)
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def repo():
    """owner/name of the GitHub repository: GitHub's own setting, else this copy's origin."""
    r = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if r:
        return r
    m = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?/?$", _git("remote", "get-url", "origin"))
    return m.group(1) if m else ""


def site_url():
    """The published site's address: RDL_SITE_URL, else the site's own CNAME, else the repository's
    GitHub Pages address. "" if none of those is known."""
    u = os.environ.get("RDL_SITE_URL", "").strip()
    if u:
        return u.rstrip("/") + "/"
    try:
        with open(os.path.join(ROOT, "CNAME")) as f:
            host = f.read().strip()
        if host:
            return f"https://{host}/"
    except OSError:
        pass
    r = repo()
    if "/" not in r:
        return ""
    owner, name = r.split("/", 1)
    return f"https://{owner.lower()}.github.io/{name}/"


def state_path():
    return os.environ.get("HEALTH_STATE") or os.path.join(ROOT, "data", "cache", "health-state.json")


# ---------------------------------------------------------------- reading
def _local(rel, default=None):
    try:
        with open(os.path.join(ROOT, rel)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def load(rel, default=None):
    """A file of the published site: the checked-out copy on GitHub, the live site from the Mac."""
    if MODE != "mac":
        return _local(rel, default)
    base = site_url()
    if not base:
        return default
    try:
        with urllib.request.urlopen(f"{base}{rel}?check={int(time.time())}", timeout=20) as r:
            return json.load(r)
    except Exception as e:
        print(f"couldn't read {rel} from the site: {e}")
        return default


def _gh():
    import shutil
    return shutil.which("gh") or next((p for p in ("/opt/homebrew/bin/gh", "/usr/local/bin/gh") if os.path.exists(p)), None)


def api(path):
    """GET from GitHub's API ("{repo}" filled in): with the job's token on GitHub, through the gh command
    line on the Mac. Raises if neither can answer."""
    r = repo()
    if not r:
        raise RuntimeError("which GitHub repository is unknown")
    path = path.replace("{repo}", r)
    if TOKEN:
        req = urllib.request.Request(f"https://api.github.com/{path}", headers={
            "Authorization": f"Bearer {TOKEN}", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.load(resp)
    gh = _gh()
    if not gh:
        raise RuntimeError("no GitHub token and no gh")
    out = subprocess.run([gh, "api", path], capture_output=True, text=True, timeout=30)
    if out.returncode != 0:
        raise RuntimeError((out.stderr or "gh api failed").strip()[:200])
    return json.loads(out.stdout or "null")


def ntfy_recent():
    """[(time, title, message)] the channel got in the last 12 hours; None if it can't be reached."""
    if not TOPIC or os.environ.get("DRY_RUN"):
        return []
    try:
        with urllib.request.urlopen(f"{NTFY}/{TOPIC}/json?poll=1&since={HISTORY}", timeout=20) as r:
            lines = r.read().decode("utf-8", "replace").splitlines()
    except Exception as e:
        print(f"the alert channel (ntfy) isn't answering: {e}")
        return None
    out = []
    for line in lines:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if m.get("event", "message") == "message":
            out.append((datetime.fromtimestamp(m.get("time", 0), timezone.utc), m.get("title") or "", m.get("message") or ""))
    return out


class SendFailed(Exception):
    """The ops channel didn't take a message: nothing counts as told."""


def send(title, message, priority=3, tags=("warning",)):
    if not TOPIC or os.environ.get("DRY_RUN"):
        print(f"[would send] {title}\n{message}")
        return
    headers = {"Title": title.encode("utf-8").decode("latin-1", "replace"), "Priority": str(priority), "Tags": ",".join(tags)}
    if site_url():
        headers["Click"] = site_url()
    req = urllib.request.Request(f"{NTFY}/{TOPIC}", data=message.encode(), method="POST", headers=headers)
    try:
        urllib.request.urlopen(req, timeout=20).read()
    except Exception as e:
        raise SendFailed(str(e)[:200]) from e


def settle():
    """Just before sending: wait a short, random while (CLAIM: the Mac briefly, GitHub longer) and read the
    channel again, so if the other checker sent the same thing meanwhile, this one doesn't. [] when there's
    no channel to read; None if it doesn't answer."""
    if not TOPIC or os.environ.get("DRY_RUN"):
        return []
    lo, hi = CLAIM.get(MODE, CLAIM["cloud"])
    SLEEP(random.uniform(lo, hi))
    return ntfy_recent()


def log(msg):
    print(msg)
    if MODE == "mac":
        try:
            with open(os.path.join(ROOT, "update.log"), "a") as f:
                f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} health: {msg}\n")
        except OSError:
            pass


def app_name(manifest=None):
    """The app's name as the published site shows it (manifest.json, filled in from design/brand.json at
    build), so these messages never carry an old name; "The app" if the manifest can't be read."""
    name = (manifest if manifest is not None else (load("manifest.json", {}) or {})).get("name")
    return name.strip() if isinstance(name, str) and name.strip() and "%BRAND_" not in name else "The app"


# ---------------------------------------------------------------- GitHub's jobs
def _runs(workflow, n):
    try:
        return (api(f"repos/{{repo}}/actions/workflows/{workflow}/runs?per_page={n}") or {}).get("workflow_runs", [])
    except Exception as e:
        print(f"couldn't read the {workflow} runs: {e}")
        return None


def _when(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def alert_runs(workflow="alerts.yml", now=None):
    """Conclusions of a workflow's runs in the last day (needs actions: read)."""
    now = now or datetime.now(timezone.utc)
    return [r.get("conclusion") for r in (_runs(workflow, 40) or [])
            if r.get("created_at") and (now - _when(r["created_at"])).total_seconds() < 86400]


def quiet_hours(runs, now=None):
    """Hours since GitHub's schedule last started a job, or None if unknown. Runs started by hand don't
    count; with none among the recent runs, at least as long as the oldest one listed."""
    now = now or datetime.now(timezone.utc)
    sched = [_when(r["created_at"]) for r in runs if r.get("event") == "schedule" and r.get("created_at")]
    times = [_when(r["created_at"]) for r in runs if r.get("created_at")]
    t = max(sched) if sched else (min(times) if times else None)
    return None if t is None else (now - t).total_seconds() / 3600


def schedule_quiet(workflow, now=None):
    runs = _runs(workflow, 30)
    return None if runs is None else quiet_hours(runs, now)


def own_alert_run():
    """This run's id when this check runs inside a goal-alert run (alerts.yml), else None."""
    if "/alerts.yml@" in os.environ.get("GITHUB_WORKFLOW_REF", ""):
        return os.environ.get("GITHUB_RUN_ID") or None
    return None


def tracker_state(run_id, now=None):
    """What one goal-alert run's tracker is doing: "on" (still running a minute after it started, so waiting
    for a game or following one), "starting" (queued, or started less than a minute ago), "off" (stopped, or
    the run has no tracker), or None if GitHub can't be asked."""
    now = now or datetime.now(timezone.utc)
    try:
        jobs = (api(f"repos/{{repo}}/actions/runs/{run_id}/jobs?per_page=30") or {}).get("jobs") or []
    except Exception as e:
        print(f"couldn't read alert run {run_id}'s jobs: {e}")
        return None
    job = next((j for j in jobs if j.get("name") == TRACKER_JOB), None)
    if job is None:
        return "starting" if not jobs else "off"
    steps = [x for x in job.get("steps") or [] if str(x.get("name", "")).lower().startswith(TRACKER_STEP.lower())]
    item, wait = (steps[0], STARTUP) if steps else (job, 3 * STARTUP)     # no step list yet: the job, more slowly
    if item.get("status") == "completed" or job.get("status") == "completed":
        return "off"
    if item.get("status") == "in_progress" and item.get("started_at") and now - _when(item["started_at"]) >= wait:
        return "on"
    return "starting"


def alert_job_on(now=None):
    """"on" if a goal-alert run's tracker is waiting for or following a game, "starting" if one is only
    queued or starting up, "off" if none is, None if GitHub can't be asked. Judged by each run's tracker,
    never by a run merely being in progress (needs actions: read)."""
    now = now or datetime.now(timezone.utc)
    own = own_alert_run()
    runs = _runs("alerts.yml", 10)
    if runs is None and not own:
        return None
    active = {str(r["id"]): r.get("status") for r in runs or [] if r.get("id") and r.get("status") in ACTIVE}
    if own:
        active.setdefault(str(own), "in_progress")
    states = [tracker_state(rid, now) if status == "in_progress" else "starting" for rid, status in active.items()]
    for answer in ("on", "starting"):
        if answer in states:
            return answer
    return None if None in states else "off"


def hold():
    """The hold's note if the site is on hold (a HOLD file on main, from update.py --rollback), else None."""
    try:
        f = api("repos/{repo}/contents/HOLD?ref=main")
    except Exception as e:
        if "404" not in str(e) and "Not Found" not in str(e):
            print(f"couldn't check for a hold: {e}")
        return None
    try:
        return base64.b64decode((f or {}).get("content", "")).decode("utf-8", "replace").strip() or "no reason given"
    except Exception:
        return "no reason given"


def published():
    """(version.json, commit time in seconds) of the published branch (gh-pages): the checked-out copy on
    GitHub, GitHub's API from the Mac. (None, None) if unknown."""
    if MODE != "mac":
        t = _git("log", "-1", "--format=%ct")
        return _local("version.json", {}), (int(t) if t.isdigit() else None)
    try:
        v = json.loads(base64.b64decode(api("repos/{repo}/contents/version.json?ref=gh-pages")["content"]))
        c = api("repos/{repo}/commits/gh-pages")
        return v, _when(c["commit"]["committer"]["date"]).timestamp()
    except Exception as e:
        print(f"couldn't read the published version: {e}")
        return None, None


def live_version_problem(pub, published_at):
    """None if the live site is the published one. Pages normally deploys within a few minutes, so a
    difference only counts once the published commit is over 30 minutes old."""
    try:
        with urllib.request.urlopen(f"{site_url()}version.json?check={int(time.time())}", timeout=20) as r:
            live = json.load(r)
    except Exception as e:
        return f"The live site didn't answer ({e})."
    if live.get("v") == pub.get("v"):
        return None
    if published_at and time.time() - published_at < 1800:
        return None
    return (f"GitHub Pages is serving an older site (built {live.get('built')}) than the one published "
            f"(built {pub.get('built')}): the Pages deploy may be stuck.")


def plain(text, n=PHONE_TEXT):
    """A phone's message made safe to pass on (anyone can send one): no web or email addresses, a dot
    between two letters shown as a one-dot leader so no app turns the text into a link, no long numbers,
    plain characters only, at most n characters."""
    t = re.sub(r"[a-z][a-z0-9+.-]*://\S*", "[address]", str(text or ""), flags=re.I)
    t = re.sub(r"\bwww\.\S*", "[address]", t, flags=re.I)
    t = re.sub(r"\S+@\S+", "[email]", t)
    t = re.sub(r"\d{7,}", "[number]", t)
    t = re.sub(r"[^ -~]", "", t)                       # printable plain characters only
    t = re.sub(r"(?<=[A-Za-z0-9_])\.(?=[A-Za-z0-9_])", "\u2024", t)
    t = " ".join(t.split())
    return t if len(t) <= n else t[:n - 1].rstrip() + "\u2026"


def client_errors(season, now=None):
    """Script errors phones reported in the last day, as problems. Read from the published error settings
    (season.json "errors", there only once supabase/005_client_errors.sql has been run); [] while off.
    One bug is one problem whatever version it was seen in (the version changes with every publish).
    Reports are untrusted, so at most PHONE_LINES lines, the text cleaned (plain), and a flood of kinds is
    said as such rather than listed."""
    cfg = (season or {}).get("errors") or {}
    if not (cfg.get("url") and cfg.get("key")):
        return []
    now = now or datetime.now(timezone.utc)
    body = json.dumps({"since": (now - timedelta(days=1)).isoformat()}).encode()
    req = urllib.request.Request(f"{cfg['url'].rstrip('/')}/rest/v1/rpc/client_error_summary", data=body, method="POST",
                                 headers={"apikey": cfg["key"], "Authorization": f"Bearer {cfg['key']}",
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            rows = json.load(r) or []
    except Exception as e:
        print(f"couldn't read the phones' error reports: {e}")
        return []
    groups, kinds = {}, 0
    for x in rows if isinstance(rows, list) else []:
        if not isinstance(x, dict):
            continue
        k = (plain(x.get("message")), str(x.get("source") or ""), int(x.get("line") or 0))
        groups[k] = groups.get(k, 0) + int(x.get("hits") or 1)
        kinds = max(kinds, int(x.get("kinds") or 0))
    kinds = max(kinds, len(groups))
    top = sorted(groups.items(), key=lambda kv: -kv[1])

    def line(k, hits):
        msg, src, ln = k
        src = src if re.fullmatch(r"[A-Za-z0-9_-]{1,40}\.(js|html)", src) else ""     # one of the app's own files
        where = f" ({src}:{ln})" if src and ln else (f" ({src})" if src else "")
        return f"{PHONE}hit a script error {hits} time(s) in the last day: {msg}{where}"
    if kinds <= PHONE_LINES:
        return [line(k, h) for k, h in top]
    return [line(k, h) for k, h in top[:PHONE_LINES - 1]] + [
        f"{PHONE}also reported {kinds - (PHONE_LINES - 1)} other kinds of script error in the last day. That's more "
        "than usual: if they look like junk, someone may be sending made-up reports (the full list is the "
        "client_errors table in Supabase)."]


# ---------------------------------------------------------------- what's wrong
def problems(now=None, season=None, health=None, version=None):
    """Every problem found now, as plain sentences."""
    now = now or datetime.now(timezone.utc)
    out = []
    v = version if version is not None else (load("version.json", {}) or {})
    built = v.get("built")
    if built:
        try:
            b = datetime.fromisoformat(built)
            hours = (now - (b if b.tzinfo else b.astimezone())).total_seconds() / 3600   # build times: local, no offset
            if hours > 30:
                out.append(f"The site hasn't been rebuilt in {hours:.0f} hours (cloud job and Mac both quiet).")
        except ValueError:
            pass
    h = health if health is not None else (load("data/health.json", {}) or {})
    for c in h.get("checks", []):
        if not c.get("ok") and not str(c.get("name", "")).startswith("Today's game"):
            out.append(f"{c['name']}: {c.get('detail', '')}")
    for wf, what in (("alerts.yml", "game-alert"), ("season.yml", "season update")):
        failed = sum(1 for r in alert_runs(wf, now) if r == "failure")
        if failed >= 2:
            out.append(f"The {what} job failed {failed} times in the last day (Actions tab has the logs).")
    for wf, (what, limit) in QUIET_HOURS.items():
        if MODE == "mac" and wf in MAC_SKIPS_QUIET:
            continue
        quiet = schedule_quiet(wf, now)
        if quiet is not None and quiet > limit:
            out.append(f"GitHub hasn't started the {what} job on its schedule in {quiet:.0f} hours (its schedule "
                       f"may have stopped; pushing a change to .github/workflows/{wf} usually restarts it).")
    held = hold()
    if held:
        out.append(f"The site is on hold, so nothing publishes ({held[:120]}). To end it: python3 update.py --release "
                   "on the Mac, or delete the HOLD file on GitHub (ops/rollback-from-phone.md).")
    elif v and not os.environ.get("DRY_RUN"):
        pub, at = published()
        if pub:
            p = live_version_problem(pub, at)
            if p:
                out.append(p)
    out += client_errors(season if season is not None else load("data/season.json", {}), now)
    return out


def key(text):
    """What makes a problem the same problem: its words, with the numbers (hours, counts, dates) left out."""
    return re.sub(r"\d+", "#", re.sub(r" \(since [^)]*\)$", "", text.strip().lstrip("•").strip()))


def _iso(t):
    return t.astimezone(timezone.utc).isoformat(timespec="minutes")


def sorted_out(found, state, recent, now):
    """(new, reminders): which problems to send now; updates state["problems"]. A problem already in the
    channel's last 12 hours (the other checker sent it) counts as told."""
    seen = {}
    for t, _title, msg in recent or []:
        for line in msg.splitlines():
            if line.strip().startswith("•"):
                k = key(line)
                seen[k] = max(seen.get(k, t), t)
    known = state.setdefault("problems", {})
    new, remind, now_keys = [], [], set()
    for text in found:
        k = key(text)
        if k in now_keys:
            continue
        now_keys.add(k)
        s = known.get(k)
        elsewhere = seen.get(k)
        if elsewhere:
            s = s or {"first": _iso(elsewhere)}
            if not s.get("told") or _when(s["told"]) < elsewhere:
                s["told"] = _iso(elsewhere)
            known[k] = s
        if not s:
            known[k] = {"first": _iso(now), "told": _iso(now)}
            new.append(text)
        elif now - _when(s["told"]) >= REMIND.get(MODE, REMIND["cloud"]):
            s["told"] = _iso(now)
            remind.append((text, _when(s["first"])))
    for k in list(known):              # fixed problems are forgotten: if one comes back, it's new again
        if k not in now_keys:
            del known[k]
    return new, remind


def report(found, state, recent, now, app):
    """Send what's new now (and weekly reminders of what isn't fixed). Returns the title sent, or None.
    Just before sending it reads the channel again (settle), and leaves out what the other checker has
    sent meanwhile. Raises SendFailed if the channel didn't take it."""
    new, remind = sorted_out(found, state, recent, now)
    if not new and not remind:
        return None
    fresh = settle() or []
    told = {key(line) for _t, _title, msg in fresh for line in msg.splitlines() if line.strip().startswith("•")}
    new = [p for p in new if key(p) not in told]
    remind = [(p, first) for p, first in remind if key(p) not in told]
    if not new and not remind:
        return None
    lines = ["• " + p for p in new]
    if remind and new:
        lines.append("Still not fixed:")
    lines += [f"• {p} (since {first.astimezone():%b %-d})" for p, first in remind]
    if new:
        # phones' error reports can come from anyone, so news made only of them is told at normal priority
        title, pri = f"{app} needs a look", (3 if all(p.startswith(PHONE) for p in new) else 4)
    else:
        title, pri = f"{app}: still needs a look (weekly reminder)", 3
    send(title, "\n".join(lines), priority=pri)
    return title


def known_problems(now=None):
    """[text] of the problems the owner has said they know about (ops/known-problems.txt on main: one per
    line, any part of the problem's words; "until 2027-01-31: " in front makes it count only until then;
    "#" lines are notes). From this copy on the Mac, from main through GitHub's API on GitHub."""
    now = now or datetime.now(timezone.utc)
    text = None
    if MODE == "mac":
        try:
            with open(os.path.join(ROOT, KNOWN)) as f:
                text = f.read()
        except OSError:
            text = ""
    else:
        try:
            f = api(f"repos/{{repo}}/contents/{KNOWN}?ref=main") or {}
            text = base64.b64decode(f.get("content", "")).decode("utf-8", "replace")
        except Exception as e:
            if "404" not in str(e) and "Not Found" not in str(e):
                print(f"couldn't read {KNOWN}: {e}")
            text = ""
    out = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"until (\d{4}-\d{2}-\d{2})\s*:\s*(.+)$", line, re.I)
        if m:
            if now.astimezone().date().isoformat() > m.group(1):
                continue                                  # past its date: told again
            line = m.group(2).strip()
        out.append(line)
    return out


def leave_out_known(found, known):
    """found, without the problems the owner knows about (any of `known` in its words, any case)."""
    k = [x.lower() for x in known if x]
    return [p for p in found if not any(x in p.lower() for x in k)]


# ---------------------------------------------------------------- game day
def _clock(start):
    return f"{(start.hour - 1) % 12 + 1}:{start.minute:02d} {'PM' if start.hour >= 12 else 'AM'}"


def _start(g):
    try:
        s = datetime.fromisoformat(g["start"])
    except (KeyError, TypeError, ValueError):
        return None
    return s if s.tzinfo else s.astimezone()


def todays_game(season, now):
    """(game, start) for the build team's first unfinished game today, or (None, None)."""
    best = (None, None)
    for g in (season or {}).get("games") or []:
        if g.get("final") or g.get("tbd") or g.get("tba") or g.get("exhibition") or g.get("status") == "postponed":
            continue
        start = _start(g)
        if start is None or start.date() != now.astimezone(start.tzinfo).date() or now > start + LATE_FOR:
            continue
        if best[1] is None or start < best[1]:
            best = (g, start)
    return best


def game_id(g):
    return str(g.get("id") or g.get("start"))


def game_label(season, g, start):
    """"Game day: <team> vs <opponent> at 4:00 PM", the team as the published schedule names it."""
    team = (season or {}).get("team") or ((season or {}).get("focus") or {}).get("team")
    opp = g.get("opponent") or "an opponent not listed yet"
    return f"Game day: {f'{team} vs {opp}' if team else opp} at {_clock(start)}"


ALERTS = {"on": "an alert run is waiting for the game", "starting": "an alert run is only starting up (not confirmed yet)",
          "off": "no alert run is waiting for the game yet"}
READY = {"Live stats feed": "live stats feed found", "Win chances": "win chances ready", "Goal alerts": "alerts on"}


def readiness(g, alerts):
    """[(what, ok, detail)] for today's game. alerts: alert_job_on()'s answer ("on", "starting", "off"), or
    None when unknown: then it's said as unknown, never as on."""
    out = [("Live stats feed", bool(g.get("folder")), f"found ({g['folder']})" if g.get("folder") else "not found yet"),
           ("Win chances", bool(g.get("pre")), "ready" if g.get("pre") else "missing")]
    if alerts is True or alerts is False:
        alerts = "on" if alerts else "off"
    if alerts in ALERTS:
        out.append(("Goal alerts", alerts == "on", ALERTS[alerts]))
    return out


def ready_text(checks, alerts):
    """"Live stats feed found, win chances ready, alerts on." from what was actually checked."""
    t = ", ".join(READY[w] for w, ok, _d in checks if ok and w in READY)
    t = (t[:1].upper() + t[1:] + ".") if t else ""
    if alerts is None:
        t += " Goal alerts: couldn't ask GitHub whether an alert run is waiting for the game."
    return t.strip()


def game_day(season, state, recent, now, alerts_on=None, final=False):
    """The one game-day note, when it's due: "sent: <title>", "waiting" (something isn't ready and there's
    still time before the planned hour for it to come right; final=True: don't wait, say it now), or None
    (no game, too early, or already sent). Raises SendFailed if the channel didn't take it (then it isn't
    counted as sent)."""
    g, start = todays_game(season, now)
    if not g:
        return None
    label = game_label(season, g, start)
    notes = state.setdefault("game_notes", {})
    for k in list(notes):                            # remember a week of them
        if now - _when(notes[k]) > timedelta(days=7):
            del notes[k]
    if game_id(g) in notes:
        return None
    if any(title.startswith(label) for _t, title, _m in recent or []):
        notes[game_id(g)] = _iso(now)                # the other checker sent it
        return None
    lead = start - now
    if lead > LEAD:
        return None                                  # too early: the full check lists what isn't ready yet
    on = alert_job_on(now) if alerts_on is None else alerts_on
    checks = readiness(g, on)
    if lead <= timedelta(0):
        title = f"{label}: no check before puck drop"
        body = "\n".join([f"The first game-day check ran {int(-lead.total_seconds() // 60)} minutes after puck drop "
                          "(GitHub and the Mac were both late or off). Right now:"] + [f"• {w}: {d}" for w, _ok, d in checks])
        pri, tags = 4, ("warning",)
    else:
        bad = [c for c in checks if not c[1]]
        if bad and lead > PLANNED and not final:
            return "waiting"
        late = "" if lead >= PLANNED - timedelta(minutes=1) else \
            f"\nChecked {int(lead.total_seconds() // 60)} minutes before puck drop (later than planned)."
        if bad:
            title, body, pri, tags = f"{label}, not ready", "\n".join(f"• {w}: {d}" for w, _ok, d in bad) + late, 4, ("warning",)
        else:
            title, body, pri, tags = label, ready_text(checks, on) + late, 2, ("white_check_mark",)
    if any(t.startswith(label) for _t, t, _m in settle() or []):
        notes[game_id(g)] = _iso(now)                # the other checker sent it while this one waited
        return None
    send(title, body, priority=pri, tags=tags)
    notes[game_id(g)] = _iso(now)                    # only once the channel has taken it
    return "sent: " + title


def early_game_problems(season, now):
    """Before the game-day note's window: what about today's game isn't ready yet, as problems (told once,
    with hours left to fix them)."""
    g, start = todays_game(season, now)
    if not g or start - now <= LEAD:
        return []
    return [f"{game_label(season, g, start)}: {w.lower()} {d}" for w, ok, d in readiness(g, None) if not ok]


# ---------------------------------------------------------------- running
def load_state():
    try:
        with open(state_path()) as f:
            s = json.load(f)
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state):
    if os.environ.get("DRY_RUN"):
        return
    p = state_path()
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    with open(p + ".tmp", "w") as f:
        json.dump(state, f, indent=1)
    os.replace(p + ".tmp", p)


def local_season():
    """The build team's schedule without the network (the Mac's copy of the site)."""
    return _local(os.path.join("site", "data", "season.json")) or {}


def mac_due(now=None, state=None, season=None):
    """What the Mac's check should do this minute: "full" (hourly), "game" (every minute of the game-day
    note's window until it has gone out), or None. Reads only local files."""
    now = now or datetime.now(timezone.utc)
    state = load_state() if state is None else state
    last = state.get("full_check")
    if not last or now - _when(last) >= MAC_EVERY:
        return "full"
    g, start = todays_game(local_season() if season is None else season, now)
    if g and start - now <= LEAD and game_id(g) not in (state.get("game_notes") or {}):
        return "game"
    return None


def channel_down(state, now, game_day_only, why):
    """The ops channel didn't answer or didn't take a message: nothing counts as told. GitHub's daily run
    fails, so GitHub emails; the Mac looks again in 10 minutes, not every minute."""
    if MODE == "mac" and not game_day_only:
        state["full_check"] = _iso(now - MAC_EVERY + timedelta(minutes=10))
        save_state(state)
        log(f"the ops channel (ntfy) {why}; trying again in 10 minutes")
    else:
        print(f"the ops channel (ntfy) {why}")
    if MODE == "cloud" and not game_day_only:
        sys.exit(1)
    return None


def run(game_day_only=False, now=None, final=False):
    """One check. Returns the game-day result (see game_day)."""
    now = now or datetime.now(timezone.utc)
    state = load_state()
    recent = ntfy_recent()
    if recent is None:                 # the channel is down: nothing can be told
        return channel_down(state, now, game_day_only, "didn't answer")
    before = copy.deepcopy(state)      # what's been told, as it was: kept if a message doesn't go out
    season = load("data/season.json", {}) or {}
    g = None
    try:
        g = game_day(season, state, recent, now, final=final)
    except SendFailed as e:
        return channel_down(before, now, game_day_only, f"didn't take the game-day note ({e})")
    except Exception as e:             # never in the way of the rest
        print(f"game-day check failed: {e}")
    if not game_day_only:
        found = problems(now, season) + early_game_problems(season, now)
        found = leave_out_known(found, known_problems(now))
        try:
            title = report(found, state, recent, now, app_name(load("manifest.json", {}) or {}))
        except SendFailed as e:
            if g and g.startswith("sent: "):         # the game-day note did go out: keep that
                before["game_notes"] = state.get("game_notes", {})
            return channel_down(before, now, game_day_only, f"didn't take the message ({e})")
        state["full_check"] = _iso(now)
        log(f"{len(found)} problem(s); " + (f"sent: {title}" if title else "nothing new to tell"))
    if g:
        log(f"game day: {g}")
    save_state(state)
    return g


def game_day_run(wait_minutes=0, now=time.time, sleep=None):
    """The game-day note from GitHub. Inside a goal-alert run (alerts.yml: its own job beside the tracker)
    it stays up to wait_minutes, looking each minute, but only while this run's tracker is running: once
    the tracker has stopped it stops too, so it never keeps a finished alert run going (if the note's
    window is open by then, it first says what's true, without waiting). Elsewhere (health.yml's game-day
    looks) it looks once. Never raises."""
    sleep = sleep or SLEEP

    def utc():
        return datetime.fromtimestamp(now(), timezone.utc)
    own = own_alert_run()
    end = utc() + timedelta(minutes=wait_minutes)
    unknown = 0
    try:
        while True:
            t = utc()
            g, start = todays_game(load("data/season.json", {}) or {}, t)
            if not g:
                print("no game today (or it's over)")
                return None
            mine = tracker_state(own, t) if own else None
            unknown = unknown + 1 if own and mine is None else 0
            if unknown >= 5:
                print("GitHub hasn't said what this run's tracker is doing for 5 looks; stopping (the Mac and later runs carry on)")
                return None
            if start - t <= LEAD:
                r = run(game_day_only=True, now=t, final=(mine == "off"))
                if r != "waiting":
                    return r
            if own and mine == "off":
                print("this run's tracker has stopped, so this stops too; a later run or the Mac sends the note")
                return None
            if t >= end:
                print("the game-day note isn't due yet; a later look sends it")
                return None
            gap = (start - LEAD - t).total_seconds()
            step = POLL_STARTING if mine == "starting" else POLL
            sleep(max(1.0, min(step, gap if gap > 0 else step, (end - t).total_seconds())))
    except SystemExit:
        return None
    except Exception as e:             # never stops the alert job
        print(f"game-day check failed: {e}")
        return None


def main(argv=None):
    global MODE, TOPIC
    argv = sys.argv[1:] if argv is None else argv
    if "--mac" in argv:
        MODE = "mac"
        if not TOPIC:
            sys.path.insert(0, ROOT)
            try:
                import update                      # the ops channel from the Mac's alert settings (never printed)
                TOPIC = update.ops_topic()
            except Exception as e:
                print(f"no ops channel: {e}")
        import fcntl
        lock = os.path.join(os.path.dirname(state_path()), "health.lock")
        os.makedirs(os.path.dirname(lock), exist_ok=True)
        fd = os.open(lock, os.O_CREAT | os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return                                 # one is already running
        due = "full" if "--force" in argv else mac_due()
        if due:
            run(game_day_only=(due == "game"))
        return
    if "--game-day" in argv:
        wait = int(argv[argv.index("--wait") + 1]) if "--wait" in argv else 0
        game_day_run(wait)
        return
    run()


if __name__ == "__main__":
    main()
