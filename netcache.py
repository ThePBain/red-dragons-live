"""Saved copies of the few pages the site build reads (schedule page, Hudl replay list).

Quick publishes (every change) use a copy up to MAX_AGE old, so they're fast and work offline.
The full morning/night update sets REFRESH so it always fetches. If a fetch fails, the last
good copy is used (and said so), so a dropped connection never stops a publish.
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DIR = os.path.join(HERE, "data", "cache")
MAX_AGE = 6 * 3600
REFRESH = False          # update.py sets this for full runs


def cached(name, fetch, max_age=None):
    path = os.path.join(DIR, name)
    age = time.time() - os.path.getmtime(path) if os.path.exists(path) else None
    limit = MAX_AGE if max_age is None else max_age
    if age is not None and not REFRESH and age < limit:
        return _read(path)
    try:
        value = fetch()
    except Exception as e:
        if age is None:
            raise
        print(f"  ({name}: offline? using the copy from {age / 3600:.1f} h ago: {e})", file=sys.stderr)
        return _read(path)
    os.makedirs(DIR, exist_ok=True)
    with open(path + ".tmp", "w") as f:
        f.write(value if isinstance(value, str) else json.dumps(value))
    os.replace(path + ".tmp", path)
    return value


def _read(path):
    with open(path) as f:
        text = f.read()
    return json.loads(text) if path.endswith(".json") else text
