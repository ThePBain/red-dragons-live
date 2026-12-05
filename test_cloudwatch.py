#!/usr/bin/env python3
"""The Mac's backup for the goal-alert job (cloudwatch.py) on game days of any team with app alerts.
   python3 test_cloudwatch.py        (no network: a fake gh and a fake database answer)

test_tools.py (CloudWatch) covers the build team's games, the 5-minute and 20-minute rules and the stopped-
schedule message; this file covers the games of the teams phones signed up for, once app alerts are on.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime

import cloudwatch

BOARD = {"date": "2026-12-04", "games": [
    {"start": "2026-12-05T00:00:00Z", "home": "Williams", "away": "Middlebury", "home_id": "williams", "away_id": "middlebury",
     "home_name": "Williams", "away_name": "Middlebury", "final": None},
    {"start": "2026-12-04T23:00:00", "home": "Norwich", "away": "Castleton", "home_id": "norwich", "away_id": "castleton",
     "home_name": "Norwich", "away_name": "Castleton", "final": None},                     # no zone written: UTC
    {"start": "2026-12-04T17:00:00Z", "home": "Elmira", "away": "Utica", "home_id": "elmira", "away_id": "utica",
     "home_name": "Elmira", "away_name": "Utica", "final": {"home": 2, "away": 1}}]}


class AnyTeam(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        saved = (cloudwatch.LOG, cloudwatch._gh, cloudwatch.REPO)
        cloudwatch.LOG = os.path.join(self.tmp, "update.log")
        cloudwatch._gh = lambda: "/fake/gh"
        cloudwatch.REPO = "Someone/some-site"           # hermetic: whatever this copy's origin is (or none)
        self.addCleanup(lambda: (setattr(cloudwatch, "LOG", saved[0]), setattr(cloudwatch, "_gh", saved[1]),
                                 setattr(cloudwatch, "REPO", saved[2])))
        self.alert_runs = None
        self.path = lambda n: os.path.join(self.tmp, n)
        json.dump(BOARD, open(self.path("scoreboard.json"), "w"))
        json.dump({"url": "https://db.example", "publishable_key": "sb_publishable_x"}, open(self.path("supabase.json"), "w"))
        self.season({"games": [{"date": "2026-12-06", "team": "Utica", "start": "2026-12-06T16:00:00-05:00"}]})
        self.calls, self.reads, self.teams = [], [], ["castleton", "williams"]

    def season(self, data):
        json.dump(data, open(self.path("season.json"), "w"))

    def gh(self, cmd, **kw):
        self.calls.append(cmd[1:])
        fresh = [{"status": "completed", "createdAt": "2026-12-04T20:00:00Z", "event": "schedule"}]
        if cmd[1:3] == ["run", "list"] and self.alert_runs is not None and cmd[cmd.index("-w") + 1] == "alerts.yml":
            return subprocess.CompletedProcess(cmd, 0, json.dumps(self.alert_runs), "")
        return subprocess.CompletedProcess(cmd, 0, json.dumps(fresh if cmd[1:3] == ["run", "list"] else []), "")

    def fetch(self, url, key):
        self.reads.append((url, key))
        if self.teams is None:
            raise OSError("timed out")
        return [{"team": t} for t in self.teams]

    def at(self, iso):
        return cloudwatch.check(now=datetime.fromisoformat(iso), run=self.gh, season_path=self.path("season.json"),
                                state_path=self.path("state.json"), board_path=self.path("scoreboard.json"),
                                fetch=self.fetch, supabase_path=self.path("supabase.json"))["alerts"]

    def started(self):
        return [c for c in self.calls if c[:2] == ["workflow", "run"]]

    def test_app_alerts_off_only_the_build_team_counts(self):
        self.assertEqual(self.at("2026-12-04T17:00:00-05:00"), "no game")           # Norwich-Castleton is on, but
        self.assertEqual((self.started(), self.reads), ([], []))                     # app alerts are off: not ours

    def test_a_subscribed_teams_game_starts_the_alert_job(self):
        self.season({"games": [], "push": {"url": "u", "key": "k", "vapid_public_key": "B"}})
        self.assertEqual(self.at("2026-12-04T16:00:00-05:00"), "no game")           # 2 h before: too early
        self.assertEqual(self.at("2026-12-04T16:31:00-05:00"), "started")           # Castleton, 89 min before
        self.assertEqual(self.started(), [["workflow", "run", "alerts.yml", "-R", cloudwatch.REPO, "--ref", "main"]])
        self.assertIn("Castleton at Norwich", open(cloudwatch.LOG).read())
        self.assertEqual(set(self.reads), {("https://db.example", "sb_publishable_x")})  # the app's public key only

    def test_teams_nobody_follows_dont_count(self):
        self.season({"games": [], "push": {"url": "u"}})
        self.teams = ["middlebury"]                       # a team whose game is later (Williams-Middlebury, 7 PM)
        self.assertEqual(self.at("2026-12-04T17:00:00-05:00"), "no game")          # Norwich-Castleton is on: not theirs
        self.assertEqual(self.at("2026-12-04T17:20:00-05:00"), "no game")
        self.assertEqual(len(self.reads), 1)                                         # read at most every 30 minutes
        self.assertEqual(self.at("2026-12-04T17:35:00-05:00"), "started")          # 85 min before 7 PM
        self.assertEqual(len(self.reads), 2)

    def test_an_unreadable_list_counts_every_game(self):
        self.season({"games": [], "push": {"url": "u"}})
        self.teams = None
        self.assertEqual(self.at("2026-12-04T17:00:00-05:00"), "started")
        self.assertIn("couldn't read which teams have app alerts", open(cloudwatch.LOG).read())
        self.assertNotIn("sb_publishable_x", open(cloudwatch.LOG).read())

    def test_finished_games_dont_count(self):
        self.season({"games": [], "push": {"url": "u"}})
        self.teams = ["utica", "elmira"]
        self.assertEqual(self.at("2026-12-04T12:30:00-05:00"), "no game")



class OnlyGameDayRunsCount(unittest.TestCase):
    """A waiting or running test, dry or check run never starts the next run, so it doesn't stand in for one."""
    setUp, season, gh, fetch, at, started = AnyTeam.setUp, AnyTeam.season, AnyTeam.gh, AnyTeam.fetch, AnyTeam.at, AnyTeam.started

    def test_a_test_run_doesnt_hold_the_backup_back(self):
        self.season({"games": [{"date": "2026-12-04", "team": "Utica", "start": "2026-12-04T16:00:00-05:00"}]})
        self.alert_runs = [{"status": "queued", "createdAt": "2026-12-04T19:30:00Z", "event": "workflow_dispatch",
                            "displayTitle": "Game alerts (test)"},
                           {"status": "in_progress", "createdAt": "2026-12-04T19:29:00Z", "event": "workflow_dispatch",
                            "displayTitle": "Game alerts (dry)"}]
        self.assertEqual(self.at("2026-12-04T15:00:00-05:00"), "started")
        run_list = next(c for c in self.calls if c[:2] == ["run", "list"])
        self.assertIn("displayTitle", run_list[run_list.index("--json") + 1])

    def test_a_game_day_run_still_counts(self):
        self.season({"games": [{"date": "2026-12-04", "team": "Utica", "start": "2026-12-04T16:00:00-05:00"}]})
        for title in ("Game alerts (cloud)", "Game alerts", None):          # None/plain: named before the change
            self.calls, self.alert_runs = [], [{"status": "queued", "createdAt": "2026-12-04T19:30:00Z",
                                                "event": "schedule", "displayTitle": title}]
            if os.path.exists(self.path("state.json")):
                os.remove(self.path("state.json"))                          # a fresh look each time
            self.assertEqual(self.at("2026-12-04T15:00:00-05:00"), "running", title)
            self.assertEqual(self.started(), [])


if __name__ == "__main__":
    unittest.main()
