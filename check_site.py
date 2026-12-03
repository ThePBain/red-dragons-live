#!/usr/bin/env python3
"""Check the built site's data before it's published: the shape the app expects, numbers that make
sense, files that exist, and sizes a phone can load. Runs in every publish (test.py --quick), so a
broken build is stopped here instead of breaking the app.   python3 check_site.py [site]

Prints each problem; exits 1 if there are any."""
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

# biggest a file may get before it's worth a look (bytes, uncompressed; phones get them gzipped)
BUDGET = {"data/season.json": 400_000, "data/players.json": 300_000, "data/teams.json": 60_000,
          "app.js": 60_000, "game.js": 80_000, "today.js": 40_000, "standings.js": 40_000,
          "scoremode.js": 30_000, "cortland.js": 30_000, "teams.js": 30_000, "more.js": 30_000,
          "index.html": 80_000, "odds.js": 60_000,
          "scorer.js": 30_000, "alerts.js": 30_000}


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


def check(site):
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
    for rel, cap in BUDGET.items():
        p = os.path.join(site, rel)
        if os.path.exists(p) and os.path.getsize(p) > cap:
            P.append(f"{rel} is {os.path.getsize(p) // 1000} KB (budget {cap // 1000} KB): slow on a phone")
    return P


if __name__ == "__main__":
    site = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "site")
    if not os.path.exists(os.path.join(site, "data", "season.json")):
        print("no built site here; skipping")
        sys.exit(0)
    problems = check(site)
    for p in problems:
        print("  " + p)
    print("site data ok" if not problems else f"{len(problems)} problem(s) in the site data")
    sys.exit(1 if problems else 0)
