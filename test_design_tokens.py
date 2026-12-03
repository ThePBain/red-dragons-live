#!/usr/bin/env python3
"""Design tokens, logo concepts and the style page: the generated files match their sources, every token
pair passes its contrast rule, both themes are in tokens.css, the logos follow the concept rules, and
the style page fetches nothing from the network.   python3 test_design_tokens.py"""
import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
DESIGN = os.path.join(HERE, "design")
sys.path.insert(0, os.path.join(HERE, "tools"))
sys.path.insert(0, DESIGN)
import make_tokens  # noqa: E402
import make_style   # noqa: E402

LOGOS = ("logo-a.svg", "logo-b.svg", "logo-c.svg")
SVG = "{http://www.w3.org/2000/svg}"

PAGE = ("bg", "surface", "sunken")
# The contrast rules the plan asks for, written out here on purpose: tokens.json's "checks" must contain
# every one of these (at the same or a stricter minimum), so a rule can't quietly disappear from the JSON
# to make a color pass. Same shape as tokens.json: each fg is checked on each background.
REQUIRED_CHECKS = [
    (("ink", "ink-2"), PAGE, 4.5),                                  # body and secondary text
    (("positive", "negative", "caution"), PAGE, 4.5),               # W/L letters, arrows, stale-feed notes
    (("accent", "live"), PAGE, 4.5),                                # links and LIVE are text
    (("focus",), PAGE, 3.0),                                        # focus ring: a UI boundary
    (("line-strong",), PAGE, 3.0),                                  # control borders
    (("on-accent",), ("accent",), 4.5),                             # text on a filled accent pill
    (("on-board", "on-board-2", "accent-on-board"), ("board",), 4.5),
    (("positive-on-board", "negative-on-board", "caution-on-board", "live-on-board"), ("board",), 4.5),
    (("focus-on-board",), ("board",), 3.0),
    (("on-accent-on-board",), ("accent-on-board",), 4.5),
]


def expand(rules):
    """{(fg, on): strictest minimum} from rules shaped like tokens.json's checks."""
    out = {}
    for fgs, ons, minimum in rules:
        for fg in fgs:
            for bg in ons:
                out[(fg, bg)] = max(minimum, out.get((fg, bg), 0))
    return out


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def quiet(fn, *args):
    """Run a script's main() without its progress line cluttering the test output."""
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return fn(*args)


class Generated(unittest.TestCase):
    """Rebuild into a temp folder and compare, so a stale tokens.css or style.html fails here, not in review."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def build(self, sub):
        out = os.path.join(self.tmp, sub)
        self.assertEqual(quiet(make_tokens.main, ["--out", out]), 0)
        self.assertEqual(quiet(make_style.main, ["--out", out]), 0)
        return out

    def test_up_to_date(self):
        out = self.build("a")
        for name in ("tokens.css", "style.html"):
            with self.subTest(name=name):
                self.assertEqual(read_bytes(os.path.join(out, name)), read_bytes(os.path.join(DESIGN, name)),
                                 f"design/{name} is stale: run python3 tools/make_tokens.py and tools/make_style.py")

    def test_same_bytes_every_run(self):
        a, b = self.build("a"), self.build("b")
        for name in ("tokens.css", "style.html"):
            self.assertEqual(read_bytes(os.path.join(a, name)), read_bytes(os.path.join(b, name)))

    def test_failing_contrast_writes_nothing(self):
        tokens = make_tokens.load()
        tokens["color"]["light"]["ink-2"] = "#9AA5B0"      # pale gray text: about 2.4:1 on white
        src = os.path.join(self.tmp, "bad.json")
        with open(src, "w") as f:
            json.dump(tokens, f)
        out = os.path.join(self.tmp, "bad")
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = make_tokens.main(["--tokens", src, "--out", out])
        self.assertEqual(code, 1)
        self.assertIn("ink-2 on surface", err.getvalue())
        self.assertFalse(os.path.exists(os.path.join(out, "tokens.css")))


class Contrast(unittest.TestCase):
    def setUp(self):
        self.tokens = make_tokens.load()

    def test_every_pair_passes(self):
        results = make_tokens.check(self.tokens)
        self.assertGreater(len(results), 0)
        bad = [make_tokens.describe(r) for r in results if not r["ok"]]
        self.assertEqual(bad, [], "\n" + "\n".join(bad))

    def test_checks_cover_the_required_list(self):
        # Read tokens.json's checks directly, so this holds even if make_tokens.check() changes
        have = expand((r["fg"], r["on"], r["min"]) for r in self.tokens["checks"])
        for (fg, bg), minimum in expand(REQUIRED_CHECKS).items():
            with self.subTest(fg=fg, on=bg):
                self.assertIn((fg, bg), have, f"tokens.json has no rule for {fg} on {bg}")
                self.assertGreaterEqual(have[(fg, bg)], minimum, f"{fg} on {bg} is checked at less than {minimum}:1")

    def test_required_pairs_pass_in_both_themes(self):
        # Measured, not just listed: every required pair reaches its minimum in light and in dark
        measured = {}
        for r in make_tokens.check(self.tokens):
            key = (r["theme"], r["fg"], r["on"])
            measured[key] = max(measured.get(key, 0), r["ratio"] or 0)
        for theme in make_tokens.THEMES:
            colors = self.tokens["color"][theme]
            for (fg, bg), minimum in expand(REQUIRED_CHECKS).items():
                with self.subTest(theme=theme, fg=fg, on=bg):
                    self.assertIn(fg, colors)
                    self.assertIn(bg, colors)
                    self.assertIn((theme, fg, bg), measured)
                    self.assertGreaterEqual(measured[(theme, fg, bg)], minimum)

    def test_roles_match_between_themes(self):
        light, dark = self.tokens["color"]["light"], self.tokens["color"]["dark"]
        self.assertEqual(list(light), list(dark))
        for role in ("bg", "surface", "sunken", "ink", "ink-2", "line", "line-strong", "accent", "on-accent",
                     "positive", "negative", "caution", "live", "focus",
                     "board", "on-board", "on-board-2", "accent-on-board", "on-accent-on-board",
                     "positive-on-board", "negative-on-board", "caution-on-board", "live-on-board", "focus-on-board"):
            self.assertIn(role, light)

    def test_semantic_failures_are_caught(self):
        # Each kind of rule actually bites: a weak semantic color, a faint focus ring, a dim board color
        cases = (("light", "caution", "#D9A441"),          # light gold on white: about 2.2:1
                 ("dark", "negative", "#8E2A22"),           # dark red on the dark page: under 3:1
                 ("light", "focus", "#9FD9D6"),             # pale teal ring on white: under 3:1
                 ("light", "positive-on-board", "#1F5A35")) # dark green on the board: under 3:1
        for theme, role, value in cases:
            with self.subTest(theme=theme, role=role):
                tokens = make_tokens.load()
                tokens["color"][theme][role] = value
                bad = {(r["theme"], r["fg"]) for r in make_tokens.failures(tokens)}
                self.assertIn((theme, role), bad)

    def test_roles_missing_from_a_theme_write_nothing(self):
        tokens = make_tokens.load()
        del tokens["color"]["dark"]["live"]
        self.assertEqual(make_tokens.mismatched_roles(tokens), ["live"])

    def test_role_names_not_team_names(self):
        # Brand color never stands for a team: no school, mascot or old Cortland-era names as tokens
        names = " ".join(self.tokens["color"]["light"]).lower()
        for word in ("cor", "cortland", "dragon", "opp", "us", "them", "home", "away", "red", "navy"):
            self.assertNotIn(word, re.split(r"[^a-z]+", names))


class TokensCss(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(DESIGN, "tokens.css"), encoding="utf-8") as f:
            self.css = f.read()
        self.tokens = make_tokens.load()

    def block(self, selector):
        """The declarations inside the first rule whose selector is exactly this."""
        m = re.search(re.escape(selector) + r"\s*\{([^{}]*)\}", self.css)
        self.assertIsNotNone(m, f"no rule for {selector}")
        return dict(re.findall(r"(--[\w-]+):\s*([^;]+);", m.group(1)))

    def test_generated_header(self):
        self.assertTrue(self.css.startswith("/* GENERATED by tools/make_tokens.py"))

    def test_both_themes(self):
        self.assertIn("@media (prefers-color-scheme: dark)", self.css)
        cases = ((":root", "light"), (':root:not([data-theme="light"])', "dark"),
                 (':root[data-theme="dark"]', "dark"), (':root[data-theme="light"]', "light"))
        for selector, theme in cases:
            decl = self.block(selector)
            for role, value in self.tokens["color"][theme].items():
                with self.subTest(selector=selector, role=role):
                    self.assertEqual(decl.get("--" + role), value.upper())

    def test_scales(self):
        root = self.block(":root")
        self.assertEqual(root["--space-1"], "4px")
        self.assertEqual(root["--space-4"], "16px")
        for k, px in self.tokens["space"].items():
            self.assertEqual(px % 4, 0, f"--space-{k} is off the 4 px scale")
        self.assertIn("var(--font-body)", root["--type-body"])
        self.assertIn("--duration-fast", root)
        self.assertIn("prefers-reduced-motion", self.css)


def numbers(s):
    return [float(x) for x in re.findall(r"-?\d*\.?\d+(?:e-?\d+)?", s)]


class Logos(unittest.TestCase):
    def check_fits(self, name, el, sw):
        """Every point (with half the stroke width around it) is inside 0-64. For paths, the points include
        Bezier control points: a curve always stays inside its control points, so this is enough. Arcs
        and relative commands are not allowed, which keeps the check that simple."""
        tag = el.tag.replace(SVG, "")
        pad = sw / 2
        if tag == "path":
            d = el.get("d")
            self.assertIsNone(re.search(r"[a-zA-Z]", re.sub(r"[MLCSQTHVZ]", "", d)),
                              f"{name}: path uses relative or arc commands: {d}")
            pts = numbers(re.sub(r"[A-Z]", " ", d))
            self.assertNotIn("H", d)
            self.assertNotIn("V", d)
            self.assertEqual(len(pts) % 2, 0)
            for v in pts:
                self.assertTrue(pad <= v <= 64 - pad, f"{name}: {v} outside the viewBox (stroke {sw})")
        elif tag == "circle":
            cx, cy, r = (float(el.get(k)) for k in ("cx", "cy", "r"))
            self.assertTrue(cx - r - pad >= 0 and cx + r + pad <= 64 and cy - r - pad >= 0 and cy + r + pad <= 64,
                            f"{name}: circle outside the viewBox")
        elif tag == "rect":
            x, y, w, h = (float(el.get(k, 0)) for k in ("x", "y", "width", "height"))
            self.assertTrue(x - pad >= 0 and y - pad >= 0 and x + w + pad <= 64 and y + h + pad <= 64)

    def test_logo_rules(self):
        for name in LOGOS:
            with self.subTest(logo=name):
                root = ET.parse(os.path.join(DESIGN, name)).getroot()   # raises if it isn't valid XML
                self.assertEqual(root.tag, SVG + "svg")
                self.assertEqual(root.get("viewBox"), "0 0 64 64")
                clip_children = {id(c) for cp in root.iter(SVG + "clipPath") for c in cp.iter()}
                colors = set()
                for el in root.iter():
                    tag = el.tag.replace(SVG, "")
                    self.assertNotIn(tag, ("linearGradient", "radialGradient", "pattern", "filter", "image", "text"))
                    self.assertIsNone(el.get("transform"), "transforms would defeat the fits-the-box check")
                    self.assertIsNone(el.get("style"), "colors go in fill/stroke attributes, where the page can swap them")
                    for attr in ("fill", "stroke"):
                        v = el.get(attr)
                        if v and v != "none":
                            self.assertRegex(v, r"^#[0-9A-Fa-f]{6}$")
                            colors.add(v.upper())
                    sw = float(el.get("stroke-width", 0)) if el.get("stroke") not in (None, "none") else 0.0
                    if sw:
                        self.assertGreaterEqual(sw, 4, "strokes under 4 units are hairlines at 16 px")
                    if tag in ("path", "circle", "rect"):
                        self.check_fits(name, el, sw)
                    if tag in ("path", "circle", "rect") and id(el) not in clip_children:
                        self.assertIn(el.get("class"), ("ink", "tide"),
                                      "each shape is marked ink or tide so the style page can recolor it for dark")
                self.assertGreaterEqual(len(colors), 1)
                self.assertLessEqual(len(colors), 2, f"{name} uses {sorted(colors)}")


class StylePage(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(DESIGN, "style.html"), encoding="utf-8") as f:
            self.html = f.read()
        with open(os.path.join(DESIGN, "brand.json"), encoding="utf-8") as f:
            self.brand = json.load(f)

    def test_no_network(self):
        self.assertIsNone(re.search(r"https?://", self.html, re.I))
        self.assertNotIn("//fonts.", self.html)
        self.assertIsNone(re.search(r"""(src|href)\s*=\s*["']//""", self.html))

    def test_fonts_are_local_and_exist(self):
        urls = re.findall(r"url\(([^)#][^)]*)\)", self.html)
        self.assertGreater(len(urls), 0)
        for u in urls:
            path = os.path.normpath(os.path.join(DESIGN, u.strip("\"'")))
            self.assertTrue(os.path.exists(path), f"{u} doesn't exist")

    def test_named_from_brand_json(self):
        self.assertIn(f"<title>{self.brand['name']} style", self.html)
        self.assertIn(self.brand["wordmark"], self.html)

    def test_no_name_written_into_the_script(self):
        # A rename is one edit to brand.json: the generator itself never spells out a name or its status
        src = make_style.__file__
        with open(src, encoding="utf-8") as f:
            code = f.read().lower()
        for word in (self.brand["name"], self.brand["wordmark"], self.brand["legacy"]["name"], "swingtide",
                     "working name"):
            self.assertFalse(word.lower() in code, f"tools/make_style.py spells out {word!r}: read it from brand.json")
        renamed = dict(self.brand, name="Placeholder", short_name="Placeholder", wordmark="placeholder",
                       status="cleared: registered")
        page = make_style.page(make_tokens.load(), renamed)
        self.assertIn("<title>Placeholder style (cleared)</title>", page)
        self.assertNotIn(self.brand["name"].lower(), page.lower())
        self.assertNotIn("working name", page.lower())

    def test_shows_everything(self):
        tokens = make_tokens.load()
        for theme in make_tokens.THEMES:
            for value in tokens["color"][theme].values():
                self.assertIn(value, self.html)
        for name in tokens["type"]:
            self.assertIn(f"--type-{name}", self.html)
        for _, hexcolor in make_style.SAMPLES:
            self.assertIn(hexcolor, self.html)
        self.assertEqual(self.html.count('class="sizes on-'), len(LOGOS) * 2)   # every concept, light and dark
        self.assertIn('clip-path="url(#top-', self.html)                       # the swing chart's split fill

    def test_no_schools_or_betting_words(self):
        text = re.sub(r"<[^>]+>", " ", self.html).lower()
        for word in ("cortland", "red dragons", "utica", "odds", "moneyline", "spread", "bet "):
            self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
