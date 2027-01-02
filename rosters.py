#!/usr/bin/env python3
"""Players' full names from the schools' own roster pages, for every team whose site can be read.

Box scores name most players by initial ("C. BERTRAND"). A Sidearm school's roster page
(https://<site>/sports/womens-ice-hockey/roster) lists each player's number, first and last name; a box-score
player matched to it (same number and the same initial and last name, or, without a number match, the only
roster player with that initial and last name) gets her full name. Sites this project never reads
(livehost.never_fetch: PrestoSports schools, goamcats.com) are skipped, so their players keep the initials.

The pages are kept with the net cache (netcache: data/cache, not committed); what they say is kept in a
committed file, data/rosters.json, so builds (the cloud too) read names without fetching anything:
  {"season": "2026-27", "teams": {team id: {"read": "YYYY-MM-DD" or null (never read), "checked"?: "YYYY-MM-DD"
                                            (last tried, when that read nothing), "url": str or null,
                                            "players": [[num or "", first, last], ...]}}}
A team whose page couldn't be read keeps the names read before. Builds only read the file (names_for);
the Mac refreshes it:
  python3 rosters.py --refresh          read every team due again (a week since its last read), at most one
                                        request a second
  python3 rosters.py --refresh --force  read them all
  python3 rosters.py                    how many teams and players have names
"""
import html
import json
import os
import re
import sys
import time
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import league  # noqa: E402
import paths  # noqa: E402
_L = league.current()               # read once, here (registry/<league>/league.json)
PATH = paths.repo_data(HERE, "rosters.json", league=_L)
PATHS = tuple(_L.roster_paths)      # tried in order; a path's place is part of its cached page's name
TTL = 7              # days before a team's roster is read again
PAUSE = 1.0          # seconds between requests

_CARD = re.compile(r'<li[^>]*class="[^"]*sidearm-list-card-item[^"]*"', re.I)
_FIRST = re.compile(r'sidearm-roster-player-first-name"[^>]*>\s*([^<]*?)\s*<', re.I)
_LAST = re.compile(r'sidearm-roster-player-last-name"[^>]*>\s*([^<]*?)\s*<', re.I)
_NUM = re.compile(r'sidearm-roster-player-jersey(?:-number)?\b[^"]*"[^>]*>\s*(?:<span[^>]*>)?\s*(\d{1,2})\s*<', re.I)
def parse(page):
    """[[number or "", first name, last name]] for every player on a Sidearm roster page (its card list; coaches'
    and staff cards, which share the layout, are left out)."""
    out = []
    starts = [m.start() for m in _CARD.finditer(page or "")]
    for i, s in enumerate(starts):
        p = _classic(page[s:starts[i + 1] if i + 1 < len(starts) else len(page)])
        if p and p not in out:
            out.append(p)
    return out


def _clean(x):
    return re.sub(r"\s+", " ", html.unescape(x or "")).strip()


_STAFF = re.compile(r"/roster/(?:coaches|staff)/", re.I)     # coaches' and staff cards use the players' layout too


def _classic(card):
    if _STAFF.search(card):
        return None
    f, l = _FIRST.search(card), _LAST.search(card)
    if not (f and l and _clean(l.group(1))):
        return None
    n = _NUM.search(card)
    return [n.group(1) if n else "", _clean(f.group(1)), _clean(l.group(1))]


# ---------------------------------------------------------------- matching box-score names

def _key(name):
    """(first initial, LAST NAME without spaces or punctuation): "C. BERTRAND", ". Caroline Bertrand",
    "Caroline Bertrand" and "BERTRAND, CAROLINE" all give ("C", "BERTRAND")."""
    import teams
    i, last = teams.name_key(name)
    return i, re.sub(r"[^A-Z]", "", last.upper())


def full_name(name, num, players):
    """The roster's full name for a box-score player (name as the box score writes it, num her number), or None.
    Same number and the same initial and last name; or, when no roster player wears that number with that name,
    the one roster player with that initial and last name. A name the box score already writes in full is kept."""
    if not players or not name:
        return None
    k = _key(name)
    if not k[1]:
        return None
    same = [p for p in players if _key(f"{p[1]} {p[2]}") == k or (not k[0] and _key(f"{p[1]} {p[2]}")[1] == k[1])]
    hit = [p for p in same if num and p[0] == str(num).lstrip("0")] or (same if len(same) == 1 else [])
    if len(hit) != 1:
        return None
    return f"{hit[0][1]} {hit[0][2]}"


def names_for(team_id, data=None):
    """The roster players ([[num, first, last]]) read for a team, or [] (no readable roster)."""
    data = load() if data is None else data
    return ((data.get("teams") or {}).get(team_id) or {}).get("players") or []


# ---------------------------------------------------------------- the committed file

def load(path=None):
    try:
        with open(path or PATH) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save(data, path=None):
    path = path or PATH
    with open(path + ".tmp", "w") as f:
        json.dump(data, f, indent=0, sort_keys=True, ensure_ascii=False)
        f.write("\n")
    os.replace(path + ".tmp", path)


def refresh(fetch=None, path=None, today=None, force=False, sleep=time.sleep, pause=PAUSE, log=None, season=None):
    """Read every team's roster page that's due (TTL days since its last read; all with force) and save what
    they say. One request at a time, `pause` seconds apart; never-fetch sites are skipped. Returns the data."""
    import ids
    import livehost
    import netcache
    import ratings
    season = season or ratings.SEASON
    today = today or date.today().isoformat()
    data = load(path)
    if data.get("season") != season:
        data = {"season": season, "teams": {}}
    teams_ = data.setdefault("teams", {})
    asked = False
    for tid in ids.all_ids():
        site = ids.entry(tid).get("site")
        old = teams_.get(tid)
        if not site or livehost.never_fetch(site):
            if old:
                teams_.pop(tid)
            continue
        last = max((old or {}).get("read") or "", (old or {}).get("checked") or "")
        if last and not force and (date.fromisoformat(today) - date.fromisoformat(last)).days < TTL:
            continue
        players, url = [], None
        root = site.rstrip("/")
        for p in PATHS:
            u = root + p
            name = f"roster-{re.sub(r'[^a-z0-9]', '', root.lower())}-{PATHS.index(p)}.html"
            try:
                if fetch:
                    if asked and pause:
                        sleep(pause)
                    asked = True
                    page = fetch(u)
                else:
                    def get(u=u):
                        nonlocal asked
                        if asked and pause:
                            sleep(pause)
                        asked = True
                        return ratings.get(u)
                    page = netcache.cached(name, get, max_age=0 if force else TTL * 86400)
            except Exception as e:  # noqa: BLE001 - a missing page, a block, an outage
                if log:
                    log(f"  {tid}: {u}: {type(e).__name__} {getattr(e, 'code', '')}".rstrip())
                continue
            players = parse(page)
            if players:
                url = u
                break
        if players:
            teams_[tid] = {"read": today, "url": url, "players": players}
        elif old:
            old["checked"] = today                  # nothing read: keep the names read before
        else:
            teams_[tid] = {"read": None, "checked": today, "url": None, "players": []}     # tried again in a week
        if log:
            log(f"  {tid}: {len(players)} players" + ("" if players else (" (kept the last read)" if old else "")))
    save(data, path)
    return data


def main(argv):
    if "--refresh" in argv:
        d = refresh(force="--force" in argv, log=print)
    else:
        d = load()
    t = d.get("teams") or {}
    print(f"{len(t)} teams, {sum(len(v['players']) for v in t.values())} players with full names ({d.get('season')})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
