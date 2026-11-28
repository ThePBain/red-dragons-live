#!/usr/bin/env python3
"""SUNYAC standings now and simulated to the end of the regular season.

Played conference games come from the ratings crawl (box scores); remaining ones from each
member's schedule page. Each remaining game is simulated from the fitted ratings (Poisson goals,
home ice, 5 minutes of 3-on-3 overtime, then a tie), 10,000 times.

Assumptions (stated on the site): 2 points for a win, 1 for a tie, ties broken by wins then a
coin flip. The finishing-position odds don't depend on the exact playoff format.
  python3 standings.py
"""
import json
import math
import os
import random
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import netcache  # noqa: E402
import paths     # noqa: E402
import ratings   # noqa: E402

sys.path.insert(0, paths.TRACKER)

MEMBERS = ["Buffalo State", "Canton", "Cortland", "Morrisville", "Oswego", "Plattsburgh", "Potsdam", "William Smith"]
SIMS = 10000


def remaining_games(sites):
    """Conference games not played yet, from every member's schedule page (deduplicated)."""
    import tracker
    out, seen = [], set()
    for team in MEMBERS:
        site = sites.get(team)
        if not site:
            continue
        try:
            page = netcache.cached(f"schedule-{re.sub(r'[^a-z]', '', team.lower())}.html",
                                   lambda s=site: ratings.get(s + ratings.PATHS[0].format(s=ratings.SEASON)))
            games = tracker.parse_schedule(page)
        except Exception as e:
            print(f"  {team}: schedule unavailable ({e})", file=sys.stderr)
            continue
        for g in games:
            opp = ratings.canon(g["opponent"])
            if opp not in MEMBERS or "exhibition" in g["opponent"].lower() or re.search(r"SUNYAC|NCAA", g["opponent"]):
                continue
            if "sidearm-schedule-game-completed" in g.get("classes", "") or g.get("result"):
                continue
            home, away = (team, opp) if g["venue"] == "home" else (opp, team)
            key = (g["start"][:10], home, away)
            if key not in seen:
                seen.add(key)
                out.append({"date": g["start"][:10], "home": home, "away": away})
    return out


def played_games(cache):
    return [g for g in ratings.unique_games(cache) if g["home"] in MEMBERS and g["away"] in MEMBERS]


def poisson(lam, rnd):
    l, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rnd.random()
        if p <= l:
            return k
        k += 1


def simulate(played, remaining, R, sims=SIMS, seed=7):
    m = R["model"]
    gm, sm = tuple(m["goals"]), tuple(m["shots"])
    w, pct = R["blend_goal_weight"], R["shooting_pct"]
    rnd = random.Random(seed)
    base = {t: [0, 0, 0] for t in MEMBERS}        # W L T so far
    for g in played:
        h, a = (g["gh"], g["ga"])
        if h > a:
            base[g["home"]][0] += 1; base[g["away"]][1] += 1
        elif h < a:
            base[g["away"]][0] += 1; base[g["home"]][1] += 1
        else:
            base[g["home"]][2] += 1; base[g["away"]][2] += 1
    today = __import__("datetime").date.today().isoformat()
    todo = [g for g in remaining if g["date"] >= today and not any(
        p["date"] == g["date"] and {p["home"], p["away"]} == {g["home"], g["away"]} for p in played)]
    rates = [(ratings.blended(gm, sm, pct, w, g["home"], g["away"], 1.0), ratings.blended(gm, sm, pct, w, g["away"], g["home"], 0.0))
             for g in todo]
    finish = {t: [0] * len(MEMBERS) for t in MEMBERS}
    pts_sum = {t: 0.0 for t in MEMBERS}
    rec_sum = {t: [0.0, 0.0, 0.0] for t in MEMBERS}
    for _ in range(sims):
        rec = {t: list(v) for t, v in base.items()}
        for g, (lh, la) in zip(todo, rates):
            h, a = poisson(lh, rnd), poisson(la, rnd)
            if h == a:   # 5 minutes of 3-on-3, then it stands as a tie
                tot = (lh + la) * 5 / 60
                if rnd.random() < 1 - math.exp(-tot):
                    if rnd.random() < lh / (lh + la):
                        h += 1
                    else:
                        a += 1
            if h > a:
                rec[g["home"]][0] += 1; rec[g["away"]][1] += 1
            elif h < a:
                rec[g["away"]][0] += 1; rec[g["home"]][1] += 1
            else:
                rec[g["home"]][2] += 1; rec[g["away"]][2] += 1
        order = sorted(MEMBERS, key=lambda t: (-(2 * rec[t][0] + rec[t][2]), -rec[t][0], rnd.random()))
        for i, t in enumerate(order):
            finish[t][i] += 1
            pts_sum[t] += 2 * rec[t][0] + rec[t][2]
            for j in range(3):
                rec_sum[t][j] += rec[t][j]
    table = []
    for t in MEMBERS:
        f = finish[t]
        table.append({"team": t, "now": base[t], "points": 2 * base[t][0] + base[t][2],
                      "left": sum(1 for g in todo if t in (g["home"], g["away"])),
                      "proj": [round(x / sims, 1) for x in rec_sum[t]], "proj_points": round(pts_sum[t] / sims, 1),
                      "first": round(f[0] / sims, 3), "top2": round(sum(f[:2]) / sims, 3),
                      "top4": round(sum(f[:4]) / sims, 3), "top6": round(sum(f[:6]) / sims, 3)})
    table.sort(key=lambda r: (-r["proj_points"], r["team"]))
    return {"members": MEMBERS, "sims": sims, "games_left": len(todo), "games_played": len(played), "table": table}


def build(sites=None):
    cache = json.load(open(ratings.CACHE))
    R = json.load(open(ratings.OUT))
    sites = sites or netcache.cached("team-sites.json", ratings.team_sites)
    return simulate(played_games(cache), remaining_games(sites), R)


if __name__ == "__main__":
    out = build()
    print(f"{out['games_played']} conference games played, {out['games_left']} left, {out['sims']} simulations")
    for r in out["table"]:
        print(f"  {r['team']:14s} now {r['now'][0]}-{r['now'][1]}-{r['now'][2]} ({r['points']} pts, {r['left']} left)  "
              f"proj {r['proj'][0]}-{r['proj'][1]}-{r['proj'][2]} ({r['proj_points']} pts)  "
              f"1st {r['first']:.0%}  top2 {r['top2']:.0%}  top4 {r['top4']:.0%}  top6 {r['top6']:.0%}")
