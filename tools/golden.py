#!/usr/bin/env python3
"""Golden build: proof that the build's output stays byte-for-byte the same while the code around it changes.

Two goldens, both offline and deterministic, each built in a fresh copy of a tree:

THE SITE GOLDEN (fixtures/golden/d3w.json) builds as update.py does minus everything that reads the network:
the ratings fit (ratings.cmd_fit, from the tracked box scores) and the site build (export_site.py, into a new
folder), reading the schools' pages from the tree's data/cache (untracked: the fixture records a fingerprint
of it, and a compare says when it differs).

THE REPLAY GOLDEN (fixtures/golden/d3w-replay.json, DESIGN 12.1) runs update.py --cloud's own build steps
(REPLAY_STEPS, through update.step: box-score backfill -> ratings crawl -> cmd_fit -> pbp.main -> export; no git,
lock, sync, push, backup, offsite, video or game-day marker) from committed inputs only:
  - fixtures/golden/http/: the pages the build requests (schedule pages, NCAA.com days, ...), recorded from
    data/cache (gzip; index.json: url -> file, and "not_recorded": the URLs it asked for that data/cache
    didn't have). A Stub answers urlopen (every urllib opener) from it; any other URL fails as offline.
    data/cache never keeps a box score or Sidearm's game list, so tools/golden_synth.py MADE those (index.json
    "synthetic": true; http/synthetic.json says from what): box scores rebuilt from games data0 holds converted,
    which read back as the same games, and game lists from the schedule's records. With them backfill, the
    crawl's parse_box, pbp's conversion and the scoreboard's join really run (its docstring says which page tests
    what).
  - fixtures/golden/data0/: the tracked data (data/, sheets/) the build reads, as it was when recorded (less the
    games golden_synth.py took out so the crawl reads them again); the copy's own data/ and sheets/ are replaced
    by it and data/cache starts empty, so the cloud job's later data commits never move the replay.
  - the lines the build prints (stdout and stderr) matching WATCH (offline?|skipped|failed|unreadable), its
    time stamps taken off: each must be on the fixture's expected list and each expected one still printed, and
    the steps that failed must be the recorded ones (none).
  - every URL the build requests (sorted, and which the corpus answers): one newly requested, no longer
    requested, or answered differently fails.
  - READS, what the readers did (stat sheets fetched, new box scores, shots filled in, play-by-play converted,
    game lists loaded, listed games joined to a record): each must be what was recorded, and READ_FLOOR's above 0
    (--record refuses otherwise), so the replay can't drift back to a run where these readers fail offline.
It takes ~40 s, so it runs in the gate (test.py "golden replay").

THE COMPARE checks the D3W manifest (in_manifest, DESIGN 12.1): D3W tracked data (data/*.json, data/pbp*/,
data/schedules/, data/ncaa-fixtures/, sheets/, registry/d3-womens-hockey/) and D3W site data (site/data's own
files and teams/, conferences/, matters/, games/), every file in it whether the build wrote it or not, so one
that appears or disappears fails too. index.html, version.json, sw.js and the app's files are left to the
screen tests. --all compares every file instead (everything the build wrote, the whole site, the manifest).

  python3 tools/golden.py --record  [--replay] [--tree DIR]     build DIR (default: this copy), write the fixture
  python3 tools/golden.py --compare [--replay] [--tree DIR] [--allow FILE] [--all]
                                                     build DIR and compare it with the fixture: each file
                                                     changed, added or removed, and for JSON the first keys
                                                     that differ; exits 1 on any difference not allowed
  python3 tools/golden.py --build-corpus [--tree DIR]
                                                     record the replay's inputs (http/ and data0/) from DIR's
                                                     data/cache and tracked data, check a replay from them
                                                     builds the same, then add golden_synth.py's pages. Done
                                                     once (R0b); these are pinned: never re-record them to
                                                     make a compare pass
  options: --fixture PATH (default fixtures/golden/d3w.json, or d3w-replay.json with --replay; the replay's
           http/ and data0/ are the ones next to it), --keep DIR (keep the build there to look at)

--allow FILE: one path or glob per line (site/..., data/...), then the reason after a "#" (required), e.g.
    site/alerts/config.json   # R0: the alert settings publish team_id
A difference in an allowed path is listed as allowed and doesn't fail the compare.

How it stays the same from run to run (and never touches the tree it's run from):
  - the tree is copied (cp -Rc, a clone on APFS) into a new temp folder, with its Mac-only files (site/,
    alerts/config.json and the alert job's runtime files) left out; the build writes into a new, empty
    folder outside the copy. The site golden copies data/cache and reads it with the network blocked; the
    replay leaves it empty.
  - the clock reads 2026-12-04 12:00 America/New_York when the build starts (testenv/fakeclock.py, running
    on from there), TZ is America/New_York, time.sleep returns at once (the retry waits in ratings.py would
    otherwise stall it for many minutes), the network is blocked (testenv/sitecustomize.py, as in the
    gate), PYTHONHASHSEED=0, and it runs under the Mac's Python 3.9 (/usr/bin/python3) when there is one.
  - NORMALIZE lists the only values that legitimately differ between two builds of the same tree, each with
    why; they're replaced before hashing. Nothing else is.

test_golden.py tests this tool's own logic on tiny files (in the gate).
"""
import argparse
import fnmatch
import gzip
import hashlib
import io
import json
import os
import re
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
            "NTFY_OPS_TOPIC", "GITHUB_REPOSITORY", "GITHUB_WORKFLOW_REF", "FOCUS_PLAYER", "PYTHONSTARTUP", "RDL_LEAGUE",
            "RDL_TEST_REGISTRY", "RDL_LEAGUES", "RDL_LEAGUE_STAGE")
# the clock runs on from 12:00:00 at real speed, and some times are written to the minute late in the build
# (data/health.json "built", predlog.py's): a build longer than this may cross into 12:01 (it took ~37 s in R0)
MINUTE_STAMPS = 50
KEY_DEPTH = 2                       # JSON: hashes of the values this many keys deep, to say which keys differ...
KEY_CAP = 400                       # ...at most this many per file (every top-level key, then the deeper ones)
SITE_DATA_DIRS = ("teams", "conferences", "matters", "games")  # D3W's folders in site/data (in_manifest)
# site/data's league index (export_site.INDEX_FILES): every league's, written after all of them, not D3W's own data; left
# out of the manifest like index.html (R1c), and the screen/first-load tests cover what the app reads of it
INDEX_FILES = ("leagues.json", "today.json")
NO_KEYS = re.compile(r"data/pbp[^/]*/")  # ...except one game's play-by-play (thousands of files; the hash says enough)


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
    if rel.endswith(".json") and not NO_KEYS.match(rel):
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
        if what == "changed" and a.get("keys") and b.get("keys"):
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


def in_manifest(rel):
    """Is rel (a fixture path: "site/..." for the built site, else a path in the tree) one of D3 women's files
    the default compare checks (DESIGN 12.1)? Its tracked data: data/*.json, data/pbp*/, data/schedules/,
    data/ncaa-fixtures/, sheets/, registry/d3-womens-hockey/; its site data: site/data's own files and
    site/data/teams|conferences|matters|games/. Not index.html, version.json, sw.js or the app's files (the
    screen tests cover those), nothing another league adds (site/data/<league>/, data/leagues/), and not the league
    index (site/data/leagues.json, today.json: INDEX_FILES, every league's, DESIGN 12.6)."""
    p = rel.split("/")
    if p[0] == "site":
        if len(p) == 3 and p[2] in INDEX_FILES:
            return False
        return len(p) in (3, 4) and p[1] == "data" and (len(p) == 3 or p[2] in SITE_DATA_DIRS)
    if p[0] == "data":
        return (len(p) == 2 and p[1].endswith(".json")) or \
            (len(p) == 3 and (p[1].startswith("pbp") or p[1] in ("schedules", "ncaa-fixtures")))
    if p[0] == "sheets":
        return len(p) >= 2
    return p[:2] == ["registry", "d3-womens-hockey"] and len(p) >= 3


def outputs(root, out, before):
    """{fixture path: bytes} after a build: every file it wrote into the copy (found by what changed, caches
    left out), every D3W tracked data file in the copy whether written or not (in_manifest: so one that
    disappears or appears shows), and the whole built site ("site/<path>")."""
    files = {}
    after = snapshot(root)
    for rel in sorted(set(written(before, after)) | {r for r in after if in_manifest(r)}):
        with open(os.path.join(root, rel), "rb") as f:
            files[rel] = f.read()
    for rel in snapshot(out):
        with open(os.path.join(out, rel), "rb") as f:
            files["site/" + rel] = f.read()
    return files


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
        files = outputs(root, out, before)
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


# ---------------------------------------------------------------- the replay build (DESIGN 12.1)
REPLAY_FIXTURE = os.path.join(HERE, "fixtures", "golden", "d3w-replay.json")
# update.py --cloud's build steps in its order, its own functions run through its own step(): the stat sheets (box-score
# backfill), the ratings (crawl, fit, play-by-play), the site build. Not run: git, the lock, sync, push, backup, offsite,
# video, and the game-day marker (it only writes site/alerts/next-game.json, the cloud alert job's nudge)
REPLAY_STEPS = ("sheets", "ratings", "export")
# the tracked data the replay starts from: the fixture's data0/ (copied in when it was recorded), never the tree's, so
# data the cloud job commits later doesn't change the replay
DATA0_ROOTS = ("data", "sheets")
# a line the build prints (stdout or stderr) that says something wasn't read; each must be on the fixture's expected list
WATCH = re.compile(r"offline?|skipped|failed|unreadable", re.I)
STAMP = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d ")     # update.py's log() time: the running fake clock's
REPLAY_BUDGET = 180                 # seconds a replay build may take on the Mac (it's slower than this: say so)
DISCOVER_PASSES = 6                 # --build-corpus: builds until no new page is found (a found page can link more)

REPLAY_CHILD = r"""
import importlib.util, json, os, sys, time
root, out, epoch, spec = sys.argv[1], sys.argv[2], float(sys.argv[3]), json.loads(sys.argv[4])
sys.path.insert(0, os.path.join(root, "testenv"))
import fakeclock
fakeclock.fake_now(epoch)
time.sleep = lambda s: None
os.chdir(root)
sys.path.insert(0, root)
m = importlib.util.spec_from_file_location("golden", os.path.join(root, "tools", "golden.py"))
golden = importlib.util.module_from_spec(m)
m.loader.exec_module(golden)
golden.replay_child(root, out, spec)
"""


def corpus_paths(fixture):
    """(http corpus folder, data0 folder) that belong to a replay fixture: next to it."""
    d = os.path.dirname(os.path.abspath(fixture))
    return os.path.join(d, "http"), os.path.join(d, "data0")


def load_corpus(corpus):
    """{url: path of its recorded response} from corpus/index.json ({} if there's none yet)."""
    p = os.path.join(corpus, "index.json")
    if not os.path.exists(p):
        return {}
    with open(p) as f:
        return {u: os.path.join(corpus, e["file"]) for u, e in json.load(f)["responses"].items()}


def cache_names(url, sched_paths, roster_paths):
    """The data/cache files the build keeps a URL's page in, by netcache's names (ncaa.schedule_page's sched-*,
    rosters.refresh's roster-*, ncaa's NCAA.com days ncaa-sb-*): where --build-corpus finds the response."""
    m = re.match(r"(https?://[^/]+)(/[^?#]*)$", url)
    if not m:
        return []
    site, path = m.groups()
    slug = re.sub(r"[^a-z0-9]", "", site.lower())
    out = []
    for i, p in enumerate(sched_paths):
        pre, _, post = p.partition("{s}")
        s = path[len(pre):len(path) - len(post)] if path.startswith(pre) and path.endswith(post) else ""
        if s and "/" not in s:
            out.append(f"sched-{slug}-{s}-{i}.html")
    out += [f"roster-{slug}-{i}.html" for i, p in enumerate(roster_paths) if path == p]
    d = re.match(r"https://www\.ncaa\.com/scoreboard/icehockey-women/d3/(\d{4})/(\d\d)/(\d\d)/all-conf$", url)
    if d:
        out.append("ncaa-sb-{}-{}-{}.html".format(*d.groups()))
    return out


class Stub:
    """The network of a replay: urlopen (and every opener: urllib.request.OpenerDirector.open) answers from
    `responses` ({url: file}, .gz or plain) and fails with an offline error for anything else. Discovering
    (cache: a data/cache folder, names: url -> [file names]), a URL not in responses is also looked for there:
    under its netcache names, else the name of the netcache.cached call it's made inside. Every request is
    noted in order, with whether it was answered."""
    def __init__(self, responses, cache=None, names=None):
        self.responses, self.cache, self.names = dict(responses), cache, names
        self.requests, self.found, self.current = [], {}, []

    def body(self, url):
        path = self.responses.get(url)
        if path is None and self.cache:
            for name in ([self.found[url]] if url in self.found else self.names(url) + self.current[-1:]):
                p = os.path.join(self.cache, name)
                if name.endswith(".html") and os.path.isfile(p):
                    self.found[url], path = name, p
                    break
        if path is None:
            return None
        with open(path, "rb") as f:
            data = f.read()
        return gzip.decompress(data) if path.endswith(".gz") else data

    def open(self, req, data=None, timeout=None):
        import email.message
        import urllib.error
        import urllib.response
        url = req.full_url if hasattr(req, "full_url") else str(req)
        body = self.body(url)
        self.requests.append([url, body is not None])
        if body is None:
            raise urllib.error.URLError(f"offline replay: not in the frozen corpus: {url}")
        return urllib.response.addinfourl(io.BytesIO(body), email.message.Message(), url, 200)

    def install(self):
        import urllib.request
        stub = self
        urllib.request.OpenerDirector.open = lambda opener, fullurl, data=None, *a, **k: stub.open(fullurl, data)


def trace(root, roots, touched, listed):
    """Note (relative paths) every file or folder under root/<roots> the build opens or stats (touched) and
    every folder it lists (listed): what the replay's data0 has to hold."""
    import builtins
    tops = tuple(os.path.join(root, r) for r in roots)

    def note(p, into):
        try:
            p = os.fspath(p)
        except TypeError:
            return
        if not isinstance(p, str):
            return
        p = os.path.normpath(p if os.path.isabs(p) else os.path.join(root, p))
        if any(p == t or p.startswith(t + os.sep) for t in tops):
            into.add(os.path.relpath(p, root).replace(os.sep, "/"))

    def wrap(fn, into):
        def traced(p=".", *a, **k):
            note(p, into)
            return fn(p, *a, **k)
        return traced
    builtins.open = wrap(builtins.open, touched)
    io.open = builtins.open
    os.stat, os.lstat = wrap(os.stat, touched), wrap(os.lstat, touched)
    os.listdir, os.scandir = wrap(os.listdir, listed), wrap(os.scandir, listed)


def replay_child(root, out, spec):
    """In the build's own Python (the copy is the working folder, the clock faked, sleep stubbed): the network
    answered by a Stub, then update.py --cloud's REPLAY_STEPS; what was requested and read goes to spec["report"]."""
    touched, listed = set(), set()
    if spec.get("trace"):
        trace(root, DATA0_ROOTS, touched, listed)

    def names(url):
        import ratings
        import rosters
        return cache_names(url, ratings.PATHS, rosters.PATHS)
    stub = Stub(spec["responses"], spec.get("cache"), names)
    stub.install()
    import netcache
    real = netcache.cached

    def cached(name, fetch, max_age=None):          # which cache file a request is made for (discovering)
        stub.current.append(name)
        try:
            return real(name, fetch, max_age)
        finally:
            stub.current.pop()
    netcache.cached = cached
    netcache.REFRESH = True                         # as update.py sets it for a full (--cloud) run
    import update
    update.LOG, update.SITE = spec["log"], out
    for name in REPLAY_STEPS:
        update.step(name, getattr(update, name))
    with open(spec["report"], "w") as f:
        json.dump({"requests": stub.requests, "found": stub.found, "touched": sorted(touched),
                   "listed": sorted(listed), "failed": list(update.FAILED)}, f)


def tracked(tree, roots):
    """The files git tracks under tree/<roots> (relative paths)."""
    r = subprocess.run(["git", "-C", tree, "ls-files", "-z", "--", *roots], capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"golden: git ls-files failed in {tree}: {r.stderr.strip()}")
    return sorted(x for x in r.stdout.split("\0") if x)


def replay_tree(tree, root, data0=None):
    """A copy of tree at root to replay in: its DATA0_ROOTS replaced by data0's (None: by the files git tracks
    there, as the tree has them), data/cache empty."""
    copy_tree(tree, root)
    for r in DATA0_ROOTS:
        shutil.rmtree(os.path.join(root, r), ignore_errors=True)
    if data0:
        for r in DATA0_ROOTS:
            if os.path.isdir(os.path.join(data0, r)):
                shutil.copytree(os.path.join(data0, r), os.path.join(root, r))
    else:
        for rel in tracked(tree, DATA0_ROOTS):
            os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
            shutil.copy2(os.path.join(tree, rel), os.path.join(root, rel))
    os.makedirs(os.path.join(root, "data"), exist_ok=True)


def watched(text):
    """The lines of a build's output that say something wasn't read (WATCH), update.py's time stamp taken off,
    each once, in order."""
    out = []
    for line in text.splitlines():
        line = STAMP.sub("", line.rstrip())
        if WATCH.search(line) and line not in out:
            out.append(line)
    return out


def tree_fingerprint(folder):
    """A hash of every file under folder (path and content): what a replay's inputs were."""
    h = hashlib.sha256()
    snap = snapshot(folder) if os.path.isdir(folder) else {}
    for rel in sorted(snap):
        with open(os.path.join(folder, rel), "rb") as f:
            h.update(f"{rel}\0{sha(f.read())}\0".encode())
    return h.hexdigest()


def replay_build(tree, fixture, keep=None, log=print, discover=None):
    """Replay `tree`'s build in a fresh copy (replay_tree) from the fixture's corpus and data0: ({path: bytes}
    as build() gives, info, report). discover ({url: file} found so far, the data/cache to look in): starts from
    the tree's tracked data instead and traces what the build reads (--build-corpus)."""
    tree = os.path.abspath(tree)
    corpus, data0 = corpus_paths(fixture)
    if not discover and not os.path.exists(os.path.join(corpus, "index.json")):
        raise SystemExit(f"golden: no corpus at {corpus}: build one first (--replay --build-corpus)")
    work = tempfile.mkdtemp(prefix="rdl-replay-")
    try:
        root, out = os.path.join(work, "tree"), os.path.join(work, "site")
        log(f"golden: copying {tree} for a replay ...")
        replay_tree(tree, root, None if discover else data0)
        before = snapshot(root)
        spec = {"responses": discover["responses"] if discover else load_corpus(corpus),
                "cache": discover["cache"] if discover else None, "trace": bool(discover),
                "log": os.path.join(work, "update.log"), "report": os.path.join(work, "report.json")}
        t = time.time()
        log(f"golden: replaying update.py --cloud's build at {CLOCK} ({python()}, {len(spec['responses'])} recorded pages) ...")
        r = subprocess.run([python(), "-c", REPLAY_CHILD, root, out, str(EPOCH), json.dumps(spec)], cwd=root,
                           env=build_env(root), capture_output=True, text=True)
        with open(os.path.join(work, "build.log"), "w") as f:
            f.write(r.stdout + r.stderr)
        if r.returncode != 0:
            raise SystemExit(f"golden: the replay failed ({r.returncode}):\n" + (r.stdout + r.stderr)[-3000:])
        took = time.time() - t
        log(f"golden: replayed in {took:.0f} s")
        if took > REPLAY_BUDGET:
            log(f"golden: WARNING: over the Mac's budget of {REPLAY_BUDGET} s for a replay")
        with open(spec["report"]) as f:
            report = json.load(f)
        report["lines"] = watched(r.stdout + "\n" + r.stderr)
        report["took"] = took
        files = outputs(root, out, before)
        report["reads"] = replay_reads(r.stdout + "\n" + r.stderr, files)
        info = {"clock": CLOCK, "tz": TZ, "python": subprocess.run([python(), "-c", "import platform; print(platform.python_version())"],
                                                                   capture_output=True, text=True).stdout.strip(),
                "corpus": tree_fingerprint(corpus) if not discover else None,
                "data0": tree_fingerprint(data0) if not discover else None, "tree_head": git_head(tree)}
        if keep:
            if os.path.exists(keep):
                shutil.rmtree(keep)
            shutil.copytree(work, keep, symlinks=True)
            log(f"golden: replay kept in {keep} (tree/, site/, build.log, update.log, report.json)")
        return files, info, report
    finally:
        shutil.rmtree(work, ignore_errors=True)


KINDS = (("box score", r"/boxscore/"), ("Sidearm game list", r"aggregation-service\.sidearmsports\.com"),
         ("NCAA.com day", r"ncaa\.com/scoreboard/"), ("schedule page", r"/schedule(/|$)"), ("roster page", r"/roster$"),
         ("Hudl replay list", r"blueframetech\.com"))


def coverage(responses, missing, synthetic=()):
    """What the recorded pages cover, what tools/golden_synth.py made, and what the corpus can't answer, by kind of
    page (for the corpus's index.json)."""
    kind = lambda u: next((k for k, pat in KINDS if re.search(pat, u)), "other")
    out = {"recorded": {}, "synthetic": {}, "not_recorded": {}}
    for part, urls in (("recorded", responses), ("synthetic", synthetic), ("not_recorded", missing)):
        for u in urls:
            out[part][kind(u)] = out[part].get(kind(u), 0) + 1
    out["note"] = ("data/cache keeps schedule pages, rosters and NCAA.com days, never a raw box score or Sidearm's game "
                   "list (ratings.crawl, boxscore.backfill, pbp.main and scoreboard.day_games fetch those without "
                   "netcache), and no fetch was allowed when this was recorded. So tools/golden_synth.py made those "
                   "pages (\"synthetic\": true; http/synthetic.json says from what): box scores rebuilt from games "
                   "data0 holds converted, which read back as the same games, and Sidearm game lists from the "
                   "schedule's records. With them the replay runs boxscore.backfill, ratings.parse_box (new games, the "
                   "shot retry, a page without a box score), boxscore.parse and pbp's conversion, and "
                   "scoreboard.listed_games/folder_for/merge's join. The box scores still not in the corpus are crawl "
                   "links data0's crawl cache never got (in neither its games nor its skip list: the live crawl "
                   "doesn't read them either), each failing as offline, on the expected list. Roster pages: the build reads data/rosters.json only (rosters.refresh isn't one of "
                   "update.py's steps), so none")
    return out


def build_corpus(tree, fixture, log=print):
    """--replay --build-corpus: record the replay's inputs from tree: the pages its build requests, from tree's
    data/cache, into <fixture dir>/http (gzip, index.json: url -> file), and the tracked data it reads into
    <fixture dir>/data0. Builds until no new page turns up, then replays from what was recorded and checks the
    output is the same. Returns the last report."""
    tree = os.path.abspath(tree)
    corpus, data0 = corpus_paths(fixture)
    cache = os.path.join(tree, "data", "cache")
    found = {}
    for n in range(1, DISCOVER_PASSES + 1):
        files, _, report = replay_build(tree, fixture, log=log,
                                        discover={"responses": {u: os.path.join(cache, f) for u, f in found.items()}, "cache": cache})
        new = {u: f for u, f in report["found"].items() if u not in found}
        log(f"golden: pass {n}: {len(report['requests'])} requests, {len(new)} new pages found in data/cache")
        found.update(new)
        if not new:
            break
    else:
        raise SystemExit(f"golden: still finding new pages after {DISCOVER_PASSES} builds")
    for d in (corpus, data0):
        if os.path.exists(d):
            shutil.rmtree(d)
    os.makedirs(os.path.join(corpus, "pages"))
    responses = {}
    for url in sorted(found):
        name = found[url]
        with open(os.path.join(cache, name), "rb") as f:
            raw = f.read()
        rel = f"pages/{name}.gz"
        if not os.path.exists(os.path.join(corpus, rel)):
            with open(os.path.join(corpus, rel), "wb") as f:
                f.write(gzip.compress(raw, 9, mtime=0))
        responses[url] = {"file": rel, "from": f"data/cache/{name}", "sha256": sha(raw), "size": len(raw)}
    asked = []
    for url, ok in report["requests"]:
        if url not in asked:
            asked.append(url)
    with open(os.path.join(corpus, "index.json"), "w") as f:
        json.dump({"about": "tools/golden.py --replay: the pages the replay build requests, as data/cache held them "
                            "when recorded (gzip); any other URL fails as offline",
                   "recorded_from": git_head(tree), "clock": CLOCK, "responses": responses,
                   "not_recorded": [u for u in asked if u not in responses],
                   "coverage": coverage(responses, [u for u in asked if u not in responses])}, f, indent=1, sort_keys=True)
    keep = set()
    have = tracked(tree, DATA0_ROOTS)
    for rel in have:
        parent = rel.rsplit("/", 1)[0]
        if rel in report["touched"] or parent in report["listed"]:
            keep.add(rel)
    for rel in sorted(keep):
        os.makedirs(os.path.dirname(os.path.join(data0, rel)), exist_ok=True)
        shutil.copy2(os.path.join(tree, rel), os.path.join(data0, rel))
    log(f"golden: recorded {len(responses)} pages ({sum(e['size'] for e in responses.values()) / 1e6:.1f} MB, "
        f"{sum(os.path.getsize(os.path.join(corpus, e['file'])) for e in responses.values()) / 1e6:.1f} MB gzip) in {corpus}; "
        f"{len(keep)} of {len(have)} tracked data files in {data0}")
    check, _, report2 = replay_build(tree, fixture, log=log)
    left_out = set(have) - keep           # tracked data the build never read: not in data0, so not in the check either
    lines, failed = compare(manifest({k: v for k, v in files.items() if k not in left_out}), manifest(check))
    if failed:
        raise SystemExit("golden: the replay from the recorded corpus and data0 differs from the build that recorded "
                         "them:\n" + "\n".join(lines))
    log("golden: the replay from the recorded corpus and data0 builds the same files")
    import importlib.util                 # then the pages data/cache never holds (box scores, Sidearm's game lists)
    spec = importlib.util.spec_from_file_location("golden_synth", os.path.join(HERE, "tools", "golden_synth.py"))
    synth = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(synth)
    synth.apply(fixture, log=log)
    return report2


def git_head(tree):
    r = subprocess.run(["git", "-C", tree, "rev-parse", "--short", "HEAD"], capture_output=True, text=True)
    dirty = subprocess.run(["git", "-C", tree, "status", "--porcelain", "--untracked-files=no"], capture_output=True, text=True)
    return (r.stdout.strip() or "?") + ("+changes" if dirty.stdout.strip() else "")


def record(files, info, path, extra=None):
    doc = {"about": "tools/golden.py: every file a deterministic offline build writes, with its sha256 and size",
           "normalized": {k: {"keys": list(v[0]), "why": v[1]} for k, v in NORMALIZE.items()},
           **info, **(extra or {}), "files": manifest(files)}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    files = doc.pop("files")
    head = json.dumps(doc, indent=1, sort_keys=True)          # one line per file, so a re-record diffs by file
    body = ",\n".join(f"  {json.dumps(rel)}: {json.dumps(files[rel], sort_keys=True, separators=(',', ':'))}" for rel in files)
    with open(path, "w") as f:
        f.write(head[:-2] + ',\n "files": {\n' + body + "\n }\n}\n")


# what the replay's readers did, from the lines the build prints and the scoreboard it writes: {name: (pattern or
# None, why)}. Each must be above 0 (READ_FLOOR: a replay where these readers only fail offline proves nothing about
# them), and each must be what the fixture recorded
READS = {
    "sheets_fetched": (r"stat sheets: (\d+) fetched", "boxscore.backfill read Cortland's box scores (boxscore.parse)"),
    "new_box_scores": (r"(\d+) new box scores", "ratings.crawl read new box scores (parse_box)"),
    "shots_filled": (r"shots filled in for (\d+)", "the crawl's shot retry read a box score again"),
    "pbp_converted": (r"(\d+) converted, \d+ failed", "pbp.main converted box scores (boxscore.parse)"),
    "pbp_failed": (r"\d+ converted, (\d+) failed", "pbp.main's box scores that failed"),
    "listing_days": (None, "days whose Sidearm game list loaded (site/data/scoreboard.json \"listing\")"),
    "listed_joined": (None, "Sidearm-listed games joined to a schedule record (scoreboard.merge's join: listed and rec)"),
}
READ_FLOOR = ("sheets_fetched", "new_box_scores", "shots_filled", "pbp_converted", "listing_days", "listed_joined")


def replay_reads(text, files):
    """{READS name: count} for a replay build's output text and files (None: the line wasn't printed)."""
    out = {}
    for k, (pat, _) in READS.items():
        if pat:
            m = re.findall(pat, text)
            out[k] = int(m[-1]) if m else (0 if k == "shots_filled" else None)   # the crawl names it only if > 0
    try:
        sb = json.loads(files.get("site/data/scoreboard.json") or b"{}")
    except ValueError:
        sb = {}
    parts = [p for p in (sb, sb.get("prev"), sb.get("next")) if isinstance(p, dict) and "listing" in p]
    out["listing_days"] = sum(1 for p in parts if p.get("listing"))
    out["listed_joined"] = sum(1 for p in parts for g in p.get("games") or [] if g.get("listed") and g.get("rec"))
    return out


def floor_failures(reads):
    """The READ_FLOOR readers a replay's reads say didn't run (0 or not printed): ["name (why)"]."""
    return [f"{k} = {reads.get(k)} ({READS[k][1]})" for k in READ_FLOOR if not reads.get(k)]


def replay_extra(report):
    """What a replay fixture keeps besides the files: the lines it's allowed to print (WATCH), the steps that
    failed, what its readers did (READS) and every URL it requested (sorted; "not_answered": the ones the corpus
    doesn't hold)."""
    asked = {}
    for url, ok in report["requests"]:
        asked[url] = asked.get(url) or ok
    return {"expected_lines": report["lines"], "failed_steps": report["failed"], "reads": report.get("reads") or {},
            "requests": {"total": len(report["requests"]), "urls": len(asked),
                         "answered": sum(1 for ok in asked.values() if ok),
                         "asked": sorted(asked),
                         "not_answered": sorted(u for u, ok in asked.items() if not ok)}}


def check_lines(expected, lines):
    """(output lines, failed): each WATCH line the build printed that isn't on the expected list fails, and so
    does an expected one it no longer prints (what it read changed: re-record, saying why)."""
    out = [f"  unexpected: {x}" for x in lines if x not in expected]
    gone = [x for x in expected if x not in lines]
    out += [f"  no longer printed: {x}" for x in gone]
    return out, bool(gone) or any(x not in expected for x in lines)


def check_requests(old, new, show=10):
    """(output lines, failed) comparing a fixture's requests with a replay's (replay_extra's "requests"): a URL
    newly requested or no longer requested fails, and so does one the corpus now answers or no longer answers."""
    if "asked" not in old:
        return ["  the fixture has no list of requested URLs (recorded before R0b's fixes): re-record it"], True
    was, now = set(old["asked"]), set(new["asked"])
    was_no, now_no = set(old["not_answered"]), set(new["not_answered"])
    out = []
    for what, urls in (("newly requested", sorted(now - was)), ("no longer requested", sorted(was - now)),
                       ("now answered", sorted((was_no - now_no) & now)),
                       ("no longer answered", sorted((now_no - was_no) & was))):
        out += [f"  {what}: {u}" for u in urls[:show]] + ([f"  ... {len(urls) - show} more {what}"] if len(urls) > show else [])
    return out, bool(out)


def check_reads(old, new):
    """(output lines, failed): the READS counts must be what the fixture recorded, and READ_FLOOR's above 0."""
    out = [f"  reads: {k} {old.get(k)} -> {new.get(k)} ({READS[k][1]})" for k in READS if old.get(k) != new.get(k)]
    out += [f"  reader didn't run: {x}" for x in floor_failures(new)]
    return out, bool(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Record or compare the golden build (see the top of this file).")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--record", action="store_true")
    mode.add_argument("--compare", action="store_true")
    mode.add_argument("--build-corpus", action="store_true", help="replay: record its pages and data0 (see the top)")
    ap.add_argument("--replay", action="store_true", help="the replay build (update.py --cloud's steps) from the "
                                                          "recorded pages and data0, not ratings fit + site build")
    ap.add_argument("--all", action="store_true", help="compare every file built, not only the D3W manifest")
    ap.add_argument("--tree", default=HERE, help="the copy of the project to build (only read)")
    ap.add_argument("--fixture")
    ap.add_argument("--allow", help="paths or globs allowed to differ, each with its reason after a #")
    ap.add_argument("--keep", help="keep the build here to look at")
    a = ap.parse_args(argv)
    replay = a.replay or a.build_corpus
    fixture = a.fixture or (REPLAY_FIXTURE if replay else FIXTURE)
    allow = load_allow(a.allow) if a.allow else []
    if a.compare and not os.path.exists(fixture):
        raise SystemExit(f"golden: no fixture at {fixture}: record one first (--record)")
    if a.build_corpus:
        build_corpus(a.tree, fixture)
        print("golden: now record the replay's fixture: python3 tools/golden.py --replay --record")
        return 0
    if replay:
        files, info, report = replay_build(a.tree, fixture, a.keep)
    else:
        files, info = build(a.tree, a.keep)
        report = None
    if a.record and replay:
        bad = floor_failures(report.get("reads") or {})
        if bad:
            raise SystemExit("golden: not recorded: the replay's box-score or game-list readers didn't run (the corpus "
                             "lacks their pages?):\n  " + "\n  ".join(bad))
    if a.record:
        record(files, info, fixture, replay_extra(report) if replay else None)
        print(f"golden: recorded {len(files)} files ({info['tree_head']}) in {fixture}")
        if replay:
            print(f"golden: {len(report['lines'])} expected line(s) saying something wasn't read, "
                  f"{len(replay_extra(report)['requests']['not_answered'])} URL(s) not in the corpus")
        return 0
    with open(fixture) as f:
        old = json.load(f)
    for k in ("python", "tz", "clock"):
        if old.get(k) != info[k]:
            print(f"golden: note: recorded with {k} {old.get(k)}, built with {info[k]}")
    if replay:
        for k in ("corpus", "data0"):
            if old.get(k) != info[k]:
                print(f"golden: note: the replay's {k} isn't what it was when the fixture was recorded")
    elif old.get("cache") != info["cache"]:
        print("golden: note: data/cache isn't what it was when the fixture was recorded; a difference below may "
              "come from the cached pages, not the code")
    keep = (lambda rel: True) if a.all else in_manifest
    lines, failed = compare({k: v for k, v in old["files"].items() if keep(k)},
                            {k: v for k, v in manifest(files).items() if keep(k)}, allow)
    print(f"golden: {len(files)} files built from {info['tree_head']}, fixture from {old.get('tree_head')}; "
          + ("every file compared (--all)" if a.all else f"{sum(1 for k in files if keep(k))} in the D3W manifest compared"))
    print("\n".join(lines) if lines else "golden: identical")
    if lines:
        counts = {w: sum(1 for x in lines if x.startswith(f"  {w} ")) for w in ("changed", "added", "removed")}
        print(f"golden: {counts['changed']} changed, {counts['added']} added, {counts['removed']} removed; " +
              ("DIFFERENT" if failed else "only allowed differences"))
    if replay:
        extra = replay_extra(report)
        print(f"golden: {extra['requests']['urls']} URLs requested, {extra['requests']['answered']} answered from the corpus; "
              "read: " + ", ".join(f"{k} {v}" for k, v in extra["reads"].items()))
        out, bad = check_lines(old.get("expected_lines", []), report["lines"])
        if out:
            print("\n".join(out))
        if bad:
            print("golden: the lines saying something wasn't read aren't the expected ones: DIFFERENT")
        out, bad_req = check_requests(old.get("requests") or {}, extra["requests"])
        if out:
            print("\n".join(out))
        if bad_req:
            print("golden: the replay didn't request the same URLs (or the corpus answers differently): DIFFERENT")
        out, bad_reads = check_reads(old.get("reads") or {}, extra["reads"])
        if out:
            print("\n".join(out))
        if bad_reads:
            print("golden: the readers didn't read what they did when recorded: DIFFERENT")
        bad = bad or bad_req or bad_reads
        if old.get("failed_steps", []) != report["failed"]:
            print(f"golden: steps that failed: {report['failed']}, recorded: {old.get('failed_steps')}: DIFFERENT")
            bad = True
        failed = failed or bad
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
