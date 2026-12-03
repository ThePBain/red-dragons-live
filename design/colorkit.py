#!/usr/bin/env python3
"""Team colors that stay readable: turn a school's two colors into text, line and chip colors per surface.

A school's red or navy is picked for jerseys, not for small text on our light, dark and scoreboard
surfaces, so each team color is nudged (lighter or darker, same hue) just far enough to pass WCAG
contrast, and replaced by our neutral ink when it would have to move so far it isn't the team's color
any more. The rules are the plan's section 4.3 ("Team theming with contrast rules").

Colors are derived per theme, not per single background: a theme is a group of surfaces a team color
can sit on, and the derived color has to pass on every one of them (the page background, a card and a
sunken tile can all be under the same text). The default groups come from design/tokens.json:
  light        the light theme's bg, surface and sunken
  dark         the dark theme's bg, surface and sunken
  board-light  the game card (board) in the light theme
  board-dark   the game card (board) in the dark theme
For each theme we derive:
  ink      text in the team color, at least 4.5:1 against every surface in the theme
  mark     chart lines and swatches, at least 3:1 against every surface in the theme
  chip     a filled pill in the team color, with on_chip text (white or dark ink) at least 4.5:1 on it
ink_ratio and mark_ratio are the worst case: the lowest contrast over the theme's surfaces.

  python3 design/colorkit.py "#C8102E" "#FFFFFF"     prints the derived theme as JSON

Standard library only, Python 3.9. The color math is Björn Ottosson's OKLab
(https://bottosson.github.io/posts/oklab/); contrast is WCAG 2.x (https://www.w3.org/TR/WCAG22/#dfn-contrast-ratio).
"""
import json
import math
import os
import sys

TOKENS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tokens.json")


def token_surfaces(path=TOKENS):
    """The theme groups of surfaces, read from the design tokens so the two never disagree (see the
    docstring at the top for the names). Each value is a list of hex backgrounds."""
    with open(path, encoding="utf-8") as f:
        color = json.load(f)["color"]
    light, dark = color["light"], color["dark"]
    return {"light": [light["bg"], light["surface"], light["sunken"]],
            "dark": [dark["bg"], dark["surface"], dark["sunken"]],
            "board-light": [light["board"]],
            "board-dark": [dark["board"]]}


# Our surfaces by theme. Callers can pass their own dict instead (a value can be one hex or a list).
SURFACES = token_surfaces()


def token_inks(path=TOKENS):
    """The brand's neutral text colors, --ink in the light and dark themes, read from the tokens."""
    with open(path, encoding="utf-8") as f:
        color = json.load(f)["color"]
    return (color["light"]["ink"], color["dark"]["ink"])


# The brand's neutral text colors (--ink light / dark). Whichever reads better on a surface is the fallback.
NEUTRAL_INKS = token_inks()

INK, MARK = 4.5, 3.0      # WCAG AA for text; 3:1 for graphics such as chart lines (WCAG 1.4.11)
STEP = 0.005              # OKLCH lightness step while searching for contrast
MAX_MOVE = 0.30           # moved further than this (OKLab distance) and it no longer reads as the team's color
TOO_CLOSE = 0.12          # two teams' colors nearer than this (OKLab) are hard to tell apart in one game
ACHROMATIC = 0.03         # OKLCH chroma below this is a gray: indistinguishable from our neutral ink


# ---- parsing ---------------------------------------------------------------------------------------

def parse_hex(s):
    """'#C8102E', 'c8102e' or '#c12' -> (r, g, b) as 0-255 ints. Raises ValueError on anything else."""
    h = str(s).strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6 or any(c not in "0123456789abcdefABCDEF" for c in h):
        raise ValueError(f"not a hex color: {s!r}")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def to_hex(rgb):
    """(r, g, b) 0-255 (floats are rounded and clamped) -> '#RRGGBB'."""
    return "#" + "".join(f"{max(0, min(255, int(round(c)))):02X}" for c in rgb)


def norm_hex(s):
    return to_hex(parse_hex(s))


# ---- sRGB <-> linear <-> OKLab <-> OKLCH ------------------------------------------------------------
# Channels here are 0-1 floats. The sRGB transfer threshold is 0.04045 (the sRGB standard; WCAG's old
# text said 0.03928, which gives the same answer for every 8-bit value).

def srgb_to_linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def linear_to_srgb(c):
    return c * 12.92 if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def _cbrt(x):
    return math.copysign(abs(x) ** (1 / 3), x)


def linear_to_oklab(rgb):
    r, g, b = rgb
    l = _cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
    m = _cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
    s = _cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
    return (0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
            1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
            0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s)


def oklab_to_linear(lab):
    L, a, b = lab
    l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s = (L - 0.0894841775 * a - 1.2914855480 * b) ** 3
    return (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
            -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
            -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)


def oklab_to_oklch(lab):
    L, a, b = lab
    return (L, math.hypot(a, b), math.degrees(math.atan2(b, a)) % 360)


def oklch_to_oklab(lch):
    L, C, h = lch
    return (L, C * math.cos(math.radians(h)), C * math.sin(math.radians(h)))


def hex_to_oklab(s):
    return linear_to_oklab([srgb_to_linear(c / 255) for c in parse_hex(s)])


def hex_to_oklch(s):
    return oklab_to_oklch(hex_to_oklab(s))


def oklab_to_hex(lab):
    return to_hex([linear_to_srgb(min(1.0, max(0.0, c))) * 255 for c in oklab_to_linear(lab)])


def in_gamut(lch, eps=1e-6):
    return all(-eps <= c <= 1 + eps for c in oklab_to_linear(oklch_to_oklab(lch)))


def clip_chroma(lch):
    """Bring an OKLCH color into sRGB by lowering chroma only (same lightness and hue). Binary search,
    because the gamut edge has no closed form."""
    L, C, h = lch
    L = min(1.0, max(0.0, L))
    if in_gamut((L, C, h)):
        return (L, C, h)
    lo, hi = 0.0, C
    for _ in range(40):
        mid = (lo + hi) / 2
        if in_gamut((L, mid, h)):
            lo = mid
        else:
            hi = mid
    return (L, lo, h)


def oklch_to_hex(lch):
    return oklab_to_hex(oklch_to_oklab(clip_chroma(lch)))


def distance(a, b):
    """OKLab distance (deltaE OK) between two hex colors: about 0.02 is just noticeable, 0.3 is a different color."""
    return math.dist(hex_to_oklab(a), hex_to_oklab(b))


# ---- WCAG 2.x contrast ------------------------------------------------------------------------------

def luminance(s):
    """WCAG relative luminance of a hex color, 0 (black) to 1 (white)."""
    r, g, b = (srgb_to_linear(c / 255) for c in parse_hex(s))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    """WCAG contrast ratio between two hex colors, 1 to 21."""
    la, lb = luminance(a), luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def as_list(bgs):
    """One hex background or a list of them -> a list of normalized hex colors."""
    return [norm_hex(bgs)] if isinstance(bgs, str) else [norm_hex(b) for b in bgs]


def min_contrast(color, bgs):
    """The worst (lowest) contrast of `color` against one background or a list of them."""
    return min(contrast(color, bg) for bg in as_list(bgs))


# ---- deriving readable colors ------------------------------------------------------------------------

def adjust(color, bgs, ratio):
    """The nearest color to `color` that has at least `ratio` contrast against every background in `bgs`
    (one hex or a list), found by stepping OKLCH lightness (darker and lighter, keeping the hue; chroma
    drops only where the color would leave sRGB). The last step in each direction is exactly black or
    white (lightness 0 or 1), so the ends are always tried. Returns (hex, moved) where moved is the OKLab
    distance from the original, or (None, inf) if no lightness works (a mid-tone background can make one
    direction impossible, and a set of light and dark backgrounds can make both impossible)."""
    color = norm_hex(color)
    bgs = as_list(bgs)
    if min_contrast(color, bgs) >= ratio:
        return color, 0.0
    L0, C, h = hex_to_oklch(color)
    best = (None, math.inf)
    for direction in (-1, 1):
        k = 1
        while True:
            L = min(1.0, max(0.0, L0 + direction * k * STEP))
            # Check the rounded hex we would actually publish, not the float color
            out = oklch_to_hex((L, C, h))
            if min_contrast(out, bgs) >= ratio:
                moved = distance(color, out)
                if moved < best[1]:
                    best = (out, moved)
                break
            if L in (0.0, 1.0):      # tried black or white and it still fails: nothing further this way
                break
            k += 1
    return best


def neutral_ink(bgs):
    """Our own ink (dark or light) that reads best on this surface, or on the worst of a list of them."""
    return max(NEUTRAL_INKS, key=lambda c: min_contrast(c, bgs))


def chip_for(color):
    """A filled chip in `color` with readable text: white text if it passes 4.5:1, else dark ink; a
    mid-tone where neither passes is nudged (darker for white text or lighter for ink, whichever moves less)."""
    color = norm_hex(color)
    dark = NEUTRAL_INKS[0]
    for text in ("#FFFFFF", dark):
        if contrast(text, color) >= INK:
            return color, text
    options = [(adjust(color, text, INK), text) for text in ("#FFFFFF", dark)]
    (chip, _), text = min(options, key=lambda o: o[0][1])
    return chip, text


def candidates(primary, secondary=None):
    """The team colors worth trying, primary first. Grays (white, black, silver) are dropped unless the
    team has nothing else: a gray reads as our own neutral ink, not as the team."""
    cols = [norm_hex(c) for c in (primary, secondary) if c]
    cols = list(dict.fromkeys(cols))     # a team listing the same color twice has one candidate
    chromatic = [c for c in cols if hex_to_oklch(c)[1] >= ACHROMATIC]
    return chromatic or cols


def _on(color, bgs):
    """Everything for one candidate color on one theme's surfaces, or a neutral fallback when it moved too far."""
    ink, moved = adjust(color, bgs, INK)
    if ink is None or moved > MAX_MOVE:
        return _neutral(color, bgs, moved)
    mark, _ = adjust(color, bgs, MARK)     # passes wherever ink does, since 3:1 is easier than 4.5:1
    chip, on_chip = chip_for(color)
    return {"from": color, "ink": ink, "mark": mark, "swatch": mark, "chip": chip, "on_chip": on_chip,
            "moved": round(moved, 4), "fallback": False, "outlined": False, "dashed": False, "switched": False}


def _neutral(color, bgs, moved):
    """Neutral ink and line; the swatch keeps the team's real color but gets an outline so it shows."""
    ink = neutral_ink(bgs)
    chip, on_chip = chip_for(color)
    return {"from": color, "ink": ink, "mark": ink, "swatch": color, "chip": chip, "on_chip": on_chip,
            "moved": round(moved, 4) if moved != math.inf else None, "fallback": True, "outlined": True,
            "dashed": False, "switched": False}


def _with_ratios(entry, bgs):
    """Add the contrast ratios, so a reader (or CI) can see each threshold is met without recomputing.
    ink_ratio and mark_ratio are the worst case over the theme's surfaces."""
    entry = dict(entry)
    entry["ink_ratio"] = round(min_contrast(entry["ink"], bgs), 2)
    entry["mark_ratio"] = round(min_contrast(entry["mark"], bgs), 2)
    entry["on_chip_ratio"] = round(contrast(entry["on_chip"], entry["chip"]), 2)
    return entry


def derive_on(cands, bgs):
    """Pick the candidate that moved least on this theme's surfaces (primary wins a tie)."""
    bgs = as_list(bgs)
    options = [_on(c, bgs) for c in cands]
    usable = [o for o in options if not o["fallback"]]
    if usable:
        best = min(usable, key=lambda o: o["moved"])
    else:
        # Nothing usable: fall back, remembering the candidate that came nearest (for the swatch and chip)
        best = min(options, key=lambda o: o["moved"] if o["moved"] is not None else math.inf)
    return _with_ratios(best, bgs)


def derive_theme(primary, secondary=None, surfaces=None):
    """A team's colors for every theme. `surfaces` maps a theme name to one hex background or a list of
    them (default SURFACES, from the tokens); the result's "surfaces" always holds lists."""
    surfaces = {k: as_list(v) for k, v in (surfaces or SURFACES).items()}
    cands = candidates(primary, secondary)
    return {"primary": norm_hex(primary), "secondary": norm_hex(secondary) if secondary else None,
            "candidates": cands, "surfaces": surfaces,
            "on": {name: derive_on(cands, bgs) for name, bgs in surfaces.items()}}


def _too_close(x, y):
    return min(distance(x["ink"], y["ink"]), distance(x["mark"], y["mark"])) < TOO_CLOSE


def separate(theme_a, theme_b):
    """Two teams in one game: in each theme where their colors are too close to tell apart, the second
    team switches to its other color; if that is still too close (or unusable), it gets neutral ink and
    a dashed chart line. Returns a new theme for team B; team A never changes."""
    out = dict(theme_b, on={})
    for name, b in theme_b["on"].items():
        a = theme_a["on"].get(name)
        bgs = theme_b["surfaces"][name]
        if a is None or not _too_close(a, b):
            out["on"][name] = b
            continue
        others = [c for c in theme_b["candidates"] if c != b["from"]]
        alt = _with_ratios(_on(others[0], bgs), bgs) if others else None
        if alt and not alt["fallback"] and not _too_close(a, alt):
            alt["switched"] = True
            out["on"][name] = alt
        else:
            fallback = _with_ratios(_neutral(b["from"], bgs, b["moved"] if b["moved"] is not None else math.inf), bgs)
            fallback["dashed"] = True
            out["on"][name] = fallback
    return out


def main(argv):
    if "-h" in argv or "--help" in argv:
        print(__doc__.strip())
        return 0
    if not 1 <= len(argv) <= 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    try:
        theme = derive_theme(argv[0], argv[1] if len(argv) > 1 else None)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    print(json.dumps(theme, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
