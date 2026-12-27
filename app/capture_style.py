"""How the next mark on a boxed picture looks (capture_marks.py): colours, sizes and lines of
each kind, what the style card (capture_inspector.py) offers, and keeping the last ones in
<data>/capture_style.json. Pure data: no window, nothing of the picture."""

from __future__ import annotations

import copy
import json
import logging
import math
import os
import re
from pathlib import Path
from typing import Any

log = logging.getLogger("flit")

COLOURS = (
    "#E0555A", "#E8833A", "#EEC04A", "#3FA877", "#5285D6", "#8A6BD1", "#D8649B", "#FFFFFF", "#94A1B8", "#1F2937",
)
TEAL = "#2BA7B5"  # takes the place of "none" where a colour is needed
STROKES_DIP = (1, 2, 3, 4, 5, 6, 8, 10, 12, 16)
# The sizes the wheel, [ and ] go through; the field takes any between the first and the last.
SIZES_DIP: dict[str, tuple[int, ...]] = {
    "rect": STROKES_DIP, "arrow": STROKES_DIP, "pen": STROKES_DIP,
    "marker": (8, 10, 12, 14, 18, 22, 26, 32, 40, 48, 64),
    "number": (16, 18, 20, 23, 26, 30, 36, 42, 50, 60),
    "text": (10, 12, 14, 16, 18, 20, 24, 28, 32, 36, 42, 48, 56, 64, 80, 96),
    # A tile is about as tall as a line of screen text or taller: no letter keeps its shape.
    "mosaic": (12, 14, 16, 20, 24, 28, 32, 40),
}
# The common sizes and strengths the style card offers as buttons.
PRESETS: dict[tuple[str, str], tuple[int, ...]] = {
    **{(kind, "size"): (2, 4, 6, 10, 16) for kind in ("rect", "arrow", "pen")},
    ("marker", "size"): (14, 22, 32, 48, 64),
    ("number", "size"): (18, 26, 36, 50, 60),
    ("text", "size"): (16, 24, 32, 48, 64),
    ("mosaic", "size"): (12, 16, 24, 32, 40),
    ("marker", "alpha"): (20, 38, 60, 80, 100),
    ("rect", "alpha"): (10, 25, 50, 75, 100),
    ("spotlight", "alpha"): (30, 45, 60, 75, 90),
}
ROUNDS_DIP = (0, 6, 16)  # a box's corners: square, round, very round

# "" is no colour. `size` in DIPs, `alpha` in percent.
FIRST: dict[str, dict[str, Any]] = {
    "rect": {"line": "#E0555A", "fill": "", "size": 4, "alpha": 25, "dash": 0, "round": 1},
    "arrow": {"line": "#E0555A", "size": 4, "dash": 0, "ends": 1},
    "pen": {"line": "#E0555A", "size": 4},
    "marker": {"line": "#EEC04A", "size": 22, "alpha": 38},  # a red highlighter is no use
    "number": {"line": "#E0555A", "size": 26},
    "text": {"line": "#1F2937", "fill": "#FFFFFF", "edge": "", "size": 24},
    "mosaic": {"size": 16},
    "spotlight": {"alpha": 45},  # as dark as around the box
}
LIMITS = {"alpha": (5, 100), "dash": (0, 2), "round": (0, 2), "ends": (0, 2)}
# The panel as the user has pulled it, in DIPs: its width, how much taller than two lines of
# the words, and whether it is open that far.
PANEL = {"wide": 480, "more": 0, "open": 0}
PANEL_LIMITS = {"wide": (480, 4000), "more": (0, 4000), "open": (0, 1)}
# Kinds that take over what is chosen for one of them.
SHARED = {"line": ("rect", "arrow", "pen", "number"), "size": ("rect", "arrow", "pen")}
_HEX = re.compile(r"#[0-9A-F]{6}")


def limits(kind: str, key: str) -> tuple[int, int]:
    if kind == "panel":
        return PANEL_LIMITS[key]
    if key == "size":
        return SIZES_DIP[kind][0], SIZES_DIP[kind][-1]
    return (10, 90) if (kind, key) == ("spotlight", "alpha") else LIMITS[key]


def may_be_none(kind: str, key: str) -> bool:
    return (kind, key) in (("rect", "line"), ("rect", "fill"), ("text", "fill"), ("text", "edge"))


def hex_colour(text: str) -> str:
    """"#1ab" or "11aabb" as "#11AABB", "" when it is no colour."""
    digits = text.strip().lstrip("#").upper()
    if len(digits) == 3:
        digits = "".join(c * 2 for c in digits)
    return f"#{digits}" if _HEX.fullmatch(f"#{digits}") else ""


def _checked(kind: str, key: str, value: Any, first: Any) -> Any:
    if isinstance(first, str):
        if value == "" and may_be_none(kind, key):
            return ""
        return hex_colour(value) or first if isinstance(value, str) else first
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return first
    low, high = limits(kind, key)
    return int(round(value)) if low <= value <= high else first


def clean(raw: Any) -> dict[str, dict[str, Any]]:
    """Every kind with every field, whatever was in the file."""
    raw = raw if isinstance(raw, dict) else {}
    out = {**copy.deepcopy(FIRST), "panel": dict(PANEL)}
    for kind, fields in out.items():
        saved = raw.get(kind)
        if isinstance(saved, dict):
            for key, first in fields.items():
                fields[key] = _checked(kind, key, saved.get(key), first)
    if not (out["rect"]["line"] or out["rect"]["fill"]):
        out["rect"]["line"] = FIRST["rect"]["line"]
    return out


def put(styles: dict[str, dict[str, Any]], kind: str, key: str, value: Any) -> None:
    """Remember what was chosen, also for the kinds that share it."""
    group = SHARED.get(key, ())
    for other in group if kind in group and value != "" else (kind,):
        styles[other][key] = value


def load(path: Path) -> dict[str, dict[str, Any]]:
    try:
        return clean(json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return clean(None)
    except (OSError, ValueError, RecursionError):
        log.warning("the last mark styles could not be read; starting with the first ones")
        return clean(None)


def save(path: Path, styles: dict[str, dict[str, Any]]) -> None:
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(clean(styles)), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        log.warning("could not save the mark styles", exc_info=True)
        tmp.unlink(missing_ok=True)
