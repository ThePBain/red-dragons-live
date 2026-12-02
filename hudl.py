#!/usr/bin/env python3
# Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
"""Find Cortland women's hockey replays on Hudl vCloud and resolve their video streams.

  python3 hudl.py list            # recent home games with broadcast ids
  python3 hudl.py url 4840978     # HLS stream URLs for one broadcast
"""
import json
import re
import sys
import urllib.request

API = "https://vcloud.blueframetech.com/api/viewer/broadcast"
VMAP = "https://vcloud.hudl.com/api/broadcast/vmap/{id}"
CORTLAND_SITE = 1901
WOMENS_HOCKEY = 4701
UA = {"User-Agent": "rink-tracker/0.1"}


def _get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        return r.read().decode()


def list_games(lst="archived", per_page=30, site=CORTLAND_SITE, section=WOMENS_HOCKEY):
    """lst: 'archived' for replays, 'upcoming_or_streaming' for live/next."""
    d = json.loads(_get(f"{API}?site_id={site}&section_id={section}&list={lst}"
                        f"&page=1&per_page={per_page}&include_durations=true"))
    return [{"id": b["id"], "date": b["date"], "title": b["title"].strip(),
             "status": b["status"], "seconds": int(float(b.get("duration") or 0))}
            for b in d["broadcasts"]]


def streams(broadcast_id):
    """{'270p': url, '540p': url, '720p': url, '1080p': url} plus 'master'."""
    vmap = _get(VMAP.format(id=broadcast_id))
    m = re.search(r"<Content[^>]*>\s*<!\[CDATA\[(.*?)\]\]>", vmap, re.S)
    if not m:
        status = re.search(r'<Broadcast[^>]*status="(\w+)"', vmap)
        raise RuntimeError(f"no stream for {broadcast_id} (status: {status and status.group(1)})")
    master = m.group(1)
    out = {"master": master}
    lines = _get(master).splitlines()
    for i, line in enumerate(lines):
        r = re.search(r"RESOLUTION=\d+x(\d+)", line)
        if r and i + 1 < len(lines):
            out[f"{r.group(1)}p"] = lines[i + 1].strip()
    return out


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "list":
        for g in list_games():
            h, m = divmod(g["seconds"] // 60, 60)
            print(f"{g['id']}  {g['date'][:10]}  {h}h{m:02d}  {g['title']}")
    elif len(sys.argv) == 3 and sys.argv[1] == "url":
        for k, v in streams(sys.argv[2]).items():
            print(f"{k:>6}  {v}")
    else:
        print(__doc__)
