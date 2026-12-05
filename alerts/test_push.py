#!/usr/bin/env python3
"""App alerts (Web Push) end to end on this computer, no outside network:
   /usr/bin/python3 test_push.py          (needs the `cryptography` library; the Mac's /usr/bin/python3 has it)

  encryption     tracker.push_encrypt gives RFC 8291's own example byte for byte, and a message decrypted here
                 with an independent implementation (cryptography's HKDF) reads back
  signing        each push carries a VAPID token (RFC 8292) that verifies with the key's public half, for the
                 push service's own address, expiring within 24 hours
  a whole game   a fake push service (decrypts what it gets), a fake database (Supabase's REST answers) and a
                 replayed live feed, on 127.0.0.1: the tracker picks the game by who signed up, each phone gets
                 every alert for its team once (a phone with both teams gets one side), a phone whose address is
                 gone is deleted after the first alert, and a run that stops mid-game is resumed by the next run
                 without sending anything twice

The push key is a test key made for this run (in PUSH_TEST_KEY_DIR if set, else a temporary folder); it is
never the real one and never saved in the repo.
"""
import base64
import copy
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tracker  # noqa: E402

try:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
except ImportError:          # this file is not in the publish gate; run it with a Python that has the library
    sys.exit("test_push.py needs the cryptography library: run it with /usr/bin/python3 on the Mac")

u, b = tracker._unb64u, tracker._b64u
RAW = (serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def phone():
    """A phone's push keys: (private key, p256dh, auth) like a browser makes them."""
    k = ec.generate_private_key(ec.SECP256R1())
    return k, b(k.public_key().public_bytes(*RAW)), b(os.urandom(16))


def decrypt(body, ua_priv, auth):
    """What a phone does with a push (RFC 8291), written separately from the tracker's code."""
    salt, rs, n = body[:16], int.from_bytes(body[16:20], "big"), body[20]
    as_pub, ct = body[21:21 + n], body[21 + n:]
    assert rs >= 18 and len(ct) <= rs, "one record"
    ua_pub = ua_priv.public_key().public_bytes(*RAW)
    shared = ua_priv.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_pub))
    ikm = HKDF(hashes.SHA256(), 32, salt=u(auth), info=b"WebPush: info\x00" + ua_pub + as_pub).derive(shared)
    cek = HKDF(hashes.SHA256(), 16, salt=salt, info=b"Content-Encoding: aes128gcm\x00").derive(ikm)
    nonce = HKDF(hashes.SHA256(), 12, salt=salt, info=b"Content-Encoding: nonce\x00").derive(ikm)
    plain = AESGCM(cek).decrypt(nonce, ct, None).rstrip(b"\x00")
    assert plain.endswith(b"\x02"), "last-record mark"
    return plain[:-1]


def verify_vapid(header, endpoint, public_b64):
    """The push service's check of the Authorization header (RFC 8292). Returns the claims."""
    assert header.startswith("vapid "), header
    parts = dict(p.strip().split("=", 1) for p in header[6:].split(","))
    assert parts["k"] == public_b64, "the key's public half, as phones were given it"
    head, claims, sig = parts["t"].split(".")
    raw = u(sig)
    key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), u(parts["k"]))
    key.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
               f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
    assert json.loads(u(head)) == {"typ": "JWT", "alg": "ES256"}
    c = json.loads(u(claims))
    p = urllib.parse.urlparse(endpoint)
    assert c["aud"] == f"{p.scheme}://{p.netloc}", c
    assert 0 < c["exp"] - time.time() <= 24 * 3600, c
    assert c["sub"].startswith(("https://", "mailto:")), c
    return c


def test_key():
    """A push key for this run only, written where PUSH_TEST_KEY_DIR says (the session's scratch folder)."""
    k = ec.generate_private_key(ec.SECP256R1())
    pem = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                          serialization.NoEncryption()).decode()
    folder = os.environ.get("PUSH_TEST_KEY_DIR") or tempfile.mkdtemp(prefix="push-test-key-")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "test-vapid-private.pem"), "w") as f:
        f.write(pem)
    return pem, b(k.public_key().public_bytes(*RAW))


class Encryption(unittest.TestCase):
    def test_rfc_8291_example(self):
        # RFC 8291 section 5 and appendix A: the same keys, salt and text give the same bytes
        as_priv = ec.derive_private_key(int.from_bytes(u("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"), ec.SECP256R1())
        body = tracker.push_encrypt(
            "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4", "BTBZMqHH6r4Tts7J_aSIgg",
            b"When I grow up, I want to be a watermelon", salt=u("DGv6ra1nlYgDCS1FRnbzlw"), server_key=as_priv)
        self.assertEqual(b(body), "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWA"
                                  "mS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSx"
                                  "sj_Qulcy4a-fN")
        ua = ec.derive_private_key(int.from_bytes(u("q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94"), "big"), ec.SECP256R1())
        self.assertEqual(decrypt(body, ua, "BTBZMqHH6r4Tts7J_aSIgg"), b"When I grow up, I want to be a watermelon")

    def test_round_trip_and_fresh_keys_each_time(self):
        k, p256dh, auth = phone()
        msg = json.dumps({"title": "Goal", "body": "é · 3–2"}).encode()
        one, two = tracker.push_encrypt(p256dh, auth, msg), tracker.push_encrypt(p256dh, auth, msg)
        self.assertEqual(decrypt(one, k, auth), msg)
        self.assertNotEqual(one[:16], two[:16])                 # a new salt and server key for every message
        self.assertLess(len(one), 4096)
        with self.assertRaises(ValueError):
            tracker.push_encrypt(p256dh[:20], auth, msg)

    def test_signing(self):
        pem, public = test_key()
        v = tracker.Vapid(pem, "https://example.org")
        self.assertEqual(v.public, public)
        h = v.header("https://fcm.googleapis.com/fcm/send/abc")
        verify_vapid(h, "https://fcm.googleapis.com/fcm/send/abc", public)
        self.assertEqual(h, v.header("https://fcm.googleapis.com/fcm/send/other"))     # one token per service, reused
        self.assertNotEqual(h, v.header("https://web.push.apple.com/x"))
        with self.assertRaises(Exception):
            tracker.Vapid(ec.generate_private_key(ec.SECP384R1()).private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode(), "x")


class World:
    """127.0.0.1 standing in for Sidearm's feeds, Supabase and the push services."""

    def __init__(self, public_key):
        self.public = public_key
        self.rows = []              # push_subscriptions
        self.phones = {}            # endpoint id -> (private key, auth)
        self.inbox = {}             # endpoint id -> [decrypted payloads]
        self.tries = {}             # endpoint id -> pushes received (any answer)
        self.gone = set()           # endpoint ids that answer 410
        self.snaps, self.at = [], 0  # the feed being replayed and how far it has got
        self.step, self.clock = 0.1, None    # one play per `step` seconds of feed time, which runs only while asked
        self.lock = threading.Lock()
        world = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, code, data=None):
                raw = json.dumps(data).encode() if data is not None else b""
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                p = urllib.parse.urlparse(self.path)
                q = urllib.parse.parse_qs(p.query)
                if p.path.startswith("/feeds/"):
                    with world.lock:
                        if world.clock is not None:
                            world.at = min(1 + int((time.time() - world.clock) / world.step), len(world.snaps) - 1)
                        snap = world.snaps[world.at]
                    return self.reply(200, snap)
                if p.path == "/rest/v1/push_subscriptions":
                    assert self.headers.get("apikey") == "test-secret", "the database key"
                    want = q["team"][0]
                    teams = [want[3:]] if want.startswith("eq.") else [t.strip('"') for t in want[4:-1].split(",")]
                    with world.lock:
                        rows = sorted((r for r in world.rows if r["team"] in teams), key=lambda r: r["endpoint"])
                    off, lim = int(q["offset"][0]), int(q["limit"][0])
                    cols = q["select"][0].split(",")
                    return self.reply(200, [{c: r[c] for c in cols} for r in rows[off:off + lim]])
                self.reply(404)

            def do_DELETE(self):
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                gone = q["endpoint"][0][3:]
                with world.lock:
                    world.rows = [r for r in world.rows if r["endpoint"] != gone]
                self.reply(204)

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n)
                if self.path == "/rest/v1/rpc/push_team_counts":
                    counts = {}
                    with world.lock:
                        for r in world.rows:
                            counts[r["team"]] = counts.get(r["team"], 0) + 1
                    return self.reply(200, [{"team": t, "phones": c} for t, c in counts.items()])
                if self.path.startswith("/push/"):
                    pid = self.path.rsplit("/", 1)[1]
                    endpoint = world.base + self.path
                    try:
                        verify_vapid(self.headers["Authorization"], endpoint, world.public)
                        assert self.headers["Content-Encoding"] == "aes128gcm"
                        assert int(self.headers["TTL"]) > 0
                    except Exception as e:  # noqa: BLE001
                        return self.reply(403, {"error": str(e)})
                    with world.lock:
                        world.tries[pid] = world.tries.get(pid, 0) + 1
                        if pid in world.gone:
                            return self.reply(410)
                        k, auth = world.phones[pid]
                        world.inbox.setdefault(pid, []).append(json.loads(decrypt(body, k, auth)))
                    return self.reply(201)
                self.reply(404)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def add_phone(self, pid, *teams, gone=False):
        k, p256dh, auth = phone()
        self.phones[pid] = (k, auth)
        if gone:
            self.gone.add(pid)
        for t in teams:
            self.rows.append({"endpoint": f"{self.base}/push/{pid}", "p256dh": p256dh, "auth": auth, "team": t})

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def replay_titles(feed, side):
    """What a team's phones should get for a whole game, one play per look (as the fake feed advances)."""
    gs, t, out = {"side": side}, 1_000_000.0, []
    for snap in list(tracker.snapshots(feed))[1:]:
        t += 20
        tracker.note_activity(gs, snap, t)
        out += [a["title"] for a in tracker.process(snap, gs, "", t)]
    return out


class WholeGame(unittest.TestCase):
    """A game followed for app alerts from start to final, across two runs, on 127.0.0.1."""

    def setUp(self):
        self.pem, public = test_key()
        self.world = World(public)
        self.addCleanup(self.world.close)
        with open(os.path.join(HERE, "samples", "cortland-potsdam-2026-02-25.json"), encoding="utf-8") as f:
            feed = json.load(f)
        today = datetime.now(tracker.TZ)
        feed["Game"]["Date"] = today.strftime("%m/%d/%Y").lstrip("0").replace("/0", "/")     # as Sidearm writes it
        self.feed = feed
        self.world.snaps = list(tracker.snapshots(feed))
        start = (today - timedelta(minutes=10)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.board = {"date": today.date().isoformat(), "games": [
            {"start": start, "home": "Cortland", "away": "Potsdam", "home_id": "cortland", "away_id": "potsdam",
             "home_name": "Cortland", "away_name": "Potsdam", "home_team": "Cortland", "away_team": "Potsdam",
             "folder": "cortland", "final": None, "playoff": False,
             "pre": {"us": 3.0, "them": 2.0, "usShots": 35.0, "themShots": 25.0}}]}
        w = self.world
        w.add_phone("a", "potsdam")
        w.add_phone("b", "cortland")
        w.add_phone("c", "potsdam", "cortland")          # both teams: one side's alerts only
        w.add_phone("d", "potsdam", gone=True)           # turned alerts off: 410
        self.env = {"VAPID_PRIVATE_KEY": self.pem, "SUPABASE_SECRET_KEY": "test-secret", "SUPABASE_URL": w.base}
        self.saved = {k: getattr(tracker, k) for k in ("LIGHT_POLL", "PREGAME_POLL", "PUSH_TICK")}
        tracker.LIGHT_POLL, tracker.PREGAME_POLL, tracker.PUSH_TICK = 0.02, 0.02, 0.05
        self.feed_base = os.environ.get("TRACKER_FEED_BASE")
        os.environ["TRACKER_FEED_BASE"] = w.base + "/feeds"
        self.addCleanup(self.restore)

    def restore(self):
        for k, v in self.saved.items():
            setattr(tracker, k, v)
        if self.feed_base is None:
            os.environ.pop("TRACKER_FEED_BASE", None)
        else:
            os.environ["TRACKER_FEED_BASE"] = self.feed_base

    def hub(self, state, seconds):
        env, w = self.env, self.world
        allow = lambda e: e.startswith(w.base + "/push/")          # the fake push service stands in for the real ones
        return tracker.AppAlertGames(
            {"team_name": "Testville", "sport": "whockey"}, state, self.board,
            datetime.now(tracker.TZ) + timedelta(seconds=seconds),
            counts=lambda: tracker.push_team_counts(env["SUPABASE_SECRET_KEY"], url=env["SUPABASE_URL"]),
            push=lambda team, skip: tracker.WebPush(env=env, teams=[team], skip=skip, flag=True, allow=allow))

    def play(self, on):
        """Start or stop the feed's clock (stopped between runs, so the hand-over skips no plays)."""
        w = self.world
        with w.lock:
            if on and w.clock is None:
                w.clock = time.time() - (w.at - 1) * w.step if w.at else time.time()
            elif not on:
                w.clock = None

    def run_hub(self, state, seconds):
        hub = self.hub(state, seconds)
        self.play(True)
        hub.scan(datetime.now(tracker.TZ))
        deadline = time.time() + seconds + 60
        while any(t.is_alive() for t in hub.threads.values()) and time.time() < deadline:
            time.sleep(0.05)
        hub.finish(state)
        self.play(False)
        return hub

    def test_a_game_for_two_teams_across_two_runs(self):
        quiet = tracker.log
        tracker.log = lambda m: None
        try:
            state = {}
            self.run_hub(state, 4.0)                     # the first run's time is up mid-game (about play 40 of 165)
            first = {k: len(v) for k, v in self.world.inbox.items()}
            self.assertLess(self.world.at, len(self.world.snaps) - 1, "the first run should stop before the final")
            keys = sorted(state["push"])
            self.assertEqual(len(keys), 2)
            self.assertTrue(all(not state["push"][k]["games"][k].get("done") for k in keys), "resumed next run")
            state = json.loads(json.dumps(state))        # through the Actions cache (a JSON file)
            self.run_hub(state, 60)                      # the next run picks it up and finishes
            self.run_hub(state, 60)                      # a third run: the game is done, nothing happens
        finally:
            tracker.log = quiet
        inbox = self.world.inbox
        potsdam, cortland = replay_titles(self.feed, "VisitingTeam"), replay_titles(self.feed, "HomeTeam")
        self.assertTrue(potsdam[-1].startswith("FINAL: Potsdam 1, Cortland 4"), potsdam[-1])
        self.assertGreater(sum(first.values()), 0, "the first run sent some alerts")
        # every alert of the game once, in order, from each phone's team's side
        self.assertEqual([m["title"] for m in inbox["a"]], potsdam)
        self.assertEqual([m["title"] for m in inbox["b"]], cortland)
        # both teams: the home side's (Cortland's), in both runs, though Potsdam had more phones in the first
        self.assertEqual([m["title"] for m in inbox["c"]], cortland)
        self.assertEqual(inbox["a"][0]["title"], "Potsdam goal! Potsdam 1, Cortland 0")
        self.assertEqual(inbox["b"][0]["title"], "Potsdam goal: Cortland 0, Potsdam 1")
        # the phone that turned alerts off: tried once, then deleted (every team's row)
        self.assertEqual(self.world.tries.get("d"), 1)
        self.assertNotIn("d", inbox)
        self.assertFalse([r for r in self.world.rows if r["endpoint"].endswith("/d")])
        # what the push says: no followed player, a tap that opens the app's #today wherever it lives
        for m in inbox["a"]:
            self.assertEqual(m["url"], "./#today")
            self.assertNotRegex(m["body"], r"#\d+ ")
        goal = inbox["a"][0]["body"]
        if tracker.odds_js() and tracker.push_odds(self.feed, "VisitingTeam", {"us": 2.0, "them": 3.0}) is not None:
            self.assertIn("Win chance: Potsdam", goal)
            self.assertIn("· Cortland", goal)

    def test_a_cloud_run_with_app_alerts_writes_its_hand_over(self):
        # cloud_day with only app-alert games: it follows them, saves their state with its own, and (having run
        # only seconds) does not start another run
        import types
        w = self.world
        state_path = os.path.join(tempfile.mkdtemp(), "state.json")
        chain_path = state_path.replace("state.json", "chain.json")
        saved = (tracker.load_schedule, tracker.STATE_PATH, tracker.log)
        tracker.load_schedule, tracker.STATE_PATH, tracker.log = (lambda cfg: []), state_path, (lambda m: None)
        try:
            hub = self.hub(tracker.load_json(state_path, {}), 120)
            self.play(True)
            args = types.SimpleNamespace(dry_run=False, lookahead=75, max_minutes=2)
            chain = tracker.cloud_day({"ntfy_topic": "t", "team_name": "Testville"}, args, chain_path, hub=hub)
        finally:
            tracker.load_schedule, tracker.STATE_PATH, tracker.log = saved
        self.assertFalse(chain)
        state = tracker.load_json(state_path, {})
        self.assertEqual(len(state["push"]), 2)
        self.assertTrue(all(v["games"][k]["done"] for k, v in state["push"].items()))
        self.assertEqual(tracker.load_json(chain_path, {})["chain"], False)
        self.assertEqual(len(w.inbox["a"]), len(replay_titles(self.feed, "VisitingTeam")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
