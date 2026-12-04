#!/usr/bin/env python3
"""Leak lint: a ratchet on team-specific words in the app's code. The app is meant to work for any
team (focus.json); every place the code names this one (its school, conference, division, pronouns,
the app's own name) is a leak to take out some day. This doesn't make anyone fix them all at once:
it counts them per file and per pattern, and fails if any count goes UP, so they can only go down.

  python3 lint_leaks.py            check against leaks_baseline.json, then run the self-test
  python3 lint_leaks.py --update   counts went down: write the lower counts to the baseline (refuses
                                   if any count rose; it never raises a number)
  python3 lint_leaks.py --self-test   only the self-test (a temp tree with an extra "Cortland" must fail)

Exits 1 on a rise (the message names file, pattern and old -> new), on a scanned file that isn't in the
baseline and has leaks, or on a pattern the baseline doesn't have yet (--update records it).

A file at zero is held at zero. The plan called this "error mode", a switch to flip per file once its
leaks were gone; no switch is needed, and none exists: --update leaves a file with no leaks out of the
baseline, a file missing from the baseline counts as zero everywhere, so from then on a single leak in
it fails (reported as "at zero, none allowed"). The same holds for a brand-new file. A count that went
down holds only once --update writes it: until then the old, higher number is the limit.

What's scanned (SCAN): the app's code, web/*.js (sw.js included), web/app.html, web/manifest.json,
web/look.css, plus export_site.py and cloud/*.py. Counts are over the whole file, comments included,
except the "odds (text)" pattern (see odds_in_text).

The patterns (PATTERNS) and why each is spelled the way it is:
  Cortland          any case: UI text, routes (#cortland/...), file names (cortland.js) all name the school
  COR               \\bCOR\\b, upper case only: the school's short code (cor/core/CORS are other words)
  Red Dragons       the nickname, not counting "Red Dragons Live" (the app's name has its own pattern)
  SUNYAC            any case: the conference in text and in routes (#standings/sunyac)
  Division III/D3   "Division III", or D3 upper case as a whole word (lower-case d3 is a library;
                    hex colors like #D3D3D3 don't match because D3 isn't a whole word there)
  women's           [Ww]omen's, straight or curly apostrophe
  she/her           \\b(she|She|her|Her)\\b: players called "she" (not hers/herself/other/there)
  Frozen Four       the women's D3 final-four name
  America/New_York  a hard-coded time zone (the team's)
  Tidesway          the working brand name, any case
  Red Dragons Live  the app's current name
  odds (text)       the word "odds" shown to people, approximately: see odds_in_text()
"""
import ast
import glob
import json
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
BASELINE = os.path.join(HERE, "leaks_baseline.json")
SCAN = ["web/*.js", "web/app.html", "web/manifest.json", "web/look.css", "web/sw.js", "export_site.py", "cloud/*.py"]

ODDS = "odds (text)"
PATTERNS = [   # (name, regex); ODDS has no regex here: it's counted by odds_in_text()
    ("Cortland", re.compile(r"cortland", re.I)),
    ("COR", re.compile(r"\bCOR\b")),
    ("Red Dragons", re.compile(r"Red Dragons(?! Live)")),
    ("SUNYAC", re.compile(r"sunyac", re.I)),
    ("Division III/D3", re.compile(r"Division III|\bD3\b")),
    ("women's", re.compile("[Ww]omen['’]s")),
    ("she/her", re.compile(r"\b(?:she|She|her|Her)\b")),
    ("Frozen Four", re.compile(r"Frozen Four")),
    ("America/New_York", re.compile(r"America/New_York")),
    ("Tidesway", re.compile(r"tidesway", re.I)),
    ("Red Dragons Live", re.compile(r"Red Dragons Live")),
    (ODDS, None),
]
NAMES = [n for n, _ in PATTERNS]

# --- "odds" shown to people -------------------------------------------------------------------------
# The word as text, any case, but not as part of a name: not after "." "-" "_" "$" or a letter (x.odds,
# live-odds, rdl_odds), not before a letter/digit, "-" "_" "." "(" "[" (odds-row, odds.js, odds(...)).
ODDS_WORD = re.compile(r"(?<![.\w$-])odds(?![\w$.(\[-])", re.I)
# JS/CSS: comments, then string literals; the first alternative that matches at a spot wins, so quotes
# inside comments and "//" inside strings are handled. Regex literals aren't understood (approximate).
JS_TOKENS = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|`(?:\\.|[^`\\])*`', re.S)
TEMPLATE_EXPR = re.compile(r"\$\{[^{}]*\}")
HTML_TEXT_ATTRS = re.compile(r'\b(?:aria-label|title|alt|placeholder|content)\s*=\s*"([^"]*)"', re.I)


def _js_strings(src):
    """The string literals of JS/CSS source, comments skipped. Template literals lose their ${...}
    parts (code, not text), innermost first; a string inside ${...} is dropped with it (approximate)."""
    out = []
    for m in JS_TOKENS.finditer(src):
        t = m.group(0)
        if t.startswith("/"):
            continue
        if t.startswith("`"):
            prev = None
            while prev != t:
                prev, t = t, TEMPLATE_EXPR.sub(" ", t)
        out.append(t)
    return out


def _py_strings(src):
    """Python string constants (f-string pieces too), not docstrings or other bare string statements."""
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return [src]                                   # lint.py reports the syntax error; count it all
    bare = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}
    return [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and id(n) not in bare]


def _json_strings(x):
    if isinstance(x, str):
        return [x]
    if isinstance(x, dict):
        return [s for v in x.values() for s in _json_strings(v)]
    if isinstance(x, list):
        return [s for v in x for s in _json_strings(v)]
    return []


def odds_in_text(rel, src):
    """How often "odds" appears as text people might read (a heuristic; stable is what matters):
      .js/.css   inside string and template literals (comments and ${...} code skipped)
      .html      text between tags and text-like attributes (aria-label, title, alt, placeholder,
                 content); inline <script> as JS; <style> and <!-- comments --> skipped
      .json      string values
      .py        string constants, docstrings skipped
    and, within those, only the bare word (see ODDS_WORD)."""
    ext = os.path.splitext(rel)[1]
    if ext in (".js", ".css"):
        texts = _js_strings(src)
    elif ext == ".py":
        texts = _py_strings(src)
    elif ext == ".json":
        try:
            texts = _json_strings(json.loads(src))
        except ValueError:
            texts = [src]
    elif ext == ".html":
        src = re.sub(r"<!--.*?-->", " ", src, flags=re.S)
        src = re.sub(r"<style\b.*?</style>", " ", src, flags=re.S | re.I)
        texts = []
        for body in re.findall(r"<script\b[^>]*>(.*?)</script>", src, flags=re.S | re.I):
            texts += _js_strings(body)
        src = re.sub(r"<script\b.*?</script>", " ", src, flags=re.S | re.I)
        for tag in re.findall(r"<[^>]*>", src):
            texts += HTML_TEXT_ATTRS.findall(tag)
        texts.append(re.sub(r"<[^>]*>", " ", src))
    else:
        texts = [src]
    return sum(len(ODDS_WORD.findall(t)) for t in texts)


# --- counting and comparing -------------------------------------------------------------------------
def scanned(root):
    """Scanned files, as repo-relative paths with / separators."""
    found = set()
    for pat in SCAN:
        for p in glob.glob(os.path.join(root, pat)):
            if os.path.isfile(p):
                found.add(os.path.relpath(p, root).replace(os.sep, "/"))
    return sorted(found)


def count_file(rel, src):
    out = {}
    for name, rx in PATTERNS:
        n = odds_in_text(rel, src) if rx is None else len(rx.findall(src))
        if n:
            out[name] = n
    return out


def count(root):
    """{file: {pattern: n}}, nonzero counts only (a file with none is left out)."""
    out = {}
    for rel in scanned(root):
        with open(os.path.join(root, rel), encoding="utf-8") as f:
            c = count_file(rel, f.read())
        if c:
            out[rel] = c
    return out


def load_baseline(path):
    with open(path) as f:
        b = json.load(f)
    return b.get("patterns", []), b.get("counts", {})


def write_baseline(path, counts):
    doc = {"about": "lint_leaks.py: per-file, per-pattern counts that may only go down. "
                    "Lower them with: python3 lint_leaks.py --update",
           "patterns": NAMES,
           "counts": {f: {p: counts[f][p] for p in NAMES if p in counts[f]} for f in sorted(counts)}}
    with open(path, "w") as f:
        json.dump(doc, f, indent=1, ensure_ascii=False)
        f.write("\n")


def compare(known, base, now):
    """(rises, drops, untracked): rises/drops are (file, pattern, old, new); untracked are patterns
    the baseline doesn't have yet, with any nonzero count, as (file, pattern, n)."""
    rises, drops, untracked = [], [], []
    for f in sorted(set(base) | set(now)):
        for p in NAMES:
            old, new = base.get(f, {}).get(p, 0), now.get(f, {}).get(p, 0)
            if p not in known:
                if new:
                    untracked.append((f, p, new))
            elif new > old:
                rises.append((f, p, old, new))
            elif new < old:
                drops.append((f, p, old, new))
    return rises, drops, untracked


def where(root, rel, pattern, limit=5):
    """Line numbers where a regex pattern matches (for the failure message)."""
    rx = dict(PATTERNS).get(pattern)
    path = os.path.join(root, rel)
    if rx is None or not os.path.exists(path):
        return ""
    with open(path, encoding="utf-8") as f:
        lines = [i for i, line in enumerate(f, 1) if rx.search(line)]
    return f" (lines {', '.join(map(str, lines[:limit]))}{', ...' if len(lines) > limit else ''})" if lines else ""


def check(root=HERE, baseline=BASELINE, update=False, out=print):
    """True if nothing rose. update: also write the counts (only ever lower) to the baseline."""
    now = count(root)
    if not os.path.exists(baseline):
        out(f"no baseline at {os.path.relpath(baseline, root)}: run python3 lint_leaks.py --update to make one")
        if update:
            write_baseline(baseline, now)
            out("baseline written")
            return True
        return False
    known, base = load_baseline(baseline)
    rises, drops, untracked = compare(known, base, now)
    for f, p, old, new in rises:
        what = "rose" if f in base else "at zero, none allowed"     # a new file, or one --update cleared
        out(f"  {f}: {p} {old} -> {new} ({what}){where(root, f, p)}")
    for f, p, n in untracked:
        out(f"  {f}: {p} {n} (pattern not in the baseline yet; --update records it)")
    if drops:
        out("  went down (good): " + "; ".join(f"{f} {p} {old} -> {new}" for f, p, old, new in drops))
    if rises:
        out(f"leak lint: {len(rises)} count(s) rose. Take the new team-specific words out (use focus.json "
            "or season.json data instead); the baseline never goes up" + ("; not updating" if update else ""))
        return False
    if update:
        if drops or untracked or set(known) != set(NAMES):
            write_baseline(baseline, now)
            out("leak lint: baseline updated")
        else:
            out("leak lint: nothing to update")
        return True
    if untracked:
        out("leak lint: patterns missing from the baseline; run python3 lint_leaks.py --update")
        return False
    if drops:
        out("leak lint ok; counts went down: run python3 lint_leaks.py --update to lock them in")
    else:
        out("leak lint ok")
    return True


# --- self-test --------------------------------------------------------------------------------------
def self_test():
    """A temp tree with one file of each kind: a baseline of it passes; an extra "Cortland" fails
    (naming file, pattern and old -> new) and --update refuses it; a new file with a leak fails; "odds"
    in a comment doesn't count but in a string does; a drop passes and --update lowers the baseline."""
    problems = []
    tmp = tempfile.mkdtemp(prefix="lint_leaks_")
    try:
        files = {
            "web/app.js": '// odds model for Cortland\nconst t = "Cortland odds";\nconst u = `${odds.x} her odds`;\n',
            "web/app.html": '<html><head><style>.odds-row{}</style></head><body aria-label="Live odds">'
                            '<p>SUNYAC odds</p><script>var x = "odds";</script></body></html>\n',
            "web/manifest.json": '{"name": "Red Dragons Live", "description": "Odds for every game"}\n',
            "web/look.css": '/* odds */ .x::after { content: "odds"; }\n',
            "export_site.py": '"""odds docstring"""\nX = "D3 odds"\n',
            "cloud/x.py": 'TZ = "America/New_York"\n',
        }
        for rel, src in files.items():
            os.makedirs(os.path.dirname(os.path.join(tmp, rel)), exist_ok=True)
            with open(os.path.join(tmp, rel), "w", encoding="utf-8") as f:
                f.write(src)
        base = os.path.join(tmp, "leaks_baseline.json")
        msgs = []

        def run(update=False):
            del msgs[:]
            return check(tmp, base, update=update, out=msgs.append)

        expect = {"web/app.js": {"Cortland": 2, "she/her": 1, ODDS: 2},
                  "web/app.html": {"SUNYAC": 1, ODDS: 3},
                  "web/manifest.json": {"Red Dragons Live": 1, ODDS: 1},
                  "web/look.css": {ODDS: 1},
                  "export_site.py": {"Division III/D3": 1, ODDS: 1},
                  "cloud/x.py": {"America/New_York": 1}}
        got = count(tmp)
        if got != expect:
            problems.append(f"counts on the sample tree: {got} (expected {expect})")
        if run(update=False) or not run(update=True) or not run():
            problems.append("making a baseline and checking against it: " + " | ".join(msgs))

        with open(os.path.join(tmp, "web/app.js"), "a", encoding="utf-8") as f:
            f.write('const v = "Go Cortland";\n')
        if run() or not any("web/app.js: Cortland 2 -> 3" in m for m in msgs):
            problems.append("an extra Cortland didn't fail with file, pattern and old -> new: " + " | ".join(msgs))
        if run(update=True):
            problems.append("--update accepted a rise")
        with open(base) as f:
            if json.load(f)["counts"]["web/app.js"]["Cortland"] != 2:
                problems.append("--update raised the baseline")

        with open(os.path.join(tmp, "web/app.js"), "w", encoding="utf-8") as f:
            f.write(files["web/app.js"].replace('"Cortland odds"', '"Team odds"') + "// odds, odds, odds\n")
        if not run() or not any("went down" in m for m in msgs):
            problems.append("a drop (and odds in a comment) didn't pass with a note: " + " | ".join(msgs))
        if not run(update=True):
            problems.append("--update refused a drop")
        with open(base) as f:
            if json.load(f)["counts"]["web/app.js"].get("Cortland") != 1:
                problems.append("--update didn't lower the baseline")

        with open(os.path.join(tmp, "web/new.js"), "w", encoding="utf-8") as f:
            f.write('const n = "Red Dragons";\n')
        if run() or not any("web/new.js: Red Dragons 0 -> 1 (at zero, none allowed)" in m for m in msgs):
            problems.append("a new file with a leak didn't fail: " + " | ".join(msgs))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    for p in problems:
        print("  self-test: " + p)
    print("leak lint self-test ok" if not problems else "leak lint self-test FAILED")
    return not problems


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(0 if self_test() else 1)
    ok = check(update="--update" in sys.argv)
    ok = self_test() and ok
    sys.exit(0 if ok else 1)
