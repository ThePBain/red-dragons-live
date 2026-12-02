#!/usr/bin/env python3
# Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
"""Box scores (goals AND shots) for every D3 women's game of a past season, for honest model tests.

  python3 tools/past_season.py 2025-26      -> data/boxscores-2025-26.json

Walks every team's schedule page for that season, reads each game's box score once (the same game
is linked from both schools) and saves as it goes, so it can be stopped and restarted.
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import ncaa      # noqa: E402
import ratings   # noqa: E402


def main(season):
    out_path = os.path.join(HERE, "data", f"boxscores-{season}.json")
    cache = json.load(open(out_path)) if os.path.exists(out_path) else {"games": {}, "skip": []}
    sites = json.load(open(ncaa.SITES))
    done = {(g["date"], frozenset((g["home"], g["away"]))) for g in cache["games"].values()}
    new = fail = 0
    for team in ncaa.TEAMS:
        if team not in sites:
            continue
        try:
            rows = ncaa.team_games(team, sites[team], season)
        except Exception as e:
            print(f"  {team}: {e}")
            continue
        for r in rows:
            if r["exhibition"] or "box" not in r or "result" not in r or r["opp"] not in ncaa.CONF:
                continue
            key = (r["date"], frozenset((team, r["opp"])))
            url = r["box"]
            if key in done or url in cache["skip"] or url in cache["games"]:
                continue
            try:
                g = ratings.parse_box(ratings.get(url))
            except Exception as e:
                fail += 1
                cache["skip"].append(url)
                continue
            time.sleep(0.6)
            if not g:
                cache["skip"].append(url)
                continue
            g["home"], g["away"] = ratings.canon(g["names"][0]), ratings.canon(g["names"][1])
            g["date"] = g["date"] or r["date"]
            g["neutral"] = r["venue"] == "neutral"
            g["post"] = r["post"]
            cache["games"][url] = g
            done.add(key)
            new += 1
            if new % 25 == 0:
                json.dump(cache, open(out_path + ".tmp", "w"))
                os.replace(out_path + ".tmp", out_path)
                print(f"  {new} new box scores ({team})", flush=True)
    json.dump(cache, open(out_path + ".tmp", "w"))
    os.replace(out_path + ".tmp", out_path)
    print(f"{new} new, {fail} failed, {len(cache['games'])} games for {season}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "2025-26")
