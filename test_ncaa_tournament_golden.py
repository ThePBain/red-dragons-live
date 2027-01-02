#!/usr/bin/env python3
"""Conference-tournament goldens: ncaa.simulate inside the 2025-26 conference tournaments, byte for byte.
    python3 test_ncaa_tournament_golden.py            compare (part of the gate)
    python3 test_ncaa_tournament_golden.py --record   write the goldens again (only when the model changes on purpose)

fixtures/ncaa/what-matters-head.json is cut in January, before any tournament game, so it never plays a
real tournament result. These are cut inside the tournaments (DESIGN.md 12.4, "tournament goldens first"),
so the real-results path of ncaa.conference_tournament runs: real games decide their matchups in date
order, and a team that lost a real single game is out. Every one of the five format codes has real games
played by 2026-03-01, as has the seeded-by-record automatic bid (AQ_FORMATS: LEC and MASCAC, with the
2026-27 field applied to the 2025-26 season).
- The season: ncaa.past_games("2025-26") (data/ncaa-fixtures/2025-26.json plus fixtures/ncaa/2025-26-added.json,
  which holds tournament games the frozen file lacks), played = games before the cut, the rest to play;
  ratings fixtures/ncaa/ratings.json; seed 11, 1000 simulations (what-matters-head.json's count; production
  runs 6000), per_team on, no tiebreaker mini-games (as test_league_pages.py), PYTHONHASHSEED=0.
- Each golden holds simulate's whole result (less "rules" and "conference_rules", fixed text that isn't
  simulated) and, per conference tournament, how many of the simulations had each team seeded at each seed,
  playing in each round and winning the title, and how many matchups real games, a real tie (higher seed
  through), the out-after-a-real-loss rule and simulated games decided. Rounds are counted by replaying
  each simulated tournament from what conference_tournament returned (the simulated games, in the order
  played) and the real games, with the bracket written out here; a tournament that doesn't replay is a failure.
- 2026-02-28-made-up is the 02-28 cut with three real results changed, for the paths the real 2025-26
  tournaments never take: no real tournament game was tied, and the one real overtime game of an NCHA
  quarterfinal series (Lake Forest v Marian) is 4 v 5 in the real bracket but 4 v 6 in every simulation.
  Utica 1-0 Manhattanville (Feb 25, UCHC quarterfinal, 3 v 6 in every simulation) becomes 1-1 with no
  shootout winner (the higher seed goes through), Concordia Wisconsin 5-1 Aurora (Feb 21, game 2 of an
  NCHA quarterfinal series, 2 v 7 in every simulation) becomes a 1-2 Aurora overtime win (3 points to 2:
  Concordia Wisconsin through without the mini-game), and Adrian 6-1 Trine (Feb 21, game 2 of the NCHA
  1 v 8 series) becomes 1-1 with Trine winning the shootout (the shootout winner goes through that game,
  the series is 2 points to 2 and goes to a mini-game).
- Known data error, pinned as is: MIAC's real first round, Gustavus Adolphus 2-0 Bethel on 2026-02-25, is
  flagged post=False, conf=True in data/ncaa-fixtures/2025-26.json, so it counts as a regular-season game.
  MIAC's real results reach conference_tournament only through the out rule (no real game decides a MIAC
  matchup in any cut), and Bethel, who really lost that game, reaches simulated MIAC finals (367 of 1000 at
  2026-03-01). five_byes3 is still covered by CNE's real games. The game is after the January cut, so fixing
  the flag changes what-matters-head.json and all of these goldens: a separate follow-up (fix the flag, then
  record the goldens again on purpose), not done here."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
import ncaa      # noqa: E402

GOLD = os.path.join(HERE, "fixtures", "ncaa", "tournament")
SIMS = 1000          # what-matters-head.json's count
SEED = 11
CASES = {   # name -> cut (played: games before it; today: the cut), the field's season, made-up results
    "2026-02-25": {"cut": "2026-02-25"},
    "2026-02-28": {"cut": "2026-02-28"},
    "2026-03-01": {"cut": "2026-03-01"},
    "2026-03-01-fields-2026-27": {"cut": "2026-03-01", "fields": "2026-27"},
    "2026-02-28-made-up": {"cut": "2026-02-28", "edits": [
        ("2026-02-25", "Utica", "Manhattanville", {"gh": 1, "ga": 1}),
        ("2026-02-21", "Concordia Wisconsin", "Aurora", {"gh": 1, "ga": 2, "ot": True}),
        ("2026-02-21", "Adrian", "Trine", {"gh": 1, "ga": 1, "so_winner": "away"})]},
}

# Each format's bracket, in the order the games are played: rounds of matchups; a slot is a seed (1 = top),
# a game's winner ("w", round, game), or, after reseeding, the lowest / highest seeded of some games' winners.
W = lambda r, g: ("w", r, g)
BRACKETS = {
    "six_byes2_reseed": [("quarterfinals", [(3, 6), (4, 5)]),
                         ("semifinals", [(1, ("lowest", 0, (0, 1))), (2, ("highest", 0, (0, 1)))]),
                         ("final", [(W(1, 0), W(1, 1))])],
    "five_byes3": [("first round", [(4, 5)]), ("semifinals", [(1, W(0, 0)), (2, 3)]), ("final", [(W(1, 0), W(1, 1))])],
    "four": [("semifinals", [(1, 4), (2, 3)]), ("final", [(W(0, 0), W(0, 1))])],
    "eight_one_site": [("quarterfinals", [(1, 8), (4, 5), (2, 7), (3, 6)]),
                       ("semifinals", [(W(0, 0), W(0, 1)), (W(0, 2), W(0, 3))]), ("final", [(W(1, 0), W(1, 1))])],
    "eight_series": [("quarterfinals", [(1, 8), (4, 5), (2, 7), (3, 6)]),
                     ("semifinals", [(W(0, 0), W(0, 1)), (W(0, 2), W(0, 3))]), ("final", [(W(1, 0), W(1, 1))])],
}
SERIES = {"eight_series": {0}}      # rounds played as two-game series (2 a win, 1 an overtime loss, then a mini-game)


class Replay:
    """One simulated tournament told again from its outcome: the real games (as conference_tournament takes
    them), the simulated games it returned in the order played, and the champion it named."""

    def __init__(self, fmt, seeds, real, sim, champ):
        self.rank = {t: i for i, t in enumerate(seeds)}
        self.seeds, self.sim, self.how = seeds, list(sim), {"real": 0, "real_tie": 0, "out": 0, "simulated": 0}
        self.real = {}
        for g in sorted(real, key=lambda g: g["date"]):
            self.real.setdefault(frozenset((g["home"], g["away"])), []).append(g)
        self.out = set() if fmt == "eight_series" else {g["away"] if g["gh"] > g["ga"] else g["home"]
                                                        for g in real if g["gh"] != g["ga"]}
        self.rounds = []
        for k, (name, games) in enumerate(BRACKETS[fmt]):
            teams = [tuple(self.slot(s) for s in pair) for pair in games]
            self.rounds.append((name, teams, [self.series(*p) if k in SERIES.get(fmt, ()) else self.play(*p)
                                              for p in teams]))
        if self.sim:
            raise AssertionError(f"{len(self.sim)} simulated games left over: {self.sim[0]}")
        if self.rounds[-1][2][0] != champ:
            raise AssertionError(f"the bracket's champion is {self.rounds[-1][2][0]}, conference_tournament's {champ}")

    def slot(self, s):
        if isinstance(s, int):
            return self.seeds[s - 1]
        if s[0] == "w":
            return self.rounds[s[1]][2][s[2]]
        won = [self.rounds[s[1]][2][i] for i in s[2]]
        return (max if s[0] == "lowest" else min)(won, key=self.rank.get)

    def real_game(self, x, y):
        q = self.real.get(frozenset((x, y)))
        if not q:
            return None
        g = q.pop(0)
        if g["gh"] == g["ga"]:
            self.how["real_tie"] += 1
            w = {"home": g["home"], "away": g["away"]}.get(g.get("so_winner")) or min((x, y), key=self.rank.get)
        else:
            self.how["real"] += 1
            w = g["home"] if g["gh"] > g["ga"] else g["away"]
        return w, g

    def simulated(self, x, y):
        if not self.sim:
            raise AssertionError(f"no simulated game left for {x} v {y}")
        g = self.sim.pop(0)
        if {g["home"], g["away"]} != {x, y}:
            raise AssertionError(f"the bracket has {x} v {y} next; conference_tournament played {g['home']} v {g['away']}")
        self.how["simulated"] += 1
        return (g["home"] if g["gh"] > g["ga"] else g["away"]), g

    def play(self, x, y):
        a = self.real_game(x, y)
        if a:
            return a[0]
        if (x in self.out) != (y in self.out):
            self.how["out"] += 1
            return y if x in self.out else x
        return self.simulated(x, y)[0]

    def series(self, hi, lo):
        pts = {hi: 0, lo: 0}
        for _ in range(2):
            w, g = self.real_game(hi, lo) or self.simulated(hi, lo)
            pts[w] += 2
            if g.get("ot"):
                pts[lo if w == hi else hi] += 1
        if pts[hi] == pts[lo]:
            return (self.real_game(hi, lo) or self.simulated(hi, lo))[0]
        return max(pts, key=pts.get)


class Tally:
    """Counts of every conference tournament over the simulations (conference_tournament, wrapped)."""

    def __init__(self):
        self.confs, self.errors = {}, []

    def wrap(self, real_ct):
        def conference_tournament(conf, seeds, S, real=(), fmt=None, **kw):
            champ, games = real_ct(conf, seeds, S, real, fmt, **kw)
            f = fmt or ncaa.CONF_RULES[conf]["format"]
            try:
                r = Replay(f, list(seeds), real, games, champ)
            except AssertionError as e:
                self.errors.append(f"{conf}: {e}")
                return champ, games
            c = self.confs.setdefault(conf, {"format": f, "tournaments": 0, "seed": {}, "rounds": {}, "champion": {},
                                             "decided_by": {k: 0 for k in r.how}})
            c["tournaments"] += 1
            for i, t in enumerate(seeds):
                c["seed"].setdefault(t, [0] * len(seeds))[i] += 1
            for name, teams, _ in r.rounds:
                rd = c["rounds"].setdefault(name, {})
                for t in (t for pair in teams for t in pair):
                    rd[t] = rd.get(t, 0) + 1
            c["champion"][champ] = c["champion"].get(champ, 0) + 1
            for k, v in r.how.items():
                c["decided_by"][k] += v
            return champ, games
        return conference_tournament


def season(case):
    games = ncaa.past_games("2025-26")
    for day, home, away, change in case.get("edits", ()):
        hit = [g for g in games if (g["date"], g["home"], g["away"]) == (day, home, away)]
        assert len(hit) == 1 and hit[0]["post"], hit
        games = [dict(g, **change) if g is hit[0] else g for g in games]
    cut = case["cut"]
    played = [g for g in games if g["date"] < cut]
    remaining = [{k: g[k] for k in ("date", "home", "away", "conf", "neutral", "post")} for g in games if g["date"] >= cut]
    return played, remaining


def run(name):
    """(the golden's text, replay problems) for one case."""
    case = CASES[name]
    with open(os.path.join(HERE, "fixtures", "ncaa", "ratings.json")) as f:
        R = json.load(f)
    played, remaining = season(case)
    tally = Tally()
    saved = (list(ncaa.MINIS), ncaa.conference_tournament, dict(ncaa.FIELDS))
    ncaa.MINIS[:] = []
    ncaa.conference_tournament = tally.wrap(saved[1])
    if case.get("fields"):
        ncaa.FIELDS[ncaa.season_of(case["cut"])] = ncaa.FIELDS[case["fields"]]
    try:
        out = ncaa.simulate(played, remaining, R, sims=SIMS, seed=SEED, today=case["cut"], per_team=True)
    finally:
        ncaa.MINIS[:], ncaa.conference_tournament = saved[0], saved[1]
        ncaa.FIELDS.clear()
        ncaa.FIELDS.update(saved[2])
    for k in ("rules", "conference_rules"):
        del out[k]
    doc = {"case": name, "cut": case["cut"], "fields": case.get("fields") or ncaa.season_of(case["cut"]),
           "edits": case.get("edits"), "seed": SEED, "sims": SIMS, "simulate": out, "tournaments": tally.confs}
    return json.dumps(doc, sort_keys=True, separators=(",", ":")) + "\n", tally.errors


def first_difference(a, b, path="$"):
    """Where two JSON values first differ (for the failure message)."""
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                return f"{path}.{k}: {'missing' if k not in a else a[k]!r:.80} vs {'missing' if k not in b else b[k]!r:.80}"
            d = first_difference(a[k], b[k], f"{path}.{k}")
            if d:
                return d
        return None
    if isinstance(a, list) and isinstance(b, list):
        for i, (x, y) in enumerate(zip(a, b)):
            d = first_difference(x, y, f"{path}[{i}]")
            if d:
                return d
        return None if len(a) == len(b) else f"{path}: {len(a)} items vs {len(b)}"
    return None if a == b else f"{path}: {a!r:.80} vs {b!r:.80}"


class TournamentGoldens(unittest.TestCase):
    def check(self, name):
        got, errors = run(name)
        self.assertEqual(errors[:3], [], f"{name}: a simulated tournament doesn't replay on its bracket")
        with open(os.path.join(GOLD, name + ".json")) as f:
            want = f.read()
        if got != want:
            self.fail(f"{name}: differs from the golden at {first_difference(json.loads(got), json.loads(want))} (got vs golden)")

    def test_2026_02_25(self):
        self.check("2026-02-25")

    def test_2026_02_28(self):
        self.check("2026-02-28")

    def test_2026_03_01(self):
        self.check("2026-03-01")

    def test_2026_03_01_with_the_2026_27_field(self):
        self.check("2026-03-01-fields-2026-27")

    def test_2026_02_28_with_a_tied_game_and_a_series_overtime(self):
        self.check("2026-02-28-made-up")


def record():
    os.makedirs(GOLD, exist_ok=True)
    for name in CASES:
        text, errors = run(name)
        if errors:
            sys.exit(f"{name}: not written, a tournament doesn't replay: {errors[:3]}")
        with open(os.path.join(GOLD, name + ".json"), "w") as f:
            f.write(text)
        print("wrote", os.path.join(GOLD, name + ".json"), len(text), "bytes")


if __name__ == "__main__":
    if os.environ.get("PYTHONHASHSEED") != "0":           # the goldens were written with it (set order)
        os.execve(sys.executable, [sys.executable] + ["-W" + w for w in sys.warnoptions] + sys.argv,
                  dict(os.environ, PYTHONHASHSEED="0"))
    if "--record" in sys.argv:
        record()
    else:
        unittest.main()
