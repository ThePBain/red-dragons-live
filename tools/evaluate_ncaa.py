#!/usr/bin/env python3
"""Honest test of the NCAA tournament odds: from a few dates of a past season, rebuild the ratings
from only the games played by then (plus the season before), run the same season simulation the app
runs (rest of the regular season, conference tournaments, NPI, at-large picks), and score each
team's chance of making the 13-team field against the real field.

  python3 tools/evaluate_ncaa.py 2025-26          (writes data/ncaa-evaluation-2025-26.json)

Scored with the Brier score (lower is better) and log loss, against two simple guesses: every team
at the field's share (13 of the teams), and today's NPI order (the top 13 in, everyone else out,
softened to 90/10 so a miss isn't infinitely wrong). Conference membership and rules are this
season's (a team that changed conference since would be simulated in its new one).
"""
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tools"))
import evaluate  # noqa: E402
import ncaa      # noqa: E402
import ratings   # noqa: E402

# the real fields (NCAA selections). 2026: see ncaa.check()
FIELDS = {"2025-26": {"aq": {"Endicott", "Wilkes", "Saint Benedict", "Amherst", "Plattsburgh", "Elmira", "Adrian"},
                      "at_large": {"Augsburg", "Hamline", "Nazareth", "Norwich", "Williams", "Wisconsin-River Falls"}}}
CUTS = {"2025-26": ["2025-12-01", "2026-01-05", "2026-02-01", "2026-02-22"]}
SIMS = 1000


def ratings_before(season, cut):
    box = [g for g in evaluate.season_games(season) if g["date"] < cut]
    S0 = ratings.SETTINGS
    prior = (evaluate.prior_from(season, S0["prior_scale"][0]), evaluate.prior_from(season, S0["prior_scale"][1]))
    saved, ratings.FEW_GAMES = ratings.FEW_GAMES, S0["few_games"]
    try:
        return ratings.fit_all(box, S0["prior_sd"], S0["prior_scale"], S0["blend_goal_weight"], prior=prior)
    finally:
        ratings.FEW_GAMES = saved


def run(season, cut, sims=SIMS):
    fixtures = json.load(open(os.path.join(HERE, "data", "ncaa-fixtures", f"{season}.json")))
    played = [g for g in fixtures if g["date"] < cut]
    remaining = [g for g in fixtures if g["date"] >= cut]
    out = ncaa.simulate(played, remaining, ratings_before(season, cut), sims=sims, today=cut)
    real = FIELDS[season]["aq"] | FIELDS[season]["at_large"]
    teams = [r for r in out["table"] if r["team"] in ncaa.CONF]
    share = len(real) / len(teams)
    by_npi = sorted(teams, key=lambda r: -r["npi_now"])
    npi_in = {r["team"] for r in by_npi[:len(real)]}
    clip = lambda p: min(1 - 1e-3, max(1e-3, p))
    score = {"model": [0.0, 0.0], "field share": [0.0, 0.0], "NPI order today": [0.0, 0.0]}
    for r in teams:
        y = 1 if r["team"] in real else 0
        for k, p in (("model", r["field"]), ("field share", share), ("NPI order today", 0.9 if r["team"] in npi_in else 0.1)):
            score[k][0] += (p - y) ** 2
            score[k][1] -= math.log(clip(p) if y else 1 - clip(p))
    n = len(teams)
    likeliest = [r["team"] for r in sorted(teams, key=lambda r: -r["field"])[:len(real)]]
    return {"cut": cut, "teams": n, "games_left": out["games_left"],
            "brier": {k: round(v[0] / n, 4) for k, v in score.items()},
            "log_loss": {k: round(v[1] / n, 4) for k, v in score.items()},
            "likeliest_13_in_real_field": len(set(likeliest) & real),
            "real_field_odds": {t: next(r["field"] for r in teams if r["team"] == t) for t in sorted(real)},
            "missed": sorted(real - set(likeliest)), "wrongly_in": sorted(set(likeliest) - real)}


def main(season):
    res = [run(season, c) for c in CUTS[season]]
    for r in res:
        print(f"\nfrom {r['cut']} ({r['games_left']} games left): the 13 likeliest include {r['likeliest_13_in_real_field']} of the real field")
        for k in r["brier"]:
            print(f"  {k:16s} Brier {r['brier'][k]:.4f}  log loss {r['log_loss'][k]:.4f}")
        print("  real field's odds: " + ", ".join(f"{t} {p:.0%}" for t, p in sorted(r["real_field_odds"].items(), key=lambda kv: -kv[1])))
        if r["missed"]:
            print(f"  missed {', '.join(r['missed'])}; had instead {', '.join(r['wrongly_in'])}")
    with open(os.path.join(HERE, "data", f"ncaa-evaluation-{season}.json"), "w") as f:
        json.dump({"season": season, "sims": SIMS, "dates": res}, f, indent=1)
    return res


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "2025-26")
