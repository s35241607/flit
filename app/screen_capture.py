"""Box a part of the screen (the capture hotkey, Alt+Q).

The screen is copied first and the copy is shown, dimmed, in one borderless window over
every monitor: what is boxed is what was there when the key was pressed (a menu or a
video frame does not get away), and Flit's own dimming is never in the picture. All
coordinates are physical pixels of the virtual screen (the process is per-monitor DPI
aware), so a box may cross monitors of different scale.

The box stays up once it is drawn: the words Windows reads in it are marked on the
picture (so the user sees what 朗讀 and 複製文字 will use, and what was cut off), its edges
can be moved, and capture_marks.py draws on it. Nothing leaves this module until an action
is chosen in the panel.

Nothing here runs or is kept while the picker is closed; the picture is held in memory
only and never logged."""

from __future__ import annotations

import base64
import ctypes
import io
import logging
import threading
import time
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from capture_marks import (
    COLOURS,
    FONT_FAMILY,
    MOSAIC_DIP,
    STROKES_DIP,
    TEXT_DIP,
    TOOLS,
    Mark,
    Marks,
    draw_mosaic,
    draw_on_surface,
    draw_vector,
    make_pen,
)
from capture_motion import (
    FLASH_S,
    HANDLES_S,
    LEAVE_S,
    SCAN_S,
    WIPE_S,
    carry_wipes,
    flash_alpha,
    handle_size,
    leave_radius,
    open_radius,
    panel_frame,
    reach,
    scan_band,
    wipe,
)
from hotkey import (
    HWND_TOPMOST,
    SWP_NOACTIVATE,
    force_foreground,
    get_cursor_point,
    get_foreground_info,
    monitor_rect_at,
    region_anchor,
    visible_window_rects,
)
from screen_text import OcrUnavailable, count_words, lines_text, read_lines
from selection_tooltip import (
    _BLENDFUNCTION,
    BEAM_LEN,
    BEAM_PEAK_U,
    DONE_FULL_S,
    GLIDE,
    PRESS_S,
    PRESS_SCALE,
    SPRING_S,
    SRCCOPY,
    SpringValue,
    _dwmapi,
    _font_installed,
    _FramePump,
    _intptr,
    _gdi32,
    _guarded,
    _make_round_path,
    _msimg32,
    _now,
    _Surface,
    _user32,
    action_glyph,
    beam_phase,
    beam_strength,
    done_fill,
    done_strength,
    hex_rgb,
    mix_rgb,
    outline_pieces,
    press_scale,
)


if TYPE_CHECKING:
    from PIL import Image

log = logging.getLogger("flit")

Rect = tuple[int, int, int, int]

MIN_SIDE = 6  # a smaller box is a click or a slip: the picker stays open
MAX_SIDE = 2400  # a longer picture is scaled down before it is sent (engines do so too)
MAX_BYTES = 3_500_000  # a PNG over this is sent as JPEG
DIM = 0.45
HINT = "拖曳框選，或點一下選整個視窗　Esc 取消"
BEAM_AREA = 700_000  # a box this large takes long enough to read for the light to run
SPRING_SOFT = (300.0, 32.0)  # the light between windows: no overshoot past an edge
SRCCOPY_CAPTUREBLT = 0x00CC0020 | 0x40000000

_user32.GetDC.argtypes = [wintypes.HWND]
_user32.GetDC.restype = wintypes.HDC
_user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
_user32.ReleaseDC.restype = ctypes.c_int
_gdi32.CreateEllipticRgn.argtypes = [ctypes.c_int] * 4
_gdi32.CreateEllipticRgn.restype = wintypes.HANDLE
_gdi32.CreateRectRgn.argtypes = [ctypes.c_int] * 4
_gdi32.CreateRectRgn.restype = wintypes.HANDLE
_gdi32.CombineRgn.argtypes = [wintypes.HANDLE, wintypes.HANDLE, wintypes.HANDLE, ctypes.c_int]
_gdi32.CombineRgn.restype = ctypes.c_int
_gdi32.ExtSelectClipRgn.argtypes = [wintypes.HDC, wintypes.HANDLE, ctypes.c_int]
_gdi32.ExtSelectClipRgn.restype = ctypes.c_int
_user32.InvalidateRgn.argtypes = [wintypes.HWND, wintypes.HANDLE, wintypes.BOOL]
_user32.InvalidateRgn.restype = wintypes.BOOL
_gdi32.SaveDC.argtypes = [wintypes.HDC]
_gdi32.RestoreDC.argtypes = [wintypes.HDC, ctypes.c_int]
_gdi32.IntersectClipRect.argtypes = [wintypes.HDC] + [ctypes.c_int] * 4
_gdi32.SetPixel.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
RGN_AND, RGN_OR, RGN_XOR, RGN_DIFF = 1, 2, 3, 4
_gdi32.SelectClipRgn.argtypes = [wintypes.HDC, wintypes.HANDLE]
_gdi32.SelectClipRgn.restype = ctypes.c_int
_imm32 = ctypes.WinDLL("imm32")
_imm32.ImmAssociateContext.argtypes = [wintypes.HWND, wintypes.HANDLE]
_imm32.ImmAssociateContext.restype = wintypes.HANDLE


def box_of(a: tuple[int, int], b: tuple[int, int], bounds: Rect) -> Rect:
    """The box dragged from `a` to `b` in any direction, inside `bounds`
    (left, top, right, bottom)."""
    left, top, right, bottom = bounds
    xs = sorted(max(left, min(right, p[0])) for p in (a, b))
    ys = sorted(max(top, min(bottom, p[1])) for p in (a, b))
    return xs[0], ys[0], xs[1], ys[1]


def _inside(r: Rect, p: tuple[int, int]) -> bool:
    return r[0] <= p[0] < r[2] and r[1] <= p[1] < r[3]


def is_box(r: Rect) -> bool:
    return r[2] - r[0] >= MIN_SIDE and r[3] - r[1] >= MIN_SIDE


def _keep_paint_buffer(size: tuple[int, int] | None) -> None:
    """Let WinForms keep one double buffer of up to `size` while the picker moves (None:
    back to its own small limit, and free it). It otherwise makes and frees one for every
    paint above 225 x 96, which costs 10 ms at 4K."""
    import System.Drawing as Drawing  # type: ignore

    context = Drawing.BufferedGraphicsManager.Current
    context.MaximumBuffer = Drawing.Size(*(size or (225, 96)))
    if size is None:
        context.Invalidate()


def _combine(region: Any, other: Any, how: int) -> None:
    """Change `region` by `other`, which is used up."""
    _gdi32.CombineRgn(region, region, other, how)
    _gdi32.DeleteObject(other)


def _area(r: Rect) -> int:
    return (r[2] - r[0]) * (r[3] - r[1])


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


def picture_file(image: Image.Image, ext: str) -> bytes:
    """The picture as a file of the type the user picked (.jpg / .jpeg, else PNG)."""
    out = io.BytesIO()
    if ext.lower() in (".jpg", ".jpeg"):
        image.convert("RGB").save(out, "JPEG", quality=92)
    else:
        image.convert("RGB").save(out, "PNG")
    return out.getvalue()


def picture_for_clipboard(image: Image.Image) -> tuple[bytes, bytes]:
    """(PNG, DIB): a DIB is a BMP file without its 14-byte file header."""
    out = io.BytesIO()
    image.convert("RGB").save(out, "BMP")
    return picture_file(image, ".png"), out.getvalue()[14:]


def virtual_screen() -> Rect:
    left, top, w, h = (int(_user32.GetSystemMetrics(i)) for i in (76, 77, 78, 79))
    return left, top, left + w, top + h


@dataclass
class Picked:
    """What the user chose to do with the box: `action` is one of ACTIONS, "image" (copy
    the picture) or "save" (to `path`). `picture` has the marks in it. `text` is what
    Windows read in the box, None when it had not finished."""

    box: Rect
    picture: Image.Image
    action: str
    text: str | None = None
    path: str = ""


# Also what the toolbar offers under 換動作, in the same order.
ACTIONS: tuple[tuple[str, str, str], ...] = (
    ("translate", "翻譯", "languages"),
    ("speak", "朗讀", "volume-2"),
    ("copy", "複製文字", "copy"),
    ("ask", "提問", "message-circle"),
)
TOOL_HINTS = {
    "rect": "方框　R", "arrow": "箭頭　A", "pen": "畫筆　P", "text": "文字　T", "mosaic": "馬賽克　M",
    "size": "粗細與字級　[ 和 ]", "undo": "復原　Ctrl+Z", "redo": "重做　Ctrl+Y",
    "image": "複製圖片　Ctrl+C", "save": "儲存圖片　Ctrl+S", "close": "關閉　Esc",
    "translate": "AI 看圖翻譯　Enter", "speak": "朗讀圖中文字", "copy": "複製圖中文字",
    "ask": "附上這張圖問 AI",
}
REST_HINT = "拖曳邊角可調整範圍"
TOOL_HINT_ON = {
    "text": "點一下圖片輸入文字，Enter 完成", "mosaic": "拖曳蓋住不想讓人看到的內容",
    "rect": "在圖片上拖曳畫方框", "arrow": "在圖片上拖曳畫箭頭", "pen": "在圖片上拖曳畫線",
}
PANEL_W, PANEL_H = 640.0, 158.0
HANDLES = ("nw", "n", "ne", "e", "se", "s", "sw", "w")


def word_in(rect: tuple[float, float, float, float], box: Rect, hidden: list[Rect]) -> bool:
    """A word counts as boxed when more than half of it is inside and no mosaic is over
    its middle. The words that count are the ones marked, read aloud and copied."""
    x0, y0, x1, y1 = rect
    w, h = max(0.0, min(x1, box[2]) - max(x0, box[0])), max(0.0, min(y1, box[3]) - max(y0, box[1]))
    if w * h <= 0.5 * max(1e-6, (x1 - x0) * (y1 - y0)):
        return False
    return not any(x1 > r[0] and x0 < r[2] and y1 > r[1] and y0 < r[3] and _covers(r, rect) for r in hidden)


def _covers(r: Rect, rect: tuple[float, float, float, float]) -> bool:
    """Mosaic over a fifth of a word is enough: what is left could give it away."""
    x0, y0, x1, y1 = rect
    w, h = min(x1, r[2]) - max(x0, r[0]), min(y1, r[3]) - max(y0, r[1])
    return w * h >= 0.2 * (x1 - x0) * (y1 - y0)


def boxed_words(lines: list[Any], box: Rect, hidden: list[Rect]) -> tuple[list[Any], list[Rect]]:
    """(the lines with only the words that count, the bars that mark them): one bar for
    each run of neighbouring words of a line."""
    kept: list[Any] = []
    bars: list[Rect] = []
    for line in lines:
        words: list[Any] = []
        run: list[tuple[float, float, float, float]] = []
        for word in [*line, None]:
            if word is not None and word_in(word[1], box, hidden):
                words.append(word)
                run.append(word[1])
            elif run:
                bars.append((
                    int(min(r[0] for r in run)) - 2, int(min(r[1] for r in run)) - 2,
                    int(max(r[2] for r in run)) + 3, int(max(r[3] for r in run)) + 3,
                ))
                run = []
        if words:
            kept.append(words)
    return kept, bars


def handle_points(box: Rect) -> dict[str, tuple[int, int]]:
    left, top, right, bottom = box
    mx, my = (left + right) // 2, (top + bottom) // 2
    return {
        "nw": (left, top), "n": (mx, top), "ne": (right, top), "e": (right, my),
        "se": (right, bottom), "s": (mx, bottom), "sw": (left, bottom), "w": (left, my),
    }


def handle_at(box: Rect, p: tuple[int, int], reach: int) -> str:
    """The handle under `p`: a corner first, then anywhere along an edge."""
    points = handle_points(box)
    for name in ("nw", "ne", "se", "sw"):
        if abs(p[0] - points[name][0]) <= reach and abs(p[1] - points[name][1]) <= reach:
            return name
    left, top, right, bottom = box
    near = reach // 2 + 1
    if left <= p[0] <= right:
        if abs(p[1] - top) <= near:
            return "n"
        if abs(p[1] - bottom) <= near:
            return "s"
    if top <= p[1] <= bottom:
        if abs(p[0] - left) <= near:
            return "w"
        if abs(p[0] - right) <= near:
            return "e"
    return ""


def resized(box: Rect, edges: str, dx: int, dy: int, bounds: Rect) -> Rect:
    """`box` with the edges named in `edges` moved; past the other edge it turns over."""
    left, top, right, bottom = box
    if "w" in edges:
        left += dx
    if "e" in edges:
        right += dx
    if "n" in edges:
        top += dy
    if "s" in edges:
        bottom += dy
    return box_of((left, top), (right, bottom), bounds)


def moved(box: Rect, dx: int, dy: int, bounds: Rect) -> Rect:
    dx = max(bounds[0] - box[0], min(bounds[2] - box[2], dx))
    dy = max(bounds[1] - box[1], min(bounds[3] - box[3], dy))
    return box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy


def panel_place(box: Rect, w: int, h: int, work: Rect, gap: int) -> tuple[int, int]:
    """Under the box, else above it, else beside it, else over its bottom edge; always
    inside the work area."""
    left, top, right, bottom = work
    x = max(left + gap, min(right - gap - w, (box[0] + box[2] - w) // 2))
    if box[3] + gap + h <= bottom - gap // 2:
        return x, max(top, box[3] + gap)
    if box[1] - gap - h >= top + gap // 2:
        return x, min(bottom - h, box[1] - gap - h)
    y = max(top + gap, min(bottom - gap - h, box[3] - h))
    if box[2] + gap + w <= right:
        return box[2] + gap, y
    if box[0] - gap - w >= left:
        return box[0] - gap - w, y
    return x, bottom - gap - h


class RegionPicker:
    """Two stages in one window: drag a box, then the box stays up with its words marked,
    handles to change it, tools to draw on it and a panel with what to do with it."""

    def __init__(self, get_host_form: Callable[[], Any], read_lines: Callable[[Any], list[Any]] = read_lines) -> None:
        self._get_host_form = get_host_form
        self._read_lines = read_lines
        self._form: Any = None
        self._handlers: tuple[Any, ...] = ()
        self._bright: _Surface | None = None  # the screen as it was
        self._shown: _Surface | None = None  # ...with the marks
        self._dim: _Surface | None = None
        self._hint: _Surface | None = None
        self._panel: _Surface | None = None
        self._hint_at: tuple[int, int] = (0, 0)
        self._screen: Rect = (0, 0, 1, 1)
        self._pal: dict[str, Any] = {}
        self._zoom = 1.0
        self._scale = 1.0  # of the monitor the box is on
        self._panel_zoom = 1.0  # the part of `_scale` that is not the monitor
        self._border = 2
        self._accent: tuple[int, int, int] = (96, 165, 250)
        self._icon_family = ""
        self._cursors: dict[str, Any] = {}
        # Kept from one capture to the next.
        self._colour = COLOURS[0]
        self._size = 1
        self._motion = "off"  # full / reduced / off, read at each opening
        self._pump = _FramePump(get_host_form, self._frame)
        self._on_pick: Callable[[Picked], None] | None = None
        self._on_cancel: Callable[[], None] | None = None
        self._reset()

    def _reset(self) -> None:
        self._box: Rect | None = None
        self._editing = False
        # What the pressed button does: ("new" | "move" | "size" | "mark", start, box, edges)
        self._drag: tuple[str, tuple[int, int], Rect | None, str] | None = None
        self._marks = Marks()
        self._live: Mark | None = None
        self._tool = ""
        self._typing: Any = None
        self._modal = False
        self._panel_at: tuple[int, int] | None = None
        self._buttons: list[tuple[Rect, str]] = []
        self._hover = self._pressed = ""
        # Reading the words (one at a time, of the newest box).
        self._lines: list[Any] = []
        self._bars: list[Rect] = []
        self._text = ""
        self._read_box: Rect | None = None  # the box `_lines` was read for
        self._reading: Rect | None = None
        self._no_ocr = False
        # The windows on the screen, front first, and the one a click would box.
        self._windows: list[Rect] = []
        self._window: Rect | None = None
        self._glide: list[SpringValue] | None = None
        self._glide_shown: Rect | None = None
        # Motion: when each effect started (0.0: not running).
        self._centre: tuple[int, int] = (0, 0)
        self._full_reach = 1.0
        self._light: Any = None  # the scan's gradient
        self._swept = 0.0  # the dimming's radius at the last frame
        self._ring: Any = None  # the region being painted, during _sweep
        self._open_t0 = self._scan_t0 = self._beam_t0 = self._beam_done = 0.0
        self._handles_t0 = self._panel_t0 = 0.0
        self._wipes: dict[Rect, tuple[float, int]] = {}
        self._leave: tuple[float, tuple[int, int, int]] | None = None
        self._hover_box: Any = None  # (x spring, y spring, at rest)
        self._tool_box: Any = None
        self._press_at0: tuple[str, float] | None = None

    @property
    def is_open(self) -> bool:
        return self._form is not None and self._leave is None

    def open(
        self,
        palette: dict[str, Any],
        on_pick: Callable[[Picked], None],
        on_cancel: Callable[[], None],
        on_grabbed: Callable[[], None] | None = None,
        zoom: float = 1.0,
        motion: str = "off",
    ) -> bool:
        """Show the picker (any thread). `on_pick(picked)` or `on_cancel()` is called
        once, on a worker thread, after it has closed; `on_grabbed` as soon as the
        screen has been copied."""

        def _ui_open() -> None:
            if self._leave is not None:
                self._close(None)
                if _dwmapi is not None:
                    _dwmapi.DwmFlush()  # off the screen before it is copied again
            if self._form is not None:
                return
            try:
                self._motion = motion
                self._zoom = max(0.7, min(1.5, zoom))
                self._open_on_ui_thread(palette, on_pick, on_cancel)
                if on_grabbed is not None:
                    on_grabbed()
            except Exception:
                log.exception("screen capture: opening the picker failed")
                self._close(None)

        return self._post(_ui_open)

    def cancel(self) -> None:
        self._post(lambda: None if self._modal or self._leave is not None else self._go(self._on_cancel))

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

    # ---- UI thread: opening ---------------------------------------------------------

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
        self._shown = _Surface(w, h)
        _gdi32.BitBlt(self._shown.hdc, 0, 0, w, h, self._bright.hdc, 0, 0, SRCCOPY)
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
        s = self._scale = where["dpi"] / 96.0
        self._panel_zoom = 1.0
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
        self, palette: dict[str, Any], on_pick: Callable[[Picked], None], on_cancel: Callable[[], None]
    ) -> None:
        import clr  # type: ignore

        clr.AddReference("System.Windows.Forms")
        clr.AddReference("System.Drawing")
        import System.Drawing as Drawing  # type: ignore
        import System.Reflection as Reflection  # type: ignore
        import System.Windows.Forms as WF  # type: ignore

        self._reset()
        self._on_pick, self._on_cancel = on_pick, on_cancel
        self._pal = palette
        self._icon_family = next(
            (f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if _font_installed(f)), "Segoe MDL2 Assets"
        )
        self._accent = hex_rgb(palette["accent"])
        self._grab()
        self._make_hint(palette)
        left, top, right, bottom = self._screen
        self._windows = [
            box_of((r[0] - left, r[1] - top), (r[2] - left, r[3] - top), self._local_bounds())
            for r in visible_window_rects()
        ]
        pt = get_cursor_point() or (left, top)
        self._centre = pt[0] - left, pt[1] - top
        self._full_reach = reach(self._centre, self._local_bounds())
        self._point_at_window(self._centre)
        c = WF.Cursors
        self._cursors = {
            "": c.Cross, "move": c.SizeAll, "hand": c.Hand, "text": c.IBeam,
            "nw": c.SizeNWSE, "se": c.SizeNWSE, "ne": c.SizeNESW, "sw": c.SizeNESW,
            "n": c.SizeNS, "s": c.SizeNS, "e": c.SizeWE, "w": c.SizeWE,
        }

        form = WF.Form()
        form.FormBorderStyle = getattr(WF.FormBorderStyle, "None")
        form.ShowInTaskbar = False
        form.StartPosition = WF.FormStartPosition.Manual
        form.KeyPreview = True
        form.BackColor = Drawing.Color.Black
        form.Cursor = c.Cross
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
            if self._leave is not None:
                return
            if e.Button == WF.MouseButtons.Right:
                self._back()
            elif e.Button == WF.MouseButtons.Left:
                self._press_at(self._pointer(e))

        @_guarded
        def _on_mouse_move(_sender: Any, e: Any) -> None:
            if self._leave is None:
                self._move_to(self._pointer(e))

        @_guarded
        def _on_mouse_up(_sender: Any, e: Any) -> None:
            if e.Button == WF.MouseButtons.Left and self._leave is None:
                self._release_at(self._pointer(e))

        @_guarded
        def _on_key_down(_sender: Any, e: Any) -> None:
            if self._leave is None and self._key(str(e.KeyCode), bool(e.Control), bool(e.Shift)):
                e.Handled = True
                e.SuppressKeyPress = True

        opened = _now()

        @_guarded
        def _on_deactivate(_sender: Any, _e: Any) -> None:
            # Another window came to the front (Alt+Tab): it stays there. While the
            # picker is still coming up the focus may bounce once; the save dialog is ours.
            if self._form is form and not self._modal and self._leave is None and _now() - opened > 0.4:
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
        # The tools' letter keys must arrive as keys with a Chinese input method on; the
        # text box of the text tool is a window of its own and keeps the input method.
        _imm32.ImmAssociateContext(hwnd, None)
        # Not form.TopMost / Bounds: see FloatingSelectionTooltip._ensure_form.
        _user32.SetWindowPos(hwnd, HWND_TOPMOST, left, top, right - left, bottom - top, SWP_NOACTIVATE)
        form.Show()
        _user32.SetWindowPos(hwnd, HWND_TOPMOST, left, top, right - left, bottom - top, SWP_NOACTIVATE)
        force_foreground("", always_on_top=True, hwnd=hwnd)
        if self._motion == "full":
            _keep_paint_buffer(self._local_bounds()[2:])
            self._open_t0 = _now()
            self._pump.start()
        log.info("screen capture: picker open")

    @staticmethod
    def _pointer(e: Any) -> tuple[int, int]:
        return int(e.X), int(e.Y)

    def _sc(self, dip: float) -> int:
        return int(round(dip * self._scale))

    def _local_bounds(self) -> Rect:
        left, top, right, bottom = self._screen
        return 0, 0, right - left, bottom - top

    # ---- UI thread: mouse and keys --------------------------------------------------

    def _press_at(self, p: tuple[int, int]) -> None:
        if self._open_t0:  # the drag does not wait for the opening
            self._open_t0 = 0.0
            self._invalidate(self._local_bounds())
        if self._typing is not None:
            self._end_typing(keep=True)
            if not self._button_at(p):
                return  # this click only ended the text
        if not self._editing or self._box is None:
            self._drag = ("new", p, None, "")
            self._invalidate_hint()
            return
        button = self._button_at(p)
        if button:
            self._pressed = "" if button == "panel" else button
            if self._pressed and self._motion == "full":
                self._press_at0 = (button, _now())
                self._pump.start()
            self._draw_panel()
            return
        edges = handle_at(self._box, p, self._sc(9))
        if edges:
            self._drag = ("size", p, self._box, edges)
        elif self._tool and _inside(self._box, p):
            if self._tool == "text":
                self._start_typing(p)
                return
            width = self._px(MOSAIC_DIP if self._tool == "mosaic" else STROKES_DIP[self._size])
            self._live = Mark(self._tool, self._colour, width, [p])
            self._drag = ("mark", p, self._box, "")
            return
        elif self._tool:
            return  # a slip past the edge while drawing must not start another box
        elif _inside(self._box, p):
            self._drag = ("move", p, self._box, "")
        else:
            self._drag = ("new", p, self._box, "")
        # The panel stays until the box really changes (_set_box): a click moves nothing.

    def _move_to(self, p: tuple[int, int]) -> None:
        if self._drag is None:
            self._hover_at(p)
            return
        what, start, box, edges = self._drag
        bounds = self._local_bounds()
        if what == "new":
            new = box_of(start, p, bounds)
            if is_box(new) or (box is None and self._box is not None):  # a click is no box
                self._set_box(new)
        elif what == "size" and box is not None:
            new = resized(box, edges, p[0] - start[0], p[1] - start[1], bounds)
            if is_box(new):
                self._set_box(new)
        elif what == "move" and box is not None:
            self._set_box(moved(box, p[0] - start[0], p[1] - start[1], bounds))
        elif what == "mark" and self._live is not None and box is not None:
            q = (max(box[0], min(box[2], p[0])), max(box[1], min(box[3], p[1])))
            live = self._live
            if q == live.points[-1]:
                return
            before = live.bounds()
            if live.kind == "pen":
                # Drawn for good at once, one piece at a time: a long line stays quick.
                assert self._shown is not None
                piece = Mark("pen", live.colour, live.width, [live.points[-1], q])
                live.points.append(q)
                draw_on_surface(self._shown, piece, _Surface)
                self._invalidate(piece.bounds())
                return
            live.points = [live.points[0], q]
            self._invalidate(before)
            self._invalidate(live.bounds())

    def _release_at(self, p: tuple[int, int]) -> None:
        if self._pressed:
            pressed, self._pressed = self._pressed, ""
            self._draw_panel()
            if self._button_at(p) == pressed:
                self._command(pressed)
            return
        if self._drag is None:
            return
        self._move_to(p)
        what = self._drag[0]
        self._drag = None
        if what == "mark":
            live, self._live = self._live, None
            if live is not None:
                if live.drawn(self._sc(4)):
                    self._add_mark(live, drawn=live.kind == "pen" and len(live.points) > 1)
                else:
                    self._invalidate(live.bounds())
            return
        if self._box is None or not is_box(self._box):
            if self._window is None or not is_box(self._window):
                self._set_box(None)
                self._invalidate_hint()
                return
            self._set_box(self._window)  # a click takes the window under the pointer
        first = not self._editing
        self._editing = True
        if first:
            log.info("screen capture: boxed %dx%d", self._box[2] - self._box[0], self._box[3] - self._box[1])
        self._put_panel(pop=True)
        if self._motion == "full":
            now = _now()
            self._handles_t0 = now
            if what == "new":
                self._scan_t0 = now
            if not self._text_ready() and _area(self._box) >= BEAM_AREA:
                self._beam_t0, self._beam_done = now, 0.0
            self._pump.start()
        self._read_words()
        self._invalidate(self._around(self._box))  # the size tag goes with the drag
        self._hover_at(p)

    def _hover_at(self, p: tuple[int, int]) -> None:
        if self._box is None:
            self._point_at_window(p)
            return
        if not self._editing:
            return
        button = self._button_at(p)
        edges = "" if button else handle_at(self._box, p, self._sc(9))
        inside = _inside(self._box, p)
        if button:
            cursor = "" if button == "panel" else "hand"
        else:
            cursor = edges or ("" if not inside else "text" if self._tool == "text" else "" if self._tool else "move")
        if button == "panel":
            self._form.Cursor = self._arrow_cursor()
        elif self._form.Cursor != self._cursors[cursor]:
            self._form.Cursor = self._cursors[cursor]
        hover = "" if button == "panel" else button
        if hover != self._hover:
            self._hover = hover
            self._glide_to("_hover_box", self._button_rect(hover))
            self._draw_panel()

    def _button_rect(self, name: str) -> Rect | None:
        return next((r for r, n in self._buttons if n == name), None) if name else None

    def _point_at_window(self, p: tuple[int, int]) -> None:
        """Light up the window under the pointer: a click boxes it."""
        found = next((r for r in self._windows if _inside(r, p)), None)
        if found is None:
            left, top = self._screen[:2]
            found = self._monitor_at((p[0] + left, p[1] + top))
        if found == self._window:
            return
        now = _now()
        before = self._window_at(now)
        self._window = found
        if self._motion == "full" and before is not None:
            if self._glide is None:
                self._glide = [SpringValue(v, SPRING_SOFT, now) for v in before]
            for spring, v in zip(self._glide, found):
                spring.set_target(v, now)
            self._glide_shown = self._glide_shown if self._glide_shown is not None else before
            self._pump.start()
        else:
            self._invalidate(self._around(before))
            self._invalidate(self._around(found))
            self._glide_shown = found

    def _monitor_at(self, p: tuple[int, int]) -> Rect:
        """The whole monitor `p` is on, for the desktop itself."""
        left, top = self._screen[:2]
        r = monitor_rect_at(p) or self._screen
        return box_of((r[0] - left, r[1] - top), (r[2] - left, r[3] - top), self._local_bounds())

    @staticmethod
    def _arrow_cursor() -> Any:
        import System.Windows.Forms as WF  # type: ignore

        return WF.Cursors.Default

    def _back(self) -> None:
        """Esc or a right click: one layer at a time (text, tool, picker)."""
        if self._typing is not None:
            self._end_typing(keep=False)
        elif self._drag is not None and self._drag[0] == "mark":
            self._drag, self._live = None, None
            self._redraw_marks()
        elif self._tool:
            self._set_tool("")
        else:
            self._go(self._on_cancel)

    def _key(self, key: str, ctrl: bool, shift: bool) -> bool:
        """True when the key was used. Keys typed into the text tool's box stay there."""
        if self._typing is not None:
            if key == "Escape":
                self._end_typing(keep=False)
                return True
            if key in ("Return", "Enter") and not shift:
                self._end_typing(keep=True)
                return True
            return False
        if key == "Escape":
            self._back()
            return True
        if key in ("Return", "Enter") and self._box is None and self._drag is None and self._window is not None:
            x, y = self._window[:2]
            self._drag = ("new", (x, y), None, "")
            self._release_at((x, y))
            return True
        if not self._editing or self._box is None or self._drag is not None:
            return False
        if ctrl:
            command = {"C": "image", "S": "save", "Z": "redo" if shift else "undo", "Y": "redo"}.get(key)
            if command:
                self._command(command)
            return command is not None
        if key in ("Return", "Enter"):
            self._command("translate")
            return True
        for prefix in ("D", "NumPad"):
            if key.startswith(prefix) and key[len(prefix):] in ("1", "2", "3", "4"):
                self._command(ACTIONS[int(key[len(prefix):]) - 1][0])
                return True
        tool = {"R": "rect", "A": "arrow", "P": "pen", "T": "text", "M": "mosaic"}.get(key)
        if tool:
            self._command(tool)
            return True
        if key in ("OemOpenBrackets", "OemCloseBrackets", "Oem6"):
            self._size = max(0, min(len(STROKES_DIP) - 1, self._size + (-1 if key == "OemOpenBrackets" else 1)))
            self._draw_panel()
            return True
        step = {"Left": (-1, 0), "Right": (1, 0), "Up": (0, -1), "Down": (0, 1)}.get(key)
        if step:
            # Arrows move the box by a pixel, with Shift its right and bottom edge.
            bounds = self._local_bounds()
            new = resized(self._box, "se", *step, bounds) if shift else moved(self._box, *step, bounds)
            if is_box(new):
                self._set_box(new)
                self._put_panel()
                self._read_words()
            return True
        return False

    def _command(self, name: str) -> None:
        if name in TOOLS:
            self._set_tool("" if self._tool == name else name)
        elif name.startswith("#"):
            self._colour = name
            self._draw_panel()
        elif name == "size":
            self._size = (self._size + 1) % len(STROKES_DIP)
            self._draw_panel()
        elif name in ("undo", "redo"):
            if self._marks.undo() if name == "undo" else self._marks.redo():
                self._redraw_marks()
        elif name == "close":
            self._go(self._on_cancel)
        elif name == "save":
            self._save()
        else:
            self._finish(name)

    def _set_tool(self, tool: str) -> None:
        self._tool = tool
        self._glide_to("_tool_box", self._button_rect(tool))
        for r in self._bars:  # the word marks step aside while the user draws
            self._invalidate(r)
        self._draw_panel()

    # ---- UI thread: marks -----------------------------------------------------------

    def _px(self, dip: float) -> float:
        """Marks belong to the picture: they follow the monitor's scale, not the zoom."""
        return max(1.0, dip * self._scale / self._panel_zoom)

    def _add_mark(self, mark: Mark, drawn: bool = False) -> None:
        assert self._shown is not None
        self._marks.add(mark)
        if not drawn:
            draw_on_surface(self._shown, mark, _Surface)
        self._after_marks()

    def _redraw_marks(self) -> None:
        assert self._shown is not None and self._bright is not None
        _gdi32.BitBlt(self._shown.hdc, 0, 0, self._shown.w, self._shown.h, self._bright.hdc, 0, 0, SRCCOPY)
        _gdi32.GdiFlush()
        for mark in self._marks.done:
            draw_on_surface(self._shown, mark, _Surface)
        self._after_marks()

    def _after_marks(self) -> None:
        self._mark_words()
        self._invalidate(self._box)
        self._draw_panel()

    def _start_typing(self, p: tuple[int, int]) -> None:
        import System.Drawing as Drawing  # type: ignore
        import System.Windows.Forms as WF  # type: ignore

        assert self._box is not None
        height = self._px(TEXT_DIP[self._size])
        box = WF.TextBox()
        box.Multiline = True
        box.WordWrap = False
        box.BorderStyle = getattr(WF.BorderStyle, "None")
        box.Font = Drawing.Font(FONT_FAMILY, float(height), Drawing.FontStyle.Bold, Drawing.GraphicsUnit.Pixel)
        box.ForeColor = Drawing.ColorTranslator.FromHtml(self._colour)
        # Whichever ground the colour can be read on; it is gone once the text is placed.
        light = self._colour in ("#FFFFFF", "#FACC15", "#22C55E")
        box.BackColor = Drawing.ColorTranslator.FromHtml("#111827" if light else "#FFFFFF")
        line = int(box.Font.Height)
        room = self._box[2] - p[0]
        # Text placed near the right or bottom edge starts where a few letters still fit.
        x = p[0] if room >= line * 2 else max(self._box[0], self._box[2] - line * 2)
        y = max(self._box[1], min(p[1] - line // 2, self._box[3] - line))
        box.SetBounds(x, y, min(line * 3, max(line, self._box[2] - x)), line + 2)

        @_guarded
        def _on_text(_sender: Any, _e: Any) -> None:
            size = WF.TextRenderer.MeasureText(str(box.Text) + "國", box.Font)
            rows = str(box.Text).count("\n") + 1
            box.SetBounds(x, y, max(line * 3, int(size.Width)), line * rows + 2)

        box.TextChanged += _on_text
        self._typing = (box, (x, y), height, _on_text)
        self._form.Controls.Add(box)
        box.Focus()

    def _end_typing(self, keep: bool) -> None:
        box, at, height, _handler = self._typing
        self._typing = None
        text = str(box.Text).replace("\r\n", "\n").rstrip()
        colour = "#%02X%02X%02X" % (box.ForeColor.R, box.ForeColor.G, box.ForeColor.B)
        self._form.Controls.Remove(box)
        box.Font.Dispose()
        box.Dispose()
        self._form.Focus()
        mark = Mark("text", colour, height, [at], text)
        if keep and mark.drawn():
            self._add_mark(mark)

    # ---- the words in the box -------------------------------------------------------

    def _read_words(self) -> None:
        """Read the newest box on a worker thread, one at a time; what is found is marked
        while the user still drags. Only the box and a margin are read: a word the edge
        cuts through is then read whole."""
        box = self._box
        if box is None or self._reading is not None or box == self._read_box or not is_box(box):
            return
        pad = self._sc(24)
        bounds = self._local_bounds()
        area = (
            max(bounds[0], box[0] - pad), max(bounds[1], box[1] - pad),
            min(bounds[2], box[2] + pad), min(bounds[3], box[3] + pad),
        )
        picture = self._cut(self._bright, area)  # a copy: the surface may go meanwhile
        form = self._form
        self._reading = box

        def _read() -> None:
            lines: list[Any] = []
            none = False
            t0 = _now()
            try:
                lines = self._read_lines(picture)
            except OcrUnavailable:
                none = True
            except Exception:
                log.exception("screen capture: reading the text failed")
            log.debug("screen capture: read in %.0fms", (_now() - t0) * 1000)
            placed = [
                [(w, (r[0] + area[0], r[1] + area[1], r[2] + area[0], r[3] + area[1])) for w, r in line]
                for line in lines
            ]
            self._post(lambda: _done(placed, none))

        def _done(placed: list[Any], none: bool) -> None:
            if self._form is not form or form is None:
                return
            self._reading = None
            self._read_box = box
            self._no_ocr = none
            if self._beam_t0 and not self._beam_done and self._text_ready():
                self._beam_done = _now()
            self._lines = placed
            self._mark_words()
            self._draw_panel()
            if not none:
                self._read_words()  # the box has changed since

        threading.Thread(target=_read, daemon=True, name="CaptureRead").start()

    def _mark_words(self) -> None:
        old = self._bars
        if self._box is None:
            kept: list[Any] = []
            self._bars = []
        else:
            kept, self._bars = boxed_words(self._lines, self._box, self._marks.hidden())
        self._text = lines_text(kept)
        if self._bars != old:
            if self._motion == "full":
                self._wipes = carry_wipes(self._wipes, self._bars, _now())
                self._pump.start()
            for r in {*old, *self._bars}:
                self._invalidate(r)

    def _text_ready(self) -> bool:
        return self._box is not None and self._read_box == self._box

    # ---- UI thread: painting --------------------------------------------------------

    def _invalidate(self, r: Rect | None) -> None:
        if r is None or self._form is None:
            return
        import System.Drawing as Drawing  # type: ignore

        self._form.Invalidate(Drawing.Rectangle(r[0], r[1], r[2] - r[0], r[3] - r[1]))

    def _invalidate_hint(self) -> None:
        if self._hint is not None:
            x, y = self._hint_at
            self._invalidate((x, y, x + self._hint.w, y + self._hint.h))

    def _invalidate_box(self, box: Rect | None) -> None:
        self._invalidate(dirty_rect(box, None, self._border + self._sc(6)))

    def _set_box(self, box: Rect | None) -> None:
        if box == self._box:
            return
        self._hide_panel()
        now = _now()
        old = self._box if self._box is not None else self._window_now(now)
        dirty = dirty_rect(self._around(old), self._around(box), 0)
        self._scan_t0 = self._beam_t0 = self._beam_done = self._handles_t0 = 0.0
        self._box = box
        self._glide = None
        self._glide_shown = self._window
        self._mark_words()
        self._invalidate(dirty)
        if box is not None:
            self._read_words()

    def _paint(self, g: Any, clip: Any) -> None:
        if self._dim is None or self._shown is None or self._bright is None:
            return
        import System.Drawing as Drawing  # type: ignore
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore

        now = _now()
        x, y, w, h = int(clip.X), int(clip.Y), int(clip.Width), int(clip.Height)
        box = self._box
        lit = box if box is not None else self._window_now(now)  # what is not dimmed
        live = self._live
        leaving = self._leave is not None
        circle = self._circle()
        ptr = g.GetHdc()
        try:
            hdc = int(ptr.ToInt64())
            if self._ring:
                _gdi32.SelectClipRgn(hdc, self._ring)  # only this is painted (_sweep)
            if circle is not None:
                _gdi32.BitBlt(hdc, x, y, w, h, self._bright.hdc, x, y, SRCCOPY)
                (cx, cy), r = circle
                region = _gdi32.CreateEllipticRgn(int(cx - r), int(cy - r), int(cx + r) + 1, int(cy + r) + 1)
                _gdi32.ExtSelectClipRgn(hdc, region, RGN_AND)
                _gdi32.BitBlt(hdc, x, y, w, h, self._dim.hdc, x, y, SRCCOPY)
                _gdi32.SelectClipRgn(hdc, self._ring or None)
                _gdi32.DeleteObject(region)
            else:
                _gdi32.BitBlt(hdc, x, y, w, h, self._dim.hdc, x, y, SRCCOPY)
            if lit is not None:
                bx, by = max(x, lit[0]), max(y, lit[1])
                bw, bh = min(x + w, lit[2]) - bx, min(y + h, lit[3]) - by
                if bw > 0 and bh > 0:
                    _gdi32.BitBlt(hdc, bx, by, bw, bh, self._shown.hdc, bx, by, SRCCOPY)
            if live is not None and live.kind == "mosaic" and live.drawn():
                draw_mosaic(hdc, self._shown.hdc, live.rect, live.width, _Surface)
            if box is None and self._drag is None and self._hint is not None and not leaving:
                _gdi32.BitBlt(hdc, *self._hint_at, self._hint.w, self._hint.h, self._hint.hdc, 0, 0, SRCCOPY)
        finally:
            if self._ring:
                _gdi32.SelectClipRgn(hdc, None)
            g.ReleaseHdc(ptr)
        if self._ring:
            part = Drawing.Region.FromHrgn(_intptr(self._ring))
            g.SetClip(part, Drawing2D.CombineMode.Replace)
            part.Dispose()
        rect = Drawing.Rectangle
        if circle is not None and circle[1] > 4:
            # The circle's edge is a fine accent line, fading as it spreads.
            (cx, cy), r = circle
            edge = Drawing.Pen(
                Drawing.Color.FromArgb(int(200 * (1.0 - r / max(1.0, self._full_reach))) + 30, *self._accent),
                float(self._border),
            )
            g.SmoothingMode = Drawing2D.SmoothingMode.AntiAlias
            g.DrawEllipse(edge, float(cx - r), float(cy - r), float(2 * r), float(2 * r))
            g.SmoothingMode = getattr(Drawing2D.SmoothingMode, "None")
            edge.Dispose()
        if leaving:
            if box is not None:
                alpha = flash_alpha(now - self._leave[0])
                if alpha > 0.0:
                    # GDI's blend of one stretched pixel: GDI+ takes 30 ms for a 4K box.
                    spot = _Surface(1, 1)
                    red, green, blue = self._leave[1]
                    _gdi32.SetPixel(spot.hdc, 0, 0, red | green << 8 | blue << 16)
                    ptr = g.GetHdc()
                    try:
                        _msimg32.AlphaBlend(
                            int(ptr.ToInt64()), box[0], box[1], box[2] - box[0], box[3] - box[1],
                            spot.hdc, 0, 0, 1, 1, _BLENDFUNCTION(0, 0, int(255 * alpha), 0),
                        )
                    finally:
                        g.ReleaseHdc(ptr)
                        spot.dispose()
            return
        if lit is None:
            return
        accent = Drawing.SolidBrush(Drawing.Color.FromArgb(*self._accent))
        b = self._border
        left, top, right, bottom = lit
        try:
            if box is not None:
                if live is not None and live.kind in ("rect", "arrow"):
                    state = g.Save()
                    g.SetClip(rect(box[0], box[1], box[2] - box[0], box[3] - box[1]), Drawing2D.CombineMode.Intersect)
                    draw_vector(g, live)
                    g.Restore(state)
                if not self._tool and self._typing is None:
                    self._paint_words(g, (x, y, x + w, y + h), accent, now)
                self._paint_scan(g, box, now)
            # Outside the box, so the line never covers what is boxed.
            for rx, ry, rw, rh in (
                (left - b, top - b, right - left + 2 * b, b), (left - b, bottom, right - left + 2 * b, b),
                (left - b, top, b, bottom - top), (right, top, b, bottom - top),
            ):
                g.FillRectangle(accent, rect(rx, ry, rw, rh))
            if box is not None:
                self._paint_beam(g, box, now, (x, y, x + w, y + h))
            if self._editing and box is not None and (self._drag is None or self._drag[0] == "mark"):
                ground = Drawing.SolidBrush(Drawing.Color.White)
                roomy = right - left > self._sc(32), bottom - top > self._sc(32)
                for i, (name, (hx, hy)) in enumerate(handle_points(box).items()):
                    if (name in ("n", "s") and not roomy[0]) or (name in ("e", "w") and not roomy[1]):
                        continue
                    grown = handle_size(now - self._handles_t0, i) if self._handles_t0 else 1.0
                    half = int(round(max(3, self._sc(4)) * grown))
                    if half < 1:
                        continue
                    hx += -b if "w" in name else b if "e" in name else 0
                    hy += -b if "n" in name else b if "s" in name else 0
                    g.FillRectangle(accent, rect(hx - half, hy - half, 2 * half, 2 * half))
                    if half > 2:
                        g.FillRectangle(ground, rect(hx - half + 2, hy - half + 2, 2 * half - 4, 2 * half - 4))
                ground.Dispose()
        finally:
            accent.Dispose()
        self._paint_size(g, lit)
        if self._panel is not None and self._panel_at is not None:
            px, py, pw, ph = self._panel_rect(now)
            if px < x + w and px + pw > x and py < y + h and py + ph > y:
                alpha = panel_frame(now - self._panel_t0)[1] if self._panel_t0 else 1.0
                ptr = g.GetHdc()
                try:
                    hdc = int(ptr.ToInt64())
                    if (pw, ph) == (self._panel.w, self._panel.h) and alpha >= 1.0:
                        _gdi32.BitBlt(hdc, px, py, pw, ph, self._panel.hdc, 0, 0, SRCCOPY)
                    else:
                        _msimg32.AlphaBlend(
                            hdc, px, py, pw, ph, self._panel.hdc, 0, 0, self._panel.w, self._panel.h,
                            _BLENDFUNCTION(0, 0, int(round(255 * alpha)), 0),
                        )
                finally:
                    g.ReleaseHdc(ptr)

    def _paint_words(self, g: Any, clip: Rect, accent: Any, now: float) -> None:
        import System.Drawing as Drawing  # type: ignore

        wash = Drawing.SolidBrush(Drawing.Color.FromArgb(56, *self._accent))
        line = max(2, self._sc(2))
        for r in self._bars:
            if r[0] >= clip[2] or r[2] <= clip[0] or r[1] >= clip[3] or r[3] <= clip[1]:
                continue
            right = r[2]
            started = self._wipes.get(r)
            if started is not None:
                right = int(started[1] + (r[2] - started[1]) * wipe(now - started[0]))
            if right > r[0]:
                g.FillRectangle(wash, Drawing.Rectangle(r[0], r[1], right - r[0], r[3] - r[1]))
                g.FillRectangle(accent, Drawing.Rectangle(r[0], r[3] - line, right - r[0], line))
        wash.Dispose()

    def _paint_scan(self, g: Any, box: Rect, now: float) -> None:
        """One light down a new box: what is in it is being read."""
        band = scan_band(now - self._scan_t0, box) if self._scan_t0 else None
        if band is None:
            return
        import System.Drawing as Drawing  # type: ignore
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore

        top, bottom = band
        state = g.Save()
        g.SetClip(Drawing.Rectangle(box[0], box[1], box[2] - box[0], box[3] - box[1]), Drawing2D.CombineMode.Intersect)
        if self._light is None:
            # A column of pixels fading in, stretched by GDI: a GDI+ gradient across a 4K
            # box takes 20 ms a frame.
            self._light = _Surface(1, 256, alpha=True)
            column = b"".join(
                bytes([c * a // 255 for c in reversed(self._accent)] + [a]) for a in (96 * i // 255 for i in range(256))
            )
            ctypes.memmove(self._light.bits, column, len(column))
        ptr = g.GetHdc()
        try:
            hdc = int(ptr.ToInt64())
            saved = _gdi32.SaveDC(hdc)
            _gdi32.IntersectClipRect(hdc, *box)
            _msimg32.AlphaBlend(
                hdc, box[0], int(top), box[2] - box[0], int(bottom) - int(top), self._light.hdc, 0, 0, 1, 256,
                _BLENDFUNCTION(0, 0, 255, 1),
            )
            _gdi32.RestoreDC(hdc, saved)
        finally:
            g.ReleaseHdc(ptr)
        edge = Drawing.SolidBrush(Drawing.Color.FromArgb(220, *self._accent))
        g.FillRectangle(edge, float(box[0]), float(bottom) - self._border, float(box[2] - box[0]), float(self._border))
        edge.Dispose()
        g.Restore(state)

    def _paint_beam(self, g: Any, box: Rect, now: float, clip: Rect) -> None:
        """The toolbar's border light, here along the box while a large one is still being
        read; it closes to a full ring once the words are there."""
        if not self._beam_t0:
            return
        strength, fill = 1.0, 0.0
        if self._beam_done:
            t = now - self._beam_done
            strength, fill = done_strength(t, "full"), done_fill(t)
        if strength <= 0.0:
            return
        import System.Drawing as Drawing  # type: ignore

        b = self._border
        x, y = box[0] - b / 2.0 - 0.5, box[1] - b / 2.0 - 0.5
        w, h = float(box[2] - box[0] + b), float(box[3] - box[1] + b)
        total = 2.0 * (w + h)
        length = BEAM_LEN * total
        tail = beam_phase(now - self._beam_t0) * total - length
        light = (255, 255, 255)
        pen = Drawing.Pen(Drawing.Color.White, float(b))

        def stroke(s0: float, s1: float, k: float) -> None:
            pen.Color = Drawing.Color.FromArgb(*mix_rgb(self._accent, light, 0.75 * k))
            for piece in outline_pieces(x, y, w, h, 0.0, s0, s1):
                if (
                    max(piece[1], piece[3]) < clip[0] - b or min(piece[1], piece[3]) > clip[2] + b
                    or max(piece[2], piece[4]) < clip[1] - b or min(piece[2], piece[4]) > clip[3] + b
                ):
                    continue
                g.DrawLine(pen, float(piece[1]), float(piece[2]), float(piece[3]), float(piece[4]))

        steps = 40
        for i in range(steps):
            stroke(tail + i * length / steps, tail + (i + 1) * length / steps + 1.0, beam_strength((i + 0.5) / steps) * strength)
        if fill > 0.0:
            peak = tail + BEAM_PEAK_U * length
            stroke(peak, peak + fill * total, strength)
        pen.Dispose()

    def _size_rect(self, box: Rect) -> Rect:
        """The size tag: over the box's left corner, inside it at the top of the screen."""
        w, h, gap = self._sc(104), self._sc(24), self._sc(8)
        y = box[1] - gap - h
        if y < self._work_top(box):
            y = box[1] + gap
        x = max(0, min(self._local_bounds()[2] - w, box[0] - self._border))
        return x, y, x + w, y + h

    def _work_top(self, box: Rect) -> int:
        left, top = self._screen[:2]
        x, y = max(0, box[0]), max(0, box[1])
        return region_anchor((x + left, y + top, x + left, y + top))["workTop"] - top

    def _paint_size(self, g: Any, box: Rect) -> None:
        """"700 x 225" while the box changes, or on the window a click would take."""
        if self._editing and (self._drag is None or self._drag[0] in ("mark", "move")):
            return
        if box[2] - box[0] < 1:
            return
        import System.Drawing as Drawing  # type: ignore
        import System.Drawing.Text as DrawingText  # type: ignore

        r = self._size_rect(box)
        area = Drawing.RectangleF(float(r[0]), float(r[1]), float(r[2] - r[0]), float(r[3] - r[1]))
        ground = Drawing.SolidBrush(Drawing.ColorTranslator.FromHtml(self._pal["bg"]))
        ink = Drawing.SolidBrush(Drawing.ColorTranslator.FromHtml(self._pal["text"]))
        font = Drawing.Font(FONT_FAMILY, float(12 * self._scale), Drawing.FontStyle.Regular, Drawing.GraphicsUnit.Pixel)
        middle = Drawing.StringFormat(Drawing.StringFormatFlags.NoWrap)
        middle.Alignment = middle.LineAlignment = Drawing.StringAlignment.Center
        g.FillRectangle(ground, area)
        g.TextRenderingHint = DrawingText.TextRenderingHint.ClearTypeGridFit
        real = box if self._box is not None else self._window or box
        g.DrawString(f"{real[2] - real[0]} × {real[3] - real[1]}", font, ink, area, middle)
        for obj in (ground, ink, font, middle):
            obj.Dispose()

    # ---- UI thread: motion ----------------------------------------------------------

    def _circle(self) -> tuple[tuple[int, int], float] | None:
        """The part of the screen that is dimmed while the picker opens or leaves: as of
        the last frame (_sweep), so a paint in between matches what is on the screen."""
        if self._leave is not None:
            return self._centre, self._swept
        return (self._centre, self._swept) if self._open_t0 else None

    def _window_now(self, now: float) -> Rect | None:
        """The window under the pointer before a box is drawn, gliding from the last one."""
        if self._window is None or self._leave is not None:
            return None
        if self._glide is None:
            return self._window
        # As of the last frame (_slide), so every paint matches what is on the screen.
        return self._glide_shown or self._window_at(now)

    def _window_at(self, now: float) -> Rect | None:
        if self._glide is None:
            return self._window
        x0, y0, x1, y1 = (int(round(s.value(now))) for s in self._glide)
        return x0, y0, max(x0 + 1, x1), max(y0 + 1, y1)

    def _panel_rect(self, now: float) -> tuple[int, int, int, int]:
        """x, y, w, h of the panel on screen: it grows out of the side the box is on."""
        assert self._panel is not None and self._panel_at is not None and self._box is not None
        (x, y), w, h = self._panel_at, self._panel.w, self._panel.h
        scale = panel_frame(now - self._panel_t0)[0] if self._panel_t0 and self._motion == "full" else 1.0
        if abs(scale - 1.0) < 0.0005:
            return x, y, w, h
        oy = y if y >= self._box[3] else y + h
        return (
            int(round(x + w * (1.0 - scale) / 2.0)), int(round(oy + (y - oy) * scale)),
            int(round(w * scale)), int(round(h * scale)),
        )

    def _frame(self) -> bool:
        """One animation frame: repaint what moves, forget what has arrived."""
        form = self._form
        if form is None:
            return False
        now = _now()
        moving = False
        parts: list[Rect | None] = []
        if self._leave is not None:
            if now - self._leave[0] >= LEAVE_S:
                self._close(None)
                return False
            flashing = self._box if flash_alpha(now - self._leave[0] - 0.05) > 0.0 else None
            self._sweep(leave_radius(now - self._leave[0], self._full_reach), flashing)
            return True
        if self._open_t0:
            r = open_radius(now - self._open_t0, self._full_reach)
            if r is None:
                self._open_t0 = 0.0
                r = self._full_reach
            else:
                moving = True
            self._sweep(r, None)
        if self._glide is not None and self._box is None:
            arrived = all([s.settled(now, 0.5) for s in self._glide])  # every one of them snaps
            shown = self._window_at(now)
            if shown is not None and self._glide_shown is not None:
                self._slide(self._glide_shown, shown)
            if arrived:
                self._glide = None
            else:
                moving = True
        box = self._box
        if box is not None:
            wiping = [bar for bar, (t0, _x) in self._wipes.items() if now - t0 < WIPE_S + 0.05]
            if wiping:
                moving = True
                if not self._tool:
                    parts += wiping
            if self._scan_t0:
                t = now - self._scan_t0
                a, b = scan_band(t - 0.05, box), scan_band(t, box)
                if t >= SCAN_S + 0.05:
                    self._scan_t0 = 0.0
                    parts.append(box)
                else:
                    moving = True
                    ys = [v for band in (a, b) if band for v in band]
                    if ys:
                        parts.append((box[0], max(box[1], int(min(ys)) - 4), box[2], min(box[3], int(max(ys)) + 4)))
            if self._beam_t0:
                if self._beam_done and now - self._beam_done >= DONE_FULL_S:
                    self._beam_t0 = self._beam_done = 0.0
                else:
                    moving = True
                e = self._border + 2
                l, t, r, b = box
                parts += [(l - e, t - e, r + e, t + 1), (l - e, b - 1, r + e, b + e), (l - e, t, l + 1, b), (r - 1, t, r + e, b)]
            if self._handles_t0:
                half = self._sc(7) + self._border
                parts += [(x - half, y - half, x + half, y + half) for x, y in handle_points(box).values()]
                if now - self._handles_t0 >= HANDLES_S:
                    self._handles_t0 = 0.0
                else:
                    moving = True
            if self._panel_t0:
                parts.append(self._panel_room())
                if now - self._panel_t0 >= SPRING_S:
                    self._panel_t0 = 0.0
                else:
                    moving = True
            if self._panel_moving(now):
                moving = True
                self._draw_panel()
                parts.append(self._panel_room() if self._panel_t0 else None)
        rects = [part for part in parts if part is not None]
        if rects:
            # One paint of exactly these: a paint each cost three times as much.
            form.Update()
            region = _gdi32.CreateRectRgn(*rects[0])
            for part in rects[1:]:
                _combine(region, _gdi32.CreateRectRgn(*part), RGN_OR)
            self._paint_region(region)
        return moving

    def _sweep(self, radius: float, also: Rect | None) -> None:
        """Repaint the ring the dimming's edge crossed since the last frame (and `also`):
        on a 4K screen a whole repaint takes 25 ms, a ring a few."""
        self._form.Update()  # what is still waiting is painted as the last frame was
        (cx, cy), edge = self._centre, self._border + 3
        outer, inner = max(radius, self._swept) + edge, max(0.0, min(radius, self._swept) - edge)
        self._swept = radius
        ring = _gdi32.CreateEllipticRgn(int(cx - outer), int(cy - outer), int(cx + outer) + 1, int(cy + outer) + 1)
        _combine(ring, _gdi32.CreateEllipticRgn(int(cx - inner), int(cy - inner), int(cx + inner) + 1, int(cy + inner) + 1), RGN_DIFF)
        if also is not None:
            _combine(ring, _gdi32.CreateRectRgn(*also), RGN_OR)
        self._paint_region(ring)

    def _slide(self, old: Rect, new: Rect) -> None:
        """Repaint what differs between two places of the window light: the strips it
        gained and lost, both outlines and both size tags."""
        self._form.Update()
        self._glide_shown = new
        region = _gdi32.CreateRectRgn(*old)
        _combine(region, _gdi32.CreateRectRgn(*new), RGN_XOR)
        e = self._border + 1
        for l, t, r, b in (old, new):
            for part in ((l - e, t - e, r + e, t + 1), (l - e, b - 1, r + e, b + e), (l - e, t, l + 1, b), (r - 1, t, r + e, b)):
                _combine(region, _gdi32.CreateRectRgn(*part), RGN_OR)
            _combine(region, _gdi32.CreateRectRgn(*self._size_rect((l, t, r, b))), RGN_OR)
        self._paint_region(region)

    def _paint_region(self, region: Any) -> None:
        """Paint exactly this region now, and free it."""
        self._ring = region
        try:
            _user32.InvalidateRgn(int(self._form.Handle.ToInt64()), region, False)
            self._form.Update()
        finally:
            self._ring = None
            _gdi32.DeleteObject(region)

    def _panel_moving(self, now: float) -> bool:
        """The highlights gliding in the panel, or a button springing back."""
        if self._panel_at is None:
            return False
        moving = False
        for name in ("_hover_box", "_tool_box"):
            springs = getattr(self, name)
            if springs is not None and not springs[2]:
                if all(s.settled(now, 0.3) for s in springs[:2]):
                    setattr(self, name, (springs[0], springs[1], True))
                moving = True
        if self._press_at0:
            if now - self._press_at0[1] >= PRESS_S:
                self._press_at0 = None
            moving = True
        return moving

    def _panel_room(self) -> Rect | None:
        if self._panel_at is None or self._panel is None:
            return None
        x, y, w, h = *self._panel_at, self._panel.w, self._panel.h
        mx, my = w // 30, h // 12
        return x - mx, y - my, x + w + mx, y + h + my

    def _around(self, box: Rect | None) -> Rect | None:
        """Everything painted for a box: its line, handles and size tag."""
        if box is None:
            return None
        tag = self._size_rect(box)
        out = self._border + self._sc(7)
        return (
            min(box[0] - out, tag[0]), min(box[1] - out, tag[1]), max(box[2] + out, tag[2]), max(box[3] + out, tag[3]),
        )

    def _glide_to(self, which: str, r: Rect | None) -> None:
        """Send a highlight of the panel to a button; it appears in place the first time."""
        now = _now()
        old = getattr(self, which)
        if r is None:
            setattr(self, which, None)
        elif old is None or self._motion != "full":
            setattr(self, which, (SpringValue(r[0], GLIDE, now), SpringValue(r[1], GLIDE, now), True))
        else:
            # A chip and a tool differ in size: only a move within a row glides.
            if old[1].target != r[1]:
                old[0].snap(r[0], now)
                old[1].snap(r[1], now)
                setattr(self, which, (old[0], old[1], True))
                return
            old[0].set_target(r[0], now)
            setattr(self, which, (old[0], old[1], False))
            self._pump.start()

    # ---- UI thread: the panel -------------------------------------------------------

    def _hide_panel(self) -> None:
        if self._panel_at is not None and self._panel is not None:
            x, y = self._panel_at
            self._invalidate((x, y, x + self._panel.w, y + self._panel.h))
        self._invalidate(self._panel_room())  # it may still be springing in
        self._panel_at = None
        self._panel_t0 = 0.0
        self._hover = self._pressed = ""
        self._hover_box = self._press_at0 = None

    def _put_panel(self, pop: bool = False) -> None:
        """The panel at the box, on the monitor the middle of the box is on."""
        assert self._box is not None
        left, top = self._screen[:2]
        b = self._box
        where = region_anchor((b[0] + left, b[1] + top, b[2] + left, b[3] + top))
        work = (
            where["workLeft"] - left, where["workTop"] - top, where["workRight"] - left, where["workBottom"] - top,
        )
        dpi = where["dpi"] / 96.0
        # Never wider than the monitor (a portrait one, or a large zoom on a small one).
        self._scale = min(dpi * self._zoom, (work[2] - work[0]) / (PANEL_W + 24))
        self._panel_zoom = self._scale / dpi
        self._border = max(2, int(round(2 * dpi)))
        w, h = self._sc(PANEL_W), self._sc(PANEL_H)
        if self._panel is None or (self._panel.w, self._panel.h) != (w, h):
            if self._panel is not None:
                self._panel.dispose()
            self._panel = _Surface(w, h)
        self._hide_panel()
        self._panel_at = panel_place(b, w, h, work, self._sc(12))
        self._lay_out_panel()
        self._tool_box = None  # the scale may have changed
        self._glide_to("_tool_box", self._button_rect(self._tool))
        if pop and self._motion != "off":
            self._panel_t0 = _now()
            self._pump.start()
        self._draw_panel()

    def _lay_out_panel(self) -> None:
        """Buttons in panel pixels. Every place is fixed: nothing moves as words are
        found, a tool is chosen or a hint changes (DESIGN.md "Steady Width")."""
        sc = self._sc
        out: list[tuple[Rect, str]] = []
        pad, gap = sc(10), sc(6)
        y, h = sc(72), sc(34)
        each = (sc(PANEL_W) - 2 * pad - 3 * gap) // 4
        for i, (name, _label, _icon) in enumerate(ACTIONS):
            x = pad + i * (each + gap)
            out.append(((x, y, x + each, y + h), name))
        y, h, x = sc(116), sc(32), pad

        def put(name: str, w: float, after: float = 0.0) -> None:
            nonlocal x
            out.append(((x, y, x + sc(w), y + h), name))
            x += sc(w + after)

        for tool in TOOLS:
            put(tool, 34)
        x += sc(6)
        put("size", 32, 2)
        for colour in COLOURS:
            put(colour, 22)
        x += sc(6)
        put("undo", 32)
        put("redo", 32)
        right = sc(PANEL_W) - pad
        for name, w in (("close", 32), ("save", 64), ("image", 92)):
            out.append(((right - sc(w), y, right, y + h), name))
            right -= sc(w)
        self._buttons = out

    def _button_at(self, p: tuple[int, int]) -> str:
        """The button under `p`, "panel" for the rest of the panel, "" outside it."""
        if self._panel_at is None or self._panel is None:
            return ""
        x, y = p[0] - self._panel_at[0], p[1] - self._panel_at[1]
        if not _inside((0, 0, self._panel.w, self._panel.h), (x, y)):
            return ""
        return next((name for r, name in self._buttons if _inside(r, (x, y))), "panel")

    def _headline(self) -> tuple[str, str]:
        """(what was boxed, the words)."""
        if self._text:
            return f"框到 {count_words(self._text)} 個字" + ("" if self._text_ready() else "，更新中"), " ".join(self._text.split("\n"))
        if not self._text_ready():
            return "正在辨識文字", ""
        if self._no_ocr:
            return "無法標出文字", "Windows 沒有安裝文字辨識語言；翻譯和提問會直接把圖交給 AI。"
        return "沒有辨識到文字", "可以調整範圍，或直接用翻譯、提問讓 AI 看圖。"

    def _enabled(self, name: str) -> bool:
        if name == "undo":
            return bool(self._marks.done)
        if name == "redo":
            return bool(self._marks.undone)
        if name in ("speak", "copy"):
            return bool(self._text) or not self._text_ready()
        return True

    def _draw_panel(self) -> None:
        surf = self._panel
        if surf is None or self._panel_at is None:
            return
        import System.Drawing as Drawing  # type: ignore
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore
        import System.Drawing.Text as DrawingText  # type: ignore

        g, sc, pal = surf.graphics, self._sc, self._pal
        html = Drawing.ColorTranslator.FromHtml
        g.Clear(html(pal["bg"]))
        g.SmoothingMode = Drawing2D.SmoothingMode.AntiAlias
        g.TextRenderingHint = DrawingText.TextRenderingHint.ClearTypeGridFit
        brushes = {k: Drawing.SolidBrush(html(pal[k])) for k in ("elevated", "hover", "border", "text", "muted", "accent", "accent_bg", "accent_fg")}
        light = brushes["light"] = Drawing.SolidBrush(Drawing.Color.FromArgb(34, *hex_rgb(pal["text"])))
        font = Drawing.Font(FONT_FAMILY, float(13 * self._scale), Drawing.FontStyle.Regular, Drawing.GraphicsUnit.Pixel)
        bold = Drawing.Font(FONT_FAMILY, float(13 * self._scale), Drawing.FontStyle.Bold, Drawing.GraphicsUnit.Pixel)
        icons = Drawing.Font(self._icon_family, float(15 * self._scale), Drawing.FontStyle.Regular, Drawing.GraphicsUnit.Pixel)
        middle = Drawing.StringFormat()
        middle.Alignment = middle.LineAlignment = Drawing.StringAlignment.Center
        middle.FormatFlags = Drawing.StringFormatFlags.NoWrap
        ends = Drawing.StringFormat(Drawing.StringFormatFlags.LineLimit)
        ends.Trimming = Drawing.StringTrimming.EllipsisCharacter
        far = Drawing.StringFormat(Drawing.StringFormatFlags.NoWrap)
        far.Alignment = Drawing.StringAlignment.Far

        def area(r: Rect) -> Any:
            return Drawing.RectangleF(float(r[0]), float(r[1]), float(r[2] - r[0]), float(r[3] - r[1]))

        def fill(r: Rect, brush: Any, radius: float) -> None:
            path = _make_round_path(r[0], r[1], r[2] - r[0], r[3] - r[1], radius)
            g.FillPath(brush, path)
            path.Dispose()

        try:
            pen = Drawing.Pen(html(pal["border"]), float(max(1, sc(1))))
            g.DrawRectangle(pen, 0, 0, surf.w - 1, surf.h - 1)
            title, words = self._headline()
            pad, right = sc(12), surf.w - sc(12)
            hint = TOOL_HINTS.get(self._hover) or TOOL_HINT_ON.get(self._tool) or REST_HINT
            g.DrawString(title, bold, brushes["accent" if self._text else "text"], area((pad, sc(9), surf.w // 2, sc(28))))
            g.DrawString(hint, font, brushes["muted"], area((surf.w // 2, sc(9), right, sc(28))), far)
            if words:
                g.DrawString(words[:400], font, brushes["text" if self._text else "muted"], area((pad, sc(29), right, sc(68))), ends)
            now = _now()
            for r, name in self._buttons:
                if any(a[0] == name for a in ACTIONS):
                    fill(r, brushes["accent" if name == "translate" else "elevated"], sc(8))
            # The chosen tool's ground and the pointer's light: one box each, gliding.
            for held, name, ground, radius in (
                (self._tool_box, self._tool, brushes["accent_bg"], 7), (self._hover_box, self._hover, light, 8),
            ):
                target = self._button_rect(name)
                if held is None or target is None or not self._enabled(name):
                    continue
                x, y0 = held[0].value(now), held[1].value(now)
                fill((x, y0, x + target[2] - target[0], y0 + target[3] - target[1]), ground, sc(radius))
            for r, name in self._buttons:
                on = self._enabled(name)
                squeezed = None
                if self._press_at0 is not None and self._press_at0[0] == name:
                    k = press_scale(now - self._press_at0[1], PRESS_SCALE)
                    squeezed = g.Save()
                    mx, my = (r[0] + r[2]) / 2.0, (r[1] + r[3]) / 2.0
                    g.TranslateTransform(float(mx), float(my))
                    g.ScaleTransform(float(k), float(k))
                    g.TranslateTransform(float(-mx), float(-my))
                action = next((a for a in ACTIONS if a[0] == name), None)
                if action is not None:
                    primary = name == "translate"
                    ink = brushes["accent_fg" if primary else "text" if on else "border"]
                    label = f"{action[1]}"
                    size = g.MeasureString(label, bold if primary else font)
                    total = sc(22) + int(size.Width) + sc(16)
                    x = (r[0] + r[2] - total) // 2
                    glyph = action_glyph(action[2], self._icon_family == "Segoe Fluent Icons")
                    g.DrawString(glyph, icons, ink, area((x, r[1] + sc(2), x + sc(20), r[3])), middle)
                    g.DrawString(label, bold if primary else font, ink, area((x + sc(22), r[1], x + sc(22) + int(size.Width) + sc(2), r[3])), middle)
                    key = str([a[0] for a in ACTIONS].index(name) + 1)
                    g.DrawString(key, font, ink if primary else brushes["muted" if on else "border"], area((x + total - sc(16), r[1], x + total, r[3])), middle)
                    if squeezed is not None:
                        g.Restore(squeezed)
                    continue
                ink_key = "accent" if name == self._tool else "text" if on else "border"
                if name.startswith("#"):
                    self._draw_swatch(g, r, name, html, pal)
                elif name == "size":
                    d = float(self._sc((5.0, 9.0, 14.0)[self._size]))
                    g.FillEllipse(brushes["text"], (r[0] + r[2] - d) / 2.0, (r[1] + r[3] - d) / 2.0, d, d)
                elif name in TOOLS:
                    self._draw_tool_icon(g, r, name, pal[ink_key], brushes[ink_key], bold, middle)
                elif name in ("image", "save"):
                    glyph, label = ("\ue8c8", "複製圖片") if name == "image" else ("\ue74e", "儲存")
                    g.DrawString(glyph, icons, brushes[ink_key], area((r[0] + sc(4), r[1] + sc(2), r[0] + sc(26), r[3])), middle)
                    g.DrawString(label, font, brushes[ink_key], area((r[0] + sc(24), r[1], r[2], r[3])), middle)
                else:
                    glyph = {"undo": "\ue7a7", "redo": "\ue7a6", "close": "\ue711"}[name]
                    g.DrawString(glyph, icons, brushes[ink_key], area((r[0], r[1] + sc(2), r[2], r[3])), middle)
                if squeezed is not None:
                    g.Restore(squeezed)
            pen.Dispose()
        finally:
            surf.flush()
            for obj in (*brushes.values(), font, bold, icons, middle, ends, far):
                obj.Dispose()
        x, y = self._panel_at
        self._invalidate((x, y, x + surf.w, y + surf.h))

    def _draw_swatch(self, g: Any, r: Rect, name: str, html: Any, pal: dict[str, Any]) -> None:
        import System.Drawing as Drawing  # type: ignore

        d = float(self._sc(14))
        x, y = (r[0] + r[2] - d) / 2.0, (r[1] + r[3] - d) / 2.0
        brush = Drawing.SolidBrush(html(name))
        pen = Drawing.Pen(html(pal["muted"]), float(max(1, self._sc(1))))
        g.FillEllipse(brush, x, y, d, d)
        g.DrawEllipse(pen, x, y, d, d)  # white on a light theme, black on a dark one
        if name == self._colour:
            ring = Drawing.Pen(html(pal["accent"]), float(max(1, self._sc(2))))
            o = float(self._sc(3))
            g.DrawEllipse(ring, x - o, y - o, d + 2 * o, d + 2 * o)
            ring.Dispose()
        pen.Dispose()
        brush.Dispose()

    def _draw_tool_icon(self, g: Any, r: Rect, name: str, colour: str, brush: Any, font: Any, middle: Any) -> None:
        import System.Drawing as Drawing  # type: ignore

        u = self._scale
        cx, cy = (r[0] + r[2]) / 2.0, (r[1] + r[3]) / 2.0
        if name == "text":
            g.DrawString("文", font, brush, Drawing.RectangleF(float(r[0]), float(r[1]), float(r[2] - r[0]), float(r[3] - r[1])), middle)
            return
        if name == "mosaic":
            t = 4.5 * u
            for row in range(3):
                for col in range(3):
                    if (row + col) % 2 == 0:
                        g.FillRectangle(brush, float(cx + (col - 1.5) * t), float(cy + (row - 1.5) * t), float(t), float(t))
            return
        pen = make_pen(colour, max(1.0, 1.6 * u))
        if name == "rect":
            g.DrawRectangle(pen, float(cx - 7 * u), float(cy - 5.5 * u), float(14 * u), float(11 * u))
        elif name == "arrow":
            g.DrawLine(pen, float(cx - 6 * u), float(cy + 6 * u), float(cx + 6 * u), float(cy - 6 * u))
            g.DrawLine(pen, float(cx - 1 * u), float(cy - 6 * u), float(cx + 6 * u), float(cy - 6 * u))
            g.DrawLine(pen, float(cx + 6 * u), float(cy + 1 * u), float(cx + 6 * u), float(cy - 6 * u))
        else:  # pen: a wave
            g.DrawBezier(
                pen, float(cx - 7 * u), float(cy + 3 * u), float(cx - 2 * u), float(cy - 11 * u),
                float(cx + 2 * u), float(cy + 11 * u), float(cx + 7 * u), float(cy - 3 * u),
            )
        pen.Dispose()

    # ---- UI thread: ending ----------------------------------------------------------

    @staticmethod
    def _cut(surf: _Surface | None, r: Rect) -> Image.Image:
        from PIL import Image

        assert surf is not None
        h = r[3] - r[1]
        raw = ctypes.string_at(surf.bits + r[1] * surf.w * 4, h * surf.w * 4)
        rows = Image.frombuffer("RGB", (surf.w, h), raw, "raw", "BGRX", surf.w * 4, 1)
        return rows.crop((r[0], 0, r[2], h))

    def _save(self) -> None:
        import System.Windows.Forms as WF  # type: ignore

        dialog = WF.SaveFileDialog()
        dialog.Title = "儲存圖片"
        dialog.Filter = "PNG 圖片 (*.png)|*.png|JPEG 圖片 (*.jpg)|*.jpg"
        dialog.DefaultExt = "png"
        dialog.AddExtension = True
        dialog.FileName = time.strftime("Flit %Y-%m-%d %H%M%S")
        self._modal = True
        # The dialog opens at its owner's corner. The picker's is the corner of the first
        # monitor, so a point at the box owns it.
        owner = WF.Form()
        owner.FormBorderStyle = getattr(WF.FormBorderStyle, "None")
        owner.ShowInTaskbar = False
        owner.StartPosition = WF.FormStartPosition.Manual
        owner.Opacity = 0.0
        try:
            assert self._box is not None and self._panel_at is not None
            x, y = self._panel_at[0] + self._screen[0], self._box[1] + self._screen[1]
            owner.SetBounds(x, y, 1, 1)
            owner.Show(self._form)
            chosen = dialog.ShowDialog(owner) == WF.DialogResult.OK
            path = str(dialog.FileName)
        finally:
            owner.Dispose()
            dialog.Dispose()
            self._modal = False
        if self._form is None:
            return
        if chosen:
            self._finish("save", path)
        else:
            self._form.Activate()

    def _finish(self, action: str, path: str = "") -> None:
        if not self._enabled(action):
            return
        if self._typing is not None:
            self._end_typing(keep=True)
        box = self._box
        assert box is not None
        left, top = self._screen[:2]
        picked = Picked(
            (box[0] + left, box[1] + top, box[2] + left, box[3] + top),
            self._cut(self._shown, box), action, self._text if self._text_ready() and not self._no_ocr else None, path,
        )
        on_pick = self._on_pick
        log.info(
            "screen capture: %s %dx%d (marks=%d chars=%d)",
            action, picked.picture.width, picked.picture.height, len(self._marks.done), len(self._text),
        )
        # A shutter for the picture itself, the accent for something to be done with it.
        flash = (255, 255, 255) if action in ("image", "save") else self._accent
        self._go(lambda: on_pick(picked) if on_pick is not None else None, flash)

    def _go(self, then: Callable[[], None] | None, flash: tuple[int, int, int] | None = None) -> None:
        """Leave: `then` runs at once, on a worker thread; at full motion the dimming
        meanwhile closes in on the box."""
        if self._motion != "full" or self._form is None or self._open_t0:
            self._close(then)
            return
        if self._typing is not None:
            self._end_typing(keep=False)
        self._leave = (_now(), flash or self._accent)
        if flash is None:
            self._leave = (_now() - FLASH_S, self._accent)  # nothing was done: no light
        if self._box is not None:
            self._centre = (self._box[0] + self._box[2]) // 2, (self._box[1] + self._box[3]) // 2
        self._full_reach = self._swept = reach(self._centre, self._local_bounds())
        self._invalidate(self._around(self._box))
        self._invalidate(self._panel_room())
        self._invalidate(self._around(self._window))
        self._invalidate_hint()
        self._pump.stop()  # a frame thread that is just ending would not start again
        self._pump.start()
        if then is not None:
            threading.Thread(target=then, daemon=True, name="ScreenCapture").start()

    def _close(self, then: Callable[[], None] | None) -> None:
        """Take the picker down, free the pictures, then run `then` on a worker thread."""
        form, self._form = self._form, None
        self._pump.stop()
        surfaces = (self._bright, self._shown, self._dim, self._hint, self._panel, self._light)
        self._bright = self._shown = self._dim = self._hint = self._panel = self._light = None
        self._reset()
        self._on_pick = self._on_cancel = None
        if form is not None:
            try:
                form.Hide()
                form.Dispose()
                _keep_paint_buffer(None)
            except Exception:
                log.exception("screen capture: closing the picker failed")
        self._handlers = ()
        for surf in surfaces:
            if surf is not None:
                surf.dispose()
        if form is not None and then is not None:
            threading.Thread(target=then, daemon=True, name="ScreenCapture").start()
