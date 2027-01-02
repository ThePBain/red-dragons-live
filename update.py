#!/usr/bin/env python3
"""One step that brings everything up to date and publishes the phone site.

  1. stat sheets for every played game of the build's team (focus.json; box scores, the live-feed copy wins when saved)
  2. crawl new box scores for the ratings, refit
  3. clock-sync any home replay on Hudl that doesn't have a clock map yet
  4. rebuild site/ (season.json, game sheets, app files); then each league RDL_LEAGUES names (build_league.py, its
     own process, within the run's time budget) and the league index again (leagues.json, today.json)
  5. commit + push site/ to GitHub Pages if anything changed

Run by hand, by the daily LaunchAgent, and by the goal-alert tracker after each final.
  python3 update.py [--no-push] [--no-video] [--quiet]
  python3 update.py --dry-run        build a copy and show what would change; publishes nothing
  python3 update.py --rollback [ID]  put the site back to that publish (its id from the list, or how
                                     many back) and hold it there (nothing after it: list them)
  python3 update.py --release        end a hold and publish normally again
"""
import argparse
import datetime
import json
import re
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
# this process builds D3 women's: a stray RDL_LEAGUE in the environment never changes it (league.py; another
# league builds in its own process, which is given its RDL_LEAGUE)
os.environ.pop("RDL_LEAGUE", None)
os.environ.pop("RDL_TEST_REGISTRY", None)      # tests' made-up leagues (league.py) never reach a real build
os.environ.pop("RDL_LEAGUE_STAGE", None)       # build_league.py's own staging folder (paths.stage_dir), never this process's
sys.path.insert(0, HERE)
import paths  # noqa: E402
D3W = "d3-womens-hockey"          # the league this process builds (league.DEFAULT)


def app_name():
    """The app's name for messages to the owner, as the published site shows it (design/brand.json);
    "The app" if it can't be read."""
    try:
        import brand
        return brand.load()["name"]
    except Exception:
        return "The app"


def home_path(p):
    """A path as the owner would type it (~/... for one in the home folder)."""
    home = os.path.expanduser("~")
    return "~" + p[len(home):] if p == home or p.startswith(home + os.sep) else p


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


FAILED = []                     # steps that failed this run (the cloud job fails if any did)


def step(name, fn):
    try:
        r = fn()
        if r is False:          # a step can also say it failed without raising (backup)
            FAILED.append(name)
            return False
        return True
    except Exception as e:      # one failing step shouldn't stop the rest
        log(f"{name} failed: {e}")
        FAILED.append(name)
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


# ------------------------------------------------------------------ the other leagues (DESIGN 3.2, 12.5)
# Built only when RDL_LEAGUES names them (ids, separated by commas or spaces), so the preview workflow and the
# cloud job never crawl a league before it's published. Each builds in its own process (build_league.py) after
# D3 women's is built, with a timeout, inside the run's time budget; one that fails, or runs out of time, keeps
# its last good data (its health.json says so) and never stops D3 women's publishing. Then the league index is
# written again and the site re-stamped. With RDL_LEAGUES unset none of this runs.
LEAGUES_ENV = "RDL_LEAGUES"
BUDGET = 28 * 60            # seconds the whole run may take (the cloud job's limit is 40 minutes)
LEAGUE_TIMEOUT = 20 * 60    # seconds one league's build may take
STARTED = None              # when this run started (time.monotonic(), _main)


def leagues_named(env=None):
    """The league ids RDL_LEAGUES names, in its order, once each: D3 women's (built here already) left out, and an id
    with no registry/<id>/league.json logged and left out."""
    import league
    out = []
    for lid in re.split(r"[\s,]+", ((os.environ if env is None else env).get(LEAGUES_ENV) or "").strip()):
        if not lid or lid == D3W or lid in out:
            continue
        if not league.folder_of(lid):
            log(f"{LEAGUES_ENV}: no league {lid!r} (registry/<league>/league.json); not built")
            continue
        out.append(lid)
    return out


def _seconds(name, default):
    try:
        return float(os.environ.get(name) or default)
    except ValueError:
        return float(default)


def run_league(lid, args, timeout):
    """build_league.py for one league, in its own process, stopped after timeout seconds (SIGTERM, then SIGKILL):
    its exit code (None: stopped). A stop it held through its swap and exits 0 on is a finished build (0)."""
    env = dict(os.environ)
    for k in ("RDL_LEAGUE", "RDL_LEAGUE_STAGE"):
        env.pop(k, None)
    cmd = [sys.executable, os.path.join(HERE, "build_league.py"), lid, "--out", SITE] + list(args)
    p = subprocess.Popen(cmd, cwd=HERE, env=env)
    try:
        return p.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.terminate()                       # build_league.py keeps the old data on SIGTERM
        try:
            code = p.wait(timeout=60)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
            return None
        return 0 if code == 0 else None     # 0: the stop came during its swap, held, and the new data is in place


def build_leagues(a, named=None, now=None, runner=None):
    """Build each league RDL_LEAGUES names (after D3 women's), then write the league index again and re-stamp the
    site. Never raises and never fails the run: a league that isn't built keeps its last good data. Returns
    {league: "built" | why not}."""
    import time
    named = leagues_named() if named is None else named
    if not named:
        return {}
    now = now or time.monotonic
    runner = runner or run_league
    budget = _seconds("RDL_BUDGET", BUDGET)
    cap = _seconds("RDL_LEAGUE_TIMEOUT", LEAGUE_TIMEOUT)
    start = STARTED if STARTED is not None else now()
    args = ["--cloud"] if a.cloud else [] if a.quick else ["--refresh"]
    result = {}
    for lid in named:
        left = budget - (now() - start)
        if left < 60:
            result[lid] = "not built: the run's time budget is used up"
            log(f"league {lid} not built this run: the run's time budget ({budget / 60:.0f} min) is used up")
            continue
        try:
            code = runner(lid, args, min(cap, left))
        except Exception as e:
            code = f"couldn't start ({e})"
        result[lid] = "built" if code == 0 else ("stopped: out of time" if code is None else f"not built (exit {code})")
        log(f"league {lid}: {result[lid]}" + ("" if code == 0 else "; it keeps its last good data"))
    try:
        import export_site
        export_site.write_index(SITE)
        export_site.finish_site(SITE)
    except Exception as e:     # D3 women's index and stamp from its own export stand
        log(f"league index not rewritten: {e}")
        with open(LOG, "a") as f:
            traceback.print_exc(file=f)
    return result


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
        with open(paths.site_data(SITE, "season.json", league=D3W)) as f:
            mine = json.load(f)["ratings"]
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
        with open(paths.site_data(SITE, "season.json", league=D3W)) as f:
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
    if not test.run(quick=True, strict=True):     # never publish a broken model or app, or one we couldn't check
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
            if not test.run(quick=True, strict=True):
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


# another league's tracked data: data/leagues/<league>/<the same names D3 women's has under data/> (paths.py)
LEAGUE_DATA = re.compile(r"^data/leagues/([a-z0-9]+(?:-[a-z0-9]+)*)/(.+)$")


def data_kind(f):
    """The D3 women's name a data file merges as: itself for D3 women's (data/predlog.json); for another
    league's copy, the same name under data/ (data/leagues/d3-mens-hockey/predlog.json -> data/predlog.json),
    so every league's predlog, box scores and schedules merge by the same rules."""
    m = LEAGUE_DATA.match(f)
    return "data/" + m.group(2) if m else f


def settle_data(git, repo, bad, label, github_stage=2):
    """Merge conflicted generated data files. In a rebase stage 2 is GitHub's side and 3 this Mac's;
    in a merge it's the other way round (github_stage=3). A conflict in anything else is a CodeConflict.
    Each league's files merge by their names (data_kind): data/leagues/<league>/predlog.json as data/predlog.json."""
    code = [f for f in bad if not is_data(f)]
    if code:
        raise CodeConflict(f"merge conflict in {', '.join(code)} ({label}): fix by hand, nothing published")
    stage = lambda n, f: json.loads(git(repo, "show", f":{n}:{f}").stdout or "{}")
    for f in bad:
        cloud, mine = stage(github_stage, f), stage(5 - github_stage, f)
        kind = data_kind(f)
        if kind == "data/predictions.json":       # logged pregame odds: newest entry per game
            merged = dict(cloud)
            for k, v in mine.items():
                if k not in merged or v.get("at", "") > merged[k].get("at", ""):
                    merged[k] = v
        elif kind == "data/predlog.json":         # logged odds: every game either side logged, the first odds
            merged = {}                        # published kept, the result from whichever side has it
            for k in set(cloud) | set(mine):
                both = [x for x in (cloud.get(k), mine.get(k)) if x]
                first = dict(min(both, key=lambda x: x.get("at", "")))
                res = next((x["result"] for x in both if "result" in x), None)
                if res is not None:
                    first["result"] = res
                merged[k] = first
        elif kind.startswith("data/schedules/"):   # saved schedules: per team, the copy that changed last
            teams = dict(cloud.get("teams", {}))
            for t, v in mine.get("teams", {}).items():
                if t not in teams or v.get("updated", "") > teams[t].get("updated", ""):
                    teams[t] = v
            merged = {"v": 1, "teams": teams}
        elif kind == "data/boxscores.json":       # crawl cache: every game either side has
            merged = {"games": {**cloud.get("games", {}), **mine.get("games", {})},
                      "skip": sorted(set(cloud.get("skip", [])) | set(mine.get("skip", [])))}
        else:                                  # anything else generated: the cloud's copy (rebuilt later)
            merged = cloud
        with open(os.path.join(repo, f), "w") as fh:
            json.dump(merged, fh, indent=1, sort_keys=kind in ("data/predictions.json", "data/predlog.json"))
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


def pull(git, repo):
    """Bring in what's new on GitHub (the cloud job's data) under this copy's own commits. Returns
    True if done. Usually a rebase; but when this copy has a merge waiting to go up (a branch merged
    by hand), a rebase would replay every commit of that branch and stop on old conflicts, so it
    merges instead. Data conflicts are settled either way; a code conflict raises CodeConflict."""
    if git(repo, "fetch", "-q", "origin").returncode != 0:
        return False
    count = lambda *rng: int(git(repo, "rev-list", "--count", *rng).stdout.strip() or 0)
    if count("HEAD..@{u}") == 0:
        return True                                    # nothing new on GitHub
    if count("--merges", "@{u}..HEAD") == 0:
        r = git(repo, "pull", "-q", "--rebase", "--autostash")
        if r.returncode != 0 or os.path.isdir(os.path.join(repo, ".git", "rebase-merge")):
            if not settle_rebase(git, repo):
                return False
        if repo == HERE:
            resolve_autostash(git)
        return True
    r = git(repo, "pull", "-q", "--no-rebase", "--no-edit", "--autostash")
    if r.returncode != 0:
        bad = git(repo, "diff", "--name-only", "--diff-filter=U").stdout.split()
        if not bad:
            return False
        try:
            settle_data(git, repo, bad, "merge", github_stage=3)
        except CodeConflict:
            git(repo, "merge", "--abort")
            raise
        git(repo, "add", "--", *bad)
        if git(repo, "-c", "core.editor=true", "commit", "-q", "--no-edit").returncode != 0:
            return False
    if repo == HERE:
        resolve_autostash(git)
    return True


def sync():
    """Start from what's on GitHub: the cloud job's new sheets/ratings (private repo) and the
    published site (generated, so reset it). Offline: carry on with what's here."""
    git = lambda repo, *a: subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True)
    if os.path.isdir(os.path.join(HERE, ".git")):
        bad = git(HERE, "diff", "--name-only", "--diff-filter=U").stdout.split()
        if bad:                                # left over from an earlier run
            settle_data(git, HERE, bad, "left over")
            git(HERE, "add", "--", *bad)
        if not pull(git, HERE):
            log("couldn't bring in the cloud's data (offline?); building from what's here")
    if os.path.isdir(os.path.join(SITE, ".git")) and git(SITE, "fetch", "-q").returncode == 0:
        git(SITE, "reset", "-q", "--hard", f"origin/{SITE_BRANCH}")


def stats_stale(days=2):
    """True if the cloud hasn't refreshed ratings for `days` (then the Mac does it itself)."""
    try:
        with open(paths.repo_data(HERE, "ratings.json", league=D3W)) as f:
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


# The repo is public. New files the backup may add by itself: generated data. Anything else new (code,
# notes) you commit yourself; player tags (games/<id>/shifts-*.json) stay off GitHub altogether.
BACKUP_NEW = ("data/", "sheets/")


def backup_new_ok(f):
    import re
    return f.startswith(BACKUP_NEW) or bool(re.fullmatch(r"games/[^/]+/clockmap\.json|games/[^/]+\.feed\.json", f))


def secret_patterns():
    """(name, regex) for things that must never be committed. The ntfy topic is read from the local
    config (never printed); the rest are the shapes of keys this project could ever hold."""
    import re
    import paths
    pats = [("a GitHub token", r"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}"),
            ("a Supabase secret key", r"sb_secret_[A-Za-z0-9_\-]{10,}"),
            ("a private key", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
            ("a JWT (service-role key?)", r"eyJ[A-Za-z0-9_\-]{20,}\.eyJ[A-Za-z0-9_\-]{20,}\.")]
    try:
        with open(os.path.join(paths.TRACKER, "config.json")) as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    for key, name in (("ntfy_topic", "the alert topic"), ("ntfy_ops_topic", "the ops topic")):
        topic = (cfg.get(key) or "").strip()      # the same value ops_topic() sends to
        if topic and len(topic) >= 6 and topic != "your-private-topic-here":
            pats.append((name, re.escape(topic)))
    ops = os.environ.get("NTFY_OPS_TOPIC", "").strip()
    if len(ops) >= 6:
        pats.append(("the ops topic", re.escape(ops)))
    return pats


def secret_hits(git):
    """Staged additions that look like a secret: [(file, what)] (the secret itself is never logged)."""
    import re
    diff = git("diff", "--cached", "-U0", "--no-color", "--no-ext-diff").stdout
    hits, current = [], None
    pats = [(n, re.compile(rx)) for n, rx in secret_patterns()]
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            current = line[6:]
        elif line.startswith("+") and not line.startswith("+++"):
            for name, rx in pats:
                if rx.search(line) and (current, name) not in hits:
                    hits.append((current, name))
    return hits


def backup():
    """Commit and push the project (sheets, data, code changes) to GitHub. Returns True when GitHub has
    everything. Only tracked files and new generated data are added (see BACKUP_NEW), after a scan for
    secrets: the repo is public."""
    import paths
    all_ok = True
    for repo in (HERE, paths.TRACKER):
        if not os.path.isdir(os.path.join(repo, ".git")):
            continue
        git = lambda *a: subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True)
        g2 = lambda r_, *a: subprocess.run(["git", "-C", r_, *a], capture_output=True, text=True)
        name = os.path.basename(repo)
        if git("diff", "--name-only", "--diff-filter=U").stdout.strip():
            log(f"backup of {name} skipped: unresolved merge conflict (nothing committed)")
            all_ok &= _backup_result(repo, False)
            continue
        git("add", "-u")                                     # changes to files already in the repo
        new = git("ls-files", "--others", "--exclude-standard").stdout.split("\n")
        new = [f for f in new if f]
        if [f for f in new if backup_new_ok(f)]:
            git("add", "--", *[f for f in new if backup_new_ok(f)])
        left = [f for f in new if not backup_new_ok(f)]
        if left:
            log(f"  not backed up (new, and not generated data: commit them yourself if they belong on GitHub): "
                + ", ".join(left[:8]) + (f" +{len(left) - 8} more" if len(left) > 8 else ""))
        hits = secret_hits(git)
        if hits:
            git("reset", "-q")                               # unstage everything; nothing is committed
            log(f"backup of {name} STOPPED: what looks like {', '.join(sorted({w for _, w in hits}))} in "
                f"{', '.join(sorted({f for f, _ in hits}))[:200]}. Nothing committed; remove it and run again.")
            all_ok &= streak("secret-" + name, False, f"{app_name()}: backup stopped",
                             f"The Mac found what looks like a secret in {', '.join(sorted({f for f, _ in hits}))[:150]} "
                             f"and won't back up or publish until it's gone (the repo is public). See {home_path(LOG)}.")
            continue
        if git("diff", "--cached", "--quiet").returncode != 0:
            git("commit", "-q", "-m", describe(git))
        if git("rev-list", "--count", "@{u}..HEAD").stdout.strip() in ("", "0"):
            all_ok &= _backup_result(repo, True)
            continue                                         # nothing waiting to go up
        try:
            pulled = pull(g2, repo)                          # the cloud job may have pushed data
        except CodeConflict as e:
            log(f"backup of {name} postponed: {e}")
            all_ok &= _backup_result(repo, False)
            continue
        if not pulled:
            log(f"backup of {name} postponed: couldn't bring in GitHub's changes (offline?)")
            all_ok &= _backup_result(repo, False)
            continue
        r = git("push", "-q", "origin", "HEAD")
        log(f"backed up {name}" if r.returncode == 0 else f"backup push failed for {name}: {r.stderr.strip()[:200]}")
        all_ok &= _backup_result(repo, r.returncode == 0)
    return all_ok


BACKUP_STATE = os.path.join(HERE, ".backup-state.json")

# A copy outside GitHub, once a week (GitHub holds the code, the data and the site; if the account or
# the service went away, this is what's left): iCloud Drive on this Mac, the last OFFSITE_KEEP weeks.
ICLOUD = os.path.expanduser("~/Library/Mobile Documents/com~apple~CloudDocs")


def offsite_dir(root=HERE, icloud=ICLOUD):
    """iCloud Drive's "<app name> backups" folder: the one this Mac already has, under the app's earlier
    name (design/brand.json "legacy") or its current one, so a rename never strands the older copies; a Mac
    with neither starts one under the current name."""
    try:
        with open(os.path.join(root, "design", "brand.json")) as f:
            b = json.load(f)
    except (OSError, ValueError):
        b = {}
    names = [n.strip() for n in ((b.get("legacy") or {}).get("name"), b.get("name")) if isinstance(n, str) and n.strip()]
    for n in names:
        if os.path.isdir(os.path.join(icloud, f"{n} backups")):
            return os.path.join(icloud, f"{n} backups")
    return os.path.join(icloud, f"{names[-1] if names else 'App'} backups")


OFFSITE = os.environ.get("RDL_OFFSITE") or offsite_dir()
OFFSITE_DAYS, OFFSITE_KEEP = 7, 8


def _state():
    try:
        return json.load(open(BACKUP_STATE))
    except (OSError, ValueError):
        return {}


def _save_state(state):
    with open(BACKUP_STATE, "w") as f:
        json.dump(state, f)


def offsite(now=None):
    """Every branch as one git bundle (restore: git clone <file>.bundle), plus the files GitHub never
    gets: player tags (games/*/shifts-*.json) and the scoreboard readings behind each clock map
    (games/*/ocr.jsonl: rebuilding them means reading the whole video again). Never the alert settings
    or any other secret. Skipped when the last copy is under a week old (remembered here, in
    .backup-state.json), or when this Mac has no iCloud Drive.
    macOS keeps background jobs (the LaunchAgents) out of iCloud Drive unless their program has Full
    Disk Access: then the copy waits for the next run from Terminal, and the phone hears about it once,
    when the last copy is two weeks old."""
    import glob
    import tarfile
    now = now or datetime.datetime.now()
    if not os.path.isdir(os.path.dirname(OFFSITE)):
        log(f"offsite copy: skipped ({os.path.dirname(OFFSITE)} doesn't exist on this machine)")
        return True
    state = _state()
    last = state.get("offsite_last")
    if last and now.timestamp() - last < OFFSITE_DAYS * 86400:
        return True
    stamp = now.strftime("%Y-%m-%d")
    bundle = os.path.join(OFFSITE, f"rdl-{stamp}.bundle")
    tmp = bundle + ".part"
    try:
        os.makedirs(OFFSITE, exist_ok=True)
        os.listdir(OFFSITE)                         # blocked in the background: find out before building 17 MB
        for old in glob.glob(os.path.join(OFFSITE, "*.part")):         # an earlier run cut short
            os.remove(old)
        r = subprocess.run(["git", "-C", HERE, "bundle", "create", tmp, "HEAD", "--branches", "--remotes"], capture_output=True, text=True)
        ok = r.returncode == 0 and subprocess.run(["git", "-C", HERE, "bundle", "verify", tmp], capture_output=True).returncode == 0
        if not ok:
            log(f"offsite copy: FAILED ({(r.stderr or '').strip()[:200]})")
            if os.path.exists(tmp):
                os.remove(tmp)
            return streak("offsite", False, f"{app_name()}: weekly copy failing",
                          f"The Mac couldn't make its weekly copy outside GitHub 3 times in a row. See {home_path(LOG)}.")
        os.replace(tmp, bundle)
        tags = sorted(glob.glob(os.path.join(HERE, "games", "*", "shifts-*.json")) + glob.glob(os.path.join(HERE, "games", "*", "ocr.jsonl")))
        if tags:
            with tarfile.open(os.path.join(OFFSITE, f"rdl-local-{stamp}.tar.gz"), "w:gz") as t:
                for p in tags:
                    t.add(p, arcname=os.path.relpath(p, HERE))
        for kind in ("rdl-[0-9]*.bundle", "rdl-local-*.tar.gz"):        # keep the newest OFFSITE_KEEP of each
            for old in sorted(glob.glob(os.path.join(OFFSITE, kind)))[:-OFFSITE_KEEP]:
                os.remove(old)
    except PermissionError:
        # macOS: a background job may not look into iCloud Drive (it can create a file there, but not
        # list or rename one), so nothing is built until a run from Terminal
        try:
            os.remove(tmp)
        except OSError:
            pass
        since = state.get("offsite_last") or state.setdefault("offsite_waiting_since", now.timestamp())
        overdue = now.timestamp() - since >= 2 * OFFSITE_DAYS * 86400
        log("offsite copy: waiting for a run from Terminal (macOS keeps background jobs out of iCloud Drive)")
        if overdue and not state.get("offsite_told"):
            notify(f"{app_name()}: weekly copy overdue",
                   "No copy outside GitHub in two weeks: macOS keeps the Mac's background updates out of iCloud "
                   f"Drive. Run `python3 update.py --quick` in Terminal in {home_path(HERE)} to make one.")
            state["offsite_told"] = True
        _save_state(state)
        return True
    state = _state()
    state.update(offsite_last=now.timestamp())
    state.pop("offsite_waiting_since", None)
    state.pop("offsite_told", None)
    _save_state(state)
    log(f"offsite copy: {os.path.basename(bundle)} ({os.path.getsize(bundle) / 1e6:.0f} MB), {len(tags)} local-only files (tags, scoreboard readings)")
    return streak("offsite", True, "", "")


def streak(key, ok, title, message):
    """Count failures in a row (per key, kept in .backup-state.json); on the third, tell the phone: the
    cloud can't see the Mac, and a failure only in update.log is one nobody reads. Returns ok."""
    try:
        state = json.load(open(BACKUP_STATE))
    except (OSError, ValueError):
        state = {}
    n = 0 if ok else state.get(key, 0) + 1
    state[key] = n
    with open(BACKUP_STATE, "w") as f:
        json.dump(state, f)
    if n == 3:
        notify(title, message)
    return ok


def _backup_result(repo, ok):
    name = os.path.basename(repo)
    if ok:
        streak("secret-" + name, True, "", "")       # a clean run ends a secret-found streak too
    return streak(name, ok, f"{app_name()}: Mac backup failing",
                  f"The Mac couldn't back up {name} to GitHub 3 times in a row, so the cloud job isn't getting "
                  f"your code or data. See {home_path(LOG)}.")


def ops_topic():
    """The private ops channel for system messages (publishing, backups, GitHub's schedule): the
    NTFY_OPS_TOPIC environment variable, else ntfy_ops_topic in the tracker's local config. Until one is
    set, the family alert channel, as before. Never committed, never printed."""
    import paths
    topic = os.environ.get("NTFY_OPS_TOPIC", "").strip()
    if topic:
        return topic
    try:
        with open(os.path.join(paths.TRACKER, "config.json")) as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return ""
    return (cfg.get("ntfy_ops_topic") or cfg.get("ntfy_topic") or "").strip()


def notify(title, message):
    """A push to the private ops channel (ops_topic), from the Mac. A plain-ASCII title goes in ntfy's
    headers, to the channel's own address, as it always has; any other (an app or team name with an
    accent or a curly apostrophe) goes as JSON (ntfy's "publish as JSON"), since an HTTP header can't
    carry it, so it arrives as written instead of the message failing."""
    try:
        import urllib.request
        topic = ops_topic()
        if not topic:
            return
        if title.isascii():
            req = urllib.request.Request(f"https://ntfy.sh/{topic}", data=message.encode("utf-8"),
                                         headers={"Title": title, "Priority": "4", "Tags": "warning"})
        else:
            body = {"topic": topic, "title": title, "message": message, "priority": 4, "tags": ["warning"]}
            req = urllib.request.Request("https://ntfy.sh/", data=json.dumps(body).encode("utf-8"),
                                         headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=20).read()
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
    g2 = lambda r_, *a: subprocess.run(["git", "-C", r_, *a], capture_output=True, text=True)
    try:
        pull(g2, HERE)
    except CodeConflict as e:
        log(f"  {e}")
    r = _private_git("push", "-q", "origin", "HEAD")
    if r.returncode != 0:
        log(f"COULDN'T SHARE THE {'HOLD' if on else 'RELEASE'} WITH THE CLOUD JOB ({r.stderr.strip()[:160]}). "
            + ("It will publish over the rollback at its next run: fix the push (or run this again) now."
               if on else "The cloud still thinks the site is held and won't publish."))
        return False
    return True


def rollback(which):
    """Put the published site back to an earlier publish, then hold it there. which: a publish's id from the
    list (exact, so a publish landing in between can't shift it), or a count of publishes back; None lists
    the recent publishes."""
    git = lambda *a: subprocess.run(["git", "-C", SITE, *a], capture_output=True, text=True)
    git("fetch", "-q", "origin")
    git("reset", "-q", "--hard", f"origin/{SITE_BRANCH}")
    commits = git("log", "--format=%h|%H|%ad|%s", "--date=format:%a %b %d %-I:%M %p", "-30").stdout.strip().splitlines()
    if which is None:
        print("Recent publishes (newest first; 0 is what's live now). To put the site back to one of them:\n"
              "  python3 update.py --rollback ID   (its id from this list: exact, even if another publish lands first)")
        for i, c in enumerate(commits[:15]):
            h, _full, when, msg = c.split("|", 3)
            print(f"  {i:2d}  {h}  {when}  {msg[:80]}")
        return True
    which = str(which).strip()
    if re.fullmatch(r"\d{1,3}", which):
        n = int(which)
        if not 1 <= n < min(len(commits), 15):
            print(f"pick 1-{min(len(commits), 15) - 1}, or a publish's id from the list")
            return False
    elif re.fullmatch(r"[0-9a-fA-F]{7,40}", which):
        full = [c.split("|")[1] for c in commits]
        hits = [i for i, f in enumerate(full) if f.startswith(which.lower())]
        if not hits:
            print(f"{which} isn't one of the last {len(commits)} publishes: run --rollback with nothing after it for the list")
            return False
        n = hits[0]
        if n == 0:
            print(f"{which} is what's live now: pick an earlier publish from the list")
            return False
    else:
        print("give a publish's id from the list (or how many publishes back)")
        return False
    target = commits[n].split("|")[0]
    git("reset", "-q", "--hard", target)            # that version's files...
    git("reset", "-q", "--soft", f"origin/{SITE_BRANCH}")     # ...as a new publish on top (history is kept)
    git("commit", "-q", "-m", f"Roll back to {target} ({n} publishes back)")
    r = git("push", "-q", "origin", "HEAD")
    if r.returncode != 0:
        print(f"push failed: {r.stderr.strip()[:200]}")
        return False
    if not _hold(True, f"rolled back to {target}"):
        return False                                  # rolled back, but not held: said loudly above; exit 1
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
        p = paths.repo_data(HERE, f, league=D3W)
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
            with open(paths.site_data(SITE, "season.json", league=D3W)) as f:
                old = json.load(f)
        with open(paths.site_data(tmp, "season.json", league=D3W)) as f:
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
    global STARTED
    import time
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-push", action="store_true")
    ap.add_argument("--no-video", action="store_true")
    ap.add_argument("--quick", action="store_true", help="just rebuild the site from what's here and publish")
    ap.add_argument("--cloud", action="store_true", help="GitHub Actions: sheets, ratings, publish (no video/backup)")
    ap.add_argument("--all", action="store_true", help="on the Mac: also refresh sheets and ratings")
    ap.add_argument("--dry-run", action="store_true", help="build a copy, check it, show what would change; publish nothing")
    ap.add_argument("--rollback", nargs="?", const="", default=None, metavar="ID",
                    help="put the site back to a publish (its id from the list, or how many back) and hold it; "
                         "nothing after it: list recent publishes")
    ap.add_argument("--release", action="store_true", help="end a hold and publish normally")
    a = ap.parse_args()
    if a.rollback is not None:
        return rollback(a.rollback or None)
    if a.dry_run:
        return dry_run()
    if a.release:
        if not _hold(False):
            return False
        log("hold released")
    STARTED = time.monotonic()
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
    named = leagues_named() if ok else []
    if named:
        build_leagues(a, named)     # never fails the run: D3 women's publishes whatever happens to the others
    if ok and a.cloud:
        step("game-day marker", game_day_marker)
    if not a.no_push and not a.cloud:
        # main on GitHub first, then the site: the site never runs code that only this Mac has (and the
        # cloud job, which builds from main, would put the old code back at its next run)
        if not step("backup", backup):
            log("not publishing: main isn't on GitHub yet (see the backup line above)")
            ok = False
    if ok and not a.no_push:
        ok = step("publish", push)
        if not a.cloud:
            streak("publish", ok, f"{app_name()}: Mac can't publish",
                   f"The Mac's last 3 tries to publish the site failed. See {home_path(LOG)}.")
    if not a.cloud and not a.no_push:
        step("offsite copy", offsite)
    if a.cloud and FAILED:
        log(f"update done, but these steps failed: {', '.join(FAILED)} (the job is marked failed so it shows)")
        return False
    log("update done" if ok else "update done, but not published; will retry")
    return ok


if __name__ == "__main__":
    main()
