#!/usr/bin/env python3
"""App icons, the notification badge, the favicon and the iPhone launch screens, all drawn from logo A
("split tide", design/logo-a.svg): a disc split by one S-shaped wave into two shapes with a gap.

The geometry is read from design/logo-a.svg itself (its clip circle and its two paths, which the logo
tests keep to absolute M/L/C/Z commands), and the colors from design/tokens.json at run time, so the
icons follow both files on a rerun:
  background  color.light.board            (the deep-water board, also the manifest theme_color)
  top half    color.light.on-board         (the path with class "ink")
  tide half   color.light.accent-on-board  (the path with class "tide")

Writes into web/icons (same file names the manifest, the page and the service worker already use):
  icon-180.png, icon-192.png, icon-512.png      opaque square, board color to the edges (iOS rounds it)
  icon-maskable-192.png, icon-maskable-512.png  the disc inside Android's safe zone (the middle 80%
                                                circle), background full-bleed
  launch-WxH.png (11 sizes)                     board color, the mark centered at about 22% of the
                                                width, no text (the public name isn't final)
  badge-96.png                                  Android's notification badge: a white mark on a fully
                                                transparent square (Android uses only the alpha)
and web/favicon.svg: the mark on a board-colored rounded square, self-contained (no external refs).

Every raster is drawn at 4x and shrunk with LANCZOS for clean edges. Same inputs give the same bytes.

Needs Pillow. Last run with conda's base Python (3.13, Pillow 12.3); the Mac's python3 and
/usr/bin/python3 don't have Pillow. Run it with any Python that does:
  <python-with-Pillow> tools/make_icons.py            write web/icons/* and web/favicon.svg
  <python-with-Pillow> tools/make_icons.py --out DIR  write them under DIR instead (DIR/icons, DIR/favicon.svg)
test_icons.py checks the results with the standard library only.
"""
import argparse
import json
import os
import re
import sys
import xml.etree.ElementTree as ET

try:
    from PIL import Image, ImageChops, ImageDraw
except ImportError:  # a clear message, not a traceback: the tool only needs a Python that has Pillow
    sys.exit(f"tools/make_icons.py needs Pillow, and this Python ({sys.executable}) doesn't have it. "
             "Run it with a Python that does (conda's base python has it), or pip install Pillow.")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGO = os.path.join(ROOT, "design", "logo-a.svg")
TOKENS = os.path.join(ROOT, "design", "tokens.json")
WEB = os.path.join(ROOT, "web")
SVG = "{http://www.w3.org/2000/svg}"

SS = 4                 # supersampling factor
CURVE_STEPS = 48       # line segments per Bezier curve when flattening (smooth at 512 px x 4)

APPLE_ANY = (180, 192, 512)
MASKABLE = (192, 512)
BADGE = 96
# How big the logo's 64-unit box is, as a share of the image's width
ANY_BOX = 0.80         # the disc (60 of the 64 units) then covers 75% of the square
MASKABLE_BOX = 0.68    # disc diameter 0.64 of the square, well inside the 0.80 safe circle
LAUNCH_BOX = 0.22
BADGE_BOX = 0.94       # Android pads the badge itself; the disc covers about 88%

# (width, height) in pixels: 15-16 Pro/Pro Max, 12-14, 16/17 Pro, 17 Pro Max, X/XS/11 Pro, XR/11,
# XS Max/11 Pro Max, 6-8 and SE (2nd/3rd gen), 6-8 Plus, 12/13 mini
LAUNCH = ((1179, 2556), (1290, 2796), (1170, 2532), (1206, 2622), (1320, 2868), (1125, 2436), (828, 1792),
          (1242, 2688), (750, 1334), (1242, 2208), (1080, 2340))


# ---- reading the sources ---------------------------------------------------------------------------------

def load_colors(path=TOKENS):
    with open(path, encoding="utf-8") as f:
        light = json.load(f)["color"]["light"]
    return {"board": light["board"], "ink": light["on-board"], "tide": light["accent-on-board"]}


def load_logo(path=LOGO):
    """{'disc': (cx, cy, r), 'ink': d, 'tide': d}: the clip circle and the two halves' path data."""
    root = ET.parse(path).getroot()
    circles = list(root.iter(SVG + "circle"))
    if len(circles) != 1:
        raise ValueError(f"{path}: expected one clip circle, found {len(circles)}")
    c = circles[0]
    out = {"disc": tuple(float(c.get(k)) for k in ("cx", "cy", "r"))}
    for el in root.iter(SVG + "path"):
        out[el.get("class")] = el.get("d")
    for part in ("ink", "tide"):
        if part not in out:
            raise ValueError(f"{path}: no path with class {part!r}")
    return out


def rgb(hexcolor):
    h = hexcolor.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def flatten(d):
    """Absolute M/L/C/Z path data -> one polygon (list of (x, y)), Bezier curves cut into short lines."""
    tokens = re.findall(r"[MLCZ]|-?\d*\.?\d+", d)
    pts, i, cmd = [], 0, None
    while i < len(tokens):
        t = tokens[i]
        if t in ("M", "L", "C", "Z"):
            cmd, i = t, i + 1
            continue
        args = [float(x) for x in tokens[i:i + (6 if cmd == "C" else 2)]]
        if cmd in ("M", "L"):
            pts.append((args[0], args[1]))
            i += 2
        elif cmd == "C":
            x1, y1, x2, y2, x3, y3 = args
            x0, y0 = pts[-1]
            for k in range(1, CURVE_STEPS + 1):
                s = k / CURVE_STEPS
                a, b, c, e = (1 - s) ** 3, 3 * (1 - s) ** 2 * s, 3 * (1 - s) * s ** 2, s ** 3
                pts.append((a * x0 + b * x1 + c * x2 + e * x3, a * y0 + b * y1 + c * y2 + e * y3))
            i += 6
        else:
            raise ValueError(f"unsupported path data in {d!r}")
    return pts


# ---- drawing ---------------------------------------------------------------------------------------------

def masks(logo, side):
    """The two halves as 'L' masks of side x side pixels (the logo's 64-unit box), drawn at SS x and shrunk."""
    big = side * SS
    k = big / 64.0
    disc = Image.new("L", (big, big), 0)
    cx, cy, r = logo["disc"]
    ImageDraw.Draw(disc).ellipse([(cx - r) * k, (cy - r) * k, (cx + r) * k, (cy + r) * k], fill=255)
    out = {}
    for part in ("ink", "tide"):
        m = Image.new("L", (big, big), 0)
        ImageDraw.Draw(m).polygon([(x * k, y * k) for x, y in flatten(logo[part])], fill=255)
        out[part] = ImageChops.multiply(m, disc).resize((side, side), Image.LANCZOS)
    return out


def mark_tile(logo, colors, side):
    """The mark on the board color, side x side, RGB."""
    m = masks(logo, side)
    tile = Image.new("RGB", (side, side), rgb(colors["board"]))
    for part in ("ink", "tide"):
        tile.paste(rgb(colors[part]), (0, 0, side, side), m[part])
    return tile


def on_board(logo, colors, w, h, box):
    """A w x h image in the board color with the mark centered, its 64-unit box `box` of the width."""
    img = Image.new("RGB", (w, h), rgb(colors["board"]))
    side = round(w * box)
    img.paste(mark_tile(logo, colors, side), ((w - side) // 2, (h - side) // 2))
    return img


def badge(logo, size):
    """White on fully transparent: every pixel is white, only the alpha (the two halves) varies."""
    side = round(size * BADGE_BOX)
    m = masks(logo, side)
    alpha = Image.new("L", (size, size), 0)
    alpha.paste(ImageChops.add(m["ink"], m["tide"]), ((size - side) // 2, (size - side) // 2))
    img = Image.new("RGBA", (size, size), (255, 255, 255, 0))
    img.putalpha(alpha)
    return img


def favicon(logo, colors):
    """logo A on a board-colored rounded square, as one self-contained SVG."""
    cx, cy, r = logo["disc"]
    return "\n".join([
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">',
        "  <!-- GENERATED by tools/make_icons.py from design/logo-a.svg and design/tokens.json -->",
        f'  <rect width="64" height="64" rx="14" fill="{colors["board"]}"/>',
        f'  <clipPath id="disc"><circle cx="{cx:g}" cy="{cy:g}" r="{r:g}"/></clipPath>',
        # 0.8 scale, centered: the disc covers 75% of the square and the corners stay board-colored
        '  <g transform="translate(6.4 6.4) scale(0.8)">',
        '    <g clip-path="url(#disc)">',
        f'      <path fill="{colors["ink"]}" d="{logo["ink"]}"/>',
        f'      <path fill="{colors["tide"]}" d="{logo["tide"]}"/>',
        "    </g>",
        "  </g>",
        "</svg>",
        ""])


def main(argv=None):
    ap = argparse.ArgumentParser(description="Draw the app icons, badge, favicon and launch screens from logo A.")
    ap.add_argument("--out", default=WEB, help="folder to write icons/ and favicon.svg into (default web/)")
    args = ap.parse_args(argv)
    logo, colors = load_logo(), load_colors()
    icons = os.path.join(args.out, "icons")
    os.makedirs(icons, exist_ok=True)
    for n in APPLE_ANY:
        on_board(logo, colors, n, n, ANY_BOX).save(os.path.join(icons, f"icon-{n}.png"), optimize=True)
    for n in MASKABLE:
        on_board(logo, colors, n, n, MASKABLE_BOX).save(os.path.join(icons, f"icon-maskable-{n}.png"), optimize=True)
    for w, h in LAUNCH:
        on_board(logo, colors, w, h, LAUNCH_BOX).save(os.path.join(icons, f"launch-{w}x{h}.png"), optimize=True)
    badge(logo, BADGE).save(os.path.join(icons, f"badge-{BADGE}.png"), optimize=True)
    with open(os.path.join(args.out, "favicon.svg"), "wb") as f:
        f.write(favicon(logo, colors).encode("utf-8"))
    print("icons written to", icons, "and favicon.svg to", args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
