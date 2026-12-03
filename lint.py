#!/usr/bin/env python3
"""Quick lint with nothing to install (runs before every publish via test.py --quick):

  - every Python file compiles under the Mac's own Python 3.9 (the LaunchAgents run it, so newer
    syntax would break the overnight update), and under this Python;
  - imports that are never used, and names assigned in a function but never read (often a typo);
  - every JavaScript file parses (node --check): all of web/*.js, tools/*.js and test_*.js, found by glob,
    so a new script is checked without being listed here.

  python3 lint.py        prints each problem; exits 1 if there are any"""
import ast
import glob
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OLD_PY = "/usr/bin/python3"           # the LaunchAgents' Python (3.9 on this Mac)
NODE = next((p for p in ("/usr/local/bin/node", "/opt/homebrew/bin/node") if os.path.exists(p)), "node")
SKIP = ("site/", "sheets/", "games/", "data/", "tools/ocr", "__pycache__")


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
