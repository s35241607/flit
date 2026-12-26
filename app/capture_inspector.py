"""The style card beside a boxed picture (screen_capture.py): colours, sizes and lines of the
chosen mark, of the tool that is on, or, with neither, the picture's own size and frame. Here
is where everything on it is and how it is drawn; what a press does is the picker's."""

from __future__ import annotations

import colorsys
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from capture_look import Look, colour, round_fill
from capture_style import COLOURS, RATIOS, TEAL, limits, may_be_none
from selection_tooltip import DT_BODY, DT_LABEL, DT_LABEL_CENTER, SRCCOPY, _gdi32, _make_round_path, _Surface, hex_rgb, mix_rgb

Rect = tuple[int, int, int, int]

CARD_W = 200.0
CARD_H = 384.0  # the tallest it gets: it is placed for this height, so its top never moves
PAD = 12.0
TITLES = {
    "page": "截圖", "rect": "方框", "arrow": "箭頭", "pen": "畫筆", "marker": "螢光筆", "number": "步驟編號", "text": "文字",
    "mosaic": "馬賽克", "spotlight": "聚光燈",
}
# What has colours of its own: (field, label). A kind with one has no tabs.
PARTS: dict[str, tuple[tuple[str, str], ...]] = {
    "rect": (("line", "邊框"), ("fill", "填滿")),
    "text": (("line", "文字"), ("fill", "底色"), ("edge", "邊框")),
    **{kind: (("line", "顏色"),) for kind in ("arrow", "pen", "marker", "number")},
    "page": (("line", "外框"),),
}
LABELS = {
    ("marker", "size"): "高度", ("marker", "alpha"): "濃淡", ("rect", "alpha"): "濃淡", ("number", "size"): "大小",
    ("text", "size"): "字級", ("mosaic", "size"): "格子大小", ("spotlight", "alpha"): "周圍變暗", ("page", "radius"): "圓角",
}
CHOICES = {"rect": (("dash", "線條"), ("round", "圓角")), "arrow": (("dash", "線條"), ("ends", "箭頭"))}
ORDER = {"ends": (1, 2, 0)}
# What the buttons do and their keys, for the hint beside them.
HINTS: dict[str, tuple[str, str]] = {
    "again": ("再放一個一樣的", "Ctrl+D"), "delete": ("刪除標註", "Delete"), "c:": ("沒有顏色", ""),
    "mix": ("自訂顏色與吸色", ""), "mixback": ("回到色盤", "Esc"), "pick": ("從畫面吸取顏色", ""),
    "dash:0": ("實線", ""), "dash:1": ("虛線", ""), "dash:2": ("點線", ""),
    "round:0": ("直角", ""), "round:1": ("圓角", ""), "round:2": ("大圓角", ""),
    "ends:1": ("單向", ""), "ends:2": ("雙向", ""), "ends:0": ("只有線", ""),
}
GLYPHS = {"again": "\ue8c8", "delete": "\ue74d", "mixback": "\ue72b", "pick": "\uef3c"}
HUES = tuple((255 * r, 255 * g, 255 * b) for r, g, b in (colorsys.hsv_to_rgb(i / 6, 1, 1) for i in range(7)))


@dataclass
class View:
    """What the card shows."""

    kind: str  # of a mark, or "page"
    style: dict[str, Any]
    part: str = "line"  # which of its colours the palette sets
    chosen: bool = False  # a mark that is there, not the next one
    mixing: bool = False  # a colour of one's own, in the place of the rest
    picking: bool = False  # ...taken from the screen with the next click
    hsv: tuple[float, float, float] = (0.0, 0.7, 0.9)
    size: tuple[int, int] = (0, 0)  # of the picture
    ratio: int = 0
    hint: str = ""


@dataclass
class Laid:
    """Where it all is, in pixels of the card."""

    height: int = 0
    buttons: list[tuple[Rect, str]] = field(default_factory=list)
    labels: list[tuple[Rect, str, bool]] = field(default_factory=list)  # (where, text, usable)
    groups: list[Rect] = field(default_factory=list)  # the ground of tabs and choices
    hint: Rect | None = None

    def rect(self, name: str) -> Rect | None:
        return next((r for r, n in self.buttons if n == name), None)

    def at(self, x: int, y: int) -> str:
        return next((n for (l, t, r, b), n in self.buttons if l <= x < r and t <= y < b), "")


def usable(view: View, name: str) -> bool:
    """Whether a control changes anything now: a box without a line has no thickness."""
    key = name.partition(":")[2] if name.startswith(("slide:", "type:")) else name.partition(":")[0]
    if view.kind == "rect" and key in ("size", "dash"):
        return bool(view.style["line"])
    if view.kind == "rect" and key == "alpha":
        return bool(view.style["fill"])
    return True


def sliders(view: View) -> tuple[str, ...]:
    """A box has its thickness beside the line's colour, the strength beside the fill's: the
    card keeps its height when the tab changes."""
    if view.kind == "rect":
        return ("alpha",) if view.part == "fill" else ("size",)
    if view.kind == "page":
        return ("size", "radius") if view.style["line"] else ()
    return tuple(key for key in ("size", "alpha") if key in view.style)


def palette(view: View) -> tuple[str, ...]:
    return ("" if may_be_none(view.kind, view.part) else TEAL, *COLOURS)


def lay_out(view: View, sc: Callable[[float], int], measure: Callable[..., tuple[int, int]]) -> Laid:
    out = Laid()
    left, right = sc(PAD), sc(CARD_W) - sc(PAD)
    y = sc(6)

    def segments(names: list[str], top: int) -> int:
        """Buttons of one width on a common ground."""
        out.groups.append((left, top, right, top + sc(30)))
        a, b, n = left + sc(3), right - sc(3), len(names)
        for i, name in enumerate(names):
            out.buttons.append(((a + (b - a) * i // n, top + sc(3), a + (b - a) * (i + 1) // n, top + sc(27)), name))
        return top + sc(30)

    def label(text: str, name: str = "") -> int:
        out.labels.append(((left, y, right, y + sc(24)), text, not name or usable(view, name)))
        return y + sc(24)

    out.labels.append(((left, y, right, y + sc(28)), TITLES[view.kind], True))
    if view.chosen:
        for i, name in enumerate(("delete", "again")):
            x = right + sc(4) - (i + 1) * sc(28)
            out.buttons.append(((x, y, x + sc(28), y + sc(28)), name))
    y += sc(28)
    if view.kind == "page":
        y += sc(4)
        middle, gap = (left + right) // 2, sc(9)
        out.buttons += [((left, y, middle - gap, y + sc(26)), "type:w"), ((middle + gap, y, right, y + sc(26)), "type:h")]
        out.labels.append(((middle - gap, y, middle + gap, y + sc(26)), "×", False))
        y = segments([f"ratio:{i}" for i in range(len(RATIOS))], y + sc(26) + sc(8)) + sc(4)
    parts = PARTS.get(view.kind, ())
    if len(parts) > 1:
        y = segments([f"part:{key}" for key, _label in parts], y + sc(4))
    elif view.kind == "page":
        y = label(parts[0][1]) - sc(4)
    if parts and view.mixing:
        y += sc(8)
        out.buttons.append(((left, y, right, y + sc(96)), "sv"))
        y += sc(96) + sc(6)
        out.buttons.append(((left, y, right, y + sc(16)), "hue"))
        y += sc(16) + sc(8)
        out.buttons += [
            ((left - sc(4), y, left + sc(24), y + sc(28)), "mixback"),
            ((left + sc(28), y + sc(1), right - sc(28), y + sc(27)), "type:hex"),
            ((right - sc(24), y, right + sc(4), y + sc(28)), "pick"),
        ]
        y += sc(28)
    else:
        if parts:
            y += sc(8)
            for i, name in enumerate([f"c:{c}" for c in palette(view)] + ["mix"]):
                col, row = i % 6, i // 6
                a, b = left + (right - left) * col // 6, left + (right - left) * (col + 1) // 6
                x = (a + b - sc(26)) // 2
                out.buttons.append(((x, y + row * sc(28), x + sc(26), y + row * sc(28) + sc(26)), name))
            y += 2 * sc(28)
        for key in sliders(view):
            y += sc(6)
            out.buttons.append(((right - sc(46), y + sc(1), right, y + sc(23)), f"type:{key}"))
            y = label(LABELS.get((view.kind, key), "粗細"), f"slide:{key}") + sc(2)
            out.buttons.append(((left, y, right, y + sc(18)), f"slide:{key}"))
            y += sc(18)
        for key, text in CHOICES.get(view.kind, ()):
            y += sc(4)
            y = segments([f"{key}:{i}" for i in ORDER.get(key, (0, 1, 2))], label(text, f"{key}:0"))
    if view.hint:
        y += sc(9)
        high = measure(view.hint, right - left)[1]
        out.hint = (left, y, right, y + high)
        y += high
    out.height = y + sc(12)
    return out


def part_at(r: Rect, x: float, thumb: float) -> float:
    """How far along a slider `x` is, 0 to 1: the thumb never leaves its ends."""
    return max(0.0, min(1.0, (x - r[0] - thumb) / max(1.0, r[2] - r[0] - 2 * thumb)))


def slid(view: View, key: str, r: Rect, x: float, thumb: float) -> int:
    low, high = limits(view.kind, key)
    return round(low + part_at(r, x, thumb) * (high - low))


def hsv_of(text: str, hue: float = 0.0) -> tuple[float, float, float]:
    """`hue` for a grey, which has none."""
    h, s, v = colorsys.rgb_to_hsv(*(c / 255 for c in hex_rgb(text)))
    return (h if s else hue), s, v


def hex_of(hsv: tuple[float, float, float]) -> str:
    return "#%02X%02X%02X" % tuple(round(255 * c) for c in colorsys.hsv_to_rgb(*hsv))


class Painter:
    """Draws the card on its face."""

    def __init__(self) -> None:
        self._field: tuple[Any, _Surface] | None = None  # the shades of one hue, drawn once

    def dispose(self) -> None:
        if self._field is not None:
            self._field[1].dispose()
        self._field = None

    def draw(self, card: Any, look: Look, view: View, laid: Laid, hover: str, sc: Callable[[float], int], line: float) -> None:
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore

        g, rgb = card.face.graphics, look.rgb
        g.Clear(colour(rgb["bg"]))
        g.SmoothingMode = Drawing2D.SmoothingMode.AntiAlias
        faint = mix_rgb(rgb["bg"], rgb["muted"], 0.5)
        texts: list[tuple[Any, ...]] = []
        for i, (r, text, on) in enumerate(laid.labels):
            ink = rgb["text"] if i == 0 else rgb["muted"] if on else faint
            texts.append(("label", text, *r, ink, DT_LABEL_CENTER if text == "×" else DT_LABEL, None))
        for r in laid.groups:
            round_fill(g, r, sc(8), rgb["elev"], rgb["border"], line)
        for r, name in laid.buttons:
            sort, _, value = name.partition(":")
            on = usable(view, name)
            lit = on and name == hover
            if sort == "c" or sort == "mix":
                self._swatch(g, look, view, r, name, lit, sc, line)
            elif sort == "type":
                round_fill(g, r, sc(7), rgb["elev"], mix_rgb(rgb["border"], rgb["accent"], 0.6 if lit else 0.0), line)
                texts.append(("num", self.value(view, value), *r, rgb["text"] if on else faint, DT_LABEL_CENTER, None))
            elif sort == "slide":
                self._slider(g, rgb, view, r, value, on, sc)
            elif sort in ("part", "ratio", "dash", "round", "ends"):
                now = {"part": view.part, "ratio": str(view.ratio)}.get(sort) or str(view.style.get(sort))
                chosen = value == now
                if chosen:
                    round_fill(g, r, sc(6), rgb["bg"], rgb["border"], line)
                ink = faint if not on else rgb["accent"] if chosen else rgb["text"] if lit else rgb["muted"]
                if sort == "part":
                    text = dict(PARTS[view.kind])[value]
                    wide = sc(9) + sc(5) + look.measure(text)[0]
                    x = (r[0] + r[2] - wide) // 2
                    y = (r[1] + r[3] - sc(9)) // 2
                    self._dot(g, look, (x, y, x + sc(9), y + sc(9)), view.style[value], line)
                    texts.append(("label", text, x + sc(14), r[1], r[2], r[3], ink, DT_LABEL, None))
                elif sort == "ratio":
                    texts.append(("label", RATIOS[int(value)][0], *r, ink, DT_LABEL_CENTER, None))
                else:
                    self._line_icon(g, r, name, ink, sc)
            elif name in GLYPHS:
                chosen = name == "pick" and view.picking
                if lit or chosen:
                    round_fill(g, r, sc(7), rgb["accent_bg" if chosen else "hover"])
                ink = rgb["accent"] if chosen else rgb["text"] if lit else rgb["muted"]
                texts.append(("tool", GLYPHS[name], *r, ink, DT_LABEL_CENTER, None))
        if laid.hint is not None:
            texts.append(("label", view.hint, *laid.hint, rgb["muted"], DT_BODY, None))
        look.text(g, texts)
        if view.mixing:
            self._shades(card, g, look, view, laid, sc)

    @staticmethod
    def value(view: View, key: str) -> str:
        if key in ("w", "h"):
            return str(view.size[key == "h"])
        if key == "hex":
            return hex_of(view.hsv)
        return f"{view.style[key]}%" if key == "alpha" else str(view.style[key])

    @staticmethod
    def _dot(g: Any, look: Look, r: tuple[float, float, float, float], value: str, line: float) -> None:
        """A colour; none is white with a red stroke through it."""
        d = r[2] - r[0]
        ink = hex_rgb(value or "#FFFFFF")
        # Ringed, so white shows on a light theme and black on a dark one.
        round_fill(g, r, d / 2, ink, mix_rgb(ink, look.rgb["muted"], 0.6), line)
        if not value:
            import System.Drawing as Drawing  # type: ignore

            pen = Drawing.Pen(colour(hex_rgb("#E0555A")), max(1.0, d / 9))
            o = d * 0.17
            g.DrawLine(pen, float(r[0] + o), float(r[3] - o), float(r[2] - o), float(r[1] + o))
            pen.Dispose()

    def _swatch(self, g: Any, look: Look, view: View, r: Rect, name: str, lit: bool, sc: Callable[[float], int], line: float) -> None:
        import System.Drawing as Drawing  # type: ignore

        now, value = view.style[view.part], name[2:]
        own = now != "" and now not in palette(view)
        chosen = own if name == "mix" else value == now
        d = float(sc(16 if chosen else 18))
        x, y = (r[0] + r[2] - d) / 2, (r[1] + r[3] - d) / 2
        if name == "mix":
            for i in range(6):
                brush = Drawing.SolidBrush(colour(tuple(int(0.18 * 128 + 0.82 * v) for v in HUES[i])))
                g.FillPie(brush, float(x), float(y), d, d, float(60 * i - 120), 61.0)
                brush.Dispose()
            if own:  # the colour itself in its middle
                m = d * 0.24
                self._dot(g, look, (x + m, y + m, x + d - m, y + d - m), now, line)
        else:
            self._dot(g, look, (x, y, x + d, y + d), value, line)
        if chosen or lit:
            o = float(sc(3))
            pen = Drawing.Pen(colour(look.rgb["accent" if chosen else "border"]), float(max(1.5, 1.6 * line)))
            g.DrawEllipse(pen, x - o, y - o, d + 2 * o, d + 2 * o)
            pen.Dispose()

    @staticmethod
    def _slider(g: Any, rgb: dict[str, Any], view: View, r: Rect, key: str, on: bool, sc: Callable[[float], int]) -> None:
        low, high = limits(view.kind, key)
        thumb = sc(7)
        part = max(0.0, min(1.0, (view.style[key] - low) / (high - low)))
        x, y = r[0] + thumb + part * (r[2] - r[0] - 2 * thumb), (r[1] + r[3]) / 2
        half = sc(4) / 2
        round_fill(g, (r[0], y - half, r[2], y + half), half, rgb["hover"])
        if on:
            round_fill(g, (r[0], y - half, x, y + half), half, rgb["accent"])
        round_fill(g, (x - thumb, y - thumb, x + thumb, y + thumb), thumb, rgb["bg"])
        inner = thumb - sc(2)
        round_fill(g, (x - inner, y - inner, x + inner, y + inner), inner, rgb["accent"] if on else mix_rgb(rgb["bg"], rgb["muted"], 0.5))

    @staticmethod
    def _line_icon(g: Any, r: Rect, name: str, ink: tuple[int, int, int], sc: Callable[[float], int]) -> None:
        import System.Drawing as Drawing  # type: ignore

        u = sc(100) / 100.0
        cx, cy = (r[0] + r[2]) / 2.0, (r[1] + r[3]) / 2.0
        pen = Drawing.Pen(colour(ink), max(1.0, 1.6 * u))

        def stroke(*xy: float) -> None:
            g.DrawLine(pen, *(float((cx, cy)[i % 2] + v * u) for i, v in enumerate(xy)))

        if name == "dash:0" or name == "ends:0":
            stroke(-10, 0, 10, 0)
        elif name == "dash:1":
            for x in (-10, -2.5, 5):
                stroke(x, 0, x + 5, 0)
        elif name == "dash:2":
            for x in (-9, -3, 3, 9):
                round_fill(g, (cx + (x - 1.3) * u, cy - 1.3 * u, cx + (x + 1.3) * u, cy + 1.3 * u), 1.3 * u, ink)
        elif name.startswith("ends"):
            stroke(-10, 0, 10, 0)
            for x, d in ((10, -1), (-10, 1))[: int(name[5:])]:
                stroke(x, 0, x + 4 * d, -4)
                stroke(x, 0, x + 4 * d, 4)
        else:  # a corner
            d = {"0": 0.0, "1": 5.0, "2": 10.0}[name[6:]]
            stroke(-6, 6, -6, -5 + d)
            stroke(-6 + d, -5, 6, -5)
            if d:
                g.DrawArc(pen, float(cx - 6 * u), float(cy - 5 * u), float(2 * d * u), float(2 * d * u), 180.0, 90.0)
        pen.Dispose()

    def _shades(self, card: Any, g: Any, look: Look, view: View, laid: Laid, sc: Callable[[float], int]) -> None:
        """The square of one hue's shades, and the strip of all hues."""
        import System.Drawing as Drawing  # type: ignore
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore

        sv, hue = laid.rect("sv"), laid.rect("hue")
        if sv is None or hue is None:
            return
        w, h = sv[2] - sv[0], sv[3] - sv[1]
        key = (round(view.hsv[0] * 360), w, h)
        if self._field is None or self._field[0] != key:
            self.dispose()
            surf = _Surface(w, h)
            full = colorsys.hsv_to_rgb(view.hsv[0], 1, 1)
            area = Drawing.Rectangle(0, 0, w, h)
            # One pixel larger: a gradient starts over at its last one.
            for a, b, angle in (
                (colour((255, 255, 255)), colour(tuple(int(255 * c) for c in full)), 0.0),
                (colour((0, 0, 0), 0), colour((0, 0, 0)), 90.0),
            ):
                brush = Drawing2D.LinearGradientBrush(Drawing.Rectangle(-1, -1, w + 2, h + 2), a, b, angle)
                surf.graphics.FillRectangle(brush, area)
                brush.Dispose()
            surf.flush()
            self._field = (key, surf)
        card.face.flush()
        _gdi32.BitBlt(card.face.hdc, sv[0], sv[1], w, h, self._field[1].hdc, 0, 0, SRCCOPY)
        _gdi32.GdiFlush()
        top, bottom = hue[1] + sc(4), hue[3] - sc(4)
        smooth, g.SmoothingMode = g.SmoothingMode, getattr(Drawing2D.SmoothingMode, "None")  # no seams
        for i in range(6):
            a, b = hue[0] + (hue[2] - hue[0]) * i // 6, hue[0] + (hue[2] - hue[0]) * (i + 1) // 6
            ends = [colour(tuple(int(c) for c in HUES[k])) for k in (i, i + 1)]
            brush = Drawing2D.LinearGradientBrush(Drawing.Rectangle(a - 1, top, b - a + 2, bottom - top), *ends, 0.0)
            g.FillRectangle(brush, Drawing.Rectangle(a, top, b - a, bottom - top))
            brush.Dispose()
        g.SmoothingMode = smooth
        for (l, y0, r, y1), radius in ((sv, sc(7)), ((hue[0], top, hue[2], bottom), (bottom - top) / 2)):
            path = _make_round_path(l - 0.5, y0 - 0.5, r - l, y1 - y0, radius)  # round corners: the ground over them
            path.AddRectangle(Drawing.Rectangle(l - 1, y0 - 1, r - l + 1, y1 - y0 + 1))
            brush = Drawing.SolidBrush(colour(look.rgb["bg"]))
            g.FillPath(brush, path)
            brush.Dispose()
            path.Dispose()
        t = sc(7)
        hx, hy = hue[0] + t + view.hsv[0] * (hue[2] - hue[0] - 2 * t), (hue[1] + hue[3]) / 2
        sx, sy = sv[0] + view.hsv[1] * w, sv[1] + (1 - view.hsv[2]) * h
        shown = hex_rgb(hex_of(view.hsv))
        pure = tuple(int(255 * c) for c in colorsys.hsv_to_rgb(view.hsv[0], 1, 1))
        for x, y, fill in ((hx, hy, pure), (max(sv[0] + t, min(sv[2] - t, sx)), max(sv[1] + t, min(sv[3] - t, sy)), shown)):
            for size, ink in ((t, (40, 40, 40)), (t - 0.8 * look.scale, (255, 255, 255)), (t - 2.6 * look.scale, fill)):
                round_fill(g, (x - size, y - size, x + size, y + size), size, ink)
