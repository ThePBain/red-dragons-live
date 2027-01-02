#!/usr/bin/env python3
"""tools/golden.py's own logic on tiny made-up files: what it hashes and normalizes, how it compares (changed,
added, removed, the JSON keys that differ, allowed paths, the D3W manifest and --all), what it counts as the
build's output, that the copy it builds in leaves the Mac-only files out and never changes the tree it's copied
from, and the replay's parts: the pages' cache names, the stub network, the tracked data it starts from, the
lines it may print, the URLs it requests and what its readers did, that its steps are still update.py --cloud's,
and that the committed replay fixture shows its readers ran (golden_synth.py's made pages marked as made). The real builds are never run here (the
site golden takes a minute: python3 tools/golden.py --compare; the replay is its own gate suite).
    python3 test_golden.py
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "tools"))
import golden    # noqa: E402


def j(obj):
    return json.dumps(obj, sort_keys=True).encode()


class Hashing(unittest.TestCase):
    def test_only_the_listed_values_are_normalized(self):
        a = j({"v": "abc", "built": "2026-12-04T12:00:37"})
        b = j({"v": "abc", "built": "2026-12-04T12:01:05"})
        self.assertEqual(golden.entry("site/version.json", a), golden.entry("site/version.json", b))
        c = j({"v": "abd", "built": "2026-12-04T12:00:37"})
        self.assertNotEqual(golden.entry("site/version.json", a)["sha256"], golden.entry("site/version.json", c)["sha256"])
        # the same key anywhere else is hashed as it is
        self.assertNotEqual(golden.entry("site/data/x.json", a)["sha256"], golden.entry("site/data/x.json", b)["sha256"])
        self.assertEqual(golden.normalized("site/data/x.json", a), a)
        for rel, (keys, why) in golden.NORMALIZE.items():
            self.assertTrue(keys and why, rel)

    def test_an_entry_is_the_files_hash_and_size(self):
        e = golden.entry("site/app.js", b"let x = 1;\n")
        self.assertEqual(e, {"sha256": golden.sha(b"let x = 1;\n"), "size": 11})
        self.assertNotIn("keys", golden.entry("site/broken.json", b"{not json"))

    def test_key_hashes_go_two_keys_deep(self):
        k = golden.key_hashes({"a": {"b": {"c": 1}}, "l": [1, 2]})
        self.assertEqual(sorted(k), ["a", "a/b", "l", "l/0", "l/1"])


class Comparing(unittest.TestCase):
    OLD = {"site/a.json": j({"teams": {"x": 1, "y": 2}, "n": 1}), "site/b.js": b"b", "data/c.json": j([1])}

    def test_identical_is_clean(self):
        m = golden.manifest(self.OLD)
        self.assertEqual(golden.compare(m, golden.manifest(dict(self.OLD))), ([], False))

    def test_each_file_changed_added_or_removed_and_the_keys_that_differ(self):
        new = dict(self.OLD)
        new["site/a.json"] = j({"teams": {"x": 1, "y": 3, "z": 0}, "n": 1})
        new["site/d.js"] = b"new"
        del new["data/c.json"]
        lines, failed = golden.compare(golden.manifest(self.OLD), golden.manifest(new))
        self.assertTrue(failed)
        text = "\n".join(lines)
        self.assertIn("changed  site/a.json", text)
        self.assertIn("keys: teams (changed), teams/y (changed), teams/z (added)", text)
        self.assertNotIn("n (changed)", text)
        self.assertIn("added    site/d.js  (3 bytes)", text)
        self.assertIn("removed  data/c.json", text)
        self.assertNotIn("site/b.js", text)

    def test_allowed_paths_are_listed_with_their_reason_and_dont_fail(self):
        new = dict(self.OLD, **{"site/b.js": b"b2"})
        lines, failed = golden.compare(golden.manifest(self.OLD), golden.manifest(new), [("site/*.js", "R9: new script")])
        self.assertFalse(failed)
        self.assertIn("[allowed: R9: new script]", lines[0])
        new["data/c.json"] = j([2])
        self.assertTrue(golden.compare(golden.manifest(self.OLD), golden.manifest(new), [("site/*.js", "R9")])[1])

    def test_an_allow_line_needs_a_reason(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        p = os.path.join(tmp, "allow.txt")
        with open(p, "w") as f:
            f.write("# a comment\n\nsite/alerts/config.json   # R0: team_id published\n")
        self.assertEqual(golden.load_allow(p), [("site/alerts/config.json", "R0: team_id published")])
        with open(p, "a") as f:
            f.write("site/data/*.json\n")
        with self.assertRaises(SystemExit) as e:
            golden.load_allow(p)
        self.assertIn("no reason", str(e.exception))

    def test_a_file_with_too_many_keys_keeps_only_its_top_level(self):
        big = {"players": [{"n": i} for i in range(golden.KEY_CAP)], "updated": "x"}
        e = golden.entry("site/data/players.json", j(big))
        self.assertTrue(e["keys_cut"])
        self.assertEqual(sorted(e["keys"]), ["players", "updated"])
        small = golden.entry("site/data/players.json", j({"players": [{"n": 1}], "updated": "y"}))
        self.assertEqual(golden.differing_keys(e, small), ["players (changed)", "updated (changed)"])

    def test_many_differing_keys_are_cut_short(self):
        a = golden.entry("x.json", j({str(i): i for i in range(9)}))
        b = golden.entry("x.json", j({str(i): i + 1 for i in range(9)}))
        self.assertEqual(golden.differing_keys(a, b)[-1], "... 4 more")


class Building(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.tree = os.path.join(self.tmp, "tree")
        for rel, text in (("export_site.py", "x"), ("data/ratings.json", "{}"), ("data/cache/page.html", "p"),
                          ("site/index.html", "old"), ("alerts/config.json", '{"ntfy_topic": "private"}'),
                          ("alerts/tracker.py", "t"), ("update.log", "log"), (".git", "gitdir: /elsewhere/.git/worktrees/x")):
            p = os.path.join(self.tree, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(text)

    def test_the_copy_leaves_out_the_macs_own_files_and_the_tree_is_untouched(self):
        before = golden.snapshot(self.tree)
        dst = os.path.join(self.tmp, "copy")
        golden.copy_tree(self.tree, dst)
        got = set(golden.snapshot(dst))
        self.assertEqual(got, {"export_site.py", "data/ratings.json", "data/cache/page.html", "alerts/tracker.py"})
        self.assertEqual(golden.snapshot(self.tree), before)
        self.assertEqual(golden.snapshot(dst)["data/ratings.json"][1], before["data/ratings.json"][1])   # times kept

    def test_the_output_is_what_the_build_wrote_not_its_caches(self):
        before = golden.snapshot(self.tree)
        for rel in ("data/ratings.json", "data/new.json", "data/cache/page2.html", "__pycache__/x.pyc", "tools/__pycache__/y.pyc"):
            p = os.path.join(self.tree, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write("written by the build, longer than before")
        self.assertEqual(golden.written(before, golden.snapshot(self.tree)), ["data/new.json", "data/ratings.json"])

    def test_the_build_runs_offline_at_the_fixed_moment(self):
        env = golden.build_env(self.tree)
        self.assertEqual(env["RDL_TEST_OFFLINE"], "1")
        self.assertEqual(env["PYTHONHASHSEED"], "0")
        self.assertEqual(env["TZ"], golden.TZ)
        self.assertEqual(env["PYTHONPATH"], os.path.join(self.tree, "testenv"))
        self.assertEqual(env["RDL_TRACKER_DIR"], os.path.join(self.tree, "alerts"))
        for k in golden.ENV_DROP:
            self.assertNotIn(k, env)
        import datetime
        self.assertEqual(datetime.datetime.fromisoformat(golden.CLOCK).timestamp(), golden.EPOCH)
        self.assertIn("time.sleep = lambda s: None", golden.CHILD)
        self.assertIn("fakeclock.fake_now(epoch)", golden.CHILD)

    def test_record_then_compare_through_main(self):
        files = {"site/version.json": j({"v": "1", "built": "a"}), "data/ratings.json": j({"teams": {"x": 1}})}
        info = {"clock": golden.CLOCK, "tz": golden.TZ, "python": "3.9.6", "cache": "c", "tree_head": "abc"}
        saved = golden.build
        self.addCleanup(setattr, golden, "build", saved)
        golden.build = lambda tree, keep=None: (dict(files), dict(info))
        fixture = os.path.join(self.tmp, "golden", "d3w.json")

        def run(*args):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = golden.main(list(args) + ["--fixture", fixture, "--tree", self.tree])
            return code, buf.getvalue()
        with self.assertRaises(SystemExit):
            run("--compare")                                   # nothing recorded yet
        self.assertEqual(run("--record")[0], 0)
        with open(fixture) as f:
            doc = json.load(f)
        self.assertEqual(set(doc["files"]), set(files))
        self.assertIn("site/version.json", doc["normalized"])
        with open(fixture) as f:                               # one line per file: a re-record diffs by file
            lines = f.read().split('"files": {\n', 1)[1].splitlines()
        self.assertEqual([x.split('"')[1] for x in lines if x.startswith('  "')], sorted(files))
        code, out = run("--compare")
        self.assertEqual(code, 0, out)
        self.assertIn("golden: identical", out)
        files["site/version.json"] = j({"v": "1", "built": "b"})   # only the build time: still identical
        self.assertEqual(run("--compare")[0], 0)
        files["data/ratings.json"] = j({"teams": {"x": 2}})
        info["cache"] = "other"
        code, out = run("--compare")
        self.assertEqual(code, 1)
        self.assertIn("changed  data/ratings.json", out)
        self.assertIn("keys: teams (changed), teams/x (changed)", out)
        self.assertIn("data/cache isn't what it was", out)
        self.assertIn("1 changed, 0 added, 0 removed; DIFFERENT", out)
        allow = os.path.join(self.tmp, "allow.txt")
        with open(allow, "w") as f:
            f.write("data/ratings.json  # a new fit on purpose\n")
        code, out = run("--compare", "--allow", allow)
        self.assertEqual(code, 0, out)
        self.assertIn("only allowed differences", out)


class Manifest(unittest.TestCase):
    def test_the_d3w_manifest(self):
        inside = ["data/ratings.json", "data/pbp/abc.json", "data/pbp-2024-25/x.json", "data/schedules/2026-27.json",
                  "data/ncaa-fixtures/2025-26.json", "sheets/2026-12-01-williams.json", "registry/d3-womens-hockey/teams.json",
                  "site/data/season.json", "site/data/teams/cortland.json", "site/data/conferences/sunyac.json",
                  "site/data/matters/williams.json", "site/data/games/4840978.json"]
        outside = ["site/index.html", "site/version.json", "site/sw.js", "site/app.js", "site/fonts/barlow-400.woff2",
                   "site/alerts/config.json", "site/data/d3-mens-hockey/teams.json", "site/data/d3-mens-hockey/teams/x.json",
                   "data/leagues/d3-mens-hockey/ratings.json", "data/cache/schedule.html", "data/supabase/score_events.json",
                   "registry/d3-mens-hockey/teams.json", "data", "sheets",
                   "site/data/leagues.json", "site/data/today.json"]      # the league index: every league's (R1c)
        for rel in inside:
            self.assertTrue(golden.in_manifest(rel), rel)
        for rel in outside:
            self.assertFalse(golden.in_manifest(rel), rel)

    def test_play_by_play_files_keep_no_keys(self):
        self.assertNotIn("keys", golden.entry("data/pbp/abc.json", j({"Plays": [1]})))
        self.assertNotIn("keys", golden.entry("data/pbp-2024-25/abc.json", j({"Plays": [1]})))
        self.assertIn("keys", golden.entry("data/predlog.json", j({"Plays": [1]})))
        # one side without keys: the change is listed, with no made-up "added" keys
        a, b = golden.entry("data/pbp/x.json", j({"a": 1})), golden.entry("data/x.json", j({"a": 2}))
        lines, failed = golden.compare({"data/x.json": a}, {"data/x.json": b})
        self.assertTrue(failed)
        self.assertEqual(len(lines), 1)

    def test_outputs_hold_the_manifest_whether_written_or_not(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        root, out = os.path.join(tmp, "tree"), os.path.join(tmp, "site")
        for rel in ("data/ratings.json", "data/pbp/a.json", "data/cache/p.html", "web/app.js", "notes.txt"):
            os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
            with open(os.path.join(root, rel), "w") as f:
                f.write("x")
        os.makedirs(os.path.join(out, "data"))
        with open(os.path.join(out, "data", "season.json"), "w") as f:
            f.write("{}")
        before = golden.snapshot(root)
        with open(os.path.join(root, "notes.txt"), "w") as f:
            f.write("written by the build")
        self.assertEqual(sorted(golden.outputs(root, out, before)),
                         ["data/pbp/a.json", "data/ratings.json", "notes.txt", "site/data/season.json"])


class Replay(unittest.TestCase):
    SCHED = ("/sports/womens-ice-hockey/schedule/{s}", "/sports/whockey/schedule/{s}", "/sports/womens-hockey/schedule/{s}")
    ROSTER = ("/sports/womens-ice-hockey/roster", "/sports/whockey/roster", "/sports/womens-hockey/roster")

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def write(self, rel, data):
        p = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def test_cache_names_are_netcaches(self):
        names = lambda u: golden.cache_names(u, self.SCHED, self.ROSTER)
        self.assertEqual(names("https://www.hwsathletics.com/sports/womens-ice-hockey/schedule/2026-27"),
                         ["sched-httpswwwhwsathleticscom-2026-27-0.html"])
        self.assertEqual(names("https://oswegolakers.com/sports/whockey/schedule/2026-2027"),
                         ["sched-httpsoswegolakerscom-2026-2027-1.html"])
        self.assertEqual(names("https://athletics.elmira.edu/sports/womens-hockey/roster"),
                         ["roster-httpsathleticselmiraedu-2.html"])
        self.assertEqual(names("https://www.ncaa.com/scoreboard/icehockey-women/d3/2026/12/03/all-conf"),
                         ["ncaa-sb-2026-12-03.html"])
        for u in ("https://x.com/sports/womens-ice-hockey/stats/2026-27/y/boxscore/1", "https://x.com/sports/whockey/schedule/",
                  "https://aggregation-service.sidearmsports.com/services/games.ashx?x=1", "not a url"):
            self.assertEqual(names(u), [], u)

    def test_the_stub_answers_from_the_corpus_and_nothing_else(self):
        import gzip
        import urllib.error
        import urllib.request
        page = "<li>Café</li>".encode()
        stub = golden.Stub({"https://a.edu/s": self.write("http/pages/a.gz", gzip.compress(page, mtime=0)),
                            "https://b.edu/s": self.write("http/pages/b.html", page)})
        saved = urllib.request.OpenerDirector.open
        self.addCleanup(setattr, urllib.request.OpenerDirector, "open", saved)
        stub.install()
        with urllib.request.urlopen(urllib.request.Request("https://a.edu/s", headers={"User-Agent": "x"}), timeout=5) as r:
            self.assertEqual(r.read(), page)
        self.assertEqual(urllib.request.build_opener().open("https://b.edu/s").read(), page)   # any opener
        with self.assertRaises(urllib.error.URLError) as e:
            urllib.request.urlopen("https://c.edu/s")
        self.assertRegex(str(e.exception), golden.WATCH)             # says offline, as the expected lines do
        self.assertEqual(stub.requests, [["https://a.edu/s", True], ["https://b.edu/s", True], ["https://c.edu/s", False]])

    def test_discovering_finds_pages_in_data_cache(self):
        cache = os.path.join(self.tmp, "cache")
        self.write("cache/sched-httpsaedu-2026-27-0.html", b"schedule")
        self.write("cache/schedule-b.html", b"b's schedule")
        self.write("cache/team-sites.json", b"{}")
        stub = golden.Stub({}, cache, lambda u: golden.cache_names(u, self.SCHED, self.ROSTER))
        self.assertEqual(stub.body("https://a.edu/sports/womens-ice-hockey/schedule/2026-27"), b"schedule")
        self.assertIsNone(stub.body("https://b.edu/sports/womens-ice-hockey/schedule/2026-27"))
        stub.current.append("schedule-b.html")            # asked for inside netcache.cached("schedule-b.html", ...)
        self.assertEqual(stub.body("https://b.edu/sports/womens-ice-hockey/schedule/2026-27"), b"b's schedule")
        stub.current[-1] = "team-sites.json"              # a processed value, never a page
        self.assertIsNone(stub.body("https://c.edu/x"))
        self.assertEqual(stub.found, {"https://a.edu/sports/womens-ice-hockey/schedule/2026-27": "sched-httpsaedu-2026-27-0.html",
                                      "https://b.edu/sports/womens-ice-hockey/schedule/2026-27": "schedule-b.html"})

    def test_the_lines_it_may_print(self):
        text = ("2026-12-04 12:00:03 sheets failed: <urlopen error offline replay>\n12 new box scores\n"
                "  x: schedule unavailable (skipped)\n2026-12-04 12:00:09 sheets failed: <urlopen error offline replay>\n"
                "  OFFLINE? using the copy\n  y: unreadable box score\n")
        got = golden.watched(text)
        self.assertEqual(got, ["sheets failed: <urlopen error offline replay>", "  x: schedule unavailable (skipped)",
                               "  OFFLINE? using the copy", "  y: unreadable box score"])
        self.assertEqual(golden.check_lines(got, got), ([], False))
        out, bad = golden.check_lines(got[:2], got)
        self.assertTrue(bad)
        self.assertIn("  unexpected:   OFFLINE? using the copy", out)
        out, bad = golden.check_lines(got, got[:1])            # no longer printed: what it reads changed, a failure
        self.assertTrue(bad)
        self.assertEqual(out, ["  no longer printed:   x: schedule unavailable (skipped)",
                               "  no longer printed:   OFFLINE? using the copy", "  no longer printed:   y: unreadable box score"])

    def test_what_the_readers_did(self):
        text = ("2026-12-04 12:00:00 stat sheets: 1 fetched\n4 new box scores, 540 cached, shots filled in for 1\n"
                "4 converted, 0 failed, 309 cached\n")
        sb = {"listing": True, "games": [{"listed": True, "rec": "a"}, {"listed": False, "rec": "b"}, {"listed": True, "rec": None}],
              "prev": {"listing": False, "games": []}, "next": {"listing": True, "games": [{"listed": True, "rec": "c"}]}}
        reads = golden.replay_reads(text, {"site/data/scoreboard.json": j(sb)})
        self.assertEqual(reads, {"sheets_fetched": 1, "new_box_scores": 4, "shots_filled": 1, "pbp_converted": 4, "pbp_failed": 0,
                                 "listing_days": 2, "listed_joined": 2})
        self.assertEqual(golden.floor_failures(reads), [])
        offline = golden.replay_reads("sheets failed: offline\n0 new box scores, 540 cached\n0 converted, 7 failed, 309 cached\n", {})
        self.assertEqual(offline["shots_filled"], 0)                # the crawl prints it only when it's above 0
        self.assertIsNone(offline["sheets_fetched"])
        bad = golden.floor_failures(offline)
        self.assertEqual([x.split(" ")[0] for x in bad], list(golden.READ_FLOOR))
        self.assertEqual(golden.check_reads(reads, reads), ([], False))
        out, failed = golden.check_reads(reads, dict(reads, pbp_converted=3))
        self.assertTrue(failed)
        self.assertIn("  reads: pbp_converted 4 -> 3", out[0])

    def test_the_requests_must_be_the_recorded_ones(self):
        old = {"asked": ["https://a", "https://b", "https://c"], "not_answered": ["https://c"]}
        self.assertEqual(golden.check_requests(old, dict(old)), ([], False))
        out, bad = golden.check_requests(old, {"asked": ["https://a", "https://c", "https://d"], "not_answered": ["https://a"]})
        self.assertTrue(bad)
        self.assertEqual(out, ["  newly requested: https://d", "  no longer requested: https://b", "  now answered: https://c",
                               "  no longer answered: https://a"])
        out, bad = golden.check_requests({"not_answered": []}, old)   # a fixture from before the list: re-record it
        self.assertTrue(bad)

    def test_the_replay_starts_from_data0_with_no_cache(self):
        import subprocess
        tree = os.path.join(self.tmp, "tree")
        for rel in ("export_site.py", "data/ratings.json", "data/boxscores.json", "data/cache/p.html", "sheets/a.json", "web/app.js"):
            self.write("tree/" + rel, b"tree")
        subprocess.run(["git", "init", "-q", tree], check=True)
        subprocess.run(["git", "-C", tree, "add", "export_site.py", "data/ratings.json", "sheets/a.json", "web/app.js"], check=True)
        data0 = os.path.join(self.tmp, "data0")
        self.write("data0/data/ratings.json", b"data0")
        self.write("data0/sheets/b.json", b"data0")
        root = os.path.join(self.tmp, "copy")
        golden.replay_tree(tree, root, data0)
        self.assertEqual(sorted(golden.snapshot(root)), ["data/ratings.json", "export_site.py", "sheets/b.json", "web/app.js"])
        with open(os.path.join(root, "data", "ratings.json")) as f:
            self.assertEqual(f.read(), "data0")
        shutil.rmtree(root)
        golden.replay_tree(tree, root)                       # discovering: the tree's tracked data only
        self.assertEqual(sorted(golden.snapshot(root)), ["data/ratings.json", "export_site.py", "sheets/a.json", "web/app.js"])
        self.assertTrue(os.path.exists(os.path.join(tree, "data", "cache", "p.html")))     # the tree is untouched

    def test_trace_notes_what_the_build_reads(self):
        import subprocess
        import sys
        root = os.path.join(self.tmp, "tree")
        for rel in ("data/a.json", "data/pbp/x.json", "sheets/s.json", "web/app.js"):
            self.write("tree/" + rel, b"{}")
        code = ("import json, os, sys; sys.path.insert(0, sys.argv[1]); import golden; t, l = set(), set(); "
                "golden.trace(sys.argv[2], ('data', 'sheets'), t, l); os.chdir(sys.argv[2]); open('data/a.json').read(); "
                "os.path.exists('sheets/none.json'); os.listdir('data/pbp'); open('web/app.js').read(); "
                "print(json.dumps([sorted(t), sorted(l)]))")
        r = subprocess.run([sys.executable, "-c", code, os.path.join(HERE, "tools"), root], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [["data/a.json", "sheets/none.json"], ["data/pbp"]])

    def test_coverage_by_kind(self):
        c = golden.coverage({"https://a.edu/sports/whockey/schedule/2026-27": 1},
                            ["https://a.edu/sports/w/stats/2026-27/x/boxscore/1", "https://www.ncaa.com/scoreboard/icehockey-women/d3/2027/01/01/all-conf",
                             "https://aggregation-service.sidearmsports.com/services/games.ashx?a=1", "https://elsewhere.org/"])
        self.assertEqual(c["recorded"], {"schedule page": 1})
        self.assertEqual(c["not_recorded"], {"box score": 1, "NCAA.com day": 1, "Sidearm game list": 1, "other": 1})
        self.assertEqual(c["synthetic"], {})
        self.assertIn("parse_box", c["note"])
        c = golden.coverage({}, [], synthetic=["https://a.edu/sports/w/stats/2026-27/x/boxscore/1"])
        self.assertEqual(c["synthetic"], {"box score": 1})

    def test_the_steps_are_update_pys_cloud_steps(self):
        import ast
        with open(os.path.join(HERE, "update.py")) as f:
            src = f.read()
        tree = ast.parse(src)
        fns = {n.name: ast.get_source_segment(src, n) for n in tree.body if isinstance(n, ast.FunctionDef)}
        for name in golden.REPLAY_STEPS:
            self.assertIn(name, fns)
            self.assertIn(f'step("{name}", {name})', fns["_main"])     # a step update.py --cloud runs
        for call in ("boxscore.backfill(", "R.crawl(", "R.cmd_fit()", "pbp.main()", "export_site.build("):
            self.assertTrue(any(call in fns[n] for n in golden.REPLAY_STEPS), call)
        self.assertIn("netcache.REFRESH = not a.quick", fns["_main"])          # a --cloud run fetches every page
        self.assertIn("netcache.REFRESH = True", inspect_source(golden.replay_child))
        self.assertIn("time.sleep = lambda s: None", golden.REPLAY_CHILD)
        self.assertIn("fakeclock.fake_now(epoch)", golden.REPLAY_CHILD)

    def test_record_then_compare_a_replay_through_main(self):
        files = {"site/data/season.json": j({"games": 1}), "site/app.js": b"x", "data/ratings.json": j({"teams": {"x": 1}})}
        info = {"clock": golden.CLOCK, "tz": golden.TZ, "python": "3.9.6", "corpus": "c", "data0": "d", "tree_head": "abc"}
        reads = {"sheets_fetched": 1, "new_box_scores": 2, "shots_filled": 1, "pbp_converted": 2, "pbp_failed": 0,
                 "listing_days": 3, "listed_joined": 4}
        report = {"requests": [["https://a", True], ["https://b", False], ["https://b", False]], "failed": ["sheets"],
                  "lines": ["sheets failed: offline replay"], "reads": dict(reads, sheets_fetched=None)}
        saved = golden.replay_build
        self.addCleanup(setattr, golden, "replay_build", saved)
        golden.replay_build = lambda tree, fixture, keep=None: (dict(files), dict(info), json.loads(json.dumps(report)))
        fixture = os.path.join(self.tmp, "golden", "d3w-replay.json")

        def run(*args):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = golden.main(["--replay"] + list(args) + ["--fixture", fixture, "--tree", self.tmp])
            return code, buf.getvalue()
        with self.assertRaises(SystemExit) as e:                 # a reader that didn't run: not recorded
            run("--record")
        self.assertIn("sheets_fetched = None", str(e.exception))
        self.assertFalse(os.path.exists(fixture))
        report["reads"] = dict(reads)
        self.assertEqual(run("--record")[0], 0)
        with open(fixture) as f:
            doc = json.load(f)
        self.assertEqual(doc["expected_lines"], report["lines"])
        self.assertEqual(doc["failed_steps"], ["sheets"])
        self.assertEqual(doc["reads"], reads)
        self.assertEqual(doc["requests"], {"total": 3, "urls": 2, "answered": 1, "asked": ["https://a", "https://b"],
                                           "not_answered": ["https://b"]})
        code, out = run("--compare")
        self.assertEqual(code, 0, out)
        files["site/app.js"] = b"y"                              # not in the manifest: only --all sees it
        self.assertEqual(run("--compare")[0], 0)
        code, out = run("--compare", "--all")
        self.assertEqual(code, 1)
        self.assertIn("changed  site/app.js", out)
        files["site/app.js"] = b"x"
        report["lines"] = report["lines"] + ["  x: unreadable box score, skipped"]
        code, out = run("--compare")
        self.assertEqual(code, 1)
        self.assertIn("unexpected:   x: unreadable box score, skipped", out)
        report["lines"], report["failed"] = ["sheets failed: offline replay"], []
        code, out = run("--compare")
        self.assertEqual(code, 1)
        self.assertIn("steps that failed: []", out)
        report["failed"] = ["sheets"]
        report["lines"] = []                                       # an expected line no longer printed
        code, out = run("--compare")
        self.assertEqual(code, 1)
        self.assertIn("no longer printed: sheets failed: offline replay", out)
        report["lines"] = ["sheets failed: offline replay"]
        report["requests"] = [["https://a", True]]                 # the crawl stopped asking for a page
        code, out = run("--compare")
        self.assertEqual(code, 1)
        self.assertIn("no longer requested: https://b", out)
        report["requests"] = [["https://a", True], ["https://b", False]]
        report["reads"] = dict(reads, new_box_scores=0)           # the same files, but a reader read nothing
        code, out = run("--compare")
        self.assertEqual(code, 1)
        self.assertIn("reader didn't run: new_box_scores = 0", out)
        report["reads"] = dict(reads)
        self.assertEqual(run("--compare")[0], 0)
        del files["site/data/season.json"]                        # a D3W path that disappears
        code, out = run("--compare")
        self.assertEqual(code, 1)
        self.assertIn("removed  site/data/season.json", out)


class ReplayFixture(unittest.TestCase):
    """The committed replay fixture and corpus: the readers ran (no step failed, READ_FLOOR above 0), and every
    made page is marked as made and says so."""
    FIXTURE = golden.REPLAY_FIXTURE

    def test_the_replay_ran_the_readers(self):
        with open(self.FIXTURE) as f:
            doc = json.load(f)
        self.assertEqual(doc["failed_steps"], [])
        self.assertEqual(golden.floor_failures(doc["reads"]), [])
        self.assertFalse([x for x in doc["expected_lines"] if x.startswith("sheets failed") or "Sidearm's list" in x])
        self.assertIn("asked", doc["requests"])

    def test_the_made_pages_are_marked(self):
        import gzip
        corpus, _ = golden.corpus_paths(self.FIXTURE)
        with open(os.path.join(corpus, "index.json")) as f:
            index = json.load(f)
        with open(os.path.join(corpus, "synthetic.json")) as f:
            made = json.load(f)["pages"]
        flagged = {u for u, e in index["responses"].items() if e.get("synthetic")}
        self.assertEqual(flagged, set(made))
        for url in flagged:
            with open(os.path.join(corpus, index["responses"][url]["file"]), "rb") as f:
                body = gzip.decompress(f.read()).decode()
            if "/boxscore/" in url:
                self.assertIn("SYNTHETIC: made by tools/golden_synth.py", body, url)
            else:
                self.assertTrue(json.loads(body)["data"], url)
        kinds = {golden.coverage({}, [], [u])["synthetic"].popitem()[0] for u in flagged}
        self.assertEqual(kinds, {"box score", "Sidearm game list"})

    def test_a_made_box_score_reads_back_as_its_game(self):
        import golden_synth
        _, data0 = golden.corpus_paths(self.FIXTURE)
        key = golden_synth.BACKFILL[0]
        with open(os.path.join(data0, "data", "pbp", golden_synth.pbp_name(key))) as f:
            feed = json.load(f)
        with open(os.path.join(data0, "data", "boxscores.json")) as f:
            record = json.load(f)["games"][key]
        sys.path.insert(0, HERE)
        page = golden_synth.render_box(feed, record, "test")
        self.assertEqual(golden_synth.roundtrip(page, feed, record), [])


def inspect_source(fn):
    import inspect
    return inspect.getsource(fn)


if __name__ == "__main__":
    unittest.main()
