#!/usr/bin/env python3
"""Every league game today (and yesterday's and tomorrow's), for the site's scoreboard.

Two sources, joined:
  - the season's schedule (every game between two league teams, from the schools' schedule pages:
    teams.game_records), so a game is on the list whether or not its school runs live stats;
  - Sidearm's cross-school list of games with a live stats link: women's hockey games marked DIII
    that involve a team in the league registry (ids.py: names matched exactly, so a Division I game a
    listing mislabels DIII stays out). It adds each game's live feed folder (from the link itself,
    else the committed data/live-folders.json via livehost.py: no lookups during a build), the
    exact start, and the games against teams outside the league. Outside D3 women's each name goes through the
    league's resolver instead (side_ids: rank marks and tags off, aliases, short codes), and every row's id is a
    league-qualified string (listed_ids; a game against an outside team: ids.outside_record_id).
A game the listing doesn't have keeps the schedule's folder (the home school's, when it has live
stats). The phone app then reads each game's live feed directly.

scoreboard.json: {"date", "games", "listing", "prev": {"date", "games", "listing"}, "next": {...}}.
prev is yesterday (its finals, for the morning after), next is tomorrow (today's list once the
clock passes midnight, before the next build). Each game, besides the old fields: "rec" (its game
record's id, or null for a game against a team outside the league), "listed" (on Sidearm's list
of games with live stats), "neutral", "home_name"/"away_name" (the name to show: the registry's
for a league team, else Sidearm's), and "final" ({home, away} from the schedule once it's in,
this game's home and away; else null).
  python3 scoreboard.py            # today (Eastern), with the last build's schedule (its team files): no crawl
"""
import json
import os
import re
import sys
import urllib.parse
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ids       # noqa: E402
import livehost  # noqa: E402
import ratings   # noqa: E402
import league    # noqa: E402
import paths     # noqa: E402

_L = league.current()               # read once, here (registry/<league>/league.json)
SPORT = _L.sport                    # Sidearm's sport shortname for the league's games
DIVISION = _L.scoreboard_division   # and its division name
ET = ZoneInfo("America/New_York")
AGG = "https://aggregation-service.sidearmsports.com/services/games.ashx?"


def in_league(home, away):
    """Is a listed game one of the league's? At least one team is in the registry, by exact name
    (a keyword list of Division I schools used to hide Southern Maine, Connecticut College, Concordia
    Wisconsin, Castleton and Johnson & Wales games, whose names contain a Division I school's)."""
    return bool(ids.id_of(home) or ids.id_of(away))


def canon(name):
    """The pipeline's name for a listed team: the registry's, matched exactly ("SUNY Buffalo State",
    "Castleton University"), else ratings.canon's guess (a team outside the league)."""
    tid = ids.id_of(name)
    return ids.canon_of(tid) if tid else ratings.resolve(name)


def shown(tid, raw=None):
    """A team's name as the app shows it: the registry's name for a league team ("Western Connecticut State",
    never the pipeline's short canon "Westconn"), else the name Sidearm lists it by."""
    if tid:
        try:
            return ids.entry(tid).get("name") or ids.canon_of(tid)
        except KeyError:
            pass
    return raw


def teams_of(home, away, tidy=None):
    """'A vs. B' as the away name means a neutral-site game between A and B. tidy: how each name is cleaned (clean)."""
    tidy = tidy or clean
    if re.search(r"\bvs\.?\s", away):
        a, b = re.split(r"\s+vs\.?\s+", away, maxsplit=1)
        return tidy(a), tidy(b), home
    return tidy(away), home, None


def link_owner(link):
    """The registry team a live stats link belongs to (the live folder's owner), or None: the team whose live_host (its
    bare Sidearm folder, docs/data-contracts.md section 1) the link names (https://sidearmstats.com/<folder>/...), or
    whose site hosts it (https://<site>/sidearmstats/...)."""
    host = re.sub(r"^www\.", "", urllib.parse.urlsplit(link or "").netloc.lower())
    if not host:
        return None
    m = re.search(r"sidearmstats\.com/([^/?]+)/", link or "")
    folder = m.group(1).lower() if m else None
    own = [t["id"] for t in ids.load()["teams"]
           if (folder and (t.get("live_host") or "").strip().lower() == folder)
           or host == re.sub(r"^www\.", "", urllib.parse.urlsplit(t.get("site") or "").netloc.lower())]
    return own[0] if len(own) == 1 else None


def side_ids(home, away, link="", note=True):
    """(home id, away id) of a listed game's two names (None: not a league team). D3 women's: ids.id_of, exact, as
    always. Every other league: its resolver (ratings.resolve: rank marks and tags off, aliases, short codes; DESIGN
    12.3), a code two teams share placed only by the live link's host school (the folder's owner, when it's one of
    them). note: record a name it can't place (ratings.UNMATCHED)."""
    if paths.legacy(_L):
        return ids.id_of(home), ids.id_of(away)
    ctx = [t for t in [link_owner(link)] if t] or None
    tid = lambda n: ids.by_canon().get(ratings.resolve(n, context=ctx, note=note))
    return tid(home), tid(away)


def day_games(day):
    start = datetime(day.year, day.month, day.day, tzinfo=ET).astimezone(timezone.utc)
    url = AGG + urllib.parse.urlencode({"livestats": "1",
                                        "start_date": start.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                                        "end_date": (start + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S.000Z")})
    return json.loads(ratings.get(url)).get("data") or []


def folder_for(link, cache):
    """A game's live feed folder: named in the link (https://sidearmstats.com/<folder>/...), else the
    folder data/live-folders.json holds for the school hosting the link (livehost.folder_for: read only,
    no network; cache is livehost.load())."""
    m = re.search(r"sidearmstats\.com/([^/?]+)/", link or "")
    if m:
        return m.group(1)
    if "/sidearmstats/" not in (link or ""):
        return None
    return livehost.folder_for(link, cache)


def clean(name):
    return re.sub(r"^\(?(?:#|No\.)\s*\d+\)?\s*|\(RV\)\s*", "", (name or "").strip())


def pre_rates(R, us, them, hf):
    """Expected goals and shots per 60 for `us` against `them` (hf: 1 home, 0.5 neutral): ratings.pre_rates."""
    return ratings.pre_rates(R, us, them, hf)


def tidy_time(utc, raw):
    """One way of writing start times ("7:00 PM", Eastern) whatever each school's site uses
    ("3:00 p.m.", "7 PM", "TBA")."""
    import datetime as _dt
    import re as _re
    try:
        from zoneinfo import ZoneInfo
        t = _dt.datetime.fromisoformat(str(utc).replace("Z", "+00:00"))
        if t.tzinfo:
            t = t.astimezone(ZoneInfo("America/New_York"))
            return t.strftime("%I:%M %p").lstrip("0")
    except (ValueError, TypeError):
        pass
    raw = (raw or "").strip()
    return _re.sub(r"\s*([ap])\.?\s*m\.?$", lambda m: " " + m.group(1).upper() + "M", raw, flags=_re.I)


def listed_games(day, known, fetch=None):
    """Sidearm's list for day: the league's games with a live stats link (one copy of each)."""
    out = []
    for g in (fetch or day_games)(day):
        if (g.get("sport") or {}).get("shortname") != SPORT:
            continue
        if paths.legacy(_L):
            host, listed_away = clean((g.get("home_team") or {}).get("name")), (g.get("away_team") or {}).get("name") or ""
            away, home, site = teams_of(host, listed_away)
            if (g.get("division") or {}).get("name") != DIVISION or not in_league(home, away):
                continue
            home_id, away_id = ids.id_of(home), ids.id_of(away)
            home_team, away_team = canon(home), canon(away)
        else:                       # the league's resolver places each name (side_ids); shown without rank marks or tags
            tidy = ratings.preclean
            host, listed_away = tidy((g.get("home_team") or {}).get("name")), (g.get("away_team") or {}).get("name") or ""
            away, home, site = teams_of(host, listed_away, tidy)
            if (g.get("division") or {}).get("name") != DIVISION:
                continue
            link = (g.get("media") or {}).get("livestats") or ""
            home_id, away_id = side_ids(home, away, link, note=False)
            if not (home_id or away_id):
                continue
            side_ids(home, away, link)         # a league team's game: the name it can't place goes in the report
            home_team, away_team = (ids.canon_of(t) if t else None for t in (home_id, away_id))
        link = (g.get("media") or {}).get("livestats") or ""
        folder = folder_for(link, known)
        info = g.get("date_info") or {}
        key = (info.get("datetime_utc"), frozenset((home_team, away_team)) if paths.legacy(_L) else
               frozenset((home_id or home, away_id or away)))
        prev = next((x for x in out if x["_key"] == key), None)
        if prev:                                   # the same game listed by both schools
            if not prev["folder"] and folder:
                prev.update(folder=folder, link=link)
            continue
        out.append({"id": g.get("id"), "start": info.get("datetime_utc"), "time": tidy_time(info.get("datetime_utc"), info.get("time")),
                    "home": home, "away": away, "home_team": home_team, "away_team": away_team,
                    "home_id": home_id, "away_id": away_id,       # registry ids (None: not a league team)
                    "home_name": shown(home_id, home), "away_name": shown(away_id, away),
                    "site": site, "neutral": bool(site), "folder": folder, "link": link, "listed": True,
                    "rec": None, "final": None, "_key": key})
    for x in out:
        del x["_key"]
    return out


def _when(iso):
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def merge(day, listed, records):
    """The day's games: every schedule record dated day, each joined to its listing (same two teams; a
    doubleheader's by the nearer start), plus the listed games the schedule doesn't have (a team outside
    the league). A record the listing lacks is still a game: it keeps the schedule's folder."""
    d = day.isoformat()
    recs = [r for r in records if r.get("date") == d]
    used = set()
    # both teams named: their record. One named (Sidearm spells the other its own way, "Western Connecticut"):
    # that team's record at the same rink (folder) or the same start (within half an hour), which then names
    # the other team too, so the game isn't listed twice
    for x in sorted(listed, key=lambda x: not (x["home_id"] and x["away_id"])):
        one = x["home_id"] or x["away_id"]
        if not one:
            continue
        t = _when(x["start"])
        if x["home_id"] and x["away_id"]:
            pair = {x["home_id"], x["away_id"]}
            cands = [r for r in recs if r["id"] not in used and {r["home"], r["away"]} == pair]
        else:
            near = lambda r: t is not None and _when(r.get("start_utc")) is not None and abs(t - _when(r.get("start_utc"))) <= 1800
            cands = [r for r in recs if r["id"] not in used and one in (r["home"], r["away"]) and
                     ((x["folder"] and x["folder"] == r.get("folder")) or near(r))]
        if not cands:
            continue
        r = min(cands, key=lambda r: (abs(t - _when(r.get("start_utc"))) if t is not None and _when(r.get("start_utc")) is not None
                                      else 0, cands.index(r)))
        used.add(r["id"])
        if not (x["home_id"] and x["away_id"]):    # the side Sidearm spelled its own way: the record's other team
            side = "away" if x["home_id"] else "home"
            other = r["away"] if one == r["home"] else r["home"]
            x[side + "_id"], x[side + "_team"], x[side + "_name"] = other, ids.canon_of(other), shown(other, x[side])
        x["rec"] = r["id"]
        x["start"] = x["start"] or r.get("start_utc")
        x["time"] = x["time"] or tidy_time(r.get("start_utc"), "")
        x["folder"] = x["folder"] or (None if r.get("neutral") else r.get("folder"))
        x["neutral"] = bool(x["site"]) or bool(r.get("neutral"))
        f = r.get("final")
        if f:                                      # the record's home may be the listing's away (neutral ice)
            x["final"] = {"home": f["home"], "away": f["away"]} if r["home"] == x["home_id"] else {"home": f["away"], "away": f["home"]}
    if not paths.legacy(_L):
        listed_ids(d, listed, {r["id"] for r in recs})
    out = list(listed)
    for r in recs:
        if r["id"] in used:
            continue
        h, a = ids.canon_of(r["home"]), ids.canon_of(r["away"])
        hn, an = shown(r["home"], h), shown(r["away"], a)
        p = r.get("pre")
        out.append({"id": r["id"], "start": r.get("start_utc"), "time": tidy_time(r.get("start_utc"), "") if r.get("start_utc") else "",
                    "home": hn, "away": an, "home_team": h, "away_team": a, "home_id": r["home"], "away_id": r["away"],
                    "home_name": hn, "away_name": an,
                    "site": None, "neutral": bool(r.get("neutral")), "folder": r.get("folder"), "link": "", "listed": False,
                    "rec": r["id"], "final": r.get("final"), "playoff": bool(r.get("playoff")),
                    **({"pre": {"us": p["home"], "them": p["away"], "usShots": p["homeShots"], "themShots": p["awayShots"]}} if p else {})})
    return out


def listed_ids(d, listed, taken=()):
    """Outside D3 women's (which keeps Sidearm's id), each listed game's id a league-qualified string (DESIGN 12.3,
    today.json "id"): its game record's when it has one; two league teams' "<date>-<home id>-<away id>", as a record's;
    a game against a team outside the league ids.outside_record_id. A second game with the same id that day (or one a
    record already has) gets the next number, in start-time order."""
    taken = set(taken)
    for x in listed:
        if x["rec"]:
            x["id"] = x["rec"]
            taken.add(x["id"])
    for x in sorted((x for x in listed if not x["rec"]), key=lambda x: (x["start"] or "~", x["home"] or "", x["away"] or "")):
        if x["home_id"] and x["away_id"]:
            make = lambda n: f'{d}-{x["home_id"]}-{x["away_id"]}' + (f"-{n + 1}" if n else "")
        else:
            one, other = (x["home_id"], x["away"]) if x["home_id"] else (x["away_id"], x["home"])
            make = lambda n: ids.outside_record_id(d, one, other, n)
        n = 0
        while make(n) in taken:
            n += 1
        x["id"] = make(n)
        taken.add(x["id"])


def _in_build():
    """Is a site build running, with this season's schedules already read (ncaa.reuse_crawls)?"""
    import ncaa
    reuse = getattr(ncaa, "_REUSE", None)
    return reuse is not None and ratings.SEASON in reuse


def schedule_records(R, site_dir=None):
    """Every league game this season as a game record (docs/data-contracts.md section 2). During a site build
    (ncaa.reuse_crawls on, the season already read): from this build's schedules. Else, read only: the last
    build's team files (site/data/teams), so running this by hand never crawls or writes the schedule store."""
    import ncaa
    if _in_build():
        import teams
        played, remaining = ncaa.season_games(ratings.SEASON)
        return teams.game_records(played, remaining, R)
    import glob
    seen = {}
    for path in sorted(glob.glob(paths.site_data(site_dir or os.path.join(HERE, "site"), "teams", "*.json", league=_L))):
        try:
            with open(path) as f:
                for g in json.load(f).get("games") or []:
                    if isinstance(g, dict) and g.get("id"):
                        seen.setdefault(g["id"], g)
        except (OSError, ValueError):
            continue
    return list(seen.values())


def build(day=None, records=None, fetch=None, R=None):
    """scoreboard.json for day (default today, Eastern). records: the season's game records (default: this site
    build's, schedule_records(); outside a build none, so Sidearm's list alone); fetch: day -> Sidearm's raw list
    (default day_games, the network)."""
    day = day or datetime.now(ET).date()
    known = livehost.load()
    if R is None:
        with open(ratings.OUT) as f:
            R = json.load(f)
    if records is None:
        try:
            records = schedule_records(R) if _in_build() else []
        except Exception as e:                     # the listing alone, as before
            print(f"  scoreboard: no schedule ({e}); Sidearm's list only", file=sys.stderr)
            records = []
    # playoff games (overtime until a goal): ncaa.postseason during a site build, which has read the season;
    # run by hand, the schedule record's own flag (postseason would crawl every school's schedule)
    by_id = {r.get("id"): r for r in records}
    try:
        import ncaa
        if not ncaa.LAST_RUN:
            raise LookupError("no season read in this run")
        post = lambda x, d: ncaa.postseason(x["home_team"], x["away_team"], d)
    except Exception:
        post = lambda x, d: bool((by_id.get(x["rec"]) or {}).get("playoff"))

    def one(d, must=False):
        try:
            listed, ok = listed_games(d, known, fetch), True
        except Exception as e:
            # today with no schedule either: fail as before (the build keeps the last scoreboard)
            if must and not any(r.get("date") == d.isoformat() for r in records):
                raise
            print(f"  scoreboard: Sidearm's list for {d} failed ({e}); the schedule's games only", file=sys.stderr)
            listed, ok = [], False
        out = merge(d, listed, records)
        for x in out:
            if not x["listed"]:
                continue
            try:
                x["playoff"] = bool(post(x, d.isoformat()))     # playoff overtime runs until a goal
            except Exception:
                x["playoff"] = False
            # pregame expected goals and shots (home team's view) for the live tracker on the phone
            if x["home_team"] in R["teams"] and x["away_team"] in R["teams"]:
                x["pre"] = pre_rates(R, x["home_team"], x["away_team"], 0.5 if x["neutral"] else 1.0)
        out.sort(key=lambda x: (x["start"] or "", x["home"]))
        return {"date": d.isoformat(), "games": out, "listing": ok}

    today, prev = one(day, must=True), one(day - timedelta(days=1))
    for x in prev["games"]:                        # yesterday's: what the rows show, no pregame rates (file size)
        x.pop("pre", None)
    return {"date": today["date"], "games": today["games"], "listing": today["listing"],
            "prev": prev, "next": one(day + timedelta(days=1))}


if __name__ == "__main__":
    with open(ratings.OUT) as f:
        R = json.load(f)
    sb = build(records=schedule_records(R), R=R)       # the last build's schedule, read only
    for part in (sb["prev"], sb, sb["next"]):
        print(f"{part['date']}: {len(part['games'])} games" + ("" if part["listing"] else " (Sidearm's list didn't load)"))
        for g in part["games"]:
            print(f"  {g['time'] or 'TBA':>9}  {g['away']} @ {g['home']}  feed: {g['folder']}"
                  + ("" if g["listed"] else "  (schedule only)") + (f"  final {g['final']['away']}-{g['final']['home']}" if g["final"] else ""))
