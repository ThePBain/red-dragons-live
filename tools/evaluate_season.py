#!/usr/bin/env python3
# Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
"""Honest test of the SEASON odds (standings), with and without rating uncertainty.

From a few dates last season, rebuild the ratings from only the games played by then (plus the
season before), simulate the rest of the regular season many times, and score the predicted final
conference tables against what really happened:
  - who finishes 1st in each conference (log loss: lower is better)
  - each team finishing in its conference's top 2 (Brier: lower is better)
  - each team's final points: how often the truth lands inside the 80% range (should be ~80%)
`spread` multiplies each team's rating uncertainty: 0 = ratings treated as exactly right (the
old behaviour), 1 = the uncertainty the fit reports.

  python3 tools/evaluate_season.py 2025-26
"""
import json
import math
import os
import random
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tools"))
import evaluate  # noqa: E402
import ncaa      # noqa: E402
import ratings   # noqa: E402

CUTS = {"2025-26": ["2025-12-01", "2026-01-05", "2026-02-01"]}
SPREADS = (0, 0.5, 1.0, 1.5, 2.0, 3.0)
SIMS = 1500
RULE_211 = {"points": (2, 2, 1, 1), "shootout": False}


def rule(c):
    return ncaa.CONF_RULES.get(c, RULE_211)


def run(season, cut, spreads=SPREADS, sims=SIMS):
    box = [g for g in evaluate.season_games(season) if g["date"] < cut]
    S0 = ratings.SETTINGS
    prior = (evaluate.prior_from(season, S0["prior_scale"][0]), evaluate.prior_from(season, S0["prior_scale"][1]))
    saved, ratings.FEW_GAMES = ratings.FEW_GAMES, S0["few_games"]
    try:
        R = ratings.fit_all(box, S0["prior_sd"], S0["prior_scale"], S0["blend_goal_weight"], prior=prior)
    finally:
        ratings.FEW_GAMES = saved
    fixtures = json.load(open(os.path.join(HERE, "data", "ncaa-fixtures", f"{season}.json")))
    regular = [g for g in fixtures if not g.get("post")]
    played = [g for g in regular if g["date"] < cut]
    todo = [g for g in regular if g["date"] >= cut]
    confs = [c for c in ncaa.CONFERENCES if c != "Independent"]
    members = {c: set(ncaa.CONFERENCES[c]) for c in confs}
    actual = {}
    for c in confs:
        cg = [g for g in regular if g["home"] in members[c] and g["away"] in members[c] and g.get("conf")]
        order, pts = ncaa.conference_table(c, cg, rule(c))
        actual[c] = (order, pts)
    out = {}
    for spread in spreads:
        rnd = random.Random(2026)                      # same random numbers for every spread
        S = ncaa.Season(R, rnd, spread=spread)
        first = {c: Counter() for c in confs}
        top2 = Counter()
        pts_sims = defaultdict(list)
        for _ in range(sims):
            S.draw()
            sim = []
            for g in todo:
                c = ncaa.CONF.get(g["home"]) if g.get("conf") else None
                sim.append(S.regular(g, bool(c and rule(c)["shootout"])))
            season_games = played + sim
            for c in confs:
                cg = [g for g in season_games if g["home"] in members[c] and g["away"] in members[c] and g.get("conf")]
                order, pts = ncaa.conference_table(c, cg, rule(c))
                first[c][order[0]] += 1
                for t in order[:2]:
                    top2[t] += 1
                for t in order:
                    pts_sims[t].append(pts[t])
        ll = [-math.log(max(first[c][actual[c][0][0]] / sims, 0.5 / sims)) for c in confs]
        brier, cover, n = 0.0, 0, 0
        for c in confs:
            order, pts = actual[c]
            for t in order:
                p = top2[t] / sims
                brier += (p - (1 if t in order[:2] else 0)) ** 2
                xs = sorted(pts_sims[t])
                lo, hi = xs[int(0.1 * len(xs))], xs[int(0.9 * len(xs)) - 1]
                cover += lo <= pts[t] <= hi
                n += 1
        out[spread] = {"first_logloss": round(sum(ll) / len(ll), 4), "top2_brier": round(brier / n, 4),
                       "points_in_80pct_range": round(cover / n, 3), "teams": n}
    return out, len(todo)


def main(season):
    total = defaultdict(lambda: defaultdict(float))
    for cut in CUTS[season]:
        res, left = run(season, cut)
        print(f"\nfrom {cut} ({left} regular-season games left):")
        print(f"  {'spread':>6s}  {'1st logloss':>11s}  {'top-2 brier':>11s}  {'points in 80% range':>20s}")
        for sp, r in res.items():
            print(f"  {sp:6.1f}  {r['first_logloss']:11.4f}  {r['top2_brier']:11.4f}  {r['points_in_80pct_range']:20.0%}")
            for k in ("first_logloss", "top2_brier", "points_in_80pct_range"):
                total[sp][k] += r[k] / len(CUTS[season])
    print("\naverage over the three dates:")
    for sp, r in total.items():
        print(f"  spread {sp:3.1f}:  1st logloss {r['first_logloss']:.4f}  top-2 brier {r['top2_brier']:.4f}  80% range holds {r['points_in_80pct_range']:.0%}")
    return total


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "2025-26")
