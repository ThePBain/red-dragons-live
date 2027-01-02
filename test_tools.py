#!/usr/bin/env python3
"""Checks for the pieces around the model: the prediction log, the site data check, the publish
comparison, the daily health message and the team pages' helpers.   python3 test_tools.py"""
import json
import math
import re
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
SITE = os.path.join(HERE, "site")


class PredictionLog(unittest.TestCase):
    def setUp(self):
        import predlog
        self.predlog = predlog
        self.tmp = tempfile.mkdtemp()
        self.saved = predlog.LOG
        predlog.LOG = os.path.join(self.tmp, "predlog.json")
        self.R = json.load(open(os.path.join(HERE, "data", "ratings.json")))

    def tearDown(self):
        self.predlog.LOG = self.saved
        shutil.rmtree(self.tmp)

    def test_logs_coming_games_once_and_scores_them(self):
        teams = sorted(self.R["teams"])[:4]
        today = date.today()
        soon = (today + timedelta(days=1)).isoformat()
        later = (today + timedelta(days=9)).isoformat()
        past = (today - timedelta(days=1)).isoformat()
        remaining = [{"date": soon, "home": teams[0], "away": teams[1]},      # in the window: logged
                     {"date": later, "home": teams[2], "away": teams[3]},     # too far ahead: not yet
                     {"date": past, "home": teams[2], "away": teams[1]}]      # already played: never
        self.predlog.update([], remaining, self.R)
        log = json.load(open(self.predlog.LOG))
        self.assertEqual(list(log), [f"{soon}|{teams[0]}|{teams[1]}"])
        first = log[f"{soon}|{teams[0]}|{teams[1]}"]
        self.assertAlmostEqual(sum(first["p"]), 1, places=2)
        # a later build never replaces the first odds published
        self.predlog.update([], remaining, self.R)
        self.assertEqual(json.load(open(self.predlog.LOG))[f"{soon}|{teams[0]}|{teams[1]}"], first)
        # the game is played: scored against the result (a shootout counts as a tie)
        s = self.predlog.update([{"date": soon, "home": teams[0], "away": teams[1], "gh": 2, "ga": 2, "so": True}], [], self.R)
        self.assertEqual(json.load(open(self.predlog.LOG))[f"{soon}|{teams[0]}|{teams[1]}"]["result"], 1)
        self.assertEqual(s["games"], 1)
        self.assertAlmostEqual(s["log_loss"], -math.log(first["p"][1]), places=3)

    def test_results_attach_when_the_played_copy_differs(self):
        A, B, C, D = sorted(self.R["teams"])[:4]
        logged = {f"2027-01-08|{A}|{B}": {"at": "x", "p": [0.5, 0.2, 0.3]},     # logged with A at home
                  f"2027-01-09|{C}|{D}": {"at": "x", "p": [0.5, 0.2, 0.3]},     # logged for Saturday
                  f"2027-01-10|{A}|{C}": {"at": "x", "p": [0.6, 0.1, 0.3]}}     # Sunday's game of a series
        json.dump(logged, open(self.predlog.LOG, "w"))
        played = [{"date": "2027-01-08", "home": B, "away": A, "gh": 3, "ga": 1},   # neutral site, listed the other way
                  {"date": "2027-01-08", "home": C, "away": D, "gh": 1, "ga": 2},   # the other page said Friday
                  {"date": "2027-01-09", "home": A, "away": C, "gh": 2, "ga": 0}]   # Saturday's series game: not Sunday's
        remaining = [{"date": "2027-01-10", "home": A, "away": C}]
        self.predlog.update(played, remaining, self.R, today="2027-01-20")
        log = json.load(open(self.predlog.LOG))
        self.assertEqual(log[f"2027-01-08|{A}|{B}"]["result"], 2)               # B (the logged away team) won
        self.assertEqual(log[f"2027-01-09|{C}|{D}"]["result"], 2)
        self.assertNotIn("result", log[f"2027-01-10|{A}|{C}"])


class DataMerge(unittest.TestCase):
    def test_prediction_logs_merge_game_by_game(self):
        from unittest import mock
        import update
        cloud = {"g1": {"at": "2026-12-02T06:40", "p": [0.5, 0.2, 0.3], "result": 0}, "g2": {"at": "2026-12-02T06:40", "p": [0.4, 0.2, 0.4]}}
        mine = {"g2": {"at": "2026-12-01T23:45", "p": [0.6, 0.1, 0.3]}, "g3": {"at": "2026-12-02T06:41", "p": [0.3, 0.2, 0.5]}}
        tmp = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(tmp, "data"))
            git = lambda repo, *a: subprocess.CompletedProcess(a, 0, json.dumps(cloud if a[1].startswith(":2:") else mine), "")
            with mock.patch.object(update, "log", lambda *a: None):
                update.settle_data(git, tmp, ["data/predlog.json"], "test")
            out = json.load(open(os.path.join(tmp, "data", "predlog.json")))
        finally:
            shutil.rmtree(tmp)
        self.assertEqual(sorted(out), ["g1", "g2", "g3"])                      # every game either side logged
        self.assertEqual(out["g1"]["result"], 0)
        self.assertEqual(out["g2"]["p"], [0.6, 0.1, 0.3])                       # the first odds published

    def test_saved_schedules_merge_team_by_team(self):
        from unittest import mock
        import update
        cloud = {"v": 1, "teams": {"Cortland": {"updated": "2026-12-02", "games": [1, 2]},
                                   "Oswego": {"updated": "2026-11-20", "games": [1]}}}
        mine = {"v": 1, "teams": {"Cortland": {"updated": "2026-12-01", "games": [1]},
                                  "Oswego": {"updated": "2026-12-01", "games": [1, 2]},
                                  "Utica": {"updated": "2026-11-30", "games": [3]}}}
        tmp = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(tmp, "data", "schedules"))
            git = lambda repo, *a: subprocess.CompletedProcess(a, 0, json.dumps(cloud if a[1].startswith(":2:") else mine), "")
            with mock.patch.object(update, "log", lambda *a: None):
                update.settle_data(git, tmp, ["data/schedules/2026-27.json"], "test")
            out = json.load(open(os.path.join(tmp, "data", "schedules", "2026-27.json")))["teams"]
        finally:
            shutil.rmtree(tmp)
        self.assertEqual({t: v["updated"] for t, v in out.items()},                # the copy that changed last
                         {"Cortland": "2026-12-02", "Oswego": "2026-12-01", "Utica": "2026-11-30"})


    def test_every_leagues_files_merge_by_their_names(self):
        """settle_data on data/leagues/<league>/...: the same rules by file name as D3 women's (DESIGN 12.5)."""
        from unittest import mock
        import update
        sides = {   # file: (GitHub's side, this Mac's side)
            "data/leagues/d3-mens-hockey/predlog.json": (
                {"g1": {"at": "2026-12-02T06:40", "p": [0.5, 0.2, 0.3], "result": 0}, "g2": {"at": "2026-12-02T06:40", "p": [0.4, 0.2, 0.4]}},
                {"g2": {"at": "2026-12-01T23:45", "p": [0.6, 0.1, 0.3]}, "g3": {"at": "2026-12-02T06:41", "p": [0.3, 0.2, 0.5]}}),
            "data/leagues/d3-mens-hockey/boxscores.json": (
                {"games": {"a": {"gh": 1}, "b": {"gh": 2}}, "skip": ["x"]}, {"games": {"b": {"gh": 2}, "c": {"gh": 3}}, "skip": ["y"]}),
            "data/leagues/d1-mens-hockey/schedules/2026-27.json": (
                {"v": 1, "teams": {"m1--a": {"updated": "2026-12-02"}, "m1--b": {"updated": "2026-11-20"}}},
                {"v": 1, "teams": {"m1--a": {"updated": "2026-12-01"}, "m1--b": {"updated": "2026-12-01"}}}),
            "data/leagues/d1-mens-hockey/ratings.json": ({"updated": "cloud"}, {"updated": "mac"}),
            "data/predlog.json": ({"d3w": {"at": "2026-12-02T06:40", "p": [1, 0, 0]}}, {"d3w2": {"at": "2026-12-02T06:40", "p": [0, 0, 1]}}),
        }
        tmp = tempfile.mkdtemp()
        try:
            for f in sides:
                os.makedirs(os.path.dirname(os.path.join(tmp, f)), exist_ok=True)
            git = lambda repo, *a: subprocess.CompletedProcess(a, 0, json.dumps(sides[a[1][3:]][0 if a[1].startswith(":2:") else 1]), "")
            with mock.patch.object(update, "log", lambda *a: None):
                update.settle_data(git, tmp, sorted(sides), "test")
            out = {f: json.load(open(os.path.join(tmp, f))) for f in sides}
            # one that isn't data (a league's code or notes) is a code conflict, whatever folder it's in
            with mock.patch.object(update, "log", lambda *a: None), self.assertRaises(update.CodeConflict):
                update.settle_data(git, tmp, ["data/leagues/d3-mens-hockey/notes.md"], "test")
        finally:
            shutil.rmtree(tmp)
        pl = out["data/leagues/d3-mens-hockey/predlog.json"]
        self.assertEqual(sorted(pl), ["g1", "g2", "g3"])                     # every game either side logged
        self.assertEqual(pl["g2"]["p"], [0.6, 0.1, 0.3])                      # the first odds published
        box = out["data/leagues/d3-mens-hockey/boxscores.json"]
        self.assertEqual((sorted(box["games"]), box["skip"]), (["a", "b", "c"], ["x", "y"]))
        sched = out["data/leagues/d1-mens-hockey/schedules/2026-27.json"]["teams"]
        self.assertEqual({t: v["updated"] for t, v in sched.items()}, {"m1--a": "2026-12-02", "m1--b": "2026-12-01"})
        self.assertEqual(out["data/leagues/d1-mens-hockey/ratings.json"], {"updated": "cloud"})   # rebuilt later
        self.assertEqual(sorted(out["data/predlog.json"]), ["d3w", "d3w2"])     # D3 women's own, untouched by the others
        self.assertEqual(update.data_kind("data/leagues/d3-mens-hockey/schedules/2026-27.json"), "data/schedules/2026-27.json")
        self.assertEqual(update.data_kind("data/predlog.json"), "data/predlog.json")
        self.assertEqual(update.data_kind("data/leagues/../predlog.json"), "data/leagues/../predlog.json")


class Cache(unittest.TestCase):
    def test_an_empty_answer_never_replaces_a_saved_page(self):
        import netcache
        tmp = tempfile.mkdtemp()
        saved = netcache.DIR, netcache.MAX_AGE
        netcache.DIR, netcache.MAX_AGE = tmp, 0
        try:
            self.assertEqual(netcache.cached("p.html", lambda: "<li>schedule</li>"), "<li>schedule</li>")
            self.assertEqual(netcache.cached("p.html", lambda: ""), "<li>schedule</li>")      # bot check: keep the copy
            self.assertEqual(open(os.path.join(tmp, "p.html")).read(), "<li>schedule</li>")
            self.assertEqual(netcache.cached("q.html", lambda: ""), "")                       # nothing saved yet: as is
        finally:
            netcache.DIR, netcache.MAX_AGE = saved
            shutil.rmtree(tmp)


class UpdateLock(unittest.TestCase):
    def test_lock_lets_go_when_the_run_ends(self):
        import update
        tmp = tempfile.mkdtemp()
        lock = os.path.join(tmp, ".update.lock")
        try:
            self.assertTrue(update.lock_is_stale(lock))                         # no lock file
            with open(lock, "w") as f:
                f.write(str(os.getpid()))                                       # names a live process, but nobody holds it
            self.assertTrue(update.lock_is_stale(lock))
            code = "import fcntl, os, sys, time; fd = os.open(sys.argv[1], os.O_RDWR); fcntl.flock(fd, fcntl.LOCK_EX); print('held', flush=True); time.sleep(60)"
            run = subprocess.Popen([sys.executable, "-c", code, lock], stdout=subprocess.PIPE, text=True)
            try:
                run.stdout.readline()
                self.assertFalse(update.lock_is_stale(lock))                    # a run has it
            finally:
                run.kill()
                run.wait()
                run.stdout.close()
            self.assertTrue(update.lock_is_stale(lock))                         # the system let go when it died
        finally:
            shutil.rmtree(tmp)


@unittest.skipUnless(os.path.exists(os.path.join(SITE, "data", "season.json")), "no built site")
class SiteCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        shutil.copytree(SITE, self.tmp, ignore=shutil.ignore_patterns(".git", "games", "icons", "alerts"), dirs_exist_ok=True)
        shutil.copytree(os.path.join(SITE, "data", "games"), os.path.join(self.tmp, "data", "games"), dirs_exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def season(self):
        return json.load(open(os.path.join(self.tmp, "data", "season.json")))

    def write(self, S, raw=None):
        with open(os.path.join(self.tmp, "data", "season.json"), "w") as f:
            f.write(raw if raw is not None else json.dumps(S))

    def test_real_site_passes(self):
        import check_site
        self.assertEqual(check_site.check(self.tmp), [])

    def test_site_with_the_league_index_passes(self):
        # every build writes data/leagues.json and data/today.json last (export_site.write_index): a site that has them
        # must pass too, whether or not the working tree's site/ was built before they existed (R1 review: a stale
        # site/ hid that neither had a size budget, which would have stopped every publish)
        import check_site
        import export_site
        for f in export_site.INDEX_FILES:
            p = os.path.join(self.tmp, "data", f)
            if os.path.exists(p):
                os.remove(p)
        export_site.write_index(self.tmp)
        for f in export_site.INDEX_FILES:
            self.assertTrue(os.path.isfile(os.path.join(self.tmp, "data", f)), f)
        self.assertEqual(check_site.check(self.tmp), [])
        self.assertEqual(check_site.check(self.tmp, refs=False), [])
        # and the index's own checks catch a broken one
        with open(os.path.join(self.tmp, "data", "today.json"), "w") as f:
            json.dump({"rows": [{"id": "x"}]}, f)
        self.assertIn("today.json: a row without its league, game or teams", "\n".join(check_site.check(self.tmp)))

    def test_catches_broken_data(self):
        import check_site
        S = self.season()
        played = next(g for g in S["games"] if g.get("final"))
        played["final"]["sheet"] = "data/games/nope.json"                 # a sheet that isn't there
        row = S["ncaa"]["table"][0]
        row["champion"], row["final"] = 0.5, 0.1                           # title likelier than the final
        S["games"][0]["venue"] = "road"
        self.write(S)
        problems = "\n".join(check_site.check(self.tmp))
        self.assertIn("nope.json", problems)
        self.assertIn("later round likelier", problems)
        self.assertIn("venue", problems)

    def test_a_file_just_over_its_budget_says_by_how_much(self):
        # never "40 KB (budget 40 KB)": the size has one decimal, rounded up
        import check_site
        cap = check_site.SCRIPT_BUDGET["today.js"]
        with open(os.path.join(self.tmp, "today.js"), "w") as f:
            f.write("x" * (cap + 1))
        msg = [p for p in check_site.check(self.tmp) if p.startswith("today.js is")]
        self.assertEqual(msg, [f"today.js is {cap / 1000 + 0.1:.1f} KB (budget {cap // 1000} KB): slow on a phone"])
        self.assertEqual([check_site.kb(n) for n in (40_000, 40_001, 40_100, 40_101, 999)],
                         ["40 KB", "40.1 KB", "40.1 KB", "40.2 KB", "1 KB"])

    def test_catches_nan(self):
        import check_site
        S = self.season()
        raw = json.dumps(S).replace('"us":', '"us": NaN, "x":', 1)
        self.write(None, raw)
        self.assertTrue(any("NaN" in p for p in check_site.check(self.tmp)))


class PublishComparison(unittest.TestCase):
    def test_flags_big_swings_without_new_games(self):
        import diff_site
        pre = lambda u, t: {"us": u, "them": t, "usShots": 30, "themShots": 25}
        old = {"games": [{"id": "1", "opponent": "Oswego", "date": "2027-01-10", "pre": pre(2.5, 2.0)}],
               "ncaa": {"games_played": 300, "table": [{"team": "Cortland", "field": 0.5, "champion": 0.05}]}}
        new = json.loads(json.dumps(old))
        new["games"][0]["pre"] = pre(1.5, 3.0)
        new["ncaa"]["table"][0]["field"] = 0.7
        out = diff_site.compare(old, new)
        self.assertTrue(any("Oswego" in x for x in out))
        self.assertTrue(any("NCAA Cortland field: 50% -> 70%" in x for x in out))
        self.assertTrue(any("no new games" in x for x in out))
        self.assertEqual(diff_site.compare(old, old), [])


class HealthMessage(unittest.TestCase):
    def run_health(self, checks, manifest=None, season=None, at=None):
        """The published copy (site/alerts/health.py) run as the daily check does, in dry-run. season: the
        published season.json (the game-day note reads today's game from it); at: the moment the check runs
        (epoch seconds, testenv/fakeclock.py), else now."""
        tmp = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(tmp, "data"))
            if manifest is not None:
                json.dump(manifest, open(os.path.join(tmp, "manifest.json"), "w"))
            if season is not None:
                json.dump(season, open(os.path.join(tmp, "data", "season.json"), "w"))
            os.makedirs(os.path.join(tmp, "alerts"))
            script = os.path.join(tmp, "alerts", "health.py")
            shutil.copy(os.path.join(HERE, "cloud", "health.py"), script)
            from datetime import datetime
            built = datetime.fromtimestamp(at) if at is not None else datetime.now()
            json.dump({"v": "x", "built": built.isoformat(timespec="seconds")}, open(os.path.join(tmp, "version.json"), "w"))
            json.dump({"checks": checks}, open(os.path.join(tmp, "data", "health.json"), "w"))
            env = {k: v for k, v in os.environ.items() if k not in ("NTFY_TOPIC", "NTFY_OPS_TOPIC", "GITHUB_TOKEN")} | {"DRY_RUN": "1"}
            cmd = [sys.executable, script]
            if at is not None:
                cmd = [sys.executable, "-c", "import runpy, sys; sys.path.insert(0, sys.argv[1]); import fakeclock; "
                       "fakeclock.fake_now(float(sys.argv[2])); sys.argv = sys.argv[3:]; "
                       "runpy.run_path(sys.argv[0], run_name='__main__')",
                       os.path.join(HERE, "testenv"), str(at), script]
            return subprocess.run(cmd, capture_output=True, text=True, env=env).stdout
        finally:
            shutil.rmtree(tmp)

    def test_quiet_when_all_is_well(self):
        out = self.run_health([{"name": "Team ratings", "ok": True, "detail": "fine"}])
        self.assertNotIn("[would send]", out)

    def test_says_what_broke(self):
        out = self.run_health([{"name": "Missing scores", "ok": False, "detail": "9 games more than 2 days old with no score"}],
                              manifest={"name": "Placeholder Name"})
        self.assertIn("[would send] Placeholder Name needs a look", out)
        self.assertIn("9 games", out)

    def test_names_the_app_as_the_site_does_never_an_old_name(self):
        # the name comes from the published manifest (design/brand.json via the build); none in the code
        with open(os.path.join(HERE, "cloud", "health.py")) as f:
            code = f.read()
        with open(os.path.join(HERE, "design", "brand.json")) as f:
            b = json.load(f)
        for name in {b["name"], b["legacy"]["name"]} | {t["name"] for t in b["targets"].values()}:
            self.assertNotIn(name, code)
        bad = [{"name": "Missing scores", "ok": False, "detail": "x"}]
        self.assertIn("[would send] The app needs a look", self.run_health(bad))
        self.assertIn("[would send] The app needs a look", self.run_health(bad, manifest={"name": "%BRAND_NAME%"}))

    def test_game_day_message(self):
        # the game comes from the published season.json (cloud/health.py todays_game), the team as the
        # schedule names it; the note goes out 88 to 58 minutes before puck drop (GitHub's window)
        from datetime import datetime
        season = {"team": "Cortland", "games": [
            {"id": "g1", "date": "2026-12-04", "start": "2026-12-04T19:00:00-05:00", "opponent": "Utica",
             "folder": "cortland", "pre": {"us": 2.5, "them": 2.0}},
            {"id": "g0", "date": "2026-11-20", "start": "2026-11-20T19:00:00-05:00", "opponent": "Elmira",
             "final": {"us": 3, "them": 1}}]}
        ok = [{"name": "Team ratings", "ok": True, "detail": "fine"}]
        at = lambda s: datetime.fromisoformat(s).timestamp()
        out = self.run_health(ok, season=season, at=at("2026-12-04T17:40:00-05:00"))     # 80 minutes before
        self.assertIn("[would send] Game day: Cortland vs Utica at 7:00 PM", out)
        self.assertIn("Live stats feed found, win chances ready.", out)
        self.assertNotIn("needs a look", out)
        # too early for the note, and a day with no game: nothing is sent
        self.assertNotIn("[would send]", self.run_health(ok, season=season, at=at("2026-12-04T12:00:00-05:00")))
        self.assertNotIn("[would send]", self.run_health(ok, season=season, at=at("2026-12-05T17:40:00-05:00")))


class PublishGuard(unittest.TestCase):
    def test_mac_never_publishes_older_ratings_over_the_clouds(self):
        import paths
        import update
        tmp = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(tmp, "data"))
            mine = {"ratings": {"updated": "2026-12-01", "games": 320}}
            json.dump(mine, open(os.path.join(tmp, "data", "season.json"), "w"))
            def fake_git(theirs):
                return lambda *a: subprocess.CompletedProcess(a, 0, json.dumps(theirs) if a[0] == "show" else "", "")
            saved = update.SITE, paths.CLOUD
            update.SITE, paths.CLOUD = tmp, False
            try:
                self.assertTrue(update.older_than_site(fake_git({"ratings": {"updated": "2026-12-01", "games": 326}})))
                self.assertTrue(update.older_than_site(fake_git({"ratings": {"updated": "2026-12-02", "games": 300}})))
                self.assertFalse(update.older_than_site(fake_git(mine)))
                self.assertFalse(update.older_than_site(fake_git({"ratings": {"updated": "2026-11-30", "games": 330}})))
                paths.CLOUD = True                            # the cloud has its own check
                self.assertFalse(update.older_than_site(fake_git({"ratings": {"updated": "2026-12-02", "games": 400}})))
            finally:
                update.SITE, paths.CLOUD = saved
        finally:
            shutil.rmtree(tmp)


class TeamHelpers(unittest.TestCase):
    def test_record_and_names(self):
        import teams
        self.assertEqual(teams.record([{"gf": 3, "ga": 1}, {"gf": 1, "ga": 2}, {"gf": 2, "ga": 2}]), "1-1-1")
        self.assertEqual(teams.name_key("JOHNSON, CHRISTMAS"), teams.name_key(". Christmas Johnson"))
        self.assertEqual(teams.slug("Wisconsin-Eau Claire"), "wisconsin-eau-claire")


class SupabaseBackup(unittest.TestCase):
    def test_the_backup_keeps_what_is_public_and_reads_back(self):
        sys.path.insert(0, os.path.join(HERE, "tools"))
        import supabase_backup as sb
        rows = [{"id": 1, "sport": "whockey", "game_key": "2026-12-04|Utica|Cortland", "kind": "goal", "team": "away",
                 "period": 1, "clock_seconds": 338, "penalty_seconds": None, "player": "#12 Bridgewater, Zoë", "removed": False,
                 "created_at": "2026-12-04T21:14:00Z", "created_by": "00000000-aaaa-bbbb-cccc-000000000000"}]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "score_events.json")
            sb.write(path, sb.SAVED["score_events"], rows)
            text = open(path).read()
            self.assertNotIn("created_by", text)              # who entered it never reaches the public repo
            self.assertNotIn("00000000-aaaa", text)
            back = sb.read(path)
            self.assertEqual(back, [{k: v for k, v in rows[0].items() if k != "created_by"}])
            sb.write(path, sb.SAVED["score_events"], [])        # an empty table is a valid backup too
            self.assertEqual(sb.read(path), [])
        self.assertNotIn("scorers", sb.SAVED)                   # names and requests are never copied


class Docs(unittest.TestCase):
    # files that exist only at run time, once built, or once you make them (so a doc may name them)
    RUNTIME = {"version.json", "game.json", "config.json", "alerts/config.json", "alerts/next-game.json",
               "alerts/health.py", "data/manual.json", "report.html", "update.log"}

    def test_every_file_the_docs_name_exists(self):
        import re
        tracked = set(subprocess.run(["git", "-C", HERE, "ls-files"], capture_output=True, text=True).stdout.split())
        if not tracked:
            self.skipTest("not a git checkout")
        missing = []
        for doc in ("README.md", "RUNBOOK.md", "CLAUDE.md", "MODEL.md", "alerts/README.md"):
            path = os.path.join(HERE, doc)
            if not os.path.exists(path):
                continue
            with open(path) as f:
                text = f.read()
            for m in re.finditer(r"`([^`\s]+\.(?:py|js|json|yml|md|html|sql))`", text):
                name = m.group(1).replace("~/rink-tracker/", "")
                if "<" in name or "?" in name or "://" in name or name.startswith(("~", "/", "site/")) or name in self.RUNTIME:
                    continue
                if not any(c in tracked for c in (name, os.path.normpath(os.path.join(os.path.dirname(doc), name)),
                                                  "web/" + name)):
                    missing.append(f"{doc}: {name}")
        self.assertEqual(missing, [], "docs name files that aren't in the repo (renamed or removed?)")

    def test_docs_name_every_secret(self):
        # every secret a workflow uses is listed (by name) in the runbook
        import glob
        import re
        used = set()
        for wf in glob.glob(os.path.join(HERE, ".github", "workflows", "*.yml")):
            with open(wf) as f:
                used |= set(re.findall(r"secrets\.([A-Z_]+)", f.read())) - {"GITHUB_TOKEN"}
        with open(os.path.join(HERE, "RUNBOOK.md")) as f:
            runbook = f.read()
        self.assertEqual(sorted(s for s in used if s not in runbook), [])


class RatingsMath(unittest.TestCase):
    def test_win_tie_loss_add_up_even_in_a_mismatch(self):
        import ratings
        for lh, la in ((2.5, 2.2), (13.0, 0.6), (0.4, 9.5), (20.0, 1.0)):
            self.assertAlmostEqual(sum(ratings.outcome_probs(lh, la)), 1.0, places=6)
        w, t, l = ratings.outcome_probs(1.5, 1.5)
        self.assertAlmostEqual(w, l, places=9)

    def test_a_team_that_hasnt_played_keeps_last_seasons_rating(self):
        import ratings
        prior = ({"A": 0.3, "B": -0.2, "New": 0.5}, {"A": 0.1, "B": -0.1, "New": 0.4})
        games = [dict(home="A", away="B", gh=3, ga=1)] * 3
        m = ratings.fit(games, ("gh", "ga"), 0.5, mean=prior)
        self.assertGreater(m[2]["New"], 0.3)        # not average (0)
        self.assertGreater(m[3]["New"], 0.2)
        self.assertGreater(ratings.expect(m, "New", "B", 0), ratings.expect(m, "__avg__", "B", 0))


class NewLook(unittest.TestCase):
    """The new look is the default (look.js marks html[data-look="tide"] unless a phone chose ?look=old):
    every rule in web/look.css must still wait for that switch, so the old look stays whole for rollback."""

    def test_every_rule_waits_for_the_switch(self):
        import re
        with open(os.path.join(HERE, "web", "look.css")) as f:
            css = re.sub(r"/\*.*?\*/", "", f.read(), flags=re.S)
        css = re.sub(r"@font-face\s*\{[^}]*\}", "", css)
        css = re.sub(r"@media[^{]*\{", "", css)                       # unwrap: the rules inside still count
        selectors = [s.strip() for s in re.findall(r"([^{}]+)\{[^{}]*\}", css)]
        self.assertGreater(len(selectors), 20)
        for group in selectors:
            for sel in group.split(","):
                self.assertTrue(sel.strip().startswith(':root[data-look="tide"]'), sel.strip())

    def test_the_page_loads_it_and_the_switch_comes_first(self):
        with open(os.path.join(HERE, "web", "app.html")) as f:
            page = f.read()
        self.assertIn('<link rel="stylesheet" href="look.css">', page)
        self.assertLess(page.index('src="look.js"'), page.index("<style>"))   # marked before anything draws

    def test_the_phone_bar_matches_the_new_header(self):
        # the page's theme-color tags are the new look's board (design tokens); look.js puts the old look's
        # colors back only for a phone that chose it
        import re
        with open(os.path.join(HERE, "design", "tokens.json")) as f:
            tok = json.load(f)["color"]
        with open(os.path.join(HERE, "web", "app.html")) as f:
            page = f.read()
        metas = {m: c for c, m in re.findall(r'<meta name="theme-color" content="(#[0-9A-Fa-f]{6})" '
                                              r'media="\(prefers-color-scheme: (\w+)\)">', page)}
        self.assertEqual(metas, {"light": tok["light"]["board"], "dark": tok["dark"]["board"]})
        with open(os.path.join(HERE, "web", "look.js")) as f:
            js = f.read()
        self.assertIn('=== "old"', js)
        self.assertNotIn('=== "tide"', js)          # the preview's stored "tide" is just the default now


class AppScripts(unittest.TestCase):
    """The app is several plain scripts sharing one set of names: the page, the build and the offline
    copy must list the same files, and no name may be declared twice (the second file wouldn't load)."""

    def test_page_build_and_offline_copy_list_the_same_scripts(self):
        import re
        import export_site
        with open(os.path.join(HERE, "web", "app.html")) as f:
            page = re.findall(r'<script src="([a-z]+\.js)"', f.read())
        self.assertEqual(page, export_site.SCRIPTS)
        with open(os.path.join(HERE, "web", "sw.js")) as f:
            first = re.search(r"const FIRST = \[(.*?)\]", f.read(), re.S).group(1)
        for s in export_site.SCRIPTS:
            self.assertIn(f'"{s}"', first, s)
            self.assertTrue(os.path.exists(os.path.join(HERE, "web", s)), s)

    def test_no_name_declared_in_two_scripts(self):
        import re
        import export_site
        seen = {}
        for s in export_site.SCRIPTS:
            if s in ("odds.js", "scorer.js"):     # these keep their names inside a module wrapper
                continue
            with open(os.path.join(HERE, "web", s)) as f:
                text = f.read()
            for m in re.finditer(r"^(?:async )?(?:function\s+([A-Za-z_$][\w$]*)|(?:const|let|var|class)\s+(.+?)(?:=|;|$))", text, re.M):
                names = [m.group(1)] if m.group(1) else re.findall(r"(?:^|,\s*)([A-Za-z_$][\w$]*)\s*(?==|$)",
                                                                   m.group(2).split("//")[0] + "=")
                for n in names:
                    self.assertNotIn(n, seen, f"{n} declared in {seen.get(n)} and {s}")
                    seen[n] = s
        self.assertIn("boot", seen)
        self.assertGreater(len(seen), 150)


class CloudWatch(unittest.TestCase):
    """The Mac covering for GitHub's schedule (cloudwatch.py): a fake gh answers, nothing reaches GitHub."""

    def setUp(self):
        import cloudwatch
        self.cw = cloudwatch
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.saved = (cloudwatch.LOG, cloudwatch._gh)
        cloudwatch.LOG = os.path.join(self.tmp, "update.log")
        cloudwatch._gh = lambda: "/fake/gh"
        self.addCleanup(lambda: setattr(cloudwatch, "LOG", self.saved[0]) or setattr(cloudwatch, "_gh", self.saved[1]))
        self.season = os.path.join(self.tmp, "season.json")
        json.dump({"games": [{"date": "2026-12-04", "team": "Utica", "start": "2026-12-04T16:00:00-05:00"},
                             {"date": "2026-11-21", "team": "Plattsburgh", "start": "2026-11-21T15:00:00-05:00",
                              "final": {"us": 2, "them": 4}}]}, open(self.season, "w"))
        self.calls, self.alert_runs, self.sched = [], [], {}

    def gh(self, cmd, **kw):
        self.calls.append(cmd[1:])
        out = "[]"
        if cmd[1:3] == ["run", "list"]:
            wf = cmd[cmd.index("-w") + 1]
            out = json.dumps(self.alert_runs if wf == "alerts.yml" and self.alert_runs else self.sched.get(wf, []))
        return subprocess.CompletedProcess(cmd, 0, out, "")

    def at(self, iso, notify=None):
        from datetime import datetime
        return self.cw.check(now=datetime.fromisoformat(iso), run=self.gh, notify=notify, season_path=self.season,
                             state_path=os.path.join(self.tmp, "state.json"))

    def started(self):
        return [c for c in self.calls if c[:2] == ["workflow", "run"]]

    def test_starts_the_alerts_once_when_github_has_not(self):
        fresh = [{"status": "completed", "createdAt": "2026-12-04T20:00:00Z", "event": "schedule"}]
        self.sched = {"alerts.yml": fresh, "season.yml": fresh}
        self.assertEqual(self.at("2026-12-04T12:00:00-05:00")["alerts"], "no game")     # morning: too early
        self.assertEqual(self.at("2026-12-04T14:31:00-05:00")["alerts"], "started")     # 89 min before puck drop
        self.assertEqual(self.started(), [["workflow", "run", "alerts.yml", "-R", self.cw.REPO, "--ref", "main"]])
        self.assertEqual(self.at("2026-12-04T14:40:00-05:00")["alerts"], "started recently")
        self.alert_runs = [{"status": "in_progress", "createdAt": "2026-12-04T19:31:00Z", "event": "workflow_dispatch"}]
        self.assertEqual(self.at("2026-12-04T15:00:00-05:00")["alerts"], "running")
        self.assertEqual(self.at("2026-12-04T15:02:00-05:00")["alerts"], "checked recently")   # asks every 5 min
        self.assertEqual(len(self.started()), 1)
        self.assertIn("the Mac started one", open(self.cw.LOG).read())
        self.assertEqual(self.at("2026-12-04T21:01:00-05:00")["alerts"], "no game")     # window over
        self.assertEqual(self.at("2026-11-21T15:30:00-05:00")["alerts"], "no game")     # a finished game

    def test_gh_trouble_never_breaks_the_watcher(self):
        def broken(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 1, "", "HTTP 401: Bad credentials")
        from datetime import datetime
        r = self.cw.check(now=datetime.fromisoformat("2026-12-04T15:30:00-05:00"), run=broken, season_path=self.season,
                          state_path=os.path.join(self.tmp, "state.json"))
        self.assertEqual(r["alerts"], "unknown")
        self.assertIn("Bad credentials", open(self.cw.LOG).read())
        self.cw._gh = lambda: None
        r = self.cw.check(now=datetime.fromisoformat("2026-12-04T15:50:00-05:00"), season_path=self.season,
                          state_path=os.path.join(self.tmp, "state.json"))
        self.assertEqual(r["alerts"], "unknown")

    def test_a_failed_read_asks_again_the_next_minute_and_starts_nothing(self):
        # On Dec 4, 2026 reads of GitHub's runs failed several times during a game window. A failed read must not count as the 5-minute look (that would hold a needed backup job back 5
        # minutes per failure), must never start a job blind, and must not break the 20-minute rule.
        fresh = [{"status": "completed", "createdAt": "2026-12-04T20:00:00Z", "event": "schedule"}]
        self.sched = {"alerts.yml": fresh, "season.yml": fresh}
        down = {"on": True}

        def flaky(cmd, **kw):
            if down["on"] and cmd[1:3] == ["run", "list"]:
                self.calls.append(cmd[1:])
                return subprocess.CompletedProcess(cmd, 1, "", "failed to get runs: Get https://api.github.com/x: EOF")
            return self.gh(cmd, **kw)
        from datetime import datetime
        at = lambda iso: self.cw.check(now=datetime.fromisoformat(iso), run=flaky, season_path=self.season,
                                       state_path=os.path.join(self.tmp, "state.json"))["alerts"]
        self.assertEqual(at("2026-12-04T14:31:00-05:00"), "unknown")
        self.assertEqual(at("2026-12-04T14:32:00-05:00"), "unknown")          # asked again a minute later
        self.assertEqual(self.started(), [])                                   # never started blind
        down["on"] = False
        self.assertEqual(at("2026-12-04T14:33:00-05:00"), "started")          # the first good read starts it
        self.assertEqual(at("2026-12-04T14:34:00-05:00"), "started recently")
        self.alert_runs = [{"status": "in_progress", "createdAt": "2026-12-04T19:33:00Z", "event": "workflow_dispatch"}]
        self.assertEqual(at("2026-12-04T14:53:00-05:00"), "running")
        self.assertEqual(at("2026-12-04T14:55:00-05:00"), "checked recently")  # a good read still counts for 5 min
        down["on"] = True
        self.alert_runs = []                                                   # the job ended while GitHub was unreadable
        self.assertEqual(at("2026-12-04T14:58:00-05:00"), "unknown")
        self.assertEqual(at("2026-12-04T14:59:00-05:00"), "unknown")
        down["on"] = False
        self.assertEqual(at("2026-12-04T15:00:00-05:00"), "started")          # 1 minute after GitHub answers again
        self.assertEqual(len(self.started()), 2)
        self.assertIn("asking again next minute", open(self.cw.LOG).read())

    def test_a_stopped_schedule_is_reported_once(self):
        told = []
        hand = {"status": "completed", "createdAt": "2026-12-03T15:56:00Z", "event": "workflow_dispatch"}
        self.sched = {"season.yml": [hand, {"status": "completed", "createdAt": "2026-12-02T17:36:00Z", "event": "schedule"}],
                      "alerts.yml": [{"status": "completed", "createdAt": "2026-12-02T18:39:00Z", "event": "schedule"}]}
        r = self.at("2026-12-03T11:00:00-05:00", notify=lambda *a: told.append(a))
        self.assertEqual([wf for wf, _ in r["silence"]], ["season.yml", "alerts.yml"])   # runs by hand don't count
        self.assertEqual(len(told), 1)
        self.assertIn("goal-alert job hasn't started in 21 hours", told[0][1])
        self.assertIsNone(self.at("2026-12-03T11:30:00-05:00", notify=lambda *a: told.append(a))["silence"])  # hourly
        self.at("2026-12-03T12:01:00-05:00", notify=lambda *a: told.append(a))
        self.assertEqual(len(told), 1)                                                  # not again while still quiet
        self.sched["alerts.yml"] = [{"status": "completed", "createdAt": "2026-12-03T17:15:00Z", "event": "schedule"}]
        self.sched["season.yml"] = [{"status": "completed", "createdAt": "2026-12-03T18:45:00Z", "event": "schedule"}]
        self.assertEqual(self.at("2026-12-03T14:02:00-05:00", notify=lambda *a: told.append(a))["silence"], [])
        self.sched["alerts.yml"][0]["createdAt"] = "2026-12-03T19:00:00Z"            # stops again later: told again
        self.at("2026-12-03T23:30:00-05:00", notify=lambda *a: told.append(a))
        self.assertEqual(len(told), 2)

    def test_the_daily_health_check_counts_the_same_way(self):
        import importlib.util
        from datetime import datetime
        spec = importlib.util.spec_from_file_location("health_check", os.path.join(HERE, "cloud", "health.py"))
        health = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(health)
        now = datetime.fromisoformat("2026-12-03T16:00:00+00:00")
        runs = [{"event": "workflow_dispatch", "created_at": "2026-12-03T15:56:00Z"},
                {"event": "schedule", "created_at": "2026-12-02T18:39:00Z"}]
        self.assertAlmostEqual(health.quiet_hours(runs, now), 21.35, places=1)
        self.assertAlmostEqual(health.quiet_hours(runs[:1], now), 0.07, places=1)   # only runs by hand: at least that long
        self.assertIsNone(health.quiet_hours([], now))


class LeakLint(unittest.TestCase):
    """lint_leaks.py's "error mode": a file brought to zero is held at zero, with no switch of its own."""

    def setUp(self):
        import lint_leaks
        self.ll = lint_leaks
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        os.makedirs(os.path.join(self.tmp, "web"))
        self.base = os.path.join(self.tmp, "leaks_baseline.json")
        self.msgs = []

    def write(self, rel, src):
        with open(os.path.join(self.tmp, rel), "w", encoding="utf-8") as f:
            f.write(src)

    def check(self, update=False):
        del self.msgs[:]
        return self.ll.check(self.tmp, self.base, update=update, out=self.msgs.append)

    def test_a_file_brought_to_zero_then_fails_on_one_leak(self):
        self.write("web/a.js", 'const t = "Cortland and Cortland";\n')
        self.write("web/b.js", 'const u = "SUNYAC";\n')
        self.assertTrue(self.check(update=True))
        self.write("web/a.js", 'const t = "the team";\n')                       # cleaned out
        self.assertTrue(self.check())
        self.write("web/a.js", 'const t = "Cortland";\n')                       # not locked in yet: 1 <= 2
        self.assertTrue(self.check(), self.msgs)
        self.write("web/a.js", 'const t = "the team";\n')
        self.assertTrue(self.check(update=True))
        with open(self.base) as f:
            self.assertNotIn("web/a.js", json.load(f)["counts"])                  # at zero: out of the baseline
        self.write("web/a.js", 'const t = "Cortland";\n')                       # now one is too many
        self.assertFalse(self.check())
        self.assertTrue(any("web/a.js: Cortland 0 -> 1 (at zero, none allowed)" in m for m in self.msgs), self.msgs)
        self.assertFalse(self.check(update=True))                                # and --update won't accept it
        self.write("web/a.js", 'const t = "Red Dragons";\n')                    # any pattern, not just the old one
        self.assertFalse(self.check())


class CloudGate(unittest.TestCase):
    def test_the_gate_finds_the_alert_tests_the_way_the_cloud_runs_it(self):
        # in the cloud the tracker folder is site/alerts: tracker.py only, no tests (Dec 3, 2026: the strict
        # gate called the suite missing and refused every cloud publish)
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        shutil.copy(os.path.join(HERE, "alerts", "tracker.py"), tmp)
        env = dict(os.environ, RDL_TRACKER_DIR=tmp, RDL_CLOUD="1")
        out = subprocess.run([sys.executable, "-c", "import test; print(test.ALERT_TESTS)"], cwd=HERE, env=env,
                             capture_output=True, text=True).stdout.strip()
        self.assertTrue(os.path.exists(os.path.join(out, "test_tracker.py")), out)
        self.assertTrue(os.path.exists(os.path.join(out, "tracker.py")), out)


class HermeticGate(unittest.TestCase):
    """test.py runs every suite with the network blocked and can run them as if on another day
    (testenv/), so no site being down and no date can pass, fail or skip the publish gate."""

    def run_in_gate(self, cmd, today=None):
        import test
        return subprocess.run(cmd, cwd=HERE, env=test.test_env(today), capture_output=True, text=True, timeout=60)

    def test_python_suites_cannot_reach_the_network(self):
        code = ("import urllib.request\n"
                "try:\n urllib.request.urlopen('https://www.ncaa.com/', timeout=5); print('reached')\n"
                "except Exception as e: print('blocked' if 'no network in tests' in str(e) else 'other: %s' % e)")
        self.assertEqual(self.run_in_gate([sys.executable, "-c", code]).stdout.strip(), "blocked")

    def test_the_gates_python_is_set_up_like_a_publishs(self):
        # testenv/sitecustomize.py takes the name of Python's own (Homebrew's sets sys.executable and the
        # path order), so it runs that one too: same executable, same path, network guard or not
        code = "import sys; print(sys.executable); print(sys.path[-3:])"
        plain = subprocess.run([sys.executable, "-c", code], cwd=HERE, capture_output=True, text=True, timeout=60).stdout
        self.assertEqual(self.run_in_gate([sys.executable, "-c", code]).stdout, plain)

    def test_the_screens_run_on_the_frozen_site_with_no_network(self):
        # the screen tests decide every publish: they run on a frozen copy of the data with the clock at the
        # moment it was taken (in Chrome and in the test), and Chrome can't reach the network
        import datetime
        code = ("import json, os, test_screens as t; print(json.dumps([os.path.exists(os.path.join(t.SITE, 'index.html')), "
                "os.path.realpath(os.path.join(t.SITE, 'data')), t.CLOCK, t.CHROME, t.with_clock('<head>x')]))")
        built, data, clock, chrome, page = json.loads(self.run_in_gate([sys.executable, "-c", code], "2027-08-02").stdout)
        self.assertEqual(data, os.path.realpath(os.path.join(HERE, "fixtures", "screens-site", "data")))
        self.assertTrue(built, "the app isn't built for the screen tests")
        with open(os.path.join(HERE, "fixtures", "screens-site", "frozen.json")) as f:
            frozen = datetime.datetime.fromisoformat(json.load(f)["clock"])
        self.assertEqual(clock, frozen.timestamp())
        self.assertIn("F=%d" % round(clock * 1000), page)
        self.assertLess(page.index("<script>"), page.index("x"))
        if chrome:
            self.assertEqual(chrome, os.path.join(HERE, "testenv", "chrome"))
            with open(chrome) as f:
                wrapper = f.read()
            self.assertIn('"--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"', wrapper)
            self.assertIn('"--proxy-server=http://127.0.0.1:9"', wrapper)
            self.assertTrue(os.access(chrome, os.X_OK))

    def test_a_chrome_that_hangs_is_tried_once_more(self):
        # testenv/chrome: a render that never finishes (headless Chrome under load, now and then) is stopped with
        # everything it started and run again; only a finished try's page reaches the test. A fake Chrome here:
        # its first run hangs (a helper process too), its second prints the page and the arguments it got
        tmp = tempfile.mkdtemp(prefix="chrome-try-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        fake = os.path.join(tmp, "fake-chrome")
        with open(fake, "w") as f:
            # (the hung try also leaves a helper outside Chrome's process group holding its output open, as
            # Chrome's crash reporter can: waiting for that output to close was a hang of its own)
            f.write("#!/bin/sh\nif [ ! -e \"$TRIED\" ]; then touch \"$TRIED\"; echo partial; sleep 30 &\n"
                    f"  {sys.executable} -c 'import os, time; os.setsid(); time.sleep(30)' &\n  sleep 30; fi\n"
                    "echo \"<html>page</html>\"; echo \"$@\" > \"$ARGS\"\n")
        os.chmod(fake, 0o755)
        env = dict(os.environ, RDL_REAL_CHROME=fake, RDL_CHROME_TRY="2", TRIED=os.path.join(tmp, "tried"),
                   ARGS=os.path.join(tmp, "args"), RDL_CHROME_LOG=os.path.join(tmp, "log"))
        t0 = time.monotonic()
        r = subprocess.run([os.path.join(HERE, "testenv", "chrome"), "--dump-dom", "http://localhost:1/x.html"],
                           env=env, capture_output=True, text=True, timeout=20)
        self.assertLess(time.monotonic() - t0, 10)
        self.assertEqual((r.returncode, r.stdout), (0, "<html>page</html>\n"))      # not the hung try's "partial"
        self.assertIn("try 1 of 2", r.stderr)
        with open(env["ARGS"]) as f:
            args = f.read()
        self.assertIn("--host-resolver-rules=MAP * ~NOTFOUND", args)
        self.assertTrue(args.rstrip().endswith("--dump-dom http://localhost:1/x.html"))
        with open(env["RDL_CHROME_LOG"]) as f:
            self.assertEqual([ln.split()[1] for ln in f.read().splitlines()], ["timeout", "exit"])
        # a Chrome that never answers: two tries, then a failure the test sees (never a hang)
        os.remove(env["TRIED"])
        with open(fake, "w") as f:
            f.write("#!/bin/sh\nsleep 30\n")
        r = subprocess.run([os.path.join(HERE, "testenv", "chrome"), "--dump-dom", "x"], env=env, capture_output=True,
                           text=True, timeout=20)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "")

    def test_a_render_with_no_page_is_tried_again_then_fails_saying_so(self):
        # test_screens.Screens.render: a Chrome that gave no page at all (testenv/chrome stopped two hung tries)
        # is run once more; if that also gives none, the test fails saying Chrome gave no page, never handing an
        # empty page to a test that would then report the page's content as missing
        from unittest import mock
        import test_screens
        tmp = tempfile.mkdtemp(prefix="render-try-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        fake = os.path.join(tmp, "fake-chrome")
        with open(fake, "w") as f:
            f.write("#!/bin/sh\nif [ ! -e \"$TRIED\" ]; then touch \"$TRIED\"; echo 'no page after 25 s' >&2; exit 124; fi\n"
                    "echo '<html><body>page</body></html>'\n")
        os.chmod(fake, 0o755)

        class Case(unittest.TestCase):
            def runTest(self):
                pass
        case = Case()
        case.port = 1                                   # (no server: the fake Chrome never asks for the page)
        with mock.patch.object(test_screens, "CHROME", fake), mock.patch.dict(os.environ, {"TRIED": os.path.join(tmp, "tried")}):
            self.assertEqual(test_screens.Screens.render(case, "x.html").strip(), "<html><body>page</body></html>")
            with open(fake, "w") as f:
                f.write("#!/bin/sh\necho 'no page after 25 s' >&2\nexit 124\n")
            with self.assertRaises(AssertionError) as e:
                test_screens.Screens.render(case, "x.html")
        self.assertIn("x.html: Chrome gave no page (exit 124): no page after 25 s", str(e.exception))

    def test_the_frozen_site_has_every_state_the_screens_need(self):
        # a frozen copy taken in a dead week would make tests skip, which fails the gate: it must hold finished
        # games and a build-team game on its own day (the live card, alerts, Tonight panels)
        import datetime
        root = os.path.join(HERE, "fixtures", "screens-site")
        with open(os.path.join(root, "frozen.json")) as f:
            day = datetime.datetime.fromisoformat(json.load(f)["clock"]).date().isoformat()
        with open(os.path.join(root, "data", "season.json")) as f:
            S = json.load(f)
        self.assertTrue([g for g in S["games"] if g.get("final")])
        nxt = next(g for g in S["games"] if not g.get("final") and not g.get("tbd") and g.get("status") != "postponed")
        self.assertEqual(nxt["date"], day)
        self.assertTrue(any(g["date"] == day for g in S["ncaa"]["what_matters"]["soon"]))

    def test_this_computer_is_still_reachable(self):
        # the screen tests serve the site on 127.0.0.1
        code = ("import socket, threading\ns = socket.socket(); s.bind(('127.0.0.1', 0)); s.listen(1)\n"
                "c = socket.create_connection(s.getsockname(), timeout=5); print('ok'); c.close(); s.close()")
        self.assertEqual(self.run_in_gate([sys.executable, "-c", code]).stdout.strip(), "ok")

    def test_node_suites_cannot_reach_the_network(self):
        import test
        code = ("fetch('https://www.ncaa.com/').then(() => console.log('reached'), (e) => console.log(/no network in tests/.test(e.message) ? 'blocked' : 'other ' + e.message));"
                "require('https').get('https://www.ncaa.com/', () => console.log('reached')).on('error', (e) => console.log(/no network/.test(e.message) ? 'blocked' : 'other ' + e.message));")
        self.assertEqual(self.run_in_gate([test.NODE, "-e", code]).stdout.split(), ["blocked", "blocked"])

    def test_a_suite_can_run_as_if_on_another_day(self):
        import test
        code = "import datetime, time; print(datetime.date.today(), time.strftime('%Y-%m-%d'))"
        self.assertEqual(self.run_in_gate([sys.executable, "-c", code], "2027-02-25").stdout.split(), ["2027-02-25", "2027-02-25"])
        js = "console.log(new Date().toISOString().slice(0, 10), new Date(Date.now()).getFullYear())"
        out = self.run_in_gate([test.NODE, "-e", js], "2027-02-25").stdout.split()
        self.assertIn(out[0], ("2027-02-25", "2027-02-26"))     # (in UTC: late evening is already the next day)
        self.assertEqual(out[1], "2027")

    def test_live_data_checks_are_outside_the_gate(self):
        import test
        gate = {cmd[-1] for _, cmd, _, _ in test.SUITES}
        for name, cmd, _ in test.ONLINE:
            self.assertNotIn(cmd[-1], gate, name)
            self.assertTrue(os.path.exists(os.path.join(HERE, cmd[-1])), cmd[-1])

    def test_every_publish_runs_the_old_links_walk_and_first_load_budget(self):
        # R-4 and R-5: in --quick, which update.py's publish gate runs; the replay golden on the Mac's publish only
        import test
        quick = {name: q for name, _, _, q in test.SUITES}
        self.assertIs(quick["old links"], True)
        self.assertIs(quick["first load"], True)
        self.assertEqual(quick["golden replay"], test.MAC)
        self.assertTrue(test.in_quick(test.MAC, cloud=False))
        self.assertFalse(test.in_quick(test.MAC, cloud=True))
        self.assertTrue(test.in_quick(True, cloud=True))
        self.assertFalse(test.in_quick(False, cloud=False))
        with open(os.path.join(HERE, "update.py")) as f:
            self.assertIn("test.run(quick=True, strict=True)", f.read())

    def test_a_hung_suite_fails_instead_of_hanging_the_gate(self):
        # test.py stops a suite that runs past its time limit, with what it started, and fails it by name
        import contextlib
        import io
        import test
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        flag = os.path.join(tmp, "child-alive")
        with open(os.path.join(tmp, "child.py"), "w") as f:     # what the hung suite started
            f.write(f"import time\ntime.sleep(3)\nopen({flag!r}, 'w').close()\n")
        with open(os.path.join(tmp, "hangs.py"), "w") as f:
            f.write("import subprocess, sys, time\nprint('started', flush=True)\n"
                    "subprocess.Popen([sys.executable, 'child.py'])\ntime.sleep(60)\n")
        with open(os.path.join(tmp, "passes.py"), "w") as f:
            f.write("print('fine')\n")
        quick = [("hangs", [sys.executable, "hangs.py"], tmp, True), ("passes", [sys.executable, "passes.py"], tmp, True)]
        saved = test.SUITES
        test.SUITES = quick
        self.addCleanup(setattr, test, "SUITES", saved)
        buf = io.StringIO()
        t = time.time()
        with contextlib.redirect_stdout(buf):
            ok = test.run(timeout=1)
        out = buf.getvalue()
        self.assertFalse(ok)
        self.assertLess(time.time() - t, 30)
        self.assertRegex(out, r"FAIL hangs .*timed out: still running after 1 s, stopped")
        self.assertIn("started", out)                       # what it printed before it was stopped
        self.assertRegex(out, r"ok   passes")                # the rest of the gate still runs
        self.assertIn("FAILED: hangs (timed out)", out)
        time.sleep(4)
        self.assertFalse(os.path.exists(flag), "the hung suite's own child was left running")
        self.assertEqual(test.suite_timeout(), float(os.environ.get("RDL_SUITE_TIMEOUT") or test.SUITE_TIMEOUT))
        self.assertEqual(test.suite_timeout("12"), 12.0)

    def test_every_test_file_is_in_the_gate(self):
        # a new suite left out of test.SUITES never runs before a publish (screen pages, *_screen.js, are run by
        # test_screens.py; the live-data checks are test.ONLINE)
        import glob
        import test
        known = {cmd[-1] for _, cmd, _, _ in test.SUITES} | {cmd[-1] for _, cmd, _ in test.ONLINE}
        loose = [os.path.basename(f) for f in glob.glob(os.path.join(HERE, "test_*.py")) + glob.glob(os.path.join(HERE, "test_*.js"))
                 if os.path.basename(f) not in known and not f.endswith("_screen.js")]
        self.assertEqual(sorted(loose), [])

    def test_the_standings_suite_never_skips_on_a_date(self):
        # the Feb 21 trap: the old test skipped once every member's last conference game had passed, and the
        # gate counts a skip as a failure, so every publish would have stopped through the playoffs
        for day in ("2027-02-25", "2027-08-02"):
            r = self.run_in_gate([sys.executable, "test_standings.py", "-v"], day)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertNotIn("skipped", r.stdout + r.stderr, day)


class OpsChannel(unittest.TestCase):
    """System messages go to a private ops topic; the family topic gets only game alerts. Neither
    topic is ever published (fake topics here; the real ones are never read by the tests)."""

    def tracker(self, cfg):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        shutil.copy(os.path.join(HERE, "alerts", "tracker.py"), tmp)
        with open(os.path.join(tmp, "config.json"), "w") as f:
            json.dump(cfg, f)
        import paths
        old = paths.TRACKER
        paths.TRACKER = tmp
        self.addCleanup(setattr, paths, "TRACKER", old)
        return tmp

    def env(self, **kw):
        from unittest import mock
        p = mock.patch.dict(os.environ, kw)
        p.start()
        self.addCleanup(p.stop)
        if "NTFY_OPS_TOPIC" not in kw:
            os.environ.pop("NTFY_OPS_TOPIC", None)

    def test_ops_topic_first_then_the_family_topic(self):
        import update
        self.env()
        self.tracker({"ntfy_topic": "family-fake-1", "team_match": "x"})
        self.assertEqual(update.ops_topic(), "family-fake-1")               # until an ops topic exists
        self.tracker({"ntfy_topic": "family-fake-1", "ntfy_ops_topic": "ops-fake-2", "team_match": "x"})
        self.assertEqual(update.ops_topic(), "ops-fake-2")
        self.env(NTFY_OPS_TOPIC="ops-env-3")
        self.assertEqual(update.ops_topic(), "ops-env-3")

    def test_both_topics_are_blocked_from_commits(self):
        import update
        self.env(NTFY_OPS_TOPIC="ops-env-topic-3")
        self.tracker({"ntfy_topic": "family-fake-topic-1", "ntfy_ops_topic": "ops-fake-topic-2", "team_match": "x"})
        import re
        pats = [re.compile(rx) for _, rx in update.secret_patterns()]
        for t in ("family-fake-topic-1", "ops-fake-topic-2", "ops-env-topic-3"):
            self.assertTrue(any(p.search(f"x = '{t}'") for p in pats), "a topic isn't blocked")

    def test_neither_topic_reaches_the_published_alert_settings(self):
        import export_site
        import paths
        self.tracker({"ntfy_topic": "family-fake-1", "ntfy_ops_topic": "ops-fake-2", "team_match": "cortland"})
        old = paths.CLOUD
        paths.CLOUD = False
        self.addCleanup(setattr, paths, "CLOUD", old)
        out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, out)
        export_site.sync_alerts(out)
        with open(os.path.join(out, "alerts", "config.json")) as f:
            text = f.read()
        self.assertNotIn("fake", text)
        self.assertEqual(json.loads(text).get("team_match"), "cortland")

    def test_a_build_from_a_clone_keeps_published_settings_but_never_the_followed_player(self):
        # no alerts/config.json (a fresh clone, the next worktree): the example's settings are published, and a
        # setting it leaves empty (team_id) keeps the site's. The followed player is private (the FOCUS_PLAYER
        # secret in the cloud): one an older build published is dropped, and your own settings never publish one
        import export_site
        import paths
        src = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, src)
        shutil.copy(os.path.join(HERE, "alerts", "tracker.py"), src)
        with open(os.path.join(HERE, "alerts", "config.example.json")) as f:
            example = json.load(f)
        self.assertEqual((example.get("focus_player"), example.get("team_id")), ("", ""))
        with open(os.path.join(src, "config.example.json"), "w") as f:
            json.dump(example, f)
        for attr, v in (("TRACKER", src), ("CLOUD", False)):
            self.addCleanup(setattr, paths, attr, getattr(paths, attr))
            setattr(paths, attr, v)
        out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, out)
        os.makedirs(os.path.join(out, "alerts"))
        with open(os.path.join(out, "alerts", "config.json"), "w") as f:
            json.dump({"team_match": "cortland", "team_id": "cortland", "focus_player": "98"}, f)
        export_site.sync_alerts(out)
        with open(os.path.join(out, "alerts", "config.json")) as f:
            got = json.load(f)
        self.assertNotIn("focus_player", got)
        self.assertEqual((got["team_id"], got["team_match"]), ("cortland", example["team_match"]))
        with open(os.path.join(src, "config.json"), "w") as f:          # your own settings always win
            json.dump(dict(example, team_id="oswego", focus_player="97"), f)
        export_site.sync_alerts(out)
        with open(os.path.join(out, "alerts", "config.json")) as f:
            got = json.load(f)
        self.assertEqual(got["team_id"], "oswego")
        self.assertNotIn("focus_player", got)

    def test_system_messages_go_to_the_ops_topic(self):
        import update
        from unittest import mock
        self.env()
        self.tracker({"ntfy_topic": "family-fake-1", "ntfy_ops_topic": "ops-fake-2", "team_match": "x"})
        with mock.patch("urllib.request.urlopen") as op:
            update.notify("t", "m")
        self.assertEqual(op.call_args[0][0].full_url, "https://ntfy.sh/ops-fake-2")

    def test_health_check_uses_the_ops_topic(self):
        code = "import sys; sys.path.insert(0, 'cloud'); import health; print(health.TOPIC)"
        for env, want in (({"NTFY_TOPIC": "fam"}, "fam"), ({"NTFY_TOPIC": "fam", "NTFY_OPS_TOPIC": "ops"}, "ops"),
                          ({"NTFY_TOPIC": "fam", "NTFY_OPS_TOPIC": ""}, "fam")):
            e = {k: v for k, v in os.environ.items() if not k.startswith("NTFY")}
            out = subprocess.run([sys.executable, "-c", code], cwd=HERE, env=dict(e, **env), capture_output=True, text=True)
            self.assertEqual(out.stdout.strip(), want, out.stderr)


class WebPushSwitch(unittest.TestCase):
    SB = {"url": "https://db.example", "publishable_key": "sb_publishable_x", "vapid_public_key": "BKey"}

    def test_off_unless_flags_turn_it_on(self):
        import export_site
        self.assertIsNone(export_site.push_settings({}, self.SB))
        self.assertIsNone(export_site.push_settings({"web_push": False}, self.SB))
        self.assertIsNone(export_site.push_settings({"web_push": True}, {"url": "u", "publishable_key": "k"}))
        self.assertEqual(export_site.push_settings({"web_push": True}, self.SB),
                         {"url": "https://db.example", "key": "sb_publishable_x", "vapid_public_key": "BKey"})

    def test_off_on_this_address(self):
        # thepbain.github.io: push addresses made here would be lost at the move (the plan, decision 3)
        with open(os.path.join(HERE, "flags.json")) as f:
            flags = json.load(f)
        self.assertEqual(flags.get("target"), "legacy")
        self.assertFalse(flags.get("web_push"))

    def test_the_built_site_has_no_push_settings(self):
        path = os.path.join(SITE, "data", "season.json")
        if not os.path.exists(path):
            self.skipTest("site not built")
        with open(os.path.join(HERE, "flags.json")) as f:
            on = json.load(f).get("web_push")
        with open(path) as f:
            self.assertEqual("push" in json.load(f), bool(on))

    def test_the_old_alert_job_has_no_push_keys(self):
        # the alert job gets the push keys only behind the WEB_PUSH repository variable (off at this address,
        # decision 0004): every use of either secret is "vars.WEB_PUSH == 'on' && secrets.X || ''", never bare
        import re
        with open(os.path.join(HERE, ".github", "workflows", "alerts.yml")) as f:
            wf = f.read()
        for s in ("VAPID_PRIVATE_KEY", "SUPABASE_SECRET_KEY"):
            gated = len(re.findall(r"vars\.WEB_PUSH == 'on' && secrets\." + s + r" \|\| ''", wf))
            self.assertEqual(wf.count(f"secrets.{s}"), gated, f"{s} reaches the alert job without the WEB_PUSH switch")


class SiteBuild(unittest.TestCase):
    """What a build puts in the site and what makes phones reload (export_site: site_role, prune_site, stamp)."""

    def setUp(self):
        import export_site
        self.ex = export_site
        self.out = tempfile.mkdtemp(prefix="site-build-")
        self.addCleanup(shutil.rmtree, self.out, ignore_errors=True)
        export_site.publish_web(self.out)
        for rel, text in {"data/season.json": '{"games": []}', "data/teams/cortland.json": "{}", "data/health.json": "{}",
                          ".nojekyll": "", "alerts/tracker.py": "# tracker", "alerts/config.json": "{}",
                          "alerts/next-game.json": "{}"}.items():
            self.write(rel, text)

    def write(self, rel, text):
        p = os.path.join(self.out, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def build(self):
        self.ex.prune_site(self.out)
        v = self.ex.stamp(self.out)
        with open(os.path.join(self.out, "index.html")) as f:
            page = f.read()
        return v, dict(re.findall(r'(?:src|href)="([a-z]+\.(?:js|css))\?v=([0-9a-f]+)"', page))

    def test_only_the_site_is_published(self):
        junk = ["alerts/__pycache__/tracker.cpython-314.pyc", "__pycache__/x.pyc", "cortland.js", ".DS_Store",
                "data/.DS_Store", "alerts/state.json", "notes.txt", "icons/thumbs.db"]
        for rel in junk:
            self.write(rel, "x")
        self.build()
        files = set(self.ex.site_files(self.out))
        for rel in junk:
            self.assertNotIn(rel, files)
        self.assertFalse(os.path.exists(os.path.join(self.out, "alerts", "__pycache__")))
        for rel in self.ex.SCRIPTS + ["index.html", "sw.js", "manifest.json", "look.css", "version.json", ".nojekyll",
                                      "data/season.json", "data/teams/cortland.json", "data/health.json",
                                      "alerts/tracker.py", "alerts/config.json", "alerts/next-game.json", "icons/icon-192.png"]:
            self.assertIn(rel, files)
        with open(os.path.join(self.out, ".gitignore")) as f:      # what the alert job compiles after the build
            self.assertIn("__pycache__/", f.read().split("\n"))
        with self.assertRaises(RuntimeError):                     # never pointed at the project itself
            self.ex.prune_site(HERE)

    def test_a_folder_that_isnt_a_site_is_never_emptied(self):
        # a mistyped --out (a scratch folder, ~/Documents): nothing written, nothing removed
        other = tempfile.mkdtemp(prefix="not-a-site-")
        self.addCleanup(shutil.rmtree, other, ignore_errors=True)
        mine = ["notes/essay.docx", "notes/sub/photo.jpg", "todo.txt"]
        for rel in mine:
            os.makedirs(os.path.dirname(os.path.join(other, rel)), exist_ok=True)
            with open(os.path.join(other, rel), "w") as f:
                f.write("mine")
        with self.assertRaises(RuntimeError):
            self.ex.publish_web(other)
        with self.assertRaises(RuntimeError):
            self.ex.prune_site(other)
        self.assertEqual(self.ex.site_files(other), sorted(mine))
        r = subprocess.run([sys.executable, os.path.join(HERE, "export_site.py"), "--web-only", "--out", other],
                           capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("doesn't look like a built site", r.stderr)
        self.assertEqual(self.ex.site_files(other), sorted(mine))
        empty = os.path.join(other, "new-site")              # a folder that doesn't exist yet is fine
        self.ex.publish_web(empty)
        self.assertEqual(self.ex.prune_site(empty), [])

    def test_a_first_build_into_a_new_or_empty_folder(self):
        # export_site.build writes data/ before the app: a new or empty --out must still build (the folder was
        # checked before anything was written), and a folder that isn't a site still stops it before it writes
        from unittest import mock
        import ratings

        def write_data(out, R):
            for rel, text in {"data/season.json": '{"games": [], "players": {}}', "data/teams/cortland.json": "{}"}.items():
                os.makedirs(os.path.dirname(os.path.join(out, rel)), exist_ok=True)
                with open(os.path.join(out, rel), "w") as f:
                    f.write(text)
            return {"games": [], "players": {}}
        real_load = self.ex.load
        tmp = tempfile.mkdtemp(prefix="first-build-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        os.makedirs(os.path.join(tmp, "empty"))
        mine = os.path.join(tmp, "mine")
        os.makedirs(mine)
        with open(os.path.join(mine, "essay.docx"), "w") as f:
            f.write("mine")
        with mock.patch.object(self.ex, "load", lambda p, d=None: {"teams": {}} if p == ratings.OUT else real_load(p, d)), \
                mock.patch.object(self.ex, "write_data", side_effect=write_data) as wrote, \
                mock.patch.object(self.ex, "sync_alerts", lambda out: None):
            for name in ("new", "empty"):
                out = os.path.join(tmp, name)
                self.ex.build(out)
                files = self.ex.site_files(out)
                for rel in ("index.html", "sw.js", "manifest.json", "version.json", "data/season.json", "data/teams/cortland.json"):
                    self.assertIn(rel, files, name)
                self.ex.build(out)                                   # and the next build into it
            # a first build that stopped after its data: the next one finishes it
            os.remove(os.path.join(tmp, "new", "index.html"))
            for rel in self.ex.site_files(os.path.join(tmp, "new")):
                if not rel.startswith("data/"):
                    os.remove(os.path.join(tmp, "new", rel))
            self.ex.build(os.path.join(tmp, "new"))
            self.assertIn("index.html", self.ex.site_files(os.path.join(tmp, "new")))
            calls = wrote.call_count
            with self.assertRaises(RuntimeError):
                self.ex.build(mine)
            self.assertEqual(wrote.call_count, calls)               # refused before writing any data
        self.assertEqual(self.ex.site_files(mine), ["essay.docx"])

    def test_a_worktrees_git_file_stays(self):
        with open(os.path.join(self.out, ".git"), "w") as f:
            f.write("gitdir: /somewhere/.git/worktrees/site\n")
        self.build()
        self.assertTrue(os.path.isfile(os.path.join(self.out, ".git")))

    def test_files_phones_never_load_never_reload_them(self):
        v, _ = self.build()
        for rel in ["alerts/__pycache__/tracker.cpython-314.pyc", "alerts/config.json", "alerts/next-game.json",
                    "alerts/tracker.py", "data/health.json"]:
            self.write(rel, "changed " + rel)
            self.assertEqual(self.build()[0], v, rel)

    def test_a_data_publish_keeps_every_script_version(self):
        v, scripts = self.build()
        self.assertEqual(set(scripts), set(self.ex.SCRIPTS) | {"look.css"})
        self.write("data/season.json", '{"games": [1]}')
        v2, scripts2 = self.build()
        self.assertNotEqual(v2, v)                     # phones still notice new data (version.json, rdl-version)
        self.assertEqual(scripts2, scripts)            # but keep their saved code
        with open(os.path.join(self.out, "version.json")) as f:
            self.assertEqual(json.load(f)["v"], v2)
        with open(os.path.join(self.out, "index.html")) as f:
            page = f.read()
        self.assertIn(f'<meta name="rdl-version" content="{v2}">', page)
        self.assertIn(f'href="data/season.json?v={v2}"', page)

    def test_a_script_change_changes_only_its_own_version(self):
        v, scripts = self.build()
        with open(os.path.join(self.out, "today.js"), "a") as f:
            f.write("\n// changed\n")
        v2, scripts2 = self.build()
        self.assertNotEqual(v2, v)
        self.assertNotEqual(scripts2["today.js"], scripts["today.js"])
        self.assertEqual({k: x for k, x in scripts2.items() if k != "today.js"},
                         {k: x for k, x in scripts.items() if k != "today.js"})
        import hashlib
        with open(os.path.join(self.out, "today.js"), "rb") as f:
            self.assertEqual(scripts2["today.js"], hashlib.sha1(f.read()).hexdigest()[:12])


    def test_the_site_check_catches_strays_and_stale_versions(self):
        import check_site
        self.build()
        self.assertEqual(check_site.stray_files(self.out) + check_site.stale_versions(self.out), [])
        self.write("alerts/__pycache__/tracker.cpython-314.pyc", "x")   # the alert job's, kept out by .gitignore
        self.write("notes.txt", "x")
        self.assertEqual(check_site.stray_files(self.out), ["notes.txt: not part of the site (export_site.site_role), but it would be published"])
        with open(os.path.join(self.out, "app.js"), "a") as f:
            f.write("\n")
        self.assertEqual(len(check_site.stale_versions(self.out)), 1)
        os.remove(os.path.join(self.out, ".gitignore"))
        self.assertTrue(any(".gitignore" in p for p in check_site.stray_files(self.out)))


def export_site_season():
    import ratings
    return ratings.SEASON


class LeagueFile(unittest.TestCase):
    """league.json's tournament rules link the source that says what they say (export_site.league_data)."""

    def league(self, **field):
        import export_site
        import ncaa
        from unittest import mock
        with open(os.path.join(HERE, "data", "ratings.json")) as f:
            R = json.load(f)
        rules = dict(ncaa.field_rules(export_site.ratings.SEASON), **field)
        with mock.patch.object(ncaa, "field_rules", lambda season: rules):
            T = export_site.league_data(R, {}, {}, "2026-12-04T12:00")["tournament"]
        return {r["rule"]: r for r in T["rules"]}, T

    def test_the_field_size_links_this_seasons_source(self):
        import ncaa
        rules, T = self.league()
        self.assertEqual(T["field_size"], len(ncaa.AQ_CONFERENCES) + ncaa.AT_LARGE)
        self.assertEqual(rules["field_size"]["source_url"], ncaa.source_url(ncaa.AQ_SOURCE))
        self.assertIn(f"{len(ncaa.AQ_CONFERENCES)} conference champions", rules["field_size"]["text"])

    def test_this_seasons_field_is_9_plus_4_from_the_coaches_connect_minutes(self):
        # 2026-27: 9 automatic bids and 4 at-large, as the NCAA's Coaches Connect minutes (a PDF) say
        import ncaa
        f = ncaa.field_rules("2026-27")
        self.assertEqual((len(f["aq"]), f["at_large"]), (9, 4))
        self.assertRegex(ncaa.source_url(f["source"]), r"^https://ncaaorg\.s3\.amazonaws\.com/.*2026-27D3WIH_CoachConnectReport\.pdf$")
        if ncaa.field_rules(export_site_season()) is f:
            rules, T = self.league()
            self.assertEqual((T["field_size"], T["automatic_bids"], T["at_large"]), (13, 9, 4))
            self.assertEqual((rules["field_size"]["value"], rules["field_size"]["status"]), (13, "sourced"))
            self.assertEqual(rules["field_size"]["sources"], [ncaa.source_url(f["source"])])

    def test_selection_day_is_sourced_only_when_the_source_gives_that_day(self):
        import ncaa
        import ratings
        sel = ncaa.selection_day(f"{int(ratings.SEASON[:4]) + 1}-01-01")       # this season's, as league_data works it out
        rules, _ = self.league(selection_day=sel)
        self.assertEqual((rules["selection_day"]["status"], rules["selection_day"]["source_url"]),
                         ("sourced", ncaa.source_url(ncaa.AQ_SOURCE)))
        rules, _ = self.league(selection_day="2027-03-14")
        self.assertEqual(rules["selection_day"]["status"], "inferred")


class PublishedSettings(unittest.TestCase):
    def test_alert_settings_are_an_allowlist(self):
        import export_site
        cfg = {"team_name": "T", "team_id": "t", "team_match": "t", "sport": "whockey", "schedule_url": "https://x/s", "home_folder": "t",
               "known_folders": {"a": "b"}, "ntfy_server": "https://ntfy.sh", "focus_player": "private-0",
               "ntfy_topic": "private-1", "ntfy_ops_topic": "private-2", "new_private_key": "private-3", "phone": "private-4"}
        out = export_site.published_alert_settings(cfg)
        self.assertEqual(set(out), set(export_site.PUBLISHED_ALERT_KEYS))
        self.assertNotIn("private", json.dumps(out))
        self.assertEqual(export_site.published_alert_settings({}), {})

    def test_every_published_alert_key_is_one_the_alert_job_reads(self):
        with open(os.path.join(HERE, "alerts", "tracker.py")) as f:
            tracker = f.read()
        import export_site
        for k in export_site.PUBLISHED_ALERT_KEYS:
            self.assertRegex(tracker, r"cfg(\.get\(|\[)[\"']%s[\"']" % k, k)

    def test_every_key_the_alert_job_reads_is_published(self):
        # the other direction: a setting the tracker reads that the allowlist drops would quietly change the
        # cloud's goal alerts (only the alert channels and the followed player stay private: repository secrets
        # in the cloud, which the alerts workflow passes to the job)
        with open(os.path.join(HERE, "alerts", "tracker.py")) as f:
            read = set(re.findall(r"cfg(?:\.get\(|\[)[\"']([a-z_]+)[\"']", f.read()))
        import export_site
        self.assertIn("team_match", read)
        private = {"ntfy_topic", "ntfy_ops_topic", "focus_player"}
        self.assertEqual(sorted(read - private - set(export_site.PUBLISHED_ALERT_KEYS)), [])
        self.assertEqual(private & set(export_site.PUBLISHED_ALERT_KEYS), set())
        with open(os.path.join(HERE, ".github", "workflows", "alerts.yml")) as f:      # or its alerts would just stop
            self.assertRegex(f.read(), r"FOCUS_PLAYER: \$\{\{ secrets\.FOCUS_PLAYER \}\}")

    def test_season_focus_has_no_app_name(self):
        # the app's name comes from design/brand.json; focus.json's old app_name isn't published
        import export_site
        import focus
        out = export_site.published_focus({"team": "X", "app_name": "Old Name", "site": "https://x"})
        self.assertEqual(out, {"team": "X", "site": "https://x"})
        self.assertNotIn("app_name", export_site.published_focus())
        self.assertNotIn("app_name", focus.ALL)            # focus.json no longer carries a name nothing reads
        self.assertEqual({k: v for k, v in focus.ALL.items() if k != "app_name"}, export_site.published_focus())
        with open(os.path.join(HERE, "export_site.py")) as f:
            self.assertIn('"focus": published_focus()', f.read())

    def test_no_player_tied_to_the_owner_in_tracked_files(self):
        # the example settings and the to-do list name no player (the real one lives in the untracked config.json)
        with open(os.path.join(HERE, "alerts", "config.example.json")) as f:
            example = json.load(f)
        self.assertEqual(example.get("focus_player"), "")
        with open(os.path.join(HERE, "TODO.md")) as f:
            todo = f.read()
        self.assertNotRegex(todo, r"\*\*[A-Z][a-z]+ alerts\*\*")
        self.assertNotRegex(todo, r"when she scores")


class ServiceWorkerCaches(unittest.TestCase):
    def test_only_its_own_caches_are_cleared(self):
        # other sites on thepbain.github.io share the same cache storage
        import re
        with open(os.path.join(HERE, "web", "sw.js")) as f:
            sw = f.read()
        name = re.search(r'const CACHE = "([^"]+)"', sw).group(1)
        prefix = re.search(r'k\.startsWith\("([^"]+)"\) && k !== CACHE', sw).group(1)
        self.assertTrue(name.startswith(prefix))
        self.assertNotRegex(sw, r"if \(k !== CACHE\) await caches\.delete")


class HomeScreen(unittest.TestCase):
    def test_every_icon_and_launch_screen_exists_at_its_size(self):
        # what the home-screen install reads: the manifest's icons and app.html's launch screens
        import re
        import struct
        web = os.path.join(HERE, "web")
        with open(os.path.join(web, "manifest.json")) as f:
            man = json.load(f)
        self.assertEqual(man.get("id"), "./")
        self.assertTrue(any(i.get("purpose") == "maskable" for i in man["icons"]))
        want = {i["src"]: tuple(map(int, i["sizes"].split("x"))) for i in man["icons"]}
        with open(os.path.join(web, "app.html")) as f:
            html = f.read()
        for src, dw, dh, r in re.findall(r'apple-touch-startup-image" href="([^"]+)" media="\(device-width: (\d+)px\) and '
                                         r'\(device-height: (\d+)px\) and \(-webkit-device-pixel-ratio: (\d)\)', html):
            want[src] = (int(dw) * int(r), int(dh) * int(r))
        self.assertGreaterEqual(len(want), 15)
        for src, size in want.items():
            with open(os.path.join(web, src), "rb") as f:
                head = f.read(24)
            self.assertEqual(struct.unpack(">II", head[16:24]), size, src)

    @unittest.skipUnless(os.path.exists(os.path.join(HERE, "site", "manifest.json")), "the built site isn't available")
    def test_the_built_manifest_has_the_brand_name(self):
        # what a phone installs: the built manifest (filled in by export_site.py), not the template in web/: the
        # public build's name (targets.legacy) or, after a preview build (--web-only), the preview's
        import brand
        names = {brand.load()["name"], brand.load(brand.preview_target())["name"]}
        with open(os.path.join(HERE, "site", "manifest.json")) as f:
            man = json.load(f)
        self.assertIn(man["name"], names)
        self.assertEqual((man["id"], man["start_url"], man["scope"]), ("./", "./", "./"))
        self.assertNotIn("%BRAND_", json.dumps(man))


if __name__ == "__main__":
    unittest.main(verbosity=1)
