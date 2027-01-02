#!/usr/bin/env python3
"""The team registry (registry/d3-womens-hockey/teams.json) and ids.py.   python3 test_registry.py

Ids are frozen: they're in URLs, saved follows and push subscriptions, so none may ever disappear or
change (fixtures/registry/d3-womens-hockey-ids.json is the list as frozen). Names match exactly."""
import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ids      # noqa: E402
import ncaa     # noqa: E402

FROZEN = ids.frozen_path("d3-womens-hockey")     # fixtures/registry/<league>-ids.json, one per league
FIELDS = ["id", "canon", "name", "short", "nickname", "conference", "site", "live_host", "color", "aliases"]


class Registry(unittest.TestCase):
    def setUp(self):
        self.reg = ids.load()
        self.teams = self.reg["teams"]

    def test_no_id_ever_disappears(self):
        with open(FROZEN) as f:
            frozen = json.load(f)["ids"]
        now = {t["id"]: t["canon"] for t in self.teams}
        self.assertEqual([i for i in frozen if i not in now], [], "ids are frozen: put the missing ones back")
        self.assertGreaterEqual(len(now), 79)

    def test_every_league_team_has_an_id(self):
        by = ids.by_canon()
        self.assertEqual([t for t in ncaa.TEAMS if t not in by], [])
        self.assertEqual(sorted(ids.canon_of(by[t]) for t in ncaa.TEAMS), sorted(ncaa.TEAMS))

    def test_shape(self):
        self.assertEqual((self.reg["league"], self.reg["sport"]), ("d3-womens-hockey", "whockey"))
        self.assertTrue(re.fullmatch(r"\d{4}-\d\d", self.reg["season"]))
        seen = set()
        for t in self.teams:
            self.assertEqual(list(t), FIELDS, t["id"])
            self.assertTrue(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", t["id"]), t["id"])
            self.assertNotIn(t["id"], seen)
            seen.add(t["id"])
            self.assertIn(t["conference"], ncaa.CONFERENCES)
            self.assertEqual(t["conference"], ncaa.CONF[t["canon"]])
            self.assertTrue(t["color"] is None or re.fullmatch(r"#[0-9a-f]{6}", t["color"]))
            self.assertIsNone(t["color"], "a color needs a recorded source (docs/data-contracts.md); none is recorded yet")
            self.assertTrue(t["short"] is None or re.fullmatch(r"[A-Z]{2,4}", t["short"]), t["short"])
            self.assertTrue(t["aliases"] and all(a == ids.norm(a) for a in t["aliases"]), t["id"])

    def test_an_alias_names_one_team(self):
        owner = {}
        for t in self.teams:
            for a in t["aliases"] + [ids.norm(t["canon"]), ids.norm(t["name"])]:
                self.assertIn(owner.setdefault(a, t["id"]), (t["id"],), f"{a!r}: {owner.get(a)} and {t['id']}")

    def test_names_schools_use(self):
        for name, want in [("SUNY Cortland", "cortland"), ("#13/14 Plattsburgh St.", "plattsburgh"),
                           ("RV / No. 15 Bowdoin College", "bowdoin"), ("Trinity College (Conn.)", "trinity"),
                           ("Concordia (Wis.)", "concordia-wisconsin"), ("Concordia-M'head", "concordia-moorhead"),
                           ("Johnson & Wales", "jwu"), ("Johnson and Wales", "jwu"), ("JWU", "jwu"),
                           ("University of Southern Maine", "southern-maine"), ("VTSU Castleton", "vermont-st-castleton"),
                           ("Connecticut College", "connecticut-col"), ("Conn. College", "connecticut-col"),
                           ("King's College (Pa.)", "king-s"), ("Wis.-River Falls", "wisconsin-river-falls"),
                           ("Hobart and William Smith Colleges", "william-smith"), ("Buffalo St.", "buffalo-state"),
                           ("Worcester State University", "worcester-st"), ("Colby College", "colby"),
                           ("Buffalo State", "buffalo-state"), ("king-s", "king-s"), ("Keene St", "keene-st")]:
            self.assertEqual(ids.id_of(name), want, name)

    def test_suny_official_and_former_names(self):
        # exact aliases, no fuzzy fallback: SUNY prefixes, official names, former names, NCAA.com's brackets
        for name, want in [("SUNY Oswego", "oswego"), ("SUNY Buffalo State", "buffalo-state"),
                           ("Buffalo State University", "buffalo-state"), ("SUNY Plattsburgh", "plattsburgh"),
                           ("SUNY Cortland", "cortland"), ("SUNY Potsdam", "potsdam"), ("SUNY Morrisville", "morrisville"),
                           ("Morrisville State College", "morrisville"), ("Castleton University", "vermont-st-castleton"),
                           ("Utica College", "utica"), ("St. John Fisher College", "st-john-fisher"),
                           ("Saint John Fisher", "st-john-fisher"), ("Trinity (Conn.)", "trinity"),
                           ("Johnson & Wales University (Providence)", "jwu"),
                           ("Saint Mary's University of Minnesota", "saint-mary-s"),
                           ("Trinity (CT)", "trinity"), ("Wesleyan (CT)", "wesleyan"), ("King's (PA)", "king-s"),
                           ("Bethel (MN)", "bethel"), ("Marian (WI)", "marian"), ("Saint Mary's (MN)", "saint-mary-s"),
                           ("Of Dubuque", "dubuque")]:
            self.assertEqual(ids.id_of(name), want, name)
        # still not a team: near misses of the new names
        for name in ("SUNY Buffalo", "SUNY", "Castleton", "Utica University Pioneers", "Trinity (Texas)",
                     "Wesleyan (Ill.)", "Saint Mary's (Calif.)", "State University of New York"):
            self.assertEqual(ids.id_of(name), {"Castleton": "vermont-st-castleton"}.get(name), name)

    def test_every_extra_alias_is_in_the_registry(self):
        # ids.EXTRA_ALIASES is where hand-added names live; the committed registry carries them all
        for team, names in ids.EXTRA_ALIASES.items():
            tid = ids.by_canon()[team]
            for n in names:
                self.assertEqual(ids.id_of(n), tid, n)

    def test_known_bad_merges_stay_apart(self):
        # ratings.canon matches single-word aliases at the start of a name; ids never do
        for name in ("Worcester Polytechnic Institute", "WPI", "Worcester", "Colby-Sawyer", "Colby-Sawyer College",
                     "Buffalo", "University at Buffalo", "Hobart", "Hobart College", "Connecticut", "UConn",
                     "University of Connecticut", "Boston College", "Boston University", "St. Lawrence", "Union College",
                     "Rensselaer", "Concordia", "Williams College B", "Saint Joseph's (Pa.)",
                     "St. Joseph's", "Westfield State", "Hiram Terriers"):
            self.assertIsNone(ids.id_of(name), name)
        # Roger Williams isn't Williams, nor Western Connecticut State Western New England
        self.assertEqual((ids.id_of("Roger Williams"), ids.id_of("Williams")), ("roger-williams", "williams"))
        self.assertEqual((ids.id_of("WestConn"), ids.id_of("Western New England")), ("westconn", "western-new-eng"))
        self.assertNotEqual(ids.id_of("Worcester State"), ids.id_of("WPI"))
        self.assertNotEqual(ids.id_of("Colby"), ids.id_of("Colby-Sawyer"))

    def test_matching_is_exact_never_a_prefix(self):
        for name in ("Oswego State Lakers", "Cortland Red Dragons", "Plattsburgh St Cardinals", "Utica University Pioneers",
                     "cortlan", "Elmira College Soaring Eagles", "New England College B"):
            self.assertIsNone(ids.id_of(name), name)
        self.assertEqual(ids.id_of("New England"), "new-england")
        self.assertEqual(ids.id_of("New England College"), "new-england-college")
        self.assertIsNone(ids.id_of(""))
        self.assertIsNone(ids.id_of(None))

    def test_the_2026_27_programs(self):
        # varsity from 2026-27 (ncaa.CONFERENCES says where each comes from): every scoreboard name NCAA.com
        # uses for them is a team with a page, in the conference its schedule marks
        for name, want, conf in [("Hiram", "hiram", "Independent"), ("Roger Williams", "roger-williams", "CNE"),
                                 ("Saint Joseph (CT)", "saint-joseph", "MASCAC"), ("University of Saint Joseph", "saint-joseph", "MASCAC"),
                                 ("WestConn", "westconn", "LEC"), ("Western Conn. St.", "westconn", "LEC"),
                                 ("Western Connecticut", "westconn", "LEC")]:        # Keene State's schedule
            self.assertEqual(ids.id_of(name), want, name)
            self.assertEqual(ncaa.ratings.canon(name), ids.entry(want)["canon"], name)
            self.assertEqual(ids.entry(want)["conference"], conf, name)
            self.assertIn(ids.entry(want)["canon"], ncaa.TEAMS)
        self.assertEqual(ncaa.KNOWN_OUTSIDE, {"Westfield St."})
        with open(os.path.join(HERE, "data", "ncaa-days.json")) as f:
            days = json.load(f)
        names = {x for k, v in days.items() if "2026-08-01" <= k <= "2026-12-04" and isinstance(v, dict) for r in v["games"] for x in (r["h"], r["a"])}
        unmatched = sorted(n for n in names if ncaa.ratings.canon(n) not in ncaa.CONF and n not in ncaa.KNOWN_OUTSIDE)
        self.assertEqual(unmatched, [], "NCAA.com names to Dec 4, 2026 that aren't teams here (later ones: the health check)")

    def test_slugs_come_from_the_registry(self):
        import teams
        for t in self.teams:
            self.assertEqual(teams.slug(t["canon"]), t["id"])

    def test_the_draft_keeps_every_id(self):
        # ids.py --draft rebuilds from today's sources for review; it must keep the committed ids
        d = ids.draft()
        self.assertEqual({t["canon"]: t["id"] for t in d["teams"]}, ids.by_canon())
        # ...and the committed abbreviations (before Dec 4, 2026 it went back to the most-used box-score code,
        # which five pairs of teams share)
        self.assertEqual({t["id"]: t["short"] for t in d["teams"]}, {t["id"]: t["short"] for t in self.teams})

    def test_each_abbreviation_names_one_team(self):
        # two teams under one code can't be told apart on a chart or a score line: the registry had Anna Maria and
        # Albertus Magnus both AMC, Hamline and Hamilton HAM, Williams and Wilkes WIL, Trinity and Trine TRI,
        # Concordia (Minn.) and Connecticut College CON
        shorts = [t["short"] for t in self.teams if t["short"]]
        self.assertEqual(len(shorts), len(set(shorts)), sorted(s for s in shorts if shorts.count(s) > 1))
        by = {t["id"]: t["short"] for t in self.teams}
        self.assertEqual([by[k] for k in ("anna-maria", "albertus-magnus", "hamilton", "hamline", "wilkes", "williams",
                                          "trine", "trinity", "connecticut-col", "concordia-moorhead")],
                         ["AMC", "ALB", "HAM", "HU", "WIL", "WC", "TRI", "TC", "CON", "CC"])
        # a new team's code never takes one already in use
        from collections import Counter
        old = {t["canon"]: t for t in self.teams}
        self.assertEqual(ids._free_code(Counter({"AMC": 9, "AMA": 2}), old), "AMA")
        self.assertIsNone(ids._free_code(Counter({"HAM": 9}), old))
        # and the build refuses a duplicate rather than publish it
        import teams
        saved = ids.entry("williams")["short"]
        try:
            ids.entry("williams")["short"] = "WIL"
            with self.assertRaises(ValueError):
                teams.short_names()
        finally:
            ids.entry("williams")["short"] = saved
        self.assertEqual(len(set(teams.short_names().values())), len(teams.short_names()))


class Scoreboard(unittest.TestCase):
    def test_league_games_are_kept_by_registry_membership(self):
        import scoreboard
        # games a Division I keyword list hid
        for home, away in [("Southern Maine", "Plymouth State"), ("Connecticut College", "Wesleyan"),
                           ("Concordia University Wisconsin", "Marian"), ("Vermont State Castleton", "Norwich"),
                           ("Johnson & Wales", "Nichols")]:
            self.assertTrue(scoreboard.in_league(home, away), (home, away))
        # both sides under SUNY-prefixed, official or former names: neither is the pipeline's spelling
        for home, away in [("SUNY Oswego", "SUNY Buffalo State"), ("Buffalo State University", "SUNY Plattsburgh"),
                           ("Castleton University", "Utica College"), ("St. John Fisher College", "Morrisville State College"),
                           ("Trinity (Conn.)", "Johnson & Wales University (Providence)")]:
            self.assertTrue(scoreboard.in_league(home, away), (home, away))
        # a Division I game a listing labels DIII
        for home, away in [("Union College", "Rensselaer"), ("Connecticut", "Providence"), ("Maine", "Vermont"),
                           ("SUNY Buffalo", "Syracuse")]:
            self.assertFalse(scoreboard.in_league(home, away), (home, away))

    def test_a_game_listed_under_suny_names_is_kept_with_ids(self):
        # build() from a canned aggregator day (no network): both teams under SUNY/former names, plus the
        # same game listed again by the other school under the pipeline's names (kept once)
        import scoreboard
        from datetime import date
        day = [{"id": 1, "sport": {"shortname": "whockey"}, "division": {"name": "DIII"},
                "home_team": {"name": "SUNY Oswego"}, "away_team": {"name": "#3 SUNY Buffalo State"},
                "date_info": {"datetime_utc": "2026-12-05T19:00:00Z", "time": "2 p.m."},
                "media": {"livestats": "https://sidearmstats.com/oswego/whockey/"}},
               {"id": 2, "sport": {"shortname": "whockey"}, "division": {"name": "DIII"},
                "home_team": {"name": "Oswego State"}, "away_team": {"name": "Buffalo St."},
                "date_info": {"datetime_utc": "2026-12-05T19:00:00Z", "time": "2:00 PM"}, "media": {}},
               {"id": 3, "sport": {"shortname": "whockey"}, "division": {"name": "DIII"},
                "home_team": {"name": "Castleton University"}, "away_team": {"name": "Utica College"},
                "date_info": {"datetime_utc": "2026-12-05T23:00:00Z", "time": "6 PM"}, "media": {}}]
        saved = scoreboard.day_games
        scoreboard.day_games = lambda d: day
        self.addCleanup(setattr, scoreboard, "day_games", saved)
        import ncaa
        saved_post = ncaa.postseason
        ncaa.postseason = lambda *a, **k: False          # no schedule crawl
        self.addCleanup(setattr, ncaa, "postseason", saved_post)
        games = scoreboard.build(date(2026, 12, 5))["games"]
        self.assertEqual([(g["home_id"], g["away_id"]) for g in games],
                         [("oswego", "buffalo-state"), ("vermont-st-castleton", "utica")])
        self.assertEqual([(g["home_team"], g["away_team"]) for g in games],
                         [("Oswego", "Buffalo State"), ("Vermont St Castleton", "Utica")])
        self.assertEqual(games[0]["folder"], "oswego")


if __name__ == "__main__":
    unittest.main(verbosity=1)
