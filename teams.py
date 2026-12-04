#!/usr/bin/env python3
"""A data file for every Division III team, for the app's team pages.

  site/data/teams.json          index: name, conference, record, NPI, NCAA chances, players for search
  site/data/teams/<slug>.json   one team: results, upcoming games with odds, team stats, every
                                skater and goalie, conference table, NCAA outlook, games vs Cortland;
                                games[] (neutral game records, the same in every file listing a game)
                                and roster[] (docs/data-contracts.md sections 2-3)

<slug> is the team's frozen id from the registry (ids.py, registry/d3-womens-hockey/teams.json).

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
import ids       # noqa: E402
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
    """A team's id: the registry's (ids.py), matched exactly on the canonical name, for every team in
    the league; ids are frozen, so a later change to a name never moves a team's file or URL. A name
    outside the registry gets the same rule the ids were first made with (lower case, words joined by -)."""
    return ids.by_canon().get(name) or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def live_folders(cache=None):
    """{team id: its Sidearm live-stats folder} for every registry team whose site has one in the
    committed data/live-folders.json (livehost.py; read only, no network: the Mac refreshes the file)."""
    import livehost
    cache = livehost.load() if cache is None else cache
    out = {}
    for tid in ids.all_ids():
        f = livehost.folder_for(ids.entry(tid).get("site"), cache)
        if f:
            out[tid] = f
    return out


def game_records(played, remaining, R, known=None, folders=None):
    """Every game between two league teams as one neutral record, from the home team's side
    (docs/data-contracts.md section 2), sorted by date and start time. The same game is the same
    record in every team's file.

    known: {(date, frozenset of the two canonical names): {"team", "pre_then", "pre_source", "folder",
    "start_utc"}}, what the build knows beyond the schedule pages (the focus team's own schedule): the
    rates for a finished game (pre_then, from `team`'s side; pre_source "published" if they were published
    before it, else "rebuilt" afterwards), its live-feed folder and exact start.
    folders: {team id: live-stats folder} (default: live_folders()). A game's folder is the focus
    schedule's if it has one, else the home team's (the home team runs live stats); a neutral-site game
    with no known folder gets none, since the rink's school, not the listed home team, runs its stats."""
    known = known or {}
    folders = live_folders() if folders is None else folders
    rated = R.get("teams", {})
    idof = ids.by_canon()
    rows = []
    for g in list(played) + list(remaining or []):
        h, a = idof.get(g["home"]), idof.get(g["away"])
        if not (h and a):
            continue
        k = known.get((g["date"], frozenset((g["home"], g["away"])))) or {}
        done = "gh" in g
        pre, pre_source = None, None
        if done:
            p = k.get("pre_then")
            if p:
                us_home = k.get("team") == g["home"]
                pre = {"home": p["us"] if us_home else p["them"], "away": p["them"] if us_home else p["us"],
                       "homeShots": p["usShots"] if us_home else p["themShots"],
                       "awayShots": p["themShots"] if us_home else p["usShots"]}
                # only rates known to have gone out before the game count as published
                pre_source = "published" if k.get("pre_source") == "published" else "rebuilt"
        elif g["home"] in rated and g["away"] in rated:
            p = ratings.pre_rates(R, g["home"], g["away"], 0.5 if g.get("neutral") else 1.0)
            pre = {"home": p["us"], "away": p["them"], "homeShots": p["usShots"], "awayShots": p["themShots"]}
            pre_source = "published"            # what this build publishes, before the game
        rows.append({"date": g["date"], "start_utc": g.get("start_utc") or k.get("start_utc"), "home": h, "away": a,
                     "neutral": bool(g.get("neutral")), "playoff": bool(g.get("post")),
                     "folder": k.get("folder") or (None if g.get("neutral") else folders.get(h)),
                     "pre": pre, "pre_source": pre_source,
                     "final": {"home": g["gh"], "away": g["ga"]} if done else None,
                     "_done": done, "_row": g.get("home_row"), "_n": len(rows)})
    rows.sort(key=lambda r: (r["date"], r["start_utc"] or "~", not r["_done"]))
    twins = {}
    for r in rows:
        twins.setdefault((r["date"], frozenset((r["home"], r["away"]))), []).append(r)
    for (day, _), games in twins.items():
        # the second game the two teams play that day (a doubleheader) gets "-2", in an order that
        # doesn't move when one game's start time goes missing: both starts if both are known, else
        # the order the home school's page lists them, else the order the sources gave them
        if len(games) > 1:
            if all(r["start_utc"] for r in games) and len({r["start_utc"] for r in games}) == len(games):
                games.sort(key=lambda r: r["start_utc"])
            elif all(r["_row"] is not None for r in games) and len({r["home"] for r in games}) == 1:
                games.sort(key=lambda r: r["_row"])
            else:
                games.sort(key=lambda r: r["_n"])
        for i, r in enumerate(games):
            r["id"] = f'{day}-{r["home"]}-{r["away"]}' + (f"-{i + 1}" if i else "")
    for r in rows:
        for k in ("_done", "_row", "_n"):
            del r[k]
    return rows


def feeds_by_team(feeds):
    """{canonical team: [its feeds]} in one pass over every converted game (feedread.teams: each side's
    canonical name, matched exactly), in the order given."""
    import feedread
    out = {}
    for f in feeds:
        try:
            sides = feedread.teams(f)
        except (KeyError, TypeError):
            continue
        for t in dict.fromkeys(sides.values()):      # once per team, even if both sides read the same
            out.setdefault(t, []).append(f)
    return out


def _bare(name):
    """A box score's name without the leading "." some write before a missing first initial
    (". Trinity Kehoe" -> "Trinity Kehoe")."""
    return re.sub(r"^[\s.]+", "", name or "").strip()


def roster(stats):
    """One row per player in the season's box scores (after merge_players): skaters, then goalies.
    A goalie who also shows up as a skater (a backup dressed as a skater, a box score listing her
    twice) is one row, the goalie's, with the larger games played; (num, name) is unique."""
    if not stats:
        return []
    rows = [{"num": s["num"], "name": _bare(s["name"]), "pos": pos, "gp": s["gp"]}
            for key, pos in (("skaters", "skater"), ("goalies", "goalie")) for s in stats.get(key) or []]
    same = lambda x, y: x["num"] == y["num"] and (x["name"] == y["name"] or name_key(x["name"]) == name_key(y["name"]))
    out = []
    for r in rows:
        if r["pos"] == "skater" and any(same(r, k) for k in rows if k["pos"] == "goalie"):
            continue                                   # the goalie row below stands for her
        if r["pos"] == "goalie":
            r["gp"] = max([r["gp"]] + [x["gp"] for x in rows if x["pos"] == "skater" and same(x, r)])
        twin = next((x for x in out if (x["num"], x["name"]) == (r["num"], r["name"])), None)
        if twin:                                       # the same player twice: count her games once
            twin["gp"] = max(twin["gp"], r["gp"])
            continue
        out.append(r)
    return out


def conf_table(conf, played):
    """[(team, points, "W-L-T")] in standings order from the finished conference games. A conference
    whose points system isn't recorded (ncaa.CONF_RULES: no automatic bid) gets no points (None) and is
    listed by record, most wins then fewest losses: no made-up points system is ever shown as its table."""
    members = ncaa.CONFERENCES[conf]
    m = set(members)
    cg = [g for g in played if g["home"] in m and g["away"] in m and g.get("conf")]
    recs = {t: [0, 0, 0] for t in members}
    for g in cg:
        for us, f, a in ((g["home"], g["gh"], g["ga"]), (g["away"], g["ga"], g["gh"])):
            recs[us][0 if f > a else 1 if f < a else 2] += 1
    if conf in ncaa.CONF_RULES:
        order, pts = ncaa.conference_table(conf, cg)
    else:
        order, pts = sorted(members, key=lambda t: (-recs[t][0], recs[t][1], t)), {}
    whole = lambda p: int(p) if p is not None and p == int(p) else p      # 6.0 -> 6 (a 1.5-point tie stays 1.5)
    return [(t, whole(pts.get(t)), "-".join(map(str, recs[t]))) for t in order]


def conference_page(conf, played, race=None, season=None, updated=None):
    """data/conferences/<conf>.json (docs/data-contracts.md section 6): members, the rules with where
    each comes from, labels saying how sure they are, the table, and for conferences with rules the
    tournament and its bracket by seed; `race` (ncaa.race, from the projection's simulations) for the
    conferences the projection simulates, except the one standings.py simulates on its own (its race
    stays season.json `standings`)."""
    import standings
    season = season or ratings.SEASON
    rules = ncaa.conference_rules(conf)
    own_race = bool(standings.MEMBERS) and ncaa.CONF.get(standings.MEMBERS[0]) == conf
    fmt = ncaa.CONF_RULES.get(conf, {}).get("format")
    return {
        "id": conf.lower(), "code": conf, "season": season, "updated": updated,
        "members": [slug(t) for t in ncaa.CONFERENCES[conf]],
        "automatic_bid": conf in ncaa.AQ_CONFERENCES,
        "labels": ncaa.rule_labels(conf, rules), "rules": rules,
        "table_order": "points" if conf in ncaa.CONF_RULES else "record",
        "table": [{"id": slug(t), "pts": p, "rec": rec} for t, p, rec in
                  (conf_table(conf, played) if conf != "Independent" else [])],
        "tournament": ncaa.conference_tournament_descriptor(conf, season),
        "bracket": ncaa.bracket_template(fmt) if fmt else None,
        "race_source": "standings" if own_race else "simulated" if race and fmt else None,
        "race": {"sims": race["sims"], "teams": [dict({k: v for k, v in r.items() if k != "team"}, id=slug(r["team"]))
                                                 for r in race["teams"]]} if race and fmt and not own_race else None,
    }


MATTERS_OWN = 8      # a team's own games on its what-matters page: 2025-26 never had more than 8 in 21 days


def matters_page(team, m, row=None, sims=None, season=None, updated=None, others=4, soon=5, own_max=MATTERS_OWN):
    """data/matters/<id>.json (docs/data-contracts.md section 5): one team's what-matters
    (ncaa.SimCounts.matters, key "bye"), team names turned into ids, trimmed to a few KB (under
    check_site's 8 KB): the team's own key games (the `own_max` soonest) plus the `others` biggest
    swings elsewhere, and in the next 3 days its own
    games plus other games up to `soon` in all, clear effects first, then by swing. row: the team's NCAA table row (its
    automatic-bid chance)."""
    conf = ncaa.CONF.get(team)
    fmt = ncaa.FORMATS.get(ncaa.CONF_RULES.get(conf, {}).get("format"))

    def ids_(g, r3=False):
        out = dict(g, home=slug(g["home"]), away=slug(g["away"]),
                   **{"if": [dict(r, result=r["result"] if r["result"] == "tie" else slug(r["result"]),
                                  **({k: round(r[k], 3) if r[k] is not None else None for k in ("chance", "field", "bye")} if r3 else {}))
                             for r in g["if"]]})
        return out
    own = sorted((g for g in m["games"] if g["own"]), key=lambda g: g["date"])[:own_max]
    games = sorted(own + [g for g in m["games"] if not g["own"]][:others], key=lambda g: (-g["swing"], g["date"]))
    keep = [g for g in m["soon"] if g["own"]]
    keep += sorted((g for g in m["soon"] if not g["own"]), key=lambda g: (-g["clear"], -g["swing"]))[:max(0, soon - len(keep))]
    keep.sort(key=lambda x: (x["date"], -x["clear"], -x["swing"]))
    return {"team": slug(team), "season": season or ratings.SEASON, "updated": updated, "sims": sims,
            "conference": conf, "byes": fmt["byes"] if fmt else None, "playoff_teams": fmt["teams"] if fmt else None,
            "days": m["days"], "games_left": m["games_left"],
            "base": dict(m["base"], aq=row.get("aq") if row else None),
            "by_finish": m["by_finish"], "by_wins": m["by_wins"],
            "games": [ids_(g) for g in games], "soon": [ids_(g, r3=True) for g in keep]}


def write_league_pages(out_dir, played, ncaa_out=None, updated=None):
    """data/conferences/<conf>.json for every conference and, with the projection's per-team output
    (ncaa.build(per_team=True): "matters" and "races"), data/matters/<id>.json for every team. Files
    left from an earlier build that this one doesn't write are removed. Returns the paths written."""
    from export_site import write_keeping_stamp
    nc = ncaa_out or {}
    races, matters = nc.get("races") or {}, nc.get("matters") or {}
    rows = {r["team"]: r for r in nc.get("table") or []}
    written = []
    for sub, pages in (("conferences", {c.lower(): conference_page(c, played, races.get(c), updated=updated)
                                        for c in ncaa.CONFERENCES}),
                       ("matters", {slug(t): matters_page(t, m, rows.get(t), nc.get("sims"), updated=updated)
                                    for t, m in matters.items() if m})):
        d = os.path.join(out_dir, "data", sub)
        os.makedirs(d, exist_ok=True)
        for name, page in pages.items():
            write_keeping_stamp(os.path.join(d, f"{name}.json"), page)
            written.append(os.path.join(d, f"{name}.json"))
        if pages or sub == "conferences":
            for f in os.listdir(d):
                if f.endswith(".json") and f[:-5] not in pages:
                    os.remove(os.path.join(d, f))
    return written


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


def build(out_dir, played=None, remaining=None, R=None, ncaa_out=None, feeds=None, today=None, known=None):
    import random
    from datetime import date
    today = today or date.today().isoformat()
    R = R or json.load(open(ratings.OUT))
    if played is None:
        played, remaining = ncaa.season_games(ratings.SEASON)
    feeds = feeds if feeds is not None else scouting.load_feeds()
    by_team = feeds_by_team(feeds)
    records = {}
    for r in game_records(played, remaining, R, known):
        records.setdefault(r["home"], []).append(r)
        records.setdefault(r["away"], []).append(r)
    S = ncaa.Season(R, random.Random(1))
    rated = R.get("teams", {})
    npi_now = ncaa.npi(played) if played else {}
    npi_rank = {t: i + 1 for i, t in enumerate(sorted(npi_now, key=lambda t: -npi_now[t]))}
    strength = {t: r["attack"] + r["defence"] for t, r in rated.items() if t in ncaa.CONF}
    str_rank = {t: i + 1 for i, t in enumerate(sorted(strength, key=lambda t: -strength[t]))}
    outlook = {r["team"]: r for r in (ncaa_out or {}).get("table", [])}
    conf_tables = {c: [{"team": t, "slug": slug(t), "pts": p, "rec": rec} for t, p, rec in conf_table(c, played)]
                   for c in ncaa.CONFERENCES if c != "Independent"}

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
        stats = scouting.team_stats(team, by_team.get(team, []), skaters=True)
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
            "games": records.get(slug(team), []),     # neutral game records, the same in every file listing the game
            "roster": roster(stats),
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
