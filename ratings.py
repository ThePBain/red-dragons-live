#!/usr/bin/env python3
"""Team ratings from real results, for the live odds model.

1. Crawl: Cortland's and every opponent's Sidearm schedule page -> each played game's box
   score -> final score and shots for both teams. Box scores are cached (they never change).
2. Fit: goals ~ Poisson(exp(base + attack[team] - defence[opp] + home)), the standard
   hockey/soccer rating model, with a pull toward average so a team with three games isn't
   rated off three games. The same model on shots gives shot-based ratings; the two are
   blended with a weight picked by how well each predicts games it hasn't seen.
3. Write ratings.json: every team's expected goals for/against per 60 on neutral ice, home
   edge, and the backtest.

  python3 ratings.py crawl      # fetch new box scores (polite: cached, ~1 request/s)
  python3 ratings.py fit        # fit + backtest + write ratings.json
Stdlib only.
"""
import html
import json
import math
import os
import re
import sys
import time
import urllib.request
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
import league  # noqa: E402
import paths  # noqa: E402
_L = league.current()           # read once, here: the code reads the names below (registry/<league>/league.json)
CACHE = paths.repo_data(HERE, "boxscores.json", league=_L)
OUT = paths.repo_data(HERE, "ratings.json", league=_L)
def season_for(d=None):
    """The hockey season a date belongs to: it turns over on August 1 ('2026-27')."""
    d = d or date.today()
    y = d.year if d.month >= 8 else d.year - 1
    return f"{y}-{(y + 1) % 100:02d}"


def prev_season(s):
    y = int(s[:4]) - 1
    return f"{y}-{(y + 1) % 100:02d}"


# RDL_SEASON can pin a season ("2025-26"); the alert job uses the same name for a file path, so only
# a season-shaped value counts
SEASON = os.environ.get("RDL_SEASON", "") if re.fullmatch(r"\d{4}-\d{2}", os.environ.get("RDL_SEASON", "")) else season_for()
UA = {"User-Agent": "Mozilla/5.0 (Macintosh) rink-tracker/0.1"}
import focus  # noqa: E402
CORTLAND_SITE = focus.SITE      # the focus team's site (focus.json)
# whether the league has a build team (league.json build_team, DESIGN 12.2): D3 women's does, focus.json's team (read when
# used, build_team()), whose schedule seeds the crawl; no other league has one: its crawl starts from every registry
# team's site instead (registry_sites)
HAS_BUILD_TEAM = bool(_L.build_team)


def build_team():
    """The build team now: focus.TEAM in a league that has one (HAS_BUILD_TEAM), else None."""
    return focus.TEAM if HAS_BUILD_TEAM else None

PATHS = tuple(_L.schedule_paths)     # tried in order; a path's place is part of its cached page's name
# conference and NCAA sites linked from schedule pages, not schools (opponent_sites)
SKIP_HOSTS = tuple(_L.crawl_skip_hosts)


def get(url, tries=3):
    """A page, politely: if the site is busy or briefly failing (429, 5xx, timeouts), wait and try
    again (honouring Retry-After); a page that doesn't exist (404 etc.) fails at once."""
    import urllib.error
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or k == tries - 1:
                raise
            wait = e.headers.get("Retry-After") if e.headers else None
            time.sleep(min(30, float(wait)) if wait and str(wait).isdigit() else 2 * 3 ** k)
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if k == tries - 1:
                raise
            time.sleep(2 * 3 ** k)


# A game a school marks as an exhibition or scrimmage isn't a result. Schools spell it out
# ("(Exhibition)") or shorten it (Potsdam: "Canton (EXH)").
EXHIBITION = re.compile(r"exhibition|\bexh\b|\bscrimmage\b", re.I)


def is_exhibition(text):
    return bool(EXHIBITION.search(text or ""))

_LI = re.compile(r"<(/?)li\b", re.I)


def schedule_rows(page, start=r'<li[^>]*class="[^"]*sidearm-schedule-game '):
    """Each game's own <li>...</li> on a Sidearm schedule page (nested link lists included), and nothing
    after it. Cutting at the next row's start instead let the last row run on to the end of the page,
    where the page's own "Live Postponed Cancelled Final" labels made the season's last game look
    called off."""
    out = []
    for m in re.finditer(start, page):
        depth, end = 0, len(page)
        for t in _LI.finditer(page, m.start()):
            depth += -1 if t.group(1) else 1
            if depth == 0:
                end = page.find(">", t.end()) + 1
                break
        out.append(page[m.start():end])
    return out


def clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


# ---------------------------------------------------------------- team names

ALIASES = {
    "mass boston": "Umass Boston", "vermont st castle": "Vermont St Castleton",   # cut-off box-score captions
    "hws": "William Smith", "william smith": "William Smith", "hobart william smith": "William Smith",
    "hobart and william smith": "William Smith", "hobart and william smith colleges": "William Smith",
    "plattsburgh": "Plattsburgh", "potsdam": "Potsdam", "canton": "Canton", "oswego": "Oswego",
    "buffalo": "Buffalo State", "buffalo st": "Buffalo State", "morrisville": "Morrisville",
    "cortland": "Cortland", "utica": "Utica", "elmira": "Elmira", "nazareth": "Nazareth",
    "manhattanville": "Manhattanville", "albertus magnus": "Albertus Magnus", "alvernia": "Alvernia",
    "hamilton": "Hamilton", "williams": "Williams", "st john fisher": "St. John Fisher",
    "sjfc": "St. John Fisher", "chatham": "Chatham", "hilbert": "Hilbert", "curry": "Curry",
    "suffolk": "Suffolk", "neumann": "Neumann", "wilkes": "Wilkes", "king s": "King's",
    "of new england": "New England", "u new england": "New England", "new england": "New England",
    "une": "New England", "norwich": "Norwich", "middlebury": "Middlebury",
}

# the rest of Division III (names as schedule pages and box scores write them)
ALIASES.update({
    # Western Connecticut State (varsity from 2026-27): NCAA.com writes "WestConn", Keene State "Western Connecticut"
    "westconn": "Westconn", "western connecticut": "Westconn", "western conn st": "Westconn", "western connecticut st": "Westconn", "wcsu": "Westconn",
    "johnson wales": "Jwu", "johnson and wales": "Jwu", "jwu": "Jwu", "johnson wales providence": "Jwu",
    "western new england": "Western New Eng", "wne": "Western New Eng", "western new eng": "Western New Eng",
    "connecticut": "Connecticut Col", "conn": "Connecticut Col", "conn col": "Connecticut Col",
    "connecticut col": "Connecticut Col",
    "keene": "Keene St", "plymouth": "Plymouth St", "umass boston": "Umass Boston", "massachusetts boston": "Umass Boston",
    "southern maine": "Southern Maine", "southern me": "Southern Maine", "usm": "Southern Maine",
    "vermont st castleton": "Vermont St Castleton", "vtsu castleton": "Vermont St Castleton",
    "castleton": "Vermont St Castleton", "vermont castleton": "Vermont St Castleton",
    "new england college": "New England College", "nec": "New England College",
    "anna maria": "Anna Maria", "framingham": "Framingham St", "salem": "Salem St", "worcester": "Worcester St",
    "mass liberal arts": "Mass Liberal Arts", "mcla": "Mass Liberal Arts", "massachusetts liberal arts": "Mass Liberal Arts",
    "rivier": "Rivier", "salve regina": "Salve Regina", "augsburg": "Augsburg", "bethel": "Bethel",
    "saint benedict": "Saint Benedict", "st benedict": "Saint Benedict", "csb": "Saint Benedict",
    "concordia m head": "Concordia Moorhead", "concordia moorhead": "Concordia Moorhead", "concordia mhd": "Concordia Moorhead",
    "concordia minn": "Concordia Moorhead", "concordia wisconsin": "Concordia Wisconsin", "concordia wis": "Concordia Wisconsin",
    "cuw": "Concordia Wisconsin", "gustavus": "Gustavus Adolphus", "gustavus adolphus": "Gustavus Adolphus",
    "hamline": "Hamline", "saint mary s": "Saint Mary's", "st mary s": "Saint Mary's", "smu": "Saint Mary's",
    "st catherine": "St. Catherine", "saint catherine": "St. Catherine", "st kate s": "St. Catherine",
    "st olaf": "St. Olaf", "saint olaf": "St. Olaf", "st scholastica": "St. Scholastica", "saint scholastica": "St. Scholastica",
    "css": "St. Scholastica", "adrian": "Adrian", "aurora": "Aurora", "dubuque": "Dubuque", "lake forest": "Lake Forest",
    "lawrence": "Lawrence", "marian": "Marian", "msoe": "Msoe", "milwaukee engineering": "Msoe",
    "milwaukee school of engineering": "Msoe", "st norbert": "St. Norbert", "saint norbert": "St. Norbert",
    "snc": "St. Norbert", "trine": "Trine", "beloit": "Beloit",
    "wisconsin eau claire": "Wisconsin-Eau Claire", "uw eau claire": "Wisconsin-Eau Claire", "eau claire": "Wisconsin-Eau Claire",
    "wisconsin river falls": "Wisconsin-River Falls", "uw river falls": "Wisconsin-River Falls", "river falls": "Wisconsin-River Falls",
    "uwrf": "Wisconsin-River Falls",
    "wisconsin stevens point": "Wisconsin-Stevens Point", "uw stevens point": "Wisconsin-Stevens Point",
    "stevens point": "Wisconsin-Stevens Point", "uwsp": "Wisconsin-Stevens Point",
    "wisconsin superior": "Wisconsin-Superior", "wis superior": "Wisconsin-Superior",
    "wis river falls": "Wisconsin-River Falls", "wis eau claire": "Wisconsin-Eau Claire",
    "wis stevens point": "Wisconsin-Stevens Point", "uw superior": "Wisconsin-Superior", "superior": "Wisconsin-Superior",
    "endicott": "Endicott", "nichols": "Nichols", "hood": "Hood", "arcadia": "Arcadia", "stevenson": "Stevenson",
    "lebanon valley": "Lebanon Valley", "lvc": "Lebanon Valley", "amherst": "Amherst", "bowdoin": "Bowdoin",
    "colby": "Colby", "trinity": "Trinity", "wesleyan": "Wesleyan", "keene st": "Keene St",
})


def canon(name):
    # not UNE ("college" is dropped below); box scores also write "New England Col."
    if re.search(r"new england col(?:l(?:ege)?)?\b|^\W*nec\W*$", name or "", re.I):
        return "New England College"
    n = name.lower()
    # the state in brackets is the only thing telling the two Concordias apart
    if re.search(r"concordia\s*\((minn|mn|moorhead)", n):
        return canon("Concordia Moorhead")
    if re.search(r"concordia\s*\((wis|wi\b)", n):
        return canon("Concordia Wisconsin")
    n = re.sub(r"\(.*?\)|#\s*[\d/]+|\bno\.?\s*\d+\b|\brv\b", " ", n)
    n = re.sub(r"\b(suny|university|college|state university of new york at|the)\b", " ", n)
    n = re.sub(r"\bst\.?$|\bstate\b", " st", n)
    n = re.sub(r"[^a-z0-9 ]+", " ", n)
    n = re.sub(r"\s+", " ", n).strip()
    n = re.sub(r"^of ", "", n)                       # "University of Dubuque" -> "dubuque"
    for key in sorted(ALIASES, key=len, reverse=True):
        # single words only match at the start ("oswego st"), never the end ("roger williams")
        if n == key or n.startswith(key + " ") or (" " in key and n.endswith(" " + key)):
            return ALIASES[key]
    return n.title()


# ---------------------------------------------------------------- names -> teams, per league (DESIGN 3.4, 12.3)
# Every place that turns a name from a page or a feed into a team calls resolve(): RESOLVER None is D3 women's
# canon above, exactly as it always was; every other league registry_name below, exact matches through its own
# registry only (never canon's prefix rules, never D3 women's ALIASES). A name it can't place is None: that game
# is left out of the ratings, the NPI and the standings, and the name goes in UNMATCHED (unmatched_report).
UNMATCHED = {}      # {name as read: times looked up}, this run, outside D3 women's (one game is read by several steps)
_MOJIBAKE = re.compile("[\u00c2\u00c3\u00e2][\u0080-\u00bf\u20ac\u201a-\u2122]")
# rank marks in front of a name: "No. 3", "#12/13", "# 9", "(8)", "(No. 3)", "RV", "(RV)", "NR", "RV / No. 15"
_RANK_MARK = re.compile(r"^(?:\(\s*(?:no\.?\s*\d+|#\s*\d+|\d+|rv|nr)\s*\)|#\s*\d+(?:\s*/\s*#?\s*\d+)*|no\.?\s*\d+|rv|nr)"
                        r"(?:\s*/\s*(?:#?\s*\d+|no\.?\s*\d+|rv|nr))*(?=\s|$)\s*", re.I)


def preclean(name):
    """A page's or feed's team name made ready for exact matching, nothing guessed: tags out ("<span>No.
    6</span> Minnesota"), entities decoded, double-encoded UTF-8 repaired ("QuÃ©bec" -> "Québec"), rank
    marks in front dropped ("No. 3", "#12/13", "(8)", "RV"), runs of spaces one space, none at either end."""
    s = html.unescape(re.sub(r"<[^>]*>", " ", name or ""))
    if _MOJIBAKE.search(s):
        try:
            s = s.encode("cp1252").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            try:
                s = s.encode("latin-1").decode("utf-8")
            except (UnicodeEncodeError, UnicodeDecodeError):
                pass
    s = " ".join(s.split())
    prev = None
    while prev != s:                 # "RV / No. 15 Bowdoin": more than one mark
        prev, s = s, _RANK_MARK.sub("", s, count=1).lstrip("/ ")
    return s.strip()


def registry_name(name, context=None, note=True):
    """A name -> the league's canonical name for the registry team it is, exactly (ids.match: an id, the
    canonical or display name, an alias, or a short code the registry gives one team only), after preclean;
    else None, recorded in UNMATCHED (unless note is False). context: the other names the game gives (folder owner,
    schedule row), passed to ids.match for a code two teams share; without one that code stays unmatched, never guessed."""
    import ids
    tid = ids.match(preclean(name), context=context)
    if tid:
        return ids.canon_of(tid)
    if note and name is not None and str(name).strip():
        key = " ".join(str(name).split())
        UNMATCHED[key] = UNMATCHED.get(key, 0) + 1
    return None


RESOLVER = None if paths.legacy(_L) else registry_name     # None: canon, looked up when resolve() runs (a patched canon counts)


def resolve(name, context=None, note=True):
    """A name from a page or feed -> the league's canonical team name (RESOLVER, or canon when it is None: D3 women's; elsewhere
    the registry's exact match, None when there is none). context: ids of the teams the page already names for sure
    (the school whose site it came from), which a short code two teams share needs (registry_name; D3 women's canon
    takes none). note False: a name it can't place isn't recorded (UNMATCHED), for a lookup that isn't a sighting."""
    fn = RESOLVER or canon
    if fn is registry_name and (context or not note):
        return fn(name, context=context, note=note)
    return fn(name)


def unmatched_report(here=None):
    """Write the names this run couldn't place (UNMATCHED) to the league's unmatched-names.json (outside D3
    women's). Each with "lookups" (how many times the run looked it up: every step re-reads the same games, so this
    is no count of games), "games" (the games in this season's box-score cache, CACHE, that name it: each game once,
    however many schools' sites list it) and whether league.json lists it as a known outside name.
    Returns the path, or None for D3 women's (canon places every name)."""
    if paths.legacy(_L):
        return None
    path = paths.repo_data(here or HERE, "unmatched-names.json", league=_L)
    known = set(_L.get("known_outside") or [])
    games = {}
    try:
        with open(CACHE) as f:
            cached = json.load(f).get("games") or {}
    except (OSError, ValueError, AttributeError):
        cached = {}
    for g in cached.values():
        names = [" ".join(str(n).split()) for n in (g.get("names") or []) if n]
        for n in set(names):
            games.setdefault(n, set()).add((g.get("date"), tuple(sorted(names)), g.get("gh"), g.get("ga")))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w") as f:
        json.dump({"league": _L.id, "names": {n: {"lookups": c, "games": len(games.get(n, ())),
                                                  "known_outside": n in known or preclean(n) in known}
                                              for n, c in sorted(UNMATCHED.items())}}, f, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(path + ".tmp", path)
    return path


# ---------------------------------------------------------------- crawling

def registry_sites():
    """{canonical team: site root} for every team of the league's registry that has a site (ids.REGISTRY)."""
    import ids
    out = {}
    for t in ids.load(ids.REGISTRY)["teams"]:
        if t.get("site") and t.get("canon"):
            out[t["canon"]] = t["site"].rstrip("/").replace("http://", "https://")
    return out


def team_sites():
    """{canonical team: site root} from Cortland's schedule (it links every opponent); in a league without a build team
    (every league but D3 women's), from its registry: no one team's page is fetched first."""
    build = build_team()
    if not build:
        return registry_sites()
    page = get(CORTLAND_SITE + PATHS[0].format(s=SEASON))
    sites = {build: CORTLAND_SITE}
    for li in re.findall(r'<li[^>]*class="[^"]*sidearm-schedule-game [^"]*"[^>]*>.*?</li>\s*(?=<li|</ul>)', page, re.S):
        opp = re.search(r'sidearm-schedule-game-opponent-name[^>]*>(.*?)</div>', li, re.S)
        link = re.search(r'href="(https?://(?!cortlandreddragons)[^"/]+)', li)
        if opp and link and "sunyac" not in link.group(1) and "ncaa.com" not in link.group(1) \
                and resolve(clean(opp.group(1))) not in ("Tbd", "Tba", None):
            sites.setdefault(resolve(clean(opp.group(1))), link.group(1).replace("http://", "https://"))
    return sites


def opponent_sites(page, own):
    """{canonical team: site root} linked from a Sidearm schedule page."""
    out = {}
    starts = [m.start() for m in re.finditer(r'<li[^>]*class="[^"]*sidearm-schedule-game ', page)]
    for li in (page[a:b] for a, b in zip(starts, starts[1:] + [len(page)])):
        opp = re.search(r'sidearm-schedule-game-opponent-name[^>]*>(.*?)</div>', li, re.S)
        link = re.search(r'href="(https?://[^"/]+)', li)
        if not (opp and link):
            continue
        host = link.group(1).replace("http://", "https://")
        # conference and NCAA sites, not schools ("nchahockey" is the NCHA's site; a bare "cha" also
        # matched gochathamcougars.com and norwichathletics.com)
        if any(x in host for x in SKIP_HOSTS + (own,)):
            continue
        name = resolve(clean(opp.group(1)))
        if name is not None and name not in ("Tbd", "Tba") and not re.search(r"round|semifinal|final|tournament|classic|consolation", name, re.I):
            out.setdefault(name, host)
    return out


def schedule_boxscores(site, want_page=False):
    """[(boxscore url, is_exhibition)] for played games on one team's schedule."""
    for path in PATHS:
        try:
            page = get(site + path.format(s=SEASON))
        except Exception:
            continue
        # split on where each game starts (games can contain nested <li> link lists)
        lis = schedule_rows(page)
        if not lis:
            continue
        out = []
        for li in lis:
            box = re.search(r'href="([^"]*/boxscore/\d+)"', li)
            if box:
                url = box.group(1) if box.group(1).startswith("http") else site.rstrip("/") + box.group(1)
                out.append((html.unescape(url), is_exhibition(clean(li))))
        return (out, page) if want_page else out
    return ([], "") if want_page else []


def _team_id(team):
    """A canonical team name's registry id, or None: the context resolve takes for a page from that team's site."""
    import ids
    return ids.by_canon().get(team)


def parse_box(page, context=None):
    """Final score + shots from a box score page. context: the ids of the teams the page is known to be about (the
    school whose schedule linked it), for resolve."""
    head = re.search(r"<h[23][^>]*>([^<]*-VS-[^<]*)</h[23]>", page)
    m = re.match(r"\s*(.*?)\s*\(.*?\)\s*-VS-\s*(.*?)\s*\(", html.unescape(head.group(1))) if head else None
    if not m:
        return None
    visitor, home = m.group(1), m.group(2)
    tables = {clean(c.group(1)): tb for tb in re.findall(r"<table.*?</table>", page, re.S)
              if (c := re.search(r"<caption[^>]*>(.*?)</caption>", tb, re.S))}
    sc = tables.get("Team Score By Period")
    if not sc:
        return None
    rows = [[clean(x) for x in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", r, re.S)] for r in re.findall(r"<tr.*?</tr>", sc, re.S)]
    header = rows[0]
    ot = any(h.upper().startswith("OT") for h in header[1:-1])
    so = any("SO" in h.upper() for h in header[1:-1])
    try:
        gv, gh = int(rows[1][-1]), int(rows[2][-1])
    except (ValueError, IndexError):
        return None
    if so:   # a shootout "goal" isn't a goal for the rating model
        gv, gh = sum(int(x or 0) for x in rows[1][1:-2]), sum(int(x or 0) for x in rows[2][1:-2])

    def shots_against(team):
        # captions can drop or reformat ranking marks ("#  Albertus Magnus"), so match on the canonical name
        tb = tables.get(f"{team} - Goalkeeping") or next(
            (t for cap, t in tables.items() if cap.endswith("- Goalkeeping") and resolve(team, context) is not None
             and resolve(cap[:-len("- Goalkeeping")], context) == resolve(team, context)), None)
        if not tb:
            return None
        for r in re.findall(r"<tr.*?</tr>", tb, re.S):
            c = [clean(x) for x in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", r, re.S)]
            if len(c) > 4 and c[1] == "Totals":
                try:
                    return int(c[-1]) + int(c[4])     # saves + goals against
                except ValueError:
                    return None
        return None
    dm = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", page)
    d = f"{dm.group(3)}-{int(dm.group(1)):02d}-{int(dm.group(2)):02d}" if dm else ""
    neutral = bool(re.search(r"neutral", page[:20000], re.I) and False)
    return {"date": d, "home": resolve(home, context), "away": resolve(visitor, context), "gh": gh, "ga": gv,
            "sh": shots_against(visitor), "sa": shots_against(home), "ot": ot, "so": so,
            "neutral": neutral, "names": [home, visitor]}


def load_cache():
    """This season's box-score cache. At the August 1 turnover, games from earlier seasons are moved
    to data/boxscores-<season>.json (where the honest tests read them), so they're never fitted as
    this season's games."""
    cache = json.load(open(CACHE)) if os.path.exists(CACHE) else {"games": {}, "skip": []}
    start = f"{SEASON[:4]}-08-01"
    old = {k: g for k, g in cache["games"].items() if (g.get("date") or "9") < start}
    if not old:
        return cache
    by_season = {}
    for k, g in old.items():
        by_season.setdefault(season_for(date.fromisoformat(g["date"])), {})[k] = g
    for s, games in by_season.items():
        path = paths.league_cache(HERE, f"boxscores-{s}.json", league=_L)   # others: untracked cache/
        arch = json.load(open(path)) if os.path.exists(path) else {"games": {}, "skip": []}
        arch["games"].update(games)
        os.makedirs(os.path.dirname(path), exist_ok=True)      # another league's cache/ may not exist yet
        with open(path, "w") as f:
            json.dump(arch, f, indent=1, sort_keys=True)
        print(f"new season: moved {len(games)} {s} box scores to {os.path.basename(path)}")
    cache["games"] = {k: g for k, g in cache["games"].items() if k not in old}
    cache["skip"] = []                       # last season's skip list is for last season's pages
    with open(CACHE, "w") as f:
        json.dump(cache, f, indent=1)
    return cache


def crawl(verbose=True, depth=2, max_sites=140):
    """Cortland's opponents (depth 1) and their opponents (depth 2), so teams from other
    conferences connect through more than one or two games."""
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    cache = load_cache()
    sites = team_sites()
    level = {t: 1 for t in sites}
    build = build_team()
    if build:
        level[build] = 0
    # every Division III team (ncaa.py finds their sites), so the national projection has ratings for all
    d3 = paths.repo_data(HERE, "d3-sites.json", league=_L)
    if os.path.exists(d3):
        for t, s in json.load(open(d3)).items():
            if t not in sites:
                sites[t], level[t] = s, 1
    queue = sorted(sites.items(), key=lambda kv: level[kv[0]])
    done = set()
    new = 0
    while queue:
        team, site = queue.pop(0)
        if site in done:
            continue
        done.add(site)
        try:
            boxes, page = schedule_boxscores(site, want_page=True)
        except Exception as e:
            print(f"  {team}: schedule failed ({e})")
            continue
        if level[team] < depth and page:
            host = re.sub(r"^https?://(www\.)?", "", site)
            for t2, s2 in opponent_sites(page, host).items():
                if t2 not in level and len(level) < max_sites:
                    level[t2] = level[team] + 1
                    sites[t2] = s2
                    queue.append((t2, s2))
        if verbose:
            print(f"{team:18s} {site:40s} {len(boxes)} box scores")
        for url, exhibition in boxes:
            key = re.sub(r"^https?://(www\.)?", "", url)
            if key in cache["games"] or key in cache["skip"]:
                continue
            if exhibition:
                cache["skip"].append(key)
                continue
            try:
                page = get(url)
            except Exception as e:             # network trouble: try again next crawl
                print(f"    {url}: {e}")
                continue
            ctx = [t for t in [_team_id(team)] if t]
            try:
                g = parse_box(page, context=ctx)
            except Exception as e:             # a page we can't read: don't download it again every crawl
                print(f"    {url}: unreadable box score, skipped ({e})")
                g = None
            time.sleep(0.8)
            if g:
                if ctx and not paths.legacy(_L):   # what placed its names (a code two teams share), for each re-read
                    g["context"] = ctx
                cache["games"][key] = g
                new += 1
            else:
                cache["skip"].append(key)
    # games cached without shot totals (a parsing gap, since fixed): read them once more
    fixed = 0
    for key, g in cache["games"].items():
        if (g.get("sh") is None or g.get("sa") is None) and not g.get("shots_retried"):
            try:
                g2 = parse_box(get("https://" + key), context=g.get("context"))
                time.sleep(0.8)
            except Exception:
                g2 = None
            if g2 and g2.get("sh") is not None and g2.get("sa") is not None:
                g.update(sh=g2["sh"], sa=g2["sa"])
                fixed += 1
            g["shots_retried"] = True
    json.dump(cache, open(CACHE + ".tmp", "w"), indent=1)
    os.replace(CACHE + ".tmp", CACHE)
    print(f"{new} new box scores, {len(cache['games'])} cached" + (f", shots filled in for {fixed}" if fixed else ""))
    return cache


def unique_games(cache):
    """The same game appears on both teams' sites: keep one copy."""
    seen, out = set(), []
    for g in sorted(cache["games"].values(), key=lambda g: g["date"]):
        if g.get("names"):          # names are re-read so alias fixes apply to games cached earlier (with the context
            g = dict(g, home=resolve(g["names"][0], g.get("context")),          # the crawl placed them by, if any)
                     away=resolve(g["names"][1], g.get("context")))
        if g["home"] is None or g["away"] is None:      # a name no registry team has (outside D3 women's): left out
            continue
        k = (g["date"], frozenset((g["home"], g["away"])), frozenset((g["gh"], g["ga"])))
        if k in seen or g["home"] == g["away"]:
            continue
        seen.add(k)
        out.append(g)
    return out


# ---------------------------------------------------------------- the model

FEW_GAMES = 0   # extra pull toward average for teams with few games: prior x (1 + FEW_GAMES / games played)


def d3_games(games):
    """The games that say something about D3 teams: both sides are D3 (the NCAA's alignment) or play a D3
    team. The crawl also picks up D1 schools playing each other (Syracuse-RIT and so on); those only
    pull the shared averages toward D1 hockey, so they're left out of the fit."""
    import ncaa
    near = set(ncaa.CONF)
    near |= {b for g in games for a, b in ((g["home"], g["away"]), (g["away"], g["home"])) if a in ncaa.CONF}
    return [g for g in games if g["home"] in near and g["away"] in near]


def fit(games, key=("gh", "ga"), prior_sd=0.35, iters=200, few=None, mean=None):
    """Penalized Poisson ratings. Returns (base, home, attack{}, defence{}).
    `mean` = (attack{}, defence{}) to pull each team toward (last season), else toward average."""
    mu_a, mu_d = mean or ({}, {})
    # teams that haven't played yet keep their starting point (last season) rather than average
    teams = sorted({g["home"] for g in games} | {g["away"] for g in games} | set(mu_a) | set(mu_d))
    att = {t: mu_a.get(t, 0.0) for t in teams}
    dfn = {t: mu_d.get(t, 0.0) for t in teams}
    obs = []   # (scorer, defender, is_home, goals, weight)
    for g in games:
        if g.get(key[0]) is None or g.get(key[1]) is None:
            continue
        wt = g.get("_w", 1.0)             # a game's weight in the fit (1 unless a test says otherwise)
        obs.append((g["home"], g["away"], 0.0 if g.get("neutral") else 1.0, g[key[0]], wt))
        obs.append((g["away"], g["home"], 0.0, g[key[1]], wt))
    if not obs:
        return 0.0, 0.0, att, dfn
    base = math.log(max(0.1, sum(o[3] * o[4] for o in obs) / sum(o[4] for o in obs)))
    few = FEW_GAMES if few is None else few
    gp = {t: sum(o[4] for o in obs if o[0] == t) for t in teams}
    home = 0.0
    lam_pen = 1 / prior_sd ** 2

    def rate(o):
        return math.exp(base + att[o[0]] - dfn[o[1]] + home * o[2])

    by_att = {t: [] for t in teams}     # each team's observations, looked up once (not every iteration)
    by_def = {t: [] for t in teams}
    for i, o in enumerate(obs):
        by_att[o[0]].append(i)
        by_def[o[1]].append(i)

    for _ in range(iters):
        # Newton step per parameter group (cheap; the problem is tiny)
        r = [rate(o) for o in obs]
        base += sum(o[4] * (o[3] - x) for o, x in zip(obs, r)) / max(1e-9, sum(o[4] * x for o, x in zip(obs, r)))
        r = [rate(o) for o in obs]
        num = sum(o[4] * (o[3] - x) * o[2] for o, x in zip(obs, r)) - home * 25
        den = sum(o[4] * x * o[2] for o, x in zip(obs, r)) + 25    # home edge: mild prior toward 0
        home += num / den
        for t in teams:
            idx = by_att[t]
            r = [rate(obs[i]) for i in idx]
            lp = lam_pen * (1 + few / max(1, gp[t]))
            g = sum(obs[i][4] * (obs[i][3] - x) for i, x in zip(idx, r)) - lp * (att[t] - mu_a.get(t, 0.0))
            h = sum(obs[i][4] * x for i, x in zip(idx, r)) + lp
            att[t] += g / h
        for t in teams:
            idx = by_def[t]
            r = [rate(obs[i]) for i in idx]
            lp = lam_pen * (1 + few / max(1, gp[t]))
            g = -sum(obs[i][4] * (obs[i][3] - x) for i, x in zip(idx, r)) - lp * (dfn[t] - mu_d.get(t, 0.0))
            h = sum(obs[i][4] * x for i, x in zip(idx, r)) + lp
            dfn[t] += g / h
        # keep attack/defence centred (identifiability)
        ma, md = sum(att.values()) / len(att), sum(dfn.values()) / len(dfn)
        for t in teams:
            att[t] -= ma
            dfn[t] -= md
        base += ma - md
    return base, home, att, dfn


LAST_SEASON = paths.repo_data(HERE, "ncaa-fixtures", f"{prev_season(SEASON)}.json", league=_L)
_last = None


def last_season():
    """Last season's goal ratings (attack{}, defence{}) from every D3 result (schedule pages)."""
    global _last
    if _last is None:
        if not os.path.exists(LAST_SEASON):          # a new season: save last season's results once
            try:
                import ncaa
                played, _ = ncaa.season_games(prev_season(SEASON))
                with open(LAST_SEASON, "w") as f:
                    json.dump(played, f, separators=(",", ":"), sort_keys=True)
            except Exception as e:
                print(f"  couldn't build last season's results ({e}); starting everyone at average", file=sys.stderr)
        try:
            games = json.load(open(LAST_SEASON))
            _, _, a, d = fit(games, ("gh", "ga"), 1.0, iters=80, few=0)
            _last = (a, d)
        except (OSError, ValueError):
            _last = ({}, {})
    return _last


def prior_means(scale):
    """Starting point for this season: last season's ratings x scale (0 = everyone average)."""
    if not scale:
        return None
    a, d = last_season()
    return ({t: v * scale for t, v in a.items()}, {t: v * scale for t, v in d.items()})


def rating_sd(games, model, key, prior_sd, few=None):
    """How unsure each team's attack and defence are (standard deviation, log scale): the curvature
    of the fit at its best values. Few games or weak information -> wide."""
    base, home, att, dfn = model
    few = FEW_GAMES if few is None else few
    lam_pen = 1 / prior_sd ** 2
    h_att, h_def, gp = {}, {}, {}
    for g in games:
        if g.get(key[0]) is None or g.get(key[1]) is None:
            continue
        for us, them, flag in ((g["home"], g["away"], 0.0 if g.get("neutral") else 1.0), (g["away"], g["home"], 0.0)):
            r = math.exp(base + att.get(us, 0) - dfn.get(them, 0) + home * flag)
            h_att[us] = h_att.get(us, 0) + r
            h_def[them] = h_def.get(them, 0) + r
            gp[us] = gp.get(us, 0) + 1
    out = {}
    for t in att:
        lp = lam_pen * (1 + few / max(1, gp.get(t, 0)))
        out[t] = (1 / math.sqrt(h_att.get(t, 0) + lp), 1 / math.sqrt(h_def.get(t, 0) + lp))
    return out


def expect(model, team, opp, home_flag):
    base, home, att, dfn = model
    return math.exp(base + att.get(team, 0) - dfn.get(opp, 0) + home * home_flag)


def blended(goal_m, shot_m, shoot_pct, w, team, opp, home_flag):
    """Expected goals: geometric blend of goal-based and shot-based (x league shooting %) rates."""
    g = expect(goal_m, team, opp, home_flag)
    s = expect(shot_m, team, opp, home_flag) * shoot_pct
    return math.exp(w * math.log(g) + (1 - w) * math.log(s))


def pre_rates(R, us, them, hf):
    """Pregame expected goals and shots per 60 for `us` against `them`, from ratings.json R. hf is
    us's home-ice share: 1 at home, 0 away, 0.5 on neutral ice (them gets 1 - hf). The one copy of
    this the site build uses (season.json's games, the scoreboard, the team files' game records)."""
    m = R["model"]
    gm, sm = tuple(m["goals"]), tuple(m["shots"])
    w, pct = R["blend_goal_weight"], R["shooting_pct"]
    return {"us": round(blended(gm, sm, pct, w, us, them, hf), 3),
            "them": round(blended(gm, sm, pct, w, them, us, 1 - hf), 3),
            "usShots": round(expect(sm, us, them, hf), 2),
            "themShots": round(expect(sm, them, us, 1 - hf), 2)}


def outcome_probs(lh, la):
    """P(home win, tie after 60, away win) for independent Poisson goals.
    Enough goals are counted for the three to add up to 1 even in a mismatch (it once stopped at 14
    goals, which dropped up to a quarter of a lopsided game's chances)."""
    n = int(max(lh, la) + 10 * math.sqrt(max(lh, la, 1))) + 15

    def pois(l):
        p, out = math.exp(-l), []
        for k in range(n):
            out.append(p)
            p *= l / (k + 1)
        return out
    ph, pa = pois(lh), pois(la)
    w = t = 0.0
    below = 0.0                       # P(away scores fewer than i)
    for i, a in enumerate(ph):
        w += a * below
        t += a * pa[i]
        below += pa[i]
    return w, t, max(0.0, 1.0 - w - t)


def backtest(games, weights=(1.0, 0.75, 0.5, 0.25, 0.0), prior_sd=0.35, scale=(0, 0)):
    """Predict each game from only the games before it. Log loss per weight (lower is better)."""
    dates = sorted({g["date"] for g in games})
    results = {w: [] for w in weights}
    base_ll = []
    for d in dates:
        past = [g for g in games if g["date"] < d]
        today = [g for g in games if g["date"] == d]
        if len(past) < 20:
            continue
        gm = fit(past, ("gh", "ga"), prior_sd, iters=60, mean=prior_means(scale[0]))
        sm = fit(past, ("sh", "sa"), prior_sd, iters=60, mean=prior_means(scale[1]))
        # shooting rate over the games that have shots (score-only games have goals but no shots)
        tot_g = sum(g["gh"] + g["ga"] for g in past)
        tot_s = sum((g["sh"] or 0) + (g["sa"] or 0) for g in past if g["sh"] and g["sa"]) or 1
        pct = sum(g["gh"] + g["ga"] for g in past if g["sh"] and g["sa"]) / tot_s if tot_s > 1 else 0.09
        for g in today:
            actual = 0 if g["gh"] > g["ga"] else 2 if g["gh"] < g["ga"] else 1
            if g["ot"] and not g["so"]:
                actual = 1           # judge the 60-minute result
            for w in weights:
                lh = blended(gm, sm, pct, w, g["home"], g["away"], 1)
                la = blended(gm, sm, pct, w, g["away"], g["home"], 0)
                p = outcome_probs(lh, la)
                results[w].append(-math.log(max(1e-6, p[actual])))
            avg = tot_g / (2 * len(past))
            p0 = outcome_probs(avg * 1.05, avg / 1.05)
            base_ll.append(-math.log(max(1e-6, p0[actual])))
    n = len(base_ll)
    return {"games": n, "no_ratings": sum(base_ll) / max(1, n),
            "by_weight": {str(w): sum(v) / max(1, len(v)) for w, v in results.items()}}


PRIOR_SDS = (0.5, 0.7, 1.0, 1.4, 2.0, 2.8)
# chosen by tools/evaluate.py --tune on two full seasons (both picked these; see cmd_fit); "spread" (rating
# uncertainty in season simulations) is off: league.json ratings_settings and its note
SETTINGS = _L.ratings_settings
FEW_GAMES_TRIES = (0, 2, 4)
SCALE_TRIES = [(g, s) for g in (0, 0.3, 0.5, 0.7, 0.85, 1.0) for s in (0, 0.25, 0.5, 0.75, 1.0) if (g, s) != (0, 0)]   # up to 100% of last season


def fit_all(games, sd, scale, w, prior=None):
    """Ratings from `games` in ratings.json's shape (model, teams with uncertainty, shooting %).
    `prior` = (goal prior means, shot prior means) to use instead of last season's."""
    pg, ps = prior if prior else (prior_means(scale[0]), prior_means(scale[1]))
    gm = fit(games, ("gh", "ga"), sd, mean=pg)
    sm = fit(games, ("sh", "sa"), sd, mean=ps)
    with_shots = [g for g in games if g.get("sh") and g.get("sa")]          # shooting rate: same games on both sides
    tot_g = sum(g["gh"] + g["ga"] for g in with_shots)
    tot_s = sum(g["sh"] + g["sa"] for g in with_shots)
    pct = tot_g / tot_s if tot_s else 0.09
    teams = sorted({g["home"] for g in games} | {g["away"] for g in games})
    gsd, ssd = rating_sd(games, gm, ("gh", "ga"), sd), rating_sd(games, sm, ("sh", "sa"), sd)
    rec = {t: [0, 0, 0, 0, 0] for t in teams}     # W L T GF GA (60-min ties count as T only if no OT winner)
    for g in games:
        for t, gf, ga in ((g["home"], g["gh"], g["ga"]), (g["away"], g["ga"], g["gh"])):
            r = rec[t]
            r[0 if gf > ga else 1 if gf < ga else 2] += 1
            r[3] += gf
            r[4] += ga
    out = {"updated": date.today().isoformat(), "games": len(games), "teams": {}, "shooting_pct": round(pct, 4),
           "prior_sd": sd, "few_games": FEW_GAMES, "prior_scale": list(scale),
           "blend_goal_weight": w, "home_goal_factor": round(math.exp(gm[1]), 3)}
    for t in teams:
        # neutral-ice goals for/against per 60 vs an average opponent
        gf = blended(gm, sm, pct, w, t, "__avg__", 0.5)
        ga = math.exp(w * math.log(expect(gm, "__avg__", t, 0.5)) + (1 - w) * math.log(expect(sm, "__avg__", t, 0.5) * pct))
        out["teams"][t] = {"gf60": round(gf, 3), "ga60": round(ga, 3), "gp": sum(rec[t][:3]),
                           "record": f"{rec[t][0]}-{rec[t][1]}-{rec[t][2]}", "goals": [rec[t][3], rec[t][4]],
                           "attack": round(w * gm[2][t] + (1 - w) * sm[2][t], 3),
                           "defence": round(w * gm[3][t] + (1 - w) * sm[3][t], 3),
                           # uncertainty of the blended (goals + shots) attack and defence, log scale
                           "sd": [round(math.hypot(w * gsd[t][0], (1 - w) * ssd[t][0]), 3),
                                  round(math.hypot(w * gsd[t][1], (1 - w) * ssd[t][1]), 3)]}
    out["model"] = {"goals": [gm[0], gm[1], gm[2], gm[3]], "shots": [sm[0], sm[1], sm[2], sm[3]]}
    out["_gm"], out["_sm"] = gm, sm
    return out


def score_only_games(games):
    """Games NCAA.com's scoreboard has but no box score does (between schools whose sites block
    automated reads): their goals count in the goal ratings; the shot ratings skip them."""
    import ncaa
    from datetime import timedelta
    have = {(g["date"], frozenset((g["home"], g["away"]))) for g in games}
    out = []
    start, end = f"{SEASON[:4]}-08-01", f"{int(SEASON[:4]) + 1}-08-01"   # the file keeps every day it ever read
    for g in ncaa.saved_games():
        if not start <= g["date"] < end:
            continue
        d = date.fromisoformat(g["date"])
        if any(((d + timedelta(k)).isoformat(), frozenset((g["home"], g["away"]))) in have for k in (-1, 0, 1)):
            continue
        out.append({"date": g["date"], "home": g["home"], "away": g["away"], "gh": g["gh"], "ga": g["ga"],
                    "sh": None, "sa": None, "ot": g["ot"], "so": g["so"], "neutral": False})
    return out


def cmd_fit():
    cache = load_cache()
    games = unique_games(cache)
    games += score_only_games(games)        # tested: slightly better predictions on games not yet seen
    import ncaa
    games = [g for g in ncaa.apply_manual(games, SEASON, extra={"sh": None, "sa": None}) if "gh" in g]   # data/manual.json
    games = d3_games(games)
    # Settings are fixed, not re-tuned daily on this season's small sample: tools/evaluate.py --tune
    # picked these independently on 2025-26 (942 games) and 2026-27, predicting every game from
    # earlier games only. The backtest below just reports how they're doing this season.
    global FEW_GAMES
    sd, few, scale, w = SETTINGS["prior_sd"], SETTINGS["few_games"], tuple(SETTINGS["prior_scale"]), SETTINGS["blend_goal_weight"]
    FEW_GAMES = few
    bt = backtest(games, prior_sd=sd, scale=scale)
    bt["prior_sd"], bt["few_games"], bt["prior_scale"] = sd, few, list(scale)
    ev = paths.repo_data(HERE, "evaluation-2025-26.json", league=_L)
    if os.path.exists(ev):           # the honest out-of-sample test (frozen settings, a season it never saw)
        e = json.load(open(ev))
        bt["validation"] = {"season": e["season"], **{k: e["models"]["current model (frozen settings)"][k]
                                                       for k in ("games", "log_loss", "brier", "favorite_wins")},
                            "no_ratings": e["models"]["no ratings (league average + home ice)"]["log_loss"]}
    out = fit_all(games, sd, scale, w)
    out["backtest"] = bt
    gm, sm, pct, teams = out.pop("_gm"), out.pop("_sm"), out["shooting_pct"], sorted(out["teams"])
    out["model"] = {"goals": [gm[0], gm[1], gm[2], gm[3]], "shots": [sm[0], sm[1], sm[2], sm[3]]}
    json.dump(out, open(OUT, "w"), indent=1)
    print(f"{len(games)} games, {len(teams)} teams; shooting {pct:.1%}; home goals x{math.exp(gm[1]):.2f}; "
          f"goal/shot blend {w}; prior sd {sd}, few-games pull {few}")
    print(f"backtest ({bt['games']} games, log loss, lower is better): no ratings {bt['no_ratings']:.3f}; " +
          ", ".join(f"w={k} {v:.3f}" for k, v in bt["by_weight"].items()))
    for t, r in sorted(out["teams"].items(), key=lambda kv: kv[1]["gf60"] - kv[1]["ga60"], reverse=True)[:25]:
        print(f"  {t:18s} {r['record']:>7s}  GF/60 {r['gf60']:.2f}  GA/60 {r['ga60']:.2f}  ({r['gp']} gp)")
    return out


def model_before(date_iso, games=None):
    """Ratings fitted only on games before `date_iso` (what the model knew that morning), in the
    same shape as ratings.json's model fields. Uses the chosen prior settings in ratings.json."""
    R_ = json.load(open(OUT))
    games = games or d3_games(unique_games(json.load(open(CACHE))))
    past = [g for g in games if g["date"] < date_iso]
    if len(past) < 10:
        return None
    global FEW_GAMES
    saved, FEW_GAMES = FEW_GAMES, R_.get("few_games", 0)
    try:
        sd = R_.get("prior_sd", 0.35)
        sc = R_.get("prior_scale") or (0, 0)
        gm = fit(past, ("gh", "ga"), sd, mean=prior_means(sc[0]))
        sm = fit(past, ("sh", "sa"), sd, mean=prior_means(sc[1]))
    finally:
        FEW_GAMES = saved
    tot_g = sum(g["gh"] + g["ga"] for g in past if g["sh"] and g["sa"])          # same games as the shots
    tot_s = sum(g["sh"] + g["sa"] for g in past if g["sh"] and g["sa"])
    return {"model": {"goals": list(gm), "shots": list(sm)}, "blend_goal_weight": R_["blend_goal_weight"],
            "shooting_pct": tot_g / tot_s if tot_s else R_["shooting_pct"], "games_before": len(past)}


def matchup(team, opp, home, ratings=None):
    """Expected goals per 60 for (team, opp) with team at home (True), away (False) or neutral (None)."""
    R = ratings or json.load(open(OUT))
    m = R["model"]
    gm, sm = tuple(m["goals"]), tuple(m["shots"])
    w, pct = R["blend_goal_weight"], R["shooting_pct"]
    hf = 0.5 if home is None else 1.0 if home else 0.0
    return (blended(gm, sm, pct, w, team, opp, hf), blended(gm, sm, pct, w, opp, team, 1.0 - hf if home is not None else 0.5))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "crawl":
        crawl()
    elif cmd == "fit":
        cmd_fit()
    else:
        print(__doc__)
