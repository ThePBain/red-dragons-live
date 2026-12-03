#!/usr/bin/env python3
"""Nightly copy of the shared scorer data into this repo, so it never lives only on Supabase.
Runs on GitHub Actions (.github/workflows/supabase-backup.yml) with the SUPABASE_SECRET_KEY secret;
the daily read also keeps the free Supabase project from pausing for inactivity.

The repo is public, so only what anyone can already read is saved: every score_events row, minus
who entered it (created_by). The scorers table (names, pending requests) is never copied: the log
says how many there are and how many are approved.

    SUPABASE_SECRET_KEY=... python3 tools/supabase_backup.py      writes data/supabase/score_events.json
"""
import json
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "data", "supabase")
# the columns saved, per table (created_by is left out on purpose: see above)
SAVED = {"score_events": ["id", "sport", "game_key", "kind", "team", "period", "clock_seconds",
                          "penalty_seconds", "player", "removed", "created_at"]}
PAGE = 1000


def get(url, key, path):
    req = urllib.request.Request(f"{url}/rest/v1/{path}", headers={"apikey": key, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def fetch(url, key, table, cols):
    """Every row of a table (these columns), oldest first, a page at a time."""
    rows, offset = [], 0
    while True:
        batch = get(url, key, f"{table}?select={','.join(cols)}&order=id.asc&limit={PAGE}&offset={offset}")
        rows += batch
        if len(batch) < PAGE:
            return rows
        offset += PAGE


def write(path, cols, rows):
    """One row per line, so a day's new entries show up as a few added lines in git. Only the saved
    columns are written, whatever the rows carry."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    lines = [json.dumps({c: r.get(c) for c in cols}, separators=(",", ":"), ensure_ascii=False) for r in rows]
    with open(path + ".tmp", "w") as f:
        f.write('{"v": 1, "columns": ' + json.dumps(cols) + ', "rows": [\n' + ",\n".join(lines) + "\n]}\n")
    os.replace(path + ".tmp", path)


def read(path):
    """The rows saved in a backup file (for putting them back into a new project)."""
    with open(path) as f:
        return json.load(f)["rows"]


def main():
    key = os.environ.get("SUPABASE_SECRET_KEY", "").strip()
    if not key:
        sys.exit("SUPABASE_SECRET_KEY isn't set (it's a GitHub secret; it's never stored in the repo)")
    with open(os.path.join(HERE, "supabase.json")) as f:
        url = json.load(f)["url"]
    for table, cols in SAVED.items():
        rows = fetch(url, key, table, cols)
        write(os.path.join(OUT, f"{table}.json"), cols, rows)
        print(f"{table}: {len(rows)} rows saved")
    req = get(url, key, "scorers?select=approved")
    print(f"scorers: {len(req)} ({sum(1 for r in req if r.get('approved'))} approved); not copied (private)")


if __name__ == "__main__":
    main()
