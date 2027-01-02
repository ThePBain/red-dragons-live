#!/usr/bin/env python3
"""Live-feed folders for every team: which Sidearm live-stats folder a school's home games use.

A Sidearm school's live stats page (https://<site>/sidearmstats/whockey/summary) names its folder
(`livestats_foldername = "..."`), and the feed is https://sidearmstats.com/<folder>/whockey/game.json.
The rule is the alert tracker's discover_folder, copied here (the build must not import alerts/).
A game's feed is the home team's folder: the home team runs live stats.

Folders hardly ever change, so they're kept in a committed file, data/live-folders.json, keyed by the
school's site host ("www." dropped, lower case):
  {host: {"folder": str or null, "checked": "YYYY-MM-DD", "status": "ok" | "none" | "error",
          "confirmed"?: "YYYY-MM-DD" (last day the folder was read), "via"?: host the site redirects to,
          "note"?: str (why, for none/error)}}
  ok     the page named a folder
  none   the page was read (or doesn't exist, 404) and names no folder: not a Sidearm site, a redirect
         to a site that isn't, or a host on the never-fetch list
  error  the page couldn't be read (blocked, timeout, 5xx); tried again later
A failed or empty check never drops a folder found before: the entry keeps its folder and records the
new status, so a bot-check page or an outage can't take a team's live feed away. "none"/"error"
entries are checked again after 7 days, "ok" ones after 30. Builds only read the file (folder_for);
the Mac refreshes it:
  python3 livehost.py --refresh            check every stale host in data/d3-sites.json (network,
                                           at most one request a second)
  python3 livehost.py --refresh --force    check them all, stale or not
  python3 livehost.py                      print the table
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
import league  # noqa: E402
import paths  # noqa: E402
_L = league.current()               # read once, here (registry/<league>/league.json)
PATH = paths.repo_data(HERE, "live-folders.json", league=_L)
SITES = paths.repo_data(HERE, "d3-sites.json", league=_L)
SPORT = _L.sport
# the file's keys: D3 women's the bare host (as ever); another league's "<host>/<sport>", since one school's men's
# and women's teams have different folders (DESIGN 3.3)
LEGACY_KEYS = paths.legacy(_L)
UA = {"User-Agent": "Mozilla/5.0 (Macintosh) rink-tracker/0.1", "Accept": "*/*"}
TTL_OK = 30          # days before an "ok" entry is checked again
TTL_RETRY = 7        # days before a "none" or "error" entry is checked again
PAUSE = 1.0          # seconds between requests: at most one a second
# Sites this project never fetches, by agreement: NCAA's stats site, the conference site, and
# PrestoSports-hosted sites (Anna Maria's moved there in 2026). A redirect to one is refused too.
NEVER_FETCH = ("stats.ncaa.org", "sunyacsports.com", "goamcats.com", "prestosports.com")
# Schools whose own athletics site runs on PrestoSports (their home pages say so: "/landing/index", PrestoSports
# markup; checked Dec 4, 2026). They're never fetched either: PrestoSports sites turn automated reads away
# (several answer with a bot check), and they have no Sidearm live stats to find (league.json presto_schools).
PRESTO_SCHOOLS = tuple(_L.presto_schools)
PRESTO_NOTE = "a PrestoSports site: no Sidearm live stats, and not read automatically"
FOLDER_RE = re.compile(r'livestats_foldername\s*=\s*"([^"]+)"')
FEED_URL_RE = re.compile(r"sidearmstats\.com/([A-Za-z0-9_.-]+)/")
OK_FOLDER = re.compile(r"[A-Za-z0-9_.-]{1,64}")


class NeverFetch(Exception):
    """The host (or a redirect's target) is on the never-fetch list."""


def host_of(url):
    """The cache key for a site: its host, lower case, without "www." or a port. None if there isn't one."""
    if not url:
        return None
    parsed = urllib.parse.urlparse(url if "//" in url else "https://" + url)
    host = (parsed.hostname or "").lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    return host or None


def cache_key(host):
    """The file's key for a host (host_of's answer): the host itself for D3 women's, else "<host>/<sport>"."""
    if not host:
        return None
    return host if LEGACY_KEYS else f"{host}/{SPORT}"


def never_fetch(host):
    """True for a host on the never-fetch list, or a subdomain of one."""
    h = host_of(host) or ""
    return any(h == b or h.endswith("." + b) for b in NEVER_FETCH + PRESTO_SCHOOLS)


def never_fetch_note(host):
    """Why a never-fetch host isn't read, in the words data/live-folders.json keeps."""
    h = host_of(host) or ""
    return PRESTO_NOTE if any(h == b or h.endswith("." + b) for b in PRESTO_SCHOOLS) else "on the never-fetch list; not fetched"


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if never_fetch(newurl):
            raise NeverFetch(f"redirects to {host_of(newurl)}, which is on the never-fetch list")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_Redirects)


def fetch_text(url, timeout=20):
    """The default fetcher: (page text, final URL after redirects). Raises on any failure."""
    if never_fetch(url):
        raise NeverFetch(f"{host_of(url)} is on the never-fetch list")
    with _OPENER.open(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read().decode("utf-8", "replace"), r.geturl()


def summary_url(site, sport=None):
    sport = SPORT if sport is None else sport
    parsed = urllib.parse.urlparse(site if "//" in site else "https://" + site)
    return f"https://{parsed.netloc}/sidearmstats/{sport}/summary"


def check(site, fetch=None, sport=None):
    """One look at a school's live stats page: (status, folder, note). Never raises. For "ok" the note
    is the host the page redirected to, if it did ("via <host>")."""
    fetch = fetch or fetch_text
    host = host_of(site)
    if not host:
        return "none", None, "no site"
    if never_fetch(host):
        return "none", None, never_fetch_note(host)
    url = summary_url(site, sport)
    try:
        page, final = fetch(url)
    except NeverFetch as e:
        return "none", None, str(e)
    except Exception as e:  # noqa: BLE001 - unreachable, blocked or not Sidearm
        code = getattr(e, "code", None)
        if code in (404, 410):
            # a missing page, or a site that turns automated reads away with a 404 (several do)
            return "none", None, f"HTTP {code}: no live stats page, or the site turns automated reads away"
        return "error", None, (f"HTTP {code}" if code else type(e).__name__ + (f": {e}" if str(e) else ""))[:160]
    moved = host_of(final) if final and host_of(final) != host else None
    m = FOLDER_RE.search(page or "")
    folder = m.group(1).strip() if m else None
    if not folder and final:
        # the page itself may have sent us on to the feed site (https://sidearmstats.com/<folder>/...)
        m = FEED_URL_RE.search(final)
        folder = m.group(1) if m else None
    if folder and OK_FOLDER.fullmatch(folder):
        return "ok", folder, (f"via {moved}" if moved else None)
    if folder:
        return "none", None, "folder name looks wrong: " + folder[:40]
    return "none", None, (f"redirects to {moved}, no live stats folder there" if moved else "page names no live stats folder")


def discover_folder(site, fetch=None, sport=None):
    """A Sidearm school's live stats folder name, read from its live stats page; None if there's none
    or the page can't be read (the alert tracker's discover_folder, with an injectable fetcher)."""
    return check(site, fetch, sport)[1]


# ---------------------------------------------------------------- the committed cache

def load(path=None):
    path = path or PATH
    try:
        with open(path) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(cache, path=None):
    """Atomic: a reader never sees half a file."""
    path = path or PATH
    tmp = path + ".tmp"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(tmp, "w") as f:
        json.dump({k: cache[k] for k in sorted(cache)}, f, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


def stale(entry, today=None):
    """Whether an entry is due for another look."""
    if not entry or not entry.get("checked"):
        return True
    today = today or date.today()
    try:
        checked = date.fromisoformat(entry["checked"])
    except (TypeError, ValueError):
        return True
    ttl = TTL_OK if entry.get("status") == "ok" else TTL_RETRY
    return today - checked >= timedelta(days=ttl)


def merge(old, status, folder, note, today):
    """The new entry for a host; a failed or empty check keeps the folder found before.
    "confirmed" is the last day a check read the folder; "via" the host the site now redirects to."""
    entry = {"folder": folder, "checked": today.isoformat(), "status": status}
    if status == "ok":
        entry["confirmed"] = today.isoformat()
        if note and note.startswith("via "):
            entry["via"], note = note[4:], None
    elif old and old.get("folder"):
        entry["folder"] = old["folder"]
        entry["confirmed"] = old.get("confirmed") or old.get("checked")
        if old.get("via"):
            entry["via"] = old["via"]
        note = (note + "; " if note else "") + "kept the folder last read " + (entry["confirmed"] or "before")
    if note:
        entry["note"] = note
    return entry


def resolve_all(hosts, fetch=None, path=None, today=None, force=False, sleep=time.sleep, pause=PAUSE, log=None):
    """Check every host (a site URL or bare host) that's due, save the cache, and return
    {host: folder or None} for all of them. One request per host, `pause` seconds apart."""
    today = today or date.today()
    cache = load(path)
    out, changed, asked = {}, False, False
    seen = set()
    for site in hosts:
        host = host_of(site)
        if not host or host in seen:
            continue
        seen.add(host)
        key = cache_key(host)
        old = cache.get(key)
        if force or stale(old, today):
            if never_fetch(host):
                status, folder, note = "none", None, never_fetch_note(host)
            else:
                if asked and pause:
                    sleep(pause)
                asked = True
                status, folder, note = check(site if "//" in site else "https://" + site, fetch)
            cache[key] = merge(old, status, folder, note, today)
            changed = True
            if log:
                log(f"  {host}: {status} {cache[key].get('folder') or '-'}"
                    + (f"  ({cache[key]['note']})" if cache[key].get("note") else ""))
        out[host] = cache[key].get("folder")
    if changed:
        save(cache, path)
    return out


def folder_for(site, cache=None):
    """The live-feed folder for a school's site (URL or host), from the committed file; None if unknown.
    For a game, pass the home team's site: the home team runs live stats."""
    host = host_of(site)
    if not host:
        return None
    cache = load() if cache is None else cache
    if cache_key(host) in cache:
        return cache[cache_key(host)].get("folder")
    # a link on the host a school's old domain now redirects to (Colby: gocolbymules.com -> colbyathletics.com)
    return next((e.get("folder") for e in cache.values() if e.get("via") == host and e.get("folder")), None)


def site_hosts():
    with open(SITES) as f:
        return list(json.load(f).values())


def main(argv):
    if "--refresh" in argv:
        sites = site_hosts()
        res = resolve_all(sites, force="--force" in argv, log=print)
        cache = load()
        n_ok = sum(1 for h in res if (cache.get(cache_key(h)) or {}).get("status") == "ok")
        print(f"{n_ok} of {len(res)} hosts have a live stats folder; "
              f"{sum(1 for h in res if res[h])} with a folder in the file")
        return 0
    cache = load()
    for host in sorted(cache):
        e = cache[host]
        print(f"{host:34} {e.get('status', '?'):6} {e.get('folder') or '-':16} {e.get('checked', '')}  {e.get('note', '')}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
