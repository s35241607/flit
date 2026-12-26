"""What the user draws on a boxed part of the screen (screen_capture.py): the marks, finding
the one under the pointer, changing its shape, undo and redo, and drawing them. Coordinates are pixels of the copied screen, so a mark
stays on what it marks when the box is changed afterwards."""

from __future__ import annotations

import ctypes
import math
from ctypes import wintypes
from dataclasses import dataclass, field, replace
from typing import Any

from capture_look import colour as argb
from capture_look import round_fill
from capture_style import SIZES_DIP
from selection_tooltip import SRCCOPY, _gdi32, _make_round_path, hex_rgb, mix_rgb

Rect = tuple[int, int, int, int]
Point = tuple[int, int]

TOOLS = ("rect", "arrow", "pen", "marker", "number", "text", "mosaic", "spotlight")
BOXES = ("rect", "mosaic", "spotlight")  # reshaped by their corners and sides
NOTE_GROUND, NOTE_INK = "#FFFFFF", "#1F2937"  # a note is white with a strip of the colour
FONT_FAMILY = "Microsoft JhengHei UI"
HALFTONE = 4
COLORONCOLOR = 3

_gdi32.StretchBlt.argtypes = [
    wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.DWORD,
]
_gdi32.StretchBlt.restype = wintypes.BOOL
_gdi32.SetStretchBltMode.argtypes = [wintypes.HDC, ctypes.c_int]
_gdi32.SetStretchBltMode.restype = ctypes.c_int


@dataclass
class Mark:
    """Never changed once it is in Marks: a changed one takes its place, so undo has the old."""

    kind: str
    colour: str  # of the line or the letters; "" for a box without a line
    width: float  # line width, text height, a number's diameter or tile size, in pixels
    # A number's middle, a text's corner; a highlighter's lines, two points each.
    points: list[Point] = field(default_factory=list)
    text: str = ""
    size: Point = (0, 0)  # of a text (or a number's note), as drawn
    style: str = ""  # of a number: "left" has its note there
    note: str = ""  # what a number says beside it
    fill: str = ""  # inside a box, or the ground under a text
    edge: str = ""  # around that ground, or around the letters without one
    alpha: int = 38  # percent: a box's fill, a highlighter, how much a spotlight dims
    dash: int = 0  # a line that is 0 whole, 1 dashed, 2 dotted
    ends: int = 1  # the heads of an arrow
    radius: float = 0.0  # of a box's corners, in pixels

    @property
    def rect(self) -> Rect:
        """The box between the first and the last point."""
        (x0, y0), (x1, y1) = self.points[0], self.points[-1]
        return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)

    def bounds(self) -> Rect:
        """Everything the mark may touch."""
        xs, ys = [p[0] for p in self.points], [p[1] for p in self.points]
        if self.kind == "text" or self.note:
            l, t, r, b = self.outline()
            out = 2 + math.ceil(self.width * 0.1)
            return l - out, t - out, r + out, b + out
        out = int(math.ceil(self.width * 4 + 4)) if self.kind == "arrow" else int(math.ceil(self.width + 3))
        return min(xs) - out, min(ys) - out, max(xs) + out, max(ys) + out

    def drawn(self, least: int = 4) -> bool:
        """False for a click that drew nothing."""
        if self.kind == "text":
            return bool(self.text.strip())
        if self.kind in ("pen", "number"):
            return True
        if self.kind == "marker":
            xs, ys = [p[0] for p in self.points], [p[1] for p in self.points]
            return max(max(xs) - min(xs), max(ys) - min(ys)) >= least
        left, top, right, bottom = self.rect
        if self.kind in ("mosaic", "spotlight"):
            return right - left >= least and bottom - top >= least
        return max(right - left, bottom - top) >= least

    def label(self) -> Rect:
        """The ground under a text, or under a number's note."""
        w, h = self.size
        if self.kind == "text":
            x, y = self.points[0]
            if not self.fill:
                return x, y, x + w, y + h
            px, py = text_pad(self.width), round(self.width * 0.16)
            return x - px, y - py, x + w + px, y + h + py
        (cx, cy), d = self.points[0], self.width
        px, gap = round(note_height(d) * 0.5), round(d * 0.66)
        half = round(max(d, h + 2) / 2)
        if self.style == "left":
            return cx - gap - w - 2 * px, cy - half, cx - gap, cy + half
        return cx + gap, cy - half, cx + gap + w + 2 * px, cy + half

    def handles(self) -> dict[str, Point]:
        """What can be dragged to change the shape: a box's corners and sides, a line's ends;
        a text's corner, for its size."""
        if self.kind == "text":
            return {"se": self.label()[2:]}
        if self.kind in BOXES:
            l, t, r, b = self.rect
            x, y = (l + r) // 2, (t + b) // 2
            return {
                "nw": (l, t), "ne": (r, t), "se": (r, b), "sw": (l, b), "n": (x, t), "e": (r, y), "s": (x, b), "w": (l, y),
            }
        if self.kind == "arrow" or (self.kind == "marker" and len(self.points) == 2):
            return {"from": self.points[0], "to": self.points[-1]}
        return {}

    def reshaped(self, handle: str, p: Point, box: Rect, even: bool = False) -> Mark:
        """With a handle dragged to `p`; the other corner, side or end stays."""
        if handle in ("n", "e", "s", "w"):
            l, t, r, b = self.rect
            a, c = (l if handle == "w" else r, t if handle == "n" else b), (r if handle == "w" else l, b if handle == "n" else t)
            return replace(self, points=[c, (p[0], a[1]) if handle in "ew" else (a[0], p[1])])
        at = self.handles()
        fixed = at[{"nw": "se", "se": "nw", "ne": "sw", "sw": "ne", "from": "to", "to": "from"}[handle]]
        q = straight(fixed, p) if self.kind == "marker" else evened(self.kind, fixed, p, box) if even else p
        return replace(self, points=[q, fixed] if handle == "from" else [fixed, q])

    def pulled(self, dx: int, dy: int) -> float:
        """How high a text is with its corner dragged that far: the corner stays under the
        pointer, along the line from where the text starts."""
        (x, y), (_l, _t, r, b) = self.points[0], self.label()
        w, h = r - x, b - y
        return self.width * max(0.0, 1 + (dx * w + dy * h) / max(1, w * w + h * h))

    def outline(self) -> Rect:
        """A close box around what shows, for the frame of a chosen mark."""
        if self.kind == "text":
            return self.label()
        if self.note:
            (x, y), d, (l, t, r, b) = self.points[0], math.ceil(self.width / 2), self.label()
            return min(l, x - d), min(t, y - d), max(r, x + d), max(b, y + d)
        if self.kind in ("mosaic", "spotlight"):
            return self.rect
        points: list[tuple[float, float]] = list(self.points)
        half = self.width / 2
        if self.kind == "arrow":
            points += [p for _end, head in arrow_heads(self) for p in head]
        elif self.kind == "marker":  # its ends are cut straight: no wider than it is long
            points, half = [
                (x + n[0] * half * k, y + n[1] * half * k)
                for a, b in lines_of(self.points) for n in [_across(a, b)] for x, y in (a, b) for k in (-1, 1)
            ], 0.0
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        return (
            math.floor(min(xs) - half), math.floor(min(ys) - half), math.ceil(max(xs) + half), math.ceil(max(ys) + half),
        )

    def hit(self, p: Point, reach: float) -> bool:
        """Whether `p` is on the mark: on the line of a box, anywhere in a filled one, a text,
        number, mosaic or spotlight. What a box only goes around stays free to click."""
        if self.kind in ("text", "mosaic", "spotlight", "number"):
            l, t, r, b = self.outline()
            return l <= p[0] <= r and t <= p[1] <= b
        near = self.width / 2 + reach
        points = self.points
        if self.kind == "rect":
            l, t, r, b = self.rect
            if self.fill and l <= p[0] <= r and t <= p[1] <= b:
                return True
            points = [(l, t), (r, t), (r, b), (l, b), (l, t)]
        elif self.kind == "marker":
            return any(_distance(p, a, b) <= near for a, b in lines_of(points))
        elif self.kind != "pen":
            points = [points[0], points[-1]]
        return any(_distance(p, a, b) <= near for a, b in zip(points, points[1:] or points))

    def moved(self, dx: int, dy: int) -> Mark:
        return replace(self, points=[(x + dx, y + dy) for x, y in self.points])


def lines_of(points: list[Point]) -> list[tuple[Point, Point]]:
    """A highlighter's lines (one still being drawn has a single point)."""
    return list(zip(points[::2], points[1::2] or points))


def _across(a: Point, b: Point) -> tuple[float, float]:
    """One pixel at a right angle to a line."""
    length = math.hypot(b[0] - a[0], b[1] - a[1]) or 1.0
    return (a[1] - b[1]) / length, (b[0] - a[0]) / length


def next_size(kind: str, now: float, by: int) -> float:
    """The size after (by > 0) or before `now`, which may lie between two; the last one stays."""
    sizes, shown = SIZES_DIP[kind], round(now)
    if by > 0:
        return float(next((s for s in sizes if s > shown), max(shown, sizes[-1])))
    return float(next((s for s in reversed(sizes) if s < shown), min(shown, sizes[0])))


def text_pad(height: float) -> int:
    """Between a text and the left and right edge of its ground."""
    return round(height * 0.42)


def note_pad(height: float) -> int:
    """From the edge of a note, with its strip, to the text."""
    return round(height * 0.54)


def note_height(d: float) -> float:
    """The text height of a number's note, beside a number `d` across."""
    return d * 0.62


def evened(kind: str, a: Point, b: Point, box: Rect) -> Point:
    """Where a shape from `a` ends with Shift held: a square, or an arrow at a multiple of
    45 degrees; cut short where it would leave `box`."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    if kind == "arrow":
        turn = math.radians(45 * round(math.degrees(math.atan2(dy, dx)) / 45))
        far = dx * math.cos(turn) + dy * math.sin(turn)
        dx, dy = far * math.cos(turn), far * math.sin(turn)
    else:
        side = max(abs(dx), abs(dy))
        dx, dy = side if dx >= 0 else -side, side if dy >= 0 else -side
    part = 1.0
    for at, by, low, high in ((a[0], dx, box[0], box[2]), (a[1], dy, box[1], box[3])):
        if abs(by) > 0.5:
            part = min(part, max(0.0, ((high if by > 0 else low) - at) / by))
    return round(a[0] + dx * part), round(a[1] + dy * part)


def _distance(p: Point, a: Point, b: Point) -> float:
    """From `p` to the line between `a` and `b`."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length)) if length else 0.0
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def straight(a: Point, b: Point) -> Point:
    """Where a highlighter line from `a` ends: level (or upright) when it nearly is, as a
    line of text is."""
    dx, dy = abs(b[0] - a[0]), abs(b[1] - a[1])
    if dy <= 0.27 * dx:  # 15 degrees
        return b[0], a[1]
    return (a[0], b[1]) if dx <= 0.27 * dy else b


def _numbered(marks: list[Mark]) -> list[Mark]:
    """The steps read 1, 2, 3... in the order they were made, also after one is deleted."""
    out, n = [], 0
    for mark in marks:
        if mark.kind == "number":
            n += 1
            if mark.text != str(n):
                mark = replace(mark, text=str(n))
        out.append(mark)
    return out


class Marks:
    """The marks in the order they were made. Undo and redo go through whole lists, so
    adding, moving, changing and deleting are all one step each."""

    def __init__(self) -> None:
        self.done: list[Mark] = []
        self._past: list[list[Mark]] = []
        self._future: list[list[Mark]] = []
        self._nudged: tuple[Mark, str] | None = None

    def _change(self, marks: list[Mark], step: bool = True) -> None:
        if step:
            self._past.append(self.done)
        self.done = _numbered(marks)
        self._future.clear()
        self._nudged = None

    def add(self, *marks: Mark) -> None:
        self._change([*self.done, *marks])

    def _index(self, mark: Mark) -> int:
        return next(i for i, m in enumerate(self.done) if m is mark)

    def swap(self, old: Mark, new: Mark, nudge: str = "") -> Mark:
        """`new` in the place of `old`. Nudges of one mark in a row, all of the same sort,
        are one step."""
        i = self._index(old)
        again = self._nudged is not None and self._nudged[0] is old and self._nudged[1] == nudge
        self._change([*self.done[:i], new, *self.done[i + 1:]], step=not again)
        self._nudged = (self.done[i], nudge) if nudge else None
        return self.done[i]

    def remove(self, mark: Mark) -> None:
        i = self._index(mark)
        self._change([*self.done[:i], *self.done[i + 1:]])

    def has(self, mark: Mark | None) -> bool:
        return any(m is mark for m in self.done)

    def at(self, p: Point, reach: float) -> Mark | None:
        """The topmost mark at `p`. Spotlights lie under all others, whenever they were made."""
        spots = [m for m in self.done if m.kind == "spotlight"]
        order = [*spots, *(m for m in self.done if m.kind != "spotlight")]
        return next((m for m in reversed(order) if m.hit(p, reach)), None)

    @property
    def can_undo(self) -> bool:
        return bool(self._past)

    @property
    def can_redo(self) -> bool:
        return bool(self._future)

    def undo(self) -> bool:
        return self._go(self._past, self._future)

    def redo(self) -> bool:
        return self._go(self._future, self._past)

    def _go(self, source: list[list[Mark]], other: list[list[Mark]]) -> bool:
        if not source:
            return False
        other.append(self.done)
        self.done = source.pop()
        self._nudged = None
        return True

    def hidden(self) -> list[Rect]:
        """What mosaic covers: words there are not read, spoken or copied."""
        return [m.rect for m in self.done if m.kind == "mosaic"]

    def spots(self, but: Mark | None = None) -> list[Rect]:
        """What the spotlights leave bright, without the one that is being moved."""
        return [m.rect for m in self.done if m.kind == "spotlight" and m is not but]

    @property
    def shade(self) -> int:
        """How much the spotlights dim the rest, in percent: they share it, so the darkest counts."""
        return max((m.alpha for m in self.done if m.kind == "spotlight"), default=0)

    @property
    def dims(self) -> bool:
        """Whether a spotlight dims the rest of the picture."""
        return any(m.kind == "spotlight" for m in self.done)


def arrow_shape(a: Point, b: Point, width: float, most: float = 0.7) -> tuple[tuple[float, float], list[tuple[float, float]]]:
    """(where the shaft ends, the head's three corners) of an arrow from `a` to `b`. The
    head shrinks with a short arrow to `most` of it, so it never reaches past where the arrow
    starts."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if length < 1:
        return (float(b[0]), float(b[1])), []
    ux, uy = dx / length, dy / length
    head = min(width * 3.2 + 6, length * most)
    half = head * 0.55
    bx, by = b[0] - ux * head, b[1] - uy * head
    # The shaft runs a little into the head, so no gap shows between them.
    end = (b[0] - ux * head * 0.8, b[1] - uy * head * 0.8)
    return end, [(float(b[0]), float(b[1])), (bx - uy * half, by + ux * half), (bx + uy * half, by - ux * half)]


def arrow_heads(mark: Mark) -> list[tuple[tuple[float, float], list[tuple[float, float]]]]:
    """(where the shaft stops, the head's corners) at the start and at the end of an arrow."""
    a, b = mark.points[0], mark.points[-1]
    start, end = (float(a[0]), float(a[1])), (float(b[0]), float(b[1]))
    if mark.ends == 2:
        return [arrow_shape(b, a, mark.width, 0.42), arrow_shape(a, b, mark.width, 0.42)]
    return [(start, []), arrow_shape(a, b, mark.width) if mark.ends else (end, [])]


def draw_mosaic(dst: int, src: int, r: Rect, tile: float, make_surface: Any) -> None:
    """Averages tiles of `src` and writes them to the same place in `dst`."""
    left, top, right, bottom = r
    w, h = right - left, bottom - top
    if w <= 0 or h <= 0:
        return
    cols, rows = max(1, round(w / tile)), max(1, round(h / tile))
    small = make_surface(cols, rows)
    try:
        _gdi32.SetStretchBltMode(small.hdc, HALFTONE)
        _gdi32.StretchBlt(small.hdc, 0, 0, cols, rows, src, left, top, w, h, SRCCOPY)
        old = _gdi32.SetStretchBltMode(dst, COLORONCOLOR)
        _gdi32.StretchBlt(dst, left, top, w, h, small.hdc, 0, 0, cols, rows, SRCCOPY)
        _gdi32.SetStretchBltMode(dst, old)
    finally:
        small.dispose()


def make_pen(colour: str, width: float) -> Any:
    import System.Drawing as Drawing  # type: ignore
    import System.Drawing.Drawing2D as Drawing2D  # type: ignore

    pen = Drawing.Pen(Drawing.ColorTranslator.FromHtml(colour), float(width))
    pen.StartCap = pen.EndCap = Drawing2D.LineCap.Round
    pen.LineJoin = Drawing2D.LineJoin.Round
    return pen


def _dash(pen: Any, dash: int, width: float, across: float) -> None:
    """Dashes as long as a line `width` thick needs, also on its edge, which is `across` thick:
    GDI+ counts in thicknesses of the pen."""
    if not dash:
        return
    import System  # type: ignore
    import System.Drawing.Drawing2D as Drawing2D  # type: ignore

    unit = max(width, 2.0) / across
    if dash == 1:
        pen.StartCap = pen.EndCap = Drawing2D.LineCap.Flat
        pattern = (3.0 * unit, 1.8 * unit)
    else:
        pen.DashCap = Drawing2D.DashCap.Round
        pattern = (0.02 * unit, 2.2 * unit)
    pen.DashPattern = System.Array[System.Single]([float(v) for v in pattern])


def text_size(text: str, height: float) -> Point:
    """How large draw_vector draws a text."""
    import System.Drawing as Drawing  # type: ignore

    font = Drawing.Font(FONT_FAMILY, float(height), Drawing.FontStyle.Bold, Drawing.GraphicsUnit.Pixel)
    image = Drawing.Bitmap(1, 1)
    g = Drawing.Graphics.FromImage(image)
    try:
        size = g.MeasureString(text, font, Drawing.PointF(0.0, 0.0), Drawing.StringFormat.GenericTypographic)
        return int(math.ceil(size.Width)), int(math.ceil(size.Height))
    finally:
        g.Dispose()
        image.Dispose()
        font.Dispose()


def ink_on(colour: str) -> str:
    """The text colour that can be read on `colour`."""
    return "#FFFFFF" if is_dark(colour) else "#111827"


def _draw_text(g: Any, text: str, x: float, y: float, height: float, colour: str, edge: str = "") -> None:
    """`edge`: the colour of a line around the letters."""
    import System.Drawing as Drawing  # type: ignore
    import System.Drawing.Drawing2D as Drawing2D  # type: ignore
    import System.Drawing.Text as DrawingText  # type: ignore

    g.TextRenderingHint = DrawingText.TextRenderingHint.AntiAliasGridFit
    font = Drawing.Font(FONT_FAMILY, float(height), Drawing.FontStyle.Bold, Drawing.GraphicsUnit.Pixel)
    brush = Drawing.SolidBrush(Drawing.ColorTranslator.FromHtml(colour))
    try:
        if edge:
            path, pen = Drawing2D.GraphicsPath(), make_pen(edge, max(2.0, height * 0.16))
            path.AddString(
                text, font.FontFamily, int(Drawing.FontStyle.Bold), float(height), Drawing.PointF(float(x), float(y)),
                Drawing.StringFormat.GenericTypographic,
            )
            g.DrawPath(pen, path)
            g.FillPath(brush, path)
            pen.Dispose()
            path.Dispose()
        else:
            g.DrawString(text, font, brush, float(x), float(y), Drawing.StringFormat.GenericTypographic)
    finally:
        brush.Dispose()
        font.Dispose()


def edge_of(colour: str) -> tuple[int, int, int]:
    """The thin edge that lets a line show on any picture: white, or for a light colour a
    darker tone of it."""
    return (255, 255, 255) if is_dark(colour) else mix_rgb(hex_rgb(colour), (17, 24, 39), 0.5)


def edge_width(width: float) -> float:
    return max(1.0, 0.5 * math.sqrt(width))


def _draw_ground(
    g: Any, r: Rect, height: float, ground: str, edge: str = "", strip: str = "", right: bool = False
) -> None:
    """A note under a text, with a faint edge and shadow, so it shows on its own colour as
    well. `edge`: a line around it; `strip`: the colour at its left (or `right`) end."""
    import System.Drawing as Drawing  # type: ignore
    import System.Drawing.Drawing2D as Drawing2D  # type: ignore

    (l, t, rr, b), radius, low = r, height * 0.22, max(1.0, height * 0.06)
    dark = hex_rgb(NOTE_INK)
    round_fill(g, (l - 1, t - 1, rr + 1, b + 1), radius + 1, dark, alpha=44)
    round_fill(g, (l, t + low, rr, b + low), radius, dark, alpha=44)
    round_fill(g, r, radius, hex_rgb(ground), hex_rgb(edge) if edge else None, max(1.5, height * 0.08))
    if not strip:
        return
    wide = max(2, round(height * 0.18))
    state = g.Save()
    g.SetClip(Drawing.Rectangle(rr - wide if right else l, t, wide, b - t), Drawing2D.CombineMode.Intersect)
    round_fill(g, r, radius, hex_rgb(strip) if strip != ground else edge_of(strip))
    g.Restore(state)


def _draw_number(g: Any, mark: Mark) -> None:
    import System.Drawing as Drawing  # type: ignore
    import System.Drawing.Text as DrawingText  # type: ignore

    if mark.note:  # under the circle's edge, so the two read as one
        r, high = mark.label(), note_height(mark.width)
        # The strip is beside the number.
        _draw_ground(g, r, high, NOTE_GROUND, strip=mark.colour, right=mark.style == "left")
        y = (r[1] + r[3] - mark.size[1]) / 2
        _draw_text(g, mark.note, r[0] + round(high * 0.5), y, high, NOTE_INK)

    d, (cx, cy) = float(mark.width), mark.points[0]
    fill = Drawing.ColorTranslator.FromHtml(mark.colour)
    ink = Drawing.Color.White if is_dark(mark.colour) else Drawing.Color.FromArgb(17, 24, 39)
    ring = max(1.0, d / 14)
    # Ringed in its own ink, so it shows on any ground.
    for size, c in ((d, ink), (d - 2 * ring, fill)):
        brush = Drawing.SolidBrush(c)
        g.FillEllipse(brush, float(cx - size / 2), float(cy - size / 2), float(size), float(size))
        brush.Dispose()
    g.TextRenderingHint = DrawingText.TextRenderingHint.AntiAlias
    height = d * (0.58 if len(mark.text) < 2 else 0.48)
    font = Drawing.Font("Segoe UI", float(height), Drawing.FontStyle.Bold, Drawing.GraphicsUnit.Pixel)
    layout = Drawing.StringFormat(Drawing.StringFormat.GenericTypographic)
    layout.Alignment = layout.LineAlignment = Drawing.StringAlignment.Center
    brush = Drawing.SolidBrush(ink)
    try:
        g.DrawString(mark.text, font, brush, Drawing.RectangleF(float(cx - d), float(cy - d), 2 * d, 2 * d), layout)
    finally:
        brush.Dispose()
        layout.Dispose()
        font.Dispose()


def is_dark(colour: str) -> bool:
    """Whether white can be read on it."""
    r, g, b = (int(colour[i:i + 2], 16) for i in (1, 3, 5))
    return 0.299 * r + 0.587 * g + 0.114 * b < 140


def draw_vector(g: Any, mark: Mark) -> None:
    """Every kind of mark but mosaic and spotlight, on a GDI+ Graphics."""
    import System.Drawing.Drawing2D as Drawing2D  # type: ignore

    g.SmoothingMode = Drawing2D.SmoothingMode.AntiAlias
    if mark.kind == "text":
        x, y = mark.points[0]
        if mark.fill:
            _draw_ground(g, mark.label(), mark.width, mark.fill, mark.edge)
        _draw_text(g, mark.text, x, y, mark.width, mark.colour, "" if mark.fill else mark.edge)
        return
    if mark.kind == "number":
        _draw_number(g, mark)
        return
    if mark.kind == "rect" and mark.fill:
        round_fill(g, mark.rect, mark.radius, hex_rgb(mark.fill), alpha=round(2.55 * mark.alpha))
    if mark.kind != "marker":
        if not mark.colour:
            return
        edge = edge_width(mark.width)
        _draw_line(g, mark, "#%02X%02X%02X" % edge_of(mark.colour), edge)
        _draw_line(g, mark, mark.colour)
        return
    pen = make_pen(mark.colour, mark.width)
    try:
        pen.StartCap = pen.EndCap = Drawing2D.LineCap.Flat
        pen.Color = argb(hex_rgb(mark.colour), round(2.55 * mark.alpha))
        for a, b in lines_of(mark.points):
            g.DrawLine(pen, float(a[0]), float(a[1]), float(b[0]), float(b[1]))
    finally:
        pen.Dispose()


def _draw_line(g: Any, mark: Mark, colour: str, edge: float = 0.0) -> None:
    """A box, arrow or pen line in one colour, `edge` wider on every side."""
    import System.Drawing as Drawing  # type: ignore
    import System.Drawing.Drawing2D as Drawing2D  # type: ignore

    across = mark.width + 2 * edge
    pen = make_pen(colour, across)
    try:
        if mark.kind == "rect":
            left, top, right, bottom = (float(v) for v in mark.rect)
            w, h = right - left, bottom - top
            _dash(pen, mark.dash, mark.width, across)
            radius = min(mark.radius, w / 2, h / 2)
            if radius >= 1:
                path = _make_round_path(left, top, w, h, radius)
                g.DrawPath(pen, path)
                path.Dispose()
            else:
                g.DrawRectangle(pen, left, top, w, h)
        elif mark.kind == "pen":
            last = mark.points[0]
            for p in mark.points[1:] or [(last[0] + 0.1, last[1])]:
                g.DrawLine(pen, float(last[0]), float(last[1]), float(p[0]), float(p[1]))
                last = p
        elif mark.kind == "arrow":
            (a, tail), (b, head) = arrow_heads(mark)
            _dash(pen, mark.dash, mark.width, across)
            g.DrawLine(pen, float(a[0]), float(a[1]), float(b[0]), float(b[1]))
            pen.DashStyle = Drawing2D.DashStyle.Solid
            for corners in (tail, head):
                if not corners:
                    continue
                path = Drawing2D.GraphicsPath()
                brush = Drawing.SolidBrush(Drawing.ColorTranslator.FromHtml(colour))
                try:
                    for p, q in zip(corners, corners[1:] + corners[:1]):
                        path.AddLine(float(p[0]), float(p[1]), float(q[0]), float(q[1]))
                    path.CloseFigure()
                    if edge:
                        pen.Width = 2 * edge
                        g.DrawPath(pen, path)
                    g.FillPath(brush, path)
                finally:
                    brush.Dispose()
                    path.Dispose()
    finally:
        pen.Dispose()


def draw_pen_end(g: Any, line: Mark) -> Rect:
    """The newest piece of a pen line, drawn on the line so far; returns what it touches.
    Its edge would cover the end of the piece before, so the colour goes over that again."""
    import System.Drawing.Drawing2D as Drawing2D  # type: ignore

    g.SmoothingMode = Drawing2D.SmoothingMode.AntiAlias
    edge = edge_width(line.width)
    piece = replace(line, points=line.points[-2:])
    first, far = len(line.points) - 2, 0.0
    while first > 0 and far < line.width + 2 * edge:
        far += math.dist(line.points[first], line.points[first - 1])
        first -= 1
    _draw_line(g, piece, "#%02X%02X%02X" % edge_of(line.colour), edge)
    end = replace(line, points=line.points[first:])
    _draw_line(g, end, line.colour)
    return end.bounds()


def draw_on_surface(surf: Any, mark: Mark, make_surface: Any) -> None:
    """Every kind but a spotlight: it is no drawing but which parts stay bright
    (RegionPicker._redraw_marks)."""
    if mark.kind == "mosaic":
        surf.flush()
        draw_mosaic(surf.hdc, surf.hdc, mark.rect, mark.width, make_surface)
    else:
        draw_vector(surf.graphics, mark)
    surf.flush()
