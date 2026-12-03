#!/usr/bin/env python3
"""The living style page: design/style.html, built from the tokens, the logo concepts and colorkit.

One static page to judge the brand on: the three logo concepts at every icon size on light and dark,
the wordmark, every color token with its measured contrast, the type scale, and what team colors turn
into on our surfaces (including a two-team swing chart). Everything on it is computed from the same
files the app will use (design/tokens.json, design/logo-*.svg, design/colorkit.py, design/brand.json),
so the page can't drift from them; test_design_tokens.py fails if it is out of date.

The page is self-contained: the tokens CSS and the logos are inlined, the fonts load from ../web/fonts
by relative path, and nothing is fetched from the network. Open it straight from disk; ?theme=dark or
?theme=light (or the buttons at the top) switch the page's own theme.

  python3 tools/make_style.py              write design/style.html
  python3 tools/make_style.py --out DIR    write DIR/style.html instead (the tests compare against this)

Standard library only, Python 3.9. Same input gives the same bytes.
"""
import argparse
import html
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DESIGN = os.path.join(ROOT, "design")
sys.path.insert(0, DESIGN)
sys.path.insert(0, HERE)
import colorkit     # noqa: E402
import make_tokens  # noqa: E402

FONTS = "../web/fonts/"   # relative to design/style.html

# The concepts, with what to look for when judging them. {name} is filled in from design/brand.json, so a
# name change never needs an edit here.
LOGOS = [
    ("logo-a.svg", "A. Split tide",
     "A disc split by one S-shaped wave into ink and tide-teal halves: two teams share one game, and the "
     "boundary between them is the swing. The plan's recommended start. Check it against the Pepsi globe "
     "(also a disc split by a wave) and a yin-yang before going further."),
    ("logo-b.svg", "B. Crossing line",
     "The live chart in one stroke: a win-chance curve swinging across the even (50%) line and ending at "
     "the “now” dot. It ends level, not climbing, so it shouldn't read as a stock-market arrow."),
    ("logo-c.svg", "C. Wave s",
     "A lowercase s drawn as one wave. It came from an earlier name idea that started with s; {s_fit}"),
]
# Icon sizes the plan asks to test (section 4.2). 96 is Android's monochrome notification badge.
SMALL = (16, 24, 32)
BADGE = 96
APPLE = 180          # iOS home screen: opaque square, iOS rounds the corners itself
MASKABLE = 512       # Android adaptive icon: anything outside the middle 80% circle may be cut off
MASKABLE_SHOWN = 256  # drawn at half size so the page stays readable; it's vector, so nothing changes but scale

# Sample team colors, labeled only by color. Like real school colors, they include the hard cases:
# navy and maroon vanish on dark, gold is too light for white, sky blue is too light for text on white.
SAMPLES = [
    ("red", "#C8102E"), ("navy", "#002855"), ("gold", "#FFC72C"), ("forest green", "#154734"),
    ("purple", "#4E2A84"), ("orange", "#FF6A13"), ("maroon", "#7A0019"), ("sky blue", "#5BC2E7"),
]
# Two teams in one game: a clear pair, a too-close pair where the second team has another color to
# switch to, and a too-close pair where it doesn't (neutral ink, dashed line)
PAIRS = [
    (("red", "#C8102E", None), ("navy", "#002855", None)),
    (("red", "#C8102E", None), ("dark red", "#9D2235", "#002855")),
    (("red", "#C8102E", None), ("dark red", "#9D2235", None)),
]
# One made-up game for the chart mock, as (minute, first team's win chance)
GAME = [(0, 0.55), (4, 0.60), (9, 0.50), (14, 0.38), (19, 0.27), (24, 0.30), (28, 0.42), (31, 0.58),
        (36, 0.70), (40, 0.80), (44, 0.68), (47, 0.50), (51, 0.40), (55, 0.57), (60, 0.72)]


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def esc(s):
    return html.escape(str(s), quote=True)


def prose(s):
    """Escaped text with any --token-name shown as code (Barlow would join the "--" into a dash)."""
    return re.sub(r"(--[A-Za-z][\w-]*)", r"<code>\1</code>", esc(s))


def ratio(x):
    return f"{x:.2f}:1"


def status_short(brand):
    """The name's status in a few words for the page title: the part of brand.json's status before any colon."""
    return brand["status"].split(":")[0].strip()


def s_fit(brand):
    """How the wave-s concept fits the current name, worked out from the wordmark rather than written in."""
    word, name = brand["wordmark"].lower(), brand["name"]
    if word.startswith("s"):
        return f"{name} starts with s, so it can stand in for the whole word."
    if "s" in word:
        return f"in {name} the s is in the middle of the word, so it is the weakest fit unless the name changes again."
    return f"{name} has no s, so it is the weakest fit unless the name changes again."


def logo_note(note, brand):
    return note.format(name=brand["name"], s_fit=s_fit(brand))


# ---- surfaces -------------------------------------------------------------------------------------------

def surfaces(tokens):
    """The backgrounds team colors are tested on, taken from the tokens so the two never disagree. The
    board is dark in both themes but not the same dark, so both are tested."""
    light, dark = tokens["color"]["light"], tokens["color"]["dark"]
    return {"light": light["surface"], "dark": dark["surface"],
            "board": light["board"], "board-dark": dark["board"]}


SURFACE_LABEL = {"light": "Light surface", "dark": "Dark surface", "board": "Board (light theme)",
                 "board-dark": "Board (dark theme)"}
# Which theme's neutral text reads on each surface (for the small print in each tile)
SURFACE_THEME = {"light": "light", "dark": "dark", "board": "dark", "board-dark": "dark"}


# ---- CSS ------------------------------------------------------------------------------------------------

def font_faces(tokens):
    return "\n".join(
        f'@font-face{{font-family:"{f["family"]}";font-style:normal;font-weight:{f["weight"]};'
        f'font-display:swap;src:url({FONTS}{f["file"]}) format("woff2")}}'
        for f in tokens["font"]["faces"])


def scoped(tokens):
    """.on-light and .on-dark: a fixed theme for one tile, whatever the page's own theme is, so every
    logo and swatch is always shown on both."""
    out = []
    for theme in make_tokens.THEMES:
        body = "".join(f"--{k}:{v};" for k, v in tokens["color"][theme].items())
        out.append(f".on-{theme}{{{body}color-scheme:{theme};color:var(--ink);background:var(--bg)}}")
    return "\n".join(out)


PAGE_CSS = """
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:var(--type-body);padding:var(--space-6) var(--space-4) var(--space-16)}
.wrap{max-width:1120px;margin:0 auto;display:flex;flex-direction:column;gap:var(--space-6)}
header.top{display:flex;justify-content:space-between;align-items:flex-start;gap:var(--space-4);flex-wrap:wrap}
.wordmark{font:600 2.5rem/1 var(--font-body);letter-spacing:-0.01em;margin:0}
.status{font:var(--type-small);color:var(--ink-2);margin:var(--space-1) 0 0}
.status b{color:var(--caution);font-weight:600}
.themes{display:flex;gap:var(--space-1);background:var(--sunken);border-radius:var(--radius-pill);padding:var(--space-1)}
.themes button{font:var(--type-label);color:var(--ink);background:none;border:0;border-radius:var(--radius-pill);padding:var(--space-2) var(--space-3);cursor:pointer}
.themes button[aria-pressed="true"]{background:var(--accent);color:var(--on-accent)}
.themes button:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
section.panel{background:var(--surface);border:1px solid var(--line);border-radius:var(--radius-md);padding:var(--space-5);display:flex;flex-direction:column;gap:var(--space-4);min-width:0}
h2{font:var(--type-headline);margin:0}
h3{font:var(--type-title);margin:0}
p{margin:0}
.lede{color:var(--ink-2);font:var(--type-small);max-width:72ch}
.grid{display:grid;gap:var(--space-3)}
/* logos */
.concept{display:flex;flex-direction:column;gap:var(--space-3);border-top:1px solid var(--line);padding-top:var(--space-4)}
.sizes{display:flex;align-items:flex-end;gap:var(--space-4);padding:var(--space-4);border-radius:var(--radius-md);overflow-x:auto;border:1px solid var(--line)}
.size{display:flex;flex-direction:column;align-items:center;gap:var(--space-2);flex:none}
.size small{font:var(--type-caption);color:var(--ink-2);white-space:nowrap}
.logo .ink[fill]:not([fill="none"]){fill:var(--ink)}
.logo .ink[stroke]{stroke:var(--ink)}
.logo .tide[fill]:not([fill="none"]){fill:var(--accent)}
.logo .tide[stroke]{stroke:var(--accent)}
.mono .ink[fill]:not([fill="none"]),.mono .tide[fill]:not([fill="none"]){fill:currentColor}
.mono .ink[stroke],.mono .tide[stroke]{stroke:currentColor}
.mono{color:var(--ink)}
.tile{display:flex;align-items:center;justify-content:center;position:relative;flex:none}
.tile.apple{background:var(--surface);border-radius:22.5%;box-shadow:0 0 0 1px var(--line)}
.on-dark .tile.apple,.on-dark .tile.mask{background:var(--board)}
.tile.mask{background:var(--surface);box-shadow:0 0 0 1px var(--line)}
.tile.mask::after{content:"";position:absolute;left:10%;top:10%;width:80%;height:80%;border-radius:50%;border:2px dashed var(--line-strong);pointer-events:none}
/* wordmark */
.lockups{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr));gap:var(--space-3)}
.lockup{display:flex;align-items:center;gap:var(--space-3);padding:var(--space-6);border-radius:var(--radius-md);border:1px solid var(--line)}
.lockup .word{font:600 2.75rem/1 var(--font-body);letter-spacing:-0.01em}
.lockup .tag{font:var(--type-small);color:var(--ink-2)}
/* swatches */
.swatches{grid-template-columns:repeat(auto-fill,minmax(min(320px,100%),1fr));padding:var(--space-4);border-radius:var(--radius-md);border:1px solid var(--line)}
.swatch{display:flex;gap:var(--space-3);align-items:flex-start;min-width:0}
.chip-color{width:44px;height:44px;border-radius:var(--radius-sm);box-shadow:inset 0 0 0 1px rgba(127,127,127,.45);flex:none}
.swatch .name{font:var(--type-label)}
/* token names in a code font: Barlow joins "--" into a dash, which would misspell them */
code,.code{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:.92em;font-variant-ligatures:none}
.swatch .hex{font:var(--type-caption);color:var(--ink-2);font-variant-numeric:tabular-nums}
.swatch ul{list-style:none;margin:var(--space-1) 0 0;padding:0;font:var(--type-caption);color:var(--ink-2);font-variant-numeric:tabular-nums}
.swatch .fail{color:var(--negative);font-weight:600}
.swatch .note{font:var(--type-caption);color:var(--ink-2);margin-top:var(--space-1)}
/* type, space, radius */
.type-row{display:grid;grid-template-columns:150px 1fr;gap:var(--space-4);align-items:baseline;border-top:1px solid var(--line);padding-top:var(--space-2)}
.type-row small{font:var(--type-caption);color:var(--ink-2);font-variant-numeric:tabular-nums}
.tnum{font-variant-numeric:tabular-nums}
.scale{display:flex;flex-wrap:wrap;gap:var(--space-4);align-items:flex-end}
.scale div{display:flex;flex-direction:column;gap:var(--space-1);align-items:flex-start;font:var(--type-caption);color:var(--ink-2)}
.bar{display:block;background:var(--accent);height:12px}
.box{display:block;width:56px;height:56px;border:2px solid var(--line-strong);background:var(--sunken)}
/* team colors */
.teams{display:grid;grid-template-columns:110px repeat(4,minmax(0,1fr));gap:var(--space-2);align-items:stretch}
.teams .head{font:var(--type-label);color:var(--ink-2);align-self:end}
.teams .rowname{font:var(--type-label);display:flex;flex-direction:column;gap:var(--space-1);justify-content:center}
.teams .rowname span{display:flex;align-items:center;gap:var(--space-2);font:var(--type-caption);color:var(--ink-2)}
.dot{width:14px;height:14px;border-radius:50%;flex:none;display:inline-block;box-shadow:0 0 0 1px rgba(127,127,127,.6)}
.cell{border-radius:var(--radius-sm);box-shadow:inset 0 0 0 1px rgba(127,127,127,.35);padding:var(--space-3);display:flex;flex-direction:column;gap:var(--space-2);min-width:0}
.cell .line1{display:flex;align-items:center;gap:var(--space-2);flex-wrap:wrap}
.cell .tname{font:var(--type-label)}
.cell .pill{font:var(--type-caption);font-weight:600;padding:2px var(--space-2);border-radius:var(--radius-pill)}
.cell .mark{height:4px;border-radius:2px}
.cell .sw{width:14px;height:14px;border-radius:3px;flex:none}
.cell .sw.outlined{box-shadow:0 0 0 1.5px var(--fine)}
.cell .fine{font:var(--type-caption);color:var(--fine);font-variant-numeric:tabular-nums}
/* swing charts */
.charts{grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr))}
.chart{border-radius:var(--radius-sm);box-shadow:inset 0 0 0 1px rgba(127,127,127,.35);padding:var(--space-3);display:flex;flex-direction:column;gap:var(--space-2);min-width:0}
.chart svg{width:100%;height:auto;display:block;font-family:var(--font-body)}
.chart .fine{font:var(--type-caption);color:var(--fine)}
footer{font:var(--type-caption);color:var(--ink-2)}
@media (max-width:700px){.teams{grid-template-columns:repeat(2,minmax(0,1fr))}.teams .head{display:none}.teams .rowname{grid-column:1/-1}}
"""

# Sets the page theme from ?theme= and the buttons; "system" removes the attribute so tokens.css follows the phone
SCRIPT = """
(function(){
  var root=document.documentElement;
  function set(t){
    if(t==="light"||t==="dark"){root.setAttribute("data-theme",t)}else{root.removeAttribute("data-theme");t="system"}
    var bs=document.querySelectorAll(".themes button");
    for(var i=0;i<bs.length;i++){bs[i].setAttribute("aria-pressed",String(bs[i].value===t))}
  }
  var m=/[?&]theme=(light|dark|system)/.exec(location.search);
  set(m?m[1]:"system");
  document.addEventListener("click",function(e){var b=e.target.closest&&e.target.closest(".themes button");if(b)set(b.value)});
  document.addEventListener("DOMContentLoaded",function(){set(root.getAttribute("data-theme")||"system")});
})();
"""


# ---- logos ----------------------------------------------------------------------------------------------

def inline_svg(svg, size, uid):
    """A logo file ready to drop into the page at a given size: no XML namespace (HTML doesn't need it,
    and it keeps URLs out of the page), no comments, and ids made unique so many copies can share a page."""
    svg = re.sub(r"<!--.*?-->", "", svg, flags=re.S)
    svg = re.sub(r'\s+xmlns="[^"]*"', "", svg)
    svg = re.sub(r'\swidth="[^"]*"\s+height="[^"]*"', f' width="{size}" height="{size}"', svg, count=1)
    svg = re.sub(r'<svg ', '<svg class="logo" role="img" ', svg, count=1)
    for ident in re.findall(r'id="([^"]+)"', svg):
        svg = svg.replace(f'id="{ident}"', f'id="{ident}-{uid}"').replace(f"url(#{ident})", f"url(#{ident}-{uid})")
    return "\n".join(line.rstrip() for line in svg.strip().splitlines() if line.strip())


def logo_row(svg, theme, key):
    cells = []
    for n in SMALL:
        cells.append(f'<div class="size">{inline_svg(svg, n, f"{key}-{theme}-{n}")}<small>{n}</small></div>')
    cells.append(f'<div class="size"><span class="mono">{inline_svg(svg, BADGE, f"{key}-{theme}-badge")}</span>'
                 f'<small>{BADGE} badge, one color</small></div>')
    inner = round(APPLE * 0.64)
    cells.append(f'<div class="size"><div class="tile apple" style="width:{APPLE}px;height:{APPLE}px">'
                 f'{inline_svg(svg, inner, f"{key}-{theme}-apple")}</div><small>{APPLE} iOS, opaque</small></div>')
    inner = round(MASKABLE_SHOWN * 0.72)
    cells.append(f'<div class="size"><div class="tile mask" style="width:{MASKABLE_SHOWN}px;height:{MASKABLE_SHOWN}px">'
                 f'{inline_svg(svg, inner, f"{key}-{theme}-mask")}</div>'
                 f'<small>{MASKABLE} maskable (half size; dashed = 80% safe zone)</small></div>')
    label = "On light" if theme == "light" else "On dark"
    return f'<div class="sizes on-{theme}" aria-label="{label}">\n' + "\n".join(cells) + "\n</div>"


def logos_section(brand):
    parts = ['<section class="panel" id="logos"><h2>Logo concepts</h2>',
             '<p class="lede">Concepts to judge, not final art. Each is a hand-written 64 &times; 64 SVG with at most '
             'two colors (ink and tide teal; on dark they switch to the dark theme’s ink and teal). Sizes are '
             'the ones the plan asks to test. Show them to three parents before choosing.</p>']
    for fname, name, note in LOGOS:
        svg = read(os.path.join(DESIGN, fname))
        key = fname.split(".")[0]
        parts.append(f'<div class="concept"><h3>{esc(name)}</h3><p class="lede">{esc(logo_note(note, brand))} '
                     f'<span class="tnum">(design/{esc(fname)})</span></p>')
        for theme in make_tokens.THEMES:
            parts.append(logo_row(svg, theme, key))
        parts.append("</div>")
    parts.append("</section>")
    return "\n".join(parts)


def wordmark_section(brand):
    svg = read(os.path.join(DESIGN, LOGOS[0][0]))
    tiles = []
    for theme in make_tokens.THEMES:
        tiles.append(f'<div class="lockup on-{theme}">{inline_svg(svg, 56, f"word-{theme}")}'
                     f'<div><div class="word">{esc(brand["wordmark"])}</div>'
                     f'<div class="tag">{esc(brand["tagline"])}</div></div></div>')
    return ('<section class="panel" id="wordmark"><h2>Wordmark</h2>'
            '<p class="lede">Lowercase, Barlow SemiBold, shown here with concept A. This is live text; the '
            'final wordmark gets converted to outlines so it never waits on a font download.</p>'
            f'<div class="lockups">{"".join(tiles)}</div></section>')


# ---- color tokens ---------------------------------------------------------------------------------------

def colors_section(tokens):
    results = make_tokens.check(tokens)
    notes = tokens.get("color_notes", {})
    parts = ['<section class="panel" id="colors"><h2>Color tokens</h2>',
             '<p class="lede">Every role in both themes, with each contrast rule it is part of, measured by '
             'formula (WCAG 2.x). Text needs 4.5:1, control borders 3:1. make_tokens.py refuses to write '
             'tokens.css if any of these fail.</p>']
    for theme in make_tokens.THEMES:
        parts.append(f'<h3>{"Light" if theme == "light" else "Dark"}</h3>')
        cards = []
        for role, value in tokens["color"][theme].items():
            mine = [r for r in results if r["theme"] == theme and role in (r["fg"], r["on"])]
            lines = []
            for r in mine:
                verdict = "pass" if r["ok"] else "FAIL"
                cls = "" if r["ok"] else ' class="fail"'
                shown = "missing" if r["ratio"] is None else ratio(r["ratio"])
                lines.append(f'<li{cls}>{esc(r["fg"])} on {esc(r["on"])}: {shown}, min {r["min"]:g}, {verdict}</li>')
            if not lines:
                lines.append("<li>no contrast rule</li>")
            note = f'<div class="note">{prose(notes[role])}</div>' if role in notes and theme == "light" else ""
            cards.append(f'<div class="swatch"><span class="chip-color" style="background:{value}"></span>'
                         f'<div><div class="name"><code>--{esc(role)}</code></div><div class="hex">{value}</div>'
                         f'<ul>{"".join(lines)}</ul>{note}</div></div>')
        parts.append(f'<div class="grid swatches on-{theme}">' + "\n".join(cards) + "</div>")
    parts.append("</section>")
    return "\n".join(parts)


# ---- type, spacing, radius, motion ----------------------------------------------------------------------

TYPE_SAMPLE = {
    "caption": "Updated 2 minutes ago",
    "small": "Live stats haven’t updated in 4 minutes. The score may be behind.",
    "body": "A 70% favorite still loses 3 times in 10.",
    "label": "Following",
    "title": "Third period, 12:41",
    "headline": "Favored, 64% win chance",
    "score": "3–2",
}


def type_section(tokens):
    rows = []
    for name, t in tokens["type"].items():
        family = tokens["font"][t["font"]][0]
        sample = esc(TYPE_SAMPLE.get(name, "The swing of a game"))
        rows.append(f'<div class="type-row"><small><code>--type-{esc(name)}</code><br>{esc(family)} {t["weight"]}, '
                    f'{t["size"]}/{t["line"]:g}</small><div class="tnum" style="font:var(--type-{esc(name)})">{sample}</div></div>')
    space = "".join(f'<div><span class="bar" style="width:{px}px"></span><code>--space-{esc(k)}</code> {px}</div>'
                    for k, px in tokens["space"].items() if px)
    radius = "".join(f'<div><span class="box" style="border-radius:{min(px, 28)}px"></span><code>--radius-{esc(k)}</code> {px}</div>'
                     for k, px in tokens["radius"].items())
    motion = ", ".join(f"<code>--duration-{esc(k)}</code> {ms} ms" for k, ms in tokens["motion"]["duration"].items())
    easing = ", ".join(f"<code>--ease-{esc(k)}</code> {esc(v)}" for k, v in tokens["motion"]["easing"].items())
    return ('<section class="panel" id="type"><h2>Type</h2>'
            f'<p class="lede">{prose(tokens["type_note"])} {prose(tokens["font"]["faces_note"])}</p>'
            + "\n".join(rows) +
            '<h3>Spacing</h3><p class="lede">' + prose(tokens["space_note"]) + '</p>'
            f'<div class="scale">{space}</div>'
            f'<h3>Corners</h3><div class="scale">{radius}</div>'
            f'<h3>Motion</h3><p class="lede">{motion}. {easing}. {prose(tokens["motion"]["reduced_note"])}</p>'
            '</section>')


# ---- team colors ----------------------------------------------------------------------------------------

def fine_color(tokens, surface):
    """The quiet text color that reads on a surface: ink-2 for page surfaces, on-board-2 for the board."""
    theme = tokens["color"][SURFACE_THEME[surface]]
    return theme["on-board-2"] if surface.startswith("board") else theme["ink-2"]


def per_surface(theme):
    """colorkit.derive_theme's results for each surface, as {surface name: colors}. Today they sit under
    "on"; if colorkit moves them, take whichever entry maps surface names to dicts that have an ink color,
    so this page keeps working while colorkit changes."""
    if isinstance(theme.get("on"), dict):
        return theme["on"]
    for value in theme.values():
        if isinstance(value, dict) and value and all(isinstance(v, dict) and "ink" in v for v in value.values()):
            return value
    raise KeyError("colorkit.derive_theme returned no per-surface colors")


def team_colors(theme, surface):
    """One surface's team colors. Only ink, mark, chip and on_chip are relied on; the flags and notes
    (fallback, moved, outlined, dashed, switched) are read if colorkit gives them and default to off."""
    d = per_surface(theme)[surface]
    return dict(d, swatch=d.get("swatch", d["mark"]))


def team_cell(tokens, surface, bg, name, d):
    fine = fine_color(tokens, surface)
    if d.get("fallback"):
        how = "too far from the team color: neutral ink, outlined swatch"
    elif d.get("moved"):
        how = f"nudged {d['moved']:.2f} (OKLab)" + (f" from {d['from']}" if d.get("from") else "")
    else:
        how = "used as is"
    outlined = " outlined" if d.get("outlined") else ""
    # Ratios measured here, not read from colorkit, so the numbers shown are always for these exact colors
    ink_r, mark_r = colorkit.contrast(d["ink"], bg), colorkit.contrast(d["mark"], bg)
    chip_r = colorkit.contrast(d["on_chip"], d["chip"])
    return (f'<div class="cell" style="background:{bg};--fine:{fine}">'
            f'<div class="line1"><span class="sw{outlined}" style="background:{d["swatch"]}"></span>'
            f'<span class="tname" style="color:{d["ink"]}">{esc(name.capitalize())}</span>'
            f'<span class="pill" style="background:{d["chip"]};color:{d["on_chip"]}">{esc(name.capitalize())}</span></div>'
            f'<div class="mark" style="background:{d["mark"]}"></div>'
            f'<div class="fine">text {d["ink"]} {ratio(ink_r)} &middot; line {d["mark"]} {ratio(mark_r)}'
            f' &middot; pill text {ratio(chip_r)}</div>'
            f'<div class="fine">{esc(how)}</div></div>')


def teams_section(tokens):
    surf = surfaces(tokens)
    head = '<div class="head"></div>' + "".join(f'<div class="head">{esc(SURFACE_LABEL[k])} {v}</div>' for k, v in surf.items())
    rows = []
    for name, hexcolor in SAMPLES:
        theme = colorkit.derive_theme(hexcolor, None, surf)
        rows.append(f'<div class="rowname">{esc(name.capitalize())}<span><i class="dot" style="background:{hexcolor}"></i>{hexcolor}</span></div>')
        for key, bg in surf.items():
            rows.append(team_cell(tokens, key, bg, name, team_colors(theme, key)))
    return ('<section class="panel" id="teams"><h2>Team colors</h2>'
            '<p class="lede">What design/colorkit.py makes of eight sample colors (labeled by color only) on '
            'each surface: team-colored text (4.5:1), chart line (3:1), and a filled pill with readable text. '
            'A color is nudged lighter or darker, keeping its hue; if it would have to move too far to still '
            'look like itself, it falls back to our neutral ink. Team color stays a small accent next to a '
            'plain-text name.</p>'
            f'<div class="teams">{head}{"".join(rows)}</div></section>')


# ---- swing chart mock -----------------------------------------------------------------------------------

def swing_chart(tokens, surface, bg, a, b, uid):
    """One game's win chance as a line, with the area between it and 50% filled in the favored team's
    color at 18%: the team above the line is favored there, the team below it there. Same idea as
    web/game.js drawChart, drawn as SVG so the page needs no script."""
    W, H, padL, padR, padT, padB = 320, 150, 36, 12, 24, 24
    theme = tokens["color"][SURFACE_THEME[surface]]
    on_board = surface.startswith("board")
    ink = theme["on-board"] if on_board else theme["ink"]
    fine = theme["on-board-2"] if on_board else theme["ink-2"]
    rule = theme["on-board-2"] if on_board else theme["line-strong"]
    now = theme["live-on-board"] if on_board else theme["live"]     # the dot is the live moment

    def X(t):
        return padL + t / 60 * (W - padL - padR)

    def Y(p):
        return padT + (1 - p) * (H - padT - padB)

    pts = " ".join(f"{X(t):.1f},{Y(p):.1f}" for t, p in GAME)
    mid = Y(0.5)
    area = f"{pts} {X(GAME[-1][0]):.1f},{mid:.1f} {X(GAME[0][0]):.1f},{mid:.1f}"
    last = GAME[-1]
    dash_a = ' stroke-dasharray="5 4"' if a.get("dashed") else ""
    dash_b = ' stroke-dasharray="5 4"' if b.get("dashed") else ""
    return f"""<svg viewBox="0 0 {W} {H}" role="img" aria-label="Win chance chart: {esc(a['label'])} favored above the line, {esc(b['label'])} below">
<defs><clipPath id="top-{uid}"><rect x="0" y="0" width="{W}" height="{mid:.1f}"/></clipPath>
<clipPath id="bot-{uid}"><rect x="0" y="{mid:.1f}" width="{W}" height="{H - mid:.1f}"/></clipPath></defs>
<polygon points="{area}" fill="{a['mark']}" fill-opacity="0.18" clip-path="url(#top-{uid})"/>
<polygon points="{area}" fill="{b['mark']}" fill-opacity="0.18" clip-path="url(#bot-{uid})"/>
<line x1="{padL}" y1="{mid:.1f}" x2="{W - padR}" y2="{mid:.1f}" stroke="{rule}" stroke-width="1.5" stroke-dasharray="4 4"/>
<text x="{padL - 6}" y="{mid + 4:.1f}" text-anchor="end" font-size="11" fill="{fine}">50%</text>
<line x1="{padL}" y1="{padT - 9}" x2="{padL + 14}" y2="{padT - 9}" stroke="{a['mark']}" stroke-width="3"{dash_a}/>
<text x="{padL + 20}" y="{padT - 5}" font-size="12" font-weight="600" fill="{a['ink']}">&#9650; {esc(a['label'])} favored</text>
<line x1="{padL}" y1="{H - padB + 11}" x2="{padL + 14}" y2="{H - padB + 11}" stroke="{b['mark']}" stroke-width="3"{dash_b}/>
<text x="{padL + 20}" y="{H - padB + 15}" font-size="12" font-weight="600" fill="{b['ink']}">&#9660; {esc(b['label'])} favored</text>
<polyline points="{pts}" fill="none" stroke="{ink}" stroke-width="2.25" stroke-linejoin="round" stroke-linecap="round"/>
<circle cx="{X(last[0]):.1f}" cy="{Y(last[1]):.1f}" r="4.5" fill="{now}" stroke="{bg}" stroke-width="2"/>
</svg>"""


def pair_note(b, b_name, b_second):
    if b.get("switched"):
        return f"Too close to the first team, so {b_name} switched to its other color ({b_second})."
    if b.get("dashed"):
        return f"Too close, and {b_name} has no other usable color: neutral ink and a dashed line."
    if b.get("fallback"):
        return f"{b_name.capitalize()} can't be made readable here without losing its look: neutral ink."
    return "Different enough: each team keeps its own color."


def charts_section(tokens):
    surf = surfaces(tokens)
    shown = ("light", "dark", "board")
    parts = ['<section class="panel" id="swing"><h2>Swing chart, two teams</h2>',
             '<p class="lede">The signature visual. The line is the first team’s win chance; where it is '
             'above 50% the gap fills with the first team’s color at 18%, below 50% with the second’s. '
             'Arrows and words say who is favored, so color is never the only signal. The dot is now. '
             'When two teams’ colors are too close, colorkit.separate() changes the second team.</p>']
    for i, ((an, ah, a2), (bn, bh, b2)) in enumerate(PAIRS):
        ta = colorkit.derive_theme(ah, a2, surf)
        tb = colorkit.separate(ta, colorkit.derive_theme(bh, b2, surf))
        title = f"{an.capitalize()} {ah} vs {bn} {bh}" + (f" (second color {b2})" if b2 else "")
        parts.append(f"<h3>{esc(title)}</h3><div class=\"grid charts\">")
        for key in shown:
            bg = surf[key]
            a = dict(team_colors(ta, key), label=an.capitalize())
            b = dict(team_colors(tb, key), label=bn.capitalize())
            note = pair_note(b, bn, b2)
            parts.append(f'<div class="chart" style="background:{bg};--fine:{fine_color(tokens, key)}">'
                         f'{swing_chart(tokens, key, bg, a, b, f"p{i}-{key}")}'
                         f'<div class="fine">{esc(SURFACE_LABEL[key])}: {esc(note)}</div></div>')
        parts.append("</div>")
    parts.append("</section>")
    return "\n".join(parts)


# ---- the page -------------------------------------------------------------------------------------------

def page(tokens, brand):
    name = brand["name"]
    tokens_css = make_tokens.css(tokens)
    return f"""<!doctype html>
<!-- GENERATED by tools/make_style.py from design/tokens.json, design/logo-*.svg, design/brand.json and
     design/colorkit.py. Don't edit this file: change those and rerun the script. -->
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>{esc(name)} style ({esc(status_short(brand))})</title>
<script>{SCRIPT.strip()}</script>
<style>
{font_faces(tokens)}
{tokens_css.strip()}
{scoped(tokens)}
{PAGE_CSS.strip()}
</style>
</head>
<body>
<div class="wrap">
<header class="top">
<div><h1 class="wordmark">{esc(brand["wordmark"])}</h1>
<p class="status">Style page. <b>{esc(brand["status"])}.</b> {esc(brand["description"])}</p></div>
<div class="themes" role="group" aria-label="Page theme">
<button type="button" value="system">System</button><button type="button" value="light">Light</button><button type="button" value="dark">Dark</button>
</div>
</header>
{logos_section(brand)}
{wordmark_section(brand)}
{colors_section(tokens)}
{type_section(tokens)}
{teams_section(tokens)}
{charts_section(tokens)}
<footer>{esc(brand["independence"])} Generated from the design folder; open with ?theme=light or ?theme=dark to fix the page theme.</footer>
</div>
</body>
</html>
"""


def write(path, text):
    with open(path, "wb") as f:
        f.write(text.encode("utf-8"))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Write the living style page, design/style.html.")
    ap.add_argument("--out", default=DESIGN, help="folder to write style.html into")
    args = ap.parse_args(argv)
    tokens = make_tokens.load()
    bad = make_tokens.failures(tokens)
    if bad:
        # Still write the page (it shows failures in red), but say so and exit non-zero
        print(f"{len(bad)} token pair(s) fail contrast: see python3 tools/make_tokens.py", file=sys.stderr)
    with open(os.path.join(DESIGN, "brand.json"), encoding="utf-8") as f:
        brand = json.load(f)
    os.makedirs(args.out, exist_ok=True)
    path = os.path.join(args.out, "style.html")
    write(path, page(tokens, brand))
    print(f"wrote {path}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
