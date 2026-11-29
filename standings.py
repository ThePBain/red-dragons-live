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
# Assumed playoff format (stated on the site): top 6; 1 and 2 get byes; first round 3v6 and 4v5;
# semifinals reseeded (1 plays the lowest seed left); higher seed hosts; overtime until a goal.
PLAYOFF_TEAMS = 6


def playoff_win(rates, home, away):
    """P(home wins) in a playoff game: regulation Poisson, then sudden-death overtime."""
    lh, la = rates(home, away)
    w, t, l = ratings.outcome_probs(lh, la)
    return w + t * lh / (lh + la)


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
    pair = lambda h, a: (ratings.blended(gm, sm, pct, w, h, a, 1.0), ratings.blended(gm, sm, pct, w, a, h, 0.0))
    pw_cache = {}

    def pwin(h, a):
        if (h, a) not in pw_cache:
            pw_cache[(h, a)] = playoff_win(pair, h, a)
        return pw_cache[(h, a)]

    reach = {t: {"playoffs": 0, "semis": 0, "final": 0, "champion": 0} for t in MEMBERS}
    seed_count = {t: [0] * len(MEMBERS) for t in MEMBERS}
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
        # the playoffs, under the assumed format
        seeds = order[:PLAYOFF_TEAMS]
        for i, t in enumerate(order):
            seed_count[t][i] += 1
        for t in seeds:
            reach[t]["playoffs"] += 1
        play = lambda hi, lo: hi if rnd.random() < pwin(hi, lo) else lo     # higher seed hosts
        r1 = [play(seeds[2], seeds[5]), play(seeds[3], seeds[4])]
        left = sorted(r1, key=seeds.index)
        semis = [(seeds[0], left[1]), (seeds[1], left[0])]                  # 1 plays the lowest seed left
        for a, b in semis:
            reach[a]["semis"] += 1
            reach[b]["semis"] += 1
        finalists = sorted([play(a, b) for a, b in semis], key=seeds.index)
        for t in finalists:
            reach[t]["final"] += 1
        reach[play(finalists[0], finalists[1])]["champion"] += 1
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
    for r in table:
        r["playoffs"] = {k: round(v / sims, 3) for k, v in reach[r["team"]].items()}
    # the most likely bracket: teams in order of average finish, with exact odds for each matchup
    avg_pos = {t: sum(i * c for i, c in enumerate(seed_count[t])) / sims for t in MEMBERS}
    seeds = sorted(MEMBERS, key=lambda t: avg_pos[t])[:PLAYOFF_TEAMS]
    bracket = projected_bracket(seeds, pwin)
    return {"members": MEMBERS, "sims": sims, "games_left": len(todo), "games_played": len(played), "table": table,
            "bracket": bracket, "format": "Top 6; seeds 1-2 get byes; 3v6 and 4v5; semis reseeded; higher seed hosts; OT until a goal"}


def projected_bracket(seeds, pwin):
    """Odds for each slot of the bracket if the season ends with these seeds."""
    s = seeds
    q1 = [(s[2], s[5], pwin(s[2], s[5])), (s[3], s[4], pwin(s[3], s[4]))]
    semi_reach = {}            # (slot, team) -> probability
    final_reach, champ = {}, {}
    # enumerate the four first-round outcomes, then semis and final exactly
    for w1, p1 in ((s[2], q1[0][2]), (s[5], 1 - q1[0][2])):
        for w2, p2 in ((s[3], q1[1][2]), (s[4], 1 - q1[1][2])):
            pr = p1 * p2
            low, high = sorted([w1, w2], key=s.index)[::-1]
            semis = [(s[0], low), (s[1], high)]
            for slot, (a, b) in enumerate(semis):
                semi_reach[(slot, b)] = semi_reach.get((slot, b), 0) + pr
            pa = pwin(s[0], low)
            pb = pwin(s[1], high)
            for fa, qa in ((s[0], pa), (low, 1 - pa)):
                for fb, qb in ((s[1], pb), (high, 1 - pb)):
                    pf = pr * qa * qb
                    final_reach[fa] = final_reach.get(fa, 0) + pf
                    final_reach[fb] = final_reach.get(fb, 0) + pf
                    hi, lo = sorted([fa, fb], key=s.index)
                    pc = pwin(hi, lo)
                    champ[hi] = champ.get(hi, 0) + pf * pc
                    champ[lo] = champ.get(lo, 0) + pf * (1 - pc)
    r = lambda x: round(x, 3)
    return {
        "seeds": s,
        "first_round": [{"home": a, "away": b, "home_win": r(p), "home_seed": s.index(a) + 1, "away_seed": s.index(b) + 1}
                        for a, b, p in q1],
        "semis": [{"seed_team": s[0], "seed": 1, "opponents": {t: r(p) for (slot, t), p in semi_reach.items() if slot == 0}},
                  {"seed_team": s[1], "seed": 2, "opponents": {t: r(p) for (slot, t), p in semi_reach.items() if slot == 1}}],
        "final": {t: r(p) for t, p in sorted(final_reach.items(), key=lambda kv: -kv[1])},
        "champion": {t: r(p) for t, p in sorted(champ.items(), key=lambda kv: -kv[1])},
    }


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
              f"1st {r['first']:.0%}  top2 {r['top2']:.0%}  top4 {r['top4']:.0%}  "
              f"| playoffs {r['playoffs']['playoffs']:.0%} semis {r['playoffs']['semis']:.0%} final {r['playoffs']['final']:.0%} champ {r['playoffs']['champion']:.0%}")
    b = out["bracket"]
    print("projected seeds:", ", ".join(f"{i + 1} {t}" for i, t in enumerate(b["seeds"])))
    for m in b["first_round"]:
        print(f"  first round: ({m['home_seed']}) {m['home']} {m['home_win']:.0%} vs ({m['away_seed']}) {m['away']}")
    print("  champion if seeded like this:", {t: f"{p:.0%}" for t, p in b["champion"].items()})
