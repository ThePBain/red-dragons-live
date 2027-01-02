#!/usr/bin/env python3
"""tools/golden.py's own logic on tiny made-up files: what it hashes and normalizes, how it compares (changed,
added, removed, the JSON keys that differ, allowed paths), what it counts as the build's output, and that the
copy it builds in leaves the Mac-only files out and never changes the tree it's copied from. The real build
is never run here (it takes minutes): python3 tools/golden.py --compare does that.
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


if __name__ == "__main__":
    unittest.main()
