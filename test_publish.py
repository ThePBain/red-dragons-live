#!/usr/bin/env python3
"""The publishing steps of update.py, run against a fake GitHub: a bare repo in a temp folder with a
main branch (code + data) and a gh-pages branch (the site), cloned the way the Mac has them, plus a
second clone standing in for the cloud job. Nothing here touches the real repo or the network.
    python3 test_publish.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paths    # noqa: E402
import test     # noqa: E402
import update   # noqa: E402

FAKE_TOPIC = "fake-topic-for-tests-7f3a"


def sh(cwd, *a, check=True):
    r = subprocess.run(["git", "-C", cwd, *a], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise AssertionError(f"git {' '.join(a)} in {cwd}: {r.stderr}")
    return r.stdout.strip()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


class FakeGitHub(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rdl-publish-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@example.invalid", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        old = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v) for k, v in old.items()])

        self.origin = os.path.join(self.tmp, "origin.git")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.origin], check=True)
        seed = os.path.join(self.tmp, "seed")
        subprocess.run(["git", "init", "-q", "-b", "main", seed], check=True)
        write(os.path.join(seed, "code.py"), "x = 1\n")
        write(os.path.join(seed, ".gitignore"), "site/\ngames/*/shifts-*.json\n.backup-state.json\nupdate.log\n")
        write(os.path.join(seed, "data", "predictions.json"), json.dumps({"a": {"at": "1"}}))
        sh(seed, "add", "-A")
        sh(seed, "commit", "-q", "-m", "start")
        sh(seed, "remote", "add", "origin", self.origin)
        sh(seed, "push", "-q", "origin", "main")
        sh(seed, "checkout", "-q", "--orphan", "gh-pages")
        sh(seed, "rm", "-rq", "--cached", ".")
        for f in ("code.py", ".gitignore"):
            os.remove(os.path.join(seed, f))
        shutil.rmtree(os.path.join(seed, "data"))
        self.season(seed, "2026-12-01", 100, "first")
        sh(seed, "add", "-A")
        sh(seed, "commit", "-q", "-m", "Site: first")
        sh(seed, "push", "-q", "origin", "gh-pages")

        # the Mac: main checked out, the site (gh-pages) in site/
        self.mac = os.path.join(self.tmp, "mac")
        subprocess.run(["git", "clone", "-q", self.origin, self.mac], check=True)
        self.site = os.path.join(self.mac, "site")
        subprocess.run(["git", "clone", "-q", "--branch", "gh-pages", self.origin, self.site], check=True)
        # the cloud job's copies
        self.cloud = os.path.join(self.tmp, "cloud")
        subprocess.run(["git", "clone", "-q", self.origin, self.cloud], check=True)
        self.cloud_site = os.path.join(self.tmp, "cloud-site")
        subprocess.run(["git", "clone", "-q", "--branch", "gh-pages", self.origin, self.cloud_site], check=True)
        # alerts settings with a (fake) topic, for the secret scan
        self.tracker = os.path.join(self.tmp, "tracker")
        write(os.path.join(self.tracker, "config.json"), json.dumps({"ntfy_topic": FAKE_TOPIC}))

        self.sent = []
        patches = {(update, "HERE"): self.mac, (update, "SITE"): self.site, (update, "HOLD"): os.path.join(self.mac, "HOLD"),
                   (update, "LOG"): os.path.join(self.tmp, "update.log"), (update, "BACKUP_STATE"): os.path.join(self.tmp, "state.json"), (update, "OFFSITE"): os.path.join(self.tmp, "icloud", "backups"),
                   (update, "notify"): lambda title, msg: self.sent.append(title), (update, "notable_changes"): lambda: None,
                   (paths, "TRACKER"): self.tracker, (paths, "CLOUD"): False,
                   (test, "run"): lambda quick=False, strict=False: True}
        for (mod, name), value in patches.items():
            saved = getattr(mod, name)
            setattr(mod, name, value)
            self.addCleanup(setattr, mod, name, saved)
        update.FAILED.clear()

    # ---- helpers
    def season(self, repo, updated, games, text):
        write(os.path.join(repo, "data", "season.json"), json.dumps({"ratings": {"updated": updated, "games": games}}))
        write(os.path.join(repo, "index.html"), text)

    def live(self, branch, path):
        return subprocess.run(["git", "--git-dir", self.origin, "show", f"{branch}:{path}"], capture_output=True, text=True).stdout

    def build(self, text, updated="2026-12-02", games=110):
        self.season(self.site, updated, games, text)

    # ---- publishing
    def test_publish_puts_the_build_on_github(self):
        self.build("second")
        update.push()
        self.assertEqual(self.live("gh-pages", "index.html"), "second")

    def test_nothing_to_publish(self):
        update.push()
        self.assertEqual(sh(self.origin, "rev-list", "--count", "gh-pages"), "1")

    def test_someone_else_published_first(self):
        # the cloud publishes while the Mac is building: the Mac's build goes on top, the cloud's commit stays in history
        self.season(self.cloud_site, "2026-12-01", 100, "cloud build")
        sh(self.cloud_site, "commit", "-qam", "Site: cloud")
        sh(self.cloud_site, "push", "-q")
        self.build("mac build")
        update.push()
        self.assertEqual(self.live("gh-pages", "index.html"), "mac build")
        self.assertIn("Site: cloud", sh(self.origin, "log", "--format=%s", "gh-pages"))

    def test_never_over_newer_ratings(self):
        # the cloud published newer ratings during the Mac's build: the Mac's older build must not go over them
        self.season(self.cloud_site, "2026-12-03", 120, "cloud, newer ratings")
        sh(self.cloud_site, "commit", "-qam", "Site: cloud")
        sh(self.cloud_site, "push", "-q")
        self.build("mac, older ratings", updated="2026-12-02", games=110)
        with self.assertRaises(RuntimeError):
            update.push()
        self.assertEqual(self.live("gh-pages", "index.html"), "cloud, newer ratings")

    def test_hold_stops_publishing(self):
        write(os.path.join(self.mac, "HOLD"), "testing\n")
        self.build("should not go up")
        update.push()
        self.assertEqual(self.live("gh-pages", "index.html"), "first")

    # ---- rollback and hold
    def test_rollback_puts_the_old_site_back_and_holds_it(self):
        for text in ("two", "three"):
            self.build(text)
            update.push()
        self.assertTrue(update.rollback(2))
        self.assertEqual(self.live("gh-pages", "index.html"), "first")
        self.assertTrue(sh(self.origin, "log", "-1", "--format=%s", "gh-pages").startswith("Roll back"))
        self.assertIn("rolled back", self.live("main", "HOLD"))           # the cloud sees the hold
        self.build("after the rollback")
        update.push()                                                     # held: not published
        self.assertEqual(self.live("gh-pages", "index.html"), "first")
        self.assertTrue(update._hold(False))
        self.assertEqual(self.live("main", "HOLD"), "")
        update.push()
        self.assertEqual(self.live("gh-pages", "index.html"), "after the rollback")

    def test_rollback_that_cant_share_its_hold_fails_loudly(self):
        self.build("two")
        update.push()
        sh(self.mac, "remote", "set-url", "origin", os.path.join(self.tmp, "nowhere.git"))
        self.assertFalse(update.rollback(1))
        log = open(os.path.join(self.tmp, "update.log")).read()
        self.assertIn("COULDN'T SHARE THE HOLD", log)

    # ---- bringing in the cloud's commits
    def cloud_data(self, entries):
        p = os.path.join(self.cloud, "data", "predictions.json")
        d = json.load(open(p))
        d.update(entries)
        write(p, json.dumps(d))
        sh(self.cloud, "commit", "-qam", "Cloud update")
        sh(self.cloud, "push", "-q")

    def test_sync_after_a_merged_branch(self):
        # a branch merged by hand and not pushed yet, while the cloud pushed data: merge, don't replay the branch
        # (both sides changed code.py and the merge settled it by hand: a rebase replays each commit and
        # stops on that old conflict again, which is what stopped two publishes on Dec 2)
        sh(self.mac, "checkout", "-q", "-b", "next")
        write(os.path.join(self.mac, "code.py"), "x = 'branch'\n")
        sh(self.mac, "commit", "-qam", "branch work")
        sh(self.mac, "checkout", "-q", "main")
        write(os.path.join(self.mac, "code.py"), "x = 'main'\n")
        sh(self.mac, "commit", "-qam", "main work")
        sh(self.mac, "merge", "-q", "--no-edit", "next", check=False)          # conflicts in code.py
        write(os.path.join(self.mac, "code.py"), "x = 2\n")                   # settled by hand
        sh(self.mac, "commit", "-qam", "Merge branch 'next'")
        self.cloud_data({"b": {"at": "2"}})
        g = lambda r, *a: subprocess.run(["git", "-C", r, *a], capture_output=True, text=True)
        self.assertTrue(update.pull(g, self.mac))
        self.assertFalse(os.path.isdir(os.path.join(self.mac, ".git", "rebase-merge")))
        self.assertEqual(open(os.path.join(self.mac, "code.py")).read(), "x = 2\n")
        self.assertIn("b", json.load(open(os.path.join(self.mac, "data", "predictions.json"))))
        sh(self.mac, "push", "-q", "origin", "main")

    def test_data_conflicts_in_a_merge_keep_both_sides(self):
        sh(self.mac, "checkout", "-q", "-b", "next")
        write(os.path.join(self.mac, "code.py"), "x = 3\n")
        sh(self.mac, "commit", "-qam", "branch work")
        sh(self.mac, "checkout", "-q", "main")
        write(os.path.join(self.mac, "data", "predictions.json"), json.dumps({"a": {"at": "1"}, "mac": {"at": "5"}}))
        sh(self.mac, "commit", "-qam", "Mac data")
        sh(self.mac, "merge", "-q", "--no-ff", "--no-edit", "next")
        self.cloud_data({"cloud": {"at": "6"}})
        g = lambda r, *a: subprocess.run(["git", "-C", r, *a], capture_output=True, text=True)
        self.assertTrue(update.pull(g, self.mac))
        d = json.load(open(os.path.join(self.mac, "data", "predictions.json")))
        self.assertEqual(set(d), {"a", "mac", "cloud"})

    def test_code_conflict_stops(self):
        write(os.path.join(self.cloud, "code.py"), "x = 'cloud'\n")
        sh(self.cloud, "commit", "-qam", "cloud code")
        sh(self.cloud, "push", "-q")
        write(os.path.join(self.mac, "code.py"), "x = 'mac'\n")
        sh(self.mac, "commit", "-qam", "mac code")
        g = lambda r, *a: subprocess.run(["git", "-C", r, *a], capture_output=True, text=True)
        with self.assertRaises(update.CodeConflict):
            update.pull(g, self.mac)
        self.assertFalse(os.path.isdir(os.path.join(self.mac, ".git", "rebase-merge")))   # never left mid-rebase

    # ---- backup: only generated data is added by itself; nothing that looks like a secret
    def test_backup_adds_data_not_stray_files_or_tags(self):
        write(os.path.join(self.mac, "data", "new.json"), "{}")
        write(os.path.join(self.mac, "notes.txt"), "scratch")
        write(os.path.join(self.mac, "games", "123", "shifts-10.json"), "{}")
        write(os.path.join(self.mac, "code.py"), "x = 5\n")              # a tracked file: backed up
        self.assertTrue(update.backup())
        files = sh(self.mac, "ls-tree", "-r", "--name-only", "origin/main").split()
        self.assertIn("data/new.json", files)
        self.assertNotIn("notes.txt", files)
        self.assertNotIn("games/123/shifts-10.json", files)
        self.assertEqual(self.live("main", "code.py"), "x = 5\n")

    def test_backup_refuses_a_secret(self):
        write(os.path.join(self.mac, "data", "new.json"), json.dumps({"url": f"https://ntfy.sh/{FAKE_TOPIC}"}))
        before = sh(self.origin, "rev-parse", "main")
        self.assertFalse(update.backup())
        self.assertEqual(sh(self.origin, "rev-parse", "main"), before)
        self.assertEqual(sh(self.mac, "diff", "--cached", "--name-only"), "")      # nothing left staged
        log = open(os.path.join(self.tmp, "update.log")).read()
        self.assertIn("STOPPED", log)
        self.assertNotIn(FAKE_TOPIC, log)                                          # never logs the secret
        for _ in range(2):
            update.backup()
        self.assertEqual(self.sent, ["Red Dragons Live: backup stopped"])           # one alert, on the 3rd try

    def quick_run(self):
        import export_site
        saved_argv, saved_build = sys.argv, export_site.build
        sys.argv, export_site.build = ["update.py", "--quick", "--no-video"], lambda out: self.build("new build")
        try:
            return update._main()
        finally:
            sys.argv, export_site.build = saved_argv, saved_build

    def test_mac_backs_up_main_before_publishing(self):
        write(os.path.join(self.mac, "code.py"), "x = 9\n")
        self.assertTrue(self.quick_run())
        self.assertEqual(self.live("main", "code.py"), "x = 9\n")
        self.assertEqual(self.live("gh-pages", "index.html"), "new build")

    def test_no_publish_when_main_cant_be_backed_up(self):
        # a secret blocks the backup, so the site isn't published either (it would run code GitHub doesn't have)
        write(os.path.join(self.mac, "data", "new.json"), FAKE_TOPIC)
        self.assertFalse(self.quick_run())
        self.assertEqual(self.live("gh-pages", "index.html"), "first")


    # ---- the weekly copy outside GitHub
    def test_weekly_copy_outside_github(self):
        import datetime
        import tarfile
        os.makedirs(os.path.join(self.tmp, "icloud"))
        write(os.path.join(self.mac, "games", "g1", "shifts-1.json"), "[]")        # player tags: never on GitHub
        write(os.path.join(self.mac, "games", "g1", "ocr.jsonl"), "{}\n")           # scoreboard readings: kept here
        write(os.path.join(self.mac, "alerts", "config.json"), FAKE_TOPIC)
        dest = update.OFFSITE
        t0 = datetime.datetime(2026, 12, 1, 12)
        self.assertTrue(update.offsite(now=t0))
        bundles = sorted(f for f in os.listdir(dest) if f.endswith(".bundle"))
        self.assertEqual(bundles, ["rdl-2026-12-01.bundle"])
        # it restores: every branch, the code as on the Mac
        restored = os.path.join(self.tmp, "restored")
        subprocess.run(["git", "clone", "-q", os.path.join(dest, bundles[0]), restored], check=True)
        self.assertEqual(open(os.path.join(restored, "code.py")).read(), "x = 1\n")
        heads = subprocess.run(["git", "bundle", "list-heads", os.path.join(dest, bundles[0])], capture_output=True, text=True).stdout
        self.assertIn("refs/remotes/origin/gh-pages", heads)          # the published site is in it too
        with tarfile.open(os.path.join(dest, "rdl-local-2026-12-01.tar.gz")) as t:
            names = t.getnames()
        self.assertEqual(sorted(names), ["games/g1/ocr.jsonl", "games/g1/shifts-1.json"])
        for f in os.listdir(dest):                                                # no secret anywhere
            with open(os.path.join(dest, f), "rb") as fh:
                self.assertNotIn(FAKE_TOPIC.encode(), fh.read(), f)
        # under a week later: nothing new; ten weeks of copies: the last 8 kept
        for f in os.listdir(dest):
            os.utime(os.path.join(dest, f), (t0.timestamp(), t0.timestamp()))
        self.assertTrue(update.offsite(now=t0 + datetime.timedelta(days=3)))
        self.assertEqual(len([f for f in os.listdir(dest) if f.endswith(".bundle")]), 1)
        for w in range(1, 10):
            when = t0 + datetime.timedelta(weeks=w)
            self.assertTrue(update.offsite(now=when))
            for f in os.listdir(dest):
                if when.strftime("%Y-%m-%d") in f:
                    os.utime(os.path.join(dest, f), (when.timestamp(), when.timestamp()))
        self.assertEqual(len([f for f in os.listdir(dest) if f.endswith(".bundle")]), update.OFFSITE_KEEP)
        self.assertEqual(len([f for f in os.listdir(dest) if f.startswith("rdl-local-")]), update.OFFSITE_KEEP)

    def test_macos_keeps_background_jobs_out_of_icloud(self):
        # what the LaunchAgents get: iCloud Drive exists, but looking inside it is "Operation not permitted"
        import datetime
        os.makedirs(update.OFFSITE)
        told, real_listdir = [], os.listdir
        def blocked(path="."):
            if os.path.abspath(path).startswith(os.path.abspath(update.OFFSITE)):
                raise PermissionError(1, "Operation not permitted", path)
            return real_listdir(path)
        t0 = datetime.datetime(2026, 12, 3, 6, 38)
        with mock.patch("os.listdir", blocked), mock.patch.object(update, "notify", lambda *a: told.append(a)):
            self.assertTrue(update.offsite(now=t0))                              # never fails the update
            self.assertTrue(update.offsite(now=t0 + datetime.timedelta(days=13)))
            self.assertEqual(told, [])
            self.assertTrue(update.offsite(now=t0 + datetime.timedelta(days=14)))   # two weeks without a copy
            self.assertTrue(update.offsite(now=t0 + datetime.timedelta(days=15)))
            self.assertEqual(len(told), 1)                                       # told once, not every run
        self.assertEqual(real_listdir(update.OFFSITE), [])                       # nothing half-built left behind
        self.assertIn("waiting for a run from Terminal", open(update.LOG).read())
        # a run from Terminal makes the copy and starts the clock again
        self.assertTrue(update.offsite(now=t0 + datetime.timedelta(days=16)))
        self.assertTrue(any(f.endswith(".bundle") for f in real_listdir(update.OFFSITE)))
        state = json.load(open(update.BACKUP_STATE))
        self.assertNotIn("offsite_told", state)
        with mock.patch("os.listdir", blocked), mock.patch.object(update, "notify", lambda *a: told.append(a)):
            self.assertTrue(update.offsite(now=t0 + datetime.timedelta(days=20)))   # within the week: nothing to do
        self.assertEqual(len(told), 1)

    def test_no_icloud_no_copy_no_failure(self):
        self.assertTrue(update.offsite())          # the patched iCloud folder doesn't exist here
        self.assertFalse(os.path.exists(update.OFFSITE))


    # ---- shrinking the published history
    def site_commit(self, repo, text, when):
        self.season(repo, when[:10], 100, text)
        sh(repo, "add", "-A")
        env = dict(os.environ, GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
        subprocess.run(["git", "-C", repo, "commit", "-q", "-m", f"Site: {text}"], check=True, env=env)

    def test_squash_keeps_recent_builds_and_the_live_files(self):
        import datetime
        sys.path.insert(0, os.path.join(HERE, "tools"))
        import squash_pages
        for d in range(1, 21):                                       # 20 daily builds in November
            self.site_commit(self.site, f"build {d}", f"2026-11-{d:02d}T12:00:00+00:00")
        sh(self.site, "push", "-q", "origin", "gh-pages")
        live = self.live("gh-pages", "index.html")
        now = datetime.datetime(2026, 11, 21, 13, tzinfo=datetime.timezone.utc)
        dry = squash_pages.squash(self.site, days=5, now=now)
        self.assertEqual(dry["kept"], 5)
        self.assertEqual(self.live("gh-pages", "index.html"), live)          # a dry run changes nothing
        self.assertEqual(sh(self.origin, "rev-list", "--count", "gh-pages"), "21")
        r = squash_pages.squash(self.site, days=5, push=True, now=now)
        self.assertEqual(r["action"], "pushed")
        self.assertEqual(sh(self.origin, "rev-list", "--count", "gh-pages"), "6")   # 1 starting point + 5 builds
        self.assertEqual(self.live("gh-pages", "index.html"), live)
        msgs = sh(self.origin, "log", "--format=%s", "gh-pages").splitlines()
        self.assertEqual(msgs[0], "Site: build 20")
        self.assertIn("squashed", msgs[-1])
        # the Mac's site/ is on the new history, so the next publish just works
        self.assertEqual(sh(self.site, "rev-parse", "HEAD"), sh(self.origin, "rev-parse", "gh-pages"))

    def test_squash_never_overwrites_a_newer_publish(self):
        import datetime
        sys.path.insert(0, os.path.join(HERE, "tools"))
        import squash_pages
        for d in range(1, 11):
            self.site_commit(self.site, f"build {d}", f"2026-11-{d:02d}T12:00:00+00:00")
        sh(self.site, "push", "-q", "origin", "gh-pages")
        real_git = squash_pages.git

        def racing(repo, *a, env=None):                               # the cloud publishes just before the push
            if a and a[0] == "push":
                sh(self.cloud_site, "fetch", "-q", "origin", "gh-pages")
                sh(self.cloud_site, "reset", "-q", "--hard", "origin/gh-pages")
                self.site_commit(self.cloud_site, "cloud build", "2026-11-11T12:00:00+00:00")
                sh(self.cloud_site, "push", "-q", "origin", "gh-pages")
            return real_git(repo, *a, env=env)
        squash_pages.git = racing
        try:
            with self.assertRaises(RuntimeError):
                squash_pages.squash(self.site, days=3, push=True, now=datetime.datetime(2026, 11, 11, tzinfo=datetime.timezone.utc))
        finally:
            squash_pages.git = real_git
        self.assertIn("cloud build", self.live("gh-pages", "index.html"))


if __name__ == "__main__":
    unittest.main(verbosity=1)
