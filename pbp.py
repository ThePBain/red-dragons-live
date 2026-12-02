#!/usr/bin/env python3
# Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
"""Full play-by-play for every game in the ratings crawl (for fitting the live model).

The ratings crawl keeps only scores and shots; this re-reads each box score page and converts
it with boxscore.parse into the live-feed format. Cached in data/pbp/ (one file per game).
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

OUT = os.path.join(HERE, "data", "pbp")


def main():
    os.makedirs(OUT, exist_ok=True)
    cache = json.load(open(ratings.CACHE))
    # one URL per game (the same game is cached from both schools' sites); same rule as ratings.unique_games
    seen, wanted = set(), []
    for key, g in sorted(cache["games"].items(), key=lambda kv: kv[1]["date"]):
        names = g.get("names") or [g["home"], g["away"]]
        home, away = ratings.canon(names[0]), ratings.canon(names[1])
        k = (g["date"], frozenset((home, away)), frozenset((g["gh"], g["ga"])))
        if k in seen or home == away:
            continue
        seen.add(k)
        wanted.append((key, dict(g, home=home, away=away)))
    done = fail = 0
    for key, g in wanted:
        path = os.path.join(OUT, hashlib.sha1(key.encode()).hexdigest()[:16] + ".json")
        if os.path.exists(path):
            continue
        try:
            page = boxscore.get("https://" + key)
            m, d, y = g["date"][5:7], g["date"][8:10], g["date"][:4]
            feed = boxscore.parse(page, f"{int(m)}/{int(d)}/{y}")
            feed["Meta"] = {"key": key, "date": g["date"], "home": g["home"], "away": g["away"]}
            with open(path, "w") as f:
                json.dump(feed, f, separators=(",", ":"))
            done += 1
        except Exception as e:
            fail += 1
            print(f"  {key}: {e}", file=sys.stderr)
        time.sleep(0.7)
    print(f"{done} converted, {fail} failed, {len(os.listdir(OUT))} cached")


if __name__ == "__main__":
    main()
