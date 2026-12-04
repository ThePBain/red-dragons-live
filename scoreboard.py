#!/usr/bin/env python3
"""Today's Division III women's hockey games with live stats, for the site's D3 scoreboard.

Sidearm's cross-school list gives every game with a live stats link; this keeps women's hockey
games marked DIII that involve a team in the league registry (ids.py: names matched exactly, so a
Division I game a listing mislabels DIII stays out), finds each one's live feed folder (from the
link itself, else the committed data/live-folders.json via livehost.py: no lookups during a build),
and writes them for the phone app, which then reads each game's live feed directly.
  python3 scoreboard.py            # today (Eastern)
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
    return ids.canon_of(tid) if tid else ratings.canon(name)


def teams_of(home, away):
    """'A vs. B' as the away name means a neutral-site game between A and B."""
    if re.search(r"\bvs\.?\s", away):
        a, b = re.split(r"\s+vs\.?\s+", away, maxsplit=1)
        return clean(a), clean(b), home
    return clean(away), home, None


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


def build(day=None):
    day = day or datetime.now(ET).date()
    known = livehost.load()
    out = []
    for g in day_games(day):
        if (g.get("sport") or {}).get("shortname") != "whockey":
            continue
        host, listed_away = clean((g.get("home_team") or {}).get("name")), (g.get("away_team") or {}).get("name") or ""
        away, home, site = teams_of(host, listed_away)
        if (g.get("division") or {}).get("name") != "DIII" or not in_league(home, away):
            continue
        link = (g.get("media") or {}).get("livestats") or ""
        folder = folder_for(link, known)
        info = g.get("date_info") or {}
        key = (info.get("datetime_utc"), frozenset((canon(home), canon(away))))
        prev = next((x for x in out if x["_key"] == key), None)
        if prev:                                   # the same game listed by both schools
            if not prev["folder"] and folder:
                prev.update(folder=folder, link=link)
            continue
        out.append({"id": g.get("id"), "start": info.get("datetime_utc"), "time": tidy_time(info.get("datetime_utc"), info.get("time")),
                    "home": home, "away": away, "home_team": canon(home), "away_team": canon(away),
                    "home_id": ids.id_of(home), "away_id": ids.id_of(away),       # registry ids (None: not a league team)
                    "site": site, "folder": folder, "link": link, "_key": key})
    with open(ratings.OUT) as f:
        R = json.load(f)
    try:
        import ncaa
        post = lambda x: ncaa.postseason(x["home_team"], x["away_team"], day.isoformat())
    except Exception:
        post = lambda x: False
    for x in out:
        del x["_key"]
        try:
            x["playoff"] = bool(post(x))             # playoff overtime runs until a goal
        except Exception:
            x["playoff"] = False
        # pregame expected goals and shots (home team's view) for the live tracker on the phone
        if x["home_team"] in R["teams"] and x["away_team"] in R["teams"]:
            x["pre"] = pre_rates(R, x["home_team"], x["away_team"], 0.5 if x["site"] else 1.0)
    out.sort(key=lambda x: (x["start"] or "", x["home"]))
    return {"date": day.isoformat(), "games": out}


if __name__ == "__main__":
    sb = build()
    print(f"{sb['date']}: {len(sb['games'])} D3 women's games with live stats")
    for g in sb["games"]:
        print(f"  {g['time']:>9}  {g['away']} @ {g['home']}  feed: {g['folder']}")
