#!/usr/bin/env python3
"""NCAA Division III women's ice hockey tournament projection.

The rules come from the NCAA's 2025-26 pre-championship manual (the latest published), the 2026
selections release and, for 2026-27, the NCAA's Sept. 16, 2026 coaches call minutes; see FIELDS and
RULES below. In short: 13 teams. In 2026-27 the 9 automatic-qualifier conferences (the Little East and
MASCAC are new) send their tournament champions, and the next 4 teams by the NCAA Power Index (NPI) get
at-large bids (2025-26: 7 and 6). The top 3 get byes and host quarterfinals. The 2027 semifinals and
final are in Plattsburgh.

Results for every team in CONFERENCES come from their Sidearm schedule pages (scores, home/away,
overtime). NPI is computed with the committee's published settings and checked against the
2026 field (`python3 ncaa.py --check 2025-26`). The rest of the season, the conference
tournaments and the NCAA bracket are simulated from the fitted ratings.
  python3 ncaa.py                 # projection for this season
  python3 ncaa.py --check 2025-26 # NPI at selection time last season vs the real field
"""
import copy
import html
import json
import math
import os
import random
import re
import sys
from collections import Counter
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import netcache    # noqa: E402
import ratings
import focus     # noqa: E402
import standings   # noqa: E402

SIMS = 6000
SITES = os.path.join(HERE, "data", "d3-sites.json")
# checked by hand: links on other schools' pages pointed these at the wrong school
# (Worcester State and Saint Joseph: Rivier's 2026-27 schedule links them, Dec 4, 2026; both are PrestoSports
# sites, which are never read: livehost.PRESTO_SCHOOLS)
SITE_FIXES = {"Endicott": "https://ecgulls.com", "Worcester St": "https://wsulancers.com", "Saint Joseph": "https://www.usjbluejays.com"}

# 2025-26 regional alignment (pre-championship manual, Appendix B): every eligible team; plus the programs
# that began varsity play in 2026-27, each in the conference its own or its rivals' schedule pages mark
# (Dec 2026): Roger Williams in the CNE (rwuhawks.com: "the eighth institutional sponsor" of CNE women's
# hockey; UNE's schedule marks their games "CNE *"), Western Connecticut State in the LEC (its schedule
# marks its LEC games), Saint Joseph (Conn.) in the MASCAC (Rivier's schedule marks their games MASCAC) and
# Hiram as an independent (its schedule has no conference games). Teams are appended, never reordered.
CONFERENCES = {
    "CNE": ["Curry", "Endicott", "Jwu", "Nichols", "Suffolk", "New England", "Western New Eng", "Roger Williams"],
    "UCHC": ["Albertus Magnus", "Chatham", "Elmira", "Hilbert", "Manhattanville", "Nazareth", "St. John Fisher", "Utica"],
    "MAC": ["Alvernia", "Arcadia", "Hood", "King's", "Lebanon Valley", "Neumann", "Stevenson", "Wilkes"],
    "NESCAC": ["Amherst", "Bowdoin", "Colby", "Connecticut Col", "Hamilton", "Middlebury", "Trinity", "Wesleyan", "Williams"],
    "LEC": ["Keene St", "New England College", "Norwich", "Plymouth St", "Umass Boston", "Southern Maine", "Vermont St Castleton",
            "Westconn"],
    "MASCAC": ["Anna Maria", "Framingham St", "Mass Liberal Arts", "Rivier", "Salem St", "Worcester St", "Saint Joseph"],
    "SUNYAC": standings.MEMBERS,
    "Independent": ["Salve Regina", "Hiram"],
    "MIAC": ["Augsburg", "Bethel", "Saint Benedict", "Concordia Moorhead", "Gustavus Adolphus", "Hamline",
             "Saint Mary's", "St. Catherine", "St. Olaf", "St. Scholastica"],
    "NCHA": ["Adrian", "Aurora", "Concordia Wisconsin", "Dubuque", "Lake Forest", "Lawrence", "Marian",
             "Msoe", "St. Norbert", "Trine"],
    "WIAC": ["Beloit", "Wisconsin-Eau Claire", "Wisconsin-River Falls", "Wisconsin-Stevens Point", "Wisconsin-Superior"],
}
WEST = {"MIAC", "NCHA", "WIAC"}
CONF = {t: c for c, ts in CONFERENCES.items() for t in ts}
TEAMS = list(CONF)

# The NCAA field by season: whose conference champions get automatic bids (AQ) and how many at-large teams
# (the highest NPI among the rest). 2025-26: the pre-championship manual (2026 championship) and the 2026
# field. 2026-27: the NCAA's D3 women's ice hockey Coaches Connect minutes (Sept. 16, 2026): "13-team
# bracket: 9 AQs, 4 at-large. Two new AQs in 2026-27 for Little East and MASCAC." (the 2026-27 manual
# isn't out). A season not listed uses the latest one before it.
FIELDS = {
    "2025-26": {"aq": ["CNE", "MAC", "MIAC", "NESCAC", "SUNYAC", "NCHA", "UCHC"], "at_large": 6,
                "source": "NCAA 2025-26 D3 women's ice hockey pre-championship manual",
                "note": "the 2025-26 manual and the 2026 field"},
    "2026-27": {"aq": ["CNE", "MAC", "MIAC", "NESCAC", "SUNYAC", "NCHA", "UCHC", "LEC", "MASCAC"], "at_large": 4,
                "source": "NCAA D3 women's ice hockey Coaches Connect minutes",
                "note": "the NCAA's minutes of its Sept. 16, 2026 call with the coaches: 9 automatic bids (the Little East "
                        "and MASCAC are new this season) and 4 at-large (the 2026-27 manual isn't out yet)"},
}


def season_of(day):
    """The season ("2026-27") a date (YYYY-MM-DD) falls in: August to July."""
    y = int(day[:4])
    y = y if int(day[5:7]) >= 8 else y - 1
    return f"{y}-{(y + 1) % 100:02d}"


def field_rules(season):
    """FIELDS for a season (the latest listed season not after it)."""
    known = sorted(k for k in FIELDS if k <= season)
    return FIELDS[known[-1] if known else min(FIELDS)]


AQ_CONFERENCES = field_rules(ratings.SEASON)["aq"]     # this season's
AT_LARGE = field_rules(ratings.SEASON)["at_large"]
NCAA_BYES = 3                   # the top 3 seeds skip the first round and host quarterfinals (2026 bracket; RULES)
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
    import livehost
    if livehost.never_fetch(site):        # a site this project never reads (PrestoSports, the NCAA's stats site)
        return ""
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
    return ratings.schedule_rows(page, r'<li[^>]*class="sidearm-schedule-game ')


def discover_sites(verbose=True):
    """{team: site root} for every team in TEAMS, found by walking schedule pages' opponent links."""
    sites = json.load(open(SITES)) if os.path.exists(SITES) else {}
    sites.setdefault(focus.TEAM, ratings.CORTLAND_SITE)
    seen, queue = set(), list(sites.values())
    while queue and len([t for t in TEAMS if t in sites]) < len(TEAMS):
        site = queue.pop(0)
        if site in seen:
            continue
        seen.add(site)
        for season in (ratings.SEASON, ratings.prev_season(ratings.SEASON)):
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


# A schedule page writes its times in its own school's time zone, without saying which (checked Dec 2026:
# Adrian and Trine list every game with a Central-time school an hour later than their opponents' pages
# do). Everyone else is on Eastern time.
CENTRAL = {"Augsburg", "Bethel", "Saint Benedict", "Concordia Moorhead", "Gustavus Adolphus", "Hamline",   # MIAC (Minn.)
           "Saint Mary's", "St. Catherine", "St. Olaf", "St. Scholastica",
           "Aurora", "Lake Forest",                                                  # NCHA, Illinois
           "Concordia Wisconsin", "Lawrence", "Marian", "Msoe", "St. Norbert",       # NCHA, Wisconsin
           "Dubuque",                                                                # NCHA, Iowa
           "Beloit", "Wisconsin-Eau Claire", "Wisconsin-River Falls", "Wisconsin-Stevens Point", "Wisconsin-Superior"}   # WIAC


def tz_of(team):
    """The time zone a team's own schedule page writes its times in."""
    return "America/Chicago" if team in CENTRAL else "America/New_York"


# the opponent cell: a ranking ("<span>#3</span>") can come before the name or its link
_OPP = r'opponent-name[^>]*>\s*(?:<span[^>]*>[^<]*</span>\s*)*'
# a row's link to the host's live stats: the school's /sidearmstats/whockey/ page, or sidearmstats.com/<folder>/whockey/
_LIVE = re.compile(r'href="\s*([^"]*(?:/sidearmstats/whockey\b|sidearmstats\.com/[^/"]+/whockey\b)[^"]*)"', re.I)


def _events(page):
    """[(local date, startDate text, home name, away name)] from the page's JSON-LD SportsEvents."""
    out = []
    for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        for e in data if isinstance(data, list) else [data]:
            if not (isinstance(e, dict) and e.get("@type") == "SportsEvent"):
                continue
            m = re.match(r"\d{4}-\d\d-\d\dT", str(e.get("startDate") or ""))
            if m:
                out.append((e["startDate"][:10], e["startDate"],
                            (e.get("homeTeam") or {}).get("name") or "", (e.get("awayTeam") or {}).get("name") or ""))
    return out


def start_utc(text, tz):
    """A JSON-LD startDate as UTC ("2026-12-04T21:00:00Z"). One without an offset is local time in
    `tz`. None for midnight (how pages write a time still to be announced) or anything unreadable."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    try:
        t = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        if (t.hour, t.minute) == (0, 0):
            return None
        t = t.replace(tzinfo=ZoneInfo(tz))
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def team_games(team, site, season):
    """Every game on one team's schedule page: date, opponent, venue, result, start time (start_utc,
    from the page's JSON-LD; None when TBA) and the row's link to the host's live stats (live).
    Parsed row by row (Sidearm has more than one schedule template). A row with no opponent, or with
    the team itself as the opponent (event labels), isn't a game and is left out."""
    page = schedule_page(site, season)
    first = int(season[:4])
    out = []
    labelled = bool(re.search(r'sidearm-schedule-game-conference[ "][^>]*>\s*[^<\s]', page))
    events, used = _events(page), set()
    for seg in rows(page):
        tag = seg[:seg.find(">")]
        opp = re.search(_OPP + r'(?:<a[^>]*>)?\s*([^<]+)', seg)
        link = re.search(_OPP + r'<a[^>]*href="https?://(?:www\.)?([^"/]+)', seg)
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
        if not raw or (by_host or name(raw)) == team:
            continue
        # this row's JSON-LD event (that list isn't in page order): same day, the opponent named in it,
        # else the day's only event; each event goes to one row (a doubleheader has two)
        same = [i for i, e in enumerate(events) if e[0] == when and i not in used]
        pick = next((i for i in same if (by_host or name(raw)) in (name(events[i][2]), name(events[i][3]))), None)
        if pick is None and len(same) == 1:
            pick = same[0]
        if pick is not None:
            used.add(pick)
        clock = re.search(r'opponent-date[^>]*>\s*<span>[^<]*</span>\s*<span>([^<]*)</span>', seg)
        tba = bool(clock and re.search(r"\bTB[AD]\b", clock.group(1), re.I))
        live = _LIVE.search(seg)
        live = html.unescape(live.group(1).strip()) if live else None
        if live and not live.startswith("http"):
            live = site.rstrip("/") + "/" + live.lstrip("/")
        rec = {"date": when, "team": team, "opp": by_host or name(raw), "venue": venue,
               "start_utc": start_utc(events[pick][1], tz_of(team)) if pick is not None and not tba else None,
               "live": live,
               # exhibitions, scrimmages and called-off games don't count (a postponed game reappears
               # on its new date as its own row)
               "exhibition": ratings.is_exhibition(ratings.clean(seg) + raw) or bool(re.search(r"postponed|cancell?ed", ratings.clean(seg) + raw, re.I))
               or bool(re.search(r" N sidearm-schedule-game-completed", tag)),
               # Sidearm labels conference games (a "SUNYAC" tag or "*"); conference-tournament games carry
               # no label but a "tourney" class (as do October showcases), so postseason = unlabeled Feb/Mar ones
               # None: this school's page doesn't label conference games at all
               "conf": bool(re.search(r'sidearm-schedule-game-conference[ "][^>]*>\s*[^<\s]', seg)) if labelled else None}
        rec["post"] = " tourney " in tag + " " and month in (2, 3) and not rec["conf"]
        # a 20-minute mini-game breaks a tied playoff series; it isn't a game in the record or the NPI
        rec["mini"] = bool(re.search(r"mini[- ]?game", ratings.clean(seg), re.I))
        box = re.search(r'href="([^"]*/boxscore/\d+)"', seg)
        if box:
            rec["box"] = html.unescape(box.group(1) if box.group(1).startswith("http") else site.rstrip("/") + box.group(1))
        if res and score:
            gf, ga = map(int, score.split("-"))
            so, so_won = shootout(extra, team, rec["opp"])
            rec.update(result=res, gf=gf, ga=ga, ot=bool(re.search(r"OT", extra)), so=so, so_won=so_won)
        out.append(rec)
    return out


# a schedule row's note naming the shootout's winner (or loser): "(OT); JWU wins shootout, 2-1",
# "WES Wins Shootout 2-1", "COL wins SO 2-1", "(UMB won SO 2-1)", "Buffalo State Wins via Shootout",
# "TRIN loses shootout 1-2"; or the winner before the shootout score: "(WNE 2-1 SO)"
_SO_NAMED = re.compile(r"([A-Za-z][A-Za-z .&'’-]*?)\s+(wins?|won|loses|lost)\s+(?:via\s+)?(?:the\s+)?(?:shoot-?out|SO)\b", re.I)
_SO_SCORE = re.compile(r"\(\s*([A-Za-z][A-Za-z .&'-]*?)\s+\d+-\d+\s+SO\s*\)")
_SO_LEAD = re.compile(r"^(?:\d+-\d+|\d*\s*OT|[WLT])\s+", re.I)
# the shootout's score with both names: "(SO - RWU 2, SUF 1)", "SO: RWU 2-1 SUF"
_SO_BOTH = re.compile(r"\bSO\s*[-:]\s*([A-Za-z][A-Za-z .&'-]*?)\s+(\d+)\s*,\s*([A-Za-z][A-Za-z .&'-]*?)\s+(\d+)\b")
_SO_BOTH2 = re.compile(r"\bSO\s*[-:]\s*([A-Za-z][A-Za-z .&'-]*?)\s+(\d+)\s*-\s*(\d+)\s+([A-Za-z][A-Za-z .&'-]*?)\s*(?:\)|$|[;,])")


def _side_of(word, team, opp):
    """Which of the two teams a schedule note's name means (True: this page's team, False: the opponent,
    None: can't tell). Exact names first (ratings.canon, the registry), then, only to choose between
    these two teams, a short form the note uses: "JWU", "WES" (Wesleyan), "TRIN", "CSB" (College of Saint
    Benedict). A short form that fits both, or neither, is None."""
    import ids
    w = word.strip(" .,;:()-")
    if not w:
        return None
    exact = {name(w)}
    tid = ids.id_of(w)
    if tid:
        exact.add(ids.entry(tid)["canon"])
    if team in exact or opp in exact:
        return None if (team in exact and opp in exact) else team in exact
    key = re.sub(r"[^a-z]", "", w.lower())
    if len(key) < 2:
        return None

    def forms(t):
        out, names = set(), [t]
        tid = ids.id_of(t)
        if tid:
            e = ids.entry(tid)
            names += [e["name"]] + list(e.get("aliases") or []) + ([e["short"]] if e.get("short") else [])
        for n in names:
            words = [x for x in re.split(r"[^a-z]+", n.lower()) if x]
            if not words:
                continue
            out.add("".join(words))
            out.add("".join(x[0] for x in words))
            out.add("".join(x[0] for x in words if x not in ("of", "the", "at")))
            if len(key) >= 3:
                out.update(words[0][:k] for k in range(3, len(words[0]) + 1))
        return out
    hits = [t for t in (team, opp) if key in forms(t)]
    return (hits[0] == team) if len(hits) == 1 else None


def shootout(extra, team, opp):
    """(shootout?, did this page's team win it?) from a schedule row's result text: "SO", "SOW"/"SOL",
    "SO-W", "SO Win", "(L 1-2 SO)", the shootout score with both names ("SO - RWU 2, SUF 1"), or a note
    naming the winner ("JWU wins shootout, 2-1"). The winner is
    None when the note doesn't say, or names a team this can't tell apart from the other."""
    so = bool(re.search(r"SO", extra) or re.search(r"shoot-?out", extra, re.I))
    if not so:
        return False, None
    if re.search(r"\bSO\s*-?\s*W(?:in|on)?\b|\bSOW\b", extra):
        return True, True
    if re.search(r"\bSO\s*-?\s*L(?:oss|ost)?\b|\bSOL\b", extra):
        return True, False
    m = re.search(r"\(\s*([WL])\s+\d+-\d+\s+SO\b", extra)
    if m:
        return True, m.group(1) == "W"
    m = _SO_BOTH.search(extra) or _SO_BOTH2.search(extra)
    if m:
        if m.re is _SO_BOTH:
            a, na, b, nb = m.group(1), int(m.group(2)), m.group(3), int(m.group(4))
        else:
            a, na, nb, b = m.group(1), int(m.group(2)), int(m.group(3)), m.group(4)
        if na != nb:
            sa, sb = _side_of(a, team, opp), _side_of(b, team, opp)
            if sa is not None and sb is not None and sa != sb:      # both names placed, one each
                return True, sa if na > nb else sb
        return True, None
    m = _SO_NAMED.search(extra)
    if m:
        who = re.split(r"[;,()/]", m.group(1))[-1].strip()
        prev = None
        while prev != who:
            prev, who = who, _SO_LEAD.sub("", who).strip()
        side = _side_of(who, team, opp)
        if side is None:
            return True, None
        return True, (not side) if m.group(2).lower() in ("loses", "lost") else side
    m = _SO_SCORE.search(extra)
    if m:
        return True, _side_of(m.group(1), team, opp)
    return True, None


def season_games(season, sites=None, verbose=False):
    """(played, remaining): games between eligible teams, one copy each, from the home team's view.

    Both schools list each game; their pages can disagree by a day, and one may lack the score.
    A copy from the other school with the same teams within a day (and the same score, if both
    have one) is the same game."""
    given = sites is not None
    if _REUSE is not None and not given and season in _REUSE:
        return copy.deepcopy(_REUSE[season])
    sites = sites or json.load(open(SITES))
    copies = []
    exhib = set()          # (date, pair) any school's page calls an exhibition: it isn't a result, whoever else lists it
    UNREAD.clear()
    MINIS.clear()
    # our own copy of every schedule we've read (data/schedules/<season>.json): a page that stops
    # reading (site moved, down, a bot check) falls back to its last good copy instead of vanishing
    keep = not given
    saved = _load_schedules(season) if keep else {}
    fresh, from_saved = dict(saved), {}
    for team in TEAMS:
        games = []
        if team in sites:
            try:
                games = team_games(team, sites[team], season)
            except Exception as e:
                print(f"  {team}: schedule failed ({e})", file=sys.stderr)
        if games and keep and saved.get(team, {}).get("games") != games:
            fresh[team] = {"updated": date.today().isoformat(), "games": games}
        if not games:
            UNREAD.append(team)
            if team in saved:
                games = saved[team]["games"]
                from_saved[team] = saved[team]["updated"]
        if verbose:
            print(f"  {team:24s} {sum('result' in g for g in games):2d} played, {sum('result' not in g for g in games):2d} to go")
        for row, g in enumerate(games):
            if g["exhibition"] and g["opp"] in CONF and g["opp"] != team:
                exhib.add((g["date"], frozenset((team, g["opp"]))))
            if g["exhibition"] or g["opp"] not in CONF or g["opp"] == team:
                continue
            if g.get("mini"):
                if "result" in g and g["result"] in ("W", "L"):
                    won_home = (g["result"] == "W") == (g["venue"] != "away")
                    h, a = (team, g["opp"]) if g["venue"] != "away" else (g["opp"], team)
                    key = (g["date"], h, a)
                    if key not in {(m["date"], m["home"], m["away"]) for m in MINIS}:
                        MINIS.append({"date": g["date"], "home": h, "away": a, "gh": 1 if won_home else 0,
                                      "ga": 0 if won_home else 1, "post": True, "mini": True})
                continue
            home, away = (team, g["opp"]) if g["venue"] != "away" else (g["opp"], team)
            rec = {"date": g["date"], "home": home, "away": away, "neutral": g["venue"] == "neutral",
                   "post": g["post"], "conf": g["conf"], "src": team, "_rows": {team: row},
                   "start_utc": g.get("start_utc"), "live": g.get("live")}
            if "result" in g:
                if g["so"] or g["result"] == "T":
                    hg = ag = min(g["gf"], g["ga"])
                    rec.update(gh=hg, ga=ag, ot=True if g["so"] else g["ot"], so=g["so"])
                    won = g.get("so_won") if g.get("so_won") is not None else ({"W": True, "L": False}.get(g["result"]))
                    if g["so"] and won is not None:          # who won the shootout (it matters for standings points)
                        won_home = won == (home == team)
                        rec["so_winner"] = "home" if won_home else "away"
                else:
                    us, them = g["gf"], g["ga"]
                    if (g["result"] == "W") != (us > them):     # some sites list our score second
                        us, them = them, us
                    hg, ag = (us, them) if home == team else (them, us)
                    rec.update(gh=hg, ga=ag, ot=g["ot"], so=False)
            copies.append(rec)
    # NCAA.com's scoreboard fills games that no school page we can read has (several sites block
    # automated reads); the schools' own copies are preferred where both exist
    if season == ratings.SEASON and copies:
        from datetime import date as _d, timedelta
        try:
            first = min(c["date"] for c in copies)
            copies += ncaa_results(first, (_d.today() - timedelta(days=0)).isoformat())
        except Exception as e:
            print(f"  NCAA.com scoreboard unavailable: {e}", file=sys.stderr)
        # ...and the games still ahead between two schools whose own pages gave nothing (no page of ours lists
        # them: before Dec 4, 2026 every remaining MASCAC game not involving Rivier was missing). Only those: a
        # school we can read is the better source for its own games, and a game it dropped stays dropped.
        if len(UNREAD) >= 2 and not given and season == season_of(_d.today().isoformat()):
            try:
                ahead = [c["date"] for c in copies if "gh" not in c]
                last = min(max(ahead, default=_d.today().isoformat()), selection_day(first),
                           (_d.today() + timedelta(days=120)).isoformat())
                copies += dark_games(ncaa_upcoming(_d.today().isoformat(), last), UNREAD)
            except Exception as e:
                print(f"  NCAA.com upcoming games unavailable: {e}", file=sys.stderr)
    merged = []
    by_pair = {}
    # exact-date copies first, then ones a day apart (so a Fri/Sat series pairs up correctly)
    pending = sorted(copies, key=lambda r: ("gh" not in r, r.get("src") == "ncaa", r["date"]))
    for slack in (0, 1):
        left = []
        for rec in pending:
            pair = frozenset((rec["home"], rec["away"]))
            d = date.fromisoformat(rec["date"])
            # a game takes one copy per source (each school's page, NCAA.com); a real doubleheader
            # stays two games because every source lists both
            twin = next((m for m in by_pair.get(pair, []) if rec["src"] not in m["_srcs"]
                         and abs((date.fromisoformat(m["date"]) - d).days) == slack
                         and ("gh" not in rec or "gh" not in m or {m["gh"], m["ga"]} == {rec["gh"], rec["ga"]})), None)
            if twin:
                twin["_srcs"].add(rec["src"])
                twin.setdefault("_rows", {}).update(rec.get("_rows") or {})
                if "gh" not in twin and "gh" in rec:
                    # (before the shootout winner below, which is read against the kept copy's home team)
                    twin.update({k: rec[k] for k in ("gh", "ga", "ot", "so", "home", "away")})
                if rec.get("so_winner") and not twin.get("so_winner"):
                    twin["so_winner"] = rec["so_winner"] if twin["home"] == rec["home"] else {"home": "away", "away": "home"}[rec["so_winner"]]
                # one page says it went to a shootout ("UMass Boston wins shootout 1-0"), the kept copy just
                # "T, 1-1": it was a shootout (the scores already agree), so the known winner counts
                if rec.get("so") and not twin.get("so") and "gh" in twin and twin["gh"] == twin["ga"]:
                    twin["so"] = twin["ot"] = True
                twin["conf"] = True if True in (twin["conf"], rec["conf"]) else (
                    False if False in (twin["conf"], rec["conf"]) else None)
                twin["post"] = bool(twin.get("post") or rec.get("post"))     # any source saying playoff
                # start time and live-stats link: the home school's page sets them, else any page that has them
                for k in ("start_utc", "live"):
                    if rec.get(k) and (not twin.get(k) or rec["src"] == rec["home"]):
                        twin[k] = rec[k]
                continue
            if slack == 0:
                rec["_srcs"] = {rec["src"]}
                by_pair.setdefault(pair, []).append(rec)
                merged.append(rec)
            else:
                # still alone a day later: another source's lone copy a day away can pair with it
                # (one school lists Friday, the other Saturday); a real weekend series has both
                # schools listing both days, so its games were already paired above
                rec["_srcs"] = {rec["src"]}
                by_pair.setdefault(pair, []).append(rec)
                left.append(rec)
        if slack == 0:
            # copies still unmatched after the exact pass get a second chance a day apart
            unmatched = [m for m in merged if len(m["_srcs"]) < 2]
            merged = [m for m in merged if len(m["_srcs"]) >= 2]
            by_pair = {}
            for m in merged:
                by_pair.setdefault(frozenset((m["home"], m["away"])), []).append(m)
            pending = unmatched
        else:
            merged += left
    merged = _settle_disagreements(merged)
    if season == ratings.SEASON:
        EXHIBITIONS[:] = sorted((m["date"], m["home"], m["away"]) for m in merged if (m["date"], frozenset((m["home"], m["away"]))) in exhib)
    merged = [m for m in merged if (m["date"], frozenset((m["home"], m["away"]))) not in exhib]
    for m in merged:
        m.pop("_twinned", None)
        m.pop("_srcs", None)
        m.pop("src", None)
        # where the home school's page lists the game (its row number, page order), None if it doesn't:
        # orders a doubleheader whose start times aren't both known (teams.game_records ids)
        m["home_row"] = (m.pop("_rows", None) or {}).get(m["home"])
    merged = apply_manual(merged, season)                 # your corrections win over every source
    # games no school page labels (NCAA.com's): after a conference's last labelled regular-season
    # game, a meeting of two members is its tournament; after selection Sunday, everything is NCAA
    last_reg = {}
    for m in merged:
        if m.get("conf") is True:
            c = CONF[m["home"]]
            last_reg[c] = max(last_reg.get(c, ""), m["date"])
    sel = selection_day(min((m["date"] for m in merged), default=date.today().isoformat()))
    for m in merged:
        if m["conf"] is None and not m["post"]:
            same = CONF[m["home"]] == CONF[m["away"]]
            if (same and m["date"] > last_reg.get(CONF[m["home"]], "9999")) or m["date"] > sel:
                m["post"], m["conf"] = True, False
    for m in merged:
        if m["conf"] is None:          # neither page labels it: members meeting in the regular season
            m["conf"] = CONF[m["home"]] == CONF[m["away"]] and not m["post"]
        if m["conf"]:
            m["post"] = False
    played = sorted((g for g in merged if "gh" in g), key=lambda g: g["date"])
    remaining = sorted((g for g in merged if "gh" not in g), key=lambda g: g["date"])
    if keep and fresh != saved:
        _save_schedules(season, fresh)
    if season == ratings.SEASON and not given:
        GAPS.clear()
        GAPS.update(schedule_gaps(played, remaining, UNREAD, season))
    if season == ratings.SEASON:
        LAST_RUN.update(played=played, remaining=remaining)
        SAVED_SCHEDULES.clear()
        SAVED_SCHEDULES.update(from_saved)
    if _REUSE is not None and not given:
        _REUSE[season] = copy.deepcopy((played, remaining))
    return played, remaining


_REUSE = None           # {season: (played, remaining)} while a site build is running (reuse_crawls)
MANUAL = {"used": [], "problems": []}   # data/manual.json entries applied / not understood in the last run (health check)
MANUAL_PATH = None      # tests point this elsewhere; None = data/manual.json


def manual_entries(season):
    """Your own corrections, data/manual.json: {"games": [{"date", "home", "away", "gh", "ga", ...}]}.
    An entry with a score sets that game's score (adding the game if no source has it); without a
    score it's a scheduled game; "remove": true takes a game out. Same game = the two teams' game on
    that date, else their nearest within a day (one game only: a weekend series keeps the other). A
    corrected score is the whole result: "ot"/"so" are false unless the entry says so. "sh"/"sa" (home and
    away shots on goal) fill in shots for a game no readable box score has. Names are
    matched like schedule pages' ("MCLA" works). Only this season's entries apply; an entry that
    can't be understood is skipped and listed in the health check, never stops a run."""
    path = MANUAL_PATH or os.path.join(HERE, "data", "manual.json")
    MANUAL["problems"] = []
    try:
        with open(path) as f:
            doc = json.load(f)
    except OSError:
        return []
    except ValueError as e:
        MANUAL["problems"] = [f"data/manual.json isn't valid JSON ({e})"]
        return []
    raw = doc.get("games") if isinstance(doc, dict) else None
    if not isinstance(raw, list):
        MANUAL["problems"] = ['data/manual.json should look like {"games": [ ... ]}']
        return []
    first = int(season[:4])
    out, problems = [], []
    score = lambda v: isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 50
    shots = lambda v: isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 150
    for e in raw:
        if not isinstance(e, dict):
            problems.append(f"not a game entry: {json.dumps(e)[:60]}")
            continue
        home, away = name(str(e.get("home", ""))), name(str(e.get("away", "")))
        bad = [x for x, n in ((e.get("home"), home), (e.get("away"), away)) if n not in CONF]
        try:
            ok_date = bool(re.match(r"^\d{4}-\d\d-\d\d$", str(e.get("date", "")))) and bool(date.fromisoformat(e["date"]))
        except ValueError:
            ok_date = False
        why = (f"unknown team {', '.join(map(str, bad))}" if bad else
               "needs a real date (YYYY-MM-DD)" if not ok_date else
               "needs both scores or neither" if ("gh" in e) != ("ga" in e) else
               "scores must be whole numbers, like 3" if "gh" in e and not (score(e["gh"]) and score(e["ga"])) else
               "needs both shot totals (sh home, sa away) or neither" if ("sh" in e) != ("sa" in e) else
               "shots must be whole numbers, like 31" if "sh" in e and not (shots(e["sh"]) and shots(e["sa"])) else
               "shots need a score too (gh and ga), or a game a source already has" if "sh" in e and e.get("remove") else
               "ot, so, remove, neutral and post must be true or false"
               if any(k in e and not isinstance(e[k], bool) for k in ("ot", "so", "remove", "neutral", "post")) else None)
        if why:
            problems.append(f"{e.get('date')} {e.get('away')} at {e.get('home')}: {why}")
            continue
        if f"{first}-08-01" <= e["date"] < f"{first + 1}-08-01":
            out.append(dict(e, home=home, away=away))
    MANUAL["problems"] = problems
    return out


def apply_manual(games, season, extra=None):
    """games (dicts with date/home/away, maybe gh/ga) with data/manual.json applied. `extra`: fields
    a game added by hand also gets (ratings' games need shots: None)."""
    entries = manual_entries(season)
    if not entries:
        MANUAL["used"] = []
        return games
    games, used = list(games), []
    for e in entries:
        d = date.fromisoformat(e["date"])
        near = {(d + timedelta(k)).isoformat() for k in (-1, 0, 1)}
        pair = frozenset((e["home"], e["away"]))
        hits = [i for i, g in enumerate(games) if g["date"] in near and frozenset((g["home"], g["away"])) == pair]
        # the same game = the one on that date, else the nearest (never both games of a weekend series)
        hits = sorted(hits, key=lambda i: (abs((date.fromisoformat(games[i]["date"]) - d).days), games[i]["home"] != e["home"]))[:1]
        if e.get("remove"):
            if not hits:
                MANUAL["problems"].append(f"{e['date']} {e['away']} at {e['home']}: remove, but no source has that game")
                continue
            games = [g for i, g in enumerate(games) if i not in hits]
        elif hits:
            if "gh" not in e and "sh" not in e:
                continue                                     # a scheduled game the sources already have
            i = hits[0]
            if "gh" not in e:                                # shots only: the sources' score stands
                g = dict(games[i])
                flip = g["home"] != e["home"]
                g["sh"], g["sa"] = (e["sa"], e["sh"]) if flip else (e["sh"], e["sa"])
                games[i] = g
                used.append(f"{e['date']} {e['away']} at {e['home']} (shots {e['sa']}-{e['sh']})")
                continue
            g = dict(games[i], date=e["date"], home=e["home"], away=e["away"])
            if games[i]["home"] != e["home"] and "sh" in g:         # the source had home and away the other way round
                g["sh"], g["sa"] = g.get("sa"), g.get("sh")
            # a corrected score is the whole result: overtime and shootout as the entry says (default no)
            g.pop("so_winner", None)
            g.update(ot=e.get("ot", False), so=e.get("so", False))
            for k in ("gh", "ga", "sh", "sa", "so_winner", "neutral", "post", "conf"):
                if k in e:
                    g[k] = e[k]
            games[i] = g
        else:
            g = {"date": e["date"], "home": e["home"], "away": e["away"], "neutral": e.get("neutral", False),
                 "post": e.get("post", False), "conf": e.get("conf")}
            if "gh" in e:
                g.update(gh=e["gh"], ga=e["ga"], ot=e.get("ot", False), so=e.get("so", False))
                if e.get("so_winner"):
                    g["so_winner"] = e["so_winner"]
            g.update(extra or {})
            if "sh" in e:
                g.update(sh=e["sh"], sa=e["sa"])
            games.append(g)
        used.append(f"{e['date']} {e['away']} at {e['home']}" + (" (removed)" if e.get("remove") else
                    f" {e['ga']}-{e['gh']}" if "gh" in e else " (scheduled)"))
    MANUAL["used"] = used
    return games


SAVED_SCHEDULES = {}    # team -> date of its saved schedule copy, for pages that didn't read this run (health check)


def _schedule_store(season):
    return os.path.join(HERE, "data", "schedules", f"{season}.json")


def _load_schedules(season):
    """{team: {"updated": date the saved games last changed, "games": team_games() rows}}"""
    path = _schedule_store(season)
    try:
        return json.load(open(path)).get("teams", {})
    except OSError:
        return {}
    except (ValueError, AttributeError) as e:
        print(f"  {path} won't read ({e}): not using or replacing it this run", file=sys.stderr)
        _SCHEDULES_UNREADABLE.add(season)
        return {}


_SCHEDULES_UNREADABLE = set()


def _save_schedules(season, teams):
    """One line per team, so a day's changes show up as a few changed lines in git."""
    if season in _SCHEDULES_UNREADABLE:
        return
    path = _schedule_store(season)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    body = ",\n".join(f"{json.dumps(t)}: {json.dumps(teams[t], separators=(',', ':'))}" for t in sorted(teams))
    with open(path + ".tmp", "w") as f:
        f.write('{"v": 1, "teams": {\n' + body + "\n}}\n")
    os.replace(path + ".tmp", path)


def reuse_crawls(on=True):
    """While on, season_games(season) hands back copies of its first answer instead of reading every
    school's schedule page again: a site build asks 4-5 times (scoreboard, standings, NCAA projection,
    prediction log, team pages), and on full runs each ask refetched all ~80 sites."""
    global _REUSE
    _REUSE = {} if on else None


LAST_RUN = {}           # this season's (played, remaining) from the last season_games run, for the health check
GAPS = {}               # schedule_gaps of the last season_games run for this season (conference pages, NCAA note)
# A conference whose missing regular-season games (schedule_gaps) are more than this share of its schedule gets
# no automatic-bid chances: its table, and so its tournament seeds, would rest on too few of its games (the
# teams missing games would look worse than they are). Below it the chances are shown, with the gap said
# beside them. Dec 4, 2026: the MASCAC is missing 23 of 45 (withheld), the CNE 6 of 56 (shown, with the note).
GAP_WITHHOLD = 0.2


def schedule_gaps(played, remaining, unread, season=None):
    """{conference: gap} for each conference missing regular-season conference games from our schedule: games
    between two of its schools whose own pages we can't read (`unread`, UNREAD), which no page of ours lists
    and NCAA.com hasn't listed yet. How many each pair of members should play comes from the pairs where at
    least one school's page was read (every such pair lists all of its games): the fewest any of them plays,
    exact when they all play the same number. A gap:
      {"missing": games missing, "games": the conference's regular-season games in all (expected),
       "exact": bool (False: "at least"), "teams": {team: its missing games}, "of": {team: its conference games
       in all}, "dark": [members whose pages we can't read], "withheld": bool (automatic-bid chances withheld:
       missing > GAP_WITHHOLD of games)}"""
    from itertools import combinations
    unread = set(unread or ())
    out = {}
    for conf in CONFERENCES:
        if conf == "Independent":
            continue
        m = members(conf, season)
        n = Counter(frozenset((g["home"], g["away"])) for g in list(played) + list(remaining or [])
                    if g["home"] in m and g["away"] in m and g.get("conf") and not g.get("post"))
        pairs = [frozenset(p) for p in combinations(m, 2)]
        known = [n[p] for p in pairs if not p <= unread]
        dark = [p for p in pairs if p <= unread]
        if not dark or not known or not min(known):
            continue
        k = min(known)
        miss = {p: max(0, k - n[p]) for p in dark}
        total = sum(miss.values())
        if not total:
            continue
        teams_ = {t: sum(v for p, v in miss.items() if t in p) for t in m}
        of = {t: sum(max(n[p], k) for p in pairs if t in p) for t in m}
        games = sum(max(n[p], k) for p in pairs)
        out[conf] = {"missing": total, "games": games, "exact": len(set(known)) == 1,
                     "teams": {t: v for t, v in teams_.items() if v}, "of": {t: of[t] for t in teams_ if teams_[t]},
                     "dark": [t for t in m if t in unread], "withheld": total > GAP_WITHHOLD * games}
    return out


def gap_sentence(conf, gap, team=None):
    """A schedule gap in plain words: for the conference page, or (team: its canonical name) for that team's page."""
    import teams
    show = lambda t: teams.DISPLAY.get(t, t)
    some = "" if gap["exact"] else "At least "
    if team is not None:
        return (f"{some}{gap['teams'][team]} of {show(team)}'s {gap['of'][team]} conference games aren't in our schedule "
                f"because the school's site can't be read automatically, and neither can the opponents' in those games.")
    text = (f"{some}{gap['missing']} of the {gap['games']} {conf} regular-season games aren't in our schedule: they're "
            f"between schools whose sites can't be read automatically ({', '.join(show(t) for t in gap['dark'])}), and "
            f"NCAA.com doesn't list them yet. They're added once NCAA.com does.")
    if gap["withheld"]:
        text += f" With that many missing, automatic-bid chances aren't shown for the {conf}."
    else:
        text += " Automatic-bid chances leave those games out, so they're rougher for those teams."
    return text


def gaps_approximation(gaps):
    """The NCAA page's approximation line on schedule gaps, from schedule_gaps (never hand-written)."""
    base = "Schedules come from each school's website and NCAA.com's scoreboards. Some schools' sites can't be read automatically, so their games come from opponents' pages and NCAA.com"
    if not gaps:
        return base + "; no conference is missing games because of it."
    parts = [f"{'at least ' if not g['exact'] else ''}{g['missing']} of the {c}'s {g['games']}" + (" conference games" if not i else "")
             + (" (its automatic-bid chances aren't shown)" if g["withheld"] else "") for i, (c, g) in enumerate(gaps.items())]
    listed = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    return base + ". Games between two such schools are missing until NCAA.com lists them: " + listed + "."
# Programs in CONFERENCES that play no games in a season, with why (a source for the reason): their team page says
# so, and they take no place in that season's conference table, tournament or race.
NOT_PLAYING = {
    "Anna Maria": {"from": "2026-27",
                   "text": "Anna Maria College closed at the end of its spring 2026 semester, so its women's hockey team "
                           "has no 2026-27 season. Its last games were in the 2026 MASCAC tournament.",
                   "source": "https://thehockeynews.com/womens/college/ncaas-anna-maria-college-to-close-leaving-womens-hockey-players-without-a-school-or-team"},
}
KNOWN_NO_GAMES = set(NOT_PLAYING)   # the health check expects no games from these


def not_playing(team, season=None):
    """NOT_PLAYING's entry for a team that has no games in `season` (default: this one), else None."""
    e = NOT_PLAYING.get(team)
    return e if e and (season or ratings.SEASON) >= e["from"] else None


def members(conf, season=None):
    """A conference's teams that play in `season` (default: this one), in CONFERENCES order."""
    return [t for t in CONFERENCES[conf] if not not_playing(t, season)]
MINIS = []              # tiebreaker mini-games of the last season_games run (decide a series, nothing else)
UNREAD = []             # teams whose own schedule page gave nothing in the last season_games run
DISAGREEMENTS = []      # (date, home, away, [(source, "h-a"), ...]) found by the last season_games run
EXHIBITIONS = []        # (date, home, away) left out because one school's page calls the game an exhibition


def _settle_disagreements(merged):
    """Two sources that list the same game with different scores don't pair up above, so the game
    would count twice. Find those: a one-source copy and another copy of the same matchup within a
    day, from different sources (the other may already have several sources: the home school and
    NCAA.com agreeing while the away school differs). Keep the copy with the home school's score
    (its scorer is the official one), else NCAA.com's, else the one more sources agree on, and note
    the disagreement for the health check. No source lists one game twice, so copies that share a
    source are different games (a weekend series)."""
    DISAGREEMENTS.clear()
    played = [m for m in merged if "gh" in m]
    drop = set()
    rank = lambda m: (0 if m["home"] in m["_srcs"] else 1 if "ncaa" in m["_srcs"] else 2, -len(m["_srcs"]))
    for a in [m for m in played if len(m["_srcs"]) == 1]:
        if id(a) in drop:
            continue
        for b in played:
            if b is a or id(b) in drop or frozenset((a["home"], a["away"])) != frozenset((b["home"], b["away"])) \
                    or a["_srcs"] & b["_srcs"] \
                    or abs((date.fromisoformat(a["date"]) - date.fromisoformat(b["date"])).days) > 1:
                continue
            keep, lose = (a, b) if rank(a) <= rank(b) else (b, a)
            score = lambda m: f"{m['gh']}-{m['ga']}" if m["home"] == keep["home"] else f"{m['ga']}-{m['gh']}"
            if score(keep) != score(lose):            # same score a day apart: just a date mix-up
                DISAGREEMENTS.append((keep["date"], keep["home"], keep["away"],
                                      [("+".join(sorted(m["_srcs"])), score(m)) for m in (keep, lose)]))
            drop.add(id(lose))
            break
    return [m for m in merged if id(m) not in drop]


# ---------------------------------------------------------------- NCAA.com scoreboard (fills gaps)

def _contests(page):
    """The game records embedded in an NCAA.com scoreboard page (JSON objects inside the HTML)."""
    out, i, start = [], 0, '{"__typename":"Contest"'
    while True:
        i = page.find(start, i)
        if i < 0:
            return out
        depth, j, ins, esc = 0, i, False, False
        while j < len(page):
            c = page[j]
            if ins:
                esc = (not esc and c == "\\")
                if c == '"' and not esc:
                    ins = False
                if c != "\\":
                    esc = False
            elif c == '"':
                ins = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        try:
            out.append(json.loads(page[i:j + 1]))
        except ValueError:
            pass
        i = j + 1


def _day_records(page):
    """Every finished game on one NCAA.com scoreboard page, with the names as NCAA.com writes them."""
    out = []
    for c in _contests(page):
        if c.get("gameState") != "F" or len(c.get("teams") or []) != 2:
            continue
        h = next((t for t in c["teams"] if t.get("isHome")), c["teams"][0])
        a = next(t for t in c["teams"] if t is not h)
        out.append({"h": h["nameShort"], "a": a["nameShort"], "hs": int(h.get("score") or 0),
                    "as": int(a.get("score") or 0), "fm": (c.get("finalMessage") or "").upper()})
    return out


def _games_from(day, saved, unknown=None):
    """A saved NCAA.com day as our games (eligible D3 teams only). Names are matched to our teams
    here, when read, so a fix to the name rules also fixes days saved before it. (Days saved before
    Dec 2, 2026 are plain lists of games with the names already matched; they get re-read.)"""
    if isinstance(saved, list):
        return [dict(g) for g in saved]
    games = []
    for r in saved["games"]:
        th, ta = ratings.canon(r["h"]), ratings.canon(r["a"])
        if th not in CONF or ta not in CONF:
            if unknown is not None:
                unknown.update(x for x, t in ((r["h"], th), (r["a"], ta)) if t not in CONF)
            continue
        so = "SO" in r["fm"]
        gh, ga = r["hs"], r["as"]
        so_winner = ("home" if gh > ga else "away") if so and gh != ga else None
        if so:      # a shootout "goal" isn't a goal: the game stands as a tie
            gh = ga = min(gh, ga)
        games.append({"date": day, "home": th, "away": ta, "gh": gh, "ga": ga, "ot": "OT" in r["fm"] or so, "so": so,
                      "neutral": False, "post": False, "conf": None, "src": "ncaa",
                      **({"so_winner": so_winner} if so_winner else {})})
    return games


def saved_games():
    """Every game in the saved NCAA.com days (data/ncaa-days.json), names matched now."""
    try:
        store = json.load(open(os.path.join(HERE, "data", "ncaa-days.json")))
    except (OSError, ValueError):
        return []
    return [g for key, saved in sorted(store.items()) for g in _games_from(key, saved)]


def ncaa_results(first, last, verbose=False):
    """Finished D3 women's games from NCAA.com's daily scoreboards, first..last (YYYY-MM-DD).
    Finished days are saved for good (with NCAA.com's own names); the last few days are re-read."""
    from datetime import date as _d, timedelta
    out, day, end = [], _d.fromisoformat(first), _d.fromisoformat(last)
    unknown = set()
    # finished days are kept in the repo (the cloud job starts without the Mac's cache)
    store_path = os.path.join(HERE, "data", "ncaa-days.json")
    try:
        store = json.load(open(store_path))
    except (OSError, ValueError):
        store = {}
    while day <= end:
        key = day.isoformat()
        saved = store.get(key)
        if isinstance(saved, dict) and (_d.today() - day).days >= 4:
            out += _games_from(key, saved, unknown)
            day += timedelta(days=1)
            continue
        url = f"https://www.ncaa.com/scoreboard/icehockey-women/d3/{day:%Y/%m/%d}/all-conf"
        recent = (_d.today() - day).days < 4
        try:
            page = netcache.cached(f"ncaa-sb-{day.isoformat()}.html", lambda u=url: ratings.get(u),
                                   max_age=3 * 3600 if recent else 10 ** 9)
        except Exception as e:
            if verbose:
                print(f"  {day}: {e}", file=sys.stderr)
            page = ""
        records = _day_records(page) if page else []
        had = saved and (saved["games"] if isinstance(saved, dict) else saved)
        if page and (records or not had):
            store[key] = {"v": 2, "games": records}
            out += _games_from(key, store[key], unknown)
        elif had:
            # the page couldn't be read, or came back with no games where some were saved (a block or
            # maintenance page): keep the saved games rather than dropping or wiping them
            out += _games_from(key, saved, unknown)
        day += timedelta(days=1)
    with open(store_path, "w") as f:
        json.dump(store, f, separators=(",", ":"), sort_keys=True)
    UNMATCHED.update(unknown)
    if verbose and unknown:
        print("  NCAA.com names not matched (non-D3 or new aliases):", ", ".join(sorted(unknown))[:400], file=sys.stderr)
    return out


UPCOMING_PATH = None                  # tests point this elsewhere; None = data/ncaa-upcoming.json
UPCOMING_NEAR = 7                     # days ahead read again every day; later days once a week


def _day_upcoming(page):
    """Every game still to be played (or under way) on one NCAA.com scoreboard page: {"h", "a", "t" (start, epoch
    seconds, or None when NCAA.com has no time)}, names as NCAA.com writes them. Postponed and canceled games
    are left out."""
    out = []
    for c in _contests(page):
        if c.get("gameState") not in ("P", "I") or len(c.get("teams") or []) != 2:
            continue
        if re.search(r"cancel|postpon|suspend", str(c.get("statusCodeDisplay") or "") + str(c.get("finalMessage") or ""), re.I):
            continue
        h = next((t for t in c["teams"] if t.get("isHome")), c["teams"][0])
        a = next(t for t in c["teams"] if t is not h)
        t = c.get("startTimeEpoch") if c.get("hasStartTime") and not c.get("tba") else None
        out.append({"h": h["nameShort"], "a": a["nameShort"], "t": int(t) if str(t or "").isdigit() else None})
    return out


def dark_games(games, unread):
    """The games between two teams whose own schedule pages gave nothing (UNREAD): the only ones NCAA.com's
    upcoming list adds."""
    dark = set(unread)
    return [g for g in games if g["home"] in dark and g["away"] in dark]


def ncaa_upcoming(first, last, fetch=None, today=None, pause=1.0, verbose=False):
    """Games still to be played, first..last (YYYY-MM-DD), from NCAA.com's daily scoreboards, which list a day's
    games ahead of time: the one source we have for games between two schools whose own sites can't be read
    automatically (season_games uses them only for those). Each day read is kept in data/ncaa-upcoming.json
    ({day: {"read": "YYYY-MM-DD", "games": [...]}}, committed, so the cloud doesn't read them all again): the
    next UPCOMING_NEAR days are read again once a day, later ones once a week; past days are dropped.
    At most one request a `pause` seconds; a day that can't be read keeps what was saved."""
    from datetime import date as _d, datetime, timezone
    import time
    fetch = fetch or ratings.get
    today = _d.fromisoformat(today) if today else _d.today()
    path = UPCOMING_PATH or os.path.join(HERE, "data", "ncaa-upcoming.json")
    try:
        with open(path) as f:
            store = json.load(f)
    except (OSError, ValueError):
        store = {}
    store = {k: v for k, v in store.items() if k >= today.isoformat()}
    out, day, end, asked = [], max(_d.fromisoformat(first), today), _d.fromisoformat(last), False
    while day <= end:
        key = day.isoformat()
        saved = store.get(key)
        age = (today - _d.fromisoformat(saved["read"])).days if saved and saved.get("read") else None
        due = age is None or age >= (1 if (day - today).days < UPCOMING_NEAR else 7)
        if due:
            url = f"https://www.ncaa.com/scoreboard/icehockey-women/d3/{day:%Y/%m/%d}/all-conf"
            try:
                if asked and pause:
                    time.sleep(pause)
                asked = True
                page = fetch(url)
                games = _day_upcoming(page)
                if games or "__typename" in page or not saved:       # a page with no contests at all is a real empty day
                    store[key] = saved = {"read": today.isoformat(), "games": games}
            except Exception as e:
                if verbose:
                    print(f"  NCAA.com {key}: {e}", file=sys.stderr)
        for r in (saved or {}).get("games", []):
            th, ta = ratings.canon(r["h"]), ratings.canon(r["a"])
            if th in CONF and ta in CONF:
                out.append({"date": key, "home": th, "away": ta, "neutral": False, "post": False, "conf": None, "src": "ncaa",
                            "start_utc": (datetime.fromtimestamp(r["t"], timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                                          if r.get("t") else None), "live": None})
        day += timedelta(days=1)
    with open(path, "w") as f:
        json.dump(store, f, separators=(",", ":"), sort_keys=True)
    return out


UNMATCHED = set()                     # names seen on NCAA.com that match no eligible team (this run)
# names that show up on the D3 scoreboard but aren't teams here: Westfield State (no varsity games in 2026-27)
KNOWN_OUTSIDE = {"Westfield St."}


# ---------------------------------------------------------------- NPI

def npi(games, iters=40, init=None):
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
    # the same calculation with less overhead per game (it runs inside every simulated season)
    wr, sosw, qwb, qm, minw = P["win_pct"] * 100, P["sos"], P["qwb"], P["qwb_mult"], P["min_wins"]
    teams = list(sides)
    idx = {t: i for i, t in enumerate(teams)}
    rows = [[(idx.get(them, -1), res, wt, win) for them, res, wt, win in sides[t]] for t in teams]
    val = [(init or {}).get(t, 50.0) for t in teams]
    for _ in range(iters):
        new = [50.0] * len(teams)
        for i, gs in enumerate(rows):
            tot = wsum = 0.0
            wins = []
            for j, res, wt, win in gs:
                o = val[j] if j >= 0 else 50.0
                v = wr * res + sosw * o
                if res > 0.5 and o > qwb:
                    v += qm * (o - qwb) * (res if res < 1 else 1)
                tot += v * wt
                wsum += wt
                if win:
                    wins.append((v, wt))
            # a win never hurts: drop the weakest wins below the average while more than 9 wins remain
            if len(wins) > minw:
                wins.sort()
                kept = len(wins)
                for v, w in wins:
                    if kept <= minw or wsum <= w or v >= tot / wsum:
                        break
                    tot -= v * w
                    wsum -= w
                    kept -= 1
            new[i] = tot / wsum if wsum else 50.0
        val = new
    return dict(zip(teams, val))


# ---------------------------------------------------------------- conference tournaments

# Standings points: (regulation win, overtime/shootout win, overtime/shootout loss, tie), whether a
# tie after overtime goes to a shootout, and the tournament format. "verified" says where each part
# comes from, which parts no source states, which rest on a source whose link isn't recorded, and which
# published rules are followed only in part (see RULES and RULE_SOURCES, whose labels it must agree with:
# "sourced" only where a recorded link backs exactly what the code does).
CONF_RULES = {
    "SUNYAC": {"points": (2, 2, 1, 1), "shootout": False, "format": "six_byes2_reseed",
               "verified": "points and format (standings.py; checked against USCHO's 2025-26 table)"},
    "UCHC": {"points": (3, 2, 1, 1), "shootout": False, "format": "six_byes2_reseed",
             "verified": "format checked against the 2026 UCHC releases, whose link isn't recorded (top 6, seeds 1-2 bye and host semis, final at higher seed); tiebreakers only in part (UCHC women's tiebreakers, 2020-21, the latest published: head-to-head, league wins and regulation wins are used; the record against the top seeds, which comes before regulation wins, and every step after regulation wins are left out). Points aren't stated anywhere: these add up to the 2025-26 table"},
    "CNE": {"points": (3, 2, 1, None), "shootout": True, "format": "five_byes3",
            "verified": "format checked against the 2026 bracket, whose link isn't recorded (5 at 4, then 1 hosts that winner and 2 hosts 3, final at the top seed); points (CNE standings legend, 2025-26: 3 regulation win, 2 overtime or shootout win, 1 overtime or shootout loss). Tiebreaker not published"},
    "MIAC": {"points": (3, 2, 1, None), "shootout": True, "format": "five_byes3",
             "verified": "points and format (MIAC policy book, revised June 2026, bylaws 6.1.2 and 7.2); tiebreakers only in part (bylaw 7.2.1.1: its first 4 of 10 steps)"},
    "MAC": {"points": (3, 2, 1, None), "shootout": True, "format": "four",
            "verified": "format checked against the MAC's 2026 field release, whose link isn't recorded (top 4, 1v4 and 2v3, final at the highest remaining seed); points (MAC standings legend, 2026-27: 3 / 2 / 1, a shootout as overtime); tiebreakers only in part and adapted (MAC tie-breaking procedures, all sports: standings points are compared where it compares won-loss records, and its 4th step is left out)"},
    "NESCAC": {"points": (3, 2, 1, 1.5), "shootout": False, "format": "eight_one_site",
               "verified": "format checked against the NESCAC's 2026 releases, whose link isn't recorded (top 8, quarterfinals at higher seeds, semis and final hosted by the highest remaining seed); a tie after the shootout is 1.5 points each (school reports, 2025 and 2026). The win and overtime points have no published women's legend, and no link to its tiebreaker is recorded"},
    "NCHA": {"points": (3, 2, 1, None), "shootout": True, "format": "eight_series",
             "verified": "format checked against the NCHA's 2026 releases, whose link isn't recorded (top 8, two-game quarterfinal series at the higher seed, then single games); points (NCHA standings legend, 2026-27: 3 win, 2 overtime or shootout win, 1 overtime or shootout loss); tiebreakers only in part (NCHA tiebreaker criteria: its 1st step and the win counts under its 2nd; the later steps are left out)"},
}


# each tournament format in numbers: teams that qualify, and how many of them skip the first round
# (conference_tournament plays them; bracket_template describes them)
FORMATS = {"six_byes2_reseed": {"teams": 6, "byes": 2}, "five_byes3": {"teams": 5, "byes": 3}, "four": {"teams": 4, "byes": 0},
           "eight_one_site": {"teams": 8, "byes": 0}, "eight_series": {"teams": 8, "byes": 0}}


# Conferences with an automatic bid whose points system and tiebreakers aren't recorded here (so they get no
# CONF_RULES entry and no standings points): their tournament, as last played, decides the bid in the
# simulations, seeded by conference record (most wins, then fewest losses, then at random): an assumption,
# since the real seeds come from points we don't have.
AQ_FORMATS = {
    "LEC": {"format": "six_byes2_reseed",
            "verified": "format checked against the 2026 LEC tournament, its first (littleeast.com, Feb. 26 and Mar. 1, 2026): "
                        "6 teams; 3 hosted 6 and 4 hosted 5; 1 hosted 4 and 2 hosted 3 in the semifinals; 1 hosted the final"},
    "MASCAC": {"format": "five_byes3",
               "verified": "format checked against the 2026 MASCAC tournament (Rivier's preview, Feb. 27, 2026): 1 met the 4-5 "
                           "winner (5 seed Framingham State) and 2 hosted 3 in the semifinals; the final at the highest seed left"},
}


def byes_of(conf):
    """First-round byes in this conference's tournament, from its rules; None where we have no rules."""
    r = CONF_RULES.get(conf)
    return FORMATS[r["format"]]["byes"] if r else None


def conf_points(rule, reg_w, ot_w, ot_l, ties):
    pw, po, pl, pt = rule["points"]
    return pw * reg_w + po * ot_w + pl * ot_l + (pt if pt is not None else 1.5) * ties


class Season:
    """Fast game simulation from the fitted ratings."""

    def __init__(self, R, rnd, spread=0.0):
        m = R["model"]
        self.gm, self.sm = tuple(m["goals"]), tuple(m["shots"])
        self.w, self.pct = R["blend_goal_weight"], R["shooting_pct"]
        self.rnd = rnd
        self._rates, self._pwin = {}, {}
        # rating uncertainty: each simulated season draws every team's true strength around its
        # rating (sd from ratings.json x spread); 0 treats the ratings as exactly right
        self.sd = {t: tuple(r.get("sd") or (0.15, 0.15)) for t, r in R.get("teams", {}).items()}
        self.spread = spread
        self.delta = {}

    def draw(self):
        """New true strengths for one simulated season."""
        if not self.spread:
            return
        g = self.rnd.gauss
        self.delta = {t: (math.exp(g(0, sa * self.spread)), math.exp(g(0, sd_ * self.spread))) for t, (sa, sd_) in self.sd.items()}

    def rates(self, home, away, neutral=False):
        k = (home, away, neutral)
        if k not in self._rates:
            hf, af = (0.5, 0.5) if neutral else (1.0, 0.0)
            self._rates[k] = (ratings.blended(self.gm, self.sm, self.pct, self.w, home, away, hf),
                              ratings.blended(self.gm, self.sm, self.pct, self.w, away, home, af))
        lh, la = self._rates[k]
        if self.delta:
            (ah, dh), (aa, da) = self.delta.get(home, (1, 1)), self.delta.get(away, (1, 1))
            return lh * ah / da, la * aa / dh
        return lh, la

    def pwin(self, home, away, neutral=False):
        """P(home side wins) in a playoff game (sudden-death overtime), at the ratings themselves."""
        if self.delta:
            saved, self.delta = self.delta, {}
            try:
                return self.pwin(home, away, neutral)
            finally:
                self.delta = saved
        k = (home, away, neutral)
        if k not in self._pwin:
            lh, la = self.rates(home, away, neutral)
            w, t, _ = ratings.outcome_probs(lh, la)
            self._pwin[k] = w + t * lh / (lh + la)
        return self._pwin[k]

    def regular(self, g, shootout):
        """One regular-season game: 60 minutes, 5 minutes of overtime, then (maybe) a shootout."""
        lh, la = self.rates(g["home"], g["away"], g.get("neutral"))
        h, a = standings.poisson(lh, self.rnd), standings.poisson(la, self.rnd)
        ot = so = False
        if h == a:
            if self.rnd.random() < 1 - math.exp(-(lh + la) * 5 / 60):
                ot = True
                if self.rnd.random() < lh / (lh + la):
                    h += 1
                else:
                    a += 1
            elif shootout:
                ot = so = True
                so_winner = "home" if self.rnd.random() < 0.5 else "away"
                return dict(g, gh=h, ga=a, ot=True, so=True, so_winner=so_winner)
        return dict(g, gh=h, ga=a, ot=ot, so=so)

    def playoff(self, home, away, neutral=False):
        """(winner, game record) for a single playoff game."""
        lh, la = self.rates(home, away, neutral)
        h, a = standings.poisson(lh, self.rnd), standings.poisson(la, self.rnd)
        ot = h == a
        if ot:
            if self.rnd.random() < lh / (lh + la):
                h += 1
            else:
                a += 1
        g = {"home": home, "away": away, "gh": h, "ga": a, "ot": ot, "so": False, "neutral": neutral, "post": True}
        return (home if h > a else away), g


# Tiebreakers for teams level on points, in order (conference games only; see RULES for sources).
#  h2h: head-to-head points among the tied teams; h2h_reg / h2h_regot / h2h_wins: head-to-head
#  regulation / regulation+OT / all wins; reg, regot, wins: those wins in all conference games.
TIEBREAKS = {
    "MIAC": ["h2h", "reg", "regot", "wins"],             # MIAC policy book (June 2026) 7.2.1.1, first 4 of 10 steps
    "NESCAC": ["h2h_reg", "h2h_regot", "h2h_wins", "wins"],   # not sourced: no link to the NESCAC rules is recorded (RULES)
    "NCHA": ["h2h", "reg", "regot", "wins"],             # NCHA tiebreaker criteria page: step 1, step 2's win counts
    "UCHC": ["h2h", "wins", "reg"],                      # UCHC women's tiebreakers (2020-21, latest found), in part
    # MAC's tie-breaking procedures (all sports): head-to-head among the tied teams, then record against
    # the conference's teams from the top down, then goal differential among the tied teams (its 4th
    # step, goal differential against teams from the top down, is left out)
    "MAC": ["h2h", "vs_order", "gd_tied"],
}
DEFAULT_TIEBREAK = ["h2h", "wins"]                     # SUNYAC, CNE: not published anywhere reachable


def conference_table(conf, games, rule=None, unknown=None):
    """Teams in standings order from finished conference games (dicts with gh/ga/ot/so).

    A tie after overtime in a conference that plays a shootout, with no source saying who won it (no
    so_winner), gives each team half of the winner's and loser's points (1.5 under a 2 / 1 rule): the
    expected points, never a real total. `unknown` (a dict, if given) gets {team: such games}, so a table
    can mark those points as provisional."""
    rule = rule or CONF_RULES[conf]
    members = CONFERENCES[conf]
    tally = {t: [0, 0, 0, 0, 0] for t in members}       # reg W, OT/SO W, OT/SO L, T, L
    so_w = {t: 0 for t in members}                        # shootout wins (inside OT/SO W)
    h2h, hw, gd = {}, {}, {}                              # head-to-head points, wins by kind, goal differential
    def add_win(w, l, kind):
        k = hw.setdefault((w, l), {"reg": 0, "ot": 0, "so": 0})
        k[kind] += 1
    for g in games:
        h, a = g["home"], g["away"]
        if (g.get("so") or g.get("so_winner")) and rule["shootout"]:
            win = g.get("so_winner")
            if win is None:                               # shootout winner unknown (played games): split
                for t in (h, a):
                    tally[t][3] += 1
                    if unknown is not None:
                        unknown[t] = unknown.get(t, 0) + 1
                pts_h = pts_a = conf_points(rule, 0, 0, 0, 1)
            else:
                w, l = (h, a) if win == "home" else (a, h)
                tally[w][1] += 1
                tally[l][2] += 1
                so_w[w] += 1
                add_win(w, l, "so")
                pts_h, pts_a = (rule["points"][1], rule["points"][2]) if win == "home" else (rule["points"][2], rule["points"][1])
        elif g["gh"] == g["ga"]:
            for t in (h, a):
                tally[t][3] += 1
                if unknown is not None and rule["shootout"]:  # a tie where a shootout follows: its winner isn't known
                    unknown[t] = unknown.get(t, 0) + 1
            pts_h = pts_a = conf_points(rule, 0, 0, 0, 1)
        else:
            w, l = (h, a) if g["gh"] > g["ga"] else (a, h)
            if g.get("ot"):
                tally[w][1] += 1
                tally[l][2] += 1
                pw, pl = rule["points"][1], rule["points"][2]
                add_win(w, l, "ot")
            else:
                tally[w][0] += 1
                tally[l][4] += 1
                pw, pl = rule["points"][0], 0
                add_win(w, l, "reg")
            pts_h, pts_a = (pw, pl) if w == h else (pl, pw)
        h2h[(h, a)] = h2h.get((h, a), 0) + pts_h
        h2h[(a, h)] = h2h.get((a, h), 0) + pts_a
        d = 0 if g.get("so") else g["gh"] - g["ga"]          # goal differential (a shootout counts as level)
        gd[(h, a)] = gd.get((h, a), 0) + d
        gd[(a, h)] = gd.get((a, h), 0) - d
    pts = {t: conf_points(rule, *tally[t][:4]) for t in members}
    order_keys = TIEBREAKS.get(conf, DEFAULT_TIEBREAK)

    def key(t, tied):
        out = []
        others = [o for o in tied if o != t]
        for k in order_keys:
            if k == "h2h":
                out.append(-sum(h2h.get((t, o), 0) for o in others))
            elif k.startswith("h2h_"):
                kinds = {"h2h_reg": ("reg",), "h2h_regot": ("reg", "ot"), "h2h_wins": ("reg", "ot", "so")}[k]
                out.append(-sum(hw.get((t, o), {}).get(x, 0) for o in others for x in kinds))
            elif k == "reg":
                out.append(-tally[t][0])
            elif k == "regot":
                out.append(-(tally[t][0] + tally[t][1] - so_w[t]))
            elif k == "wins":
                out.append(-(tally[t][0] + tally[t][1]))
            elif k == "vs_order":                          # points against each other team, from the top down
                ranked = sorted((r for r in members if r not in tied), key=lambda r: -pts[r])
                out.extend(-h2h.get((t, r), 0) for r in ranked)
            elif k == "gd_tied":
                out.append(-sum(gd.get((t, o), 0) for o in others))
        return tuple(out) + (t,)
    groups = {}
    for t in members:
        groups.setdefault(pts[t], []).append(t)
    order = []
    for p in sorted(groups, reverse=True):
        tied = groups[p]
        order += sorted(tied, key=lambda t: key(t, tied))
    return order, pts


def postseason(home, away, day, games=None):
    """Is a game between these teams on this day a playoff game (overtime until a goal)? From the
    schedule pages (a playoff copy within a day), else the season's shape: a conference meeting after
    that conference's last regular-season game, or anything after NCAA selection Sunday."""
    if games is None:
        if not LAST_RUN:
            season_games(ratings.SEASON)
        games = LAST_RUN.get("played", []) + LAST_RUN.get("remaining", [])
    h, a = ratings.canon(home), ratings.canon(away)
    pair = frozenset((h, a))
    d = date.fromisoformat(day)
    if day > selection_day(day):                  # an NCAA tournament game, whatever its schedule rows say
        return True
    near = [g for g in games if frozenset((g["home"], g["away"])) == pair and abs((date.fromisoformat(g["date"]) - d).days) <= 1]
    if near:
        return any(g.get("post") for g in near)
    c = CONF.get(h)
    if c and c == CONF.get(a):
        last = max((g["date"] for g in games if g.get("conf") is True and CONF.get(g["home"]) == c), default="9999")
        return day > last
    return False


def selection_day(any_date):
    """NCAA selection Sunday for the season containing `any_date`: three weeks before the last Sunday
    of March (the championship weekend). Matches 2024-2026, and the 2027 first round on Cortland's
    schedule (Mar 13); "the second Sunday of March" said Mar 14, a week late, for 2027."""
    d = date.fromisoformat(any_date)
    y = d.year + 1 if d.month >= 8 else d.year
    last = date(y, 3, 31)
    return (last - timedelta(days=(last.weekday() + 1) % 7 + 21)).isoformat()


def conference_tournament(conf, seeds, S, real=(), fmt=None):
    """(champion, simulated playoff games) for one conference under its format (CONF_RULES, or `fmt`);
    higher seed hosts unless noted. `real`: tournament games already played (they decide their matchups
    instead of a simulation, and aren't returned, since the season's games already include them)."""
    fmt = fmt or CONF_RULES[conf]["format"]
    games = []
    rank = {t: i for i, t in enumerate(seeds)}
    played = {}
    for g in sorted(real, key=lambda g: g["date"]):
        played.setdefault(frozenset((g["home"], g["away"])), []).append(g)

    def actual(x, y):
        """The next real game between x and y: (winner, game), or None."""
        q = played.get(frozenset((x, y)))
        if not q:
            return None
        g = q.pop(0)
        if g["gh"] == g["ga"]:
            w = g["home"] if g.get("so_winner") == "home" else g["away"] if g.get("so_winner") == "away" else min((x, y), key=rank.get)
        else:
            w = g["home"] if g["gh"] > g["ga"] else g["away"]
        return w, g

    # a team that lost a real single-elimination game is out, even when the simulated seeding
    # pairs teams differently from the real bracket (series formats: a loss doesn't end a series)
    out_ = set()
    if fmt != "eight_series":
        for g in real:
            if g["gh"] != g["ga"]:
                out_.add(g["away"] if g["gh"] > g["ga"] else g["home"])

    def play(x, y, site=None):
        a = actual(x, y)
        if a:
            return a[0]
        if (x in out_) != (y in out_):
            return y if x in out_ else x
        hi, lo = sorted((x, y), key=rank.get)
        home = site or hi
        away = lo if home == hi else hi
        if home not in (x, y):                    # at a third team's rink: neutral
            w, g = S.playoff(hi, lo, neutral=True)
        else:
            w, g = S.playoff(home, away)
        games.append(g)
        return w

    s = seeds
    if fmt == "six_byes2_reseed":
        r1 = sorted([play(s[2], s[5]), play(s[3], s[4])], key=rank.get)
        f = [play(s[0], r1[1]), play(s[1], r1[0])]
        champ = play(*f)
    elif fmt == "five_byes3":
        w45 = play(s[3], s[4])
        champ = play(play(s[0], w45), play(s[1], s[2]))
    elif fmt == "four":
        champ = play(play(s[0], s[3]), play(s[1], s[2]))
    elif fmt == "eight_one_site":
        q = [play(s[0], s[7]), play(s[3], s[4]), play(s[1], s[6]), play(s[2], s[5])]
        site = min(q, key=rank.get)
        champ = play(play(q[0], q[1], site), play(q[2], q[3], site), site)
    elif fmt == "eight_series":
        def series(hi, lo):
            # two games at the higher seed, first to 3 points (2 a win, 1 an OT loss), then a mini-game
            pts = {hi: 0, lo: 0}
            for _ in range(2):
                a = actual(hi, lo)
                if a:
                    w, g = a
                else:
                    w, g = S.playoff(hi, lo)
                    games.append(g)
                pts[w] += 2
                if g.get("ot"):
                    pts[lo if w == hi else hi] += 1
            if pts[hi] == pts[lo]:
                a = actual(hi, lo)
                if a:
                    return a[0]
                w, g = S.playoff(hi, lo)
                games.append(g)
                return w
            return max(pts, key=pts.get)
        q = [series(s[0], s[7]), series(s[3], s[4]), series(s[1], s[6]), series(s[2], s[5])]
        champ = play(play(q[0], q[1]), play(q[2], q[3]))
    else:
        raise ValueError(fmt)
    return champ, games


# ---------------------------------------------------------------- the NCAA bracket

_PAIRINGS = {}                         # pairings already worked out for a given field (simulations repeat fields)


_QUARTERS = {}


def build_bracket(field_npi, conf_of=CONF):
    """Seeds 1-3 (byes) and the first-round games from end-of-season NPI.

    What the committee did in 2024-2026: first-round games stay within the East or the West
    whenever conference rules allow (all of 2024's and 2025's did; 2026 crossed only because most
    western unseeded teams were MIAC teams, who can't meet in the first round). So: within each
    region the strongest team hosts the weakest from another conference; teams left over cross
    regions. Each seed then gets a first-round winner from its own region where possible, the
    top seed the weakest game."""
    import itertools
    order = sorted(field_npi, key=lambda t: -field_npi[t])
    seeds, rest = order[:NCAA_BYES], order[NCAA_BYES:]
    region = lambda t: "W" if conf_of.get(t) in WEST else "E"

    # the best pairing depends only on each unseeded team's conference and region, in NPI order, so
    # the answer is cached by that pattern (as positions) and reused for any field with the same shape
    key = tuple((conf_of.get(t), region(t)) for t in rest)
    if key in _PAIRINGS:
        first = [(rest[i], rest[j]) for i, j in _PAIRINGS[key]]
        first = [(h, v) if field_npi[h] >= field_npi[v] else (v, h) for h, v in first]
        first.sort(key=lambda hv: -field_npi[hv[0]])
    else:
        # the best of every way to pair the unseeded teams (945 for ten), scored by the committee's
        # priorities: never two teams of one conference, then stay within a region, then strongest vs
        # weakest. Searched exactly by subsets (same answer, ties included, as listing all 945 in order).
        n_r = len(rest)
        rank = {t: i for i, t in enumerate(rest)}
        conf_r, reg_r = [conf_of.get(t) for t in rest], [region(t) for t in rest]
        cost = [[(1000 if conf_r[i] == conf_r[j] else 0) + (10 if reg_r[i] != reg_r[j] else 0) + abs(i + j - (n_r - 1))
                 for j in range(n_r)] for i in range(n_r)]
        memo = {0: (0, [])}

        def best(mask):              # cheapest pairing of the teams in `mask` (bits = positions)
            if mask in memo:
                return memo[mask]
            i = (mask & -mask).bit_length() - 1          # lowest team left pairs with each other one in turn
            out = None
            rest_mask = mask & ~(1 << i)
            m = rest_mask
            while m:
                j = (m & -m).bit_length() - 1
                m &= m - 1
                c, pairs = best(rest_mask & ~(1 << j))
                c += cost[i][j]
                if out is None or c < out[0]:
                    out = (c, [(i, j)] + pairs)
            memo[mask] = out
            return out
        best_m = [(rest[i], rest[j]) for i, j in best((1 << n_r) - 1)[1]]
        first = [(h, v) if field_npi[h] >= field_npi[v] else (v, h) for h, v in best_m]
        first.sort(key=lambda hv: -field_npi[hv[0]])
        _PAIRINGS[key] = [(rank[h], rank[v]) for h, v in best_m]
    # quarterfinals: choose which first-round game each seed gets
    strength = sorted(range(len(first)), key=lambda i: field_npi[first[i][0]] + field_npi[first[i][1]])   # weakest first
    qkey = (tuple(region(s) for s in seeds), tuple(region(h) for h, _ in first), tuple(strength))
    combo = _QUARTERS.get(qkey)
    if combo is None:                 # depends only on regions and game strength order: cached by that
        best = None
        pos = {gi: k for k, gi in enumerate(strength)}
        for c in itertools.permutations(range(len(first)), 3):
            cost = sum(10 for s, gi in zip(seeds, c) if region(s) != region(first[gi][0]))
            cost += sum((3 - k) * pos[gi] for k, gi in enumerate(c))      # top seed: weakest game
            if best is None or cost < best[0]:
                best = (cost, c)
        combo = _QUARTERS[qkey] = best[1]
    others = [i for i in range(len(first)) if i not in combo]
    quarters = [(seeds[0], combo[0]), (seeds[1], combo[1]), (seeds[2], combo[2]), (others[0], others[1])]
    return {"seeds": seeds, "first_round": first, "quarters": quarters}


def play_ncaa(br, nv, S, host=FINALS_HOST):
    """Simulate one bracket; returns {team: furthest round reached} (1 first round .. 5 champion)."""
    reach = {}
    for t in br["seeds"]:
        reach[t] = 2
    winners = []
    for h, v in br["first_round"]:
        reach.setdefault(h, 1)
        reach.setdefault(v, 1)
        w, _ = S.playoff(h, v)
        reach[w] = 2
        winners.append(w)
    qf = []
    for a, b in br["quarters"]:
        x = a if isinstance(a, str) else winners[a]
        y = winners[b]
        hi, lo = sorted((x, y), key=lambda t: -nv.get(t, 0))
        if isinstance(a, str):
            hi, lo = x, y                                  # the seeded team hosts
        w, _ = S.playoff(hi, lo)
        reach[w] = 3
        qf.append(w)

    def final_four(x, y):
        if host in (x, y):
            w, _ = S.playoff(host, y if x == host else x)
        else:
            w, _ = S.playoff(x, y, neutral=True)
        return w
    f1, f2 = final_four(qf[0], qf[3]), final_four(qf[1], qf[2])   # 1 vs the unseeded quarter; 2 vs 3
    reach[f1] = reach[f2] = 4
    reach[final_four(f1, f2)] = 5
    return reach


# ---------------------------------------------------------------- the projection

RULES = {
    "field": (lambda f: f"{len(f['aq']) + f['at_large']} teams: the champions of the {len(f['aq'])} automatic-qualifier "
              f"conferences ({', '.join(f['aq'])}) plus {f['at_large']} at-large teams, the highest in the NCAA Power Index "
              f"(NPI) after the conference tournaments. From {f['note']}.")(field_rules(ratings.SEASON)),
    "npi": "25% winning percentage, 75% strength of schedule (opponents' NPI); road win / home loss weighted 1.1, "
           "home win / road loss 0.9; a quality-win bonus of 0.5 x (opponent NPI - 53); regular-season overtime "
           "win 0.67, loss 0.33 (full credit in the postseason); shootouts are ties; wins that would lower a "
           "team's NPI are dropped as long as 9 wins remain.",
    "bracket": "The top 3 get byes and host quarterfinals. Five first-round games at the higher-ranked team, four "
               "quarterfinals. The semifinals and final (Mar. 2027) are at Plattsburgh's Stafford Ice Arena.",
    "approximations": [
        "Pairings: the committee groups teams by geography (within 500 miles) and keeps conference rivals apart; "
        "the projection pairs the 5 best unseeded teams at home with the 5 lowest, as the 2026 bracket roughly did.",
        "Seeds: the top 3 in NPI. Selection uses NPI only, as the manual says.",
        "Conference standings points: MIAC from its policy book; CNE, MAC and NCHA from their standings legends; "
        "SUNYAC checked against USCHO's 2025-26 table. The UCHC states none (its points are the ones that add "
        "up to the 2025-26 table), and the NESCAC publishes no women's legend for wins and overtime (a tie after "
        "the shootout is 1.5 points each, from school reports). Tiebreakers follow the MIAC (2026), NCHA, MAC and "
        "UCHC (2020-21) orders only in part (some steps are left out, and the MAC's won-loss steps compare points "
        "instead), so they're labelled inferred; each conference's page says which steps. The NESCAC order used (head-to-head regulation wins, then regulation "
        "and overtime wins, then all wins) is not sourced: no link to its rules is recorded here. SUNYAC and CNE "
        "publish none we could reach, so head-to-head then wins is assumed.",
        "The WIAC tournament (no automatic bid) isn't simulated; its games would move NPI a little. The LEC and MASCAC "
        "have automatic bids from 2026-27 but no points system recorded here: their tournaments are simulated in their "
        "2026 formats with the seeds in order of conference record, which is our assumption.",
        # (build adds the schedule-gap line, from this run's schedule_gaps: gaps_approximation)
    ],
    "checks": [],
    "sources": [
        ["NCAA 2025-26 D3 women's ice hockey pre-championship manual",
         "https://ncaaorg.s3.amazonaws.com/championships/sports/icehockey/d3/women/2025-26D3WIH_PreChampsManual.pdf"],
        ["NCAA D3 women's ice hockey Coaches Connect minutes (Sept. 16, 2026): 9 automatic bids, 4 at-large",
         "https://ncaaorg.s3.amazonaws.com/championships/sports/icehockey/d3/women/2026-27D3WIH_CoachConnectReport.pdf"],
        ["LEC 2026 tournament: quarterfinals and semifinal pairings",
         "https://littleeast.com/news/2026/2/26/no-3-southern-maine-and-no-4-vtsu-castleton-advance-to-2026-lec-womens-ice-hockey-tournament-semifinals-presented-by-townshend-hockey.aspx"],
        ["Rivier: 2026 MASCAC semifinals preview",
         "https://rivierathletics.com/news/2026/2/27/womens-ice-hockey-postseason-preview-womens-ice-hockey-set-to-host-salem-st-in-mascac-semifinals.aspx"],
        ["NCAA.com: 2026 selections (7 automatic, 6 at-large)",
         "https://www.ncaa.com/news/icehockey-women/article/2026-03-08/ncaa-division-iii-womens-ice-hockey-selections-announced"],
        ["USCHO: 2027 D3 women's finals at Plattsburgh",
         "https://www.uscho.com/2024/10/03/washington-dc-chicago-to-host-2027-2028-mens-frozen-fours-duluth-fairfield-get-2027-2028-womens-frozen-fours"],
        ["The Ice Garden: first official D3 women's NPI table (Feb. 2025)",
         "https://www.theixsports.com/the-ice-garden/ncaa-hockey/ncaa-d3/ncaa-d3-womens-hockey-npi-ncaa-power-index-is-here/"],
        ["MIAC women's hockey policy book (revised June 2026)",
         "https://miac_ftp.sidearmsports.com/custompages/policy_book/WHOCKEY.pdf"],
        ["CNE women's standings (points legend)", "https://cnesports.org/standings.aspx?standings=303"],
        ["MAC women's standings (points legend)", "https://gomacsports.com/standings.aspx?path=whockey"],
        ["MAC tie-breaking procedures", "https://static.gomacsports.com/custompages/FactBooks/9.%20Tiebreakers.pdf"],
        ["NCHA women's standings (points legend)", "https://nchahockey.org/standings.aspx?path=whockey"],
        ["NCHA tiebreaker criteria", "https://nchahockey.org/sports/2023/10/14/tiebreaker_criteria.aspx?path=general"],
        ["UCHC women's tiebreakers (2020-21)", "https://theuchc.com/sports/2021/3/19/Playoffs2021.aspx"],
        ["NESCAC shootouts: 1.5 points each (Wesleyan, Jan 2026)",
         "https://athletics.wesleyan.edu/news/2026/1/18/womens-ice-hockey-amelia-molin-shakes-shootout-as-cardinals-tie-hamilton.aspx"],
    ],
}


def ncaa_spread():
    """Rating uncertainty in the NCAA simulations (ratings.SETTINGS "ncaa_spread"; without it, the season
    tables' "spread"): how far each simulated season's true strengths stray from the fitted ratings, in
    units of each rating's own standard error. 0: the ratings are exactly right."""
    return ratings.SETTINGS.get("ncaa_spread", ratings.SETTINGS.get("spread", 0))


def simulate(played, remaining, R, sims=SIMS, seed=11, today=None, per_team=False):
    """The rest of the season, the conference tournaments and the NCAA tournament, `sims` times.

    per_team: also return "matters" ({team: what_matters for that team}) and "races" ({conference:
    its race}), counted from these same simulations (the site's data/matters and data/conferences
    files); the build team's what_matters is the same either way."""
    today = today or date.today().isoformat()
    rnd = random.Random(seed)
    spread = ncaa_spread()
    S = Season(R, rnd, spread=spread)
    todo = [g for g in remaining if g["date"] >= today and not g["post"]]
    now_npi = npi(played)
    stat = {t: Counter() for t in TEAMS}
    npi_sum = Counter()
    # this season's field: automatic bids and at-large count (FIELDS); the conferences with recorded
    # points get full tables (and races), the others with a bid their tournament seeded by record
    field_of = field_rules(season_of(today))
    aq_confs, n_large = field_of["aq"], field_of["at_large"]
    ruled = [c for c in aq_confs if c in CONF_RULES]
    by_record = [c for c in aq_confs if c not in CONF_RULES]
    champs = {c: Counter() for c in aq_confs}
    FOCUS = focus.TEAM
    # every team's season in every simulation, one byte per simulation (SimCounts): made the NCAA field,
    # won its conference's automatic bid, its conference finish (0: not ranked, outside the AQ
    # conferences), its wins in the games left; and each remaining game's result (0 home win, 1 tie, 2 away)
    counts = SimCounts(todo, sims)
    place = {c: {t: [0] * len(CONFERENCES[c]) for t in CONFERENCES[c]} for c in ruled}   # finishes, for the races
    pts_sum = Counter()
    in_conf = lambda g, mem: g["home"] in mem and g["away"] in mem and g.get("conf")
    # a team with no season (NOT_PLAYING) takes no seed: before Dec 4, 2026 Anna Maria, 0-0, was seeded above
    # every team with a loss and no wins in the MASCAC tournament
    playing = {c: members(c, season_of(today)) for c in aq_confs}
    played_conf = {c: [g for g in played if in_conf(g, set(playing[c]))] for c in aq_confs}   # once, not every sim
    # conference tournament games already played (before NCAA selection: later meetings are NCAA games)
    sel = selection_day(played[0]["date"] if played else today)
    minis = [m for m in MINIS if played and m["date"] >= played[0]["date"]] if played else []
    played_post = {c: sorted([g for g in played + minis if g.get("post") and g["date"] <= sel and
                              g["home"] in CONFERENCES[c] and g["away"] in CONFERENCES[c]],
                             key=lambda g: (g["date"], bool(g.get("mini")))) for c in aq_confs}
    for s_i in range(sims):
        S.draw()                       # this season's true strengths (rating uncertainty)
        season = list(played)
        sim_games = []
        for g in todo:
            conf = CONF[g["home"]] if g.get("conf") else None
            shootout = conf in CONF_RULES and CONF_RULES[conf]["shootout"]
            sim_games.append(S.regular(g, shootout))
        season += sim_games
        aq = {}
        for c in ruled:
            mem = set(CONFERENCES[c])
            cg = played_conf[c] + [g for g in sim_games if in_conf(g, mem)]
            order, pts = conference_table(c, cg)
            for i, t in enumerate(order):
                counts.seed[t][s_i] = i + 1
                place[c][t][i] += 1
                pts_sum[t] += pts[t]
            n = FORMATS[CONF_RULES[c]["format"]]["teams"]
            champ, pg = conference_tournament(c, order[:n], S, played_post[c])
            aq[c] = champ
            champs[c][champ] += 1
            season += pg
        for c in by_record:
            members_ = playing[c]
            rec = {t: [0, 0] for t in members_}
            for g in played_conf[c] + [g for g in sim_games if in_conf(g, set(members_))]:
                if g["gh"] != g["ga"]:
                    w, l = (g["home"], g["away"]) if g["gh"] > g["ga"] else (g["away"], g["home"])
                    rec[w][0] += 1
                    rec[l][1] += 1
            order = sorted(members_, key=lambda t: (-rec[t][0], rec[t][1], rnd.random()))
            fmt = (AQ_FORMATS.get(c) or {}).get("format")
            if fmt:
                champ, pg = conference_tournament(c, order[:FORMATS[fmt]["teams"]], S, played_post[c], fmt=fmt)
                season += pg
            else:
                champ = order[0]
            aq[c] = champ
            champs[c][champ] += 1
        nv = npi(season, iters=10, init=now_npi)        # warm start from today's NPI
        for t in TEAMS:
            npi_sum[t] += nv.get(t, 0)
        auto = set(aq.values())
        pool = sorted((t for t in nv if t not in auto and t in CONF), key=lambda t: -nv[t])
        large = pool[:n_large]
        field = {t: nv.get(t, 0) for t in list(auto) + large}
        br = build_bracket(field)
        reach = play_ncaa(br, nv, S)
        for t in auto:
            stat[t]["aq"] += 1
            counts.aq[t][s_i] = 1
        for t in large:
            stat[t]["at_large"] += 1
        for t in field:
            counts.field[t][s_i] = 1
        for t in br["seeds"]:
            stat[t]["bye"] += 1
        for t, r in reach.items():
            for k in range(1, r + 1):
                stat[t][("field", "quarters", "semis", "final", "champion")[k - 1]] += 1
        counts.add(s_i, sim_games)
    mean_npi = {t: npi_sum[t] / sims for t in TEAMS}
    table = []
    for t in TEAMS:
        s = stat[t]
        table.append({"team": t, "conf": CONF[t], "npi_now": round(now_npi.get(t, 0), 2), "npi_proj": round(mean_npi[t], 2),
                      **{k: round(s[k] / sims, 3) for k in ("field", "aq", "at_large", "bye", "quarters", "semis", "final", "champion")}})
    table.sort(key=lambda r: (-r["field"], -r["npi_proj"]))
    # the most likely field and its bracket, with odds for that exact bracket
    likely_aq = {c: champs[c].most_common(1)[0][0] for c in aq_confs}
    auto = set(likely_aq.values())
    large = [r["team"] for r in sorted(table, key=lambda r: -r["at_large"]) if r["team"] not in auto][:n_large]
    field = {t: mean_npi[t] for t in list(auto) + large}
    br = build_bracket(field)
    sub = random.Random(seed + 1)
    S2 = Season(R, sub, spread=spread)
    S2._rates, S2._pwin = S._rates, S._pwin
    odds = {t: Counter() for t in field}
    n2 = 20000
    for _ in range(n2):
        S2.draw()
        for t, r in play_ncaa(br, mean_npi, S2).items():
            odds[t][r] += 1
    path = {t: {"quarters": round(sum(v for k, v in odds[t].items() if k >= 2) / n2, 3),
                "semis": round(sum(v for k, v in odds[t].items() if k >= 3) / n2, 3),
                "final": round(sum(v for k, v in odds[t].items() if k >= 4) / n2, 3),
                "champion": round(odds[t][5] / n2, 3)} for t in field}
    bracket = {
        "seeds": [{"team": t, "seed": i + 1, "npi": round(mean_npi[t], 2), "bid": "AQ" if t in auto else "at-large"}
                  for i, t in enumerate(br["seeds"])],
        "first_round": [{"home": h, "away": v, "home_win": round(S.pwin(h, v), 3),
                         "home_bid": "AQ" if h in auto else "at-large", "away_bid": "AQ" if v in auto else "at-large"}
                        for h, v in br["first_round"]],
        "quarters": [{"host": a if isinstance(a, str) else None, "game_a": a if isinstance(a, int) else None, "game_b": b}
                     for a, b in br["quarters"]],
        "aq": likely_aq, "at_large": large, "path": path,
        "first_out": [t for t in (r["team"] for r in sorted(table, key=lambda r: -r["at_large"]))
                      if t not in auto and t not in large][:4],
        "finals_site": "Plattsburgh (Stafford Ice Arena)",
    }
    return {"sims": sims, "games_played": len(played), "games_left": len(todo), "table": table, "bracket": bracket,
            "what_matters": counts.matters(FOCUS, today, byes=byes_of(CONF.get(FOCUS)), key="top2"),
            "conference_champions": {c: {t: round(n / sims, 3) for t, n in champs[c].most_common(5)} for c in aq_confs},
            "rules": RULES, "conference_rules": {c: r["verified"] for c, r in CONF_RULES.items()},
            **({"matters": {t: counts.matters(t, today, byes=byes_of(CONF[t]), key="bye", show=None) for t in TEAMS},
                "races": {c: race(c, place[c], pts_sum, champs[c], sims) for c in ruled}} if per_team else {})}


def race(conf, place, pts_sum, champs, sims):
    """A conference race from the simulations: each team's chance of every finish, its average final
    points, and its chances of first place, a bye, a tournament spot and the title (automatic bid)."""
    fmt = FORMATS[CONF_RULES[conf]["format"]]
    n, b = fmt["teams"], fmt["byes"]
    r3 = lambda x: round(x / sims, 3)
    rows = [{"team": t, "proj_points": round(pts_sum[t] / sims, 1), "places": [r3(x) for x in f], "first": r3(f[0]),
             "bye": r3(sum(f[:b])) if b else None, "playoffs": r3(sum(f[:n])), "title": r3(champs[t])}
            for t, f in place.items()]
    rows.sort(key=lambda r: (-r["proj_points"], r["team"]))
    return {"sims": sims, "teams": rows}


# ---------------------------------------------------------------- rule labels (data/conferences)

# Where each conference rule comes from, for the app's rule labels (docs/data-contracts.md section 6):
# rule -> (status, source, note). status "sourced": a published rule or announcement says what the
# rule's text says, and `source` names its link; "inferred": worked out from published data, checked
# against something whose link isn't recorded, or a published rule the code follows only in part or
# in its own way; "assumed": nothing found, the code's best guess (it may name what it was borrowed
# from). `source` is one name or a list of names (several links, the first the main one; the note says
# which supports what); each must already be recorded in RULES["sources"] or standings.RULES["sources"]
# (matched by the start of its name). A note is plain words for the page: no code names. playoff_teams
# and byes default to the format's entry. Taken from CONF_RULES[c]["verified"], TIEBREAKS' comments
# and RULES["approximations"]: change them together.
RULE_SOURCES = {
    "SUNYAC": {
        "points": ("inferred", "USCHO SUNYAC standings", "no published legend; every team's points add up in USCHO's 2025-26 table"),
        "shootout_points": ("inferred", ["USCHO SUNYAC standings", "Cortland report", "Oswego report"],
                            "USCHO's 2025-26 table: a shootout after a tied overtime doesn't change points. Cortland's and "
                            "Oswego's game reports: it can break a seeding tie (it settled the 2024-25 1st seed); no SUNYAC "
                            "rule we could reach says how"),
        "tiebreak": ("assumed", ["ECAC women's tie-breaking procedure", "USCHO SUNYAC standings", "Cortland 2026 tournament preview"],
                     "The SUNYAC publishes no tiebreaker we could reach, so this borrows the first two of the ECAC's eight "
                     "published steps (its later ones, from points against the top four on, are left out) and ends with a "
                     "coin flip; this table lists teams still level in name order. It can't be the whole SUNYAC rule: in "
                     "2025-26 Oswego and Cortland were level on all three (18 points, a split, 8 wins; USCHO's table) and "
                     "Oswego was seeded 2nd (Cortland's tournament preview)"),
        "format": ("sourced", ["SUNY Canton 2026-27 schedule release", "Cortland 2026 tournament preview"],
                   "6 teams, byes and semifinal home games for seeds 1 and 2, 3 hosting 6 and 4 hosting 5, and the highest "
                   "seed left hosting the final: SUNY Canton's 2026-27 schedule release. Reseeding after the first round "
                   "rests only on Cortland's 2026 tournament preview, a school's page, not a published SUNYAC rule"),
        "playoff_teams": ("sourced", "SUNY Canton 2026-27 schedule release", "SUNY Canton's 2026-27 schedule release (seeds 1 to 6)"),
        "byes": ("sourced", "SUNY Canton 2026-27 schedule release", "SUNY Canton's 2026-27 schedule release"),
    },
    "UCHC": {
        "points": ("inferred", None, "points aren't stated anywhere; these add up to the 2025-26 table"),
        "shootout_points": ("inferred", None, "part of the same fit to the 2025-26 table"),
        "tiebreak": ("inferred", "UCHC women's tiebreakers",
                     "From the UCHC's 2020-21 rules, the latest published, in part. They list head-to-head results, league "
                     "wins, the record against the top seeds in order, regulation wins, fewest goals allowed, goals scored "
                     "(at most 5 a game), results against common opponents, then a coin toss. Used here: head-to-head, "
                     "league wins and regulation wins. Left out: the record against the top seeds (which comes before "
                     "regulation wins) and every step after regulation wins"),
        "format": ("inferred", None, "checked against the 2026 UCHC releases, whose link isn't recorded"),
    },
    "CNE": {
        "points": ("sourced", "CNE women's standings", "the 2025-26 standings legend"),
        "shootout_points": ("sourced", "CNE women's standings", "2 for an overtime or shootout win, 1 for an overtime or shootout loss"),
        "tiebreak": ("assumed", None, "not published anywhere reachable: head-to-head, then wins, is assumed"),
        "format": ("inferred", None, "checked against the 2026 bracket, whose link isn't recorded"),
    },
    "MIAC": {
        "points": ("sourced", "MIAC women's hockey policy book", "bylaw 6.1.2 (revised June 2026)"),
        "shootout_points": ("sourced", "MIAC women's hockey policy book", "bylaw 6.1.2 (revised June 2026)"),
        "tiebreak": ("inferred", "MIAC women's hockey policy book",
                     "bylaw 7.2.1.1 (revised June 2026), its first 4 of 10 steps: head-to-head points, regulation wins, "
                     "regulation and overtime wins, then all wins, shootouts included. Its later steps (wins against the top 4, results down "
                     "the table, three goal-differential steps, a random draw) aren't used here. Teams still level are listed by name, and a tie isn't restarted once one team is separated"),
        "format": ("sourced", "MIAC women's hockey policy book", "bylaw 7.2 (revised June 2026)"),
    },
    "MAC": {
        "points": ("sourced", "MAC women's standings", "the 2026-27 standings legend"),
        "shootout_points": ("sourced", "MAC women's standings", "the legend counts a shootout as overtime"),
        "tiebreak": ("inferred", "MAC tie-breaking procedures",
                     "Adapted from the MAC's tie-breaking procedures (all sports). Its first two steps compare won-loss "
                     "records, head-to-head and then against teams from the top of the table down; here both compare "
                     "standings points instead, so an overtime loss counts. Its 3rd step, goal differential among the tied "
                     "teams, is used; its 4th, goal differential against teams from the top down, is left out"),
        "format": ("inferred", None, "checked against the MAC's 2026 field release, whose link isn't recorded"),
    },
    "NESCAC": {
        "points": ("assumed", None, "no published women's legend for wins and overtime; the 1.5 points each for a tie after "
                   "the shootout comes from a school's game recap"),
        "shootout_points": ("inferred", "NESCAC shootouts",
                            "A Wesleyan game recap (January 2026) says a shootout left a team with 1.5 points in the NESCAC "
                            "standings: here both teams get 1.5 and the shootout picks no winner. No NESCAC rule we could "
                            "reach says so"),
        "tiebreak": ("assumed", None, "no link to the NESCAC's rules is recorded"),
        "format": ("inferred", None, "checked against the NESCAC's 2026 releases, whose link isn't recorded: the highest seed "
                   "left after the quarterfinals hosts the semifinals and the final"),
    },
    "NCHA": {
        "points": ("sourced", "NCHA women's standings", "the 2026-27 standings legend"),
        "shootout_points": ("sourced", "NCHA women's standings", "2 for an overtime or shootout win, 1 for an overtime or shootout loss"),
        "tiebreak": ("inferred", "NCHA tiebreaker criteria",
                     "Its 1st step (head-to-head) and the win counts listed under its 2nd (regulation wins, then regulation "
                     "and overtime wins, then shootout wins added). Its later steps (wins against the top four, results "
                     "down the table, three goal-differential steps, a random draw) aren't used here. Teams still level are listed by name, and a tie isn't restarted once one team is separated"),
        "format": ("inferred", None, "checked against the NCHA's 2026 releases, whose link isn't recorded"),
    },
}
AQ_SOURCE = field_rules(ratings.SEASON)["source"]     # which conferences have an automatic bid this season (FIELDS)
AQ_NOTE = field_rules(ratings.SEASON)["note"]         # as league.json's field size says

TIEBREAK_TEXT = {"h2h": "head-to-head points among the tied teams", "h2h_reg": "head-to-head regulation wins",
                 "h2h_regot": "head-to-head regulation and overtime wins", "h2h_wins": "head-to-head wins",
                 "reg": "regulation wins in conference games", "regot": "regulation and overtime wins in conference games",
                 "wins": "wins in conference games", "vs_order": "points against the other teams, from the top of the table down",
                 "gd_tied": "goal differential among the tied teams"}
FORMAT_TEXT = {
    "six_byes2_reseed": "The top 6 make the tournament and seeds 1 and 2 get byes. 3 hosts 6 and 4 hosts 5; then 1 hosts "
                        "the lowest seed left and 2 the other. The final is at the higher seed.",
    "five_byes3": "The top 5 make the tournament and seeds 1-3 get byes. 4 hosts 5; then 1 hosts that winner and 2 hosts 3. "
                  "The final is at the higher seed.",
    "four": "The top 4 make the tournament: 1 hosts 4 and 2 hosts 3. The final is at the higher seed.",
    "eight_one_site": "The top 8 make the tournament. Quarterfinals at the higher seed (1-8, 4-5, 2-7, 3-6); the highest "
                      "seed left hosts the semifinals and the final.",
    "eight_series": "The top 8 make the tournament. Quarterfinals are two-game series at the higher seed (2 points a win, 1 an "
                    "overtime loss; a mini-game if level), then single-game semifinals and final at the higher seed.",
}


def recorded_sources():
    """{name: url} for every source link recorded in the code (RULES and standings.RULES)."""
    return dict(RULES["sources"] + standings.RULES["sources"])


def source_url(name):
    """The recorded link whose name starts with `name`; KeyError if none (a "sourced" rule needs one)."""
    hits = [u for n, u in recorded_sources().items() if n.startswith(name)]
    if len(hits) != 1:
        raise KeyError(f"no single recorded source named {name!r}")
    return hits[0]


def conference_rules(conf):
    """The rules the standings and simulations use for one conference, each labelled with where it
    comes from: [{rule, value, text, status, source, source_url, sources, note}] (sources: every link
    it rests on, the first one also in source and source_url, or [] and null). Conferences without
    rules here (no automatic bid: we have no sourced points, tiebreakers or format for them) get the
    automatic-bid rule and the table's order only."""
    def entry(rule, value, text, status, src, note):
        urls = [source_url(n) for n in ([src] if isinstance(src, str) else src or [])]
        url = urls[0] if urls else None
        if status == "sourced" and not url:
            raise ValueError(f"{conf} {rule}: sourced without a recorded link")
        return {"rule": rule, "value": value, "text": text, "status": status, "source": url, "source_url": url,
                "sources": urls, "note": note}
    aq = conf in AQ_CONFERENCES
    out = []
    if conf in CONF_RULES:
        r, src = CONF_RULES[conf], RULE_SOURCES[conf]
        pw, po, pl, pt = r["points"]
        ot = "overtime or shootout" if r["shootout"] else "overtime"
        tie = f", {pt:g} for a tie" if pt is not None else ""
        out.append(entry("points", {"reg_win": pw, "ot_win": po, "ot_loss": pl, "tie": pt},
                         f"{pw:g} points for a regulation win, {po:g} for an {ot} win, {pl:g} for an {ot} loss{tie}", *src["points"]))
        out.append(entry("shootout_points", r["shootout"],
                         "A tie after overtime goes to a shootout, whose winner gets the extra point" if r["shootout"]
                         else "A tie after overtime stays a tie in the standings", *src["shootout_points"]))
        order = TIEBREAKS.get(conf, DEFAULT_TIEBREAK)
        # the SUNYAC race (standings.rank) ends with a coin flip; the projection's tables use names there
        flip = ", then a coin flip" if standings.MEMBERS and CONF.get(standings.MEMBERS[0]) == conf else ""
        out.append(entry("tiebreak", order, "Teams level on points: " + ", then ".join(TIEBREAK_TEXT[k] for k in order) + flip,
                         *src["tiebreak"]))
        fmt = FORMATS[r["format"]]
        out.append(entry("format", r["format"], FORMAT_TEXT[r["format"]], *src["format"]))
        out.append(entry("playoff_teams", fmt["teams"], f"{fmt['teams']} teams make the tournament",
                         *src.get("playoff_teams", src["format"])))
        out.append(entry("byes", fmt["byes"], f"{fmt['byes']} first-round byes" if fmt["byes"] else "No byes",
                         *src.get("byes", src["format"])))
    else:
        fmt_ = (AQ_FORMATS.get(conf) or {}).get("format") if aq else None
        out.append(entry("order", "record", "Rules not recorded here: teams are listed by conference record (most wins, "
                         "then fewest losses), not by official standings", "assumed", None,
                         "no points system or tiebreaker is recorded for this conference" + (
                             "; the simulations seed its tournament this way too" if fmt_ else
                             ", and no tournament format")))
        if fmt_:
            src = AQ_SOURCES[conf]
            fmt = FORMATS[fmt_]
            out.append(entry("format", fmt_, FORMAT_TEXT[fmt_], "inferred", src, AQ_FORMATS[conf]["verified"]))
            out.append(entry("playoff_teams", fmt["teams"], f"{fmt['teams']} teams make the tournament", "inferred", src,
                             AQ_FORMATS[conf]["verified"]))
            out.append(entry("byes", fmt["byes"], f"{fmt['byes']} first-round byes" if fmt["byes"] else "No byes",
                             "inferred", src, AQ_FORMATS[conf]["verified"]))
    out.append(entry("automatic_bid", aq, "The tournament champion gets an automatic NCAA bid" if aq
                     else "No automatic NCAA bid: its teams can only get in at large", "sourced", AQ_SOURCE, AQ_NOTE))
    return out


RULE_LABEL = {"points": "points", "shootout_points": "shootout points", "tiebreak": "tiebreak", "format": "format"}
# where the tournament formats of AQ_FORMATS come from (names in RULES["sources"])
AQ_SOURCES = {"LEC": "LEC 2026 tournament", "MASCAC": "Rivier: 2026 MASCAC semifinals"}


def rule_labels(conf, rules=None):
    """Short labels for how sure the conference's rules are, for the page header: ["rules not
    recorded"] (no rules of its own recorded here, whether or not the conference publishes any), or
    "<rule> <status>" for each rule that isn't sourced, or ["rules sourced"]. A conference with an
    automatic bid but no recorded points (AQ_FORMATS): ["points not recorded", "format inferred"]."""
    if conf not in CONF_RULES:
        if conf in AQ_CONFERENCES and conf in AQ_FORMATS:
            return ["points not recorded", "format inferred"]
        return ["rules not recorded"]
    rules = rules or conference_rules(conf)
    out = [f"{RULE_LABEL[r['rule']]} {r['status']}" for r in rules if r["rule"] in RULE_LABEL and r["status"] != "sourced"]
    return out or ["rules sourced"]


def bracket_template(fmt):
    """The tournament's games by seed, as conference_tournament plays them. Each round: {round, name,
    host, series, games: [{id, slots: [slot, slot]}]}; a slot is {"seed": n}, {"winner": game id}, or,
    after reseeding, {"lowest_seed_of": [game ids]} / {"highest_seed_of": [game ids]} (of those games'
    winners, the one seeded lowest, i.e. the larger seed number / seeded highest). host: "higher_seed" (the higher seed of each game hosts),
    "highest_seed_left" (the highest seed still in hosts every game of the round) or "semifinal_site"
    (the final is where the semifinals were, even if that host lost its semifinal: NESCAC)."""
    seed = lambda n: {"seed": n}
    win = lambda g: {"winner": g}
    game = lambda gid, a, b: {"id": gid, "slots": [a, b]}
    rnd = lambda k, name, games, host="higher_seed", series=False: {"round": k, "name": name, "host": host, "series": series, "games": games}
    final = lambda k, a, b, host="higher_seed": rnd(k, "final", [game("f", win(a), win(b))], host)
    if fmt == "six_byes2_reseed":
        rounds = [rnd(1, "quarterfinals", [game("q1", seed(3), seed(6)), game("q2", seed(4), seed(5))]),
                  rnd(2, "semifinals", [game("s1", seed(1), {"lowest_seed_of": ["q1", "q2"]}),
                                        game("s2", seed(2), {"highest_seed_of": ["q1", "q2"]})]),
                  final(3, "s1", "s2")]
    elif fmt == "five_byes3":
        rounds = [rnd(1, "first round", [game("r1", seed(4), seed(5))]),
                  rnd(2, "semifinals", [game("s1", seed(1), win("r1")), game("s2", seed(2), seed(3))]),
                  final(3, "s1", "s2")]
    elif fmt == "four":
        rounds = [rnd(1, "semifinals", [game("s1", seed(1), seed(4)), game("s2", seed(2), seed(3))]), final(2, "s1", "s2")]
    elif fmt in ("eight_one_site", "eight_series"):
        q = [game("q1", seed(1), seed(8)), game("q2", seed(4), seed(5)), game("q3", seed(2), seed(7)), game("q4", seed(3), seed(6))]
        one = fmt == "eight_one_site"       # the highest seed left after the quarterfinals hosts the rest
        rounds = [rnd(1, "quarterfinals", q, series=fmt == "eight_series"),
                  rnd(2, "semifinals", [game("s1", win("q1"), win("q2")), game("s2", win("q3"), win("q4"))],
                      "highest_seed_left" if one else "higher_seed"),
                  final(3, "s1", "s2", "semifinal_site" if one else "higher_seed")]
    else:
        raise ValueError(fmt)
    f = FORMATS[fmt]
    return {"format": fmt, "teams": f["teams"], "byes": f["byes"], "reseed": fmt == "six_byes2_reseed", "rounds": rounds}


def season_year(season):
    """The calendar year a season's tournaments are played in ("2026-27" -> 2027)."""
    return int(season[:4]) + 1


def conference_tournament_descriptor(conf, season):
    """The tournament descriptor (docs/data-contracts.md section 7) of a conference with rules, else None."""
    if conf not in CONF_RULES:
        return None
    fmt = CONF_RULES[conf]["format"]
    return {"kind": "conference", "year": season_year(season), "field_size": FORMATS[fmt]["teams"], "byes": FORMATS[fmt]["byes"],
            "host": "highest_seed_left" if fmt == "eight_one_site" else "higher_seed", "format": fmt}


def popcount(x):
    """Set bits in an int (int.bit_count needs Python 3.10; the Mac runs 3.9)."""
    return bin(x).count("1")


class SimCounts:
    """The simulations, one byte per simulation for each team and each remaining game, so that "in how
    many simulations did A and B both happen" is one AND of two bit masks and one popcount. That makes
    what_matters for every team one pass per game instead of one pass over every simulation per game
    per team.

    field / aq / seed / wins: {team: bytearray(sims)}: made the NCAA field (1/0), won the automatic
    bid (1/0), conference finish (1 = first; 0 = not ranked: outside the AQ conferences), wins in the
    remaining games. results[i][s]: game i of `todo` in simulation s (0 home win, 1 tie, 2 away win)."""

    def __init__(self, todo, sims):
        self.todo, self.n = todo, sims
        self.field, self.aq, self.seed, self.wins = ({t: bytearray(sims) for t in TEAMS} for _ in range(4))
        self.results = [bytearray(sims) for _ in todo]
        self._masks = {}

    def team(self, t):
        """Room for a team outside the league table (a test's made-up name)."""
        for d in (self.field, self.aq, self.seed, self.wins):
            d.setdefault(t, bytearray(self.n))

    def add(self, s, sim_games):
        """Simulation s's results of the remaining games (in `todo` order), and each team's wins in them."""
        res, wins = self.results, self.wins
        for i, g in enumerate(sim_games):
            h, a = g["gh"], g["ga"]
            if h > a:
                w = wins.get(g["home"])
                if w is not None:
                    w[s] += 1
            elif a > h:
                res[i][s] = 2
                w = wins.get(g["away"])
                if w is not None:
                    w[s] += 1
            else:
                res[i][s] = 1

    def mask(self, values, v, key=None):
        """Bit mask of the simulations where values[s] == v (cached under key)."""
        if key is not None and key in self._masks:
            return self._masks[key]
        m = int(bytes(values).translate(_EQ[v]), 2) if self.n else 0
        if key is not None:
            self._masks[key] = m
        return m

    def game(self, i):
        """{result: mask} for game i, only results that happen in some simulation."""
        k = ("g", i)
        if k not in self._masks:
            col = bytes(self.results[i])
            self._masks[k] = {r: self.mask(col, r) for r in (0, 1, 2) if r in col}
        return self._masks[k]

    def matters(self, team, today, days=21, show=8, byes=2, key="top2"):
        """How the rest of the season moves one team's chances, from the simulations themselves.

        Key games: each remaining game in the next `days` days, split by its result; the swing is the
        gap in the team's NCAA chance (and its chance of a conference bye: finishing in the top `byes`)
        between the best and worst result. What-ifs: the team's NCAA chance by where it finishes in the
        conference, and by how many of its remaining games it wins. byes None or 0 (no rules, or a format
        without byes): the bye chances are null. key: the bye chance's name ("top2" in season.json, where
        the app has always read it; "bye" in data/matters). show: how many key games (None: all)."""
        from datetime import date as _d, timedelta
        n, todo = self.n, self.todo
        if not n:
            return None
        self.team(team)
        F = self.mask(self.field[team], 1, ("field", team))
        T = None
        if byes:
            seeds = bytes(self.seed[team])
            T = 0
            for k in range(1, byes + 1):
                T |= self.mask(seeds, k)
        AQ = self.mask(self.aq[team], 1, ("aq", team))
        horizon = (_d.fromisoformat(today) + timedelta(days=days)).isoformat()
        base = {"field": popcount(F) / n, key: popcount(T) / n if T is not None else None}

        def split(i):
            """{result: [simulations, of them in the field, of them with a bye]} for game i."""
            return {r: [popcount(M), popcount(M & F), popcount(M & T) if T is not None else None]
                    for r, M in self.game(i).items()}
        ratio = lambda a, c: round(a / c, 3) if a is not None else None

        def gap(a, na, b_, nb):
            """(difference, significant?) between two shares a/na and b_/nb: only differences well beyond
            simulation noise count (3.5 standard errors: about 150 games get tested, so a looser bar
            lets flukes through)."""
            if a is None or not na or not nb:
                return 0, False
            pa, pb = a / na, b_ / nb
            se = math.sqrt(max(pa * (1 - pa), 1e-4) / na + max(pb * (1 - pb), 1e-4) / nb)
            return abs(pa - pb), abs(pa - pb) > 3.5 * se

        def sure(by):
            """Whether a home win and an away win really differ for the team (its NCAA chance or its bye
            chance), however small the difference: the gap test above, on the simulations themselves."""
            if 0 not in by or 2 not in by:
                return False
            (n1, f1, t1), (n2, f2, t2) = by[0], by[2]
            return bool(gap(f1, n1, f2, n2)[1] or gap(t1, n1, t2, n2)[1])
        games = []
        for i, g in enumerate(todo):
            if g["date"] > horizon:
                continue
            own = team in (g["home"], g["away"])
            by = split(i)
            rows = {r: {"chance": c / n, "field": ratio(fl, c), key: ratio(t2, c)} for r, (c, fl, t2) in by.items() if c >= 0.03 * n}
            if 0 not in by or 2 not in by or by[0][0] < 0.08 * n or by[2][0] < 0.08 * n:
                continue
            # home win vs away win, and only differences well beyond simulation noise (gap above)
            (n1, f1, t1), (n2, f2, t2) = by[0], by[2]
            (sw_f, ok_f), (sw_t, ok_t) = gap(f1, n1, f2, n2), gap(t1, n1, t2, n2)
            swing = max(sw_f if ok_f else 0, sw_t if ok_t else 0)
            if not own and swing < 0.03:
                continue
            name = {0: g["home"], 1: "tie", 2: g["away"]}
            games.append({"date": g["date"], "home": g["home"], "away": g["away"], "own": own, "conf": bool(g.get("conf")),
                          "swing": round(swing if not own else max(sw_f, sw_t), 3),
                          "if": [dict(result=name[r], **{k: v[k] for k in ("field", key)}, chance=round(v["chance"], 3))
                                 for r, v in sorted(rows.items())]})
        games.sort(key=lambda x: (-x["swing"], x["date"]))
        # every game in the next 3 days, effects and all (small ones flagged), so the app can follow
        # tonight's games live and combine them into the team's chances as they stand. "sure": a home win
        # and an away win move the team's NCAA or bye chance by more than simulation noise (the 3.5-SE gap
        # test), however small the move, so the app can tell a small real effect from noise
        soon_to = (_d.fromisoformat(today) + timedelta(days=3)).isoformat()
        soon = []
        for i, g in enumerate(todo):
            if g["date"] > soon_to:
                continue
            by = split(i)
            name = {0: g["home"], 1: "tie", 2: g["away"]}
            # a rare result rests on few simulations, so its effect is mostly noise: pull it toward the
            # average in proportion (weight c / (c + 400) simulations)
            own = team in (g["home"], g["away"])
            shrink = (lambda v, c, b: v) if own else (lambda v, c, b: b + (v - b) * c / (c + 400))   # own games: well measured
            rows = [{"result": name[r], "chance": round(c / n, 4), "field": round(shrink(fl / c, c, base["field"]), 4),
                     key: round(shrink(t2 / c, c, base[key]), 4) if t2 is not None else None}
                    for r, (c, fl, t2) in sorted(by.items())]
            big = next((x for x in games if x["date"] == g["date"] and x["home"] == g["home"] and x["away"] == g["away"]), None)
            spread_f = max(r["field"] for r in rows) - min(r["field"] for r in rows)
            soon.append({"date": g["date"], "home": g["home"], "away": g["away"], "own": own, "conf": bool(g.get("conf")),
                         "neutral": bool(g.get("neutral")), "clear": bool(big) or own,
                         "swing": big["swing"] if big else round(spread_f, 3), "sure": sure(by), "if": rows})
        soon.sort(key=lambda x: (x["date"], -x["clear"], -x["swing"]))
        seeds = bytes(self.seed[team])
        by_finish = []
        for k in sorted(set(seeds) - {0}):
            M = self.mask(seeds, k)
            c = popcount(M)
            if c >= 0.01 * n:
                by_finish.append({"seed": k, "chance": round(c / n, 3), "field": round(popcount(M & F) / c, 3),
                                  "aq": round(popcount(M & AQ) / c, 3)})
        wins = bytes(self.wins[team])
        by_wins = []
        for w in sorted(set(wins)):
            M = self.mask(wins, w)
            c = popcount(M)
            if c >= 0.01 * n:
                by_wins.append({"wins": w, "chance": round(c / n, 3), "field": round(popcount(M & F) / c, 3)})
        left = sum(1 for g in todo if team in (g["home"], g["away"]))
        return {"team": team, "base": {k: round(v, 4) if v is not None else None for k, v in base.items()},
                "games": games if show is None else games[:show], "days": days, "soon": soon,
                "by_finish": by_finish, "by_wins": by_wins, "games_left": left}


# byte value v -> "1", every other byte -> "0" (SimCounts.mask reads the result as a binary number)
_EQ = [bytes(49 if i == v else 48 for i in range(256)) for v in range(256)]


def what_matters(todo, outcomes, focus, today, days=21, show=8, byes=2):
    """SimCounts.matters for simulations given as a list of (each remaining game's result as bytes,
    {"field": bool, "aq": bool, "seed": conference finish or None, "wins": int}) for one team."""
    c = SimCounts(todo, len(outcomes))
    c.team(focus)
    for s, (res, f) in enumerate(outcomes):
        for i, r in enumerate(res):
            c.results[i][s] = r
        c.field[focus][s], c.aq[focus][s] = bool(f["field"]), bool(f["aq"])
        c.seed[focus][s], c.wins[focus][s] = f["seed"] or 0, f["wins"]
    return c.matters(focus, today, days=days, show=show, byes=byes)


# a past season's games: the frozen file the backtests use (data/ncaa-fixtures/<season>.json) plus the games
# it lacks that the schools' own pages show (fixtures/ncaa/<season>-added.json: 39 for 2025-26, among them
# Colby at Middlebury on Mar. 7 and the Middlebury-Williams series)
PAST_GAMES = os.path.join(HERE, "data", "ncaa-fixtures", "{season}.json")
PAST_ADDED = os.path.join(HERE, "fixtures", "ncaa", "{season}-added.json")
# the real fields (NCAA selections) of past seasons
REAL_FIELDS = {"2025-26": {"aq": {"Endicott", "Wilkes", "Saint Benedict", "Amherst", "Plattsburgh", "Elmira", "Adrian"},
                           "at_large": {"Augsburg", "Hamline", "Nazareth", "Norwich", "Williams", "Wisconsin-River Falls"},
                           "selection": "2026-03-08"}}


def past_games(season):
    """Every game of a past season we have (the frozen file plus the games it lacks), one copy each."""
    with open(PAST_GAMES.format(season=season)) as f:
        out = json.load(f)
    added = PAST_ADDED.format(season=season)
    if os.path.exists(added):
        seen = {(g["date"], frozenset((g["home"], g["away"]))) for g in out}
        with open(added) as f:
            out += [g for g in json.load(f) if (g["date"], frozenset((g["home"], g["away"]))) not in seen]
    return sorted(out, key=lambda g: g["date"])


def check(season="2025-26", played=None):
    """NPI at selection time vs the real at-large picks (2026: Augsburg, Hamline, Nazareth, Norwich,
    Williams, UW-River Falls; automatic: Endicott, Wilkes, Saint Benedict, Amherst, Plattsburgh,
    Elmira, Adrian), from past_games (or `played`, e.g. season_games' crawl of the schools' pages)."""
    F = REAL_FIELDS[season]
    played = past_games(season) if played is None else played
    v = npi([g for g in played if g["date"] <= F["selection"]])
    order = [t for t in sorted(v, key=lambda t: -v[t]) if t not in F["aq"]]
    n = len(F["at_large"])
    pick = order[:n]
    return {"season": season, "picked": pick, "real": sorted(F["at_large"]), "matched": len(set(pick) & F["at_large"]),
            "npi": {t: round(v[t], 2) for t in order[:n + 2]}}


def check_sentence(c):
    """The NCAA page's "Checked" line for check()'s result: what it picked, and how close the last place was."""
    real, pick = set(c["real"]), c["picked"]
    n = len(real)
    if c["matched"] == n:
        last = pick[-1]
        nxt = next(t for t in c["npi"] if t not in pick)
        return (f"Last season at selection time its rules pick all {n} real at-large teams, though only just: "
                f"{last} {c['npi'][last]:.2f} NPI, {nxt} {c['npi'][nxt]:.2f}.")
    extra = [t for t in pick if t not in real]
    miss = sorted(real - set(pick))
    return (f"Last season at selection time it picks {c['matched']} of the {n} real at-large teams "
            f"({' and '.join(extra)} instead of {' and '.join(miss)}).")


def build(R=None, per_team=False):
    """This season's projection (season.json `ncaa`); per_team: plus "matters" and "races" (simulate)."""
    R = R or json.load(open(ratings.OUT))
    played, remaining = season_games(ratings.SEASON)
    out = simulate(played, remaining, R, per_team=per_team)
    return disclose_gaps(out, GAPS)


def disclose_gaps(out, gaps):
    """The projection with its schedule gaps said (schedule_gaps): the approximation line on the NCAA page, the
    gaps themselves ("schedule_gaps": {conference: {"missing", "games", "exact", "withheld", "teams": {team:
    {"missing", "text"}}, "text"}}), and no automatic-bid chance (aq null) for the teams of a conference whose gap is too big to
    trust one (GAP_WITHHOLD)."""
    out["rules"] = dict(RULES, checks=rules_checks(), approximations=RULES["approximations"] + [gaps_approximation(gaps)])
    out["schedule_gaps"] = {c: {"missing": g["missing"], "games": g["games"], "exact": g["exact"], "withheld": g["withheld"],
                                "teams": {t: {"missing": n, "text": gap_sentence(c, g, t)} for t, n in g["teams"].items()},
                                "text": gap_sentence(c, g)} for c, g in gaps.items()}
    held = {c for c, g in gaps.items() if g["withheld"]}
    for r in out.get("table", []):
        if r["conf"] in held:
            r["aq"] = None
    for c in held:
        (out.get("conference_champions") or {}).pop(c, None)
    return out


def rules_checks():
    """The NCAA page's "Checked" lines; the at-large one is worked out from check(), never written by hand."""
    return ["Reproduces the NCAA's first published D3 women's NPI table (Feb. 2025) within 0.7 points on average "
            "(Middlebury, Augsburg, Gustavus, UW-River Falls in its top 7).",
            check_sentence(check("2025-26"))]


if __name__ == "__main__":
    if "--check" in sys.argv:          # --check 2025-26 [--crawl: from the schools' pages today, not past_games]
        season = sys.argv[sys.argv.index("--check") + 1]
        c = check(season, season_games(season, sites=json.load(open(SITES)))[0] if "--crawl" in sys.argv else None)
        print(c)
        print(check_sentence(c))
        sys.exit()
    if "--sites" in sys.argv:
        discover_sites()
        sys.exit()
    out = build()
    print(f"{out['games_played']} games played, {out['games_left']} left, {out['sims']} simulations")
    print(f"{'team':24s} {'NPI':>6s} {'proj':>6s} {'field':>6s} {'AQ':>5s} {'large':>6s} {'bye':>5s} {'semis':>6s} {'champ':>6s}")
    for r in out["table"][:24]:
        print(f"{r['team']:24s} {r['npi_now']:6.2f} {r['npi_proj']:6.2f} {r['field']:6.0%} {r['aq']:5.0%} {r['at_large']:6.0%} "
              f"{r['bye']:5.0%} {r['semis']:6.0%} {r['champion']:6.0%}")
    b = out["bracket"]
    print("seeds:", [(s["seed"], s["team"]) for s in b["seeds"]])
    for g in b["first_round"]:
        print(f"  {g['away']} at {g['home']} ({g['home_win']:.0%})")
    print("first four out:", b["first_out"])
    c = next(r for r in out["table"] if r["team"] == focus.TEAM)
    print("Cortland:", c)
