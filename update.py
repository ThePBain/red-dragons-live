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
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.join(HERE, "site")
LOG = os.path.join(HERE, "update.log")
HOLD = os.path.join(HERE, "HOLD")      # while this file exists (it's committed, so the cloud sees it too), nothing publishes
os.environ["PATH"] = "/opt/homebrew/bin:/usr/local/bin:" + os.environ.get("PATH", "/usr/bin:/bin")
sys.path.insert(0, HERE)


def log(msg):
    line = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
    print(line, flush=True)
    with open(LOG, "a") as f:
        f.write(line + "\n")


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
        r = git("push", "-q", "origin", "HEAD")
        if r.returncode == 0:
            log("published")
            return
        # someone else (the Mac or the cloud job) published first: the site is fully generated,
        # so put this build on top of theirs and push again
        if git("fetch", "-q", "origin").returncode != 0:
            break
        git("reset", "-q", "--soft", "origin/main")
        git("commit", "-q", "-m", f"Update {datetime.date.today().isoformat()}")
    raise RuntimeError(f"push failed (offline?): {r.stderr.strip()[:300]}")   # the watcher retries


def resolve_autostash(git):
    """git reports success even when putting local edits back on top of the cloud's commit
    conflicts, leaving conflict markers in files. Data files are generated, so settle them here;
    a conflict in code stops the run before anything broken is published."""
    bad = git(HERE, "diff", "--name-only", "--diff-filter=U").stdout.split()
    if not bad:
        return
    stage = lambda n, f: json.loads(git(HERE, "show", f":{n}:{f}").stdout or "{}")   # 2 cloud, 3 ours
    code = [f for f in bad if not (f.endswith(".json") and f.startswith(("data/", "sheets/")))]
    if code:
        raise RuntimeError(f"merge conflict in {', '.join(code)}: fix by hand, nothing published")
    for f in bad:
        cloud, mine = stage(2, f), stage(3, f)
        if f == "data/predictions.json":       # logged pregame odds: newest entry per game
            merged = dict(cloud)
            for k, v in mine.items():
                if k not in merged or v.get("at", "") > merged[k].get("at", ""):
                    merged[k] = v
        elif f == "data/boxscores.json":       # crawl cache: every game either side has
            merged = {"games": {**cloud.get("games", {}), **mine.get("games", {})},
                      "skip": sorted(set(cloud.get("skip", [])) | set(mine.get("skip", [])))}
        else:                                  # anything else generated: the cloud's copy (rebuilt later)
            merged = cloud
        with open(os.path.join(HERE, f), "w") as fh:
            json.dump(merged, fh, indent=1, sort_keys=f == "data/predictions.json")
    git(HERE, "reset", "-q")
    git(HERE, "stash", "drop")
    log(f"settled data conflicts with the cloud's update: {', '.join(bad)}")


def sync():
    """Start from what's on GitHub: the cloud job's new sheets/ratings (private repo) and the
    published site (generated, so reset it). Offline: carry on with what's here."""
    git = lambda repo, *a: subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True)
    if os.path.isdir(os.path.join(HERE, ".git")):
        r = git(HERE, "pull", "-q", "--rebase", "--autostash")
        if r.returncode != 0:
            git(HERE, "rebase", "--abort")
            log(f"couldn't pull the cloud's data (offline?): {r.stderr.strip()[:200]}")
        resolve_autostash(git)
    if os.path.isdir(os.path.join(SITE, ".git")) and git(SITE, "fetch", "-q").returncode == 0:
        git(SITE, "reset", "-q", "--hard", "origin/main")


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
    """Commit and push both projects to their private repos (tags, sheets, code)."""
    import paths
    for repo in (HERE, paths.TRACKER):
        if not os.path.isdir(os.path.join(repo, ".git")):
            continue
        git = lambda *a: subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True)
        git("add", "-A")
        if not git("status", "--porcelain").stdout.strip():
            continue
        git("commit", "-m", describe(git))
        r = git("pull", "-q", "--rebase", "--autostash")      # the cloud job may have pushed data
        if r.returncode != 0 or os.path.isdir(os.path.join(repo, ".git", "rebase-merge")):
            # never leave the repo mid-rebase (that silently swallowed an edit once): back out, retry next run
            git("rebase", "--abort")
            log(f"backup of {os.path.basename(repo)} postponed: couldn't merge with GitHub ({(r.stderr or '').strip()[:160]})")
            continue
        r = git("push", "-q", "origin", "HEAD")
        log(f"backed up {os.path.basename(repo)}" if r.returncode == 0 else f"backup push failed for {repo}: {r.stderr.strip()[:200]}")


def _private_git(*a):
    return subprocess.run(["git", "-C", HERE, *a], capture_output=True, text=True)


def _hold(on, reason=""):
    """Turn the hold on or off and share it through the private repo, so the cloud job obeys it too."""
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
    git("reset", "-q", "--hard", "origin/main")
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
    git("reset", "-q", "--soft", "origin/main")     # ...as a new publish on top (history is kept)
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
    try:
        shutil.copytree(SITE, tmp, ignore=shutil.ignore_patterns(".git"), dirs_exist_ok=True)
        export_site.build(tmp)
        problems = check_site.check(tmp)
        print("\ndata check: " + ("ok" if not problems else f"{len(problems)} problem(s)"))
        for p in problems:
            print("  " + p)
        subprocess.run(["git", "-C", SITE, "fetch", "-q", "origin"], capture_output=True)
        live = subprocess.run(["git", "-C", SITE, "show", "origin/main:data/season.json"], capture_output=True, text=True).stdout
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


def main():
    lock = os.path.join(HERE, ".update.lock")
    if os.path.exists(lock) and time.time() - os.path.getmtime(lock) >= 3 * 3600:
        os.remove(lock)                                    # left behind by a crashed run
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)   # atomic: only one run can create it
    except FileExistsError:
        log("another update is running; skipping")
        return
    os.write(fd, str(os.getpid()).encode())
    os.close(fd)
    try:
        ok = _main()
    finally:
        try:
            if open(lock).read().strip() == str(os.getpid()):
                os.remove(lock)
        except OSError:
            pass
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
        step("sync", sync)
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
