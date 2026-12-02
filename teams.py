#!/usr/bin/env python3
# Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
"""A data file for every Division III team, for the app's team pages.

  site/data/teams.json          index: name, conference, record, NPI, NCAA chances, players for search
  site/data/teams/<slug>.json   one team: results, upcoming games with odds, team stats, every
                                skater and goalie, conference table, NCAA outlook, games vs Cortland

Results and schedules come from the schools' schedule pages (ncaa.season_games: games between
D3 teams), team and player stats from the converted box scores (scouting.team_stats).
  python3 teams.py [out_dir]
"""
import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ncaa       # noqa: E402
import ratings
import focus     # noqa: E402
import scouting   # noqa: E402


# how team names read on screen (the canonical names are short keys for matching)
DISPLAY = {"Jwu": "Johnson & Wales", "Western New Eng": "Western New England", "Connecticut Col": "Connecticut College",
           "Msoe": "MSOE", "Umass Boston": "UMass Boston", "Keene St": "Keene State", "Plymouth St": "Plymouth State",
           "Framingham St": "Framingham State", "Salem St": "Salem State", "Worcester St": "Worcester State",
           "Mass Liberal Arts": "MCLA", "Vermont St Castleton": "Vermont State Castleton", "New England": "New England (UNE)",
           "Wisconsin-River Falls": "UW-River Falls", "Wisconsin-Eau Claire": "UW-Eau Claire",
           "Wisconsin-Stevens Point": "UW-Stevens Point", "Wisconsin-Superior": "UW-Superior",
           "Concordia Moorhead": "Concordia (Minn.)", "Concordia Wisconsin": "Concordia (Wis.)", "Saint Mary's": "Saint Mary's (Minn.)"}


def name_key(name):
    """(first initial, LAST NAME) from any of the spellings box scores use: "C. Johnson",
    ". Christmas Johnson", "Christmas Johnson", "JOHNSON, CHRISTMAS"."""
    n = re.sub(r"\s+", " ", (name or "").upper().strip(" ."))
    if "," in n:
        last, first = (x.strip() for x in n.split(",", 1))
    else:
        parts = n.replace(".", ". ").split()
        first, last = (parts[0] if len(parts) > 1 else ""), " ".join(parts[1:]) if len(parts) > 1 else n
    return (first[:1], last.strip(" ."))


def merge_players(rows):
    """One row per player. Box scores can spell a player two ways ("C. Johnson", ". Christmas Johnson")
    or list the wrong number once: merge rows with the same number, then rows with the same
    initial and last name that never appear in the same game (sisters or twins on one team do, so
    they stay apart). Keeps the spelling and number seen in the most games."""
    def add(cur, s):
        if s["gp"] > cur["_best"] or (s["gp"] == cur["_best"] and cur["name"].startswith(".")):
            cur["name"], cur["num"], cur["_best"] = s["name"], s["num"] or cur["num"], s["gp"]
        for f in ("gp", "g", "a", "sog", "saves", "ga"):
            if f in s:
                cur[f] = cur.get(f, 0) + s[f]
        cur["_g"] = set(cur["_g"]) | set(s.get("_g") or [])

    by = {}
    for s in rows:
        k = s["num"] or s["name"]
        if k in by:
            add(by[k], s)
        else:
            by[k] = dict(s, _best=s["gp"], _g=set(s.get("_g") or []))
    merged = []
    for s in sorted(by.values(), key=lambda x: -x["gp"]):
        twin = next((m for m in merged if name_key(m["name"]) == name_key(s["name"]) and m["_g"] and s["_g"]
                     and not (m["_g"] & s["_g"])), None)
        if twin:
            add(twin, s)
        else:
            merged.append(s)
    out = []
    for s in merged:
        s.pop("_best", None)
        s.pop("_g", None)
        if "saves" in s:
            s["sv"] = round(s["saves"] / (s["saves"] + s["ga"]), 3) if s["saves"] + s["ga"] else None
        out.append(s)
    return out


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def odds(S, home, away, neutral=False):
    """(home win, tie, away win) for a regular-season game: 60 minutes, then 5 minutes of overtime."""
    lh, la = S.rates(home, away, neutral)
    w, t, l = ratings.outcome_probs(lh, la)
    p_goal = 1 - math.exp(-(lh + la) * 5 / 60)
    share = lh / (lh + la)
    return round(w + t * p_goal * share, 3), round(t * (1 - p_goal), 3), round(l + t * p_goal * (1 - share), 3)


def record(games):
    w = sum(1 for g in games if g["gf"] > g["ga"])
    l = sum(1 for g in games if g["gf"] < g["ga"])
    return f"{w}-{l}-{len(games) - w - l}"


def build(out_dir, played=None, remaining=None, R=None, ncaa_out=None, feeds=None, today=None):
    import random
    from datetime import date
    today = today or date.today().isoformat()
    R = R or json.load(open(ratings.OUT))
    if played is None:
        played, remaining = ncaa.season_games(ratings.SEASON)
    feeds = feeds if feeds is not None else scouting.load_feeds()
    S = ncaa.Season(R, random.Random(1))
    rated = R.get("teams", {})
    npi_now = ncaa.npi(played) if played else {}
    npi_rank = {t: i + 1 for i, t in enumerate(sorted(npi_now, key=lambda t: -npi_now[t]))}
    strength = {t: r["attack"] + r["defence"] for t, r in rated.items() if t in ncaa.CONF}
    str_rank = {t: i + 1 for i, t in enumerate(sorted(strength, key=lambda t: -strength[t]))}
    outlook = {r["team"]: r for r in (ncaa_out or {}).get("table", [])}
    conf_tables = {}
    for c, members in ncaa.CONFERENCES.items():
        if c == "Independent":
            continue
        m = set(members)
        cg = [g for g in played if g["home"] in m and g["away"] in m and g.get("conf")]
        # conferences without an automatic bid: no verified points system, so a plain 2-1-1 table
        order, pts = ncaa.conference_table(c, cg, ncaa.CONF_RULES.get(c, {"points": (2, 2, 1, 1), "shootout": False}))
        recs = {t: [0, 0, 0] for t in members}
        for g in cg:
            for us, f, a in ((g["home"], g["gh"], g["ga"]), (g["away"], g["ga"], g["gh"])):
                recs[us][0 if f > a else 1 if f < a else 2] += 1
        conf_tables[c] = [{"team": t, "slug": slug(t), "pts": pts[t], "rec": "-".join(map(str, recs[t]))} for t in order]

    os.makedirs(os.path.join(out_dir, "data", "teams"), exist_ok=True)
    index, people = [], []
    for team in ncaa.TEAMS:
        mine = []
        for g in played:
            if team not in (g["home"], g["away"]):
                continue
            home = g["home"] == team
            mine.append({"date": g["date"], "opp": g["away"] if home else g["home"], "venue": "neutral" if g.get("neutral") else "home" if home else "away",
                         "gf": g["gh"] if home else g["ga"], "ga": g["ga"] if home else g["gh"],
                         "ot": bool(g.get("ot")), "so": bool(g.get("so")), "conf": bool(g.get("conf")), "post": bool(g.get("post"))})
        upcoming = []
        for g in remaining or []:
            if team not in (g["home"], g["away"]) or g["date"] < today:
                continue
            home = g["home"] == team
            hw, t, aw = odds(S, g["home"], g["away"], g.get("neutral"))
            upcoming.append({"date": g["date"], "opp": g["away"] if home else g["home"],
                             "venue": "neutral" if g.get("neutral") else "home" if home else "away",
                             "win": hw if home else aw, "tie": t, "loss": aw if home else hw, "conf": bool(g.get("conf"))})
        stats = scouting.team_stats(team, feeds, skaters=True)
        if stats:
            stats["skaters"] = sorted(merge_players(stats["skaters"]), key=lambda s: (-(s["g"] + s["a"]), -s["g"], -s["sog"], s["name"]))
            stats["goalies"] = sorted(merge_players(stats["goalies"]), key=lambda k: -k["gp"])
        conf = ncaa.CONF[team]
        o = outlook.get(team)
        r = rated.get(team)
        page = {
            "team": team, "name": DISPLAY.get(team, team), "slug": slug(team), "conf": conf, "record": record(mine),
            "conf_record": record([g for g in mine if g["conf"]]),
            "results": sorted(mine, key=lambda g: g["date"]), "upcoming": upcoming,
            "npi": round(npi_now[team], 2) if team in npi_now else None, "npi_rank": npi_rank.get(team), "teams": len(ncaa.TEAMS),
            "rating": {"gf60": r["gf60"], "ga60": r["ga60"], "rank": str_rank.get(team), "gp": r["gp"]} if r else None,
            "ncaa": {k: o[k] for k in ("field", "aq", "at_large", "bye", "semis", "champion", "npi_proj")} if o else None,
            "conference": conf_tables.get(conf, []),
            "stats": stats,
            "vs_cortland": [g for g in mine if g["opp"] == focus.TEAM] if team != focus.TEAM else [],   # vs the focus team
        }
        with open(os.path.join(out_dir, "data", "teams", f"{slug(team)}.json"), "w") as f:
            json.dump(page, f, separators=(",", ":"), sort_keys=True)
        index.append({"team": team, "slug": slug(team), "conf": conf, "record": page["record"], "npi": page["npi"],
                      "npi_rank": page["npi_rank"], "field": o["field"] if o else None})
        for s in (stats or {}).get("skaters", []):
            people.append([s["name"], s["num"], slug(team)])
        for k in (stats or {}).get("goalies", []):
            if not any(p[0] == k["name"] and p[2] == slug(team) for p in people):
                people.append([k["name"], k["num"], slug(team)])
    index.sort(key=lambda x: (x["npi_rank"] or 999, x["team"]))
    out = {"teams": index, "conferences": list(ncaa.CONFERENCES), "display": DISPLAY}
    with open(os.path.join(out_dir, "data", "teams.json"), "w") as f:
        json.dump(out, f, separators=(",", ":"), sort_keys=True)
    # the player list is only needed for search: its own file, loaded the first time someone searches
    with open(os.path.join(out_dir, "data", "players.json"), "w") as f:
        json.dump(people, f, separators=(",", ":"), sort_keys=True)
    return dict(out, players=people)


if __name__ == "__main__":
    out_dir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "site")
    try:      # reuse the NCAA projection from the last site build
        nc = json.load(open(os.path.join(out_dir, "data", "season.json"))).get("ncaa")
    except (OSError, ValueError):
        nc = None
    out = build(out_dir, ncaa_out=nc)
    print(f"{len(out['teams'])} team files, {len(out['players'])} players in the search index")
