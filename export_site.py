#!/usr/bin/env python3
"""Build the public site's data: season.json + one compact sheet per played game.

Everything the phone app needs that it can't read live:
  - the schedule (with each game's live-feed folder, so the app can follow it),
  - pre-game expected goals/shots from ratings.json for every game,
  - official player stats for every played game (sheets: live feed or box score),
  - your tagged ice time / possession per game (games/<id>/shifts-<n>.json),
  - team ratings + how well they would have predicted games already played.

  python3 export_site.py [--out site]
  python3 export_site.py --web-only [--out site]   just the app's files (web/ -> site/), no data, no network
"""
import argparse
import html
import json
import math
import os
import re
import shutil
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
import paths  # noqa: E402
sys.path.insert(0, paths.TRACKER)

import feeds         # noqa: E402
import feedread      # noqa: E402
import netcache      # noqa: E402
import ratings       # noqa: E402
import hudl          # noqa: E402

import focus  # noqa: E402
import brand  # noqa: E402
import league  # noqa: E402
TEAM = focus.FEED_MATCH


def load(p, default=None):
    try:
        with open(p) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def us_side(feed):
    """The focus team's side of a feed ("HomeTeam" or "VisitingTeam"), by its canonical name, else by
    the feed-name match focus.json gives; None if the feed doesn't have the team."""
    return feedread.side_of(feed, focus.TEAM) or feedread.side_of(feed, TEAM, loose=True)


# a schedule row whose opponent isn't known yet names its playoff round instead (league.json round_regex)
_L = league.current()               # read once, here (registry/<league>/league.json)
ROUND = re.compile(_L.round_regex)


def playoff_flag(opponent, team, day, games=None):
    """Is this schedule row a playoff game (overtime runs until a goal)? A row that names its round
    is one. A real opponent's game is looked up in every school's schedule (ncaa.postseason: a school
    marking it a playoff game, else the shape of the season), given that season's games (played +
    remaining, ncaa.season_games). Without them (update.py's game-day check) only round names count,
    and nothing is fetched."""
    import ncaa
    if ROUND.search(opponent or ""):
        return True
    if games is None or team not in ncaa.CONF:
        return False
    return bool(ncaa.postseason(focus.TEAM, team, day, games))


def schedule(page=None, cfg=None, games=None):
    """The focus team's schedule via the alert tracker's parser, with each game's feed folder.
    games: this season's games (ncaa.season_games played + remaining) for the playoff flag; by default
    the last season_games run's, if this build has made one (never a new crawl)."""
    import tracker
    if games is None:
        import ncaa
        if ncaa.LAST_RUN:
            games = ncaa.LAST_RUN.get("played", []) + ncaa.LAST_RUN.get("remaining", [])
    if page is None:
        cfg = load(os.path.join(paths.TRACKER, "config.json"), {}) if cfg is None else cfg
        url = cfg.get("schedule_url", "https://www.cortlandreddragons.com/sports/womens-ice-hockey/schedule")
        page = netcache.cached("schedule.html", lambda: ratings.get(url))
    cfg = cfg or {}
    out = []
    for g in tracker.parse_schedule(page):
        opp = g["opponent"]
        exhibition = "exhibition" in opp.lower()
        clean = re.sub(r"\s*\(Exhibition\)|^#[\d/]+\s*", "", opp).strip()
        key = tracker.norm(clean) if hasattr(tracker, "norm") else clean.lower()
        folder = cfg.get("home_folder") if g["venue"] == "home" else next(
            (v for k, v in cfg.get("known_folders", {}).items() if k in key or key in k), None)
        rank = re.match(r"#(\d+)", opp)
        out.append({"id": g["id"], "start": g["start"], "date": g["start"][:10], "opponent": clean,
                    "team": ratings.resolve(clean), "rank": int(rank.group(1)) if rank else None,
                    "venue": g["venue"], "folder": folder, "exhibition": exhibition, "tba": g.get("tba", False), "status": g.get("status"),
                    "playoff": playoff_flag(clean, ratings.resolve(clean), g["start"][:10], games)})
    return out


def game_line(feed, side, num):
    for grp in ("Skaters", "Goalies"):
        for r in feed["Stats"][side]["PlayerGroups"][grp]["Values"]:
            if r["Uni"] == str(num):
                return grp, r
    return None, None


def odds_range(R, team, home, draws=400):
    """How sure the pregame odds are: the matchup re-run with each team's rating drawn from its
    uncertainty (ratings.json sd); the 10th-90th percentile of Cortland's win chance."""
    import math
    import random
    import zlib
    rnd = random.Random(zlib.crc32(f"{team}|{home}".encode()))   # same draws every build (hash() changes per run)
    pr = pre_rates(R, team, home)
    sd_u = (R["teams"].get(focus.TEAM) or {}).get("sd") or [0.15, 0.15]
    sd_t = (R["teams"].get(team) or {}).get("sd") or [0.2, 0.2]
    wins = []
    for _ in range(draws):
        a_u, d_u, a_t, d_t = (rnd.gauss(0, s) for s in (sd_u[0], sd_u[1], sd_t[0], sd_t[1]))
        lu, lt = pr["us"] * math.exp(a_u - d_t), pr["them"] * math.exp(a_t - d_u)
        w, t, _ = ratings.outcome_probs(lu, lt)
        p_goal = 1 - math.exp(-(lu + lt) * 5 / 60)
        wins.append(w + t * p_goal * lu / (lu + lt))
    wins.sort()
    return [round(wins[int(0.1 * draws)], 3), round(wins[int(0.9 * draws) - 1], 3)]


def pre_rates(R, team, home):
    """Expected goals and shots per 60 for the focus team ("us") and the opponent; home is the focus
    team's venue ("home", "away", "neutral")."""
    return ratings.pre_rates(R, focus.TEAM, team, 1.0 if home == "home" else 0.0 if home == "away" else 0.5)


def compact(feed):
    """What the app needs from a sheet: game header, player lines, plays (no photos/ids)."""
    g = feed["Game"]
    keep_p = ("Team", "FirstName", "LastName", "UniformNumber")
    return {
        "Game": {k: g.get(k) for k in ("Date", "Period", "ClockSeconds", "IsComplete", "Rules")} |
                {s: {k: g[s].get(k) for k in ("Id", "Name", "Score")} for s in ("HomeTeam", "VisitingTeam")},
        "Stats": {s: {"PlayerGroups": {grp: {"Values": feed["Stats"][s]["PlayerGroups"][grp]["Values"]}
                                       for grp in ("Skaters", "Goalies")}} for s in ("HomeTeam", "VisitingTeam")},
        "Plays": [{"Type": p["Type"], "Period": p["Period"], "ClockSeconds": p["ClockSeconds"], "Narrative": p["Narrative"],
                   "Team": p.get("Team"),
                   "Player": {k: (p.get("Player") or {}).get(k) for k in keep_p} if p.get("Player") else None,
                   "InvolvedPlayers": [{k: x.get(k) for k in keep_p} for x in p.get("InvolvedPlayers") or []]}
                  for p in feed["Plays"]],
    }


def tagged_for(date):
    """Tag files for the broadcast on this date: {num: tags} (+ clock map for the app's math)."""
    global _hudl_games
    if _hudl_games is None:
        try:
            _hudl_games = netcache.cached("hudl-games.json", lambda: hudl.list_games(per_page=60))
        except Exception:
            _hudl_games = []
    games = _hudl_games
    for b in games:
        if feeds.datetime.fromisoformat(b["date"]).astimezone(feeds.ET).date().isoformat() != date:
            continue
        gd = os.path.join(HERE, "games", b["id"])
        tags = {f[7:-5]: load(os.path.join(gd, f)) for f in (os.listdir(gd) if os.path.isdir(gd) else [])
                if f.startswith("shifts-")}
        tags = {k: v for k, v in tags.items() if v and v.get("shifts")}
        cm = load(os.path.join(gd, "clockmap.json"))
        return b["id"], tags, cm
    return None, {}, None


# the app's scripts, in the order the page loads them (web/app.html; the service worker saves the same list)
SCRIPTS = ["look.js", "store.js", "odds.js", "livefeed.js", "scorer.js", "app.js", "today.js", "game.js", "scoremode.js", "hub.js", "teams.js",
           "standings.js", "more.js", "alerts.js"]


# What the site is made of (an allowlist). Phones load the app's files at the top (APP_TOP), the data,
# icons and fonts; the cloud alert job runs from its copy in alerts/ (gh-pages) and the health check reads
# data/health.json. Anything else under the site, such as Python's compiled copies the alert job leaves in
# alerts/__pycache__, a Mac's .DS_Store or a retired script, is removed at every build and never published,
# and the site's .gitignore keeps out what appears after the build (the cloud job imports the tracker
# again after exporting).
OPTIONAL = ["favicon.svg"]      # app files published only when web/ has them (check_site.py catches a page linking one that's missing)
APP_TOP = ["index.html", "sw.js", "manifest.json", "look.css", "version.json"]
ASSET_DIRS = {"data": (".json",), "icons": (".png", ".svg"), "fonts": (".woff2", ".md")}
ALERT_JOB_FILES = ("tracker.py", "config.json", "live_odds.js", "health.py", "next-game.json", "features.py")
JOB_DATA = ("data/health.json",)          # read by the health check, never by phones (it changes every build)
LEAGUE_HEALTH = "health.json"             # each other league's own (data/<league>/health.json, build_league.py): a job file too
SITE_MARKERS = (".nojekyll", ".gitignore", "CNAME")
SITE_GITIGNORE = "# written by export_site.py: never part of the site\n__pycache__/\n*.pyc\n.DS_Store\n"


def site_role(rel):
    """What a file in the built site is for: "app" (phones load it; it counts in the version), "job" (the alert
    job's copy, the health file: published, but phones never load it, so it never reloads them), "marker"
    (.nojekyll, .gitignore, CNAME), or None (not part of the site: removed, never published)."""
    parts = rel.replace(os.sep, "/").split("/")
    if any(p.startswith(".") or p == "__pycache__" for p in parts[:-1]) or parts[-1].endswith(".pyc"):
        return None
    if len(parts) == 1:
        if rel in set(SCRIPTS) | set(APP_TOP) | set(OPTIONAL):
            return "app"
        return "marker" if rel in SITE_MARKERS else None
    if parts[0] == "alerts":
        return "job" if len(parts) == 2 and parts[1] in ALERT_JOB_FILES else None
    if "/".join(parts) in JOB_DATA:
        return "job"
    if len(parts) == 3 and parts[0] == paths.DATA and parts[2] == LEAGUE_HEALTH and parts[1] != league.DEFAULT \
            and league.folder_of(parts[1]):
        return "job"
    if parts[0] in ASSET_DIRS and parts[-1].endswith(ASSET_DIRS[parts[0]]) and not parts[-1].startswith("."):
        return "app"
    return None


def site_files(out_dir):
    """Every file in the built site (relative, "/"-separated, sorted), its .git left out (a folder, or the
    one-line file a git worktree has instead)."""
    out = []
    for root, dirs, files in os.walk(out_dir):
        dirs[:] = sorted(d for d in dirs if d != ".git")
        out += [os.path.relpath(os.path.join(root, f), out_dir).replace(os.sep, "/") for f in files if f != ".git"]
    return sorted(out)


SITE_SHAPE = ("index.html", "sw.js", "manifest.json")      # what every build of the app writes at the top


def site_folder_problem(out_dir, built=True):
    """Why out_dir can't be the built site, or None. A build writes into it and then removes everything it
    doesn't recognize (prune_site), so a mistyped --out must never be some other folder: it has to be
    missing, empty, or a site this script built (index.html, sw.js and manifest.json at its top).
    built=False: before writing (a folder that's missing or empty is fine); True: before pruning."""
    if os.path.exists(os.path.join(out_dir, "export_site.py")) or os.path.realpath(out_dir) == os.path.realpath(HERE):
        return f"{out_dir} is the project, not a built site"
    if not os.path.isdir(out_dir):
        return None if not built and not os.path.exists(out_dir) else f"{out_dir} isn't a folder"
    if not built and not [f for f in os.listdir(out_dir) if f not in (".git", ".DS_Store")]:
        return None
    if not built and unfinished_build(out_dir):
        return None
    missing = [f for f in SITE_SHAPE if not os.path.isfile(os.path.join(out_dir, f))]
    if missing:
        return (f"{out_dir} doesn't look like a built site (no {', '.join(missing)}); a build removes files it "
                "doesn't recognize, so it only writes into an empty folder or an earlier build")
    return None


def unfinished_build(out_dir):
    """A first build that stopped before writing the app (it writes data/ first): only data files a build
    writes (site_role), nothing else, so writing the app into it can't hide or remove anything of yours."""
    files = [f for f in site_files(out_dir) if f != ".DS_Store"]
    return bool(files) and all(f.startswith("data/") and site_role(f) for f in files)


def prune_site(out_dir):
    """Remove everything in the built site that isn't part of it (site_role None) and write the site's
    .gitignore. Returns what was removed. Refuses (RuntimeError) a folder that isn't a built site
    (site_folder_problem), and never touches .git."""
    problem = site_folder_problem(out_dir)
    if problem:
        raise RuntimeError(problem + "; not removing anything from it")
    gone = [rel for rel in site_files(out_dir) if site_role(rel) is None]
    for rel in gone:
        os.remove(os.path.join(out_dir, rel))
    for root, dirs, files in os.walk(out_dir, topdown=False):      # folders left empty (alerts/__pycache__)
        if ".git" not in os.path.relpath(root, out_dir).split(os.sep) and root != out_dir and not os.listdir(root):
            os.rmdir(root)
    with open(os.path.join(out_dir, ".gitignore"), "w") as fh:
        fh.write(SITE_GITIGNORE)
    return gone


def file_version(path):
    """A script's or style's own version: a hash of what it holds. A data-only publish leaves it as it was,
    so phones keep their saved copy instead of downloading all the code again."""
    import hashlib
    with open(path, "rb") as fh:
        return hashlib.sha1(fh.read()).hexdigest()[:12]


def stamp(out_dir, b=None):
    """Version the site so open phones notice an update. version.json and the page's rdl-version hold a
    hash of everything phones load (site_role "app": the scripts, style, data, icons and fonts, plus the
    page's source and the brand); the alert job's files and the health file aren't in it, so a change
    only they see never reloads a phone. Each script and the style load with ?v=<a hash of that file>,
    and the season data with ?v=<the site version>, the exact URL app.js asks for. b: the brand the build
    used (publish_web's answer); else a preview's (brand.preview_target)."""
    import hashlib
    h = hashlib.sha1()
    for rel in site_files(out_dir):
        if site_role(rel) != "app" or rel in ("version.json", "index.html") or not in_site_version(rel):
            continue
        if rel == paths.site_rel("leagues.json", league=league.DEFAULT):
            h.update(rel.encode() + index_for_version(os.path.join(out_dir, rel)))
            continue
        with open(os.path.join(out_dir, rel), "rb") as fh:
            h.update(rel.encode() + fh.read())
    with open(os.path.join(HERE, "web", "app.html")) as fh:
        h.update(fh.read().encode())
    h.update(json.dumps(b or brand.load(brand.preview_target()), sort_keys=True).encode())   # a name-only change still reloads open phones
    v = h.hexdigest()[:12]
    page_path = os.path.join(out_dir, "index.html")
    with open(page_path) as fh:
        page = fh.read()

    def own(m):
        f = os.path.join(out_dir, f"{m.group(2)}.{m.group(3)}")
        return f'{m.group(1)}="{m.group(2)}.{m.group(3)}?v={file_version(f) if os.path.exists(f) else v}"'
    page = re.sub(r'(src|href)="([a-z]+)\.(js|css)(?:\?v=[0-9a-f]+)?"', own, page)
    # the season data starts loading with the page, at the exact URL app.js asks for
    page = re.sub(r'href="data/season\.json(\?v=[0-9a-f]+)?"', rf'href="data/season.json?v={v}"', page)
    page = page.replace("<head>", f'<head>\n<meta name="rdl-version" content="{v}">', 1) if "rdl-version" not in page else \
        re.sub(r'(name="rdl-version" content=")[0-9a-f]+', rf"\g<1>{v}", page)
    with open(page_path, "w") as fh:
        fh.write(page)
    old = load(os.path.join(out_dir, "version.json"), {})
    if old.get("v") != v:
        with open(os.path.join(out_dir, "version.json"), "w") as fh:
            json.dump({"v": v, "built": datetime.now().isoformat(timespec="seconds")}, fh)
    return v


def in_site_version(rel):
    """Does a site file count in the site version (stamp)? Every app file does, less the other leagues' data
    (data/<league>/...) and today.json (every league's games): building another league must change no URL of the
    legacy league's (DESIGN 12.1; the app fetches the legacy league's data with ?v=<site version> until R4 moves each
    league to its own data version, leagues.json app.data_versions)."""
    parts = rel.split("/")
    if parts[0] != paths.DATA or len(parts) < 2:
        return True
    if len(parts) == 2:
        return parts[1] != "today.json"
    return not (parts[1] != league.DEFAULT and league.folder_of(parts[1]))


def index_for_version(path):
    """The part of leagues.json the site version covers: the app block less the data versions, the legacy contract and
    the legacy league's entry (its data is hashed file by file); never another league's entry, version or stamp."""
    ix = load(path, {}) or {}
    app = {k: v for k, v in (ix.get("app") or {}).items() if k != "data_versions"}
    legacy = [x for x in ix.get("leagues") or [] if isinstance(x, dict) and x.get("id") == league.DEFAULT]
    return json.dumps({"app": app, "legacy": ix.get("legacy"), "leagues": legacy}, sort_keys=True).encode()


def fill_brand(text, b, escape):
    """text with every %BRAND_<FIELD>% replaced by brand.load()'s <field>, through escape()."""
    return re.sub(r"%BRAND_([A-Z_]+)%", lambda m: escape(b[m.group(1).lower()]) if m.group(1).lower() in b else m.group(0), text)


def publish_web(out_dir, root=HERE, publish=False, checked=False):
    """Write the app's files into out_dir: the scripts, the page (web/app.html -> index.html), the look,
    the service worker, the manifest, icons and fonts, and remove files the site no longer uses.
    The name and wording come from brand.load() (design/brand.json), filled into the page, the service
    worker and the manifest. Fails closed: no brand, or a %BRAND_ placeholder left over, raises before
    anything is written. publish: a build that will be published, which also needs the name cleared or
    approved by the owner for this target (brand.load); a preview (--web-only) doesn't, and builds the
    preview target (brand.json targets.preview, the working name) where the publish builds targets.legacy.
    Refuses an out_dir that isn't missing, empty or an earlier build (site_folder_problem), unless the caller
    checked it before writing anything of its own there (checked: build(), which writes data/ first)."""
    b = brand.load(None if publish else brand.preview_target(root), root=root, publish=publish)
    problem = None if checked else site_folder_problem(out_dir, built=False)
    if problem:
        raise RuntimeError(problem + "; not writing the app into it")
    web = os.path.join(root, "web")

    def read(name):
        with open(os.path.join(web, name), encoding="utf-8", newline="") as fh:   # bytes as they are
            return fh.read()
    files = {f: read(f) for f in SCRIPTS + ["look.css"]}
    files.update({f: read(f) for f in OPTIONAL if os.path.exists(os.path.join(web, f))})
    files["index.html"] = fill_brand(read("app.html"), b, lambda v: html.escape(v, quote=True))
    legacy_team = legacy_contract()["team"]      # the one-team app's team: store.js moves its old phones to it
    if legacy_team:
        files["index.html"] = files["index.html"].replace(
            "<head>", f'<head>\n<meta name="legacy-team" content="{html.escape(legacy_team, quote=True)}">', 1)
    if b.get("moved_to"):      # the app moved (brand.json targets.<t>.moved_to): this build's pages say where
        files["index.html"] = files["index.html"].replace(
            "<head>", f'<head>\n<meta name="moved-to" content="{html.escape(b["moved_to"], quote=True)}">', 1)
    files["sw.js"] = fill_brand(read("sw.js"), b, lambda v: json.dumps(v, ensure_ascii=False)[1:-1])
    man = json.loads(read("manifest.json"))
    man.update({k: b[k] for k in ("name", "short_name", "description", "theme_color", "background_color")})
    files["manifest.json"] = json.dumps(man, indent=2, ensure_ascii=False) + "\n"
    left = sorted(f for f, text in files.items() if "%BRAND_" in text)
    if left:
        raise brand.BrandError(f"unfilled %BRAND_ placeholder in {', '.join(left)}")
    os.makedirs(out_dir, exist_ok=True)
    for f, text in files.items():
        with open(os.path.join(out_dir, f), "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
    shutil.copytree(os.path.join(web, "icons"), os.path.join(out_dir, "icons"), dirs_exist_ok=True)
    shutil.copytree(os.path.join(web, "fonts"), os.path.join(out_dir, "fonts"), dirs_exist_ok=True)
    gone = [f for f in OPTIONAL if not os.path.exists(os.path.join(web, f))]   # an optional file since removed
    for retired in ["stats.js", "sim.json"] + gone:    # files the site no longer uses
        if os.path.exists(os.path.join(out_dir, retired)):
            os.remove(os.path.join(out_dir, retired))
    return b


def push_settings(flags, supabase):
    """What the app needs for goal alerts from the app (web/alerts.js), or None to leave them off.
    Public values only. Off unless flags.json turns them on: push addresses are tied to the web
    address, so ones made on thepbain.github.io would be lost at the move to the new address."""
    if not flags.get("web_push") or not supabase.get("vapid_public_key"):
        return None
    return {"url": supabase["url"], "key": supabase["publishable_key"], "vapid_public_key": supabase["vapid_public_key"]}


def error_settings(flags, supabase):
    """What the app needs to report script errors (web/errors.js: {url, key}), or None to leave them off: on only
    when flags.json "error_reports" is true (ops/monitoring.md). Public values only."""
    if not flags.get("error_reports") or not supabase.get("url") or not supabase.get("publishable_key"):
        return None
    return {"url": supabase["url"], "key": supabase["publishable_key"]}


def legacy_contract():
    """leagues.json "legacy" (DESIGN 12.2): the league and team the one-team app was about, which every old
    address and old phone resolves through. From focus.json (unchanged) and the legacy league's registry (league.DEFAULT), whichever league
    this process builds. The team has no privileges; team None when the registry doesn't list focus.json's team."""
    import ids
    team = ids.by_canon(league.load(league.DEFAULT).registry_path("teams.json")).get(focus.TEAM)
    return {"league": league.DEFAULT, "team": team, "today_team": team}


_hudl_games = None


# The alert settings the published copy may carry (an allowlist): what the cloud alert job and the build
# read from it (alerts/tracker.py, export_site.schedule). Anything else in alerts/config.json, such as the
# alert channels (ntfy_topic, ntfy_ops_topic: repository secrets in the cloud) or a key added later, stays
# on the Mac. focus_player is here only because the cloud tracker reads it from this file; once the tracker
# can read it from a secret it should come off this list (TODO.md). team_id is the team's public id in the
# app (its slug, the same one data/teams.json publishes), not a secret.
PUBLISHED_ALERT_KEYS = ("team_name", "team_id", "team_match", "sport", "schedule_url", "home_folder", "known_folders",
                        "ntfy_server", "focus_player")


def published_alert_settings(cfg):
    """The alert settings with only the keys that may be published (PUBLISHED_ALERT_KEYS)."""
    return {k: cfg[k] for k in PUBLISHED_ALERT_KEYS if k in (cfg or {})}


def published_focus(f=None):
    """The build team's settings (focus.json) as season.json carries them. The app's name isn't one of
    them: it comes from design/brand.json (brand.py), so focus.json's old app_name is left out."""
    return {k: v for k, v in (focus.ALL if f is None else f).items() if k != "app_name"}


def sync_alerts(out_dir):
    """Copy the goal-alert tracker into the site repo for the GitHub Actions workflow.
    The ntfy topic stays out (it's the NTFY_TOPIC repository secret)."""
    src = paths.TRACKER
    if paths.CLOUD or not os.path.exists(os.path.join(src, "tracker.py")):
        return       # in the cloud the tracker copy *is* site/alerts already
    dst = os.path.join(out_dir, "alerts")
    os.makedirs(dst, exist_ok=True)
    shutil.copy(os.path.join(src, "tracker.py"), dst)
    # your settings, or (a fresh clone, the next worktree) the example's. The example leaves some settings
    # empty (the followed player): a setting it leaves empty keeps what the site already publishes, so a
    # build from a clone never switches off the cloud job's followed-player alerts. Never an empty file,
    # which would leave the published alerts without a team to follow.
    own = load(os.path.join(src, "config.json"), None)
    cfg = published_alert_settings(own or load(os.path.join(src, "config.example.json"), {}))
    if not own:
        published = load(os.path.join(dst, "config.json"), None) or {}
        for k, v in published_alert_settings(published).items():
            if v not in (None, "", [], {}) and cfg.get(k) in (None, "", [], {}):
                cfg[k] = v
    if not cfg.get("team_match"):
        raise RuntimeError("alerts settings missing (alerts/config.json and config.example.json); not copying an empty one")
    with open(os.path.join(dst, "config.json"), "w") as f:
        json.dump(cfg, f, indent=2)
    with open(os.path.join(HERE, "tools", "live_odds.js")) as f:
        js = f.read().replace('require("../web/odds.js")', 'require("../odds.js")')
    with open(os.path.join(dst, "live_odds.js"), "w") as f:
        f.write(js)
    shutil.copy(os.path.join(HERE, "cloud", "health.py"), os.path.join(dst, "health.py"))
    shutil.copy(os.path.join(HERE, "features.py"), os.path.join(dst, "features.py"))    # the alert kinds' check
    # the workflows live on main now (.github/workflows); the published branch carries none
    shutil.rmtree(os.path.join(out_dir, ".github"), ignore_errors=True)
    shutil.rmtree(os.path.join(dst, "__pycache__"), ignore_errors=True)


def goalie_factors(feeds, prior_shots=300, strength=0.5):
    """{team: {LASTNAME: multiplier}} on the goals a goalie allows, from her save % this season
    against her team's, each pulled toward the league average by prior_shots; half strength (tested:
    it improved odds at puck drop on both seasons, full strength didn't)."""
    goalies, teams, sv_all, sh_all = {}, {}, 0, 0
    for f in feeds:
        for side in ("HomeTeam", "VisitingTeam"):
            team = ratings.resolve(f["Game"][side]["Name"], feedread.context_of(f))
            for r in f["Stats"][side]["PlayerGroups"]["Goalies"]["Values"]:
                sv, ga = int(r.get("Saves") or 0), int(r.get("GoalsAllowed") or 0)
                if sv + ga == 0:
                    continue
                last = re.sub(r"^[A-Z]\.\s*", "", (r.get("Name") or "").upper()).split(",")[0].strip()
                g = goalies.setdefault((team, last), [0, 0]); g[0] += sv; g[1] += sv + ga
                t = teams.setdefault(team, [0, 0]); t[0] += sv; t[1] += sv + ga
                sv_all += sv; sh_all += sv + ga
    lg = sv_all / sh_all if sh_all else 0.915
    reg = lambda s, n: (s + prior_shots * lg) / (n + prior_shots)
    out = {}
    for (team, last), (sv, n) in goalies.items():
        t = teams[team]
        f = ((1 - reg(sv, n)) / (1 - reg(*t))) ** strength
        if abs(f - 1) >= 0.01:
            out.setdefault(team, {})[last] = round(f, 3)
    return out


def tested_summary():
    """The honest tests (tools/evaluate.py, evaluate_live.js, evaluate_ncaa.py), pooled over every
    season tested, for More -> Model record: each game predicted only from games before it."""
    import glob
    pre = [load(p) for p in sorted(glob.glob(paths.repo_data(HERE, "evaluation-*.json", league=_L)))]
    pre = [e for e in pre if e and e.get("calibration")]
    if not pre:
        return None
    cur, none = "current model (frozen settings)", "no ratings (league average + home ice)"
    games = sum(e["models"][cur]["games"] for e in pre)
    avg = lambda m: sum(e["models"][m]["log_loss"] * e["models"][m]["games"] for e in pre) / games
    bins = {}
    for e in pre:
        for c in e["calibration"]:
            b = bins.setdefault(c["range"], [0, 0.0, 0.0])
            b[0] += c["games"]; b[1] += c["predicted"] * c["games"]; b[2] += c["actual"] * c["games"]
    out = {"seasons": [e["season"] for e in pre], "games": games,
           "log_loss": round(avg(cur), 4), "no_ratings": round(avg(none), 4),
           "calibration": [{"range": k, "n": n, "predicted": round(p / n, 3), "actual": round(a / n, 3)}
                           for k, (n, p, a) in sorted(bins.items(), key=lambda kv: int(kv[0].split("-")[0])) if n]}
    live = [load(p) for p in sorted(glob.glob(paths.repo_data(HERE, "live-evaluation-*.json", league=_L)))]
    live = [e for e in live if e and e.get("puck_drop") and e["puck_drop"].get("league_average") is not None]
    if live:
        n = sum(e["puck_drop"]["games"] for e in live)
        out["puck_drop"] = {"games": n,
                            "log_loss": round(sum(e["puck_drop"]["log_loss"] * e["puck_drop"]["games"] for e in live) / n, 4),
                            "league_average": round(sum(e["puck_drop"]["league_average"] * e["puck_drop"]["games"] for e in live) / n, 4)}
    nc = [load(p) for p in sorted(glob.glob(paths.repo_data(HERE, "ncaa-evaluation-*.json", league=_L)))]
    nc = [e for e in nc if e and e.get("dates")]
    if nc:
        out["ncaa"] = [{"season": e["season"], "dates": [{"cut": d["cut"], "in_field": d["likeliest_13_in_real_field"],
                                                          "brier": d["brier"]["model"], "npi_order": d["brier"]["NPI order today"]}
                                                         for d in e["dates"]]} for e in nc]
    return out


def pp_factors(feeds, prior=25):
    """{team: [power play, penalty kill]} multipliers on the power-play goal rate: each team's
    conversion (and the conversion against it) relative to the league, pulled toward average by
    `prior` power plays. Tested on two seasons: it improved the odds during power plays on both."""
    rec, lg_o, lg_g = {}, 0, 0
    for f in feeds:
        g = f["Game"]
        ab, side_team = feedread.ids(f), feedread.teams(f)
        opp = {t: 0 for t in side_team.values()}
        goals = {t: 0 for t in side_team.values()}
        for p in f.get("Plays", []):
            n = p.get("Narrative") or ""
            for m in re.finditer(r"Start of power play for (\w+)", n):
                if m.group(1) in ab:
                    opp[ab[m.group(1)]] += 1
            if p.get("Type") == "Goal" and "POWER-PLAY" in n:
                t = side_team.get((p.get("Player") or {}).get("Team"))
                if t:
                    goals[t] += 1
        teams = list(side_team.values())
        for t in teams:
            o = teams[1] if t == teams[0] else teams[0]
            r = rec.setdefault(t, [0, 0, 0, 0]); r[0] += opp[t]; r[1] += goals[t]          # PP chances, PP goals
            q = rec.setdefault(o, [0, 0, 0, 0]); q[2] += opp[t]; q[3] += goals[t]          # PK chances, PP goals against
            lg_o += opp[t]; lg_g += goals[t]
    avg = lg_g / lg_o if lg_o > 50 and lg_g else 0.17
    out = {}
    for t, (o, g, ko, kg) in rec.items():
        out[t] = [round(((g + prior * avg) / (o + prior)) / avg, 3), round(((kg + prior * avg) / (ko + prior)) / avg, 3)]
    return out


def actions_usage(limit=2000):
    """Cloud only: minutes the season job has used this month (each job rounds up to a whole minute),
    projected to the month's end. The repo is public, so minutes are free; this watches for slow runs."""
    import calendar
    import urllib.request
    repo, token = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_TOKEN")
    if not (repo and token):
        return None
    now = datetime.utcnow()
    first = now.replace(day=1).strftime("%Y-%m-%d")
    used, n, page = 0, 0, 1
    while page <= 10:
        req = urllib.request.Request(f"https://api.github.com/repos/{repo}/actions/runs?created=>={first}&per_page=100&page={page}",
                                     headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
        runs = json.load(urllib.request.urlopen(req, timeout=20)).get("workflow_runs", [])
        for r in runs:
            if r.get("name") == "Season update" and r.get("run_started_at") and r.get("updated_at") and r.get("status") == "completed":
                secs = (datetime.fromisoformat(r["updated_at"][:19]) - datetime.fromisoformat(r["run_started_at"][:19])).total_seconds()
                used += math.ceil(max(secs, 1) / 60)
                n += 1
        if len(runs) < 100:
            break
        page += 1
    days = calendar.monthrange(now.year, now.month)[1]
    frac = (now.day - 1 + now.hour / 24) / days
    return {"used": used, "runs": n, "projected": round(used / frac) if frac > 0.05 else None, "limit": limit,
            "avg": round(used / n, 1) if n else None}


def write_health(out_dir, season):
    """What this build found, for the daily health check (cloud/health.py): if a source quietly
    breaks (a site changes its page, a feed stops), the numbers here drop and you get a message."""
    checks = []
    def check(name, ok, detail):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})
    today = datetime.now().date().isoformat()
    games = season.get("games") or []
    check("Cortland schedule", len(games) >= 10, f"{len(games)} games on the schedule page")
    R = season.get("ratings") or {}
    upd = R.get("updated") or ""
    age = (datetime.now().date() - datetime.fromisoformat(upd).date()).days if upd else 99
    check("Team ratings", age <= 2, f"{R.get('games', 0)} box scores, refit {age} day(s) ago")
    try:
        ix = load(paths.site_data(out_dir, "teams.json", league=_L), {})
        with_games = sum(1 for t in ix.get("teams", []) if t.get("record") not in (None, "0-0-0"))
        month = datetime.now().month
        need = 70 if month in (11, 12, 1, 2) else 0          # every team has played by mid-November
        check("Every team's results", with_games >= need, f"{with_games} of {len(ix.get('teams', []))} teams have results")
    except Exception as e:
        check("Every team's results", False, f"couldn't read the team index ({e})")
    try:
        import ncaa as _n
        new_names = sorted(_n.UNMATCHED - _n.KNOWN_OUTSIDE)
        check("Team names", not new_names, "all matched" if not new_names else
              "new names to match (add to ratings.ALIASES): " + ", ".join(new_names)[:200])
        run = _n.LAST_RUN
        if run:
            from collections import Counter
            n = Counter()
            for x in run["played"]:
                n[x["home"]] += 1; n[x["away"]] += 1
            none = sorted(t for t in _n.TEAMS if not n[t] and t not in _n.KNOWN_NO_GAMES)
            month = datetime.now().month
            kept = _n.SAVED_SCHEDULES
            from_copy = ("; using our saved copy of the schedule for " +
                         ", ".join(f"{t} (last changed {d})" for t, d in sorted(kept.items()))[:300]) if kept else ""
            # a saved copy stands in for a school whose page can't be read; one that hasn't changed in two
            # weeks of the season may be missing moved or cancelled games
            two_weeks = (datetime.now().date() - __import__("datetime").timedelta(days=14)).isoformat()
            stale = sorted(t for t, d in kept.items() if d < two_weeks)
            check("Saved schedules", not stale or month in (4, 5, 6, 7, 8, 9),
                  "none older than two weeks in use" if not stale else
                  "in use but unchanged for over two weeks (their page can't be read; check it, or add data/manual.json entries): " + ", ".join(stale)[:250])
            check("Every team's games", not none or month in (8, 9, 10),
                  (f"every team has results ({len(_n.UNREAD)} schools' own pages can't be read; their games come from opponents and NCAA.com"
                   + from_copy + ")") if not none else "no results at all for: " + ", ".join(none))
            # Every problem warns (no "a few are fine"); a game you've settled in data/manual.json stops warning
            from datetime import date as _d, timedelta as _td
            mine = [(e["date"], frozenset((e["home"], e["away"]))) for e in _n.manual_entries(ratings.SEASON)]
            settled = lambda d, h, a: any(p == frozenset((h, a)) and abs((_d.fromisoformat(md) - _d.fromisoformat(d)).days) <= 1
                                          for md, p in mine)
            cut = (datetime.now().date() - _td(days=2)).isoformat()
            late = [x for x in run["remaining"] if x["date"] < cut and not settled(x["date"], x["home"], x["away"])]
            check("Missing scores", not late, "none more than 2 days old" if not late else
                  f"{len(late)} game{'s' if len(late) != 1 else ''} more than 2 days old with no score anywhere (add the score, or remove the game, in data/manual.json): " +
                  "; ".join(f"{x['date']} {x['away']} at {x['home']}" for x in late[:5]))
            dis = [x for x in _n.DISAGREEMENTS if not settled(x[0], x[1], x[2])]
            check("Score disagreements", not dis, "none unsettled" if not dis else
                  f"{len(dis)} game{'s' if len(dis) != 1 else ''} where sources disagree (using the best-supported score; confirm it in data/manual.json): " +
                  "; ".join(f"{d} {h} vs {a} " + " / ".join(f"{s} {sc}" for s, sc in srcs) for d, h, a, srcs in dis[:4]))
            from collections import Counter as _C
            twice = sorted(k for k, c in _C((x["date"], x["home"], x["away"]) for x in run["played"]).items() if c > 1)
            twice += sorted((d, h, a) for d, h, a in {(x["date"], x["away"], x["home"]) for x in run["played"]} &
                            {(x["date"], x["home"], x["away"]) for x in run["played"]} if h < a)
            twice = [t for t in twice if not settled(*t)]
            check("Double counts", not twice, "no game counted twice" if not twice else
                  "the same two teams twice on one day (a real doubleheader? confirm both in data/manual.json): " +
                  "; ".join(f"{d} {a} at {h}" for d, h, a in twice[:4]))
            ex = _n.EXHIBITIONS
            check("Exhibitions left out", True, "none" if not ex else
                  f"{len(ex)} game{'s' if len(ex) != 1 else ''} another source lists, left out because a school calls them exhibitions: " +
                  "; ".join(f"{d} {a} at {h}" for d, h, a in ex[:5]))
            # box scores (shots, the shot ratings) should keep up with the results NCAA.com and the schools post
            lo, hi = (datetime.now().date() - _td(days=9)).isoformat(), cut
            known = [x for x in run["played"] if lo <= x["date"] < hi]
            boxed = {(g["date"], frozenset((g["home"], g["away"]))) for g in ratings.unique_games(load(ratings.CACHE, {"games": {}}))}
            have = sum(1 for x in known if any(((_d.fromisoformat(x["date"]) + _td(k)).isoformat(), frozenset((x["home"], x["away"]))) in boxed
                                               for k in (-1, 0, 1)))
            check("Box scores keeping up", len(known) < 6 or have >= 0.3 * len(known),
                  f"{have} of {len(known)} D3 results from last week have a box score" +
                  ("" if len(known) < 6 or have >= 0.3 * len(known) else " (the box score crawl may have stopped: run ratings.py by hand and read its output)"))
        m = _n.MANUAL
        check("Your corrections", not m["problems"],
              ("; ".join(m["problems"])[:300] + " (data/manual.json)") if m["problems"] else
              f"{len(m['used'])} from data/manual.json: " + "; ".join(m["used"])[:300] if m["used"] else "none in use")
    except Exception as e:
        check("Team names", False, f"couldn't check ({e})")
    try:
        import ncaa as _n
        rated = set((load(ratings.OUT, {}) or {}).get("teams") or {})
        outside = sorted(rated - set(_n.CONF))
        linked = {t for g in ratings.d3_games(ratings.unique_games(load(ratings.CACHE, {"games": {}}))) for t in (g["home"], g["away"])}
        stray = [t for t in outside if t not in linked]
        check("Teams in the ratings", not stray,
              f"{len(rated)} teams; " + ("all D3 or playing D3 teams" if not outside else
              f"outside the NCAA's D3 list but playing D3 teams (new programs?): {', '.join(outside)[:200]}") if not stray else
              f"teams with no D3 games in the ratings (they shouldn't be there): {', '.join(stray)[:200]}")
    except Exception as e:
        check("Teams in the ratings", False, f"couldn't check ({e})")
    try:
        u = actions_usage()
        if u:
            check("Cloud minutes", (u["avg"] or 0) <= 15,
                  f"season job: {u['used']} minutes this month over {u['runs']} runs (about {u['avg']} min each; "
                  f"free in a public repo; a warning means runs are getting slow)")
    except Exception as e:
        print(f"  cloud minutes not checked: {e}", file=sys.stderr)
    nc = season.get("ncaa") or {}
    check("NCAA projection", bool(nc.get("table")), f"{nc.get('games_played', 0)} games in the simulation")
    try:        # live-stats folders: builds only read data/live-folders.json; the Mac refreshes it by hand
        import livehost
        lf = livehost.load()
        last = max((e.get("checked") or "" for e in lf.values()), default="")
        fresh = bool(last) and (datetime.now().date() - datetime.strptime(last, "%Y-%m-%d").date()).days <= 45
        check("Live-stats folders", fresh,
              f"{sum(1 for e in lf.values() if e.get('folder'))} of {len(lf)} school sites have a folder; last checked {last or 'never'}"
              + ("" if fresh else " (on the Mac: python3 livehost.py --refresh, then commit data/live-folders.json)"))
    except Exception as e:
        check("Live-stats folders", False, f"couldn't check ({e})")
    sb = load(paths.site_data(out_dir, "scoreboard.json", league=_L), {})
    check("D3 scoreboard", sb.get("date") == today, f"for {sb.get('date')}, {len(sb.get('games', []))} games")
    g = next((x for x in games if x.get("date") == today and not x.get("exhibition")), None)
    if g:
        check("Today's game: live stats feed", bool(g.get("folder")), f"feed: {g.get('folder') or 'unknown'}")
        check("Today's game: odds", bool(g.get("pre")), "pregame odds ready" if g.get("pre") else "no odds")
    with open(paths.site_data(out_dir, "health.json", league=_L), "w") as f:
        json.dump({"built": datetime.now().isoformat(timespec="minutes"), "season": season.get("season"),
                   "today_game": {"opponent": g["opponent"], "start": g["start"], "folder": g.get("folder")} if g else None,
                   "checks": checks}, f, indent=1)


def utc_z(iso):
    """An ISO time with an offset as UTC ("2026-12-04T21:00:00Z"); None if it has no offset or won't read."""
    from datetime import timezone
    try:
        t = datetime.fromisoformat(str(iso))
    except ValueError:
        return None
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if t.tzinfo else None


def known_games(games):
    """What the focus team's own schedule adds to the league-wide game records (teams.game_records):
    each game's live-feed folder and exact start, and a finished one's pregame rates with where they came
    from (pre_source: "published" when preThenSource says they went out before the game, else "rebuilt")."""
    out = {}
    for g in games:
        k = (g["date"], frozenset((focus.TEAM, g["team"])))
        then = g.get("preThen") if g.get("final") else None
        source = None
        if then:
            source = "published" if str(g.get("preThenSource") or "").startswith("published") else "rebuilt"
        out.setdefault(k, {"team": focus.TEAM, "pre_then": then, "pre_source": source,
                           "folder": g.get("folder"), "start_utc": None if g.get("tba") else utc_z(g.get("start"))})
    return out


def league_data(R, goalies, pp, updated):
    """data/league.json (docs/data-contracts.md section 4): what the whole league shares, keyed by team id.
    season.json keeps its own copies of ratings, goalies and pp, which the goal alerts read there."""
    import ids
    import ncaa
    idof = ids.by_canon()
    m = R["model"]
    r4 = lambda x: round(x, 4)

    def coef(t):
        return {k: [r4(m[k][2].get(t, 0.0)), r4(m[k][3].get(t, 0.0))] for k in ("goals", "shots")}
    field = ncaa.field_rules(ratings.SEASON)
    manual = ncaa.source_url(ncaa.AQ_SOURCE)       # this season's field (9 + 4 for 2026-27: the coaches' minutes)
    sources = ncaa.rules()["sources"]
    picks = next((u for n, u in sources if "selections" in n), None)
    host = next((u for n, u in sources if "finals at" in n), None)     # this season's only (never carried)
    # season-aware labels (DESIGN 12.3): a value carried over from an earlier season is inferred and says so; a
    # never-carry value this season lacks (the finals host) is not recorded: the engine's "assumed" (neutral site)
    field_from = _L.season_entry("field", ratings.SEASON)[1]
    carried = f"carried over from {field_from}: " if field_from and field_from != ratings.SEASON else ""
    first = int(ratings.SEASON[:4])
    sel = ncaa.selection_day(f"{first + 1}-01-01")
    rule = lambda name, value, status, url, text, note: {"rule": name, "value": value, "text": text, "status": status,
                                                          "source": url, "source_url": url, "sources": [url] if url else [],
                                                          "note": note}
    size = len(ncaa.AQ_CONFERENCES) + ncaa.AT_LARGE
    return {
        "league": ids.LEAGUE, "season": ratings.SEASON, "updated": updated,
        "model": {"goals": {"base": r4(m["goals"][0]), "home": r4(m["goals"][1])},
                  "shots": {"base": r4(m["shots"][0]), "home": r4(m["shots"][1])},
                  "shooting_pct": R["shooting_pct"], "blend_goal_weight": R["blend_goal_weight"],
                  "home_goal_factor": R.get("home_goal_factor"),
                  "ot_minutes": 5,                     # regular season: 5 minutes, then a tie (teams.odds)
                  "playoff_ot_until_goal": True},      # playoff overtime runs until a goal (ncaa.Season.playoff)
        "ratings": {"updated": R.get("updated"), "games": R.get("games"), "prior_scale": R.get("prior_scale"),
                    "teams": {idof[t]: dict(v, coef=coef(t)) for t, v in sorted(R["teams"].items()) if t in idof}},
        "goalies": {idof[t]: v for t, v in sorted(goalies.items()) if t in idof},
        "pp": {idof[t]: v for t, v in sorted(pp.items()) if t in idof},
        "tournament": {
            "kind": "ncaa", "year": first + 1, "field_size": size, "byes": ncaa.NCAA_BYES,
            "host": idof.get(ncaa.FINALS_HOST), "automatic_bids": len(ncaa.AQ_CONFERENCES), "at_large": ncaa.AT_LARGE,
            "selection_day": sel,
            "rules": [
                rule("field_size", size, "inferred" if carried else "sourced", manual, f"{size} teams: {len(ncaa.AQ_CONFERENCES)} conference champions "
                     f"(automatic bids) and {ncaa.AT_LARGE} at-large teams by the NCAA Power Index",
                     carried + "automatic bids plus at-large teams; " + ncaa.AQ_NOTE),
                rule("byes", ncaa.NCAA_BYES, "inferred", picks, f"The top {ncaa.NCAA_BYES} seeds get byes and host quarterfinals",
                     f"the top {ncaa.NCAA_BYES} host quarterfinals after a bye, as the 2026 bracket did"),
                (rule("host", idof.get(ncaa.FINALS_HOST), "sourced", host, "The semifinals and final are at one host's rink",
                      "semifinals and final; earlier rounds at the higher-ranked team")
                 if ncaa.FINALS_HOST and host else
                 rule("host", None, "assumed", None, "The semifinals and final are at one host's rink",
                      f"not recorded for {ratings.SEASON}: simulated at a neutral site; earlier rounds at the higher-ranked team")),
                # sourced when the season's field source gives the same day (ncaa.FIELDS "selection_day"),
                # else worked out from past seasons
                (rule("selection_day", sel, "sourced", manual, "The field is announced on selection Sunday",
                      f"the day {ncaa.AQ_SOURCE} gives for the selections")
                 if field.get("selection_day") == sel else
                 rule("selection_day", sel, "inferred", picks, "The field is announced on selection Sunday",
                      ncaa.SELECTION["note"]))]},
    }


def write_keeping_stamp(path, data):
    """Write a JSON data file, keeping its old "updated" if nothing else changed (the version stamp
    hashes every file: a new time alone would reload every open phone)."""
    old = load(path, {})
    if old and {k: v for k, v in old.items() if k != "updated"} == \
            json.loads(json.dumps({k: v for k, v in data.items() if k != "updated"})):
        data = dict(data, updated=old.get("updated"))
    with open(path, "w") as f:
        json.dump(data, f, separators=(",", ":"), sort_keys=True)


def estimate_toi(sheets, skaters):
    """Ice time estimated from on-ice lists at goals: the share of goals a skater was on the ice
    for estimates the share of the game she plays (the standard estimate when TOI isn't published).
    Works for every game with a stat sheet, home or away. Returns {num: {on, goals, toi, se}}."""
    on, n = {}, 0
    for date, p in sheets.items():
        f = load(p)
        if not f:
            continue
        side = us_side(f)
        ab = f["Game"][side].get("Id") if side else None      # the code the on-ice lists use
        if not ab:
            continue
        goalies = {r["Uni"] for r in f["Stats"][side]["PlayerGroups"]["Goalies"]["Values"]}
        for pl in f["Plays"]:
            if pl["Type"] != "Goal":
                continue
            m = re.search(rf"On ice for {re.escape(ab)}: ([\d, ]+)", pl["Narrative"])
            if not m:
                continue
            n += 1
            for x in {y.strip() for y in m.group(1).split(",")} - goalies - {""}:
                on[x] = on.get(x, 0) + 1
    out = {}
    for x in skaters:
        k = on.get(x, 0)
        share = k / n if n else 0
        out[x] = {"on": k, "goals": n, "toi": round(60 * share, 1),
                  "se": round(60 * math.sqrt(share * (1 - share) / n), 1) if n else None}
    return out


def finish_site(out_dir):
    """The last steps of a full build, once its data is written: the app's files (the published name), the
    alert job's copy, removing what the site no longer uses, and the version stamp. build() checked the
    folder before writing its data (a first build into a new folder has only data/ by now)."""
    b = publish_web(out_dir, publish=True, checked=True)
    sync_alerts(out_dir)
    prune_site(out_dir)
    return stamp(out_dir, b)


# ------------------------------------------------------------------ the league index (DESIGN 3.3, 12.2, 12.6)
# site/data/leagues.json: what the app needs to start (brand strings, features, push/error/usage settings, the legacy
# contract, every league with its data folder and a version of that folder's data) and site/data/today.json: today's
# games of every league in slim rows. Both are written last, after every league's data (write_index: by build() for
# the legacy league (league.DEFAULT), and again by update.py once the other leagues have built); neither is its own data.
INDEX_FILES = ("leagues.json", "today.json")
BRAND_KEYS = ("name", "short_name", "apple_title", "wordmark", "description", "independence")


def _league_entries(out_dir):
    """[(League, health)] for every league the site has: the legacy league (health None), then each other league whose
    folder holds a health.json from a build that once finished (build_league.py), in registry order."""
    ids_ = [x for x in league.leagues() if x != league.DEFAULT]
    t = league.test_registry_dir()
    if t:               # the gate's made-up leagues (league.py: only under its network block)
        ids_ += sorted(n for n in os.listdir(t) if n.startswith(league.TEST_PREFIX) and league.folder_of(n))
    out = [(league.load(league.DEFAULT), None)]
    for lid in ids_:
        h = load(paths.site_data(out_dir, LEAGUE_HEALTH, league=lid), None)
        if isinstance(h, dict) and h.get("last_good"):
            out.append((league.load(lid), h))
    return out


def data_version(out_dir, lg):
    """A hash (12 hex) of one league's data in the built site: every file in its folder, names and bytes, less the
    health file (it changes every build) and, for the legacy league, whose files are at the top of data/, less the league
    index and the other leagues' folders. It changes exactly when that league's data does."""
    import hashlib
    L = league.load(lg) if isinstance(lg, str) else lg
    root = paths.site_data(out_dir, league=L)
    h = hashlib.sha1()
    for dirpath, dirs, files in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root)
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "__pycache__" and
                         not (rel_dir == "." and paths.legacy(L) and league.folder_of(d)))
        for f in sorted(files):
            if not f.endswith(".json") or (rel_dir == "." and (f in INDEX_FILES or f in (LEAGUE_HEALTH,))):
                continue
            rel = os.path.normpath(os.path.join(rel_dir, f)).replace(os.sep, "/")
            with open(os.path.join(dirpath, f), "rb") as fh:
                h.update(rel.encode() + b"\0" + fh.read() + b"\0")
    return h.hexdigest()[:12]


def league_entry(L, health, season_data):
    """One league in leagues.json "leagues" (docs/data-contracts.md). The legacy league's season and updated come from its
    season.json; another league's from its last good build (health.json: a failed build keeps the old ones)."""
    root = paths.site_root(L) + "/"
    if health is None:
        season, updated = season_data.get("season"), season_data.get("updated")
    else:
        season, updated = health.get("season"), health.get("updated")
    return {"id": L.id, "code": L.code, "name": L.name, "short": L.get("short"), "gender": L.get("gender"),
            "level": L.get("level"), "sport": L.sport, "root": root, "season": season, "updated": updated,
            "live_params": L.get("live_params")}


def today_rows(out_dir, entries, day):
    """today.json's rows: every listed league's games on `day` (its scoreboard.json's day with that date), slim,
    plus "c": the registry colour of each team in them that has one."""
    rows, colors = [], {}
    for L, _h in entries:
        board = load(paths.site_data(out_dir, "scoreboard.json", league=L), None) or {}
        block = next((b for b in (board, board.get("next") or {}, board.get("prev") or {})
                      if isinstance(b, dict) and b.get("date") == day), None)
        if not block:
            continue
        reg = {t["id"]: t for t in (load(L.registry_path("teams.json"), {}) or {}).get("teams", [])}
        for x in block.get("games") or []:
            h, a = x.get("home_id"), x.get("away_id")
            gid = x.get("id")             # a string always: the legacy league's listed-only rows' Sidearm number too
            rows.append({"l": L.id, "id": str(gid) if gid is not None else None, "h": h, "a": a, "hn": x.get("home_name"), "an": x.get("away_name"),
                         "hs": (reg.get(h) or {}).get("short"), "as": (reg.get(a) or {}).get("short"),
                         "f": x.get("folder"), "sp": L.sport, "st": x.get("start"), "pre": x.get("pre")})
            for t in (h, a):
                if (reg.get(t) or {}).get("color"):
                    colors[t] = reg[t]["color"]
    return rows, dict(sorted(colors.items()))


def write_keeping(path, data, stamp_key):
    """Write a JSON index file compactly (sorted keys: stable bytes), keeping its old stamp_key value (None: none)
    if nothing else changed: a new time alone would change the site's version and reload every open phone."""
    old = load(path, {})
    if stamp_key and old and {k: v for k, v in old.items() if k != stamp_key} == \
            json.loads(json.dumps({k: v for k, v in data.items() if k != stamp_key})):
        data = dict(data)
        data[stamp_key] = old.get(stamp_key)
    text = json.dumps(data, separators=(",", ":"), sort_keys=True, ensure_ascii=False)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(path + ".tmp", path)


def write_index(out_dir):
    """site/data/leagues.json and site/data/today.json (docs/data-contracts.md sections 10 and 11), from the built
    site: written last, after every league's data. Returns leagues.json's content."""
    import features
    import scoreboard
    flags = load(os.path.join(HERE, "flags.json"), {})
    supa = load(os.path.join(HERE, "supabase.json"), {})
    b = brand.load(publish=True)
    season_data = load(paths.site_data(out_dir, "season.json", league=league.DEFAULT), {}) or {}
    entries = _league_entries(out_dir)
    index = {
        "app": {"brand": {k: b.get(k) for k in BRAND_KEYS},
                "features": features.published(flags.get("features")),
                "push": push_settings(flags, supa),
                "errors": error_settings(flags, supa),
                "usage": {"counts": bool(flags.get("usage_counts"))},
                "data_versions": {L.id: data_version(out_dir, L) for L, _h in entries}},
        "legacy": legacy_contract(),
        "leagues": [league_entry(L, h, season_data) for L, h in entries],
    }
    day = datetime.now(scoreboard.ET).date().isoformat()
    rows, colors = today_rows(out_dir, entries, day)
    top = paths.site_data(out_dir, league=league.DEFAULT)
    os.makedirs(top, exist_ok=True)
    write_keeping(os.path.join(top, "today.json"),
                  {"date": day, "built": datetime.now().astimezone().isoformat(timespec="seconds"), "rows": rows, "c": colors},
                  "built")
    write_keeping(os.path.join(top, "leagues.json"), index, None)     # last: the app's way in
    return index


def build(out_dir):
    if not paths.legacy(_L):            # DESIGN 12.2: another league never gets season.json, sheets, Hudl or predictions
        raise RuntimeError(f"build() builds {league.DEFAULT} only; {_L.id} builds with build_league.py (write_league)")
    brand.load(publish=True)    # no name chosen, or one not cleared or approved: stop now, before the crawl
    problem = site_folder_problem(out_dir, built=False)      # a mistyped --out: stop before writing into it
    if problem:
        raise RuntimeError(problem + "; not building into it")
    R = load(ratings.OUT)
    if not R:
        sys.exit("no ratings.json yet: run  python3 ratings.py crawl && python3 ratings.py fit")
    os.makedirs(paths.site_data(out_dir, "games", league=_L), exist_ok=True)
    season = write_data(out_dir, R)
    write_index(out_dir)          # the league index, after every league's data (update.py writes it again after the others)
    finish_site(out_dir)
    played = [g for g in season["games"] if g.get("final")]
    print(f"season.json: {len(season['games'])} games ({len(played)} played), {len(season['players'])} players, "
          f"{sum(1 for g in played if g.get('video', {}).get('tags'))} with tags")
    return season


def write_data(out_dir, R):
    """Everything a full build puts in out_dir/data (season.json last), from the ratings R and the crawl.
    Returns season.json's content."""
    import ncaa as _crawl
    _crawl.reuse_crawls()           # one read of every school's schedule for the rest of this build
    try:            # this season's games, read now: the schedule's playoff flags use them
        _pl, _rem = _crawl.season_games(ratings.SEASON)
        season_all = _pl + _rem
    except Exception as e:
        print(f"  schedules unreadable, playoff flags from round names only: {e}", file=sys.stderr)
        season_all = None
    sched = schedule(games=season_all)
    sheets = feeds.all_sheets()
    all_games = ratings.unique_games(load(ratings.CACHE, {"games": {}}))
    # prediction log: the opening odds each game had on the last publish before it started
    pred_path = paths.repo_data(HERE, "predictions.json", league=_L)
    predictions = load(pred_path, {})
    now_iso = datetime.now().astimezone().isoformat()
    season = {"updated": datetime.now().isoformat(timespec="minutes"), "team": focus.TEAM, "focus": published_focus(), "season": ratings.SEASON,
              "ratings": {k: R.get(k) for k in ("updated", "games", "shooting_pct", "blend_goal_weight", "home_goal_factor", "backtest", "prior_scale")}
              | {"teams": R["teams"]},
              "games": [], "players": {}, "roster": {}, "lines": {}}
    totals = {}
    for g in sched:
        if g["exhibition"] or g.get("status") == "canceled":
            continue
        rec = dict(g)
        rec["pre"] = pre_rates(R, g["team"], g["venue"])      # also for a playoff slot (league-average opponent)
        rec["oppRating"] = R["teams"].get(g["team"])
        if not g["playoff"] or g["team"] in R["teams"]:
            if g["start"] > now_iso and g["date"] >= datetime.now().date().isoformat():
                old = predictions.get(g["id"])
                if not old or old.get("pre") != rec["pre"]:    # unchanged odds keep their time (fewer merge conflicts)
                    predictions[g["id"]] = {"pre": rec["pre"], "at": now_iso[:16], "opponent": g["opponent"]}
        rec["tbd"] = g["team"] not in R["teams"] and g["playoff"]   # playoff slot, opponent not known yet
        path = sheets.get(g["date"])
        feed = load(path) if path else None
        if feed and not us_side(feed):
            print(f"  {os.path.basename(path)}: the team isn't in this sheet; left out", file=sys.stderr)
            feed = None
        if feed and (feed["Game"]["HomeTeam"]["Score"] or feed["Game"]["VisitingTeam"]["Score"] or feed["Game"].get("IsComplete")):
            # scorecard: what the model would have said that morning (ratings from earlier games only),
            # or the odds actually published before the game once we have them
            logged = predictions.get(g["id"])
            if logged:
                rec["preThen"], rec["preThenSource"] = logged["pre"], "published before the game"
            else:
                before = ratings.model_before(g["date"], all_games)
                if before:
                    rec["preThen"] = pre_rates(before, g["team"], g["venue"])
                    rec["preThenSource"] = f"rebuilt from the {before['games_before']} games before it"
            side = us_side(feed)
            other = "VisitingTeam" if side == "HomeTeam" else "HomeTeam"
            name = os.path.basename(path)
            with open(paths.site_data(out_dir, "games", name, league=_L), "w") as f:
                json.dump(compact(feed), f, separators=(",", ":"))
            ot = any(p["Period"] > 3 for p in feed["Plays"])
            rec["final"] = {"us": int(feed["Game"][side]["Score"]), "them": int(feed["Game"][other]["Score"]), "ot": ot,
                            "sheet": f"data/games/{name}", "source": "box score" if os.sep + "sheets" + os.sep in path else "live feed"}
            for grp in ("Skaters",):
                for r in feed["Stats"][side]["PlayerGroups"][grp]["Values"]:
                    n = r["Uni"]
                    season["roster"][n] = r["Name"]
                    t = totals.setdefault(n, {"gp": 0, "g": 0, "a": 0, "sog": 0, "att": 0, "pm": 0, "pim": 0, "fow": 0, "fol": 0, "blk": 0, "ppg": 0})
                    t["gp"] += 1
                    for k, f_ in (("g", "Goals"), ("a", "Assists"), ("sog", "Shots"), ("att", "ShotAttempts"), ("pim", "PenaltyMins"),
                                  ("fow", "FaceoffWon"), ("fol", "FaceoffLost"), ("blk", "BlockShot"), ("ppg", "PowerPlayGoals")):
                        t[k] += int(str(r.get(f_) or 0).lstrip("+") or 0)
                    t["pm"] += int(str(r.get("PlusMinus") or 0).replace("+", "") or 0)
                    iv = lambda k: int(str(r.get(k) or 0).replace("+", "") or 0)
                    season["lines"].setdefault(n, {})[g["date"]] = {
                        "g": iv("Goals"), "a": iv("Assists"), "sog": iv("Shots"), "att": iv("ShotAttempts"),
                        "pm": iv("PlusMinus"), "pim": iv("PenaltyMins"), "blk": iv("BlockShot"),
                        "fow": iv("FaceoffWon"), "fol": iv("FaceoffLost")}
            bid, tags, cm = tagged_for(g["date"])
            if tags and cm:
                rec["video"] = {"broadcast": bid,
                                "tags": {n: {"summary": v.get("summary"), "shifts": len(v.get("shifts") or []),
                                             "saved": v.get("saved")} for n, v in tags.items()}}
            elif cm:
                rec["video"] = {"broadcast": bid}
        if g["team"] in R["teams"] and not rec.get("final"):     # how settled the pregame chance is: games still to play
            rec["range"] = odds_range(R, g["team"], g["venue"])
        season["games"].append(rec)
    season["players"] = totals
    with open(pred_path, "w") as f:
        json.dump(predictions, f, indent=1, sort_keys=True)
    season["est_toi"] = estimate_toi(sheets, set(totals))
    cal = load(paths.repo_data(HERE, "calibration.json", league=_L))
    if cal:
        season["calibration"] = {k: cal[k] for k in ("games", "snapshots", "outOfSample", "calibration", "updated")}
    season["tested"] = tested_summary()
    # team stats and scouting cards from every converted box score
    import scouting
    pbp = scouting.load_feeds()
    season["teamStats"] = scouting.team_stats(focus.TEAM, pbp)
    season["goalies"] = goalie_factors(pbp)
    season["pp"] = pp_factors(pbp)
    upcoming = {g["team"] for g in season["games"] if not g.get("final") and not g.get("tbd")}
    season["scouting"] = {t: st for t in sorted(upcoming) if (st := scouting.team_stats(t, pbp))}
    try:
        import scoreboard
        with open(paths.site_data(out_dir, "scoreboard.json", league=_L), "w") as f:
            json.dump(scoreboard.build(), f, separators=(",", ":"), sort_keys=True)
    except Exception as e:
        print(f"  scoreboard skipped: {e}", file=sys.stderr)
    try:
        import standings
        season["standings"] = standings.build()
    except Exception as e:      # the race panel is a bonus; never block a publish over it
        print(f"  standings skipped: {e}", file=sys.stderr)
    per_team = {}               # every team's what-matters and the conference races (data/matters, data/conferences)
    try:
        import ncaa
        season["ncaa"] = ncaa.build(per_team=True)
        per_team = {k: season["ncaa"].pop(k) for k in ("matters", "races")}
    except Exception as e:      # same for the NCAA projection
        print(f"  NCAA projection skipped: {e}", file=sys.stderr)
    try:          # the real track record: every D3 game's odds logged before it's played
        import ncaa as _n
        import predlog
        _pl, _rem = _n.season_games(ratings.SEASON)
        season["track_record"] = predlog.update(_pl, _rem, R)
    except Exception as e:
        print(f"  prediction log skipped: {e}", file=sys.stderr)
    try:
        import teams
        teams.build(out_dir, ncaa_out=season.get("ncaa"), feeds=pbp, known=known_games(season["games"]))
    except Exception as e:      # team pages too
        print(f"  team pages skipped: {e}", file=sys.stderr)
    try:          # conference pages (rules with their sources) and every team's what-matters
        import ncaa as _n
        import teams
        teams.write_league_pages(out_dir, _n.season_games(ratings.SEASON)[0], dict(season.get("ncaa") or {}, **per_team),
                                 updated=season["updated"])
    except Exception as e:
        print(f"  conference and what-matters pages skipped: {e}", file=sys.stderr)
    try:
        write_keeping_stamp(paths.site_data(out_dir, "league.json", league=_L),
                            league_data(R, season["goalies"], season["pp"], season["updated"]))
    except Exception as e:      # the league file is for new screens; season.json still has its copies
        print(f"  league.json skipped: {e}", file=sys.stderr)
    _crawl.reuse_crawls(False)
    push = push_settings(load(os.path.join(HERE, "flags.json"), {}), load(os.path.join(HERE, "supabase.json"), {}))
    if push:
        season["push"] = push
    write_health(out_dir, season)
    # keep the old timestamp if nothing else changed, so phones don't reload for nothing
    old = load(paths.site_data(out_dir, "season.json", league=_L), {})
    if old and {k: v for k, v in old.items() if k != "updated"} == \
            json.loads(json.dumps({k: v for k, v in season.items() if k != "updated"})):
        season["updated"] = old["updated"]
    with open(paths.site_data(out_dir, "season.json", league=_L), "w") as f:
        json.dump(season, f, separators=(",", ":"), sort_keys=True)   # stable bytes -> stable version
    return season


# another league's site data (DESIGN 12.2): build_league.py's export step. Each section as write_data does it, minus
# everything that belongs to the build team (season.json, stat sheets, Hudl, its predictions.json): a section that
# fails says "skipped" and the build keeps the league's last good data (build_league.py's completeness check).
LEAGUE_SECTIONS = ("schedules", "scoreboard", "ncaa", "prediction log", "teams", "league pages", "league.json")


def ncaa_with_ids(out, id_of):
    """ncaa.build's projection as another league's ncaa.json names its teams (DESIGN 12.3: every new-league row that
    names a team carries its id; docs/data-contracts.md section 14): table and seed rows get "id", first_round rows
    "home_id"/"away_id", quarter rows "host_id"; what only lists or keys teams uses ids (bracket aq, at_large, first_out,
    path; conference_champions; schedule_gaps' teams). id_of: canonical name -> id. A team with no id is an error
    (every team in the projection is the league's), never a name left in its place."""
    def tid(name):
        t = id_of(name)
        if not t:
            raise ValueError(f"ncaa.json: no registry id for {name!r}")
        return t
    out = json.loads(json.dumps(out))            # a copy: the caller's projection (team pages, matters) keeps its names
    for r in out.get("table") or []:
        r["id"] = tid(r["team"])
    br = out.get("bracket") or {}
    for r in br.get("seeds") or []:
        r["id"] = tid(r["team"])
    for r in br.get("first_round") or []:
        r["home_id"], r["away_id"] = tid(r["home"]), tid(r["away"])
    for r in br.get("quarters") or []:
        r["host_id"] = tid(r["host"]) if r.get("host") else None
    if "aq" in br:
        br["aq"] = {c: tid(t) if t else None for c, t in (br["aq"] or {}).items()}
    for k in ("at_large", "first_out"):
        if k in br:
            br[k] = [tid(t) for t in br[k] or []]
    if "path" in br:
        br["path"] = {tid(t): v for t, v in (br["path"] or {}).items()}
    if "conference_champions" in out:
        out["conference_champions"] = {c: {tid(t): p for t, p in (v or {}).items()}
                                       for c, v in (out["conference_champions"] or {}).items()}
    for g in (out.get("schedule_gaps") or {}).values():
        if isinstance(g, dict) and isinstance(g.get("teams"), dict):
            g["teams"] = {tid(t): v for t, v in g["teams"].items()}
    return out


def write_league(out_dir):
    """This process's league (never the legacy league) into out_dir/data/<league>/: {section: "ok" | "skipped: ..."} for
    LEAGUE_SECTIONS. Never calls write_data, season.json, sheets, Hudl or predictions."""
    if paths.legacy(_L):
        raise RuntimeError(f"write_league builds a league other than {_L.id}; {_L.id} builds with build()")
    import ncaa
    import predlog
    import scouting
    import teams
    R = load(ratings.OUT)
    if not R:
        raise RuntimeError(f"no ratings for {_L.id} yet (ratings.cmd_fit)")
    os.makedirs(paths.site_data(out_dir, league=_L), exist_ok=True)
    status = {}
    updated = datetime.now().isoformat(timespec="minutes")

    def section(name, fn):
        try:
            out = fn()
            status[name] = "ok"
            return out
        except Exception as e:
            print(f"  {name} skipped: {e}", file=sys.stderr)
            status[name] = f"skipped: {type(e).__name__}: {e}"[:300]
            return None

    def board():
        import scoreboard
        with open(paths.site_data(out_dir, "scoreboard.json", league=_L), "w") as f:
            json.dump(scoreboard.build(), f, separators=(",", ":"), sort_keys=True)

    ncaa.reuse_crawls()
    try:
        played, remaining = section("schedules", lambda: ncaa.season_games(ratings.SEASON)) or ([], [])
        pbp = scouting.load_feeds()
        section("scoreboard", board)
        def projection():
            # the season's NCAA projection (table, bracket, rules, schedule gaps; docs/data-contracts.md section 14), the
            # per-team parts (matters, races) going to data/<league>/matters and conferences instead
            out = ncaa.build(R, per_team=True)
            written = ncaa_with_ids({k: v for k, v in out.items() if k not in ("matters", "races")}, teams.slug)
            write_keeping_stamp(paths.site_data(out_dir, "ncaa.json", league=_L), dict(written, updated=updated))
            return out
        nc = section("ncaa", projection) or {}
        per_team = {k: nc.pop(k) for k in ("matters", "races") if k in nc}
        section("prediction log", lambda: predlog.update(played, remaining, R))
        section("teams", lambda: teams.build(out_dir, played=played, remaining=remaining, R=R, ncaa_out=nc, feeds=pbp,
                                             known={}))
        section("league pages", lambda: teams.write_league_pages(out_dir, played, dict(nc, **per_team), updated=updated))
        section("league.json", lambda: write_keeping_stamp(paths.site_data(out_dir, "league.json", league=_L),
                                                           league_data(R, goalie_factors(pbp), pp_factors(pbp), updated)))
    finally:
        ncaa.reuse_crawls(False)
    return {k: status.get(k, "not run") for k in LEAGUE_SECTIONS}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(HERE, "site"))
    ap.add_argument("--web-only", action="store_true",
                    help="refresh just the app's files (web/) and the version stamp: no data, no network")
    a = ap.parse_args()
    try:
        if a.web_only:
            b = publish_web(a.out)      # a preview: the preview target's name (brand.load), cleared or not
            prune_site(a.out)
            print(f"web files published to {a.out} ({b['name']}), version {stamp(a.out, b)}")
        else:
            build(a.out)
    except brand.BrandError as e:
        sys.exit(f"export_site: brand: {e}")
    except RuntimeError as e:          # --out isn't a built site (site_folder_problem)
        sys.exit(f"export_site: {e}")
