#!/usr/bin/env python3
# Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
"""Piece 2: map every second of a replay to the game clock.

The broadcast's score bug (top-left) shows the period and clock. We grab it once per second,
read it with Apple Vision OCR, throw out misreads, and save a clock map. With the map, any
play-by-play event ("P2, 7:04 elapsed") gets a video timestamp, and any video timestamp gets
a game time.

  python3 clocksync.py 4840978            # build games/4840978/clockmap.json
  python3 clocksync.py 4840978 --check    # also line up the feed's goals and show frames

Broadcast ids come from `python3 hudl.py list`.
"""
import argparse
import bisect
import json
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import feeds
import hudl

HERE = os.path.dirname(os.path.abspath(__file__))
OCR = os.path.join(HERE, "tools", "ocr")
# Score bug at 540p: period bottom-left, clock bottom-right. Measured on Cortland's Hudl feed.
BUG_CROP_540 = "crop=240:90:0:29"
PERIOD_LEN = {1: 1200, 2: 1200, 3: 1200}   # OT length comes from the feed rules (default 5 min)
PERIOD_WORDS = {"1st": 1, "2nd": 2, "3rd": 3, "ot": 4, "1ot": 4, "ot1": 4, "2ot": 5, "ot2": 5,
                "3ot": 6, "ot3": 6}


def game_dir(bid):
    d = os.path.join(HERE, "games", str(bid))
    os.makedirs(d, exist_ok=True)
    return d


# ---------- 1. frames ----------

def locate_bug(url, duration=None, samples=16):
    """Find the score bug: OCR whole 540p frames, look for a period label with a clock to its
    right on the same row. Broadcasts move it (top-left on some games, bottom-left on others).
    Returns an ffmpeg crop with the same geometry as BUG_CROP_540 (period/clock on the bottom row)."""
    import tempfile
    dur = duration or 7200
    with tempfile.TemporaryDirectory() as tmp:
        for i in range(samples):
            t = int(dur * (0.15 + 0.7 * i / max(1, samples - 1)))
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", str(t), "-i", url, "-frames:v", "1",
                            os.path.join(tmp, f"{i:02d}.png")], check=False)
        if not os.path.exists(OCR):
            subprocess.run(["swiftc", "-O", OCR + ".swift", "-o", OCR], check=True)
        res = subprocess.run([OCR, tmp], capture_output=True, text=True).stdout
    hits = []
    for line in res.splitlines():
        row = json.loads(line)
        toks = row["text"]
        for a in toks:
            if a["s"].strip().lower().replace(" ", "") not in PERIOD_WORDS:
                continue
            for b in toks:
                if b is a or parse_clock(b["s"]) is None:
                    continue
                same_row = abs((a["y"] + a["h"] / 2) - (b["y"] + b["h"] / 2)) < 0.02
                right = 0.03 < b["x"] - a["x"] < 0.25
                if same_row and right:
                    hits.append((a["x"] * 960, (a["y"] + a["h"] / 2) * 540))
    if len(hits) < 3:
        return None
    hits.sort()
    px, py = hits[len(hits) // 2]
    x0 = int(max(0, px - 52))
    y0 = int(min(540 - 90, max(0, py - 78)))
    return f"crop=240:90:{x0}:{y0}"


def extract_frames(bid):
    out = os.path.join(game_dir(bid), "bug")
    if os.path.isdir(out) and len(os.listdir(out)) > 100:
        return out
    os.makedirs(out, exist_ok=True)
    url = hudl.streams(bid)["540p"]
    dur = next((g["seconds"] for g in hudl.list_games(per_page=60) if g["id"] == str(bid)), None)
    crop = locate_bug(url, dur) or BUG_CROP_540
    print(f"score bug: {crop}")
    print(f"pulling 1 frame/s of the score bug from {url} (downloads the 540p stream; a few minutes)")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", url,
                    "-vf", f"fps=1,{crop}", "-start_number", "0",
                    os.path.join(out, "%05d.png")], check=True)
    return out


# ---------- 2. OCR ----------

def run_ocr(bid, frames_dir, shards=os.cpu_count() or 4):
    path = os.path.join(game_dir(bid), "ocr.jsonl")
    if os.path.exists(path):
        return path
    if not os.path.exists(OCR):
        subprocess.run(["swiftc", "-O", OCR + ".swift", "-o", OCR], check=True)
    n = len(os.listdir(frames_dir))
    print(f"reading {n} frames with Vision OCR on {shards} cores")

    def shard(k):
        return subprocess.run([OCR, frames_dir, str(k), str(shards)],
                              capture_output=True, text=True, check=True).stdout

    with ThreadPoolExecutor(shards) as ex:
        chunks = list(ex.map(shard, range(shards)))
    with open(path + ".tmp", "w") as f:
        f.write("".join(chunks))
    os.replace(path + ".tmp", path)
    return path


# ---------- 3. parse + clean ----------

def parse_clock(s):
    """'18:33' -> 1113, '35' -> 35, '35.2' -> 35.2 (seconds remaining)"""
    s = s.strip().replace("O", "0").replace("o", "0")
    m = re.fullmatch(r"(\d{1,2}):(\d{2})(?:\.\d)?", s)
    if m and int(m.group(2)) < 60:
        return int(m.group(1)) * 60 + int(m.group(2))
    m = re.fullmatch(r"(\d{1,2})(\.\d)?", s)
    if m and float(s) < 60:
        return float(s)
    return None


def read_samples(ocr_path):
    """[(video_sec, period, remaining_sec)] for frames where both period and clock were read."""
    samples = []
    with open(ocr_path) as f:
        for line in f:
            row = json.loads(line)
            t = int(row["file"].split(".")[0])
            period = rem = None
            for tok in row["text"]:
                if tok["y"] < 0.5:          # top half of the bug is team names and scores
                    continue
                word = tok["s"].strip().lower().replace(" ", "")
                if tok["x"] < 0.5 and word in PERIOD_WORDS:
                    period = PERIOD_WORDS[word]
                elif tok["x"] >= 0.5:
                    rem = parse_clock(tok["s"])
            if period and rem is not None:
                samples.append((t, period, rem))
    samples.sort()
    return samples


def clean(samples, period_len):
    """Keep the longest physically possible chain of clock readings, then label periods.

    Within a period the clock never goes up, and only runs ahead of the video by a little
    (the archive drops a few seconds now and then when the live stream hiccuped). A new
    period starts at full time (the opening faceoff holds the clock there) right after the
    previous one reached ~0:00. Intermission shows a 15:00 countdown, so it can't pass for
    a period. Misreads break these rules and drop out.

    The on-screen period label is NOT trusted for continuity: operators leave "2nd" up well
    into the 3rd. Periods are counted from clock resets; the label only names the first one
    and marks overtime.
    """
    n = len(samples)
    reg, ot = period_len(1), period_len(4)
    best = [0] * n
    prev = [-1] * n
    LOOKBACK = 400            # samples, not seconds
    SKIP_SLACK = 12           # seconds of video the archive may have dropped between samples
    end_best = (0, -1)        # best chain ending at ~0:00 so far
    for i in range(n):
        ti, li, ri = samples[i]
        if ri > reg:
            continue
        best[i] = 1               # a chain may start anywhere (replay can join mid-period)
        opening = ri >= reg - 15 or (li >= 4 and ot - 15 <= ri <= ot)
        if opening and end_best[0] and end_best[0] + 1 > best[i]:
            best[i], prev[i] = end_best[0] + 1, end_best[1]
        for j in range(max(0, i - LOOKBACK), i):
            if best[j] == 0:
                continue
            tj, _, rj = samples[j]
            if 0 <= rj - ri <= (ti - tj) + SKIP_SLACK and best[j] + 1 > best[i]:
                best[i], prev[i] = best[j] + 1, j
        if ri <= 2 and best[i] > end_best[0]:
            end_best = (best[i], i)
    if not n or max(best) == 0:
        return []
    i = max(range(n), key=lambda k: best[k])
    chain = []
    while i != -1:
        chain.append(samples[i])
        i = prev[i]
    chain.reverse()

    # split at resets and name periods
    segments, cur = [], [chain[0]]
    for a, b in zip(chain, chain[1:]):
        if b[2] > a[2]:
            segments.append(cur)
            cur = []
        cur.append(b)
    segments.append(cur)
    labels = [s[1] for s in segments[0]]
    period = max(set(labels), key=labels.count)
    out = []
    for k, seg in enumerate(segments):
        if k:
            period += 1
        out += [(t, period, r) for t, _, r in seg]
    return out


# ---------- 4. the map ----------

class ClockMap:
    def __init__(self, data):
        self.samples = [tuple(s) for s in data["samples"]]
        self.ot_len = data.get("ot_len", 300)
        self.by_period = {}
        for t, p, r in self.samples:
            self.by_period.setdefault(p, []).append((t, r))

    def period_len(self, p):
        return PERIOD_LEN.get(p, self.ot_len)

    def video_time(self, period, elapsed):
        """Video second when the clock reached `elapsed` (feed style: counts up) in `period`."""
        rows = self.by_period.get(period)
        if not rows:
            return None
        target = self.period_len(period) - elapsed
        for k, (t, r) in enumerate(rows):
            if r <= target:
                if not k:
                    return t
                # The clock reached target between the previous sample and this one. Run
                # forward from the previous sample at 1 s per s: events (goals, whistles)
                # stop the clock right at target, so counting back from the later sample
                # would land after a stoppage instead.
                t0, r0 = rows[k - 1]
                return min(t, t0 + (r0 - target))
        return rows[-1][0]

    def game_time(self, video_sec):
        """(period, elapsed) at a video second, or None during intermission/no bug."""
        times = [s[0] for s in self.samples]
        k = bisect.bisect_right(times, video_sec) - 1
        if k < 0:
            return None
        t, p, r = self.samples[k]
        if video_sec - t > 30:
            return None
        nxt = self.samples[k + 1] if k + 1 < len(self.samples) else None
        if nxt and nxt[1] == p and nxt[2] < r:      # clock was running across this gap
            r = max(nxt[2], r - (video_sec - t))
        return p, self.period_len(p) - r


def build(bid):
    gd = game_dir(bid)
    ocr = os.path.join(gd, "ocr.jsonl")
    if not os.path.exists(ocr):
        frames = extract_frames(bid)
        run_ocr(bid, frames)
        n_frames = len(os.listdir(frames))
        shutil.rmtree(frames)            # ~140 MB/game; the OCR results are what we keep
    else:
        n_frames = sum(1 for _ in open(ocr))
    raw = read_samples(ocr)
    ot_len = 300
    feed = feeds.load_feed(bid)
    if feed:
        ot_len = feed["Game"].get("Rules", {}).get("OTMinutes", 5) * 60
    plen = lambda p: PERIOD_LEN.get(p, ot_len)
    kept = clean(raw, plen)
    data = {"broadcast_id": bid, "ot_len": ot_len, "frames": n_frames,
            "readable": len(raw), "kept": len(kept), "samples": kept}
    json.dump(data, open(os.path.join(gd, "clockmap.json"), "w"))
    return data


def fmt(p, elapsed):
    left = int(round(1200 - elapsed if p <= 3 else 300 - elapsed))
    return f"P{p} {left // 60}:{left % 60:02d}"


def hms(sec):
    sec = int(sec)
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def check(bid, data):
    """Find each feed goal in the video, grab the 1080p frame, and read the score before/after."""
    feed = feeds.load_feed(bid)
    if not feed:
        sys.exit(f"--check needs the game's stat sheet: games/{bid}.feed.json or ~/cortland-tracker/feeds/")
    cm = ClockMap(data)
    url = hudl.streams(bid)["1080p"]
    out = os.path.join(game_dir(bid), "check")
    os.makedirs(out, exist_ok=True)
    goals = [p for p in feed["Plays"] if p["Type"] == "Goal"]
    results = []
    for i, g in enumerate(goals):
        t = cm.video_time(g["Period"], g["ClockSeconds"])
        print(f"goal {i + 1}: {fmt(g['Period'], g['ClockSeconds'])} → video {hms(t) if t is not None else '??'}"
              f"  {g['Narrative'][:60]}")
        if t is None:
            continue
        for tag, dt in (("before", -8), ("at", -1), ("after", 45)):
            f = os.path.join(out, f"goal{i + 1}_{tag}.jpg")
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", str(max(t + dt, 0)), "-i", url,
                            "-frames:v", "1", "-q:v", "3", f], check=True)
        results.append((i + 1, t))
    print(f"\nframes in {out}")
    return results


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("broadcast_id")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    data = build(a.broadcast_id)
    s = data["samples"]
    print(f"{data['frames']} frames, {data['readable']} with a readable clock, {data['kept']} kept after cleaning")
    for p in sorted({x[1] for x in s}):
        rows = [x for x in s if x[1] == p]
        print(f"  P{p}: video {hms(rows[0][0])} – {hms(rows[-1][0])}, "
              f"clock {int(rows[0][2]) // 60}:{int(rows[0][2]) % 60:02d} → {int(rows[-1][2]) // 60}:{int(rows[-1][2]) % 60:02d}")
    if a.check:
        check(a.broadcast_id, data)


if __name__ == "__main__":
    main()
