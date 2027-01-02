#!/usr/bin/env python3
"""Build one league other than D3 women's (DESIGN 12.5): crawl, fit, play-by-play and its site data, in a staging
copy, then swap it in whole, or, if anything failed, keep the league's last good data.

  python3 build_league.py <league> [--refresh | --cloud] [--out DIR]

  <league>   a league id from registry/ (never d3-womens-hockey: update.py builds it, in its own process)
  --refresh  fetch fresh copies of the pages the crawl reads (netcache.REFRESH; update.py's full runs)
  --cloud    the cloud job's run: fresh copies, quiet crawl
  --out DIR  the built site (default: site/); the league's data goes to DIR/data/<league>/

One process builds one league: this script sets RDL_LEAGUE before it imports any engine module (league.py), so
run it as its own process (update.py does, for each league RDL_LEAGUES names). No git history, no lock, no
publishing: update.py does those.

How a build goes:
  1. Staging copies: the league's tracked data (data/leagues/<league>/ -> data/leagues/.stage-<league>/, its
     untracked cache/ linked, not copied) and its site data (DIR/data/<league>/ -> DIR/data/.stage-<league>/).
     The engine writes only into them (paths.stage_dir: RDL_LEAGUE_STAGE names the league's staging folder).
  2. Steps: crawl (ratings.crawl), fit (ratings.cmd_fit), play-by-play (pbp.main), export (export_site.write_league:
     never season.json, sheets, Hudl or the build team's predictions).
  3. Completeness: every step finished, every export section ok, no line of the export says "skipped", and every
     file and folder of EXPECTED_SITE and EXPECTED_REPO is there.
  4. Complete: health.json (ok) in the staged site data, then each staging folder replaces the real one by renames
     (swap: the linked cache moved into the staging copy, the real folder renamed aside, the staging one renamed in),
     both swaps with SIGTERM held back so a stop can't land between them; the set-aside copies are removed after.
     Not complete, or stopped (an error, SIGTERM, Ctrl-C): a swap that had begun is rolled back (roll_back), the
     staging copies are removed (the cache moved back first), the real folders are left as they were (the engine
     only ever wrote the staging copies; the uncommitted owner edits there, such as manual.json, are kept), and the
     failure goes into the league's site health.json (its last good build's season and stamps kept, so leagues.json
     still lists the old data). Only if the real tracked folder changed anyway does restore_from_head put the build's
     own files (GENERATED) back as git's HEAD has them.
A staging or set-aside folder left by a run that was killed is cleaned up (or put back, the cache always kept) at the
next run's start (recover).

Exit status: 0 built, 1 not built (the league keeps its old data), 2 usage (unknown league, or D3 women's).
"""
import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import traceback
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import league  # noqa: E402
import paths   # noqa: E402

STEPS = ("crawl", "fit", "pbp", "export")
# what a complete build has in the league's site data and tracked data (a folder: ends "/", must hold a file)
EXPECTED_SITE = ("teams.json", "players.json", "scoreboard.json", "league.json", "ncaa.json", "teams/", "conferences/")
EXPECTED_REPO = ("ratings.json", "boxscores.json", "unmatched-names.json")
LINKED = ("cache",)             # the league's untracked raw pages (DESIGN 12.5): linked into the staging copy, not copied
SKIPPED = re.compile(r"\bskipped\b", re.I)
HEALTH = "health.json"


class Tee:
    """Passes writes through to a stream and keeps every line, so the export's output can be checked after."""

    def __init__(self, stream):
        self.stream, self.lines, self._part = stream, [], ""

    def write(self, s):
        self.stream.write(s)
        text = self._part + s
        *done, self._part = text.split("\n")
        self.lines += done
        return len(s)

    def flush(self):
        self.stream.flush()

    def all(self):
        return self.lines + ([self._part] if self._part else [])


def stage_of(real):
    """The staging folder next to a real one (.stage-<name>), and the set-aside name used during the swap."""
    d, name = os.path.split(real)
    return os.path.join(d, ".stage-" + name), os.path.join(d, ".old-" + name)


def _move_linked(src, dst, linked):
    """Move each linked folder (real, not a link) from src into dst where dst lacks it: the untracked cache is only ever
    moved, never copied or removed."""
    for n in linked:
        a, b = os.path.join(src, n), os.path.join(dst, n)
        if os.path.isdir(a) and not os.path.islink(a) and os.path.isdir(dst) and not os.path.lexists(b):
            os.rename(a, b)


def recover(real, linked=()):
    """Clean up after a run that was stopped (killed, or a swap that failed part-way): the real folder ends up as the
    newest complete one there is and every linked folder (the untracked cache) inside it, never deleted.
      - a set-aside folder (.old-<name>) whose real one is gone is put back (the swap stopped between its renames);
      - a set-aside folder next to a real one (the swap finished, its removal didn't) gives up its linked folders to the
        real one if it lacks them, then is removed;
      - a staging folder gives its linked folders back to the real one (the swap moves them there first), then is removed."""
    stage, old = stage_of(real)
    if os.path.isdir(old):
        if not os.path.exists(real):
            os.rename(old, real)
        else:
            _move_linked(old, real, linked)
            shutil.rmtree(old)
    if os.path.lexists(stage):
        if os.path.isdir(real):
            _move_linked(stage, real, linked)
        shutil.rmtree(stage) if not os.path.islink(stage) else os.remove(stage)


def roll_back(real, linked=()):
    """After a failed build: put back the real folder as it was before this run, if a swap had begun (its set-aside
    copy, .old-<name>, is the old one; the new one in its place goes), the linked folders with it. Returns whether
    anything was put back."""
    stage, old = stage_of(real)
    if not os.path.isdir(old):
        if os.path.isdir(stage):
            _move_linked(stage, real, linked)      # moved into the staging copy, the swap's first step, and no further
        return False
    if os.path.lexists(real):
        _move_linked(real, old, linked)
        shutil.rmtree(real)
    os.rename(old, real)
    return True


def copy_into_stage(real, stage, linked=()):
    """stage = a copy of real (an empty folder if real doesn't exist yet); each name in linked is a link to real's
    instead of a copy (untracked caches: big, and not part of what's swapped). Each linked folder is made in real first
    if it isn't there (a league's first build), so what the build caches lives in the real folder from the start and a
    first build that fails or is stopped keeps it."""
    os.makedirs(os.path.dirname(stage), exist_ok=True)
    for n in linked:
        os.makedirs(os.path.join(real, n), exist_ok=True)
    if os.path.isdir(real):
        shutil.copytree(real, stage, symlinks=True, ignore=lambda d, names: [n for n in names if d == real and n in linked])
        for n in linked:
            if os.path.isdir(os.path.join(real, n)):
                os.symlink(os.path.join(real, n), os.path.join(stage, n))
    else:
        os.makedirs(stage)


def swap(stage, real, linked=()):
    """Put the staging folder in the real one's place, by renames only: the staging copy's links to the linked folders
    go and the real linked folders move into it (so they never live only in the set-aside copy), the real folder is
    renamed aside (.old-<name>), the staging one renamed in. The set-aside copy is left for finish_swap. A stop part-way
    is undone by roll_back (this run) or recover (the next)."""
    _, old = stage_of(real)
    had = os.path.isdir(real)
    for n in linked:
        p = os.path.join(stage, n)
        if os.path.islink(p):
            os.remove(p)
        if had and os.path.isdir(os.path.join(real, n)) and not os.path.lexists(p):
            os.rename(os.path.join(real, n), p)
    if had:
        os.rename(real, old)
    os.rename(stage, real)


def finish_swap(real):
    """Remove the set-aside copy a finished swap left (a stop here is finished by the next run's recover)."""
    _, old = stage_of(real)
    if os.path.isdir(old):
        shutil.rmtree(old)


class sigterm_held:
    """SIGTERM (update.py's timeout) held back while both swaps run, so a stop can't land between two renames;
    delivered as soon as they're done. Where signals can't be masked (not the main thread, no pthread_sigmask) a
    no-op: roll_back and recover still put things right."""

    def __enter__(self):
        self.old = None
        if hasattr(signal, "pthread_sigmask"):
            try:
                self.old = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
            except (OSError, ValueError, RuntimeError):
                self.old = None
        return self

    def __exit__(self, *exc):
        if self.old is not None:
            signal.pthread_sigmask(signal.SIG_SETMASK, self.old)
        return False


# the files and folders a build writes in a league's tracked data: all restore_from_head ever touches (never manual.json,
# the owner's hand corrections, nor anything else someone put there)
GENERATED = ("ratings.json", "boxscores.json", "predlog.json", "schedules", "ncaa-days.json", "ncaa-upcoming.json",
             "live-folders.json", "unmatched-names.json", "rosters.json", "d3-sites.json", "ncaa-fixtures")


def restore_from_head(real, root=None):
    """Put the build's own files in the league's tracked data (GENERATED) back as git's HEAD has them: the last resort
    when a failed build changed the real folder and roll_back couldn't undo it. Only in a git checkout whose HEAD has
    files there; returns what it did, in words."""
    root = root or HERE
    rel = os.path.relpath(real, root)
    try:
        r = subprocess.run(["git", "-C", root, "ls-tree", "-r", "--name-only", "HEAD", "--", rel],
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        return f"not restored from git ({e})"
    if r.returncode != 0:
        return "not a git checkout: left as it was"
    tracked = [x for x in r.stdout.splitlines() if x.strip()]
    wanted = sorted({"/".join(x.split("/")[:len(rel.split(os.sep)) + 1]) for x in tracked}
                    & {"/".join(rel.split(os.sep) + [n]) for n in GENERATED})
    if not wanted:
        return "none of its files in git's HEAD: left as it was"
    r = subprocess.run(["git", "-C", root, "checkout", "HEAD", "--"] + wanted, capture_output=True, text=True, timeout=120)
    return ("its generated files restored from git's HEAD" if r.returncode == 0
            else f"git couldn't restore it: {r.stderr.strip()[:200]}")


def digest(folder, skip=LINKED):
    """{rel: sha1} of every file in a folder, its linked folders (the cache) left out: to tell whether a failed build
    changed the real folder."""
    import hashlib
    out = {}
    for d, dirs, files in os.walk(folder):
        if d == folder:
            dirs[:] = [x for x in dirs if x not in skip]
        for f in files:
            p = os.path.join(d, f)
            if os.path.islink(p):
                continue
            with open(p, "rb") as fh:
                out[os.path.relpath(p, folder)] = hashlib.sha1(fh.read()).hexdigest()
    return out


def missing(site_dir, repo_dir):
    """The files and folders a complete build has that these don't (EXPECTED_SITE, EXPECTED_REPO)."""
    out = []
    for base, names, label in ((site_dir, EXPECTED_SITE, "site"), (repo_dir, EXPECTED_REPO, "data")):
        for n in names:
            p = os.path.join(base, n.rstrip("/"))
            ok = (os.path.isdir(p) and any(os.scandir(p))) if n.endswith("/") else os.path.isfile(p)
            if not ok:
                out.append(f"{label}: {n}")
    return out


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True)
    os.replace(path + ".tmp", path)


def now_iso():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def run_steps(L, stage_site_root, refresh, cloud, done=None):
    """The build itself, in this process (RDL_LEAGUE and RDL_LEAGUE_STAGE already set): {step: "ok" | why not},
    the export's {section: "ok" | "skipped: ..."} and the export's output lines. `done` (the caller's health steps) is
    filled as each step ends, so a stop (SIGTERM, Ctrl-C), re-raised here, still leaves which steps had finished."""
    import netcache
    netcache.REFRESH = bool(refresh or cloud)           # passed explicitly (never left to a module default)
    import ratings
    import pbp
    import export_site
    done = {} if done is None else done
    sections, lines = {}, []
    for name in STEPS:
        try:
            if name == "crawl":
                ratings.crawl(verbose=not cloud)
            elif name == "fit":
                ratings.cmd_fit()
            elif name == "pbp":
                pbp.main()
            else:
                tee_out, tee_err = Tee(sys.stdout), Tee(sys.stderr)
                sys.stdout, sys.stderr = tee_out, tee_err
                try:
                    sections = export_site.write_league(stage_site_root)
                finally:
                    sys.stdout, sys.stderr = tee_out.stream, tee_err.stream
                    lines = tee_out.all() + tee_err.all()
                ratings.unmatched_report()     # the names this build couldn't place (DESIGN 12.3), into the staging copy
            done[name] = "ok"
        except BaseException as e:      # noqa: B902  (SystemExit/KeyboardInterrupt too: the build stops there)
            done[name] = f"failed: {type(e).__name__}: {e}"
            traceback.print_exc()
            if not isinstance(e, Exception):
                raise
            break
    return done, sections, lines


def build(league_id, out, refresh=False, cloud=False):
    """Build one league into the site folder `out`; returns its health (what build_league writes to health.json)."""
    L = league.load(league_id)
    if paths.legacy(L):
        raise ValueError(f"{league_id} builds in update.py (export_site.build), never here")
    os.environ.pop(paths.STAGE_ENV, None)                # a stray one never moves the real folders
    real_repo = paths.repo_data(HERE, league=L)          # before RDL_LEAGUE_STAGE is set: the real folders
    real_site = paths.site_data(out, league=L)
    stage_repo, _ = stage_of(real_repo)
    stage_site_top, _ = stage_of(real_site)              # DIR/data/.stage-<league>: a site root of its own
    stage_site = paths.site_data(stage_site_top, league=L)
    recover(real_repo, LINKED)
    recover(real_site)
    old_health = read_json(os.path.join(real_site, HEALTH), {}) or {}
    health = {"league": L.id, "ok": False, "built": now_iso(), "last_good": old_health.get("last_good"),
              "season": old_health.get("season"), "updated": old_health.get("updated"), "v": old_health.get("v"),
              "steps": {}, "sections": {}, "error": None}
    before = digest(real_repo) if os.path.isdir(real_repo) else None
    swapped = False
    try:
        if not isinstance(L.get("live_params"), dict):       # leagues.json would carry null: odds.js's D3 women's settings
            raise ValueError(f"registry/{L.id}/league.json has no live_params (the live model's settings for the app)")
        copy_into_stage(real_repo, stage_repo, LINKED)
        copy_into_stage(real_site, stage_site)
        os.environ[league.ENV] = L.id
        os.environ[paths.STAGE_ENV] = f"{L.id}={stage_repo}"
        done, sections, lines = run_steps(L, stage_site_top, refresh, cloud, health["steps"])
        health["steps"], health["sections"] = done, sections
        problems = [f"{s}: {done.get(s, 'not run')}" for s in STEPS if done.get(s) != "ok"]
        problems += [f"export {k}: {v}" for k, v in sections.items() if v != "ok"]
        problems += [f"export said: {x.strip()}" for x in lines if SKIPPED.search(x)]
        if not problems:
            problems += [f"missing {m}" for m in missing(stage_site, stage_repo)]
        if problems:
            health["error"] = "; ".join(problems)[:2000]
            return health
        import export_site
        import ratings
        v = export_site.data_version(stage_site_top, L)
        stamp = datetime.now().isoformat(timespec="minutes")
        good = dict(health, ok=True, last_good=health["built"], season=ratings.SEASON, v=v,
                    updated=old_health.get("updated") if v == old_health.get("v") and old_health.get("updated") else stamp)
        write_json(os.path.join(stage_site, HEALTH), good)       # a swap that fails keeps the old stamps (health)
        with sigterm_held():               # both swaps or neither: a stop can't land between two renames
            swap(stage_repo, real_repo, LINKED)
            swap(stage_site, real_site)
            swapped = True
            health = good                  # before a held stop is let in: the new data is in place either way
        for real in (real_repo, real_site):
            finish_swap(real)
        return health
    except BaseException as e:      # noqa: B902  an error, SIGTERM (update.py's timeout) or Ctrl-C: keep the old data
        if swapped:                    # the swap finished (a held stop let in as it ended, or finish_swap failed): built
            health = dict(health, note=f"stopped after the swap ({type(e).__name__}: {e})"[:2000])
            return health
        health["error"] = health["error"] or f"{type(e).__name__}: {e}"[:2000]
        if not isinstance(e, Exception):
            health["error"] = "stopped before it finished (" + health["error"] + ")"
        traceback.print_exc()
        return health
    finally:
        os.environ.pop(paths.STAGE_ENV, None)
        if swapped:
            for real in (real_repo, real_site):            # a stop mid-removal: the next run's recover finishes it
                if os.path.isdir(stage_of(real)[1]):
                    shutil.rmtree(stage_of(real)[1], ignore_errors=True)
            if os.path.isdir(stage_site_top):              # the site's staging root, its league folder swapped out of it
                shutil.rmtree(stage_site_top, ignore_errors=True)
        else:
            health["ok"] = False
            try:
                put_back = [roll_back(real_repo, LINKED), roll_back(real_site)]
            except OSError as e:
                put_back = None
                health["error"] = (health["error"] or "") + f"; couldn't put the old folders back ({e}): the next run will"
            for p in (stage_repo, stage_site_top):
                if os.path.lexists(p):
                    if os.path.isdir(real_repo):
                        _move_linked(p, real_repo, LINKED)
                    shutil.rmtree(p, ignore_errors=True)
            changed = before is not None and os.path.isdir(real_repo) and digest(real_repo) != before
            if changed:                    # never expected (the build writes only its staging copy): the last resort
                health["repo_data"] = restore_from_head(real_repo)
            elif put_back and any(put_back):
                health["repo_data"] = "put back as it was (the swap had begun)"
            else:
                health["repo_data"] = "left as it was"
            if put_back is not None or os.path.isdir(real_site) or not os.path.isdir(stage_of(real_site)[1]):
                write_json(os.path.join(real_site, HEALTH), health)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build one league other than D3 women's (DESIGN 12.5).")
    ap.add_argument("league")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--refresh", action="store_true", help="fetch fresh copies of the pages the crawl reads")
    g.add_argument("--cloud", action="store_true", help="the cloud job's run (fresh copies, quiet crawl)")
    ap.add_argument("--out", default=os.path.join(HERE, "site"), help="the built site (default: site/)")
    a = ap.parse_args(argv)
    try:
        L = league.load(a.league)
    except league.UnknownLeague as e:
        print(f"build_league: {e}", file=sys.stderr)
        return 2
    if paths.legacy(L):
        print(f"build_league: {a.league} builds in update.py, never here", file=sys.stderr)
        return 2
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))    # update.py's timeout: stop cleanly, keep the old data
    t0 = datetime.now()
    h = build(a.league, os.path.abspath(a.out), refresh=a.refresh, cloud=a.cloud)
    secs = (datetime.now() - t0).total_seconds()
    if h["ok"]:
        print(f"build_league: {a.league} built in {secs:.0f} s (data {h['v']})" + (f"; {h['note']}" if h.get("note") else ""))
        return 0
    print(f"build_league: {a.league} not built after {secs:.0f} s; it keeps its last good data "
          f"({h.get('last_good') or 'none yet'}): {h['error']}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
