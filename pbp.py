#!/usr/bin/env python3
"""Full play-by-play for every game in the ratings crawl (for fitting the live model).

The ratings crawl keeps only scores and shots; this re-reads each box score page and converts
it with boxscore.parse into the live-feed format. Cached in data/pbp/ (one file per game); games
from the last 3 days are read again, since scorers correct box scores after a game.
  python3 pbp.py
"""
import hashlib
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import boxscore  # noqa: E402
import ratings   # noqa: E402
import league    # noqa: E402
import paths  # noqa: E402

OUT = paths.league_cache(HERE, "pbp", league=league.current())   # D3 women's data/pbp; others their untracked cache/pbp


REFRESH_DAYS = 3        # scorers fix box scores for a day or two after a game (as the stat sheets: update.py)


def stale(path, game_date, today=None, refresh_days=REFRESH_DAYS):
    """Should this game be (re)converted? Yes if it isn't saved yet, or it was played in the last
    refresh_days days (its box score may have been corrected since)."""
    from datetime import date
    if not os.path.exists(path):
        return True
    today = today or date.today()
    try:
        return (today - date.fromisoformat(game_date)).days <= refresh_days
    except (TypeError, ValueError):
        return False


def main():
    os.makedirs(OUT, exist_ok=True)
    cache = json.load(open(ratings.CACHE))
    # one URL per game (the same game is cached from both schools' sites); same rule as ratings.unique_games
    seen, wanted = set(), []
    for key, g in sorted(cache["games"].items(), key=lambda kv: kv[1]["date"]):
        names = g.get("names") or [g["home"], g["away"]]
        home, away = ratings.resolve(names[0], g.get("context")), ratings.resolve(names[1], g.get("context"))
        k = (g["date"], frozenset((home, away)), frozenset((g["gh"], g["ga"])))
        if k in seen or home == away:
            continue
        seen.add(k)
        wanted.append((key, dict(g, home=home, away=away)))
    done = fail = 0
    for key, g in wanted:
        path = os.path.join(OUT, hashlib.sha1(key.encode()).hexdigest()[:16] + ".json")
        if not stale(path, g["date"]):
            continue
        try:
            page = boxscore.get("https://" + key)
            m, d, y = g["date"][5:7], g["date"][8:10], g["date"][:4]
            feed = boxscore.parse(page, f"{int(m)}/{int(d)}/{y}")
            feed["Meta"] = {"key": key, "date": g["date"], "home": g["home"], "away": g["away"]}
            if g.get("context"):      # the ids the crawl placed its names by (outside D3 women's): feedread.context_of
                feed["Meta"]["context"] = g["context"]
            text = json.dumps(feed, separators=(",", ":"))
            try:
                with open(path) as f:
                    same = f.read() == text
            except OSError:
                same = False
            if not same:              # a re-read that changed nothing leaves the file (and git) alone
                with open(path + ".tmp", "w") as f:
                    f.write(text)
                os.replace(path + ".tmp", path)
                done += 1
        except Exception as e:
            fail += 1
            print(f"  {key}: {e}", file=sys.stderr)
        time.sleep(1.0)          # polite: at most one page a second
    print(f"{done} converted, {fail} failed, {len(os.listdir(OUT))} cached")


if __name__ == "__main__":
    main()
