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
        with open(os.path.join(HERE, ".github", "workflows", "alerts.yml")) as f:
            wf = f.read()
        for s in ("VAPID_PRIVATE_KEY", "SUPABASE_SECRET_KEY"):
            self.assertNotIn(f"secrets.{s}", wf)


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
        # what a phone installs: the built manifest (filled in by export_site.py), not the template in web/
        with open(os.path.join(HERE, "design", "brand.json")) as f:
            name = json.load(f)["targets"]["legacy"]["name"]
        with open(os.path.join(HERE, "site", "manifest.json")) as f:
            man = json.load(f)
        self.assertEqual(man["name"], name)
        self.assertEqual((man["id"], man["start_url"], man["scope"]), ("./", "./", "./"))
        self.assertNotIn("%BRAND_", json.dumps(man))


if __name__ == "__main__":
    unittest.main(verbosity=1)
