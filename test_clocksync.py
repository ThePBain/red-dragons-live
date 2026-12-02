#!/usr/bin/env python3
# Most of this file's code was written by Claude Code (Anthropic) from my requests and decisions. See AI-LOG.md.
"""Synthetic game with the failure modes seen on the real Buffalo State replay:
unreadable frames, clock misreads, intermission countdown labelled as the next period,
a period label left stale into the next period, and the archive dropping a few seconds."""
import random

import clocksync as c


def fake_game(seed):
    random.seed(seed)
    true, shown, t = [], [], 0
    for p in (1, 2, 3):
        r = 1200
        while r > 0:
            for _ in range(40):
                if r <= 0:
                    break
                true.append((t, p, r)); t += 1
                r -= 1 + (3 if random.random() < 0.02 else 0)   # archive skip
            for _ in range(25):
                true.append((t, p, max(r, 0))); t += 1
        true.append((t, p, 0)); t += 1
        if p < 3:
            for q in range(900):                                  # intermission countdown
                shown.append((t, p + 1, 900 - q)); t += 1
    noisy = []
    for s in true:
        if random.random() < 0.15:
            continue
        lab = s[1]
        if s[1] == 3 and s[2] > 1050:                             # stale "2nd" label
            lab = 2
        if random.random() < 0.03:
            s = (s[0], s[1], random.randint(0, 1200))             # misread clock
        noisy.append((s[0], lab, s[2]))
    noisy += shown
    noisy.sort()
    return true, noisy


def test(seed):
    true, noisy = fake_game(seed)
    kept = c.clean(noisy, lambda p: 1200 if p <= 3 else 300)
    truth = {s[0]: s for s in true}
    wrong = [s for s in kept if truth.get(s[0]) != s]
    assert len(wrong) <= 2, wrong[:5]
    cm = c.ClockMap({"samples": kept})
    for t0, p, r in true[::53]:
        first = min(x[0] for x in true if x[1] == p and x[2] <= r)
        assert abs(cm.video_time(p, 1200 - r) - first) <= 3, (p, r)
    return len(kept), len(noisy)


if __name__ == "__main__":
    for seed in range(5):
        print("seed", seed, "kept %d of %d readings" % test(seed))
    print("ok")
