#!/usr/bin/env python3
"""Piece 6: read jersey numbers off detected players (EasyOCR) and tag jersey colour / on-ice.

Runs in its own environment (PyTorch + EasyOCR):
  /opt/homebrew/Caskroom/miniconda/base/envs/rink/bin/python players.py eval
      score number reading on games/4840978/eval (frames just before each goal, where the
      stat sheet lists everyone on the ice)

Detection (boxes) comes from tools/players (Apple Vision, tiled).
"""
import json
import os
import re
import subprocess
import sys

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
DETECT = os.path.join(HERE, "tools", "players")
_reader = None


def reader():
    global _reader
    if _reader is None:
        import easyocr
        _reader = easyocr.Reader(["en"], gpu=True, verbose=False)
    return _reader


def detect(frames_dir, shards=4):
    """Run the Swift detector (sharded) -> {file: [boxes]}."""
    procs = [subprocess.Popen([DETECT, frames_dir, str(k), str(shards)], stdout=subprocess.PIPE, text=True)
             for k in range(shards)]
    out = {}
    for p in procs:
        for line in p.stdout:
            row = json.loads(line)
            out[row["file"]] = row["people"]
        p.wait()
    return out


def features(img, box):
    """Torso colour and whether there's ice under the skates."""
    a = np.asarray(img)
    H, W = a.shape[:2]
    x, y, w, h = box["x"], box["y"], box["w"], box["h"]
    torso = a[max(0, y + h // 5): y + h // 2, max(0, x + w // 4): x + 3 * w // 4].reshape(-1, 3).astype(int)
    below = a[min(H, y + h): min(H, y + h + max(6, h // 8)), max(0, x - w // 4): min(W, x + w + w // 4)].reshape(-1, 3).astype(int)

    def share(px, cond):
        return float(cond(px).mean()) if len(px) else 0.0
    mn, mx = (lambda p: p.min(1)), (lambda p: p.max(1))
    white = share(torso, lambda p: (mn(p) > 160) & (mx(p) - mn(p) < 45))
    orange = share(torso, lambda p: (p[:, 0] > 150) & (p[:, 0] - p[:, 2] > 80) & (p[:, 1] > 60))
    red = share(torso, lambda p: (p[:, 0] > 120) & (p[:, 0] - p[:, 1] > 70) & (p[:, 1] < 90))
    dark = share(torso, lambda p: mx(p) < 70)
    ice = share(below, lambda p: (mn(p) > 140) & (mx(p) - mn(p) < 50))
    rgb = torso.mean(0).round().astype(int).tolist() if len(torso) else [0, 0, 0]
    return {"rgb": rgb, "white": round(white, 2), "orange": round(orange, 2), "red": round(red, 2),
            "dark": round(dark, 2), "ice": round(ice, 2)}


def read_number(img, box):
    """Best 1-2 digit read on the player's back/front, or None. Crops the jersey and upscales."""
    x, y, w, h = box["x"], box["y"], box["w"], box["h"]
    crop = img.crop((max(0, x - w // 10), max(0, y + int(h * 0.1)), x + w + w // 10, y + int(h * 0.6)))
    scale = max(1.0, 160 / max(1, crop.height))
    if scale > 1:
        crop = crop.resize((int(crop.width * scale), int(crop.height * scale)), Image.LANCZOS)
    best = None
    for _, text, conf in reader().readtext(np.asarray(crop), allowlist="0123456789", detail=1):
        t = re.sub(r"\D", "", text)
        if 1 <= len(t) <= 2 and t != "0" and (best is None or conf > best[1]):
            best = (t.lstrip("0") or t, float(conf))
    return best


def analyse(frames_dir, boxes_by_file):
    rows = []
    for f in sorted(boxes_by_file):
        img = Image.open(os.path.join(frames_dir, f)).convert("RGB")
        people = []
        for b in boxes_by_file[f]:
            p = dict(b, **features(img, b))
            num = read_number(img, b)
            if num:
                p["num"], p["conf"] = round_num(num)
            people.append(p)
        rows.append({"file": f, "people": people})
    return rows


def round_num(n):
    return n[0], round(n[1], 2)


# ---------------- evaluation against the stat sheet ----------------

def on_ice_lists(feed):
    goals = []
    for p in feed["Plays"]:
        if p["Type"] != "Goal":
            continue
        teams = {m.group(1): set(x.strip() for x in m.group(2).split(","))
                 for m in re.finditer(r"On ice for (\w+): ([\d, ]+)", p["Narrative"])}
        goals.append(teams)
    return goals


def cmd_eval():
    bid = "4840978"
    frames = os.path.join(HERE, "games", bid, "eval")
    feed = json.load(open(os.path.join(HERE, "games", f"{bid}.feed.json")))
    truth = on_ice_lists(feed)
    rows = analyse(frames, detect(frames))
    json.dump(rows, open(os.path.join(HERE, "games", bid, "eval-players.json"), "w"))
    reads = right = 0
    seen_per_goal = []
    for gi, teams in enumerate(truth, 1):
        allnums = set().union(*teams.values())
        seen = set()
        for r in rows:
            if not r["file"].startswith(f"g{gi}_"):
                continue
            for p in r["people"]:
                if "num" in p:
                    reads += 1
                    ok = p["num"] in allnums
                    right += ok
                    if ok:
                        seen.add(p["num"])
        seen_per_goal.append((len(seen), len(allnums)))
        print(f"goal {gi}: on ice {sorted(allnums, key=int)}  read correctly: {sorted(seen, key=int)}")
    people = sum(len(r["people"]) for r in rows)
    print(f"\n{people} player boxes, {reads} numbers read ({reads / max(1, people):.0%} of boxes), "
          f"{right} of them on the ice list ({right / max(1, reads):.0%})")
    print("distinct on-ice players seen per 10 s window:", ", ".join(f"{a}/{b}" for a, b in seen_per_goal))


if __name__ == "__main__":
    if sys.argv[1:] == ["eval"]:
        cmd_eval()
    else:
        print(__doc__)
