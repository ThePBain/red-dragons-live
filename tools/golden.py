#!/usr/bin/env python3
"""Golden build: proof that the build's output stays byte-for-byte the same while the code around it changes.

It builds offline and deterministically in a fresh copy of a tree, as update.py does minus everything that
reads the network: the ratings fit (ratings.cmd_fit, from the tracked box scores) and the site build
(export_site.py, into a new folder). Then it hashes every file the build wrote: every file of the built
site, and every file written into the copy itself (data/ratings.json, data/predictions.json,
data/predlog.json, data/schedules/..., whatever it is: found by what changed in the copy during the build,
not from a list). The answer is fixtures/golden/d3w.json (path -> sha256 and size).

  python3 tools/golden.py --record  [--tree DIR]     build DIR (default: this copy) and write the fixture
  python3 tools/golden.py --compare [--tree DIR] [--allow FILE]
                                                     build DIR and compare it with the fixture: each file
                                                     changed, added or removed, and for JSON the first keys
                                                     that differ; exits 1 on any difference not allowed
  options: --fixture PATH (default fixtures/golden/d3w.json), --keep DIR (keep the build there to look at)

--allow FILE: one path or glob per line (site/..., data/...), then the reason after a "#" (required), e.g.
    site/alerts/config.json   # R0: the alert settings publish team_id
A difference in an allowed path is listed as allowed and doesn't fail the compare.

How it stays the same from run to run (and never touches the tree it's run from):
  - the tree is copied (cp -Rc, a clone on APFS) into a new temp folder, with its Mac-only files (site/,
    alerts/config.json and the alert job's runtime files) left out; the build writes into a new, empty
    folder outside the copy. data/cache (the schools' pages as last read, untracked) IS copied: the build
    reads it with the network blocked. The fixture records a fingerprint of it, and a compare says so when
    it differs (then a difference may come from the cache, not the code).
  - the clock reads 2026-12-04 12:00 America/New_York when the build starts (testenv/fakeclock.py, running
    on from there), TZ is America/New_York, time.sleep returns at once (the retry waits in ratings.py would
    otherwise stall it for many minutes), the network is blocked (testenv/sitecustomize.py, as in the
    gate), PYTHONHASHSEED=0, and it runs under the Mac's Python 3.9 (/usr/bin/python3) when there is one.
  - NORMALIZE lists the only values that legitimately differ between two builds of the same tree, each with
    why; they're replaced before hashing. Nothing else is.

Not part of the gate (a build takes a few minutes); test_golden.py tests this tool's own logic.
"""
import argparse
import fnmatch
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE = os.path.join(HERE, "fixtures", "golden", "d3w.json")
CLOCK = "2026-12-04T12:00:00-05:00"
EPOCH = 1796403600                  # CLOCK in seconds
TZ = "America/New_York"
PY39 = "/usr/bin/python3"
# left out of the copy: its .git (in a git worktree, like ~/rink-tracker-next, that's a pointer to the shared
# repository's index: git run in the copy would change the original's), the published site (the build goes to a
# new folder instead), the alert job's private settings (the build then publishes alerts/config.example.json's,
# as a fresh clone does) and its runtime files
LEAVE_OUT = (".git", "site", "alerts/config.json", "alerts/state.json", "alerts/watch-state.json", "alerts/tracker.log",
             "alerts/.tracker.lock", "alerts/feeds", "update.log", ".update.lock")
# files in the copy that change during a build but aren't the build's output: caches and compiled Python
NOT_OUTPUT = ("data/cache/*", "*/__pycache__/*", "__pycache__/*", "*.pyc")
# the values that legitimately differ between two builds of the same tree: {path: (json keys, why)}
NORMALIZE = {
    "site/version.json": (("built",), "the moment the build finished: the fake clock runs on from its start, so "
                                      "it's the build's own length in seconds (the version hash \"v\" is kept)"),
}
ENV_DROP = ("RDL_TEST_TODAY", "RDL_SEASON", "RDL_CLOUD", "RDL_TEAMS", "RDL_TEST_SITE", "GITHUB_TOKEN", "GH_TOKEN", "NTFY_TOPIC",
            "NTFY_OPS_TOPIC", "GITHUB_REPOSITORY", "GITHUB_WORKFLOW_REF", "FOCUS_PLAYER", "PYTHONSTARTUP")
# the clock runs on from 12:00:00 at real speed, and some times are written to the minute late in the build
# (data/health.json "built", predlog.py's): a build longer than this may cross into 12:01 (it took ~37 s in R0)
MINUTE_STAMPS = 50
KEY_DEPTH = 2                       # JSON: hashes of the values this many keys deep, to say which keys differ...
KEY_CAP = 400                       # ...at most this many per file (every top-level key, then the deeper ones)


# ---------------------------------------------------------------- hashing
def sha(b):
    return hashlib.sha256(b).hexdigest()


def normalized(rel, data):
    """A file's bytes with NORMALIZE's values replaced (same bytes otherwise)."""
    keys = NORMALIZE.get(rel, ((),))[0]
    if not keys:
        return data
    try:
        obj = json.loads(data)
    except ValueError:
        return data
    for k in keys:
        if isinstance(obj, dict) and k in obj:
            obj[k] = "<normalized>"
    return json.dumps(obj, sort_keys=True).encode()


def key_hashes(obj, depth=KEY_DEPTH, path=""):
    """{"a/b": short hash of obj["a"]["b"]} for every key (or list index) down to `depth`, so two versions
    of a JSON file can say which keys differ without keeping either file."""
    out = {}
    items = obj.items() if isinstance(obj, dict) else enumerate(obj) if isinstance(obj, list) else ()
    for k, v in items:
        p = f"{path}/{k}" if path else str(k)
        out[p] = sha(json.dumps(v, sort_keys=True).encode())[:12]
        if depth > 1:
            out.update(key_hashes(v, depth - 1, p))
    return out


def entry(rel, data):
    """What the fixture keeps about one file: its (normalized) sha256 and size, and for JSON its keys' hashes
    (key_hashes, 10 hex digits each; past KEY_CAP only the top-level keys, and "keys_cut": true)."""
    data = normalized(rel, data)
    e = {"sha256": sha(data), "size": len(data)}
    if rel.endswith(".json"):
        try:
            keys = key_hashes(json.loads(data))
        except ValueError:
            return e
        if len(keys) > KEY_CAP:
            keys, e["keys_cut"] = {k: v for k, v in keys.items() if "/" not in k}, True
        e["keys"] = {k: v[:10] for k, v in keys.items()}
    return e


def manifest(files):
    """{rel: entry} for {rel: bytes}."""
    return {rel: entry(rel, files[rel]) for rel in sorted(files)}


# ---------------------------------------------------------------- comparing
def differing_keys(old, new, n=5):
    """The first keys (shallowest first, then in order) whose values differ between two entries' key hashes."""
    a, b = old.get("keys") or {}, new.get("keys") or {}
    paths = set(a) | set(b)
    if old.get("keys_cut") or new.get("keys_cut"):    # deeper keys one side didn't keep: compare the top level
        paths = {k for k in paths if "/" not in k}
    diff = [k for k in sorted(paths, key=lambda p: (p.count("/"), p)) if a.get(k) != b.get(k)]
    top = [k for k in diff if "/" not in k] or diff
    deeper = [k for k in diff if "/" in k and k.split("/")[0] in top]
    shown = (top + deeper)[:n]
    more = len(top) + len(deeper) - len(shown)
    return [f"{k} ({'added' if k not in a else 'removed' if k not in b else 'changed'})" for k in shown] + \
        ([f"... {more} more"] if more > 0 else [])


def load_allow(path):
    """[(glob, reason)] from an --allow file; a line without a reason is an error."""
    out = []
    with open(path) as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            pat, _, why = line.partition("#")
            if not why.strip():
                raise SystemExit(f"golden: {path}:{n}: {pat.strip()} has no reason (write it after a #)")
            out.append((pat.strip(), why.strip()))
    return out


def allowed(rel, allow):
    return next((why for pat, why in allow if fnmatch.fnmatchcase(rel, pat)), None)


def compare(old, new, allow=()):
    """(lines, failed) comparing two manifests: every changed, added and removed file, allowed or not."""
    lines, failed = [], False
    for rel in sorted(set(old) | set(new)):
        a, b = old.get(rel), new.get(rel)
        if a and b and a["sha256"] == b["sha256"]:
            continue
        what = "added" if a is None else "removed" if b is None else "changed"
        why = allowed(rel, allow)
        detail = f"{a['size']} -> {b['size']} bytes" if what == "changed" else f"{(a or b)['size']} bytes"
        lines.append(f"  {what:8s} {rel}  ({detail}){'  [allowed: ' + why + ']' if why else ''}")
        if what == "changed" and (a.get("keys") or b.get("keys")):
            ks = differing_keys(a, b)
            if ks:
                lines.append("           keys: " + ", ".join(ks))
        failed = failed or not why
    return lines, failed


# ---------------------------------------------------------------- building
def snapshot(root):
    """{rel: (size, mtime_ns)} of every file under root ("/"-separated paths, .git left out)."""
    out = {}
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x != ".git"]
        for f in files:
            p = os.path.join(d, f)
            st = os.lstat(p)
            out[os.path.relpath(p, root).replace(os.sep, "/")] = (st.st_size, st.st_mtime_ns)
    return out


def written(before, after):
    """Paths the build created or rewrote (by size and modification time), its caches left out."""
    return sorted(rel for rel, st in after.items() if before.get(rel) != st
                  and not any(fnmatch.fnmatchcase(rel, p) for p in NOT_OUTPUT))


def cache_fingerprint(root):
    """A hash of data/cache (every file's path, size, modification time and content): the build's inputs
    that git doesn't hold."""
    h = hashlib.sha256()
    base = os.path.join(root, "data", "cache")
    snap = snapshot(base) if os.path.isdir(base) else {}
    for rel in sorted(snap):
        if rel.endswith(".lock"):
            continue
        h.update(f"{rel}\0{snap[rel][0]}\0{snap[rel][1]}\0".encode())
        with open(os.path.join(base, rel), "rb") as f:
            h.update(sha(f.read()).encode())
    return h.hexdigest()


def copy_tree(src, dst):
    """A fresh copy of src at dst (cp -Rc: an APFS clone, with modification times), without LEAVE_OUT."""
    r = subprocess.run(["cp", "-Rc", src, dst], capture_output=True, text=True)
    if r.returncode != 0:          # not APFS (or not macOS): a plain copy, times kept
        shutil.rmtree(dst, ignore_errors=True)
        shutil.copytree(src, dst, symlinks=True)
    for rel in LEAVE_OUT:
        p = os.path.join(dst, rel)
        if os.path.isdir(p) and not os.path.islink(p):
            shutil.rmtree(p)
        elif os.path.lexists(p):
            os.remove(p)


CHILD = r"""
import os, runpy, sys, time
root, out, epoch = sys.argv[1], sys.argv[2], float(sys.argv[3])
sys.path.insert(0, os.path.join(root, "testenv"))
import fakeclock
fakeclock.fake_now(epoch)
time.sleep = lambda s: None
os.chdir(root)
sys.path.insert(0, root)
import ratings
ratings.cmd_fit()               # update.py's ratings step without its crawl: the fit reads data/boxscores.json
sys.argv = ["export_site.py", "--out", out]
runpy.run_path(os.path.join(root, "export_site.py"), run_name="__main__")
"""


def python():
    return PY39 if os.path.exists(PY39) else sys.executable


def build_env(root):
    env = {k: v for k, v in os.environ.items() if k not in ENV_DROP}
    env.update(PYTHONPATH=os.path.join(root, "testenv"), RDL_TEST_OFFLINE="1", PYTHONHASHSEED="0", TZ=TZ,
               RDL_TRACKER_DIR=os.path.join(root, "alerts"), PYTHONDONTWRITEBYTECODE="1")
    return env


def build(tree, keep=None, log=print):
    """Build `tree` in a fresh copy: ({rel: bytes} of everything the build wrote, info). Site files are
    "site/<path>", files written into the copy their own path. The tree itself is only read."""
    tree = os.path.abspath(tree)
    if not os.path.exists(os.path.join(tree, "export_site.py")):
        raise SystemExit(f"golden: {tree} isn't a copy of the project (no export_site.py)")
    work = tempfile.mkdtemp(prefix="rdl-golden-")
    try:
        root, out = os.path.join(work, "tree"), os.path.join(work, "site")
        log(f"golden: copying {tree} ...")
        copy_tree(tree, root)
        before = snapshot(root)
        fingerprint = cache_fingerprint(root)
        t = time.time()
        log(f"golden: building offline at {CLOCK} ({python()}) ...")
        r = subprocess.run([python(), "-c", CHILD, root, out, str(EPOCH)], cwd=root, env=build_env(root),
                           capture_output=True, text=True)
        with open(os.path.join(work, "build.log"), "w") as f:
            f.write(r.stdout + r.stderr)
        if r.returncode != 0:
            raise SystemExit(f"golden: the build failed ({r.returncode}):\n" + (r.stdout + r.stderr)[-3000:])
        took = time.time() - t
        log(f"golden: built in {took:.0f} s")
        if took > MINUTE_STAMPS:
            log(f"golden: WARNING: the build took over {MINUTE_STAMPS} s; times it writes to the minute late in the build "
                "(data/health.json \"built\", the prediction log's) may read 12:01 instead of 12:00, a difference "
                "that is the clock's, not the code's")
        files = {}
        for rel in written(before, snapshot(root)):
            with open(os.path.join(root, rel), "rb") as f:
                files[rel] = f.read()
        for rel in snapshot(out):
            with open(os.path.join(out, rel), "rb") as f:
                files["site/" + rel] = f.read()
        info = {"clock": CLOCK, "tz": TZ, "python": subprocess.run([python(), "-c", "import platform; print(platform.python_version())"],
                                                                   capture_output=True, text=True).stdout.strip(),
                "cache": fingerprint, "tree_head": git_head(tree)}
        if keep:
            if os.path.exists(keep):
                shutil.rmtree(keep)
            shutil.copytree(work, keep, symlinks=True)
            log(f"golden: build kept in {keep} (tree/, site/, build.log)")
        return files, info
    finally:
        shutil.rmtree(work, ignore_errors=True)


def git_head(tree):
    r = subprocess.run(["git", "-C", tree, "rev-parse", "--short", "HEAD"], capture_output=True, text=True)
    dirty = subprocess.run(["git", "-C", tree, "status", "--porcelain", "--untracked-files=no"], capture_output=True, text=True)
    return (r.stdout.strip() or "?") + ("+changes" if dirty.stdout.strip() else "")


def record(files, info, path):
    doc = {"about": "tools/golden.py: every file a deterministic offline build writes, with its sha256 and size",
           "normalized": {k: {"keys": list(v[0]), "why": v[1]} for k, v in NORMALIZE.items()},
           **info, "files": manifest(files)}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    files = doc.pop("files")
    head = json.dumps(doc, indent=1, sort_keys=True)          # one line per file, so a re-record diffs by file
    body = ",\n".join(f"  {json.dumps(rel)}: {json.dumps(files[rel], sort_keys=True, separators=(',', ':'))}" for rel in files)
    with open(path, "w") as f:
        f.write(head[:-2] + ',\n "files": {\n' + body + "\n }\n}\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Record or compare the golden build (see the top of this file).")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--record", action="store_true")
    mode.add_argument("--compare", action="store_true")
    ap.add_argument("--tree", default=HERE, help="the copy of the project to build (only read)")
    ap.add_argument("--fixture", default=FIXTURE)
    ap.add_argument("--allow", help="paths or globs allowed to differ, each with its reason after a #")
    ap.add_argument("--keep", help="keep the build here to look at")
    a = ap.parse_args(argv)
    allow = load_allow(a.allow) if a.allow else []
    if a.compare and not os.path.exists(a.fixture):
        raise SystemExit(f"golden: no fixture at {a.fixture}: record one first (--record)")
    files, info = build(a.tree, a.keep)
    if a.record:
        record(files, info, a.fixture)
        print(f"golden: recorded {len(files)} files ({info['tree_head']}) in {a.fixture}")
        return 0
    with open(a.fixture) as f:
        old = json.load(f)
    for k in ("python", "tz", "clock"):
        if old.get(k) != info[k]:
            print(f"golden: note: recorded with {k} {old.get(k)}, built with {info[k]}")
    if old.get("cache") != info["cache"]:
        print("golden: note: data/cache isn't what it was when the fixture was recorded; a difference below may "
              "come from the cached pages, not the code")
    lines, failed = compare(old["files"], manifest(files), allow)
    print(f"golden: {len(files)} files built from {info['tree_head']}, fixture from {old.get('tree_head')}")
    print("\n".join(lines) if lines else "golden: identical")
    if lines:
        counts = {w: sum(1 for x in lines if x.startswith(f"  {w} ")) for w in ("changed", "added", "removed")}
        print(f"golden: {counts['changed']} changed, {counts['added']} added, {counts['removed']} removed; " +
              ("DIFFERENT" if failed else "only allowed differences"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
