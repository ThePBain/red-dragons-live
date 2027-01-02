#!/usr/bin/env python3
"""Live phone alerts for college hockey games.

During each game this watches the home team's Sidearm live stats feed (the
same data the official "Live Stats" page shows) and sends goals, period ends
and the final: to the ntfy channel for the team in config.json, and, once app
alerts are switched on, as Web Push to every phone that turned alerts on for a
team in the app (any team; see alerts/README.md).

  tracker.py run              background loop; what launchd runs
  tracker.py cloud            one run of the GitHub job (with TRACKER_CHAIN_FILE: the whole game day)
  tracker.py schedule         upcoming games and which feed each one will use
  tracker.py test             send a test notification
  tracker.py replay FEED      replay a finished game and print the alerts it would send
  tracker.py watch FOLDER     follow one school's feed right now (for testing)
  tracker.py chain-check RUNS RUN_ID   the GitHub job: may the next run be started? (exit 10: no)

Standard library only for the ntfy alerts, so the system /usr/bin/python3 (3.9) runs it. Web Push also
needs the `cryptography` library (the alert workflow installs one pinned version).
"""

import argparse
import base64
import copy
import fcntl
import hashlib
import hmac
import html
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.environ.get("TRACKER_CONFIG") or os.path.join(HERE, "config.json")
STATE_PATH = os.environ.get("TRACKER_STATE") or os.path.join(HERE, "state.json")
CLOUD = bool(os.environ.get("TRACKER_CLOUD"))   # running on GitHub Actions (see cmd_cloud)
FEEDS_DIR = os.path.join(HERE, "feeds")  # one saved stat sheet per game, read by ~/Documents/rink-tracker
LOCK_PATH = os.path.join(HERE, ".tracker.lock")

TZ = ZoneInfo("America/New_York")  # schedule times are Eastern
UA = "Mozilla/5.0 (Macintosh) goal-alerts/1.0"
SIDES = ("HomeTeam", "VisitingTeam")

LIGHT_POLL = float(os.environ.get("TRACKER_POLL") or 20)   # seconds between feed checks during a game (env: rehearsals)
PREGAME_POLL = 60        # seconds between checks while waiting for the feed to show today's game
FULL_REFRESH = 120       # refetch the full play-by-play at least this often during a game
SCAN_EVERY = 300         # seconds between checks of the known feeds when the home school's feed is unknown
AGGREGATOR_EVERY = 1800  # Sidearm's all-schools game list is ~3.5 MB, so fetch it sparingly
SCHEDULE_REFRESH = 6 * 3600
WINDOW_BEFORE = timedelta(minutes=20)
WINDOW_AFTER = timedelta(hours=5)
QUIET_FINAL = 25 * 60    # 3rd period or later and the feed hasn't changed in this long: call it final
TIE_WAIT_SHORT_OT = 10 * 60  # tied after a 5-minute OT: wait this long for a shootout before calling a tie
CORRECTION_HOLD = 90     # a lower score must last this long to count as a goal taken off the board
MISSING_FEED_WARN = timedelta(minutes=40)
ARCHIVE_TAIL = 60 * 60   # keep re-saving the stat sheet this long after the final (scorers fix assists late)
ARCHIVE_EVERY = 5 * 60


def log(msg):
    print(f"{datetime.now(TZ):%Y-%m-%d %H:%M:%S} {msg}", flush=True)


# ---------------------------------------------------------------- storage

def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True)
    os.replace(tmp, path)


def load_config():
    cfg = load_json(CONFIG_PATH, None)
    if not cfg:
        sys.exit(f"Missing or unreadable {CONFIG_PATH}")
    if os.environ.get("NTFY_TOPIC"):          # the cloud keeps the topic in a secret, not in the repo
        cfg["ntfy_topic"] = os.environ["NTFY_TOPIC"]
    # the followed player's number: the FOCUS_PLAYER repository secret in the cloud, so it's never in the
    # public repo or the published site; on the Mac, config.json. Unset: no player lines.
    if (os.environ.get("FOCUS_PLAYER") or "").strip():
        cfg["focus_player"] = os.environ["FOCUS_PLAYER"].strip()
    if not cfg.get("ntfy_topic"):
        sys.exit("No ntfy topic: set ntfy_topic in config.json or NTFY_TOPIC")
    return cfg


# ---------------------------------------------------------------- http

def fetch_text(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace"), r.geturl()


def fetch_json(url, timeout=20):
    text, _ = fetch_text(url, timeout)
    return json.loads(text.lstrip("﻿"))


def feed_url(folder, sport, detail):
    # detail=game is ~4 KB (scores, period, last 5 plays); detail=full adds play-by-play and stats
    base = os.environ.get("TRACKER_FEED_BASE") or "https://sidearmstats.com"   # env: game-day rehearsals
    return f"{base}/{folder}/{sport}/game.json?detail={detail}"


def fetch_feed(folder, sport, detail):
    return fetch_json(feed_url(folder, sport, detail))


# ---------------------------------------------------------------- ntfy

def send_ntfy(cfg, alert):
    body = {
        "topic": cfg["ntfy_topic"],
        "title": alert["title"],
        "message": alert["message"],
        "priority": alert.get("priority", 3),
        "tags": alert.get("tags", []),
    }
    if alert.get("click"):
        body["click"] = alert["click"]
    if alert.get("actions"):
        body["actions"] = alert["actions"]
    req = urllib.request.Request(
        cfg.get("ntfy_server", "https://ntfy.sh").rstrip("/"),
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": UA},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        r.read()


# ---------------------------------------------------------------- web push (goal alerts from the app)
# Phones that turned alerts on for a team in the app (web/alerts.js) saved a push address in the database,
# one row per phone and team (supabase/003 and 004). Each alert for a team's game goes to that team's phones,
# after ntfy. On only when all of these hold, so it's off by default:
#   - this build has app alerts switched on (the published season.json carries "push": flags.json web_push),
#   - the job has the push key (VAPID_PRIVATE_KEY) and the database key (SUPABASE_SECRET_KEY); the database's
#     address is the one the published app uses (season.json's push.url; SUPABASE_URL overrides it),
#   - the `cryptography` library is installed (the workflow installs one pinned version).
# Never holds up or breaks the ntfy alert. Messages are encrypted and signed here (RFC 8291 and RFC 8292):
# no other push library, so the only outside code is `cryptography`.
PUSH_REFRESH = 600        # re-read the addresses this often (s)
PUSH_RETRY_READ = 60      # a re-read that failed is tried again this soon (s); the last list is used meanwhile
PUSH_WORKERS = 16
PUSH_PAGE = 1000          # the database answers at most 1,000 rows per read, so read in pages
PUSH_MAX_PAGES = 100      # a hard stop (100,000 phones) so a bad answer can't loop forever
PUSH_TTL = 3600           # a phone that's off for more than an hour doesn't get old goals
PUSH_BODY_MAX = 1500      # characters of alert text per push (an encrypted push must stay under 4 KB)
PUSH_RETRY = (429, 500, 502, 503, 504)   # the push service said "not now" and kept nothing: one more try
PUSH_RETRY_WAIT = 2.0
PUSH_URL = "./#today"     # what a tap opens, relative to the app (so it works at any address)
# real push services only (the database checks the same list): an address anywhere else is never contacted
PUSH_HOSTS = ("web.push.apple.com", "fcm.googleapis.com", "updates.push.services.mozilla.com", ".notify.windows.com")


def _b64u(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64u(s):
    s = str(s or "").strip()
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _hkdf(salt, ikm, info, n):
    """HKDF-SHA-256 (RFC 5869), one block: all Web Push needs."""
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()[:n]


def push_host_ok(endpoint):
    """True for an https address at a real push service (PUSH_HOSTS)."""
    try:
        u = urllib.parse.urlparse(endpoint or "")
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    return u.scheme == "https" and any(host == h or (h.startswith(".") and host.endswith(h)) for h in PUSH_HOSTS)


def push_encrypt(p256dh, auth, data, salt=None, server_key=None):
    """One push message body, encrypted for one phone (RFC 8291, aes128gcm). p256dh, auth: the phone's
    keys as saved (base64url). salt and server_key are for the RFC's test vector only."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    ua, secret = _unb64u(p256dh), _unb64u(auth)
    if len(ua) != 65 or len(secret) != 16:
        raise ValueError("the phone's push keys are the wrong size")
    ua_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua)
    server_key = server_key or ec.generate_private_key(ec.SECP256R1())
    as_pub = server_key.public_key().public_bytes(serialization.Encoding.X962,
                                                  serialization.PublicFormat.UncompressedPoint)
    ikm = _hkdf(secret, server_key.exchange(ec.ECDH(), ua_key), b"WebPush: info\x00" + ua + as_pub, 32)
    salt = salt or os.urandom(16)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    body = AESGCM(cek).encrypt(nonce, data + b"\x02", None)      # one record: the text, then the last-record mark
    return salt + (4096).to_bytes(4, "big") + bytes([len(as_pub)]) + as_pub + body


class Vapid:
    """Signs each push with the app's push key (RFC 8292), so push services know it's from us."""

    def __init__(self, pem, contact):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        self.key = serialization.load_pem_private_key(pem.encode() if isinstance(pem, str) else pem, password=None)
        if not isinstance(self.key, ec.EllipticCurvePrivateKey) or self.key.curve.name != "secp256r1":
            raise ValueError("the push key isn't a P-256 key")
        self.public = _b64u(self.key.public_key().public_bytes(serialization.Encoding.X962,
                                                               serialization.PublicFormat.UncompressedPoint))
        self.contact = contact
        self.tokens = {}
        self.lock = threading.Lock()

    def header(self, endpoint, now=None):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
        u = urllib.parse.urlparse(endpoint)
        aud = f"{u.scheme}://{u.netloc}"
        now = int(now if now is not None else time.time())
        with self.lock:
            tok, exp = self.tokens.get(aud, (None, 0))
            if not tok or exp - now < 3600:              # a token lasts 12 hours; renewed with an hour to spare
                exp = now + 12 * 3600
                part = lambda d: _b64u(json.dumps(d, separators=(",", ":")).encode())
                signing = part({"typ": "JWT", "alg": "ES256"}) + "." + part({"aud": aud, "exp": exp, "sub": self.contact})
                r, s = decode_dss_signature(self.key.sign(signing.encode(), ec.ECDSA(hashes.SHA256())))
                tok = signing + "." + _b64u(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
                self.tokens[aud] = (tok, exp)
        return f"vapid t={tok}, k={self.public}"


def push_send(sub, payload, vapid, ttl=PUSH_TTL, timeout=10, opener=None):
    """Send one encrypted push; the push service's HTTP status (201: accepted), or 0 if it never answered."""
    body = push_encrypt(sub["p256dh"], sub["auth"], payload.encode("utf-8"))
    req = urllib.request.Request(sub["endpoint"], data=body, method="POST", headers={
        "TTL": str(ttl), "Urgency": "high", "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream", "Authorization": vapid.header(sub["endpoint"]),
        "User-Agent": UA})
    try:
        with (opener or urllib.request.urlopen)(req, timeout=timeout) as r:
            r.read()
            return getattr(r, "status", None) or r.getcode()
    except urllib.error.HTTPError as e:
        e.close()
        return e.code


def _supabase(method, path, key, url=None, timeout=15, body=None):
    base = (url or push_db_url()).rstrip("/")
    headers = {"apikey": key, "Accept": "application/json", "User-Agent": UA}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(f"{base}/rest/v1/{path}", method=method, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    return json.loads(raw) if raw else None


def season_path():
    return os.environ.get("RDL_SEASON") or os.path.join(RINK, "site", "data", "season.json")


def push_db_url(path=None, env=None):
    """The app-alert database's address: SUPABASE_URL, else the one the published app signs phones up at
    (season.json's push.url), so no deployment's database is written into the workflow. "" if neither."""
    u = ((os.environ if env is None else env).get("SUPABASE_URL") or "").strip()
    if u:
        return u
    s = load_json(path or season_path(), {})
    p = s.get("push") if isinstance(s, dict) else None
    u = p.get("url") if isinstance(p, dict) else None
    return u.strip() if isinstance(u, str) and u.strip().startswith("https://") else ""


def push_flag(path=None):
    """App alerts are switched on for this build: the published season.json carries the app's push settings
    (export_site.py adds them only when flags.json has web_push)."""
    return bool(load_json(path or season_path(), {}).get("push"))


def teams_path():
    return os.environ.get("RDL_TEAMS") or os.path.join(os.path.dirname(season_path()), "teams.json")


def team_id_of(name, path=None):
    """The league's id for a team name: what the app follows and saves for alerts, and what scoreboard.json
    calls the team (registry ids, like "keene-st" for Keene State). From the published team list (data/teams.json:
    each team's id and pipeline name, and the name the app shows for it), else the name's slug."""
    key = lambda n: " ".join(re.sub(r"[^a-z0-9]+", " ", str(n or "").lower().replace("&", " and ")).split())
    t = load_json(path or teams_path(), {})
    t = t if isinstance(t, dict) else {}
    shown = t.get("display") if isinstance(t.get("display"), dict) else {}
    want = key(name)
    found = {str(x["slug"]) for x in t.get("teams") or [] if isinstance(x, dict) and x.get("slug") and want
             and want in (key(x.get("team")), key(shown.get(x.get("team"))), key(x.get("name")))}
    if len(found) == 1:
        return found.pop()
    why = f"{len(found)} teams match it" if found else "it isn't in the published team list"
    log(f"Team id for {name!r}: {slug(name)!r} from its name ({why}); set team_id in alerts/config.json if "
        "that isn't the id the app uses")
    return slug(name)


def build_teams(cfg):
    """How the push table names the config's team: its id (what the app saves, like "cortland"; team_id_of) and,
    for phones that signed up before supabase/004, its name."""
    cfg = cfg or {}
    name = str(cfg.get("team_name") or "").strip()
    tid = str(cfg.get("team_id") or (team_id_of(name) if name else "")).strip()
    return [x for x in dict.fromkeys([tid, name]) if x]


def _team_filter(teams):
    teams = list(teams)
    if len(teams) == 1:
        return "eq." + urllib.parse.quote(teams[0], safe="")
    return "in.(" + ",".join(urllib.parse.quote('"%s"' % t, safe="") for t in teams) + ")"


def alert_mark(pub):
    """A short fingerprint of what a push says, so the same alert is never pushed twice for a game."""
    return hashlib.sha1(f"{pub.get('title', '')}\n{pub.get('message', '')}".encode("utf-8")).hexdigest()[:16]


class WebPush:
    """Sends alerts to the phones that turned alerts on for `teams`. `skip`: teams whose phones get this game's
    alerts from another sender (the other side's), so a phone that has both teams gets each alert once."""

    def __init__(self, env=None, send=None, db=None, clock=time.monotonic, teams=(), skip=(), flag=None, allow=None):
        env = os.environ if env is None else env
        self.pem = (env.get("VAPID_PRIVATE_KEY") or "").strip()
        self.key = (env.get("SUPABASE_SECRET_KEY") or "").strip()
        self.teams = [t for t in dict.fromkeys(teams or []) if t]
        self.skip = [t for t in dict.fromkeys(skip or []) if t and t not in self.teams]
        self.url = push_db_url(env=env)
        keys = bool(self.pem and self.key and self.url)
        self.on = keys and bool(self.teams) and (push_flag() if flag is None else bool(flag))
        self.send = send            # tests: send(sub, payload) -> HTTP status
        self.db = db or _supabase
        self.clock = clock
        self.allow = allow or push_host_ok
        self.subs, self.read_at, self.vapid = [], None, None

    def _sender(self):
        if self.send:
            return self.send
        if self.vapid is None:
            site = site_url()
            contact = os.environ.get("PUSH_CONTACT") or ("https://" + urllib.parse.urlparse(site).netloc if site
                                                         else "https://github.com")
            self.vapid = Vapid(self.pem, contact)
        vapid = self.vapid
        return lambda sub, payload: push_send(sub, payload, vapid)

    def _read(self, select, teams):
        q = f"push_subscriptions?select={select}&team={_team_filter(teams)}"
        rows, offset = {}, 0
        # a stable order, read until an empty page (works whatever the database's row cap is); keyed by
        # address, so a phone subscribing mid-read can't get the alert twice
        for _ in range(PUSH_MAX_PAGES):
            page = self.db("GET", f"{q}&order=endpoint&limit={PUSH_PAGE}&offset={offset}", self.key, url=self.url) or []
            if not page:
                break
            for s in page:
                rows[s["endpoint"]] = s
            offset += len(page)
        return rows

    def addresses(self):
        """The phones to send to, re-read every PUSH_REFRESH. When a re-read fails, the last good list is used
        (and the read is tried again in a minute): a database hiccup never costs the phones an alert."""
        now = self.clock()
        if self.read_at is None or now - self.read_at > PUSH_REFRESH:
            try:
                subs = self._read("endpoint,p256dh,auth", self.teams)
                other = set(self._read("endpoint", self.skip)) if self.skip else set()
            except Exception as e:  # noqa: BLE001
                if self.read_at is None:
                    raise                       # no list yet: deliver() skips this alert and says why
                log(f"web push: couldn't re-read the phones ({str(e)[:120]}); sending to the list from "
                    f"{int((now - self.read_at) // 60)} min ago")
                self.read_at = now - PUSH_REFRESH + PUSH_RETRY_READ
                return self.subs
            self.subs = [s for e, s in subs.items() if e not in other and self.allow(e)]
            self.read_at = now
        return self.subs

    def deliver(self, alert, seen=None):
        """Send one alert to the teams' phones. Returns (sent, gone, failed); never raises. seen: this game's
        list of alerts already pushed (alert_mark): one that's on it isn't sent again."""
        if not self.on:
            return None
        pub = alert.get("push", alert)          # enrich(): the version without the followed player
        if not pub:
            return None
        mark = alert_mark(pub)
        if seen is not None and mark in seen:
            log("web push: this alert already went out; not sending it again")
            return (0, 0, 0)
        try:
            send = self._sender()
            subs = list(self.addresses())
        except Exception as e:  # noqa: BLE001
            log(f"web push skipped: {e}")
            return None
        if seen is not None:
            seen.append(mark)                   # before sending: a stop mid-send never sends it a second time
        if not subs:
            return (0, 0, 0)
        payload = json.dumps({"title": pub["title"], "body": (pub.get("message") or "")[:PUSH_BODY_MAX],
                              "url": alert.get("push_url") or PUSH_URL})
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=PUSH_WORKERS) as pool:
            codes = list(pool.map(lambda s: self._one(send, s, payload), subs))
        gone = [s for s, c in zip(subs, codes) if c in (404, 410)]    # the phone turned alerts off
        for s in gone:
            try:   # every team's row for that address: the address itself is gone
                self.db("DELETE", "push_subscriptions?endpoint=eq." + urllib.parse.quote(s["endpoint"], safe=""), self.key,
                        url=self.url)
            except Exception as e:  # noqa: BLE001
                log(f"web push: couldn't forget an old address: {e}")
        if gone:
            dead = {s["endpoint"] for s in gone}
            self.subs = [s for s in self.subs if s["endpoint"] not in dead]
        sent = sum(1 for c in codes if 200 <= c < 300)
        failed = len(codes) - sent - len(gone)
        log(f"web push: {sent} sent" + (f", {len(gone)} turned off" if gone else "") + (f", {failed} failed" if failed else ""))
        return (sent, len(gone), failed)

    @staticmethod
    def _one(send, sub, payload):
        for attempt in (1, 2):
            try:
                code = send(sub, payload)
            except Exception:  # noqa: BLE001 - one bad phone never stops the rest (and a send that may have
                return 0       # reached the phone is never repeated)
            if code not in PUSH_RETRY or attempt == 2:
                return code
            time.sleep(PUSH_RETRY_WAIT)
        return 0


def push_team_counts(key, db=None, url=None):
    """{team id: phones} for every team with app alerts on (supabase/004's push_team_counts)."""
    rows = (db or _supabase)("POST", "rpc/push_team_counts", key, url=url, body={}) or []
    return {r["team"]: int(r.get("phones") or 0) for r in rows if isinstance(r, dict) and r.get("team")}


def public_text(alert):
    """What may go in the job's log (the repo's run logs are public): never the followed player's lines."""
    if alert.get("private"):
        return "(an alert about the followed player; sent to ntfy only)"
    pub = alert.get("push")
    if isinstance(pub, dict):
        return f"{pub.get('title', '')} | {pub.get('message', '')}"
    return f"{alert.get('title', '')} | {alert.get('message', '')}"


class Notifier:
    """Sends alerts, holding any that fail so a Wi-Fi blip doesn't lose a goal. ntfy=False: app alerts only
    (games followed only because phones turned alerts on for a team)."""

    def __init__(self, cfg, dry_run=False, push=None, ntfy=True):
        self.cfg = cfg
        self.dry_run = dry_run
        self.ntfy = ntfy
        self.outbox = []
        self.push = push if push is not None else WebPush(teams=build_teams(cfg))
        self.seen = None        # follow_game points this at the game's list of alerts already pushed

    def deliver(self, alert):
        log("ALERT " + (public_text(alert) if CLOUD else f"{alert['title']} | {alert['message']}"))
        if not self.dry_run:
            if self.ntfy:
                self.outbox.append(alert)
                self.flush()
            self.push.deliver(alert, seen=self.seen)       # once, best effort, after ntfy

    def flush(self):
        while self.ntfy and self.outbox:
            try:
                send_ntfy(self.cfg, self.outbox[0])
            except Exception as e:  # noqa: BLE001 - any network failure: keep it and retry next loop
                log(f"ntfy send failed, will retry: {e}")
                return
            self.outbox.pop(0)


# ---------------------------------------------------------------- schedule

def norm(name):
    name = re.sub(r"\(.*?\)", "", (name or "").lower())
    name = re.sub(r"[^a-z ]", "", name)
    return " ".join(name.split())


def parse_time(text):
    t = (text or "").lower().replace(".", "")
    if "noon" in t:
        return dtime(12, 0)
    m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)", t)
    if not m:
        return None
    hour = int(m.group(1)) % 12 + (12 if m.group(3) == "pm" else 0)
    return dtime(hour, int(m.group(2) or 0))


def parse_schedule(page):
    """Games from a Sidearm schedule page, in page order."""
    events = []
    for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        for e in data if isinstance(data, list) else [data]:
            if isinstance(e, dict) and e.get("@type") == "SportsEvent":
                events.append(e)

    # The JSON-LD list is not in page order (it can put a February game among November
    # ones), so match each row to an event by its own month/day and opponent.
    by_day = {}
    for e in events:
        try:
            dt = datetime.fromisoformat(e.get("startDate") or "")
        except ValueError:
            continue
        by_day.setdefault((dt.month, dt.day), []).append((dt, norm(e.get("name"))))

    season = re.search(r"(\d{4})-\d{2} Women", page)
    first_year = int(season.group(1)) if season else datetime.now(TZ).year

    # each game's own <li>...</li>: cut at the next row instead, the last row ran on to the end of the
    # page, whose "Live Postponed Cancelled Final" labels marked the season's last game canceled
    rows = []
    for m in re.finditer(r'<li[^>]*class="sidearm-schedule-game ', page):
        depth, end = 0, len(page)
        for t in re.finditer(r"<(/?)li\b", page[m.start():], re.I):
            depth += -1 if t.group(1) else 1
            if depth == 0:
                end = m.start() + t.end()
                break
        rows.append(page[m.start():end])

    games = []
    for seg in rows:
        tag = seg[: seg.find(">") + 1]
        name_m = re.search(
            r'sidearm-schedule-game-opponent-name">\s*(?:<a[^>]*href="([^"]*)"[^>]*>)?\s*([^<]+)', seg)
        if not name_m:
            continue
        opponent = html.unescape(name_m.group(2)).strip()
        date_m = re.search(
            r'opponent-date[^>]*>\s*<span>([^<]*)</span>(?:\s*<span>([^<]*)</span>)?', seg)   # Oswego: no time span
        time_text = (date_m.group(2) or "") if date_m else ""
        md = re.match(r"\s*([A-Za-z]{3})\w*\.? (\d{1,2})", date_m.group(1)) if date_m else None
        if not md:
            continue
        month, day = datetime.strptime(md.group(1), "%b").month, int(md.group(2))
        same_day = by_day.get((month, day), [])
        match = next((dt for dt, name in same_day if norm(opponent) in name), None)
        if match is None and len(same_day) == 1:
            match = same_day[0][0]
        if match is not None:
            start = match.replace(tzinfo=TZ)
        else:
            start = datetime(first_year if month >= 7 else first_year + 1, month, day, tzinfo=TZ)
        clock = parse_time(time_text)
        if clock:
            start = start.replace(hour=clock.hour, minute=clock.minute)
        tba = clock is None and start.hour == 0 and start.minute == 0
        venue = ("away" if "sidearm-schedule-away-game" in tag
                 else "home" if "sidearm-schedule-home-game" in tag else "neutral")
        gid = re.search(r'data-game-id="(\d+)"', tag)
        text = re.sub(r"<[^>]+>", " ", seg)
        status = ("canceled" if re.search(r"\bcancel+ed\b", text, re.I)
                  else "postponed" if re.search(r"\bpostponed\b", text, re.I) else None)
        games.append({
            "status": status,
            "id": gid.group(1) if gid else f"{start:%Y%m%d}-{norm(opponent)}",
            "start": start.isoformat(),
            "date": start.date().isoformat(),
            "tba": tba,
            "venue": venue,
            "opponent": opponent,
            "opponent_url": name_m.group(1) or "",
        })
    return games


def load_schedule(cfg):
    page, _ = fetch_text(cfg["schedule_url"])
    games = parse_schedule(page)
    if not games:
        raise RuntimeError("schedule page parsed to zero games")
    return games


def discover_folder(site_url, sport):
    """A Sidearm school's live stats folder name, read from its live stats page."""
    if not site_url:
        return None
    parsed = urllib.parse.urlparse(site_url if "//" in site_url else "https://" + site_url)
    if not parsed.netloc:
        return None
    try:
        page, _ = fetch_text(f"https://{parsed.netloc}/sidearmstats/{sport}/summary")
    except Exception:  # noqa: BLE001 - unreachable or not Sidearm: no folder
        return None
    m = re.search(r'livestats_foldername\s*=\s*"([^"]+)"', page)
    return m.group(1) if m else None


def resolve_folder(cfg, game, state):
    """Whose feed to watch: the home team runs live stats."""
    if game["venue"] == "home":
        return cfg["home_folder"]
    key = norm(game["opponent"])
    known = cfg.get("known_folders", {})
    if key in known:
        return known[key]
    if game["venue"] == "neutral":
        return None
    cache = state.setdefault("folder_cache", {})
    if key not in cache:
        cache[key] = discover_folder(game.get("opponent_url"), cfg["sport"])
    return cache[key]


def aggregator_folders(cfg, day):
    """Feeds for today's games involving our team, from Sidearm's cross-school list."""
    start = datetime.combine(day, dtime(0), TZ).astimezone(timezone.utc)
    end = start + timedelta(days=1)
    url = "https://aggregation-service.sidearmsports.com/services/games.ashx?" + urllib.parse.urlencode({
        "livestats": "1",
        "start_date": start.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "end_date": end.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
    })
    out = []
    for g in fetch_json(url, timeout=40).get("data") or []:
        if (g.get("sport") or {}).get("shortname") != cfg["sport"]:
            continue
        names = f"{(g.get('home_team') or {}).get('name', '')} {(g.get('away_team') or {}).get('name', '')}"
        if cfg["team_match"] not in names.lower():
            continue
        ls = (g.get("media") or {}).get("livestats") or ""
        m = re.search(r"sidearmstats\.com/([^/?]+)/", ls)
        folder = m.group(1) if m else (discover_folder(ls, cfg["sport"]) if "/sidearmstats/" in ls else None)
        if folder:
            out.append(folder)
    return out


def feed_is_game(feed, game_date, team_match):
    """True when a feed holds our team's game on game_date (feeds keep old and test games around)."""
    g = feed.get("Game") or {}
    try:
        d = datetime.strptime(g.get("Date") or "", "%m/%d/%Y").date()
    except ValueError:
        return False
    names = f"{(g.get('HomeTeam') or {}).get('Name', '')} {(g.get('VisitingTeam') or {}).get('Name', '')}"
    if isinstance(team_match, (list, tuple)):      # app-alert games: any name either team goes by
        return d.isoformat() == game_date and any(
            n and (n.lower() in names.lower() or (norm(n) and norm(n) in norm(names))) for n in team_match)
    return d.isoformat() == game_date and team_match in names.lower()


def same_team(a, b):
    """Two ways of writing a team's name, whole words from the start ("Williams" is "Williams College", not
    "Roger Williams"; "SUNY Cortland" is "Cortland")."""
    x, y = norm(clean_name(a)), norm(clean_name(b))
    return bool(x and y) and (x == y or x.startswith(y + " ") or y.startswith(x + " "))


def feed_side(feed, us_names, venue=None):
    """Which side of a feed a team is on, from its names; when they match neither side or both, the schedule's
    home/away (the feed is the home school's)."""
    g = feed.get("Game") or {}
    hits = [s for s in SIDES if any(same_team(n, (g.get(s) or {}).get("Name")) for n in us_names or [])]
    if len(hits) == 1:
        return hits[0]
    return "VisitingTeam" if venue == "away" else "HomeTeam"


def window(game):
    start = datetime.fromisoformat(game["start"])
    if game["tba"]:
        day = start.date()
        return datetime.combine(day, dtime(10, 0), TZ), datetime.combine(day, dtime(23, 59), TZ)
    return start - WINDOW_BEFORE, start + WINDOW_AFTER


# ---------------------------------------------------------------- reading a feed

def clean_name(name):
    name = re.sub(r"^\s*(no\.\s*\d+|#\d+(/\d+)?)\s+", "", name or "", flags=re.I)
    return re.sub(r"^SUNY\s+", "", name).strip()


def is_period_end(narrative):
    # "Period END." (Sidearm) or "End of period." / "End of 1st overtime period." (StatCrew),
    # but not "End of power play for POT.", which is also logged as a Period play
    n = (narrative or "").lower()
    if "power play" in n or "power-play" in n:
        return False
    return bool(re.search(r"\bperiod end\b|\bend of (?:the )?(?:\w+ )*period\b", n))


def is_game_end(narrative):
    return bool(re.search(r"\bgame end\b|\bend of game\b", (narrative or "").lower()))


def is_shootout(play):
    return "shootout" in (play.get("Narrative") or "").lower()


def flip(name):
    """'Mahoney,Katie' or 'Bell, Megan' -> 'Katie Mahoney'."""
    if "," in name:
        last, first = name.split(",", 1)
        return f"{first.strip()} {last.strip()}"
    return name.strip()


GOAL_TAGS = [
    (r"power[- ]?play|\bppg\b", "power play"),
    (r"short[- ]?handed|\bshg\b", "shorthanded"),
    (r"empty[- ]?net", "empty net"),
    (r"extra attacker", "extra attacker"),
    (r"penalty shot", "penalty shot"),
    # no game-winner/game-tying: StatCrew back-fills those after the fact, and the score says it anyway
]


def goal_list(plays):
    """Real goals in order (shootout attempts excluded), with the side that scored."""
    out = []
    prev = {"HomeTeam": 0, "VisitingTeam": 0}
    for p in plays:
        if p.get("Type") != "Goal" or is_shootout(p) or (p.get("ClockSeconds") or 0) < 0:
            continue
        sc = p.get("Score") if isinstance(p.get("Score"), dict) else None
        side = None
        if sc:
            after = {s: int(sc.get(s) or 0) for s in SIDES}
            side = next((s for s in SIDES if after[s] > prev[s]), None)
            prev = after
        if side is None:
            side = (p.get("Player") or {}).get("Team")
        if side not in SIDES:
            continue
        n = p.get("Narrative") or ""
        pl = p.get("Player") or {}
        scorer = f"{pl.get('FirstName', '')} {pl.get('LastName', '')}".strip()
        if not scorer:
            m = re.search(r"([\w'\-]+),\s*([\w'\-]+)\s*\(", n)
            scorer = f"{m.group(2)} {m.group(1)}" if m else ""
        # assists from the text: the structured InvolvedPlayers list sometimes names
        # players on goals the text calls UNASSISTED
        am = re.search(r"assist(?:ed)? by (.+?)(?:;|$)", n, re.I)
        assists = [flip(a) for a in re.split(r"\s+and\s+", am.group(1))] if am else []
        assists = [a for a in assists if re.search(r"[A-Za-z]", a)]  # StatCrew writes "and , " for one assist
        paren = re.search(r"\(([^)]*)\)", n)
        tags = [label for pat, label in GOAL_TAGS if paren and re.search(pat, paren.group(1), re.I)]
        out.append({
            "side": side, "period": int(p.get("Period") or 0), "secs": p.get("ClockSeconds"),
            "scorer": scorer, "last": pl.get("LastName") or (scorer.split()[-1] if scorer else "?"),
            "assists": assists, "tags": tags, "after": dict(prev) if sc else None,
        })
    return out


def shootout_made(feed):
    """Shootout goals per side, or None if there was no shootout."""
    g = feed["Game"]
    ids = {str(g[s].get("Id") or "").lower(): s for s in SIDES}
    made = {s: 0 for s in SIDES}
    seen = False
    for p in feed.get("Plays") or []:
        n = (p.get("Narrative") or "").lower()
        if "shootout attempt" not in n:
            continue
        seen = True
        side = (p.get("Player") or {}).get("Team")
        if side not in made:
            m = re.search(r"\bby (\S+)", n)
            side = ids.get(m.group(1)) if m else None
        if side in made and re.search(r"\bmade\b|\bscored?\b", n) and "missed" not in n:
            made[side] += 1
    return made if seen else None


def shots(feed, side, through=None, reg=3):
    """Shots on goal for a side, total or through a period. None when the feed has no shot stats."""
    st = (feed.get("Stats") or {}).get(side) or {}
    try:
        if through is None:
            return int(st["Totals"]["Values"]["Shots"])
        total = 0
        for ps in st.get("PeriodStats") or []:
            v = ps.get("Values") or {}
            label = str(v.get("Period") or "")
            per = int(label) if label.isdigit() else (reg + 1 if label.upper() == "OT" else None)
            if per is not None and per <= through:
                total += int(v.get("Shots") or 0)
        return total
    except (KeyError, TypeError, ValueError):
        return None


def period_label(p, reg, shootout_periods=()):
    if p <= reg:
        return {1: "1st", 2: "2nd", 3: "3rd"}.get(p, f"{p}th")
    if p in shootout_periods:
        return "shootout"
    k = p - reg
    return "OT" if k == 1 else f"{k}OT"


def clock_text(period, secs, rules, reg):
    """Time LEFT in the period, like the app and the scoreboard ('8:53 left'). Plays' clocks
    always count up (time played), whatever the feed's header does."""
    if secs is None or secs < 0:
        return ""
    rules = rules or {}
    if period <= reg:
        minutes = rules.get("PeriodMinutes") or 20
    else:
        minutes = rules.get("OTMinutes") or (20 if secs > 300 else 5)   # playoff OT is 20 minutes
    left = max(0, int(minutes * 60 - secs))
    return f"{left // 60}:{left % 60:02d} left"


def signature(feed):
    """Anything that changes while a game is being played; used to notice a feed going quiet."""
    g = feed.get("Game") or {}
    last = g.get("LastPlays") or (feed.get("Plays") or [])[-5:]
    return [(g.get("HomeTeam") or {}).get("Score"), (g.get("VisitingTeam") or {}).get("Score"),
            g.get("Period"), g.get("IsComplete"), [p.get("Id") for p in last]]


def note_activity(gs, feed, now):
    sig = signature(feed)
    if gs.get("sig") != sig:
        gs["sig"] = sig
        gs["last_change"] = now


def need_full(light, full):
    """Whether the small feed shows something the cached play-by-play doesn't have yet."""
    if full is None:
        return True
    lg, fg = light.get("Game") or {}, full.get("Game") or {}
    if any((lg.get(s) or {}).get("Score") != (fg.get(s) or {}).get("Score") for s in SIDES):
        return True
    if lg.get("Period") != fg.get("Period") or lg.get("IsComplete") != fg.get("IsComplete"):
        return True
    ids = {p.get("Id") for p in full.get("Plays") or []}
    return any(p.get("Type") in ("Period", "Goal") and p.get("Id") not in ids
               for p in lg.get("LastPlays") or [])


# ---------------------------------------------------------------- deciding what to send

# ---------------------------------------------------------------- entitlements (features.py, DESIGN 12.7)
# Every alert kind asks its feature (features.allowed) before it's sent, with the game's league and the followed
# team. The switches are the published ones: leagues.json's app.features next to season.json (the build fills every
# name in from flags.json). features.py is this job's copy next to tracker.py (site/alerts, export_site.sync_alerts),
# else the project's. Without it (an older copy of the job) every kind is on, as before there were features.
KIND_FEATURE = {"goal": "alert.goal", "period": "alert.period", "final": "alert.final", "start": "alert.start"}
LEGACY_LEAGUE = "d3-womens-hockey"       # a game or pick that names no league is this one's (DESIGN 12.7)
FEATURES_TTL = 600                       # seconds before the published switches are read again (long Mac runs)
_features = {"at": None, "mod": None, "block": None}


def _features_module():
    import importlib.util
    for d in (HERE, RINK):
        p = os.path.join(d, "features.py")
        if os.path.exists(p):
            spec = importlib.util.spec_from_file_location("rdl_features", p)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
    return None


def feature_on(name, ctx=None):
    """features.allowed(name, ctx) on the published switches (read again every FEATURES_TTL seconds); True when
    there's no features.py to ask."""
    f = _features
    if f["at"] is None or time.time() - f["at"] > FEATURES_TTL:
        if f["mod"] is None:
            f["mod"] = _features_module()
            if f["mod"] is None:
                log("features.py not found: every alert kind is on")
        f["block"] = f["mod"].read(os.path.join(os.path.dirname(season_path()), "leagues.json")) if f["mod"] else None
        f["at"] = time.time()
    return True if f["mod"] is None else f["mod"].allowed(name, ctx, f["block"])


def alert_ctx(game, cfg):
    """The entitlement context of a followed game: its league (none named: LEGACY_LEAGUE) and the followed team."""
    return {"league": game.get("league") or LEGACY_LEAGUE, "team": game.get("team_id") or cfg.get("team_id")}


def process(feed, gs, team_match, now, ctx=None):
    """Alerts for whatever is new in this feed snapshot since the last call. Mutates gs. Each alert kind goes
    through its feature (KIND_FEATURE, features.allowed with ctx {league, team}); one that's off isn't sent, and
    the game's state moves on exactly as if it had been (so switching a kind back on never replays old alerts)."""
    return [a for kind, a in _process(feed, gs, team_match, now) if feature_on(KIND_FEATURE[kind], ctx)]


def _process(feed, gs, team_match, now):
    """process() before the feature check: [(kind, alert)], kind a key of KIND_FEATURE."""
    if gs.get("final"):
        return []
    g = feed["Game"]
    plays = feed.get("Plays") or []
    reg = int(g.get("PeriodsRegulation") or 3)
    rules = g.get("Rules") or {}
    us = "HomeTeam"
    if gs.get("side") in SIDES:          # app-alert games: the side follow_game settled on (feed_side)
        us = gs["side"]
    elif team_match and team_match not in (g["HomeTeam"].get("Name") or "").lower() \
            and team_match in (g["VisitingTeam"].get("Name") or "").lower():
        us = "VisitingTeam"
    them = "VisitingTeam" if us == "HomeTeam" else "HomeTeam"
    names = {s: clean_name(g[s].get("Name")) for s in SIDES}
    cur = {s: int(g[s].get("Score") or 0) for s in SIDES}
    period = int(g.get("Period") or 1)
    ended = sorted({int(p["Period"]) for p in plays
                    if p.get("Type") == "Period" and p.get("Period") and is_period_end(p.get("Narrative"))})
    so_periods = {int(p["Period"]) for p in plays if is_shootout(p) and p.get("Period")}
    started = bool(g.get("HasStarted")) or bool(plays)
    click = g.get("ClientLiveStatsUrl") or None
    goals = goal_list(plays)

    def line(score):
        return f"{names[us]} {score[us]}, {names[them]} {score[them]}"

    def final_reason():
        if g.get("IsComplete") is True:
            return "complete"
        if any(is_game_end(p.get("Narrative")) for p in plays):
            return "game end"
        tied = cur["HomeTeam"] == cur["VisitingTeam"]
        quiet = now - gs.get("last_change", now)
        if not tied and any(gl["period"] > reg for gl in goals):
            return "overtime goal"  # OT is sudden death
        if ended:
            last = max(ended)
            if so_periods and last >= max(so_periods):
                return "shootout"
            if last >= reg and not tied:
                return "period end"
            if tied and last > reg and not so_periods:
                # regular season: 5-minute OT, then a tie or a shootout. Playoff OT is 20
                # minutes and repeats, so only the long quiet rule below applies there.
                ot_minutes = rules.get("OTMinutes") or 5
                if ot_minutes <= 10 and quiet >= TIE_WAIT_SHORT_OT:
                    return "tie"
        if started and period >= reg and quiet >= QUIET_FINAL:
            return "quiet"
        return None

    def final_alert(reason):
        res = "W" if cur[us] > cur[them] else "L" if cur[us] < cur[them] else "T"
        head = {"W": "Win", "L": "Loss", "T": "Tie"}[res]
        last_period = max([int(p.get("Period") or 0) for p in plays] + [period])
        so = shootout_made(feed)
        if so:
            winner = us if so[us] > so[them] else them
            head += f" · {names[winner]} won the shootout {max(so.values())}-{min(so.values())}"
        elif last_period > reg and res != "T":
            head += " in " + period_label(last_period, reg)
        su, st = shots(feed, us), shots(feed, them)
        if su or st:
            head += f" · Shots {su}-{st}"
        lines = [head]
        for side in (us, them):
            tally = {}
            for gl in goals:
                if gl["side"] == side:
                    tally[gl["last"]] = tally.get(gl["last"], 0) + 1
            if tally:
                lines.append(f"{names[side]}: " + ", ".join(
                    f"{n} {c}" if c > 1 else n for n, c in tally.items()))
        if reason == "quiet":
            lines.append("(The live feed stopped updating; this is its last score.)")
        return {"title": f"FINAL: {line(cur)}", "message": "\n".join(lines), "priority": 4,
                "tags": {"W": ["tada"], "L": ["checkered_flag"], "T": ["handshake"]}[res], "click": click}

    # First look at this game: never replay old goals as if they just happened.
    if not gs.get("init"):
        gs.update(init=True, score=cur, ended=ended)
        gs.setdefault("last_change", now)
        reason = final_reason()
        if reason and started:
            gs["final"] = True
            return [("final", final_alert(reason))]
        if started and (any(cur.values()) or ended or period > 1):
            where = (f"After the {period_label(max(ended), reg, so_periods)}" if ended and max(ended) >= period
                     else f"{period_label(period, reg, so_periods)} period")
            return [("start", {"title": f"Live: {line(cur)}", "message": f"{where}. Goal alerts from here on.",
                               "priority": 3, "tags": ["ice_hockey"], "click": click})]
        return []

    # A feed that suddenly has no plays at all was reset (scorer's software restarting), not a game
    # where every goal came off: wait for it to come back instead of "correcting" to 0-0 and then
    # announcing every goal again.
    if not plays and any(int(v) for v in gs["score"].values()):
        return []

    # gs["score"] is what we've announced. Scorers sometimes delete and re-enter a goal,
    # so a lower score has to hold for CORRECTION_HOLD before it counts as a correction,
    # and a goal that comes back is never announced twice.
    events = []  # (period, clock, order, alert)
    corrected = restored = False
    drops = gs.setdefault("drop_since", {})
    for side in SIDES:
        prev = int(gs["score"].get(side, 0))
        if cur[side] >= prev:
            drops.pop(side, None)
        if cur[side] > prev:
            side_goals = [x for x in goals if x["side"] == side]
            for i in range(prev, cur[side]):
                gl = side_goals[i] if i < len(side_goals) else None
                after = (gl or {}).get("after") or cur
                ours = side == us
                title = (f"{names[us]} goal! " if ours else f"{names[them]} goal: ") + line(after)
                if gl:
                    who = gl["scorer"] or "Goal"
                    if gl["assists"]:
                        who += f" ({', '.join(gl['assists'])})"
                    parts = [who]
                    when = clock_text(gl["period"], gl["secs"], rules, reg)
                    parts.append(f"{period_label(gl['period'], reg)}, {when}".strip(", "))
                    parts += gl["tags"]
                    msg = " · ".join(parts)
                    if sum(1 for x in side_goals[: i + 1] if x["scorer"] == gl["scorer"]) == 3:
                        msg = "HAT TRICK! " + msg
                    key = (gl["period"], gl["secs"] or 0, 0)
                    seen = f"{side}|{gl['period']}|{gl['secs'] or 0}"
                    announced = gs.setdefault("announced", [])
                    if seen in announced:        # this goal was already sent (it went off and came back)
                        restored = True
                        continue
                    announced.append(seen)
                else:
                    msg = "Scorer not entered yet."
                    key = (period, 10**6, 0)
                events.append(key + (("goal", {"title": title, "message": msg, "priority": 4 if ours else 3,
                                               "tags": ["rotating_light"] if ours else ["ice_hockey"],
                                               "click": click}),))
            gs["score"][side] = cur[side]
        elif cur[side] < prev and now - drops.setdefault(side, now) >= CORRECTION_HOLD:
            corrected = True
            gs["score"][side] = cur[side]
            drops.pop(side)

    reason = final_reason()
    new_ends = [p for p in ended if p not in gs["ended"]]
    gs["ended"] = sorted(set(gs["ended"]) | set(ended))
    if not reason:
        for p in new_ends:
            # skip a period end we only noticed after play in a later period started
            if p != max(ended) or any(int(x.get("Period") or 0) > p and x.get("Type") != "Period" for x in plays):
                continue
            label = period_label(p, reg, so_periods)
            tied = cur[us] == cur[them]
            msg = ""
            su, st = shots(feed, us, p, reg), shots(feed, them, p, reg)
            if su or st:
                msg = f"Shots on goal: {names[us]} {su}, {names[them]} {st}"
            if tied and p == reg:
                msg = (msg + ". " if msg else "") + "Heading to overtime."
            elif tied and p > reg:
                msg = (msg + ". " if msg else "") + "Still tied after overtime."
            events.append((p, 10**6, 1, ("period", {"title": f"End of {label}: {line(cur)}", "message": msg or "Intermission.",
                                                    "priority": 3, "tags": ["stopwatch"], "click": click})))

    alerts = [e[3] for e in sorted(events, key=lambda e: e[:3])]
    if restored and not corrected:
        alerts.append(("goal", {"title": f"Score update: {line(cur)}",
                                "message": "A goal that came off the board is back on it.",
                                "priority": 3, "tags": ["ice_hockey"], "click": click}))
    if corrected:
        alerts.append(("goal", {"title": f"Score correction: {line(cur)}",
                                "message": "A goal came off the board in the live stats.",
                                "priority": 3, "tags": ["warning"], "click": click}))
    if reason:
        gs["final"] = True
        alerts.append(("final", final_alert(reason)))
    return alerts


# ---------------------------------------------------------------- following a game live

class KeepAwake:
    """caffeinate -i for the length of a game, so the Mac doesn't idle-sleep mid-game on battery."""

    def __init__(self):
        self.proc = None

    def __enter__(self):
        try:
            self.proc = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())])
        except OSError:
            self.proc = None
        return self

    def __exit__(self, *exc):
        if self.proc:
            self.proc.terminate()


def follow_game(cfg, game, state, notifier, folder=None, deadline=None, state_path=STATE_PATH, archive=True):
    """Find the game's feed and send alerts until it's final or the window closes. state_path=None: don't
    save (app-alert games: the cloud run keeps their state). archive=False: don't keep the stat sheet."""
    sport, team = cfg["sport"], cfg["team_match"]
    names = game.get("feed_names")       # app-alert games: every name either team goes by (scoreboard.json)
    gst = state.setdefault("games", {}).setdefault(game["id"], {})
    engine = gst.setdefault("engine", {})
    if getattr(notifier, "push", None) is not None and hasattr(notifier, "seen"):
        notifier.seen = gst.setdefault("pushed", [])      # what this game already pushed: never twice

    def save():
        if state_path:
            save_json(state_path, state)

    def ours(feed):
        return feed_is_game(feed, game["date"], team) or bool(names and feed_is_game(feed, game["date"], names))

    folder = folder or gst.get("folder")
    start = datetime.fromisoformat(game["start"])
    deadline = deadline or window(game)[1]
    primary = None if folder else resolve_folder(cfg, game, state)
    label = f"{game.get('venue', '')} vs {game.get('opponent', folder)} {game['date']}".strip()
    ctx = alert_ctx(game, cfg)
    last_scan = last_agg = 0.0
    full, full_at = None, 0.0
    log(f"Watching {label} (feed: {folder or primary or 'unknown yet'})")

    while datetime.now(TZ) < deadline:
        notifier.flush()
        now = datetime.now(TZ)
        try:
            if not folder:
                for f in dict.fromkeys(x for x in (primary, cfg["home_folder"]) if x):
                    if ours(fetch_feed(f, sport, "game")):
                        folder = f
                        break
                late = game["tba"] or now >= start + timedelta(minutes=10) or primary is None
                if not folder and late and time.time() - last_scan > SCAN_EVERY:
                    last_scan = time.time()
                    candidates = []
                    if time.time() - last_agg > AGGREGATOR_EVERY:
                        last_agg = time.time()
                        try:
                            candidates += aggregator_folders(cfg, date.fromisoformat(game["date"]))
                        except Exception as e:  # noqa: BLE001
                            log(f"aggregator lookup failed: {e}")
                    candidates += list(cfg.get("known_folders", {}).values())
                    for f in dict.fromkeys(candidates):
                        try:
                            if ours(fetch_feed(f, sport, "game")):
                                folder = f
                                break
                        except Exception:  # noqa: BLE001 - a dead feed shouldn't stop the scan
                            continue
                if folder:
                    gst["folder"] = folder
                    save()
                    log(f"Found today's game in feed '{folder}'")
                else:
                    if not game["tba"] and now >= start + MISSING_FEED_WARN and not gst.get("warned"):
                        gst["warned"] = True
                        if feature_on("alert.start", ctx):
                            notifier.deliver({
                                "title": f"No live stats yet: {cfg['team_name']} {game['venue']} vs {game['opponent']}",
                                "message": "Couldn't find a live feed for this game. Still looking; "
                                           "the home team may not be running live stats.",
                                "priority": 2, "tags": ["mag"], "push": False})      # a warning for you: ntfy only
                        save()
                    time.sleep(PREGAME_POLL)
                    continue

            light = fetch_feed(folder, sport, "game")
            if not ours(light) or earlier_final(state, game, light, engine):
                time.sleep(PREGAME_POLL)  # feed still shows an older game (or game 1 of a doubleheader)
                continue
            note_activity(engine, light, time.time())
            header_rate(engine, light, time.time())
            if need_full(light, full) or time.time() - full_at > FULL_REFRESH:
                full, full_at = fetch_feed(folder, sport, "full"), time.time()
                if archive:
                    archive_feed(game, full)
            if names and engine.get("side") not in SIDES:
                engine["side"] = feed_side(full, game.get("us_names"), game.get("venue"))
            seen_as = dict(game, side=engine.get("side")) if names else game
            for alert in enrich(process(full, engine, team, time.time(), ctx), full, seen_as, cfg) + \
                    focus_plays(full, cfg, engine, ctx):
                notifier.deliver(alert)
            save()
            if engine.get("final"):
                gst["done"] = True
                gst["final_sig"] = final_sig(light)
                save()
                log(f"Final for {label}")
                log(header_summary(engine))
                if archive:
                    archive_tail(game, folder, sport, team, label)
                return True
            time.sleep(LIGHT_POLL if light["Game"].get("HasStarted") else PREGAME_POLL)
        except Exception as e:  # noqa: BLE001 - network hiccups: log and keep going
            log(f"error while watching {label}: {e}")
            time.sleep(PREGAME_POLL)
    log(f"Window closed for {label} without a final")
    gst["done"] = True
    save()
    return False


def final_sig(feed):
    g = feed.get("Game") or {}
    return [(g.get("HomeTeam") or {}).get("Score"), (g.get("VisitingTeam") or {}).get("Score"), g.get("Period")]


def earlier_final(state, game, light, engine):
    """Doubleheaders: the feed only holds one game, and game 1's finished feed carries the same date.
    Before this game has been seen live, a finished feed matching a same-day game already done is
    still game 1."""
    if engine.get("init") or not (light.get("Game") or {}).get("IsComplete"):
        return False
    sig = final_sig(light)
    return any(o["id"] != game["id"] and o.get("date") == game["date"] and
               (state.get("games", {}).get(o["id"]) or {}).get("final_sig") == sig
               for o in state.get("schedule") or [])


def header_rate(engine, light, now):
    """Measure how often the feed's header clock changes during play (the app's live clock fills
    the gaps by estimate; this says how big the gaps really are). Logged at the final."""
    g = light.get("Game") or {}
    if not g.get("HasStarted") or g.get("IsComplete"):
        return
    cur = [g.get("Period"), g.get("ClockSeconds")]
    h = engine.setdefault("hdr", {"last": None, "t": now, "gaps": [], "polls": 0})
    h["polls"] += 1
    if cur != h["last"]:
        if h["last"] is not None and cur[0] == h["last"][0]:
            h["gaps"] = (h["gaps"] + [round(now - h["t"])])[-500:]
        h["last"], h["t"] = cur, now


def header_summary(engine):
    h = engine.get("hdr") or {}
    gaps = sorted(h.get("gaps") or [])
    if not gaps:
        return "header clock: no changes measured"
    q = lambda f: gaps[min(len(gaps) - 1, int(f * len(gaps)))]
    return (f"header clock: changed {len(gaps)} times over {h.get('polls')} polls; seconds between changes "
            f"median {q(0.5)}, 90th percentile {q(0.9)}, longest {gaps[-1]}")


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-") or "game"


def archive_feed(game, feed):
    """Save the full feed as this game's stat sheet. Sidearm's feed only ever holds a school's
    latest game, so without this the per-player box score is gone once the next game starts."""
    try:
        os.makedirs(FEEDS_DIR, exist_ok=True)
        save_json(os.path.join(FEEDS_DIR, f"{game['date']}-{slug(game.get('opponent'))}.json"), feed)
    except Exception as e:  # noqa: BLE001 - archiving must never break alerts
        log(f"couldn't save stat sheet: {e}")


def archive_tail(game, folder, sport, team, label):
    """After the final, keep the saved sheet current while the scorer cleans up."""
    if CLOUD:     # nothing persists in the cloud; the Mac's daily update fetches box scores instead
        return
    end = time.time() + ARCHIVE_TAIL
    while time.time() < end:
        time.sleep(ARCHIVE_EVERY)
        try:
            feed = fetch_feed(folder, sport, "full")
            if feed_is_game(feed, game["date"], team):
                archive_feed(game, feed)
        except Exception as e:  # noqa: BLE001
            log(f"post-game sheet refresh failed for {label}: {e}")
    log(f"Saved final stat sheet for {label}")
    publish_site()


# the project this tracker belongs to: the repo around alerts/ (else the usual place on the Mac)
_UP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RINK = _UP if os.path.exists(os.path.join(_UP, "update.py")) else os.path.expanduser("~/rink-tracker")
RINK_UPDATE = os.path.join(RINK, "update.py")


def _origin_repo(root):
    """owner/name of the GitHub repository this copy came from ("" if unknown)."""
    try:
        import subprocess
        r = subprocess.run(["git", "-C", root, "remote", "get-url", "origin"], capture_output=True, text=True, timeout=20)
        m = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?/?$", r.stdout.strip() if r.returncode == 0 else "")
        return m.group(1) if m else ""
    except Exception:  # noqa: BLE001
        return ""


def _pages(repo):
    owner, _, name = (repo or "").strip().partition("/")
    return f"https://{owner.lower()}.github.io/{name}/" if owner and name else ""


def site_url():
    """The published app's address, for an alert's tap and the app-alert contact: RDL_SITE_URL, else the
    published site's own CNAME (a custom domain), else the repository's GitHub Pages address (on GitHub); these
    three are cloud/health.py's rule. Off GitHub (the Mac) it goes on to design/brand.json's address (where the app
    moved to, else the current one), then this copy's git origin's Pages address. "" if none is known."""
    u = os.environ.get("RDL_SITE_URL", "").strip()
    if u:
        return u.rstrip("/") + "/"
    site = os.path.dirname(os.path.dirname(os.path.abspath(season_path())))
    try:
        with open(os.path.join(site, "CNAME")) as f:
            host = f.read().strip().strip("/")
        if host:
            return f"https://{host}/"
    except OSError:
        pass
    u = _pages(os.environ.get("GITHUB_REPOSITORY", ""))
    if u:
        return u
    b = load_json(os.path.join(RINK, "design", "brand.json"), {})
    b = b if isinstance(b, dict) else {}
    t = ((b.get("targets") or {}).get("legacy") or {}) if isinstance(b.get("targets"), dict) else {}
    for u in (t.get("moved_to") if isinstance(t, dict) else None, (b.get("legacy") or {}).get("url")
              if isinstance(b.get("legacy"), dict) else None):
        if isinstance(u, str) and u.startswith("https://"):
            return u.rstrip("/") + "/"
    return _pages(_origin_repo(RINK))


NODES = ("/usr/local/bin/node", "/opt/homebrew/bin/node", "/usr/bin/node")


def live_odds(feed, game_date):
    """Win/tie/loss odds from the Red Dragons Live model (web/odds.js), or None."""
    import shutil
    node = next((n for n in NODES if os.path.exists(n)), None) or shutil.which("node")
    script = os.environ.get("RDL_LIVE_ODDS") or os.path.join(RINK, "tools", "live_odds.js")
    if not node or not os.path.exists(script):
        return None
    season = load_json(os.environ.get("RDL_SEASON") or os.path.join(RINK, "site", "data", "season.json"), {})
    g = next((x for x in season.get("games", []) if x.get("date") == game_date), None)
    pre = (g or {}).get("pre") or {"us": 2.6, "them": 2.4}
    args = [node, script, json.dumps(pre)] + (["playoff"] if g and g.get("playoff") else [])
    r = subprocess.run(args, input=json.dumps(feed), capture_output=True, text=True, timeout=10)
    return json.loads(r.stdout) if r.returncode == 0 and r.stdout else None


def player_line(feed, team_match, number):
    """'#10 K. JOHNSON: 1 SOG (2 att), +1' from the feed's box score, or None."""
    g = feed.get("Game", {})
    side = next((s for s in SIDES if team_match in (g.get(s, {}).get("Name") or "").lower()), None)
    if not side or not number:
        return None
    for r in feed["Stats"][side]["PlayerGroups"]["Skaters"]["Values"]:
        if r.get("Uni") == str(number):
            bits = []
            if int(r.get("Goals") or 0) or int(r.get("Assists") or 0):
                bits.append(f"{r.get('Goals')}G {r.get('Assists')}A")
            bits.append(f"{r.get('Shots') or 0} SOG ({r.get('ShotAttempts') or 0} att)")
            bits.append(f"+/- {r.get('PlusMinus') or 0}")
            if int(r.get("BlockShot") or 0):
                bits.append(f"{r.get('BlockShot')} blk")
            return f"#{number} {r.get('Name')}: " + ", ".join(bits)
    return None


def focus_plays(feed, cfg, gs, ctx=None):
    """New alerts about the followed player (cfg focus_player) that the score engine doesn't send:
    her penalties. Starts from what the feed already shows, so a restart doesn't replay old ones.
    Feature alert.player (ctx): off, nothing is sent, and what was seen is remembered all the same."""
    me = str(cfg.get("focus_player") or "")
    if not me:
        return []
    g = feed.get("Game", {})
    side = next((s for s in SIDES if cfg["team_match"] in (g.get(s, {}).get("Name") or "").lower()), None)
    seen = gs.setdefault("focus_seen", None)
    ids = [p.get("Id") for p in feed.get("Plays", []) if p.get("Type") == "Penalty"
           and (p.get("Player") or {}).get("Team") == side and (p.get("Player") or {}).get("UniformNumber") == me]
    if seen is None:                      # first look at this game: remember, don't alert
        gs["focus_seen"] = ids
        return []
    out = []
    for p in feed.get("Plays", []):
        if p.get("Id") in ids and p.get("Id") not in seen:
            pl = p.get("Player") or {}
            what = re.sub(r".* for ", "", p.get("Narrative") or "").rstrip(".").title()
            label = period_label(int(p.get("Period") or 1), 3)
            out.append({"title": f"#{me} {pl.get('FirstName', '')} {pl.get('LastName', '')}: penalty".replace("  ", " "),
                        "message": f"{what} · {label}, {clock_text(int(p.get('Period') or 1), int(p.get('ClockSeconds') or 0), {}, 3)}",
                        "priority": 3, "tags": ["rotating_light"], "push": False, "private": True})   # yours only (ntfy)
            seen.append(p.get("Id"))
    return out if feature_on("alert.player", ctx) else []


def focus_goal_flag(feed, cfg):
    """('scores' | 'assist' | None, name) for the most recent goal, from the followed player's view."""
    me = str(cfg.get("focus_player") or "")
    goals = [p for p in feed.get("Plays", []) if p.get("Type") == "Goal" and not is_shootout(p)]
    if not me or not goals:
        return None, None
    p = goals[-1]
    g = feed.get("Game", {})
    side = next((s for s in SIDES if cfg["team_match"] in (g.get(s, {}).get("Name") or "").lower()), None)
    pl = p.get("Player") or {}
    if pl.get("Team") == side and pl.get("UniformNumber") == me:
        return "scores", f"{pl.get('FirstName', '')} {pl.get('LastName', '')}".strip()
    am = re.search(r"assist(?:ed)? by ([^;]*)", p.get("Narrative") or "", re.I)
    for x in p.get("InvolvedPlayers") or []:
        if x.get("Team") == side and x.get("UniformNumber") == me and am and (x.get("LastName") or "?") in am.group(1):
            return "assist", f"{x.get('FirstName', '')} {x.get('LastName', '')}".strip()
    return None, None


def season_line(number):
    """'Season: 0G 1A, 12 SOG, +2' from the published season data, or None."""
    season = load_json(os.environ.get("RDL_SEASON") or os.path.join(RINK, "site", "data", "season.json"), {})
    p = (season.get("players") or {}).get(str(number))
    if not p:
        return None
    est = (season.get("est_toi") or {}).get(str(number))
    line = f"Season ({p['gp']} gp): {p['g']}G {p['a']}A, {p['sog']} SOG, +/- {p['pm']:+d}"
    if est and est.get("goals"):
        line += f", ~{est['toi']:.0f} min/game"
    return line


def odds_js():
    """The app's odds model (odds.js): next to the published alert job (alerts/../odds.js), else the repo's."""
    script = os.environ.get("RDL_LIVE_ODDS") or os.path.join(RINK, "tools", "live_odds.js")
    for p in (os.environ.get("RDL_ODDS_JS"), os.path.join(os.path.dirname(script), "..", "odds.js"),
              os.path.join(RINK, "web", "odds.js")):
        if p and os.path.exists(p):
            return os.path.abspath(p)
    return None


# app-alert games: the same model as the app, from either team's side (tools/live_odds.js is the build team's)
PUSH_ODDS_JS = r"""
const [path, preText, side, playoff] = process.argv.slice(1);
const O = require(path);
let buf = "";
process.stdin.on("data", (d) => (buf += d));
process.stdin.on("end", () => {
  const feed = JSON.parse(buf), pre = JSON.parse(preText), po = playoff === "playoff";
  let st = O.walk(feed, null, pre, { side, playoff: po }).state;
  if ((feed.Game || {}).IsComplete) st.final = true;
  st = O.headerClock(feed, st, po);
  process.stdout.write(JSON.stringify({ p: O.prob(pre, st), period: st.period, left: Math.round(st.left), final: st.final }));
});
"""


def push_odds(feed, side, pre, playoff=False):
    """Win/tie/loss chances for the team on `side` of the feed (pre: its pregame expected goals and shots)."""
    import shutil
    node = next((n for n in NODES if os.path.exists(n)), None) or shutil.which("node")
    path = odds_js()
    if not node or not path or side not in SIDES:
        return None
    pre = pre or {"us": 2.6, "them": 2.4}
    r = subprocess.run([node, "-e", PUSH_ODDS_JS, path, json.dumps(pre), side, "playoff" if playoff else "regular"],
                       input=json.dumps(feed), capture_output=True, text=True, timeout=10)
    return json.loads(r.stdout) if r.returncode == 0 and r.stdout else None


def game_odds(feed, game):
    if game.get("app_alerts"):
        return push_odds(feed, game.get("side"), game.get("pre"), game.get("playoff"))
    return live_odds(feed, game["date"])


def enrich(alerts, feed, game, cfg):
    """Add the app to alerts: win chances (feature odds.in_alerts), the followed player's line (alert.player), a
    tap-through."""
    if not alerts:
        return alerts
    ctx = alert_ctx(game, cfg)
    try:
        odds = game_odds(feed, game) if feature_on("odds.in_alerts", ctx) else None
    except Exception as e:      # odds are a bonus; never block an alert
        log(f"odds unavailable: {e}")
        odds = None
    me = str(cfg.get("focus_player") or "") if feature_on("alert.player", ctx) else ""
    g = feed.get("Game", {})
    side = game.get("side") if game.get("side") in SIDES else None
    if side:                    # app-alert games: the side follow_game settled on
        mine = (g.get(side) or {}).get("Name")
        them = (g.get("VisitingTeam" if side == "HomeTeam" else "HomeTeam") or {}).get("Name")
    else:
        mine = next((g[x].get("Name") for x in SIDES if cfg["team_match"] in (g.get(x, {}).get("Name") or "").lower()), None)
        them = next((g[x].get("Name") for x in SIDES if cfg["team_match"] not in (g.get(x, {}).get("Name") or "").lower()), None)
    us = cfg.get("team_name") or clean_name(mine) or "Us"
    opp = them or game.get("opponent") or "Opponent"          # the feed's own name for them
    out = []
    for a in alerts:
        a = dict(a)
        extra, public = [], []      # public: what everyone with alerts on in the app gets (no followed player)
        title0 = a["title"]
        final = a["title"].startswith("FINAL")
        if odds and not final and not a["title"].startswith("No live stats"):
            w, t, l = odds["p"]
            when = ""
            if odds.get("left") is not None and odds.get("period"):
                left = int(odds["left"])
                when = f" ({period_label(int(odds['period']), 3)}, {left // 60}:{left % 60:02d} left)"
            chances = f"{us} {w:.0%}" + (f" · tie {t:.0%}" if t >= 0.005 else "") + f" · {opp} {l:.0%}" + when
            extra.append("Win odds: " + chances)          # the ntfy channel's wording, unchanged
            public.append("Win chance: " + chances)       # the app's wording
        if me and (final or a["title"].startswith("End of")):
            pl = player_line(feed, cfg["team_match"], me)
            if pl:
                extra.append(pl)
            if final:
                sl = season_line(me)
                if sl:
                    extra.append(sl)
        if me and "goal" in a["title"].lower() and not final and not a["title"].startswith(("End of", "Score correction")):
            flag, who = focus_goal_flag(feed, cfg)
            if flag:
                a["title"] = (f"{who} scores! " if flag == "scores" else f"{who} assist! ") + a["title"]
                a["priority"] = 5
                a["tags"] = ["star"] + list(a.get("tags") or [])
        base = (a.get("message") or "").rstrip()
        if a.get("push") is False or title0.startswith("No live stats"):
            a["push"] = False                 # about your player, or a warning for you: ntfy only
        else:
            a["push"] = {"title": title0, "message": "\n".join([base] + public) if public else base}
        if extra:
            a["message"] = base + "\n" + "\n".join(extra)
        stats = a.get("click")
        site = site_url()
        if site:
            a["click"] = site + "#today"      # the game's own screen, even in a browser that has nothing stored
        else:
            a.pop("click", None)
        if stats:
            a["actions"] = [{"action": "view", "label": "Official live stats", "url": stats}]
        out.append(a)
    return out


def publish_site():
    """Hand off to the rink tracker: stat sheets, ratings and the phone site (runs on its own)."""
    if not os.path.exists(RINK_UPDATE):
        return
    try:
        subprocess.Popen(["/usr/bin/python3", RINK_UPDATE, "--no-video"], cwd=os.path.dirname(RINK_UPDATE),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        log("Started the Red Dragons Live update")
    except OSError as e:
        log(f"couldn't start the site update: {e}")


# ---------------------------------------------------------------- app alerts for any team (cloud runs)
# Alongside the config team's game, a cloud run follows every game of a team whose phones turned app alerts on
# (from the published scoreboard.json: every league game yesterday, today and tomorrow, with its live feed).
# Each (game, team) gets its own thread, its own copy of the alert engine and its own push sender; the threads
# never touch the run's state, which takes their results when they finish (so nothing is shared mid-run).
PUSH_MAX_GAMES = 24       # games followed at once for app alerts (a busy night has about 30 games in all)
PUSH_MAX_PICKS = 200      # a hard stop on the games one run considers
PUSH_SCAN = 300           # re-read which teams have phones this often (s)
PUSH_TICK = 30            # look for a window that just opened this often (s)
PUSH_KEEP_DAYS = 3        # app-alert games' state is kept this long


def scoreboard_path():
    return os.environ.get("RDL_SCOREBOARD") or os.path.join(os.path.dirname(season_path()), "scoreboard.json")


def _when_utc(s):
    """A start time from scoreboard.json as an aware datetime (no zone written: UTC), or None."""
    if not s:
        return None
    try:
        t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def board_games(board):
    """(day, game) for every game in scoreboard.json: yesterday's, today's and tomorrow's lists."""
    out = []
    board = board or {}
    for part in (board.get("prev") or {}, board, board.get("next") or {}):
        for x in part.get("games") or []:
            if isinstance(x, dict):
                out.append((part.get("date"), x))
    return out


def board_window(day, x):
    """A scoreboard game's alert window, like window(): 20 minutes before the start to 5 hours after; with no
    start time, 10 AM to midnight Eastern on its day. None if neither is known."""
    t = _when_utc(x.get("start"))
    if t is not None:
        t = t.astimezone(TZ)
        return t - WINDOW_BEFORE, t + WINDOW_AFTER
    try:
        d = date.fromisoformat(day or "")
    except ValueError:
        return None
    return datetime.combine(d, dtime(10, 0), TZ), datetime.combine(d, dtime(23, 59), TZ)


def _flip(pre):
    """Pregame rates from the other team's side (scoreboard.json writes them from the home team's)."""
    if not isinstance(pre, dict):
        return None
    out = {"us": pre.get("them"), "them": pre.get("us"), "usShots": pre.get("themShots"), "themShots": pre.get("usShots")}
    return {k: v for k, v in out.items() if v is not None} or None


def pick_push_games(board, counts, now, until, build=(), limit=PUSH_MAX_PICKS):
    """The (game, team) pairs to follow for app alerts: every game of a team with phones signed up whose window
    is open at `now` or opens by `until`, most phones first. The config team (build) is left out: its alerts
    come from the main follower (ntfy and its phones). A game needs a live feed and must not be over already.
    A phone signed up for both teams of a game gets one side's alerts, always the same side (so a resumed
    game never switches it): the config team's if it plays, else the home team's. Each pick's `skip` names
    the teams whose phones the other side covers."""
    build = [t for t in (build or []) if t]
    out = []
    for day, x in board_games(board):
        w = board_window(day, x)
        if not w or w[1] <= now or w[0] > until or x.get("final") or not x.get("folder"):
            continue
        start = _when_utc(x.get("start"))
        gdate = start.astimezone(TZ).date().isoformat() if start else day
        ids = {"home": x.get("home_id"), "away": x.get("away_id")}
        game = f"{gdate}|{ids['home'] or norm(x.get('home'))}|{ids['away'] or norm(x.get('away'))}"
        for side in ("home", "away"):
            tid, other = ids[side], "away" if side == "home" else "home"
            phones = int((counts or {}).get(tid) or 0) if tid else 0
            if phones <= 0 or tid in build:
                continue
            names = lambda s: [n for n in dict.fromkeys([x.get(f"{s}_name"), x.get(s), x.get(f"{s}_team")]) if n]
            out.append({
                "key": f"{game}|{tid}", "game": game, "team": tid, "phones": phones, "date": gdate,
                "start": (start.astimezone(TZ) if start else w[0]).isoformat(), "tba": start is None, "window": w,
                "folder": x["folder"], "sport": x.get("sport"), "venue": side,
                "name": x.get(f"{side}_name") or x.get(side) or tid, "opponent": x.get(f"{other}_name") or x.get(other) or "",
                "us_names": names(side), "feed_names": names(side) + names(other),
                "pre": x.get("pre") if side == "home" else _flip(x.get("pre")), "playoff": bool(x.get("playoff")),
                "skip": list(build) if ids[other] in build else [ids[other]] if side == "away" and ids[other] else [],
                **({"league": x["league"]} if x.get("league") else {}),     # a board row's league (_follow: its switches)
            })
    out.sort(key=lambda p: (-p["phones"], p["window"][0], p["key"]))       # most phones first when places run short
    return out[:limit]


class AppAlertGames:
    """The app-alert games of one cloud run: a supervisor thread re-reads which teams have phones, starts a
    follower thread for each game whose window opens (at most PUSH_MAX_GAMES at once, most phones first), and
    finish() hands their state to the run."""

    def __init__(self, cfg, state, board, job_end, counts, dry_run=False, push=None, follow=None,
                 limit=PUSH_MAX_GAMES, clock=time.monotonic):
        self.cfg, self.board, self.job_end, self.dry_run, self.limit = cfg, board, job_end, dry_run, limit
        self.build = build_teams(cfg)
        self.saved = dict(state.get("push") or {})       # earlier runs' state per (game, team)
        self.counts_fn = counts
        self.push_fn = push or (lambda team, skip: WebPush(teams=[team], skip=skip, flag=True))
        self.follow = follow or follow_game
        self.clock = clock
        self.picks, self.threads, self.results = {}, {}, {}
        self.counts, self.counts_at = {}, None
        self.lock = threading.Lock()
        self.halt = threading.Event()
        self.sup = None

    def start(self):
        self.sup = threading.Thread(target=self._supervise, name="app-alerts", daemon=True)
        self.sup.start()

    def _supervise(self):
        while not self.halt.is_set():
            try:
                self.scan(datetime.now(TZ))
            except Exception as e:  # noqa: BLE001 - never stops the config team's alerts
                log(f"app alerts: {e}")
            self.halt.wait(PUSH_TICK)

    def done(self, key):
        st = self.results.get(key) or self.saved.get(key) or {}
        return bool(((st.get("games") or {}).get(key) or {}).get("done"))

    def scan(self, now):
        if self.counts_at is None or self.clock() - self.counts_at >= PUSH_SCAN:
            try:
                self.counts = self.counts_fn() or {}
            except Exception as e:  # noqa: BLE001 - keep the last answer
                log(f"app alerts: couldn't read which teams have phones signed up: {e}")
            self.counts_at = self.clock()
        picks = pick_push_games(self.board, self.counts, now, max(self.job_end, now + CHAIN_AHEAD), self.build)
        with self.lock:
            fresh = {p["key"]: p for p in picks}
            for k in list(self.picks):
                if k not in self.threads and k not in fresh:
                    del self.picks[k]           # moved or dropped (a re-read scoreboard) before it started
            for k, p in fresh.items():
                if k not in self.threads:
                    self.picks[k] = p           # a game not started yet takes its latest time
        running = sum(1 for t in self.threads.values() if t.is_alive())
        for p in picks:
            if p["key"] in self.threads or self.done(p["key"]) or p["window"][0] > now or now >= self.job_end:
                continue
            if running >= self.limit:
                log(f"app alerts: {self.limit} games at once already; {p['name']} waits for a free place")
                break
            t = threading.Thread(target=self._follow, args=(self.picks[p["key"]],), name=f"alerts-{p['team']}", daemon=True)
            self.threads[p["key"]] = t
            running += 1
            t.start()

    def windows(self):
        """Alert windows of the app-alert games not done yet (for plan_run)."""
        with self.lock:
            picks = list(self.picks.values())
        return [p["window"] for p in picks if not self.done(p["key"])]

    def _follow(self, p):
        key = p["key"]
        st = copy.deepcopy(self.saved.get(key) or {})
        st.setdefault("games", {})
        st["date"] = p["date"]
        cfg = {"sport": p.get("sport") or self.cfg.get("sport"), "team_match": (p["name"] or "").lower(),
               "team_name": p["name"], "home_folder": p["folder"], "known_folders": {}, "focus_player": ""}
        game = {"id": key, "date": p["date"], "start": p["start"], "tba": p["tba"], "venue": p["venue"],
                "opponent": p["opponent"], "app_alerts": True, "pre": p["pre"], "playoff": p["playoff"],
                "feed_names": p["feed_names"], "us_names": p["us_names"], "team_id": p["team"],
                "league": p.get("league") or LEGACY_LEAGUE}      # the pick's league (alert_ctx; pick and state keys untouched)
        end = p["window"][1]
        deadline = min(end, self.job_end)
        try:
            notifier = Notifier(cfg, dry_run=self.dry_run, push=self.push_fn(p["team"], p["skip"]), ntfy=False)
            final = self.follow(cfg, game, st, notifier, folder=p["folder"], deadline=deadline, state_path=None, archive=False)
            if not final and deadline < end:
                st["games"].setdefault(key, {})["done"] = False      # the run ran out, not the game: the next run resumes
        except Exception as e:  # noqa: BLE001
            log(f"app alerts for {p['name']}: {e}")
        self.results[key] = st

    def finish(self, state, wait=150):
        """Stop, wait for the followers (they stop at the run's end), and put their state into the run's."""
        self.halt.set()
        if self.sup:
            self.sup.join(timeout=10)
        until = self.clock() + wait
        for t in list(self.threads.values()):
            t.join(timeout=max(0.1, until - self.clock()))
        keep = (datetime.now(TZ).date() - timedelta(days=PUSH_KEEP_DAYS)).isoformat()
        merged = {k: v for k, v in self.saved.items() if str((v or {}).get("date") or "") >= keep}
        for k, t in self.threads.items():
            if t.is_alive():
                log(f"app alerts: {k} hadn't stopped; its progress isn't kept")
            elif k in self.results:
                merged[k] = self.results[k]
        state["push"] = merged


# ---------------------------------------------------------------- one game day of cloud runs
# GitHub's schedule can't be trusted to start the alert job (it fired a handful of times a day in early Dec
# 2026), so on a game day each run starts the next one itself. A run follows every window it can and waits
# between them; when its 6-hour limit comes with a game still to follow today, the workflow starts the next
# run after this one has saved its state (alerts.yml, job "chain"). The first run of a day comes from
# whichever is first: GitHub's schedule, the season job's nudge, the Mac (cloudwatch.py) or the day before.
GAME_SPAN = timedelta(hours=3, minutes=30)   # window opening to the final, for nearly every game
HANDOFF_LEAD = timedelta(minutes=10)         # a game that won't fit in this run: the next run starts this early
CHAIN_AHEAD = timedelta(hours=13)            # a later window within this: keep the day going (6:38 AM -> 7:30 PM)
MIN_CHAIN_RUN = timedelta(minutes=10)        # a run shorter than this never starts another (no loop of short runs)
DAY_REFRESH = timedelta(minutes=10)          # a run re-reads the schedule and scoreboard this often (a game moved)


def plan_run(windows, now, job_end):
    """What a cloud run does next, given the alert windows [(start, end)] of the games still to follow:
      ("follow", None)   a window is open
      ("wait", until)    nothing open yet; ask again at `until` (the run's own end at the latest)
      ("chain", why)     end this run and start a fresh one (the time is up, or the next game won't fit)
      ("stop", why)      nothing more today: end without starting another run"""
    live = [(s, e) for s, e in windows if e > now]
    if not live:
        return "stop", "no game left to follow"
    nxt = min(s for s, _ in live)
    if now >= job_end:
        if nxt <= now + CHAIN_AHEAD:
            return "chain", "this run's time is up with a game still to follow"
        return "stop", f"this run's time is up; the next game's alerts start {nxt:%a %b %d %H:%M}"
    if nxt <= now:
        return "follow", None
    if nxt - now > CHAIN_AHEAD:
        return "stop", f"the next game's alerts start {nxt:%a %b %d %H:%M}, too far ahead to wait for"
    if nxt + GAME_SPAN <= job_end:
        return "wait", nxt
    handoff = nxt - HANDOFF_LEAD
    if now >= handoff:
        return "chain", "a fresh run will cover the next game from start to final"
    return "wait", min(handoff, job_end)


def chain_decision(step, why, ran, dry_run=False):
    """(start the next run?, why) at the end of a run."""
    if step != "chain":
        return False, str(why)
    if dry_run:
        return False, "a dry run never starts another"
    if ran < MIN_CHAIN_RUN:
        return False, (f"this run lasted only {int(ran.total_seconds() // 60)} min, so it doesn't start another "
                       f"(a guard against a loop of short runs); the schedule and the Mac still can ({why})")
    return True, str(why)


# alerts.yml names each run after its mode ("Game alerts (cloud)"); a test, dry or check run never starts the next.
# The mode is a fixed list in alerts.yml (and anything else fails at once), so case and spaces never matter here;
# matched loosely anyway, the same as the season nudge's jq and cloudwatch.py.
NOT_A_GAME_RUN = re.compile(r"\(\s*(test|dry|check)\s*\)\s*$", re.I)


def other_active_runs(runs, own_id):
    """Alert runs other than this one that are queued or running and will carry the game day on (gh run list
    --json databaseId,status,displayTitle). A run started by hand to test, dry-run or check doesn't count: it
    ends without starting the next run. A run listed without its title counts (the older workflow)."""
    return [r for r in runs or [] if isinstance(r, dict) and str(r.get("databaseId")) != str(own_id)
            and r.get("status") not in ("completed", None)
            and not NOT_A_GAME_RUN.search(str(r.get("displayTitle") or ""))]


def load_board(fresh=False):
    """scoreboard.json: the copy this run started with, or (fresh) the latest published one, read from the
    repository's site branch when the run knows its repository; None if it can't be read."""
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if fresh and repo:
        try:
            board = fetch_json(f"https://raw.githubusercontent.com/{repo}/gh-pages/data/scoreboard.json")
            return board if isinstance(board, dict) else None
        except Exception as e:  # noqa: BLE001
            log(f"couldn't re-read the scoreboard: {str(e)[:120]}")
            return None
    board = load_json(scoreboard_path(), None)
    return board if isinstance(board, dict) else None


def refresh_day(cfg, state, hub=None):
    """Re-read the schedule (a game moved to another time today) and, for app alerts, the scoreboard. A read that
    fails keeps what the run had."""
    try:
        games = load_schedule(cfg)
        before = {g.get("id"): g.get("start") for g in state.get("schedule") or []}
        if before != {g.get("id"): g.get("start") for g in games}:
            log("The schedule changed; following the new times")
        state["schedule"] = games
        state["schedule_at"] = time.time()
    except Exception as e:  # noqa: BLE001 - the schedule the run has
        log(f"schedule refresh failed: {e}")
    if hub is not None and hasattr(hub, "board"):
        board = load_board(fresh=True)
        if board is not None:
            hub.board = board


def cloud_day(cfg, args, chain_file, now_fn=None, sleep=None, hub=None):
    """A cloud run that covers the game day (cmd_cloud with TRACKER_CHAIN_FILE): follows every alert window it
    can, waits between them, and writes whether the workflow should start the next run."""
    now_fn = now_fn or (lambda: datetime.now(TZ))
    sleep = sleep or (lambda s: time.sleep(s))
    started = now_fn()
    job_end = started + timedelta(minutes=args.max_minutes)
    notifier = Notifier(cfg, dry_run=args.dry_run)
    state = load_json(STATE_PATH, {})
    state.setdefault("games", {})
    try:
        state["schedule"] = load_schedule(cfg)
        state["schedule_at"] = time.time()
    except Exception as e:  # noqa: BLE001 - the cached schedule, if any
        log(f"schedule refresh failed: {e}")
    if hub is None and notifier.push.on:
        board = load_board() or {}
        hub = AppAlertGames(cfg, state, board, job_end, counts=lambda: push_team_counts(notifier.push.key, url=notifier.push.url),
                            dry_run=args.dry_run)
        log("App alerts are on: every team with phones signed up gets its games followed too")
    if hub is not None:
        hub.start()
    step, why, said = "stop", "no game left to follow", None
    read_at = started
    try:
        while True:
            now = now_fn()
            if now - read_at >= DAY_REFRESH:            # a waiting run must see a game moved earlier today
                refresh_day(cfg, state, hub)
                read_at = now
            main = [g for g in state.get("schedule") or [] if not state["games"].get(g["id"], {}).get("done")
                    and playable(g) and window(g)[1] > now]
            step, why = plan_run([window(g) for g in main] + (hub.windows() if hub is not None else []), now, job_end)
            if step == "follow":
                opened = [g for g in main if window(g)[0] <= now]
                if opened:
                    game = min(opened, key=lambda g: window(g)[0])
                    end = window(game)[1]
                    deadline = min(end, job_end)
                    final = follow_game(cfg, game, state, notifier, deadline=deadline)
                    if not final and deadline < end:
                        state["games"][game["id"]]["done"] = False     # the run ran out, not the game: resumed next run
                        log("Job time limit reached; the next run picks the game back up")
                    notifier.flush()
                    save_json(STATE_PATH, state)
                else:
                    sleep(max(1.0, min(PUSH_TICK, (job_end - now).total_seconds())))   # app-alert games only
                continue
            if step == "wait":
                if said != why:
                    log(f"Waiting until {why:%H:%M} for the next game's alerts")
                    said = why
                sleep(max(1.0, min(60.0, (why - now).total_seconds())))
                continue
            break
    finally:
        if hub is not None:
            hub.finish(state)
        notifier.flush()
        save_json(STATE_PATH, state)
    chain, reason = chain_decision(step, why, now_fn() - started, args.dry_run)
    save_json(chain_file, {"chain": chain, "why": reason, "at": now_fn().isoformat()})
    log(("Starting the next run: " if chain else "Not starting another run: ") + reason)
    return chain


# ---------------------------------------------------------------- commands

def playable(g):
    """Postponed or canceled games aren't followed (a postponed game reappears on its new date)."""
    return g.get("status") not in ("postponed", "canceled")


def cmd_run(cfg, args):
    lock = open(LOCK_PATH, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit("Another tracker is already running.")
    notifier = Notifier(cfg, dry_run=args.dry_run)
    state = load_json(STATE_PATH, {})
    state.setdefault("games", {})
    log(f"Tracker started{' (dry run)' if args.dry_run else ''}; alerts go to the ntfy topic in the settings")   # never the topic itself: logs can be public
    while True:
        notifier.flush()
        if time.time() - state.get("schedule_at", 0) > SCHEDULE_REFRESH or not state.get("schedule"):
            try:
                state["schedule"] = load_schedule(cfg)
                state["schedule_at"] = time.time()
                log(f"Schedule refreshed: {len(state['schedule'])} games")
            except Exception as e:  # noqa: BLE001 - keep the cached schedule, retry in an hour
                log(f"schedule refresh failed: {e}")
                state["schedule_at"] = time.time() - SCHEDULE_REFRESH + 3600
            save_json(STATE_PATH, state)
        now = datetime.now(TZ)
        games = [g for g in state.get("schedule") or [] if not state["games"].get(g["id"], {}).get("done")
                 and playable(g)]
        active = next((g for g in games if window(g)[0] <= now <= window(g)[1]), None)
        if active:
            with KeepAwake():
                follow_game(cfg, active, state, notifier)
            continue
        upcoming = [window(g)[0] for g in games if window(g)[0] > now]
        wait = (min(upcoming) - now).total_seconds() if upcoming else 3600
        time.sleep(max(5, min(300, wait)))  # short naps so a sleep/wake or clock jump can't oversleep a game


def cmd_cloud(cfg, args):
    """One pass for a scheduled cloud job: follow a game whose alert window is open or about to
    open, else exit. The job runs every 15 minutes; state (which games are done, the alert
    engine) is carried between runs by the workflow's cache. With TRACKER_CHAIN_FILE set (the
    current workflow), the run covers the whole game day instead (cloud_day)."""
    if os.environ.get("TRACKER_CHAIN_FILE"):
        return cloud_day(cfg, args, os.environ["TRACKER_CHAIN_FILE"])
    notifier = Notifier(cfg, dry_run=args.dry_run)
    state = load_json(STATE_PATH, {})
    state.setdefault("games", {})
    try:
        state["schedule"] = load_schedule(cfg)
        state["schedule_at"] = time.time()
    except Exception as e:  # noqa: BLE001
        log(f"schedule refresh failed: {e}")
        if not state.get("schedule"):
            return
    now = datetime.now(TZ)
    job_end = now + timedelta(minutes=args.max_minutes)
    soon = now + timedelta(minutes=args.lookahead)
    games = [g for g in state["schedule"] if not state["games"].get(g["id"], {}).get("done")
             and playable(g) and window(g)[0] <= soon and window(g)[1] > now]
    if not games:
        nxt = min((window(g)[0] for g in state["schedule"] if window(g)[0] > now), default=None)
        log(f"No game in the next {args.lookahead} minutes" + (f"; next window opens {nxt:%a %b %d %H:%M}" if nxt else ""))
        save_json(STATE_PATH, state)
        return
    game = min(games, key=lambda g: window(g)[0])
    start, end = window(game)
    if start > now:
        log(f"Waiting {int((start - now).total_seconds())} s for the window to open")
        time.sleep((start - now).total_seconds())
    deadline = min(end, job_end)
    final = follow_game(cfg, game, state, notifier, deadline=deadline)
    if not final and deadline < end:
        state["games"][game["id"]]["done"] = False     # the job ran out, not the game: next run resumes
        log("Job time limit reached; the next run picks the game back up")
    notifier.flush()
    save_json(STATE_PATH, state)


def cmd_schedule(cfg, args):
    state = load_json(STATE_PATH, {})
    games = load_schedule(cfg)
    today = datetime.now(TZ).date().isoformat()
    checked = {}
    for g in games:
        if g["date"] < today and not args.all:
            continue
        folder = resolve_folder(cfg, g, state)
        status = ""
        if args.check and folder:
            if folder not in checked:
                try:
                    fg = fetch_feed(folder, cfg["sport"], "game")["Game"]
                    checked[folder] = (f"feed ok, last game {fg.get('Date')}: "
                                       f"{fg['VisitingTeam']['Name']} @ {fg['HomeTeam']['Name']}")
                except Exception as e:  # noqa: BLE001
                    checked[folder] = f"FEED ERROR {e}"
            status = "  [" + checked[folder] + "]"
        when = datetime.fromisoformat(g["start"])
        clock = "TBA" if g["tba"] else when.strftime("%I:%M %p").lstrip("0")
        print(f"{when:%a %b %d} {clock:>8}  {g['venue']:<7} {g['opponent']:<32} "
              f"feed: {folder or 'look up on game day'}{status}")
    save_json(STATE_PATH, state)  # keeps any folders discovered along the way


def cmd_test(cfg, args):
    send_ntfy(cfg, {"title": f"{cfg['team_name']} tracker connected",
                    "message": f"Goals, period ends and finals for {cfg['team_name']} games will show up here.",
                    "priority": 3, "tags": ["white_check_mark"]})
    print("Sent a test notification to the ntfy topic in the settings")
    # app alerts: the config team's phones only (a test never reaches other teams' fans)
    r = WebPush(teams=build_teams(cfg)).deliver({"title": f"{cfg['team_name']} alerts are on",
                                                "message": "Goals, period ends and finals will show up here."})
    if r is not None:
        print(f"Web push: {r[0]} phones reached, {r[1]} turned off, {r[2]} failed")


def cmd_chain_check(args):
    """0: start the next alert run; 10: another one is already queued or running, so don't. A run list that
    can't be read starts one anyway (GitHub's concurrency group still keeps it to one run at a time)."""
    runs = load_json(args.runs, None)
    if not isinstance(runs, list):
        print("Couldn't read the list of alert runs; starting the next one anyway")
        return 0
    other = other_active_runs(runs, args.run_id)
    if other:
        print(f"Another alert run is already {other[0].get('status')}; it carries on, so not starting one")
        return 10
    print("No other game-day alert run is waiting (a test, dry or check run doesn't count); starting the next one")
    return 0


def snapshots(feed):
    """The feed as it looked after each play, for replaying a finished game."""
    plays = feed.get("Plays") or []
    for k in range(len(plays) + 1):
        sub = plays[:k]
        g = copy.deepcopy(feed["Game"])
        score = {s: 0 for s in SIDES}
        for p in sub:
            if p.get("Type") == "Goal" and isinstance(p.get("Score"), dict) and not is_shootout(p):
                score = {s: int(p["Score"].get(s) or 0) for s in SIDES}
        for s in SIDES:
            g[s]["Score"] = score[s]
        g["Period"] = int(sub[-1].get("Period") or 1) if sub else 1
        g["HasStarted"] = bool(sub)
        g["IsComplete"] = False  # exercise our own end-of-game logic, not the SID's flag
        g["LastPlays"] = sub[-5:]
        snap = dict(feed)
        snap["Game"], snap["Plays"] = g, sub
        yield snap


def cmd_replay(cfg, args):
    src = args.source
    feed = load_json(src, None) if os.path.exists(src) else fetch_feed(src, args.sport or cfg["sport"], "full")
    team = (args.team or cfg["team_match"]).lower()
    g = feed["Game"]
    print(f"Replaying {g['Date']}: {g['VisitingTeam']['Name']} @ {g['HomeTeam']['Name']} "
          f"({len(feed.get('Plays') or [])} plays) as '{team}'\n")
    gs, t = {}, 1_000_000.0
    snaps = list(snapshots(feed))
    notifier = Notifier(cfg, dry_run=not args.send)
    for k, snap in enumerate(snaps):
        if k < args.join_at:
            continue
        t += LIGHT_POLL
        note_activity(gs, snap, t)
        for a in process(snap, gs, team, t):
            print(f"[play {k:>3}] {a['title']}\n            {a['message'].replace(chr(10), chr(10) + ' ' * 12)}")
            notifier.deliver(a) if args.send else None
    for _ in range(int(2 * QUIET_FINAL / LIGHT_POLL)):  # let the clock run so the quiet-feed rules can fire
        if gs.get("final"):
            break
        t += LIGHT_POLL
        note_activity(gs, snaps[-1], t)
        for a in process(snaps[-1], gs, team, t):
            print(f"[+{(t - 1_000_000) / 60:.0f} min] {a['title']}\n            "
                  f"{a['message'].replace(chr(10), chr(10) + ' ' * 12)}")
    if not gs.get("final"):
        print("(no final detected)")


def cmd_watch(cfg, args):
    cfg = dict(cfg, sport=args.sport or cfg["sport"])
    if args.team:
        cfg["team_match"] = args.team.lower()
    today = datetime.now(TZ)
    game = {"id": f"watch-{args.folder}-{today:%Y%m%d}", "date": today.date().isoformat(),
            "start": today.isoformat(), "tba": False, "venue": "watch", "opponent": args.folder}
    # own state file: the background tracker rewrites state.json and would clobber this
    state_path = os.path.join(HERE, "watch-state.json")
    state = load_json(state_path, {})
    if args.fresh:
        state.get("games", {}).pop(game["id"], None)
    with KeepAwake():
        follow_game(cfg, game, state, Notifier(cfg, dry_run=args.dry_run), folder=args.folder,
                    deadline=today + timedelta(hours=args.hours), state_path=state_path)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("run", help="background loop")
    p.add_argument("--dry-run", action="store_true", help="log alerts instead of sending them")
    p = sub.add_parser("schedule", help="upcoming games and their feeds")
    p.add_argument("--check", action="store_true", help="also confirm each feed responds")
    p.add_argument("--all", action="store_true", help="include past games")
    sub.add_parser("test", help="send a test notification")
    p = sub.add_parser("cloud", help="one pass for a scheduled cloud job (GitHub Actions)")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--lookahead", type=int, default=25, help="minutes ahead to start waiting for a game")
    p.add_argument("--max-minutes", type=int, default=340, help="stop following before the job time limit")
    p = sub.add_parser("replay", help="replay a finished game feed")
    p.add_argument("source", help="feed JSON file or a school's feed folder (e.g. cortland)")
    p.add_argument("--team", help="whose perspective (default from config)")
    p.add_argument("--sport", help="sport folder, e.g. whockey or mhockey")
    p.add_argument("--join-at", type=int, default=0, help="start partway through, as if the tracker came up late")
    p.add_argument("--send", action="store_true", help="actually send the alerts to ntfy")
    p = sub.add_parser("watch", help="follow one school's feed now")
    p.add_argument("folder")
    p.add_argument("--team", help="team name to follow (default from config)")
    p.add_argument("--sport", help="sport folder, e.g. whockey or mhockey")
    p.add_argument("--hours", type=float, default=5)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--fresh", action="store_true", help="forget earlier progress on this watch")
    p = sub.add_parser("chain-check", help="the cloud job: may the next run be started? exit 0 yes, 10 no")
    p.add_argument("runs", help="gh run list -w alerts.yml --json databaseId,status, saved to a file")
    p.add_argument("run_id", help="this run's id (GITHUB_RUN_ID)")
    args = ap.parse_args()
    if args.cmd == "chain-check":        # needs no settings (the chain job has only this file)
        sys.exit(cmd_chain_check(args))
    cfg = load_config()
    {"run": cmd_run, "schedule": cmd_schedule, "test": cmd_test, "replay": cmd_replay, "cloud": cmd_cloud,
     "watch": cmd_watch}.get(args.cmd or "run", cmd_run)(cfg, args if args.cmd else ap.parse_args(["run"]))


if __name__ == "__main__":
    main()
