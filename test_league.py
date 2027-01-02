#!/usr/bin/env python3
"""The league layer (league.py, registry/<league>/league.json; DESIGN 3.1, 3.2, 12.1-12.3).   python3 test_league.py

- league.py: RDL_LEAGUE unset (or empty) is D3 women's; an unknown league id is refused, never guessed; per-season
  values carry over or not as league.json's season_keys say.
- The module-globals rule: each module reads league.current() once, at import, into its old names (ncaa.CONF_RULES,
  ratings.PATHS, ...) and the code reads those names when it runs. Every canary here changes one name (as the
  tests do) and checks the code's behaviour changes with it: a value copied anywhere else at import would fail.
- RDL_LEAGUE hygiene: a stray RDL_LEAGUE never reaches a D3 women's build (update.py, the golden) or a gate suite
  (test.py's test_env).
- Gate cleanliness: test.py's check that the suites left data/, registry/ and sheets/ as committed.
"""
import contextlib
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tools"))
os.environ.pop("RDL_LEAGUE", None)      # this file tests D3 women's, whatever the shell says
import league       # noqa: E402
import ratings      # noqa: E402
import ncaa         # noqa: E402
import standings    # noqa: E402
import teams        # noqa: E402
import livehost     # noqa: E402
import rosters      # noqa: E402
import scoreboard   # noqa: E402
import predlog      # noqa: E402
import pbp          # noqa: E402
import boxscore     # noqa: E402
import ids          # noqa: E402
import export_site  # noqa: E402
import test         # noqa: E402

D3W = "d3-womens-hockey"


def tmpdir(case):
    d = tempfile.mkdtemp()
    case.addCleanup(shutil.rmtree, d, ignore_errors=True)
    return d


def write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(obj, f)
    return path


class LeagueFile(unittest.TestCase):
    def test_unset_is_d3_womens(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("RDL_LEAGUE", None)
            self.assertEqual(league.current().id, D3W)
            os.environ["RDL_LEAGUE"] = ""
            self.assertEqual(league.current().id, D3W)
            os.environ["RDL_LEAGUE"] = D3W
            self.assertEqual(league.current().id, D3W)

    def test_an_unknown_league_is_refused(self):
        for bad in ("d3-mens-hockey-typo", "D3-WOMENS-HOCKEY", "../registry", "d3-womens-hockey/..", "nope"):
            with mock.patch.dict(os.environ, {"RDL_LEAGUE": bad}), self.assertRaises(league.UnknownLeague):
                league.current()
        with self.assertRaises(league.UnknownLeague):
            league.load("no-such-league")

    def test_leagues(self):
        self.assertIn(D3W, league.leagues())
        self.assertEqual(league.leagues(), sorted(league.leagues()))
        for lid in league.leagues():
            L = league.load(lid)
            self.assertEqual(L.id, lid)
            self.assertTrue(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", lid))

    def test_d3_womens_file(self):
        L = league.load(D3W)
        self.assertEqual((L.code, L.sport, L.data_root), ("w3", "whockey", "data"))
        with open(os.path.join(HERE, "focus.json")) as f:
            self.assertEqual(L.build_team, json.load(f)["team"])      # focus.json stays the build team's source
        self.assertEqual(L.own_race_conf, "SUNYAC")
        self.assertIn(L.build_team, L.season_value("conferences", ratings.SEASON)[L.own_race_conf])
        self.assertEqual(L.data_path("/r", "pbp"), os.path.join("/r", "data", "pbp"))
        with open(os.path.join(HERE, "registry", D3W, "teams.json")) as f:
            self.assertEqual(json.load(f)["league"], L.id)

    def test_seasons(self):
        L = league.load(D3W)
        self.assertEqual(L.season_entry("field", "2026-27")[1:], ("2026-27", "recorded"))
        self.assertEqual(L.season_entry("npi", "2026-27")[1:], ("2025-26", "inferred: carried over from 2025-26"))
        self.assertEqual(L.season_entry("field", "2027-28")[1:], ("2026-27", "inferred: carried over from 2026-27"))
        self.assertEqual(L.season_value("field", "2024-25"), L.season_value("field", "2025-26"))   # as field_rules
        self.assertEqual(L.season_value("finals_host", "2026-27"), "Plattsburgh")
        self.assertEqual(L.season_entry("finals_host", "2027-28"), (None, None, "not recorded"))   # never carried
        self.assertEqual(L.season_entry("finals_host", "2025-26"), (None, None, "not recorded"))
        with self.assertRaises(KeyError):
            L.season_value("no_such_key", "2026-27")
        self.assertEqual(list(L.by_season("field")), ["2025-26", "2026-27"])

    def test_values_are_copies(self):
        L = league.load(D3W)
        L.season_value("conferences", "2026-27")["CNE"].append("Nobody")
        L.ratings_settings["spread"] = 9
        self.assertNotIn("Nobody", L.season_value("conferences", "2026-27")["CNE"])
        self.assertEqual(L.ratings_settings["spread"], 0.0)

    def test_the_modules_hold_this_league(self):
        L = league.load(D3W)
        self.assertEqual(ids.LEAGUE, L.id)
        self.assertEqual(ratings.PATHS, tuple(L.schedule_paths))
        self.assertEqual(rosters.PATHS, tuple(L.roster_paths))
        self.assertEqual(ncaa.FIELDS, L.by_season("field"))
        self.assertEqual(list(ncaa.CONFERENCES), list(L.season_value("conferences", ratings.SEASON)))
        self.assertIs(ncaa.CONFERENCES[L.own_race_conf], standings.MEMBERS)    # one list, as before
        self.assertEqual(ncaa.FINALS_HOST, L.season_value("finals_host", ratings.SEASON))
        self.assertEqual(ncaa.CONF_RULES["SUNYAC"]["points"], (2, 2, 1, 1))
        self.assertIsInstance(ncaa.NPI["ot_regular"], tuple)
        self.assertIsInstance(ncaa.RULE_SOURCES["SUNYAC"]["points"], tuple)
        self.assertEqual(list(ncaa.RULES), ["field", "npi", "bracket", "approximations", "checks", "sources"])


class Canaries(unittest.TestCase):
    """Change one module name; the code that reads it must behave differently (DESIGN 12.1 module-globals rule)."""

    # ---- ratings
    def test_ratings_paths(self):
        asked = []

        def cached(key, fetch, max_age=None):
            asked.append(fetch())
            return ""
        with mock.patch.object(ncaa.netcache, "cached", cached), mock.patch.object(ratings, "get", lambda u: u):
            ncaa.schedule_page("https://a.example", "2026-27")
            self.assertTrue(asked and all("/womens-ice-hockey/" in u or "/whockey/" in u or "/womens-hockey/" in u for u in asked))
            asked.clear()
            with mock.patch.object(ratings, "PATHS", ("/sports/mens-ice-hockey/schedule/{s}",)):
                ncaa.schedule_page("https://a.example", "2026-27")
        self.assertEqual(asked, ["https://a.example/sports/mens-ice-hockey/schedule/2026-27",
                                 "https://a.example/sports/mens-ice-hockey/schedule/2026-2027"])

    def test_ratings_skip_hosts(self):
        page = ('<li class="sidearm-schedule-game x"><div class="sidearm-schedule-game-opponent-name">'
                '<a href="https://www.foo.example/x">Foo</a></div></li>')
        self.assertIn("Foo", ratings.opponent_sites(page, "own.example"))
        with mock.patch.object(ratings, "SKIP_HOSTS", ("foo.example",)):
            self.assertEqual(ratings.opponent_sites(page, "own.example"), {})

    def test_ratings_settings(self):
        with mock.patch.object(ratings, "SETTINGS", {"spread": 0.7}):
            self.assertEqual(ncaa.ncaa_spread(), 0.7)
        with mock.patch.object(ratings, "SETTINGS", {"spread": 0.7, "ncaa_spread": 1.2}):
            self.assertEqual(ncaa.ncaa_spread(), 1.2)

    def test_ratings_paths_of_data(self):
        d = tmpdir(self)
        cache = write(os.path.join(d, "box.json"), {"games": {"k": {"date": "2999-01-01"}}, "skip": ["s"]})
        with mock.patch.object(ratings, "CACHE", cache):
            self.assertEqual(ratings.load_cache()["skip"], ["s"])
        with mock.patch.object(ratings, "OUT", os.path.join(d, "none.json")), self.assertRaises(OSError) as e:
            ratings.matchup("A", "B", True)
        self.assertEqual(e.exception.filename, os.path.join(d, "none.json"))
        last = write(os.path.join(d, "last.json"), [{"date": "2026-01-0%d" % i, "home": "Aa", "away": "Bb", "gh": 5, "ga": 0,
                                                     "sh": 30, "sa": 10} for i in range(1, 4)])
        with mock.patch.object(ratings, "LAST_SEASON", last), mock.patch.object(ratings, "_last", None):
            att, _ = ratings.last_season()
        self.assertEqual(sorted(att), ["Aa", "Bb"])

    # ---- ncaa
    def test_conferences(self):
        self.assertIn("Curry", ncaa.members("CNE"))
        with mock.patch.dict(ncaa.CONFERENCES, {"CNE": ["Aa", "Bb"]}):
            self.assertEqual(ncaa.members("CNE"), ["Aa", "Bb"])
        with mock.patch.object(ncaa, "CONFERENCES", {"X": ["Cc"]}):
            self.assertEqual(ncaa.members("X"), ["Cc"])

    def _field(self, n=13):
        confs = ["MIAC", "NCHA", "WIAC", "NESCAC", "UCHC", "CNE", "MAC", "SUNYAC", "LEC", "MASCAC", "MIAC", "NCHA", "NESCAC",
                 "WIAC"][:n]
        return {f"T{i}": 100 - i for i in range(n)}, {f"T{i}": c for i, c in enumerate(confs)}

    def test_west_and_conf(self):
        field, conf_of = self._field()
        a = ncaa.build_bracket(field, conf_of)
        with mock.patch.object(ncaa, "WEST", set()):
            self.assertNotEqual(ncaa.build_bracket(field, conf_of)["first_round"], a["first_round"])
        with mock.patch.object(ncaa, "CONF", conf_of):         # the default conf_of is read when it's called
            self.assertEqual(ncaa.build_bracket(field), a)

    def test_ncaa_byes(self):
        self.assertEqual(len(ncaa.build_bracket(*self._field())["seeds"]), 3)
        field, conf_of = self._field(14)                  # 4 byes and 5 first-round games
        with mock.patch.object(ncaa, "NCAA_BYES", 4):
            self.assertEqual(ncaa.build_bracket(field, conf_of)["seeds"], ["T0", "T1", "T2", "T3"])

    def test_finals_host(self):
        field, conf_of = self._field()
        br = ncaa.build_bracket(field, conf_of)

        class S:                          # the home team always wins; remember which games were neutral
            def __init__(self):
                self.calls = []

            def playoff(self, h, v, neutral=False):
                self.calls.append((h, v, neutral))
                return h, None
        runs = {}
        for host in (None, "T0"):
            s = S()
            with mock.patch.object(ncaa, "FINALS_HOST", host):
                ncaa.play_ncaa(br, field, s)
            runs[host] = [c for c in s.calls[-3:-1]]         # the two semifinals
        self.assertTrue(all(c[2] for c in runs[None]))
        self.assertIn(("T0", runs["T0"][0][1], False), runs["T0"])

    def test_fields(self):
        with mock.patch.object(ncaa, "FIELDS", {"2020-21": {"aq": ["X"], "at_large": 1, "source": "s", "note": "n"}}):
            self.assertEqual(ncaa.field_rules("2026-27")["aq"], ["X"])
        self.assertEqual(ncaa.field_rules("2026-27")["at_large"], 4)

    def test_npi(self):
        games = [{"home": "A", "away": "B", "gh": 3, "ga": 1}, {"home": "B", "away": "C", "gh": 2, "ga": 1},
                 {"home": "A", "away": "C", "gh": 4, "ga": 0}, {"home": "C", "away": "B", "gh": 1, "ga": 0, "ot": True}]
        a = ncaa.npi(games)
        with mock.patch.dict(ncaa.NPI, {"win_pct": 0.9, "sos": 0.1}):
            self.assertNotEqual(ncaa.npi(games), a)
        with mock.patch.object(ncaa, "NPI", dict(ncaa.NPI, ot_regular=(100, 0))):
            self.assertNotEqual(ncaa.npi(games), a)

    def test_ncaa_com(self):
        asked = []
        d = tmpdir(self)
        with mock.patch.object(ncaa, "UPCOMING_PATH", os.path.join(d, "up.json")), \
                mock.patch.object(ncaa, "NCAA_COM", "icehockey-men/d1"):
            ncaa.ncaa_upcoming("2026-12-05", "2026-12-05", fetch=lambda u: asked.append(u) or "", today="2026-12-04", pause=0)
        self.assertEqual(asked, ["https://www.ncaa.com/scoreboard/icehockey-men/d1/2026/12/05/all-conf"])

    def test_selection_day(self):
        self.assertEqual(ncaa.selection_day("2026-12-04"), "2027-03-07")
        with mock.patch.dict(ncaa.SELECTION, {"weeks": 1}):
            self.assertEqual(ncaa.selection_day("2026-12-04"), "2027-03-21")
        with mock.patch.dict(ncaa.SELECTION, {"rule": "made_up"}), self.assertRaises(ValueError):
            ncaa.selection_day("2026-12-04")

    def test_central(self):
        self.assertEqual(ncaa.tz_of("Cortland"), "America/New_York")
        with mock.patch.object(ncaa, "CENTRAL", {"Cortland"}):
            self.assertEqual(ncaa.tz_of("Cortland"), "America/Chicago")

    def test_live_link(self):
        page = ('<li class="sidearm-schedule-game sidearm-schedule-home-game"><div class="sidearm-schedule-game-opponent-date">'
                '<span>Nov 1 (Sat)</span><span>3:00 PM</span></div><div class="sidearm-schedule-game-opponent-name">'
                '<a href="https://www.oswego.example/">Oswego</a></div><a href="/sidearmstats/mhockey/summary">Live</a></li>\n</ul>')
        with mock.patch.object(ncaa, "schedule_page", lambda site, season: page):
            self.assertIsNone(ncaa.team_games("Cortland", "https://c.example", "2026-27")[0]["live"])
            men = re.compile(ncaa._LIVE.pattern.replace("whockey", "mhockey"), re.I)
            with mock.patch.object(ncaa, "_LIVE", men):
                self.assertEqual(ncaa.team_games("Cortland", "https://c.example", "2026-27")[0]["live"],
                                 "https://c.example/sidearmstats/mhockey/summary")

    def test_not_playing(self):
        self.assertIsNone(ncaa.not_playing("Cortland", "2026-27"))
        with mock.patch.dict(ncaa.NOT_PLAYING, {"Cortland": {"from": "2026-27", "text": "t", "source": "s"}}):
            self.assertEqual(ncaa.not_playing("Cortland", "2026-27")["text"], "t")

    def test_known_outside(self):
        d = tmpdir(self)
        os.makedirs(os.path.join(d, "data"))

        def team_names():
            export_site.write_health(d, {})
            with open(os.path.join(d, "data", "health.json")) as f:
                return next(c for c in json.load(f)["checks"] if c["name"] == "Team names")["ok"]
        with mock.patch.object(ncaa, "UNMATCHED", {"Westfield St."}):
            self.assertTrue(team_names())
            with mock.patch.object(ncaa, "KNOWN_OUTSIDE", set()):
                self.assertFalse(team_names())

    def test_conf_rules(self):
        games = [{"date": "2026-11-01", "home": "Curry", "away": "Endicott", "gh": 3, "ga": 1, "ot": False, "so": False}]
        self.assertEqual(ncaa.conference_table("CNE", games)[1]["Curry"], 3)
        with mock.patch.dict(ncaa.CONF_RULES, {"CNE": dict(ncaa.CONF_RULES["CNE"], points=(5, 2, 1, None))}):
            self.assertEqual(ncaa.conference_table("CNE", games)[1]["Curry"], 5)

    def _rule(self, conf, name):
        return next(r for r in ncaa.conference_rules(conf) if r["rule"] == name)

    def test_tiebreaks(self):
        self.assertTrue(self._rule("MIAC", "tiebreak")["text"].startswith("Teams level on points: head-to-head points"))
        with mock.patch.dict(ncaa.TIEBREAKS, {"MIAC": ["wins"]}):
            self.assertNotIn("head-to-head", self._rule("MIAC", "tiebreak")["text"])
        sunyac = self._rule("SUNYAC", "tiebreak")["text"]                 # SUNYAC has none: DEFAULT_TIEBREAK
        with mock.patch.object(ncaa, "DEFAULT_TIEBREAK", ["wins"]):
            self.assertNotEqual(self._rule("SUNYAC", "tiebreak")["text"], sunyac)

    def test_rule_sources(self):
        self.assertEqual(self._rule("MIAC", "points")["status"], "sourced")
        with mock.patch.dict(ncaa.RULE_SOURCES, {"MIAC": dict(ncaa.RULE_SOURCES["MIAC"], points=("assumed", None, "n"))}):
            self.assertEqual(self._rule("MIAC", "points")["status"], "assumed")

    def test_aq_formats_and_sources(self):
        lec = self._rule("LEC", "format")
        self.assertEqual(lec["value"], "six_byes2_reseed")
        with mock.patch.dict(ncaa.AQ_FORMATS, {"LEC": dict(ncaa.AQ_FORMATS["LEC"], format="four")}):
            self.assertEqual(self._rule("LEC", "format")["value"], "four")
        with mock.patch.dict(ncaa.AQ_SOURCES, {"LEC": "Rivier: 2026 MASCAC semifinals"}):
            self.assertNotEqual(self._rule("LEC", "format")["source"], lec["source"])

    def test_rules(self):
        self.assertIn("MIAC women's hockey policy book (revised June 2026)", ncaa.recorded_sources())
        with mock.patch.dict(ncaa.RULES, {"sources": [["Only this", "https://x.example"]]}):
            self.assertNotIn("MIAC women's hockey policy book (revised June 2026)", ncaa.recorded_sources())
            self.assertIn("Only this", ncaa.recorded_sources())

    def test_real_fields(self):
        played = [{"date": "2026-01-01", "home": "A", "away": "B", "gh": 3, "ga": 0},
                  {"date": "2026-01-02", "home": "B", "away": "C", "gh": 3, "ga": 0}]
        fake = {"x": {"aq": {"C"}, "at_large": {"A"}, "selection": "2026-03-01"}}
        with mock.patch.object(ncaa, "REAL_FIELDS", fake):
            self.assertEqual(ncaa.check("x", played)["real"], ["A"])
        with self.assertRaises(KeyError):
            ncaa.check("x", played)

    def test_past_games(self):
        d = tmpdir(self)
        write(os.path.join(d, "x.json"), [{"date": "2026-01-01", "home": "A", "away": "B"}])
        with mock.patch.object(ncaa, "PAST_GAMES", os.path.join(d, "{season}.json")):
            self.assertEqual(ncaa.past_games("x")[0]["home"], "A")

    def test_sites_and_site_fixes(self):
        d = tmpdir(self)
        sites = write(os.path.join(d, "sites.json"), {t: f"https://{i}.example" for i, t in enumerate(ncaa.TEAMS)})
        with mock.patch.object(ncaa, "SITES", sites), mock.patch.object(ncaa, "SITE_FIXES", {"Cortland": "https://fixed.example"}):
            got = ncaa.discover_sites(verbose=False)
        self.assertEqual(got["Cortland"], "https://fixed.example")
        with open(sites) as f:
            self.assertEqual(json.load(f)["Cortland"], "https://fixed.example")      # SITES is where it's written

    # ---- standings, teams
    def test_standings_members(self):
        rec = {"Aa": [1, 0, 0, 0], "Bb": [2, 0, 0, 0]}
        with mock.patch.object(standings, "MEMBERS", ["Aa", "Bb"]):
            self.assertEqual(standings.rank(rec, {}, random.Random(1)), ["Bb", "Aa"])

    def test_teams_names(self):
        self.assertEqual(teams.conference_names()["SUNYAC"], "State University of New York Athletic Conference")
        with mock.patch.dict(teams.CONFERENCE_NAMES, {"SUNYAC": ("Other", None)}):
            self.assertEqual(teams.conference_names()["SUNYAC"], "Other")
        gap = {"exact": True, "teams": {"Jwu": 1}, "of": {"Jwu": 2}}
        self.assertIn("Johnson & Wales", ncaa.gap_sentence("CNE", gap, "Jwu"))
        with mock.patch.object(teams, "DISPLAY", {"Jwu": "Shown"}):
            self.assertIn("of Shown's", ncaa.gap_sentence("CNE", gap, "Jwu"))

    # ---- livehost, rosters, scoreboard, predlog, pbp, boxscore, ids, export_site
    def test_livehost(self):
        self.assertEqual(livehost.summary_url("x.example"), "https://x.example/sidearmstats/whockey/summary")
        with mock.patch.object(livehost, "SPORT", "mhockey"):
            self.assertEqual(livehost.summary_url("x.example"), "https://x.example/sidearmstats/mhockey/summary")
        self.assertTrue(livehost.never_fetch("ecgulls.com"))
        with mock.patch.object(livehost, "PRESTO_SCHOOLS", ()):
            self.assertFalse(livehost.never_fetch("ecgulls.com"))
        d = tmpdir(self)
        with mock.patch.object(livehost, "PATH", write(os.path.join(d, "lf.json"), {"a.example": {"folder": "af"}})):
            self.assertEqual(livehost.load()["a.example"]["folder"], "af")
        with mock.patch.object(livehost, "SITES", write(os.path.join(d, "s.json"), {"A": "https://a.example"})):
            self.assertEqual(livehost.site_hosts(), ["https://a.example"])

    def test_rosters(self):
        d = tmpdir(self)
        with mock.patch.object(rosters, "PATH", write(os.path.join(d, "r.json"), {"season": "x", "teams": {"t": 1}})):
            self.assertEqual(rosters.load()["season"], "x")
        asked = []
        with mock.patch.object(rosters, "PATHS", ("/sports/mens-ice-hockey/roster",)):
            rosters.refresh(fetch=lambda u: asked.append(u) or "", path=os.path.join(d, "r2.json"), today="2026-12-04",
                            force=True, pause=0, log=lambda *a: None, season="2026-27")
        self.assertTrue(asked and all(u.endswith("/sports/mens-ice-hockey/roster") for u in asked))

    def test_scoreboard(self):
        g = {"id": 1, "sport": {"shortname": "whockey"}, "division": {"name": "DIII"}, "home_team": {"name": "Cortland"},
             "away_team": {"name": "Oswego"}, "media": {"livestats": "https://sidearmstats.com/cort/whockey/"},
             "date_info": {"datetime_utc": "2026-12-04T23:00:00Z", "time": "6 PM"}}
        day = __import__("datetime").date(2026, 12, 4)
        self.assertEqual(len(scoreboard.listed_games(day, {}, fetch=lambda d: [dict(g)])), 1)
        with mock.patch.object(scoreboard, "SPORT", "mhockey"):
            self.assertEqual(scoreboard.listed_games(day, {}, fetch=lambda d: [dict(g)]), [])
        with mock.patch.object(scoreboard, "DIVISION", "DI"):
            self.assertEqual(scoreboard.listed_games(day, {}, fetch=lambda d: [dict(g)]), [])

    def test_predlog_log(self):
        d = tmpdir(self)
        log = write(os.path.join(d, "p.json"), {"2026-12-04|A|B": {"r": {"home": 3.0}}})
        with mock.patch.object(predlog, "LOG", log):
            self.assertEqual(predlog.logged_rates(), {("2026-12-04", "A", "B"): {"home": 3.0}})

    def test_pbp_out(self):
        d = tmpdir(self)
        cache = write(os.path.join(d, "box.json"), {"games": {}, "skip": []})
        with mock.patch.object(pbp, "OUT", os.path.join(d, "pbp")), mock.patch.object(ratings, "CACHE", cache), \
                contextlib.redirect_stdout(io.StringIO()):
            pbp.main()
        self.assertTrue(os.path.isdir(os.path.join(d, "pbp")))

    def test_boxscore_schedule(self):
        asked = []
        with mock.patch.object(boxscore, "get", lambda u: asked.append(u) or ""):
            boxscore.schedule("2026-27")
            with mock.patch.object(boxscore, "SCHEDULE", "https://x.example/sports/mens-ice-hockey/schedule/{season}"):
                boxscore.schedule("2026-27")
        self.assertEqual(asked, ["https://cortlandreddragons.com/sports/womens-ice-hockey/schedule/2026-27",
                                 "https://x.example/sports/mens-ice-hockey/schedule/2026-27"])

    def test_ids(self):
        d = tmpdir(self)
        reg = write(os.path.join(d, "teams.json"), {"league": "zz", "sport": "x", "season": "2026-27", "teams": [
            {"id": "aa", "canon": "Aa", "name": "Aa U", "short": "SAME", "aliases": []},
            {"id": "bb", "canon": "Bb", "name": "Bb U", "short": "SAME", "aliases": []}]})
        self.assertIsNone(ids.id_of("Aa U"))
        with mock.patch.object(ids, "REGISTRY", reg):
            self.assertEqual(ids.id_of("Aa U"), "aa")
            with mock.patch.object(ids, "LEAGUE", "zz"), self.assertRaisesRegex(ValueError, r"registry/zz/teams\.json"):
                teams.short_names()
        with mock.patch.object(ids, "SPORT", "mhockey"):
            self.assertEqual(ids.draft()["sport"], "mhockey")

    def test_export_round(self):
        self.assertTrue(export_site.playoff_flag("SUNYAC Semifinal", "X", "2027-02-27"))
        with mock.patch.object(export_site, "ROUND", re.compile("NESCAC")):
            self.assertFalse(export_site.playoff_flag("SUNYAC Semifinal", "X", "2027-02-27"))


class Hygiene(unittest.TestCase):
    """A stray RDL_LEAGUE never changes a D3 women's build or a gate suite (DESIGN 12.1)."""

    def test_the_gate_drops_it(self):
        with mock.patch.dict(os.environ, {"RDL_LEAGUE": "d3-mens-hockey"}):
            env = test.test_env()
        self.assertNotIn("RDL_LEAGUE", env)

    def _run(self, code, env):
        r = subprocess.run([sys.executable, "-c", code], cwd=HERE, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        return r.stdout.strip()

    def test_a_suite_never_sees_it(self):
        with mock.patch.dict(os.environ, {"RDL_LEAGUE": "no-such-league"}):
            env = test.test_env()
        self.assertEqual(self._run("import ncaa, league; print(league.current().id, len(ncaa.TEAMS))", env),
                         f"{D3W} {len(ncaa.TEAMS)}")

    def test_update_builds_d3_womens(self):
        env = dict(test.test_env(), RDL_LEAGUE="no-such-league")
        out = self._run("import update, ratings, ncaa, export_site, league, os; "
                        "print(league.current().id, 'RDL_LEAGUE' in os.environ, ncaa.FINALS_HOST)", env)
        self.assertEqual(out, f"{D3W} False {ncaa.FINALS_HOST}")
        # without update.py's pop, the same environment is refused (fails closed, never another league's data)
        env = dict(test.test_env(), RDL_LEAGUE="no-such-league")
        r = subprocess.run([sys.executable, "-c", "import ncaa"], cwd=HERE, env=env, capture_output=True, text=True, timeout=120)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("UnknownLeague", r.stderr)

    def test_the_golden_drops_it(self):
        import golden
        self.assertIn("RDL_LEAGUE", golden.ENV_DROP)


class GateClean(unittest.TestCase):
    """test.py's "clean data" check: git status --porcelain of data/, registry/ and sheets/."""

    def git(self, root, *args):
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, timeout=60)

    def test_tracked_data_changes(self):
        root = tmpdir(self)
        self.assertIsNone(test.tracked_data_changes(root))                  # not a git folder: git can't say
        if not shutil.which("git"):
            self.fail("no git")
        self.git(root, "init", "-q")
        self.git(root, "config", "user.email", "t@example.invalid")
        self.git(root, "config", "user.name", "t")
        write(os.path.join(root, "data", "a.json"), {"a": 1})
        write(os.path.join(root, "other", "b.json"), {"b": 1})
        self.git(root, "add", "-A")
        self.git(root, "commit", "-q", "-m", "x")
        self.assertEqual(test.tracked_data_changes(root), "")
        write(os.path.join(root, "other", "b.json"), {"b": 2})               # outside the tracked data: fine
        self.assertEqual(test.tracked_data_changes(root), "")
        write(os.path.join(root, "data", "a.json"), {"a": 2})
        self.assertEqual(test.tracked_data_changes(root), "M data/a.json")
        self.git(root, "checkout", "--", "data")
        write(os.path.join(root, "registry", "x", "league.json"), {})
        self.assertEqual(test.tracked_data_changes(root), "?? registry/")

    def test_a_full_run_checks_it(self):
        saved = test.SUITES
        test.SUITES = [("passes", [sys.executable, "-c", "print('fine')"], HERE, True)]
        self.addCleanup(setattr, test, "SUITES", saved)
        for state, ok in (("", True), (" M data/ratings.json", False)):
            buf = io.StringIO()
            with mock.patch.object(test, "tracked_data_changes", lambda root=None, s=state: s), contextlib.redirect_stdout(buf):
                self.assertEqual(test.run(clean=True), ok)
            self.assertIn("ok   clean data" if ok else "FAIL clean data", buf.getvalue())
        buf = io.StringIO()
        with mock.patch.object(test, "tracked_data_changes", lambda root=None: None), contextlib.redirect_stdout(buf):
            self.assertFalse(test.run(clean=True))
        with mock.patch.object(test, "tracked_data_changes", lambda root=None: self.fail("checked")), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(test.run())                                     # quick and programmatic runs don't


if __name__ == "__main__":
    unittest.main()
