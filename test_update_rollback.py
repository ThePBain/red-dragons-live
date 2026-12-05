#!/usr/bin/env python3
"""A rehearsal of rolling the site back, the three ways ops/rollback-from-phone.md describes, against a fake
GitHub (bare repos in a temp folder, test_publish.py's): update.py --rollback / --release from the command
line on the Mac (by a publish's id, so a publish landing in between can't shift it, or by count), the same rollback from the cloud's layout (the "Roll back the site" workflow), and a hold
made and ended on GitHub's website (a HOLD file added to and deleted from main). No network.
    python3 test_update_rollback.py
"""
import io
import os
import contextlib
import subprocess
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paths            # noqa: E402
import update           # noqa: E402
import test_publish as tp                         # noqa: E402
from test_publish import sh, write                # noqa: E402


class Rehearsal(unittest.TestCase):
    # the fake GitHub's setup and helpers only (not test_publish.py's own tests)
    setUp, season, live, build = tp.FakeGitHub.setUp, tp.FakeGitHub.season, tp.FakeGitHub.live, tp.FakeGitHub.build

    def publishes(self, *texts):
        for t in texts:
            self.build(t)
            update.push()

    def cli(self, *args):
        """update.py's own command line (its _main), output captured."""
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["update.py", *args]), contextlib.redirect_stdout(out):
            ok = update._main()
        return ok, out.getvalue()

    def website(self, path, text=None, message="Edit on github.com"):
        """A change made on GitHub's website: a commit straight to main (text None deletes the file)."""
        web = os.path.join(self.tmp, "website")
        if not os.path.isdir(web):
            subprocess.run(["git", "clone", "-q", self.origin, web], check=True)
        sh(web, "pull", "-q")
        if text is None:
            sh(web, "rm", "-q", path)
        else:
            write(os.path.join(web, path), text)
            sh(web, "add", path)
        sh(web, "commit", "-q", "-m", message)
        sh(web, "push", "-q")

    def test_list_then_roll_back_then_release_from_the_command_line(self):
        self.publishes("two", "three")
        ok, out = self.cli("--rollback")                        # no N: a numbered list, nothing changed
        self.assertTrue(ok)
        self.assertIn("Recent publishes", out)
        self.assertIn("Site: ", out)
        self.assertEqual(self.live("gh-pages", "index.html"), "three")
        ok, _ = self.cli("--rollback", "2")
        self.assertTrue(ok)
        self.assertEqual(self.live("gh-pages", "index.html"), "first")
        self.assertTrue(self.live("main", "HOLD"))
        # --release ends the hold and runs a normal update (here: a quick one, no new build, no publish)
        with mock.patch.object(update, "export", lambda: None):
            ok, _ = self.cli("--release", "--quick", "--no-push")
        self.assertTrue(ok)
        self.assertEqual(self.live("main", "HOLD"), "")
        self.publishes("fixed")
        self.assertEqual(self.live("gh-pages", "index.html"), "fixed")

    def test_roll_back_by_id_even_if_a_publish_lands_in_between(self):
        # the phone way: list, read the id, run again; a game-day publish lands between the two runs
        self.publishes("two", "broken")
        _ok, out = self.cli("--rollback")
        good = next(line.split()[1] for line in out.splitlines() if line.strip().startswith("1 "))
        self.assertRegex(good, r"^[0-9a-f]{7,}$")
        self.publishes("still broken")                           # by count, "1" would now mean "broken"
        ok, _ = self.cli("--rollback", good)
        self.assertTrue(ok)
        self.assertEqual(self.live("gh-pages", "index.html"), "two")
        self.assertTrue(self.live("main", "HOLD"))

    def test_an_id_that_isnt_a_recent_publish_or_is_live_is_refused(self):
        self.publishes("two")
        live = sh(self.origin, "rev-parse", "--short", "gh-pages")
        for bad in (live, "deadbeef", "12345", "two; rm -rf"):
            ok, out = self.cli("--rollback", bad)
            self.assertFalse(ok, bad)
            self.assertEqual(self.live("gh-pages", "index.html"), "two")
        self.assertEqual(self.live("main", "HOLD"), "")

    def test_roll_back_from_the_cloud_layout(self):
        # the "Roll back the site" workflow: main checked out at the top, gh-pages in site/, RDL_CLOUD
        self.publishes("two", "broken")
        cloud_site = os.path.join(self.cloud, "site")
        subprocess.run(["git", "clone", "-q", "--branch", "gh-pages", self.origin, cloud_site], check=True)
        with mock.patch.multiple(update, HERE=self.cloud, SITE=cloud_site, HOLD=os.path.join(self.cloud, "HOLD")), \
                mock.patch.object(paths, "CLOUD", True):
            ok, _ = self.cli("--rollback", "1")
        self.assertTrue(ok)
        self.assertEqual(self.live("gh-pages", "index.html"), "two")
        self.assertTrue(sh(self.origin, "log", "-1", "--format=%s", "gh-pages").startswith("Roll back"))
        self.assertIn("rolled back", self.live("main", "HOLD"))
        # the Mac picks the hold up at its next sync and doesn't publish over the rollback
        update.sync()
        self.build("the Mac's next build")
        update.push()
        self.assertEqual(self.live("gh-pages", "index.html"), "two")

    def test_hold_and_release_on_githubs_website(self):
        # the phone steps: add a HOLD file on main, later delete it
        self.publishes("two")
        self.website("HOLD", "held from a phone\n", "Hold the site")
        update.sync()
        self.build("would go over the hold")
        update.push()
        self.assertEqual(self.live("gh-pages", "index.html"), "two")
        self.website("HOLD", None, "Release the site hold")
        update.sync()
        self.assertFalse(os.path.exists(os.path.join(self.mac, "HOLD")))
        self.build("after the release")
        update.push()
        self.assertEqual(self.live("gh-pages", "index.html"), "after the release")

    def test_a_publish_racing_the_hold_backs_off(self):
        # a build that started before the hold was made on the website still mustn't go up
        self.publishes("two")
        self.build("started before the hold")
        self.website("HOLD", "held from a phone\n", "Hold the site")
        sh(self.cloud_site, "pull", "-q")                       # someone else publishes, so the push must retry
        write(os.path.join(self.cloud_site, "index.html"), "cloud")
        sh(self.cloud_site, "commit", "-qam", "Site: cloud")
        sh(self.cloud_site, "push", "-q")
        update.push()
        self.assertEqual(self.live("gh-pages", "index.html"), "cloud")


if __name__ == "__main__":
    unittest.main()
