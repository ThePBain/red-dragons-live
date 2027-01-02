"""Saved copies of the few pages the site build reads (schedule page, Hudl replay list).

Quick publishes (every change) use a copy up to MAX_AGE old, so they're fast and work offline.
The full morning/night update sets REFRESH so it always fetches. If a fetch fails, the last
good copy is used (and said so), so a dropped connection never stops a publish.

One folder (data/cache) for every league: D3 women's keeps its names, another league's names gain its id
(paths.cache_key, fixed when this module is imported: one process builds one league).
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
import paths  # noqa: E402
import league  # noqa: E402
_L = league.current()               # read once, here
DIR = paths.cache_dir(HERE)
MAX_AGE = 6 * 3600
REFRESH = False          # update.py sets this for full runs


def key(name):
    """A page's file name in DIR for this process's league (paths.cache_key: D3 women's names unchanged)."""
    return paths.cache_key(name, _L)


def cached(name, fetch, max_age=None):
    name = key(name)
    path = os.path.join(DIR, name)
    age = time.time() - os.path.getmtime(path) if os.path.exists(path) else None
    limit = MAX_AGE if max_age is None else max_age
    if age is not None and not REFRESH and age < limit:
        return _read(path)
    try:
        value = fetch()
        if age is not None and isinstance(value, str) and not value.strip() and os.path.getsize(path):
            raise ValueError("empty answer")       # a bot check or outage page; never replace a good copy with it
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


def prune(max_age_days=45):
    """Clear out the cache: NCAA.com scoreboard pages for finished days (their results live in
    data/ncaa-days.json), schedule pages from past seasons, and anything untouched for 45 days."""
    import re
    import time
    import ratings
    keep_season = (ratings.SEASON, f"{ratings.SEASON[:4]}-{int(ratings.SEASON[:4]) + 1}", ratings.prev_season(ratings.SEASON))
    now, freed, n = time.time(), 0, 0
    for f in os.listdir(DIR):
        p = os.path.join(DIR, f)
        age = (now - os.path.getmtime(p)) / 86400
        base = f.split("--", 1)[1] if "--" in f else f      # another league's page: its name after the league id
        old_board = base.startswith("ncaa-sb-") and age > 5
        m = re.search(r"-(\d{4}-\d{2,4})-\d\.html$", base)
        old_season = base.startswith("sched-") and m and m.group(1) not in keep_season
        if old_board or old_season or age > max_age_days:
            freed += os.path.getsize(p)
            os.remove(p)
            n += 1
    return n, freed
