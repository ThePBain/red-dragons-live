#!/usr/bin/env python3
"""SUNYAC standings rules, checked against the official tables (via USCHO).  python3 test_standings.py"""
import json
import os
import random
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ratings     # noqa: E402
import standings   # noqa: E402
import ncaa        # noqa: E402

# tests read the saved schedules but never rewrite data/schedules/ (that's the build's job)
ncaa._save_schedules = lambda *a, **k: None


class Rules(unittest.TestCase):
    def test_points_match_the_2025_26_final_table(self):
        # USCHO 2025-26 SUNYAC women: W-L-T, OL (inside L), PTS. Every row must add up.
        table = {"Plattsburgh": (12, 1, 1, 0, 25), "Oswego": (8, 4, 2, 0, 18), "Cortland": (8, 4, 2, 0, 18),
                 "William Smith": (7, 7, 0, 2, 16), "Canton": (5, 6, 3, 1, 14), "Potsdam": (6, 7, 1, 0, 13),
                 "Buffalo State": (4, 9, 1, 1, 10), "Morrisville": (1, 13, 0, 0, 2)}
        for team, (w, l, t, ol, pts) in table.items():
            self.assertEqual(standings.points([w, l, t, ol]), pts, team)

    def test_head_to_head_breaks_a_tie(self):
        rec = {t: [0, 0, 0, 0] for t in standings.MEMBERS}
        rec["Oswego"] = [3, 1, 0, 0]
        rec["Cortland"] = [3, 1, 0, 0]
        h2h = {("Cortland", "Oswego"): 2}            # Cortland beat Oswego
        order = standings.rank(rec, h2h, random.Random(1))
        self.assertEqual(order[:2], ["Cortland", "Oswego"])

    def test_current_table_matches_official(self):
        # 2026-27 conference points as published on USCHO on 2026-11-28 (16 conference games played)
        official = {"Plattsburgh": 8, "Oswego": 6, "Cortland": 6, "Potsdam": 4, "Canton": 3,
                    "William Smith": 3, "Buffalo State": 2, "Morrisville": 1}
        cache = json.load(open(ratings.CACHE))
        played = [g for g in standings.played_games(cache) if g["date"] <= "2026-11-28"]
        if len(played) != 16:
            self.skipTest(f"cache has {len(played)} conference games through 2026-11-28, not 16")
        R = json.load(open(ratings.OUT))
        out = standings.simulate(played, [], R, sims=1)
        self.assertEqual({r["team"]: r["points"] for r in out["table"]}, official)


class Schedule(unittest.TestCase):
    def test_exhibitions_in_every_spelling(self):
        for s in ["Canton (EXH)", "Nazareth (Exhibition)", "Wilkes University (exhibition)", "Scrimmage: Utica"]:
            self.assertTrue(ratings.is_exhibition(s), s)
        for s in ["Exeter", "#3/2 Nazareth", "Plattsburgh", ""]:
            self.assertFalse(ratings.is_exhibition(s), s)

    def test_last_row_stops_at_its_own_end(self):
        # the page after the last game carries Sidearm's own "Live Postponed Cancelled Final" labels
        page = ('<ul><li class="sidearm-schedule-game a"><span>Feb 20</span><ul><li>Box</li></ul></li>'
                '<li class="sidearm-schedule-game b"><span>Feb 21</span><ul><li>Box</li><li>Recap</li></ul></li></ul>'
                '<div>Live Postponed Cancelled Final (Exhibition)</div>')
        rows = ratings.schedule_rows(page)
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[1].endswith("<li>Recap</li></ul></li>"), rows[1])
        self.assertFalse(any("Postponed" in r for r in rows))

    def test_every_member_plays_the_same_conference_schedule(self):
        # played + still to come, from the schools' own pages: a non-conference meeting between two
        # members (Plattsburgh-Potsdam, Jan 16) or an exhibition counted as SUNYAC makes these uneven
        import netcache
        from collections import Counter
        from datetime import date
        if not os.path.exists(os.path.join(netcache.DIR, "team-sites.json")):
            self.skipTest("no saved schedules here yet (a build makes them); the test doesn't fetch them itself")
        netcache.REFRESH, saved_age = False, netcache.MAX_AGE
        netcache.MAX_AGE = 10 ** 9                      # use the saved copies, however old: no network in tests
        self.addCleanup(setattr, netcache, "MAX_AGE", saved_age)
        try:
            sites = netcache.cached("team-sites.json", ratings.team_sites)
            rem = standings.remaining_games(sites)
            played = standings.played_games(json.load(open(ratings.CACHE)))
        except Exception as e:
            self.skipTest(f"schedules unavailable: {e}")
        today = date.today().isoformat()
        rem = [g for g in rem if g["date"] >= today]
        if len({g["home"] for g in rem} | {g["away"] for g in rem}) < len(standings.MEMBERS):
            self.skipTest("not every member's schedule was readable")
        n = Counter()
        for g in played + rem:
            n[g["home"]] += 1
            n[g["away"]] += 1
        self.assertEqual(len(set(n.values())), 1, dict(n))


if __name__ == "__main__":
    unittest.main(verbosity=1)
