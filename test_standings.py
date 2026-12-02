#!/usr/bin/env python3
# Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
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


if __name__ == "__main__":
    unittest.main(verbosity=1)
