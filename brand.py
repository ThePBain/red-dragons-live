#!/usr/bin/env python3
"""The product's name and wording for one build, from design/brand.json (the only place they live).

  python3 brand.py [target]     prints what a build for that target would use

load() picks the build target (flags.json "brand_target", else "legacy": the build published at the current
web address) and returns its name, short name, home-screen title and wordmark from brand.json's
targets.<target>, plus the shared description and independence line, and the app's theme colors from
design/tokens.json. A preview build (export_site.py --web-only, the screen tests) builds preview_target()
instead: "preview", the working name, unless flags.json picks a target.

It fails closed: anything missing or empty raises BrandError. It never falls back to brand.json's
top-level "name" or to any name written in code, so a build can't publish a name nobody chose.

A build that will be published (load(publish=True): export_site.py's full build, which every publish
runs) also needs the name to be usable: brand.json's "status" starts with "cleared" (a professional
trademark clearance, docs/decisions/0001-name.md), or the owner has approved this target's name for
publishing anyway (targets.<target>.approved_by_owner: true; false or missing means no), or the target
still uses, field for field, exactly the names the site already publishes (brand.json "legacy": name,
short_name, apple_title, wordmark). A target that mixes those with another name never publishes. Previews
(export_site.py --web-only) build with any name.

The switch to a new public name is one edit of targets.legacy: its name, short_name, apple_title and
wordmark set to the new name's (targets.preview has them), and approved_by_owner set to true (RUNBOOK.md).
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_TARGET = "legacy"       # the build published at the current address
PREVIEW_TARGET = "preview"      # a preview build's, when brand.json has it (the working name)
TARGET_FIELDS = ("name", "short_name", "apple_title", "wordmark")
SHARED_FIELDS = ("description", "independence")


class BrandError(RuntimeError):
    """The brand can't be resolved; the build must stop rather than guess a name."""


def _read_json(path, what):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        raise BrandError(f"can't read {what} ({path}): {e}") from None


def _text(d, key, where):
    v = d.get(key) if isinstance(d, dict) else None
    if not isinstance(v, str) or not v.strip():
        raise BrandError(f"{where}.{key} is missing or empty in design/brand.json")
    return v.strip()


def _flag_target(root):
    """flags.json "brand_target", or None when it isn't set. A flags.json that exists but can't be read, or
    a target that isn't a name, is an error, not a reason to guess."""
    p = os.path.join(root, "flags.json")
    if not os.path.exists(p):
        return None
    flags = _read_json(p, "flags.json")
    if isinstance(flags, dict) and "brand_target" not in flags:
        return None
    t = flags.get("brand_target") if isinstance(flags, dict) else None
    if not isinstance(t, str) or not t.strip():
        raise BrandError('flags.json "brand_target" must be a target name from design/brand.json')
    return t.strip()


def default_target(root=HERE):
    """The target a build that will be published uses: flags.json "brand_target" if it's set, else "legacy"."""
    return _flag_target(root) or DEFAULT_TARGET


def preview_target(root=HERE):
    """The target a preview builds: flags.json "brand_target" if it's set, else "preview" when brand.json has
    it (the working name), else "legacy"."""
    t = _flag_target(root)
    if t:
        return t
    b = _read_json(os.path.join(root, "design", "brand.json"), "design/brand.json")
    targets = b.get("targets") if isinstance(b, dict) else None
    return PREVIEW_TARGET if isinstance(targets, dict) and isinstance(targets.get(PREVIEW_TARGET), dict) else DEFAULT_TARGET


def cleared(brand):
    """Is the name cleared for public use? Only when brand.json's "status" says so first ("cleared ...")."""
    status = brand.get("status") if isinstance(brand, dict) else None
    return isinstance(status, str) and status.strip().lower().startswith("cleared")


def public_names(brand):
    """{field: the exact text the site already publishes} for each of TARGET_FIELDS, from brand.json "legacy"
    (a field it leaves out is legacy.name), or {} when there's no legacy name."""
    old = brand.get("legacy") if isinstance(brand, dict) else None
    name = old.get("name") if isinstance(old, dict) else None
    if not isinstance(name, str) or not name.strip():
        return {}
    pick = lambda k: old.get(k) if isinstance(old.get(k), str) and old.get(k).strip() else name
    return {k: pick(k).strip() for k in TARGET_FIELDS}


def _field(t, k):
    v = t.get(k) if isinstance(t, dict) else None
    return v.strip() if isinstance(v, str) else None


def already_public(brand, t):
    """Does this target use, field for field and exactly, the names the site has published for years
    (public_names)? Those need no clearance to keep using, so a build can go on publishing under them while
    a new name waits. Any other text ("Red", "Live", "red dragons") is a different name."""
    old = public_names(brand)
    return bool(old) and isinstance(t, dict) and all(_field(t, k) == old[k] for k in TARGET_FIELDS)


def mixed_names(brand, t):
    """The fields of a target that still carry the site's published names while others don't (a switch to a
    new name left half done), or [] when it's all one or all the other."""
    old = public_names(brand)
    if not old or not isinstance(t, dict):
        return []
    kept = [k for k in TARGET_FIELDS if _field(t, k) == old[k]]
    return kept if 0 < len(kept) < len(TARGET_FIELDS) else []


def publish_problem(brand, target):
    """Why a build of this target mustn't be published, or None if it may be: allowed when the name is cleared
    (status), the owner approved this target's name (approved_by_owner: true), or the target still uses the
    site's current public name (already_public)."""
    t = (brand.get("targets") or {}).get(target) if isinstance(brand, dict) else None
    old = public_names(brand)
    half = mixed_names(brand, t)
    if half:
        rest = [k for k in TARGET_FIELDS if k not in half]
        return (f"targets.{target} mixes the site's current name ({', '.join(half)}) with another ({', '.join(rest)}), "
                f"so it isn't published. Set all four (name, short_name, apple_title, wordmark) to the new name's, or all "
                f"four back to the current ones: " + ", ".join(f'{k} "{v}"' for k, v in old.items()) + ".")
    if cleared(brand) or (isinstance(t, dict) and t.get("approved_by_owner") is True) or already_public(brand, t):
        return None
    name = t.get("name") if isinstance(t, dict) else None
    keep = (f" Or keep the current name until then: targets.{target} " + ", ".join(f'{k} "{v}"' for k, v in old.items())
            + " (brand.json legacy), which publishes as before." if old else "")
    return (f'the name "{name}" isn\'t cleared for public use (design/brand.json status: '
            f'"{brand.get("status") if isinstance(brand, dict) else None}"), so it isn\'t published. To publish it anyway, '
            f"the owner sets targets.{target}.approved_by_owner to true in design/brand.json.{keep} "
            f"A preview (export_site.py --web-only) still builds.")


def moved_to(t, target="legacy"):
    """targets.<target>.moved_to: the app's new https address once it has moved (the build for the old address
    then tells phones where it went, web/app.js movedTo), else None. Anything but a plain https address is an
    error: a mistyped one would send every phone to the wrong place."""
    v = t.get("moved_to") if isinstance(t, dict) else None
    if v is None or v == "":
        return None
    if not isinstance(v, str) or not re.fullmatch(r"https://[^\s\"'<>#]+", v.strip()):
        raise BrandError(f"targets.{target}.moved_to must be the new https:// address (or left out)")
    return v.strip()


def load(target=None, root=HERE, publish=False):
    """{name, short_name, apple_title, wordmark, description, independence, theme_color,
    background_color, moved_to, target} for one build. Raises BrandError if anything is missing, and, for a build
    that will be published (publish=True), if the name isn't cleared or approved (publish_problem)."""
    if target is None:
        target = default_target(root)
    brand = _read_json(os.path.join(root, "design", "brand.json"), "design/brand.json")
    tokens = _read_json(os.path.join(root, "design", "tokens.json"), "design/tokens.json")
    if not isinstance(brand, dict):
        raise BrandError("design/brand.json is not an object")
    targets = brand.get("targets")
    if not isinstance(targets, dict) or not isinstance(targets.get(target), dict):
        raise BrandError(f"design/brand.json has no targets.{target}: set its name deliberately before building")
    t = targets[target]
    out = {"target": target}
    for k in TARGET_FIELDS:
        out[k] = _text(t, k, f"targets.{target}")
    if publish:                 # (after the fields: a missing one is named as such, not as a mix of names)
        problem = publish_problem(brand, target)
        if problem:
            raise BrandError(problem)
    out["moved_to"] = moved_to(t, target)
    for k in SHARED_FIELDS:
        out[k] = _text(brand, k, "brand")
    try:
        board = tokens["color"]["light"]["board"]
    except (KeyError, TypeError):
        board = None
    if not isinstance(board, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", board):
        raise BrandError("design/tokens.json color.light.board is missing or not a #RRGGBB color")
    out["theme_color"] = out["background_color"] = board
    return out


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    try:
        out = load(args[0] if args else None)
        print(json.dumps(out, indent=2, ensure_ascii=False))
        problem = publish_problem(_read_json(os.path.join(HERE, "design", "brand.json"), "design/brand.json"), out["target"])
        print(f"publish: {'allowed' if not problem else 'refused: ' + problem}")
        if not args:
            print(f"previews (export_site.py --web-only) build targets.{preview_target()}: {load(preview_target())['name']}")
    except BrandError as e:
        sys.exit(f"brand: {e}")
