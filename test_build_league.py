#!/usr/bin/env python3
"""Another league's build (DESIGN 12.5) and the league index (DESIGN 3.3, 12.2, 12.6).   python3 test_build_league.py

  - build_league.py on the made-up league (fixtures/league-fence, as test_league_fence.py builds it) in a copy of this
    tree, in its own process, offline at the golden's moment. The network is answered at the fetch layer
    (test_league_fence.FETCH: the crawl, the schedule reader and NCAA.com read its pages) and only the NCAA bracket
    (the 4-team field has none until R3's templates) and the scoreboard (its row here pins today.json) are stubbed;
    the rest (crawl, fit, play-by-play, every export section incl. ncaa.build, the staging copies, the completeness
    check and the swap) runs.
    Built: every expected file, health.json ok, nothing outside the league's own places changed, no staging left.
    Then a build that fails: its data stays byte for byte the last good build's, health.json says why and keeps the
    last good stamps; then the league index, written by the legacy league's process, lists it from that.
  - the pieces: staging copies with a linked cache, the swap, clean-up after a killed run, restoring from git's
    HEAD, refusing the legacy league and unknown ones.
  - update.py: RDL_LEAGUES unset builds nothing; each named league builds in its own process inside the time budget,
    a failure or timeout never stops the run; then the index is written again.
  - leagues.json and today.json (export_site.write_index) on a small site: their shape (docs/data-contracts.md), the
    legacy contract, per-league data versions that move only with that league's data, the <meta name="legacy-team">.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
import unittest.mock
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tools"))
import golden               # noqa: E402
import test_league_fence as F   # noqa: E402  (digest, violations, the league's own places)
import build_league         # noqa: E402

LEAGUE = "test-fence"
RENAME = os.rename              # the real one (Pieces patches os.rename to stop a swap part-way)
FIELDS = ["id", "code", "name", "short", "gender", "level", "sport", "root", "season", "updated", "live_params"]

# build_league.py in the tree copy, the clock at the golden's moment, sleeps skipped, the readers that would go to
# the network answered from the fixture; argv: root epoch mode league-args...
CHILD = r"""
import json, os, sys, time
root, epoch, mode = sys.argv[1], float(sys.argv[2]), sys.argv[3]
sys.path.insert(0, os.path.join(root, "testenv"))
import fakeclock
fakeclock.fake_now(epoch)
time.sleep = lambda s: None
os.chdir(root)
sys.path.insert(0, root)
import build_league
run = build_league.run_steps


def stubbed(*a, **k):
    import scoreboard, export_site
    install()           # the network at the fetch layer (test_league_fence.FETCH) and the bracket only
    board = {"date": "2026-12-04", "home_id": "tf--alpha", "away_id": "tf--bravo", "home_name": "Alpha University",
             "away_name": "Bravo", "folder": "alphafold", "id": "2026-12-04-tf--alpha-tf--bravo", "start": "2026-12-05T00:00:00Z",
             "pre": {"us": 2.5, "them": 2.1, "usShots": 30.0, "themShots": 27.0}}
    scoreboard.build = lambda *a, **k: {"date": "2026-12-04", "games": [board], "listing": True,
                                        "prev": {"date": "2026-12-03", "games": []}, "next": {"date": "2026-12-05", "games": []}}
    if mode == "fail":
        def broken(out_dir):
            print("  teams skipped: made to fail", file=sys.stderr)
            return {s: "ok" for s in export_site.LEAGUE_SECTIONS}
        export_site.write_league = broken
    return run(*a, **k)


build_league.run_steps = stubbed
sys.exit(build_league.main(sys.argv[4:]))
"""
CHILD = f"FETCH = {F.FETCH!r}\nexec(FETCH)\n" + CHILD

# the legacy league's process writing the league index into the copy's site (as update.py does after the leagues)
INDEX = r"""
import json, os, sys
root, epoch = sys.argv[1], float(sys.argv[2])
sys.path.insert(0, os.path.join(root, "testenv"))
import fakeclock
fakeclock.fake_now(epoch)
os.chdir(root)
sys.path.insert(0, root)
import export_site
print("INDEX " + json.dumps(export_site.write_index(os.path.join(root, "site"))))
"""


def read(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class Build(unittest.TestCase):
    """A real build of the made-up league, then a failing one, then the index."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="rdl-build-league-")
        cls.root = root = os.path.join(cls.tmp, "tree")
        golden.copy_tree(HERE, root)
        shutil.copytree(os.path.join(HERE, "fixtures", "site", "data"), os.path.join(root, "site", "data"))
        for top in ("index.html", "sw.js", "manifest.json"):
            with open(os.path.join(root, "site", top), "w") as f:
                f.write("<!-- stand-in for the built app -->\n")
        own = os.path.join(root, "data", "leagues", LEAGUE)
        os.makedirs(os.path.join(own, "cache"))
        shutil.copyfile(os.path.join(root, "fixtures", "league-fence", "data", "boxscores.json"), os.path.join(own, "boxscores.json"))
        with open(os.path.join(own, "cache", "raw.html"), "w") as f:
            f.write("a raw page the league keeps")
        cls.env = golden.build_env(root)
        cls.env["RDL_TEST_REGISTRY"] = os.path.join(root, "fixtures", "league-fence", "registry")
        cls.before = F.digest(root)
        cls.ok = cls.run_build("ok")
        cls.after_ok = F.digest(root)
        cls.health_ok = read(os.path.join(root, "site", "data", LEAGUE, "health.json"))
        cls.failed = cls.run_build("fail")
        cls.after_fail = F.digest(root)
        cls.health_fail = read(os.path.join(root, "site", "data", LEAGUE, "health.json"))
        r = subprocess.run([golden.python(), "-c", INDEX, root, str(golden.EPOCH)], cwd=root, env=cls.env, capture_output=True, text=True, timeout=300)
        cls.index_out = r.stdout + r.stderr
        line = next((x for x in r.stdout.splitlines() if x.startswith("INDEX ")), None)
        cls.index = json.loads(line[6:]) if line else None

    @classmethod
    def run_build(cls, mode):
        r = subprocess.run([golden.python(), "-c", CHILD, cls.root, str(golden.EPOCH), mode, LEAGUE, "--out",
                            os.path.join(cls.root, "site")], cwd=cls.root, env=cls.env, capture_output=True, text=True,
                           timeout=600)
        return types.SimpleNamespace(code=r.returncode, out=r.stdout + r.stderr)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_it_builds(self):
        self.assertEqual(self.ok.code, 0, self.ok.out[-3000:])
        site = os.path.join(self.root, "site", "data", LEAGUE)
        for rel in ("teams.json", "players.json", "scoreboard.json", "league.json", "ncaa.json", "teams/tf--alpha.json",
                    "conferences/tfa.json", "health.json"):
            self.assertTrue(os.path.isfile(os.path.join(site, rel)), rel)
        for rel in ("ratings.json", "boxscores.json", "predlog.json", "unmatched-names.json", "schedules/2026-27.json"):
            self.assertTrue(os.path.isfile(os.path.join(self.root, "data", "leagues", LEAGUE, rel)), rel)
        h = self.health_ok
        self.assertTrue(h["ok"], h)
        self.assertEqual((h["league"], h["season"], h["error"]), (LEAGUE, "2026-27", None))
        self.assertEqual(h["last_good"], h["built"])
        self.assertEqual(set(h["steps"].values()), {"ok"})
        self.assertEqual(set(h["sections"]), set(__import__("export_site").LEAGUE_SECTIONS))
        self.assertEqual(set(h["sections"].values()), {"ok"})

    def test_it_writes_only_its_own_places_and_leaves_no_staging(self):
        self.assertEqual(F.violations(self.before, self.after_ok), [])
        self.assertEqual(F.violations(self.before, self.after_fail), [])
        for rel in self.after_fail:
            self.assertNotRegex(rel, r"(^|/)\.(stage|old)-", rel)

    def test_its_raw_cache_stays_in_place_and_uncopied(self):
        p = os.path.join(self.root, "data", "leagues", LEAGUE, "cache")
        self.assertTrue(os.path.isdir(p) and not os.path.islink(p))
        with open(os.path.join(p, "raw.html")) as f:
            self.assertEqual(f.read(), "a raw page the league keeps")

    def test_a_failed_build_keeps_the_last_good_data(self):
        self.assertEqual(self.failed.code, 1, self.failed.out[-3000:])
        h = self.health_fail
        self.assertFalse(h["ok"])
        self.assertIn("teams skipped: made to fail", h["error"])
        for k in ("last_good", "season", "updated", "v"):
            self.assertEqual(h[k], self.health_ok[k], k)
        self.assertEqual(h["repo_data"], "left as it was")        # the build wrote only its staging copy
        changed = sorted(r for r in set(self.after_ok) | set(self.after_fail) if self.after_ok.get(r) != self.after_fail.get(r))
        self.assertEqual(changed, [f"site/data/{LEAGUE}/health.json"])         # everything else byte for byte as before

    def test_the_index_lists_it_from_its_last_good_build(self):
        self.assertIsNotNone(self.index, self.index_out[-3000:])
        ids = [x["id"] for x in self.index["leagues"]]
        self.assertEqual(ids, ["d3-womens-hockey", LEAGUE])
        e = self.index["leagues"][1]
        self.assertEqual(list(e), FIELDS)
        for x in self.index["leagues"]:                  # every listed league has its chip label
            self.assertTrue(isinstance(x["short"], str) and x["short"].strip(), x)
        self.assertEqual((e["code"], e["root"], e["season"], e["updated"], e["sport"]),
                         ("tf", f"data/{LEAGUE}/", "2026-27", self.health_ok["updated"], "mhockey"))
        self.assertEqual(self.index["app"]["data_versions"][LEAGUE], self.health_ok["v"])
        with open(os.path.join(HERE, "fixtures", "league-fence", "registry", LEAGUE, "league.json")) as f:
            self.assertEqual(e["live_params"], json.load(f)["live_params"])         # its live model's settings, never null
        self.assertIsNone(self.index["leagues"][0]["live_params"])               # the legacy league's: odds.js's own
        today = read(os.path.join(self.root, "site", "data", "today.json"))
        rows = [r for r in today["rows"] if r["l"] == LEAGUE]
        self.assertEqual(rows, [{"l": LEAGUE, "id": "2026-12-04-tf--alpha-tf--bravo", "h": "tf--alpha", "a": "tf--bravo",
                                 "hn": "Alpha University", "an": "Bravo", "hs": "ALP", "as": "BRA", "f": "alphafold",
                                 "sp": "mhockey", "st": "2026-12-05T00:00:00Z",
                                 "pre": {"us": 2.5, "them": 2.1, "usShots": 30.0, "themShots": 27.0}}])


class Pieces(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="rdl-bl-")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def put(self, rel, text):
        p = os.path.join(self.d, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def text(self, rel):
        with open(os.path.join(self.d, rel)) as f:
            return f.read()

    def test_staging_links_the_cache_and_the_swap_keeps_it(self):
        self.put("lg/ratings.json", "old")
        self.put("lg/cache/page.html", "raw")
        real = os.path.join(self.d, "lg")
        stage, old = build_league.stage_of(real)
        build_league.copy_into_stage(real, stage, ("cache",))
        self.assertTrue(os.path.islink(os.path.join(stage, "cache")))
        with open(os.path.join(stage, "ratings.json"), "w") as f:
            f.write("new")
        self.assertEqual(self.text("lg/ratings.json"), "old")           # the real one untouched while building
        build_league.swap(stage, real, ("cache",))
        self.assertEqual(self.text("lg/ratings.json"), "new")
        self.assertEqual(self.text("lg/cache/page.html"), "raw")
        self.assertFalse(os.path.islink(os.path.join(real, "cache")))
        self.assertFalse(os.path.exists(os.path.join(old, "cache")))           # the cache never stays in the set-aside copy
        build_league.finish_swap(real)
        self.assertFalse(os.path.exists(stage) or os.path.exists(old))

    def test_a_first_build_starts_from_nothing(self):
        real = os.path.join(self.d, "new")
        stage, _ = build_league.stage_of(real)
        build_league.copy_into_stage(real, stage, ("cache",))
        self.put(".stage-new/ratings.json", "x")
        build_league.swap(stage, real, ("cache",))
        self.assertEqual(self.text("new/ratings.json"), "x")

    def test_after_a_killed_run(self):
        real = os.path.join(self.d, "lg")
        self.put(".stage-lg/half.json", "half")
        self.put(".stage-lg/cache/raw.html", "raw")      # the swap's first step moved the cache into the staging copy
        self.put(".old-lg/ratings.json", "good")        # killed between the swap's renames: the real one is gone
        build_league.recover(real, ("cache",))
        self.assertEqual(self.text("lg/ratings.json"), "good")
        self.assertEqual(self.text("lg/cache/raw.html"), "raw")            # the cache is never deleted
        self.assertFalse(os.path.exists(os.path.join(self.d, ".stage-lg")))
        self.put(".old-lg/ratings.json", "older")       # killed after both renames: the new one stays
        self.put(".old-lg/cache2/x.html", "x")
        build_league.recover(real, ("cache", "cache2"))
        self.assertEqual(self.text("lg/ratings.json"), "good")
        self.assertEqual(self.text("lg/cache2/x.html"), "x")               # a linked folder left in the old copy moves over
        self.assertFalse(os.path.exists(os.path.join(self.d, ".old-lg")))

    def test_restore_from_head(self):
        git = lambda *a: subprocess.run(["git", "-C", self.d] + list(a), capture_output=True, text=True, check=True)
        git("init", "-q")
        git("config", "user.email", "t@example.com")
        git("config", "user.name", "t")
        self.put("data/leagues/lg/ratings.json", "committed")
        self.put("data/leagues/lg/manual.json", "committed")
        git("add", ".")
        git("commit", "-qm", "x")
        self.put("data/leagues/lg/ratings.json", "changed")
        self.put("data/leagues/lg/manual.json", "the owner's fix")
        real = os.path.join(self.d, "data", "leagues", "lg")
        self.assertEqual(build_league.restore_from_head(real, root=self.d), "its generated files restored from git's HEAD")
        self.assertEqual(self.text("data/leagues/lg/ratings.json"), "committed")
        self.assertEqual(self.text("data/leagues/lg/manual.json"), "the owner's fix")     # never the owner's edits
        other = os.path.join(self.d, "data", "leagues", "none")
        self.assertEqual(build_league.restore_from_head(other, root=self.d), "none of its files in git's HEAD: left as it was")

    def _league_tree(self):
        """A git checkout with a committed last good build of the made-up league, then a later good build's predlog line
        and an owner's manual.json edit, both uncommitted; returns (real repo folder, real site folder)."""
        git = lambda *a: subprocess.run(["git", "-C", self.d] + list(a), capture_output=True, text=True, check=True)
        git("init", "-q")
        git("config", "user.email", "t@example.com")
        git("config", "user.name", "t")
        self.put("data/leagues/test-fence/ratings.json", "good")
        self.put("data/leagues/test-fence/predlog.json", "g1")
        self.put("data/leagues/test-fence/manual.json", '{"games": []}')
        git("add", ".")
        git("commit", "-qm", "last good")
        self.put("data/leagues/test-fence/predlog.json", "g1 g2")
        self.put("data/leagues/test-fence/manual.json", '{"games": ["the owner fixed one"]}')
        self.put("data/leagues/test-fence/cache/raw.html", "raw")
        self.put("site/data/test-fence/teams.json", "good site")
        self.put("site/data/test-fence/health.json", json.dumps({"last_good": "t0", "season": "2026-27", "updated": "u0", "v": "v0"}))
        return os.path.join(self.d, "data", "leagues", "test-fence"), os.path.join(self.d, "site", "data", "test-fence")

    def _build(self, steps, rename=None, call=None):
        import paths as P
        env = {"RDL_TEST_REGISTRY": os.path.join(HERE, "fixtures", "league-fence", "registry"), "RDL_TEST_OFFLINE": "1"}
        saved_league = os.environ.get("RDL_LEAGUE")
        with unittest.mock.patch.dict(os.environ, env), unittest.mock.patch.object(build_league, "HERE", self.d), \
                unittest.mock.patch.object(build_league, "run_steps", steps), \
                unittest.mock.patch.object(build_league.os, "rename", rename or RENAME):
            try:
                return (call or (lambda: build_league.build(LEAGUE, os.path.join(self.d, "site"))))()
            finally:
                os.environ.pop(P.STAGE_ENV, None)
                if saved_league is None:
                    os.environ.pop("RDL_LEAGUE", None)
                else:
                    os.environ["RDL_LEAGUE"] = saved_league

    def _state(self, *bases):
        out = {}
        for base in bases:
            for d, _, files in os.walk(base):
                for f in files:
                    p = os.path.join(d, f)
                    if f != "health.json":
                        with open(p) as fh:
                            out[os.path.relpath(p, self.d)] = fh.read()
        return out

    def test_a_failed_build_leaves_uncommitted_data_alone(self):
        # R1 review: a failure ran git checkout HEAD over the league's folder, losing the last good build's predlog lines
        # and the owner's uncommitted manual.json; the build only ever wrote its staging copy, so nothing is touched
        real_repo, real_site = self._league_tree()
        before = self._state(real_repo, real_site)
        h = self._build(lambda *a: ({"crawl": "failed: RuntimeError: made up"}, {}, []))
        self.assertFalse(h["ok"])
        self.assertEqual(h["repo_data"], "left as it was")
        self.assertEqual(self._state(real_repo, real_site), before)
        self.assertEqual(sorted(os.listdir(os.path.dirname(real_repo))), ["test-fence"])       # no staging left
        with open(os.path.join(real_site, "health.json")) as f:
            self.assertEqual(json.load(f)["last_good"], "t0")

    def _complete(self, *a):
        """run_steps' stand-in for a build that finishes: every expected file written into the staging copies."""
        import paths as P
        repo, site = P.stage_dir(LEAGUE), P.site_data(a[1], league=LEAGUE)
        for rel in build_league.EXPECTED_REPO:
            with open(os.path.join(repo, rel), "w") as f:
                f.write("new")
        for rel in build_league.EXPECTED_SITE:
            p = os.path.join(site, rel.rstrip("/"), "x.json") if rel.endswith("/") else os.path.join(site, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write("new")
        return {s: "ok" for s in build_league.STEPS}, {}, []

    def _finishing(self):
        return unittest.mock.patch.dict(sys.modules, {"ratings": types.SimpleNamespace(SEASON="2026-27"),
                                                      "export_site": types.SimpleNamespace(data_version=lambda *a: "v1")})

    def test_a_swap_that_fails_part_way_is_undone(self):
        # R1 review: a stop between the repo swap and the site swap left the failed build's files in the real folder
        real_repo, real_site = self._league_tree()
        before = self._state(real_repo, real_site)

        def rename(a, b):
            if b == real_site and os.path.basename(a) != ".old-test-fence":
                raise OSError("made to fail: the site swap's renaming in")
            return RENAME(a, b)
        with self._finishing():
            h = self._build(self._complete, rename)
        self.assertFalse(h["ok"])
        self.assertEqual(h["repo_data"], "put back as it was (the swap had begun)")
        self.assertEqual(self._state(real_repo, real_site), before)
        self.assertEqual(self.text("data/leagues/test-fence/cache/raw.html"), "raw")
        self.assertEqual(sorted(os.listdir(os.path.dirname(real_repo))), ["test-fence"])
        self.assertEqual(sorted(os.listdir(os.path.dirname(real_site))), ["test-fence"])
        with open(os.path.join(real_site, "health.json")) as f:
            self.assertEqual(json.load(f)["last_good"], "t0")

    def test_a_complete_build_swaps_both_and_keeps_the_cache(self):
        real_repo, real_site = self._league_tree()
        with self._finishing():
            h = self._build(self._complete)
        self.assertTrue(h["ok"], h)
        self.assertEqual(self.text("data/leagues/test-fence/ratings.json"), "new")
        self.assertEqual(self.text("site/data/test-fence/teams.json"), "new")
        self.assertEqual(self.text("data/leagues/test-fence/cache/raw.html"), "raw")
        self.assertEqual(self.text("data/leagues/test-fence/manual.json"), '{"games": ["the owner fixed one"]}')
        self.assertEqual(sorted(os.listdir(os.path.dirname(real_repo))), ["test-fence"])
        self.assertEqual(sorted(os.listdir(os.path.dirname(real_site))), ["test-fence"])

    def test_a_first_build_that_fails_keeps_its_cache(self):
        # R1 review: with no data/leagues/<league>/ yet, the cache the build wrote lived only in the staging copy and was
        # removed with it when the build failed or was stopped (a first D3M build at Sidearm's crawl delay lost it each run)
        import paths as P

        def fetch_then_fail(*a):
            p = P.league_cache(P.stage_dir(LEAGUE), "pbp", "fetched-slowly.json", league=LEAGUE)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write("slow")
            raise KeyboardInterrupt("timeout stand-in")
        h = self._build(fetch_then_fail)
        self.assertFalse(h["ok"])
        self.assertIn("stopped before it finished", h["error"])
        self.assertEqual(self.text("data/leagues/test-fence/cache/pbp/fetched-slowly.json"), "slow")
        self.assertEqual(sorted(os.listdir(os.path.join(self.d, "data", "leagues"))), ["test-fence"])    # no staging left
        self.assertEqual(os.listdir(os.path.join(self.d, "data", "leagues", "test-fence")), ["cache"])

    def test_sigterm_is_held_through_the_swap(self):
        import signal
        if not hasattr(signal, "pthread_sigmask"):
            self.skipTest("no signal masks here")
        with build_league.sigterm_held():
            self.assertIn(signal.SIGTERM, signal.pthread_sigmask(signal.SIG_BLOCK, set()))
        self.assertNotIn(signal.SIGTERM, signal.pthread_sigmask(signal.SIG_BLOCK, set()))

    def test_a_stop_held_through_the_swap_is_a_build(self):
        # R1 review: update.py's SIGTERM held through the swaps and let in as they end was reported as "not built ... keeps
        # its last good data" while the new data was already in place; it's a finished build (ok, exit 0), the stop noted
        import signal
        if not hasattr(signal, "pthread_sigmask"):
            self.skipTest("no signal masks here")
        real_repo, real_site = self._league_tree()
        swap = build_league.swap
        sent = []

        def swap_then_stop(*a, **k):
            if not sent:
                sent.append(1)
                os.kill(os.getpid(), signal.SIGTERM)     # held: delivered when both swaps are done
            return swap(*a, **k)
        old = signal.getsignal(signal.SIGTERM)
        try:
            with self._finishing(), unittest.mock.patch.object(build_league, "swap", swap_then_stop):
                code = self._build(self._complete, call=lambda: build_league.main([LEAGUE, "--out", os.path.join(self.d, "site")]))
        finally:
            signal.signal(signal.SIGTERM, old)
        self.assertEqual(sent, [1])
        self.assertEqual(code, 0)
        self.assertEqual(self.text("data/leagues/test-fence/ratings.json"), "new")
        self.assertEqual(self.text("site/data/test-fence/teams.json"), "new")
        with open(os.path.join(real_site, "health.json")) as f:
            self.assertTrue(json.load(f)["ok"])
        self.assertEqual(sorted(os.listdir(os.path.dirname(real_repo))), ["test-fence"])
        self.assertEqual(sorted(os.listdir(os.path.dirname(real_site))), ["test-fence"])

    def test_a_stop_mid_build_keeps_the_steps_done(self):
        # R1 review: a SIGTERM during a step left health.json with steps {}; the finished steps are kept
        real_repo, real_site = self._league_tree()

        def steps(*a):
            a[4].update(crawl="ok", fit="ok", pbp="ok", export="failed: SystemExit: 143")
            raise SystemExit(143)
        h = self._build(steps)
        self.assertFalse(h["ok"])
        self.assertEqual(h["steps"], {"crawl": "ok", "fit": "ok", "pbp": "ok", "export": "failed: SystemExit: 143"})
        self.assertIn("stopped before it finished", h["error"])
        with open(os.path.join(real_site, "health.json")) as f:
            self.assertEqual(json.load(f)["steps"]["pbp"], "ok")

    def test_run_steps_fills_the_callers_steps_before_a_stop(self):
        calls = []

        def stop():
            raise SystemExit(143)
        fake = {"netcache": types.SimpleNamespace(REFRESH=None),
                "ratings": types.SimpleNamespace(crawl=lambda verbose=True: calls.append("crawl"),
                                                 cmd_fit=lambda: calls.append("fit")),
                "pbp": types.SimpleNamespace(main=stop), "export_site": types.SimpleNamespace()}
        done = {}
        with unittest.mock.patch.dict(sys.modules, fake), unittest.mock.patch.object(build_league.traceback, "print_exc"):
            with self.assertRaises(SystemExit):
                build_league.run_steps(None, self.d, False, True, done)
        self.assertEqual(calls, ["crawl", "fit"])
        self.assertEqual(done, {"crawl": "ok", "fit": "ok", "pbp": "failed: SystemExit: 143"})

    def test_a_league_without_live_params_is_not_built(self):
        # R1 review: leagues.json would publish null (odds.js's D3 women's settings) for it without a word
        real_repo, real_site = self._league_tree()
        before = self._state(real_repo, real_site)
        real = build_league.league.load
        ran = []

        def load(lid):
            L = real(lid)
            return build_league.league.League({k: v for k, v in L._data.items() if k != "live_params"}, L.folder)
        with unittest.mock.patch.object(build_league.league, "load", load):
            h = self._build(lambda *a: ran.append(a) or ({}, {}, []))
        self.assertFalse(h["ok"])
        self.assertIn("has no live_params", h["error"])
        self.assertEqual(ran, [])
        self.assertEqual(self._state(real_repo, real_site), before)

    def test_completeness(self):
        self.assertEqual(len(build_league.missing(self.d, self.d)),
                         len(build_league.EXPECTED_SITE) + len(build_league.EXPECTED_REPO))
        for n in build_league.EXPECTED_SITE + build_league.EXPECTED_REPO:
            self.put(n + "x.json" if n.endswith("/") else n, "{}")
        self.assertEqual(build_league.missing(self.d, self.d), [])

    def test_the_staging_folder_moves_only_the_league_it_names(self):
        import paths
        saved = os.environ.get(paths.STAGE_ENV)
        try:
            os.environ[paths.STAGE_ENV] = f"d3-womens-hockey={self.d}"           # never the legacy league
            self.assertIsNone(paths.stage_dir("d3-womens-hockey"))
            self.assertEqual(paths.repo_data("/r", "ratings.json", league="d3-womens-hockey"),
                             os.path.join("/r", "data", "ratings.json"))
            if os.environ.get("RDL_TEST_OFFLINE") == "1":
                reg = os.environ.get("RDL_TEST_REGISTRY")
                os.environ["RDL_TEST_REGISTRY"] = os.path.join(HERE, "fixtures", "league-fence", "registry")
                try:
                    self.assertIsNone(paths.stage_dir(LEAGUE))                   # names another league
                    os.environ[paths.STAGE_ENV] = f"{LEAGUE}={self.d}"
                    self.assertEqual(paths.repo_data("/r", "ratings.json", league=LEAGUE), os.path.join(self.d, "ratings.json"))
                    os.environ.pop(paths.STAGE_ENV)
                    self.assertEqual(paths.repo_data("/r", "ratings.json", league=LEAGUE),
                                     os.path.join("/r", "data", "leagues", LEAGUE, "ratings.json"))
                finally:
                    if reg is None:
                        os.environ.pop("RDL_TEST_REGISTRY", None)
                    else:
                        os.environ["RDL_TEST_REGISTRY"] = reg
        finally:
            if saved is None:
                os.environ.pop(paths.STAGE_ENV, None)
            else:
                os.environ[paths.STAGE_ENV] = saved

    def test_the_legacy_league_and_unknown_ones_are_refused(self):
        for lid in ("d3-womens-hockey", "no-such-league"):
            r = subprocess.run([sys.executable, os.path.join(HERE, "build_league.py"), lid, "--out", self.d],
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(os.listdir(self.d), [])


class UpdateRuns(unittest.TestCase):
    """update.py's part: which leagues, in what time, and that nothing stops the run."""

    @classmethod
    def setUpClass(cls):
        import update
        cls.u = update

    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="rdl-upd-")
        self.saved = (self.u.LOG, self.u.STARTED, os.environ.get("RDL_TEST_REGISTRY"))
        self.u.LOG = os.path.join(self.d, "update.log")
        os.environ["RDL_TEST_REGISTRY"] = os.path.join(HERE, "fixtures", "league-fence", "registry")
        import export_site
        self.calls = []
        self.es = (export_site.write_index, export_site.finish_site)
        export_site.write_index = lambda out: self.calls.append(("index", out))
        export_site.finish_site = lambda out: self.calls.append(("finish", out))

    def tearDown(self):
        import export_site
        export_site.write_index, export_site.finish_site = self.es
        self.u.LOG, self.u.STARTED, reg = self.saved
        if reg is None:
            os.environ.pop("RDL_TEST_REGISTRY", None)
        else:
            os.environ["RDL_TEST_REGISTRY"] = reg
        shutil.rmtree(self.d, ignore_errors=True)

    def test_unset_builds_nothing(self):
        self.assertEqual(self.u.leagues_named({}), [])
        self.assertEqual(self.u.leagues_named({"RDL_LEAGUES": " "}), [])
        self.assertEqual(self.u.build_leagues(types.SimpleNamespace(cloud=False, quick=False), named=[]), {})
        self.assertEqual(self.calls, [])

    def test_the_names(self):
        if os.environ.get("RDL_TEST_OFFLINE") != "1":
            self.skipTest("the made-up league is read only under the gate's network block")
        got = self.u.leagues_named({"RDL_LEAGUES": "d3-womens-hockey, test-fence  no-such test-fence"})
        self.assertEqual(got, ["test-fence"])
        with open(self.u.LOG) as f:
            self.assertIn("no league 'no-such'", f.read())

    def test_a_failure_or_a_timeout_never_stops_the_run(self):
        seen = []

        def runner(lid, args, timeout):
            seen.append((lid, args, timeout))
            return {"a": 1, "b": None, "c": 0}[lid]
        clock = iter([0.0, 10.0, 20.0, 30.0])
        self.u.STARTED = None
        a = types.SimpleNamespace(cloud=True, quick=False)
        got = self.u.build_leagues(a, named=["a", "b", "c"], now=lambda: next(clock), runner=runner)
        self.assertEqual(got, {"a": "not built (exit 1)", "b": "stopped: out of time", "c": "built"})
        self.assertEqual([s[1] for s in seen], [["--cloud"]] * 3)
        self.assertEqual(seen[0][2], self.u.LEAGUE_TIMEOUT)             # the cap, with the whole budget left
        self.assertEqual(self.calls, [("index", self.u.SITE), ("finish", self.u.SITE)])

    def test_the_budget(self):
        self.u.STARTED = 0.0
        t = [self.u.BUDGET - 300.0]
        seen = []

        def runner(lid, args, timeout):
            seen.append(timeout)
            t[0] += 250
            return 0
        a = types.SimpleNamespace(cloud=False, quick=False)
        got = self.u.build_leagues(a, named=["a", "b"], now=lambda: t[0], runner=runner)
        self.assertEqual(seen, [300.0])                                  # what's left of the budget, not the cap
        self.assertEqual(got["b"], "not built: the run's time budget is used up")
        a = types.SimpleNamespace(cloud=False, quick=True)
        self.u.STARTED, seen[:] = None, []
        self.u.build_leagues(a, named=["x"], now=lambda: 0.0, runner=lambda lid, args, timeout: seen.append(args) or 0)
        self.assertEqual(seen, [[]])                                     # --quick: the cached copies, no --refresh

    def test_a_real_timeout_stops_the_league_process(self):
        script = os.path.join(self.d, "slow.py")
        with open(script, "w") as f:
            f.write("import time\ntime.sleep(60)\n")
        saved = self.u.HERE
        try:
            os.makedirs(os.path.join(self.d, "h"))
            shutil.copyfile(script, os.path.join(self.d, "h", "build_league.py"))
            self.u.HERE = os.path.join(self.d, "h")
            t0 = datetime.now()
            self.assertIsNone(self.u.run_league("x", [], 1))
            self.assertLess((datetime.now() - t0).total_seconds(), 30)
            # R1 review: a stop build_league.py held through its swap exits 0 (the new data in place): that's a build
            with open(os.path.join(self.d, "h", "build_league.py"), "w") as f:
                f.write("import signal, sys, time\nsignal.signal(signal.SIGTERM, lambda *a: sys.exit(0))\n"
                        "print('ready', flush=True)\ntime.sleep(60)\n")
            self.assertEqual(self.u.run_league("x", [], 3), 0)
        finally:
            self.u.HERE = saved


class Index(unittest.TestCase):
    """write_index on a small built site (the legacy league only), in this process."""

    def setUp(self):
        import export_site
        import scoreboard
        self.es = export_site
        self.d = tempfile.mkdtemp(prefix="rdl-index-")
        data = os.path.join(self.d, "data")
        os.makedirs(os.path.join(data, "teams"))
        self.day = datetime.now(scoreboard.ET).date().isoformat()
        self.write("season.json", {"season": "2026-27", "updated": "2026-12-04T11:00", "team": "Cortland"})
        self.write("teams/cortland.json", {"id": "cortland"})
        game = {"id": f"{self.day}-cortland-oswego", "home_id": "cortland", "away_id": "oswego", "home_name": "Cortland",
                "away_name": "Oswego", "folder": "cortland", "start": f"{self.day}T23:00:00Z",
                "pre": {"us": 2.0, "them": 3.0, "usShots": 25.0, "themShots": 33.0}, "time": "6:00 PM", "listed": True}
        self.write("scoreboard.json", {"date": self.day, "games": [game], "prev": {"date": "x", "games": []},
                                       "next": {"date": "y", "games": []}})

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def write(self, rel, data):
        with open(os.path.join(self.d, "data", rel), "w") as f:
            json.dump(data, f)

    def bytes(self, rel):
        with open(os.path.join(self.d, "data", rel), "rb") as f:
            return f.read()

    def test_the_shape(self):
        import features
        idx = self.es.write_index(self.d)
        self.assertEqual(read(os.path.join(self.d, "data", "leagues.json")), idx)
        self.assertEqual(list(idx), ["app", "legacy", "leagues"])
        self.assertEqual(list(idx["app"]), ["brand", "features", "push", "errors", "usage", "data_versions"])
        self.assertEqual(idx["legacy"], {"league": "d3-womens-hockey", "team": "cortland", "today_team": "cortland"})
        e = idx["leagues"][0]
        self.assertEqual(list(e), FIELDS)
        self.assertEqual((e["id"], e["code"], e["root"], e["season"], e["updated"], e["sport"]),
                         ("d3-womens-hockey", "w3", "data/", "2026-27", "2026-12-04T11:00", "whockey"))
        import brand
        b = brand.load(publish=True)
        self.assertEqual(idx["app"]["brand"], {k: b[k] for k in self.es.BRAND_KEYS})
        with open(os.path.join(HERE, "flags.json")) as f:
            flags = json.load(f)
        self.assertEqual(idx["app"]["features"], features.published(flags.get("features")))
        self.assertIsNone(idx["app"]["push"])           # flags.json web_push is off at this address (decision 0004)
        self.assertIsNone(idx["app"]["errors"])
        self.assertEqual(idx["app"]["usage"], {"counts": False})
        today = read(os.path.join(self.d, "data", "today.json"))
        self.assertEqual(list(today), ["built", "c", "date", "rows"])
        self.assertEqual(today["date"], self.day)
        self.assertEqual(today["rows"], [{"l": "d3-womens-hockey", "id": f"{self.day}-cortland-oswego", "h": "cortland",
                                          "a": "oswego", "hn": "Cortland", "an": "Oswego", "hs": "COR", "as": "OSW",
                                          "f": "cortland", "sp": "whockey", "st": f"{self.day}T23:00:00Z",
                                          "pre": {"us": 2.0, "them": 3.0, "usShots": 25.0, "themShots": 33.0}}])
        self.assertEqual(today["c"], {})                 # no registry colour recorded for either team

    def test_the_index_check(self):
        # check_site (the publish check): a league but the legacy one with no live_params, or a today.json row of one whose
        # game id isn't its own qualified string (Sidearm's number: R1 review), fails
        import check_site
        self.es.write_index(self.d)
        self.assertEqual(check_site.index_problems(self.d), [])
        ix, td = read(os.path.join(self.d, "data", "leagues.json")), read(os.path.join(self.d, "data", "today.json"))
        ix["leagues"].append({"id": LEAGUE, "code": "tf", "root": f"data/{LEAGUE}/", "live_params": None})
        td["rows"].append({"l": LEAGUE, "id": "112", "h": "tf--charlie", "a": None})
        self.write("leagues.json", ix)
        self.write("today.json", td)
        self.assertEqual(check_site.index_problems(self.d), [f"leagues.json: {LEAGUE} has no live_params (league.json live_params)",
                                                             f"today.json: a {LEAGUE} game id that isn't its own qualified one: '112'"])
        ix["leagues"][-1]["live_params"] = {"pp": 2.2}
        td["rows"][-1]["id"] = f"{self.day}-tf--x-charlie-asu"
        self.write("leagues.json", ix)
        self.write("today.json", td)
        self.assertEqual(check_site.index_problems(self.d), [])
        # R1 review: every game id is a string (the legacy league's Sidearm numbers too: export_site.today_rows)
        td["rows"].append({"l": "d3-womens-hockey", "id": 900023, "h": "new-england-college", "a": "plymouth-st"})
        self.write("today.json", td)
        self.assertEqual(check_site.index_problems(self.d), ["today.json: a game id that isn't a string: 900023"])
        td["rows"][-1]["id"] = "900023"
        self.write("today.json", td)
        self.assertEqual(check_site.index_problems(self.d), [])
        # R1 review: a malformed leagues.json or today.json is a problem reported, never a crash
        self.write("leagues.json", dict(ix, legacy="d3-womens-hockey"))
        self.assertIn("leagues.json: legacy isn't an object", check_site.index_problems(self.d))
        self.write("leagues.json", [ix])
        self.write("today.json", [td])
        self.assertEqual(check_site.index_problems(self.d)[:2], ["leagues.json: not an object", "leagues.json: no 'app'"])
        self.assertIn("today.json: not an object", check_site.index_problems(self.d))

    def test_the_same_data_writes_the_same_bytes(self):
        self.es.write_index(self.d)
        first = (self.bytes("leagues.json"), self.bytes("today.json"))
        self.es.write_index(self.d)
        self.assertEqual((self.bytes("leagues.json"), self.bytes("today.json")), first)

    def test_the_data_version_moves_only_with_the_leagues_data(self):
        if os.environ.get("RDL_TEST_OFFLINE") != "1":
            self.skipTest("the made-up league is read only under the gate's network block")
        v0 = self.es.write_index(self.d)["app"]["data_versions"]["d3-womens-hockey"]
        saved = os.environ.get("RDL_TEST_REGISTRY")
        os.environ["RDL_TEST_REGISTRY"] = os.path.join(HERE, "fixtures", "league-fence", "registry")
        try:
            os.makedirs(os.path.join(self.d, "data", "test-fence"))
            self.write("test-fence/teams.json", {"another": "league"})      # another league's folder
            self.write("health.json", {"built": "now"})                        # the health file
            self.es.write_index(self.d)                                        # the index itself
            self.assertEqual(self.es.data_version(self.d, "d3-womens-hockey"), v0)
            self.write("teams/cortland.json", {"id": "cortland", "changed": True})
            self.assertNotEqual(self.es.data_version(self.d, "d3-womens-hockey"), v0)
        finally:
            if saved is None:
                os.environ.pop("RDL_TEST_REGISTRY", None)
            else:
                os.environ["RDL_TEST_REGISTRY"] = saved

    def test_building_another_league_changes_no_d3w_url(self):
        # DESIGN 12.1: building only one new league changes no D3 women's URL. Every D3W data URL (index.html's season.json
        # preload, the ?v= app.js/today.js add to data/...) uses the site version until R4, so the site version must not
        # move with another league's folder, today.json's other rows or leagues.json's other entries (R1 review)
        if os.environ.get("RDL_TEST_OFFLINE") != "1":
            self.skipTest("the made-up league is read only under the gate's network block")
        import re
        site = os.path.join(self.d, "app")
        self.es.publish_web(site)
        shutil.copytree(os.path.join(self.d, "data"), os.path.join(site, "data"))
        self.es.write_index(site)
        v0 = self.es.stamp(site)

        def page():
            with open(os.path.join(site, "index.html")) as f:
                return f.read()
        urls0 = re.findall(r'data/[^"]*\?v=[0-9a-f]+', page())
        self.assertTrue(urls0)                              # the season.json preload
        saved = os.environ.get("RDL_TEST_REGISTRY")
        os.environ["RDL_TEST_REGISTRY"] = os.path.join(HERE, "fixtures", "league-fence", "registry")
        try:
            other = os.path.join(site, "data", LEAGUE)
            os.makedirs(os.path.join(other, "teams"))
            for rel, data in (("teams.json", {"teams": []}), ("teams/tf--alpha.json", {"id": "tf--alpha"}),
                              ("scoreboard.json", {"date": self.day, "games": [{"id": "g", "home_id": "tf--alpha",
                                                                                "away_id": "tf--bravo"}]}),
                              ("health.json", {"league": LEAGUE, "ok": True, "last_good": "t", "season": "2026-27",
                                               "updated": "u", "v": "v"})):
                with open(os.path.join(other, rel), "w") as f:
                    json.dump(data, f)
            ix = self.es.write_index(site)
            self.assertEqual([x["id"] for x in ix["leagues"]], ["d3-womens-hockey", LEAGUE])     # it is listed
            with open(os.path.join(site, "data", "today.json")) as f:
                self.assertTrue([r for r in json.load(f)["rows"] if r["l"] == LEAGUE])
            self.assertEqual(self.es.stamp(site), v0)
            self.assertEqual(re.findall(r'data/[^"]*\?v=[0-9a-f]+', page()), urls0)
            with open(os.path.join(site, "data", "season.json"), "w") as f:       # D3 women's own data still moves it
                json.dump({"season": "2026-27", "updated": "2026-12-04T12:00", "team": "Cortland"}, f)
            self.assertNotEqual(self.es.stamp(site), v0)
        finally:
            if saved is None:
                os.environ.pop("RDL_TEST_REGISTRY", None)
            else:
                os.environ["RDL_TEST_REGISTRY"] = saved

    def test_the_page_names_the_legacy_team(self):
        self.es.publish_web(os.path.join(self.d, "app"))
        with open(os.path.join(self.d, "app", "index.html")) as f:
            page = f.read()
        self.assertEqual(page.count('<meta name="legacy-team" content="cortland">'), 1)

    def test_a_leagues_health_file_is_a_job_file(self):
        if os.environ.get("RDL_TEST_OFFLINE") != "1":
            self.skipTest("the made-up league is read only under the gate's network block")
        saved = os.environ.get("RDL_TEST_REGISTRY")
        os.environ["RDL_TEST_REGISTRY"] = os.path.join(HERE, "fixtures", "league-fence", "registry")
        try:
            self.assertEqual(self.es.site_role("data/test-fence/health.json"), "job")
            self.assertEqual(self.es.site_role("data/test-fence/teams.json"), "app")
            self.assertEqual(self.es.site_role("data/teams/health.json"), "app")
            self.assertEqual(self.es.site_role("data/health.json"), "job")
        finally:
            if saved is None:
                os.environ.pop("RDL_TEST_REGISTRY", None)
            else:
                os.environ["RDL_TEST_REGISTRY"] = saved


if __name__ == "__main__":
    unittest.main()
