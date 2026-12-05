#!/usr/bin/env python3
"""Rehearse the preview's gate on this Mac before GitHub runs it: build a clean copy the way preview.yml's
checkout has it, then run the strict gate there.

The clean copy holds only what a commit of this folder would hold (tracked files, plus new files that
aren't ignored, as they are now on disk), so nothing from data/cache, alerts/config.json, update.log or
any other Mac-only file. It gets a throwaway git repository of its own (a checkout has one; no remote).
Its site/ is the published site (the gh-pages branch as this copy last fetched it), with next's own build
over it (export_site.py --out site, as preview.yml does: today's data, read from the schools' sites, so
it needs the network and takes a few minutes; --web-only builds only the app, for a quick look). The
alert channel's settings (site/alerts/config.json) are left out; the gate doesn't read them.

  python3 tools/preview_rehearse.py                  the whole strict gate in a clean copy (test.py --strict)
  python3 tools/preview_rehearse.py --suites "tools,health check"
                                                     only those suites (test.py's names), strict: a skip fails
  python3 tools/preview_rehearse.py --list           the suites' names
  options: --out DIR (default: a new folder in the system's temp space), --keep (don't delete it after),
           --site-ref REF (default origin/gh-pages), --committed (only what's committed at HEAD),
           --web-only (next's app over the published data, no crawl: the data checks then fail, since
           next's data has files the published site's doesn't)

Nothing is pushed, fetched or published; this copy and its git are only read. The gate runs as preview.yml
runs it: offline, TZ America/New_York, with no GitHub token or alert channel in its environment.
"""
import argparse
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEAVE_OUT = ("alerts/config.json",)        # in the published site, never copied into a rehearsal
SECRETS = ("GITHUB_TOKEN", "GH_TOKEN", "NTFY_TOPIC", "NTFY_OPS_TOPIC", "GITHUB_REPOSITORY", "GITHUB_WORKFLOW_REF",
           "VAPID_PRIVATE_KEY", "SUPABASE_SECRET_KEY", "PREVIEW_DEPLOY_KEY", "RDL_TRACKER_DIR", "RDL_CLOUD")


def git(*a, binary=False):
    r = subprocess.run(["git", "-C", HERE, *a], capture_output=True, text=not binary)
    if r.returncode != 0:
        err = r.stderr.decode(errors="replace") if binary else r.stderr
        raise RuntimeError(f"git {' '.join(a)}: {err.strip()}")
    return r.stdout


def out_problem(out):
    """Why `out` can't hold the rehearsal, or None: it must be new or empty, and outside this copy."""
    real = os.path.realpath(out)
    if real == os.path.realpath(HERE) or real.startswith(os.path.realpath(HERE) + os.sep):
        return f"{out} is inside this copy"
    if os.path.exists(real) and (not os.path.isdir(real) or os.listdir(real)):
        return f"{out} already has files in it"
    return None


def extract(tar_bytes, dest, leave_out=()):
    """Unpack a git archive into dest, without the paths in leave_out (and nothing outside dest)."""
    with tarfile.open(fileobj=io.BytesIO(tar_bytes)) as t:
        for m in t.getmembers():
            name = m.name.lstrip("./")
            if name in leave_out or m.issym() or m.islnk():
                continue
            target = os.path.realpath(os.path.join(dest, name))
            if not target.startswith(os.path.realpath(dest) + os.sep):
                continue
            if m.isdir():
                os.makedirs(target, exist_ok=True)
            elif m.isfile():
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with t.extractfile(m) as src, open(target, "wb") as f:
                    shutil.copyfileobj(src, f)
                os.chmod(target, m.mode & 0o755 | 0o600)


def commit_files():
    """What a commit of this folder would hold: tracked files and new ones that aren't ignored."""
    names = git("ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
    return sorted({n for n in names if n and os.path.isfile(os.path.join(HERE, n))})


def build(out, site_ref="origin/gh-pages", committed=False):
    """The clean copy in `out`, with site/ from site_ref and next's app built over it."""
    os.makedirs(out, exist_ok=True)
    if committed:
        extract(git("archive", "HEAD", binary=True), out)
    else:
        for n in commit_files():
            dst = os.path.join(out, n)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(os.path.join(HERE, n), dst)
    # a checkout has git (some tests read the tracked files): a throwaway repository of its own, in the
    # clean copy only, with no remote (nothing in it can reach GitHub)
    for cmd in (["init", "-q"], ["add", "-A"],
                ["-c", "user.name=rehearsal", "-c", "user.email=rehearsal@localhost", "-c", "commit.gpgsign=false",
                 "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "rehearsal"]):
        r = subprocess.run(["git", "-C", out, *cmd], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"git {cmd[-1]} in the clean copy: {r.stderr.strip()}")
    site = os.path.join(out, "site")
    os.makedirs(site, exist_ok=True)
    extract(git("archive", site_ref, binary=True), site, LEAVE_OUT)
    return site


def gate_env():
    env = {k: v for k, v in os.environ.items() if k not in SECRETS}
    env.update(TZ="America/New_York", PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1")
    return env


def suites(out):
    """test.py's suites in the clean copy: [(name, command, cwd, quick)] and its test_env."""
    sys.path.insert(0, out)
    sys.dont_write_bytecode = True             # leave the clean copy as it was built
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("rehearsal_test", os.path.join(out, "test.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m
    finally:
        sys.path.remove(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out")
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--site-ref", default="origin/gh-pages")
    ap.add_argument("--committed", action="store_true")
    ap.add_argument("--suites", help="comma-separated suite names from test.py (default: the whole gate)")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--web-only", action="store_true", help="build only next's app over the published data")
    a = ap.parse_args(argv)
    out = a.out or tempfile.mkdtemp(prefix="rdl-rehearse-")
    problem = out_problem(out) if a.out else None
    if problem:
        print(f"not rehearsing: {problem}")
        return 2
    try:
        site = build(out, a.site_ref, a.committed)
        print(f"clean copy: {out} (site/ from {a.site_ref})")
        env = gate_env()
        py = sys.executable
        if not a.list:
            print("building next's site over the published one" + (" (the app only)" if a.web_only else
                                                                     " (today's data: a few minutes)"))
            r = subprocess.run([py, "export_site.py", *(["--web-only"] if a.web_only else []), "--out", site],
                               cwd=out, env=env, capture_output=True, text=True)
            if r.returncode != 0:
                print("next's build over the published site failed:\n" + (r.stdout + r.stderr)[-2000:])
                return 1
        if a.list or a.suites:
            t = suites(out)
            if a.list:
                print("\n".join(name for name, *_ in t.SUITES))
                return 0
            want = [s.strip() for s in a.suites.split(",") if s.strip()]
            unknown = [w for w in want if w not in {name for name, *_ in t.SUITES}]
            if unknown:
                print(f"no such suite: {', '.join(unknown)} (--list shows them)")
                return 2
            senv = t.test_env()
            for k in SECRETS:
                senv.pop(k, None)
            senv.update(TZ="America/New_York")
            failed = []
            for name, cmd, cwd, _quick in t.SUITES:
                if name not in want:
                    continue
                if not os.path.exists(os.path.join(cwd, cmd[-1])):
                    print(f"  FAIL {name} (not in the clean copy: {cmd[-1]})")
                    failed.append(name)
                    continue
                verbose = ["-v"] if cmd[-1] in t.UNITTEST else []
                r = subprocess.run(cmd + verbose, cwd=cwd, env=senv, capture_output=True, text=True)
                text = r.stdout + r.stderr
                n_skip, why = t.skipped(text)
                ok = r.returncode == 0 and not n_skip
                print(f"  {'ok  ' if ok else 'FAIL'} {name}" + (f"  ({n_skip} skipped: {'; '.join(why)[:300]})" if n_skip else ""))
                if r.returncode != 0:
                    print("       " + text.strip().replace("\n", "\n       ")[-2500:])
                if not ok:
                    failed.append(name)
            print("all passed" if not failed else f"FAILED: {', '.join(failed)}")
            return 0 if not failed else 1
        r = subprocess.run([py, "test.py", "--strict"], cwd=out, env=env)
        return r.returncode
    finally:
        if a.keep:
            print(f"kept: {out}")
        else:
            shutil.rmtree(out, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
