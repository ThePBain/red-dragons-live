#!/usr/bin/env python3
"""Check the built site's data before it's published: the shape the app expects, numbers that make
sense, files that exist (every local src/href in index.html too), and sizes a phone can load (every
script in export_site.SCRIPTS has a budget, and every budget a script). Runs in every publish (test.py
--quick), so a broken build is stopped here instead of breaking the app.   python3 check_site.py [site]

Prints each problem; exits 1 if there are any."""
import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

# biggest a file may get before it's worth a look (bytes, uncompressed; phones get them gzipped)
BUDGET = {"data/season.json": 400_000, "data/players.json": 300_000, "data/teams.json": 60_000,
          "data/league.json": 80_000, "data/scoreboard.json": 60_000, "data/health.json": 30_000, "index.html": 80_000}
# the per-team files (data/teams/<id>.json): each one, and all of them together (every build republishes them)
TEAM_FILE_BUDGET, TEAM_FILES_BUDGET = 40_000, 2_000_000
# every script the page loads (export_site.SCRIPTS) needs one, and only those: a new script without a
# budget, or a budget left behind for a retired one, is a problem
SCRIPT_BUDGET = {"look.js": 10_000, "store.js": 20_000, "odds.js": 60_000, "livefeed.js": 30_000, "scorer.js": 30_000, "app.js": 60_000, "today.js": 40_000,
                 "game.js": 80_000, "scoremode.js": 30_000, "hub.js": 40_000, "teams.js": 20_000,
                 "more.js": 30_000, "standings.js": 40_000, "alerts.js": 30_000}


def site_scripts():
    """export_site.SCRIPTS, the scripts the page loads (importing export_site doesn't build anything)."""
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    sys.dont_write_bytecode = True
    import export_site
    return list(export_site.SCRIPTS)


def budget_problems(scripts):
    P = [f"{s}: in export_site.SCRIPTS but has no size budget here (add it to SCRIPT_BUDGET)"
         for s in scripts if s not in SCRIPT_BUDGET]
    P += [f"{s}: has a size budget but isn't in export_site.SCRIPTS any more (drop it from SCRIPT_BUDGET)"
          for s in SCRIPT_BUDGET if s not in scripts]
    return P


# src/href values that aren't files in the site
_REMOTE = ("#", "http:", "https:", "//", "data:", "mailto:", "tel:", "javascript:", "blob:")


def missing_precache(site):
    """Entries of the service worker's FIRST list (saved for offline use at install) that aren't in the
    built site: the install skips a missing one silently, so that file would never work offline."""
    try:
        with open(os.path.join(site, "sw.js"), encoding="utf-8") as f:
            m = re.search(r"const FIRST = \[(.*?)\];", f.read(), re.S)
    except OSError:
        return ["sw.js: missing"]
    if not m:
        return ["sw.js: no FIRST list found"]
    body = m.group(1)
    names = []
    # a spread like ...["a", "b"].map((f) => `fonts/${f}.woff2`) expands each name through the template
    for inner, tpl in re.findall(r"\.\.\.\[(.*?)\]\.map\(\(f\) => `([^`]*)`\)", body, re.S):
        names += [tpl.replace("${f}", n) for n in re.findall(r'"([^"]+)"', inner)]
    body = re.sub(r"\.\.\.\[.*?\]\.map\(\(f\) => `[^`]*`\)", "", body, flags=re.S)
    names += re.findall(r'"([^"]+)"', body)
    return [f"sw.js saves {n} for offline use, but it isn't in the site" for n in names
            if n != "./" and not os.path.exists(os.path.join(site, n.split("?")[0]))]


def missing_refs(site):
    """Every local file index.html's tags point to (src=, href=) is in the site."""
    p = os.path.join(site, "index.html")
    if not os.path.exists(p):
        return ["index.html: missing"]
    with open(p) as f:
        page = f.read()
    P = []
    for tag in re.findall(r"<(?:script|link|img|source|a|iframe|audio|video)\b[^>]*>", page, re.I):
        for ref in re.findall(r'\b(?:src|href)\s*=\s*["\']([^"\']*)["\']', tag, re.I):
            if not ref or ref.startswith(_REMOTE):
                continue
            rel = ref.split("#")[0].split("?")[0].lstrip("/")
            if rel and not os.path.exists(os.path.join(site, rel)):
                P.append(f"index.html points to {ref}, which isn't in the site")
    return P


def _no_nan(x):
    raise ValueError(f"{x} in the data")


def load(site, rel, problems):
    p = os.path.join(site, rel)
    try:
        with open(p) as f:
            return json.load(f, parse_constant=_no_nan)      # NaN / Infinity would break the app
    except FileNotFoundError:
        problems.append(f"{rel}: missing")
    except ValueError as e:
        problems.append(f"{rel}: not valid JSON ({e})")
    return None


def num(x, lo=-math.inf, hi=math.inf):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and lo <= x <= hi


def check(site, refs=False):
    """Problems with the built site in site/. refs: also every local src/href in index.html (the command
    line does this; it's off by default because some callers check a partial copy, without icons/)."""
    P = []
    S = load(site, "data/season.json", P)
    if S:
        for k in ("updated", "team", "season", "games", "ratings", "players", "roster"):
            if k not in S:
                P.append(f"season.json: no '{k}'")
        games = S.get("games") or []
        if len(games) < 5:
            P.append(f"season.json: only {len(games)} games on the schedule")
        for g in games:
            tag = f"game {g.get('date')} {g.get('opponent')}"
            for k in ("id", "date", "start", "opponent", "team", "venue"):
                if not g.get(k):
                    P.append(f"{tag}: no '{k}'")
            if g.get("venue") not in ("home", "away", "neutral"):
                P.append(f"{tag}: venue {g.get('venue')!r}")
            pre = g.get("pre")
            if pre and not all(num(pre.get(k), 0, 30) for k in ("us", "them")):
                P.append(f"{tag}: odd expected goals {pre}")
            if pre and not all(num(pre.get(k), 0, 120) for k in ("usShots", "themShots")):
                P.append(f"{tag}: odd expected shots {pre}")
            r = g.get("range")
            if r and not (len(r) == 2 and num(r[0], 0, 1) and num(r[1], 0, 1) and r[0] <= r[1]):
                P.append(f"{tag}: odd odds range {r}")
            f = g.get("final")
            if f:
                if not (num(f.get("us"), 0, 40) and num(f.get("them"), 0, 40)):
                    P.append(f"{tag}: odd final score {f}")
                if not f.get("sheet") or not os.path.exists(os.path.join(site, f["sheet"])):
                    P.append(f"{tag}: stat sheet {f.get('sheet')} missing")
        teams = (S.get("ratings") or {}).get("teams") or {}
        if len(teams) < 60:
            P.append(f"season.json: only {len(teams)} rated teams")
        for t, v in teams.items():
            if not (num(v.get("attack"), -3, 3) and num(v.get("defence"), -3, 3)):
                P.append(f"rating for {t}: {v}")
        nc = S.get("ncaa") or {}
        table = nc.get("table") or []
        if not table:
            P.append("season.json: no NCAA projection")
        rounds = ("champion", "final", "semis", "quarters", "field")
        for row in table:
            ps = [row.get(k) for k in rounds]
            if not all(num(p, 0, 1) for p in ps):
                P.append(f"NCAA {row.get('team')}: chance outside 0-100% {ps}")
            elif any(a > b + 1e-9 for a, b in zip(ps, ps[1:])):
                P.append(f"NCAA {row.get('team')}: later round likelier than an earlier one {ps}")
        if table:
            champ = sum(r.get("champion") or 0 for r in table)
            if abs(champ - 1) > 0.02:
                P.append(f"NCAA: title chances add up to {champ:.1%}, not 100%")
        st = (S.get("standings") or {}).get("table") or []
        for row in st:
            if not num((row.get("playoffs") or {}).get("champion", 0), 0, 1):
                P.append(f"SUNYAC {row.get('team')}: odd title chance")
    T = load(site, "data/teams.json", P)
    if T:
        rows = T.get("teams") or []
        if len(rows) < 60:
            P.append(f"teams.json: only {len(rows)} teams")
        missing = [r.get("slug") for r in rows if not os.path.exists(os.path.join(site, "data", "teams", f"{r.get('slug')}.json"))]
        if missing:
            P.append(f"team pages missing: {', '.join(map(str, missing[:8]))}")
        for r in rows[:200]:
            page = load(site, f"data/teams/{r.get('slug')}.json", P) if r.get("slug") not in missing else None
            if page is not None:
                for k in ("team", "name", "record", "results", "upcoming"):
                    if k not in page:
                        P.append(f"team page {r.get('slug')}: no '{k}'")
                        break
    sb = load(site, "data/scoreboard.json", P)
    if sb is not None and not isinstance(sb.get("games"), list):
        P.append("scoreboard.json: no games list")
    load(site, "data/players.json", P)
    v = load(site, "version.json", P)
    if v is not None and not v.get("v"):
        P.append("version.json: no version")
    try:
        scripts = site_scripts()
    except Exception as e:          # noqa: BLE001  can't read the list: say so rather than skip the budgets
        P.append(f"couldn't read export_site.SCRIPTS ({type(e).__name__}: {e})")
        scripts = list(SCRIPT_BUDGET)
    P += budget_problems(scripts)
    if refs:
        P += missing_refs(site)
        P += missing_precache(site)
    for rel, cap in list(BUDGET.items()) + [(s, SCRIPT_BUDGET[s]) for s in scripts if s in SCRIPT_BUDGET]:
        p = os.path.join(site, rel)
        if os.path.exists(p) and os.path.getsize(p) > cap:
            P.append(f"{rel} is {os.path.getsize(p) // 1000} KB (budget {cap // 1000} KB): slow on a phone")
    P += team_file_sizes(site)
    P += unbudgeted_data(site)
    return P


def unbudgeted_data(site):
    """Every data file published at the top of data/ has a size budget here: a new file needs one."""
    d = os.path.join(site, "data")
    if not os.path.isdir(d):
        return []
    return [f"data/{f}: published but has no size budget here (add it to BUDGET)"
            for f in sorted(os.listdir(d)) if f.endswith(".json") and f"data/{f}" not in BUDGET]


def team_file_sizes(site):
    """data/teams/<id>.json: each within TEAM_FILE_BUDGET, all together within TEAM_FILES_BUDGET."""
    d = os.path.join(site, "data", "teams")
    if not os.path.isdir(d):
        return []
    sizes = {f: os.path.getsize(os.path.join(d, f)) for f in os.listdir(d) if f.endswith(".json")}
    P = [f"data/teams/{f} is {n // 1000} KB (budget {TEAM_FILE_BUDGET // 1000} KB): slow on a phone"
         for f, n in sorted(sizes.items()) if n > TEAM_FILE_BUDGET]
    total = sum(sizes.values())
    if total > TEAM_FILES_BUDGET:
        P.append(f"data/teams/ is {total // 1000} KB in all (budget {TEAM_FILES_BUDGET // 1000} KB): every build republishes it")
    return P


if __name__ == "__main__":
    site = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "site")
    if not os.path.exists(os.path.join(site, "data", "season.json")):
        print("no built site here; skipping")
        sys.exit(0)
    problems = check(site, refs=True)
    for p in problems:
        print("  " + p)
    print("site data ok" if not problems else f"{len(problems)} problem(s) in the site data")
    sys.exit(1 if problems else 0)
