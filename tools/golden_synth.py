#!/usr/bin/env python3
"""Synthetic pages for the replay golden's corpus (DESIGN 12.1, R0b fixes): the box scores and Sidearm game lists
data/cache never keeps, so the replay runs the readers that parse them instead of stopping at their first fetch.

Nothing here was published by a school. No fetch was allowed when the corpus was recorded, so each page is MADE:
  - a box score page is rebuilt from a game data0 already holds converted (data0/data/pbp/<hash>.json, the live-feed
    JSON boxscore.parse once made from that game's real page): Sidearm's own markup (the tables, captions, heading
    and play-by-play rows boxscore.parse and ratings.parse_box read, copied from real Sidearm box scores), filled
    with that game's teams, players, stats and plays. The heading's season records read "(synthetic)", and the
    page says where it came from. Reading it back gives the same game (roundtrip() checks every page: the same
    feed, and the same ratings record as data0's).
  - a Sidearm game list (games.ashx) is the JSON shape scoreboard.listed_games reads (test_scoreboard.py's
    listing()), its rows made from the replay's own schedule records for that day, plus rows the join has to turn
    away; which row tests what is in LISTINGS.
What each one is for:
  BACKFILL   Cortland's box score in the stat-sheet refresh window (boxscore.backfill -> sheets/)
  PBP_STALE  the games pbp.main re-reads (played in its last REFRESH_DAYS days)
  RECRAWL    games taken out of data0's data/boxscores.json and data/pbp/: the crawl reads them again (parse_box,
             "N new box scores") and pbp.main converts them afresh ("N converted")
  NO_SHOTS   a game whose shots are blanked in data0's data/boxscores.json (shots_retried dropped): the crawl's
             shot retry reads it again ("shots filled in for 1")
  NOT_A_BOX  a box-score link whose page has no box score: parse_box gives None and the crawl skips it
  LISTINGS   Sidearm's list for each day the scoreboard reads (both teams named, one named in Sidearm's own
             spelling, a neutral site, a final, a duplicate listing, a game outside the league, rows filtered out)

  python3 tools/golden_synth.py [--fixture fixtures/golden/d3w-replay.json]
      make the pages, add them to http/index.json ("synthetic": true), edit data0 as above, and write
      http/synthetic.json (what was made and taken out, so the change can be seen and undone). Run once, on the
      corpus --build-corpus recorded (it refuses a corpus it already ran on); --build-corpus runs it itself.
"""
import argparse
import gzip
import hashlib
import html
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

BACKFILL = ["cortlandreddragons.com/sports/womens-ice-hockey/stats/2026-27/-4-7-williams/boxscore/12167"]
PBP_STALE = [
    "athletics.elmira.edu/sports/womens-ice-hockey/stats/2026-27/wilkes-university/boxscore/14871",
    "ucpioneers.com/sports/womens-ice-hockey/stats/2026-2027/hamilton-college/boxscore/16369",
    "gocolbymules.com/sports/womens-ice-hockey/stats/2026-27/university-of-new-england/boxscore/20401",
    "nicholsathletics.com/sports/womens-ice-hockey/stats/2026-27/salem-state-university/boxscore/12122",
    "bantamsports.com/sports/womens-ice-hockey/stats/2026-27/suffolk-university/boxscore/11087",
    "stkatesathletics.com/sports/womens-ice-hockey/stats/2026-27/university-of-wisconsin-river-falls/boxscore/5182",
]
# one copy of each in the crawl cache (so taking it out loses the game until the crawl reads it again); one went
# to overtime
RECRAWL = [
    "athletics.wesleyan.edu/sports/womens-ice-hockey/stats/2026-27/conn-college/boxscore/27807",
    "bantamsports.com/sports/womens-ice-hockey/stats/2026-27/albertus-magnus-college/boxscore/11083",
    "nazathletics.com/sports/womens-ice-hockey/stats/2026-27/endicott-college/boxscore/10925",
    "ephsports.williams.edu/sports/womens-ice-hockey/stats/2026-27/endicott-college/boxscore/18139",
]
NO_SHOTS = ["athletics.wesleyan.edu/sports/womens-ice-hockey/stats/2026-27/albertus-magnus/boxscore/27808"]
NOT_A_BOX = ["https://camelathletics.com/sports/womens-ice-hockey/stats/2026-27/williams-college/boxscore/8334"]


def agg_url(day):
    """scoreboard.day_games's URL for a day (Eastern midnight to midnight, in UTC)."""
    import scoreboard
    from datetime import date, datetime, timedelta, timezone
    d = date.fromisoformat(day)
    start = datetime(d.year, d.month, d.day, tzinfo=scoreboard.ET).astimezone(timezone.utc)
    import urllib.parse
    return scoreboard.AGG + urllib.parse.urlencode({"livestats": "1",
                                                   "start_date": start.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                                                   "end_date": (start + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S.000Z")})


def row(gid, home, away, utc, link="", division="DIII", sport="whockey"):
    """One games.ashx row, in the shape scoreboard.listed_games reads (test_scoreboard.py's listing())."""
    return {"id": gid, "sport": {"shortname": sport}, "division": {"name": division},
            "home_team": {"name": home}, "away_team": {"name": away},
            "date_info": {"datetime_utc": utc, "time": ""}, "media": {"livestats": link}}


# {day: [(row, what it tests)]}: the replay's schedule records for the day (site/data/scoreboard.json before these
# lists existed) are the games; a row joins one by its teams (or one team and the start or folder)
LISTINGS = {
    "2026-12-03": [
        (row(900301, "Saint Joseph (Conn.)", "Salve Regina", "2026-12-04T00:10:00Z",
             "https://sidearmstats.com/usj/whockey/"),
         "both teams named; the folder from a sidearmstats.com link (the record has none); the record's final"),
        (row(900302, "Utica", "Cortland", "2026-12-04T00:00:00Z", "", sport="mhockey"),
         "men's hockey: not the women's list"),
    ],
    "2026-12-04": [
        (row(900401, "Utica University", "SUNY Cortland", "2026-12-04T21:00:00Z", ""),
         "both teams named by aliases; listed first without a link"),
        (row(900402, "Utica", "Cortland", "2026-12-04T21:00:00Z", "https://ucpioneers.com/sidearmstats/whockey/"),
         "the same game listed by the other school, with a link: the folder comes from data/live-folders.json"),
        (row(900403, "Keene State", "W. Connecticut St.", "2026-12-04T19:00:00Z", ""),
         "one team named (Sidearm's own spelling of the other): joined by the start time; the record names the other"),
        (row(900404, "Stevenson", "Stevenson vs. Arcadia", "2026-12-04T20:00:00Z", "https://sidearmstats.com/stevenson/whockey/"),
         "a neutral-site listing (\"A vs. B\"): the listing's home is the record's away, so the final is turned round"),
        (row(900405, "Plymouth State", "Team USA U18", "2026-12-04T16:00:00Z", ""),
         "a game against a team outside the league the schedule doesn't have: listed on its own, no record"),
        (row(900406, "Cornell", "Colgate", "2026-12-04T23:00:00Z", "", division="DI"),
         "Division I: not the list's"),
    ],
    "2026-12-05": [
        (row(900501, "Elmira", "Buffalo State", "2026-12-05T21:00:00Z", "https://sidearmstats.com/elmira/whockey/"),
         "both teams named, not played yet (no final)"),
        (row(900502, "Keene State", "W. Connecticut St.", "2026-12-05T15:00:00Z", "https://westconnathletics.com/sidearmstats/whockey/"),
         "one team named, its start 2 hours off the record's: joined by the folder (from the link: the record's), "
         "though Sidearm lists Keene at home and the record has Keene away"),
    ],
}

# ---------------------------------------------------------------- a box score page from a converted game
ORD = {1: "1st", 2: "2nd", 3: "3rd"}
DECOMMA = re.compile(r",(?=\S)")          # boxscore.parse writes "Last,First" for "Last, First"


def short(name):
    """'Green, Lorelei' -> 'L. GREEN' (boxscore.parse's stat-line name)."""
    last, _, first = name.partition(",")
    return f"{first.strip()[:1]}. {last.strip().upper()}"


def long_name(abbr):
    """'L. GREEN' -> 'Green, L' for a player the plays never name in full (short() of it gives 'L. GREEN' back)."""
    first, _, last = abbr.partition(". ")
    return f"{last.title()}, {first}"


def esc(s):
    return html.escape(str(s), quote=False)


def td(v, cls="text-center"):
    return f'<td class="{cls}">{esc(v)}</td>'


def render_box(feed, record, source):
    """A Sidearm box score page (the parts boxscore.parse and ratings.parse_box read, in Sidearm's markup) for a
    game boxscore.parse converted once (feed), its ratings record giving the shot totals (record: data0's)."""
    g = feed["Game"]
    home, visitor = g["HomeTeam"]["Name"], g["VisitingTeam"]["Name"]
    name_of = {"HomeTeam": home, "VisitingTeam": visitor}
    code = {"HomeTeam": g["HomeTeam"]["Id"], "VisitingTeam": g["VisitingTeam"]["Id"]}
    side_of = {v: k for k, v in code.items() if v}
    sides = ("VisitingTeam", "HomeTeam")
    plays = [p for p in feed["Plays"] if p["Id"] != "box-end"]

    # players' full names by number, from the plays (the stat lines keep "L. GREEN" only)
    full = {s: {} for s in sides}
    for p in plays:
        for x in [p.get("Player")] + list(p.get("InvolvedPlayers") or []):
            if x and x.get("Team") in full and x.get("UniformNumber"):
                full[x["Team"]].setdefault(x["UniformNumber"], f"{x['LastName']}, {x['FirstName']}")
    goalie_full = {s: [] for s in sides}          # goalies named at "at goalie for", in order
    for p in plays:
        m = re.match(r"(.+?) at goalie for ([A-Z0-9]+)\.", p["Narrative"]) if p["Type"] == "Sub" else None
        if m and m.group(1) != "EMPTY NET" and p.get("Team") in goalie_full:
            n = DECOMMA.sub(", ", m.group(1))
            if n not in goalie_full[p["Team"]]:
                goalie_full[p["Team"]].append(n)

    def pick(side, uni, abbr, goalie=False):
        """The full name for a stat line: the plays' (same number, same short form), else one made from it."""
        cands = ([x for x in goalie_full[side] if short(x) == abbr] if goalie else []) + \
            ([full[side][uni]] if uni in full[side] and short(full[side][uni]) == abbr else [])
        return cands[0] if cands else long_name(abbr)

    # the individual stats tables: the first goalie (boxscore.parse leaves it out of the skater lines) first
    roster, table_rows = {s: {} for s in sides}, {s: [] for s in sides}
    pens = {s: {} for s in sides}
    for p in plays:
        if p["Type"] == "Penalty" and p.get("Player") and p.get("Team") in pens:
            u = p["Player"].get("UniformNumber")
            pens[p["Team"]][u] = pens[p["Team"]].get(u, 0) + 1
    for s in sides:
        groups = feed["Stats"][s]["PlayerGroups"]
        goalies = groups["Goalies"]["Values"]
        skaters = groups["Skaters"]["Values"]
        if goalies:
            gl = goalies[0]
            n = pick(s, gl["Uni"], gl["Name"], goalie=True)
            table_rows[s].append([gl["Uni"], n, "0", "0", "0", "0", "-", "-", "0"])
            roster[s][gl["Uni"]] = n
        for r in skaters:
            n = pick(s, r["Uni"], r["Name"], goalie=any(x["Uni"] == r["Uni"] for x in goalies))
            fw, fl = int(r["FaceoffWon"] or 0), int(r["FaceoffLost"] or 0)
            fo = f"{fw}-{fw + fl}" if fw or fl else "-"
            pim = int(r["PenaltyMins"] or 0)
            pen = f"{pens[s].get(r['Uni'], 1)}-{pim}" if pim else "-"
            table_rows[s].append([r["Uni"], n, r["Goals"], r["Assists"], r["Shots"], r["PlusMinus"].lstrip("+"), fo, pen,
                                  r["BlockShot"]])
            roster[s].setdefault(r["Uni"], n)

    # the play-by-play rows, each at its place in the page (boxscore.parse numbers its plays "box<i>" by row, and
    # skips "penalty complete" rows and the ones it can't read: a gap is one of those)
    goalie_now = {s: None for s in sides}
    uni_of = {s: {v: k for k, v in roster[s].items()} for s in sides}
    rows = {}
    for p in plays:
        i = int(p["Id"][3:])
        nar, per, t, s = p["Narrative"], p["Period"], p["ClockSeconds"], p.get("Team")
        if p["Type"] == "Sub":
            m = re.match(r"(.+?) at goalie for ([A-Z0-9]+)\.", nar)
            who = m.group(1) if m else ""
            goalie_now[s] = None if who == "EMPTY NET" else DECOMMA.sub(", ", who)
            text = DECOMMA.sub(", ", nar)
        elif p["Type"] == "Period":
            m = re.match(r"(Start|End) of power play for ([A-Z0-9]+)\.", nar)
            if m:
                text, s = f"{m.group(1)} power play for {m.group(2)}.", side_of.get(m.group(2))
            elif nar in ("Game START.", "Period START."):
                text = f"Start of {ORD.get(per, 'OT')} period."
            else:
                text = "End of period."
        elif p["Type"] in ("Faceoff", "Shot"):
            text = DECOMMA.sub(", ", nar)
        elif p["Type"] == "Goal":
            pl = p["Player"]
            s = pl["Team"]
            strength = re.search(r"\((EVEN STRENGTH|POWER-PLAY|SHORT-HANDED|EMPTY NET)\)", nar).group(1)
            text = f"GOAL by {name_of[s]} {pl['LastName']}, {pl['FirstName']} ({strength})"
            helpers = [f"{x['LastName']}, {x['FirstName']}" for x in p.get("InvolvedPlayers") or []]
            if helpers:
                text += ", Assist by " + " and ".join(helpers)
            for ab, nums in re.findall(r"On ice for ([A-Z0-9]+): ([\d, ]+)", nar):
                side = side_of.get(ab)
                nums = [x.strip() for x in nums.split(",") if x.strip()]
                gu = uni_of[side].get(goalie_now[side]) if side else None
                if nums and gu and nums[0] == gu:       # boxscore.parse puts the goalie in front
                    nums = nums[1:]
                text += f", On ice for {ab}: " + "; ".join(roster[side].get(x, x) if side else x for x in nums)
            text += ", goal number 1 for season."
        elif p["Type"] == "Penalty":
            m = re.match(r"Penalty on (.+?) ([A-Z0-9]+) for (.+?)\.$", nar)
            what = m.group(3)
            mins = 10 if "MISCONDUCT" in what else 5 if ("MAJOR" in what or "FIGHT" in what) else 2
            text = f"Penalty on {DECOMMA.sub(', ', m.group(1))} {m.group(2)} {mins} minutes for {what.title()}."
            s = s or side_of.get(m.group(2))
        elif p["Type"] == "Timeout":
            text = "Timeout."
        else:
            raise ValueError(f"{source}: a play of a kind this can't write back: {p['Type']}")
        rows[i] = (per, t, text, s or "HomeTeam")
    # the gaps: the rows boxscore.parse couldn't read (feed["Unmatched"], in order), then "penalty complete" rows
    unmatched = list(feed.get("Unmatched") or [])
    top = max(rows) if rows else -1
    for i in range(top + 1):
        if i in rows:
            continue
        nxt = next(rows[j] for j in range(i + 1, top + 1) if j in rows)
        text = unmatched.pop(0) if unmatched else "TEAM penalty complete."
        rows[i] = (nxt[0], nxt[1], text, "HomeTeam")
    for text in unmatched:
        top += 1
        last = rows[top - 1] if top else (1, 0, "", "HomeTeam")
        rows[top] = (last[0], last[1], text, "HomeTeam")

    # the score by period
    n = max(3, int(g.get("Period") or 3))
    labels = [str(k) if k <= 3 else ("OT" if k == 4 else f"OT{k - 3}") for k in range(1, n + 1)]
    per_goals = {s: [0] * n for s in sides}
    for p in plays:
        if p["Type"] == "Goal" and 1 <= p["Period"] <= n:
            per_goals[p["Player"]["Team"]][p["Period"] - 1] += 1
    score = {s: g[s]["Score"] for s in sides}
    winner = "HomeTeam" if score["HomeTeam"] > score["VisitingTeam"] else "VisitingTeam" \
        if score["VisitingTeam"] > score["HomeTeam"] else None

    # goalkeeping: saves + goals against in the Totals row are the shots against (the ratings record's)
    against = {"VisitingTeam": record.get("sh"), "HomeTeam": record.get("sa")}

    out = [f"<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\"><title>Box score (synthetic)</title></head>\n"
           f"<body>\n<!-- SYNTHETIC: made by tools/golden_synth.py from {esc(source)} for the replay golden. Not a page "
           f"any school published. -->\n"]
    mm, dd, yy = g["Date"].split("/") if g.get("Date") else (record["date"][5:7], record["date"][8:10], record["date"][:4])
    out.append(f'<div class="synthetic-dateline">{int(mm)}/{int(dd)}/{yy}</div>\n')
    out.append('<article class="box-score whockey sidearm-responsive">\n')
    out.append(f'<h2 class="hide">{esc(visitor)} (synthetic) -VS- {esc(home)} (synthetic)</h2>\n')
    out.append('<table class="sidearm-table">\n<caption>Team Score By Period</caption>\n<thead><tr><th scope="col">Team</th>'
               + "".join(f'<th scope="col">{x}</th>' for x in labels)
               + '<th scope="col"><span class="show-on-small-only">F</span> <span class="hide-on-small">Total</span></th></tr></thead>\n<tbody>\n')
    for s in sides:
        win = '<span class="boxscore-winner"><span class="sr-only">Winner</span></span> ' if s == winner else ""
        out.append(f'<tr><th scope="row">{win}{esc(name_of[s])}</th>' + "".join(td(x, "") for x in per_goals[s])
                   + f'<td class="emphasize">{score[s]}</td></tr>\n')
    out.append("</tbody>\n</table>\n")
    for s in sides:
        out.append(f'<table class="sidearm-table overall-stats">\n<caption>{esc(name_of[s])} {score[s]}</caption>\n<thead>\n'
                   '<tr><th rowspan="2">Pos</th><th rowspan="2">#</th><th rowspan="2">Player</th><th rowspan="2">G</th>'
                   '<th rowspan="2">A</th><th colspan="1">Shots</th><th rowspan="2">S</th><th rowspan="2">+/-</th>'
                   '<th rowspan="2">FO</th><th rowspan="2">Pen</th><th rowspan="2">BLK</th></tr>\n'
                   '<tr><td>Totals</td></tr>\n</thead>\n<tbody>\n')
        for uni, nm, gl, a, sh, pm, fo, pen, blk in table_rows[s]:
            out.append("<tr>" + td("", "text-center hide-on-medium-down") + td(uni, "text-center hide-on-medium-down")
                       + f'<td scope="row"><span class="jersey-number hide-on-large">{esc(uni)}</span>{esc(nm)}</td>'
                       + "".join(td(x) for x in (gl, a, sh, sh, pm, fo, pen, blk)) + "</tr>\n")
        out.append("</tbody>\n</table>\n")
    for s in sides:
        gls = feed["Stats"][s]["PlayerGroups"]["Goalies"]["Values"]
        out.append(f'<table class="sidearm-table overall-stats centered-caption">\n<caption>{esc(name_of[s])} - Goalkeeping</caption>\n'
                   '<thead><tr><th>#</th><th>Player</th><th>Dec</th><th>Minutes</th><th>GA</th><th>EN</th><th>Totals</th>'
                   '<th>Saves</th></tr></thead>\n<tbody>\n')
        sv = ga = 0
        for x in gls:
            n = pick(s, x["Uni"], x["Name"], goalie=True)
            sv, ga = sv + int(x["Saves"]), ga + int(x["GoalsAllowed"])
            out.append("<tr>" + td(x["Uni"]) + f'<td class="text-left"><span class="jersey-number hide-on-large">{esc(x["Uni"])}</span>'
                       f'{esc(n)}</td>' + "".join(td(v) for v in ("", "", x["GoalsAllowed"], "0", x["Saves"], x["Saves"])) + "</tr>\n")
        total_ga = against[s] - sv if against[s] is not None and against[s] >= sv else ga
        out.append("</tbody>\n<tfoot><tr>" + td("") + '<td class="text-left">Totals</td>'
                   + "".join(td(v) for v in ("", "", total_ga, "0", sv, sv)) + "</tr></tfoot>\n</table>\n")
    periods = sorted({r[0] for r in rows.values()})
    for per in periods:
        cap = f"Period #{per} Plays" if per <= 3 else ("OT Plays" if per == 4 else f"OT #{per - 3} Plays")
        out.append(f'<table class="sidearm-table play-by-play">\n<caption class="hide">{cap}</caption>\n<thead><tr>'
                   f'<th>{esc(code["VisitingTeam"])}</th><th></th><th></th><th></th><th>{esc(code["HomeTeam"])}</th>'
                   '<th>Score</th><th></th><th>Play</th></tr></thead>\n<tbody>\n')
        for i in sorted(rows):
            pr, t, text, s = rows[i]
            if pr != per:
                continue
            line = f"[{t // 60:02d}:{t % 60:02d}] {text}"
            left, right = (line, "") if s == "VisitingTeam" else ("", line)
            out.append(f'<tr><td class="text-right hide-on-medium-down">{esc(left)}</td><td></td><td></td><td></td>'
                       f'<td class="hide-on-medium-down">{esc(right)}</td><td></td><td></td><td>{esc(line)}</td></tr>\n')
        out.append("</tbody>\n</table>\n")
    out.append("</article>\n</body></html>\n")
    return "".join(out)


NOT_A_BOX_PAGE = ("<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\"><title>Box score (synthetic)</title></head>\n"
                  "<body>\n<!-- SYNTHETIC: made by tools/golden_synth.py for the replay golden: a box-score link whose page "
                  "holds no box score (not posted yet). Not a page any school published. -->\n"
                  "<article class=\"box-score whockey sidearm-responsive\"><p>Box score not available.</p></article>\n</body></html>\n")


def roundtrip(page, feed, record):
    """What reading a made page back gives that differs from the game it was made from: [differences] (none
    expected) between boxscore.parse and the feed (Meta left out) and ratings.parse_box and data0's record."""
    import boxscore
    import ratings
    back = boxscore.parse(page, feed["Game"].get("Date") or None)
    want = {k: v for k, v in feed.items() if k != "Meta"}
    diffs = []
    if back != want:
        for k in sorted(set(back) | set(want)):
            if back.get(k) != want.get(k):
                if k == "Plays":
                    a, b = back.get(k) or [], want.get(k) or []
                    n = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
                    diffs.append(f"Plays differ from #{n} ({len(a)} vs {len(b)}): "
                                 f"{json.dumps(a[n] if n < len(a) else None)[:300]} vs {json.dumps(b[n] if n < len(b) else None)[:300]}")
                else:
                    diffs.append(f"{k}: {json.dumps(back.get(k))[:300]} vs {json.dumps(want.get(k))[:300]}")
    r = ratings.parse_box(page)
    keep = {k: v for k, v in record.items() if k != "shots_retried"}
    if keep.get("names"):            # the names are what the page says; home/away their canon as of now (unique_games)
        keep.update(home=ratings.resolve(keep["names"][0]), away=ratings.resolve(keep["names"][1]))
    if r and r.get("names"):
        r.update(home=ratings.resolve(r["names"][0]), away=ratings.resolve(r["names"][1]))
    if r != keep:
        diffs.append(f"parse_box: {r} vs {keep}")
    return diffs


def pbp_name(key):
    return hashlib.sha1(key.encode()).hexdigest()[:16] + ".json"


def slug(url):
    return re.sub(r"[^a-z0-9]+", "-", re.sub(r"^https?://(www\.)?", "", url).lower()).strip("-")[:120]


def apply(fixture, log=print):
    """Make the pages, add them to the corpus, edit data0 (see the top). Returns the synthetic.json it wrote."""
    d = os.path.dirname(os.path.abspath(fixture))
    corpus, data0 = os.path.join(d, "http"), os.path.join(d, "data0")
    marker = os.path.join(corpus, "synthetic.json")
    if os.path.exists(marker):
        raise SystemExit(f"golden_synth: {marker} exists: this corpus already has its synthetic pages")
    with open(os.path.join(corpus, "index.json")) as f:
        index = json.load(f)
    cache_path = os.path.join(data0, "data", "boxscores.json")
    with open(cache_path) as f:
        cache = json.load(f)
    made, pages = {}, {}

    def add(url, body, about):
        rel = f"pages/synth-{slug(url)}{'.json' if url.startswith('https://aggregation') else '.html'}.gz"
        raw = body.encode()
        with open(os.path.join(corpus, rel), "wb") as f:
            f.write(gzip.compress(raw, 9, mtime=0))
        index["responses"][url] = {"file": rel, "synthetic": True, "from": about["from"], "sha256": hashlib.sha256(raw).hexdigest(),
                                   "size": len(raw)}
        made[url] = about

    for key, why in [(k, "BACKFILL") for k in BACKFILL] + [(k, "PBP_STALE") for k in PBP_STALE] + \
            [(k, "RECRAWL") for k in RECRAWL] + [(k, "NO_SHOTS") for k in NO_SHOTS]:
        src = os.path.join(data0, "data", "pbp", pbp_name(key))
        with open(src) as f:
            feed = json.load(f)
        if (feed.get("Meta") or {}).get("key") != key:
            raise SystemExit(f"golden_synth: {src} isn't {key}'s game")
        record = cache["games"][key]
        page = render_box(feed, record, f"data0/data/pbp/{pbp_name(key)}")
        diffs = roundtrip(page, feed, record)
        if diffs:
            raise SystemExit(f"golden_synth: the page made for {key} doesn't read back as the same game:\n  " + "\n  ".join(diffs))
        pages[key] = page
        about = {"for": why, "from": f"data0/data/pbp/{pbp_name(key)}",
                 "read_back": "boxscore.parse gives the same feed; ratings.parse_box the same record"}
        add("https://" + key, page, about)       # pbp.main and the shot retry read "https://" + the crawl's key
        host = key.split("/", 1)[0]
        if any(u.startswith(f"https://www.{host}/") for u in index["responses"]):
            add("https://www." + key, page, about)   # the crawl reads the link as the school's schedule writes it
    for url in NOT_A_BOX:
        add(url, NOT_A_BOX_PAGE, {"for": "NOT_A_BOX", "from": "(none: a page without a box score)"})
    for day, rows in LISTINGS.items():
        body = json.dumps({"data": [r for r, _ in rows]}, indent=1)
        add(agg_url(day), body, {"for": "LISTINGS", "from": "the replay's schedule records for " + day,
                                 "rows": {str(r["id"]): why for r, why in rows}})

    # data0: the RECRAWL games out of the crawl cache and the play-by-play, NO_SHOTS's shots blanked
    taken = {}
    for key in RECRAWL:
        rec = cache["games"].pop(key)
        p = os.path.join(data0, "data", "pbp", pbp_name(key))
        with open(p, "rb") as f:
            sha = hashlib.sha256(f.read()).hexdigest()
        os.remove(p)
        taken[key] = {"record": rec, "pbp": f"data/pbp/{pbp_name(key)}", "pbp_sha256": sha}
    blanked = {}
    for key in NO_SHOTS:
        g = cache["games"][key]
        blanked[key] = {"sh": g.get("sh"), "sa": g.get("sa"), "shots_retried": g.get("shots_retried")}
        g["sh"] = None
        g.pop("shots_retried", None)
    with open(cache_path, "w") as f:
        json.dump(cache, f, indent=1)

    index["synthetic"] = {"about": "pages made by tools/golden_synth.py, not recorded (see http/synthetic.json)",
                          "count": len(made)}
    index["not_recorded"] = [u for u in index.get("not_recorded", []) if u not in made]
    import importlib.util
    spec = importlib.util.spec_from_file_location("golden", os.path.join(HERE, "tools", "golden.py"))
    golden = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(golden)
    index["coverage"] = golden.coverage({u: e for u, e in index["responses"].items() if not e.get("synthetic")},
                                        index["not_recorded"], synthetic=list(made))
    with open(os.path.join(corpus, "index.json"), "w") as f:
        json.dump(index, f, indent=1, sort_keys=True)
    doc = {"about": "tools/golden_synth.py: the pages it made (not recorded from any site) and what it took out of or "
                    "changed in data0, so the replay runs the box-score and game-list readers. See its docstring.",
           "pages": made, "data0_taken_out": taken, "data0_shots_blanked": blanked}
    with open(marker, "w") as f:
        json.dump(doc, f, indent=1, sort_keys=True)
    log(f"golden_synth: {len(made)} synthetic pages in {corpus}; {len(taken)} games taken out of data0's crawl cache and "
        f"play-by-play, {len(blanked)} with shots blanked")
    return doc


def main(argv=None):
    ap = argparse.ArgumentParser(description="Synthetic pages for the replay golden's corpus (see the top of this file).")
    ap.add_argument("--fixture", default=os.path.join(HERE, "fixtures", "golden", "d3w-replay.json"))
    a = ap.parse_args(argv)
    apply(a.fixture)
    return 0


if __name__ == "__main__":
    sys.exit(main())
