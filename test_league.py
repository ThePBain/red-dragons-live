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
- Paths (R1b, DESIGN 3.3): paths.py places every league's files (D3 women's exactly where they were; others under
  data/leagues/<league>/ and site/data/<league>/, cache names qualified), the made-up test registry is read only
  under the gate's network block, and the lint ratchet counts "data" path literals.
- Names and ids (DESIGN 3.4, 12.3): ratings.resolve is D3 women's canon unchanged and elsewhere an exact registry
  match after a pre-clean; qualified ids, opaque outside-opponent record ids, per-league frozen ids, registry
  time zones (D3 women's from its Central list).
- The standings split (DESIGN 12.2): poisson in sampling.py, standings.py with no top-level ncaa import, its race
  and sources only where league.json names an own race.
  (The write fence itself, a whole build of a made-up league, is test_league_fence.py.)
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
import paths        # noqa: E402
import netcache     # noqa: E402
import scouting     # noqa: E402
import sampling     # noqa: E402
import lint         # noqa: E402

D3W = "d3-womens-hockey"
FENCE = os.path.join(HERE, "fixtures", "league-fence")
FENCE_REGISTRY = os.path.join(FENCE, "registry")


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
    """Change one module name; the code that reads it must behave differently (DESIGN 12.1 module-globals rule). Each
    alias is REBOUND (mock.patch.object), never only changed in place: an in-place change (patch.dict) would also show
    through a copy captured at import (a default argument, X = ncaa.CONF_RULES elsewhere), which is what the rule forbids."""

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
        with mock.patch.object(ncaa, "SELECTION", dict(ncaa.SELECTION, weeks=1)):    # rebound: read when it runs
            self.assertEqual(ncaa.selection_day("2026-12-04"), "2027-03-21")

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
        with mock.patch.object(ncaa, "NOT_PLAYING", {"Cortland": {"from": "2026-27", "text": "u", "source": "s"}}):
            self.assertEqual(ncaa.not_playing("Cortland", "2026-27")["text"], "u")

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
        with mock.patch.object(ncaa, "CONF_RULES", {**ncaa.CONF_RULES, "CNE": dict(ncaa.CONF_RULES["CNE"], points=(5, 2, 1, None))}):
            self.assertEqual(ncaa.conference_table("CNE", games)[1]["Curry"], 5)

    def _rule(self, conf, name):
        return next(r for r in ncaa.conference_rules(conf) if r["rule"] == name)

    def test_tiebreaks(self):
        self.assertTrue(self._rule("MIAC", "tiebreak")["text"].startswith("Teams level on points: head-to-head points"))
        with mock.patch.dict(ncaa.TIEBREAKS, {"MIAC": ["wins"]}):
            self.assertNotIn("head-to-head", self._rule("MIAC", "tiebreak")["text"])
        with mock.patch.object(ncaa, "TIEBREAKS", dict(ncaa.TIEBREAKS, MIAC=["wins"])):
            self.assertNotIn("head-to-head", self._rule("MIAC", "tiebreak")["text"])
        sunyac = self._rule("SUNYAC", "tiebreak")["text"]                 # SUNYAC has none: DEFAULT_TIEBREAK
        with mock.patch.object(ncaa, "DEFAULT_TIEBREAK", ["wins"]):
            self.assertNotEqual(self._rule("SUNYAC", "tiebreak")["text"], sunyac)

    def test_rule_sources(self):
        self.assertEqual(self._rule("MIAC", "points")["status"], "sourced")
        with mock.patch.dict(ncaa.RULE_SOURCES, {"MIAC": dict(ncaa.RULE_SOURCES["MIAC"], points=("assumed", None, "n"))}):
            self.assertEqual(self._rule("MIAC", "points")["status"], "assumed")
        with mock.patch.object(ncaa, "RULE_SOURCES", dict(ncaa.RULE_SOURCES, MIAC=dict(ncaa.RULE_SOURCES["MIAC"], points=("assumed", None, "n")))):
            self.assertEqual(self._rule("MIAC", "points")["status"], "assumed")

    def test_aq_formats_and_sources(self):
        lec = self._rule("LEC", "format")
        self.assertEqual(lec["value"], "six_byes2_reseed")
        with mock.patch.dict(ncaa.AQ_FORMATS, {"LEC": dict(ncaa.AQ_FORMATS["LEC"], format="four")}):
            self.assertEqual(self._rule("LEC", "format")["value"], "four")
        with mock.patch.dict(ncaa.AQ_SOURCES, {"LEC": "Rivier: 2026 MASCAC semifinals"}):
            self.assertNotEqual(self._rule("LEC", "format")["source"], lec["source"])
        with mock.patch.object(ncaa, "AQ_FORMATS", dict(ncaa.AQ_FORMATS, LEC=dict(ncaa.AQ_FORMATS["LEC"], format="four"))):
            self.assertEqual(self._rule("LEC", "format")["value"], "four")
        with mock.patch.object(ncaa, "AQ_SOURCES", dict(ncaa.AQ_SOURCES, LEC="Rivier: 2026 MASCAC semifinals")):
            self.assertNotEqual(self._rule("LEC", "format")["source"], lec["source"])

    def test_rules(self):
        self.assertIn("MIAC women's hockey policy book (revised June 2026)", ncaa.recorded_sources())
        with mock.patch.dict(ncaa.RULES, {"sources": [["Only this", "https://x.example"]]}):
            self.assertNotIn("MIAC women's hockey policy book (revised June 2026)", ncaa.recorded_sources())
            self.assertIn("Only this", ncaa.recorded_sources())
        with mock.patch.object(ncaa, "RULES", dict(ncaa.RULES, sources=[["Only this", "https://x.example"]])):
            self.assertNotIn("MIAC women's hockey policy book (revised June 2026)", ncaa.recorded_sources())

    def test_finals_text(self):
        # RULES' bracket line gets this season's finals sentence when used (ncaa.rules), so rebinding FINALS_TEXT shows
        clause = " The semifinals and final (Mar. 2027) are at Plattsburgh's Stafford Ice Arena."
        self.assertTrue(ncaa.rules()["bracket"].endswith(clause))
        with mock.patch.object(ncaa, "FINALS_TEXT", None):
            self.assertEqual(ncaa.rules()["bracket"], ncaa.RULES["bracket"])
            self.assertNotIn("Plattsburgh", ncaa.rules()["bracket"])
            self.assertNotIn("Plattsburgh", ncaa.disclose_gaps({"table": []}, {})["rules"]["bracket"])
        with mock.patch.object(ncaa, "FINALS_TEXT", "Finals at X."):
            self.assertTrue(ncaa.rules()["bracket"].endswith(" Finals at X."))

    def test_finals_site(self):
        import test_league_pages
        self.assertEqual(test_league_pages.run(sims=50, per_team=False)["bracket"]["finals_site"], ncaa.FINALS_SITE)
        with mock.patch.object(ncaa, "FINALS_SITE", "Somewhere (Some Arena)"):
            self.assertEqual(test_league_pages.run(sims=50, per_team=False)["bracket"]["finals_site"], "Somewhere (Some Arena)")

    def test_build_team_is_read_when_used(self):
        # focus.TEAM is read when simulate runs (not copied at import); HAS_BUILD_TEAM off: no what_matters at all
        import focus
        import test_league_pages
        self.assertEqual(test_league_pages.run(sims=50, per_team=False)["what_matters"]["team"], focus.TEAM)
        self.assertEqual(test_league_pages.run(team="Elmira", sims=50, per_team=False)["what_matters"]["team"], "Elmira")
        with mock.patch.object(ncaa, "HAS_BUILD_TEAM", False):
            self.assertNotIn("what_matters", test_league_pages.run(sims=50, per_team=False))
        with mock.patch.object(ncaa, "HAS_BUILD_TEAM", False):
            self.assertIsNone(ncaa.build_team())
        with mock.patch.object(focus, "TEAM", "Elmira"):
            self.assertEqual(ncaa.build_team(), "Elmira")

    def test_build_team_seeds_the_crawl(self):
        # the build team's site is crawled first (level 0), read from focus.TEAM when crawl runs; HAS_BUILD_TEAM off:
        # team_sites is the registry's and no team is first
        import focus
        tmp = tmpdir(self)

        def first_crawled():
            asked = []

            def boxes(site, want_page=False):
                asked.append(site)
                return [], ""
            with mock.patch.object(ratings, "team_sites", lambda: {"Alpha": "https://alpha.example", "Bravo": "https://bravo.example"}), \
                    mock.patch.object(ratings, "load_cache", lambda: {"games": {}, "skip": []}), \
                    mock.patch.object(ratings, "schedule_boxscores", boxes), \
                    mock.patch.object(ratings, "CACHE", os.path.join(tmp, "ratings-cache.json")), \
                    mock.patch.object(ratings.paths, "repo_data", lambda *a, **k: os.path.join(tmp, "none.json")), \
                    contextlib.redirect_stdout(io.StringIO()):
                ratings.crawl(verbose=False)
            return asked[0]
        with mock.patch.object(focus, "TEAM", "Bravo"):
            self.assertEqual(first_crawled(), "https://bravo.example")
            with mock.patch.object(ratings, "HAS_BUILD_TEAM", False):
                self.assertEqual(first_crawled(), "https://alpha.example")
        with mock.patch.object(ratings, "get", lambda u: ""):
            with mock.patch.object(focus, "TEAM", "Bravo"):
                self.assertEqual(ratings.team_sites(), {"Bravo": ratings.CORTLAND_SITE})
            with mock.patch.object(ratings, "HAS_BUILD_TEAM", False), \
                    mock.patch.object(ratings, "registry_sites", lambda: {"Registry": "https://r.example"}):
                self.assertEqual(ratings.team_sites(), {"Registry": "https://r.example"})

    def test_build_team_vs_list(self):
        # teams.build's vs_cortland lists games against focus.TEAM, read when it runs; HAS_BUILD_TEAM off: no such list
        import focus
        import test_league_pages

        def pages(patch=()):
            tmp = tmpdir(self)
            g = {"date": "2027-01-09", "home": "Utica", "away": "Cortland", "neutral": False, "post": False, "conf": False,
                 "gh": 1, "ga": 2, "ot": False, "so": False}
            with contextlib.ExitStack() as st:
                for mod, name, v in patch:
                    st.enter_context(mock.patch.object(mod, name, v))
                teams.build(tmp, played=[g], remaining=[], R=test_league_pages.ratings_fixture(), ncaa_out={}, feeds=[],
                            known={}, logged={}, names={}, today="2027-01-10")
            return {t: json.load(open(os.path.join(tmp, "data", "teams", t + ".json"))) for t in ("cortland", "utica")}
        base = pages()
        self.assertEqual([x["date"] for x in base["utica"]["vs_cortland"]], ["2027-01-09"])
        self.assertEqual(base["cortland"]["vs_cortland"], [])
        moved = pages([(focus, "TEAM", "Utica")])
        self.assertEqual(moved["utica"]["vs_cortland"], [])
        self.assertEqual([x["date"] for x in moved["cortland"]["vs_cortland"]], ["2027-01-09"])
        off = pages([(teams, "HAS_BUILD_TEAM", False)])
        self.assertFalse([t for t, f in off.items() if "vs_cortland" in f])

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
        with mock.patch.object(teams, "CONFERENCE_NAMES", dict(teams.CONFERENCE_NAMES, SUNYAC=("Another", None))):
            self.assertEqual(teams.conference_names()["SUNYAC"], "Another")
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

    def test_scoreboard_places_names_with_the_leagues_resolver(self):
        # R1 review: outside D3 women's the listing used ids.id_of (exact) after clean(), so "#12/13 X" became "/13 X",
        # tagged ranks and short codes were dropped or half-placed, and rows kept Sidearm's int id (DESIGN 3.4, 12.3)
        code = r'''
import json, datetime, scoreboard, ratings
day = datetime.date(2026, 12, 12)
def row(i, home, away, link="", t="2026-12-13T00:00:00Z"):
    return {"id": i, "sport": {"shortname": "mhockey"}, "division": {"name": "TEST"}, "home_team": {"name": home},
            "away_team": {"name": away}, "media": {"livestats": link}, "date_info": {"datetime_utc": t, "time": "7 PM"}}
games = [row(101, "#12/13 Alpha University", "BRA"), row(102, "<span>No. 6</span> Charlie University", "Zulu State"),
         row(103, "RV Delta University", "Outside Tech", t="2026-12-12T18:00:00Z"),
         row(104, "Delta University", "Outside Tech", t="2026-12-12T23:00:00Z"),
         row(105, "ASU", "Echo University", "https://hotel.example/sidearmstats/mhockey/summary"),
         row(106, "ASU", "Foxtrot University"), row(107, "Nowhere A", "Nowhere B")]
listed = scoreboard.listed_games(day, {}, fetch=lambda d: [dict(g) for g in games])
rec = {"id": "2026-12-12-tf--alpha-tf--bravo", "date": "2026-12-12", "home": "tf--alpha", "away": "tf--bravo",
       "start_utc": "2026-12-13T00:00:00Z", "neutral": False, "folder": None, "final": None}
out = scoreboard.merge(day, listed, [rec])
print(json.dumps({"listed": [{k: x[k] for k in ("home", "away", "home_id", "away_id", "home_team", "away_team",
                                                "home_name", "away_name")} for x in listed],
                  "ids": [x["id"] for x in out], "unmatched": sorted(ratings.UNMATCHED)}))
'''
        o = run_in(fence_env(RDL_TEST_OFFLINE="1"), code)
        rows = {(x["home_id"], x["away_id"]): x for x in o["listed"]}
        a = rows[("tf--alpha", "tf--bravo")]
        self.assertEqual((a["home"], a["home_team"], a["home_name"]), ("Alpha University", "Alpha", "Alpha University"))
        self.assertEqual((a["away_team"], a["away_name"]), ("Bravo", "Bravo University"))       # a unique short code
        c = rows[("tf--charlie", None)]
        self.assertEqual((c["home"], c["home_name"], c["away_name"], c["away_team"]),
                         ("Charlie University", "Charlie University", "Zulu State", None))
        self.assertEqual(rows[("tf--delta", None)]["home_name"], "Delta University")           # "RV" off
        self.assertEqual(rows[("tf--hotel", "tf--echo")]["home_name"], "Hotel University")     # ASU: the link's school
        self.assertEqual(rows[(None, "tf--foxtrot")]["home_name"], "ASU")     # ASU with no link: no one's, never a guess
        self.assertEqual(len(o["listed"]), 6)      # two teams outside the league: not the league's game
        self.assertEqual(sorted(o["ids"]), ["2026-12-12-tf--alpha-tf--bravo", "2026-12-12-tf--hotel-tf--echo",
                                            "2026-12-12-tf--x-charlie-zulu-state", "2026-12-12-tf--x-delta-outside-tech",
                                            "2026-12-12-tf--x-delta-outside-tech-2", "2026-12-12-tf--x-foxtrot-asu"])
        self.assertTrue(all(isinstance(i, str) and i.startswith("2026-12-12-tf--") for i in o["ids"]))
        self.assertEqual(o["unmatched"], ["ASU", "Outside Tech", "Zulu State"])     # a league team's games only

    def test_the_link_owner_by_its_sidearm_folder(self):
        # R1 review: live_host is a bare Sidearm folder (docs/data-contracts.md section 1), but link_owner read it as a URL,
        # so the usual https://sidearmstats.com/<folder>/... link placed no one and a shared code stayed unplaced
        with open(os.path.join(FENCE_REGISTRY, "test-fence", "teams.json")) as f:
            reg = json.load(f)
        for t in reg["teams"]:
            if t["id"] == "tf--hotel":
                t["live_host"] = "hotelfold"
        path = write(os.path.join(tmpdir(self), "teams.json"), reg)
        with mock.patch.object(ids, "REGISTRY", path):
            self.assertEqual(scoreboard.link_owner("https://sidearmstats.com/hotelfold/mhockey/game.json"), "tf--hotel")
            self.assertEqual(scoreboard.link_owner("https://sidearmstats.com/HotelFold/mhockey/"), "tf--hotel")
            self.assertEqual(scoreboard.link_owner("https://hotel.example/sidearmstats/mhockey/summary"), "tf--hotel")
            self.assertIsNone(scoreboard.link_owner("https://sidearmstats.com/someoneelse/mhockey/game.json"))
            self.assertIsNone(scoreboard.link_owner("hotelfold"))                       # a folder alone is no link
            self.assertIsNone(scoreboard.link_owner(""))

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

    def test_a_draft_outside_d3_womens(self):
        # R1 review: --draft gave bare ids, D3 women's ALIASES and the build team's short/nickname/site in any league
        import focus
        with mock.patch.object(ids, "observed_names", lambda: []):
            d3w = {t["canon"]: t for t in ids.draft()["teams"]}
            with mock.patch.object(ids, "QUALIFIED", True), mock.patch.object(ids, "CODE", "m3"), \
                    mock.patch.object(ids, "HAS_BUILD_TEAM", False), \
                    mock.patch.object(ids, "REGISTRY", os.path.join(tmpdir(self), "none.json")):
                out = {t["canon"]: t for t in ids.draft()["teams"]}
        self.assertEqual(d3w[focus.TEAM]["short"], focus.SHORT)                 # D3 women's as before
        self.assertEqual(d3w[focus.TEAM]["id"], ids.slugify(focus.TEAM))
        self.assertTrue(all(t["id"].startswith("m3--") for t in out.values()))
        self.assertEqual(out[focus.TEAM]["id"], "m3--" + ids.slugify(focus.TEAM))
        self.assertIsNone(out[focus.TEAM]["nickname"])
        for c, t in out.items():                  # only its own names: never ratings.ALIASES or EXTRA_ALIASES
            self.assertEqual(set(t["aliases"]), {a for a in (ids.norm(c), ids.norm(teams.DISPLAY.get(c, c)))
                                                 if a not in ids.NOT_ALIASES}, c)
        self.assertTrue([c for c in d3w if set(d3w[c]["aliases"]) != set(out[c]["aliases"])])

    def test_export_round(self):
        self.assertTrue(export_site.playoff_flag("SUNYAC Semifinal", "X", "2027-02-27"))
        with mock.patch.object(export_site, "ROUND", re.compile("NESCAC")):
            self.assertFalse(export_site.playoff_flag("SUNYAC Semifinal", "X", "2027-02-27"))


    # ---- R1 review: aliases read at run time that no canary rebound
    def test_ncaa_checks(self):
        self.assertNotEqual(ncaa.rules_checks()[0], "x")
        with mock.patch.object(ncaa, "CHECKS", ["x"]):
            self.assertEqual(ncaa.rules_checks()[0], "x")

    def test_ncaa_season_from(self):
        self.assertEqual(self._rule("CNE", "points")["status"], "sourced")
        with mock.patch.object(ncaa, "SEASON_FROM", {"conf_rules": "2025-26"}):
            r = self._rule("CNE", "points")
        self.assertEqual(r["status"], "inferred")
        self.assertTrue(r["note"].startswith("carried over from 2025-26"))

    def test_ncaa_past_added(self):
        d = tmpdir(self)
        extra = {"date": "2025-10-01", "home": "Made Up A", "away": "Made Up B", "gh": 1, "ga": 0}
        with open(os.path.join(d, "2025-26-added.json"), "w") as f:
            json.dump([extra], f)
        with mock.patch.object(ncaa, "PAST_ADDED", os.path.join(d, "none-{season}.json")):
            frozen = ncaa.past_games("2025-26")
        self.assertNotIn(extra, ncaa.past_games("2025-26"))
        with mock.patch.object(ncaa, "PAST_ADDED", os.path.join(d, "{season}-added.json")):
            self.assertEqual(ncaa.past_games("2025-26"), sorted(frozen + [extra], key=lambda g: g["date"]))

    def test_ncaa_selection_days(self):
        self.assertEqual(ncaa.selection_day("2026-12-01"), "2027-03-07")
        with mock.patch.object(ncaa, "SELECTION_DAYS", {"2026-27": "2027-03-14"}):
            self.assertEqual(ncaa.selection_day_entry("2026-12-01"), ("2027-03-14", "recorded"))
            self.assertEqual(ncaa.selection_day("2027-12-01"), "2028-03-05")          # another season: the rule

    def test_a_recorded_selection_day_is_used(self):
        # R1 review: seasons.<s>.selection_day (never-carry) was ignored for the rule; a made-up league records one
        reg = tmpdir(self)
        shutil.copytree(os.path.join(FENCE_REGISTRY, "test-fence"), os.path.join(reg, "test-fence"))
        p = os.path.join(reg, "test-fence", "league.json")
        with open(p) as f:
            data = json.load(f)
        data["seasons"]["2026-27"]["selection_day"] = "2027-03-14"
        with open(p, "w") as f:
            json.dump(data, f)
        out = run_in(dict(fence_env(), RDL_TEST_REGISTRY=reg), "import json, ncaa\nprint(json.dumps("
                     "[ncaa.selection_day_entry('2026-12-01'), ncaa.selection_day_entry('2027-12-01')]))")
        self.assertEqual(out[0], ["2027-03-14", "recorded"])
        self.assertEqual(out[1][0], "2028-03-05")                                  # never carried: the rule's, labelled
        self.assertTrue(out[1][1].startswith("inferred"), out[1])

    def test_ids_central(self):
        self.assertEqual(ids.tz_of("cortland"), "America/New_York")
        with mock.patch.object(ids, "CENTRAL", {"Cortland"}):
            self.assertEqual(ids.tz_of("cortland"), "America/Chicago")

    def test_scouting_pbp(self):
        import glob as g
        d = tmpdir(self)
        self.assertGreater(len(scouting.load_feeds()), 1)
        shutil.copy(sorted(g.glob(os.path.join(scouting.PBP, "*.json")))[-1], d)      # one feed of this season's
        with mock.patch.object(scouting, "PBP", d):
            self.assertEqual(len(scouting.load_feeds()), 1)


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

    def test_the_d3_womens_only_writers_refuse_another_league(self):
        # R1 review: export_site.build (write_data: season.json, sheets, Hudl, predictions) and boxscore.backfill (the build
        # team's sheets/) ran for whatever league RDL_LEAGUE named; DESIGN 12.2: another league builds with write_league only
        out = run_in(fence_env(), "import json, tempfile, export_site, boxscore\nres = []\n"
                     "for f in (lambda: export_site.build('/nonexistent-rdl-site'), boxscore.backfill):\n"
                     "    try:\n        f(); res.append('ran')\n    except RuntimeError as e:\n        res.append(str(e))\n"
                     "print(json.dumps(res))")
        self.assertIn("build() builds d3-womens-hockey only", out[0])
        self.assertIn("d3-womens-hockey only", out[1])
        for argv in (["export_site.py", "--out", tmpdir(self)], ["boxscore.py", "backfill"]):
            r = subprocess.run([sys.executable] + argv, cwd=HERE, env=fence_env(), capture_output=True, text=True, timeout=180)
            self.assertNotEqual(r.returncode, 0, argv)
            self.assertIn("d3-womens-hockey only", r.stderr, argv)

    def test_a_league_file_can_not_claim_d3_womens_folders(self):
        # R1 review: legacy was league.json's data_root == "data", so "data/" or "./data" in a new league's file sent its
        # build (staging and swap included) into D3 women's data/; legacy is now the id, and such a file is refused
        reg = tmpdir(self)
        for lid, root in (("test-evil", "data/"), ("test-dots", "./data"), ("test-own", "data/leagues/test-own/")):
            shutil.copytree(os.path.join(FENCE_REGISTRY, "test-fence"), os.path.join(reg, lid))
            with open(os.path.join(reg, lid, "league.json")) as f:
                data = json.load(f)
            data.update(id=lid, data_root=root)
            with open(os.path.join(reg, lid, "league.json"), "w") as f:
                json.dump(data, f)
        with mock.patch.dict(os.environ, {"RDL_TEST_REGISTRY": reg, "RDL_TEST_OFFLINE": "1"}):
            for lid in ("test-evil", "test-dots"):
                with self.assertRaises(league.UnknownLeague):
                    league.load(lid)
            own = league.load("test-own")                      # its own folder, spelled with a trailing slash: allowed
            self.assertFalse(paths.legacy(own))
            self.assertEqual(paths.repo_data("/R", "ratings.json", league=own), "/R/data/leagues/test-own/ratings.json")
            evil = league.League(dict(own._data, id="test-evil", data_root="data"), own.folder)   # past load's check
            self.assertFalse(paths.legacy(evil))
            self.assertEqual(paths.repo_data("/R", "ratings.json", league=evil), "/R/data/leagues/test-evil/ratings.json")
            self.assertEqual(paths.league_cache("/R", "pbp", league=evil), "/R/data/leagues/test-evil/cache/pbp")
        self.assertTrue(paths.legacy(D3W))
        self.assertEqual(paths.repo_root(D3W), "data")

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


def fence_env(**extra):
    """The environment a module of the made-up league runs in (test_league_fence.py's)."""
    env = dict(test.test_env(), RDL_LEAGUE="test-fence", RDL_TEST_REGISTRY=FENCE_REGISTRY, **extra)
    env.pop("RDL_TEST_TODAY", None)
    return env


def run_in(env, code):
    r = subprocess.run([sys.executable, "-c", code], cwd=HERE, env=env, capture_output=True, text=True, timeout=180)
    if r.returncode:
        raise AssertionError(r.stderr[-2000:])
    return json.loads(r.stdout.strip().splitlines()[-1])


class NextSeason(unittest.TestCase):
    """D3 women's built for 2027-28 (RDL_SEASON; the Aug 1 rollover, R-8) with no 2027-28 data recorded (DESIGN 12.3): the
    never-carry values (the finals host and venue) are not recorded, the carried-over ones say so, and no 2027 venue is
    in the output."""

    @classmethod
    def setUpClass(cls):
        env = dict(test.test_env(), RDL_SEASON="2027-28")
        env.pop("RDL_LEAGUE", None)
        cls.out = run_in(env, "import json, ncaa, export_site, ratings\n"
                         "R = {'model': {'goals': [1.0, 0.1, {}, {}], 'shots': [3.0, 0.1, {}, {}]}, 'shooting_pct': 0.08,"
                         " 'blend_goal_weight': 0.5, 'teams': {}}\n"
                         "L = export_site.league_data(R, {}, {}, '2027-10-15T09:00')\n"
                         "print(json.dumps({'season': ratings.SEASON, 'host': ncaa.FINALS_HOST, 'site': ncaa.FINALS_SITE,"
                         " 'rules': ncaa.rules(), 'tournament': L['tournament'], 'miac': ncaa.conference_rules('MIAC'),"
                         " 'checks': ncaa.rules_checks()}))")

    def test_never_carry_values_are_not_recorded(self):
        o = self.out
        self.assertEqual(o["season"], "2027-28")
        self.assertIsNone(o["host"])
        self.assertIsNone(o["site"])
        host = next(r for r in o["tournament"]["rules"] if r["rule"] == "host")
        self.assertEqual((host["value"], host["status"], host["source"]), (None, "assumed", None))
        self.assertIn("not recorded", host["note"])
        self.assertIsNone(o["tournament"]["host"])

    def test_no_2027_venue_in_the_output(self):
        text = json.dumps([self.out["rules"], self.out["tournament"]])
        for word in ("Plattsburgh", "Stafford", "Mar. 2027", "2027 D3 women's finals"):
            self.assertNotIn(word, text)

    def test_carried_over_values_say_so(self):
        size = next(r for r in self.out["tournament"]["rules"] if r["rule"] == "field_size")
        self.assertEqual(size["status"], "inferred")
        self.assertTrue(size["note"].startswith("carried over from 2026-27"))
        for r in self.out["miac"]:
            self.assertNotEqual(r["status"], "sourced", r)
            if r["rule"] != "order":
                self.assertIn("carried over from 2026-27", r["note"], r)

    def test_no_at_large_check_without_last_seasons_field(self):
        # 2026-27's real field isn't recorded: the "last season" check has nothing to check against
        self.assertEqual(self.out["checks"], league.load(D3W).rules_checks)

    def test_this_season_is_unchanged(self):
        self.assertEqual(ncaa.FINALS_SITE, "Plattsburgh (Stafford Ice Arena)")
        self.assertTrue(ncaa.rules()["bracket"].endswith(" The semifinals and final (Mar. 2027) are at Plattsburgh's Stafford Ice Arena."))
        self.assertIn("USCHO: 2027 D3 women's finals at Plattsburgh", [n for n, _ in ncaa.rules()["sources"]])
        self.assertTrue(all(len(x) == 2 for x in ncaa.rules()["sources"]))
        self.assertEqual(len(ncaa.rules_checks()), 2)


class Paths(unittest.TestCase):
    """paths.py: where each league's files live (DESIGN 3.3)."""

    def test_d3_womens_keeps_every_path(self):
        self.assertTrue(paths.legacy(D3W))
        self.assertEqual(paths.repo_data("/r", "ratings.json", league=D3W), os.path.join("/r", "data", "ratings.json"))
        self.assertEqual(paths.repo_data("/r", "pbp", league=D3W), os.path.join("/r", "data", "pbp"))
        self.assertEqual(paths.site_data("/s", "teams", "x.json", league=D3W), os.path.join("/s", "data", "teams", "x.json"))
        self.assertEqual(paths.site_data("/s", league=D3W), os.path.join("/s", "data"))
        self.assertEqual(paths.site_rel("season.json", league=D3W), "data/season.json")
        self.assertEqual(paths.cache_key("sched-x-2026-27-0.html", D3W), "sched-x-2026-27-0.html")
        data = lambda *p: os.path.join(HERE, "data", *p)
        self.assertEqual((ratings.CACHE, ratings.OUT, ncaa.SITES, livehost.PATH, livehost.SITES, netcache.DIR, scouting.PBP,
                          predlog.LOG, pbp.OUT, rosters.PATH, ratings.LAST_SEASON),
                         (data("boxscores.json"), data("ratings.json"), data("d3-sites.json"), data("live-folders.json"),
                          data("d3-sites.json"), data("cache"), data("pbp"), data("predlog.json"), data("pbp"),
                          data("rosters.json"), data("ncaa-fixtures", f"{ratings.prev_season(ratings.SEASON)}.json")))
        self.assertEqual(ids.REGISTRY, os.path.join(HERE, "registry", D3W, "teams.json"))
        self.assertEqual(netcache.key("ncaa-sb-2026-12-04.html"), "ncaa-sb-2026-12-04.html")
        self.assertEqual(livehost.cache_key("colby.edu"), "colby.edu")

    def test_another_league_has_its_own_folders(self):
        out = run_in(fence_env(), "import json, paths, ratings, ncaa, livehost, netcache, scouting, predlog, pbp, rosters, ids\n"
                     "print(json.dumps([paths.repo_root(), paths.site_root(), paths.site_rel('teams.json'), ratings.CACHE, ncaa.SITES,"
                     " livehost.PATH, netcache.DIR, scouting.PBP, predlog.LOG, pbp.OUT, rosters.PATH, ids.REGISTRY,"
                     " netcache.key('sched-x.html'), livehost.cache_key('a.example'), paths.site_data('/s', 'teams.json'),"
                     " ncaa.PAST_ADDED, paths.league_cache('/r', 'boxscores-2025-26.json')]))")
        own = lambda *p: os.path.join(HERE, "data", "leagues", "test-fence", *p)
        # play-by-play and past seasons' box scores in the league's untracked cache (DESIGN 12.5 storage DEFAULT); its
        # past-season extra games in its own fixture folder, never D3 women's fixtures/ncaa/ (R1 review)
        self.assertEqual(out, ["data/leagues/test-fence", "data/test-fence", "data/test-fence/teams.json", own("boxscores.json"),
                               own("d3-sites.json"), own("live-folders.json"), os.path.join(HERE, "data", "cache"), own("cache", "pbp"),
                               own("predlog.json"), own("cache", "pbp"), own("rosters.json"),
                               os.path.join(FENCE_REGISTRY, "test-fence", "teams.json"), "test-fence--sched-x.html",
                               "a.example/mhockey", os.path.join("/s", "data", "test-fence", "teams.json"),
                               os.path.join(HERE, "fixtures", "ncaa", "test-fence", "{season}-added.json"),
                               os.path.join("/r", "data", "leagues", "test-fence", "cache", "boxscores-2025-26.json")])
        self.assertEqual(ncaa.PAST_ADDED, os.path.join(HERE, "fixtures", "ncaa", "{season}-added.json"))     # D3 women's: as it was

    def test_another_leagues_raw_data_is_never_committed(self):
        # the untracked cache is what .gitignore keeps out (data/leagues/*/cache/): pbp, past-season crawls
        for rel in ("data/leagues/d3-mens-hockey/cache/pbp/abc.json", "data/leagues/d3-mens-hockey/cache/boxscores-2025-26.json",
                    "data/leagues/d3-mens-hockey/cache/pbp-2025-26/x.json"):
            r = subprocess.run(["git", "-C", HERE, "check-ignore", "-q", rel], capture_output=True, timeout=30)
            if r.returncode == 128:
                self.skipTest("not a git checkout")
            self.assertEqual(r.returncode, 0, f"{rel} is not ignored")

    def test_prune_reads_another_leagues_names(self):
        d = tmpdir(self)
        for name in ("ncaa-sb-2020-01-01.html", "test-fence--ncaa-sb-2020-01-01.html", "test-fence--keep.html"):
            with open(os.path.join(d, name), "w") as f:
                f.write("x")
            t = 1_000_000_000 if "ncaa-sb" in name else None
            if t:
                os.utime(os.path.join(d, name), (t, t))
        with mock.patch.object(netcache, "DIR", d):
            netcache.prune(max_age_days=100000)
        self.assertEqual(os.listdir(d), ["test-fence--keep.html"])

    def test_the_made_up_registry_is_for_tests_only(self):
        env = {"RDL_TEST_REGISTRY": FENCE_REGISTRY}
        with mock.patch.dict(os.environ, env):
            os.environ.pop("RDL_TEST_OFFLINE", None)
            with self.assertRaises(league.UnknownLeague):          # not under the gate's network block: no such league
                league.load("test-fence")
            os.environ["RDL_TEST_OFFLINE"] = "1"
            self.assertEqual(league.load("test-fence").folder, os.path.join(FENCE_REGISTRY, "test-fence"))
            self.assertEqual(league.load(D3W).folder, os.path.join(HERE, "registry", D3W))     # never shadows a real one
            self.assertNotIn("test-fence", league.leagues())                             # never listed as a league
        d = tmpdir(self)
        write(os.path.join(d, "fake-league", "league.json"), {"id": "fake-league"})
        with mock.patch.dict(os.environ, {"RDL_TEST_REGISTRY": d, "RDL_TEST_OFFLINE": "1"}), self.assertRaises(league.UnknownLeague):
            league.load("fake-league")                              # only "test-" ids
        with mock.patch.dict(os.environ, {"RDL_TEST_REGISTRY": FENCE_REGISTRY}):
            self.assertNotIn("RDL_TEST_REGISTRY", test.test_env())

    def test_update_drops_the_test_registry(self):
        env = dict(test.test_env(), RDL_TEST_REGISTRY=FENCE_REGISTRY, RDL_LEAGUE="test-fence")
        r = subprocess.run([sys.executable, "-c", "import update, os, league; print(league.current().id, 'RDL_TEST_REGISTRY' in os.environ)"],
                           cwd=HERE, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.stdout.strip(), f"{D3W} False", r.stderr[-1500:])


class PathCanaries(unittest.TestCase):
    """The module names R1b added steer the code (module-globals rule)."""

    def test_league_pages_write_into_the_league_folder(self):
        d = tmpdir(self)
        with mock.patch.object(teams, "_L", league.load(D3W)):
            teams.write_league_pages(d, [], None)
        self.assertTrue(os.path.isfile(os.path.join(d, "data", "conferences", "sunyac.json")))
        other = tmpdir(self)
        os.makedirs(os.path.join(other, "data", "conferences"))
        with open(os.path.join(other, "data", "conferences", "keep.json"), "w") as f:
            f.write("{}")                                           # D3 women's page: another league's clean-up never sees it
        with mock.patch.dict(os.environ, {"RDL_TEST_REGISTRY": FENCE_REGISTRY, "RDL_TEST_OFFLINE": "1"}):
            with mock.patch.object(teams, "_L", league.load("test-fence")):
                teams.write_league_pages(other, [], None)
        self.assertTrue(os.path.isfile(os.path.join(other, "data", "test-fence", "conferences", "sunyac.json")))
        self.assertTrue(os.path.isfile(os.path.join(other, "data", "conferences", "keep.json")))

    def test_own_race(self):
        page = teams.conference_page("SUNYAC", [])
        self.assertEqual(page["race_source"], "standings")
        with mock.patch.object(teams, "OWN_RACE_CONF", None):
            self.assertIsNone(teams.conference_page("SUNYAC", [])["race_source"])
        tb = lambda c: next(r["text"] for r in ncaa.conference_rules(c) if r["rule"] == "tiebreak")
        self.assertTrue(tb("SUNYAC").endswith("then a coin flip"))
        self.assertFalse(tb("UCHC").endswith("then a coin flip"))
        with mock.patch.object(ncaa, "OWN_RACE_CONF", "UCHC"):
            self.assertTrue(tb("UCHC").endswith("then a coin flip"))
        only_standings = set(dict(standings.RULES["sources"])) - set(dict(ncaa.rules()["sources"]))
        self.assertTrue(only_standings and only_standings <= set(ncaa.recorded_sources()))
        with mock.patch.object(ncaa, "OWN_RACE_CONF", None):           # standings.py's sources merge only in its league
            self.assertFalse(only_standings & set(ncaa.recorded_sources()))

    def test_fallback_ids(self):
        self.assertEqual(teams.slug("Westfield St."), "westfield-st")
        with mock.patch.object(teams, "FALLBACK_IDS", False):
            self.assertIsNone(teams.slug("Westfield St."))
            self.assertEqual(teams.slug("Cortland"), "cortland")
        self.assertIsNone(teams.slug(None))

    def test_resolver(self):
        self.assertIsNone(ratings.RESOLVER)                                  # D3 women's: canon, looked up per call
        # R1 review: binding canon at import meant patching ratings.canon no longer reached any call site
        cache = {"games": {"k": {"date": "2026-11-01", "names": ["SUNY Cortland", "Oswego State"], "home": "x",
                                 "away": "y", "gh": 1, "ga": 0}}}
        with mock.patch.object(ratings, "canon", lambda n: "PATCHED " + n):
            self.assertEqual(ratings.resolve("a"), "PATCHED a")
            self.assertEqual(ncaa.name("SUNY Cortland"), "PATCHED SUNY Cortland")
            self.assertEqual([tuple(sorted((g["home"], g["away"]))) for g in ratings.unique_games(cache)],
                             [("PATCHED Oswego State", "PATCHED SUNY Cortland")])
        self.assertEqual(ncaa.name("SUNY Cortland"), "Cortland")
        with mock.patch.object(ratings, "RESOLVER", lambda n: "X:" + n):
            self.assertEqual(ncaa.name("SUNY Cortland"), "X:SUNY Cortland")
            self.assertEqual(ratings.resolve("a"), "X:a")

    def test_live_folder_keys(self):
        with mock.patch.object(livehost, "LEGACY_KEYS", False):
            self.assertEqual(livehost.cache_key("a.example"), "a.example/whockey")
            self.assertEqual(livehost.folder_for("https://a.example", {"a.example/whockey": {"folder": "af"}}), "af")
            self.assertIsNone(livehost.folder_for("https://a.example", {"a.example": {"folder": "af"}}))

    def test_netcache_key(self):
        with mock.patch.object(netcache, "_L", mock.Mock(id="d3-mens-hockey", get=lambda k, d=None: None)):
            self.assertEqual(netcache.key("p.html"), "d3-mens-hockey--p.html")

    def test_registry_tz(self):
        with mock.patch.object(ncaa, "REGISTRY_TZ", True), mock.patch.object(ids, "tz_of", lambda tid: "America/Denver"):
            self.assertEqual(ncaa.tz_of("Cortland"), "America/Denver")
        with mock.patch.object(ncaa, "REGISTRY_TZ", True):
            self.assertIsNone(ncaa.tz_of("Not A Team"))
        self.assertIsNone(ncaa.start_utc("2027-01-08T19:00:00", None))      # no zone: the time stays unknown


class Names(unittest.TestCase):
    """The resolver (DESIGN 3.4, 12.3)."""

    def test_a_shared_code_the_crawl_placed_stays_placed(self):
        # R1 review: the crawl placed "ASU" (Alpha's and Hotel's code) by the site it read it on, but unique_games, pbp,
        # feedread and scouting re-read the names with no context, so the game fell out of the fit, the NPI and the
        # standings. The crawl keeps the context with the cached game (outside D3 women's) and every re-read uses it
        code = r'''
import json, os, sys, tempfile, time
import ratings, pbp, boxscore, feedread
time.sleep = lambda s: None
page = open(os.path.join("fixtures", "league-fence", "pages", "box.html")).read().replace("Alpha University", "ASU")
d = tempfile.mkdtemp()
url = "https://alpha.example/sports/mens-ice-hockey/stats/2026-27/x/boxscore/1"
ratings.CACHE = os.path.join(d, "box.json")
ratings.team_sites = lambda: {"Alpha": "https://alpha.example"}
ratings.schedule_boxscores = lambda site, want_page=False: ([(url, False)], "")
ratings.get = lambda u, tries=3: page
ratings.paths.repo_data = lambda *a, **k: os.path.join(d, "none.json")
ratings.crawl(verbose=False)
cache = json.load(open(ratings.CACHE))
g = cache["games"][url[8:]]
out = {"names": g["names"], "context": g.get("context"),
       "unique": [(x["home"], x["away"]) for x in ratings.unique_games(cache)],
       "unique_without": [(x["home"], x["away"]) for x in ratings.unique_games({"games": {"k": {k: v for k, v in g.items() if k != "context"}}})]}
pbp.OUT = os.path.join(d, "pbp")
boxscore.get = lambda u: page
try:
    pbp.main()
except SystemExit:
    pass
feeds = [json.load(open(os.path.join(pbp.OUT, f))) for f in os.listdir(pbp.OUT)]
out["meta"] = [f["Meta"] for f in feeds]
out["feed_teams"] = [feedread.teams(f) for f in feeds]
out["feed_side"] = [feedread.side_of(f, "Alpha") for f in feeds]
print(json.dumps(out))
'''
        o = run_in(fence_env(RDL_TEST_OFFLINE="1"), code)
        self.assertEqual((o["names"], o["context"]), (["Bravo", "No. 6 ASU"], ["tf--alpha"]))
        self.assertEqual(o["unique"], [["Bravo", "Alpha"]])
        self.assertEqual(o["unique_without"], [])             # without the context it's no one's: the test means something
        self.assertEqual([(m["home"], m["away"], m["context"]) for m in o["meta"]], [("Bravo", "Alpha", ["tf--alpha"])])
        self.assertEqual(o["feed_teams"], [{"HomeTeam": "Bravo", "VisitingTeam": "Alpha"}])
        self.assertEqual(o["feed_side"], ["VisitingTeam"])

    def test_d3_womens_is_canon_unchanged(self):
        for t in ids.load()["teams"]:
            for n in t["aliases"] + [t["name"], t["canon"], "#3 " + t["name"], "No. 12 " + t["canon"]]:
                self.assertEqual(ratings.resolve(n), ratings.canon(n), n)
        self.assertEqual(ratings.UNMATCHED, {})

    def test_preclean(self):
        for raw, want in (("No. 3 Minnesota", "Minnesota"), ("#12/13 Boston College", "Boston College"), ("(8) Duluth", "Duluth"),
                          ("RV Bemidji State", "Bemidji State"), ("<span>No. 6</span> Wisconsin", "Wisconsin"),
                          ("Ohio State  ", "Ohio State"), ("Qu\u00c3\u00a9bec", "Qu\u00e9bec"), ("Saint Anselm\u00e2\u20ac\u2122s", "Saint Anselm\u2019s"),
                          ("RV / No. 15 Bowdoin", "Bowdoin"), ("(RV) Colby", "Colby"), ("# 9/9 Utica", "Utica"),
                          ("Rivier", "Rivier"), ("Norwich", "Norwich"), ("Nrthrn", "Nrthrn"), ("BC ", "BC"), ("", "")):
            self.assertEqual(ratings.preclean(raw), want, raw)

    def _registry(self):
        d = tmpdir(self)
        return write(os.path.join(d, "teams.json"), {"league": "zz", "sport": "mhockey", "season": "2026-27", "teams": [
            {"id": "m3--cortland", "canon": "Cortland", "name": "SUNY Cortland", "short": "CORT", "codes": ["CRT"], "aliases": ["cortland state"]},
            {"id": "m3--arizona-state", "canon": "Arizona State", "name": "Arizona State", "short": "AZST", "codes": ["ASU"], "aliases": []},
            {"id": "m3--app-state", "canon": "App State", "name": "Appalachian State", "short": "APP", "codes": ["ASU"], "aliases": []}]})

    def test_exact_only_elsewhere(self):
        reg = self._registry()
        with mock.patch.object(ids, "REGISTRY", reg), mock.patch.dict(ratings.UNMATCHED, clear=True):
            r = ratings.registry_name
            self.assertEqual(r("No. 4 SUNY Cortland"), "Cortland")
            self.assertEqual(r("Cortland State"), "Cortland")
            self.assertEqual(r("CRT "), "Cortland")
            self.assertEqual(r("cort"), "Cortland")                             # codes: any case, spaces off
            self.assertIsNone(r("Cortland St"))                                  # canon's rules would say Cortland: not here
            self.assertIsNone(r("Cortland Red Dragons"))                         # never a prefix match
            self.assertIsNone(r("ASU"))                                          # two teams' code: no guess
            self.assertEqual(r("ASU", context=["m3--app-state"]), "App State")   # the game's other name decides
            self.assertIsNone(r("ASU", context=["m3--cortland"]))
            self.assertIsNone(r(None))
            self.assertEqual(ratings.UNMATCHED, {"Cortland St": 1, "Cortland Red Dragons": 1, "ASU": 2})
            self.assertEqual(ids.match("ASU", context={"m3--arizona-state", "m3--cortland"}), "m3--arizona-state")

    def test_an_alias_that_is_another_teams_code_needs_context(self):
        # R1 review (DESIGN 3.4): 'asu' as Arizona State's alias and App State's short resolved to Arizona State with no
        # context and even against a context naming App State; check() said nothing
        d = tmpdir(self)
        reg = {"league": "zz", "sport": "mhockey", "season": "2026-27", "teams": [
            {"id": "m3--arizona-state", "canon": "Arizona State", "name": "Arizona State", "short": "AZST", "aliases": ["asu"]},
            {"id": "m3--app-state", "canon": "App State", "name": "Appalachian State", "short": "ASU", "aliases": []}]}
        path = write(os.path.join(d, "teams.json"), reg)
        self.assertEqual(ids.check(reg, code="m3"), ["alias 'asu' of m3--arizona-state is m3--app-state's code"])
        self.assertIsNone(ids.match("ASU", path=path))
        self.assertIsNone(ids.match("asu", context=["m3--cortland"], path=path))
        self.assertEqual(ids.match("ASU", context=["m3--app-state"], path=path), "m3--app-state")
        self.assertEqual(ids.match("asu", context=["m3--arizona-state"], path=path), "m3--arizona-state")
        self.assertEqual(ids.match("Arizona State", path=path), "m3--arizona-state")     # exact names stay exact
        self.assertEqual(ids.match("Appalachian State", path=path), "m3--app-state")

    def test_the_pipeline_passes_context(self):
        # R1 review: resolve() (every caller's way in) dropped the context, so a shared code was never told apart; the
        # crawl reads each box score from one school's site, which it passes as the context
        reg = self._registry()
        page = ('<h2>ASU (3-1-0) -VS- SUNY Cortland (1-2-0)</h2><table><caption>Team Score By Period</caption>'
                '<tr><th>Team</th><th>1</th><th>2</th><th>3</th><th>T</th></tr><tr><td>ASU</td><td>1</td><td>0</td><td>1</td><td>2</td></tr>'
                '<tr><td>Cortland</td><td>0</td><td>1</td><td>0</td><td>1</td></tr></table>')
        with mock.patch.object(ids, "REGISTRY", reg), mock.patch.object(ratings, "RESOLVER", ratings.registry_name), \
                mock.patch.dict(ratings.UNMATCHED, clear=True):
            self.assertIsNone(ratings.resolve("ASU"))
            self.assertEqual(ratings.resolve("ASU", context=["m3--app-state"]), "App State")
            self.assertEqual(ratings.parse_box(page, context=["m3--arizona-state"])["away"], "Arizona State")
            self.assertIsNone(ratings.parse_box(page)["away"])
            self.assertEqual(ratings._team_id("App State"), "m3--app-state")
        self.assertEqual(ratings.resolve("Cortland", context=["x"]), "Cortland")     # D3 women's canon: no context, as before

    def test_unmatched_games_stay_out_of_the_ratings(self):
        cache = {"games": {"a": {"date": "2026-11-01", "home": "A", "away": "B", "gh": 1, "ga": 0, "names": ["Cortland", "Nowhere"]},
                           "b": {"date": "2026-11-02", "home": "A", "away": "B", "gh": 1, "ga": 0, "names": ["Cortland", "Utica"]}}}
        self.assertEqual(len(ratings.unique_games(cache)), 2)                  # D3 women's: canon places every name
        with mock.patch.object(ratings, "RESOLVER", lambda n: n if n != "Nowhere" else None):
            self.assertEqual([g["away"] for g in ratings.unique_games(cache)], ["Utica"])

    def test_unmatched_report(self):
        self.assertIsNone(ratings.unmatched_report())                          # D3 women's: nothing to report
        out = run_in(fence_env(), "import json, ratings\nratings.resolve('Zulu State'); ratings.resolve('Alpha')\n"
                     "import tempfile, os\nd = tempfile.mkdtemp()\nratings.CACHE = os.path.join(d, 'none.json')\n"
                     "p = ratings.unmatched_report(d)\nprint(json.dumps([os.path.relpath(p, d), json.load(open(p))]))")
        self.assertEqual(out, ["data/leagues/test-fence/unmatched-names.json",
                               {"league": "test-fence", "names": {"Zulu State": {"lookups": 1, "games": 0, "known_outside": False}}}])
        # R1 review: one game re-read by every step was reported as "seen" that many times; lookups say what they are,
        # games count each game once
        code = (
            "import json, os, tempfile, ratings\n"
            "d = tempfile.mkdtemp()\nratings.CACHE = os.path.join(d, 'box.json')\n"
            "g = {'date': '2026-12-12', 'home': None, 'away': None, 'gh': 3, 'ga': 1, 'names': ['Alpha', 'Zulu  State']}\n"
            "cache = {'games': {'alpha.example/1': g, 'alpha.example/2': dict(g, names=['Zulu State', 'Alpha'])}, 'skip': []}\n"
            "json.dump(cache, open(ratings.CACHE, 'w'))\n"
            "for _ in range(3):\n    ratings.unique_games(cache)\n"
            "print(json.dumps(json.load(open(ratings.unmatched_report(d)))['names']))")
        self.assertEqual(run_in(fence_env(), code), {"Zulu State": {"lookups": 6, "games": 1, "known_outside": False}})


class Ids(unittest.TestCase):
    """Team and game ids, the registry's new fields, time zones (DESIGN 3.4, 12.3)."""

    def test_the_draft_reads_where_each_league_keeps_its_raw_data(self):
        # R1 review: ids.observed_names/draft looked for another league's play-by-play and past seasons' box scores in
        # its tracked folder; they're in its untracked cache (paths.league_cache), so the draft saw none of them
        import glob
        self.assertEqual(ids.observed_files(), (glob.glob(os.path.join(HERE, "data", "pbp*")),        # D3 women's: as always
                                                glob.glob(os.path.join(HERE, "data", "boxscores*.json"))))
        code = r"""
import json, os, tempfile, ids
d = tempfile.mkdtemp()
ids.HERE = d
own = os.path.join(d, "data", "leagues", "test-fence")
def put(rel, obj):
    p = os.path.join(own, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(obj, open(p, "w"))
put("boxscores.json", {"games": {"a": {"names": ["Now U", "Alpha"]}}})
put("cache/boxscores-2025-26.json", {"games": {"b": {"names": ["Past U", "Bravo"]}}})
put("cache/pbp/x.json", {"Game": {"HomeTeam": {"Name": "Feed U"}, "VisitingTeam": {"Name": "Charlie"}}})
print(json.dumps(sorted(ids.observed_names())))
"""
        self.assertEqual(run_in(fence_env(RDL_TEST_OFFLINE="1"), code), ["Alpha", "Bravo", "Charlie", "Feed U", "Now U", "Past U"])

    def test_qualified_ids_and_outside_records(self):
        self.assertEqual((ids.qualify("cortland"), ids.slug_of("cortland")), ("cortland", "cortland"))
        with self.assertRaises(ValueError):
            ids.outside_record_id("2027-01-09", "cortland", "RIT")             # D3 women's records are league games only
        with mock.patch.object(ids, "QUALIFIED", True), mock.patch.object(ids, "CODE", "m3"):
            self.assertEqual(ids.qualify("cortland"), "m3--cortland")
            self.assertEqual(ids.slug_of("m3--cortland"), "cortland")
            rid = ids.outside_record_id("2027-01-09", "m3--cortland", "R.I.T. (N.Y.)")
            self.assertEqual(rid, "2027-01-09-m3--x-cortland-r-i-t-n-y")
            self.assertEqual(ids.outside_record_id("2027-01-09", "m3--cortland", "RIT", n=1), "2027-01-09-m3--x-cortland-rit-2")

        def split_game_id(gid, known):         # web/app.js splitGameId, line for line
            m = re.match(r"^(\d{4}-\d{2}-\d{2})-(.+)$", gid)
            parts = m.group(2).split("-")
            for i in range(1, len(parts)):
                home, rest = "-".join(parts[:i]), "-".join(parts[i:])
                away = rest if rest in known else re.sub(r"-\d+$", "", rest)
                if home in known and away in known:
                    return home, away
            return None
        known = {"m3--cortland", "m3--rit", "m3--x", "m3--cortland-rit"}
        known.discard("m3--x")                  # ids.check refuses these two: the marker's shape
        known.discard("m3--cortland-rit")
        with mock.patch.object(ids, "QUALIFIED", True), mock.patch.object(ids, "CODE", "m3"):
            for opp in ("RIT", "Cortland", "m3 cortland", "x"):
                for n in (0, 1):
                    self.assertIsNone(split_game_id(ids.outside_record_id("2027-01-09", "m3--cortland", opp, n), known), opp)
        self.assertEqual(split_game_id("2027-01-09-m3--cortland-m3--rit-2", known), ("m3--cortland", "m3--rit"))

    def test_registry_checks(self):
        self.assertEqual(ids.check(frozen=ids.frozen_path()), [])             # D3 women's: bare ids, every frozen one there
        self.assertEqual(ids.frozen_path(), os.path.join(HERE, "fixtures", "registry", "d3-womens-hockey-ids.json"))
        with open(os.path.join(FENCE_REGISTRY, "test-fence", "teams.json")) as f:
            fence = json.load(f)
        self.assertEqual(ids.check(fence, code="tf"), [])
        self.assertEqual(ids.check(fence, code="tf", frozen=os.path.join(FENCE, "test-fence-ids.json")), [])
        bad = {"teams": [{"id": "cortland", "aliases": ["a"]}, {"id": "tf--x", "aliases": ["a"]}, {"id": "tf--x-y", "aliases": []},
                         {"id": "tf--a--b", "aliases": [], "tz": "Mars/Base", "coverage": "some", "layout": "grid",
                          "status": "gone", "formerly": "old", "membership": {"2026": "A"}, "codes": "ASU"},
                         {"id": "tf--ok", "aliases": []}, {"id": "tf--ok", "aliases": []}]}
        got = ids.check(bad, code="tf")
        for want in ("cortland: not a tf--<slug> id", "tf--x: slug x", "tf--x-y: slug x", "alias 'a' names both",
                     "tf--a--b: not a tf--<slug> id", "isn't an IANA time zone", "coverage 'some'", "layout 'grid'",
                     "status 'gone'", "formerly must be", "membership must be", "codes must be", "tf--ok: id used twice"):
            self.assertTrue(any(want in g for g in got), (want, got))
        self.assertIn("frozen id gone-team is gone from the registry",
                      ids.check(fence, code="tf", frozen=write(os.path.join(tmpdir(self), "f.json"), {"ids": {"gone-team": "G"}})))

    def test_every_league_has_its_frozen_ids(self):
        for lid in league.leagues():
            self.assertTrue(os.path.isfile(ids.frozen_path(lid)), lid)

    def test_d3_womens_time_zones_are_its_central_list(self):
        for t in ids.load()["teams"]:
            self.assertNotIn("tz", t)                                           # the file is unchanged: no new fields
            self.assertEqual(ids.tz_of(t["id"]), ncaa.tz_of(t["canon"]), t["id"])
        self.assertEqual(ids.tz_of("hamline"), "America/Chicago")
        self.assertEqual(ids.tz_of("cortland"), "America/New_York")

    def test_mountain_arizona_and_alaska_home_games(self):
        out = run_in(fence_env(), "import json, ncaa\nz = {t: ncaa.tz_of(t) for t in ('Alpha', 'Bravo', 'Charlie', 'Delta')}\n"
                     "print(json.dumps([z] + [ncaa.start_utc(d, z[t]) for d in ('2026-10-17T19:00:00', '2027-01-16T19:00:00')"
                     " for t in ('Alpha', 'Bravo', 'Charlie')]))")
        self.assertEqual(out[0], {"Alpha": "America/Denver", "Bravo": "America/Phoenix", "Charlie": "America/Anchorage",
                                  "Delta": "America/New_York"})
        # October: Denver on daylight time (UTC-6), Arizona never (UTC-7), Alaska daylight (UTC-8); January: -7, -7, -9
        self.assertEqual(out[1:], ["2026-10-18T01:00:00Z", "2026-10-18T02:00:00Z", "2026-10-18T03:00:00Z",
                                   "2027-01-17T02:00:00Z", "2027-01-17T02:00:00Z", "2027-01-17T04:00:00Z"])


class StandingsSplit(unittest.TestCase):
    """standings.py stays D3 women's SUNYAC race; what ncaa.py shares with it lives elsewhere (DESIGN 12.2)."""

    def test_poisson_is_shared(self):
        self.assertIs(standings.poisson, sampling.poisson)
        with open(os.path.join(HERE, "ncaa.py")) as f:
            self.assertNotIn("standings.poisson", f.read())
        a, b = random.Random(3), random.Random(3)
        draws = [sampling.poisson(2.7, a) for _ in range(200)]

        def knuth(lam, rnd):                    # the function as it was in standings.py
            import math
            lim, k, p = math.exp(-lam), 0, 1.0
            while True:
                p *= rnd.random()
                if p <= lim:
                    return k
                k += 1
        self.assertEqual(draws, [knuth(2.7, b) for _ in range(200)])
        self.assertEqual(a.random(), b.random())                               # the same number of calls

    def test_no_top_level_ncaa_import(self):
        import ast
        with open(os.path.join(HERE, "standings.py")) as f:
            tree = ast.parse(f.read())
        top = {a.name for n in tree.body if isinstance(n, ast.Import) for a in n.names} | \
              {n.module for n in tree.body if isinstance(n, ast.ImportFrom)}
        self.assertNotIn("ncaa", top)

    def test_outside_d3_womens(self):
        out = run_in(fence_env(), "import json, standings, ncaa, teams\n"
                     "print(json.dumps([standings.MEMBERS, standings.OWN_RACE_CONF, ncaa.OWN_RACE_CONF,"
                     " sorted(set(dict(standings.RULES['sources'])) & set(ncaa.recorded_sources())),"
                     " teams.conference_page('TFA', [])['race_source'], list(ncaa.CONFERENCES)]))")
        self.assertEqual(out, [[], None, None, [], None, ["TFA", "TFB"]])


class DataLiterals(unittest.TestCase):
    """lint.py's ratchet on "data" path literals (DESIGN 12.1)."""

    def test_what_counts(self):
        import ast
        src = ('"""data/teams.json in a docstring is not counted"""\nimport os\n'
               'a = os.path.join(HERE, "data", "x.json")\nb = f"data/teams/{a}.json"\nc = {}.get("data")\n'
               'd = "data/season.json"\ne = ("data",)\n')
        self.assertEqual([v for _, v in lint.data_literals(ast.parse(src))], ["data", "data/teams/", "data/season.json"])

    def test_a_new_one_fails(self):
        d = tmpdir(self)
        p = os.path.join(d, "mod.py")
        with open(p, "w") as f:
            f.write('import os\nP = os.path.join("r", "data", "x.json")\n')
        self.assertTrue(lint.data_literal_problems([p], baseline={}))
        self.assertEqual(lint.data_literal_problems([p], baseline={os.path.relpath(p, HERE).replace(os.sep, "/"): 1}), [])
        self.assertEqual(lint.data_literal_problems([os.path.join(HERE, "paths.py")], baseline={}), [])   # the helper itself

    def test_hand_built_paths_of_every_shape_count(self):
        # R1 review: f-strings, + and pathlib's / built league paths past the count; and a "fixtures" path (ncaa.PAST_ADDED
        # was one) had no ratchet at all
        import ast
        src = ('import os\nfrom pathlib import Path\nX1 = f"{HERE}/data/ratings.json"\nX2 = HERE + "/data/predlog.json"\n'
               'X3 = os.path.join(HERE, "data" + os.sep + "boxscores.json")\nX4 = os.path.join(HERE, os.path.join("data", "x"))\n'
               'X5 = Path(HERE) / "data" / "x.json"\nX6 = HERE + "/data"\nok = "metadata"\nok2 = {}.get("data")\n')
        self.assertEqual(len(lint.data_literals(ast.parse(src))), 6)
        fx = 'import os\nF = os.path.join(HERE, "fixtures", "ncaa", "x.json")\nG = f"{HERE}/fixtures/ncaa/x.json"\n'
        self.assertEqual(len(lint.path_literals(ast.parse(fx), "fixtures")), 2)
        d = tmpdir(self)
        p = os.path.join(d, "mod.py")
        with open(p, "w") as f:
            f.write(fx)
        self.assertTrue(lint.data_literal_problems([p], baseline={}, root="fixtures"))
        self.assertEqual(lint.data_literal_problems([os.path.join(HERE, "ncaa.py")], root="fixtures"), [])   # PAST_ADDED: paths.fixture

    def test_names_path_and_conditionals_count(self):
        # R1 review: paths.DATA, a module name bound to "data", pathlib's Path(...) constructor and a conditional argument
        # each built a hard-coded D3 women's path past the count
        import ast
        forms = ['import os, paths\nB = os.path.join(HERE, paths.DATA, "ratings.json")\n',
                 'import os\nD = "data"\nB = os.path.join(HERE, D, "ratings.json")\n',
                 'from pathlib import Path, PurePath\nB = Path(HERE, "data", "ratings.json")\nC = PurePath(HERE, "data")\n',
                 'import os\nB = os.path.join(HERE, "data" if 1 else "x", "ratings.json")\n']
        self.assertEqual([len(lint.data_literals(ast.parse(f))) for f in forms], [1, 1, 2, 1])
        ok = 'import os, paths\nD = "data"\nx = {}.get(D)\ny = paths.DATA\nz = os.path.join(HERE, "x" if D else "y")\n'
        self.assertEqual(lint.data_literals(ast.parse(ok)), [])      # not in a path's place: not counted
        d = tmpdir(self)
        for i, f in enumerate(forms):
            p = os.path.join(d, f"mod{i}.py")
            with open(p, "w") as fh:
                fh.write(f)
            self.assertTrue(lint.data_literal_problems([p], baseline={}), f)

    def test_joinpath_listed_parts_and_format_count(self):
        # R1 review: pathlib's joinpath, a join of a list or tuple, and str.format / os.fspath went uncounted
        import ast
        src = ('import os\nfrom pathlib import Path\nX = Path(HERE).joinpath("data", "r.json")\n'
               'Y = os.sep.join([HERE, "data", "r.json"])\nZ = "{}/{}".format(HERE, "data")\nW = "/".join((HERE, "data"))\n'
               'V = os.fspath("data")\nok = {}.get("data")\nok2 = ["data"]\n')
        self.assertEqual([line for line, _ in lint.data_literals(ast.parse(src))], [3, 4, 5, 6, 7])


if __name__ == "__main__":
    unittest.main()
