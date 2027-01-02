#!/usr/bin/env python3
"""The write fence (DESIGN 12.1): building another league changes nothing D3 women's owns.   python3 test_league_fence.py

A made-up league, fixtures/league-fence/ (never a real league: registry/test-fence holds D3 women's settings copied
or made up, 8 teams in two conferences with the registry's optional fields; data/boxscores.json a box-score cache
whose names are written the ways pages and feeds write them, rank marks, markup, trailing spaces, a short code,
double-encoded UTF-8, plus three games against names the registry can't place; pages/box.html a box score), is
built in a copy of this tree (tools/golden.copy_tree; the frozen D3 women's site data, fixtures/site/data, as its
site/data) in its own process: RDL_LEAGUE=test-fence, the made-up registry through RDL_TEST_REGISTRY (read only
under the gate's network block, league.py), the clock at the golden's moment, sleeps skipped. The build runs the
league-aware writers: the ratings fit, the box-score reader, play-by-play, the team, conference and search files,
the prediction log, a cached page, the live-folder file and the unmatched-names report.

Every file in the copy is hashed (sha256) before and after. The only changes allowed are the league's own: under
data/leagues/test-fence/, site/data/test-fence/, and data/cache names starting "test-fence--". Anything else
changed, added or removed fails, naming the file. The build must also have written into each of those places
(so a build that wrote nothing can't pass), emit no bare id (no team's slug without "tf--", DESIGN 12.3) and
leave out and report exactly the names the registry can't place.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tools"))
import golden  # noqa: E402

LEAGUE = "test-fence"
FIXTURE = os.path.join(HERE, "fixtures", "league-fence")
# the league's own places in a tree (paths.py's layout for a league that isn't D3 women's)
OWN = ("data/leagues/test-fence/", "site/data/test-fence/", "data/cache/test-fence--")
SKIP = re.compile(r"(^|/)__pycache__/|\.pyc$")
# names in the corpus the registry can't place: outside teams, and a code two teams share (no context given)
UNPLACED = {"Zulu State", "Outside Tech", "ASU"}

CHILD = r"""
import json, os, shutil, sys, time
root, fixture, epoch = sys.argv[1], sys.argv[2], float(sys.argv[3])
sys.path.insert(0, os.path.join(root, "testenv"))
import fakeclock
fakeclock.fake_now(epoch)
time.sleep = lambda s: None
os.chdir(root)
sys.path.insert(0, root)
import paths, league
L = league.current()
assert L.id == "test-fence" and not paths.legacy(L), L
site = os.path.join(root, "site")
report = {}
# the league's tracked data starts as the fixture's (what a crawl would have saved)
os.makedirs(paths.repo_data(root), exist_ok=True)
shutil.copyfile(os.path.join(fixture, "data", "boxscores.json"), paths.repo_data(root, "boxscores.json"))
import ratings
with open(os.path.join(fixture, "pages", "box.html")) as f:
    report["parse_box"] = ratings.parse_box(f.read())
R = ratings.cmd_fit()
import ncaa, teams, predlog, netcache, livehost, pbp
games = ratings.unique_games(ratings.load_cache())
played = [dict(g, conf=ncaa.CONF.get(g["home"]) == ncaa.CONF.get(g["away"]), post=False) for g in games]
remaining = [{"date": "2026-12-05", "home": "Alpha", "away": "Hotel", "neutral": False, "conf": False, "post": False}]
teams.write_league_pages(site, played, None, updated="2026-12-04T12:00")
built = teams.build(site, played=played, remaining=remaining, R=R, ncaa_out={}, feeds=[], known={}, logged={}, names={})
report["teams"] = [t["slug"] for t in built["teams"]]
report["track_record"] = predlog.update(played, remaining, R)
report["cached"] = netcache.cached("fence-probe.html", lambda: "<html>probe</html>")
report["folders"] = livehost.resolve_all(["https://alpha.example", "https://bravo.example"], sleep=lambda s: None,
    fetch=lambda url: ('livestats_foldername = "alphafold"' if "alpha" in url else "no folder here", url))
try:
    pbp.main()                      # the network is blocked: every box score fails, into the league's pbp folder
except SystemExit:
    pass
report["unmatched_report"] = ratings.unmatched_report()
report["unmatched"] = ratings.UNMATCHED
print("FENCE-REPORT " + json.dumps(report, sort_keys=True, default=str))
"""


def digest(root):
    """{rel: sha256} of every file under root (.git and compiled Python left out)."""
    out = {}
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x != ".git"]
        for f in files:
            p = os.path.join(d, f)
            rel = os.path.relpath(p, root).replace(os.sep, "/")
            if SKIP.search(rel) or os.path.islink(p):
                continue
            h = hashlib.sha256()
            with open(p, "rb") as fh:
                for block in iter(lambda: fh.read(1 << 20), b""):
                    h.update(block)
            out[rel] = h.hexdigest()
    return out


def own(rel):
    return rel.startswith(OWN)


def violations(before, after):
    """Every file outside the league's own places that the build changed, added or removed: [(what, rel)]."""
    out = []
    for rel in sorted(set(before) | set(after)):
        if own(rel) or before.get(rel) == after.get(rel):
            continue
        out.append(("added" if rel not in before else "removed" if rel not in after else "changed", rel))
    return out


def strings(obj):
    """Every string in a JSON value, dict keys included."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from strings(v)
    elif isinstance(obj, str):
        yield obj


class Fence(unittest.TestCase):
    """The rule itself, on made-up snapshots."""

    def test_a_change_outside_the_league_fails(self):
        before = {"data/ratings.json": "a", "data/leagues/test-fence/ratings.json": "b", "site/data/teams.json": "c"}
        after = {"data/ratings.json": "x", "data/leagues/test-fence/ratings.json": "y", "site/data/test-fence/teams.json": "z",
                 "data/cache/test-fence--p.html": "p", "data/cache/sched-x.html": "q"}
        self.assertEqual(violations(before, after), [("added", "data/cache/sched-x.html"), ("changed", "data/ratings.json"),
                                                     ("removed", "site/data/teams.json")])

    def test_nothing_changed_passes(self):
        snap = {"data/ratings.json": "a", "registry/d3-womens-hockey/teams.json": "b"}
        self.assertEqual(violations(snap, dict(snap)), [])


class Build(unittest.TestCase):
    """A real build of the made-up league in a copy of this tree."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="rdl-fence-")
        cls.root = os.path.join(cls.tmp, "tree")
        golden.copy_tree(HERE, cls.root)
        site_data = os.path.join(cls.root, "site", "data")
        shutil.copytree(os.path.join(HERE, "fixtures", "site", "data"), site_data)   # D3 women's site data to guard
        for top in ("index.html", "sw.js", "manifest.json"):
            with open(os.path.join(cls.root, "site", top), "w") as f:
                f.write("<!-- the fence's stand-in for the built app -->\n")
        cls.before = digest(cls.root)
        env = golden.build_env(cls.root)
        env.update(RDL_LEAGUE=LEAGUE, RDL_TEST_REGISTRY=os.path.join(cls.root, "fixtures", "league-fence", "registry"))
        r = subprocess.run([golden.python(), "-c", CHILD, cls.root, os.path.join(cls.root, "fixtures", "league-fence"),
                            str(golden.EPOCH)], cwd=cls.root, env=env, capture_output=True, text=True, timeout=600)
        cls.out, cls.code = r.stdout + r.stderr, r.returncode
        line = next((x for x in r.stdout.splitlines() if x.startswith("FENCE-REPORT ")), None)
        cls.report = json.loads(line[len("FENCE-REPORT "):]) if line else None
        cls.after = digest(cls.root)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.assertEqual(self.code, 0, self.out[-3000:])
        self.assertIsNotNone(self.report, self.out[-3000:])

    def test_nothing_outside_the_league_changes(self):
        bad = violations(self.before, self.after)
        self.assertEqual(bad, [], "the new league's build wrote outside its own folders:\n" +
                         "\n".join(f"  {what}: {rel}" for what, rel in bad[:40]))

    def test_it_wrote_into_each_of_its_own_places(self):
        new = [rel for rel in self.after if own(rel) and self.before.get(rel) != self.after[rel]]
        for place in OWN:
            self.assertTrue(any(rel.startswith(place) for rel in new), f"nothing written under {place}")
        for rel in ("data/leagues/test-fence/ratings.json", "data/leagues/test-fence/predlog.json",
                    "data/leagues/test-fence/live-folders.json", "data/leagues/test-fence/unmatched-names.json",
                    "site/data/test-fence/teams.json", "site/data/test-fence/players.json",
                    "site/data/test-fence/teams/tf--alpha.json", "site/data/test-fence/conferences/tfa.json",
                    "data/cache/test-fence--fence-probe.html"):
            self.assertIn(rel, self.after, rel)
        self.assertTrue(os.path.isdir(os.path.join(self.root, "data", "leagues", "test-fence", "pbp")))

    def test_ids_are_qualified(self):
        self.assertEqual(sorted(self.report["teams"]), [f"tf--{n}" for n in
                         ("alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel")])
        bare = {"alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "zulu-state", "outside-tech", "asu"}
        for rel in self.after:
            if rel.startswith("site/data/test-fence/") and rel.endswith(".json"):
                with open(os.path.join(self.root, rel)) as f:
                    found = bare & set(strings(json.load(f)))
                self.assertFalse(found, f"{rel}: bare ids {sorted(found)}")

    def test_live_folder_keys_name_the_sport(self):
        with open(os.path.join(self.root, "data", "leagues", "test-fence", "live-folders.json")) as f:
            self.assertEqual(sorted(json.load(f)), ["alpha.example/mhockey", "bravo.example/mhockey"])
        self.assertEqual(self.report["folders"], {"alpha.example": "alphafold", "bravo.example": None})

    def test_names_resolve_exactly_and_the_rest_are_reported(self):
        self.assertEqual(set(self.report["unmatched"]), UNPLACED)         # every registry name in the corpus placed
        with open(os.path.join(self.root, "data", "leagues", "test-fence", "unmatched-names.json")) as f:
            rep = json.load(f)
        self.assertEqual(rep["league"], LEAGUE)
        self.assertEqual(set(rep["names"]), UNPLACED)
        self.assertTrue(rep["names"]["Outside Tech"]["known_outside"])
        self.assertFalse(rep["names"]["Zulu State"]["known_outside"])
        b = self.report["parse_box"]
        self.assertEqual((b["home"], b["away"], b["gh"], b["ga"]), ("Bravo", "Alpha", 3, 2))

    def test_unplaced_games_are_left_out_of_the_ratings(self):
        with open(os.path.join(self.root, "data", "leagues", "test-fence", "ratings.json")) as f:
            R = json.load(f)
        self.assertEqual(sorted(R["teams"]), ["Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf", "Hotel"])
        self.assertEqual(sum(t["gp"] for t in R["teams"].values()), 2 * 12)     # the 12 league games, each counted twice


if __name__ == "__main__":
    unittest.main()
