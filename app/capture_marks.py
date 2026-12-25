"""What the user draws on a boxed part of the screen (screen_capture.py): the marks, their
undo and redo, and drawing them. Coordinates are pixels of the copied screen, so a mark
stays on what it marks when the box is changed afterwards."""

from __future__ import annotations

import ctypes
import math
from ctypes import wintypes
from dataclasses import dataclass, field
from typing import Any

from selection_tooltip import SRCCOPY, _gdi32

Rect = tuple[int, int, int, int]
Point = tuple[int, int]

TOOLS = ("rect", "arrow", "pen", "text", "mosaic")
COLOURS = ("#EF4444", "#FACC15", "#22C55E", "#3B82F6", "#FFFFFF", "#111827")
STROKES_DIP = (2.0, 4.0, 7.0)
TEXT_DIP = (16.0, 24.0, 36.0)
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
    kind: str
    colour: str
    width: float  # line width, text height or tile size, in pixels
    points: list[Point] = field(default_factory=list)
    text: str = ""

    @property
    def rect(self) -> Rect:
        """The box between the first and the last point."""
        (x0, y0), (x1, y1) = self.points[0], self.points[-1]
        return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)

    def bounds(self) -> Rect:
        """Everything the mark may touch (a text's own size is not known here)."""
        xs, ys = [p[0] for p in self.points], [p[1] for p in self.points]
        out = int(math.ceil(self.width * 4 + 4)) if self.kind == "arrow" else int(math.ceil(self.width + 3))
        return min(xs) - out, min(ys) - out, max(xs) + out, max(ys) + out

    def drawn(self, least: int = 4) -> bool:
        """False for a click that drew nothing."""
        if self.kind == "text":
            return bool(self.text.strip())
        if self.kind == "pen":
            return True
        left, top, right, bottom = self.rect
        if self.kind == "mosaic":
            return right - left >= least and bottom - top >= least
        return max(right - left, bottom - top) >= least


class Marks:
    """The marks in the order they were made, with undo and redo."""

    def __init__(self) -> None:
        self.done: list[Mark] = []
        self.undone: list[Mark] = []

    def add(self, mark: Mark) -> None:
        self.done.append(mark)
        self.undone.clear()

    def undo(self) -> bool:
        if self.done:
            self.undone.append(self.done.pop())
            return True
        return False

    def redo(self) -> bool:
        if self.undone:
            self.done.append(self.undone.pop())
            return True
        return False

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
    pen = make_pen(mark.colour, mark.width)
    try:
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
