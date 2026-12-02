#!/usr/bin/env python3
# Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
"""Today's Division III women's hockey games with live stats, for the site's D3 scoreboard.

Sidearm's cross-school list gives every game with a live stats link; this keeps women's hockey
games marked DIII (or involving a team in the D3 ratings), resolves each one's live feed folder,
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
import netcache  # noqa: E402
import paths     # noqa: E402
import ratings   # noqa: E402

sys.path.insert(0, paths.TRACKER)
ET = ZoneInfo("America/New_York")
AGG = "https://aggregation-service.sidearmsports.com/services/games.ashx?"
# Division I women's programs: some listings label their games DIII by mistake
D1 = ("boston college", "boston university", "brown", "clarkson", "colgate", "cornell", "dartmouth", "harvard",
      "princeton", "quinnipiac", "rensselaer", "rpi", "st. lawrence", "st lawrence", "union", "yale", "connecticut",
      "uconn", "holy cross", "maine", "merrimack", "new hampshire", "northeastern", "providence", "vermont",
      "assumption", "franklin pierce", "liu", "long island", "saint anselm", "saint michael", "sacred heart",
      "stonehill", "mercyhurst", "penn state", "rit", "robert morris", "syracuse", "lindenwood", "delaware",
      "minnesota", "ohio state", "st. cloud", "st cloud", "st. thomas", "wisconsin", "bemidji", "post university")


def is_d1(name):
    n = name.lower()
    if "wisconsin-" in n or "minnesota-morris" in n:     # UW-Superior, UW-River Falls etc. are D3
        return False
    return any(re.search(rf"\b{re.escape(k)}\b", n) for k in D1)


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


def folder_for(link, known):
    m = re.search(r"sidearmstats\.com/([^/?]+)/", link)
    if m:
        return m.group(1)
    if "/sidearmstats/" not in link:
        return None
    site = re.match(r"https?://[^/]+", link).group(0)
    if site in known:
        return known[site]
    import tracker
    try:
        f = tracker.discover_folder(link, "whockey")
    except Exception:
        f = None
    known[site] = f
    return f


def clean(name):
    return re.sub(r"^\(?(?:#|No\.)\s*\d+\)?\s*|\(RV\)\s*", "", (name or "").strip())


def pre_rates(R, us, them, hf):
    """Expected goals and shots per 60 for `us` against `them` (hf: 1 home, 0.5 neutral)."""
    m = R["model"]
    gm, sm = tuple(m["goals"]), tuple(m["shots"])
    w, pct = R["blend_goal_weight"], R["shooting_pct"]
    return {"us": round(ratings.blended(gm, sm, pct, w, us, them, hf), 3),
            "them": round(ratings.blended(gm, sm, pct, w, them, us, 1 - hf), 3),
            "usShots": round(ratings.expect(sm, us, them, hf), 2), "themShots": round(ratings.expect(sm, them, us, 1 - hf), 2)}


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
    known = netcache.cached("scoreboard-folders.json", lambda: {}, max_age=10 ** 9)
    out = []
    for g in day_games(day):
        if (g.get("sport") or {}).get("shortname") != "whockey":
            continue
        host, listed_away = clean((g.get("home_team") or {}).get("name")), (g.get("away_team") or {}).get("name") or ""
        away, home, site = teams_of(host, listed_away)
        if (g.get("division") or {}).get("name") != "DIII" or is_d1(home) or is_d1(away):
            continue
        link = (g.get("media") or {}).get("livestats") or ""
        folder = folder_for(link, known)
        info = g.get("date_info") or {}
        key = (info.get("datetime_utc"), frozenset((ratings.canon(home), ratings.canon(away))))
        prev = next((x for x in out if x["_key"] == key), None)
        if prev:                                   # the same game listed by both schools
            if not prev["folder"] and folder:
                prev.update(folder=folder, link=link)
            continue
        out.append({"id": g.get("id"), "start": info.get("datetime_utc"), "time": tidy_time(info.get("datetime_utc"), info.get("time")),
                    "home": home, "away": away, "home_team": ratings.canon(home), "away_team": ratings.canon(away), "site": site, "folder": folder, "link": link, "_key": key})
    with open(os.path.join(netcache.DIR, "scoreboard-folders.json"), "w") as f:
        json.dump(known, f)
    R = json.load(open(ratings.OUT))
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
