#!/usr/bin/env python3
"""Stat sheets for games the live feed no longer holds: Sidearm box score pages -> live-feed JSON.

Sidearm's live feed only keeps a school's latest game, but every game's box score page stays
up with the same information (player lines, faceoffs, penalties, power plays, and the full
timestamped play-by-play). This converts a box score page into the live feed's own format,
so everything downstream (feed_stats, tagger, report, odds) reads it unchanged.

  python3 boxscore.py backfill      # every played Cortland game this season -> sheets/
  python3 boxscore.py check         # compare a converted game against its saved live feed
"""
import html
import json
import os
import re
import sys

import feedread
import league
import paths
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SHEETS = os.path.join(HERE, "sheets")
SITE = "https://cortlandreddragons.com"
_L = league.current()               # read once, here
SCHEDULE = SITE + "/sports/" + _L.sidearm_path + "/schedule/{season}"
# the build team's stat sheets (sheets/) are D3 women's tracked data: no other league's process fetches or writes them
SAVES_SHEETS = paths.legacy(_L)
UA = {"User-Agent": "Mozilla/5.0 (Macintosh) rink-tracker/0.1"}


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def cells(row):
    return [clean(c) for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row, re.S)]


def tables(page):
    out = []
    for tb in re.findall(r"<table.*?</table>", page, re.S):
        cap = re.search(r"<caption[^>]*>(.*?)</caption>", tb, re.S)
        out.append((clean(cap.group(1)) if cap else "", [cells(r) for r in re.findall(r"<tr.*?</tr>", tb, re.S)]))
    return out


def mmss(s):
    m, sec = s.split(":")
    return int(m) * 60 + int(sec)


def flip(name):
    """'Green, Lorelei' -> ('Lorelei', 'Green')"""
    last, _, first = name.partition(",")
    return first.strip(), last.strip()


# ---------------------------------------------------------------- one box score

def parse(page, date=None):
    T = tables(page)
    head = re.search(r"<h[23][^>]*>([^<]*-VS-[^<]*)</h[23]>", page)
    m = re.match(r"\s*(.*?)\s*\(.*?\)\s*-VS-\s*(.*?)\s*\(", html.unescape(head.group(1))) if head else None
    visitor, home = (m.group(1), m.group(2)) if m else ("Visitor", "Home")
    score = next(rows for cap, rows in T if cap == "Team Score By Period")
    periods = [h for h in score[0][1:] if h not in ("F Total",)]
    n_periods = len([p for p in periods if p.isdigit() or p.upper().startswith("OT")])
    v_score, h_score = int(score[1][-1]), int(score[2][-1])

    # rosters: number <-> name for both teams, from the individual stats tables
    rosters, lines = {}, {}
    def canon_name(x):
        import ratings
        return ratings.resolve(x)

    def team_table(team, suffix_re):
        """A team's table by caption; captions sometimes name the team differently from the
        page heading ("Wesleyan University" vs "Wesleyan"), so fall back to normalized names."""
        hit = next((rows for cap, rows in T if re.fullmatch(re.escape(team) + suffix_re, cap)), None)
        if hit is None:
            hit = next((rows for cap, rows in T if (m := re.fullmatch(r"(.+?)" + suffix_re, cap))
                        and canon_name(team) is not None and canon_name(m.group(1)) == canon_name(team)), [])
        return hit

    for side, team in (("VisitingTeam", visitor), ("HomeTeam", home)):
        rows = team_table(team, r" \d+")
        rosters[side], lines[side] = {}, []
        for c in rows[2:]:
            if len(c) < 8 or not c[1].isdigit():
                continue
            name = re.sub(r"^\d+\s+", "", c[2])
            rosters[side][name] = c[1]
            lines[side].append({"num": c[1], "name": name, "G": c[3], "A": c[4], "S": c[-5],
                                "pm": c[-4], "FO": c[-3], "Pen": c[-2], "BLK": c[-1]})

    # abbreviations (COR / BUF) from the play-by-play text
    plays_raw = []
    for cap, rows in T:
        mp = re.fullmatch(r"(?:Period #(\d+)|(?:OT|Overtime)\s*#?(\d*)) Plays", cap)
        if not mp:
            continue
        per = int(mp.group(1)) if mp.group(1) else 3 + int(mp.group(2) or 1)
        for c in rows[1:]:
            text = c[-1]
            tm = re.match(r"\[(\d+:\d+)\]\s*(.*)", text)
            if not tm:
                continue
            col = "VisitingTeam" if c[0] else "HomeTeam" if len(c) > 4 and c[4] else None
            body = re.sub(r"\b([A-Z]{2,5}) (?=[.,:;])", r"\1", tm.group(2))   # "WS ." -> "WS."
            plays_raw.append((per, mmss(tm.group(1)), body, col))
    abbr = {}
    for _, _, text, col in plays_raw:
        for a in re.findall(r"\b(?:for|by|on [^,]+, [^ ]+) ([A-Z]{2,5})\b", text):
            if col and col not in abbr:
                abbr[col] = a
    for _, _, text, col in plays_raw:
        mg = re.match(r"(?:\S+, \S+) at goalie for ([A-Z]{2,5})\.", text)
        if mg and col and col not in abbr:
            abbr[col] = mg.group(1)
    side_of = {v: k for k, v in abbr.items()}

    def person(side, name):
        first, last = flip(name)
        return {"Team": side, "FirstName": first, "LastName": last,
                "UniformNumber": rosters.get(side, {}).get(name, ""), "PersonId": ""}

    def find(name):
        for side in ("HomeTeam", "VisitingTeam"):
            if name in rosters[side]:
                return side
        return None

    plays, goalie, unmatched = [], {"HomeTeam": None, "VisitingTeam": None}, []
    attempts = {"HomeTeam": {}, "VisitingTeam": {}}
    ppg, shg = {"HomeTeam": {}, "VisitingTeam": {}}, {"HomeTeam": {}, "VisitingTeam": {}}
    score_now = {"HomeTeam": 0, "VisitingTeam": 0}
    for i, (per, sec, text, col) in enumerate(plays_raw):
        p = {"Player": None, "InvolvedPlayers": [], "Team": None, "Narrative": text, "Id": f"box{i}",
             "Type": None, "Action": None, "Period": per, "ClockSeconds": sec, "Coordinate": None, "Score": None}
        if m := re.match(r"(.+?) at goalie for ([A-Z]+)\.", text):
            side = side_of.get(m.group(2))
            goalie[side] = None if m.group(1) == "EMPTY NET" else m.group(1)
            p.update(Type="Sub", Team=side,
                     Narrative=f"{m.group(1).replace(', ', ',')} at goalie for {m.group(2)}.")
        elif m := re.match(r"Start of (\w+) period", text):
            p.update(Type="Period", Narrative="Period START." if per > 1 else "Game START.")
        elif m := re.match(r"End of (?:(\w+) )?period", text):
            p.update(Type="Period", Narrative="Period END.")
        elif m := re.match(r"(Start|End) power play for ([A-Z]+)", text):
            p.update(Type="Period", Narrative=f"{m.group(1)} of power play for {m.group(2)}.")
        elif m := re.match(r"Faceoff (.+?) vs (.+?) won by ([A-Z]+)", text):
            a, b = m.group(1), m.group(2)
            sa, sb = find(a) or "VisitingTeam", find(b) or "HomeTeam"
            p.update(Type="Faceoff", Player=person(sa, a), InvolvedPlayers=[person(sb, b)],
                     Team=side_of.get(m.group(3)), Narrative=f"Faceoff {a} vs {b} won by {m.group(3)}.")
        elif m := re.match(r"Shot by ([A-Z]+) (.+?) (MISSED|BLOCKED|WIDE|HIGH|SAVED|GOAL|HIT PIPE)\b(.*)", text):
            side = side_of.get(m.group(1))
            shooter = m.group(2)
            inv = []
            if bm := re.search(r"(?:save|BLOCKED by [A-Z]+) ([^,.]+, [^,.]+)", m.group(4)):
                n = bm.group(1)
                inv = [person(find(n) or ("HomeTeam" if side == "VisitingTeam" else "VisitingTeam"), n)]
            attempts[side][shooter] = attempts[side].get(shooter, 0) + 1
            nar = text.replace(", ", ",").replace(",save", ", save").replace(",BLOCKED", ", BLOCKED")
            p.update(Type="Shot", Player=person(side, shooter), InvolvedPlayers=inv, Team=side, Narrative=nar)
        elif m := re.match(rf"(?:EMPTY NET )?GOAL by ({re.escape(home)}|{re.escape(visitor)}) (.+?) \(([^)]*)\)(.*)", text):
            scorer = m.group(2)
            side = find(scorer) or ("HomeTeam" if m.group(1) == home else "VisitingTeam")
            flags = m.group(3)
            strength = next((s for s in ("POWER-PLAY", "SHORT-HANDED", "EMPTY NET", "EVEN STRENGTH")
                             if s in flags), "EVEN STRENGTH")
            rest = m.group(4)
            am = re.search(r"Assist by (.*?), On ice", rest)
            assisters = [x.strip() for x in re.split(r"\s+and\s+", am.group(1)) if x.strip(" ,")] if am else []
            assisters = [a for a in assisters if re.fullmatch(r"[^,]+, [^,]+", a)]
            on_ice = {}
            for oi in re.finditer(r"On ice for ([A-Z]+): (.*?)(?=, On ice for|, goal number|$)", rest):
                s = side_of.get(oi.group(1))
                names = [x.strip() for x in oi.group(2).split(";") if x.strip()]
                nums = [rosters.get(s, {}).get(n, "?") for n in names]
                if goalie.get(s):   # the live feed lists the goalie too
                    nums = [rosters.get(s, {}).get(goalie[s], "?")] + nums
                on_ice[oi.group(1)] = [x for x in nums if x != "?"]
            attempts[side][scorer] = attempts[side].get(scorer, 0) + 1
            if strength == "POWER-PLAY":
                ppg[side][scorer] = ppg[side].get(scorer, 0) + 1
            if strength == "SHORT-HANDED":
                shg[side][scorer] = shg[side].get(scorer, 0) + 1
            score_now[side] += 1
            ab = abbr.get(side, "")
            f, l = flip(scorer)
            nar = f"Goal by {ab} {l},{f} ({strength})"
            if assisters:
                nar += "; Assist by " + " and ".join("{1},{0}".format(*flip(a)) for a in assisters)
            for team_ab, nums in on_ice.items():
                nar += f"; On ice for {team_ab}: {', '.join(nums)}"
            p.update(Type="Goal", Player=person(side, scorer), InvolvedPlayers=[person(side, a) for a in assisters],
                     Narrative=nar + ".", Score=dict(score_now))
        elif m := re.match(r"Penalty on (.+?) ([A-Z]+) (\d+) minutes? for (.+?)\.", text):
            if "TEAM" in m.group(1) and "faceoff" in m.group(4).lower():
                continue   # faceoff violation: the live feed logs it as a faceoff, and nobody serves time
            side = side_of.get(m.group(2))
            p.update(Type="Penalty", Player=person(side, m.group(1)), Team=side,
                     Narrative=f"Penalty on {m.group(1).replace(', ', ',')} {m.group(2)} for {m.group(4).upper()}.")
        elif re.match(r"Timeout", text):
            p.update(Type="Timeout", Narrative="TIMEOUT.")
        else:
            if not re.search(r"penalty complete", text):
                unmatched.append(text)
            continue     # "penalty complete" and similar
        plays.append(p)
    if plays and plays[-1]["Type"] == "Period" and plays[-1]["Narrative"] == "Period END.":
        plays.append(dict(plays[-1], Id="box-end", Narrative="Game END."))

    def skater_rows(side):
        out = []
        for ln in lines[side]:
            if ln["name"] == goalie_names.get(side):
                continue
            # box score faceoffs are "won-taken"
            fo = ln["FO"].split("-") if "-" in ln["FO"] and ln["FO"] != "-" else ["0", "0"]
            fo = [fo[0], str(int(fo[1]) - int(fo[0]))]
            pen = ln["Pen"].split("-") if ln["Pen"] != "-" else ["0", "0"]
            first, last = flip(ln["name"])
            out.append({"Uni": ln["num"], "Name": f"{first[:1]}. {last.upper()}", "Position": "",
                        "Goals": ln["G"], "Assists": ln["A"], "Points": str(int(ln["G"]) + int(ln["A"])),
                        "ShotAttempts": str(attempts[side].get(ln["name"], 0)), "Shots": ln["S"],
                        "PowerPlayGoals": str(ppg[side].get(ln["name"], 0)),
                        "ShorthandedGoals": str(shg[side].get(ln["name"], 0)),
                        "FaceoffWon": fo[0], "FaceoffLost": fo[1], "BlockShot": ln["BLK"],
                        "PlusMinus": (f"+{ln['pm']}" if ln["pm"].isdigit() and ln["pm"] != "0" else ln["pm"]),
                        "PenaltyMins": pen[1] if len(pen) > 1 else "0", "PersonId": ""})
        return out

    goalie_names, goalie_rows = {}, {}
    for side, team in (("VisitingTeam", visitor), ("HomeTeam", home)):
        rows = team_table(team, r" - Goalkeeping")
        goalie_rows[side] = []
        for c in rows[1:]:
            if not c[0].isdigit():
                continue
            name = re.sub(r"^\d+\s+", "", c[1])
            goalie_names.setdefault(side, name)
            saves, ga = int(c[-1]), int(c[4])
            goalie_rows[side].append({"Uni": c[0], "Name": "{0}. {1}".format(flip(name)[0][:1], flip(name)[1].upper()),
                                      "Position": "", "Saves": str(saves), "GoalsAllowed": str(ga),
                                      "SavePercentage": f"{saves / (saves + ga):.3f}".lstrip("0") if saves + ga else ".000",
                                      "PersonId": ""})

    def team(side, name, sc):
        return {"Id": abbr.get(side, ""), "Name": name, "Score": sc, "Url": ""}

    return repair_ids({
        "Game": {"Type": "boxscore", "Date": date or "", "IsComplete": True, "HasStarted": True,
                 "Period": n_periods, "ClockSeconds": 1200,
                 "Rules": {"PeriodMinutes": 20, "OTMinutes": 5, "ClockDirection": "Up"},
                 "HomeTeam": team("HomeTeam", home, h_score), "VisitingTeam": team("VisitingTeam", visitor, v_score)},
        "Stats": {side: {"PlayerGroups": {
            "Skaters": {"Title": "Skaters", "Values": skater_rows(side)},
            "Goalies": {"Title": "Goalies", "Values": goalie_rows[side]}}} for side in ("HomeTeam", "VisitingTeam")},
        "Plays": plays,
        "Unmatched": unmatched,
    })


def repair_ids(feed):
    """Make each team's Id the code its play-by-play uses ("MIDDLEBU", "WORCESTE"...). Box scores
    abbreviate teams freely, and a guess from the text can pick up a word from a penalty name
    ("CROSS" checking), which loses that team's power plays. The codes in "power play for X" and
    "at goalie for X" lines are the real ones; each is matched to a side by the players named with it."""
    plays = feed.get("Plays") or []
    text = [p.get("Narrative") or "" for p in plays]
    codes = set()
    for t in text:
        codes.update(re.findall(r"(?:power play for|at goalie for) ([A-Z][A-Z0-9]{0,11})\b", t))
    g = feed["Game"]
    sides = ("HomeTeam", "VisitingTeam")
    if g["HomeTeam"].get("Id") and g["HomeTeam"].get("Id") == g["VisitingTeam"].get("Id"):
        for s in sides:                       # one code on both teams can't be right: work both out again
            g[s]["Id"] = ""
    if not codes or all(g[s].get("Id") in codes for s in sides):
        return feed
    names = {}            # every word of every player's name, per side ("C. JOHNSON", ". CHRISTMAS JOHNSON")
    for s in sides:
        groups = feed["Stats"][s]["PlayerGroups"]
        names[s] = {w for grp in ("Skaters", "Goalies") for r in groups[grp]["Values"]
                    for w in re.split(r"[\s.,]+", (r.get("Name") or "").upper()) if len(w) > 2}
    votes = {c: {s: 0 for s in sides} for c in codes}
    for t in text:
        for name, code in re.findall(r"Penalty on (.+?) ([A-Z][A-Z0-9]{0,11}) for", t) + \
                [(m[0], m[1]) for m in re.findall(r"^(.+?) at goalie for ([A-Z][A-Z0-9]{0,11})\.", t)]:
            if code not in votes:
                continue
            n = [w for w in re.split(r"[\s.,]+", name.upper()) if len(w) > 2]
            for s in sides:
                if any(w in names[s] for w in n):
                    votes[code][s] += 1
    for c, v in sorted(votes.items(), key=lambda cv: -max(cv[1].values())):
        best = max(sides, key=v.get)
        other = sides[1] if best == sides[0] else sides[0]
        if v[best] > v[other] and g[best].get("Id") not in codes and g[other].get("Id") != c:
            g[best]["Id"] = c
    # codes that are just a school's initial ("N" for Nazareth): match by the name's first letter
    for s in sides:
        if g[s].get("Id") in codes:
            continue
        first = re.sub(r"^[#\s\d/]*(?:university of |college of |the )?", "", (g[s].get("Name") or "").lower())[:1].upper()
        other = sides[1] if s == sides[0] else sides[0]
        if first and first in codes and g[other].get("Id") != first:
            other_first = re.sub(r"^[#\s\d/]*(?:university of |college of |the )?", "", (g[other].get("Name") or "").lower())[:1].upper()
            if other_first != first:
                g[s]["Id"] = first
    # one code left over and one side without a real code: they go together
    left = codes - {g[s].get("Id") for s in sides}
    loose = [s for s in sides if g[s].get("Id") not in codes]
    if len(left) == 1 and len(loose) == 1:
        g[loose[0]]["Id"] = left.pop()
    return feed


# ---------------------------------------------------------------- the season

def schedule(season=None):
    import ratings as _r
    season = season or _r.SEASON
    """Played games with box scores: [{id, date, opponent, home, url}]"""
    page = get(SCHEDULE.format(season=season))
    games = []
    for li in re.findall(r'<li[^>]*class="[^"]*sidearm-schedule-game [^"]*"[^>]*>.*?</li>\s*(?=<li|</ul>)', page, re.S):
        box = re.search(r'href="([^"]*/boxscore/(\d+))"', li)
        if not box:
            continue
        date = re.search(r'sidearm-schedule-game-opponent-date[^>]*>\s*<span[^>]*>([^<]+)<', li)
        opp = re.search(r'sidearm-schedule-game-opponent-name[^>]*>(?:\s*<a[^>]*>)?\s*([^<]+)', li)
        away = "sidearm-schedule-away-game" in li
        games.append({"id": box.group(2), "date_text": clean(date.group(1)) if date else "",
                      "opponent": clean(opp.group(1)) if opp else "", "home": not away,
                      "url": SITE + html.unescape(box.group(1))})
    return games


def backfill(refresh_days=None):
    """Save every played game's sheet. With refresh_days, skip games already saved unless
    they're that recent (scorers fix box scores for a day or two after a game). D3 women's only (SAVES_SHEETS)."""
    if not SAVES_SHEETS:
        raise RuntimeError(f"boxscore backfill saves the build team's stat sheets ({league.DEFAULT} only), not {_L.id}'s")
    os.makedirs(SHEETS, exist_ok=True)
    games = schedule()
    have = {f[:10] for f in os.listdir(SHEETS)}
    saved = []
    for g in games:
        if refresh_days is not None:
            from datetime import date, datetime
            try:
                d = datetime.strptime(g["date_text"].split(" (")[0] + f" {date.today().year}", "%b %d %Y").date()
                if d > date.today():
                    d = d.replace(year=d.year - 1)
            except ValueError:
                d = None
            if d and d.isoformat() in have and (date.today() - d).days > refresh_days:
                continue
        page = get(g["url"])
        dm = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", page)
        feed = parse(page, dm.group(1) if dm else "")
        opp = re.sub(r"^#[\d/]+\s*", "", g["opponent"]) or "game"
        path = os.path.join(SHEETS, f"{feedread.date_of(feed)}-{re.sub(r'[^a-z0-9]+', '-', opp.lower()).strip('-')}.json")
        with open(path + ".tmp", "w") as f:
            json.dump(feed, f, indent=1)
        os.replace(path + ".tmp", path)
        gm = feed["Game"]
        saved.append(path)
        print(f"{feedread.date_of(feed)}  {gm['VisitingTeam']['Name']} {gm['VisitingTeam']['Score']} @ "
              f"{gm['HomeTeam']['Name']} {gm['HomeTeam']['Score']}  {len(feed['Plays'])} plays -> {os.path.basename(path)}")
    return saved


def check(box_path, feed_path):
    """Compare a converted box score with the live feed of the same game."""
    a, b = json.load(open(box_path)), json.load(open(feed_path))
    problems = 0
    for side in ("HomeTeam", "VisitingTeam"):
        fa = {r["Uni"]: r for r in a["Stats"][side]["PlayerGroups"]["Skaters"]["Values"]}
        for r in b["Stats"][side]["PlayerGroups"]["Skaters"]["Values"]:
            x = fa.get(r["Uni"])
            if not x:
                if any(str(r[k]).lstrip("+") not in ("0", "") for k in ("Goals", "Assists", "Shots", "ShotAttempts", "PlusMinus")):
                    print(f"{side} #{r['Uni']} missing"); problems += 1
                continue
            for k in ("Goals", "Assists", "Shots", "ShotAttempts", "PlusMinus", "FaceoffWon", "FaceoffLost",
                      "PenaltyMins", "BlockShot", "PowerPlayGoals"):
                if str(x[k]).lstrip("+") != str(r[k]).lstrip("+"):
                    print(f"{side} #{r['Uni']} {k}: box {x[k]} feed {r[k]}"); problems += 1
    from collections import Counter
    ca = Counter(p["Type"] for p in a["Plays"]); cb = Counter(p["Type"] for p in b["Plays"])
    for t in ("Goal", "Shot", "Penalty", "Faceoff"):
        if ca[t] != cb[t]:
            print(f"{t} plays: box {ca[t]} feed {cb[t]}"); problems += 1
    ga = [(p["Period"], p["ClockSeconds"], sorted(re.findall(r"On ice for \w+: ([\d, ]+)", p["Narrative"])))
          for p in a["Plays"] if p["Type"] == "Goal"]
    gb = [(p["Period"], p["ClockSeconds"], sorted(re.findall(r"On ice for \w+: ([\d, ]+)", p["Narrative"])))
          for p in b["Plays"] if p["Type"] == "Goal"]
    for x, y in zip(ga, gb):
        sx = [sorted(s.replace(" ", "").split(",")) for s in x[2]]
        sy = [sorted(s.replace(" ", "").split(",")) for s in y[2]]
        if x[:2] != y[:2] or sorted(sx) != sorted(sy):
            print("goal differs:", x, "|", y); problems += 1
    print("match" if not problems else f"{problems} differences")
    return problems


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "backfill":
        if not SAVES_SHEETS:
            sys.exit(f"boxscore backfill saves the build team's stat sheets ({league.DEFAULT} only), not {_L.id}'s")
        backfill()
    elif cmd == "check":
        check(sys.argv[2], sys.argv[3])
    else:
        print(__doc__)
