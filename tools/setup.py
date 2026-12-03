#!/usr/bin/env python3
"""Get a fresh copy of the project ready, then run every test:   python3 tools/setup.py

  1. checks the tools it needs (Python 3.9+, Node; Chrome for the screen tests)
  2. fetches the published site into site/ (the gh-pages branch), which the tests check and builds update
  3. runs the full test suite, strict (a skipped test counts as a failure, as it does before a publish)

It changes nothing outside this folder and needs no secrets. Goal alerts use alerts/config.example.json
until you make alerts/config.json with your own ntfy topic (never committed). The Mac's scheduled jobs
are in launchd/ (their paths are this Mac's; edit them before loading them on another one).
"""
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(HERE, "site")


def say(ok, what, hint=""):
    print(f"  {'ok  ' if ok else 'MISSING'} {what}" + (f": {hint}" if hint and not ok else ""))
    return ok


def main():
    print("tools")
    good = say(sys.version_info >= (3, 9), f"Python {sys.version.split()[0]}", "3.9 or newer")
    node = shutil.which("node") or next((p for p in ("/usr/local/bin/node", "/opt/homebrew/bin/node") if os.path.exists(p)), None)
    good &= say(bool(node), "Node", "install Node.js (the odds model and its tests are JavaScript)")
    sys.path.insert(0, HERE)
    import test_screens
    say(bool(test_screens.CHROME), "Chrome", "install Google Chrome, or the screen tests can't run (they'll fail in a strict run)")
    if not good:
        sys.exit("fix the missing tools above, then run this again")

    print("site")
    if os.path.isdir(os.path.join(SITE, ".git")):
        say(True, "site/ is already a checkout of the published site")
    elif os.path.exists(SITE) and os.listdir(SITE):
        say(False, "site/ exists but isn't a git checkout", "move it aside and run this again")
        sys.exit(1)
    else:
        url = subprocess.run(["git", "-C", HERE, "remote", "get-url", "origin"], capture_output=True, text=True).stdout.strip()
        if not url:
            sys.exit("this copy has no 'origin' remote to fetch the published site from")
        r = subprocess.run(["git", "clone", "-q", "--branch", "gh-pages", "--single-branch", url, SITE])
        if not say(r.returncode == 0, f"fetched the published site into site/ (from {url})"):
            sys.exit(1)

    print("tests (strict)")
    import test
    sys.exit(0 if test.run(strict=True) else 1)


if __name__ == "__main__":
    main()
