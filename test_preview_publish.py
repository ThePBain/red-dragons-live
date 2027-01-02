#!/usr/bin/env python3
"""tools/preview_publish.py against temp folders and a fake GitHub (bare repos in a temp folder): it does
nothing without --yes, never builds into or pushes to the published site, and the preview it builds is
unlisted and can't send alerts. No network; the real repository and site/ are never touched.
    python3 test_preview_publish.py
"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "tools"))
sys.path.insert(0, HERE)
import preview_publish as pp    # noqa: E402


def rd(*p):
    with open(os.path.join(*p)) as f:
        return f.read()


def wr(text, *p):
    with open(os.path.join(*p), "w") as f:
        f.write(text)


def sh(*a, cwd=None):
    r = subprocess.run(list(a), capture_output=True, text=True, cwd=cwd)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


class Preview(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rdl-preview-test-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@example.invalid", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        old = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v) for k, v in old.items()])
        # a built site to take data from (with the settings the preview must leave out)
        self.data = os.path.join(self.tmp, "published")
        os.makedirs(os.path.join(self.data, "data", "teams"))
        os.makedirs(os.path.join(self.data, "alerts"))
        wr(json.dumps({"team": "Utica", "games": [], "push": {"url": "u", "key": "k", "vapid_public_key": "v"},
                       "errors": {"url": "u", "key": "k"}}), self.data, "data", "season.json")
        wr(json.dumps({"teams": []}), self.data, "data", "teams.json")
        wr(json.dumps({"t": 1}), self.data, "data", "teams", "utica.json")
        wr(json.dumps({"checks": []}), self.data, "data", "health.json")
        wr("# alert job\n", self.data, "alerts", "tracker.py")
        # the published site's repository and a preview repository, both fake
        self.prod = os.path.join(self.tmp, "prod.git")
        self.prev = os.path.join(self.tmp, "preview.git")
        for r in (self.prod, self.prev):
            sh("git", "init", "-q", "--bare", r)
        saved = pp.production_repos
        pp.production_repos = lambda: {pp.repo_id(self.prod)}
        self.addCleanup(setattr, pp, "production_repos", saved)
        self.out = os.path.join(self.tmp, "build")

    def run_tool(self, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = pp.main(list(args))
        return code, buf.getvalue()

    def test_does_nothing_without_yes_and_says_what_it_would(self):
        code, out = self.run_tool("--out", self.out, "--data", self.data, "--push", self.prev)
        self.assertEqual(code, 2)
        self.assertIn("then push:", out)
        self.assertIn("Nothing done: add --yes", out)
        self.assertFalse(os.path.exists(self.out))
        self.assertEqual(subprocess.run(["git", "--git-dir", self.prev, "branch", "-a"], capture_output=True, text=True).stdout, "")

    def test_never_the_published_site(self):
        code, out = self.run_tool("--out", self.out, "--data", self.data, "--push", self.prod, "--yes")
        self.assertEqual(code, 2)
        self.assertIn("refused", out)
        self.assertFalse(os.path.exists(self.out))
        code, out = self.run_tool("--out", os.path.join(HERE, "site"), "--data", self.data, "--build-only")
        self.assertEqual(code, 2)
        self.assertIn("published site's folder", out)
        self.assertIsNotNone(pp.push_problem("https://github.com/Some/Preview.git", "main"))
        self.assertEqual(pp.repo_id("git@github.com:Some/Preview.git"), pp.repo_id("https://github.com/some/preview"))

    def test_the_preview_is_unlisted_and_sends_no_alerts(self):
        code, out = self.run_tool("--out", self.out, "--data", self.data, "--build-only")
        self.assertEqual(code, 0, out)
        page = rd(self.out, "index.html")
        self.assertIn(pp.ROBOTS_META, page)
        self.assertEqual(rd(self.out, "robots.txt"), pp.ROBOTS_TXT)
        self.assertFalse(os.path.exists(os.path.join(self.out, "alerts")))
        self.assertFalse(os.path.exists(os.path.join(self.out, "data", "health.json")))
        season = json.loads(rd(self.out, "data", "season.json"))
        self.assertNotIn("push", season)
        self.assertNotIn("errors", season)
        self.assertEqual(season["team"], "Utica")
        self.assertTrue(os.path.exists(os.path.join(self.out, "data", "teams", "utica.json")))
        import brand
        name = brand.load(brand.preview_target())["name"]
        self.assertEqual(json.loads(rd(self.out, "manifest.json"))["name"], name)
        self.assertTrue(json.loads(rd(self.out, "version.json"))["v"])

    def test_push_replaces_the_preview_branch(self):
        code, out = self.run_tool("--out", self.out, "--data", self.data, "--push", self.prev, "--yes")
        self.assertEqual(code, 0, out)
        files = sh("git", "--git-dir", self.prev, "ls-tree", "-r", "--name-only", "gh-pages").splitlines()
        self.assertIn("index.html", files)
        self.assertIn("robots.txt", files)
        self.assertFalse([f for f in files if f.startswith("alerts/")])
        os.remove(os.path.join(self.data, "data", "teams", "utica.json"))    # gone from the source: gone from the preview
        code, out = self.run_tool("--out", self.out, "--data", self.data, "--push", self.prev, "--yes")
        self.assertEqual(code, 0, out)
        files = sh("git", "--git-dir", self.prev, "ls-tree", "-r", "--name-only", "gh-pages").splitlines()
        self.assertNotIn("data/teams/utica.json", files)
        self.assertEqual(len(sh("git", "--git-dir", self.prev, "log", "--format=%s", "gh-pages").splitlines()), 2)
        self.assertEqual(subprocess.run(["git", "--git-dir", self.prod, "branch", "-a"], capture_output=True, text=True).stdout, "")

    def test_a_failed_clone_never_starts_a_new_history(self):
        # only a branch that isn't there yet starts afresh (above); a clone that fails while the branch exists
        # (a busy computer) or a repository that can't be reached stops loudly, the branch left as it was
        code, out = self.run_tool("--out", self.out, "--data", self.data, "--push", self.prev, "--yes")
        self.assertEqual(code, 0, out)
        before = sh("git", "--git-dir", self.prev, "rev-parse", "gh-pages")
        real = subprocess.run

        def clone_fails(cmd, *a, **k):
            if list(cmd[:2]) == ["git", "clone"]:
                return subprocess.CompletedProcess(cmd, 128, "", "fatal: the clone broke off")
            return real(cmd, *a, **k)
        from unittest import mock
        with mock.patch.object(pp.subprocess, "run", clone_fails), self.assertRaises(SystemExit) as e:
            self.run_tool("--out", self.out, "--data", self.data, "--push", self.prev, "--yes")
        self.assertIn("couldn't fetch", str(e.exception))
        self.assertIn("the clone broke off", str(e.exception))
        self.assertEqual(sh("git", "--git-dir", self.prev, "rev-parse", "gh-pages"), before)
        self.assertEqual(len(sh("git", "--git-dir", self.prev, "log", "--format=%s", "gh-pages").splitlines()), 1)
        with self.assertRaises(SystemExit) as e:
            self.run_tool("--out", self.out, "--data", self.data, "--push", os.path.join(self.tmp, "missing.git"), "--yes")
        self.assertIn("couldn't fetch", str(e.exception))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "missing.git")))

    def test_its_own_domain_goes_in_cname(self):
        code, out = self.run_tool("--out", self.out, "--data", self.data, "--push", self.prev, "--domain", "Preview.Example.org", "--yes")
        self.assertEqual(code, 0, out)
        self.assertIn("served at:  https://preview.example.org", out)
        self.assertEqual(sh("git", "--git-dir", self.prev, "show", "gh-pages:CNAME"), "preview.example.org")


class OwnAddress(unittest.TestCase):
    """The preview never shares the published site's web address (origin): pages from one origin share saved
    settings, offline copies and service workers, so the two apps would mix on a phone that has both."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rdl-preview-origin-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        saved = pp.production_repos, pp.HERE
        pp.production_repos = lambda: {"someone/rink-app"}
        pp.HERE = self.tmp                                     # no site/CNAME: served at someone.github.io
        self.addCleanup(lambda: (setattr(pp, "production_repos", saved[0]), setattr(pp, "HERE", saved[1])))

    def test_same_account_is_refused(self):
        p = pp.push_problem("https://github.com/SomeOne/rink-preview.git", "gh-pages")
        self.assertIn("same web address", p)
        self.assertIn("https://someone.github.io", p)
        p = pp.push_problem("git@github.com:someone/rink-preview.git", "gh-pages")
        self.assertIn("same web address", p)

    def test_another_account_or_its_own_domain_is_fine(self):
        self.assertIsNone(pp.push_problem("https://github.com/rink-preview-org/rink-preview.git", "gh-pages"))
        self.assertIsNone(pp.push_problem("https://github.com/someone/rink-preview.git", "gh-pages", "preview.example.org"))
        self.assertIn("isn't a web domain", pp.push_problem("https://github.com/x/y.git", "gh-pages", "not a domain"))

    def test_the_published_sites_own_domain_counts(self):
        os.makedirs(os.path.join(self.tmp, "site"))
        wr("rink.example.org\n", self.tmp, "site", "CNAME")
        self.assertIn("same web address", pp.push_problem("https://github.com/x/y.git", "gh-pages", "rink.example.org"))
        self.assertIsNone(pp.push_problem("https://github.com/someone/rink-preview.git", "gh-pages"))


class Rehearsal(unittest.TestCase):
    """tools/preview_rehearse.py: the clean copy holds what a commit would and nothing the Mac keeps to itself."""

    def setUp(self):
        import preview_rehearse as pr
        self.pr = pr
        self.tmp = tempfile.mkdtemp(prefix="rdl-rehearse-test-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_never_inside_this_copy_or_over_files(self):
        self.assertIn("inside this copy", self.pr.out_problem(os.path.join(HERE, "site")))
        self.assertIn("inside this copy", self.pr.out_problem(HERE))
        wr("x", self.tmp, "a.txt")
        self.assertIn("already has files", self.pr.out_problem(self.tmp))
        self.assertIsNone(self.pr.out_problem(os.path.join(self.tmp, "new")))

    def test_only_what_a_commit_would_hold(self):
        files = set(self.pr.commit_files())
        self.assertIn("test.py", files)
        self.assertIn("tools/preview_rehearse.py", files)
        for private in ("alerts/config.json", "update.log", ".publish-state.json"):
            self.assertNotIn(private, files)
        self.assertFalse([f for f in files if f.startswith(("site/", "data/cache/")) or "__pycache__" in f])

    def test_the_published_sites_alert_settings_are_left_out(self):
        import tarfile
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as t:
            for name, body in (("index.html", b"<p>"), ("alerts/config.json", b"{}"), ("../escape.txt", b"x")):
                info = tarfile.TarInfo(name)
                info.size = len(body)
                t.addfile(info, io.BytesIO(body))
        site = os.path.join(self.tmp, "site")
        os.makedirs(site)
        self.pr.extract(buf.getvalue(), site, self.pr.LEAVE_OUT)
        self.assertTrue(os.path.exists(os.path.join(site, "index.html")))
        self.assertFalse(os.path.exists(os.path.join(site, "alerts", "config.json")))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "escape.txt")))

    def test_the_gate_gets_no_token_or_channel(self):
        from unittest import mock
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "t", "NTFY_TOPIC": "n", "NTFY_OPS_TOPIC": "o", "GH_TOKEN": "g"}):
            env = self.pr.gate_env()
        self.assertFalse({"GITHUB_TOKEN", "NTFY_TOPIC", "NTFY_OPS_TOPIC", "GH_TOKEN"} & set(env))
        self.assertEqual(env["TZ"], "America/New_York")

    def test_preview_workflow_builds_nexts_own_data_before_the_gate(self):
        # the published site's data is main's build; next's gate checks data only next's build makes
        wf = rd(HERE, ".github", "workflows", "preview.yml")
        build, gate = wf.index("python3 export_site.py --out site"), wf.index("python3 test.py --strict")
        self.assertLess(build, gate)
        self.assertNotIn("export_site.py --web-only", wf)


if __name__ == "__main__":
    unittest.main()
