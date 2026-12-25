"""What the capture picker's panel, hint and size tag are drawn with: the selection
toolbar's own fonts, colours, GDI text, corners, border and shadow, so the picker looks
like the card its actions open (DESIGN.md "Boxing the Screen")."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Any

from selection_tooltip import (
    _BLENDFUNCTION,
    AC_SRC_ALPHA,
    DT_BODY,
    DT_CALCRECT,
    DT_NOPREFIX,
    DT_SINGLELINE,
    DWM_CORNER_DIP,
    ICON_FONTS,
    LABEL_FONTS,
    MONO_FONTS,
    SRCCOPY,
    _Afterimage,
    _font_installed,
    _gdi32,
    _make_round_path,
    _msimg32,
    _Surface,
    _user32,
    draw_texts,
    palette_rgb,
)

# (family list, size in DIP, bold)
FONTS = {
    "label": (LABEL_FONTS, 13.0, False),
    "num": (MONO_FONTS, 11.0, True),
    "close": (LABEL_FONTS, 14.5, False),
    "icon": (ICON_FONTS, 12.0, False),
    "tool": (ICON_FONTS, 14.0, False),
}


class Look:
    """Fonts and colours at one scale."""

    def __init__(self, palette: dict[str, Any], scale: float) -> None:
        import System.Drawing as Drawing  # type: ignore

        self.palette, self.scale = palette, scale
        self.light = bool(palette.get("light"))
        self.rgb = palette_rgb(palette)
        self.hfonts: dict[str, int] = {}
        self._sizes: dict[tuple[str, int, str], tuple[int, int]] = {}
        self.fluent = _font_installed(ICON_FONTS[0])
        for name, (families, size, bold) in FONTS.items():
            family = next((f for f in families if _font_installed(f)), families[-1])
            style = Drawing.FontStyle.Bold if bold else Drawing.FontStyle.Regular
            font = Drawing.Font(family, float(max(9.5, size * scale)), style, Drawing.GraphicsUnit.Pixel)
            self.hfonts[name] = int(font.ToHfont().ToInt64())
            font.Dispose()

    def measure(self, text: str, width: int = 0, font: str = "label") -> tuple[int, int]:
        """(width, height) of one line, or of text wrapped at `width`."""
        key = (text, width, font)
        if key in self._sizes:
            return self._sizes[key]
        dc = _gdi32.CreateCompatibleDC(None)
        old = _gdi32.SelectObject(dc, self.hfonts[font])
        rect = wintypes.RECT(0, 0, width, 0)
        flags = DT_CALCRECT | (DT_BODY if width else DT_SINGLELINE | DT_NOPREFIX)
        _user32.DrawTextW(dc, text or " ", -1, ctypes.byref(rect), flags)
        _gdi32.SelectObject(dc, old)
        _gdi32.DeleteDC(dc)
        if len(self._sizes) > 64:
            self._sizes.clear()
        size = self._sizes[key] = int(rect.right - rect.left), int(rect.bottom - rect.top)
        return size

    def text(self, g: Any, texts: list[tuple[Any, ...]]) -> None:
        draw_texts(g, self.hfonts, texts)

    def dispose(self) -> None:
        for handle in self.hfonts.values():
            _gdi32.DeleteObject(handle)
        self.hfonts = {}


def colour(rgb: tuple[int, int, int], alpha: int = 255) -> Any:
    import System.Drawing as Drawing  # type: ignore

    return Drawing.Color.FromArgb(int(alpha), int(rgb[0]), int(rgb[1]), int(rgb[2]))


def round_fill(
    g: Any, r: tuple[float, float, float, float], radius: float,
    fill: tuple[int, int, int] | None, border: tuple[int, int, int] | None = None, line: float = 1.0, alpha: int = 255,
) -> None:
    """A rounded rectangle (left, top, right, bottom); its border lies inside it."""
    import System.Drawing as Drawing  # type: ignore

    x, y, w, h = r[0], r[1], r[2] - r[0], r[3] - r[1]
    if w <= 0 or h <= 0:
        return
    radius = min(radius, w / 2, h / 2)
    if fill is not None:
        brush, path = Drawing.SolidBrush(colour(fill, alpha)), _make_round_path(x, y, w, h, radius)
        g.FillPath(brush, path)
        path.Dispose()
        brush.Dispose()
    if border is not None:
        half = line / 2
        pen = Drawing.Pen(colour(border), float(line))
        path = _make_round_path(x + half - 0.5, y + half - 0.5, w - line, h - line, max(0.5, radius - half))
        g.DrawPath(pen, path)
        path.Dispose()
        pen.Dispose()


class Card:
    """A floating card. What is on it is drawn on `face` (opaque, so GDI's ClearType text
    works); `compose` puts it into its corners, border and shadow, which showing it scaled
    or faded needs (7 ms). At rest only the inside of `face` is copied over that: nothing
    may be drawn in the corners."""

    def __init__(self, w: int, h: int, look: Look, dpi_scale: float) -> None:
        import System.Drawing as Drawing  # type: ignore

        self.w, self.h = w, h
        self.margins = tuple(int(round(m * dpi_scale)) for m in _Afterimage.SHADOW_MARGINS_DIP)
        ml, mt, mr, mb = self.margins
        self.face = _Surface(w, h)
        size = (w + ml + mr, h + mt + mb)
        self._out = _Surface(*size, alpha=True)
        self._shadow = _Surface(*size, alpha=True)
        self._look = look
        self._line = float(max(1, round(dpi_scale)))
        self._corner = DWM_CORNER_DIP * dpi_scale
        self._shadow.graphics.Clear(Drawing.Color.Transparent)
        _Afterimage._draw_shadow(self._shadow.graphics, (ml, mt, w, h), size, self._corner, dpi_scale, look.light)
        self._shadow.flush()
        self._composed = False

    def compose(self, moving: bool = True) -> None:
        """After drawing on `face`; `moving`: it is still springing or fading in."""
        self.face.flush()
        if self._composed and not moving:
            return
        self._composed = True
        import System.Drawing as Drawing  # type: ignore
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore

        out = self._out
        ctypes.memmove(out.bits, self._shadow.bits, out.w * out.h * 4)
        w, h, line = float(self.w), float(self.h), self._line
        brush = Drawing.TextureBrush(self.face.bitmap, Drawing2D.WrapMode.Clamp, Drawing.RectangleF(0.0, 0.0, w, h))
        fill = _make_round_path(0.0, 0.0, w, h, self._corner)
        edge = _make_round_path(line / 2, line / 2, w - line, h - line, self._corner - line / 2)
        pen = Drawing.Pen(colour(self._look.rgb["border"]), line)
        try:
            g = out.graphics
            g.ResetTransform()
            g.SmoothingMode = Drawing2D.SmoothingMode.AntiAlias
            g.PixelOffsetMode = Drawing2D.PixelOffsetMode.Half
            g.TranslateTransform(float(self.margins[0]), float(self.margins[1]))
            g.FillPath(brush, fill)
            g.DrawPath(pen, edge)
            g.ResetTransform()
            out.flush()
        finally:
            for obj in (brush, fill, edge, pen):
                obj.Dispose()

    def room(self, x: int, y: int) -> tuple[int, int, int, int]:
        """What the card at x, y covers with its shadow (left, top, right, bottom)."""
        return x - self.margins[0], y - self.margins[1], x + self.w + self.margins[2], y + self.h + self.margins[3]

    def show(self, hdc: int, x: int, y: int, scale: float = 1.0, alpha: float = 1.0, origin_y: float = 0.0) -> None:
        """Blend the card at x, y; scaled around its middle at height `origin_y`."""
        left, top, right, bottom = self.room(x, y)
        w, h = right - left, bottom - top
        ox, oy = x + self.w / 2.0, y + origin_y
        _msimg32.AlphaBlend(
            hdc, int(round(ox + (left - ox) * scale)), int(round(oy + (top - oy) * scale)),
            int(round(w * scale)), int(round(h * scale)), self._out.hdc, 0, 0, w, h,
            _BLENDFUNCTION(0, 0, max(0, min(255, int(round(255 * alpha)))), AC_SRC_ALPHA),
        )
        if scale == 1.0 and alpha >= 1.0:
            e, c = int(self._line) + 1, int(self._corner) + 1
            for l, t, r, b in ((e, c, self.w - e, self.h - c), (c, e, self.w - c, c), (c, self.h - c, self.w - c, self.h - e)):
                _gdi32.BitBlt(hdc, x + l, y + t, r - l, b - t, self.face.hdc, l, t, SRCCOPY)

    def dispose(self) -> None:
        for surf in (self.face, self._out, self._shadow):
            surf.dispose()
