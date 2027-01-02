#!/usr/bin/env python3
"""SUNYAC standings now and simulated to the end of the regular season.

Played conference games come from the ratings crawl (box scores); remaining ones from each
member's schedule page. Each remaining game is simulated from the fitted ratings (Poisson goals,
home ice, 5 minutes of 3-on-3 overtime, then a tie), 10,000 times.

Rules, checked against the 2025-26 and 2026-27 SUNYAC tables on USCHO (every team's points add
up): a win is 2 points (regulation or overtime), a tie after the 5-minute overtime is 1 each, and
an overtime loss is 1. Shootouts don't change points (the game stays a tie). Playoff format, from
SUNY Canton's 2026-27 schedule release and Cortland's 2026 tournament preview: top 6; seeds 1 and 2
get byes and host the semifinals; 3 hosts 6 and 4 hosts 5; teams are reseeded after each round so
the top seed plays the lowest left; the highest remaining seed hosts the final.
Not found anywhere reachable: SUNYAC's tiebreaker policy. Assumed: head-to-head points among the
tied teams, then wins, then a coin flip (the first two steps of ECAC's published order). It can't be the
whole SUNYAC rule: in 2025-26 Oswego and Cortland tied on 18 points, split their two games and both had
8 wins, and Oswego was seeded 2nd.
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
import league    # noqa: E402
from sampling import poisson  # noqa: E402,F401  (shared with ncaa.py; standings.poisson is still this function)

sys.path.insert(0, paths.TRACKER)

# the build team's conference race (league.json own_race_conf; ncaa.CONFERENCES holds this very list); none
# in a league without one (every league but D3 women's: standings.py is D3 women's SUNYAC race, DESIGN 12.2)
_L = league.current()
OWN_RACE_CONF = _L.own_race_conf
MEMBERS = (_L.season_value("conferences", ratings.SEASON)[OWN_RACE_CONF] if OWN_RACE_CONF else [])
SIMS = 10000
# Playoff format (sources above): top 6; 1 and 2 get byes; first round 3v6 and 4v5; reseeded each
# round; higher seed hosts; playoff overtime until a goal.
PLAYOFF_TEAMS = 6


def points(r):
    """W L T OL -> points: 2 per win, 1 per tie, 1 per overtime loss."""
    return 2 * r[0] + r[2] + r[3]


def rank(rec, h2h, rnd):
    """Order by points; tied teams by head-to-head points among themselves, then wins, then a coin flip."""
    groups = {}
    for t in MEMBERS:
        groups.setdefault(points(rec[t]), []).append(t)
    order = []
    for pts in sorted(groups, reverse=True):
        tied = groups[pts]
        hh = {t: sum(h2h.get((t, o), 0) for o in tied if o != t) for t in tied}
        order += sorted(tied, key=lambda t: (-hh[t], -rec[t][0], rnd.random()))
    return order


def playoff_win(rates, home, away):
    """P(home wins) in a playoff game: regulation Poisson, then sudden-death overtime."""
    lh, la = rates(home, away)
    w, t, l = ratings.outcome_probs(lh, la)
    return w + t * lh / (lh + la)


def remaining_games(sites, today=None):
    """Conference games from today on, from every member's schedule page (deduplicated). A game played
    today is dropped later by simulate() once its box score is in. today: an ISO date (tests fix one;
    None is the real date)."""
    import tracker
    from datetime import date as _d
    today = today or _d.today().isoformat()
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
            opp = ratings.resolve(g["opponent"])
            if opp not in MEMBERS or ratings.is_exhibition(g["opponent"]) or re.search(r"SUNYAC|NCAA", g["opponent"]):
                continue
            if g["start"][:10] < today:
                continue
            home, away = (team, opp) if g["venue"] == "home" else (opp, team)
            key = (g["start"][:10], home, away)
            if key not in seen:
                seen.add(key)
                out.append({"date": g["start"][:10], "home": home, "away": away})
    # members also meet outside the conference (Plattsburgh-Potsdam, Jan 16, 2027: both pages say
    # non-conference): a game the schedule pages label that way isn't part of the race
    try:
        import ncaa
        _, rem = ncaa.season_games(ratings.SEASON)
        nonconf = [(g["date"], frozenset((g["home"], g["away"]))) for g in rem if g.get("conf") is False]
    except Exception:
        nonconf = []
    labelled_out = lambda g: any(p == frozenset((g["home"], g["away"])) and
                                 abs((_d.fromisoformat(d) - _d.fromisoformat(g["date"])).days) <= 1 for d, p in nonconf)
    return [g for g in out if not labelled_out(g)]


def played_games(cache, season=None):
    """SUNYAC regular-season conference games with box scores. Playoff games and non-conference
    meetings between members are left out: the schools' schedule pages label conference games
    (ncaa.season_games reads that), so a box score counts only if it matches a labelled game."""
    games = [g for g in ratings.unique_games(cache) if g["home"] in MEMBERS and g["away"] in MEMBERS]
    try:
        import ncaa
        played, _ = ncaa.season_games(season or ratings.SEASON)
    except Exception:
        return games                               # schedules unreadable: keep every member game
    from datetime import date as _d
    conf = [(g["date"], frozenset((g["home"], g["away"]))) for g in played if g.get("conf")]
    post = [(g["date"], frozenset((g["home"], g["away"]))) for g in played if g.get("post")]
    near = lambda g, lst: any(p == frozenset((g["home"], g["away"])) and
                              abs((_d.fromisoformat(d) - _d.fromisoformat(g["date"])).days) <= 1 for d, p in lst)
    if not conf:                                   # no labels found (early season, pages changed): don't guess
        return [g for g in games if not near(g, post)]
    return [g for g in games if near(g, conf)]


def simulate(played, remaining, R, sims=SIMS, seed=7, today=None):
    """today: an ISO date; games before it in `remaining` are skipped (tests fix one; None is the real date)."""
    m = R["model"]
    gm, sm = tuple(m["goals"]), tuple(m["shots"])
    w, pct = R["blend_goal_weight"], R["shooting_pct"]
    rnd = random.Random(seed)
    base = {t: [0, 0, 0, 0] for t in MEMBERS}     # W L T OL so far (OL counted inside L too)
    h2h0 = {}                                     # (team, opp) -> points earned against opp

    def result(rec, h2h, home, away, hg, ag, ot):
        """Record one game: 2 for a win, 1 for a tie, 1 for an overtime loss."""
        if hg == ag:
            rec[home][2] += 1; rec[away][2] += 1
            h2h[(home, away)] = h2h.get((home, away), 0) + 1
            h2h[(away, home)] = h2h.get((away, home), 0) + 1
            return
        w, l = (home, away) if hg > ag else (away, home)
        rec[w][0] += 1; rec[l][1] += 1
        h2h[(w, l)] = h2h.get((w, l), 0) + 2
        if ot:
            rec[l][3] += 1
            h2h[(l, w)] = h2h.get((l, w), 0) + 1

    for g in played:
        result(base, h2h0, g["home"], g["away"], g["gh"], g["ga"], g.get("ot") and not g.get("so"))
    today = today or __import__("datetime").date.today().isoformat()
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
    spread = ratings.SETTINGS.get("spread", 0)
    sd = {t: (R["teams"].get(t, {}).get("sd") or (0.15, 0.15)) for t in MEMBERS}
    for _ in range(sims):
        # rating uncertainty: this simulated season's true strengths around the ratings
        mult = {t: (math.exp(rnd.gauss(0, sd[t][0] * spread)), math.exp(rnd.gauss(0, sd[t][1] * spread))) for t in MEMBERS} \
            if spread else None
        rec = {t: list(v) for t, v in base.items()}
        h2h = dict(h2h0)
        for g, (lh, la) in zip(todo, rates):
            if mult:
                (ah, dh), (aa, da) = mult[g["home"]], mult[g["away"]]
                lh, la = lh * ah / da, la * aa / dh
            h, a = poisson(lh, rnd), poisson(la, rnd)
            ot = False
            if h == a:   # 5 minutes of 3-on-3, then a shootout that doesn't change points
                tot = (lh + la) * 5 / 60
                if rnd.random() < 1 - math.exp(-tot):
                    ot = True
                    if rnd.random() < lh / (lh + la):
                        h += 1
                    else:
                        a += 1
            result(rec, h2h, g["home"], g["away"], h, a, ot)
        order = rank(rec, h2h, rnd)
        # the playoffs, under the assumed format
        seeds = order[:PLAYOFF_TEAMS]
        for i, t in enumerate(order):
            seed_count[t][i] += 1
        for t in seeds:
            reach[t]["playoffs"] += 1
        def play(hi, lo):              # higher seed hosts; overtime until a goal
            if not mult:
                return hi if rnd.random() < pwin(hi, lo) else lo
            lh, la = pair(hi, lo)
            (ah, dh), (aa, da) = mult[hi], mult[lo]
            lh, la = lh * ah / da, la * aa / dh
            h, a = poisson(lh, rnd), poisson(la, rnd)
            if h == a:
                return hi if rnd.random() < lh / (lh + la) else lo
            return hi if h > a else lo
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
            pts_sum[t] += points(rec[t])
            for j in range(3):
                rec_sum[t][j] += rec[t][j]
    table = []
    for t in MEMBERS:
        f = finish[t]
        table.append({"team": t, "now": base[t][:3], "ol": base[t][3], "points": points(base[t]),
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
            "bracket": bracket,
            "rules": RULES}


# the rules this race uses, as shown on the Standings page, with where each comes from (also read by
# ncaa.conference_rules, which labels each rule sourced / inferred / assumed). tiebreak_note is shown to
# fans right after tiebreak_assumed: plain words, no code names (docs/data-contracts.md section 9)
RULES = {"points": "Win 2 (regulation or overtime), tie 1, overtime loss 1; shootouts don't change points",
         "format": "Top 6 make it; seeds 1 and 2 get byes and host the semifinals; 3 hosts 6 and 4 hosts 5 in the first round; reseeded after each round; the highest remaining seed hosts the final",
         "tiebreak_assumed": "Head-to-head points among the tied teams, then wins, then a coin flip",
         "tiebreak_note": "SUNYAC doesn't publish its tiebreaker anywhere we could find, so this borrows the first two steps of ECAC's published order. It isn't the whole rule: in 2025-26 Oswego and Cortland were level on all three (18 points, a split, 8 wins) and Oswego was seeded 2nd. Schools' game reports say the shootout after a tied overtime can break seeding ties (it settled the 2024-25 1st seed), but shootouts don't explain 2025-26 either (Cortland 1-0, Oswego 1-1), so the full order is still unknown.",
         "sources": [["USCHO SUNYAC standings 2025-26 (points check)", "https://www.uscho.com/standings/sunyac-women/2025-2026"],
                     ["SUNY Canton 2026-27 schedule release (format)", "https://northcountrynow.com/stories/suny-canton-womens-hockey-team-releases-2026-27-schedule,385555"],
                     ["Cortland 2026 tournament preview (reseeding)", "https://www.cortlandreddragons.com/news/2026/2/24/womens-ice-hockey-sunyac-womens-hockey-tournament-preview.aspx"],
                     ["ECAC women's tie-breaking procedure (the assumed tiebreaker's order)", "https://ecachockey.com/sports/2022/5/10/women-tournament-ChampTieBreaking.aspx"],
                     ["Cortland report: a shootout can break seeding ties (Feb 2026)", "https://www.cortlandreddragons.com/news/2026/2/6/womens-ice-hockey-red-dragons-tie-canton-1-1-on-senior-day.aspx"],
                     ["Oswego report: shootout win secured the 2024-25 1st seed", "https://oswegolakers.com/news/2025/2/22/womens-ice-hockey-lakers-capture-the-regular-season-sunyac-title-against-the-red-dragons.aspx"]]}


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
    likely = [max(((t, q) for (slot, t), q in semi_reach.items() if slot == k), key=lambda kv: kv[1])[0] for k in (0, 1)]
    fa, fb = sorted(sorted(final_reach, key=lambda t: -final_reach[t])[:2], key=s.index)
    return {
        "semi_games": [{"home": s[k], "away": likely[k], "home_win": r(pwin(s[k], likely[k])),
                        "away_chance": r(semi_reach[(k, likely[k])])} for k in (0, 1)],
        "final_game": {"home": fa, "away": fb, "home_win": r(pwin(fa, fb)),
                       "chance": {fa: r(final_reach[fa]), fb: r(final_reach[fb])}},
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
