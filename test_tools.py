#!/usr/bin/env python3
"""Checks for the pieces around the model: the prediction log, the site data check, the publish
comparison, the daily health message and the team pages' helpers.   python3 test_tools.py"""
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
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
    def run_health(self, checks, today_game=None):
        tmp = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(tmp, "data"))
            os.makedirs(os.path.join(tmp, "alerts"))
            shutil.copy(os.path.join(HERE, "cloud", "health.py"), os.path.join(tmp, "alerts", "health.py"))
            from datetime import datetime
            json.dump({"v": "x", "built": datetime.now().isoformat(timespec="seconds")}, open(os.path.join(tmp, "version.json"), "w"))
            json.dump({"checks": checks, "today_game": today_game}, open(os.path.join(tmp, "data", "health.json"), "w"))
            env = {k: v for k, v in os.environ.items() if k not in ("NTFY_TOPIC", "GITHUB_TOKEN")} | {"DRY_RUN": "1"}
            return subprocess.run([sys.executable, os.path.join(tmp, "alerts", "health.py")], capture_output=True, text=True, env=env).stdout
        finally:
            shutil.rmtree(tmp)

    def test_quiet_when_all_is_well(self):
        out = self.run_health([{"name": "Team ratings", "ok": True, "detail": "fine"}])
        self.assertNotIn("[would send]", out)

    def test_says_what_broke(self):
        out = self.run_health([{"name": "Missing scores", "ok": False, "detail": "9 games more than 2 days old with no score"}])
        self.assertIn("[would send] Red Dragons Live needs a look", out)
        self.assertIn("9 games", out)

    def test_game_day_message(self):
        g = {"opponent": "Utica", "start": "2026-12-04T19:00:00-05:00", "folder": "cortland"}
        out = self.run_health([{"name": "Today's game: odds", "ok": True, "detail": "ready"}], g)
        self.assertIn("Game day: Utica at 7:00 PM", out)
        self.assertNotIn("needs a look", out)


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


if __name__ == "__main__":
    unittest.main(verbosity=1)
