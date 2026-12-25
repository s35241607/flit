"""What the user draws on a boxed part of the screen (screen_capture.py): the marks, finding
the one under the pointer, undo and redo, and drawing them. Coordinates are pixels of the copied screen, so a mark
stays on what it marks when the box is changed afterwards."""

from __future__ import annotations

import ctypes
import math
from ctypes import wintypes
from dataclasses import dataclass, field, replace
from typing import Any

from selection_tooltip import SRCCOPY, _gdi32

Rect = tuple[int, int, int, int]
Point = tuple[int, int]

TOOLS = ("rect", "arrow", "pen", "marker", "number", "text", "mosaic")
COLOURS = ("#EF4444", "#FACC15", "#22C55E", "#3B82F6", "#FFFFFF", "#111827")
STROKES_DIP = (2.0, 4.0, 7.0)
TEXT_DIP = (16.0, 24.0, 36.0)
MARKER_DIP = (14.0, 22.0, 32.0)  # the highlighter: about a line of small, normal, large text
NUMBER_DIP = (20.0, 26.0, 36.0)  # across
# The widths a kind can have (mosaic has one of its own).
WIDTHS_DIP = {
    "rect": STROKES_DIP, "arrow": STROKES_DIP, "pen": STROKES_DIP,
    "marker": MARKER_DIP, "number": NUMBER_DIP, "text": TEXT_DIP,
}
MARKER_ALPHA = 96
# One mosaic tile is about as tall as a line of screen text, so no letter keeps a shape
# of its own.
MOSAIC_DIP = 16.0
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
    colour: str
    width: float  # line width, text height, a number's diameter or tile size, in pixels
    points: list[Point] = field(default_factory=list)  # a number's middle, a text's corner
    text: str = ""
    size: Point = (0, 0)  # of a text, as drawn

    @property
    def rect(self) -> Rect:
        """The box between the first and the last point."""
        (x0, y0), (x1, y1) = self.points[0], self.points[-1]
        return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)

    def bounds(self) -> Rect:
        """Everything the mark may touch."""
        xs, ys = [p[0] for p in self.points], [p[1] for p in self.points]
        if self.kind == "text":
            return xs[0] - 2, ys[0] - 2, xs[0] + self.size[0] + 2, ys[0] + self.size[1] + 2
        out = int(math.ceil(self.width * 4 + 4)) if self.kind == "arrow" else int(math.ceil(self.width + 3))
        return min(xs) - out, min(ys) - out, max(xs) + out, max(ys) + out

    def drawn(self, least: int = 4) -> bool:
        """False for a click that drew nothing."""
        if self.kind == "text":
            return bool(self.text.strip())
        if self.kind in ("pen", "number"):
            return True
        left, top, right, bottom = self.rect
        if self.kind == "mosaic":
            return right - left >= least and bottom - top >= least
        return max(right - left, bottom - top) >= least


    def outline(self) -> Rect:
        """A close box around what shows, for the frame of a chosen mark."""
        if self.kind == "text":
            return self.bounds()
        if self.kind == "mosaic":
            return self.rect
        points: list[tuple[float, float]] = list(self.points)
        half = self.width / 2
        if self.kind == "arrow":
            points += arrow_shape(self.points[0], self.points[-1], self.width)[1]
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        return (
            math.floor(min(xs) - half), math.floor(min(ys) - half), math.ceil(max(xs) + half), math.ceil(max(ys) + half),
        )

    def hit(self, p: Point, reach: float) -> bool:
        """Whether `p` is on the mark: on the line of a box, anywhere in a text, number or
        mosaic. What a box goes around stays free to click."""
        if self.kind in ("text", "mosaic", "number"):
            l, t, r, b = self.outline()
            return l <= p[0] <= r and t <= p[1] <= b
        near = self.width / 2 + reach
        points = self.points
        if self.kind == "rect":
            l, t, r, b = self.rect
            points = [(l, t), (r, t), (r, b), (l, b), (l, t)]
        elif self.kind != "pen":
            points = [points[0], points[-1]]
        return any(_distance(p, a, b) <= near for a, b in zip(points, points[1:] or points))

    def moved(self, dx: int, dy: int) -> Mark:
        return replace(self, points=[(x + dx, y + dy) for x, y in self.points])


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
        self._nudged: Mark | None = None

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

    def swap(self, old: Mark, new: Mark, nudge: bool = False) -> Mark:
        """`new` in the place of `old`. Nudges of one mark in a row are one step."""
        i = self._index(old)
        self._change([*self.done[:i], new, *self.done[i + 1:]], step=not (nudge and self._nudged is old))
        self._nudged = self.done[i] if nudge else None
        return self.done[i]

    def remove(self, mark: Mark) -> None:
        i = self._index(mark)
        self._change([*self.done[:i], *self.done[i + 1:]])

    def has(self, mark: Mark | None) -> bool:
        return any(m is mark for m in self.done)

    def at(self, p: Point, reach: float) -> Mark | None:
        """The topmost mark at `p`."""
        return next((m for m in reversed(self.done) if m.hit(p, reach)), None)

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


def arrow_shape(a: Point, b: Point, width: float) -> tuple[tuple[float, float], list[tuple[float, float]]]:
    """(where the shaft ends, the head's three corners) of an arrow from `a` to `b`. The
    head shrinks with a short arrow, so it never reaches past where the arrow starts."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if length < 1:
        return (float(b[0]), float(b[1])), []
    ux, uy = dx / length, dy / length
    head = min(width * 3.2 + 6, length * 0.7)
    half = head * 0.55
    bx, by = b[0] - ux * head, b[1] - uy * head
    # The shaft runs a little into the head, so no gap shows between them.
    end = (b[0] - ux * head * 0.8, b[1] - uy * head * 0.8)
    return end, [(float(b[0]), float(b[1])), (bx - uy * half, by + ux * half), (bx + uy * half, by - ux * half)]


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


def _draw_number(g: Any, mark: Mark) -> None:
    import System.Drawing as Drawing  # type: ignore
    import System.Drawing.Text as DrawingText  # type: ignore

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
    """Every kind of mark but mosaic, on a GDI+ Graphics."""
    import System.Drawing as Drawing  # type: ignore
    import System.Drawing.Drawing2D as Drawing2D  # type: ignore
    import System.Drawing.Text as DrawingText  # type: ignore

    g.SmoothingMode = Drawing2D.SmoothingMode.AntiAlias
    if mark.kind == "text":
        g.TextRenderingHint = DrawingText.TextRenderingHint.AntiAliasGridFit
        font = Drawing.Font(FONT_FAMILY, float(mark.width), Drawing.FontStyle.Bold, Drawing.GraphicsUnit.Pixel)
        brush = Drawing.SolidBrush(Drawing.ColorTranslator.FromHtml(mark.colour))
        try:
            x, y = mark.points[0]
            g.DrawString(mark.text, font, brush, float(x), float(y), Drawing.StringFormat.GenericTypographic)
        finally:
            brush.Dispose()
            font.Dispose()
        return
    if mark.kind == "number":
        _draw_number(g, mark)
        return
    pen = make_pen(mark.colour, mark.width)
    try:
        if mark.kind == "marker":
            a, b = mark.points[0], mark.points[-1]
            pen.StartCap = pen.EndCap = Drawing2D.LineCap.Flat
            pen.Color = Drawing.Color.FromArgb(MARKER_ALPHA, pen.Color)
            g.DrawLine(pen, float(a[0]), float(a[1]), float(b[0]), float(b[1]))
            return
        if mark.kind == "rect":
            left, top, right, bottom = mark.rect
            g.DrawRectangle(pen, float(left), float(top), float(right - left), float(bottom - top))
        elif mark.kind == "pen":
            last = mark.points[0]
            for p in mark.points[1:] or [(last[0] + 0.1, last[1])]:
                g.DrawLine(pen, float(last[0]), float(last[1]), float(p[0]), float(p[1]))
                last = p
        elif mark.kind == "arrow":
            a, b = mark.points[0], mark.points[-1]
            end, head = arrow_shape(a, b, mark.width)
            g.DrawLine(pen, float(a[0]), float(a[1]), float(end[0]), float(end[1]))
            if head:
                path = Drawing2D.GraphicsPath()
                brush = Drawing.SolidBrush(Drawing.ColorTranslator.FromHtml(mark.colour))
                try:
                    for p, q in zip(head, head[1:] + head[:1]):
                        path.AddLine(float(p[0]), float(p[1]), float(q[0]), float(q[1]))
                    path.CloseFigure()
                    g.FillPath(brush, path)
                finally:
                    brush.Dispose()
                    path.Dispose()
    finally:
        pen.Dispose()


def draw_on_surface(surf: Any, mark: Mark, make_surface: Any) -> None:
    if mark.kind == "mosaic":
        surf.flush()
        draw_mosaic(surf.hdc, surf.hdc, mark.rect, mark.width, make_surface)
    else:
        draw_vector(surf.graphics, mark)
    surf.flush()
