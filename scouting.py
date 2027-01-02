#!/usr/bin/env python3
"""Team stats from every converted box score (data/pbp): Cortland's own numbers and a scouting
card for each opponent. Used by export_site.py.

Per team: record and last 5, goals and shots per game, power play and penalty kill, top
scorers, goalies (save %), and for Cortland also shots by period, faceoffs, and results when
scoring first / leading after two.
"""
import glob
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
import paths  # noqa: E402
PBP = paths.league_cache(HERE, "pbp")    # this process's league (D3 women's: data/pbp; others: data/leagues/<league>/cache/pbp)
# last5 rows carry the opponent's id too outside D3 women's (DESIGN 12.3: every new-league row that names a team carries its id)
OPP_IDS = not paths.legacy()

import feedread  # noqa: E402
import ratings  # noqa: E402


def team_stats(team, feeds, skaters=False):
    games, scorers, goalies = [], {}, {}
    pp = {"opp": 0, "goals": 0}
    pk = {"opp": 0, "against": 0}
    shots_by_period = {}
    fo = [0, 0]
    first_goal = {"for": [0, 0, 0], "against": [0, 0, 0]}   # W L T when scoring first / conceding first
    after2 = {"lead": [0, 0, 0], "trail": [0, 0, 0], "tied": [0, 0, 0]}
    for feed in feeds:
        us = feedread.side_of(feed, team)
        if not us:
            continue
        them = "VisitingTeam" if us == "HomeTeam" else "HomeTeam"
        g = feed["Game"]
        ab_us, ab_them = g[us].get("Id"), g[them].get("Id")
        gf, ga = feedread.to_int(g[us]["Score"]), feedread.to_int(g[them]["Score"])
        res = 0 if gf > ga else 1 if gf < ga else 2
        # shots on goal from the play-by-play (player tables can be missing on some schools' pages)
        sog = {us: 0, them: 0}
        for p in feed["Plays"]:
            if "shootout" in (p.get("Narrative") or "").lower():
                continue
            t = (p.get("Player") or {}).get("Team")
            if t in sog and (p["Type"] == "Goal" or (p["Type"] == "Shot" and "save " in (p.get("Narrative") or ""))):
                sog[t] += 1
        sog_for, sog_against = sog[us], sog[them]
        games.append({"date": feed.get("Meta", {}).get("date") or "", "opp": ratings.resolve(g[them]["Name"], feedread.context_of(feed)),
                      "gf": gf, "ga": ga, "sf": sog_for, "sa": sog_against, "home": us == "HomeTeam"})
        score, first, at2 = [0, 0], None, None
        for p in feed["Plays"]:
            n = p.get("Narrative") or ""
            for m in re.finditer(r"Start of power play for (\w+)", n):
                if m.group(1) == ab_us:
                    pp["opp"] += 1
                elif m.group(1) == ab_them:
                    pk["opp"] += 1
            if p["Type"] == "Goal" and "shootout" not in n.lower() and (p.get("ClockSeconds") or 0) >= 0:
                mine = (p.get("Player") or {}).get("Team") == us
                score[0 if mine else 1] += 1
                if first is None:
                    first = "for" if mine else "against"
                if "POWER-PLAY" in n:
                    if mine:
                        pp["goals"] += 1
                    else:
                        pk["against"] += 1
            if p["Type"] == "Shot" and "save " in n and (p.get("Player") or {}).get("Team") == us:
                shots_by_period[p["Period"]] = shots_by_period.get(p["Period"], 0) + 1
            if p["Type"] == "Goal" and (p.get("Player") or {}).get("Team") == us and "shootout" not in n.lower():
                shots_by_period[p["Period"]] = shots_by_period.get(p["Period"], 0) + 1
            if at2 is None and p["Period"] >= 3:
                at2 = tuple(score)
        if at2 is None:
            at2 = tuple(score)
        if first:
            first_goal[first][res] += 1
        key = "lead" if at2[0] > at2[1] else "trail" if at2[0] < at2[1] else "tied"
        after2[key][res] += 1
        for r in feed["Stats"][us]["PlayerGroups"]["Skaters"]["Values"]:
            s = scorers.setdefault((r["Name"], r["Uni"]), {"name": r["Name"], "num": r["Uni"], "gp": 0, "g": 0, "a": 0, "sog": 0, "_g": []})
            s["gp"] += 1
            s["_g"].append(len(games))          # which games (lets teams.merge_players tell two players apart)
            s["g"] += feedread.to_int(r.get("Goals"))
            s["a"] += feedread.to_int(r.get("Assists"))
            s["sog"] += feedread.to_int(r.get("Shots"))
            fo[0] += feedread.to_int(r.get("FaceoffWon"))
            fo[1] += feedread.to_int(r.get("FaceoffLost"))
        for r in feed["Stats"][us]["PlayerGroups"]["Goalies"]["Values"]:
            sv, gax = feedread.to_int(r.get("Saves")), feedread.to_int(r.get("GoalsAllowed"))
            if sv + gax == 0:
                continue
            k = goalies.setdefault((r["Name"], r["Uni"]), {"name": r["Name"], "num": r["Uni"], "gp": 0, "saves": 0, "ga": 0, "_g": []})
            k["gp"] += 1
            k["_g"].append(len(games))
            k["saves"] += sv
            k["ga"] += gax
    if not games:
        return None
    games.sort(key=lambda x: x["date"])
    n = len(games)
    clean = lambda d: {k: v for k, v in d.items() if k != "_g"}
    top = [clean(x) for x in sorted(scorers.values(), key=lambda s: (-(s["g"] + s["a"]), -s["g"], -s["sog"]))[:5]]
    gl = sorted(goalies.values() if skaters else map(clean, goalies.values()), key=lambda k: -k["gp"])
    for k in gl:
        k["sv"] = round(k["saves"] / (k["saves"] + k["ga"]), 3) if k["saves"] + k["ga"] else None
    wlt = lambda r: f"{r[0]}-{r[1]}-{r[2]}"
    return {
        "gp": n, "record": wlt([sum(1 for x in games if x["gf"] > x["ga"]), sum(1 for x in games if x["gf"] < x["ga"]),
                                sum(1 for x in games if x["gf"] == x["ga"])]),
        "gf": round(sum(x["gf"] for x in games) / n, 2), "ga": round(sum(x["ga"] for x in games) / n, 2),
        "sf": round(sum(x["sf"] for x in games) / n, 1), "sa": round(sum(x["sa"] for x in games) / n, 1),
        "pp": {"goals": pp["goals"], "opp": pp["opp"], "pct": round(pp["goals"] / pp["opp"], 3) if pp["opp"] else None},
        "pk": {"against": pk["against"], "opp": pk["opp"], "pct": round(1 - pk["against"] / pk["opp"], 3) if pk["opp"] else None},
        "last5": [dict({"date": x["date"], "opp": x["opp"], "gf": x["gf"], "ga": x["ga"], "home": x["home"]},
                       **({"opp_id": opp_id(x["opp"])} if OPP_IDS else {})) for x in games[-5:]],
        "top": top, "goalies": gl,
        **({"skaters": sorted(scorers.values(), key=lambda s: (-(s["g"] + s["a"]), -s["g"], -s["sog"], s["name"]))}
           if skaters else {}),
        "shots_by_period": {str(k): round(v / n, 1) for k, v in sorted(shots_by_period.items()) if k <= 4},
        "faceoffs": {"won": fo[0], "lost": fo[1], "pct": round(fo[0] / sum(fo), 3) if sum(fo) else None},
        "scoring_first": {k: wlt(v) for k, v in first_goal.items()},
        "after_two": {k: wlt(v) for k, v in after2.items()},
    }


def opp_id(name):
    """A canonical name's registry id, or None (a team outside the league, or a name nothing placed)."""
    import ids
    return ids.by_canon().get(name) if name else None


def load_feeds(extra_paths=(), season=None):
    """Every converted game, once: both schools can post a box score of the same game, and each
    gets converted, so a game is kept once per (date, teams, score). This season's games only: the
    files stay in data/pbp after the Aug 1 turnover."""
    season = season or ratings.SEASON
    start, end = f"{season[:4]}-08-01", f"{int(season[:4]) + 1}-08-01"
    feeds, seen = [], set()
    for p in sorted(glob.glob(os.path.join(PBP, "*.json"))) + list(extra_paths):
        try:
            with open(p) as f:
                feed = json.load(f)
        except (OSError, ValueError):
            continue
        d = feedread.date_of(feed) if isinstance(feed, dict) else ""
        if d and not start <= d < end:
            continue
        try:
            g = feed["Game"]
            key = ((feed.get("Meta") or {}).get("date") or g.get("Date"),
                   frozenset(ratings.resolve(g[s]["Name"], feedread.context_of(feed)) for s in ("HomeTeam", "VisitingTeam")),
                   frozenset((str(g["HomeTeam"].get("Score")), str(g["VisitingTeam"].get("Score")))))
        except (KeyError, TypeError):
            key = None
        if key and key in seen:
            continue
        seen.add(key)
        feeds.append(feed)
    return feeds


if __name__ == "__main__":
    fs = load_feeds()
    for t in ("Cortland", "Williams", "Utica", "Hamilton"):
        print(t, json.dumps(team_stats(t, fs), indent=None)[:900])
