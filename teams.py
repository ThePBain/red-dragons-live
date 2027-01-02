#!/usr/bin/env python3
"""A data file for every Division III team, for the app's team pages.

  site/data/teams.json          index: name, conference, record, NPI, NCAA chances, players for search
  site/data/teams/<slug>.json   one team: results, upcoming games with odds, team stats, every
                                skater and goalie, conference table, NCAA outlook, games vs Cortland;
                                games[] (neutral game records, the same in every file listing a game),
                                roster[], every player's per-game lines, box-score coverage,
                                whether its school runs live stats, players' full names where its roster
                                page can be read (rosters.py), conference games missing from the schedule
                                and a season it doesn't play (docs/data-contracts.md sections 2-3)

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
import league     # noqa: E402
import paths      # noqa: E402


# how team names read on screen (the canonical names are short keys for matching; league.json display_names)
_L = league.current()
DISPLAY = _L.display_names

# conferences' full names and where each is from (teams.json conference_names; league.json conference_names)
CONFERENCE_NAMES = {c: tuple(v) for c, v in _L.conference_names.items()}
# the conference whose race standings.py simulates (league.json own_race_conf; None: no such race)
OWN_RACE_CONF = _L.own_race_conf
# whether the league has a build team (league.json build_team): D3 women's does, focus.json's team (read when used),
# whose games each team page lists (vs_cortland); no other league has one
HAS_BUILD_TEAM = bool(_L.build_team)
# ids outside the registry: D3 women's makes one from the name, as its ids were first made; other leagues
# leave them null (not linkable), never a bare slug (DESIGN 12.3)
FALLBACK_IDS = paths.legacy(_L)
# rows that name an opponent (results[], upcoming[]) carry its id too outside D3 women's (DESIGN 12.3: every new-league
# row that names a team carries its id); D3 women's files stay as they are
OPP_IDS = not paths.legacy(_L)


def conference_names():
    """{conference code: its full name} for every conference (CONFERENCE_NAMES, which says where each is from)."""
    return {c: CONFERENCE_NAMES[c][0] for c in ncaa.CONFERENCES}


def short_names():
    """{team id: its abbreviation}: the registry's "short", one per team, no two the same, for every screen
    (teams.json rows' "short"). The registry keeps them unique (ids.draft, test_registry); a duplicate there
    stops the build here rather than show two teams under one code."""
    out = {tid: ids.entry(tid).get("short") for tid in ids.all_ids()}
    out = {tid: s for tid, s in out.items() if s}
    seen = {}
    for tid, s in sorted(out.items()):
        if s in seen:
            raise ValueError(f"short name {s!r} is used by both {seen[s]} and {tid} (registry/{ids.LEAGUE}/teams.json)")
        seen[s] = tid
    return out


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
        if "lines" in s:                       # per-game lines (player_lines) follow the player they belong to
            cur["lines"] = list(cur.get("lines") or []) + s["lines"]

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


def box_lines(team, feeds):
    """Each player's line in each of the team's box scores, as they come: (box scores [(date, opponent id,
    k)], {"skaters": {(name, num): [[k, goals, assists, shots on goal, +/-], ...]}, "goalies": {(name, num):
    [[k, saves, goals against], ...]}}). k counts the team's box scores in the order given, as
    scouting.team_stats does; a goalie with no saves and no goals against didn't play (team_stats skips
    her too)."""
    import feedread
    seen, rows = [], {"skaters": {}, "goalies": {}}
    for f in feeds:
        us = feedread.side_of(f, team)
        if not us:
            continue
        k = len(seen) + 1
        opp = f["Game"][feedread.other(us)]["Name"]
        seen.append((feedread.date_of(f), slug(ratings.resolve(opp, feedread.context_of(f))), k, opp))
        groups = f["Stats"][us]["PlayerGroups"]
        for r in groups["Skaters"]["Values"]:
            rows["skaters"].setdefault((r["Name"], r["Uni"]), []).append(
                [k] + [feedread.to_int(r.get(c)) for c in ("Goals", "Assists", "Shots", "PlusMinus")])
        for r in groups["Goalies"]["Values"]:
            sv, ga = feedread.to_int(r.get("Saves")), feedread.to_int(r.get("GoalsAllowed"))
            if sv + ga:
                rows["goalies"].setdefault((r["Name"], r["Uni"]), []).append([k, sv, ga])
    return seen, rows


def season_players(team, feeds, games=()):
    """(stats, lines) for a team from its box scores (feeds), or (None, None) without one.
    stats: scouting.team_stats with every skater and goalie, merged (merge_players) and sorted.
    lines (docs/data-contracts.md section 3), small enough for a whole season in a few KB:
      "games": each box score's game, in date order: its index in `games` (the team's neutral game records,
               game_records, as its file's games[]), or null when it isn't one of them;
      "skaters" / "goalies": {key: one string, the player's line in each of those box scores in the same
               order, separated by ","; a line is "goals assists shots +/-" (a goalie's "saves goals-against")
               with single spaces, "0" when every number is 0, "" when she didn't play; trailing empty lines
               dropped}; key is the num (without one, the name) of a stats.skaters / stats.goalies row.
    The lines ride along with the rows they came from through the merge, so a player's lines add up to
    her season totals and she has one line for each game played."""
    stats = scouting.team_stats(team, feeds, skaters=True)
    if not stats:
        return None, None
    seen, raw = box_lines(team, feeds)
    order = sorted(seen, key=lambda x: (x[0], x[2]))          # date order (a doubleheader: as given)
    index = {x[2]: i for i, x in enumerate(order)}
    lines = {"games": match_box_scores(order, games)}
    for grp, key in (("skaters", lambda s: (-(s["g"] + s["a"]), -s["g"], -s["sog"], s["name"])), ("goalies", lambda k: -k["gp"])):
        for r in stats[grp]:
            r["lines"] = raw[grp].get((r["name"], r["num"]), [])
        stats[grp] = sorted(merge_players(stats[grp]), key=key)
        lines[grp] = {}
        for r in stats[grp]:
            cells = [""] * len(order)
            for l in r.pop("lines"):
                cells[index[l[0]]] = " ".join(map(str, l[1:])) if any(l[1:]) else "0"
            lines[grp][r["num"] or r["name"]] = ",".join(cells).rstrip(",")
    return stats, lines


def match_box_scores(order, games):
    """For each box score (box_lines' (date, opponent id, k, ...), in order), the index in `games` (game_records)
    of the finished game it is (same day, same opponent), or None when it isn't one of them."""
    out, left = [], [i for i, g in enumerate(games) if g.get("final")]
    for day, opp, *_ in order:
        i = next((i for i in left if games[i]["date"] == day and opp in (games[i]["home"], games[i]["away"])), None)
        if i is not None:
            left.remove(i)
        out.append(i)
    return out


def box_coverage(team, feeds, games, results):
    """data/teams/<id>.json "box_scores" (docs/data-contracts.md section 3): how much of the season the team's
    stats, roster and lines come from, counted the way they are, every box score, league or not.
      have:     every box score of the team's (stats "gp", the length of lines "games")
      games:    the finished games we know it played: its results[] plus the box-scored games not among them
                (against a team outside the league), so have <= games and "have of games" is true
      listed:   how many of its results[] have a box score (lines "games" says which: an index into games[])
      unlisted: the box-scored games that aren't in results[]: [{"date", "id" (a league team's id, else null),
                "name" (the opponent as the box score names it)}]"""
    order = sorted(box_lines(team, feeds)[0], key=lambda x: (x[0], x[2])) if feeds else []
    idx = match_box_scores(order, games)
    known = set(ids.all_ids())
    shown = lambda n: DISPLAY.get(ratings.resolve(n), ratings.resolve(n))
    unlisted = [{"date": d, "id": o if o in known else None, "name": shown(n) if o in known else n}
                for (d, o, _, n), i in zip(order, idx) if i is None]
    return {"have": len(order), "games": len(results) + len(unlisted), "listed": len(order) - len(unlisted),
            "unlisted": unlisted}


def slug(name):
    """A team's id: the registry's (ids.py), matched exactly on the canonical name, for every team in
    the league; ids are frozen, so a later change to a name never moves a team's file or URL. A name
    outside the registry gets the same rule the ids were first made with (lower case, words joined by -) in
    D3 women's; in any other league it has no id (None: not linkable), as has a name nothing matched (None)."""
    if name is None:
        return None
    return ids.by_canon().get(name) or (re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") if FALLBACK_IDS else None)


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


def live_status(cache=None):
    """{team id: True / False / None}: whether we can follow the team's home games live. True: its site has a
    Sidearm live-stats folder (live_folders); False: its site was checked and has none, or turns automated
    reads away (data/live-folders.json status "none"); None: not checked yet, or the last check failed
    ("error"), so nothing is known. A game's live stats come from its home team (livehost.folder_for)."""
    import livehost
    cache = livehost.load() if cache is None else cache
    have = live_folders(cache)
    out = {}
    for tid in ids.all_ids():
        if tid in have:
            out[tid] = True
            continue
        host = livehost.host_of(ids.entry(tid).get("site"))
        e = cache.get(livehost.cache_key(host)) if host else None
        out[tid] = False if e and e.get("status") == "none" else None
    return out


def game_records(played, remaining, R, known=None, folders=None, logged=None):
    """Every game between two league teams as one neutral record, from the home team's side
    (docs/data-contracts.md section 2), sorted by date and start time. The same game is the same
    record in every team's file.

    known: {(date, frozenset of the two canonical names): {"team", "pre_then", "pre_source", "folder",
    "start_utc"}}, what the build knows beyond the schedule pages (the focus team's own schedule): the
    rates for a finished game (pre_then, from `team`'s side; pre_source "published" if they were published
    before it, else "rebuilt" afterwards), its live-feed folder and exact start.
    folders: {team id: live-stats folder} (default: live_folders()). A game's folder is the focus
    schedule's if it has one, else the home team's (the home team runs live stats); a neutral-site game
    with no known folder gets none, since the rink's school, not the listed home team, runs its stats.
    logged: {(date, home, away): rates} the builds published before each game (predlog.logged_rates): a
    finished game the focus schedule doesn't cover keeps them as its "pre" (pre_source "published")."""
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
            else:
                r = (logged or {}).get((g["date"], g["home"], g["away"]))
                flip = (logged or {}).get((g["date"], g["away"], g["home"]))      # logged the other way round
                if r:
                    pre = {key: r[key] for key in ("home", "away", "homeShots", "awayShots")}
                elif flip:
                    pre = {"home": flip["away"], "away": flip["home"], "homeShots": flip["awayShots"], "awayShots": flip["homeShots"]}
                pre_source = "published" if pre else None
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


def add_full_names(stats, rows, players):
    """Every player's full name ("full") from her school's roster page (rosters.full_name; players: the roster
    read for the team, [[num, first, last]]), on the stats rows (skaters, goalies, top) and the roster rows,
    where one matches; the rest keep the box score's initials. Returns how many players got one."""
    import rosters
    if not players:
        return 0
    got = set()
    for r in [x for k in ("skaters", "goalies", "top") for x in (stats or {}).get(k) or []] + list(rows or []):
        full = rosters.full_name(r.get("name"), r.get("num"), players)
        if full:
            r["full"] = full
            got.add((r.get("num"), full))
    return len(got)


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
    """[(team, points, "W-L-T", unknown shootouts)] in standings order from the finished conference games.
    A conference whose points system isn't recorded (ncaa.CONF_RULES) gets no points (None) and is
    listed by record, most wins then fewest losses: no made-up points system is ever shown as its table.
    Unknown shootouts: the team's tied games after which the conference plays a shootout whose winner no
    source gives (data/manual.json can settle one with "so_winner"); their points are split for now, so
    the total is provisional (ncaa.conference_table)."""
    members = ncaa.members(conf)          # this season's: a team with no season (ncaa.NOT_PLAYING) has no row
    m = set(members)
    cg = [g for g in played if g["home"] in m and g["away"] in m and g.get("conf")]
    recs = {t: [0, 0, 0] for t in members}
    for g in cg:
        for us, f, a in ((g["home"], g["gh"], g["ga"]), (g["away"], g["ga"], g["gh"])):
            recs[us][0 if f > a else 1 if f < a else 2] += 1
    unknown = {}
    if conf in ncaa.CONF_RULES:
        order, pts = ncaa.conference_table(conf, cg, unknown=unknown)
    else:
        order, pts = sorted(members, key=lambda t: (-recs[t][0], recs[t][1], t)), {}
    whole = lambda p: int(p) if p is not None and p == int(p) else p      # 6.0 -> 6 (a 1.5-point tie stays 1.5)
    return [(t, whole(pts.get(t)), "-".join(map(str, recs[t])), unknown.get(t, 0)) for t in order]


def table_row(base, so_unknown):
    """A table row with "so_unknown" (its count) only where a shootout winner isn't known, so every other
    row, and every other file, reads as before."""
    return dict(base, so_unknown=so_unknown) if so_unknown else base


def conf_id(conf):
    """A conference's id (DESIGN 3.4): its code in lower case in D3 women's ("sunyac"); "<league code>--<slug>" in every
    other league ("m3--sunyac"), so two leagues' conferences of one name never share an id. Its file keeps the plain
    lower-case name inside the league's own folder (data/<league>/conferences/sunyac.json)."""
    return ids.qualify(ids.slugify(conf)) if ids.QUALIFIED else conf.lower()


def conference_page(conf, played, race=None, season=None, updated=None, gap=None):
    """data/conferences/<conf>.json (docs/data-contracts.md section 6): members, the rules with where
    each comes from, labels saying how sure they are, the table, and for conferences with rules the
    tournament and its bracket by seed; `race` (ncaa.race, from the projection's simulations) for the
    conferences the projection simulates, except the one standings.py simulates on its own (its race
    stays season.json `standings`)."""
    season = season or ratings.SEASON
    rules = ncaa.conference_rules(conf)
    own_race = bool(OWN_RACE_CONF) and conf == OWN_RACE_CONF
    fmt = ncaa.CONF_RULES.get(conf, {}).get("format")
    return {
        "id": conf_id(conf), "code": conf, "season": season, "updated": updated,
        "members": [slug(t) for t in ncaa.members(conf, season)],
        # members with no season this year, and why (ncaa.NOT_PLAYING): [{"id", "text", "source"}]
        "not_playing": [{"id": slug(t), "text": ncaa.not_playing(t, season)["text"], "source": ncaa.not_playing(t, season)["source"]}
                        for t in ncaa.CONFERENCES[conf] if ncaa.not_playing(t, season)],
        "automatic_bid": conf in ncaa.AQ_CONFERENCES,
        "labels": ncaa.rule_labels(conf, rules), "rules": rules,
        "table_order": "points" if conf in ncaa.CONF_RULES else "record",
        "table": [table_row({"id": slug(t), "pts": p, "rec": rec}, n) for t, p, rec, n in
                  (conf_table(conf, played) if conf != "Independent" else [])],
        "tournament": ncaa.conference_tournament_descriptor(conf, season),
        "bracket": ncaa.bracket_template(fmt) if fmt else None,
        # its regular-season games missing from our schedule (ncaa.disclose_gaps), or null: {"missing", "games",
        # "exact", "withheld" (no automatic-bid chances shown), "teams": {id: missing}, "text"}
        "schedule_gap": dict({k: gap[k] for k in ("missing", "games", "exact", "withheld", "text")},
                             teams={slug(t): v["missing"] for t, v in gap["teams"].items()}) if gap else None,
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
    gaps = nc.get("schedule_gaps") or {}
    for sub, pages in (("conferences", {c.lower(): conference_page(c, played, races.get(c), updated=updated, gap=gaps.get(c))
                                        for c in ncaa.CONFERENCES}),
                       ("matters", {slug(t): matters_page(t, m, rows.get(t), nc.get("sims"), updated=updated)
                                    for t, m in matters.items() if m})):
        d = paths.site_data(out_dir, sub, league=_L)      # this league's own folder: the clean-up below stays in it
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


def build(out_dir, played=None, remaining=None, R=None, ncaa_out=None, feeds=None, today=None, known=None, logged=None,
          names=None):
    import random
    from datetime import date
    today = today or date.today().isoformat()
    R = R or json.load(open(ratings.OUT))
    if played is None:
        played, remaining = ncaa.season_games(ratings.SEASON)
    feeds = feeds if feeds is not None else scouting.load_feeds()
    by_team = feeds_by_team(feeds)
    records = {}
    folders = live_folders()
    live = live_status()
    shorts = short_names()
    import rosters
    roster_names = rosters.load() if names is None else names
    if logged is None:                  # the rates published before each game (data/predlog.json)
        import predlog
        logged = predlog.logged_rates()
    for r in game_records(played, remaining, R, known, folders, logged):
        records.setdefault(r["home"], []).append(r)
        records.setdefault(r["away"], []).append(r)
    S = ncaa.Season(R, random.Random(1))
    rated = R.get("teams", {})
    npi_now = ncaa.npi(played) if played else {}
    npi_rank = {t: i + 1 for i, t in enumerate(sorted(npi_now, key=lambda t: -npi_now[t]))}
    strength = {t: r["attack"] + r["defence"] for t, r in rated.items() if t in ncaa.CONF}
    str_rank = {t: i + 1 for i, t in enumerate(sorted(strength, key=lambda t: -strength[t]))}
    outlook = {r["team"]: r for r in (ncaa_out or {}).get("table", [])}
    gap_of = {t: v for g in ((ncaa_out or {}).get("schedule_gaps") or {}).values() for t, v in g["teams"].items()}
    conf_tables = {c: [table_row({"team": t, "slug": slug(t), "pts": p, "rec": rec}, n) for t, p, rec, n in conf_table(c, played)]
                   for c in ncaa.CONFERENCES if c != "Independent"}

    build = focus.TEAM if HAS_BUILD_TEAM else None     # the build team (vs_cortland), None in a league without one
    os.makedirs(paths.site_data(out_dir, "teams", league=_L), exist_ok=True)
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
            if OPP_IDS:
                mine[-1]["opp_id"] = slug(mine[-1]["opp"])
        upcoming = []
        for g in remaining or []:
            if team not in (g["home"], g["away"]) or g["date"] < today:
                continue
            home = g["home"] == team
            hw, t, aw = odds(S, g["home"], g["away"], g.get("neutral"))
            upcoming.append({"date": g["date"], "opp": g["away"] if home else g["home"],
                             "venue": "neutral" if g.get("neutral") else "home" if home else "away",
                             "win": hw if home else aw, "tie": t, "loss": aw if home else hw, "conf": bool(g.get("conf"))})
            if OPP_IDS:
                upcoming[-1]["opp_id"] = slug(upcoming[-1]["opp"])
        stats, lines = season_players(team, by_team.get(team, []), records.get(slug(team), []))
        roster_rows = roster(stats)
        # full names from the school's roster page where it can be read (rosters.py; data/rosters.json)
        add_full_names(stats, roster_rows, rosters.names_for(slug(team), roster_names))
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
            # vs the build team (D3 women's focus team); no such list in a league without one (league.json build_team)
            **({"vs_cortland": [g for g in mine if g["opp"] == build] if team != build else []} if build else {}),
            "games": records.get(slug(team), []),     # neutral game records, the same in every file listing the game
            "roster": roster_rows,
            "lines": lines,           # every player's line in each box score (season_players)
            # every box score its stats, roster and lines come from, out of every finished game we know it played
            # (box_coverage: league and outside games alike, and which box scores aren't among results[])
            "box_scores": box_coverage(team, by_team.get(team, []), records.get(slug(team), []), mine),
            # can its home games be followed live (live_status): true / false / null (not known yet)
            "live_stats": live.get(slug(team)),
            # its conference games missing from our schedule (ncaa.disclose_gaps): {"missing", "text"}, or null
            "schedule_gap": gap_of.get(team),
            # no games this season, and why (ncaa.NOT_PLAYING): {"text", "source"}, or null
            "not_playing": ({k: ncaa.not_playing(team)[k] for k in ("text", "source")} if ncaa.not_playing(team) else None),
        }
        with open(paths.site_data(out_dir, "teams", f"{slug(team)}.json", league=_L), "w") as f:
            json.dump(page, f, separators=(",", ":"), sort_keys=True)
        index.append({"team": team, "slug": slug(team), "conf": conf, "record": page["record"], "npi": page["npi"],
                      "npi_rank": page["npi_rank"], "field": o["field"] if o else None, "live_stats": page["live_stats"],
                      "short": shorts.get(slug(team))})
        # the search list: full names where the roster page gave one, so a search for a first name finds her
        for s in (stats or {}).get("skaters", []):
            people.append([s.get("full") or s["name"], s["num"], slug(team)])
        for k in (stats or {}).get("goalies", []):
            if not any(p[0] in (k["name"], k.get("full")) and p[2] == slug(team) for p in people):
                people.append([k.get("full") or k["name"], k["num"], slug(team)])
    index.sort(key=lambda x: (x["npi_rank"] or 999, x["team"]))
    out = {"teams": index, "conferences": list(ncaa.CONFERENCES), "display": DISPLAY, "conference_names": conference_names()}
    with open(paths.site_data(out_dir, "teams.json", league=_L), "w") as f:
        json.dump(out, f, separators=(",", ":"), sort_keys=True)
    # the player list is only needed for search: its own file, loaded the first time someone searches
    with open(paths.site_data(out_dir, "players.json", league=_L), "w") as f:
        json.dump(people, f, separators=(",", ":"), sort_keys=True)
    return dict(out, players=people)


if __name__ == "__main__":
    out_dir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "site")
    try:      # reuse the NCAA projection from the last site build
        nc = json.load(open(paths.site_data(out_dir, "season.json", league=_L))).get("ncaa")
    except (OSError, ValueError):
        nc = None
    out = build(out_dir, ncaa_out=nc)
    print(f"{len(out['teams'])} team files, {len(out['players'])} players in the search index")
