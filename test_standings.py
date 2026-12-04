#!/usr/bin/env python3
"""SUNYAC standings rules, checked against the official tables (via USCHO).  python3 test_standings.py

Hermetic and timeless: the checks that need this season's games read a frozen copy of the saved
schedule pages, labels and box scores (fixtures/standings/), with "today" fixed to the day it was
taken. No clock, no network, nothing under data/ read or written, so the calendar (the regular season
ending Feb 20, the Aug 1 season turnover), a corrected box score or one school's site being down can't
skip or fail them. The same checks on today's real data: python3 test_standings_live.py (optional).
"""
import contextlib
import datetime
import json
import os
import random
import sys
import types
import unittest
from collections import Counter
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ratings     # noqa: E402
import standings   # noqa: E402
import ncaa        # noqa: E402
import netcache    # noqa: E402
import tracker     # noqa: E402  (standings put the alert tracker's folder on the path)

# tests read the saved schedules but never rewrite data/schedules/ (that's the build's job)
ncaa._save_schedules = lambda *a, **k: None
FIXTURE = os.path.join(HERE, "fixtures", "standings", "sunyac-2026-27.json")
REAL_DATE = datetime.date
# ratings with every team at the league average (ratings.json's shape): the points so far come from the games
# played alone, so the table checks never read data/ratings.json, which every cloud update rewrites
AVERAGE = {"model": {"goals": [1.0, 0.1, {}, {}], "shots": [3.3, 0.05, {}, {}]},
           "blend_goal_weight": 0.5, "shooting_pct": 0.08, "teams": {}}


def load_fixture():
    with open(FIXTURE) as f:
        return json.load(f)


@contextlib.contextmanager
def frozen(fx):
    """The standings code run on the fixture: its "today", its schedule pages (already read), its
    labelled season games. Nothing reaches the network, the clock or data/."""
    day = REAL_DATE.fromisoformat(fx["today"])

    class Day(REAL_DATE):
        @classmethod
        def today(cls):
            return cls(day.year, day.month, day.day)

    clock = types.ModuleType("datetime")          # what "from datetime import date" sees inside standings
    clock.__dict__.update({k: getattr(datetime, k) for k in dir(datetime) if not k.startswith("__")})
    clock.date = Day
    pages = {f"schedule-{''.join(c for c in t.lower() if 'a' <= c <= 'z')}.html": t for t in fx["schedules"]}

    def cached(name, fetch, max_age=None):
        if name not in pages:
            raise AssertionError(f"the standings asked for {name}, which the fixture doesn't have")
        return name

    labelled = (fx["season_games"]["played"], fx["season_games"]["remaining"])
    with mock.patch.dict(sys.modules, {"datetime": clock}), \
            mock.patch.object(netcache, "cached", cached), \
            mock.patch.object(tracker, "parse_schedule", lambda name: [dict(g) for g in fx["schedules"][pages[name]]]), \
            mock.patch.object(ncaa, "season_games", lambda *a, **k: tuple([dict(g) for g in gs] for gs in labelled)):
        yield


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
        # 2026-27 conference points as published on USCHO on 2026-11-28 (16 conference games played),
        # from the frozen box scores and schedule labels (a later correction can't make this skip)
        official = {"Plattsburgh": 8, "Oswego": 6, "Cortland": 6, "Potsdam": 4, "Canton": 3,
                    "William Smith": 3, "Buffalo State": 2, "Morrisville": 1}
        fx = load_fixture()
        with frozen(fx):
            played = [g for g in standings.played_games(fx["boxscores"]) if g["date"] <= "2026-11-28"]
            self.assertEqual(len(played), 16, [(g["date"], g["home"], g["away"]) for g in played])
            out = standings.simulate(played, [], AVERAGE, sims=1)
        self.assertEqual({r["team"]: r["points"] for r in out["table"]}, official)

    def test_a_non_conference_meeting_of_members_is_left_out(self):
        # Plattsburgh-Potsdam on Jan 16, 2027: both schedule pages say non-conference
        fx = load_fixture()
        with frozen(fx):
            rem = standings.remaining_games(fx["sites"])
        self.assertTrue(any(g.get("conf") is False for g in fx["season_games"]["remaining"]))
        self.assertFalse([g for g in rem if {g["home"], g["away"]} == {"Plattsburgh", "Potsdam"}
                          and g["date"] in ("2027-01-15", "2027-01-16", "2027-01-17")], rem)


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
        # played + still to come, from the schools' own pages (frozen): a non-conference meeting between
        # two members (Plattsburgh-Potsdam, Jan 16) or an exhibition counted as SUNYAC makes these uneven
        fx = load_fixture()
        with frozen(fx):
            rem = standings.remaining_games(fx["sites"])
            played = standings.played_games(fx["boxscores"])
        self.assertTrue(rem and all(g["date"] >= fx["today"] for g in rem))
        self.assertEqual({g["home"] for g in rem} | {g["away"] for g in rem}, set(standings.MEMBERS))
        n = Counter()
        for g in played + rem:
            n[g["home"]] += 1
            n[g["away"]] += 1
        self.assertEqual(len(set(n.values())), 1, dict(n))

    def test_the_fixture_reads_the_same_on_any_day(self):
        # the frozen "today" decides what is still to come, not the real clock: the same answer on the
        # day it was taken, after the regular season's last conference game and in the next season
        fx = load_fixture()
        answers = []
        for real_day in ("2026-12-04", "2027-02-25", "2027-08-02"):
            class RealClock(REAL_DATE):          # what the computer's clock would say
                @classmethod
                def today(cls, d=real_day):
                    return REAL_DATE.fromisoformat(d)
            with mock.patch.object(datetime, "date", RealClock), frozen(fx):
                answers.append(len(standings.remaining_games(fx["sites"])))
        self.assertEqual(len(set(answers)), 1, answers)
        self.assertGreater(answers[0], 0)


if __name__ == "__main__":
    unittest.main(verbosity=1)
