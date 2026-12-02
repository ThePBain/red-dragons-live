#!/usr/bin/env python3
# Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
"""Build project.zip for the CS50 final project (Gradescope wants it under 15 MB).

Contents: every file git tracks in this project, plus the built site (site/, its own repo, which
includes site/alerts: the copy of the goal-alert code the cloud job uses), plus the goal-alert
project itself (~/cortland-tracker -> cortland-tracker/, its own repo; its config.json, which
holds the secret alert channel, is untracked and so never included). Left out: the download
cache, Python caches, and the raw text from the abandoned jersey-number OCR experiment
(games/*/ocr.jsonl). Nothing with a secret is tracked (config.json isn't).

    python3 tools/make_submission.py            -> ~/Desktop/project.zip
    python3 tools/make_submission.py out.zip    -> out.zip
"""
import io
import os
import subprocess
import sys
import tarfile
import zipfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.expanduser("~/Desktop/project.zip")
SKIP = ("ocr.jsonl", "/__pycache__/", ".pyc")


def tracked(repo, prefix=""):
    """(path in the zip, bytes) for every file git tracks in `repo`, as committed."""
    tar = subprocess.run(["git", "-C", repo, "archive", "HEAD"], capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(tar)) as t:
        for m in t.getmembers():
            if m.isfile() and not any(s in m.name for s in SKIP):
                yield prefix + m.name, t.extractfile(m).read()


def main():
    dirty = subprocess.run(["git", "-C", HERE, "status", "--porcelain"], capture_output=True, text=True).stdout.strip()
    if dirty:
        print("note: uncommitted changes aren't included (commit them first):\n" + dirty[:500])
    n = 0
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in tracked(HERE):
            z.writestr("project/" + name, data)
            n += 1
        for name, data in tracked(os.path.join(HERE, "site"), "site/"):
            z.writestr("project/" + name, data)
            n += 1
        alerts = os.path.expanduser("~/cortland-tracker")
        if os.path.isdir(os.path.join(alerts, ".git")):
            for name, data in tracked(alerts, "cortland-tracker/"):
                assert not name.endswith("/config.json"), "config.json must never be tracked"
                z.writestr("project/" + name, data)
                n += 1
    mb = os.path.getsize(OUT) / 1e6
    print(f"{OUT}: {n} files, {mb:.1f} MB" + ("" if mb < 15 else "  <-- OVER 15 MB"))
    return mb < 15


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
