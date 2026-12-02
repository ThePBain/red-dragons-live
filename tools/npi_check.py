#!/usr/bin/env python3
# Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
"""Compare our NPI with the NCAA's official table, once it's published (usually from February).

Save the official table as text, one team per line with its NPI value anywhere on the line, e.g.
copied from the NCAA's rankings page:   "1  Middlebury  NESCAC  64.867"
  python3 tools/npi_check.py official.txt [YYYY-MM-DD games through]
"""
import re
import sys
import os

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import ncaa      # noqa: E402
import ratings   # noqa: E402


def main(path, through=None):
    official = {}
    for line in open(path):
        m = re.search(r"(\d{2}\.\d{1,3})\s*$", line.strip()) or re.search(r"\b(\d{2}\.\d{2,3})\b", line)
        if not m:
            continue
        name = re.sub(r"^\s*\d+\s+|\s+\d{2}\.\d+.*$", "", line).strip()
        team = ratings.canon(re.sub(r"\s{2,}.*$", "", name))
        if team in ncaa.CONF:
            official[team] = float(m.group(1))
    played, _ = ncaa.season_games(ratings.SEASON)
    if through:
        played = [g for g in played if g["date"] <= through]
    ours = ncaa.npi(played)
    rows = sorted(((t, ours.get(t), v) for t, v in official.items() if t in ours), key=lambda r: -r[2])
    if not rows:
        print("no teams matched; check the file format")
        return
    err = [o - v for _, o, v in rows]
    print(f"{len(rows)} teams matched · mean difference {sum(err) / len(err):+.2f} · mean absolute {sum(map(abs, err)) / len(err):.2f}")
    rank_o = {t: i for i, (t, _, _) in enumerate(sorted(rows, key=lambda r: -r[1]))}
    for i, (t, o, v) in enumerate(rows[:25]):
        print(f"  {i + 1:2d} {t:24s} official {v:6.2f}  ours {o:6.2f} ({o - v:+.2f})  our rank {rank_o[t] + 1}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
