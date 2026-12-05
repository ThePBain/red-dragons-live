#!/usr/bin/env python3
"""The health check's rules (cloud/health.py), with GitHub, the site and the alert channel faked: what gets
told and when (once, then weekly; new problems at once; one checker's message counts for the other), the
game-day note (90 to 60 minutes before puck drop, never "ready" after it), the Mac's hourly cadence, and
nothing tied to one team. No network.
    python3 test_cloud_health.py
"""
import importlib.util
import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))


def fresh_health():
    spec = importlib.util.spec_from_file_location("health_under_test", os.path.join(HERE, "cloud", "health.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.ROOT = os.path.join(tempfile.gettempdir(), "rdl-health-test-root")   # never this copy's update.log or files
    return m


def at(s):
    return datetime.fromisoformat(s).astimezone(timezone.utc)


SEASON = {"team": "Plattsburgh", "games": [
    {"id": "g1", "date": "2026-12-04", "start": "2026-12-04T16:00:00-05:00", "opponent": "Utica",
     "folder": "utica", "pre": {"win": 0.6}},
    {"id": "g0", "date": "2026-11-20", "start": "2026-11-20T19:00:00-05:00", "opponent": "Elmira", "final": True}]}


class Base(unittest.TestCase):
    def setUp(self):
        self.h = fresh_health()
        self.tmp = tempfile.mkdtemp(prefix="rdl-health-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        os.environ["HEALTH_STATE"] = os.path.join(self.tmp, "state.json")
        self.addCleanup(os.environ.pop, "HEALTH_STATE", None)
        self.sent = []
        self.history = []          # what the channel holds (the other checker's messages)
        self.runs = {}
        self.season = json.loads(json.dumps(SEASON))
        self.health = {"checks": []}
        h = self.h
        h.TOPIC = "fake"
        h.send = lambda title, msg, priority=3, tags=(): self.sent.append((title, msg, priority))
        h.ntfy_recent = lambda: list(self.history)
        h._runs = lambda wf, n: self.runs.get(wf, [])
        h.hold = lambda: None
        h.published = lambda: (None, None)
        self.known = []            # ops/known-problems.txt
        h.known_problems = lambda now=None: list(self.known)
        self.naps = []
        h.SLEEP = self.naps.append                              # the wait before sending (settle), not slept

        def no_github(path):
            raise AssertionError(f"a test asked GitHub for {path}")
        h.api = no_github
        files = {"data/season.json": lambda: self.season, "data/health.json": lambda: self.health,
                 "manifest.json": lambda: {"name": "Rinkside"}, "version.json": lambda: {"v": "x", "built": None}}
        h.load = lambda rel, default=None: files[rel]() if rel in files else default

    def check(self, when, **kw):
        return self.h.run(now=at(when), **kw)

    def titles(self):
        return [t for t, _m, _p in self.sent]


class Noise(Base):
    MISSING = {"name": "Missing scores", "ok": False,
               "detail": "1 game more than 2 days old with no score anywhere: 2026-10-24 Beloit at Lake Forest"}

    def test_a_known_problem_is_told_once_then_weekly(self):
        self.health["checks"] = [self.MISSING]
        self.check("2026-12-01T08:15:00-05:00")
        self.assertEqual(self.titles(), ["Rinkside needs a look"])
        for day in range(2, 9):                                  # the same problem every day: quiet
            self.check(f"2026-12-{day:02d}T08:15:00-05:00")
        self.assertEqual(len(self.sent), 1)
        self.check("2026-12-09T08:15:00-05:00")                  # 8 days on (GitHub's reminder)
        self.assertEqual(len(self.sent), 2)
        self.assertIn("weekly reminder", self.sent[-1][0])
        self.assertIn("(since Dec 1)", self.sent[-1][1])
        self.assertEqual(self.sent[-1][2], 3)                    # a reminder is quieter than news

    def test_changing_numbers_dont_make_it_new(self):
        self.health["checks"] = [{"name": "Team ratings", "ok": False, "detail": "110 box scores, refit 3 day(s) ago"}]
        self.check("2026-12-01T08:15:00-05:00")
        self.health["checks"] = [{"name": "Team ratings", "ok": False, "detail": "110 box scores, refit 4 day(s) ago"}]
        self.check("2026-12-02T08:15:00-05:00")
        self.assertEqual(len(self.sent), 1)

    def test_a_new_problem_goes_out_at_once_with_the_old_one_below(self):
        self.health["checks"] = [self.MISSING]
        self.check("2026-12-01T08:15:00-05:00")
        self.health["checks"] = [self.MISSING, {"name": "D3 scoreboard", "ok": False, "detail": "no games read"}]
        self.check("2026-12-01T09:15:00-05:00")
        self.assertEqual(len(self.sent), 2)
        self.assertIn("D3 scoreboard", self.sent[1][1])
        self.assertNotIn("Beloit", self.sent[1][1])              # the known one isn't repeated
        self.assertEqual(self.sent[1][2], 4)

    def test_a_fixed_problem_that_comes_back_is_new(self):
        self.health["checks"] = [self.MISSING]
        self.check("2026-12-01T08:15:00-05:00")
        self.health["checks"] = []
        self.check("2026-12-02T08:15:00-05:00")
        self.health["checks"] = [self.MISSING]
        self.check("2026-12-03T08:15:00-05:00")
        self.assertEqual(len(self.sent), 2)

    def test_the_other_checker_telling_counts(self):
        # the Mac sent it this morning; GitHub's daily run (with no memory of it) stays quiet
        self.health["checks"] = [self.MISSING]
        self.history = [(at("2026-12-01T07:02:00-05:00"), "Rinkside needs a look",
                         "• Missing scores: 1 game more than 2 days old with no score anywhere: 2026-10-24 Beloit at Lake Forest")]
        self.check("2026-12-01T08:15:00-05:00")
        self.assertEqual(self.sent, [])
        self.history = []                                        # and its memory now starts from the Mac's message
        self.check("2026-12-08T08:00:00-05:00")
        self.assertEqual(self.sent, [])
        self.check("2026-12-09T08:15:00-05:00")
        self.assertEqual(len(self.sent), 1)

    def test_the_mac_reminds_a_day_before_github(self):
        self.h.MODE = "mac"
        self.health["checks"] = [self.MISSING]
        self.check("2026-12-01T08:00:00-05:00")
        self.check("2026-12-08T08:00:00-05:00")
        self.assertEqual(len(self.sent), 2)

    def test_a_hold_is_told_instead_of_a_stuck_deploy(self):
        self.h.hold = lambda: "2026-12-04 10:00 rolled back to abc1234"
        self.h.published = lambda: self.fail("a held site isn't compared with Pages")
        found = self.h.problems(at("2026-12-04T10:30:00-05:00"), self.season, {"checks": []}, {"v": "x"})
        self.assertEqual(len(found), 1)
        self.assertIn("on hold", found[0])
        self.assertIn("rolled back to abc1234", found[0])

    def test_quiet_schedules_read_the_same_way(self):
        now = at("2026-12-03T16:00:00+00:00")
        runs = [{"event": "workflow_dispatch", "created_at": "2026-12-03T15:56:00Z"},
                {"event": "schedule", "created_at": "2026-12-02T18:39:00Z"}]
        self.assertAlmostEqual(self.h.quiet_hours(runs, now), 21.35, places=1)
        self.runs["season.yml"] = runs
        self.assertTrue(any("season update job on its schedule in 21 hours" in p
                            for p in self.h.problems(now, self.season, {"checks": []}, {})))
        self.h.MODE = "mac"                                       # the Mac leaves these two to cloudwatch.py
        self.assertFalse(any("season update" in p for p in self.h.problems(now, self.season, {"checks": []}, {})))


class GameDay(Base):
    """On the Mac's schedule (90 and 60 minutes before); GitHub's is 2 minutes later (the last test)."""
    def setUp(self):
        super().setUp()
        self.h.MODE = "mac"
        self.h.alert_job_on = lambda now=None: "on"

    def test_alert_job_off_is_not_ready(self):
        self.h.alert_job_on = lambda now=None: "off"
        self.check("2026-12-04T15:00:00-05:00", game_day_only=True)
        self.assertEqual(self.titles(), ["Game day: Plattsburgh vs Utica at 4:00 PM, not ready"])
        self.assertIn("Goal alerts: no alert run is waiting for the game yet", self.sent[0][1])

    def test_unknown_alerts_are_never_said_to_be_on(self):
        self.h.alert_job_on = lambda now=None: None             # GitHub couldn't be asked
        self.check("2026-12-04T14:35:00-05:00", game_day_only=True)
        self.assertNotIn("alerts on", self.sent[0][1])
        self.assertIn("couldn't ask GitHub", self.sent[0][1])
        self.assertEqual(self.titles(), ["Game day: Plattsburgh vs Utica at 4:00 PM, alerts not confirmed"])
        self.assertEqual(self.sent[0][2], 3)                     # not the quiet "all ready" note

    def test_ready_note_goes_out_before_puck_drop(self):
        self.check("2026-12-04T08:15:00-05:00")                  # the morning: no note yet
        self.assertEqual(self.sent, [])
        self.check("2026-12-04T14:35:00-05:00", game_day_only=True)
        self.assertEqual(self.titles(), ["Game day: Plattsburgh vs Utica at 4:00 PM"])
        self.assertEqual(self.sent[0][1], "Live stats feed found, win chances ready, alerts on.")
        self.check("2026-12-04T14:50:00-05:00", game_day_only=True)
        self.assertEqual(len(self.sent), 1)                      # once

    def test_never_says_ready_after_puck_drop(self):
        self.check("2026-12-04T16:12:00-05:00", game_day_only=True)
        self.assertEqual(self.titles(), ["Game day: Plattsburgh vs Utica at 4:00 PM: no check before puck drop"])
        self.assertIn("12 minutes after puck drop", self.sent[0][1])
        self.assertEqual(self.sent[0][2], 4)
        self.check("2026-12-04T16:30:00-05:00", game_day_only=True)
        self.assertEqual(len(self.sent), 1)

    def test_late_but_before_puck_drop_says_so(self):
        self.check("2026-12-04T15:40:00-05:00", game_day_only=True)
        self.assertIn("20 minutes before puck drop (later than planned)", self.sent[0][1])

    def test_not_ready_waits_for_the_planned_hour_then_says_what(self):
        self.season["games"][0]["folder"] = None
        self.assertEqual(self.check("2026-12-04T14:31:00-05:00", game_day_only=True), "waiting")
        self.assertEqual(self.sent, [])
        self.season["games"][0]["folder"] = "utica"              # found by the next build: plain "ready"
        self.check("2026-12-04T14:45:00-05:00", game_day_only=True)
        self.assertEqual(self.titles(), ["Game day: Plattsburgh vs Utica at 4:00 PM"])
        self.sent.clear()
        self.season["games"][0].update(id="g2", start="2026-12-04T19:00:00-05:00", folder=None)
        self.check("2026-12-04T18:00:00-05:00", game_day_only=True)
        self.assertEqual(self.titles(), ["Game day: Plattsburgh vs Utica at 7:00 PM, not ready"])
        self.assertIn("Live stats feed: not found yet", self.sent[0][1])

    def test_the_morning_check_lists_what_isnt_ready(self):
        self.season["games"][0]["pre"] = None
        self.check("2026-12-04T08:15:00-05:00")
        self.assertEqual(self.titles(), ["Rinkside needs a look"])
        self.assertIn("Game day: Plattsburgh vs Utica at 4:00 PM: win chances missing", self.sent[0][1])

    def test_one_note_between_github_and_the_mac(self):
        self.history = [(at("2026-12-04T14:31:00-05:00"), "Game day: Plattsburgh vs Utica at 4:00 PM", "ready")]
        self.check("2026-12-04T14:40:00-05:00", game_day_only=True)
        self.assertEqual(self.sent, [])

    def test_github_comes_two_minutes_after_the_mac(self):
        # the Mac and GitHub would otherwise both look at exactly 90 (and 60) minutes before puck drop
        self.h.MODE = "cloud"
        self.assertIsNone(self.check("2026-12-04T14:30:00-05:00", game_day_only=True))    # the Mac's minute
        self.assertIsNone(self.check("2026-12-04T14:31:00-05:00", game_day_only=True))
        self.assertEqual(self.sent, [])
        self.check("2026-12-04T14:32:00-05:00", game_day_only=True)                       # the Mac was off
        self.assertEqual(self.titles(), ["Game day: Plattsburgh vs Utica at 4:00 PM"])
        self.sent.clear()
        self.season["games"][0].update(id="g2", start="2026-12-04T19:00:00-05:00", folder=None)
        self.assertEqual(self.check("2026-12-04T18:00:00-05:00", game_day_only=True), "waiting")   # the Mac's 60
        self.check("2026-12-04T18:02:00-05:00", game_day_only=True)
        self.assertEqual(self.titles(), ["Game day: Plattsburgh vs Utica at 7:00 PM, not ready"])
        self.assertNotIn("later than planned", self.sent[0][1])


class BesideTheTracker(Base):
    """The note's job in a goal-alert run (alerts.yml): it looks each minute while the run's tracker runs
    and stops with it, so it never holds a finished run open; elsewhere (health.yml) it looks once."""

    def setUp(self):
        super().setUp()
        self.h.alert_job_on = lambda now=None: "on"
        os.environ["GITHUB_WORKFLOW_REF"] = "o/r/.github/workflows/alerts.yml@refs/heads/main"
        os.environ["GITHUB_RUN_ID"] = "77"
        self.addCleanup(os.environ.pop, "GITHUB_WORKFLOW_REF", None)
        self.addCleanup(os.environ.pop, "GITHUB_RUN_ID", None)
        self.clock = [0.0]
        self.slept = []
        self.states = ["on"]

        def tracker(run_id, now=None):
            self.assertEqual(run_id, "77")
            return self.states.pop(0) if len(self.states) > 1 else self.states[0]
        self.h.tracker_state = tracker

    def nap(self, s):
        self.slept.append(s)
        self.clock[0] += s

    def go(self, when, wait=340):
        self.clock[0] = at(when).timestamp()
        return self.h.game_day_run(wait, now=lambda: self.clock[0], sleep=self.nap)

    def test_waits_with_the_tracker_then_sends_in_the_window(self):
        r = self.go("2026-12-04T13:00:00-05:00")
        self.assertEqual(r, "sent: Game day: Plattsburgh vs Utica at 4:00 PM")
        self.assertTrue(all(s <= 30 for s in self.slept))      # a look every half minute
        self.assertEqual(self.clock[0], at("2026-12-04T14:32:00-05:00").timestamp())   # GitHub: 88 minutes before

    def test_stops_with_the_tracker_and_never_holds_the_run(self):
        # the tracker had nothing to follow and stopped: the note's job ends within one short look
        self.states = ["starting", "off"]
        self.assertIsNone(self.go("2026-12-04T13:00:00-05:00"))
        self.assertEqual(self.slept, [15])
        self.assertEqual(self.sent, [])

    def test_tracker_stopping_in_the_window_is_said_at_once(self):
        self.h.alert_job_on = lambda now=None: "off"
        self.states = ["off"]
        r = self.go("2026-12-04T14:35:00-05:00")                 # 85 minutes before: not waiting for 3:00
        self.assertEqual(r, "sent: Game day: Plattsburgh vs Utica at 4:00 PM, not ready")
        self.assertEqual(self.slept, [])

    def test_hours_ahead_it_waits_with_the_tracker_and_never_starts_a_look(self):
        chain = os.path.join(self.tmp, "look-chain.json")
        os.environ["HEALTH_CHAIN_FILE"] = chain
        self.addCleanup(os.environ.pop, "HEALTH_CHAIN_FILE", None)
        self.assertEqual(self.go("2026-12-04T09:40:00-05:00"), "sent: Game day: Plattsburgh vs Utica at 4:00 PM")
        self.assertTrue(all(s <= 30 for s in self.slept))
        self.assertIsNone(self.go("2026-12-05T07:00:00-05:00"))   # no game that day
        self.go("2026-12-04T07:00:00-05:00", wait=60)            # time up before the window: alerts.yml chains itself
        self.assertFalse(os.path.exists(chain))

    def test_outside_an_alert_run_it_looks_once(self):
        os.environ.pop("GITHUB_WORKFLOW_REF")
        self.h.tracker_state = lambda *a: self.fail("only an alert run looks at its own tracker")
        self.assertIsNone(self.go("2026-12-04T13:00:00-05:00", wait=0))
        self.assertEqual((self.slept, self.sent), ([], []))
        self.assertEqual(self.go("2026-12-04T14:35:00-05:00", wait=0), "sent: Game day: Plattsburgh vs Utica at 4:00 PM")


class TrackerState(Base):
    """Whether an alert job is on is read from its tracker step, never from a run being "in progress"."""
    NOW = "2026-12-04T19:00:00+00:00"

    def jobs(self, step_status, started="2026-12-04T18:50:00Z", job_status="in_progress"):
        return {"jobs": [{"name": "alerts", "status": job_status, "started_at": "2026-12-04T18:49:00Z", "steps": [
                    {"name": "Set up job", "status": "completed"},
                    {"name": "Follow today's games", "status": step_status, "started_at": started}]},
                {"name": "game-day-note", "status": "in_progress", "steps": []}]}

    def answer(self, by_run):
        def api(path):
            for rid, body in by_run.items():
                if f"/runs/{rid}/jobs" in path:
                    if isinstance(body, Exception):
                        raise body
                    return body
            raise AssertionError(path)
        self.h.api = api

    def test_a_note_in_a_run_whose_tracker_stopped_isnt_told_alerts_are_on(self):
        # the skeptic's case: a run started too early, its tracker stopped at once, the note's job still going
        os.environ["GITHUB_WORKFLOW_REF"] = "o/r/.github/workflows/alerts.yml@refs/heads/main"
        os.environ["GITHUB_RUN_ID"] = "5"
        self.addCleanup(os.environ.pop, "GITHUB_WORKFLOW_REF", None)
        self.addCleanup(os.environ.pop, "GITHUB_RUN_ID", None)
        self.runs["alerts.yml"] = [{"id": 5, "status": "in_progress"}]
        self.answer({5: self.jobs("completed")})
        self.assertEqual(self.h.alert_job_on(at(self.NOW)), "off")

    def test_a_tracker_running_past_its_first_minute_is_on(self):
        self.runs["alerts.yml"] = [{"id": 6, "status": "in_progress"}, {"id": 4, "status": "completed"}]
        self.answer({6: self.jobs("in_progress")})
        self.assertEqual(self.h.alert_job_on(at(self.NOW)), "on")

    def test_just_started_or_queued_is_only_starting(self):
        self.runs["alerts.yml"] = [{"id": 6, "status": "in_progress"}]
        self.answer({6: self.jobs("in_progress", started="2026-12-04T18:59:40Z")})
        self.assertEqual(self.h.alert_job_on(at(self.NOW)), "starting")
        self.runs["alerts.yml"] = [{"id": 7, "status": "queued"}]
        self.assertEqual(self.h.alert_job_on(at(self.NOW)), "starting")

    def test_no_runs_is_off_and_unreadable_is_unknown(self):
        self.runs["alerts.yml"] = [{"id": 4, "status": "completed"}]
        self.assertEqual(self.h.alert_job_on(at(self.NOW)), "off")
        self.h._runs = lambda wf, n: None
        self.assertIsNone(self.h.alert_job_on(at(self.NOW)))
        self.h._runs = lambda wf, n: [{"id": 6, "status": "in_progress"}]
        self.answer({6: RuntimeError("HTTP Error 502")})
        self.assertIsNone(self.h.alert_job_on(at(self.NOW)))


class OneMessageBetweenTwoCheckers(unittest.TestCase):
    """The Mac and GitHub aim at the same minutes; each reads the channel again just before sending."""

    def checker(self, mode, channel, other=None):
        h = fresh_health()
        h.MODE, h.TOPIC = mode, "fake"
        h.send = lambda title, msg, priority=3, tags=(): channel.append((at("2026-12-04T14:30:30-05:00"), title, msg))
        h.ntfy_recent = lambda: list(channel)
        h.alert_job_on = lambda now=None: "on"
        h.hold, h.published, h.known_problems = (lambda: None), (lambda: (None, None)), (lambda now=None: [])
        h._runs = lambda wf, n: []
        files = {"data/season.json": json.loads(json.dumps(SEASON)), "manifest.json": {"name": "Rinkside"},
                 "data/health.json": {"checks": [{"name": "D3 scoreboard", "ok": False, "detail": "no games read"}]},
                 "version.json": {"v": "x"}}
        h.load = lambda rel, default=None: files.get(rel, default)
        h.SLEEP = lambda s: None
        if other:                  # the other one sends just after this one first reads the channel
            done = []

            def recent():
                seen = list(channel)
                if not done:
                    done.append(1)
                    other()
                return seen
            h.ntfy_recent = recent
        return h

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rdl-health-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def state(self, name):
        os.environ["HEALTH_STATE"] = os.path.join(self.tmp, name)

    def test_the_game_day_note_goes_out_once(self):
        channel = []
        now = at("2026-12-04T14:30:00-05:00")

        def mac_now():
            self.state("mac.json")
            mac.run(game_day_only=True, now=now)
            self.state("cloud.json")
        mac = self.checker("mac", channel)
        cloud = self.checker("cloud", channel, other=mac_now)
        self.state("cloud.json")
        self.addCleanup(os.environ.pop, "HEALTH_STATE", None)
        cloud.run(game_day_only=True, now=now)
        self.assertEqual([t for _w, t, _m in channel], ["Game day: Plattsburgh vs Utica at 4:00 PM"])

    def test_a_new_problem_goes_out_once(self):
        channel = []
        now = at("2026-12-04T09:00:00-05:00")

        def mac_now():
            self.state("mac.json")
            mac.run(now=now)
            self.state("cloud.json")
        mac = self.checker("mac", channel)
        cloud = self.checker("cloud", channel, other=mac_now)
        self.state("cloud.json")
        self.addCleanup(os.environ.pop, "HEALTH_STATE", None)
        cloud.run(now=now)
        self.assertEqual([t for _w, t, _m in channel], ["Rinkside needs a look"])

    def test_the_mac_always_goes_first(self):
        h = fresh_health()
        self.assertLess(h.CLAIM["mac"][1], h.CLAIM["cloud"][0])


class KnownProblems(Base):
    MISSING = Noise.MISSING

    def test_a_known_problem_is_never_told_again(self):
        self.known = ["Beloit at Lake Forest"]
        self.health["checks"] = [self.MISSING]
        for day in range(1, 30):
            self.check(f"2026-12-{day:02d}T08:15:00-05:00")
        self.assertEqual(self.sent, [])

    def test_until_a_date_then_told(self):
        h = fresh_health()
        h.MODE, h.ROOT = "mac", self.tmp
        os.makedirs(os.path.join(self.tmp, "ops"))
        with open(os.path.join(self.tmp, "ops", "known-problems.txt"), "w") as f:
            f.write("# notes\n\nuntil 2026-12-05: Beloit at Lake Forest\nD3 scoreboard\n")
        self.assertEqual(h.known_problems(at("2026-12-05T12:00:00-05:00")), ["Beloit at Lake Forest", "D3 scoreboard"])
        self.assertEqual(h.known_problems(at("2026-12-06T12:00:00-05:00")), ["D3 scoreboard"])

    def test_github_reads_the_list_from_main(self):
        import base64
        h = fresh_health()
        asked = []
        h.api = lambda path: asked.append(path) or {"content": base64.b64encode(b"Beloit\n").decode()}
        self.assertEqual(h.known_problems(), ["Beloit"])
        self.assertEqual(asked, ["repos/{repo}/contents/ops/known-problems.txt?ref=main"])


class SendFails(Base):
    MISSING = Noise.MISSING

    def failing(self):
        def send(*a, **k):
            raise self.h.SendFailed("HTTP Error 500")
        self.h.send = send

    def test_the_mac_backs_off_and_counts_nothing_as_told(self):
        self.h.MODE = "mac"
        self.health["checks"] = [self.MISSING]
        self.failing()
        self.check("2026-12-04T09:00:00-05:00")                  # no crash
        s = self.h.load_state()
        self.assertEqual(s.get("problems", {}), {})
        self.assertIsNone(self.h.mac_due(at("2026-12-04T09:05:00-05:00"), s, {"games": []}))
        self.assertEqual(self.h.mac_due(at("2026-12-04T09:10:00-05:00"), s, {"games": []}), "full")
        self.h.send = lambda title, msg, priority=3, tags=(): self.sent.append((title, msg, priority))
        self.check("2026-12-04T09:10:00-05:00")
        self.assertEqual(self.titles(), ["Rinkside needs a look"])

    def test_github_fails_the_run(self):
        self.health["checks"] = [self.MISSING]
        self.failing()
        with self.assertRaises(SystemExit):
            self.check("2026-12-04T09:00:00-05:00")

    def test_a_note_that_didnt_go_out_isnt_counted_as_sent(self):
        self.h.alert_job_on = lambda now=None: "on"
        self.failing()
        self.check("2026-12-04T14:35:00-05:00", game_day_only=True)
        self.h.send = lambda title, msg, priority=3, tags=(): self.sent.append((title, msg, priority))
        self.check("2026-12-04T14:36:00-05:00", game_day_only=True)
        self.assertEqual(self.titles(), ["Game day: Plattsburgh vs Utica at 4:00 PM"])


class MacCadence(Base):
    def test_hourly_and_every_minute_of_the_note_window(self):
        s = {}
        self.assertEqual(self.h.mac_due(at("2026-12-04T09:00:00-05:00"), s, self.season), "full")
        s["full_check"] = self.h._iso(at("2026-12-04T09:00:00-05:00"))
        self.assertIsNone(self.h.mac_due(at("2026-12-04T09:30:00-05:00"), s, self.season))
        self.assertEqual(self.h.mac_due(at("2026-12-04T10:00:00-05:00"), s, self.season), "full")
        s["full_check"] = self.h._iso(at("2026-12-04T14:20:00-05:00"))
        self.assertIsNone(self.h.mac_due(at("2026-12-04T14:29:00-05:00"), s, self.season))
        self.assertEqual(self.h.mac_due(at("2026-12-04T14:31:00-05:00"), s, self.season), "game")
        s["game_notes"] = {"g1": self.h._iso(at("2026-12-04T14:31:00-05:00"))}
        self.assertIsNone(self.h.mac_due(at("2026-12-04T14:32:00-05:00"), s, self.season))


class ChannelDown(Base):
    def test_the_mac_tries_again_in_ten_minutes_not_every_minute(self):
        self.h.MODE = "mac"
        self.h.ntfy_recent = lambda: None
        self.check("2026-12-04T09:00:00-05:00")
        s = self.h.load_state()
        self.assertIsNone(self.h.mac_due(at("2026-12-04T09:05:00-05:00"), s, {"games": []}))
        self.assertEqual(self.h.mac_due(at("2026-12-04T09:10:00-05:00"), s, {"games": []}), "full")

    def test_github_fails_the_run_so_it_emails(self):
        self.h.ntfy_recent = lambda: None
        with self.assertRaises(SystemExit):
            self.check("2026-12-04T09:00:00-05:00")


class AnyTeam(unittest.TestCase):
    def test_no_team_or_address_in_the_code(self):
        with open(os.path.join(HERE, "cloud", "health.py")) as f:
            code = f.read()
        for word in ("Cortland", "cortland", "Red Dragons", "thepbain", "red-dragons-live"):
            self.assertNotIn(word, code)

    def test_site_address_from_the_repository(self):
        h = fresh_health()
        os.environ["GITHUB_REPOSITORY"] = "SomeOne/rink-app"
        self.addCleanup(os.environ.pop, "GITHUB_REPOSITORY", None)
        self.assertEqual(h.site_url(), "https://someone.github.io/rink-app/")

    def test_team_named_from_the_schedule(self):
        h = fresh_health()
        g, start = h.todays_game(SEASON, at("2026-12-04T12:00:00-05:00"))
        self.assertEqual(h.game_label(SEASON, g, start), "Game day: Plattsburgh vs Utica at 4:00 PM")
        self.assertEqual(h.game_label({"games": []}, g, start), "Game day: Utica at 4:00 PM")


class PhoneErrors(Base):
    CFG = {"url": "https://x.supabase.co", "key": "pub"}

    def reports(self, rows):
        """Phones' reports as the database's summary gives them (urlopen faked)."""
        import urllib.request
        from unittest import mock

        class Resp:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return json.dumps(rows).encode()
        seen = {}

        def fake(req, timeout=None):
            seen["url"] = req.full_url
            return Resp()
        p = mock.patch.object(urllib.request, "urlopen", fake)
        p.start()
        self.addCleanup(p.stop)
        return seen

    def test_off_until_set_up(self):
        self.assertEqual(self.h.client_errors({}), [])

    def test_errors_become_problems(self):
        seen = self.reports([{"message": "TypeError: x is undefined", "source": "game.js", "line": 120, "hits": 7}])
        out = self.h.client_errors({"errors": self.CFG})
        self.assertEqual(out, ["Phones hit a script error 7 time(s) in the last day: TypeError: x is undefined (game.js:120)"])
        self.assertTrue(seen["url"].endswith("/rest/v1/rpc/client_error_summary"))
        self.assertEqual(self.h.key(out[0]), self.h.key(out[0].replace("7 time", "9 time")))

    def test_one_bug_is_one_problem_whatever_the_version(self):
        # the version changes with every publish: the same game.js:565 error over 4 publishes is told once
        self.season["errors"] = self.CFG
        for i, v in enumerate(["1234567abcde", "a9876543210f", "0f0f0f0f0f0f", "abcdefabcdef"]):
            rows = [{"message": "TypeError: S.games is undefined", "source": "game.js", "line": 565,
                     "version": v, "hits": 3 + i}]
            self.reports(rows)
            self.check(f"2026-12-04T{9 + i:02d}:00:00-05:00")
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0][1].count("game.js:565"), 1)

    def test_a_phones_text_is_plain_and_never_a_link(self):
        self.reports([{"message": "Win big at spam.example.com now http://x.example/y www.z.example mail me@ex.co "
                                  "5551234567 ‮\u0007" + "x" * 200, "source": "app.js", "line": 3, "hits": 1}])
        line = self.h.client_errors({"errors": self.CFG})[0]
        for bad in ("spam.example.com", "http", "www.", "@", "5551234567", "‮", "\u0007"):
            self.assertNotIn(bad, line)
        self.assertIn("spam․example․com", line)          # still readable, never a link
        self.assertLessEqual(len(line.split(": ", 1)[1].rsplit(" (", 1)[0]), 100)

    def test_a_file_that_isnt_the_apps_isnt_shown(self):
        self.reports([{"message": "boom", "source": "evil.example/x", "line": 1, "hits": 1}])
        self.assertEqual(self.h.client_errors({"errors": self.CFG}),
                         ["Phones hit a script error 1 time(s) in the last day: boom"])

    def test_a_flood_is_said_as_such_not_listed(self):
        rows = [{"message": f"junk {chr(97 + i % 26)}{i}", "source": "app.js", "line": i + 1, "hits": 50 - i,
                 "kinds": 140} for i in range(20)]
        self.reports(rows)
        out = self.h.client_errors({"errors": self.CFG})
        self.assertEqual(len(out), 3)
        self.assertIn("also reported 138 other kinds of script error", out[2])
        self.assertIn("made-up reports", out[2])

    def test_news_made_only_of_phone_reports_comes_at_normal_priority(self):
        self.season["errors"] = self.CFG
        self.reports([{"message": "TypeError: x", "source": "game.js", "line": 1, "hits": 2}])
        self.check("2026-12-04T09:00:00-05:00")
        self.assertEqual(self.sent[-1][2], 3)
        self.health["checks"] = [{"name": "D3 scoreboard", "ok": False, "detail": "no games read"}]
        self.check("2026-12-04T10:00:00-05:00")
        self.assertEqual(self.sent[-1][2], 4)



class ReadyNow(Base):
    """After a "not ready" or "alerts not confirmed" note, one "ready now" once all of it is, before puck
    drop, from whichever checker sees it first."""
    LABEL = "Game day: Plattsburgh vs Utica at 4:00 PM"

    def setUp(self):
        super().setUp()
        self.h.MODE = "mac"
        self.on_from = None                                      # alerts are on from this moment
        self.h.alert_job_on = lambda now=None: "on" if self.on_from and now >= at(self.on_from) else "off"

    def test_ready_now_follows_a_not_ready_note_once(self):
        self.check("2026-12-04T15:00:00-05:00", game_day_only=True)
        self.assertEqual(self.titles(), [self.LABEL + ", not ready"])
        self.assertEqual(self.sent[0][2], 4)
        self.assertIn('"ready now" note follows', self.sent[0][1])
        self.check("2026-12-04T15:05:00-05:00", game_day_only=True)          # still off: nothing
        self.on_from = "2026-12-04T15:10:00-05:00"
        self.assertEqual(self.check("2026-12-04T15:10:00-05:00", game_day_only=True), "sent: " + self.LABEL + ": ready now")
        self.assertEqual(self.titles(), [self.LABEL + ", not ready", self.LABEL + ": ready now"])
        self.assertEqual(self.sent[1][2], 3)
        self.assertIn("alerts on", self.sent[1][1])
        self.check("2026-12-04T15:20:00-05:00", game_day_only=True)
        self.assertEqual(len(self.sent), 2)                                 # once

    def test_nothing_after_puck_drop_and_the_mac_stops_looking(self):
        self.check("2026-12-04T15:00:00-05:00", game_day_only=True)
        s = self.h.load_state()
        self.assertEqual(self.h.mac_due(at("2026-12-04T15:30:00-05:00"), dict(s, full_check=self.h._iso(at("2026-12-04T15:00:00-05:00"))),
                                        self.season), "game")                # keeps looking for the follow-up
        self.on_from = "2026-12-04T16:01:00-05:00"
        self.check("2026-12-04T16:01:00-05:00", game_day_only=True)
        self.assertEqual(len(self.sent), 1)                                 # the earlier note stands
        s = self.h.load_state()
        self.assertEqual(s.get("game_followups"), {})
        self.assertIsNone(self.h.mac_due(at("2026-12-04T16:02:00-05:00"), dict(s, full_check=self.h._iso(at("2026-12-04T15:30:00-05:00"))),
                                         self.season))

    def test_the_other_checkers_notes_count(self):
        self.history = [(at("2026-12-04T15:02:00-05:00"), self.LABEL + ", not ready", "• Goal alerts: no alert run")]
        self.on_from = "2026-12-04T15:10:00-05:00"
        self.check("2026-12-04T15:10:00-05:00", game_day_only=True)
        self.assertEqual(self.titles(), [self.LABEL + ": ready now"])
        self.sent.clear()
        self.h.save_state({})
        self.history.append((at("2026-12-04T15:10:00-05:00"), self.LABEL + ": ready now", "ok"))
        self.check("2026-12-04T15:12:00-05:00", game_day_only=True)
        self.assertEqual(self.sent, [])

    def test_alerts_not_confirmed_then_confirmed(self):
        self.h.alert_job_on = lambda now=None: None if now < at("2026-12-04T14:50:00-05:00") else "on"
        self.check("2026-12-04T14:35:00-05:00", game_day_only=True)
        self.check("2026-12-04T14:50:00-05:00", game_day_only=True)
        self.assertEqual(self.titles(), [self.LABEL + ", alerts not confirmed", self.LABEL + ": ready now"])

    def test_a_ready_note_has_no_follow_up(self):
        self.on_from = "2026-12-04T14:00:00-05:00"
        self.check("2026-12-04T14:35:00-05:00", game_day_only=True)
        self.check("2026-12-04T15:00:00-05:00", game_day_only=True)
        self.assertEqual(self.titles(), [self.LABEL])


class AnyName(Base):
    """A team or opponent with any character in its name: the note arrives as written, and a title another
    sender or reader mangled still counts as sent."""
    NAME = "St. John’s Café Łódź"

    def setUp(self):
        super().setUp()
        self.h.MODE = "mac"
        self.h.alert_job_on = lambda now=None: "on"
        self.season["games"][0]["opponent"] = self.NAME

    def test_goes_out_as_written(self):
        import urllib.request
        from unittest import mock
        h = fresh_health()
        h.TOPIC = "fake-topic"
        sent = []

        class Resp:
            def read(self):
                return b"{}"
        with mock.patch.object(urllib.request, "urlopen", lambda req, timeout=None: sent.append(req) or Resp()):
            h.send(f"Game day: Plattsburgh vs {self.NAME} at 4:00 PM", "Live stats feed found.", priority=2,
                   tags=("white_check_mark",))
        req = sent[0]
        self.assertEqual(req.full_url, "https://ntfy.sh/")
        body = json.loads(req.data.decode("utf-8"))
        self.assertEqual(body["title"], f"Game day: Plattsburgh vs {self.NAME} at 4:00 PM")
        self.assertEqual((body["topic"], body["priority"], body["tags"]), ("fake-topic", 2, ["white_check_mark"]))
        for k, v in req.header_items():
            v.encode("ascii")                                           # nothing outside plain ASCII in a header

    def test_a_mangled_title_still_counts_as_sent(self):
        label = f"Game day: Plattsburgh vs {self.NAME} at 4:00 PM"
        for seen in (label.encode("utf-8").decode("latin-1"),            # read as Latin-1
                     label.encode("latin-1", "replace").decode("latin-1"),   # "?" for each odd character
                     label.encode("ascii", "ignore").decode()):        # dropped
            self.sent.clear()
            self.h.save_state({})
            self.history = [(at("2026-12-04T14:30:00-05:00"), seen, "ready")]
            self.check("2026-12-04T14:35:00-05:00", game_day_only=True)
            self.assertEqual(self.sent, [], seen)

    def test_a_header_encoded_title_reads_as_written(self):
        import base64
        label = f"Game day: Plattsburgh vs {self.NAME} at 4:00 PM"
        enc = "=?UTF-8?B?" + base64.b64encode(label.encode("utf-8")).decode() + "?="
        self.assertEqual(self.h._decoded(enc), label)
        self.assertEqual(self.h._decoded("Plain title"), "Plain title")


class WaitingLook(Base):
    """health.yml's game-day looks: GitHub's schedule is often late or skips runs, so one look that GitHub
    starts on a game day waits for the note's window (and starts the next look when its own time is up);
    later looks end at once."""

    def setUp(self):
        super().setUp()
        self.h.alert_job_on = lambda now=None: "on"
        os.environ["GITHUB_WORKFLOW_REF"] = "o/r/.github/workflows/health.yml@refs/heads/main"
        os.environ["GITHUB_RUN_ID"] = "90"
        self.chain = os.path.join(self.tmp, "look-chain.json")
        os.environ["HEALTH_CHAIN_FILE"] = self.chain
        for k in ("GITHUB_WORKFLOW_REF", "GITHUB_RUN_ID", "HEALTH_CHAIN_FILE", "HEALTH_AFTER"):
            self.addCleanup(os.environ.pop, k, None)
        self.h.tracker_state = lambda *a: self.fail("only an alert run looks at its own tracker")
        self.clock = [0.0]
        self.slept = []

    def nap(self, s):
        self.slept.append(s)
        self.clock[0] += s

    def go(self, when, wait=340):
        self.clock[0] = at(when).timestamp()
        return self.h.game_day_run(wait, now=lambda: self.clock[0], sleep=self.nap)

    def chained(self):
        return os.path.exists(self.chain)

    def test_one_look_hours_ahead_waits_for_the_window(self):
        r = self.go("2026-12-04T11:05:00-05:00")
        self.assertEqual(r, "sent: Game day: Plattsburgh vs Utica at 4:00 PM")
        self.assertEqual(self.clock[0], at("2026-12-04T14:32:00-05:00").timestamp())   # GitHub: 88 minutes before
        self.assertTrue(all(s <= 600 for s in self.slept))      # naps, not one long sleep
        self.assertFalse(self.chained())

    def test_a_look_whose_time_runs_out_starts_the_next(self):
        # 7:05 AM for a 4 PM game: its 340 minutes end at 12:45, before the window (2:32)
        self.assertIsNone(self.go("2026-12-04T07:05:00-05:00"))
        self.assertEqual(self.sent, [])
        self.assertEqual(self.clock[0], at("2026-12-04T12:45:00-05:00").timestamp())
        self.assertTrue(self.chained())
        # the look it starts carries on, though the one that started it is still finishing
        os.remove(self.chain)
        os.environ.update(GITHUB_RUN_ID="95", HEALTH_AFTER="90")
        self.runs["health.yml"] = [{"id": 95, "status": "in_progress", "display_title": "Game-day look"},
                                   {"id": 90, "status": "in_progress", "display_title": "Game-day look"}]
        self.assertEqual(self.go("2026-12-04T12:46:00-05:00"), "sent: Game day: Plattsburgh vs Utica at 4:00 PM")
        self.assertFalse(self.chained())

    def test_time_up_with_the_follow_up_still_due_starts_the_next(self):
        self.h.alert_job_on = lambda now=None: "off"           # not ready at the planned hour (3:02)
        self.go("2026-12-04T12:05:00-05:00", wait=180)         # ends 3:05, before puck drop
        self.assertEqual(self.titles(), ["Game day: Plattsburgh vs Utica at 4:00 PM, not ready"])
        self.assertTrue(self.chained())

    def test_no_next_look_when_all_is_said(self):
        self.go("2026-12-04T14:00:00-05:00", wait=40)          # sent at 2:32, nothing follows
        self.assertEqual(self.titles(), ["Game day: Plattsburgh vs Utica at 4:00 PM"])
        self.assertFalse(self.chained())
        self.season["games"][0]["start"] = "2026-12-05T16:00:00-05:00"   # no game today
        self.assertIsNone(self.go("2026-12-04T07:05:00-05:00"))
        self.assertFalse(self.chained())

    def test_a_channel_that_fails_once_is_tried_again_in_the_window(self):
        answers = [None]                                         # ntfy doesn't answer the first time

        def recent():
            return answers.pop(0) if answers else list(self.history)
        self.h.ntfy_recent = recent
        r = self.go("2026-12-04T13:05:00-05:00")
        self.assertEqual(r, "sent: Game day: Plattsburgh vs Utica at 4:00 PM")
        self.assertEqual(self.clock[0], at("2026-12-04T14:33:00-05:00").timestamp())   # a minute later

    def test_a_note_the_channel_doesnt_take_is_sent_again(self):
        tries = []

        def send(title, msg, priority=3, tags=()):
            tries.append(title)
            if len(tries) < 3:
                raise self.h.SendFailed("HTTP Error 502")
            self.sent.append((title, msg, priority))
        self.h.send = send
        r = self.go("2026-12-04T13:05:00-05:00")
        self.assertEqual(r, "sent: Game day: Plattsburgh vs Utica at 4:00 PM")
        self.assertEqual(len(tries), 3)
        self.assertEqual(self.clock[0], at("2026-12-04T14:34:00-05:00").timestamp())

    def test_a_check_that_raises_is_tried_again(self):
        calls = []

        def alerts(now=None):
            calls.append(now)
            if len(calls) == 1:
                raise ValueError("GitHub said something odd")
            return "on"
        self.h.alert_job_on = alerts
        self.assertEqual(self.go("2026-12-04T13:05:00-05:00"), "sent: Game day: Plattsburgh vs Utica at 4:00 PM")
        self.assertEqual(len(calls), 2)

    def test_the_daily_check_starts_a_look_on_a_game_day(self):
        h = self.h
        self.assertTrue(h.look_wanted(at("2026-12-04T08:15:00-05:00")))
        self.assertTrue(h.start_next_look("today's game-day note is still ahead"))
        self.assertTrue(self.chained())
        # not when a look is already waiting (or queued), after puck drop, once said, or with no game
        self.runs["health.yml"] = [{"id": 99, "status": "queued", "display_title": "Game-day look"}]
        self.assertFalse(h.look_wanted(at("2026-12-04T08:15:00-05:00")))
        self.runs["health.yml"] = []
        self.assertFalse(h.look_wanted(at("2026-12-04T16:05:00-05:00")))
        h.save_state({"game_notes": {"g1": "2026-12-04T19:31:00+00:00"}})
        self.assertFalse(h.look_wanted(at("2026-12-04T14:40:00-05:00")))
        self.assertFalse(h.look_wanted(at("2026-12-05T08:15:00-05:00")))
        os.environ.pop("HEALTH_CHAIN_FILE")                     # anywhere but health.yml: nothing to start
        self.assertFalse(h.start_next_look("x"))

    def test_the_daily_run_asks_for_a_look_before_its_own_check(self):
        h = self.h
        h.look_wanted = lambda now=None: True
        seen = []
        h.run = lambda **k: seen.append(self.chained())
        h.main([])
        self.assertEqual(seen, [True])                          # asked for before the check (which may fail the run)
        os.remove(self.chain)
        h.look_wanted = lambda now=None: False
        h.main([])
        self.assertFalse(self.chained())
        os.environ.pop("HEALTH_CHAIN_FILE")                     # the Mac, or a check by hand: GitHub isn't asked
        h.look_wanted = lambda now=None: self.fail("asked GitHub outside health.yml")
        h.main([])

    def test_only_the_earliest_look_waits(self):
        self.runs["health.yml"] = [{"id": 90, "status": "in_progress", "display_title": "Game-day look"},
                                   {"id": 80, "status": "in_progress", "display_title": "Game-day look"}]
        self.assertIsNone(self.go("2026-12-04T12:05:00-05:00"))
        self.assertEqual((self.slept, self.sent), ([], []))
        # the daily check running at the same time, or an earlier look that has ended, doesn't count
        self.runs["health.yml"] = [{"id": 80, "status": "in_progress", "display_title": "Health check"},
                                   {"id": 70, "status": "completed", "display_title": "Game-day look"},
                                   {"id": 95, "status": "in_progress", "display_title": "Game-day look"}]
        self.assertEqual(self.go("2026-12-04T12:05:00-05:00"), "sent: Game day: Plattsburgh vs Utica at 4:00 PM")

    def test_after_a_not_ready_note_it_stays_for_the_follow_up(self):
        self.h.alert_job_on = lambda now=None: "on" if now >= at("2026-12-04T15:20:00-05:00") else "off"
        r = self.go("2026-12-04T12:05:00-05:00")
        self.assertEqual(self.titles(), ["Game day: Plattsburgh vs Utica at 4:00 PM, not ready",
                                         "Game day: Plattsburgh vs Utica at 4:00 PM: ready now"])
        self.assertEqual(r, "sent: Game day: Plattsburgh vs Utica at 4:00 PM: ready now")
        self.assertLessEqual(self.clock[0], at("2026-12-04T15:21:00-05:00").timestamp())

    def test_github_is_never_asked_inside_the_test_gate(self):
        import subprocess
        from unittest import mock
        h = fresh_health()
        with mock.patch.dict(os.environ, {"RDL_TEST_OFFLINE": "1", "GITHUB_REPOSITORY": "o/r"}), \
                mock.patch.object(subprocess, "run", lambda *a, **k: self.fail("ran gh")):
            with self.assertRaises(RuntimeError):
                h.api("repos/{repo}/actions/workflows/alerts.yml/runs")


class HealthWorkflow(unittest.TestCase):
    """health.yml as health.py expects it: looks named LOOK, a look's wait inside its job's time, and the
    step that starts the next look (or the daily check's look) wired to HEALTH_CHAIN_FILE and HEALTH_AFTER."""

    def setUp(self):
        with open(os.path.join(HERE, ".github", "workflows", "health.yml")) as f:
            self.wf = f.read()
        self.h = fresh_health()

    def job(self, name):
        import re
        m = re.search(r"^  " + name + r":\n(.*?)(?=^  \S|\Z)", self.wf, re.S | re.M)
        self.assertIsNotNone(m, name)
        return m.group(1)

    def test_looks_are_named_as_health_py_looks_for_them(self):
        self.assertIn(f"&& '{self.h.LOOK}' ||", self.wf.split("run-name:", 1)[1].split("\n", 1)[0])

    def test_a_look_waits_inside_its_time_and_starts_the_next(self):
        import re
        look = self.job("look")
        wait = int(re.search(r"--game-day --wait (\d+)", look).group(1))
        timeout = int(re.search(r"timeout-minutes: (\d+)", look).group(1))
        self.assertGreaterEqual(wait, 300)                       # hours, not a lucky 30-minute landing
        self.assertGreater(timeout, wait)                        # GitHub doesn't cut it off before the hand-over
        for name in ("look", "health"):
            j = self.job(name)
            self.assertIn("HEALTH_CHAIN_FILE: look-chain.json", j)
            self.assertIn("hashFiles('look-chain.json')", j)
            self.assertIn("gh workflow run health.yml", j)
            self.assertIn('-f kind=game -f after="$GITHUB_RUN_ID"', j)
            self.assertIn("actions: write", j)
        self.assertIn("HEALTH_AFTER: ${{ inputs.after }}", look)


class FreshData(unittest.TestCase):
    """A look that stays for hours reads the live site each time, so a build published meanwhile counts."""

    def setUp(self):
        self.h = fresh_health()
        self.h.ROOT = tempfile.mkdtemp(prefix="rdl-health-root-")
        self.addCleanup(shutil.rmtree, self.h.ROOT, ignore_errors=True)
        os.makedirs(os.path.join(self.h.ROOT, "data"))
        with open(os.path.join(self.h.ROOT, "data", "season.json"), "w") as f:
            json.dump({"from": "checkout"}, f)
        os.environ["RDL_SITE_URL"] = "https://site.example/app/"
        self.addCleanup(os.environ.pop, "RDL_SITE_URL", None)

    def read(self, site):
        import io
        import urllib.request
        from unittest import mock

        def urlopen(url, timeout=None):
            self.assertTrue(url.startswith("https://site.example/app/data/season.json?check="))
            if site is None:
                raise OSError("site down")
            return io.BytesIO(json.dumps(site).encode())
        with mock.patch.object(urllib.request, "urlopen", urlopen):
            return self.h.load("data/season.json", {})

    def test_waiting_look_reads_the_live_site_and_falls_back_to_its_copy(self):
        self.assertEqual(self.read({"from": "site"}), {"from": "checkout"})     # a one-off look: its copy
        real, self.h.load = self.h.load, (lambda rel, default=None: {})          # (no game: the run ends)
        self.h.game_day_run(340, now=lambda: 0, sleep=lambda s: None)
        self.h.load = real
        self.assertTrue(self.h.LIVE)
        self.assertEqual(self.read({"from": "site"}), {"from": "site"})
        self.assertEqual(self.read(None), {"from": "checkout"})                 # the site can't be read


if __name__ == "__main__":
    unittest.main()
