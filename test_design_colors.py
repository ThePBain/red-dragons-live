#!/usr/bin/env python3
"""Team-color contrast rules (design/colorkit.py): the color math, WCAG ratios, and that every derived
team color passes its threshold on every surface of its theme.   python3 test_design_colors.py"""
import json
import math
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "design"))
import colorkit as ck   # noqa: E402

# A spread of school-style colors, as (primary, secondary). Includes the awkward ones: pure yellow (too
# light for white), mid gray (fails both black and white text at 4.5:1), navy (vanishes on dark), and
# teams whose colors are all grays.
SPREAD = [
    ("#C8102E", "#FFFFFF"),   # red and white
    ("#002855", "#B3A369"),   # navy and old gold
    ("#002855", "#FFFFFF"),   # navy and white
    ("#FFC72C", "#000000"),   # gold and black
    ("#154734", "#FFFFFF"),   # forest green
    ("#00A651", "#FFFFFF"),   # bright green
    ("#4E2A84", "#FFFFFF"),   # purple
    ("#FF6A13", "#003087"),   # orange and blue
    ("#7A0019", "#FFCC33"),   # maroon and gold
    ("#808080", "#000000"),   # gray and black: both achromatic, so both stay candidates
    ("#000000", "#FFFFFF"),   # black and white
    ("#FFFFFF", None),        # white only
    ("#777777", None),        # the gray that fails 4.5:1 on white by a hair
    ("#FFFF00", None),        # pure yellow
    ("#00FFFF", "#FF00FF"),   # neon cyan and magenta, at the edge of sRGB
    ("#5BC2E7", None),        # sky blue
]
# A few single backgrounds, to show callers can pass their own (a value can be one hex, not a list)
EXTRA_SURFACES = {"paper": "#FAF7F0", "dark_bg": "#0A1016", "slate": "#2A3642", "mist": "#DCE3EA"}


def load_tokens():
    with open(os.path.join(HERE, "design", "tokens.json"), encoding="utf-8") as f:
        return json.load(f)


class Contrast(unittest.TestCase):
    def test_known_pairs(self):
        self.assertAlmostEqual(ck.contrast("#FFFFFF", "#000000"), 21.0, places=6)
        self.assertAlmostEqual(ck.contrast("#000000", "#FFFFFF"), 21.0, places=6)   # order doesn't matter
        self.assertAlmostEqual(ck.contrast("#777777", "#FFFFFF"), 4.48, places=2)   # the classic near-miss
        self.assertLess(ck.contrast("#777777", "#FFFFFF"), 4.5)
        self.assertAlmostEqual(ck.contrast("#767676", "#FFFFFF"), 4.54, places=2)   # the lightest gray that passes
        self.assertAlmostEqual(ck.contrast("#123456", "#123456"), 1.0)
        # The plan's token table (section 4.2), checked by formula
        self.assertAlmostEqual(ck.contrast("#101A23", "#FFFFFF"), 17.6, places=1)
        self.assertAlmostEqual(ck.contrast("#0B6F72", "#FFFFFF"), 5.95, places=2)

    def test_luminance_ends(self):
        self.assertEqual(ck.luminance("#000000"), 0.0)
        self.assertAlmostEqual(ck.luminance("#FFFFFF"), 1.0)
        self.assertAlmostEqual(ck.luminance("#FF0000"), 0.2126)


class ColorMath(unittest.TestCase):
    def test_hex_parsing(self):
        self.assertEqual(ck.parse_hex("#C8102E"), (200, 16, 46))
        self.assertEqual(ck.parse_hex("c8102e"), (200, 16, 46))
        self.assertEqual(ck.parse_hex("#c12"), (204, 17, 34))
        self.assertEqual(ck.norm_hex(" #abcdef "), "#ABCDEF")
        for bad in ("", "#12345", "#GGGGGG", "red", "#1234567"):
            with self.assertRaises(ValueError):
                ck.parse_hex(bad)

    def test_srgb_linear_round_trip(self):
        for v in range(256):
            c = v / 255
            self.assertAlmostEqual(ck.linear_to_srgb(ck.srgb_to_linear(c)), c, places=12)

    def test_oklab_reference_values(self):
        # Values from Ottosson's post: white is L=1 with no a/b; sRGB red is (0.627955, 0.224863, 0.125846)
        L, a, b = ck.hex_to_oklab("#FFFFFF")
        self.assertAlmostEqual(L, 1.0, places=5)
        self.assertAlmostEqual(a, 0.0, places=5)
        self.assertAlmostEqual(b, 0.0, places=5)
        for got, want in zip(ck.hex_to_oklab("#FF0000"), (0.627955, 0.224863, 0.125846)):
            self.assertAlmostEqual(got, want, places=4)
        self.assertAlmostEqual(ck.hex_to_oklab("#000000")[0], 0.0, places=9)

    def test_hex_oklab_oklch_round_trip(self):
        # Every 17th step per channel (4,096 colors, all the corners included) survives hex -> OKLab ->
        # OKLCH -> OKLab -> hex unchanged
        steps = range(0, 256, 17)
        for r in steps:
            for g in steps:
                for b in steps:
                    h = ck.to_hex((r, g, b))
                    lab = ck.hex_to_oklab(h)
                    back = ck.oklch_to_oklab(ck.oklab_to_oklch(lab))
                    for x, y in zip(lab, back):
                        self.assertAlmostEqual(x, y, places=9)
                    self.assertEqual(ck.oklab_to_hex(back), h)
                    self.assertEqual(ck.oklch_to_hex(ck.hex_to_oklch(h)), h)

    def test_gamut_clip_lowers_chroma_only(self):
        lch = (0.7, 0.4, 140.0)              # far too saturated a green for sRGB
        self.assertFalse(ck.in_gamut(lch))
        L, C, h = ck.clip_chroma(lch)
        self.assertEqual((L, h), (0.7, 140.0))
        self.assertLess(C, 0.4)
        self.assertTrue(ck.in_gamut((L, C, h)))
        self.assertFalse(ck.in_gamut((L, C + 1e-4, h)))      # and it stops at the edge, not short of it
        inside = ck.hex_to_oklch("#C8102E")
        self.assertEqual(ck.clip_chroma(inside), inside)     # an sRGB color is left alone

    def test_distance(self):
        self.assertEqual(ck.distance("#C8102E", "#c8102e"), 0.0)
        self.assertAlmostEqual(ck.distance("#000000", "#FFFFFF"), 1.0, places=5)


class DeriveTheme(unittest.TestCase):
    def check_thresholds(self, theme, label):
        for name, bgs in theme["surfaces"].items():
            o = theme["on"][name]
            for bg in bgs:                  # every surface of the theme, not only one of them
                where = f"{label} on {name} {bg}"
                self.assertGreaterEqual(ck.contrast(o["ink"], bg), ck.INK, where)
                self.assertGreaterEqual(ck.contrast(o["mark"], bg), ck.MARK, where)
            where = f"{label} on {name}"
            self.assertGreaterEqual(ck.contrast(o["on_chip"], o["chip"]), ck.INK, where)
            self.assertIn(o["on_chip"], ("#FFFFFF", ck.NEUTRAL_INKS[0]), where)
            # the published ratios are the real ones (ink and mark: the worst surface of the theme)
            self.assertAlmostEqual(o["ink_ratio"], min(ck.contrast(o["ink"], bg) for bg in bgs), places=2)
            self.assertAlmostEqual(o["mark_ratio"], min(ck.contrast(o["mark"], bg) for bg in bgs), places=2)
            self.assertAlmostEqual(o["on_chip_ratio"], ck.contrast(o["on_chip"], o["chip"]), places=2)
            if o["fallback"]:
                self.assertEqual(o["ink"], ck.neutral_ink(bgs), where)
                self.assertTrue(o["outlined"], where)
            else:
                self.assertLessEqual(o["moved"], ck.MAX_MOVE, where)

    def test_every_derived_color_meets_its_threshold(self):
        surfaces = dict(ck.SURFACES, **EXTRA_SURFACES)
        for p, s in SPREAD:
            self.check_thresholds(ck.derive_theme(p, s), f"{p}/{s}")
            self.check_thresholds(ck.derive_theme(p, s, surfaces), f"{p}/{s} (extra surfaces)")

    def test_default_surfaces_are_the_tokens(self):
        # Each theme is tested against every background in it, straight from design/tokens.json
        light, dark = load_tokens()["color"]["light"], load_tokens()["color"]["dark"]
        self.assertEqual(ck.SURFACES, {
            "light": [light["bg"], light["surface"], light["sunken"]],
            "dark": [dark["bg"], dark["surface"], dark["sunken"]],
            "board-light": [light["board"]],
            "board-dark": [dark["board"]]})

    def test_every_color_passes_on_every_token_surface_of_its_theme(self):
        # Checked against tokens.json directly, so a token change can't slip past an out-of-date default
        tokens = load_tokens()["color"]
        theme_bgs = {"light": [tokens["light"][k] for k in ("bg", "surface", "sunken")],
                     "dark": [tokens["dark"][k] for k in ("bg", "surface", "sunken")],
                     "board-light": [tokens["light"]["board"]], "board-dark": [tokens["dark"]["board"]]}
        for p, s in SPREAD:
            t = ck.derive_theme(p, s)
            for name, bgs in theme_bgs.items():
                o = t["on"][name]
                for bg in bgs:
                    self.assertGreaterEqual(ck.contrast(o["ink"], bg), ck.INK, f"{p}/{s} ink {o['ink']} on {name} {bg}")
                    self.assertGreaterEqual(ck.contrast(o["mark"], bg), ck.MARK, f"{p}/{s} mark {o['mark']} on {name} {bg}")

    def test_one_list_of_backgrounds_must_all_pass(self):
        # #EC414B is just enough on the dark surface (4.54:1) but not on the lighter sunken tile, so the
        # dark theme as a whole needs a lighter red
        self.assertLess(ck.contrast("#EC414B", "#18232D"), ck.INK)
        ink, _ = ck.adjust("#C8102E", ["#0A1016", "#111A22", "#18232D"], ck.INK)
        self.assertGreaterEqual(ck.min_contrast(ink, ["#0A1016", "#111A22", "#18232D"]), ck.INK)
        self.assertEqual(ink, ck.adjust("#C8102E", "#18232D", ck.INK)[0])   # the hardest one decides
        # Against white and black at once nothing reaches 5:1 (the best any color can do is about 4.58:1)
        self.assertEqual(ck.adjust("#C8102E", ["#FFFFFF", "#000000"], 5.0), (None, math.inf))

    def test_adjust_tries_black_and_white(self):
        # On #6A6A6A only pure white reaches 5.41:1 (#FEFEFE falls short, black is 3.88:1), so the search
        # has to try lightness exactly 1 rather than stopping at the last step below it
        bg = "#6A6A6A"
        need = ck.contrast("#FFFFFF", bg)
        self.assertLess(ck.contrast("#FEFEFE", bg), need)
        self.assertLess(ck.contrast("#000000", bg), need)
        self.assertEqual(ck.adjust("#C0C0C0", bg, need)[0], "#FFFFFF")
        self.assertEqual(ck.adjust("#C8102E", bg, need)[0], "#FFFFFF")     # a chromatic color ends there too
        # and the same at the black end
        bg = "#7C7C7C"
        need = ck.contrast("#000000", bg)
        self.assertLess(ck.contrast("#010101", bg), need)
        self.assertLess(ck.contrast("#FFFFFF", bg), need)
        self.assertEqual(ck.adjust("#404040", bg, need)[0], "#000000")

    def test_mid_tone_background_nearer_direction_wins(self):
        # On mid gray both black and white reach 3:1, so both directions work; the nearer one wins
        bg, ratio = "#777777", 3.0
        self.assertGreaterEqual(ck.contrast("#000000", bg), ratio)
        self.assertGreaterEqual(ck.contrast("#FFFFFF", bg), ratio)
        grays = [ck.to_hex((v, v, v)) for v in range(256)]
        passing = [g for g in grays if ck.contrast(g, bg) >= ratio]
        darker = [g for g in passing if ck.luminance(g) < ck.luminance(bg)]
        lighter = [g for g in passing if ck.luminance(g) > ck.luminance(bg)]
        for color, want_lighter in (("#A0A0A0", True), ("#5A5A5A", False)):
            out, moved = ck.adjust(color, bg, ratio)
            self.assertGreaterEqual(ck.contrast(out, bg), ratio)
            self.assertEqual(ck.luminance(out) > ck.luminance(bg), want_lighter, color)
            near = min(ck.distance(color, g) for g in (lighter if want_lighter else darker))
            far = min(ck.distance(color, g) for g in (darker if want_lighter else lighter))
            self.assertLess(near, far, color)                  # the other direction really is further
            self.assertLess(moved, far, color)
            self.assertLess(moved - near, 0.01, color)         # and we stop within a step of the nearest

    def test_hue_is_kept(self):
        # A nudged color keeps its hue (within 8-bit rounding); only lightness moves, plus chroma at the gamut edge
        for p, s in SPREAD:
            t = ck.derive_theme(p, s)
            for o in t["on"].values():
                if o["fallback"] or ck.hex_to_oklch(o["from"])[1] < 0.05:
                    continue
                for key in ("ink", "mark"):
                    h0, h1 = ck.hex_to_oklch(o["from"])[2], ck.hex_to_oklch(o[key])[2]
                    self.assertLess(abs((h1 - h0 + 180) % 360 - 180), 4.0, f"{p} {key} {o[key]}")

    def test_cortland_red(self):
        t = ck.derive_theme("#C8102E", "#FFFFFF")
        light, dark, board = t["on"]["light"], t["on"]["dark"], t["on"]["board-light"]
        # It already passes on all three light surfaces (5.88:1 on white, 5.01:1 on the sea-foam sunken
        # tile #E4EFED, the worst), so it's used exactly as the school publishes it
        self.assertEqual((light["ink"], light["mark"], light["moved"]), ("#C8102E", "#C8102E", 0.0))
        self.assertAlmostEqual(ck.contrast("#C8102E", "#FFFFFF"), 5.88, places=2)
        self.assertAlmostEqual(light["ink_ratio"], 5.01, places=2)
        # On the deep-water board (#0B3B40) red has to lift a long way: just past 4.5:1, still the same hue
        self.assertEqual((board["ink"], board["mark"]), ("#FF7171", "#E93D48"))
        self.assertAlmostEqual(board["ink_ratio"], 4.58, places=2)
        # The dark theme has to pass on its sunken tile (#12302F) too, the lightest of the three
        self.assertEqual((dark["ink"], dark["mark"]), ("#FF575D", "#DC2E3E"))
        self.assertGreaterEqual(dark["ink_ratio"], 4.5)
        self.assertLess(dark["ink_ratio"], 4.6)        # just enough lift, not more
        self.assertGreaterEqual(dark["mark_ratio"], 3.0)
        self.assertLess(dark["mark_ratio"], 3.1)
        self.assertFalse(dark["fallback"])
        self.assertEqual(t["candidates"], ["#C8102E"])  # white is a gray, so it's not a candidate

    def test_navy_on_dark_moves_too_far(self):
        ink, moved = ck.adjust("#002855", "#111A22", ck.INK)
        self.assertGreater(moved, ck.MAX_MOVE)
        # With a usable secondary, the dark surfaces use it instead
        t = ck.derive_theme("#002855", "#B3A369")
        self.assertEqual(t["on"]["light"]["from"], "#002855")       # navy is fine on white
        for name in ("dark", "board-light", "board-dark"):
            o = t["on"][name]
            self.assertEqual(o["from"], "#B3A369", name)
            self.assertFalse(o["fallback"], name)
        # With only white beside it, there's nothing usable: neutral ink, and an outlined navy swatch
        t = ck.derive_theme("#002855", "#FFFFFF")
        o = t["on"]["dark"]
        self.assertTrue(o["fallback"] and o["outlined"])
        self.assertEqual(o["ink"], "#E4F1EF")                    # the dark theme's --ink
        self.assertEqual(ck.NEUTRAL_INKS, (load_tokens()["color"]["light"]["ink"], load_tokens()["color"]["dark"]["ink"]))
        self.assertEqual(o["swatch"], "#002855")

    def test_candidates(self):
        self.assertEqual(ck.candidates("#C8102E", "#FFFFFF"), ["#C8102E"])
        self.assertEqual(ck.candidates("#FFFFFF", "#C8102E"), ["#C8102E"])     # even when the gray is primary
        self.assertEqual(ck.candidates("#808080", "#000000"), ["#808080", "#000000"])  # all grays: keep them
        self.assertEqual(ck.candidates("#002855", "#002855"), ["#002855"])
        self.assertEqual(ck.candidates("#002855", None), ["#002855"])

    def test_least_moved_candidate_wins(self):
        # Black and white: black is used on white, white on dark, neither moved
        t = ck.derive_theme("#000000", "#FFFFFF")
        self.assertEqual(t["on"]["light"]["ink"], "#000000")
        self.assertEqual(t["on"]["dark"]["ink"], "#FFFFFF")
        self.assertEqual(t["on"]["dark"]["moved"], 0.0)

    def test_mid_gray_chip_is_nudged(self):
        # #777777 fails 4.5:1 with both white and dark ink, so the chip moves to the nearest color that passes
        chip, text = ck.chip_for("#777777")
        self.assertNotEqual(chip, "#777777")
        self.assertGreaterEqual(ck.contrast(chip, text), ck.INK)
        self.assertLess(ck.distance(chip, "#777777"), 0.05)

    def test_custom_surfaces(self):
        t = ck.derive_theme("#C8102E", None, {"paper": "#FAF7F0"})
        self.assertEqual(list(t["on"]), ["paper"])
        self.assertEqual(t["surfaces"], {"paper": ["#FAF7F0"]})   # one hex becomes a list of one
        self.assertGreaterEqual(t["on"]["paper"]["ink_ratio"], 4.5)
        # A caller's own group: the result passes on both
        t = ck.derive_theme("#FFC72C", None, {"cards": ["#FFFFFF", "#DCE3EA"]})
        ink = t["on"]["cards"]["ink"]
        self.assertGreaterEqual(min(ck.contrast(ink, "#FFFFFF"), ck.contrast(ink, "#DCE3EA")), ck.INK)

    def test_cli(self):
        import io
        import json
        from contextlib import redirect_stdout
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(ck.main(["#C8102E", "#FFFFFF"]), 0)
        self.assertEqual(json.loads(buf.getvalue())["on"]["dark"]["ink"], ck.derive_theme("#C8102E")["on"]["dark"]["ink"])


class Separate(unittest.TestCase):
    def test_distinct_teams_are_left_alone(self):
        a, b = ck.derive_theme("#C8102E", "#FFFFFF"), ck.derive_theme("#002855", "#B3A369")
        self.assertEqual(ck.separate(a, b), b)

    def test_too_close_boundary(self):
        # Two reds just under and just over TOO_CLOSE (0.12 OKLab) apart, both used as-is on white. Under:
        # B switches to its gold. Over: B keeps its red.
        white = {"light": "#FFFFFF"}
        a = ck.derive_theme("#C8102E", None, white)
        under, over = "#91101E", "#901028"
        self.assertTrue(0.115 < ck.distance(under, "#C8102E") < ck.TOO_CLOSE)
        self.assertTrue(ck.TOO_CLOSE < ck.distance(over, "#C8102E") < 0.125)
        b = ck.derive_theme(under, "#FFC72C", white)
        self.assertEqual(b["on"]["light"]["ink"], under)
        o = ck.separate(a, b)["on"]["light"]
        self.assertTrue(o["switched"])
        self.assertEqual(o["from"], "#FFC72C")
        b = ck.derive_theme(over, "#FFC72C", white)
        self.assertEqual(b["on"]["light"]["ink"], over)
        self.assertEqual(ck.separate(a, b), b)

    def test_other_color_needs_fallback_so_dashed(self):
        # B's red is too close to A's everywhere. Its other color, navy, works on light (so B switches
        # there) but would need the neutral fallback on the dark themes, so there B is dashed, not switched
        a = ck.derive_theme("#C8102E", None)
        b = ck.derive_theme("#CC0033", "#002855")
        self.assertTrue(all(o["from"] == "#CC0033" for o in b["on"].values()))
        out = ck.separate(a, b)
        self.assertTrue(out["on"]["light"]["switched"])
        self.assertEqual(out["on"]["light"]["from"], "#002855")
        for name in ("dark", "board-light", "board-dark"):
            self.assertTrue(ck._on("#002855", b["surfaces"][name])["fallback"], name)
            o = out["on"][name]
            self.assertTrue(o["dashed"], name)
            self.assertFalse(o["switched"], name)
            self.assertEqual(o["ink"], ck.neutral_ink(b["surfaces"][name]), name)

    def test_same_red_switches_to_the_other_color(self):
        # A white card and a dark surface only: with the light theme's grayer bg and sunken tile too, gold
        # would have to move too far on light (that case is test_other_color_needs_fallback_so_dashed)
        surf = {"light": "#FFFFFF", "dark": "#111A22"}
        a = ck.derive_theme("#C8102E", "#FFFFFF", surf)
        b = ck.derive_theme("#CC0033", "#FFC72C", surf)       # another red, with gold
        # On white both reds are used as-is and clash, so B switches to gold. On dark B was already gold
        # (gold needs no lift there, red does), so nothing changes.
        self.assertEqual(b["on"]["light"]["from"], "#CC0033")
        self.assertEqual(b["on"]["dark"]["from"], "#FFC72C")
        out = ck.separate(a, b)
        self.assertTrue(out["on"]["light"]["switched"])
        self.assertEqual(out["on"]["dark"], b["on"]["dark"])
        for name, o in out["on"].items():
            self.assertEqual(o["from"], "#FFC72C", name)
            self.assertFalse(o["dashed"], name)
            self.assertGreaterEqual(ck.distance(o["ink"], a["on"][name]["ink"]), ck.TOO_CLOSE)
            self.assertGreaterEqual(o["ink_ratio"], ck.INK)

    def test_no_other_color_means_neutral_and_dashed(self):
        a = ck.derive_theme("#C8102E", "#FFFFFF")
        b = ck.derive_theme("#B31B1B", "#FFFFFF")       # another red; white isn't a candidate
        before = {k: dict(v) for k, v in b["on"].items()}
        out = ck.separate(a, b)
        for name, o in out["on"].items():
            bgs = b["surfaces"][name]
            self.assertTrue(o["dashed"], name)
            self.assertEqual(o["ink"], ck.neutral_ink(bgs))
            self.assertGreaterEqual(ck.min_contrast(o["mark"], bgs), ck.MARK)
        self.assertEqual(b["on"], before)               # the input theme isn't changed

    def test_other_color_also_too_close(self):
        a = ck.derive_theme("#C8102E", "#B31B1B")
        b = ck.derive_theme("#CC0033", "#BA0C2F")       # both of B's colors are reds
        out = ck.separate(a, b)
        self.assertTrue(all(o["dashed"] for o in out["on"].values()))

    def test_both_fell_back(self):
        # Two navy-and-white teams on dark: both use neutral ink, so B is dashed to tell the lines apart
        a = ck.derive_theme("#002855", "#FFFFFF")
        b = ck.derive_theme("#0C2340", "#FFFFFF")
        out = ck.separate(a, b)
        self.assertTrue(out["on"]["dark"]["dashed"])


if __name__ == "__main__":
    unittest.main()
