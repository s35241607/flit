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

COLORONCOLOR = 3
_gdi32.StretchBlt.argtypes = [
    wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.DWORD,
]
_gdi32.StretchBlt.restype = wintypes.BOOL
_gdi32.SetStretchBltMode.argtypes = [wintypes.HDC, ctypes.c_int]
_gdi32.SetStretchBltMode.restype = ctypes.c_int
_gdi32.GetTextExtentExPointW.argtypes = [
    wintypes.HDC, wintypes.LPCWSTR, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_int),
    ctypes.POINTER(ctypes.c_int), ctypes.POINTER(wintypes.SIZE),
]
_gdi32.GetTextExtentExPointW.restype = wintypes.BOOL
_gdi32.GetGlyphIndicesW.argtypes = [
    wintypes.HDC, wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(wintypes.WORD), wintypes.DWORD,
]
_gdi32.GetGlyphIndicesW.restype = wintypes.DWORD
GGI_MARK_NONEXISTING_GLYPHS = 1

# (family list, size in DIP, bold)
FONTS = {
    "label": (LABEL_FONTS, 13.0, False),
    "num": (MONO_FONTS, 11.0, True),
    "close": (LABEL_FONTS, 14.5, False),
    "icon": (ICON_FONTS, 12.0, False),
    "tool": (ICON_FONTS, 14.0, False),
}
# For words the label font has not all characters of (Simplified Chinese, Japanese, Korean).
# Windows would draw only those in another font, thin beside the rest.
WORD_FONTS = ("Noto Sans SC Medium", "Microsoft YaHei UI", "Yu Gothic UI Semibold", "Yu Gothic UI", "Malgun Gothic")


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
            self._add_font(name, family, size, style)

    def _add_font(self, name: str, family: str, size: float, style: Any) -> None:
        import System.Drawing as Drawing  # type: ignore

        font = Drawing.Font(family, float(max(9.5, size * self.scale)), style, Drawing.GraphicsUnit.Pixel)
        self.hfonts[name] = int(font.ToHfont().ToInt64())
        font.Dispose()

    def _lacks(self, name: str, text: str) -> int:
        """How many of the characters of `text` a font has not."""
        glyphs = (wintypes.WORD * len(text))()
        dc = _gdi32.CreateCompatibleDC(None)
        old = _gdi32.SelectObject(dc, self.hfonts[name])
        _gdi32.GetGlyphIndicesW(dc, text, len(text), glyphs, GGI_MARK_NONEXISTING_GLYPHS)
        _gdi32.SelectObject(dc, old)
        _gdi32.DeleteDC(dc)
        return sum(g == 0xFFFF for g in glyphs)

    def font_for(self, text: str) -> str:
        """The font the boxed words are drawn in: the label's, or the first one that has
        more of their characters."""
        import System.Drawing as Drawing  # type: ignore

        chars = "".join(sorted({ch for ch in text if not ch.isspace() and ord(ch) <= 0xFFFF}))
        best, missing = "label", self._lacks("label", chars) if chars else 0
        for family in WORD_FONTS if missing else ():
            if family not in self.hfonts:
                if not _font_installed(family):
                    continue
                self._add_font(family, family, FONTS["label"][1], Drawing.FontStyle.Regular)
            lacks = self._lacks(family, chars)
            if lacks < missing:
                best, missing = family, lacks
        return best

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

    def char_ends(self, text: str, font: str = "label") -> list[int]:
        """Where each character of one line ends."""
        if not text:
            return []
        units = len(text.encode("utf-16-le")) // 2
        dx, size = (ctypes.c_int * units)(), wintypes.SIZE()
        dc = _gdi32.CreateCompatibleDC(None)
        old = _gdi32.SelectObject(dc, self.hfonts[font])
        _gdi32.GetTextExtentExPointW(dc, text, units, 0, None, dx, ctypes.byref(size))
        _gdi32.SelectObject(dc, old)
        _gdi32.DeleteDC(dc)
        out, at = [], 0
        for ch in text:
            at += 2 if ord(ch) > 0xFFFF else 1
            out.append(int(dx[at - 1]))
        return out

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


# A line does not start with these, nor end with those.
_NO_START = "，。、；：！？）」』】》〉”’…,.;:!?)]}%"
_NO_END = "（「『【《〈“‘([{"


def _wide(ch: str) -> bool:
    """A character that may begin or end a line anywhere (Chinese, Japanese, Korean)."""
    return "\u2e80" <= ch <= "\u9fff" or "\uac00" <= ch <= "\ud7af" or "\uf900" <= ch <= "\ufaff" or ch >= "\uff00"


def wrap(text: str, ends: list[int], width: int) -> list[tuple[int, int]]:
    """The lines (start, end) of one paragraph; `ends[i]` is where character i ends."""
    out: list[tuple[int, int]] = []
    start = 0
    while start < len(text):
        base = ends[start - 1] if start else 0
        end = start + 1
        while end < len(text) and ends[end] - base <= width:
            end += 1
        if end < len(text) and text[end] != " ":
            for cut in range(end, start, -1):
                a, b = text[cut - 1], text[cut]
                if (a == " " or _wide(a) or _wide(b)) and b not in _NO_START and a not in _NO_END:
                    end = cut
                    break
        while end < len(text) and text[end] == " ":
            end += 1  # the spaces at a break stay on the line they end
        out.append((start, end))
        start = end
    return out or [(0, 0)]


class TextLayout:
    """Text wrapped at a width, and where each character is: what is needed to select in
    it. Drawn line by line with the same GDI font that measured it."""

    def __init__(self, look: Look, text: str, width: int) -> None:
        self.text, self.width, self.line_h = text, width, look.measure("字")[1]  # one height for every font
        self.font = look.font_for(text)
        self.lines: list[tuple[int, int]] = []
        self._ends: list[list[int]] = []  # of each line's characters, from its left edge
        at = 0
        for para in text.split("\n"):
            ends = look.char_ends(para, self.font)
            for start, end in wrap(para, ends, width):
                base = ends[start - 1] if start else 0
                self.lines.append((at + start, at + end))
                self._ends.append([e - base for e in ends[start:end]])
            at += len(para) + 1
        self.height = len(self.lines) * self.line_h

    def index_at(self, x: int, y: int) -> int:
        """The place between two characters nearest to a point."""
        i = max(0, min(len(self.lines) - 1, y // self.line_h))
        start, end = self.lines[i]
        left = 0
        for k, right in enumerate(self._ends[i]):
            if x < (left + right) / 2:
                return start + k
            left = right
        return end

    def rects(self, a: int, b: int) -> list[tuple[int, int, int, int]]:
        """What characters a to b cover, a rect for each line."""
        out = []
        for i, (start, end) in enumerate(self.lines):
            if end < a or start >= b:
                continue
            ends = self._ends[i]
            left = ends[a - start - 1] if a > start else 0
            right = ends[min(b, end) - start - 1] if min(b, end) > start else 0
            if b > end and self.text[end] == "\n":
                right += self.line_h // 4  # the line break is in it as well
            if right > left:
                out.append((left, i * self.line_h, min(right, self.width), (i + 1) * self.line_h))
        return out

    def word_at(self, i: int) -> tuple[int, int]:
        """The word around a place: letters and digits, or one run of Chinese up to its
        punctuation."""
        text = self.text
        i = min(i, len(text) - 1)
        if i < 0:
            return 0, 0

        def kind(ch: str) -> int:
            return 0 if not (ch.isalnum() or ch == "_") else 2 if _wide(ch) else 1

        same, a, b = kind(text[i]), i, i + 1
        while same and a > 0 and kind(text[a - 1]) == same:
            a -= 1
        while same and b < len(text) and kind(text[b]) == same:
            b += 1
        return a, b

    def paragraph_at(self, i: int) -> tuple[int, int]:
        end = self.text.find("\n", i)
        return self.text.rfind("\n", 0, i) + 1, len(self.text) if end < 0 else end

    def page(self, look: Look, ink: tuple[int, int, int], ground: tuple[int, int, int], most: int) -> Any:
        page = _Surface(self.width, max(1, min(most, self.height)))
        page.graphics.Clear(colour(ground))
        h = self.line_h
        look.text(page.graphics, [
            (self.font, self.text[a:b].rstrip(), 0, i * h, self.width, (i + 1) * h, ink, DT_SINGLELINE | DT_NOPREFIX, None)
            for i, (a, b) in enumerate(self.lines) if i * h < most
        ])
        page.flush()
        return page


class Card:
    """A floating card. What is on it is drawn on `face` (opaque, so GDI's ClearType text
    works); `compose` puts it into its corners, border and shadow, which showing it scaled
    or faded needs (7 ms). At rest only the inside of `face` is copied over that: nothing
    may be drawn in the corners."""

    def __init__(self, w: int, h: int, look: Look, dpi_scale: float, like: Card | None = None) -> None:
        """`like`: a card of another size with the same look. Its shadow, corners and border
        are taken over (1 ms; drawing them anew takes 50 on a large card)."""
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
        self._composed = False
        if like is None or not self._take_outside(like):
            self._shadow.graphics.Clear(Drawing.Color.Transparent)
            _Afterimage._draw_shadow(self._shadow.graphics, (ml, mt, w, h), size, self._corner, dpi_scale, look.light)
        self._shadow.flush()

    def _take_outside(self, like: Card) -> bool:
        """What is around the face of another card: its corners as they are, one row and
        one column of its sides repeated between them. False when one of the two is too small for that."""
        a, b = self._shadow, like._shadow
        ml, mt, mr, mb = self.margins
        x, y = 2 * max(ml, mr) + int(self._corner), mt + mb + int(self._corner)
        if like.margins != self.margins or min(a.w, b.w) <= 2 * x or min(a.h, b.h) <= 2 * y:
            return False
        for new, old in ((self._shadow, like._shadow), (self._out, like._out)):
            _gdi32.SetStretchBltMode(new.hdc, COLORONCOLOR)
            for dx, dw, sx, sw in ((0, x, 0, x), (x, new.w - 2 * x, x, 1), (new.w - x, x, old.w - x, x)):
                for dy, dh, sy, sh in ((0, y, 0, y), (y, new.h - 2 * y, y, 1), (new.h - y, y, old.h - y, y)):
                    _gdi32.StretchBlt(new.hdc, dx, dy, dw, dh, old.hdc, sx, sy, sw, sh, SRCCOPY)
        # At rest `show` covers all that is not outline with the face.
        self._composed = like._composed
        return True

    def stale(self) -> None:
        """Before it is drawn anew after a while out of sight."""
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
