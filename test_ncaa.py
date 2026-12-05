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
        pick = [t for t in sorted(v, key=lambda t: -v[t]) if t not in aq][:ncaa.field_rules("2025-26")["at_large"]]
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
            fmt = None if c in ncaa.CONF_RULES else ncaa.AQ_FORMATS[c]["format"]   # every bid is played for
            champ, played = ncaa.conference_tournament(c, seeds, S, fmt=fmt)
            self.assertIn(champ, seeds[:ncaa.FORMATS[fmt or ncaa.CONF_RULES[c]["format"]]["teams"]])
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


class Shootouts(unittest.TestCase):
    """Who won a shootout, from the schedule pages' notes. Standings points depend on it in the CNE, MAC,
    MIAC and NCHA (2 for the winner, 1 for the loser): before Dec 4, 2026 a note like "(OT); JWU wins
    shootout, 2-1" wasn't read as a shootout at all, so Johnson & Wales and Curry each got 1.5 points."""

    def test_the_notes_schools_write(self):
        cases = [("T, 2-2 (OT); JWU wins shootout, 2-1", "Jwu", "Curry", True),
                 ("T, 2-2 (OT); Salve wins shootout, 1-0", "Jwu", "Salve Regina", False),
                 ("T, 2-2 OT, WES Wins Shootout 2-0", "Wesleyan", "Williams", True),
                 ("T, 3-3 OT TRIN loses shootout 1-0", "Trinity", "Williams", False),
                 ("T, 1-1 (OT, CSS wins shootout 2-1)", "Augsburg", "St. Scholastica", False),
                 ("T, 1-1 (CSB wins shootout, 1-0)", "Saint Benedict", "Bethel", True),
                 ("T, 1-1 COL wins SO 1-0", "Colby", "Amherst", True),
                 ("T, 2-2 (UMB won SO 1-0)", "Southern Maine", "Umass Boston", False),
                 ("T, 3-3 (OT) - Buffalo State Wins via Shootout", "Buffalo State", "Canton", True),
                 ("T, 3-3 (WNE 1-0 SO)", "Western New Eng", "Endicott", True),
                 ("T, 2-2 (L 1-2 SO)", "Stevenson", "Chatham", False),
                 ("T, 3-3 (SO-W)", "Arcadia", "Hood", True), ("T, 3-3 SO Win", "St. Scholastica", "St. Olaf", True),
                 ("T, 2-2 (OT, SOW, 1-0)", "Hamline", "Saint Benedict", True), ("T, 0-0 SOL 1-0", "Trine", "Msoe", False),
                 ("T, 1-1 (SO W, 2-1)", "Manhattanville", "Umass Boston", True),
                 # Roger Williams writes the shootout score with both names (Nov 21, 2026 vs Suffolk)
                 (" T, 2-2 (SO - RWU 2, SUF 1)", "Roger Williams", "Suffolk", True),
                 (" T, 2-2 (SO - RWU 2, SUF 1)", "Suffolk", "Roger Williams", False),
                 ("T, 2-2 (SO: SUF 1-2 RWU)", "Suffolk", "Roger Williams", False),
                 ("T, 3-3 (SO 1-0)", "Stevenson", "Hood", None),                          # says there was one, not who won
                 ("T, 3-3 (OT) Buff State Wins Shootout 3-2", "Canton", "Buffalo State", None)]   # a name it can't place
        for text, team, opp, won in cases:
            self.assertEqual(ncaa.shootout(text, team, opp), (True, won), text)
        for text in ("W, 3-2 (OT)", "T, 2-2 (OT)", "L, 1-4"):
            self.assertEqual(ncaa.shootout(text, "Jwu", "Curry"), (False, None), text)

    def test_jwu_curry_from_the_page(self):
        rows = fixture_rows("jwu-2026-27.html", "Jwu", "https://providence.jwuathletics.com", "2026-27")
        by = {(g["date"], g["opp"]): g for g in rows}
        g = by[("2026-11-21", "Curry")]
        self.assertEqual((g["result"], g["gf"], g["ga"], g["so"], g["so_won"]), ("T", 2, 2, True, True))
        self.assertEqual((by[("2026-11-13", "Salve Regina")]["so"], by[("2026-11-13", "Salve Regina")]["so_won"]), (True, False))
        self.assertEqual((by[("2026-11-20", "Curry")]["so"], by[("2026-11-20", "Curry")]["result"]), (False, "W"))
        # through the season's games: the shootout winner reaches the CNE table, whole points only
        saved = ncaa.team_games, ncaa.ncaa_results
        ncaa.team_games = lambda team, site, season: rows if team == "Jwu" else []
        ncaa.ncaa_results = lambda first, last, verbose=False: []
        try:
            played, _ = ncaa.season_games("2026-27", sites={"Jwu": "x"})
        finally:
            ncaa.team_games, ncaa.ncaa_results = saved
        sat = next(x for x in played if x["date"] == "2026-11-21")
        self.assertEqual((sat["home"], sat["so"], sat["so_winner"]), ("Curry", True, "away"))
        unknown = {}
        _, pts = ncaa.conference_table("CNE", [x for x in played if x["home"] in ncaa.CONFERENCES["CNE"]
                                                  and x["away"] in ncaa.CONFERENCES["CNE"]], unknown=unknown)
        # Jwu: overtime win 2 + shootout win 2; Curry: overtime loss 1 + shootout loss 1
        self.assertEqual((pts["Jwu"], pts["Curry"], unknown), (4, 2, {}))

    def test_a_known_winner_survives_the_merge(self):
        """Castleton's page: "UMass Boston wins shootout 1-0"; UMass Boston's page: "T, 1-1". Whichever copy is
        kept, the game is a shootout UMass Boston won (before Dec 4, 2026 a kept "T, 1-1" copy split the points)."""
        def row(team, opp, venue, extra_so, won):
            return {"date": "2026-11-14", "team": team, "opp": opp, "venue": venue, "start_utc": None, "live": None,
                    "exhibition": False, "conf": True, "post": False, "mini": False,
                    "result": "T", "gf": 1, "ga": 1, "ot": True, "so": extra_so, "so_won": won}
        both = [{"Umass Boston": row("Umass Boston", "Vermont St Castleton", "home", False, None),       # the case above
                 "Vermont St Castleton": row("Vermont St Castleton", "Umass Boston", "away", True, False)},
                {"Umass Boston": row("Umass Boston", "Vermont St Castleton", "home", True, True),          # and the other way round
                 "Vermont St Castleton": row("Vermont St Castleton", "Umass Boston", "away", False, None)}]
        saved = ncaa.team_games, ncaa.ncaa_results
        ncaa.ncaa_results = lambda first, last, verbose=False: []
        try:
            for i, pages in enumerate(both):
                ncaa.team_games = lambda team, site, season: [pages[team]] if team in pages else []
                played, _ = ncaa.season_games("2026-27", sites={t: "x" for t in pages})
                g = next(x for x in played if x["date"] == "2026-11-14")
                self.assertEqual((g["home"], g["so"], g["ot"], g.get("so_winner")), ("Umass Boston", True, True, "home"), i)
        finally:
            ncaa.team_games, ncaa.ncaa_results = saved
        # and a table given a kept copy that still says so=False counts the known winner
        unknown = {}
        _, pts = ncaa.conference_table("CNE", [{"home": "Curry", "away": "Jwu", "gh": 2, "ga": 2, "ot": True, "so": False,
                                                "so_winner": "home", "conf": True}], unknown=unknown)
        self.assertEqual((pts["Curry"], pts["Jwu"], unknown), (2, 1, {}))

    def test_an_unknown_winner_is_split_and_marked(self):
        g = {"date": "2099-01-10", "home": "Curry", "away": "Jwu", "gh": 2, "ga": 2, "ot": True, "so": False, "conf": True}
        unknown = {}
        _, pts = ncaa.conference_table("CNE", [g], unknown=unknown)
        self.assertEqual((pts["Curry"], pts["Jwu"], unknown), (1.5, 1.5, {"Curry": 1, "Jwu": 1}))
        unknown = {}
        _, pts = ncaa.conference_table("CNE", [dict(g, so=True, so_winner="home")], unknown=unknown)
        self.assertEqual((pts["Curry"], pts["Jwu"], unknown), (2, 1, {}))
        unknown = {}                                                     # SUNYAC: no shootout points, a tie is a tie
        _, pts = ncaa.conference_table("SUNYAC", [dict(g, home="Cortland", away="Oswego")], unknown=unknown)
        self.assertEqual((pts["Cortland"], unknown), (1, {}))


class FieldBySeason(unittest.TestCase):
    """Who gets in follows the season's own rules: 2025-26 (the manual) 7 automatic bids and 6 at-large;
    2026-27 (the NCAA's Sept. 16, 2026 coaches call minutes) 9 automatic bids, the Little East and MASCAC
    added, and 4 at-large. Before Dec 4, 2026 the projection used 7 and 6 for 2026-27 too."""

    def season_out(self, shift_years, sims=60, per_team=False):
        R = json.load(open(os.path.join(HERE, "fixtures", "ncaa", "ratings.json")))
        from datetime import date as _d
        move = lambda d: _d(int(d[:4]) + shift_years, int(d[5:7]), int(d[8:10])).isoformat()
        all_g = [dict(g, date=move(g["date"])) for g in games("2025-26")]
        cut = move("2026-01-20")
        played = [g for g in all_g if g["date"] < cut]
        remaining = [{k: g[k] for k in ("date", "home", "away", "conf", "neutral", "post")} for g in all_g if g["date"] >= cut]
        saved = list(ncaa.MINIS)
        ncaa.MINIS[:] = []
        try:
            return ncaa.simulate(played, remaining, R, sims=sims, seed=3, today=cut, per_team=per_team)
        finally:
            ncaa.MINIS[:] = saved

    def test_each_season_its_own_field(self):
        self.assertEqual(ncaa.season_of("2026-12-04"), "2026-27")
        self.assertEqual(ncaa.season_of("2027-03-07"), "2026-27")
        self.assertEqual(ncaa.season_of("2026-07-31"), "2025-26")
        self.assertEqual(ncaa.field_rules("2030-31"), ncaa.FIELDS["2026-27"])        # latest known until a new one
        for shift, aq, large in ((0, 7, 6), (1, 9, 4)):
            o = self.season_out(shift)
            B = o["bracket"]
            self.assertEqual((len(B["aq"]), len(B["at_large"])), (aq, large), shift)
            self.assertEqual(len(B["seeds"]) + 2 * len(B["first_round"]), 13)
            self.assertAlmostEqual(sum(r["field"] for r in o["table"]), 13, delta=0.05)      # every season's field is 13
            self.assertAlmostEqual(sum(r["aq"] for r in o["table"]), aq, delta=0.05)
            if shift:
                self.assertIn("LEC", B["aq"])
                self.assertIn("MASCAC", B["aq"])
                self.assertAlmostEqual(sum(r["aq"] for r in o["table"] if r["conf"] == "LEC"), 1, delta=0.01)

    def test_record_only_conferences_have_no_race_but_count(self):
        # the Little East and MASCAC keep no points: no race table for them, but their teams' games still matter
        # (their tournaments now carry the automatic bids)
        o = self.season_out(1, sims=40, per_team=True)
        self.assertTrue(o["races"])
        self.assertFalse({"LEC", "MASCAC"} & set(o["races"]), sorted(o["races"]))
        lec = [t for t in ncaa.CONFERENCES["LEC"] if t in o["matters"]]
        self.assertTrue(lec, "no LEC team has a what-matters entry")


class CheckedLine(unittest.TestCase):
    """The NCAA page's "Checked" line says what check() finds. Until Dec 4, 2026 it was written by hand ("Middlebury
    instead of Williams") and was wrong: with every 2025-26 game, the rules pick all six real at-large teams."""

    def test_the_line_is_check_s_result(self):
        c = ncaa.check("2025-26")
        self.assertEqual(sorted(c["picked"]), c["real"])
        line = ncaa.rules_checks()[1]
        self.assertEqual(line, ncaa.check_sentence(c))
        self.assertIn("all 6 real at-large teams", line)
        self.assertIn("Williams 59.41 NPI, Middlebury 59.37", line)        # the last place in, and the first out
        # from the frozen file alone (39 games short), it misses one, and the line says which
        c = ncaa.check("2025-26", played=games("2025-26"))
        self.assertEqual(c["matched"], 5)
        self.assertEqual(ncaa.check_sentence(c), "Last season at selection time it picks 5 of the 6 real at-large teams "
                                                 "(Middlebury instead of Williams).")

    def test_past_games_add_the_missing_ones_once(self):
        G, frozen = ncaa.past_games("2025-26"), games("2025-26")
        key = lambda g: (g["date"], frozenset((g["home"], g["away"])))
        self.assertEqual(len(G), len(frozen) + 39)
        self.assertEqual(len({key(g) for g in G}), len({key(g) for g in frozen}) + 39)      # none is a copy of a frozen game
        self.assertTrue(any(g["date"] == "2026-03-07" and {g["home"], g["away"]} == {"Middlebury", "Colby"} for g in G))


class RatingUncertainty(unittest.TestCase):
    """The NCAA simulations' rating uncertainty is its own setting (ratings.SETTINGS "ncaa_spread"), tested on the
    2025-26 backtest (4 dates, 3000 simulations each): spreads of 0.5-2 standard errors didn't beat 0 by more
    than noise (mean Brier 0.0534 at 0, 0.0536-0.0541 with spread, with every game; 0.0587 vs 0.0583-0.0593 on
    the frozen fixture; log loss a little lower, 0.188 to 0.182-0.188), so it stays 0 and the projection (and
    the golden what-matters file) is unchanged."""

    def test_the_setting_reaches_both_simulations(self):
        import ratings
        self.assertEqual(ncaa.ncaa_spread(), 0)
        seen, real = [], ncaa.Season

        class Spy(real):
            def __init__(self, R, rnd, spread=0.0):
                seen.append(spread)
                super().__init__(R, rnd, spread=spread)
        R = json.load(open(os.path.join(HERE, "fixtures", "ncaa", "ratings.json")))
        g = games("2025-26")
        played = [x for x in g if x["date"] < "2026-02-20"]
        remaining = [{k: x[k] for k in ("date", "home", "away", "conf", "neutral", "post")} for x in g if x["date"] >= "2026-02-20"]
        saved, minis = dict(ratings.SETTINGS), list(ncaa.MINIS)
        ncaa.MINIS[:] = []
        try:
            ncaa.Season = Spy
            ratings.SETTINGS["ncaa_spread"] = 1.25
            ncaa.simulate(played, remaining, R, sims=20, seed=1, today="2026-02-20", per_team=True)
            self.assertEqual(set(seen), {1.25})
            self.assertGreaterEqual(len(seen), 2)             # the seasons and the likeliest bracket's own odds
            del ratings.SETTINGS["ncaa_spread"]
            ratings.SETTINGS["spread"] = 0.5                  # without its own setting: the season tables' spread
            self.assertEqual(ncaa.ncaa_spread(), 0.5)
        finally:
            ncaa.Season = real
            ratings.SETTINGS.clear()
            ratings.SETTINGS.update(saved)
            ncaa.MINIS[:] = minis


def _g(day, h, a, conf=True, gh=None, ga=None):
    out = {"date": day, "home": h, "away": a, "conf": conf, "post": False, "neutral": False}
    if gh is not None:
        out.update(gh=gh, ga=ga, ot=False, so=False)
    return out


class ScheduleGaps(unittest.TestCase):
    """Conference games between two schools whose sites can't be read automatically aren't in the schedule until
    NCAA.com lists them: the gap is counted, said on the conference and team pages and the NCAA page, and a
    conference missing too many games gets no automatic-bid chances (ncaa.GAP_WITHHOLD)."""

    MASCAC_DARK = ["Framingham St", "Mass Liberal Arts", "Salem St", "Worcester St", "Saint Joseph"]

    def season(self):
        """2026-27's MASCAC as it stood on Dec 4, 2026: Rivier (read) plays each of the others 3 times; among the
        5 others only 7 games are known (NCAA.com results); the CNE missing all 6 games among Curry, Endicott and
        Suffolk, every other pair playing twice."""
        games = []
        for i, t in enumerate(self.MASCAC_DARK):
            games += [_g("2027-01-%02d" % (10 + i), "Rivier", t), _g("2027-01-%02d" % (20 + i), t, "Rivier"),
                      _g("2027-02-%02d" % (1 + i), "Rivier", t)]
        known = [("Worcester St", "Framingham St"), ("Framingham St", "Salem St"), ("Salem St", "Saint Joseph"),
                 ("Salem St", "Worcester St"), ("Framingham St", "Mass Liberal Arts"), ("Saint Joseph", "Worcester St"),
                 ("Mass Liberal Arts", "Salem St")]
        games += [_g("2026-11-%02d" % (10 + i), h, a, True, 2, 1) for i, (h, a) in enumerate(known)]
        cne = ncaa.CONFERENCES["CNE"]
        dark = {"Curry", "Endicott", "Suffolk"}
        for i, h in enumerate(cne):
            for j, a in enumerate(cne):
                if i < j and not {h, a} <= dark:
                    games += [_g("2027-01-15", h, a), _g("2027-01-16", a, h)]
        played = [x for x in games if "gh" in x]
        return played, [x for x in games if "gh" not in x]

    def gaps(self):
        played, remaining = self.season()
        return ncaa.schedule_gaps(played, remaining, self.MASCAC_DARK + ["Curry", "Endicott", "Suffolk", "Anna Maria"], "2026-27")

    def test_the_missing_games_are_counted(self):
        g = self.gaps()
        self.assertEqual(set(g), {"MASCAC", "CNE"})
        m = g["MASCAC"]
        # 6 playing members (Anna Maria has no season), 3 games a pair: 45; 10 dark pairs should hold 30, 7 are known
        self.assertEqual((m["missing"], m["games"], m["exact"], m["withheld"]), (23, 45, True, True))
        self.assertEqual(m["teams"], {"Framingham St": 9, "Mass Liberal Arts": 10, "Salem St": 8, "Worcester St": 9, "Saint Joseph": 10})
        self.assertNotIn("Rivier", m["teams"])
        self.assertEqual(m["of"]["Salem St"], 15)
        self.assertEqual(m["dark"], self.MASCAC_DARK)
        c = g["CNE"]
        self.assertEqual((c["missing"], c["games"], c["withheld"]), (6, 56, False))      # 6 of 56: shown, with the note
        self.assertEqual(c["teams"], {"Curry": 4, "Endicott": 4, "Suffolk": 4})

    def test_uneven_pairs_give_a_lower_bound(self):
        played, remaining = self.season()
        remaining.append(_g("2027-02-20", "Rivier", "Salem St"))           # one pair plays 4: "at least"
        g = ncaa.schedule_gaps(played, remaining, self.MASCAC_DARK, "2026-27")["MASCAC"]
        self.assertFalse(g["exact"])
        self.assertTrue(ncaa.gap_sentence("MASCAC", g).startswith("At least 23 of"))

    def test_nothing_missing_says_nothing(self):
        played, remaining = self.season()
        self.assertEqual(ncaa.schedule_gaps(played, remaining, [], "2026-27"), {})
        self.assertEqual(ncaa.schedule_gaps(played, remaining, ["Curry"], "2026-27"), {})    # one dark school: its games are on others' pages

    def test_the_pages_say_it_and_withhold_the_bid_chances(self):
        g = self.gaps()
        out = {"table": [{"team": "Rivier", "conf": "MASCAC", "aq": 0.6, "field": 0.6}, {"team": "Curry", "conf": "CNE", "aq": 0.3, "field": 0.3}],
               "conference_champions": {"MASCAC": {"Rivier": 0.6}, "CNE": {"Curry": 0.3}}}
        out = ncaa.disclose_gaps(out, g)
        rows = {r["team"]: r for r in out["table"]}
        self.assertIsNone(rows["Rivier"]["aq"])                       # MASCAC: 23 of 45 missing, withheld
        self.assertEqual(rows["Rivier"]["field"], 0.6)
        self.assertEqual(rows["Curry"]["aq"], 0.3)                    # CNE: shown
        self.assertNotIn("MASCAC", out["conference_champions"])
        sg = out["schedule_gaps"]
        self.assertIn("23 of the 45 MASCAC regular-season games aren't in our schedule", sg["MASCAC"]["text"])
        self.assertIn("automatic-bid chances aren't shown for the MASCAC", sg["MASCAC"]["text"])
        self.assertIn("Framingham State, MCLA, Salem State, Worcester State, Saint Joseph (Conn.)", sg["MASCAC"]["text"])
        self.assertIn("rougher for those teams", sg["CNE"]["text"])
        self.assertEqual(sg["CNE"]["teams"]["Curry"]["text"],
                         "4 of Curry's 14 conference games aren't in our schedule because the school's site can't be read "
                         "automatically, and neither can the opponents' in those games.")
        line = out["rules"]["approximations"][-1]
        self.assertIn("6 of the CNE's 56 conference games and 23 of the MASCAC's 45 (its automatic-bid chances aren't shown)", line)
        self.assertFalse(any("about one in seven" in a for a in out["rules"]["approximations"]))   # no hand-written count
        self.assertIn("no conference is missing games", ncaa.disclose_gaps({"table": []}, {})["rules"]["approximations"][-1])

    def test_only_games_between_two_unread_schools_come_from_the_upcoming_list(self):
        ahead = [_g("2026-12-11", "Mass Liberal Arts", "Salem St", None), _g("2026-12-11", "Framingham St", "Rivier", None),
                 _g("2026-12-11", "Curry", "Colby", None)]
        self.assertEqual(ncaa.dark_games(ahead, self.MASCAC_DARK + ["Curry"]), ahead[:1])


class NotPlaying(unittest.TestCase):
    def test_anna_maria_has_no_2026_27_season(self):
        self.assertTrue(ncaa.not_playing("Anna Maria", "2026-27"))
        self.assertIsNone(ncaa.not_playing("Anna Maria", "2025-26"))
        self.assertNotIn("Anna Maria", ncaa.members("MASCAC", "2026-27"))
        self.assertIn("Anna Maria", ncaa.members("MASCAC", "2025-26"))
        self.assertTrue(ncaa.NOT_PLAYING["Anna Maria"]["source"].startswith("https://"))
        self.assertLessEqual(set(ncaa.NOT_PLAYING), ncaa.KNOWN_NO_GAMES)

    def test_a_team_without_a_season_takes_no_seed(self):
        """Before Dec 4, 2026 Anna Maria, 0-0 in 2026-27, was seeded into the MASCAC tournament above every team
        with a loss and no wins, and could win the automatic bid in the simulations."""
        # 2025-26 without Anna Maria's games: a season it doesn't play, as in 2026-27
        season = [g for g in games("2025-26") if "Anna Maria" not in (g["home"], g["away"])]
        played = [g for g in season if g["date"] < "2026-01-20"]
        remaining = [{k: g[k] for k in ("date", "home", "away", "conf", "neutral", "post")} for g in season if g["date"] >= "2026-01-20"]
        import json as _j
        R = _j.load(open(os.path.join(HERE, "fixtures", "ncaa", "ratings.json")))
        saved, minis, fields = dict(ncaa.NOT_PLAYING["Anna Maria"]), list(ncaa.MINIS), dict(ncaa.FIELDS)
        ncaa.MINIS[:] = []
        ncaa.FIELDS["2025-26"] = ncaa.FIELDS["2026-27"]          # the MASCAC's automatic bid, on a season Anna Maria played
        try:
            base = {r["team"]: r for r in ncaa.simulate(played, remaining, R, sims=150, seed=3, today="2026-01-20")["table"]}
            ncaa.NOT_PLAYING["Anna Maria"]["from"] = "2025-26"
            gone = {r["team"]: r for r in ncaa.simulate(played, remaining, R, sims=150, seed=3, today="2026-01-20")["table"]}
        finally:
            ncaa.NOT_PLAYING["Anna Maria"] = saved
            ncaa.MINIS[:] = minis
            ncaa.FIELDS.clear()
            ncaa.FIELDS.update(fields)
        self.assertGreater(base["Anna Maria"]["aq"], 0)
        self.assertEqual(gone["Anna Maria"]["aq"], 0)


class UpcomingFromNCAA(unittest.TestCase):
    PAGE = ('<script>{"__typename":"Contest","gameState":"P","statusCodeDisplay":"pre","finalMessage":"","startTimeEpoch":1797033600,'
            '"hasStartTime":true,"tba":false,"teams":[{"isHome":true,"nameShort":"MCLA"},{"isHome":false,"nameShort":"Salem St."}]}'
            '{"__typename":"Contest","gameState":"P","statusCodeDisplay":"postponed","finalMessage":"","startTimeEpoch":1797033600,'
            '"hasStartTime":true,"tba":false,"teams":[{"isHome":true,"nameShort":"Curry"},{"isHome":false,"nameShort":"Endicott"}]}'
            '{"__typename":"Contest","gameState":"F","statusCodeDisplay":"final","finalMessage":"FINAL","startTimeEpoch":1797033600,'
            '"hasStartTime":true,"tba":false,"teams":[{"isHome":true,"nameShort":"Rivier","score":"3"},{"isHome":false,"nameShort":"Worcester St.","score":"1"}]}'
            '{"__typename":"Contest","gameState":"P","statusCodeDisplay":"pre","finalMessage":"","startTimeEpoch":null,'
            '"hasStartTime":false,"tba":true,"teams":[{"isHome":true,"nameShort":"Framingham St."},{"isHome":false,"nameShort":"Saint Joseph (CT)"}]}</script>')

    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp()
        self.saved = ncaa.UPCOMING_PATH
        ncaa.UPCOMING_PATH = os.path.join(self.tmp, "up.json")
        self.asked = []

    def tearDown(self):
        import shutil
        ncaa.UPCOMING_PATH = self.saved
        shutil.rmtree(self.tmp, True)

    def fetch(self, url):
        self.asked.append(url)
        return self.PAGE if "2026/12/21" in url else '<script>{"__typename":"Scoreboard"}</script>'

    def test_reads_games_ahead_and_keeps_them(self):
        up = lambda today: ncaa.ncaa_upcoming("2026-12-20", "2026-12-22", fetch=self.fetch, today=today, pause=0)
        got = up("2026-12-04")
        self.assertEqual(len(self.asked), 3)
        self.assertEqual([(g["date"], g["home"], g["away"], g["start_utc"], g["src"]) for g in got],
                         [("2026-12-21", "Mass Liberal Arts", "Salem St", "2026-12-12T00:00:00Z", "ncaa"),
                          ("2026-12-21", "Framingham St", "Saint Joseph", None, "ncaa")])     # no postponed, no final
        # read again: days more than UPCOMING_NEAR ahead once a week, nearer ones once a day; past days are dropped
        self.asked.clear()
        up("2026-12-04")
        up("2026-12-06")
        self.assertEqual(self.asked, [])                                 # far ahead, read 2 days ago
        up("2026-12-11")
        self.assertEqual(len(self.asked), 3)                             # a week old
        self.asked.clear()
        up("2026-12-12")
        self.assertEqual(self.asked, [])
        up("2026-12-21")
        self.assertEqual(len(self.asked), 2)                             # Dec 21 and 22 are near; Dec 20 is past
        with open(ncaa.UPCOMING_PATH) as f:
            self.assertEqual(sorted(json.load(f)), ["2026-12-21", "2026-12-22"])

    def test_a_page_that_cant_be_read_keeps_what_was_saved(self):
        ncaa.ncaa_upcoming("2026-12-21", "2026-12-21", fetch=self.fetch, today="2026-12-04", pause=0)

        def blocked(url):
            return "<html>Access denied</html>"
        got = ncaa.ncaa_upcoming("2026-12-21", "2026-12-21", fetch=blocked, today="2026-12-20", pause=0)
        self.assertEqual(len(got), 2)


if __name__ == "__main__":
    unittest.main(verbosity=1)
