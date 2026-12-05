#!/usr/bin/env python3
"""watch.py, the Mac's every-minute job: it watches the alert tracker wherever this copy keeps it (not a
fixed ~/rink-tracker folder), starts the health check in the background when it's due, and never lets the
health check or GitHub's watch get in the way of publishing. No network, nothing published.
    python3 test_watch.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paths    # noqa: E402
import watch    # noqa: E402


class Patch(unittest.TestCase):
    def patch(self, mod, name, value):
        saved = getattr(mod, name)
        setattr(mod, name, value)
        self.addCleanup(setattr, mod, name, saved)


class TrackerPath(Patch):
    def test_no_fixed_home_folder(self):
        with open(os.path.join(HERE, "watch.py")) as f:
            code = f.read()
        self.assertNotIn("rink-tracker", code)
        self.assertNotIn("expanduser", code)

    def test_the_family_setup_watches_the_same_files(self):
        # the live copy is ~/rink-tracker with its tracker in alerts/: the same three patterns as before
        home = "/Users/someone"
        self.patch(watch, "HERE", home + "/rink-tracker")
        self.patch(paths, "TRACKER", home + "/rink-tracker/alerts")
        old = [home + "/rink-tracker/alerts/tracker.py", home + "/rink-tracker/alerts/config.json",
               home + "/rink-tracker/alerts/feeds/*.json"]
        self.assertEqual(watch.sources()[-3:], old)

    def test_a_change_in_this_copys_tracker_settings_counts(self):
        tmp = tempfile.mkdtemp(prefix="rdl-watch-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        tracker = os.path.join(tmp, "alerts")
        os.makedirs(tracker)
        with open(os.path.join(tracker, "config.json"), "w") as f:
            f.write("{}")
        self.patch(watch, "HERE", tmp)
        self.patch(paths, "TRACKER", tracker)
        before, _ = watch.signature()
        time.sleep(0.01)
        with open(os.path.join(tracker, "config.json"), "w") as f:
            f.write('{"team_match": "x"}')
        after, _ = watch.signature()
        self.assertNotEqual(before, after)


class HealthFromTheMac(Patch):
    def setUp(self):
        sys.path.insert(0, os.path.join(HERE, "cloud"))
        import health
        self.health = health

    def test_starts_in_the_background_only_when_due(self):
        started = []
        self.patch(self.health, "mac_due", lambda: None)
        self.assertIsNone(watch.health(spawn=lambda *a, **k: started.append((a, k))))
        self.patch(self.health, "mac_due", lambda: "full")
        watch.health(spawn=lambda *a, **k: started.append((a, k)) or "proc")
        self.assertEqual(len(started), 1)
        args, kw = started[0]
        self.assertEqual(args[0][1:], [os.path.join(HERE, "cloud", "health.py"), "--mac"])
        self.assertTrue(kw.get("start_new_session"))            # its own process: never waited on

    def test_a_broken_health_check_never_stops_publishing(self):
        published = []
        self.patch(watch, "health", lambda: (_ for _ in ()).throw(RuntimeError("boom")))
        import cloudwatch
        self.patch(cloudwatch, "check", lambda notify=None: None)
        self.patch(cloudwatch, "log", lambda msg: None)
        tmp = tempfile.mkdtemp(prefix="rdl-watch-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        self.patch(watch, "STATE", os.path.join(tmp, "state.json"))
        self.patch(watch, "signature", lambda: ("new", 0.0))
        self.patch(subprocess, "run", lambda *a, **k: published.append(a) or subprocess.CompletedProcess(a, 0))
        watch.main()
        self.assertEqual(len(published), 1)
        self.assertIn("--quick", published[0][0])


class GitHubWatchRepository(Patch):
    """cloudwatch.py (GitHub's watch, run from here every minute) asks about this copy's own repository,
    never one written into the code."""

    def test_no_repository_in_the_code(self):
        with open(os.path.join(HERE, "cloudwatch.py")) as f:
            code = f.read()
        for name in ("red-dragons", "Red Dragons", "ThePBain", "Cortland", "rink-tracker"):
            self.assertNotIn(name, code)

    def test_from_this_copys_origin_or_githubs_setting(self):
        import cloudwatch
        tmp = tempfile.mkdtemp(prefix="rdl-cw-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        subprocess.run(["git", "init", "-q", tmp], check=True)
        subprocess.run(["git", "-C", tmp, "remote", "add", "origin", "git@github.com:Someone/some-site.git"], check=True)
        self.patch(cloudwatch, "HERE", tmp)
        env = {k: v for k, v in os.environ.items() if k != "GITHUB_REPOSITORY"}
        with unittest.mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(cloudwatch._repo(), "Someone/some-site")
            os.environ["GITHUB_REPOSITORY"] = "Other/repo"
            self.assertEqual(cloudwatch._repo(), "Other/repo")

    def test_no_origin_leaves_it_to_gh_in_this_copy(self):
        # no GITHUB_REPOSITORY and no GitHub origin (a tarball, a copy): gh runs in this copy's folder with
        # "-R" empty, so it uses this copy's own git remotes (and with none, fails before asking GitHub)
        import cloudwatch
        self.patch(cloudwatch, "REPO", "")
        self.patch(cloudwatch, "_gh", lambda: "/fake/gh")
        ran = []
        ok, _out = cloudwatch.gh(["run", "list", "-R", cloudwatch.REPO], run=lambda *a, **k: ran.append((a, k)) or
                                 subprocess.CompletedProcess(a[0], 0, "[]", ""))
        self.assertTrue(ok)
        self.assertEqual(ran[0][0][0], ["/fake/gh", "run", "list", "-R", ""])
        self.assertEqual(ran[0][1]["cwd"], cloudwatch.HERE)


if __name__ == "__main__":
    unittest.main()
