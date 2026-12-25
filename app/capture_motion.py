"""Timings of the capture picker's motion (screen_capture.py), as plain functions of the
seconds since something happened. The curves and springs are the toolbar's
(selection_tooltip.py). Everything here is drawn over a picture that is already frozen:
no effect holds up a key, the drag or an action (DESIGN.md "Boxing the Screen")."""

from __future__ import annotations

import math

from selection_tooltip import EASE_IN, EASE_OUT, SPRING, SPRING_S, cubic_bezier, spring_curve

Rect = tuple[int, int, int, int]
Point = tuple[int, int]

OPEN_S = 0.34  # the dimming spreads from the pointer
LEAVE_S = 0.22  # ...and closes in on the box
WIPE_S = 0.26  # a newly found word's mark is drawn left to right
SCAN_S = 0.70  # the light that crosses a new box once
SCAN_SPAN = 0.34  # its height, of the box's
FLASH_S = 0.20
FLASH = 0.55
PANEL_FADE_S = 0.14
PANEL_FROM = 0.94
HANDLE_STEP_S = 0.018  # between two handles


def reach(centre: Point, screen: Rect) -> float:
    """How far the farthest corner is: a circle this big covers the screen."""
    return max(math.dist(centre, (x, y)) for x in (screen[0], screen[2]) for y in (screen[1], screen[3]))


def open_radius(t: float, full: float) -> float | None:
    """The dimmed circle's radius `t` seconds after opening, None once it covers all."""
    if t >= OPEN_S:
        return None
    return full * cubic_bezier(*EASE_OUT, max(0.0, t) / OPEN_S)


def leave_radius(t: float, full: float) -> float:
    return full * (1.0 - cubic_bezier(*EASE_IN, min(1.0, max(0.0, t) / LEAVE_S)))


def flash_alpha(t: float) -> float:
    """The light over the box as something is done with it: at once, then fading."""
    if t < 0.0 or t >= FLASH_S:
        return 0.0
    return FLASH * (1.0 - cubic_bezier(*EASE_OUT, t / FLASH_S))


def wipe(t: float) -> float:
    return 1.0 if t >= WIPE_S else cubic_bezier(*EASE_OUT, max(0.0, t) / WIPE_S)


def scan_band(t: float, box: Rect) -> tuple[float, float] | None:
    """(top, bottom) of the light crossing `box`, None before and after."""
    if t < 0.0 or t >= SCAN_S:
        return None
    h = box[3] - box[1]
    span = max(24.0, h * SCAN_SPAN)
    bottom = box[1] + (h + span) * cubic_bezier(0.42, 0.0, 0.58, 1.0, t / SCAN_S)
    return bottom - span, bottom


def panel_frame(t: float) -> tuple[float, float]:
    """(scale, opacity) of the panel coming in."""
    if t >= SPRING_S:
        return 1.0, 1.0
    t = max(0.0, t)
    alpha = cubic_bezier(*EASE_OUT, min(1.0, t / PANEL_FADE_S))
    return PANEL_FROM + (1.0 - PANEL_FROM) * spring_curve(t / SPRING_S, SPRING, SPRING_S), alpha


def handle_size(t: float, order: int) -> float:
    """0 -> 1 (a little past it) for the handle that comes `order`-th."""
    return max(0.0, spring_curve(min(1.0, max(0.0, t - order * HANDLE_STEP_S) / SPRING_S), SPRING, SPRING_S))


HANDLES_S = SPRING_S + 7 * HANDLE_STEP_S


def carry_wipes(old: dict[Rect, tuple[float, int]], bars: list[Rect], now: float) -> dict[Rect, tuple[float, int]]:
    """When each mark started and the x it starts from. A mark that grew by a word keeps
    what was drawn of it: only the new part is wiped in."""
    out: dict[Rect, tuple[float, int]] = {}
    for bar in bars:
        kept = old.get(bar)
        if kept is None:
            shown = [
                (o, start) for o, start in old.items()
                if o[0] < bar[2] and o[2] > bar[0] and min(o[3], bar[3]) - max(o[1], bar[1]) > (bar[3] - bar[1]) / 2
            ]
            if shown:
                right = max(int(s[1] + (o[2] - s[1]) * wipe(now - s[0])) for o, s in shown)
                kept = (now, max(bar[0], min(bar[2], right)))
            else:
                kept = (now, bar[0])
        out[bar] = kept
    return out
