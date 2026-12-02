# Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
"""Find a game's saved stat sheet (Sidearm feed) for a Hudl broadcast.

Three places, first match wins:
  1. games/<broadcast id>.feed.json   saved by hand
  2. ~/cortland-tracker/feeds/<YYYY-MM-DD>-<opponent>.json
     saved automatically by the goal-alert tracker during and after every game (live feed)
  3. sheets/<YYYY-MM-DD>-<opponent>.json
     converted from the game's box score page by boxscore.py (any game, any time)
"""
import glob
import json
import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import hudl

HERE = os.path.dirname(os.path.abspath(__file__))
GAMES = os.path.join(HERE, "games")
import paths
TRACKER_FEEDS = os.path.join(paths.TRACKER, "feeds")
BOX_SHEETS = os.path.join(HERE, "sheets")
ET = ZoneInfo("America/New_York")

_dates = {"at": 0.0, "map": {}}


def broadcast_date(bid):
    """Local (Eastern) date of a broadcast, e.g. '2026-11-21'. Cached list from Hudl."""
    if time.time() - _dates["at"] > 600 or bid not in _dates["map"]:
        try:
            import netcache
            _dates["map"] = {g["id"]: g["date"] for g in netcache.cached("hudl-games.json", lambda: hudl.list_games(per_page=60))}
            _dates["at"] = time.time()
        except Exception:
            pass
    iso = _dates["map"].get(str(bid))
    return datetime.fromisoformat(iso).astimezone(ET).date().isoformat() if iso else None


def feed_path(bid, date=None):
    p = os.path.join(GAMES, f"{bid}.feed.json")
    if os.path.exists(p):
        return p
    date = date or broadcast_date(bid)
    return all_sheets().get(date) if date else None


def all_sheets():
    """{date: path} for every saved stat sheet; the live-feed copy wins over the box score."""
    out = {}
    for folder in (BOX_SHEETS, TRACKER_FEEDS):          # later folders overwrite earlier ones
        for p in sorted(glob.glob(os.path.join(folder, "*.json"))):
            date = os.path.basename(p)[:10]
            if _is_date(p, date):
                out[date] = p
    return out


def _is_date(path, date):
    """The tracker names files by schedule date; double-check against the feed's own date."""
    try:
        with open(path) as f:
            m, d, y = (int(x) for x in json.load(f)["Game"]["Date"].split("/"))
        return f"{y:04d}-{m:02d}-{d:02d}" == date
    except Exception:
        return False


def load_feed(bid, date=None):
    p = feed_path(bid, date)
    if not p:
        return None
    with open(p) as f:
        return json.load(f)
