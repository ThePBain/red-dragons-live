#!/usr/bin/env python3
"""The app's icons (tools/make_icons.py output): every file the manifest, page and service worker can ask
for exists at its exact pixel size, the notification badge is a one-color mark on transparency, the
maskable icons are full-bleed, and the favicon is self-contained. Standard library only (PNGs are read
with zlib), so it runs under any Python, no Pillow needed.   python3 test_icons.py"""
import os
import re
import struct
import unittest
import xml.etree.ElementTree as ET
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ICONS = os.path.join(HERE, "web", "icons")
FAVICON = os.path.join(HERE, "web", "favicon.svg")
PNG_SIG = b"\x89PNG\r\n\x1a\n"

LAUNCH = ((1179, 2556), (1290, 2796), (1170, 2532), (1206, 2622), (1320, 2868), (1125, 2436), (828, 1792),
          (1242, 2688), (750, 1334), (1242, 2208), (1080, 2340))
EXPECTED = dict([("icon-180.png", (180, 180)), ("icon-192.png", (192, 192)), ("icon-512.png", (512, 512)),
                 ("icon-maskable-192.png", (192, 192)), ("icon-maskable-512.png", (512, 512)),
                 ("badge-96.png", (96, 96))]
                + [(f"launch-{w}x{h}.png", (w, h)) for w, h in LAUNCH])


def chunks(data):
    """(type, body) for each chunk of a PNG file's bytes."""
    if data[:8] != PNG_SIG:
        raise ValueError("not a PNG")
    i = 8
    while i < len(data):
        n, kind = struct.unpack(">I4s", data[i:i + 8])
        yield kind.decode("ascii"), data[i + 8:i + 8 + n]
        i += 12 + n


def header(path):
    """(width, height, bit depth, color type, interlace) from the IHDR chunk."""
    with open(path, "rb") as f:
        data = f.read(33)
    kind, body = next(chunks(data))
    assert kind == "IHDR"
    w, h, depth, ctype, _, _, interlace = struct.unpack(">IIBBBBB", body)
    return w, h, depth, ctype, interlace


def paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def pixels(path):
    """(width, height, channels, rows): 8-bit RGB or RGBA, non-interlaced; rows are bytearrays."""
    with open(path, "rb") as f:
        data = f.read()
    idat, ihdr = b"", None
    for kind, body in chunks(data):
        if kind == "IHDR":
            ihdr = struct.unpack(">IIBBBBB", body)
        elif kind == "IDAT":
            idat += body
    w, h, depth, ctype, _, _, interlace = ihdr
    if depth != 8 or ctype not in (2, 6) or interlace:
        raise ValueError(f"{path}: only 8-bit RGB/RGBA non-interlaced PNGs are read here "
                         f"(depth {depth}, color type {ctype}, interlace {interlace})")
    ch = 3 if ctype == 2 else 4
    raw = zlib.decompress(idat)
    stride = w * ch
    rows, prev, i = [], bytearray(stride), 0
    for _ in range(h):
        ft, line = raw[i], bytearray(raw[i + 1:i + 1 + stride])
        i += 1 + stride
        if ft == 1:
            for x in range(ch, stride):
                line[x] = (line[x] + line[x - ch]) & 255
        elif ft == 2:
            line = bytearray((a + b) & 255 for a, b in zip(line, prev))
        elif ft == 3:
            for x in range(stride):
                left = line[x - ch] if x >= ch else 0
                line[x] = (line[x] + ((left + prev[x]) >> 1)) & 255
        elif ft == 4:
            for x in range(stride):
                left = line[x - ch] if x >= ch else 0
                upleft = prev[x - ch] if x >= ch else 0
                line[x] = (line[x] + paeth(left, prev[x], upleft)) & 255
        elif ft != 0:
            raise ValueError(f"{path}: bad filter type {ft}")
        rows.append(line)
        prev = line
    return w, h, ch, rows


class Files(unittest.TestCase):
    def test_every_icon_exists_at_its_size(self):
        for name, size in EXPECTED.items():
            with self.subTest(icon=name):
                path = os.path.join(ICONS, name)
                self.assertTrue(os.path.exists(path), f"web/icons/{name} is missing: run tools/make_icons.py")
                w, h, depth, ctype, _ = header(path)
                self.assertEqual((w, h), size)
                self.assertEqual(depth, 8)

    def test_no_leftover_icons(self):
        # A PNG the tool no longer writes would be shipped stale: every file in web/icons is expected
        extra = sorted(set(n for n in os.listdir(ICONS) if n.endswith(".png")) - set(EXPECTED))
        self.assertEqual(extra, [])

    def test_app_icons_are_opaque(self):
        # iOS fills transparency with black; the home-screen icons and launch screens are plain RGB
        for name in EXPECTED:
            if name != "badge-96.png":
                with self.subTest(icon=name):
                    self.assertEqual(header(os.path.join(ICONS, name))[3], 2, "expected an RGB PNG, no alpha")


class Badge(unittest.TestCase):
    """Android draws the notification badge from its alpha only, so it must be one color on transparency."""

    def setUp(self):
        self.w, self.h, self.ch, self.rows = pixels(os.path.join(ICONS, "badge-96.png"))

    def test_white_on_transparent(self):
        self.assertEqual(self.ch, 4, "the badge needs an alpha channel")
        alphas, colors = set(), set()
        for row in self.rows:
            for x in range(0, len(row), 4):
                r, g, b, a = row[x:x + 4]
                alphas.add(a)
                if a:
                    colors.add((r, g, b))
        self.assertIn(0, alphas, "no transparent pixels")
        self.assertIn(255, alphas, "no solid pixels")
        # One color: white (near-white allowed), the antialiasing lives in the alpha only
        for c in colors:
            self.assertTrue(min(c) >= 245, f"a visible pixel {c} isn't white")

    def test_corners_and_edges_are_transparent(self):
        for y in (0, self.h - 1):
            for x in range(self.w):
                self.assertEqual(self.rows[y][x * 4 + 3], 0, (x, y))

    def test_mark_is_split(self):
        # The gap between the two halves crosses the middle column: transparent between two solid runs
        col = [self.rows[y][(self.w // 2) * 4 + 3] for y in range(self.h)]
        solid = [a >= 250 for a in col]
        runs = sum(1 for i in range(1, len(solid)) if solid[i] and not solid[i - 1])
        self.assertEqual(runs + (1 if solid[0] else 0), 2, "expected two solid shapes down the middle")


class Maskable(unittest.TestCase):
    """Android crops maskable icons to any shape inside the middle 80%: the outer 10% must be one solid color,
    so the mark never touches a crop edge and the background is full-bleed."""

    def test_outer_border_is_one_color(self):
        for n in (192, 512):
            with self.subTest(size=n):
                w, h, ch, rows = pixels(os.path.join(ICONS, f"icon-maskable-{n}.png"))
                edge = int(w * 0.10)
                seen = set()
                for y in range(h):
                    row = rows[y]
                    xs = range(w) if (y < edge or y >= h - edge) else list(range(edge)) + list(range(w - edge, w))
                    for x in xs:
                        seen.add(bytes(row[x * ch:x * ch + ch]))
                self.assertEqual(len(seen), 1, f"{len(seen)} colors in the outer 10%")

    def test_center_is_the_mark(self):
        w, h, ch, rows = pixels(os.path.join(ICONS, "icon-maskable-192.png"))
        corner = bytes(rows[0][0:ch])
        center = bytes(rows[h // 3][(w // 2) * ch:(w // 2) * ch + ch])
        self.assertNotEqual(corner, center, "nothing drawn in the middle")


class Favicon(unittest.TestCase):
    def setUp(self):
        with open(FAVICON, encoding="utf-8") as f:
            self.text = f.read()

    def test_parses_and_is_self_contained(self):
        root = ET.fromstring(self.text)          # raises if it isn't valid XML
        self.assertEqual(root.tag, "{http://www.w3.org/2000/svg}svg")
        self.assertIsNone(re.search(r"https?://(?!www\.w3\.org/2000/svg\")", self.text),
                          "the favicon refers to something outside itself")
        for el in root.iter():
            for attr, value in el.attrib.items():
                if attr.endswith("href"):
                    self.assertTrue(value.startswith("#"), f"{attr}={value!r} points outside the file")
                self.assertNotIn("url(http", value)
        self.assertEqual(len(list(root.iter("{http://www.w3.org/2000/svg}path"))), 2, "the two halves of the mark")

    def test_no_text(self):
        # The public name isn't final: no lettering anywhere in the icon set's vector source
        self.assertNotIn("<text", self.text)


if __name__ == "__main__":
    unittest.main()
