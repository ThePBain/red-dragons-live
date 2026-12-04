#!/usr/bin/env python3
"""NCAA projection checks against real results.  python3 test_ncaa.py

Fixtures are every D3 women's game from the last two seasons (from the schools' schedule pages)."""
import json
import os
import random
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ncaa   # noqa: E402

FIX = os.path.join(HERE, "data", "ncaa-fixtures")


def games(season):
    return json.load(open(os.path.join(FIX, f"{season}.json")))


class NPI(unittest.TestCase):
    def test_matches_the_first_official_table(self):
        # NCAA D3 women's NPI published Feb. 2025 (games through Feb. 9), top 15 as reproduced by The Ice Garden
        official = {"Middlebury": 64.867, "Augsburg": 61.993, "Gustavus Adolphus": 61.78, "Amherst": 60.959,
                    "Wisconsin-River Falls": 60.888, "Plattsburgh": 60.493, "Oswego": 60.428, "Endicott": 59.94,
                    "Cortland": 59.525, "Colby": 59.484, "St. Norbert": 58.619, "Bowdoin": 58.565, "Adrian": 57.997,
                    "Wilkes": 57.647, "Arcadia": 57.453}
        v = ncaa.npi([g for g in games("2024-25") if g["date"] <= "2025-02-09"])
        err = [abs(v[t] - x) for t, x in official.items()]
        self.assertLess(sum(err) / len(err), 0.8)
        self.assertEqual(max(v, key=v.get), "Middlebury")

    def test_picks_the_2026_at_large_teams(self):
        v = ncaa.npi([g for g in games("2025-26") if g["date"] <= "2026-03-08"])
        aq = {"Endicott", "Wilkes", "Saint Benedict", "Amherst", "Plattsburgh", "Elmira", "Adrian"}
        real = {"Augsburg", "Hamline", "Nazareth", "Norwich", "Williams", "Wisconsin-River Falls"}
        pick = [t for t in sorted(v, key=lambda t: -v[t]) if t not in aq][:ncaa.AT_LARGE]
        self.assertGreaterEqual(len(set(pick) & real), 5, pick)


class Conferences(unittest.TestCase):
    def table(self, conf):
        m = set(ncaa.CONFERENCES[conf])
        return ncaa.conference_table(conf, [g for g in games("2025-26") if g["home"] in m and g["away"] in m and g["conf"]])

    def test_sunyac_points_match_official(self):
        _, pts = self.table("SUNYAC")
        # official 2025-26 (William Smith's one OT loss isn't on the schedule pages, so it's left out)
        for t, x in {"Plattsburgh": 25, "Oswego": 18, "Cortland": 18, "Canton": 14, "Potsdam": 13,
                     "Buffalo State": 10, "Morrisville": 2}.items():
            self.assertEqual(pts[t], x, t)

    def test_2026_seeds(self):
        self.assertEqual(self.table("UCHC")[0][:4], ["Nazareth", "Elmira", "Utica", "Albertus Magnus"])
        self.assertEqual(self.table("MAC")[0][:4], ["Wilkes", "Arcadia", "Lebanon Valley", "Alvernia"])
        self.assertEqual(self.table("NCHA")[0][:4], ["Adrian", "Concordia Wisconsin", "St. Norbert", "Lake Forest"])

    def test_every_format_crowns_a_seeded_team(self):
        R = json.load(open(ncaa.ratings.OUT))
        S = ncaa.Season(R, random.Random(3))
        for c in ncaa.AQ_CONFERENCES:
            seeds = ncaa.CONFERENCES[c][:8]
            champ, played = ncaa.conference_tournament(c, seeds, S)
            self.assertIn(champ, seeds)
            self.assertTrue(all(g["post"] for g in played))


class Bracket(unittest.TestCase):
    def test_shape_and_no_conference_rematch(self):
        field = {t: 70 - i for i, t in enumerate(["Wisconsin-River Falls", "Norwich", "Nazareth", "Wilkes", "Amherst",
                                                   "Augsburg", "Plattsburgh", "Hamline", "Williams", "Adrian",
                                                   "Endicott", "Elmira", "Saint Benedict"])}
        br = ncaa.build_bracket(field)
        self.assertEqual(br["seeds"], ["Wisconsin-River Falls", "Norwich", "Nazareth"])
        self.assertEqual(len(br["first_round"]), 5)
        teams = [t for g in br["first_round"] for t in g]
        self.assertEqual(sorted(teams + br["seeds"]), sorted(field))
        for h, v in br["first_round"]:
            self.assertNotEqual(ncaa.CONF[h], ncaa.CONF[v])
            self.assertGreater(field[h], field[v])


class WhatMatters(unittest.TestCase):
    def test_finds_real_effects_and_ignores_noise(self):
        rnd = random.Random(5)
        todo = [{"date": "2026-12-01", "home": "Williams", "away": "Cortland", "conf": False},
                {"date": "2026-12-02", "home": "Oswego", "away": "Potsdam", "conf": True},     # matters
                {"date": "2026-12-03", "home": "Hamline", "away": "Bethel", "conf": True}]     # doesn't
        outs = []
        for _ in range(6000):
            res = bytes(rnd.choice((0, 0, 1, 2, 2)) for _ in todo)
            p_field = 0.3 + (0.2 if res[0] == 2 else 0) + (0.1 if res[1] == 2 else 0)
            outs.append((res, {"field": rnd.random() < p_field, "aq": False, "seed": 2, "wins": 0}))
        m = ncaa.what_matters(todo, outs, "Cortland", "2026-11-30")
        names = [(g["home"], g["away"]) for g in m["games"]]
        self.assertIn(("Williams", "Cortland"), names)          # Cortland's own games always listed
        self.assertIn(("Oswego", "Potsdam"), names)
        self.assertNotIn(("Hamline", "Bethel"), names)


class HonestAccuracy(unittest.TestCase):
    def test_last_season_out_of_sample(self):
        # every 2025-26 game predicted from earlier games only, settings as they are now; a change
        # that makes this worse than 0.76 (or no better than ignoring last season) fails the publish
        sys.path.insert(0, os.path.join(HERE, "tools"))
        import evaluate
        games = evaluate.season_games("2025-26")
        S = dict(ncaa.ratings.SETTINGS)
        now = evaluate.score(evaluate.walk(games, "2025-26", S, "current"))
        old = evaluate.score(evaluate.walk(games, "2025-26", dict(S, prior_scale=[0, 0]), "no carry-over"))
        self.assertLess(now["log_loss"], 0.76)
        self.assertLess(now["log_loss"], old["log_loss"])


class Merging(unittest.TestCase):
    def rec(self, d, h, a, gh, ga, *srcs):
        return {"date": d, "home": h, "away": a, "gh": gh, "ga": ga, "_srcs": set(srcs)}

    def test_score_disagreement_counts_once_home_copy_wins(self):
        m = [self.rec("2026-11-20", "Cortland", "Oswego", 3, 2, "Cortland"),
             self.rec("2026-11-20", "Cortland", "Oswego", 3, 1, "Oswego")]
        out = ncaa._settle_disagreements(m)
        self.assertEqual(len(out), 1)
        self.assertEqual((out[0]["gh"], out[0]["ga"]), (3, 2))
        self.assertEqual(len(ncaa.DISAGREEMENTS), 1)

    def test_schedule_pages_a_day_apart(self):
        # Cortland lists Oswego on Fri, Oswego lists it on Sat: one game. A real series (both list both days): two.
        def pages(listing):
            saved = ncaa.team_games
            ncaa.team_games = lambda team, site, season: listing.get(team, [])
            try:
                return ncaa.season_games("2099-00", sites={t: "x" for t in listing})[1]
            finally:
                ncaa.team_games = saved
        row = lambda d, opp, venue: {"date": d, "opp": opp, "venue": venue, "exhibition": False, "conf": True, "post": False}
        one = pages({"Cortland": [row("2099-01-15", "Oswego", "home")], "Oswego": [row("2099-01-16", "Cortland", "away")]})
        self.assertEqual(len(one), 1)
        two = pages({"Cortland": [row("2099-01-15", "Oswego", "home"), row("2099-01-16", "Oswego", "away")],
                     "Oswego": [row("2099-01-15", "Cortland", "away"), row("2099-01-16", "Cortland", "home")]})
        self.assertEqual(len(two), 2)

    def test_late_ncaa_com_game_between_members_is_a_playoff(self):
        import ratings
        y = int(ratings.SEASON[:4]) + 1
        row = lambda d, opp, venue: {"date": d, "opp": opp, "venue": venue, "exhibition": False, "conf": True, "post": False}
        listing = {"Curry": [row(f"{y}-02-14", "Suffolk", "home")], "Suffolk": [row(f"{y}-02-14", "Curry", "away")]}
        late = {"date": f"{y}-02-25", "home": "Curry", "away": "Suffolk", "gh": 3, "ga": 2, "ot": True, "so": False,
                "neutral": False, "post": False, "conf": None, "src": "ncaa"}
        saved = ncaa.team_games, ncaa.ncaa_results
        ncaa.team_games = lambda team, site, season: listing.get(team, [])
        ncaa.ncaa_results = lambda first, last, verbose=False: [dict(late)]
        try:
            played, _ = ncaa.season_games(ratings.SEASON, sites={t: "x" for t in listing})
        finally:
            ncaa.team_games, ncaa.ncaa_results = saved
        g = next(g for g in played if g["date"].endswith("02-25"))
        self.assertTrue(g["post"])
        self.assertFalse(g["conf"])

    def test_a_weekend_series_stays_two_games(self):
        m = [self.rec("2026-11-20", "Cortland", "Oswego", 3, 2, "Cortland", "Oswego"),
             self.rec("2026-11-21", "Oswego", "Cortland", 1, 4, "Cortland", "Oswego")]
        self.assertEqual(len(ncaa._settle_disagreements(m)), 2)
        self.assertEqual(ncaa.DISAGREEMENTS, [])


class MergingMore(unittest.TestCase):
    rec = Merging.rec

    def test_two_sources_agreeing_beat_a_third_that_differs(self):
        # the home school and NCAA.com agree (one merged copy); the away school's page differs: one game
        m = [self.rec("2026-11-20", "Cortland", "Oswego", 3, 2, "Cortland", "ncaa"),
             self.rec("2026-11-20", "Cortland", "Oswego", 3, 1, "Oswego")]
        out = ncaa._settle_disagreements(m)
        self.assertEqual([(g["gh"], g["ga"]) for g in out], [(3, 2)])
        self.assertEqual(len(ncaa.DISAGREEMENTS), 1)
        self.assertEqual(ncaa.DISAGREEMENTS[0][3][0][0], "Cortland+ncaa")

    def test_a_series_game_with_a_shared_source_stays(self):
        # Fri listed by both schools, Sat only by NCAA.com and Cortland: no shared-source pairing
        m = [self.rec("2026-11-20", "Cortland", "Oswego", 3, 2, "Cortland", "Oswego"),
             self.rec("2026-11-21", "Oswego", "Cortland", 1, 4, "Cortland", "ncaa")]
        self.assertEqual(len(ncaa._settle_disagreements(m)), 2)

    def test_one_school_calling_it_an_exhibition_is_enough(self):
        row = lambda d, opp, venue, ex: {"date": d, "opp": opp, "venue": venue, "exhibition": ex, "conf": False, "post": False,
                                         "result": "W" if venue == "home" else "L", "gf": 3 if venue == "home" else 1,
                                         "ga": 1 if venue == "home" else 3, "ot": False, "so": False}
        listing = {"Cortland": [row("2099-01-15", "Oswego", "home", False)], "Oswego": [row("2099-01-15", "Cortland", "away", True)]}
        saved = ncaa.team_games
        ncaa.team_games = lambda team, site, season: listing.get(team, [])
        try:
            played, _ = ncaa.season_games("2099-00", sites={t: "x" for t in listing})
        finally:
            ncaa.team_games = saved
        self.assertEqual(played, [])


class SeasonBoundaries(unittest.TestCase):
    """Data from other seasons and failed reads (from the Dec 2026 code review)."""

    def setUp(self):
        import shutil
        import tempfile
        self.tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.tmp, "data"))
        self.cleanup = lambda: shutil.rmtree(self.tmp)

    def tearDown(self):
        self.cleanup()

    def test_selection_sunday(self):
        # three weeks before the last Sunday of March: the 2024-2026 brackets, and Cortland's 2027 first round (Mar 13)
        for season_day, sel in (("2023-11-01", "2024-03-10"), ("2024-11-01", "2025-03-09"),
                                ("2025-11-01", "2026-03-08"), ("2026-11-01", "2027-03-07")):
            self.assertEqual(ncaa.selection_day(season_day), sel)

    def test_last_seasons_ncaa_com_games_stay_out(self):
        import ratings
        y = int(ratings.SEASON[:4])
        day = {"v": 2, "games": [{"h": "Cortland", "a": "Oswego", "hs": 2, "as": 1, "fm": "FINAL"}]}
        json.dump({f"{y}-03-01": day, f"{y}-11-01": day}, open(os.path.join(self.tmp, "data", "ncaa-days.json"), "w"))
        saved, ncaa.HERE = ncaa.HERE, self.tmp
        try:
            got = ratings.score_only_games([])
        finally:
            ncaa.HERE = saved
        self.assertEqual([g["date"] for g in got], [f"{y}-11-01"])

    def test_saved_days_follow_todays_name_rules(self):
        # Dec 2026: days saved before a name fix kept "New England Col." as UNE, so six New England
        # College games counted twice. Days now keep NCAA.com's own names; old ones are re-read.
        from unittest import mock
        store = os.path.join(self.tmp, "data", "ncaa-days.json")
        stale = {"date": "2026-10-30", "home": "New England", "away": "Salem St", "gh": 1, "ga": 2, "ot": False,
                 "so": False, "neutral": False, "post": False, "conf": None, "src": "ncaa"}
        json.dump({"2026-10-30": [stale]}, open(store, "w"))
        page = ('<script>{"__typename":"Contest","gameState":"F","finalMessage":"FINAL","teams":['
                '{"isHome":true,"nameShort":"New England Col.","score":"1"},{"isHome":false,"nameShort":"Salem St.","score":"2"}]}</script>')
        saved, ncaa.HERE = ncaa.HERE, self.tmp
        try:
            with mock.patch.object(ncaa.netcache, "cached", lambda *a, **k: page):
                got = ncaa.ncaa_results("2026-10-30", "2026-10-30")
            again = ncaa.saved_games()
        finally:
            ncaa.HERE = saved
        self.assertEqual([(g["home"], g["away"], g["gh"], g["ga"]) for g in got], [("New England College", "Salem St", 1, 2)])
        self.assertEqual(again, got)
        self.assertEqual(json.load(open(store))["2026-10-30"]["games"][0]["h"], "New England Col.")

    def test_unreadable_or_empty_ncaa_com_day_keeps_saved_games(self):
        from datetime import date, timedelta
        from unittest import mock
        day = (date.today() - timedelta(days=1)).isoformat()          # recent: always re-read
        g = {"date": day, "home": "Cortland", "away": "Oswego", "gh": 2, "ga": 1, "ot": False, "so": False,
             "neutral": False, "post": False, "conf": None, "src": "ncaa"}
        store = os.path.join(self.tmp, "data", "ncaa-days.json")
        json.dump({day: [g]}, open(store, "w"))
        saved, ncaa.HERE = ncaa.HERE, self.tmp
        try:
            def blocked(*a, **k):
                raise OSError("blocked")
            with mock.patch.object(ncaa.netcache, "cached", blocked):
                self.assertEqual(ncaa.ncaa_results(day, day), [g])
            with mock.patch.object(ncaa.netcache, "cached", lambda *a, **k: "<html>down for maintenance</html>"):
                self.assertEqual(ncaa.ncaa_results(day, day), [g])
        finally:
            ncaa.HERE = saved
        self.assertEqual(json.load(open(store))[day], [g])

    def test_last_seasons_play_by_play_stays_out(self):
        import ratings
        import scouting
        y = int(ratings.SEASON[:4])
        feed = lambda d: {"Meta": {"date": d}, "Game": {"HomeTeam": {"Name": "Cortland", "Score": 2},
                                                         "VisitingTeam": {"Name": "Oswego", "Score": 1}}, "Plays": []}
        pbp = os.path.join(self.tmp, "pbp")
        os.makedirs(pbp)
        json.dump(feed(f"{y}-02-01"), open(os.path.join(pbp, "old.json"), "w"))
        json.dump(feed(f"{y}-11-01"), open(os.path.join(pbp, "new.json"), "w"))
        saved, scouting.PBP = scouting.PBP, pbp
        try:
            got = scouting.load_feeds()
        finally:
            scouting.PBP = saved
        self.assertEqual([f["Meta"]["date"] for f in got], [f"{y}-11-01"])

    def test_one_schedule_read_per_build(self):
        calls = []
        row = {"date": "2099-01-15", "opp": "Oswego", "venue": "home", "exhibition": False, "conf": True, "post": False}
        sites = os.path.join(self.tmp, "sites.json")
        json.dump({"Cortland": "x", "Oswego": "x"}, open(sites, "w"))
        saved = ncaa.team_games, ncaa.ncaa_results, ncaa.SITES, ncaa.HERE
        ncaa.team_games = lambda team, site, season: calls.append(team) or ([row] if team == "Cortland" else [])
        ncaa.ncaa_results = lambda first, last, verbose=False: []
        ncaa.SITES, ncaa.HERE = sites, self.tmp
        try:
            ncaa.reuse_crawls()
            first = ncaa.season_games("2099-00")
            first[1].clear()                                  # callers get copies, not a shared list
            again = ncaa.season_games("2099-00")
            ncaa.reuse_crawls(False)
            ncaa.season_games("2099-00")
        finally:
            ncaa.reuse_crawls(False)
            ncaa.team_games, ncaa.ncaa_results, ncaa.SITES, ncaa.HERE = saved
        self.assertEqual(len(again[1]), 1)
        self.assertEqual(len(calls), 4)                       # two schools, read twice (not three times)

    def test_unreadable_schedule_uses_our_saved_copy(self):
        import ratings
        row = {"date": "2099-01-15", "team": "Cortland", "opp": "Oswego", "venue": "home", "exhibition": False,
               "conf": True, "post": False, "mini": False}
        sites = os.path.join(self.tmp, "sites.json")
        json.dump({"Cortland": "x", "Oswego": "x"}, open(sites, "w"))
        pages = {"Cortland": [row]}
        def read(team, site, season):
            if pages.get(team) == "blocked":
                raise OSError("bot check")
            return pages.get(team, [])
        saved = ncaa.team_games, ncaa.ncaa_results, ncaa.SITES, ncaa.HERE, ratings.SEASON
        ncaa.team_games, ncaa.ncaa_results = read, (lambda first, last, verbose=False: [])
        ncaa.SITES, ncaa.HERE, ratings.SEASON = sites, self.tmp, "2099-00"
        try:
            first = ncaa.season_games("2099-00")[1]
            store = os.path.join(self.tmp, "data", "schedules", "2099-00.json")
            stamp = os.path.getmtime(store)
            self.assertEqual(ncaa.season_games("2099-00")[1], first)        # nothing new: file untouched
            self.assertEqual(os.path.getmtime(store), stamp)
            for broken in ([], "blocked"):                                   # empty page, or an error
                pages["Cortland"] = broken
                self.assertEqual(ncaa.season_games("2099-00")[1], first)
                self.assertIn("Cortland", ncaa.SAVED_SCHEDULES)
            pages["Cortland"] = [dict(row, date="2099-01-16")]                 # readable again: the new copy wins
            self.assertEqual(ncaa.season_games("2099-00")[1][0]["date"], "2099-01-16")
            self.assertEqual(ncaa.SAVED_SCHEDULES, {})
            self.assertEqual(json.load(open(store))["teams"]["Cortland"]["games"][0]["date"], "2099-01-16")
            self.assertEqual(ncaa.season_games("2099-00", sites={"Cortland": "x"})[1][0]["date"], "2099-01-16")
        finally:
            ncaa.team_games, ncaa.ncaa_results, ncaa.SITES, ncaa.HERE, ratings.SEASON = saved
        self.assertEqual(len(first), 1)

    def test_your_corrections_win(self):
        path = os.path.join(self.tmp, "manual.json")
        games = [{"date": "2099-01-10", "home": "Cortland", "away": "Oswego", "gh": 2, "ga": 1, "ot": False, "so": False},
                 {"date": "2099-01-11", "home": "Utica", "away": "Elmira", "gh": 4, "ga": 0, "ot": False, "so": False},
                 {"date": "2099-01-12", "home": "Plattsburgh", "away": "Potsdam"}]
        json.dump({"games": [
            {"date": "2099-01-10", "home": "Cortland", "away": "Oswego", "gh": 3, "ga": 1},            # fix a score
            {"date": "2099-01-12", "home": "Utica", "away": "Elmira", "remove": True},               # a day off: same game
            {"date": "2099-01-20", "home": "MCLA", "away": "Salem St", "gh": 1, "ga": 2, "ot": True}, # a game no source has
            {"date": "2099-01-21", "home": "Nowhere U", "away": "Cortland", "gh": 1, "ga": 2},       # unknown team
            {"date": "2098-01-21", "home": "Cortland", "away": "Oswego", "gh": 9, "ga": 9}]},         # another season
            open(path, "w"))
        ncaa.MANUAL_PATH = path
        try:
            got = ncaa.apply_manual(games, "2098-99", extra={"sh": None})
        finally:
            ncaa.MANUAL_PATH = None
        self.assertEqual([(g["date"], g["home"], g.get("gh"), g.get("ga")) for g in got],
                         [("2099-01-10", "Cortland", 3, 1), ("2099-01-12", "Plattsburgh", None, None),
                          ("2099-01-20", "Mass Liberal Arts", 1, 2)])
        self.assertTrue(got[2]["ot"] and got[2]["sh"] is None and got[0]["ot"] is False)
        self.assertEqual(len(ncaa.MANUAL["used"]), 3)
        self.assertEqual(len(ncaa.MANUAL["problems"]), 1)
        self.assertIn("Nowhere U", ncaa.MANUAL["problems"][0])
        self.assertEqual(games[0]["gh"], 2)                                  # the caller's list isn't changed
        json.dump({"games": [{"date": "2099-01-12", "home": "Utica", "away": "Cortland", "remove": True}]}, open(path, "w"))
        ncaa.MANUAL_PATH = path
        try:
            self.assertEqual(ncaa.apply_manual(games, "2098-99"), games)
        finally:
            ncaa.MANUAL_PATH = None
        self.assertIn("no source has that game", ncaa.MANUAL["problems"][0])

    def _manual(self, doc, games, extra=None):
        path = os.path.join(self.tmp, "manual.json")
        with open(path, "w") as f:
            f.write(doc if isinstance(doc, str) else json.dumps(doc))
        ncaa.MANUAL_PATH = path
        try:
            return ncaa.apply_manual(games, "2098-99", extra)
        finally:
            ncaa.MANUAL_PATH = None

    def test_a_correction_touches_one_game_of_a_series(self):
        series = [{"date": "2099-01-10", "home": "Cortland", "away": "Oswego", "gh": 8, "ga": 2, "ot": False, "so": False},
                  {"date": "2099-01-11", "home": "Cortland", "away": "Oswego", "gh": 4, "ga": 1, "ot": False, "so": False}]
        got = self._manual({"games": [{"date": "2099-01-11", "home": "Cortland", "away": "Oswego", "gh": 5, "ga": 1}]}, series)
        self.assertEqual([(g["date"], g["gh"]) for g in got], [("2099-01-10", 8), ("2099-01-11", 5)])
        got = self._manual({"games": [{"date": "2099-01-11", "home": "Cortland", "away": "Oswego", "remove": True}]}, series)
        self.assertEqual([g["date"] for g in got], ["2099-01-10"])
        # a date a day off still finds the nearest game, and only that one
        got = self._manual({"games": [{"date": "2099-01-12", "home": "Cortland", "away": "Oswego", "gh": 0, "ga": 3}]}, series)
        self.assertEqual([(g["date"], g["gh"]) for g in got], [("2099-01-10", 8), ("2099-01-12", 0)])

    def test_a_corrected_score_is_the_whole_result(self):
        src = [{"date": "2099-01-10", "home": "Oswego", "away": "Cortland", "gh": 2, "ga": 2, "ot": True, "so": True,
                "so_winner": "Oswego", "sh": 30, "sa": 20}]
        got = self._manual({"games": [{"date": "2099-01-10", "home": "Cortland", "away": "Oswego", "gh": 3, "ga": 2}]}, src)
        g = got[0]
        self.assertEqual((g["home"], g["gh"], g["ga"], g["ot"], g["so"], "so_winner" in g), ("Cortland", 3, 2, False, False, False))
        self.assertEqual((g["sh"], g["sa"]), (20, 30))           # the shots follow the teams when home/away flip

    def test_shots_for_a_game_no_box_score_has(self):
        # NCAA.com gave the score (home/away the other way round); you add shots read off the school's box score
        src = [{"date": "2099-01-10", "home": "Worcester St", "away": "Framingham St", "gh": 5, "ga": 2, "ot": False,
                "so": False, "sh": None, "sa": None}]
        got = self._manual({"games": [{"date": "2099-01-10", "home": "Framingham St", "away": "Worcester St",
                                       "sh": 18, "sa": 41}]}, src)
        g = got[0]
        self.assertEqual((g["home"], g["gh"], g["ga"], g["sh"], g["sa"]), ("Worcester St", 5, 2, 41, 18))
        self.assertIn("shots", ncaa.MANUAL["used"][0])
        self.assertIsNone(src[0]["sh"])                                       # the caller's list isn't changed
        # with a score: the whole result, shots included; a game no source has gets them too
        got = self._manual({"games": [{"date": "2099-01-10", "home": "Worcester St", "away": "Framingham St",
                                       "gh": 4, "ga": 2, "sh": 40, "sa": 19},
                                      {"date": "2099-01-20", "home": "Salem St", "away": "MCLA", "gh": 1, "ga": 0,
                                       "sh": 25, "sa": 22}]}, src, extra={"sh": None, "sa": None})
        self.assertEqual([(g["gh"], g["sh"], g["sa"]) for g in got], [(4, 40, 19), (1, 25, 22)])
        for bad in ({"sh": 30}, {"sh": "30", "sa": 20}, {"sh": 30, "sa": -1}):
            self.assertEqual(self._manual({"games": [dict({"date": "2099-01-10", "home": "Worcester St",
                                                           "away": "Framingham St"}, **bad)]}, src), src, bad)
            self.assertEqual(len(ncaa.MANUAL["problems"]), 1, bad)

    def test_a_typo_in_your_corrections_never_stops_a_run(self):
        games = [{"date": "2099-01-10", "home": "Cortland", "away": "Oswego", "gh": 2, "ga": 1, "ot": False, "so": False}]
        for doc in ({"games": [{"date": "2099-13-45", "home": "Cortland", "away": "Oswego", "gh": 1, "ga": 0}]},
                    {"games": [{"date": "2099-02-30", "home": "Cortland", "away": "Oswego"}]},
                    {"games": [{"date": "2099-01-10", "home": "Cortland", "away": "Oswego", "gh": "3", "ga": 1}]},
                    {"games": [{"date": "2099-01-10", "home": "Cortland", "away": "Oswego", "remove": "yes"}]},
                    {"games": ["Cortland 3 Oswego 1"]}, {"games": {"date": "2099-01-10"}}, [1, 2], "{not json"):
            self.assertEqual(self._manual(doc, games), games, doc)
            self.assertEqual(len(ncaa.MANUAL["problems"]), 1, doc)


class TeamPages(unittest.TestCase):
    def test_player_merging(self):
        import teams
        rows = [{"name": "C. JOHNSON", "num": "31", "gp": 5, "g": 1, "a": 0, "sog": 4},
                {"name": ". CHRISTMAS JOHNSON", "num": "31", "gp": 1, "g": 0, "a": 1, "sog": 1},
                {"name": "M. KADRLIK", "num": "3", "gp": 9, "g": 2, "a": 2, "sog": 31},     # sisters: same name,
                {"name": "M. KADRLIK", "num": "18", "gp": 9, "g": 2, "a": 0, "sog": 10}]   # different numbers
        out = {s["num"]: s for s in teams.merge_players(rows)}
        self.assertEqual(out["31"]["name"], "C. JOHNSON")
        self.assertEqual((out["31"]["gp"], out["31"]["g"], out["31"]["a"]), (6, 1, 1))
        self.assertEqual((out["3"]["gp"], out["18"]["gp"]), (9, 9))

    def test_wrong_number_once_is_still_one_player(self):
        import teams
        rows = [{"name": "J. OSTAPEIC", "num": "2", "gp": 3, "g": 1, "a": 0, "sog": 5, "_g": [0, 1, 3]},
                {"name": "J. OSTAPEIC", "num": "28", "gp": 1, "g": 0, "a": 1, "sog": 1, "_g": [2]},       # typo game
                {"name": "H. CHADY", "num": "10", "gp": 2, "g": 0, "a": 0, "sog": 1, "_g": [0, 1]},
                {"name": "H. CHADY", "num": "5", "gp": 2, "g": 1, "a": 0, "sog": 2, "_g": [1, 2]}]        # same game: two players
        out = teams.merge_players(rows)
        self.assertEqual(len(out), 3)
        o = next(s for s in out if s["name"] == "J. OSTAPEIC")
        self.assertEqual((o["num"], o["gp"], o["a"]), ("2", 4, 1))
        self.assertNotIn("_g", o)

    def test_slugs_are_unique(self):
        import teams
        self.assertEqual(len({teams.slug(t) for t in ncaa.TEAMS}), len(ncaa.TEAMS))


class MacTiebreak(unittest.TestCase):
    """MAC's published order: head-to-head, then record against the teams from the top down, then goal
    differential among the tied teams. (The old default, head-to-head then wins, would fall to the name.)"""
    def g(self, h, a, gh, ga):
        return {"home": h, "away": a, "gh": gh, "ga": ga, "ot": False, "so": False, "conf": True, "date": "2026-12-01"}

    def test_record_against_the_top_team_breaks_a_tie(self):
        g = self.g
        games = [g("Wilkes", "King's", 3, 0), g("Wilkes", "King's", 3, 0), g("Wilkes", "King's", 3, 0),
                 g("Neumann", "Hood", 2, 1), g("Hood", "Neumann", 2, 1),        # split, level goals
                 g("Neumann", "Wilkes", 2, 1), g("Wilkes", "Hood", 3, 0),       # Neumann beat the top team
                 g("Hood", "King's", 4, 0)]
        order, pts = ncaa.conference_table("MAC", games)
        self.assertEqual(pts["Neumann"], pts["Hood"])
        self.assertLess(order.index("Neumann"), order.index("Hood"))

    def test_goal_differential_among_the_tied_teams(self):
        g = self.g
        games = [g("Neumann", "Hood", 5, 1), g("Hood", "Neumann", 1, 0)]        # split, Neumann +3
        order, pts = ncaa.conference_table("MAC", games)
        self.assertEqual(order[:2], ["Neumann", "Hood"])


SCHED = os.path.join(HERE, "fixtures", "schedules")


def fixture_rows(page_file, team, site, season):
    """ncaa.team_games on a saved schedule page (fixtures/schedules): no network."""
    with open(os.path.join(SCHED, page_file)) as f:
        page = f.read()
    saved = ncaa.schedule_page
    ncaa.schedule_page = lambda *a, **k: page
    try:
        return ncaa.team_games(team, site, season)
    finally:
        ncaa.schedule_page = saved


class ScheduleRows(unittest.TestCase):
    """Start times and live-stats links from the schedule pages (fixtures/schedules: trimmed copies)."""

    def test_start_times_are_utc_from_the_pages_own_zone(self):
        rows = fixture_rows("cortland-2026-27.html", "Cortland", "https://cortlandreddragons.com", "2026-27")
        by = {(g["date"], g["opp"]): g for g in rows}
        self.assertEqual(by[("2026-12-04", "Utica")]["start_utc"], "2026-12-04T21:00:00Z")            # 4 PM Eastern
        self.assertEqual(by[("2027-01-08", "Manhattanville")]["start_utc"], "2027-01-09T00:00:00Z")   # 7 PM: next day in UTC
        self.assertEqual(by[("2027-01-08", "Manhattanville")]["date"], "2027-01-08")                  # the local date stays
        self.assertIsNone(by[("2027-02-24", "Sunyac First Round")]["start_utc"])                      # TBA
        self.assertEqual(ncaa.start_utc("2027-01-08T18:00:00", ncaa.tz_of("Hamline")), "2027-01-09T00:00:00Z")
        self.assertEqual(ncaa.start_utc("2027-01-08T18:00:00", ncaa.tz_of("Adrian")), "2027-01-08T23:00:00Z")
        self.assertEqual(ncaa.start_utc("2027-01-08T18:00:00-05:00", "America/Chicago"), "2027-01-08T23:00:00Z")
        self.assertIsNone(ncaa.start_utc("2027-02-19T00:00:00", "America/New_York"))                 # midnight = not set
        self.assertIsNone(ncaa.start_utc("TBA", "America/New_York"))
        # a past season's page carries the current season's JSON-LD: its dates match no row there
        old = fixture_rows("cortland-2025-26.html", "Cortland", "https://cortlandreddragons.com", "2025-26")
        self.assertEqual([g for g in old if g["start_utc"]], [])

    def test_live_stats_links(self):
        rows = fixture_rows("cortland-2026-27.html", "Cortland", "https://cortlandreddragons.com", "2026-27")
        by = {(g["date"], g["opp"]): g for g in rows}
        self.assertEqual(by[("2026-12-04", "Utica")]["live"], "https://uticapioneers.com/sidearmstats/whockey/summary")
        self.assertEqual(by[("2027-01-15", "Albertus Magnus")]["live"],
                         "https://www.cortlandreddragons.com/sidearmstats/whockey/summary")
        mid = fixture_rows("middlebury-2026-27.html", "Middlebury", "https://athletics.middlebury.edu", "2026-27")
        by = {(g["date"], g["opp"]): g for g in mid}
        self.assertEqual(by[("2027-01-08", "Connecticut Col")]["live"], "https://camelathletics.com/sidearmstats/whockey/")
        self.assertTrue(all(g["start_utc"] for g in mid))

    def test_ranked_opponents_are_read_and_label_rows_left_out(self):
        # a ranking before the name ("<span>#3</span> Amherst") used to leave the opponent empty
        mid = fixture_rows("middlebury-2026-27.html", "Middlebury", "https://athletics.middlebury.edu", "2026-27")
        self.assertTrue(all(g["opp"] and g["opp"] != "Middlebury" for g in mid))
        self.assertIn(("2027-02-05", "Amherst"), {(g["date"], g["opp"]) for g in mid})
        page = ('<li class="sidearm-schedule-game home-game"><div class="sidearm-schedule-game-opponent-date"><span>Jan 9 (Sat)</span>'
                '<span>3 p.m.</span></div><div class="sidearm-schedule-game-opponent-name"> <span>#3</span> '
                '<a href="https://athletics.amherst.edu/">Amherst College</a> </div></li>'
                '<li class="sidearm-schedule-game home-game"><div class="sidearm-schedule-game-opponent-date"><span>Jan 10 (Sun)</span>'
                '</div><div class="sidearm-schedule-game-opponent-name">Colby Classic</div></li>')
        saved = ncaa.schedule_page
        ncaa.schedule_page = lambda *a, **k: page
        try:
            rows = ncaa.team_games("Colby", "https://gocolbymules.com", "2026-27")
        finally:
            ncaa.schedule_page = saved
        self.assertEqual([(g["date"], g["opp"]) for g in rows], [("2027-01-09", "Amherst")])

    def test_start_time_and_link_reach_the_season_games(self):
        rows = {"Cortland": [{"date": "2099-01-15", "team": "Cortland", "opp": "Oswego", "venue": "away", "exhibition": False,
                              "conf": True, "post": False, "start_utc": "2099-01-16T00:00:00Z", "live": None}],
                "Oswego": [{"date": "2099-01-15", "team": "Oswego", "opp": "Cortland", "venue": "home", "exhibition": False,
                            "conf": True, "post": False, "start_utc": "2099-01-15T23:00:00Z", "live": "https://o/sidearmstats/whockey/"}]}
        saved = ncaa.team_games, ncaa.ncaa_results
        ncaa.team_games = lambda team, site, season: rows.get(team, [])
        ncaa.ncaa_results = lambda first, last, verbose=False: []
        try:
            _, rem = ncaa.season_games("2099-00", sites={"Cortland": "x", "Oswego": "x"})
        finally:
            ncaa.team_games, ncaa.ncaa_results = saved
        self.assertEqual(len(rem), 1)
        self.assertEqual((rem[0]["start_utc"], rem[0]["live"]), ("2099-01-15T23:00:00Z", "https://o/sidearmstats/whockey/"))   # the home page's


class PlayoffFlag(unittest.TestCase):
    """season.json games[].playoff: a false flag ends a playoff game as a tie in the goal alerts, a true one
    plays overtime until a goal in a regular-season game. From ncaa.postseason now, not from round names."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.join(HERE, "alerts"))
        import export_site
        cls.ex = export_site

    def no_crawl(self):
        saved = ncaa.season_games
        def boom(*a, **k):
            raise AssertionError("the playoff flag started a schedule crawl")
        ncaa.season_games = boom
        self.addCleanup(setattr, ncaa, "season_games", saved)

    def test_last_seasons_real_playoff_games(self):
        # 2025-26: Cortland's three SUNYAC tournament games, listed by plain opponent names. The old rule
        # (SUNYAC|NCAA in the opponent's text) called all three regular-season games.
        self.no_crawl()
        games = json.load(open(os.path.join(FIX, "2025-26.json")))
        rows = fixture_rows("cortland-2025-26.html", "Cortland", "https://cortlandreddragons.com", "2025-26")
        flags = {g["date"]: self.ex.playoff_flag(g["opp"], g["opp"], g["date"], games)
                 for g in rows if not g["exhibition"] and g["opp"] in ncaa.CONF}
        self.assertEqual(sorted(d for d, f in flags.items() if f), ["2026-02-25", "2026-02-28", "2026-03-07"])
        self.assertGreater(len(flags), 25)
        self.assertFalse(any(self.ex.ROUND.search(g["opp"]) for g in rows if g["date"] in ("2026-02-25", "2026-02-28", "2026-03-07")))

    def test_this_season_unchanged(self):
        # 2026-27 as of Dec 3: every game with a real opponent is regular season; the rows that name a round
        # (opponent still unknown) are playoff games, as before
        self.no_crawl()
        games = json.load(open(os.path.join(SCHED, "sunyac-games-2026-27.json")))
        with open(os.path.join(SCHED, "cortland-2026-27.html")) as f:
            sched = self.ex.schedule(page=f.read(), cfg={}, games=games)
        real = [g for g in sched if g["team"] in ncaa.CONF and not g["exhibition"]]
        self.assertEqual(len(real), 25)
        self.assertFalse(any(g["playoff"] for g in real))
        rounds = [g for g in sched if g["team"] not in ncaa.CONF]
        self.assertEqual(len(rounds), 7)
        self.assertTrue(all(g["playoff"] for g in rounds))
        self.assertEqual([g["playoff"] for g in sched], [bool(self.ex.ROUND.search(g["opponent"])) for g in sched])

    def test_an_ncaa_game_without_the_tourney_class_is_a_playoff_game(self):
        # after selection Sunday every game is an NCAA tournament game, even when the schools' rows for it
        # (the copies within a day) lack the "tourney" class: ncaa.postseason checks the date first
        self.no_crawl()
        sel = ncaa.selection_day("2027-03-01")
        self.assertEqual(sel, "2027-03-07")
        rows = [{"date": "2027-03-13", "home": "Cortland", "away": "Middlebury", "post": False, "conf": False},
                {"date": "2027-03-12", "home": "Cortland", "away": "Middlebury", "post": False, "conf": None}]
        self.assertTrue(ncaa.postseason("Cortland", "Middlebury", "2027-03-13", rows))
        self.assertTrue(self.ex.playoff_flag("Middlebury", "Middlebury", "2027-03-13", rows))
        # on and before selection Sunday the rows still decide
        early = [dict(r, date="2027-03-06") for r in rows[:1]]
        self.assertFalse(ncaa.postseason("Cortland", "Middlebury", "2027-03-06", early))
        self.assertTrue(ncaa.postseason("Cortland", "Middlebury", "2027-03-06", [dict(early[0], post=True)]))

    def test_no_season_games_means_round_names_only(self):
        self.no_crawl()
        saved = dict(ncaa.LAST_RUN)
        ncaa.LAST_RUN.clear()
        self.addCleanup(ncaa.LAST_RUN.update, saved)
        with open(os.path.join(SCHED, "cortland-2026-27.html")) as f:
            sched = self.ex.schedule(page=f.read(), cfg={})          # update.py's game-day check: no crawl
        self.assertEqual(sum(g["playoff"] for g in sched), 7)


if __name__ == "__main__":
    unittest.main(verbosity=1)
