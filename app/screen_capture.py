"""Box a part of the screen (the capture hotkey, Alt+Q).

The screen is copied first and the copy is shown, dimmed, in one borderless window over
every monitor: what is boxed is what was there when the key was pressed (a menu or a
video frame does not get away), and Flit's own dimming is never in the picture. All
coordinates are physical pixels of the virtual screen (the process is per-monitor DPI
aware), so a box may cross monitors of different scale.

Nothing here runs or is kept while no box is being drawn; the picture is held in memory
only and never logged."""

from __future__ import annotations

import base64
import ctypes
import io
import logging
import threading
from collections.abc import Callable
from ctypes import wintypes
from typing import TYPE_CHECKING, Any

from hotkey import (
    HWND_TOPMOST,
    SWP_NOACTIVATE,
    force_foreground,
    get_cursor_point,
    get_foreground_info,
    region_anchor,
)
from selection_tooltip import _BLENDFUNCTION, _gdi32, _guarded, _msimg32, _now, _Surface, _user32, hex_rgb

if TYPE_CHECKING:
    from PIL import Image

log = logging.getLogger("flit")

Rect = tuple[int, int, int, int]

MIN_SIDE = 6  # a smaller box is a click or a slip: the picker stays open
MAX_SIDE = 2400  # a longer picture is scaled down before it is sent (engines do so too)
MAX_BYTES = 3_500_000  # a PNG over this is sent as JPEG
DIM = 0.45
HINT = "拖曳框選畫面　Esc 取消"
SRCCOPY_CAPTUREBLT = 0x00CC0020 | 0x40000000

_user32.GetDC.argtypes = [wintypes.HWND]
_user32.GetDC.restype = wintypes.HDC
_user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
_user32.ReleaseDC.restype = ctypes.c_int


def box_of(a: tuple[int, int], b: tuple[int, int], bounds: Rect) -> Rect:
    """The box dragged from `a` to `b` in any direction, inside `bounds`
    (left, top, right, bottom)."""
    left, top, right, bottom = bounds
    xs = sorted(max(left, min(right, p[0])) for p in (a, b))
    ys = sorted(max(top, min(bottom, p[1])) for p in (a, b))
    return xs[0], ys[0], xs[1], ys[1]


def is_box(r: Rect) -> bool:
    return r[2] - r[0] >= MIN_SIDE and r[3] - r[1] >= MIN_SIDE


def dirty_rect(old: Rect | None, new: Rect | None, border: int) -> Rect | None:
    """What has to be painted again when the box changes from `old` to `new`."""
    rects = [r for r in (old, new) if r is not None]
    if not rects:
        return None
    return (
        min(r[0] for r in rects) - border, min(r[1] for r in rects) - border,
        max(r[2] for r in rects) + border, max(r[3] for r in rects) + border,
    )


def encode_image(image: Image.Image) -> str:
    """The picture as a data URL an engine takes: PNG, or JPEG when that is too big."""
    from PIL import Image

    img = image.convert("RGB")
    if max(img.size) > MAX_SIDE:
        img.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    img.save(out, "PNG")
    mime = "image/png"
    if out.tell() > MAX_BYTES:
        out = io.BytesIO()
        img.save(out, "JPEG", quality=88)
        mime = "image/jpeg"
    return f"data:{mime};base64,{base64.b64encode(out.getvalue()).decode('ascii')}"


def virtual_screen() -> Rect:
    left, top, w, h = (int(_user32.GetSystemMetrics(i)) for i in (76, 77, 78, 79))
    return left, top, left + w, top + h


class RegionPicker:
    def __init__(self, get_host_form: Callable[[], Any]) -> None:
        self._get_host_form = get_host_form
        self._form: Any = None
        self._handlers: tuple[Any, ...] = ()
        self._bright: _Surface | None = None
        self._dim: _Surface | None = None
        self._hint: _Surface | None = None
        self._hint_at: tuple[int, int] = (0, 0)
        self._screen: Rect = (0, 0, 1, 1)
        self._from: tuple[int, int] | None = None
        self._box: Rect | None = None
        self._border = 2
        self._accent: tuple[int, int, int] = (96, 165, 250)
        self._on_pick: Callable[[Rect, Image.Image], None] | None = None
        self._on_cancel: Callable[[], None] | None = None

    @property
    def is_open(self) -> bool:
        return self._form is not None

    def open(
        self,
        palette: dict[str, Any],
        on_pick: Callable[[Rect, Image.Image], None],
        on_cancel: Callable[[], None],
        on_grabbed: Callable[[], None] | None = None,
    ) -> bool:
        """Show the picker (any thread). `on_pick(box, picture)` or `on_cancel()` is
        called once, on a worker thread, after it has closed; `on_grabbed` as soon as the
        screen has been copied."""

        def _ui_open() -> None:
            if self._form is not None:
                return
            try:
                self._open_on_ui_thread(palette, on_pick, on_cancel)
                if on_grabbed is not None:
                    on_grabbed()
            except Exception:
                log.exception("screen capture: opening the picker failed")
                self._close(None)

        return self._post(_ui_open)

    def cancel(self) -> None:
        self._post(lambda: self._close(self._on_cancel))

    def _post(self, fn: Callable[[], None]) -> bool:
        host = self._get_host_form()
        if host is None:
            return False
        try:
            from System import Action  # type: ignore

            host.BeginInvoke(Action(fn))
            return True
        except Exception:
            log.exception("screen capture: hand-off to the UI thread failed")
            return False

    # ---- UI thread ------------------------------------------------------------------

    def _grab(self) -> None:
        left, top, right, bottom = self._screen = virtual_screen()
        w, h = right - left, bottom - top
        self._bright = _Surface(w, h)
        screen = _user32.GetDC(None)
        try:
            if not _gdi32.BitBlt(self._bright.hdc, 0, 0, w, h, screen, left, top, SRCCOPY_CAPTUREBLT):
                raise OSError(f"BitBlt failed ({ctypes.get_last_error()})")
        finally:
            _user32.ReleaseDC(None, screen)
        # A new DIB is black: the picture laid over it at part strength is the dimmed one.
        self._dim = _Surface(w, h)
        blend = _BLENDFUNCTION(0, 0, int(round(255 * (1.0 - DIM))), 0)
        _msimg32.AlphaBlend(self._dim.hdc, 0, 0, w, h, self._bright.hdc, 0, 0, w, h, blend)
        _gdi32.GdiFlush()

    def _make_hint(self, palette: dict[str, Any]) -> None:
        """A pill at the top of the pointer's monitor; gone once the drag starts."""
        import System.Drawing as Drawing  # type: ignore
        import System.Drawing.Text as DrawingText  # type: ignore

        pt = get_cursor_point() or (self._screen[0], self._screen[1])
        where = region_anchor((pt[0], pt[1], pt[0], pt[1]))
        s = where["dpi"] / 96.0
        font = Drawing.Font("Microsoft JhengHei UI", 13.0 * s, Drawing.FontStyle.Regular, Drawing.GraphicsUnit.Pixel)
        try:
            size = self._bright.graphics.MeasureString(HINT, font)  # type: ignore[union-attr]
            w, h = int(size.Width + 24 * s), int(size.Height + 14 * s)
            surf = self._hint = _Surface(w, h)
            g = surf.graphics
            g.Clear(Drawing.ColorTranslator.FromHtml(palette["bg"]))
            pen = Drawing.Pen(Drawing.ColorTranslator.FromHtml(palette["border"]))
            brush = Drawing.SolidBrush(Drawing.ColorTranslator.FromHtml(palette["text"]))
            g.DrawRectangle(pen, 0, 0, w - 1, h - 1)
            g.TextRenderingHint = DrawingText.TextRenderingHint.ClearTypeGridFit
            g.DrawString(HINT, font, brush, float(12 * s), float(7 * s))
            surf.flush()
            pen.Dispose()
            brush.Dispose()
        finally:
            font.Dispose()
        self._hint_at = (
            (where["workLeft"] + where["workRight"] - w) // 2 - self._screen[0],
            where["workTop"] + int(24 * s) - self._screen[1],
        )
        self._border = max(2, int(round(2 * s)))

    def _open_on_ui_thread(
        self, palette: dict[str, Any], on_pick: Callable[[Rect, Image.Image], None], on_cancel: Callable[[], None]
    ) -> None:
        import clr  # type: ignore

        clr.AddReference("System.Windows.Forms")
        clr.AddReference("System.Drawing")
        import System.Drawing as Drawing  # type: ignore
        import System.Reflection as Reflection  # type: ignore
        import System.Windows.Forms as WF  # type: ignore

        self._on_pick, self._on_cancel = on_pick, on_cancel
        self._from = self._box = None
        self._accent = hex_rgb(palette["accent"])
        self._grab()
        self._make_hint(palette)

        form = WF.Form()
        form.FormBorderStyle = getattr(WF.FormBorderStyle, "None")
        form.ShowInTaskbar = False
        form.StartPosition = WF.FormStartPosition.Manual
        form.KeyPreview = True
        form.BackColor = Drawing.Color.Black
        form.Cursor = WF.Cursors.Cross
        prop = form.GetType().GetProperty(
            "DoubleBuffered", Reflection.BindingFlags.Instance | Reflection.BindingFlags.NonPublic
        )
        if prop is not None:
            prop.SetValue(form, True, None)

        @_guarded
        def _on_paint(_sender: Any, e: Any) -> None:
            self._paint(e.Graphics, e.ClipRectangle)

        @_guarded
        def _on_mouse_down(_sender: Any, e: Any) -> None:
            if e.Button == WF.MouseButtons.Right:
                self._close(self._on_cancel)
            elif e.Button == WF.MouseButtons.Left:
                self._from = self._pointer(e)
                self._invalidate_hint()

        @_guarded
        def _on_mouse_move(_sender: Any, e: Any) -> None:
            if self._from is not None:
                self._set_box(box_of(self._from, self._pointer(e), self._local_bounds()))

        @_guarded
        def _on_mouse_up(_sender: Any, e: Any) -> None:
            if self._from is None or e.Button != WF.MouseButtons.Left:
                return
            box = box_of(self._from, self._pointer(e), self._local_bounds())
            self._from = None
            if is_box(box):
                self._finish(box)
            else:
                self._set_box(None)
                self._invalidate_hint()

        @_guarded
        def _on_key_down(_sender: Any, e: Any) -> None:
            if e.KeyCode == WF.Keys.Escape:
                e.Handled = True
                self._close(self._on_cancel)

        opened = _now()

        @_guarded
        def _on_deactivate(_sender: Any, _e: Any) -> None:
            # Another window came to the front (Alt+Tab): it stays there. While the
            # picker is still coming up the focus may bounce once.
            if self._form is form and _now() - opened > 0.4:
                self._close(self._on_cancel if get_foreground_info()[0] == 0 else None)

        form.Paint += _on_paint
        form.MouseDown += _on_mouse_down
        form.MouseMove += _on_mouse_move
        form.MouseUp += _on_mouse_up
        form.KeyDown += _on_key_down
        form.Deactivate += _on_deactivate
        self._handlers = (_on_paint, _on_mouse_down, _on_mouse_move, _on_mouse_up, _on_key_down, _on_deactivate)
        self._form = form

        left, top, right, bottom = self._screen
        hwnd = int(form.Handle.ToInt64())
        # Not form.TopMost / Bounds: see FloatingSelectionTooltip._ensure_form.
        _user32.SetWindowPos(hwnd, HWND_TOPMOST, left, top, right - left, bottom - top, SWP_NOACTIVATE)
        form.Show()
        _user32.SetWindowPos(hwnd, HWND_TOPMOST, left, top, right - left, bottom - top, SWP_NOACTIVATE)
        force_foreground("", always_on_top=True, hwnd=hwnd)
        log.info("screen capture: picker open")

    @staticmethod
    def _pointer(e: Any) -> tuple[int, int]:
        return int(e.X), int(e.Y)

    def _local_bounds(self) -> Rect:
        left, top, right, bottom = self._screen
        return 0, 0, right - left, bottom - top

    def _invalidate(self, r: Rect | None) -> None:
        if r is None or self._form is None:
            return
        import System.Drawing as Drawing  # type: ignore

        self._form.Invalidate(Drawing.Rectangle(r[0], r[1], r[2] - r[0], r[3] - r[1]))

    def _invalidate_hint(self) -> None:
        if self._hint is not None:
            x, y = self._hint_at
            self._invalidate((x, y, x + self._hint.w, y + self._hint.h))

    def _set_box(self, box: Rect | None) -> None:
        if box == self._box:
            return
        dirty = dirty_rect(self._box, box, self._border)
        self._box = box
        self._invalidate(dirty)

    def _paint(self, g: Any, clip: Any) -> None:
        if self._dim is None or self._bright is None:
            return
        import System.Drawing as Drawing  # type: ignore

        x, y, w, h = int(clip.X), int(clip.Y), int(clip.Width), int(clip.Height)
        box = self._box
        ptr = g.GetHdc()
        try:
            hdc = int(ptr.ToInt64())
            _gdi32.BitBlt(hdc, x, y, w, h, self._dim.hdc, x, y, 0x00CC0020)
            if box is not None:
                bx, by = max(x, box[0]), max(y, box[1])
                bw, bh = min(x + w, box[2]) - bx, min(y + h, box[3]) - by
                if bw > 0 and bh > 0:
                    _gdi32.BitBlt(hdc, bx, by, bw, bh, self._bright.hdc, bx, by, 0x00CC0020)
            if self._from is None and self._hint is not None:
                _gdi32.BitBlt(hdc, *self._hint_at, self._hint.w, self._hint.h, self._hint.hdc, 0, 0, 0x00CC0020)
        finally:
            g.ReleaseHdc(ptr)
        if box is not None:
            b = self._border
            left, top, right, bottom = box
            brush = Drawing.SolidBrush(Drawing.Color.FromArgb(*self._accent))
            # Outside the box, so the line never covers what is boxed.
            for rx, ry, rw, rh in (
                (left - b, top - b, right - left + 2 * b, b), (left - b, bottom, right - left + 2 * b, b),
                (left - b, top, b, bottom - top), (right, top, b, bottom - top),
            ):
                g.FillRectangle(brush, Drawing.Rectangle(rx, ry, rw, rh))
            brush.Dispose()

    def _finish(self, box: Rect) -> None:
        from PIL import Image

        surf = self._bright
        assert surf is not None
        left, top = self._screen[:2]
        raw = ctypes.string_at(surf.bits + box[1] * surf.w * 4, (box[3] - box[1]) * surf.w * 4)
        rows = Image.frombuffer("RGB", (surf.w, box[3] - box[1]), raw, "raw", "BGRX", surf.w * 4, 1)
        picture = rows.crop((box[0], 0, box[2], box[3] - box[1]))
        on_pick = self._on_pick
        on_screen = (box[0] + left, box[1] + top, box[2] + left, box[3] + top)
        log.info("screen capture: picked %dx%d", picture.width, picture.height)
        self._close(lambda: on_pick(on_screen, picture) if on_pick is not None else None)

    def _close(self, then: Callable[[], None] | None) -> None:
        """Take the picker down, free the pictures, then run `then` on a worker thread."""
        form, self._form = self._form, None
        surfaces = (self._bright, self._dim, self._hint)
        self._bright = self._dim = self._hint = None
        self._from = self._box = None
        self._on_pick = self._on_cancel = None
        if form is not None:
            try:
                form.Hide()
                form.Dispose()
            except Exception:
                log.exception("screen capture: closing the picker failed")
        self._handlers = ()
        for surf in surfaces:
            if surf is not None:
                surf.dispose()
        if form is not None and then is not None:
            threading.Thread(target=then, daemon=True, name="ScreenCapture").start()
