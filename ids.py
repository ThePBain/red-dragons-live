#!/usr/bin/env python3
"""Team ids: the committed registry, registry/d3-womens-hockey/teams.json, read in one place.

Every team has a frozen id (its slug as of Dec 3, 2026: "cortland", "buffalo-state", "king-s"). Ids are
in URLs, saved follows, push subscriptions and file names, so one never changes, even if the team's
name or the pipeline's canonical name does (docs/data-contracts.md section 1).

Names are matched EXACTLY, never by prefix: a name is a team's id, its canonical name (the pipeline's
key, ratings.canon), its display name, or, after norm(), one of its aliases. "Colby-Sawyer" is not
Colby, "Worcester Polytechnic" is not Worcester State, "Buffalo" is not Buffalo State, "Connecticut"
(UConn) is not Connecticut College. Anything else is None: not a team in the league.

  python3 ids.py "SUNY Cortland" "Colby-Sawyer"     # what a name matches
  python3 ids.py --draft > /tmp/teams.json          # a fresh draft from today's sources, to review by hand
"""
import html
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
import league  # noqa: E402
_L = league.current()               # read once, here (registry/<league>/league.json)
LEAGUE = _L.id
SPORT = _L.sport
REGISTRY = os.path.join(HERE, "registry", LEAGUE, "teams.json")

_cache = {}


def load(path=None):
    """The registry: {"league", "sport", "season", "teams": [entry, ...]} (read once per path)."""
    path = path or REGISTRY
    if path not in _cache:
        with open(path, encoding="utf-8") as f:
            reg = json.load(f)
        ids, names, aliases, canon = {}, {}, {}, {}
        for t in reg["teams"]:
            ids[t["id"]] = t
            canon[t["canon"]] = t["id"]
            for n in (t["id"], t["canon"], t["name"]):
                names[n] = t["id"]
            for a in t["aliases"] + [t["canon"], t["name"]]:
                aliases[norm(a)] = t["id"]
        _cache[path] = (reg, ids, names, aliases, canon)
    return _cache[path][0]


def _tables(path=None):
    load(path)
    return _cache[path or REGISTRY]


# rankings and poll marks in front of a name: "#3", "#13/14", "# 9/9", "No. 4", "(No. 3)", "RV", "RV / NR", "(RV)"
_RANK = re.compile(r"^\s*(?:\(\s*(?:rv|nr|no\.?\s*\d+|#\s*\d+)\s*\)|#\s*(?:rv|nr|\d+)?|no\s*\.?\s*\d+|rv|nr)"
                   r"(?:\s*/\s*#?\s*(?:rv|nr|\d+))*\s*", re.I)


def norm(name):
    """A name as aliases are written: lower case, ranking marks dropped, every run of punctuation or
    spaces one space, "and" and "&" dropped ("#13/14 Plattsburgh St." -> "plattsburgh st", "King's College
    (Pa.)" -> "king s college pa", "Johnson & Wales" -> "johnson wales"). Nothing else is dropped, so "Connecticut College" and "Connecticut" stay
    different names."""
    n = html.unescape(name or "").strip()
    prev = None
    while prev != n:                     # "RV / No. 15 Bowdoin": more than one mark
        prev, n = n, _RANK.sub("", n, count=1).lstrip("/ ")
    n = re.sub(r"[^a-z0-9]+", " ", n.lower().replace("&", " "))
    return re.sub(r"\s+", " ", re.sub(r"\band\b", " ", n)).strip()     # "Johnson & Wales" = "Johnson and Wales"


def id_of(name, path=None):
    """The team id for a name, or None. Exact: an id, a canonical or display name, or an alias."""
    if not name:
        return None
    names, aliases = _tables(path)[2:4]
    return names.get(name) or aliases.get(norm(name))


def entry(team_id, path=None):
    """The registry entry for an id (KeyError if there's none)."""
    return _tables(path)[1][team_id]


def canon_of(team_id, path=None):
    """The pipeline's canonical name for an id (ratings.json and season.json keys)."""
    return entry(team_id, path)["canon"]


def all_ids(path=None):
    return [t["id"] for t in load(path)["teams"]]


def by_canon(path=None):
    """{canonical name: id} for every team (the same dict every call: don't change it)."""
    return _tables(path)[4]


# ------------------------------------------------------------------ drafting the registry (by hand)

# names that read like a team's alias but are another school: never aliases
NOT_ALIASES = {"buffalo", "university at buffalo", "worcester", "worcester polytechnic", "wpi", "connecticut",
               "uconn", "conn", "university of connecticut", "colby sawyer", "hobart", "boston", "concordia",
               "new england eagles"}
# names schools use that ratings.canon doesn't place (seen on schedule pages, Dec 2026), NCAA.com's
# scoreboard names (data/ncaa-days.json: "Trinity (CT)", "King's (PA)"), box-score captions ("Of Dubuque"),
# and the SUNY-prefixed, official and former names of each school ("SUNY Oswego", "Buffalo State
# University", "Utica College", "Castleton University", "St. John Fisher College"). All exact names: a
# new spelling is a new alias here, never a looser match.
EXTRA_ALIASES = {
    "Concordia Wisconsin": ["Concordia University (Wis.)", "Concordia Univ. Wisconsin", "Concordia (WI)"],
    "Concordia Moorhead": ["Concordia College (Minn.)", "Concordia (MN)"],
    "Mass Liberal Arts": ["Massachusetts College of Liberal Arts"],
    "Dubuque": ["Univ. of Dubuque", "Of Dubuque"],
    # SUNYAC: "SUNY <school>", "<school> State", the State University of New York's long forms
    "Oswego": ["SUNY Oswego", "SUNY Oswego State", "State University of New York at Oswego"],
    "Buffalo State": ["SUNY Buffalo State", "SUNY Buffalo State University", "Buffalo State University",
                      "Buffalo State College", "SUNY Buffalo St."],
    "Plattsburgh": ["SUNY Plattsburgh", "SUNY Plattsburgh State", "Plattsburgh State University",
                    "State University of New York at Plattsburgh"],
    "Cortland": ["SUNY Cortland", "Cortland State", "Cortland St.", "State University of New York at Cortland",
                 "State University of New York College at Cortland"],
    "Potsdam": ["SUNY Potsdam", "Potsdam State", "Potsdam St.", "State University of New York at Potsdam"],
    "Morrisville": ["SUNY Morrisville", "Morrisville State", "Morrisville State College", "SUNY Morrisville State"],
    "Canton": ["SUNY Canton", "State University of New York at Canton"],
    "William Smith": ["Hobart & William Smith Colleges", "William Smith Colleges"],
    # former names
    "Vermont St Castleton": ["Castleton University", "Castleton State", "Castleton State College",
                             "Vermont State University-Castleton"],
    "Utica": ["Utica College"],
    "St. John Fisher": ["St. John Fisher College", "Saint John Fisher", "Saint John Fisher College",
                        "Saint John Fisher University"],
    "Augsburg": ["Augsburg College"],
    "Neumann": ["Neumann College"],
    # a state in brackets, as NCAA.com and USCHO write them
    "Trinity": ["Trinity (Conn.)", "Trinity (CT)", "Trinity College (CT)", "Trinity College (Connecticut)",
                "Trinity College Hartford"],
    "Wesleyan": ["Wesleyan (CT)", "Wesleyan (Conn.)", "Wesleyan University (CT)", "Wesleyan University (Conn.)"],
    "Hamilton": ["Hamilton (NY)", "Hamilton College (NY)", "Hamilton College (N.Y.)"],
    "Bethel": ["Bethel (MN)", "Bethel (Minn.)", "Bethel University (MN)", "Bethel University (Minn.)"],
    "Marian": ["Marian (WI)", "Marian (Wis.)", "Marian University (WI)", "Marian University (Wis.)",
               "Marian University Wisconsin"],
    "King's": ["King's (PA)", "King's (Pa.)", "King's College (PA)", "Kings College", "Kings College (Pa.)"],
    "Saint Mary's": ["Saint Mary's (MN)", "Saint Mary's (Minn.)", "St. Mary's (MN)", "St. Mary's (Minn.)",
                     "Saint Mary's University of Minnesota", "St. Mary's University of Minnesota"],
    "Jwu": ["Johnson & Wales University (Providence)", "Johnson & Wales University-Providence",
            "Johnson & Wales (RI)", "Johnson & Wales University (R.I.)"],
    "St. Catherine": ["Saint Catherine University"],
    "St. Scholastica": ["College of Saint Scholastica"],
    # varsity from 2026-27
    "Westconn": ["Western Connecticut State University", "Western Conn. St.", "WestConn", "Western Connecticut"],
    "Saint Joseph": ["Saint Joseph (CT)", "Saint Joseph (Conn.)", "University of Saint Joseph", "University of Saint Joseph (Conn.)"],
    "Roger Williams": ["Roger Williams University"],
    "Hiram": ["Hiram College"],
}
# raw names that aren't one team: neutral-site pairings, event labels, game notes
_NOT_A_NAME = re.compile(r"\bvs\b|\bor\b|/|\[|\bexh|exhibition|scrimmage|round|semifinal|quarterfinal|final|championship|"
                         r"tournament|playoff|senior day|\bgame\b|\bncaa\b|\buscho\b|^lec\b|\bsunyac\b|\bmiac\b|\bwiac\b|\bncha\b|"
                         r"\buchc\b|\bnescac\b|\bmascac\b|\bcne\b", re.I)


def observed_names():
    """{raw name: count} from what the pipeline has read: saved schedule pages (data/cache), converted
    box scores (data/pbp*), and box-score captions (data/boxscores*.json)."""
    import glob
    import ncaa
    import ratings
    seen = {}

    def add(n):
        n = re.sub(r"\s+", " ", (n or "").strip())
        if n:
            seen[n] = seen.get(n, 0) + 1
    for p in glob.glob(os.path.join(HERE, "data", "cache", "sched-*.html")):
        with open(p, encoding="utf-8", errors="replace") as f:
            page = f.read()
        for seg in ncaa.rows(page):
            m = re.search(r"opponent-name[^>]*>(.*?)</div>", seg, re.S)
            if m:
                add(ratings.clean(re.sub(r"<span[^>]*>\s*#?[\d/ ]*\s*</span>", "", m.group(1))))
    for d in glob.glob(os.path.join(HERE, "data", "pbp*")):
        for p in glob.glob(os.path.join(d, "*.json")):
            try:
                with open(p) as f:
                    g = json.load(f)["Game"]
                for s in ("HomeTeam", "VisitingTeam"):
                    add(g[s]["Name"])
            except (OSError, ValueError, KeyError, TypeError):
                continue
    for p in glob.glob(os.path.join(HERE, "data", "boxscores*.json")):
        try:
            with open(p) as f:
                games = json.load(f)["games"]
        except (OSError, ValueError, KeyError):
            continue
        for g in games.values():
            for n in g.get("names") or []:
                add(n)
    return seen


def _free_code(counts, old):
    """A new team's abbreviation: the code its box scores use most that no team in the registry has yet
    ("short" is one per team: two teams under one code can't be told apart on screen). Where two teams
    shared one (Dec 4, 2026), the one box scores call that more often kept it and the other got its next
    most-used code: Anna Maria AMC 15 / Albertus Magnus 10 (then ALB 8); Concordia (Minn.) and Connecticut
    College CON 32 each (Concordia then CC 13); Hamline HAM 51 / Hamilton 41 (Hamline then HU 6); Trine TRI
    62 / Trinity 26 (then TC 13); Wilkes WIL 56 / Williams 17 (then WC 4), counted in data/pbp*."""
    taken = {t.get("short") for t in old.values()}
    return next((c for c, _ in counts.most_common() if c not in taken), None)


def draft():
    """A registry built from today's sources (ncaa.CONFERENCES, teams.DISPLAY, data/d3-sites.json,
    ratings.ALIASES, the names the pipeline has seen, the feeds' team codes, focus.json), with the
    ids of the committed registry kept as they are. For review by hand, never written by a build."""
    import glob
    import focus
    import ncaa
    import ratings
    import teams
    from collections import Counter, defaultdict
    with open(os.path.join(HERE, "data", "d3-sites.json")) as f:
        sites = json.load(f)
    try:
        old = {t["canon"]: t for t in load()["teams"]}
    except (OSError, ValueError):
        old = {}
    aliases = defaultdict(set)
    for key, team in ratings.ALIASES.items():
        aliases[team].add(norm(key))
    for team, names in EXTRA_ALIASES.items():
        aliases[team].update(norm(n) for n in names)
    for raw in observed_names():
        team = ratings.canon(raw)
        if team in ncaa.CONF and not _NOT_A_NAME.search(raw):
            aliases[team].add(norm(raw))
    codes = defaultdict(Counter)
    for d in glob.glob(os.path.join(HERE, "data", "pbp*")):
        for p in glob.glob(os.path.join(d, "*.json")):
            try:
                with open(p) as f:
                    g = json.load(f)["Game"]
                for s in ("HomeTeam", "VisitingTeam"):
                    code = (g[s].get("Id") or "").strip()
                    if re.fullmatch(r"[A-Z]{2,4}", code):
                        codes[ratings.canon(g[s]["Name"])][code] += 1
            except (OSError, ValueError, KeyError, TypeError):
                continue
    out = []
    for team in ncaa.TEAMS:
        tid = old[team]["id"] if team in old else re.sub(r"[^a-z0-9]+", "-", team.lower()).strip("-")
        al = {a for a in aliases[team] | {norm(team), norm(teams.DISPLAY.get(team, team))} if a and a not in NOT_ALIASES}
        focus_team = team == focus.TEAM
        out.append({"id": tid, "canon": team, "name": teams.DISPLAY.get(team, team),
                    "short": focus.SHORT if focus_team else (old[team].get("short") if old.get(team, {}).get("short") else
                                                             _free_code(codes[team], old)),
                    "nickname": focus.NICKNAME if focus_team else None,
                    "conference": ncaa.CONF[team],
                    "site": sites.get(team) or (focus.SITE if focus_team else None),
                    "live_host": None, "color": None, "aliases": sorted(al)})
    out.sort(key=lambda t: t["id"])
    taken = {}
    for t in out:                       # an alias that names two teams would make matching ambiguous
        for a in t["aliases"]:
            if a in taken:
                raise ValueError(f"alias {a!r} names both {taken[a]} and {t['id']}")
            taken[a] = t["id"]
    return {"league": LEAGUE, "sport": SPORT, "season": ratings.SEASON, "teams": out}


def dumps(reg):
    """The registry's file format: one team per block, stable order, so a change is a small diff."""
    return json.dumps(reg, indent=1, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    sys.path.insert(0, HERE)
    if sys.argv[1:] == ["--draft"]:
        sys.stdout.write(dumps(draft()))
    else:
        for n in sys.argv[1:]:
            print(f"{n!r}: {id_of(n)}")
