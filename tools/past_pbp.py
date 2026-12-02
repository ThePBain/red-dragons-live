#!/usr/bin/env python3
# Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
"""Full play-by-play for every game of a past season (from tools/past_season.py's box scores),
for honest tests of the LIVE model.  python3 tools/past_pbp.py 2025-26  ->  data/pbp-2025-26/*.json
Resumable: games already converted are skipped."""
import hashlib
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import boxscore  # noqa: E402


def main(season):
    src = json.load(open(os.path.join(HERE, "data", f"boxscores-{season}.json")))
    out = os.path.join(HERE, "data", f"pbp-{season}")
    os.makedirs(out, exist_ok=True)
    done = fail = 0
    for url, g in src["games"].items():
        path = os.path.join(out, hashlib.sha1(url.encode()).hexdigest()[:16] + ".json")
        if os.path.exists(path):
            continue
        try:
            page = boxscore.get(url)
            y, m, d = g["date"].split("-")
            feed = boxscore.parse(page, f"{int(m)}/{int(d)}/{y}")
            feed["Meta"] = {"url": url, "date": g["date"], "home": g["home"], "away": g["away"],
                            "neutral": g.get("neutral", False), "post": g.get("post", False)}
            with open(path, "w") as f:
                json.dump(feed, f, separators=(",", ":"))
            done += 1
        except Exception as e:
            fail += 1
            print(f"  {url}: {e}", file=sys.stderr)
        time.sleep(0.5)
        if done and done % 50 == 0:
            print(f"  {done} converted", flush=True)
    print(f"{done} converted, {fail} failed, {len(os.listdir(out))} in {out}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "2025-26")
