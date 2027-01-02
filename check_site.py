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
sys.path.insert(0, HERE)
import league  # noqa: E402
import paths  # noqa: E402
# the league whose built data this checks: D3 women's (the legacy layout, site/data/...), whatever RDL_LEAGUE says,
# since every check below reads its files (season.json, teams.json, ...). Per-league checks of site/data/<league>/
# come with the other leagues' pages (R7); until then a non-D3W process checks the same D3W files.
_L = league.load(league.DEFAULT)

# biggest a file may get before it's worth a look (bytes, uncompressed; phones get them gzipped)
BUDGET = {"data/season.json": 400_000, "data/players.json": 300_000, "data/teams.json": 60_000,
          "data/league.json": 80_000, "data/health.json": 30_000, "index.html": 80_000,
          # three days of games now (yesterday's and tomorrow's lists beside today's, "prev"/"next"), and games
          # from the schools' schedules as well as Sidearm's list: a busy Saturday's three lists fit in 90 KB
          "data/scoreboard.json": 90_000,
          # the league index (export_site.write_index): ~1 KB for D3 women's alone, plus ~200 B of live_params per league
          paths.site_rel("leagues.json", league=_L): 20_000,
          # today's games of every league in slim rows (~250 B each): 8.4 KB for one league on a Friday; a busy
          # four-league Saturday is 100+ rows
          paths.site_rel("today.json", league=_L): 60_000}
# the per-team files (data/teams/<id>.json): each one, and all of them together (every build republishes them)
TEAM_FILE_BUDGET, TEAM_FILES_BUDGET = 40_000, 2_000_000
# the other folders of one file per team or conference: (each, all together)
DIR_BUDGET = {"data/teams": (TEAM_FILE_BUDGET, TEAM_FILES_BUDGET),
              "data/matters": (8_000, 400_000),         # what matters for each team: 3-6 KB each, at most 8 own games (teams.matters_page)
              "data/conferences": (12_000, 100_000)}    # each conference's table, rules, bracket and race
RULE_STATUS = ("sourced", "inferred", "assumed")
# a rule's text and note are plain words for the page: no file names, code names or table names
CODE_WORDS = re.compile(r"\.py\b|\b[a-z]+_[a-z_]+\b|RULES")


def rule_problems(rel, rules):
    """Problems in a list of rule entries (a conference page's rules, league.json's tournament rules):
    an unknown status, "sourced" without a link, a link that isn't one, code names in the words."""
    P = []
    for r in rules or [{}]:
        if r.get("status") not in RULE_STATUS:
            P.append(f"{rel}: rule {r.get('rule')} has status {r.get('status')!r}")
        elif r["status"] == "sourced" and not str(r.get("source") or "").startswith("http"):
            P.append(f"{rel}: rule {r.get('rule')} is labelled sourced without a link")
        if "sources" in r and (not isinstance(r["sources"], list) or (r["sources"][:1] or [None])[0] != r.get("source")
                               or not all(str(u).startswith("http") for u in r["sources"])):
            P.append(f"{rel}: rule {r.get('rule')} has sources that don't start with its source")
        for k in ("text", "note"):
            m = CODE_WORDS.search(str(r.get(k) or ""))
            if m:
                P.append(f"{rel}: rule {r.get('rule')} {k} has a code name in it ({m.group(0)!r}): say it in plain words")
    return P


def kb(n):
    """A size for a message, to one decimal and rounded up, so a file over its budget never reads as the
    budget itself ("40.1 KB (budget 40 KB)", not "40 KB (budget 40 KB)"). A whole number of KB drops the ".0"."""
    x = math.ceil(n / 100) / 10
    return f"{x:.0f} KB" if x == int(x) else f"{x:.1f} KB"


# every script the page loads (export_site.SCRIPTS) needs one, and only those: a new script without a
# budget, or a budget left behind for a retired one, is a problem
SCRIPT_BUDGET = {"look.js": 10_000, "store.js": 20_000, "odds.js": 60_000, "livefeed.js": 30_000, "scorer.js": 30_000, "app.js": 60_000, "today.js": 40_000,
                 "game.js": 80_000, "scoremode.js": 30_000, "hub.js": 40_000, "teams.js": 20_000,
                 "more.js": 30_000, "standings.js": 50_000, "alerts.js": 30_000}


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
        missing = [r.get("slug") for r in rows if not os.path.exists(paths.site_data(site, "teams", f"{r.get('slug')}.json", league=_L))]
        if missing:
            P.append(f"team pages missing: {', '.join(map(str, missing[:8]))}")
        for r in rows[:200]:
            page = load(site, f"data/teams/{r.get('slug')}.json", P) if r.get("slug") not in missing else None
            if page is not None:
                for k in ("team", "name", "record", "results", "upcoming"):
                    if k not in page:
                        P.append(f"team page {r.get('slug')}: no '{k}'")
                        break
        P += league_pages(site, T, bool(((S or {}).get("ncaa") or {}).get("table")))
    sb = load(site, "data/scoreboard.json", P)
    if sb is not None and not isinstance(sb.get("games"), list):
        P.append("scoreboard.json: no games list")
    load(site, "data/players.json", P)
    if os.path.exists(paths.site_data(site, "league.json", league=_L)):
        L = load(site, "data/league.json", P) or {}
        if (L.get("tournament") or {}).get("rules"):
            P += rule_problems("data/league.json", L["tournament"]["rules"])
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
        P += stray_files(site)
        P += stale_versions(site)
    for rel, cap in list(BUDGET.items()) + [(s, SCRIPT_BUDGET[s]) for s in scripts if s in SCRIPT_BUDGET]:
        p = os.path.join(site, rel)
        if os.path.exists(p) and os.path.getsize(p) > cap:
            P.append(f"{rel} is {kb(os.path.getsize(p))} (budget {kb(cap)}): slow on a phone")
    P += team_file_sizes(site)
    P += unbudgeted_data(site)
    P += index_problems(site)
    return P


def index_problems(site):
    """The league index files export_site.write_index writes last (docs/data-contracts.md sections 10 and 11), when the
    site has them: leagues.json with its app, legacy and leagues blocks (each league with an id and a data folder, and
    every league but the legacy one with its live_params: null is the legacy league's, odds.js's own settings);
    today.json with a rows list, each row naming its league, game and both teams, a game id outside the legacy league a
    string "<date>-<league code>--..." (DESIGN 12.3), every game id a string. A malformed file is a problem, never a crash."""
    P = []
    ix, leg = {}, {}
    if os.path.exists(paths.site_data(site, "leagues.json", league=_L)):
        ix = load(site, paths.site_rel("leagues.json", league=_L), P) or {}
        if not isinstance(ix, dict):
            P.append("leagues.json: not an object")
            ix = {}
        for k in ("app", "legacy", "leagues"):
            if k not in ix:
                P.append(f"leagues.json: no '{k}'")
        if "legacy" in ix and not isinstance(ix["legacy"], dict):
            P.append("leagues.json: legacy isn't an object")
        leg = ix.get("legacy") if isinstance(ix.get("legacy"), dict) else {}
        rows = ix.get("leagues")
        if not isinstance(rows, list) or not rows:
            P.append("leagues.json: no leagues list")
        for r in rows if isinstance(rows, list) else []:
            if not (isinstance(r, dict) and r.get("id") and r.get("root")):
                P.append(f"leagues.json: a league without an id or a data folder: {r!r}"[:200])
            elif r["id"] != leg.get("league") and not isinstance(r.get("live_params"), dict):
                P.append(f"leagues.json: {r['id']} has no live_params (league.json live_params)")
    legacy = leg.get("league")
    codes = {r.get("id"): r.get("code") for r in ix.get("leagues") or [] if isinstance(r, dict)}
    if os.path.exists(paths.site_data(site, "today.json", league=_L)):
        td = load(site, paths.site_rel("today.json", league=_L), P) or {}
        if not isinstance(td, dict):
            P.append("today.json: not an object")
            td = {}
        if not isinstance(td.get("rows"), list):
            P.append("today.json: no rows list")
        for r in td.get("rows") if isinstance(td.get("rows"), list) else []:
            if not (isinstance(r, dict) and all(k in r for k in ("l", "id", "h", "a"))):
                P.append(f"today.json: a row without its league, game or teams: {r!r}"[:200])
                break
            if not isinstance(r["id"], str):
                P.append(f"today.json: a game id that isn't a string: {r['id']!r}"[:200])
                break
            if r["l"] != legacy and not (isinstance(r["id"], str) and r["id"].startswith(f"{td.get('date')}-{codes.get(r['l'])}--")):
                P.append(f"today.json: a {r['l']} game id that isn't its own qualified one: {r['id']!r}"[:200])
                break
    return P


def stray_files(site):
    """Files in the built site that aren't part of it (export_site.site_role) and that its .gitignore
    doesn't keep out: they would be published, and a change to one could reload phones for nothing."""
    import fnmatch
    sys.dont_write_bytecode = True
    import export_site
    ignore = [ln.strip().rstrip("/") for ln in export_site.SITE_GITIGNORE.splitlines() if ln.strip() and not ln.startswith("#")]
    P = []
    if not os.path.exists(os.path.join(site, ".gitignore")):
        P.append(".gitignore: missing (export_site.py writes it; it keeps compiled Python out of the site)")
    for rel in export_site.site_files(site):
        if export_site.site_role(rel) is None and not any(fnmatch.fnmatch(part, pat) for part in rel.split("/") for pat in ignore):
            P.append(f"{rel}: not part of the site (export_site.site_role), but it would be published")
    return P


def stale_versions(site):
    """Every script and the style load with ?v=<a hash of that file>: one that doesn't match its file
    would keep phones on an old copy (or make them download an unchanged one again)."""
    import export_site
    try:
        with open(os.path.join(site, "index.html"), encoding="utf-8") as f:
            page = f.read()
    except OSError:
        return []
    P = []
    for name, v in re.findall(r'(?:src|href)="([a-z]+\.(?:js|css))(?:\?v=([0-9a-f]*))?"', page):
        p = os.path.join(site, name)
        if os.path.exists(p) and v != export_site.file_version(p):
            P.append(f"index.html loads {name}?v={v or '(none)'}, but the file's version is {export_site.file_version(p)}")
    return P


def unbudgeted_data(site):
    """Every data file published at the top of data/ has a size budget here: a new file needs one."""
    d = paths.site_data(site, league=_L)
    if not os.path.isdir(d):
        return []
    return [f"data/{f}: published but has no size budget here (add it to BUDGET)"
            for f in sorted(os.listdir(d)) if f.endswith(".json") and f"data/{f}" not in BUDGET]


def team_file_sizes(site):
    """Every folder in DIR_BUDGET (data/teams, data/matters, data/conferences): each file within its
    budget, all of them together within the folder's."""
    P = []
    for rel, (each, all_) in DIR_BUDGET.items():
        d = os.path.join(site, rel)
        if not os.path.isdir(d):
            continue
        sizes = {f: os.path.getsize(os.path.join(d, f)) for f in os.listdir(d) if f.endswith(".json")}
        P += [f"{rel}/{f} is {kb(n)} (budget {kb(each)}): slow on a phone"
              for f, n in sorted(sizes.items()) if n > each]
        total = sum(sizes.values())
        if total > all_:
            P.append(f"{rel}/ is {kb(total)} in all (budget {kb(all_)}): every build republishes it")
    return P


def league_pages(site, T, projected):
    """data/conferences/<conf>.json for every conference in teams.json, each with labels and every rule
    labelled (a "sourced" rule always has its link); with an NCAA projection, data/matters/<id>.json
    for every team."""
    P = []
    for c in T.get("conferences") or []:
        rel = f"data/conferences/{c.lower()}.json"
        if not os.path.exists(os.path.join(site, rel)):
            P.append(f"{rel}: missing")
            continue
        page = load(site, rel, P) or {}
        if not page.get("labels"):
            P.append(f"{rel}: no labels saying how sure its rules are")
        P += rule_problems(rel, page.get("rules"))
        for k in ("table", "members"):
            if not isinstance(page.get(k), list):
                P.append(f"{rel}: no {k} list")
    if projected:
        for r in T.get("teams") or []:
            rel = f"data/matters/{r.get('slug')}.json"
            if not os.path.exists(os.path.join(site, rel)):
                P.append(f"{rel}: missing")
                continue
            page = load(site, rel, P) or {}
            base = page.get("base") or {}
            if not num(base.get("field"), 0, 1):
                P.append(f"{rel}: odd NCAA chance {base.get('field')!r}")
            for k in ("games", "soon", "by_finish", "by_wins"):
                if not isinstance(page.get(k), list):
                    P.append(f"{rel}: no {k} list")
    return P


if __name__ == "__main__":
    site = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "site")
    if not os.path.exists(paths.site_data(site, "season.json", league=_L)):     # D3 women's season.json (see _L)
        print("no built site here; skipping")
        sys.exit(0)
    problems = check(site, refs=True)
    for p in problems:
        print("  " + p)
    print("site data ok" if not problems else f"{len(problems)} problem(s) in the site data")
    sys.exit(1 if problems else 0)
