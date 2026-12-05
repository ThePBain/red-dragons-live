#!/usr/bin/env python3
"""Neutral game records, rosters and league data in the team files.   python3 test_games.py

teams.game_records (docs/data-contracts.md section 2), the shared pregame rates (ratings.pre_rates),
rosters from the converted box scores (teams.roster, feeds_by_team), export_site.league_data, and
pbp.py's re-read of recent games. Uses data/ratings.json and fixtures only: no network."""
import json
import math
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "alerts"))
import ratings   # noqa: E402
import teams     # noqa: E402

FIX = os.path.join(HERE, "fixtures")


def load(*p):
    with open(os.path.join(*p)) as f:
        return json.load(f)


R = load(ratings.OUT)


def old_scoreboard_rates(R, us, them, hf):
    """scoreboard.pre_rates as it was before the shared copy (Dec 3, 2026), word for word."""
    m = R["model"]
    gm, sm = tuple(m["goals"]), tuple(m["shots"])
    w, pct = R["blend_goal_weight"], R["shooting_pct"]
    return {"us": round(ratings.blended(gm, sm, pct, w, us, them, hf), 3),
            "them": round(ratings.blended(gm, sm, pct, w, them, us, 1 - hf), 3),
            "usShots": round(ratings.expect(sm, us, them, hf), 2), "themShots": round(ratings.expect(sm, them, us, 1 - hf), 2)}


def old_export_rates(R, team, home, focus_team):
    """export_site.pre_rates as it was before the shared copy, word for word."""
    m = R["model"]
    gm, sm = tuple(m["goals"]), tuple(m["shots"])
    w, pct = R["blend_goal_weight"], R["shooting_pct"]
    hf = 1.0 if home == "home" else 0.0 if home == "away" else 0.5
    us = ratings.blended(gm, sm, pct, w, focus_team, team, hf)
    them = ratings.blended(gm, sm, pct, w, team, focus_team, 1 - hf)
    return {"us": round(us, 3), "them": round(them, 3),
            "usShots": round(ratings.expect(sm, focus_team, team, hf), 2),
            "themShots": round(ratings.expect(sm, team, focus_team, 1 - hf), 2)}


class SharedRates(unittest.TestCase):
    def test_identical_numbers(self):
        import export_site
        import focus
        import scoreboard
        rated = sorted(R["teams"])
        for us in rated[::7]:
            for them in rated[3::11] + ["Sunyac First Round"]:           # an unknown opponent too
                for hf in (1.0, 0.0, 0.5):
                    self.assertEqual(ratings.pre_rates(R, us, them, hf), old_scoreboard_rates(R, us, them, hf))
                    self.assertEqual(scoreboard.pre_rates(R, us, them, hf), old_scoreboard_rates(R, us, them, hf))
        for them in rated + ["Sunyac First Round"]:
            for venue in ("home", "away", "neutral"):
                self.assertEqual(export_site.pre_rates(R, them, venue), old_export_rates(R, them, venue, focus.TEAM))


def g(d, h, a, gh=None, ga=None, **kw):
    out = {"date": d, "home": h, "away": a, "neutral": False, "post": False, "conf": True}
    if gh is not None:
        out.update(gh=gh, ga=ga, ot=False, so=False)
    out.update(kw)
    return out


class GameRecords(unittest.TestCase):
    def test_doubleheader_ids(self):
        rem = [g("2027-01-09", "Utica", "Elmira", start_utc="2027-01-09T21:00:00Z"),
               g("2027-01-09", "Utica", "Elmira", start_utc="2027-01-09T17:00:00Z"),
               g("2027-01-10", "Elmira", "Utica")]
        recs = teams.game_records([], rem, R)
        self.assertEqual([r["id"] for r in recs], ["2027-01-09-utica-elmira", "2027-01-09-utica-elmira-2", "2027-01-10-elmira-utica"])
        self.assertEqual(recs[0]["start_utc"], "2027-01-09T17:00:00Z")          # the earlier game is game 1
        # a played game and one still to come on the same day: the played one is game 1
        recs = teams.game_records([g("2027-01-09", "Utica", "Elmira", 2, 1)], [g("2027-01-09", "Utica", "Elmira")], R)
        self.assertEqual([(r["id"], r["final"]) for r in recs],
                         [("2027-01-09-utica-elmira", {"home": 2, "away": 1}), ("2027-01-09-utica-elmira-2", None)])

    def test_doubleheader_ids_survive_a_lost_start_time(self):
        # the 1 p.m. game is "-1" (no suffix) whatever happens to either start time later
        first, second = "2027-01-09T18:00:00Z", "2027-01-09T21:00:00Z"
        both = teams.game_records([], [g("2027-01-09", "Utica", "Elmira", start_utc=second, home_row=8),
                                       g("2027-01-09", "Utica", "Elmira", start_utc=first, home_row=7)], R)
        want = {first: "2027-01-09-utica-elmira", second: "2027-01-09-utica-elmira-2"}
        self.assertEqual({r["start_utc"]: r["id"] for r in both}, want)
        # game 1 loses its start time (it used to sort last and take "-2"): the home page's order decides
        lost = teams.game_records([], [g("2027-01-09", "Utica", "Elmira", start_utc=second, home_row=8),
                                       g("2027-01-09", "Utica", "Elmira", home_row=7)], R)
        self.assertEqual({r["start_utc"]: r["id"] for r in lost}, {None: want[first], second: want[second]})
        # either order in the input, and game 2 losing its time instead
        for rem in ([g("2027-01-09", "Utica", "Elmira", home_row=7), g("2027-01-09", "Utica", "Elmira", start_utc=second, home_row=8)],
                    [g("2027-01-09", "Utica", "Elmira", home_row=8), g("2027-01-09", "Utica", "Elmira", start_utc=first, home_row=7)]):
            recs = teams.game_records([], rem, R)
            self.assertEqual(sorted(r["id"] for r in recs), sorted(want.values()))
            self.assertEqual(next(r["id"] for r in recs if r["start_utc"]),
                             want[next(r["start_utc"] for r in recs if r["start_utc"])])

    def test_home_row_comes_from_the_home_schools_page(self):
        # ncaa.season_games records where the home school's page lists each game (home_row)
        import ncaa
        sites = {"Utica": "https://utica.example", "Elmira": "https://elmira.example"}
        pages = {"Utica": [{"date": "2027-01-09", "team": "Utica", "opp": "Elmira", "venue": "home", "start_utc": None,
                            "live": None, "exhibition": False, "conf": True, "post": False, "mini": False},
                           {"date": "2027-01-09", "team": "Utica", "opp": "Elmira", "venue": "home",
                            "start_utc": "2027-01-09T21:00:00Z", "live": None, "exhibition": False, "conf": True,
                            "post": False, "mini": False}],
                 "Elmira": [{"date": "2027-01-09", "team": "Elmira", "opp": "Utica", "venue": "away", "start_utc": None,
                             "live": None, "exhibition": False, "conf": True, "post": False, "mini": False},
                            {"date": "2027-01-09", "team": "Elmira", "opp": "Utica", "venue": "away",
                             "start_utc": "2027-01-09T21:00:00Z", "live": None, "exhibition": False, "conf": True,
                             "post": False, "mini": False}]}
        saved = ncaa.team_games
        ncaa.team_games = lambda team, site, season: [dict(x) for x in pages.get(team, [])]
        self.addCleanup(setattr, ncaa, "team_games", saved)
        saved_manual = ncaa.MANUAL_PATH
        ncaa.MANUAL_PATH = os.path.join(FIX, "no-such-manual.json")
        self.addCleanup(setattr, ncaa, "MANUAL_PATH", saved_manual)
        _, remaining = ncaa.season_games("2099-00", sites=sites)
        self.assertEqual(sorted((r["home_row"], r["start_utc"]) for r in remaining),
                         [(0, None), (1, "2027-01-09T21:00:00Z")])
        recs = teams.game_records([], remaining, R)
        self.assertEqual({r["start_utc"]: r["id"] for r in recs},
                         {None: "2027-01-09-utica-elmira", "2027-01-09T21:00:00Z": "2027-01-09-utica-elmira-2"})

    def test_shape_and_values(self):
        recs = teams.game_records([g("2026-12-01", "Williams", "Cortland", 2, 1)],
                                  [g("2027-01-09", "Manhattanville", "Cortland", start_utc="2027-01-09T19:00:00Z"),
                                   g("2027-03-26", "Plattsburgh", "Norwich", neutral=True, post=True, conf=False)], R)
        keys = ["id", "date", "start_utc", "home", "away", "neutral", "playoff", "folder", "pre", "pre_source", "final"]
        for r in recs:
            self.assertEqual(sorted(r), sorted(keys))
        played, dh, neutral = recs
        self.assertIsNone(played["pre"])              # no rates were recorded before it
        self.assertIsNone(played["pre_source"])
        self.assertEqual((dh["pre_source"], neutral["pre_source"]), ("published", "published"))   # unplayed: today's rates
        self.assertEqual(played["final"], {"home": 2, "away": 1})
        p = ratings.pre_rates(R, "Manhattanville", "Cortland", 1.0)
        self.assertEqual(dh["pre"], {"home": p["us"], "away": p["them"], "homeShots": p["usShots"], "awayShots": p["themShots"]})
        p = ratings.pre_rates(R, "Plattsburgh", "Norwich", 0.5)
        self.assertEqual(neutral["pre"]["home"], p["us"])
        self.assertTrue(neutral["neutral"] and neutral["playoff"])

    def test_what_the_focus_schedule_adds(self):
        import export_site
        sched = [{"date": "2026-12-01", "team": "Williams", "venue": "away", "folder": None, "tba": False,
                  "start": "2026-12-01T18:30:00-05:00", "final": {"us": 1, "them": 2},
                  "preThen": {"us": 1.5, "them": 2.5, "usShots": 20.0, "themShots": 30.0}},
                 {"date": "2027-01-15", "team": "Albertus Magnus", "venue": "home", "folder": "cortland", "tba": False,
                  "start": "2027-01-15T15:00:00-05:00"}]
        known = export_site.known_games(sched)
        recs = teams.game_records([g("2026-12-01", "Williams", "Cortland", 2, 1)],
                                  [g("2027-01-15", "Cortland", "Albertus Magnus")], R, known)
        self.assertEqual(recs[0]["pre"], {"home": 2.5, "away": 1.5, "homeShots": 30.0, "awayShots": 20.0})   # the home side's view
        self.assertEqual(recs[0]["pre_source"], "rebuilt")       # preThenSource doesn't say it was published
        self.assertEqual(recs[0]["start_utc"], "2026-12-01T23:30:00Z")
        self.assertEqual((recs[1]["folder"], recs[1]["start_utc"]), ("cortland", "2027-01-15T20:00:00Z"))

    def test_pre_source(self):
        import export_site
        then = {"us": 1.5, "them": 2.5, "usShots": 20.0, "themShots": 30.0}
        base = {"venue": "away", "folder": None, "tba": False, "final": {"us": 1, "them": 2}, "preThen": then}
        sched = [dict(base, date="2026-12-01", team="Williams", start="2026-12-01T18:30:00-05:00",
                      preThenSource="published before the game"),
                 dict(base, date="2026-12-05", team="Utica", start="2026-12-05T18:00:00-05:00",
                      preThenSource="rebuilt from the 40 games before it"),
                 dict(base, date="2026-12-06", team="Elmira", start="2026-12-06T15:00:00-05:00", preThen=None)]
        known = export_site.known_games(sched)
        recs = teams.game_records([g("2026-12-01", "Williams", "Cortland", 2, 1), g("2026-12-05", "Utica", "Cortland", 2, 1),
                                   g("2026-12-06", "Elmira", "Cortland", 2, 1), g("2026-12-06", "Utica", "Elmira", 3, 3)],
                                  [g("2027-01-15", "Cortland", "Albertus Magnus")], R, known)
        self.assertEqual([(r["id"], r["pre_source"], r["pre"] is not None) for r in recs],
                         [("2026-12-01-williams-cortland", "published", True), ("2026-12-05-utica-cortland", "rebuilt", True),
                          ("2026-12-06-elmira-cortland", None, False), ("2026-12-06-utica-elmira", None, False),
                          ("2027-01-15-cortland-albertus-magnus", "published", True)])

    def test_any_teams_final_keeps_the_rates_published_before_it(self):
        """Every finished game, not just the build team's, keeps the rates a build published before it
        (data/predlog.json "r"), so its page has a puck-drop chance and a chart. Before Dec 4, 2026 a final
        the build team didn't play had no "pre" at all."""
        import predlog
        utica_elmira = predlog.rates(R, {"home": "Utica", "away": "Elmira"})
        logged = predlog.logged_rates({
            "2026-12-06|Utica|Elmira": {"at": "2026-12-05T06:00", "p": [0.5, 0.2, 0.3], "r": utica_elmira, "result": 1},
            # a neutral-site game logged with the other team at home
            "2026-12-07|Norwich|Plattsburgh": {"at": "2026-12-05T06:00", "p": [0.4, 0.2, 0.4],
                                               "r": {"home": 2.0, "away": 3.0, "homeShots": 25.0, "awayShots": 31.0}},
            "2026-12-08|Hamilton|Amherst": {"at": "2026-12-05T06:00", "p": [0.4, 0.2, 0.4]}})   # logged before "r"
        recs = teams.game_records([g("2026-12-06", "Utica", "Elmira", 3, 3), g("2026-12-07", "Plattsburgh", "Norwich", 2, 1, neutral=True),
                                   g("2026-12-08", "Hamilton", "Amherst", 1, 0)], [], R, logged=logged)
        by = {r["id"]: r for r in recs}
        self.assertEqual((by["2026-12-06-utica-elmira"]["pre"], by["2026-12-06-utica-elmira"]["pre_source"]), (utica_elmira, "published"))
        self.assertEqual(by["2026-12-07-plattsburgh-norwich"]["pre"], {"home": 3.0, "away": 2.0, "homeShots": 31.0, "awayShots": 25.0})
        self.assertEqual((by["2026-12-08-hamilton-amherst"]["pre"], by["2026-12-08-hamilton-amherst"]["pre_source"]), (None, None))
        # the rates are what the record published while the game was ahead
        ahead = teams.game_records([], [g("2026-12-06", "Utica", "Elmira")], R)[0]
        self.assertEqual(ahead["pre"], utica_elmira)
        # the build team's own schedule still wins
        import export_site
        then = {"us": 1.5, "them": 2.5, "usShots": 20.0, "themShots": 30.0}
        saved = export_site.focus.TEAM
        try:
            export_site.focus.TEAM = "Elmira"
            known = export_site.known_games([{"date": "2026-12-06", "team": "Utica", "venue": "away", "folder": None, "tba": False,
                                              "start": "2026-12-06T18:00:00-05:00", "final": {"us": 1, "them": 2}, "preThen": then,
                                              "preThenSource": "published before the game"}])
        finally:
            export_site.focus.TEAM = saved
        r = teams.game_records([g("2026-12-06", "Utica", "Elmira", 3, 3)], [], R, known, logged=logged)[0]
        self.assertEqual(r["pre"], {"home": 2.5, "away": 1.5, "homeShots": 30.0, "awayShots": 20.0})

    def test_the_log_keeps_the_rates_it_published(self):
        import predlog
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        saved = predlog.LOG
        predlog.LOG = os.path.join(tmp, "predlog.json")
        try:
            with open(predlog.LOG, "w") as f:      # an entry logged before "r" existed, for a game still ahead
                json.dump({"2099-01-02|Utica|Elmira": {"at": "2099-01-01T06:00", "p": [0.5, 0.2, 0.3]}}, f)
            today = "2099-01-01"
            predlog.update([], [g("2099-01-02", "Utica", "Elmira"), g("2099-01-03", "Hamilton", "Amherst")], R, today=today)
            with open(predlog.LOG) as f:
                log = json.load(f)
        finally:
            predlog.LOG = saved
        self.assertEqual(log["2099-01-02|Utica|Elmira"]["p"], [0.5, 0.2, 0.3])           # the first odds stay
        self.assertEqual(log["2099-01-02|Utica|Elmira"]["r"], predlog.rates(R, {"home": "Utica", "away": "Elmira"}))
        self.assertEqual(log["2099-01-03|Hamilton|Amherst"]["r"], predlog.rates(R, {"home": "Hamilton", "away": "Amherst"}))
        self.assertEqual(set(predlog.logged_rates(log)), {("2099-01-02", "Utica", "Elmira"), ("2099-01-03", "Hamilton", "Amherst")})

    def test_live_feed_folders(self):
        """A game's folder: the focus schedule's if it has one, else the home team's from
        data/live-folders.json; none for a neutral-site game nobody knows the folder of."""
        folders = {"williams": "eph", "cortland": "cor-x", "plattsburgh": "pl"}
        known = {("2027-01-15", frozenset(("Cortland", "Albertus Magnus"))): {"team": "Cortland", "folder": "from-sched"}}
        recs = teams.game_records([g("2026-12-01", "Williams", "Cortland", 2, 1)],
                                  [g("2027-01-15", "Cortland", "Albertus Magnus"),
                                   g("2027-02-01", "Albertus Magnus", "Cortland"),
                                   g("2027-03-01", "Plattsburgh", "Norwich", neutral=True)], R, known, folders)
        self.assertEqual([r["folder"] for r in recs], ["eph", "from-sched", None, None])
        # the default reads the committed file (no network): every folder there is one livehost holds
        import livehost
        cache = livehost.load()
        made = teams.live_folders(cache)
        self.assertEqual(made.get("williams"), livehost.folder_for("https://ephsports.williams.edu", cache))
        self.assertTrue(all(isinstance(v, str) and v for v in made.values()))

    def test_a_season_of_records(self):
        games = load(FIX, "schedules", "sunyac-games-2026-27.json")
        played = [x for x in games if "gh" in x]
        remaining = [x for x in games if "gh" not in x]
        recs = teams.game_records(played, remaining, R)
        self.assertEqual(len(recs), len(games))
        self.assertEqual(len({r["id"] for r in recs}), len(recs))
        for r in recs:
            if r["final"] is None and teams.ids.canon_of(r["home"]) in R["teams"] and teams.ids.canon_of(r["away"]) in R["teams"]:
                self.assertIsNotNone(r["pre"], r["id"])
                self.assertTrue(all(isinstance(v, float) and math.isfinite(v) and v > 0 for v in r["pre"].values()))
        self.assertEqual([r["date"] for r in recs], sorted(r["date"] for r in recs))


class TeamFiles(unittest.TestCase):
    """teams.build into a scratch folder: the same game is the same record in both teams' files, and the
    fixture game's players land on the right team's roster, read from either side."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.feed = load(FIX, "pbp", "utica-cortland-sample.json")
        played = [g("2027-01-09", "Utica", "Cortland", 1, 2, conf=False), g("2026-11-20", "Plattsburgh", "Potsdam", 3, 1)]
        remaining = [g("2027-02-19", "Cortland", "Plattsburgh"), g("2027-02-19", "Elmira", "Utica"),
                     g("2027-02-20", "Elmira", "Utica"), g("2027-02-20", "Elmira", "Utica")]
        teams.build(cls.tmp, played=played, remaining=remaining, R=R, feeds=[cls.feed], today="2027-01-10")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def team(self, tid):
        return load(self.tmp, "data", "teams", f"{tid}.json")

    def test_home_away_symmetry(self):
        files = {t: self.team(t) for t in ("utica", "cortland", "elmira", "plattsburgh", "potsdam")}
        seen = {}
        for t, page in files.items():
            for r in page["games"]:
                self.assertIn(t, (r["home"], r["away"]))
                if r["id"] in seen:
                    self.assertEqual(r, seen[r["id"]])
                seen[r["id"]] = r
        for r in seen.values():
            self.assertIn(r, files[r["home"]]["games"])
            self.assertIn(r, files[r["away"]]["games"])
        self.assertIn("2027-02-20-elmira-utica-2", seen)
        self.assertEqual(len(files["utica"]["games"]), 4)
        # the old fields stay for old clients
        for k in ("results", "upcoming", "stats", "slug"):
            self.assertIn(k, files["utica"])

    def test_roster_from_both_sides(self):
        ut, co = self.team("utica"), self.team("cortland")
        self.assertEqual([(p["num"], p["pos"]) for p in ut["roster"]], [("4", "skater"), ("5", "skater"), ("8", "skater"),
                                                                         ("11", "skater"), ("1", "goalie")])
        self.assertEqual({p["num"] for p in co["roster"]}, {"7", "9", "12", "21", "30"})
        self.assertTrue(all(p["gp"] == 1 and p["name"] for p in ut["roster"] + co["roster"]))
        self.assertEqual((ut["stats"]["gf"], ut["stats"]["ga"]), (co["stats"]["ga"], co["stats"]["gf"]))
        self.assertEqual(self.team("elmira")["roster"], [])          # no box scores: an empty roster, not a missing one

    def test_a_backup_goalie_listed_as_a_skater_is_one_row(self):
        # fixtures/pbp/utica-cortland-backup-goalie.json: Cortland's #35 in both the skaters' and the goalies'
        # lists, and a name written ". D. SKATERD"
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        feed = load(FIX, "pbp", "utica-cortland-backup-goalie.json")
        teams.build(tmp, played=[g("2027-01-09", "Utica", "Cortland", 1, 2, conf=False)], remaining=[], R=R,
                    feeds=[feed], today="2027-01-10")
        co = load(tmp, "data", "teams", "cortland.json")["roster"]
        self.assertEqual([(p["num"], p["name"], p["pos"]) for p in co if p["num"] == "35"], [("35", "G. GOALIEG", "goalie")])
        self.assertEqual(len({(p["num"], p["name"]) for p in co}), len(co))
        self.assertIn(("9", "D. SKATERD"), {(p["num"], p["name"]) for p in co})
        self.assertFalse(any(p["name"].startswith((".", " ")) for p in co))
        self.assertEqual(len(co), 6)                    # 4 skaters, 2 goalies

    def test_roster_rows(self):
        stats = {"skaters": [{"num": "35", "name": ". Jo GOALIE", "gp": 3}, {"num": "4", "name": "A. SKATER", "gp": 5},
                             {"num": "", "name": ".B. NONUM", "gp": 2}, {"num": "", "name": "B. NONUM", "gp": 1}],
                 "goalies": [{"num": "35", "name": "J. GOALIE", "gp": 1}, {"num": "1", "name": "C. KEEPER", "gp": 7}]}
        self.assertEqual(teams.roster(stats), [{"num": "4", "name": "A. SKATER", "pos": "skater", "gp": 5},
                                               {"num": "", "name": "B. NONUM", "pos": "skater", "gp": 2},
                                               {"num": "35", "name": "J. GOALIE", "pos": "goalie", "gp": 3},
                                               {"num": "1", "name": "C. KEEPER", "pos": "goalie", "gp": 7}])
        for page in ("utica", "cortland"):
            rows = self.team(page)["roster"]
            self.assertEqual(len({(p["num"], p["name"]) for p in rows}), len(rows))

    def test_feeds_by_team_reads_each_feed_once_per_team(self):
        other = json.loads(json.dumps(self.feed))
        other["Game"]["HomeTeam"]["Name"] = "Elmira College"
        by = teams.feeds_by_team([self.feed, other])
        self.assertEqual({t: len(v) for t, v in by.items()}, {"Utica": 1, "Cortland": 2, "Elmira": 1})


class FocusSide(unittest.TestCase):
    def test_side_and_on_ice_code_from_the_feed(self):
        import export_site
        feed = load(FIX, "pbp", "utica-cortland-sample.json")
        self.assertEqual(export_site.us_side(feed), "VisitingTeam")
        toi = export_site.estimate_toi({"2027-01-09": os.path.join(FIX, "pbp", "utica-cortland-sample.json")}, {"7", "9", "12", "21"})
        self.assertEqual({k: v["on"] for k, v in toi.items()}, {"7": 3, "9": 2, "12": 2, "21": 1})
        self.assertEqual(toi["7"]["goals"], 3)
        nobody = json.loads(json.dumps(feed))
        for s in ("HomeTeam", "VisitingTeam"):
            nobody["Game"][s]["Name"] = "Elmira College"
        self.assertIsNone(export_site.us_side(nobody))


class League(unittest.TestCase):
    def test_league_data(self):
        import export_site
        import ids
        goalies = {"Cortland": {"GOALIEA": 1.019}, "Example Tech": {"X": 1.1}}
        pp = {"Cortland": [1.05, 0.88], "Utica": [1.0, 0.9]}
        L = export_site.league_data(R, goalies, pp, "2026-12-03T06:45")
        self.assertEqual((L["league"], L["season"]), ("d3-womens-hockey", ratings.SEASON))
        self.assertEqual(L["goalies"], {"cortland": {"GOALIEA": 1.019}})          # a team outside the league has no id
        self.assertEqual(sorted(L["pp"]), ["cortland", "utica"])
        self.assertTrue(set(L["ratings"]["teams"]) <= set(ids.all_ids()))
        c = L["ratings"]["teams"]["cortland"]
        self.assertEqual({k: v for k, v in c.items() if k != "coef"}, R["teams"]["Cortland"])
        # the published coefficients give the server's pregame rates (to the rounding)
        m = L["model"]
        u, t = L["ratings"]["teams"]["cortland"]["coef"], L["ratings"]["teams"]["utica"]["coef"]
        goals = math.exp(m["goals"]["base"] + u["goals"][0] - t["goals"][1] + m["goals"]["home"])
        shots = math.exp(m["shots"]["base"] + u["shots"][0] - t["shots"][1] + m["shots"]["home"]) * m["shooting_pct"]
        blend = math.exp(m["blend_goal_weight"] * math.log(goals) + (1 - m["blend_goal_weight"]) * math.log(shots))
        self.assertAlmostEqual(blend, ratings.pre_rates(R, "Cortland", "Utica", 1.0)["us"], places=2)
        tour = L["tournament"]
        self.assertEqual((tour["kind"], tour["field_size"], tour["byes"], tour["host"]), ("ncaa", 13, 3, "plattsburgh"))
        self.assertTrue(all(r["source_url"] for r in tour["rules"] if r["status"] == "sourced"))

    def test_stamp_kept_when_nothing_changed(self):
        import export_site
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        p = os.path.join(tmp, "league.json")
        export_site.write_keeping_stamp(p, {"updated": "A", "x": 1})
        export_site.write_keeping_stamp(p, {"updated": "B", "x": 1})
        self.assertEqual(load(p)["updated"], "A")
        export_site.write_keeping_stamp(p, {"updated": "C", "x": 2})
        self.assertEqual(load(p)["updated"], "C")


class RecentBoxScores(unittest.TestCase):
    def test_last_three_days_are_read_again(self):
        import pbp
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        have = os.path.join(tmp, "x.json")
        open(have, "w").close()
        today = date(2027, 1, 12)
        self.assertTrue(pbp.stale(os.path.join(tmp, "missing.json"), "2026-11-01", today))
        self.assertTrue(pbp.stale(have, "2027-01-09", today))
        self.assertFalse(pbp.stale(have, "2027-01-08", today))
        self.assertFalse(pbp.stale(have, "", today))


class ScoreboardFolders(unittest.TestCase):
    """The D3 scoreboard finds feed folders in the link or the committed live-folders file: no network,
    and never through the alert tracker."""
    def test_folder_for(self):
        import scoreboard
        cache = {"ephsports.williams.edu": {"folder": "williams", "status": "ok", "checked": "2026-12-03"},
                 "uticapioneers.com": {"folder": "utica", "status": "ok", "checked": "2026-12-03", "via": "uticapioneers.com"},
                 "colbyathletics.com": {"folder": "colby", "status": "ok", "checked": "2026-12-03"}}
        self.assertEqual(scoreboard.folder_for("https://sidearmstats.com/abc/whockey/index.htm", cache), "abc")
        self.assertEqual(scoreboard.folder_for("https://ephsports.williams.edu/sidearmstats/whockey/summary", cache), "williams")
        self.assertEqual(scoreboard.folder_for("https://www.colbyathletics.com/sidearmstats/whockey/summary?x=1", cache), "colby")
        self.assertIsNone(scoreboard.folder_for("https://unknown.example.edu/sidearmstats/whockey/summary", cache))
        self.assertIsNone(scoreboard.folder_for("https://example.edu/boxscore.aspx", cache))
        self.assertIsNone(scoreboard.folder_for("", cache))
        self.assertNotIn("tracker", sys.modules.get("scoreboard").__dict__)


if __name__ == "__main__":
    unittest.main(verbosity=1)
