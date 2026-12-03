#!/usr/bin/env python3
"""Shrink the published site's history (the gh-pages branch grows a few MB a day: every build is a
commit). Keeps the last DAYS days of builds, so a rollback still has them; everything older becomes one
starting commit holding the site as it was then. Each kept build is replayed with the same files,
message and dates, and the result must end on exactly the files that are live now.

Dry run by default (says what it would do). With --yes it force-pushes, guarded: it fails if anyone
published in the meantime (then just run it again), and the Mac's site/ is moved onto the new history.
GitHub frees the old history's space on its own schedule.

  python3 tools/squash_pages.py [--days 14] [--yes]
"""
import argparse
import datetime
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def git(repo, *a, env=None):
    r = subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True, env=env)
    if r.returncode:
        raise RuntimeError(f"git {' '.join(a[:3])}: {r.stderr.strip()[:300]}")
    return r.stdout.strip()


def squash(repo, days=14, push=False, branch="gh-pages", now=None):
    """Returns a short report (dict). Raises if anything doesn't add up."""
    git(repo, "fetch", "-q", "origin", branch)
    head = git(repo, "rev-parse", f"origin/{branch}")
    rows = [line.split("\x1f") for line in git(repo, "log", "--reverse", "--format=%H\x1f%T\x1f%ct\x1f%an\x1f%ae\x1f%aI\x1f%cn\x1f%ce\x1f%cI\x1f%B\x1e",
                                                       head).split("\x1e") if line.strip()]
    rows = [[c.strip("\n") for c in r] for r in rows]
    cutoff = (now or datetime.datetime.now(datetime.timezone.utc)).timestamp() - days * 86400
    keep = [r for r in rows if int(r[2]) >= cutoff]
    old = [r for r in rows if int(r[2]) < cutoff]
    report = {"commits": len(rows), "kept": len(keep), "squashed": len(old), "head": head[:10]}
    if len(old) < 2:
        report["action"] = "nothing to squash"
        return report
    base_env = dict(os.environ)

    def commit(tree, parent, r, message):
        env = dict(base_env, GIT_AUTHOR_NAME=r[3], GIT_AUTHOR_EMAIL=r[4], GIT_AUTHOR_DATE=r[5],
                   GIT_COMMITTER_NAME=r[6], GIT_COMMITTER_EMAIL=r[7], GIT_COMMITTER_DATE=r[8])
        return git(repo, "commit-tree", tree, *(["-p", parent] if parent else []), "-m", message, env=env)

    last_old = old[-1]
    tip = commit(last_old[1], None, last_old, f"Site as of {last_old[8][:10]} ({len(old)} older builds squashed)")
    for r in keep:
        tip = commit(r[1], tip, r, r[9] or "Site")
    if git(repo, "rev-parse", f"{tip}^{{tree}}") != git(repo, "rev-parse", f"{head}^{{tree}}"):
        raise RuntimeError("the new history doesn't end on the live site's files; nothing pushed")
    report["new_head"] = tip[:10]
    if not push:
        report["action"] = "dry run (add --yes to push)"
        return report
    git(repo, "push", "-q", f"--force-with-lease={branch}:{head}", "origin", f"{tip}:refs/heads/{branch}")
    if git(repo, "rev-parse", "--abbrev-ref", "HEAD") == branch:
        git(repo, "reset", "-q", "--hard", tip)
    git(repo, "fetch", "-q", "origin", branch)
    report["action"] = "pushed"
    return report


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--yes", action="store_true", help="really rewrite and push the published history")
    a = ap.parse_args()
    site = os.path.join(HERE, "site")
    try:
        print(squash(site, a.days, push=a.yes))
    except RuntimeError as e:
        sys.exit(f"stopped: {e}")
