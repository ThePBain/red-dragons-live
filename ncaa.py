#!/usr/bin/env python3
"""NCAA Division III women's ice hockey tournament projection.

The rules come from the NCAA's 2025-26 pre-championship manual (the latest published) and the
2026 selections release; see RULES below. In short: 13 teams. The 7 automatic-qualifier conferences
send their tournament champions, and the next 6 teams by the NCAA Power Index (NPI) get at-large
bids. The top 3 get byes and host quarterfinals. The 2027 semifinals and final are in Plattsburgh.

Results for all 79 eligible teams come from their Sidearm schedule pages (scores, home/away,
overtime). NPI is computed with the committee's published settings and checked against the
2026 field (`python3 ncaa.py --check 2025-26`). The rest of the season, the conference
tournaments and the NCAA bracket are simulated from the fitted ratings.
  python3 ncaa.py                 # projection for this season
  python3 ncaa.py --check 2025-26 # NPI at selection time last season vs the real field
"""
import json
import math
import os
import random
import re
import sys
from collections import Counter
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import netcache    # noqa: E402
import ratings     # noqa: E402
import standings   # noqa: E402

SIMS = 2000
SITES = os.path.join(HERE, "data", "d3-sites.json")
# checked by hand: links on other schools' pages pointed these at the wrong school
SITE_FIXES = {"Endicott": "https://ecgulls.com", "Worcester St": None}

# 2025-26 regional alignment (pre-championship manual, Appendix B): every eligible team.
CONFERENCES = {
    "CNE": ["Curry", "Endicott", "Jwu", "Nichols", "Suffolk", "New England", "Western New Eng"],
    "UCHC": ["Albertus Magnus", "Chatham", "Elmira", "Hilbert", "Manhattanville", "Nazareth", "St. John Fisher", "Utica"],
    "MAC": ["Alvernia", "Arcadia", "Hood", "King's", "Lebanon Valley", "Neumann", "Stevenson", "Wilkes"],
    "NESCAC": ["Amherst", "Bowdoin", "Colby", "Connecticut Col", "Hamilton", "Middlebury", "Trinity", "Wesleyan", "Williams"],
    "LEC": ["Keene St", "New England College", "Norwich", "Plymouth St", "Umass Boston", "Southern Maine", "Vermont St Castleton"],
    "MASCAC": ["Anna Maria", "Framingham St", "Mass Liberal Arts", "Rivier", "Salem St", "Worcester St"],
    "SUNYAC": standings.MEMBERS,
    "Independent": ["Salve Regina"],
    "MIAC": ["Augsburg", "Bethel", "Saint Benedict", "Concordia Moorhead", "Gustavus Adolphus", "Hamline",
             "Saint Mary's", "St. Catherine", "St. Olaf", "St. Scholastica"],
    "NCHA": ["Adrian", "Aurora", "Concordia Wisconsin", "Dubuque", "Lake Forest", "Lawrence", "Marian",
             "Msoe", "St. Norbert", "Trine"],
    "WIAC": ["Beloit", "Wisconsin-Eau Claire", "Wisconsin-River Falls", "Wisconsin-Stevens Point", "Wisconsin-Superior"],
}
WEST = {"MIAC", "NCHA", "WIAC"}
AQ_CONFERENCES = ["CNE", "MAC", "MIAC", "NESCAC", "SUNYAC", "NCHA", "UCHC"]   # 2025-26 manual and 2026 field
CONF = {t: c for c, ts in CONFERENCES.items() for t in ts}
TEAMS = list(CONF)
AT_LARGE = 6
FINALS_HOST = "Plattsburgh"     # 2027 finals, awarded in the NCAA's 2024 site selection

# The committee's NPI settings ("NPI dials"), 2025-26 manual section 2.4
NPI = {"win_pct": 0.25, "sos": 0.75, "home_win": 0.9, "road_win": 1.1, "home_loss": 1.1, "road_loss": 0.9,
       "qwb": 53.0, "qwb_mult": 0.5, "ot_regular": (67, 33), "min_wins": 9}

def name(raw):
    """A schedule-page opponent name -> one of TEAMS (or canon() of it)."""
    return ratings.canon(re.sub(r"\bRV\b/?|\(RV\)|\*", " ", raw or ""))


# ---------------------------------------------------------------- data

def schedule_page(site, season, max_age=6 * 3600):
    """The team's schedule page for that season, or "" if the site can't give that season
    (some sites quietly serve the current season for any URL, so the title has to match)."""
    slug = re.sub(r"[^a-z0-9]", "", site.lower())
    long = f"{season[:4]}-{int(season[:4]) + 1}"
    for path in ratings.PATHS:
        for s in (season, long):
            url = site + path.format(s=s)
            try:
                page = netcache.cached(f"sched-{slug}-{s}-{ratings.PATHS.index(path)}.html",
                                       lambda u=url: ratings.get(u), max_age=max_age)
            except Exception:
                continue
            if "sidearm-schedule-game " not in page:
                continue
            title = re.search(r"<title>(.*?)</title>", page, re.S)
            title = title.group(1) if title else ""
            if season in title or long in title:
                return page
            if not re.search(r"20\d\d-\d\d", title) and season == ratings.SEASON:
                return page
    return ""


def rows(page):
    starts = [m.start() for m in re.finditer(r'<li[^>]*class="sidearm-schedule-game ', page)]
    return [page[a:b] for a, b in zip(starts, starts[1:] + [len(page)])]


def discover_sites(verbose=True):
    """{team: site root} for every team in TEAMS, found by walking schedule pages' opponent links."""
    sites = json.load(open(SITES)) if os.path.exists(SITES) else {}
    sites.setdefault("Cortland", ratings.CORTLAND_SITE)
    seen, queue = set(), list(sites.values())
    while queue and len([t for t in TEAMS if t in sites]) < len(TEAMS):
        site = queue.pop(0)
        if site in seen:
            continue
        seen.add(site)
        for season in (ratings.SEASON, "2025-26"):
            page = schedule_page(site, season, max_age=30 * 86400)
            for seg in rows(page):
                m = re.search(r'opponent-name[^>]*>\s*(?:<a[^>]*href="(https?://[^"/]+)[^"]*"[^>]*>)?\s*([^<]+)', seg)
                if not (m and m.group(1)):
                    continue
                t, host = name(m.group(2)), m.group(1).replace("http://", "https://")
                if t in CONF and t not in sites and host not in sites.values() and not re.search(r"sidearmstats|ncaa\.com|conference|sports\.com/$", host):
                    sites[t] = host
                    queue.append(host)
                    if verbose:
                        print(f"  found {t}: {host}")
    for t, s in SITE_FIXES.items():
        if s:
            sites[t] = s
        else:
            sites.pop(t, None)
    json.dump(dict(sorted(sites.items())), open(SITES, "w"), indent=1)
    missing = [t for t in TEAMS if t not in sites]
    if missing and verbose:
        print("  no site found for:", ", ".join(missing))
    return sites


def _hosts():
    try:
        return {re.sub(r"^https?://(www\.)?", "", s).strip("/").lower(): t for t, s in json.load(open(SITES)).items()}
    except (OSError, ValueError):
        return {}


HOSTS = _hosts()
MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def team_games(team, site, season):
    """Every game on one team's schedule page: date, opponent, venue, result.
    Parsed row by row (Sidearm has more than one schedule template)."""
    page = schedule_page(site, season)
    first = int(season[:4])
    out = []
    for seg in rows(page):
        tag = seg[:seg.find(">")]
        opp = re.search(r'opponent-name[^>]*>\s*(?:<a[^>]*>)?\s*([^<]+)', seg)
        link = re.search(r'opponent-name[^>]*>\s*<a[^>]*href="https?://(?:www\.)?([^"/]+)', seg)
        day = re.search(r'opponent-date[^>]*>\s*<span>\s*([A-Za-z]{3})\w*\.? (\d{1,2})', seg)
        if not (opp and day) or day.group(1).lower() not in MONTHS:
            continue
        month = MONTHS[day.group(1).lower()]
        when = date(first if month >= 7 else first + 1, month, int(day.group(2))).isoformat()
        raw = ratings.clean(opp.group(1))
        venue = "away" if "away-game" in tag else "home" if "home-game" in tag else "neutral"
        r = re.search(r'sidearm-schedule-game-result[ "][^>]*>(.*?)</div>', seg, re.S)
        spans = [ratings.clean(x) for x in re.findall(r"<span[^>]*>(.*?)</span>", r.group(1), re.S)] if r else []
        res = next((s[0] for s in spans if re.match(r"^[WLT],?$", s)), None)
        score = next((s for s in spans if re.match(r"^\d+-\d+$", s)), None)
        extra = " ".join(spans)
        by_host = HOSTS.get(link.group(1).lower()) if link else None     # the opponent's own site is unambiguous
        rec = {"date": when, "team": team, "opp": by_host or name(raw), "venue": venue,
               "exhibition": bool(re.search(r"exhibition|scrimmage", ratings.clean(seg) + raw, re.I))
               or bool(re.search(r" N sidearm-schedule-game-completed", tag)),
               # Sidearm marks tournament rows "tourney" (October showcases too): postseason = Feb/Mar ones
               "post": " tourney " in tag + " " and month in (2, 3)}
        if res and score:
            gf, ga = map(int, score.split("-"))
            rec.update(result=res, gf=gf, ga=ga, ot=bool(re.search(r"OT", extra)), so=bool(re.search(r"SO", extra)))
        out.append(rec)
    return out


def season_games(season, sites=None, verbose=False):
    """(played, remaining): games between eligible teams, one copy each, from the home team's view.

    Both schools list each game; their pages can disagree by a day, and one may lack the score.
    A copy from the other school with the same teams within a day (and the same score, if both
    have one) is the same game."""
    sites = sites or json.load(open(SITES))
    copies = []
    for team in TEAMS:
        if team not in sites:
            continue
        try:
            games = team_games(team, sites[team], season)
        except Exception as e:
            print(f"  {team}: schedule failed ({e})", file=sys.stderr)
            continue
        if verbose:
            print(f"  {team:24s} {sum('result' in g for g in games):2d} played, {sum('result' not in g for g in games):2d} to go")
        for g in games:
            if g["exhibition"] or g["opp"] not in CONF or g["opp"] == team:
                continue
            home, away = (team, g["opp"]) if g["venue"] != "away" else (g["opp"], team)
            rec = {"date": g["date"], "home": home, "away": away, "neutral": g["venue"] == "neutral",
                   "post": g["post"], "src": team}
            if "result" in g:
                if g["so"] or g["result"] == "T":
                    hg = ag = min(g["gf"], g["ga"])
                    rec.update(gh=hg, ga=ag, ot=True if g["so"] else g["ot"], so=g["so"])
                else:
                    us, them = g["gf"], g["ga"]
                    if (g["result"] == "W") != (us > them):     # some sites list our score second
                        us, them = them, us
                    hg, ag = (us, them) if home == team else (them, us)
                    rec.update(gh=hg, ga=ag, ot=g["ot"], so=False)
            copies.append(rec)
    merged = []
    by_pair = {}
    for rec in sorted(copies, key=lambda r: ("gh" not in r, r["date"])):      # copies with scores first
        pair = frozenset((rec["home"], rec["away"]))
        d = date.fromisoformat(rec["date"])
        twin = next((m for m in by_pair.get(pair, []) if m["src"] != rec["src"] and not m.get("_twinned")
                     and abs((date.fromisoformat(m["date"]) - d).days) <= 1
                     and ("gh" not in rec or "gh" not in m or {m["gh"], m["ga"]} == {rec["gh"], rec["ga"]})), None)
        if twin:
            twin["_twinned"] = True
            continue
        by_pair.setdefault(pair, []).append(rec)
        merged.append(rec)
    for m in merged:
        m.pop("_twinned", None)
        m.pop("src", None)
    played = sorted((g for g in merged if "gh" in g), key=lambda g: g["date"])
    remaining = sorted((g for g in merged if "gh" not in g), key=lambda g: g["date"])
    return played, remaining


# ---------------------------------------------------------------- NPI

def npi(games, iters=40):
    """NCAA Power Index for every team from finished games (dicts with home/away/gh/ga/ot/neutral/post).

    Per game: 25% result (win 100, tie 50, loss 0; a regular-season overtime win 67 / loss 33)
    + 75% the opponent's NPI, plus a quality-win bonus of 0.5 x (opponent NPI - 53) for beating a
    team above 53. Games are weighted 0.9 for a home win / road loss and 1.1 for a road win / home
    loss. Wins that would lower a team's NPI are dropped as long as 9 wins remain."""
    P = NPI
    sides = {}
    for g in games:
        for us, them, f, a, where in ((g["home"], g["away"], g["gh"], g["ga"], "home"),
                                      (g["away"], g["home"], g["ga"], g["gh"], "away")):
            if g.get("neutral"):
                where = "neutral"
            if f > a:
                res = P["ot_regular"][0] / 100 if g.get("ot") and not g.get("post") else 1.0
                wt = {"home": P["home_win"], "away": P["road_win"]}.get(where, 1.0)
                win = True
            elif f < a:
                res = P["ot_regular"][1] / 100 if g.get("ot") and not g.get("post") else 0.0
                wt = {"home": P["home_loss"], "away": P["road_loss"]}.get(where, 1.0)
                win = False
            else:
                res, wt, win = 0.5, 1.0, False
            sides.setdefault(us, []).append((them, res, wt, win))
    val = {t: 50.0 for t in sides}
    for _ in range(iters):
        new = {}
        for t, gs in sides.items():
            items = []
            for them, res, wt, win in gs:
                o = val.get(them, 50.0)
                v = P["win_pct"] * 100 * res + P["sos"] * o
                if res > 0.5 and o > P["qwb"]:
                    v += P["qwb_mult"] * (o - P["qwb"]) * (res if res < 1 else 1)
                items.append((v, wt, win))
            tot = sum(v * w for v, w, _ in items)
            wsum = sum(w for _, w, _ in items)
            # a win never hurts: drop the weakest wins below the average while more than 9 wins remain
            wins = sorted((x for x in items if x[2]), key=lambda x: x[0])
            kept = len(wins)
            for v, w, _ in wins:
                if kept <= P["min_wins"] or wsum <= w or v >= tot / wsum:
                    break
                tot -= v * w
                wsum -= w
                kept -= 1
            new[t] = tot / wsum if wsum else 50.0
        val = new
    return val


# ---------------------------------------------------------------- conference tournaments

# Formats: (teams qualifying, byes, reseed after each round, points per W/T/OTL or None for win %).
# Sources and confidence are in RULES["conferences"].
CONF_FORMAT = {
    "SUNYAC": {"teams": 6, "byes": 2, "reseed": True, "points": (2, 1, 1)},
    "CNE": {"teams": 4, "byes": 0, "reseed": False, "points": (2, 1, 1)},
    "MAC": {"teams": 4, "byes": 0, "reseed": False, "points": (2, 1, 1)},
    "MIAC": {"teams": 4, "byes": 0, "reseed": False, "points": (2, 1, 1)},
    "NESCAC": {"teams": 8, "byes": 0, "reseed": True, "points": (2, 1, 1)},
    "UCHC": {"teams": 8, "byes": 0, "reseed": True, "points": (2, 1, 1)},
    "NCHA": {"teams": 4, "byes": 0, "reseed": False, "points": (2, 1, 1)},
}


def bracket_rounds(seeds, fmt, play):
    """Single elimination, higher seed hosts; returns the champion."""
    n, byes = len(seeds), fmt["byes"]
    alive = list(seeds)
    if byes:
        rest = alive[byes:]
        winners = [play(rest[i], rest[-1 - i]) for i in range(len(rest) // 2)]
        alive = alive[:byes] + sorted(winners, key=seeds.index)
    while len(alive) > 1:
        if not fmt["reseed"] and len(alive) == n == 8 or not fmt["reseed"]:
            # fixed bracket: 1v8, 4v5, 2v7, 3v6 keeps 1 and 2 apart until the final
            pass
        alive = sorted(alive, key=seeds.index)
        alive = [play(alive[i], alive[-1 - i]) for i in range(len(alive) // 2)]
    return alive[0]
