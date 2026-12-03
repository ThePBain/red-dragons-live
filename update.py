#!/usr/bin/env python3
"""One step that brings everything up to date and publishes the phone site.

  1. stat sheets for every played Cortland game (box scores; the live-feed copy wins when saved)
  2. crawl new box scores for the ratings, refit
  3. clock-sync any home replay on Hudl that doesn't have a clock map yet
  4. rebuild site/ (season.json, game sheets, app files)
  5. commit + push site/ to GitHub Pages if anything changed

Run by hand, by the daily LaunchAgent, and by the goal-alert tracker after each final.
  python3 update.py [--no-push] [--no-video] [--quiet]
  python3 update.py --dry-run        build a copy and show what would change; publishes nothing
  python3 update.py --rollback [N]   put the site back N publishes and hold it there (no N: list them)
  python3 update.py --release        end a hold and publish normally again
"""
import argparse
import datetime
import json
import os
import subprocess
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.join(HERE, "site")
SITE_BRANCH = "gh-pages"     # the published site: this repo's GitHub Pages branch, checked out in site/
LOG = os.path.join(HERE, "update.log")
HOLD = os.path.join(HERE, "HOLD")      # while this file exists (it's committed, so the cloud sees it too), nothing publishes
os.environ["PATH"] = "/opt/homebrew/bin:/usr/local/bin:" + os.environ.get("PATH", "/usr/bin:/bin")
sys.path.insert(0, HERE)


def log(msg):
    line = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
    print(line, flush=True)
    with open(LOG, "a") as f:
        f.write(line + "\n")


def step_sync():
    """sync(), where a code conflict stops the run (other failures, like being offline, don't)."""
    try:
        sync()
    except CodeConflict:
        raise
    except Exception as e:
        log(f"sync failed: {e}")


def step(name, fn):
    try:
        fn()
        return True
    except Exception as e:      # one failing step shouldn't stop the rest
        log(f"{name} failed: {e}")
        with open(LOG, "a") as f:
            traceback.print_exc(file=f)
        return False


def sheets():
    import boxscore
    saved = boxscore.backfill(refresh_days=3)
    log(f"stat sheets: {len(saved)} fetched")


def ratings():
    import ratings as R
    R.crawl(verbose=False)
    R.cmd_fit()
    import pbp
    pbp.main()          # full play-by-play for new games (team stats, scouting, model fitting)


def video():
    import clocksync
    import hudl
    import ratings
    season_start = f"{ratings.SEASON[:4]}-08-01"          # only this season's replays
    for g in hudl.list_games(per_page=30):
        if g["status"] != "Archived" or not g["seconds"] or g["date"][:10] < season_start:
            continue
        if os.path.exists(os.path.join(HERE, "games", g["id"], "clockmap.json")):
            continue
        log(f"clock-syncing {g['date'][:10]} {g['title']} ({g['id']})")
        data = clocksync.build(g["id"])
        log(f"  {data['kept']} clock readings kept of {data['frames']} frames")


def export():
    import export_site
    export_site.build(SITE)


def game_day_marker():
    """Cloud only: if a game starts within 3 hours, publish site/alerts/next-game.json so the push
    starts the alerts workflow even if GitHub's 15-minute schedule is running late."""
    import export_site
    now = datetime.datetime.now(datetime.timezone.utc)
    for g in export_site.schedule():
        if g.get("tba") or g.get("exhibition"):
            continue
        start = datetime.datetime.fromisoformat(g["start"])
        if datetime.timedelta(0) < start - now <= datetime.timedelta(hours=3):
            with open(os.path.join(SITE, "alerts", "next-game.json"), "w") as f:
                json.dump({"game": g["id"], "start": g["start"], "opponent": g["opponent"],
                           "marked": now.isoformat(timespec="minutes")}, f)
            from zoneinfo import ZoneInfo
            log(f"game today: {g['opponent']} at {start.astimezone(ZoneInfo('America/New_York')):%-I:%M %p}; nudging the alerts workflow")
            return


def private_moved():
    """Cloud only: has main on GitHub (code, tags, data) moved past what this run checked out?"""
    import paths
    if not paths.CLOUD:
        return False
    g = lambda *a: subprocess.run(["git", "-C", HERE, *a], capture_output=True, text=True)
    if g("fetch", "-q", "origin").returncode != 0:
        return False
    return g("rev-list", "--count", "HEAD..origin/main").stdout.strip() not in ("", "0")


def older_than_site(git):
    """Mac only: are this build's ratings older than the published site's? The cloud publishes a minute
    or two before it saves its new data back here, so a Mac build that started in between has the old
    ratings and mustn't go on top. (The next try syncs the cloud's data first.)"""
    import paths
    if paths.CLOUD or git("fetch", "-q", "origin").returncode != 0:
        return False
    try:
        theirs = json.loads(git("show", f"origin/{SITE_BRANCH}:data/season.json").stdout)["ratings"]
        mine = json.load(open(os.path.join(SITE, "data", "season.json")))["ratings"]
        return (theirs["updated"], theirs["games"]) > (mine["updated"], mine["games"])
    except (ValueError, KeyError, TypeError, OSError):
        return False


def held_on_github():
    """Is there a HOLD on main on GitHub right now?"""
    g = lambda *a: subprocess.run(["git", "-C", HERE, *a], capture_output=True, text=True)
    if g("fetch", "-q", "origin").returncode != 0:
        return False
    return g("cat-file", "-e", "origin/main:HOLD").returncode == 0


def notable_changes():
    """Log the odds swings this build makes compared with what's published (diff_site.py)."""
    try:
        import diff_site
        old = subprocess.run(["git", "-C", SITE, "show", "HEAD:data/season.json"], capture_output=True, text=True).stdout
        with open(os.path.join(SITE, "data", "season.json")) as f:
            new = json.load(f)
        for line in diff_site.compare(json.loads(old), new) if old else []:
            log("  change: " + line)
    except Exception as e:
        log(f"  (couldn't compare with the published site: {e})")


def push():
    if os.path.exists(HOLD):
        log(f"site is on hold, not publishing ({open(HOLD).read().strip()[:120]}); python3 update.py --release ends it")
        return
    import test
    if not test.run(quick=True):          # never publish a broken model or app
        raise RuntimeError("tests failed; not publishing (run python3 test.py to see why)")
    if not os.path.isdir(os.path.join(SITE, ".git")):
        log("site/ is not a git repo yet; skipping publish")
        return
    git = lambda *a: subprocess.run(["git", "-C", SITE, *a], capture_output=True, text=True)
    git("add", "-A")
    waiting = git("rev-list", "--count", "@{u}..HEAD").stdout.strip() not in ("", "0")   # from a failed push
    if not git("status", "--porcelain").stdout.strip() and not waiting:
        log("site unchanged; nothing to publish")
        return
    if git("status", "--porcelain").stdout.strip():
        notable_changes()
        git("commit", "-m", "Site: " + describe(git).replace("Code: ", "").replace("Data: ", ""))
    for attempt in range(3):
        if older_than_site(git):
            git("reset", "-q", "--hard", f"origin/{SITE_BRANCH}")
            raise RuntimeError("the cloud published newer ratings during this build; not putting an older build "
                               "over them (the next try picks up the cloud's data first)")
        r = git("push", "-q", "origin", "HEAD")
        if r.returncode == 0:
            log("published")
            return
        # someone else (the Mac or the cloud job) published first: the site is fully generated,
        # so put this build on top of theirs and push again -- unless they rolled the site back or
        # put it on hold since this run started (this run's copy of HOLD may be stale)
        if git("fetch", "-q", "origin").returncode != 0:
            break
        if git("log", "-1", "--format=%s", f"origin/{SITE_BRANCH}").stdout.startswith("Roll back") or held_on_github():
            git("reset", "-q", "--hard", f"origin/{SITE_BRANCH}")
            log("the site was rolled back or put on hold meanwhile; not publishing over it")
            return
        if private_moved():
            # the Mac pushed tags or code after this run started: a build without them would take
            # them off the site, so build again from the newest copy before publishing
            log("new tags or code on GitHub since this build started; rebuilding with them")
            sync()
            export()
            if not test.run(quick=True):
                raise RuntimeError("tests failed on the rebuild; not publishing")
            git("add", "-A")
            if git("status", "--porcelain").stdout.strip():
                git("commit", "-q", "-m", "Site: " + describe(git).replace("Code: ", "").replace("Data: ", ""))
            continue
        git("reset", "-q", "--soft", f"origin/{SITE_BRANCH}")
        git("commit", "-q", "-m", f"Update {datetime.date.today().isoformat()}")
    raise RuntimeError(f"push failed (offline?): {r.stderr.strip()[:300]}")   # the watcher retries


class CodeConflict(RuntimeError):
    """A merge conflict in code: stop the whole run (no build, no publish, no backup)."""


def is_data(f):
    return f.endswith(".json") and f.startswith(("data/", "sheets/", "feeds/"))


def settle_data(git, repo, bad, label):
    """Merge conflicted generated data files (stage 2 = GitHub's side, stage 3 = this Mac's).
    A conflict in anything else is a CodeConflict."""
    code = [f for f in bad if not is_data(f)]
    if code:
        raise CodeConflict(f"merge conflict in {', '.join(code)} ({label}): fix by hand, nothing published")
    stage = lambda n, f: json.loads(git(repo, "show", f":{n}:{f}").stdout or "{}")
    for f in bad:
        cloud, mine = stage(2, f), stage(3, f)
        if f == "data/predictions.json":       # logged pregame odds: newest entry per game
            merged = dict(cloud)
            for k, v in mine.items():
                if k not in merged or v.get("at", "") > merged[k].get("at", ""):
                    merged[k] = v
        elif f == "data/predlog.json":         # logged odds: every game either side logged, the first odds
            merged = {}                        # published kept, the result from whichever side has it
            for k in set(cloud) | set(mine):
                both = [x for x in (cloud.get(k), mine.get(k)) if x]
                first = dict(min(both, key=lambda x: x.get("at", "")))
                res = next((x["result"] for x in both if "result" in x), None)
                if res is not None:
                    first["result"] = res
                merged[k] = first
        elif f.startswith("data/schedules/"):   # saved schedules: per team, the copy that changed last
            teams = dict(cloud.get("teams", {}))
            for t, v in mine.get("teams", {}).items():
                if t not in teams or v.get("updated", "") > teams[t].get("updated", ""):
                    teams[t] = v
            merged = {"v": 1, "teams": teams}
        elif f == "data/boxscores.json":       # crawl cache: every game either side has
            merged = {"games": {**cloud.get("games", {}), **mine.get("games", {})},
                      "skip": sorted(set(cloud.get("skip", [])) | set(mine.get("skip", [])))}
        else:                                  # anything else generated: the cloud's copy (rebuilt later)
            merged = cloud
        with open(os.path.join(repo, f), "w") as fh:
            json.dump(merged, fh, indent=1, sort_keys=f in ("data/predictions.json", "data/predlog.json"))
    log(f"settled data conflicts with the cloud's update ({label}): {', '.join(bad)}")


def resolve_autostash(git):
    """git reports success even when putting local edits back on top of the cloud's commit
    conflicts, leaving conflict markers in files. Data files are generated, so settle them here;
    a conflict in code stops the run before anything broken is published."""
    bad = git(HERE, "diff", "--name-only", "--diff-filter=U").stdout.split()
    if not bad:
        return
    settle_data(git, HERE, bad, "local edits")
    git(HERE, "reset", "-q")
    git(HERE, "stash", "drop")


def settle_rebase(git, repo):
    """A `pull --rebase` stopped on a conflict: data-only conflicts are merged and the rebase
    continues (both machines commit generated data, so this is routine); anything else aborts.
    Returns True if the rebase finished."""
    for _ in range(50):                        # one round per local commit being replayed
        if not os.path.isdir(os.path.join(repo, ".git", "rebase-merge")) and \
                not os.path.isdir(os.path.join(repo, ".git", "rebase-apply")):
            return True
        bad = git(repo, "diff", "--name-only", "--diff-filter=U").stdout.split()
        if not bad:                            # nothing conflicted (an empty commit): skip it
            if git(repo, "-c", "core.editor=true", "rebase", "--continue").returncode != 0:
                git(repo, "rebase", "--skip")
            continue
        try:
            settle_data(git, repo, bad, "rebase")
        except CodeConflict:
            git(repo, "rebase", "--abort")
            raise
        git(repo, "add", "--", *bad)
        git(repo, "-c", "core.editor=true", "rebase", "--continue")
    git(repo, "rebase", "--abort")
    return False


def sync():
    """Start from what's on GitHub: the cloud job's new sheets/ratings (private repo) and the
    published site (generated, so reset it). Offline: carry on with what's here."""
    git = lambda repo, *a: subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True)
    if os.path.isdir(os.path.join(HERE, ".git")):
        bad = git(HERE, "diff", "--name-only", "--diff-filter=U").stdout.split()
        if bad:                                # left over from an earlier run
            settle_data(git, HERE, bad, "left over")
            git(HERE, "add", "--", *bad)
        r = git(HERE, "pull", "-q", "--rebase", "--autostash")
        if r.returncode != 0 and not settle_rebase(git, HERE):
            log(f"couldn't pull the cloud's data (offline?): {r.stderr.strip()[:200]}")
        resolve_autostash(git)
    if os.path.isdir(os.path.join(SITE, ".git")) and git(SITE, "fetch", "-q").returncode == 0:
        git(SITE, "reset", "-q", "--hard", f"origin/{SITE_BRANCH}")


def stats_stale(days=2):
    """True if the cloud hasn't refreshed ratings for `days` (then the Mac does it itself)."""
    try:
        with open(os.path.join(HERE, "data", "ratings.json")) as f:
            updated = datetime.date.fromisoformat(json.load(f)["updated"])
        return (datetime.date.today() - updated).days >= days
    except Exception:
        return True


def describe(git):
    """A commit message that says what changed: 'Code: web/app.js, ncaa.py' / 'Data: ratings, 12 box scores'."""
    names = [n for n in git("diff", "--cached", "--name-only").stdout.split() if n]
    if not names:
        return f"Update {datetime.date.today().isoformat()}"
    code = [n for n in names if n.endswith((".py", ".js", ".html", ".css", ".yml", ".md", ".swift", ".json")) and
            not n.startswith(("data/", "sheets/", "games/", "feeds/", "alerts/")) and n not in ("version.json",)]
    data = [n for n in names if n not in code]
    groups = {}
    for n in data:
        key = ("play-by-play files" if "/pbp" in n or n.startswith("data/pbp") else "stat sheets" if n.startswith("sheets/")
               else "team pages" if n.startswith("data/teams/") else "game feeds" if "feeds/" in n or n.startswith("games/")
               else os.path.splitext(os.path.basename(n))[0])
        groups[key] = groups.get(key, 0) + 1
    parts = []
    if code:
        parts.append("Code: " + ", ".join(code[:4]) + (f" +{len(code) - 4} more" if len(code) > 4 else ""))
    if groups:
        parts.append("Data: " + ", ".join(f"{c} {k}" if c > 1 else k for k, c in sorted(groups.items(), key=lambda kv: -kv[1])[:5]))
    return "; ".join(parts)


def backup():
    """Commit and push the project (tags, sheets, code) to GitHub."""
    import paths
    for repo in (HERE, paths.TRACKER):
        if not os.path.isdir(os.path.join(repo, ".git")):
            continue
        git = lambda *a: subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True)
        g2 = lambda r_, *a: subprocess.run(["git", "-C", r_, *a], capture_output=True, text=True)
        if git("diff", "--name-only", "--diff-filter=U").stdout.strip():
            log(f"backup of {os.path.basename(repo)} skipped: unresolved merge conflict (nothing committed)")
            _backup_result(repo, False)
            continue
        git("add", "-A")
        if git("status", "--porcelain").stdout.strip():
            git("commit", "-m", describe(git))
        if git("rev-list", "--count", "@{u}..HEAD").stdout.strip() in ("", "0"):
            _backup_result(repo, True)
            continue                                         # nothing waiting to go up
        r = git("pull", "-q", "--rebase", "--autostash")      # the cloud job may have pushed data
        if r.returncode != 0 or os.path.isdir(os.path.join(repo, ".git", "rebase-merge")):
            # both machines commit generated data: merge it; never leave the repo mid-rebase
            try:
                done = settle_rebase(g2, repo)
            except CodeConflict as e:
                log(f"backup of {os.path.basename(repo)} postponed: {e}")
                _backup_result(repo, False)
                continue
            if not done:
                log(f"backup of {os.path.basename(repo)} postponed: couldn't merge with GitHub ({(r.stderr or '').strip()[:160]})")
                _backup_result(repo, False)
                continue
        r = git("push", "-q", "origin", "HEAD")
        log(f"backed up {os.path.basename(repo)}" if r.returncode == 0 else f"backup push failed for {repo}: {r.stderr.strip()[:200]}")
        _backup_result(repo, r.returncode == 0)


BACKUP_STATE = os.path.join(HERE, ".backup-state.json")


def _backup_result(repo, ok):
    """Count backup failures in a row; on the third, tell the phone (the cloud can't see the Mac)."""
    try:
        state = json.load(open(BACKUP_STATE))
    except (OSError, ValueError):
        state = {}
    name = os.path.basename(repo)
    n = 0 if ok else state.get(name, 0) + 1
    state[name] = n
    with open(BACKUP_STATE, "w") as f:
        json.dump(state, f)
    if n == 3:
        notify("Red Dragons Live: Mac backup failing",
               f"The Mac couldn't back up {name} to GitHub 3 times in a row, so the cloud job isn't getting "
               f"your tags or code. See ~/rink-tracker/update.log.")


def notify(title, message):
    """A push to the alert channel, from the Mac (topic from the tracker's local config, never committed)."""
    try:
        import paths
        import urllib.request
        topic = json.load(open(os.path.join(paths.TRACKER, "config.json"))).get("ntfy_topic")
        if topic:
            urllib.request.urlopen(urllib.request.Request(f"https://ntfy.sh/{topic}", data=message.encode(),
                                   headers={"Title": title, "Priority": "4", "Tags": "warning"}), timeout=20).read()
    except Exception as e:
        log(f"couldn't send the alert ({e})")


def _private_git(*a):
    return subprocess.run(["git", "-C", HERE, *a], capture_output=True, text=True)


def _hold(on, reason=""):
    """Turn the hold on or off and share it through GitHub (main), so the cloud job obeys it too."""
    if on:
        with open(HOLD, "w") as f:
            f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M} {reason}\n")
    elif os.path.exists(HOLD):
        os.remove(HOLD)
    _private_git("add", "-A", "HOLD")
    _private_git("commit", "-q", "-m", "Hold the site: " + reason if on else "Release the site hold", "--", "HOLD")
    _private_git("pull", "-q", "--rebase", "--autostash")
    r = _private_git("push", "-q", "origin", "HEAD")
    if r.returncode != 0:
        print(f"  couldn't share the hold with the cloud job ({r.stderr.strip()[:160]}); it may publish over it")


def rollback(n):
    """Put the published site back to how it was n publishes ago, then hold it there."""
    git = lambda *a: subprocess.run(["git", "-C", SITE, *a], capture_output=True, text=True)
    git("fetch", "-q", "origin")
    git("reset", "-q", "--hard", f"origin/{SITE_BRANCH}")
    commits = git("log", "--format=%h|%ad|%s", "--date=format:%a %b %d %-I:%M %p", "-15").stdout.strip().splitlines()
    if n is None:
        print("Recent publishes (newest first). python3 update.py --rollback N puts the site back N of them:")
        for i, c in enumerate(commits):
            h, when, msg = c.split("|", 2)
            print(f"  {i:2d}  {when}  {msg[:90]}")
        return True
    if not 1 <= n < len(commits):
        print(f"pick 1-{len(commits) - 1}")
        return False
    target = commits[n].split("|")[0]
    git("reset", "-q", "--hard", target)            # that version's files...
    git("reset", "-q", "--soft", f"origin/{SITE_BRANCH}")     # ...as a new publish on top (history is kept)
    git("commit", "-q", "-m", f"Roll back to {target} ({n} publishes back)")
    r = git("push", "-q", "origin", "HEAD")
    if r.returncode != 0:
        print(f"push failed: {r.stderr.strip()[:200]}")
        return False
    _hold(True, f"rolled back to {target}")
    log(f"rolled the site back to {target} ({n} publishes back) and put it on hold; python3 update.py --release when fixed")
    return True


def dry_run():
    """Build into a copy of the site, check it, and show what would change. Publishes nothing."""
    import shutil
    import tempfile
    import check_site
    import diff_site
    import export_site
    tmp = tempfile.mkdtemp(prefix="rdl-dry-")
    keep = {}
    for f in ("predictions.json", "predlog.json"):          # a practice build must not log odds
        p = os.path.join(HERE, "data", f)
        if os.path.exists(p):
            keep[p] = open(p, "rb").read()
    try:
        shutil.copytree(SITE, tmp, ignore=shutil.ignore_patterns(".git"), dirs_exist_ok=True)
        export_site.build(tmp)
        problems = check_site.check(tmp)
        print("\ndata check: " + ("ok" if not problems else f"{len(problems)} problem(s)"))
        for p in problems:
            print("  " + p)
        subprocess.run(["git", "-C", SITE, "fetch", "-q", "origin"], capture_output=True)
        live = subprocess.run(["git", "-C", SITE, "show", f"origin/{SITE_BRANCH}:data/season.json"], capture_output=True, text=True).stdout
        if live:
            old = json.loads(live)                       # what phones have now
        else:
            with open(os.path.join(SITE, "data", "season.json")) as f:
                old = json.load(f)
        with open(os.path.join(tmp, "data", "season.json")) as f:
            new = json.load(f)
        lines = diff_site.compare(old, new)
        print("compared with what's published: " + ("no big changes" if not lines else ""))
        for line in lines:
            print("  " + line)
        changed = subprocess.run(["diff", "-rq", "-x", ".git", SITE, tmp], capture_output=True, text=True).stdout.strip().splitlines()
        print(f"{len(changed)} file(s) differ from the local copy of the site")
        return not problems
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        for p, b in keep.items():
            with open(p, "wb") as f:
                f.write(b)


LOCK = os.path.join(HERE, ".update.lock")


def lock_is_stale(lock=LOCK):
    """True when no update is running: the lock is an OS file lock that the system lets go of when the
    run that took it ends, crash and reboot included. (It used to be a process id in the file, and a
    new process could get the same id after a reboot and look like a run still going.)"""
    import fcntl
    try:
        fd = os.open(lock, os.O_RDONLY)
    except OSError:
        return True
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)
        return True
    finally:
        os.close(fd)


def main():
    import fcntl
    fd = os.open(LOCK, os.O_CREAT | os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)     # only one run at a time; let go when this one ends
    except OSError:
        os.close(fd)
        log("another update is running; skipping")
        sys.exit(75)                                       # not done: the watcher tries again next minute
    os.ftruncate(fd, 0)
    os.write(fd, str(os.getpid()).encode())                # (for people: which process has it)
    try:
        ok = _main()
    finally:
        os.close(fd)                                       # lets go of the lock
    sys.exit(0 if ok else 1)


def _main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-push", action="store_true")
    ap.add_argument("--no-video", action="store_true")
    ap.add_argument("--quick", action="store_true", help="just rebuild the site from what's here and publish")
    ap.add_argument("--cloud", action="store_true", help="GitHub Actions: sheets, ratings, publish (no video/backup)")
    ap.add_argument("--all", action="store_true", help="on the Mac: also refresh sheets and ratings")
    ap.add_argument("--dry-run", action="store_true", help="build a copy, check it, show what would change; publish nothing")
    ap.add_argument("--rollback", nargs="?", type=int, const=-1, default=None, metavar="N",
                    help="put the site back N publishes and hold it (no N: list recent publishes)")
    ap.add_argument("--release", action="store_true", help="end a hold and publish normally")
    a = ap.parse_args()
    if a.rollback is not None:
        return rollback(None if a.rollback == -1 else a.rollback)
    if a.dry_run:
        return dry_run()
    if a.release:
        _hold(False)
        log("hold released")
    log("update started" + (" (quick)" if a.quick else ""))
    import netcache
    netcache.REFRESH = not a.quick          # full runs always fetch fresh copies
    if not a.cloud:
        try:
            step_sync()
        except CodeConflict as e:
            log(str(e))
            return False
    # stats: the cloud job owns them; the Mac only steps in if the cloud has gone quiet
    if a.cloud or (not a.quick and (a.all or stats_stale())):
        step("sheets", sheets)
        step("ratings", ratings)
    if not a.quick and not a.cloud:
        try:
            import netcache
            n, freed = netcache.prune()
            if n:
                log(f"cache: cleared {n} old files ({freed / 1e6:.0f} MB)")
        except Exception as e:
            log(f"cache cleanup skipped: {e}")
    if not a.no_video and not a.quick and not a.cloud:
        step("video", video)
    ok = step("export", export)
    if ok and a.cloud:
        step("game-day marker", game_day_marker)
    if ok and not a.no_push:
        ok = step("publish", push)
    if not a.no_push and not a.cloud:
        step("backup", backup)       # every Mac publish: the cloud job builds from these repos
    log("update done" if ok else "update done, but not published; will retry")
    return ok


if __name__ == "__main__":
    main()
