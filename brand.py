#!/usr/bin/env python3
"""The product's name and wording for one build, from design/brand.json (the only place they live).

  python3 brand.py [target]     prints what a build for that target would use

load() picks the build target (flags.json "brand_target", else "legacy": the build for the current web
address) and returns its name, short name, home-screen title and wordmark from brand.json's
targets.<target>, plus the shared description and independence line, and the app's theme colors from
design/tokens.json.

It fails closed: anything missing or empty raises BrandError. It never falls back to brand.json's
top-level "name" or to any name written in code, so a build can't publish a name nobody chose.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_TARGET = "legacy"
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


def default_target(root=HERE):
    """flags.json "brand_target" if it's set, else "legacy". A flags.json that exists but can't be read
    is an error, not a reason to guess."""
    p = os.path.join(root, "flags.json")
    if not os.path.exists(p):
        return DEFAULT_TARGET
    flags = _read_json(p, "flags.json")
    t = flags.get("brand_target", DEFAULT_TARGET) if isinstance(flags, dict) else None
    if not isinstance(t, str) or not t.strip():
        raise BrandError('flags.json "brand_target" must be a target name from design/brand.json')
    return t.strip()


def load(target=None, root=HERE):
    """{name, short_name, apple_title, wordmark, description, independence, theme_color,
    background_color, target} for one build. Raises BrandError if anything is missing."""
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
    try:
        print(json.dumps(load(sys.argv[1] if len(sys.argv) > 1 else None), indent=2, ensure_ascii=False))
    except BrandError as e:
        sys.exit(f"brand: {e}")
