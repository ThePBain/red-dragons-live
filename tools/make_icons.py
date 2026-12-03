#!/usr/bin/env python3
"""App icon and iPhone launch screens: the rink motif from the game card. Navy board, Cortland
red center line, an ice-blue faceoff circle with a red dot. Run with a Python that has Pillow
(the conda base one):  /opt/homebrew/Caskroom/miniconda/base/bin/python tools/make_icons.py"""
import os
from PIL import Image, ImageDraw

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "icons")
NAVY, RED, ICE = (16, 34, 53), (232, 48, 66), (140, 196, 242)


# (width, height) in pixels: 15-16 Pro/Pro Max, 12-14, 16/17 Pro, 17 Pro Max, X/XS/11 Pro, XR/11,
# XS Max/11 Pro Max, 6-8 and SE (2nd/3rd gen), 6-8 Plus, 12/13 mini
LAUNCH = ((1179, 2556), (1290, 2796), (1170, 2532), (1206, 2622), (1320, 2868), (1125, 2436), (828, 1792),
          (1242, 2688), (750, 1334), (1242, 2208), (1080, 2340))


def rink(size, w, h=None, scale=1.0):
    h = h or w
    s = 4                                     # draw large, shrink: smooth edges
    img = Image.new("RGB", (w * s, h * s), NAVY)
    d = ImageDraw.Draw(img)
    cx, cy, u = w * s / 2, h * s / 2, size * s * scale
    d.rectangle([cx - u * 0.045, 0, cx + u * 0.045, h * s], fill=RED)                  # center red line
    r = u * 0.30
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=ICE, width=int(u * 0.05))      # faceoff circle
    rd = u * 0.075
    d.ellipse([cx - rd, cy - rd, cx + rd, cy + rd], fill=RED)                          # faceoff dot
    for side in (-1, 1):                                                               # hash marks
        x = cx + side * r * 0.62
        d.rectangle([x - u * 0.018, cy - r - u * 0.07, x + u * 0.018, cy - r + u * 0.01], fill=ICE)
        d.rectangle([x - u * 0.018, cy + r - u * 0.01, x + u * 0.018, cy + r + u * 0.07], fill=ICE)
    return img.resize((w, h), Image.LANCZOS)


os.makedirs(OUT, exist_ok=True)
for n in (180, 192, 512):
    rink(n, n).save(os.path.join(OUT, f"icon-{n}.png"))
# Android's maskable icon is cropped to a circle (the inner 80%): the motif shrunk to sit inside it
for n in (192, 512):
    rink(n, n, scale=0.72).save(os.path.join(OUT, f"icon-maskable-{n}.png"))
# launch screens for iPhones in use (portrait): the motif, small, centred
for w, h in LAUNCH:
    rink(420, w, h).save(os.path.join(OUT, f"launch-{w}x{h}.png"), optimize=True)
print("icons written to", OUT)
