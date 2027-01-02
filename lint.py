#!/usr/bin/env python3
"""Quick lint with nothing to install (runs before every publish via test.py --quick):

  - every Python file compiles under the Mac's own Python 3.9 (the LaunchAgents run it, so newer
    syntax would break the overnight update), and under this Python;
  - imports that are never used, and names assigned in a function but never read (often a typo);
  - every JavaScript file parses (node --check): all of web/*.js, tools/*.js and test_*.js, found by glob,
    so a new script is checked without being listed here;
  - "data" path literals (DESIGN 12.1): where a league's files live is paths.py's business (repo_data,
    site_data, ...), so a "data" argument to a path join (os.path.join(HERE, "data", ...)) or a string starting
    "data/" anywhere else is counted, file by file, and a count may only go down (DATA_LITERALS, the ratchet;
    docstrings, test_*.py and paths.py itself aren't counted). A new one fails: use paths.py instead.

  python3 lint.py        prints each problem; exits 1 if there are any"""
import ast
import glob
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OLD_PY = "/usr/bin/python3"           # the LaunchAgents' Python (3.9 on this Mac)
NODE = next((p for p in ("/usr/local/bin/node", "/opt/homebrew/bin/node") if os.path.exists(p)), "node")
SKIP = ("site/", "sheets/", "games/", "data/", "tools/ocr", "__pycache__")
# The "data" path literals each file may still have (data_literals), as of R1b (66, down from 129 before it): each
# may only go down. What's left isn't a league's file path built by hand: site-relative names the checks and the
# publish step key things by
# ("data/season.json" in check_site's budgets, update.py's data-file merge rules), the golden harness's and the
# stand-alone scripts' own copies of D3 women's layout (the alert tracker and the health check run from the
# published site without this repo's modules), and this file's SKIP. Lower a number when its file loses one.
DATA_LITERALS = {
    "alerts/tracker.py": 4, "check_site.py": 20, "cloud/health.py": 7, "export_site.py": 3, "lint.py": 1,
    "ncaa.py": 2, "test.py": 1, "tools/golden.py": 9, "tools/golden_synth.py": 6,
    "tools/preview_publish.py": 1, "tools/supabase_backup.py": 1, "update.py": 12, "watch.py": 1,
}
# R1 review: the count also takes in f-strings and + / pathlib-/ joins (path_literals); tools/golden.py and
# tools/golden_synth.py went up by 2 each and alerts/tracker.py by 1 then (their own copies of the layout, already there:
# the tracker's gh-pages URL), tools/empty_net.py to 0.
DATA_LITERAL_EXEMPT = ("paths.py",)
# The same ratchet for "fixtures" path literals in engine and tool code (test_*.py left out): a league's fixture file goes
# through paths.fixture (D3 women's fixtures/<kind>/..., others fixtures/<kind>/<league>/...). Today's count (R1 review):
# ids.py's frozen registry ratchet (every league's, named by its id) and the golden harness's own fixture folder.
FIXTURE_LITERALS = {"ids.py": 1, "tools/golden.py": 2, "tools/golden_synth.py": 1}


def files(pattern):
    return sorted(p for p in glob.glob(os.path.join(HERE, pattern), recursive=True)
                  if not os.path.relpath(p, HERE).startswith(SKIP))


def unused_imports(path, tree):
    imported = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                imported[(a.asname or a.name).split(".")[0]] = node.lineno
        elif isinstance(node, ast.ImportFrom):
            for a in node.names:
                imported[a.asname or a.name] = node.lineno
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | \
           {n.value.id for n in ast.walk(tree) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)}
    src = open(path).read()
    out = []
    for name, line in imported.items():
        if name in used or name == "*" or f"__all__" in src:
            continue
        text = src.splitlines()[line - 1]
        if "noqa" in text:                 # imported on purpose (side effects, re-export)
            continue
        out.append(f"{os.path.relpath(path, HERE)}:{line}: '{name}' imported but never used")
    return out


def unread_locals(path, tree):
    out = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        stored, loaded = {}, set()
        for n in ast.walk(fn):
            # plain `x = ...` only: unpacking and loop variables often leave a part unused on purpose
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                stored.setdefault(n.targets[0].id, n.lineno)
            elif isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Store):
                loaded.add(n.id)
        nonlocal_ = {name for n in ast.walk(fn) if isinstance(n, (ast.Global, ast.Nonlocal)) for name in n.names}
        for name, line in stored.items():
            if name not in loaded and name not in nonlocal_ and not name.startswith("_"):
                out.append(f"{os.path.relpath(path, HERE)}:{line}: '{name}' assigned in {fn.name}() but never used")
    return out


def _docstrings(tree):
    docs = set()
    for node in [tree] + [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]:
        body = getattr(node, "body", [])
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
            docs.add(id(body[0].value))
    return docs


def path_literals(tree, root):
    """[(line, literal)] for each `root` path literal in a parsed file ("data" or "fixtures"), docstrings left out: the
    string root as an argument of a path join at any depth (os.path.join(HERE, "data", ...), pathlib's joinpath, or an
    item of a list or tuple given to one: os.sep.join([HERE, "data"])), of str.format or os.fspath ("{}/{}".format(HERE,
    "data")), of pathlib's Path, PurePath or PosixPath (Path(HERE, "data")), as an operand of + or pathlib's / (HERE +
    "/data", "data" + os.sep, Path(HERE) / "data"), either branch of a conditional in one of those places ("data" if x
    else y), or a string (an f-string's text too) that starts "<root>/", holds "/<root>/" or ends "/<root>"
    (f"{HERE}/data/x.json"). In those argument places a name stands for the root too: a module-level name bound to the
    string (D = "data"; os.path.join(HERE, D)) or paths.py's constant for it (paths.DATA), each counted as "<name>"."""
    docs = _docstrings(tree)
    called = lambda f: f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None
    joins = lambda f: called(f) in ("join", "joinpath", "format", "fspath", "Path", "PurePath", "PosixPath")
    given = [a for n in ast.walk(tree) if isinstance(n, ast.Call) and joins(n.func) for a in n.args]
    given += [x for a in given if isinstance(a, (ast.List, ast.Tuple)) for x in a.elts]
    given += [x for n in ast.walk(tree) if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add, ast.Div))
              for x in (n.left, n.right)]
    args, todo = set(), list(given)
    while todo:                          # a conditional's branches are in the same place as the conditional
        a = todo.pop()
        args.add(id(a))
        if isinstance(a, ast.IfExp):
            todo += [a.body, a.orelse]
    bound = {t.id for n in getattr(tree, "body", []) if isinstance(n, (ast.Assign, ast.AnnAssign))
             and isinstance(n.value, ast.Constant) and n.value.value == root
             for t in (n.targets if isinstance(n, ast.Assign) else [n.target]) if isinstance(t, ast.Name)}
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs:
            v = n.value
            if (v == root and id(n) in args) or v.startswith(root + "/") or f"/{root}/" in v or v.endswith("/" + root):
                out.append((n.lineno, v))
        elif id(n) in args and isinstance(n, ast.Name) and n.id in bound:
            out.append((n.lineno, n.id))
        elif id(n) in args and isinstance(n, ast.Attribute) and n.attr == root.upper() and \
                isinstance(n.value, ast.Name) and n.value.id == "paths":
            out.append((n.lineno, "paths." + n.attr))
    return sorted(out)


def data_literals(tree):
    """[(line, literal)] for each "data" path literal in a parsed file (path_literals)."""
    return path_literals(tree, "data")


def data_literal_problems(pys, baseline=None, root="data"):
    """The ratchet: a file with more `root` ("data", "fixtures") path literals than its baseline (DATA_LITERALS,
    FIXTURE_LITERALS) allows (a file not listed: none)."""
    if baseline is None:
        baseline = DATA_LITERALS if root == "data" else FIXTURE_LITERALS
    out = []
    for p in pys:
        rel = os.path.relpath(p, HERE).replace(os.sep, "/")
        if os.path.basename(p).startswith("test_") or rel in DATA_LITERAL_EXEMPT:
            continue
        try:
            found = path_literals(ast.parse(open(p).read(), p), root)
        except SyntaxError:
            continue
        allowed = baseline.get(rel, 0)
        if len(found) > allowed:
            where = ", ".join(f"{line}: {v!r}" for line, v in found[:6])
            out.append(f"{rel}: {len(found)} \"{root}\" path literal(s), {allowed} allowed ({where}): build league paths "
                       "with paths.py (repo_data, site_data, site_rel, shared_data, cache_dir, league_cache, fixture)")
    return out


# Entitlements (DESIGN 12.7): every gated thing goes through one check, features.allowed / Features.allowed.
# The UI sections a feature can switch off, found by what renders them (a line of web/*.js, comments aside); one is
# gated when Features.allowed("<name>" is on that line or in the FEATURE_NEAR lines before it. The screens don't load
# web/features.js yet (they do from R4 on), so this is a ratchet: each file keeps at most the ungated sites it has
# (FEATURE_UNGATED, Jan 2 2027), to reach none by the end of R4; a new ungated one fails.
FEATURE_GATES = {"odds.live": r"\bO\.prob\(",                                  # a win chance worked out to be shown
                 "stats.whatmatters": r"what_matters|data/matters/",              # What matters
                 "stats.players": r"players\.json|\.skaters\b|\.goalies\b"}      # player stats and the players list
FEATURE_NEAR = 15
FEATURE_NOT_UI = ("web/features.js", "web/sw.js")      # the check itself; the offline cache's file list
FEATURE_UNGATED = {
    "web/app.js": {"odds.live": 2, "stats.whatmatters": 1, "stats.players": 1},
    "web/game.js": {"odds.live": 8, "stats.players": 1},
    "web/hub.js": {"odds.live": 1, "stats.players": 6},
    "web/standings.js": {"stats.whatmatters": 1},
    "web/teams.js": {"stats.players": 1},
    "web/today.js": {"odds.live": 4, "stats.whatmatters": 1},
}


def ungated_sites(text):
    """{feature: [line numbers]} of the sections FEATURE_GATES finds in a web file that no Features.allowed call gates."""
    lines = text.split("\n")
    out = {}
    for i, line in enumerate(lines):
        if line.strip().startswith("//"):
            continue
        for name, pat in FEATURE_GATES.items():
            near = "\n".join(lines[max(0, i - FEATURE_NEAR):i + 1])
            if re.search(pat, line) and f'Features.allowed("{name}"' not in near:
                out.setdefault(name, []).append(i + 1)
    return out


def feature_problems(jss=None, baseline=None, tracker_src=None):
    """The entitlement lint: a web file with more ungated sections than FEATURE_UNGATED allows; a feature name there
    that features.py doesn't have; and in alerts/tracker.py an alert kind _process sends with no feature
    (KIND_FEATURE), or an alert not filtered through it."""
    import features
    baseline = FEATURE_UNGATED if baseline is None else baseline
    out = [f"lint.py FEATURE_GATES: {n} isn't a feature (features.py NAMES)" for n in FEATURE_GATES if n not in features.NAMES]
    for p in files("web/*.js") if jss is None else jss:
        rel = os.path.relpath(p, HERE).replace(os.sep, "/")
        if rel in FEATURE_NOT_UI:
            continue
        with open(p, encoding="utf-8") as f:
            found = ungated_sites(f.read())
        for name, where in sorted(found.items()):
            allowed = (baseline.get(rel) or {}).get(name, 0)
            if len(where) > allowed:
                out.append(f"{rel}: {len(where)} section(s) shown without Features.allowed(\"{name}\") (lines "
                           f"{', '.join(map(str, where[:8]))}), {allowed} allowed (lint.py FEATURE_UNGATED)")
    if tracker_src is None:
        with open(os.path.join(HERE, "alerts", "tracker.py"), encoding="utf-8") as f:
            tracker_src = f.read()
    tree = ast.parse(tracker_src)
    kinds = next((ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                  and [getattr(t, "id", None) for t in n.targets] == ["KIND_FEATURE"]), None)
    if not isinstance(kinds, dict):
        return out + ["alerts/tracker.py: no KIND_FEATURE (each alert kind's feature)"]
    out += [f"alerts/tracker.py KIND_FEATURE: {n} isn't a feature" for n in kinds.values() if n not in features.NAMES]
    start = tracker_src.find("def _process(")
    body = tracker_src[start:tracker_src.find("\ndef ", start + 1)]
    sent = set(re.findall(r'\("(\w+)", (?:\{"title"|final_alert)', body))
    out += [f"alerts/tracker.py: _process sends {k!r} alerts with no feature in KIND_FEATURE" for k in sorted(sent - set(kinds))]
    if not sent or "feature_on(KIND_FEATURE[kind]" not in tracker_src:
        out.append("alerts/tracker.py: the alerts _process makes aren't filtered through feature_on(KIND_FEATURE[kind], ctx)")
    return out


def main():
    problems = []
    pys = files("*.py") + files("tools/*.py") + files("cloud/*.py") + files("design/*.py")
    for p in pys:
        try:
            tree = ast.parse(open(p).read(), p)
        except SyntaxError as e:
            problems.append(f"{os.path.relpath(p, HERE)}:{e.lineno}: syntax error: {e.msg}")
            continue
        problems += unused_imports(p, tree) + unread_locals(p, tree)
    problems += data_literal_problems(pys + files("alerts/*.py"))
    problems += data_literal_problems(pys + files("alerts/*.py"), root="fixtures")
    problems += feature_problems()
    if os.path.exists(OLD_PY):
        code = "import sys\nbad=[]\nfor p in sys.argv[1:]:\n  try: compile(open(p).read(), p, 'exec')\n  except SyntaxError as e: bad.append(f'{p}:{e.lineno}: {e.msg}')\nprint('\\n'.join(bad))"
        r = subprocess.run([OLD_PY, "-c", code, *pys], capture_output=True, text=True)
        for line in r.stdout.strip().splitlines():
            problems.append(f"{os.path.relpath(line.split(':')[0], HERE)}: won't run on the Mac's Python 3.9: {line.split(':', 2)[-1].strip()}")
    for js in files("web/*.js") + files("tools/*.js") + files("test_*.js"):
        r = subprocess.run([NODE, "--check", js], capture_output=True, text=True)
        if r.returncode:
            problems.append(f"{os.path.relpath(js, HERE)}: doesn't parse: {(r.stderr.strip().splitlines() or ['?'])[-1]}")
    return problems


if __name__ == "__main__":
    problems = main()
    for p in problems:
        print("  " + p)
    print("lint ok" if not problems else f"{len(problems)} lint problem(s)")
    sys.exit(1 if problems else 0)
