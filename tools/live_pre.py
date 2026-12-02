#!/usr/bin/env python3
# Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
"""Pregame inputs for the live-odds test: for every game of a past season, the expected goals and
shots the model would have given THAT MORNING (ratings from earlier games + the season before,
settings as they are now). Writes data/live-eval-<season>.json for tools/evaluate_live.js.

  python3 tools/live_pre.py 2025-26
"""
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tools"))
import evaluate  # noqa: E402
import ratings   # noqa: E402


def main(season):
    current = season == ratings.SEASON
    src = ratings.CACHE if current else os.path.join(HERE, "data", f"boxscores-{season}.json")
    box = json.load(open(src))["games"]
    if current:      # this season's cache keys have no scheme; play-by-play lives in data/pbp
        box = {"https://" + k: dict(g, home=ratings.canon(g["names"][0]), away=ratings.canon(g["names"][1]))
               if g.get("names") else g for k, g in box.items()}
    feeds = {}
    for p in glob.glob(os.path.join(HERE, "data", "pbp" if current else f"pbp-{season}", "*.json")):
        meta = json.load(open(p)).get("Meta") or {}
        url = meta.get("url") or ("https://" + meta["key"] if meta.get("key") else None)
        if url in box:
            feeds[url] = os.path.relpath(p, HERE)
    games = sorted(((u, g) for u, g in box.items() if u in feeds), key=lambda ug: ug[1]["date"])
    all_box = evaluate.season_games(season)
    S0 = ratings.SETTINGS
    prior = (evaluate.prior_from(season, S0["prior_scale"][0]), evaluate.prior_from(season, S0["prior_scale"][1]))
    out, cache = [], {}
    saved, ratings.FEW_GAMES = ratings.FEW_GAMES, S0["few_games"]
    try:
        for url, g in games:
            d = g["date"]
            if d not in cache:
                past = [x for x in all_box if x["date"] < d]
                R = ratings.fit_all(past or [dict(home="__x", away="__y", gh=1, ga=1, sh=28, sa=28, date="")],
                                    S0["prior_sd"], S0["prior_scale"], S0["blend_goal_weight"], prior=prior)
                cache = {d: R}
            R = cache[d]
            gm, sm = R["_gm"], R["_sm"]
            w, pct = R["blend_goal_weight"], R["shooting_pct"] or 0.085
            hf, af = (0.5, 0.5) if g.get("neutral") else (1.0, 0.0)
            pre = {"us": ratings.blended(gm, sm, pct, w, g["home"], g["away"], hf),
                   "them": ratings.blended(gm, sm, pct, w, g["away"], g["home"], af),
                   "usShots": ratings.expect(sm, g["home"], g["away"], hf),
                   "themShots": ratings.expect(sm, g["away"], g["home"], af)}
            # the official result (box score): overtime goals count, a shootout leaves it a tie
            res = 1 if g.get("so") or g["gh"] == g["ga"] else 0 if g["gh"] > g["ga"] else 2
            out.append({"feed": feeds[url], "date": d, "home": g["home"], "away": g["away"],
                        "playoff": bool(g.get("post")), "pre": pre,
                        "result": res, "final": [g["gh"], g["ga"]], "so": bool(g.get("so"))})
    finally:
        ratings.FEW_GAMES = saved
    path = os.path.join(HERE, "data", f"live-eval-{season}.json")
    json.dump(out, open(path, "w"))
    print(f"{len(out)} games with pregame inputs -> {path}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "2025-26")
