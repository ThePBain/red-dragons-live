#!/usr/bin/env python3
# Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
"""The feed readers must agree on every saved game.

Four pieces of code read Sidearm play-by-play: the alert tracker (goal_list), the tagger
server (feed_events), feed_stats (player_events) and the odds model (odds.js walk). This runs
all of them on every saved game (box-score conversions, the saved live feed, and the alert
tracker's sample feeds from other schools) and checks them against each other and against
the official totals in the same feed.

  python3 test_feeds.py
"""
import glob
import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
import paths  # noqa: E402
TRACKER = paths.TRACKER
sys.path.insert(0, HERE)
sys.path.insert(0, TRACKER)

import feed_stats  # noqa: E402
import server      # noqa: E402
import tracker     # noqa: E402

GAMES = sorted(glob.glob(os.path.join(HERE, "sheets", "*.json"))) + [os.path.join(HERE, "games", "4840978.feed.json")]
SAMPLES = {  # other schools' live feeds kept by the alert tracker: file -> whose perspective
    "cortland-potsdam-2026-02-25.json": "cortland", "cortland-at-oswego-2026-02-28.json": "cortland",
    "nazareth-wilkes-ot-2026-03-21.json": "nazareth", "canton-buffstate-shootout-2026-02-21.json": "canton",
}
for f, team in SAMPLES.items():
    p = os.path.join(TRACKER, "samples", f)
    if os.path.exists(p):
        GAMES.append(p)


def team_for(path):
    return SAMPLES.get(os.path.basename(path), "cortland")


def walk(path):
    r = subprocess.run(["node", os.path.join(HERE, "tools", "feed_summary.js"), path, team_for(path)],
                       capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


class Agree(unittest.TestCase):
    def check(self, path):
        feed = json.load(open(path))
        team = team_for(path)
        name = os.path.basename(path)
        g = feed["Game"]
        us = "HomeTeam" if team in (g["HomeTeam"].get("Name") or "").lower() else "VisitingTeam"
        them = "VisitingTeam" if us == "HomeTeam" else "HomeTeam"
        so = tracker.shootout_made(feed)
        final_us, final_them = int(g[us]["Score"]), int(g[them]["Score"])   # shootouts aren't in it

        # 1. every reader sees the same goals, scored by the same team, in the same order
        alerts = ["us" if x["side"] == us else "them" for x in tracker.goal_list(feed["Plays"])]
        w = walk(path)
        self.assertEqual(w["goals"], alerts, f"{name}: odds model vs alert tracker goals")
        self.assertEqual((w["us"], w["them"]), (final_us, final_them), f"{name}: odds model score vs feed final")
        if team == "cortland":
            ev = server.feed_events(feed)["events"]
            srv = [e["team"] for e in ev if e["type"] == "Goal" and "shootout" not in e["text"].lower()]
            self.assertEqual(srv, alerts, f"{name}: tagger server vs alert tracker goals")

        # 2. shots on goal: the odds model's count matches the official player totals
        sog = {s: sum(int(r.get("Shots") or 0) for r in feed["Stats"][s]["PlayerGroups"]["Skaters"]["Values"])
               for s in (us, them)}
        if so:   # official totals include the shootout round; game shots don't
            last = max(p["Period"] for p in feed["Plays"] if p["Type"] in ("Shot", "Goal")
                       and "shootout" not in (p.get("Narrative") or "").lower())
            for s_ in (us, them):
                sog[s_] = sum(int(ps["Values"].get("Shots") or 0) for ps in feed["Stats"][s_].get("PeriodStats", [])
                              if str(ps["Values"].get("Period")).isdigit() and int(ps["Values"]["Period"]) <= last)
        self.assertEqual(w["shots"]["us"], sog[us], f"{name}: our shots on goal")
        self.assertEqual(w["shots"]["them"], sog[them], f"{name}: their shots on goal")

        # 3. the game ends where it should
        self.assertTrue(w["final"], f"{name}: odds model saw the end of the game")

        # 4. feed_stats credits each player with exactly their official goals and assists
        if team == "cortland" and not so:
            for r in feed["Stats"][us]["PlayerGroups"]["Skaters"]["Values"]:
                tags = [e["tag"] for e in feed_stats.player_events(feed, us, r["Uni"])]
                self.assertEqual(tags.count("GOAL"), int(r["Goals"] or 0), f"{name} #{r['Uni']} goals")
                self.assertEqual(tags.count("ASSIST"), int(r["Assists"] or 0), f"{name} #{r['Uni']} assists")


for _p in GAMES:
    def _t(self, p=_p):
        self.check(p)
    setattr(Agree, "test_" + os.path.basename(_p).replace(".json", "").replace("-", "_").replace(".", "_"), _t)


if __name__ == "__main__":
    unittest.main(verbosity=1)
