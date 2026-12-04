#!/usr/bin/env python3
"""The standings checks against today's real data: optional, never part of the publish gate.

test_standings.py checks the same rules on a frozen copy (fixtures/standings/), with a fixed "today",
so a date, a season turnover or a school's site being down can't stop a publish. This file runs the
same checks on whatever the saved schedule pages and box-score cache hold right now: worth a look
(python3 test.py --online), and the way to refresh the frozen copy:

  python3 test_standings_live.py            the live checks (they skip when today's data can't answer)
  python3 test_standings_live.py --freeze   rewrite fixtures/standings/<season>.json from today's saved data

Neither writes anything under data/ (the NCAA.com day store is put back as it was).
"""
import json
import os
import sys
import unittest
from collections import Counter
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ncaa       # noqa: E402
import netcache   # noqa: E402
import ratings    # noqa: E402
import standings  # noqa: E402

FIXTURES = os.path.join(HERE, "fixtures", "standings")
DAYS = os.path.join(HERE, "data", "ncaa-days.json")


class SavedOnly:
    """Read only what's saved (any age), never rewrite data/: the schedule store isn't saved and the
    NCAA.com day store is put back exactly as it was."""

    def __enter__(self):
        self.saved = (netcache.REFRESH, netcache.MAX_AGE, ncaa._save_schedules)
        netcache.REFRESH, netcache.MAX_AGE = False, 10 ** 9
        ncaa._save_schedules = lambda *a, **k: None
        self.days = open(DAYS, "rb").read() if os.path.exists(DAYS) else None
        return self

    def __exit__(self, *exc):
        netcache.REFRESH, netcache.MAX_AGE, ncaa._save_schedules = self.saved
        if self.days is not None and open(DAYS, "rb").read() != self.days:
            with open(DAYS, "wb") as f:
                f.write(self.days)


def member_game(g):
    return g["home"] in standings.MEMBERS and g["away"] in standings.MEMBERS


def freeze(season=None):
    """Today's saved inputs to the standings, members' games only, as one JSON fixture."""
    import tracker   # standings put the alert tracker's folder on the path
    season = season or ratings.SEASON
    with SavedOnly():
        sites = netcache.cached("team-sites.json", ratings.team_sites)
        sites = {t: sites[t] for t in standings.MEMBERS if t in sites}
        schedules = {}
        for team in standings.MEMBERS:
            name = f"schedule-{''.join(c for c in team.lower() if 'a' <= c <= 'z')}.html"   # as standings names it
            schedules[team] = tracker.parse_schedule(netcache._read(os.path.join(netcache.DIR, name)))
        played, remaining = ncaa.season_games(season)
    cache = json.load(open(ratings.CACHE))
    first = f"{season[:4]}-08-01"
    box = {k: g for k, g in cache["games"].items() if g["date"] >= first and member_game(
        dict(g, home=ratings.canon(g["names"][0]), away=ratings.canon(g["names"][1])) if g.get("names") else g)}
    keep = lambda gs: [{k: v for k, v in g.items() if not k.startswith("_")} for g in gs if member_game(g)]
    out = {"about": "Frozen inputs to the SUNYAC standings for test_standings.py (refresh: python3 "
                    "test_standings_live.py --freeze). Members' games only.",
           "season": season, "today": date.today().isoformat(), "sites": sites, "schedules": schedules,
           "season_games": {"played": keep(played), "remaining": keep(remaining)},
           "boxscores": {"games": box}}
    os.makedirs(FIXTURES, exist_ok=True)
    path = os.path.join(FIXTURES, f"sunyac-{season}.json")
    with open(path, "w") as f:
        json.dump(out, f, indent=0, sort_keys=True)
        f.write("\n")
    return path, out


class LiveData(unittest.TestCase):
    """The frozen tests' twins on today's data. A skip here only means today's data can't answer."""

    def test_every_member_plays_the_same_conference_schedule(self):
        if not os.path.exists(os.path.join(netcache.DIR, "team-sites.json")):
            self.skipTest("no saved schedules here yet (a build makes them)")
        with SavedOnly():
            try:
                sites = netcache.cached("team-sites.json", ratings.team_sites)
                rem = standings.remaining_games(sites)
                played = standings.played_games(json.load(open(ratings.CACHE)))
            except Exception as e:
                self.skipTest(f"schedules unavailable: {e}")
        today = date.today().isoformat()
        rem = [g for g in rem if g["date"] >= today]
        if len({g["home"] for g in rem} | {g["away"] for g in rem}) < len(standings.MEMBERS):
            self.skipTest("some members have no conference games left (season over?) or unreadable pages")
        n = Counter()
        for g in played + rem:
            n[g["home"]] += 1
            n[g["away"]] += 1
        self.assertEqual(len(set(n.values())), 1, dict(n))


if __name__ == "__main__":
    if "--freeze" in sys.argv:
        path, out = freeze()
        print(f"wrote {os.path.relpath(path, HERE)}: today {out['today']}, "
              f"{len(out['boxscores']['games'])} box scores, {len(out['season_games']['played'])} played and "
              f"{len(out['season_games']['remaining'])} coming members' games")
        sys.exit(0)
    unittest.main(verbosity=1)
