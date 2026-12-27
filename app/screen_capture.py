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
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import capture_answer
import capture_inspector as inspector
import capture_snap as snap
import capture_style
from capture_answer import Answer, Desk
from capture_look import Card, Look, TextLayout, colour, round_fill
from capture_marks import (
    BOXES,
    COLORONCOLOR,
    FONT_FAMILY,
    NOTE_GROUND,
    NOTE_INK,
    TOOLS,
    Mark,
    Marks,
    draw_mosaic,
    draw_on_surface,
    draw_pen_end,
    draw_vector,
    evened,
    ink_on,
    make_pen,
    next_size,
    note_height,
    note_pad,
    straight,
    text_pad,
    text_size,
)
from capture_motion import (
    HANDLES_S,
    LEAVE_S,
    OPEN_S,
    PANEL_FADE_S,
    SCAN_S,
    WIPE_S,
    carry_wipes,
    handle_size,
    leave_alpha,
    open_alpha,
    panel_frame,
    scan_band,
    wipe,
)
from hotkey import (
    GWL_EXSTYLE,
    HWND_TOPMOST,
    SWP_NOACTIVATE,
    WS_EX_TRANSPARENT,
    force_foreground,
    get_cursor_point,
    get_foreground_info,
    monitor_rect_at,
    region_anchor,
    set_clipboard_text,
    visible_window_rects,
)
from private_text import find_private
from fine_text import FineText, better_reading
from screen_text import NotWanted, OcrUnavailable, count_chars, free_memory, lines_text, read_lines
from selection_tooltip import (
    _BLENDFUNCTION,
    BEAM_LEN,
    BEAM_PEAK_U,
    DONE_FULL_S,
    DT_END_ELLIPSIS,
    DT_LABEL,
    DT_LABEL_CENTER,
    GLIDE,
    ICON_GLYPHS,
    PRESS_S,
    PRESS_SCALE,
    RESULT_W_DIP,
    SPRING_S,
    SRCCOPY,
    HintBox,
    SpringValue,
    _dwmapi,
    _FramePump,
    _intptr,
    _gdi32,
    _guarded,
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
CUT_ROWS = 64
REST_S = 0.08  # the drag has paused: the words are read before the button is let go
BEAM_AREA = 700_000  # a box this large takes long enough to read for the light to run
SPRING_SOFT = (300.0, 32.0)  # the light between windows: no overshoot past an edge
WINDOW_FILLS = 0.8  # of its monitor: a window this large is not lit, or nothing would dim
PULL_S = 0.05  # between two steps while a selection is held past the words
WORDS_MAX_PX = 24000  # of the words drawn as one page
SCAN_LIGHT = 56  # the reading light at its brightest, of 255
SRCCOPY_CAPTUREBLT = 0x00CC0020 | 0x40000000

_user32.GetDC.argtypes = [wintypes.HWND]
_user32.GetDC.restype = wintypes.HDC
_user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
_user32.ReleaseDC.restype = ctypes.c_int
_gdi32.CreateRectRgn.argtypes = [ctypes.c_int] * 4
_gdi32.CreateRectRgn.restype = wintypes.HANDLE
_gdi32.CombineRgn.argtypes = [wintypes.HANDLE, wintypes.HANDLE, wintypes.HANDLE, ctypes.c_int]
_gdi32.CombineRgn.restype = ctypes.c_int
_user32.InvalidateRgn.argtypes = [wintypes.HWND, wintypes.HANDLE, wintypes.BOOL]
_user32.InvalidateRgn.restype = wintypes.BOOL
_gdi32.SaveDC.argtypes = [wintypes.HDC]
_gdi32.RestoreDC.argtypes = [wintypes.HDC, ctypes.c_int]
_gdi32.IntersectClipRect.argtypes = [wintypes.HDC] + [ctypes.c_int] * 4
_gdi32.RectInRegion.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.RECT)]
_gdi32.RectInRegion.restype = wintypes.BOOL
_user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.GetWindowLongW.restype = wintypes.LONG
_user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
_user32.SetWindowLongW.restype = wintypes.LONG
_gdi32.PatBlt.argtypes = [wintypes.HDC] + [ctypes.c_int] * 4 + [wintypes.DWORD]
BLACKNESS = 0x00000042
RGN_OR, RGN_XOR = 2, 3
DT_RIGHT = 0x0002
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
    """What the panel closes for: `action` is "copy" (the words), "table", "ask" (`自己輸入`),
    "image" (copy the picture), "save" (to `path`), or "paste" / "continue" for the `answer` on
    the panel, which was to the question `about`. `picture` has the marks in it, `text` is what
    is read in the box. What stays in the panel (朗讀 and the answers) goes through `Desk`."""

    box: Rect
    picture: Image.Image
    action: str
    text: str = ""
    path: str = ""
    answer: str = ""
    about: str = ""
    # Where the panel was on the screen, and whether it stood above the box: what comes
    # next opens there.
    spot: Rect | None = None
    above: bool = False


ACTIONS: tuple[tuple[str, str, str], ...] = (
    ("translate", "翻譯", "languages"),
    ("speak", "朗讀", "volume-2"),
    ("copy", "複製文字", "copy"),
    ("ask", "提問", "message-circle"),
)
# What 提問 offers in the place of the actions: (name, label, icon in the toolbar).
QUESTIONS: tuple[tuple[str, str, str], ...] = (
    ("explain", "解釋畫面", "book-open"),
    ("table", "整理成表格", "file-text"),
    ("points", "抓重點", "target"),
    ("own", "自己輸入…", "message-circle"),
)
ANSWERED = tuple(capture_answer.NAMES)  # in the panel; it closes for the others
# What a button does and its key, for the hint beside it: never on the button (DESIGN.md).
TOOL_HINTS: dict[str, tuple[str, str]] = {
    "rect": ("方框", "R"), "arrow": ("箭頭", "A"), "pen": ("畫筆", "P"), "marker": ("螢光筆", "L"),
    "number": ("步驟編號", "N"), "text": ("文字", "T"), "mosaic": ("馬賽克", "M"), "spotlight": ("聚光燈", "S"),
    "select": ("選取", "V"), "hide": ("用馬賽克蓋住，可復原", "H"), "back": ("返回", "Esc"),
    "undo": ("復原", "Ctrl+Z"), "redo": ("重做", "Ctrl+Y"),
    "image": ("複製圖片", "Ctrl+C"), "save": ("儲存圖片", "Ctrl+S"), "close": ("關閉", "Esc"), "more": ("展開全部文字", ""),
    "translate": ("AI 看圖翻譯", "Enter"), "speak": ("朗讀圖中文字", "2"), "copy": ("複製圖中文字並關閉", "3"),
    "ask": ("附上這張圖問 AI", "4"),
    "explain": ("把圖交給 AI，在這裡回答", "Enter"), "table": ("把圖交給 AI，在主視窗回答", "2"),
    "points": ("把圖交給 AI，在這裡回答", "3"), "own": ("在主視窗輸入問題", "4"),
    **capture_answer.HINTS,
}
REST_HINT = "拖曳邊角可調整範圍"
STRETCH_HINT = "拖曳調整面板大小，點兩下還原"
MARKS_HINT = "點標註可調整或刪除"
CHOSEN_HINT = "拖曳移動，Delete 刪除"
NUMBER_HINT = "拖曳移動，點兩下改說明"
TEXT_HINT = "拖曳圓點調整字級，點兩下改文字"
GRIP_HINT = "拖曳圓點調整形狀，Shift 對齊"
NOTE_HINT = "可以直接打這一步的說明，Enter 完成"
TOOL_HINT_ON = {
    "text": "點圖片輸入文字，Enter 完成", "marker": "點一個詞或沿著文字拖曳，Alt 自由畫", "number": "點圖片放上下一個編號",
    "mosaic": "點一個詞或拖曳蓋住內容，Alt 自由畫",
    "spotlight": "點一個詞或拖曳框出重點，其餘變暗，Alt 自由畫",
    "rect": "點一個詞或拖曳畫方框，Alt 自由畫，Shift 正方形", "arrow": "拖曳畫箭頭，Shift 對齊角度",
    "pen": "在圖片上拖曳畫線",
}
TOOL_GLYPHS = {"undo": "\ue7a7", "redo": "\ue7a6", "save": "\ue896", "back": "\ue72b"}
IMAGE_CHIP = ("image", "複製圖片", "copy")
PANEL_W, PANEL_H = RESULT_W_DIP, 178.0  # as wide as the toolbar's result card
STRIP_H = 90.0  # what stays of the panel while a tool is on: its lower part, the actions and the tools
HINT_X = 124.0  # where the panel's hint starts: past "框到 12,345 字元"
WITHOUT_SIZE = ("mark", "shift", "grip", "move", "panel", "side", "adjust", "stretch")  # drags that keep the size
LOUPE = 11  # screen pixels across the glass of the colour picker
SIDES_FROM = 44.0  # a shorter side of a mark has no handle of its own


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
    run: list[tuple[float, float, float, float]] = []

    def _bar() -> None:
        bars.append((
            int(min(r[0] for r in run)) - 2, int(min(r[1] for r in run)) - 2,
            int(max(r[2] for r in run)) + 3, int(max(r[3] for r in run)) + 3,
        ))
        run.clear()

    for line in lines:
        words: list[Any] = []
        for word in [*line, None]:
            far = run and word is not None and word[1][0] - run[-1][2] > 1.2 * max(r[3] - r[1] for r in run)
            if far:
                _bar()
            if word is not None and word_in(word[1], box, hidden):
                words.append(word)
                run.append(word[1])
            elif run:
                _bar()
        if words:
            kept.append(words)
    return kept, bars


def merge_found(found: list[list[Any]], before: list[list[Any]]) -> list[list[Any]]:
    """What looks private in the better reading and in the one before it: a number only one
    of them could read still counts, and one both found is as large as either has it.
    Each find is the rects of its words (private_text.find_private)."""

    def _bounds(rects: list[Any]) -> tuple[float, float, float, float]:
        return (
            min(r[0] for r in rects), min(r[1] for r in rects),
            max(r[2] for r in rects), max(r[3] for r in rects),
        )

    out = [list(rects) for rects in found if rects]
    for rects in before:
        if not rects:
            continue
        a = _bounds(rects)
        for mine in out:
            b = _bounds(mine)
            if min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) - max(a[1], b[1]) > 0.5 * min(a[3] - a[1], b[3] - b[1]):
                mine += rects
                break
        else:
            out.append(list(rects))
    return out


def private_boxes(found: list[list[Any]], box: Rect, hidden: list[Rect], pad: int) -> list[Rect]:
    """What looks private and still shows in the box: one rect for each find, with a
    margin. Found on whole words, so one the edge cuts through counts too."""

    def _shows(r: tuple[float, float, float, float]) -> bool:
        if min(r[2], box[2]) <= max(r[0], box[0]) or min(r[3], box[3]) <= max(r[1], box[1]):
            return False
        return not any(h[0] <= r[0] and h[1] <= r[1] and h[2] >= r[2] and h[3] >= r[3] for h in hidden)

    return [
        (
            int(min(r[0] for r in words)) - pad, int(min(r[1] for r in words)) - pad,
            int(max(r[2] for r in words)) + pad + 1, int(max(r[3] for r in words)) + pad + 1,
        )
        for words in found if any(_shows(r) for r in words)
    ]


def handle_points(box: Rect) -> dict[str, tuple[int, int]]:
    left, top, right, bottom = box
    mx, my = (left + right) // 2, (top + bottom) // 2
    return {
        "nw": (left, top), "n": (mx, top), "ne": (right, top), "e": (right, my),
        "se": (right, bottom), "s": (mx, bottom), "sw": (left, bottom), "w": (left, my),
    }


def fills(window: Rect, monitor: Rect) -> bool:
    """A window (or the desktop) that takes nearly the whole monitor."""
    w = min(window[2], monitor[2]) - max(window[0], monitor[0])
    h = min(window[3], monitor[3]) - max(window[1], monitor[1])
    return w > 0 and h > 0 and w * h >= WINDOW_FILLS * (monitor[2] - monitor[0]) * (monitor[3] - monitor[1])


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


def stretched(was: Rect, edges: str, dx: int, dy: int, least: tuple[int, int], bounds: Rect) -> Rect:
    """`was` with the named edges pulled: never smaller than `least`, inside `bounds`, and
    the edges that are not pulled stay exactly where they are."""
    left, top, right, bottom = was
    if "w" in edges:
        left = max(min(left, bounds[0]), min(right - least[0], max(bounds[0], left + dx)))
    if "e" in edges:
        right = min(max(right, bounds[2]), max(left + least[0], min(bounds[2], right + dx)))
    if "n" in edges:
        top = max(min(top, bounds[1]), min(bottom - least[1], max(bounds[1], top + dy)))
    if "s" in edges:
        bottom = min(max(bottom, bounds[3]), max(top + least[1], min(bounds[3], bottom + dy)))
    return left, top, right, bottom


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


def beside_place(box: Rect, w: int, h: int, work: Rect, panel: Rect, gap: int) -> tuple[int, int]:
    """Where the style card goes: right of the box or of the panel, else left of them, else
    inside the box at its top; in the work area and off the panel wherever there is room."""
    left, top, right, bottom = work
    y = max(top + gap, min(bottom - gap - h, box[1]))
    inside = max(top + gap, min(bottom - gap - h, box[1] + gap))
    spots = [(x, y, True) for x in (box[2] + gap, max(box[2], panel[2]) + gap, box[0] - gap - w, min(box[0], panel[0]) - gap - w)]
    spots += [(x, inside, False) for x in (min(box[2], right) - gap - w, max(box[0], left) + gap, panel[2] + gap, panel[0] - gap - w)]
    for x, at, clear in spots:
        card = x, at, x + w, at + h
        if left <= x and card[2] <= right and not _overlaps(card, panel) and not (clear and _overlaps(card, box)):
            return x, at
    return max(left + gap, min(right - gap - w, box[2] - gap - w)), top + gap


def panel_unfold(
    box: Rect, at: tuple[int, int], h: int, more: int, work: Rect, gap: int, dragged: bool = False, pulled: bool = False
) -> tuple[tuple[int, int], int]:
    """(where the panel goes, its height) once `more` pixels of words are to show as well.
    The edge that faces the box stays where it is; only when little fits on that side does
    the panel reach over the box. One the user has `dragged` keeps its top edge, and one
    `pulled` to a size may be as tall as there is room."""
    x, y = at
    above = not dragged and y + h <= box[1]
    room = (y + h - work[1] if above else work[3] - y) - gap
    tall = min(h + max(0, more), max(room, 2 * h), work[3] - work[1] - 2 * gap)
    tall = max(h, tall if pulled else min(tall, 3 * h))
    new = y + h - tall if above else y
    return (x, max(work[1] + gap, min(work[3] - gap - tall, new)) if tall > h else y), tall


def moved_sides(old: Rect, new: Rect, out: int, corner: int) -> list[Rect]:
    """What looks different once the box went from `old` to `new`: for each side that moved,
    all between its two places, with the outline (`out` past the box) and its corners. The
    corners of a small box shrink with it, also on the sides that stay: then all of it."""
    left, top, right, bottom = dirty_rect(old, new, out) or old
    if old != new and any(min(r[2] - r[0], r[3] - r[1]) < 2 * corner for r in (old, new)):
        return [(left, top, right, bottom)]
    parts = []
    for i in range(4):
        if old[i] == new[i]:
            continue
        a, b = min(old[i], new[i]), max(old[i], new[i])
        a, b = (a - out, b + corner) if i < 2 else (a - corner, b + out)
        parts.append((a, top, b, bottom) if i in (0, 2) else (left, a, right, b))
    return parts


def _overlaps(a: Rect, b: Rect) -> bool:
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def _holds(outer: Rect, inner: Rect) -> bool:
    return outer[0] <= inner[0] and outer[1] <= inner[1] and inner[2] <= outer[2] and inner[3] <= outer[3]


def _placed(lines: list[Any], area: Rect) -> tuple[list[Any], list[Any]]:
    """(the lines where they are on the screen, what looks private in them)."""
    placed = [
        [(w, (r[0] + area[0], r[1] + area[1], r[2] + area[0], r[3] + area[1])) for w, r in line] for line in lines
    ]
    try:
        return placed, find_private(placed)
    except Exception:
        log.exception("screen capture: looking for private text failed")
        return placed, []


@dataclass
class Typing:
    """The text box while something is typed into the picture."""

    box: Any
    at: tuple[int, int]
    height: float
    look: Mark  # what it becomes
    mark: Mark | None  # the one being changed
    note: bool = False  # what a number says, not a text of its own
    handler: Any = None


class RegionPicker:
    """Two stages in one window: drag a box, then the box stays up with its words marked,
    handles to change it, tools to draw on it and a panel with what to do with it."""

    def __init__(
        self, get_host_form: Callable[[], Any], read_lines: Callable[..., list[Any]] = read_lines,
        fine: FineText | None = None, style_file: Path | None = None,
    ) -> None:
        self._get_host_form = get_host_form
        self._read_lines = read_lines
        self._fine = fine  # 加強文字辨識, when it is installed
        self._form: Any = None
        self._handlers: tuple[Any, ...] = ()
        self._bright: _Surface | None = None  # the screen as it was
        self._shown: _Surface | None = None  # ...with the marks; `_bright` itself until there are any
        self._dim: _Surface | None = None
        self._undimmed: _Surface | None = None  # with the marks and nothing dimmed, while there is a spotlight
        self._hint: Card | None = None
        self._panel: Card | None = None
        self._hint_at: tuple[int, int] = (0, 0)
        self._screen: Rect = (0, 0, 1, 1)
        self._pal: dict[str, Any] = {}
        self._zoom = 1.0
        self._scale = 1.0  # of the monitor the box is on
        self._panel_zoom = 1.0  # the part of `_scale` that is not the monitor
        self._line, self._border = 1, 3
        self._accent: tuple[int, int, int] = (96, 165, 250)
        self._look: Look | None = None
        self._cursors: dict[str, Any] = {}
        # How the next mark of each kind looks: kept from one capture to the next.
        self._style_file = style_file
        self._styles = capture_style.clean(None)
        self._kept_styles: Any = None  # as they are in the file, once it has been read
        self._painter = inspector.Painter()
        self._sides: dict[int, Card] = {}  # the style card at each height it has had
        self._motion = "off"  # full / reduced / off, read at each opening
        self._pump = _FramePump(get_host_form, self._frame)
        self._desk: Desk | None = None
        self._on_pick: Callable[[Picked], None] | None = None
        self._on_cancel: Callable[[], None] | None = None
        self._cutting = threading.Lock()  # held while a worker copies from a surface
        self._tip = HintBox()  # of the button under the pointer
        self._reset()

    def _reset(self) -> None:
        self._box: Rect | None = None
        self._changed = 0.0  # when the drag last changed it, until its words are being read
        self._drawn_box: Rect | None = None  # the box on the screen, while a frame is due for a newer one
        self._editing = False
        # What the pressed button does: ("new" | "move" | "size" | "mark", start, box, edges),
        # ("panel", start, where the panel was, "" until it moves), ("shift", start, box,
        # "" until the chosen mark moves), or ("grip", start, box, the handle of the mark)
        self._drag: tuple[str, tuple[int, int], Rect | None, str] | None = None
        self._marks = Marks()
        self._live: Mark | None = None  # being drawn, or moved
        self._chosen: Mark | None = None  # one of the marks: framed, to be moved or deleted
        self._asking = False  # the questions are out, in the place of the actions
        self._note = ""  # what was just done, until the next press
        self._tool = ""
        self._typing: Typing | None = None
        self._turned = 0  # of the wheel, less than a notch
        self._even = self._free = False  # Shift and Alt, as of the last event
        self._pointer_at: tuple[int, int] = (0, 0)
        self._loupe_at: tuple[int, int] = (0, 0)
        self._aim: list[Rect] = []  # the words a click would take, outlined
        self._snapped: tuple[Any, Rect, list[Any]] | None = None  # (_lines, box, the words in it)
        self._tapped: tuple[float, Mark | None] = (0.0, None)
        # The style card beside the box (capture_inspector.py).
        self._side: Card | None = None
        self._side_at: tuple[int, int] | None = None
        self._side_home: tuple[int, int] | None = None  # its place beside the box and the panel
        self._side_there = False  # it was up when the panel was last drawn
        self._side_to: tuple[int, int] | None = None  # where the user put it
        self._side_t0 = 0.0
        self._laid = inspector.Laid()
        self._part = "line"  # which colour the palette sets
        self._mixing = self._picking = False  # a colour of one's own; ...taken from the screen
        self._hsv = (0.0, 0.7, 0.9)
        self._turn = 0  # one more with every pull along the shades or hues: each is one step to undo
        self._entry: tuple[str, Any] | None = None  # (what is typed, its text box)
        self._ghost: tuple[Card, tuple[int, int]] | None = None  # the panel fading into its strip, or back
        self._fold_t0 = 0.0
        self._spare: Card | None = None  # the last ghost: making one takes 30 ms
        self._modal = False
        self._panel_at: tuple[int, int] | None = None
        self._dragged_to: tuple[int, int] | None = None  # where the user put the panel
        self._work: Rect = (0, 0, 0, 0)  # the work area the panel stays in
        self._buttons: list[tuple[Rect, str]] = []
        self._hover = self._pressed = ""
        # Reading the words (one at a time, of the newest box).
        self._lines: list[Any] = []
        self._bars: list[Rect] = []
        self._found: list[list[Any]] = []  # what looks private in _lines
        self._private: list[Rect] = []  # ...and still shows in the box
        self._text = ""
        self._read_box: Rect | None = None  # the box `_lines` was read for
        self._reading: Rect | None = None
        self._refining: Rect | None = None  # the box being read once more by `_fine`
        self._fine_box: Rect | None = None  # ...and the one it was last asked about
        self._no_ocr = False
        # The windows on the screen, front first, and the one a click would box.
        self._windows: list[Rect] = []
        self._window: Rect | None = None
        self._glide: list[SpringValue] | None = None
        self._glide_shown: Rect | None = None
        self._window_fills = False  # _window takes the whole monitor: outlined, not lit
        self._light_stays = False  # gliding from or to such a window: only the outline moves
        # Motion: when each effect started (0.0: not running).
        self._light: Any = None  # the scan's gradient
        self._ring: Any = None  # the region being painted, during _paint_region
        self._open_t0 = self._scan_t0 = self._beam_t0 = self._beam_done = 0.0
        self._handles_t0 = self._panel_t0 = self._hint_t0 = 0.0
        self._edge = ""  # the side of the box under the pointer
        self._wipes: dict[Rect, tuple[float, int]] = {}
        self._leave: tuple[float, float] | None = None  # (since when, opacity it had)
        self._hover_box: Any = None  # (x, y, width springs, at rest)
        self._unfolded = False  # the panel shows more than two lines of the words
        self._taller = 0  # ...by this much
        self._stretch_edge = ""  # the edge or corner of the panel under the pointer
        self._stretch_to: Rect | None = None  # where a pull has it, until the next frame
        self._stretched_at: tuple[float, str] = (0.0, "")  # the last press on an edge
        self._answer: Answer | None = None  # under the actions (capture_answer.py)
        self._answer_h = 0  # its part of the panel's height
        self._original: tuple[str, list[Rect]] | None = None  # the words as the model read them, under which mosaic
        self._speaking: Any = None  # ["words" or "answer"] of the clip being made or played
        self._waiting_for = ""  # speak or copy, chosen before the words had been read
        self._scroll = 0  # of the words, in pixels
        self._words: TextLayout | None = None
        self._pages: dict[bool, _Surface] = {}  # the words drawn once: as they are, selected
        self._selected: tuple[int, int] | None = None  # in _text: where it began, its other end
        self._selecting: tuple[int, int, int] | None = None  # (what it began with, clicks)
        self._clicked: tuple[float, tuple[int, int], int] | None = None
        self._pull, self._pull_at = 0, (0, 0)  # the pointer held past the words
        self._pulled = 0.0
        self._copied = ""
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
        desk: Desk | None = None,
        on_grabbed: Callable[[], None] | None = None,
        zoom: float = 1.0,
        motion: str = "off",
    ) -> bool:
        """Show the picker (any thread). `on_pick(picked)` or `on_cancel()` is called
        once, on a worker thread, after it has closed; `on_grabbed` as soon as the
        screen has been copied. `desk` does what the panel stays open for."""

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
                self._desk = desk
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
        bright = self._bright = self._shown = _Surface(w, h)
        screen = _user32.GetDC(None)
        try:
            if not _gdi32.BitBlt(bright.hdc, 0, 0, w, h, screen, left, top, SRCCOPY_CAPTUREBLT):
                raise OSError(f"BitBlt failed ({ctypes.get_last_error()})")
        finally:
            _user32.ReleaseDC(None, screen)
        # A new DIB is black: the picture laid over it at part strength is the dimmed one.
        dim = self._dim = _Surface(w, h)
        blend = _BLENDFUNCTION(0, 0, int(round(255 * (1.0 - DIM))), 0)
        _msimg32.AlphaBlend(dim.hdc, 0, 0, w, h, bright.hdc, 0, 0, w, h, blend)
        _gdi32.GdiFlush()

    def _make_hint(self, palette: dict[str, Any]) -> None:
        """A small card at the top of the pointer's monitor; gone once the drag starts."""
        pt = get_cursor_point() or (self._screen[0], self._screen[1])
        where = region_anchor((pt[0], pt[1], pt[0], pt[1]))
        s = self._scale = where["dpi"] / 96.0
        self._panel_zoom = 1.0
        look = self._use_look()
        w, h = look.measure(HINT)[0] + self._sc(28), self._sc(36)
        card = self._hint = Card(w, h, look, s)
        card.face.graphics.Clear(colour(look.rgb["bg"]))
        look.text(card.face.graphics, [("label", HINT, 0, 0, w, h, look.rgb["text"], DT_LABEL_CENTER, None)])
        card.compose()
        self._hint_at = (
            (where["workLeft"] + where["workRight"] - w) // 2 - self._screen[0],
            where["workTop"] + int(24 * s) - self._screen[1],
        )
        self._measure_lines(s)

    def _use_look(self) -> Look:
        """The fonts and colours at the current scale."""
        if self._look is None or self._look.scale != self._scale:
            if self._look is not None:
                self._look.dispose()
            self._look = Look(self._pal, self._scale)
        return self._look

    def _measure_lines(self, dpi_scale: float) -> None:
        self._line = max(1, int(dpi_scale + 0.5))  # the box's outline
        self._border = max(2, int(round(2.5 * dpi_scale)))  # its corners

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
        if self._kept_styles is None and self._style_file is not None:
            self._styles = capture_style.load(self._style_file)
            self._kept_styles = capture_style.clean(self._styles)
        self._on_pick, self._on_cancel = on_pick, on_cancel
        self._pal = palette
        self._accent = hex_rgb(palette["accent"])
        self._grab()
        self._make_hint(palette)
        left, top, right, bottom = self._screen
        self._windows = [
            box_of((r[0] - left, r[1] - top), (r[2] - left, r[3] - top), self._local_bounds())
            for r in visible_window_rects()
        ]
        pt = get_cursor_point() or (left, top)
        self._point_at_window((pt[0] - left, pt[1] - top))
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
        # _paint covers all it is asked for: no black under it first (3 ms at 4K).
        style = form.GetType().GetMethod("SetStyle", Reflection.BindingFlags.Instance | Reflection.BindingFlags.NonPublic)
        if style is not None:
            style.Invoke(form, [WF.ControlStyles.Opaque, True])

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
                self._even, self._free = self._modifiers()
                self._press_at(self._pointer(e), extend=self._even and not self._free)

        @_guarded
        def _on_mouse_move(_sender: Any, e: Any) -> None:
            if self._leave is None:
                self._even, self._free = self._modifiers()
                self._move_to(self._pointer(e))

        @_guarded
        def _on_mouse_up(_sender: Any, e: Any) -> None:
            if e.Button == WF.MouseButtons.Left and self._leave is None:
                self._even, self._free = self._modifiers()
                self._release_at(self._pointer(e))
                self._fit_answer()  # what came meanwhile

        @_guarded
        def _on_mouse_wheel(_sender: Any, e: Any) -> None:
            if self._leave is None:
                self._wheel(self._pointer(e), int(e.Delta))

        @_guarded
        def _on_key_down(_sender: Any, e: Any) -> None:
            if str(e.KeyCode) in ("ShiftKey", "Menu"):
                _on_held(e)
            elif self._leave is None and self._key(str(e.KeyCode), bool(e.Control), bool(e.Shift)):
                e.Handled = True
                e.SuppressKeyPress = True

        def _on_held(e: Any) -> None:
            """Shift or Alt pressed or let go: what is being drawn follows at once. Alt goes
            no further: Windows would open a menu with it and take the keys."""
            if str(e.KeyCode) == "Menu":
                e.Handled = True
            if self._leave is None and self._typing is None and self._entry is None and self._modifiers() != (self._even, self._free):
                self._even, self._free = self._modifiers()
                self._move_to(self._pointer_at)

        @_guarded
        def _on_key_up(_sender: Any, e: Any) -> None:
            if str(e.KeyCode) in ("ShiftKey", "Menu"):
                _on_held(e)

        opened = _now()

        @_guarded
        def _on_deactivate(_sender: Any, _e: Any) -> None:
            # Another window came to the front (Alt+Tab): it stays there. While the
            # picker is still coming up the focus may bounce once; the save dialog is ours.
            if self._form is form and not self._modal and self._leave is None and _now() - opened > 0.4:
                if self._answer is not None and self._answer.running:
                    threading.Thread(target=self._after_blur, args=(form, hwnd), daemon=True, name="CaptureBlur").start()
                    return
                self._close(self._on_cancel if get_foreground_info()[0] == 0 else None)

        form.Paint += _on_paint
        form.MouseDown += _on_mouse_down
        form.MouseMove += _on_mouse_move
        form.MouseUp += _on_mouse_up
        form.MouseWheel += _on_mouse_wheel
        form.KeyDown += _on_key_down
        form.KeyUp += _on_key_up
        form.Deactivate += _on_deactivate
        self._handlers = (_on_paint, _on_mouse_down, _on_mouse_move, _on_mouse_up, _on_mouse_wheel, _on_key_down, _on_key_up, _on_deactivate)
        self._form = form

        left, top, right, bottom = self._screen
        hwnd = int(form.Handle.ToInt64())
        # The tools' letter keys must arrive as keys with a Chinese input method on; the
        # text box of the text tool is a window of its own and keeps the input method.
        _imm32.ImmAssociateContext(hwnd, None)
        # Not form.TopMost / Bounds: see FloatingSelectionTooltip._ensure_form.
        _user32.SetWindowPos(hwnd, HWND_TOPMOST, left, top, right - left, bottom - top, SWP_NOACTIVATE)
        if self._motion != "off":
            form.Opacity = 0.0
        form.Show()
        _user32.SetWindowPos(hwnd, HWND_TOPMOST, left, top, right - left, bottom - top, SWP_NOACTIVATE)
        force_foreground("", always_on_top=True, hwnd=hwnd)
        if self._motion == "full":
            _keep_paint_buffer(self._local_bounds()[2:])
        if self._motion != "off":
            form.Update()  # the first frame that shows is a whole one
            self._open_t0 = _now()
            self._hint_t0 = self._open_t0 if self._motion == "full" else 0.0
            self._pump.start()
        log.info("screen capture: picker open")

    def _after_blur(self, form: Any, hwnd: int) -> None:
        """The focus left while the model answers (worker thread): an engine's console may
        take it for a moment as it starts, and that must not end what it was started for."""
        time.sleep(0.05)
        front, desk = get_foreground_info()[0], self._desk
        if front == hwnd or self._form is not form:
            return
        ours = desk is not None and (front == 0 or desk.is_engine())

        def _settle() -> None:
            if self._form is not form or self._leave is not None:
                return
            if ours:
                force_foreground("", always_on_top=True, hwnd=hwnd)
            else:
                self._close(None)

        self._post(_settle)

    @staticmethod
    def _pointer(e: Any) -> tuple[int, int]:
        return int(e.X), int(e.Y)

    @staticmethod
    def _modifiers() -> tuple[bool, bool]:
        """(Shift, Alt) held."""
        import System.Windows.Forms as WF  # type: ignore

        held = int(WF.Control.ModifierKeys)  # as a number: a .NET enum of 0 is true in Python
        return bool(held & 0x10000), bool(held & 0x40000)

    def _sc(self, dip: float) -> int:
        return int(round(dip * self._scale))

    def _local_bounds(self) -> Rect:
        left, top, right, bottom = self._screen
        return 0, 0, right - left, bottom - top

    # ---- UI thread: mouse and keys --------------------------------------------------

    def _press_at(self, p: tuple[int, int], extend: bool = False) -> None:
        self._tip.drop()
        if self._open_t0:  # the drag does not wait for the opening
            self._open_t0 = 0.0
            self._form.Opacity = 1.0
        if self._entry is not None:
            self._end_entry(keep=True)
        if self._typing is not None:
            step = self._typing.note and self._tool == "number"
            self._end_typing(keep=True)
            if not self._button_at(p) and not step:
                return  # this click only ended the text
        if self._note or (self._answer is not None and self._answer.copied):
            self._note = ""
            if self._answer is not None:
                self._answer.copied = False
            self._draw_panel()
        if not self._editing or self._box is None:
            self._drag = ("new", p, None, "")
            self._invalidate_hint()
            return
        self._calm()
        button = self._button_at(p)
        if self._picking and not button:
            self._take_colour(p)
            return
        edge = self._stretch_at(p)
        if edge and self._panel_at is not None and self._panel is not None:
            before, self._stretched_at = self._stretched_at, (_now(), edge)
            if edge == before[1] and _now() - before[0] <= _user32.GetDoubleClickTime() / 1000:
                self._unstretch()
                return
            x, y = self._panel_at
            self._drag = ("stretch", p, (x, y, x + self._panel.w, y + self._panel.h), edge)
            return
        if button:
            if self._on_words(p):
                self._press_words(p, extend)
                return
            if self._on_answer(p):
                self._press_answer(p, extend)
                return
            if button in ("in:sv", "in:hue"):
                self._turn += 1
                self._drag = ("adjust", p, None, button[3:])
                self._adjust(button[3:], p)
                return
            self._pressed = "" if button in ("panel", "in:") else button
            if button == "in:" and self._side_at is not None and self._side is not None:
                x, y = self._side_at
                self._drag = ("side", p, (x, y, x + self._side.w, y + self._side.h), "")
                return
            if button == "panel" and self._panel_at is not None and self._panel is not None:
                x, y = self._panel_at
                self._drag = ("panel", p, (x, y, x + self._panel.w, y + self._panel.h), "")
                return
            if self._pressed and self._motion == "full":
                self._press_at0 = (button, _now())
                self._pump.start()
            self._draw_panel()
            return
        self._select(0, 0)
        if self._answer is not None and self._answer.clear():
            self._draw_panel()
        grip = self._grip_at(p)
        if grip:
            self._drag = ("grip", p, self._box, grip)
            return
        mark = self._mark_at(p)
        self._choose(mark)
        edges = handle_at(self._box, p, self._sc(9))
        if mark is not None:
            before, self._tapped = self._tapped, (_now(), mark)
            if (
                mark is before[1] and mark.kind in ("text", "number")
                and _now() - before[0] <= _user32.GetDoubleClickTime() / 1000
            ):
                self._start_typing(p, mark)
                return
            self._drag = ("shift", p, self._box, "")
            return
        if edges:
            self._drag = ("size", p, self._box, edges)
        elif self._tool and _inside(self._box, p):
            if self._tool == "text":
                self._start_typing(p)
                return
            self._live = self._new_mark(self._tool, [p])
            self._drag = ("mark", p, self._box, "")
            if self._tool == "number":  # there at once, and follows until it is let go
                self._live.text = str(1 + sum(m.kind == "number" for m in self._marks.done))
                self._invalidate(self._live.bounds())
            return
        elif self._tool:
            return  # a slip past the edge while drawing must not start another box
        elif _inside(self._box, p):
            self._drag = ("move", p, self._box, "")
        else:
            self._drag = ("new", p, self._box, "")
        # The panel stays until the box really changes (_set_box): a click moves nothing.

    def _move_to(self, p: tuple[int, int]) -> None:
        self._pointer_at = p
        if self._selecting is not None:
            self._drag_words(p)
            return
        if self._answer is not None and self._answer.selecting is not None:
            self._drag_answer(p)
            return
        if self._drag is None:
            self._hover_at(p)
            return
        what, start, box, edges = self._drag
        bounds = self._local_bounds()
        if what == "panel" and box is not None:
            dx, dy = p[0] - start[0], p[1] - start[1]
            if edges or max(abs(dx), abs(dy)) >= self._sc(4):  # less is a click
                self._drag = (what, start, box, "moving")
                self._drag_panel(box, dx, dy)
        elif what == "side" and box is not None:
            dx, dy = p[0] - start[0], p[1] - start[1]
            if edges or max(abs(dx), abs(dy)) >= self._sc(4):
                self._drag = (what, start, box, "moving")
                self._drag_side(box, dx, dy)
        elif what == "stretch" and box is not None:
            if p != start:
                self._stretched_at = (0.0, "")  # no click
            gap, work = self._sc(8), self._work
            self._stretch_to = stretched(
                box, edges, p[0] - start[0], p[1] - start[1], (self._sc(PANEL_W), self._sc(PANEL_H) + self._answer_wants()),
                (work[0] + gap, work[1] + gap, work[2] - gap, work[3] - gap),
            )
            self._pump.start()  # the next frame has it so (_animate)
        elif what == "adjust":
            self._adjust(edges, p)
        elif what == "new":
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
            q = self._in_box(p)
            live = self._live
            if live.kind == "pen":
                if q == live.points[-1]:
                    return
                # Drawn for good at once, one piece at a time: a long line stays quick.
                shown = self._own_shown()
                live.points.append(q)
                touched = draw_pen_end(shown.graphics, live)
                shown.flush()
                self._invalidate(touched)
                return
            if live.kind != "number" and not edges:
                if max(abs(p[0] - start[0]), abs(p[1] - start[1])) < self._sc(4):
                    return  # a click so far
                self._drag = (what, start, box, "drawing")
                self._aim_at([])
                if live.kind == "spotlight":  # the rest dims at once
                    self._redraw_marks()
            new = replace(live, points=[q]) if live.kind == "number" else self._drawn_to(live, start, q)
            if new != live:
                self._live = new
                self._invalidate(live.bounds())
                self._invalidate(new.bounds())
        elif what == "grip" and self._chosen is not None and box is not None:
            if self._live is None:
                if p == start:
                    return
                self._live = self._chosen  # the picture without it, as when it is moved
                self._redraw_marks(but=self._chosen)
            if self._chosen.kind == "text":
                self._pull_text(p[0] - start[0], p[1] - start[1])
                return
            hx, hy = self._chosen.handles()[edges]
            to = self._in_box((hx + p[0] - start[0], hy + p[1] - start[1]))
            before, new = self._live, self._chosen.reshaped(edges, to, box, self._even)
            if new.kind == "marker" and not self._free:  # an end goes along the words as well
                rects = snap.selected(self._snap_lines(), new.points[edges == "from"], to, self._sc(3))
                if rects:
                    width, points = snap.strokes(rects, self._sc(1), box)
                    new = replace(new, width=width, points=points)
            self._live = new
            self._invalidate(self._frame_room(before))
            self._invalidate(self._frame_room(self._live))
        elif what == "shift" and self._chosen is not None:
            dx, dy = (a - b for a, b in zip(self._in_box(p), start))
            if not edges and max(abs(dx), abs(dy)) < self._sc(3):
                return
            if not edges:  # the picture without it; it is painted on top while it moves
                self._drag = (what, start, box, "moving")
                self._redraw_marks(but=self._chosen)
            before = self._live or self._chosen
            self._live = self._sided(self._chosen.moved(dx, dy))
            self._invalidate(self._frame_room(before))
            self._invalidate(self._frame_room(self._live))

    def _release_at(self, p: tuple[int, int]) -> None:
        if self._selecting is not None:
            self._selecting, self._pull = None, 0
            return
        if self._answer is not None and self._answer.selecting is not None:
            self._answer.selecting = None
            return
        if self._pressed:
            pressed, self._pressed = self._pressed, ""
            self._draw_panel()
            if self._button_at(p) == pressed:
                self._command(pressed)
                if self._form is not None and self._leave is None and not self._pressed:
                    self._hover_at(p)  # another button may be there now
            return
        if self._drag is None:
            return
        self._move_to(p)
        self._slide_box()
        what, _start, was, how = self._drag
        self._drag, self._changed = None, 0.0  # read below, not by a frame
        if what in ("side", "adjust"):
            self._hover_at(p)
            return
        if what == "stretch":
            self._stretch()
            if self._subject():
                self._put_panel()  # the style card goes where there is room now
            self._hover_at(p)
            return
        if what == "panel":
            if not how:
                self._select(0, 0)  # a click beside the words
                if self._answer is not None and self._answer.clear():
                    self._draw_panel()
            self._hover_at(p)
            return
        if what in ("shift", "grip"):
            live, self._live = self._live, None
            if live is not None and self._chosen is not None:
                if live != self._chosen and live.drawn(self._sc(4)):
                    if what == "grip" and live.kind == "text":
                        self._styles["text"]["size"] = round(self._dip_of(live.width))
                    self._chosen = self._marks.swap(self._chosen, live)
                self._redraw_marks()
            self._hover_at(p)
            return
        if what == "new" and self._box != was:
            # Another box: the panel and the style card go to it.
            self._dragged_to = self._side_to = None
        if what == "mark":
            live, self._live = self._live, None
            if live is not None and not how and live.kind in snap.TOOLS:
                live = self._on_word(live, _start) or live
            if live is not None:
                if live.drawn(self._sc(4)):
                    self._add_mark(live, drawn=live.kind == "pen" and len(live.points) > 1)
                    if live.kind == "number":
                        self._start_typing(p, self._marks.done[-1])
                    elif live.kind != "pen":  # its handles are out at once
                        self._choose(self._marks.done[-1])
                elif live.kind == "spotlight":  # nothing is dimmed after all
                    self._redraw_marks()
                else:
                    self._invalidate(live.bounds())
            self._hover_at(p)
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
        self._refine()
        self._invalidate(self._around(self._box))  # the size tag goes with the drag
        self._hover_at(p)

    def _hover_at(self, p: tuple[int, int]) -> None:
        if self._box is None:
            self._point_at_window(p)
            return
        if not self._editing:
            return
        button = self._button_at(p)
        edge = self._stretch_at(p)
        if edge != self._stretch_edge:
            self._stretch_edge = edge
            self._draw_panel()  # its hint
        button = button or ("panel" if edge else "")
        if self._picking:
            self._move_loupe(p)
        grip = "" if button or self._picking else self._grip_at(p)
        mark = None if button or grip or self._picking else self._mark_at(p)
        edges = "" if button or grip or self._picking or mark is not None else handle_at(self._box, p, self._sc(9))
        inside = _inside(self._box, p)
        word = None
        if self._tool in snap.TOOLS and inside and not (button or grip or edges or self._free or self._picking) and self._typing is None:
            word = snap.word_at(self._snap_lines(), p, self._sc(3))
        self._aim_at([word] if word else [])
        side = edges if len(edges) == 1 else ""
        if side != self._edge:
            for name in (self._edge, side):
                if name:
                    self._invalidate(self._edge_bar(self._box, name))
            self._edge = side
        if button:
            cursor = "" if button in ("panel", "in:") else "text" if button.startswith("in:type:") else "hand"
        elif grip:
            cursor = grip if grip in self._cursors else "hand"
        elif mark is not None:
            cursor = "move"
        else:
            cursor = edges or ("" if not inside or self._picking else "text" if self._tool == "text" else "" if self._tool else "move")
        if edge:
            if self._form.Cursor != self._cursors[edge]:
                self._form.Cursor = self._cursors[edge]
        elif button == "panel" and (self._on_words(p) or self._on_answer(p)):
            self._form.Cursor = self._cursors["text"]
        elif button in ("panel", "in:"):
            self._form.Cursor = self._arrow_cursor()
        elif self._form.Cursor != self._cursors[cursor]:
            self._form.Cursor = self._cursors[cursor]
        hover = "" if button in ("panel", "in:") else button
        if hover != self._hover:
            self._hover = hover
            self._glide_to("_hover_box", self._button_rect(hover))
            self._draw_panel()
            self._tip.plan(self._show_tip if self._tip_of(hover)[0] else None)

    def _tip_of(self, name: str) -> tuple[str, str]:
        """What a button does and its key; ("", "") for one that says nothing."""
        name = name.removeprefix("in:")
        if name == "more" and self._unfolded:
            return "收合文字", ""
        if (name == "speak" and self._is_speaking("words")) or (name == "an:speak" and self._is_speaking("answer")):
            return "停止朗讀", TOOL_HINTS[name][1]
        if self._selected and name in ("speak", "copy"):
            return "朗讀選取的文字" if name == "speak" else "複製選取的文字", TOOL_HINTS[name][1]
        text, key = TOOL_HINTS.get(name) or inspector.HINTS.get(name) or ("", "")
        # With a tool on Enter ends it; the number still runs the action.
        return text, "1" if self._tool and key == "Enter" else key

    def _show_tip(self) -> None:
        """The hint beside the button under the pointer: over it, or under one of the tools,
        which have the actions above them."""
        text, key = self._tip_of(self._hover)
        on_side = self._hover.startswith("in:")
        at = self._side_at if on_side else self._panel_at
        r = self._laid.rect(self._hover[3:]) if on_side else self._button_rect(self._hover)
        if not text or at is None or r is None or self._look is None or self._leave is not None:
            return
        below = any(n == self._hover for _r, n in self._tool_buttons())
        left, top = self._screen[:2]
        x, y, work, look = at[0] + left, at[1] + top, self._work, self._look
        if self._tip.put(
            text, key, (x + r[0], y + r[1], x + r[2], y + r[3]),
            (work[0] + left, work[1] + top, work[2] + left, work[3] + top), above=not below,
            rgb=look.rgb, measure=lambda font, words: look.measure(words, font=font)[0], draw=look.text,
            scale=self._scale, dpi_scale=self._scale / self._panel_zoom, light=look.light, fades=self._motion != "off",
        ):
            self._pump.start()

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
        light = self._lit_part(self._window_now(now))
        filled, self._window_fills = self._window_fills, self._fills_monitor(found)
        self._light_stays = filled or self._window_fills or (self._glide is not None and self._light_stays)
        self._window = found
        if self._light_stays:  # the light goes out here and on there at once
            self._invalidate(light)
            self._invalidate(self._lit_part(found))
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

    def _fills_monitor(self, window: Rect) -> bool:
        left, top = self._screen[:2]
        middle = (window[0] + window[2]) // 2 + left, (window[1] + window[3]) // 2 + top
        return fills(window, self._monitor_at(middle))

    def _lit_part(self, outline: Rect | None) -> Rect | None:
        """The part of the window outline that is not dimmed. Over a maximized window (or
        the desktop) none is: the screen dims when the picker opens, not with the drag."""
        if outline is None or self._window is None or self._window_fills:
            return None
        if not self._light_stays:
            return outline
        w = self._window
        part = max(outline[0], w[0]), max(outline[1], w[1]), min(outline[2], w[2]), min(outline[3], w[3])
        return part if part[0] < part[2] and part[1] < part[3] else None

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
        """Esc or a right click: one layer at a time (what is typed, a colour being mixed, selected
        words, the answer, the questions, tool, mark, picker)."""
        if self._entry is not None:
            self._end_entry(keep=False)
        elif self._typing is not None:
            self._end_typing(keep=False)
        elif self._drag is not None and self._drag[0] in ("mark", "shift", "grip"):
            self._drag, self._live = None, None
            self._redraw_marks()
        elif self._drag is not None and self._drag[0] in ("side", "adjust", "stretch"):
            self._drag = self._stretch_to = None
        elif self._picking or self._mixing:
            self._command("pick" if self._picking else "mixback")
        elif self._selected:
            self._select(0, 0)
        elif self._answer is not None and self._answer.selected:
            self._answer.clear()
            self._draw_panel()
        elif self._answer is not None and not self._tool:
            self._drop_answer()
            self._put_panel()
        elif self._asking:
            self._asking = False
            self._swap_buttons()
        elif self._tool:
            self._set_tool("")
        elif self._chosen is not None:
            self._choose(None)
        else:
            self._go(self._on_cancel)

    def _key(self, key: str, ctrl: bool, shift: bool) -> bool:
        """True when the key was used. Keys typed into the text tool's box stay there."""
        self._tip.drop()
        if self._entry is not None:
            if key in ("Escape", "Return", "Enter"):
                self._end_entry(keep=key != "Escape")
                return True
            return False
        if self._typing is not None:
            if key == "Escape":
                self._end_typing(keep=False)
                return True
            if key in ("Return", "Enter") and not shift:
                self._end_typing(keep=True)
                return True
            if not (ctrl and key in ("Z", "Y", "S", "D")) or str(self._typing.box.Text):
                return False
            self._end_typing(keep=False)  # nothing typed yet: the key is the picker's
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
        if ctrl and key == "A" and self._text and not self._tool:
            self._select(0, len(self._text))
            return True
        if ctrl and key == "C" and self._selected:
            self._copy_selection()
            return True
        if ctrl and key == "C" and self._answer is not None and self._answer.selected:
            self._answer_command("an:copy")
            return True
        if ctrl:
            command = {"C": "image", "S": "save", "Z": "redo" if shift else "undo", "Y": "redo", "D": "again"}.get(key)
            if command:
                self._command(command)
            return command is not None
        row = QUESTIONS if self._asking else ACTIONS
        if key in ("Return", "Enter"):
            self._command("done" if self._tool else row[0][0])
            return True
        for prefix in ("D", "NumPad"):
            if key.startswith(prefix) and key[len(prefix):] in ("1", "2", "3", "4"):
                self._set_tool("")  # the actions are out again
                self._command(row[int(key[len(prefix):]) - 1][0])
                return True
        command = {
            "R": "rect", "A": "arrow", "P": "pen", "L": "marker", "N": "number", "T": "text", "M": "mosaic",
            "S": "spotlight", "V": "select", "C": "colour", "B": "style", "H": "hide", "Delete": "delete", "Back": "delete",
        }.get(key)
        if command:
            if self._offered(command):
                self._command(command)
            return True
        if key in ("OemOpenBrackets", "OemCloseBrackets", "Oem6"):
            self._step_size(-1 if key == "OemOpenBrackets" else 1)
            return True
        step = {"Left": (-1, 0), "Right": (1, 0), "Up": (0, -1), "Down": (0, 1)}.get(key)
        if step and self._chosen is not None:
            by = (v * (10 if shift else 1) for v in step)
            self._swap_chosen(self._sided(self._chosen.moved(*by)), nudge="move")
            return True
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
        name = name.removeprefix("in:")
        sort, _, value = name.partition(":")
        if name in TOOLS:
            self._set_tool("" if self._tool == name else name)
        elif name in ("done", "select"):
            self._set_tool("")
        elif name == "colour":
            self._next_colour()
        elif name == "style":
            self._next_text_look()
        elif sort == "part":
            self._part, self._picking = value, False
            if self._mixing:
                self._mix_from(self._look_now()[value])
            self._draw_panel()
        elif sort == "c":
            self._put_colour(value)
        elif name in ("mix", "mixback"):
            self._mixing, self._picking = name == "mix", False
            if self._mixing:
                self._mix_from(self._look_now()[self._part])
            self._draw_panel()
        elif name == "pick":
            self._picking = not self._picking
            self._move_loupe(self._pointer_at)
            self._draw_panel()
        elif sort == "set":
            key, _, amount = value.partition(":")
            self._put_look({key: int(amount)})
        elif sort in ("dash", "round", "ends"):
            self._put_look({sort: int(value)})
        elif sort == "type":
            self._start_entry(value)
        elif name == "again":
            self._place_again()
        elif name == "delete":
            if self._chosen is not None:
                self._marks.remove(self._chosen)
                self._redraw_marks()
        elif name == "hide":
            self._hide_private()
        elif name in ("ask", "back"):
            self._asking = not self._asking
            self._swap_buttons()
        elif name == "own":
            self._finish("ask")
        elif name in ("undo", "redo"):
            if self._marks.undo() if name == "undo" else self._marks.redo():
                self._redraw_marks()
        elif name == "more":
            self._unfolded, self._scroll = not self._unfolded, 0
            size = self._styles["panel"]
            size["open"] = int(self._unfolded and size["more"] > 0)
            self._put_panel()
        elif name == "close":
            self._go(self._on_cancel)
        elif name == "save":
            self._save()
        elif name.startswith("an:"):
            self._answer_command(name)
        elif name == "speak":
            self._speak()
        elif name in ANSWERED:
            self._ask(name)
        else:
            self._finish(name)

    def _set_tool(self, tool: str) -> None:
        if tool == self._tool:
            return
        folds, before = bool(tool) != bool(self._tool), self._subject()
        if tool:
            self._select(0, 0)
        self._tool = tool
        self._choose(None)
        self._turned_to(before)
        self._aim_at([])
        if self._asking:
            self._asking = False
            self._lay_out_panel()
        for r in (*self._bars, *self._private):  # the word marks step aside while the user draws
            self._invalidate(r)
        if folds and self._form is not None and self._panel_at is not None:
            self._fold_panel()
            return
        self._glide_to("_tool_box", self._button_rect(self._tool_shown))
        self._draw_panel()

    @property
    def _tool_shown(self) -> str:
        return self._tool or "select"

    def _swap_buttons(self) -> None:
        """The questions in the place of the actions, and back."""
        if self._panel_at is None:
            return
        self._lay_out_panel()
        self._tip.drop()
        self._hover, self._hover_box, self._tool_box = "", None, None
        self._glide_to("_tool_box", self._button_rect(self._tool_shown))
        self._draw_panel()

    # ---- UI thread: the chosen mark --------------------------------------------------

    def _mark_at(self, p: tuple[int, int]) -> Mark | None:
        """The mark a press at `p` takes hold of. With a tool on, a press draws, also over
        another mark; only a number or text is taken by its own tool, as a click there
        would put a second one on top of it."""
        if self._box is None or not _inside(self._box, p):
            return None
        mark = self._marks.at(p, self._sc(5))
        if mark is not None and self._tool and not (mark.kind == self._tool and self._tool in ("number", "text")):
            return None
        return mark

    def _grip_at(self, p: tuple[int, int]) -> str:
        """The handle of the chosen mark under `p`. On a small mark they reach less far, so
        it can still be taken by its middle; with a tool on no further than they show, as
        the next mark often starts right beside the last."""
        if self._chosen is None:
            return ""
        l, t, r, b = self._chosen.outline() if self._chosen.kind == "text" else self._chosen.rect
        reach = max(self._sc(4), min(self._sc(5 if self._tool else 8), max(r - l, b - t) // 3))
        return next((
            name for name, (x, y) in self._grips(self._chosen).items() if abs(p[0] - x) <= reach and abs(p[1] - y) <= reach
        ), "")

    def _grips(self, mark: Mark) -> dict[str, tuple[int, int]]:
        """Where its handles show: a text's on the corner of its frame, and never outside
        the box, where it could not be reached."""
        if mark.kind in BOXES:
            l, t, r, b = mark.rect
            long = {"n": r - l, "s": r - l, "e": b - t, "w": b - t}
            return {name: p for name, p in mark.handles().items() if long.get(name, 9999) >= self._sc(SIDES_FROM)}
        if mark.kind != "text":
            return mark.handles()
        return {name: self._in_box((x + self._sc(4), y + self._sc(4))) for name, (x, y) in mark.handles().items()}

    def _choose(self, mark: Mark | None) -> None:
        if mark is self._chosen:
            return
        for m in (self._chosen, mark):
            if m is not None:
                self._invalidate(self._frame_room(m))
        before = self._subject()
        self._chosen = mark
        self._turned_to(before)
        self._draw_panel()

    def _frame_room(self, mark: Mark) -> Rect:
        """Everything painted for a chosen mark: itself and its frame or handles."""
        out = self._sc(10 if mark.kind == "text" else 6) + self._line + 1
        a, b = mark.bounds(), mark.outline()
        return min(a[0], b[0] - out), min(a[1], b[1] - out), max(a[2], b[2] + out), max(a[3], b[3] + out)

    def _swap_chosen(self, new: Mark, nudge: str = "") -> None:
        assert self._chosen is not None
        self._chosen = self._marks.swap(self._chosen, new, nudge)
        self._redraw_marks()

    def _in_box(self, p: tuple[int, int]) -> tuple[int, int]:
        assert self._box is not None
        return max(self._box[0], min(self._box[2], p[0])), max(self._box[1], min(self._box[3], p[1]))

    # ---- UI thread: how marks look ---------------------------------------------------

    def _subject(self) -> str:
        """What the style card is about: the chosen mark, else what the tool draws. With
        neither ("") there is no card."""
        return self._chosen.kind if self._chosen is not None else self._tool

    def _turned_to(self, before: str) -> None:
        """The card is about something else than `before`: its first colour, no mixing."""
        if self._subject() != before:
            self._part, self._mixing = "line", False
            if self._picking:
                self._picking = False
                self._invalidate(self._loupe_room(self._loupe_at))

    def _styled(self) -> str:
        """The kind of mark a size would change now, "" for none."""
        kind = self._subject()
        return kind if kind and "size" in capture_style.FIRST[kind] else ""

    def _dip_of(self, width: float) -> float:
        return width / self._px(1.0)

    def _look_now(self) -> dict[str, Any]:
        """The style of the chosen mark, as it is being dragged, else of the next one."""
        look = dict(self._styles.get(self._subject(), {}))
        mark = self._live if self._live is not None and self._chosen is not None else self._chosen
        if mark is None:
            return look
        radius = self._dip_of(mark.radius)
        rounds = capture_style.ROUNDS_DIP
        now = {
            "line": mark.colour, "fill": mark.fill, "edge": mark.edge, "size": round(self._dip_of(mark.width)),
            "alpha": mark.alpha, "dash": mark.dash, "ends": mark.ends,
            "round": min(range(len(rounds)), key=lambda i: abs(rounds[i] - radius)),
        }
        return {key: now[key] for key in look}

    def _new_mark(self, kind: str, points: list[tuple[int, int]]) -> Mark:
        look = self._styles[kind]
        return self._looking(Mark(kind, "", 0.0, points), look)

    def _looking(self, mark: Mark, look: dict[str, Any]) -> Mark:
        """`mark` with these parts of its style."""
        names = {"line": "colour"}
        new = replace(mark, **{names.get(k, k): v for k, v in look.items() if k not in ("size", "round")})
        if "round" in look:
            dip = capture_style.ROUNDS_DIP[look["round"]]
            new.radius = self._px(dip) if dip else 0.0
        return self._sized(new, self._px(look["size"])) if "size" in look else new

    def _put_look(self, look: dict[str, Any], nudge: str = "") -> None:
        """Change the chosen mark, and how the next one looks. Changes with the same `nudge` in
        a row are one step to undo."""
        kind, old = self._subject(), self._chosen
        for key, value in look.items():
            capture_style.put(self._styles, kind, key, value)
        if old is not None:
            new = self._looking(old, look)
            if new != old:
                self._swap_chosen(new, nudge=nudge)
                return
        self._draw_panel()

    def _put_colour(self, value: str, nudge: str = "") -> None:
        """A box always shows something: without its line it is filled, and the other way round."""
        look = {self._part: value}
        if self._subject() == "rect" and not value:
            other, now = "fill" if self._part == "line" else "line", self._look_now()
            if not now[other]:
                look[other] = now[self._part]
        self._put_look(look, nudge)

    def _next_colour(self) -> None:
        kind = self._subject()
        colours = [c for c in inspector.palette(inspector.View(kind, {}, self._part)) if c]
        now = self._look_now()[self._part]
        self._put_colour(colours[(colours.index(now) + 1) % len(colours)] if now in colours else colours[0])

    def _next_text_look(self) -> None:
        """On a note, then with an edge around the letters, then plain."""
        now = self._look_now()
        edge = ink_on(now["line"]) if now["fill"] else ""
        self._put_look({"fill": "" if now["fill"] or now["edge"] else ink_on(now["line"]), "edge": edge})

    def _step_size(self, by: int) -> None:
        kind = self._styled()
        if kind:
            self._put_look({"size": int(next_size(kind, self._look_now()["size"], by))}, nudge="size")

    def _sized(self, mark: Mark, width: float) -> Mark:
        if mark.kind == "mosaic" and mark.points:
            width = self._tile(mark.rect, width)
        new = replace(mark, width=width)
        if new.kind == "text" and new.text:
            new.size = text_size(new.text, width)
        return self._noted(new, new.note) if new.note else new

    def _tile(self, rect: Rect, width: float) -> float:
        """Tiles are as tall as the words under them: a line of large ones would keep its shape
        in small tiles."""
        return max(width, snap.tallest(self._snap_lines(), rect)) if self._box is not None else width

    # ...a colour of one's own.

    def _mix_from(self, value: str) -> None:
        self._hsv = inspector.hsv_of(value or capture_style.COLOURS[0], self._hsv[0])

    def _adjust(self, name: str, p: tuple[int, int]) -> None:
        """The shades or the hues, held at `p`."""
        r = self._laid.rect(name)
        if r is None or self._side_at is None:
            return
        x, y, thumb = p[0] - self._side_at[0], p[1] - self._side_at[1], self._sc(7)
        nudge = f"{name}{self._turn}"
        hue, s, v = self._hsv
        if name == "hue":
            hue = min(0.999, inspector.part_at(r, x, thumb))
        else:
            s = max(0.0, min(1.0, (x - r[0]) / (r[2] - r[0])))
            v = 1 - max(0.0, min(1.0, (y - r[1]) / (r[3] - r[1])))
        if (hue, s, v) != self._hsv:
            self._hsv = hue, s, v
            self._put_colour(inspector.hex_of(self._hsv), nudge)

    def _pixel(self, p: tuple[int, int]) -> str:
        """The colour of the screen at `p`, as it was when the picker opened."""
        surf = self._bright
        assert surf is not None
        x, y = max(0, min(surf.w - 1, p[0])), max(0, min(surf.h - 1, p[1]))
        b, g, r = ctypes.string_at(surf.bits + (y * surf.w + x) * 4, 3)
        return f"#{r:02X}{g:02X}{b:02X}"

    def _take_colour(self, p: tuple[int, int]) -> None:
        self._picking = False
        self._invalidate(self._loupe_room(self._loupe_at))
        value = self._pixel(p)
        self._mix_from(value)
        self._put_colour(value)

    def _loupe_room(self, p: tuple[int, int]) -> Rect:
        """The glass beside the pointer, with the colour under it: right of it and below, or
        across where the screen ends."""
        w, h, gap = LOUPE * self._sc(8), LOUPE * self._sc(8) + self._sc(24), self._sc(18)
        bounds = self._local_bounds()
        x = p[0] + gap if p[0] + gap + w <= bounds[2] else p[0] - gap - w
        y = p[1] + gap if p[1] + gap + h <= bounds[3] else p[1] - gap - h
        return x - 2, y - 2, x + w + 2, y + h + 2

    def _move_loupe(self, p: tuple[int, int]) -> None:
        self._invalidate(self._loupe_room(self._loupe_at))
        self._loupe_at = p
        self._invalidate(self._loupe_room(p))

    # ...typed numbers and colours.

    def _start_entry(self, key: str) -> None:
        """A text box over a field of the style card."""
        r = self._laid.rect(f"type:{key}")
        if r is None or self._side_at is None or self._look is None or not inspector.usable(self._view(), f"type:{key}"):
            return
        import System.Drawing as Drawing  # type: ignore
        import System.Windows.Forms as WF  # type: ignore

        rgb, (x, y) = self._look.rgb, self._side_at
        box = WF.TextBox()
        box.BorderStyle = getattr(WF.BorderStyle, "None")
        box.Font = Drawing.Font("Consolas", float(max(10.0, 12.0 * self._scale)), Drawing.FontStyle.Bold, Drawing.GraphicsUnit.Pixel)
        box.ForeColor, box.BackColor = colour(rgb["text"]), colour(rgb["elev"])
        box.TextAlign = WF.HorizontalAlignment.Center
        box.MaxLength = 9
        box.Text = inspector.Painter.value(self._view(), key).rstrip("%")
        pad, high = self._sc(5), int(box.PreferredHeight)
        box.SetBounds(x + r[0] + pad, y + (r[1] + r[3] - high) // 2, r[2] - r[0] - 2 * pad, high)
        self._entry = (key, box)
        self._form.Controls.Add(box)
        # Digits and letters only: a Chinese input method would turn "640" into phonetics.
        _imm32.ImmAssociateContext(int(box.Handle.ToInt64()), None)
        box.SelectAll()
        box.Focus()

    def _end_entry(self, keep: bool) -> None:
        entry, self._entry = self._entry, None
        if entry is None:
            return
        key, box = entry
        text = str(box.Text)
        self._form.Controls.Remove(box)
        box.Font.Dispose()
        box.Dispose()
        self._form.Focus()
        if keep:
            self._typed(key, text)

    def _typed(self, key: str, text: str) -> None:
        """What cannot be read as a number or a colour changes nothing."""
        if key == "hex":
            value = capture_style.hex_colour(text)
            if value:
                self._mix_from(value)
                self._put_colour(value)
            return
        digits = "".join(ch for ch in text if ch.isascii() and ch.isdigit())[:6]
        if digits:
            low, high = capture_style.limits(self._subject(), key)
            self._put_look({key: max(low, min(high, int(digits)))})

    def _pull_text(self, dx: int, dy: int) -> None:
        """The chosen text with its corner dragged that far."""
        assert self._chosen is not None and self._live is not None
        sizes, was, before = capture_style.SIZES_DIP["text"], self._look_now(), self._live
        width = max(self._px(sizes[0]), min(self._px(sizes[-1]), self._chosen.pulled(dx, dy)))
        self._live = self._sized(self._chosen, width)
        self._invalidate(self._frame_room(before))
        self._invalidate(self._frame_room(self._live))
        if self._look_now() != was:
            self._draw_panel()

    def _place_again(self) -> None:
        """A second one like the chosen mark, a little below it, or above where it would
        leave the box."""
        old = self._chosen
        if old is None or self._box is None:
            return
        step, (_l, _t, r, b) = self._sc(18), old.outline()
        new = old.moved(step if r + step <= self._box[2] else -step, step if b + step <= self._box[3] else -step)
        self._add_mark(self._sided(new))
        self._choose(self._marks.done[-1])

    def _noted(self, mark: Mark, note: str) -> Mark:
        """A number with something said beside it."""
        return self._sided(replace(mark, note=note, size=text_size(note, note_height(mark.width)) if note else (0, 0)))

    def _sided(self, mark: Mark) -> Mark:
        """A number's note is on its right; on its left where that would leave the box."""
        if not mark.note or self._box is None:
            return mark
        right, left = replace(mark, style=""), replace(mark, style="left")
        over, under = right.label()[2] - self._box[2], self._box[0] - left.label()[0]
        return right if over <= max(0, under) else left

    # ---- UI thread: drawing along the words ------------------------------------------

    def _snap_lines(self) -> list[Any]:
        """The recognised words in the box, wherever they are not hidden yet."""
        assert self._box is not None
        if self._snapped is None or self._snapped[0] is not self._lines or self._snapped[1] != self._box:
            lines = boxed_words(self._lines, self._box, [])[0]
            self._snapped = (self._lines, self._box, [snap.pieces(line) for line in lines])
        return self._snapped[2]

    def _aim_at(self, rects: list[Rect]) -> None:
        """Outline what a click would take."""
        if rects == self._aim:
            return
        e = self._sc(2) + self._line + 1
        for r in (*self._aim, *rects):
            self._invalidate((r[0] - e, r[1] - e, r[2] + e, r[3] + e))
        self._aim = rects

    def _tool_width(self) -> float:
        size = self._styles[self._tool].get("size")
        return self._px(size) if size else 0.0  # (a spotlight has no line)

    def _along(self, live: Mark, rect: Rect) -> Mark:
        """A box, mosaic or spotlight around `rect`."""
        width = self._tile(rect, self._tool_width()) if live.kind == "mosaic" else live.width
        return replace(live, width=width, points=[self._in_box(rect[:2]), self._in_box(rect[2:])])

    def _pad(self, live: Mark) -> float:
        """The room between words and what goes around them."""
        if live.kind == "spotlight":
            return self._sc(4)
        return self._sc(2) if live.kind == "mosaic" else self._sc(3) + live.width / 2

    def _drawn_to(self, live: Mark, start: tuple[int, int], q: tuple[int, int]) -> Mark:
        """What a drag from `start` to `q` draws: along the words, unless Alt is held."""
        assert self._box is not None
        lines = self._snap_lines() if live.kind in snap.TOOLS and not self._free else []
        live = replace(live, width=self._tool_width())
        if live.kind == "marker":
            rects = snap.selected(lines, start, q, self._sc(3))
            if rects:
                width, points = snap.strokes(rects, self._sc(1), self._box)
                return replace(live, width=width, points=points)
            return replace(live, points=[start, self._in_box(straight(start, q))])
        if self._even:
            return replace(live, points=[start, evened(live.kind, start, q, self._box)])
        if lines:
            return self._along(live, snap.grown(lines, box_of(start, q, self._box), self._pad(live)))
        return replace(live, points=[start, q])

    def _on_word(self, live: Mark, p: tuple[int, int]) -> Mark | None:
        """What a click draws: over or around the word there."""
        assert self._box is not None
        r = None if self._free else snap.word_at(self._snap_lines(), p, self._sc(3))
        if r is None:
            return None
        if live.kind == "marker":
            width, points = snap.strokes([r], self._sc(1), self._box)
            return replace(live, width=width, points=points)
        e = int(self._pad(live) + 0.999)
        return self._along(live, (r[0] - e, r[1] - e, r[2] + e, r[3] + e))

    def _hide_private(self) -> None:
        """Mosaic over all that looks private, as one step to undo. One tile high: what is
        left of a line of digits then has no shape at all."""
        found = self._private
        if not found:
            return
        self._marks.add(*(
            Mark("mosaic", "", max(self._px(self._styles["mosaic"]["size"]), float(r[3] - r[1])), [r[:2], r[2:]]) for r in found
        ))
        self._note = f"已遮住 {len(found)} 處，請再檢查一次"
        log.info("screen capture: %d private parts covered", len(found))
        self._redraw_marks()

    # ---- UI thread: marks -----------------------------------------------------------

    def _px(self, dip: float) -> float:
        """Marks belong to the picture: they follow the monitor's scale, not the zoom."""
        return max(1.0, dip * self._scale / self._panel_zoom)

    def _add_mark(self, mark: Mark, drawn: bool = False) -> None:
        self._marks.add(mark)
        # A pen line was drawn piece by piece so far: once more as a whole, as after an undo.
        # With a spotlight every mark goes on both pictures.
        if drawn or self._marks.dims:
            self._redraw_marks()
            return
        draw_on_surface(self._own_shown(), mark, _Surface)
        self._after_marks()

    def _own_shown(self) -> _Surface:
        """The picture with the marks, to draw on. Most captures get none, so it is made with
        the first one (33 MB and 11 ms at 4K); `_bright` is never drawn on."""
        assert self._shown is not None and self._bright is not None
        if self._shown is self._bright:
            own = _Surface(self._bright.w, self._bright.h)
            _gdi32.BitBlt(own.hdc, 0, 0, own.w, own.h, self._bright.hdc, 0, 0, SRCCOPY)
            _gdi32.GdiFlush()
            self._shown = own
        return self._shown

    def _redraw_marks(self, but: Mark | None = None) -> None:
        """All of them again, on the screen as it was. With a spotlight the picture is made
        twice, on the dimmed screen and on the bright one, and the spotlights show the bright
        one: only the screen dims, the other marks keep their colours."""
        assert self._shown is not None and self._bright is not None
        drawing = self._live is not None and self._live.kind == "spotlight"
        if self._marks.dims or drawing:
            assert self._dim is not None
            self._own_shown()
            if self._undimmed is None:
                self._undimmed = _Surface(self._shown.w, self._shown.h)
            self._draw_marks(self._undimmed, self._bright, but)
            shade = max(self._marks.shade, self._live.alpha if drawing and self._live is not None else 0)
            usual = shade == round(100 * DIM)
            self._draw_marks(self._shown, self._dim if usual else self._bright, but, 0 if usual else shade)
            for l, t, r, b in self._marks.spots(but):
                _gdi32.BitBlt(self._shown.hdc, l, t, r - l, b - t, self._undimmed.hdc, l, t, SRCCOPY)
            _gdi32.GdiFlush()
        else:
            if self._undimmed is not None:  # as large as the screen: not kept for nothing
                self._undimmed.dispose()
                self._undimmed = None
            if self._marks.done or self._shown is not self._bright:
                self._draw_marks(self._own_shown(), self._bright, but)
        if not self._marks.has(self._chosen):
            before = self._subject()
            self._chosen = None  # undone or deleted
            self._turned_to(before)
        self._after_marks()

    def _draw_marks(self, surf: _Surface, ground: _Surface, but: Mark | None, shade: int = 0) -> None:
        """All marks but one on `ground`, dimmed by `shade` percent."""
        if shade:
            _gdi32.PatBlt(surf.hdc, 0, 0, surf.w, surf.h, BLACKNESS)
            blend = _BLENDFUNCTION(0, 0, int(round(2.55 * (100 - shade))), 0)
            _msimg32.AlphaBlend(surf.hdc, 0, 0, surf.w, surf.h, ground.hdc, 0, 0, surf.w, surf.h, blend)
        else:
            _gdi32.BitBlt(surf.hdc, 0, 0, surf.w, surf.h, ground.hdc, 0, 0, SRCCOPY)
        _gdi32.GdiFlush()
        for mark in self._marks.done:
            if mark is not but and mark.kind != "spotlight":
                draw_on_surface(surf, mark, _Surface)

    def _after_marks(self) -> None:
        self._mark_words()
        self._invalidate(self._box)
        self._draw_panel()

    def _start_typing(self, p: tuple[int, int], mark: Mark | None = None) -> None:
        """A text box at `p`; over a text already there to change it, beside a number for
        what it says."""
        import System.Drawing as Drawing  # type: ignore
        import System.Windows.Forms as WF  # type: ignore

        assert self._box is not None
        note = mark is not None and mark.kind == "number"
        look = mark if mark is not None else self._new_mark("text", [p])
        height = note_height(look.width) if note else look.width
        self._choose(None)
        self._aim_at([])
        if mark is not None and (mark.note or not note):  # the picture without what is in the box now
            self._redraw_marks(but=mark)
            self._live = replace(mark, note="") if note else None
        box = WF.TextBox()
        box.Multiline = True
        box.WordWrap = False
        box.BorderStyle = getattr(WF.BorderStyle, "None")
        box.Font = Drawing.Font(FONT_FAMILY, float(height), Drawing.FontStyle.Bold, Drawing.GraphicsUnit.Pixel)
        # As it will look on its ground; else on whichever the colour can be read on, gone once
        # the text is placed.
        ink, ground = (NOTE_INK, NOTE_GROUND) if note else (look.colour, look.fill or ink_on(look.colour))
        box.ForeColor = Drawing.ColorTranslator.FromHtml(ink)
        box.BackColor = Drawing.ColorTranslator.FromHtml(ground)
        line = int(box.Font.Height)
        room = self._box[2] - p[0]
        # Text placed near the right or bottom edge starts where a few letters still fit.
        x = p[0] if room >= line * 2 else max(self._box[0], self._box[2] - line * 2)
        if note or look.fill:  # with room for the ground, or a note's strip
            x = max(x, self._box[0] + (note_pad(height) if note else text_pad(height)))
        y = max(self._box[1], min(p[1] - line // 2, self._box[3] - line))
        if mark is not None and not note:
            x, y = mark.points[0]
        if mark is not None:
            box.Text = (mark.note if note else mark.text).replace("\n", "\r\n")
            box.SelectAll()

        @_guarded
        def _on_text(_sender: Any, _e: Any) -> None:
            text = str(box.Text)
            size = WF.TextRenderer.MeasureText(text + "國", box.Font)
            w, h = max(line * 3, int(size.Width)), line * (text.count("\n") + 1) + 2
            if mark is not None and note:
                (cx, cy), gap = mark.points[0], round(mark.width * 0.66)
                left = self._noted(mark, text.replace("\r\n", "\n") + "國國").style == "left"
                box.SetBounds(cx - gap - w if left else cx + gap, cy - h // 2, w, h)
            else:
                box.SetBounds(x, y, w, h)

        _on_text(None, None)
        box.TextChanged += _on_text
        self._typing = Typing(box, (x, y), height, look, mark, note, _on_text)
        self._form.Controls.Add(box)
        box.Focus()
        self._draw_panel()

    def _end_typing(self, keep: bool) -> None:
        typing, self._typing = self._typing, None
        assert typing is not None
        box, old = typing.box, typing.mark
        text = str(box.Text).replace("\r\n", "\n").rstrip()
        self._form.Controls.Remove(box)
        box.Font.Dispose()
        box.Dispose()
        self._form.Focus()
        self._live = None
        if old is None:
            mark = replace(typing.look, points=[typing.at], text=text, size=text_size(text, typing.height))
            if keep and mark.drawn():
                self._add_mark(mark)
                self._choose(self._marks.done[-1])
            self._draw_panel()
            return
        new = old
        if keep and typing.note:
            new = self._noted(old, text if text.strip() else "")
        elif keep and text.strip():
            new = replace(old, text=text, size=text_size(text, old.width))
        elif keep:  # all of a text deleted
            self._marks.remove(old)
        if new != old:
            new = self._marks.swap(old, new)
        self._redraw_marks()
        if not self._tool and self._marks.has(new):
            self._choose(new)

    # ---- the words in the box -------------------------------------------------------

    def _read_words(self) -> None:
        """Read the newest box on a worker thread, one at a time; what is found is marked as
        soon as the drag rests, also with the button still down. Not while it moves: the
        reading kept the drag waiting for up to 60 ms at a time, so one that has begun is
        given up once the box changes. Only the box and a margin are read: a word the edge
        cuts through is then read whole."""
        box = self._box
        if box is None or self._reading is not None or box == self._read_box or not is_box(box):
            return
        area = self._read_area(box)
        surf, form = self._bright, self._form
        self._reading = box

        def _read() -> None:
            lines: list[Any] = []
            none = False
            t0 = _now()

            def wanted() -> bool:
                return self._form is form and self._box == box

            try:
                picture = self._cut_beside(surf, form, area)
                if picture is None:
                    return
                lines = self._read_lines(picture, wanted)
            except NotWanted:
                self._post(_given_up)
                if self._form is not form:
                    free_memory()
                return
            except OcrUnavailable:
                none = True
            except Exception:
                log.exception("screen capture: reading the text failed")
            log.debug("screen capture: read in %.0fms", (_now() - t0) * 1000)
            placed, found = _placed(lines, area)
            self._post(lambda: _done(placed, found, none))
            if self._form is not form:
                free_memory()  # closed meanwhile: _close came too early for this picture

        def _given_up() -> None:
            if self._form is not form or form is None:
                return
            self._reading = None
            if not self._changed:
                self._read_words()

        def _done(placed: list[Any], found: list[Any], none: bool) -> None:
            if self._form is not form or form is None:
                return
            self._reading = None
            self._read_box, self._fine_box = box, None
            self._no_ocr = none
            if self._beam_t0 and not self._beam_done and self._text_ready():
                self._beam_done = _now()
            self._lines, self._found = placed, found
            self._mark_words()
            self._draw_panel()
            if not none and not self._changed:
                self._read_words()  # the box has changed since
            self._refine()
            self._words_settled()

        threading.Thread(target=_read, daemon=True, name="CaptureRead").start()

    def _read_area(self, box: Rect) -> Rect:
        pad = self._sc(24)
        bounds = self._local_bounds()
        return (
            max(bounds[0], box[0] - pad), max(bounds[1], box[1] - pad),
            min(bounds[2], box[2] + pad), min(bounds[3], box[3] + pad),
        )

    def _refine(self) -> None:
        """Once the box rests and Windows has read it, read it once more with 加強文字辨識:
        slower and better. What it finds takes the place of the first reading, unless the
        user has selected words in that one meanwhile."""
        box, fine, form = self._box, self._fine, self._form
        if (
            fine is None or box is None or self._drag is not None or self._refining is not None
            or not self._editing or not self._text_ready() or self._fine_box == box
        ):
            return
        self._fine_box = box
        area = self._read_area(box)
        if not fine.takes(area[2] - area[0], area[3] - area[1]):
            return
        surf = self._bright
        self._refining = box
        self._draw_panel()

        def _read() -> None:
            lines = None
            try:
                picture = self._cut_beside(surf, form, area)
                if picture is None:
                    return
                lines = fine.read(picture)
            except Exception:  # Windows' reading stands, and what waits for this one goes on
                log.exception("screen capture: reading the text again failed")
            placed, found = _placed(lines or [], area)
            self._post(lambda: _done(placed, found))

        def _done(placed: list[Any], found: list[Any]) -> None:
            if self._form is not form or form is None:
                return
            self._refining = None
            if self._box == box and self._read_box == box and not self._selected and self._selecting is None:
                kept = better_reading(self._lines, placed)
                if kept is placed:
                    self._lines, self._found, self._no_ocr = placed, merge_found(found, self._found), False
                    self._mark_words()
            self._draw_panel()
            self._refine()  # the box has changed since
            self._words_settled()

        threading.Thread(target=_read, daemon=True, name="CaptureRefine").start()

    def _mark_words(self) -> None:
        old, was = self._bars, self._private
        if self._box is None:
            kept: list[Any] = []
            self._bars, self._private = [], []
        else:
            hidden = self._marks.hidden()
            kept, self._bars = boxed_words(self._lines, self._box, hidden)
            self._private = private_boxes(self._found, self._box, hidden, self._sc(3))
        if self._private != was:
            for r in (*was, *self._private):
                self._invalidate(r)
        if self._original is not None and self._original[1] != self._marks.hidden():
            self._original = None  # what mosaic covers now may be in it
        text = lines_text(kept) if self._original is None else self._original[0]
        if text != self._text:
            self._text, self._selected, self._selecting, self._copied = text, None, None, ""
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
            l, t, r, b = self._hint.room(*self._hint_at)
            self._invalidate((l - 8, t - 8, r + 8, b + 8))  # it may still be springing in

    def _set_box(self, box: Rect | None) -> None:
        if box == self._box:
            return
        self._hide_panel()
        now = _now()
        old = self._shown_box if self._box is not None else self._window_now(now)
        dirty = dirty_rect(self._around(old), self._around(box), 0)
        # Dragged: the next frame paints what differs, not all of a box that may be the screen.
        edges_only = (
            self._box is not None and box is not None and self._drag is not None
            and not (self._scan_t0 or self._beam_t0 or self._handles_t0)
        )
        if edges_only and self._drawn_box is None:
            self._drawn_box = self._box
        for r in (self._frame_room(self._chosen) if self._chosen is not None else None, *self._aim):
            self._invalidate(r)
        self._aim = []
        self._scan_t0 = self._beam_t0 = self._beam_done = self._handles_t0 = 0.0
        self._box = box
        self._unfolded, self._scroll = bool(self._styles["panel"]["open"]), 0  # other words
        self._drop_answer()
        self._original, self._waiting_for = None, ""
        self._stop_speech()
        self._asking, self._note, self._chosen = False, "", None
        self._part, self._mixing, self._picking = "line", False, False
        self._selecting = None
        self._glide = None
        self._glide_shown = self._window
        self._mark_words()
        if edges_only:
            self._pump.start()
        else:
            self._drawn_box = None
            self._invalidate(dirty)
        dragged = box is not None and self._drag is not None
        self._changed = now if dragged else 0.0
        if dragged:
            self._pump.start()  # it reads them once the drag rests (_animate)
        elif box is not None:
            self._read_words()

    @property
    def _shown_box(self) -> Rect | None:
        """The box as of the last frame. Windows may ask for a part (where the panel was)
        between a move of the mouse and the frame for it: painted with the newer box, that
        part kept its edges once the drag turned back, for _slide_box knows only this one."""
        return self._drawn_box if self._drawn_box is not None else self._box

    def _paint(self, g: Any, clip: Any) -> None:
        if self._dim is None or self._shown is None or self._bright is None:
            return
        import System.Drawing as Drawing  # type: ignore
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore

        now = _now()
        x, y, w, h = int(clip.X), int(clip.Y), int(clip.Width), int(clip.Height)
        box = self._shown_box
        lit = box if box is not None else self._window_now(now)  # what is outlined
        light = box if box is not None else self._lit_part(lit)  # what is not dimmed
        live = self._live
        ptr = g.GetHdc()
        try:
            hdc = int(ptr.ToInt64())
            if self._ring:
                _gdi32.SelectClipRgn(hdc, self._ring)  # only this is painted
            self._paint_picture(hdc, (x, y, x + w, y + h), light)
        finally:
            if self._ring:
                _gdi32.SelectClipRgn(hdc, None)
            g.ReleaseHdc(ptr)
        if self._ring:
            part = Drawing.Region.FromHrgn(_intptr(self._ring))
            g.SetClip(part, Drawing2D.CombineMode.Replace)
            part.Dispose()
        rect = Drawing.Rectangle
        if lit is None:
            return
        accent = Drawing.SolidBrush(Drawing.Color.FromArgb(*self._accent))
        b = self._line
        left, top, right, bottom = lit
        try:
            if box is not None:
                moving = self._drag is not None and self._drag[0] == "shift"
                if live is not None and live.kind not in ("mosaic", "spotlight") and (moving or live.kind != "pen"):
                    state = g.Save()
                    g.SetClip(rect(box[0], box[1], box[2] - box[0], box[3] - box[1]), Drawing2D.CombineMode.Intersect)
                    draw_vector(g, live)
                    g.Restore(state)
                if not self._tool and self._typing is None:
                    self._paint_words(g, box, (x, y, x + w, y + h), now)
                self._paint_scan(g, box, now)
                self._paint_frame(g, box)
            # Outside the box, so the line never covers what is boxed.
            for rx, ry, rw, rh in (
                (left - b, top - b, right - left + 2 * b, b), (left - b, bottom, right - left + 2 * b, b),
                (left - b, top, b, bottom - top), (right, top, b, bottom - top),
            ):
                g.FillRectangle(accent, rect(rx, ry, rw, rh))
            if box is not None:
                self._paint_beam(g, box, now, (x, y, x + w, y + h))
            if self._editing and box is not None and (self._drag is None or self._drag[0] != "new"):
                self._paint_corners(g, box, accent, now)
        finally:
            accent.Dispose()
        self._paint_size(g, lit)
        hint = self._hint if box is None and self._drag is None else None
        card, at, t0 = (hint, self._hint_at, self._hint_t0) if hint else (self._panel, self._panel_at, self._panel_t0)
        if card is None or at is None:
            return
        scale, alpha = panel_frame(now - t0) if t0 else (1.0, 1.0)
        # It grows out of the side the box is on (the hint: out of the top).
        below = hint is not None or box is None or at[1] >= box[3]
        cards = [(card, at, scale if self._motion == "full" else 1.0, alpha, 0.0 if below else card.h)]
        if self._ghost is not None and hint is None:
            # The whole panel fades over its strip, which stays: the tools do not even blink.
            shown = panel_frame(now - self._fold_t0)[1]
            ghost = (*self._ghost, 1.0, 1.0 - shown if self._tool else 1.0, 0.0)
            cards = [(card, at, 1.0, 1.0, 0.0), ghost] if self._tool else [ghost, (card, at, 1.0, shown, 0.0)]
        if self._side is not None and self._side_at is not None and hint is None:
            scale, alpha = panel_frame(now - self._side_t0) if self._side_t0 else (1.0, 1.0)
            cards.append((self._side, self._side_at, scale if self._motion == "full" else 1.0, alpha, self._side.h / 2))
        ptr = g.GetHdc()
        try:
            for one, place, scale, alpha, origin in cards:
                room = one.room(*place)
                if room[0] < x + w and room[2] > x and room[1] < y + h and room[3] > y:
                    one.show(int(ptr.ToInt64()), *place, scale, alpha, origin)
        finally:
            g.ReleaseHdc(ptr)
        if self._picking and self._editing:
            self._paint_loupe(g)

    def _paint_loupe(self, g: Any) -> None:
        """The pixels around the pointer, large, and the colour a click takes."""
        import System.Drawing as Drawing  # type: ignore
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore

        surf, p, look = self._bright, self._loupe_at, self._use_look()
        assert surf is not None
        l, t, r, b = self._loupe_room(p)
        l, t, r, b = l + 2, t + 2, r - 2, b - 2
        cell = self._sc(8)
        sx, sy = max(0, min(surf.w - LOUPE, p[0] - LOUPE // 2)), max(0, min(surf.h - LOUPE, p[1] - LOUPE // 2))
        ptr = g.GetHdc()
        try:
            hdc = int(ptr.ToInt64())
            _gdi32.SetStretchBltMode(hdc, COLORONCOLOR)
            _gdi32.StretchBlt(hdc, l, t, r - l, LOUPE * cell, surf.hdc, sx, sy, LOUPE, LOUPE, SRCCOPY)
        finally:
            g.ReleaseHdc(ptr)
        value = self._pixel(p)
        g.SmoothingMode = getattr(Drawing2D.SmoothingMode, "None")
        brush = Drawing.SolidBrush(colour(look.rgb["bg"]))
        g.FillRectangle(brush, Drawing.Rectangle(l, t + LOUPE * cell, r - l, b - t - LOUPE * cell))
        brush.Dispose()
        x, y = l + max(0, min(LOUPE - 1, p[0] - sx)) * cell, t + max(0, min(LOUPE - 1, p[1] - sy)) * cell
        for ink, out in ((look.rgb["border"], None), ((255, 255, 255), 0), ((0, 0, 0), 1)):
            pen = Drawing.Pen(colour(ink), 1.0)
            if out is None:
                g.DrawRectangle(pen, l - 1, t - 1, r - l + 1, b - t + 1)
            else:
                g.DrawRectangle(pen, x - out, y - out, cell - 1 + 2 * out, cell - 1 + 2 * out)
            pen.Dispose()
        d, row = self._sc(12), b - self._sc(24)
        round_fill(g, (l + self._sc(7), row + self._sc(6), l + self._sc(7) + d, row + self._sc(6) + d), self._sc(3), hex_rgb(value), look.rgb["border"])
        look.text(g, [("num", value, l + self._sc(25), row, r, b, look.rgb["text"], DT_LABEL, None)])

    def _paint_picture(self, hdc: int, clip: Rect, light: Rect | None) -> None:
        """The dimmed screen, the picture in `light`, and the mosaic or spotlight that is
        being drawn or moved."""
        assert self._dim is not None and self._shown is not None

        def copy(surf: _Surface, part: Rect) -> None:
            l, t = max(clip[0], part[0]), max(clip[1], part[1])
            r, b = min(clip[2], part[2]), min(clip[3], part[3])
            if l < r and t < b:
                _gdi32.BitBlt(hdc, l, t, r - l, b - t, surf.hdc, l, t, SRCCOPY)

        copy(self._dim, clip)
        if light is not None:
            copy(self._shown, light)
        live = self._live
        if live is None or not live.drawn():
            return
        if live.kind == "mosaic":
            draw_mosaic(hdc, self._shown.hdc, live.rect, live.width, _Surface)
        elif live.kind == "spotlight" and self._undimmed is not None and light is not None:
            l, t, r, b = live.rect
            copy(self._undimmed, (max(l, light[0]), max(t, light[1]), min(r, light[2]), min(b, light[3])))

    def _paint_frame(self, g: Any, box: Rect) -> None:
        """The handles of the chosen mark, or a dashed line around one without, and around
        the words a click would take; on the window only, like the word marks."""
        mark = self._live if self._live is not None and self._chosen is not None else self._chosen
        handles = list(self._grips(mark).values()) if mark is not None else []
        out = self._sc(4)
        frames = [mark.outline()] if mark is not None and (not handles or mark.kind == "text") else []
        frames = [(l - out, t - out, r + out, b + out) for l, t, r, b in frames]
        frames += [(l - self._sc(2), t - self._sc(2), r + self._sc(2), b + self._sc(2)) for l, t, r, b in self._aim]
        if not frames and not handles:
            return
        import System.Drawing as Drawing  # type: ignore
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore

        state = g.Save()
        g.SetClip(Drawing.Rectangle(box[0], box[1], box[2] - box[0], box[3] - box[1]), Drawing2D.CombineMode.Intersect)
        g.SmoothingMode = getattr(Drawing2D.SmoothingMode, "None")
        # White under the accent's dashes: it shows on any picture.
        for ink, dash in ((Drawing.Color.White, False), (colour(self._accent), True)):
            pen = Drawing.Pen(ink, float(self._line))
            if dash:
                pen.DashStyle = Drawing2D.DashStyle.Dash
            for l, t, r, b in frames:
                g.DrawRectangle(pen, l, t, r - l, b - t)
            pen.Dispose()
        g.SmoothingMode = Drawing2D.SmoothingMode.AntiAlias
        g.PixelOffsetMode = Drawing2D.PixelOffsetMode.Half
        half = self._sc(5)
        for hx, hy in handles:
            round_fill(g, (hx - half, hy - half, hx + half, hy + half), half, self._accent)
            inner = half - max(1.5, 1.5 * self._scale)
            round_fill(g, (hx - inner, hy - inner, hx + inner, hy + inner), inner, (255, 255, 255))
        g.Restore(state)

    def _paint_corners(self, g: Any, box: Rect, accent: Any, now: float) -> None:
        """A bracket at each corner; the bar of a side only while the pointer is on it."""
        import System.Drawing as Drawing  # type: ignore

        b, (left, top, right, bottom) = self._border, box
        full = min(self._sc(14), (right - left) // 2, (bottom - top) // 2)
        for i, (east, south) in enumerate(((0, 0), (1, 0), (1, 1), (0, 1))):
            grown = handle_size(now - self._handles_t0, i) if self._handles_t0 else 1.0
            size = int(round(full * grown)) + b
            if grown <= 0.0:
                continue
            x, y = right + b - size if east else left - b, bottom + b - size if south else top - b
            g.FillRectangle(accent, Drawing.Rectangle(x, bottom if south else top - b, size, b))
            g.FillRectangle(accent, Drawing.Rectangle(right if east else left - b, y, b, size))
        if self._edge:
            l, t, r, d = self._edge_bar(box, self._edge)
            g.FillRectangle(accent, Drawing.Rectangle(l, t, r - l, d - t))

    def _edge_bar(self, box: Rect, side: str) -> Rect:
        b, (left, top, right, bottom) = self._border, box
        if side in "ns":
            half, mid = min(self._sc(14), (right - left) // 4), (left + right) // 2
            y = top - b if side == "n" else bottom
            return mid - half, y, mid + half, y + b
        half, mid = min(self._sc(14), (bottom - top) // 4), (top + bottom) // 2
        x = left - b if side == "w" else right
        return x, mid - half, x + b, mid + half

    def _paint_words(self, g: Any, box: Rect, clip: Rect, now: float) -> None:
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore

        g.SmoothingMode = Drawing2D.SmoothingMode.AntiAlias
        g.PixelOffsetMode = Drawing2D.PixelOffsetMode.Half  # nothing past the bar's own pixels
        for r in self._bars:
            if r[0] >= clip[2] or r[2] <= clip[0] or r[1] >= clip[3] or r[3] <= clip[1]:
                continue
            if self._ring and not _gdi32.RectInRegion(self._ring, ctypes.byref(wintypes.RECT(*r))):
                continue
            right = r[2]
            started = self._wipes.get(r)
            if started is not None:
                right = int(started[1] + (r[2] - started[1]) * wipe(now - started[0]))
            round_fill(g, (r[0], r[1], right, r[3]), self._sc(4), self._accent, alpha=72)
        warning = self._use_look().rgb["warning"]
        for r in self._private:  # what 遮住 would cover
            if r[0] < clip[2] and r[2] > clip[0] and r[1] < clip[3] and r[3] > clip[1]:
                part = max(r[0], box[0]), max(r[1], box[1]), min(r[2], box[2]), min(r[3], box[3])
                if part[0] < part[2] and part[1] < part[3]:
                    round_fill(g, part, self._sc(4), warning, alpha=96)
        g.PixelOffsetMode = Drawing2D.PixelOffsetMode.Default
        g.SmoothingMode = getattr(Drawing2D.SmoothingMode, "None")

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
                bytes([c * a // 255 for c in reversed(self._accent)] + [a]) for a in (SCAN_LIGHT * i // 255 for i in range(256))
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
        edge = Drawing.SolidBrush(Drawing.Color.FromArgb(120, *self._accent))
        g.FillRectangle(edge, float(box[0]), float(bottom) - self._line, float(box[2] - box[0]), float(self._line))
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

        b = self._line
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
        if self._editing and (self._drag is None or self._drag[0] in WITHOUT_SIZE):
            return
        if box[2] - box[0] < 1:
            return
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore

        r, look = self._size_rect(box), self._use_look()
        g.SmoothingMode = Drawing2D.SmoothingMode.AntiAlias
        g.PixelOffsetMode = Drawing2D.PixelOffsetMode.Half  # nothing past the tag's own pixels
        round_fill(g, r, self._sc(6), look.rgb["border"])
        e = self._line
        round_fill(g, (r[0] + e, r[1] + e, r[2] - e, r[3] - e), self._sc(6) - e, look.rgb["bg"])
        g.PixelOffsetMode = Drawing2D.PixelOffsetMode.Default
        g.SmoothingMode = getattr(Drawing2D.SmoothingMode, "None")
        real = box if self._box is not None else self._window or box
        size = f"{real[2] - real[0]} × {real[3] - real[1]}"
        look.text(g, [("label", size, *r, look.rgb["text"], DT_LABEL_CENTER, None)])

    # ---- UI thread: motion ----------------------------------------------------------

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

    def _frame(self) -> bool:
        """One animation frame. Frames are posted, and Windows hands a window its posted
        messages before the mouse's: effects that take a whole refresh to paint (a box over
        a 4K screen) kept every drag out until they ended. They get half of the time."""
        started = _now()
        moving = self._animate()
        spent = _now() - started
        self._pump.min_interval = 1.9 * spent if spent > 0.002 else 0.0
        return moving

    def _calm(self) -> None:
        """End what plays along a new box: the user goes on already."""
        if self._box is None or not (self._scan_t0 or self._beam_t0 or self._handles_t0):
            return
        self._scan_t0 = self._beam_t0 = self._beam_done = self._handles_t0 = 0.0
        self._invalidate(self._around(self._box))

    def _animate(self) -> bool:
        """Repaint what moves, forget what has arrived."""
        form = self._form
        if form is None:
            return False
        now = _now()
        moving = self._tip.step(now)
        parts: list[Rect | None] = []
        if self._leave is not None:
            if now - self._leave[0] >= LEAVE_S:
                self._close(None)
                return False
            form.Opacity = self._leave[1] * leave_alpha(now - self._leave[0])
            return True
        if self._open_t0:
            # The compositor blends the whole window over the screen: nothing is painted.
            form.Opacity = open_alpha(now - self._open_t0)
            if now - self._open_t0 >= OPEN_S:
                self._open_t0 = 0.0
            else:
                moving = True
        if self._hint_t0:
            parts.append(self._hint.room(*self._hint_at) if self._hint is not None else None)
            if now - self._hint_t0 >= SPRING_S:
                self._hint_t0 = 0.0
            else:
                moving = True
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
        if self._drawn_box is not None and box is not None:
            self._slide_box()
            moving = True  # until a frame finds nothing new
        if self._changed:
            if now - self._changed < REST_S:
                moving = True
            else:
                self._changed = 0.0
                self._read_words()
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
                half = self._sc(16) + self._border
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
            if self._ghost is not None:
                parts += [self._ghost[0].room(*self._ghost[1]), self._panel_room()]
                if now - self._fold_t0 >= PANEL_FADE_S:
                    self._drop_ghost()
                else:
                    moving = True
            if self._side_t0:
                parts.append(self._side_room())
                if now - self._side_t0 >= SPRING_S:
                    self._side_t0 = 0.0
                else:
                    moving = True
            if self._stretch_to is not None:
                self._stretch()
                moving = True  # until a frame finds nothing new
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

    def _slide_box(self) -> None:
        """The same for a box being dragged, up to where it is now. Each part is painted for
        itself: Windows prepares all that lies between them, and between the edges of a
        large box that is most of a 4K screen."""
        old, new, self._drawn_box = self._drawn_box, self._box, None
        if old is None or new is None or old == new:
            return
        self._form.Update()
        parts = moved_sides(old, new, self._border + 1, self._sc(14) + self._border)
        parts += [r for r in self._private if any(_overlaps(r, b) and not _holds(b, r) for b in (old, new))]
        tags = self._size_rect(old), self._size_rect(new)
        parts.append(dirty_rect(*tags, 0) or tags[0]) if _overlaps(*tags) else parts.extend(tags)
        whole = dirty_rect(self._around(old), self._around(new), 0)  # a tag is wider than a narrow box
        if whole is not None and sum(_area(r) for r in parts) >= _area(whole):
            parts = [whole]
        for r in parts:
            self._paint_region(_gdi32.CreateRectRgn(*r))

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
        if self._selecting is not None and self._pull:
            moving = True
            if now - self._pulled >= PULL_S:
                self._pulled = now
                lines = 1 + min(3, abs(self._pull) // self._sc(40))
                if self._scroll_to(self._scroll + (lines if self._pull > 0 else -lines) * self._layout().line_h):
                    self._drag_words(self._pull_at)
        for name in ("_hover_box", "_tool_box"):
            springs = getattr(self, name)
            if springs is not None and not springs[3]:
                if all([s.settled(now, 0.3) for s in springs[:3]]):
                    setattr(self, name, (*springs[:3], True))
                moving = True
        if self._answer is not None and self._answer.state == "wait" and self._motion == "full" and not self._tool:
            moving = True  # its placeholder lines
        if self._press_at0:
            if now - self._press_at0[1] >= PRESS_S:
                self._press_at0 = None
            moving = True
        return moving

    def _panel_room(self) -> Rect | None:
        return self._spring_room(self._panel, self._panel_at)

    def _side_room(self) -> Rect | None:
        return self._spring_room(self._side, self._side_at)

    @staticmethod
    def _spring_room(card: Card | None, at: tuple[int, int] | None) -> Rect | None:
        if at is None or card is None:
            return None
        l, t, r, b = card.room(*at)
        mx, my = (r - l) // 30, (b - t) // 12  # the spring goes a little past its size
        return l - mx, t - my, r + mx, b + my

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
        elif old is None or self._motion != "full" or old[1].target != r[1]:  # it glides within a row
            setattr(self, which, (*(SpringValue(v, GLIDE, now) for v in (r[0], r[1], r[2] - r[0])), True))
        else:
            old[0].set_target(r[0], now)
            old[2].set_target(r[2] - r[0], now)
            setattr(self, which, (*old[:3], False))
            self._pump.start()

    # ---- UI thread: the panel -------------------------------------------------------

    def _hide_panel(self) -> None:
        if self._panel_at is not None and self._panel is not None:
            self._invalidate(self._panel_room())
        self._panel_at = None
        self._panel_t0 = 0.0
        self._drop_ghost()
        self._hide_side()
        self._tip.drop()
        self._hover = self._pressed = ""
        self._hover_box = self._press_at0 = None

    def _drag_panel(self, was: Rect, dx: int, dy: int) -> None:
        """The panel follows the pointer, inside the work area: what an action opens takes
        its place, and the toolbar stays in there too."""
        gap = self._sc(8)
        work = self._work
        at = moved(was, dx, dy, (work[0] + gap, work[1] + gap, work[2] - gap, work[3] - gap))[:2]
        if self._form is not None:
            self._form.Cursor = self._cursors["move"]
        if at == self._panel_at:
            return
        self._invalidate(self._panel_room())
        self._panel_t0 = 0.0  # it does not wait for the spring
        self._drop_ghost()
        self._panel_at, self._dragged_to = at, (at[0], at[1] - self._cut_off)
        self._invalidate(self._panel_room())

    def _stretch_at(self, p: tuple[int, int]) -> str:
        """The edge or corner of the panel at `p` that a drag pulls. The strip has none."""
        if self._tool or self._picking or self._panel_at is None or self._panel is None or self._button_at(p) not in ("", "panel"):
            return ""
        x, y = self._panel_at
        return handle_at((x, y, x + self._panel.w, y + self._panel.h), p, self._sc(9))

    def _stretch(self) -> None:
        """The panel as large as it is pulled. The size stays, also for the next captures."""
        to, self._stretch_to = self._stretch_to, None
        if to is None or self._panel_at is None or self._panel is None:
            return
        if to == (*self._panel_at, self._panel_at[0] + self._panel.w, self._panel_at[1] + self._panel.h):
            return
        more = max(0, to[3] - to[1] - self._sc(PANEL_H) - self._answer_wants())  # the answer keeps its height
        self._unfolded = more > 0
        self._styles["panel"].update(wide=(to[2] - to[0]) / self._scale, more=more / self._scale, open=int(more > 0))
        self._dragged_to = to[:2]
        home, there = self._side_home, self._drag is not None
        self._put_panel()
        if there and self._subject() and self._side_home != home:  # the style card waits for the end of the pull
            self._side_home = home
            self._hide_side()
            self._draw_panel()

    def _unstretch(self) -> None:
        """The size it has by itself."""
        self._styles["panel"] = dict(capture_style.PANEL)
        self._unfolded, self._scroll, self._stretched_at = False, 0, (0.0, "")
        self._put_panel()

    @property
    def _wide(self) -> int:
        """How wide the panel is, in pixels."""
        room = self._work[2] - self._work[0] - 2 * self._sc(8)
        return max(self._sc(PANEL_W), min(room, self._sc(self._styles["panel"]["wide"])))

    def _put_panel(self, pop: bool = False) -> None:
        """The panel at the box, on the monitor the middle of the box is on, or where the
        user has dragged it."""
        assert self._box is not None
        left, top = self._screen[:2]
        b = self._box
        where = region_anchor((b[0] + left, b[1] + top, b[2] + left, b[3] + top))
        work = (
            where["workLeft"] - left, where["workTop"] - top, where["workRight"] - left, where["workBottom"] - top,
        )
        self._work = work
        dpi = where["dpi"] / 96.0
        # Never wider than the monitor (a portrait one, or a large zoom on a small one).
        self._scale = min(dpi * self._zoom, (work[2] - work[0]) / (PANEL_W + 24), (work[3] - work[1]) / (inspector.CARD_H + 24))
        self._panel_zoom = self._scale / dpi
        self._measure_lines(dpi)
        w, h = self._wide, self._sc(PANEL_H)
        look = self._look
        used = self._use_look()
        dragged, gap = self._dragged_to, self._sc(8)
        if dragged is None:
            at = panel_place(b, w, h, work, self._sc(12))
        else:  # still inside, when the box is on another monitor now
            at = (
                max(work[0] + gap, min(work[2] - gap - w, dragged[0])),
                max(work[1] + gap, min(work[3] - gap - h, dragged[1])),
            )
        self._taller = self._answer_h = 0
        if self._unfolded or self._answer is not None:
            words = pulled = 0
            if self._unfolded:
                pulled = self._sc(self._styles["panel"]["more"])
                words = pulled or max(0, self._words_height() - 2 * used.measure("字")[1])
            answer = self._answer_wants()
            least = min(answer, self._sc(capture_answer.CHROME_DIP) + capture_answer.LEAST_LINES * used.measure("字")[1])
            at, tall = panel_unfold(
                b, at, h, words + answer, work, self._sc(12) if dragged is None else gap, dragged is not None, pulled > 0,
            )
            self._taller, self._answer_h = capture_answer.share_room(tall - h, words, answer, least)
            h = tall
        if self._tool:
            at, h = (at[0], at[1] + self._cut_off), self._sc(STRIP_H)
            if dragged is not None:
                at = at[0], max(work[1] + gap, min(work[3] - gap - h, dragged[1] + self._cut_off))
        self._hide_panel()
        if used is not look or self._panel is None or (self._panel.w, self._panel.h) != (w, h):
            old = self._panel
            spare, self._spare = self._spare, None
            if spare is not None and used is look and (spare.w, spare.h) == (w, h):
                self._panel = spare
                self._panel.stale()
            else:
                if spare is not None:
                    spare.dispose()
                self._panel = Card(w, h, used, dpi, like=old if used is look else None)
            if old is not None:
                old.dispose()
        if used is not look:
            self._drop_sides()
        self._panel_at = at
        # For the whole panel, also while only its strip shows: it stays where it is.
        self._side_home = beside_place(
            b, self._sc(inspector.CARD_W), self._sc(inspector.CARD_H), work, (at[0], at[1] - self._cut_off, at[0] + w, at[1] + h),
            self._sc(12),
        )
        self._lay_out_panel()
        self._tool_box = None  # the scale may have changed
        self._glide_to("_tool_box", self._button_rect(self._tool_shown))
        if pop:
            self._side_there = False
        if pop and self._motion != "off":
            self._panel_t0 = _now()
            self._pump.start()
        self._draw_panel()

    @property
    def _cut_off(self) -> int:
        """How much of the panel's top is gone while a tool is on. Its lower edge and the
        tools stay where they are."""
        return self._sc(PANEL_H) + self._taller + self._answer_h - self._sc(STRIP_H) if self._tool else 0

    def _row(self, dip: float, tools: bool = False) -> int:
        """Where something `dip` from the top of the plain panel is now: the unfolded words
        push it down, the row of tools the answer as well. The strip has neither."""
        if self._tool:
            return self._sc(dip) - (self._sc(PANEL_H) - self._sc(STRIP_H))
        return self._sc(dip) + self._taller + (self._answer_h if tools else 0)

    def _fold_panel(self) -> None:
        """The panel becomes the strip of tools, or the whole panel again."""
        old, at = self._panel, self._panel_at
        fades = self._motion != "off" and old is not None and at is not None
        self._hide_panel()
        if fades and old is not None and at is not None:
            old.compose()
            self._ghost, self._panel, self._fold_t0 = (old, at), None, _now()
        ghost, self._ghost = self._ghost, None  # _put_panel would drop it
        self._put_panel()
        self._ghost = ghost
        if ghost is not None:
            self._pump.start()

    def _drop_ghost(self) -> None:
        if self._ghost is not None:
            card, at = self._ghost
            self._invalidate(card.room(*at))
            if self._spare is not None:
                self._spare.dispose()
            self._spare, self._ghost = card, None

    def _lay_out_panel(self) -> None:
        """Buttons in panel pixels. Every place is fixed: nothing moves as words are
        found, a tool is chosen or a hint changes (DESIGN.md "Steady Width")."""
        self._buttons = [*([] if self._tool else self._word_buttons()), *self._action_buttons(), *self._tool_buttons()]
        if self._answer is not None and not self._tool:
            self._buttons += capture_answer.lay_out(
                self._use_look().measure, self._sc, self._wide - self._sc(10), self._row(138),
            )

    def _word_buttons(self) -> list[tuple[Rect, str]]:
        """What the strip leaves out."""
        sc, field = self._sc, self._field()
        right = self._wide - sc(10)
        return [
            ((right - sc(26), sc(6), right, sc(32)), "close"),
            ((field[2] - sc(28), field[1] + sc(4), field[2] - sc(4), field[1] + sc(28)), "more"),
        ]

    def _action_buttons(self) -> list[tuple[Rect, str]]:
        sc, look = self._sc, self._use_look()
        out: list[tuple[Rect, str]] = []
        x, y = sc(10), self._row(94)
        if self._asking:
            out.append(((x, y, x + sc(28), y + sc(30)), "back"))
            x += sc(28) + sc(6)
        for name, label, _icon in QUESTIONS if self._asking else ACTIONS:  # as wide as their words, like the toolbar's
            icon = 0 if self._asking else sc(13) + sc(6)
            w = sc(9) + icon + look.measure(label)[0] + sc(9)
            out.append(((x, y, x + w, y + sc(30)), name))
            x += w + sc(6)
        if not self._asking:
            right = self._wide - sc(10)
            out.append(((right - sc(16) - look.measure("遮住 99 處個資")[0], y, right, y + sc(30)), "hide"))
        return out

    def _tool_buttons(self) -> list[tuple[Rect, str]]:
        sc = self._sc
        out: list[tuple[Rect, str]] = []
        y = self._row(142, tools=True)
        x = sc(10)
        for name in ("select", *TOOLS):
            out.append(((x, y, x + sc(28), y + sc(28)), name))
            x += sc(28) + sc(2)
        x = self._wide - sc(10)
        w = sc(28) + self._use_look().measure(IMAGE_CHIP[1])[0] + sc(9)
        for name, wide, gap in (("image", w, 2), ("save", sc(28), 8), ("redo", sc(28), 0), ("undo", sc(28), 0)):
            out.append(((x - wide, y, x, y + sc(28)), name))
            x -= wide + sc(gap)
        return out

    # ---- UI thread: the style card beside the box --------------------------------------

    def _view(self) -> inspector.View:
        return inspector.View(
            self._subject(), self._look_now(), self._part, self._chosen is not None, self._mixing, self._picking, self._hsv,
            (self._note or self._mark_hint()).replace("，", "\n"),
        )

    def _update_side(self) -> None:
        """Lay it out and draw it as things are now, or take it away when there is no mark or
        tool to set. Its top stays where it is, however tall."""
        look = self._look
        if self._side_at is None:
            self._side_at = self._side_to or self._side_home
        if self._form is None or look is None or self._panel_at is None or self._side_at is None or not self._subject():
            self._hide_side()
            self._side_there = False
            return
        if not self._side_there:  # it comes in like the panel; after a fold it is just there
            self._side_there = True
            if self._motion != "off":
                self._side_t0 = _now()
                self._pump.start()
        sc, view = self._sc, self._view()
        self._laid = inspector.lay_out(view, sc, look.measure)
        w, h = sc(inspector.CARD_W), self._laid.height
        card = self._sides.get(h)
        if card is None:
            card = self._sides[h] = Card(w, h, look, self._scale / self._panel_zoom)
        at = self._side_at[0], max(self._work[1], min(self._side_at[1], self._work[3] - sc(8) - h))
        if card is not self._side or at != self._side_at:
            self._invalidate(self._side_room())
            card.stale()
        self._side, self._side_at = card, at
        self._painter.draw(card, look, view, self._laid, self._hover[3:] if self._hover.startswith("in:") else "", sc, float(self._line))
        card.compose(moving=bool(self._side_t0))
        self._invalidate(card.room(*at))

    def _hide_side(self) -> None:
        if self._entry is not None:
            self._end_entry(keep=False)
        if self._side_at is not None:
            self._invalidate(self._side_room())
        self._side = self._side_at = None
        self._side_t0 = 0.0
        self._laid = inspector.Laid()

    def _drop_sides(self) -> None:
        for card in self._sides.values():
            card.dispose()
        self._sides, self._side = {}, None
        self._painter.dispose()

    def _drag_side(self, was: Rect, dx: int, dy: int) -> None:
        gap, work = self._sc(8), self._work
        at = moved(was, dx, dy, (work[0] + gap, work[1] + gap, work[2] - gap, work[3] - gap))[:2]
        self._form.Cursor = self._cursors["move"]
        if at != self._side_at:
            self._invalidate(self._side_room())
            self._side_t0 = 0.0
            self._side_at = self._side_to = at
            self._invalidate(self._side_room())

    def _button_at(self, p: tuple[int, int]) -> str:
        """The button under `p`, "panel" for the rest of the panel, "in:" and a name for those
        of the style card ("in:" alone for the rest of it), "" outside them."""
        if self._panel_at is None or self._panel is None:
            return ""
        if self._side_at is not None and self._side is not None:
            x, y = p[0] - self._side_at[0], p[1] - self._side_at[1]
            if _inside((0, 0, self._side.w, self._side.h), (x, y)):
                name = self._laid.at(x, y)
                return "in:" + (name if name and inspector.usable(self._view(), name) else "")
        x, y = p[0] - self._panel_at[0], p[1] - self._panel_at[1]
        if not _inside((0, 0, self._panel.w, self._panel.h), (x, y)):
            return ""
        found = next((name for r, name in self._buttons if _inside(r, (x, y)) and self._offered(name)), "")
        return found or "panel"

    # The words: two lines, and all of them (scrolling when they are many) once unfolded.

    def _field(self) -> Rect:
        """Where the words are, in panel pixels."""
        return self._sc(10), self._sc(36), self._wide - self._sc(10), self._sc(86) + self._taller

    def _words_width(self) -> int:
        """The same with and without the button and the scroll bar: nothing wraps anew."""
        return self._wide - self._sc(20) - self._sc(9) - self._sc(32)

    def _layout(self) -> TextLayout:
        text, width = self._headline()[1], self._words_width()
        old = self._words
        if old is None or old.text != text or old.width != width or old.line_h != self._use_look().measure("字")[1]:
            self._drop_pages()
            old = self._words = TextLayout(self._use_look(), text, width)
        return old

    def _drop_pages(self) -> None:
        for page in self._pages.values():
            page.dispose()
        self._pages = {}
        self._words = None

    def _words_height(self) -> int:
        return self._layout().height

    def _words_shown(self) -> int:
        """The height of the words that show at once: whole lines."""
        one = self._layout().line_h
        return max(2, (2 * one + self._taller) // one) * one

    def _overflow(self) -> int:
        return max(0, self._words_height() - self._words_shown()) if self._text else 0

    def _scroll_to(self, y: int) -> bool:
        y = max(0, min(self._overflow(), y))
        changed, self._scroll = y != self._scroll, y
        return changed

    def _wheel(self, p: tuple[int, int], delta: int) -> None:
        at = self._button_at(p)
        if self._styled() and (self._tool or not at or at.startswith("in:")):
            if self._drag is None and self._typing is None and self._entry is None:
                self._turned += delta  # a touchpad sends parts of a notch
                notches = int(self._turned / 120)
                self._turned -= notches * 120
                for _ in range(abs(notches)):
                    self._step_size(1 if notches > 0 else -1)
            return
        if self._tool or not at or at.startswith("in:") or not delta:
            return
        if self._answer is not None and _inside(self._answer_field(), (p[0] - self._panel_at[0], p[1] - self._panel_at[1])):
            by = 3 * self._use_look().measure("字")[1]
            if self._answer.scroll_to(self._answer.scroll - (by if delta > 0 else -by), self._answer_overflow()):
                self._draw_panel()
            return
        step = self._layout().line_h * (3 if self._unfolded else 1)
        if self._scroll_to(self._scroll - (step if delta > 0 else -step)):
            self._draw_panel()

    def _words_page(self, selected: bool = False) -> _Surface:
        """All the words on a surface of their own, drawn once (and once more as they look
        selected): scrolling, selecting and the panel's motion only copy parts of it."""
        words, look = self._layout(), self._use_look()
        # While the panel is pulled wider or narrower, every step has other lines: only those
        # that show are drawn.
        need = min(words.height, WORDS_MAX_PX, self._scroll + self._words_shown())
        page = self._pages.get(selected)
        if page is not None and page.h < need:
            self._pages.pop(selected).dispose()
        if selected not in self._pages:
            pulled = self._drag is not None and self._drag[0] == "stretch"
            rgb = look.rgb
            ground = mix_rgb(rgb["elev"], rgb["accent"], 0.42) if selected else rgb["elev"]
            self._pages[selected] = words.page(look, rgb["text" if self._text else "muted"], ground, need if pulled else WORDS_MAX_PX)
        return self._pages[selected]

    def _words_origin(self) -> tuple[int, int]:
        """Where the first word that shows is, in panel pixels: always as far from the top as
        two lines are in the smallest panel, however tall it is and however few words."""
        field = self._field()
        spare = field[3] - field[1] - self._taller - 2 * self._layout().line_h
        return field[0] + self._sc(9), field[1] + max(0, spare // 2)

    # ...which are selected and copied like any text: drag, double click for a word, three
    # clicks for a line, Shift+click, Ctrl+A, Ctrl+C.

    def _on_words(self, p: tuple[int, int]) -> bool:
        if not self._text or self._tool or self._panel_at is None or self._button_at(p) != "panel":
            return False
        return _inside(self._field(), (p[0] - self._panel_at[0], p[1] - self._panel_at[1]))

    def _index_at(self, p: tuple[int, int]) -> int:
        assert self._panel_at is not None
        x, y = self._words_origin()
        return self._layout().index_at(
            p[0] - self._panel_at[0] - x,
            max(self._scroll, min(self._scroll + self._words_shown() - 1, p[1] - self._panel_at[1] - y + self._scroll)),
        )

    def _press_words(self, p: tuple[int, int], extend: bool) -> None:
        if self._answer is not None:
            self._answer.clear()
        words, at, now = self._layout(), self._index_at(p), _now()
        again = self._clicked is not None and now - self._clicked[0] <= _user32.GetDoubleClickTime() / 1000 and (
            abs(p[0] - self._clicked[1][0]) + abs(p[1] - self._clicked[1][1]) <= self._sc(5)
        )
        count = self._clicked[2] % 3 + 1 if again and self._clicked is not None else 1
        self._clicked = (now, p, count)
        if extend and self._selected is not None:
            start = (self._selected[0], self._selected[0])
        else:
            start = words.word_at(at) if count == 2 else words.paragraph_at(at) if count == 3 else (at, at)
        self._selecting = (*start, count)
        self._select(start[0], at if extend else start[1])

    def _drag_words(self, p: tuple[int, int]) -> None:
        """The selection grows by what it started with: characters, words or lines."""
        assert self._selecting is not None and self._panel_at is not None
        a, b, count = self._selecting
        at, words = self._index_at(p), self._layout()
        s, e = words.word_at(at) if count == 2 else words.paragraph_at(at) if count == 3 else (at, at)
        self._select(*((b, s) if s < a else (a, max(b, e))))
        # Held past the top or bottom: the words go on scrolling (_panel_moving).
        y, field = p[1] - self._panel_at[1], self._field()
        self._pull = min(0, y - field[1]) or max(0, y - field[3])
        self._pull_at = p
        if self._pull:
            self._pump.start()

    def _select(self, a: int, b: int) -> None:
        """From a to b (b may be before a: Shift+click goes on from a)."""
        new = (a, b) if a != b else None
        if new != self._selected or self._copied:
            self._selected, self._copied = new, ""
            self._draw_panel()

    def _selection(self) -> str:
        return self._text[min(self._selected):max(self._selected)] if self._selected else ""

    def _copy_selection(self) -> None:
        """The panel stays: another part may be wanted."""
        done = set_clipboard_text(self._selection())
        self._copied = f"已複製 {count_chars(self._selection()):,} 字元" if done else "沒有複製成功，請再試一次"
        log.info("screen capture: %d selected chars copied (%s)", len(self._selection()), "ok" if done else "failed")
        self._draw_panel()

    def _offered(self, name: str) -> bool:
        """Whether a button or key does something now. The button that unfolds the words is there
        only when there are more of them, 遮住 when there is something to cover; their room is
        kept."""
        if name == "more":
            return self._unfolded or self._overflow() > 0
        if name in ("delete", "again"):
            return self._chosen is not None
        if name == "style":
            return self._subject() == "text"
        if name == "colour":
            return "line" in self._look_now()
        return bool(self._private) and self._text_ready() if name == "hide" else True

    def _headline(self) -> tuple[str, str]:
        """(what was boxed, the words)."""
        if self._text:
            settled = self._text_ready() and self._refining is None
            return f"框到 {count_chars(self._text):,} 字元" + ("" if settled else "，更新中"), self._text
        if not self._text_ready() or self._refining is not None:
            return "正在辨識文字", ""
        if self._no_ocr:
            return "無法標出文字", "Windows 沒有安裝文字辨識語言；翻譯和提問會直接把圖交給 AI。"
        return "沒有辨識到文字", "可以調整範圍，或直接用翻譯、提問讓 AI 看圖。"

    def _enabled(self, name: str) -> bool:
        if name == "undo":
            return self._marks.can_undo
        if name == "redo":
            return self._marks.can_redo
        if name.startswith("an:"):
            answer = self._answer
            return answer is not None and (not answer.running if name == "an:retry" else answer.usable)
        if name in ("speak", "copy"):
            return bool(self._text) or not self._text_ready() or self._refining is not None
        return True

    def _draw_panel(self) -> None:
        self._update_side()
        card, look = self._panel, self._look
        if card is None or look is None or self._panel_at is None:
            return
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore

        g, sc, rgb = card.face.graphics, self._sc, look.rgb
        strip = bool(self._tool)
        line = float(self._line)
        texts: list[tuple[Any, ...]] = []
        now = _now()
        g.Clear(colour(rgb["bg"]))
        g.SmoothingMode = Drawing2D.SmoothingMode.AntiAlias

        pad, right = sc(10), card.w - sc(10)
        title, words = self._headline()
        # What can be done, or was: what a button does is said beside it (_show_tip).
        if self._stretch_edge:
            hint = STRETCH_HINT
        elif self._selected:
            hint = self._copied or f"已選 {count_chars(self._selection()):,} 字元　Ctrl+C 複製"
        else:
            hint = self._note or (
                "等文字辨識完成" if self._waiting_for else "朗讀中" if self._speaking is not None
                else MARKS_HINT if self._marks.done else REST_HINT
            )
        shown = self._words_shown() if not strip else 0
        if not strip:
            texts.append(("label", title, pad + sc(2), sc(6), card.w // 2, sc(32), rgb["text"], DT_LABEL, None))
            texts.append((
                "label", hint, sc(HINT_X), sc(6), right - sc(32), sc(32), rgb["muted"],
                DT_LABEL | DT_RIGHT | DT_END_ELLIPSIS, None,
            ))
            # The words in a box of their own, like the result card's.
            field = self._field()
            self._scroll = min(self._scroll, self._overflow())
            round_fill(g, field, sc(7), rgb["elev"], rgb["border"], line)
            if self._unfolded and self._overflow():
                track = field[1] + sc(32), field[3] - sc(6)
                room = track[1] - track[0]
                thumb = max(sc(18), room * shown // (shown + self._overflow()))
                y = track[0] + (room - thumb) * self._scroll // self._overflow()
                round_fill(
                    g, (field[2] - sc(18), y, field[2] - sc(14), y + thumb), sc(2), mix_rgb(rgb["border"], rgb["muted"], 0.5),
                )
        answer = self._answer if not strip else None
        rule = mix_rgb(rgb["bg"], rgb["border"], 0.7)
        for y in {self._row(133), self._row(133, tools=True)}:
            round_fill(g, (pad, y, right, y + self._line), 0.5, rule)
        if answer is not None:
            first = next(r for r, name in self._buttons if name == "an:speak")
            answer.draw(
                g, texts, look, self._answer_field(), (pad + sc(2), first[1], first[0] - sc(6), first[3]),
                self._answer_width(), sc, line, now, self._motion == "full",
            )
        places = {name: r for r, name in self._buttons}
        for before, after in (("spotlight", "undo"), ("redo", "save")):  # between the groups of a row
            l, t, _r, b = places[after]  # beside the group on the right, however wide the panel is
            x = max((places[before][2] + l) // 2, l - sc(4))
            round_fill(g, (x, t + sc(6), x + self._line, b - sc(6)), 0.5, rgb["border"])

        spot = self._highlight(self._hover_box, self._hover, now)
        chosen = self._highlight(self._tool_box, self._tool_shown, now)
        if chosen is not None:
            round_fill(g, chosen, sc(7), rgb["accent_bg"])
        row = QUESTIONS if self._asking else ACTIONS
        actions = {a[0]: a for a in row}
        for r, name in self._buttons:
            if (name in actions and name != row[0][0]) or (name == "hide" and self._offered("hide")) or name == "image":
                stops = name == "speak" and self._is_speaking("words")
                round_fill(g, r, sc(7), rgb["accent_bg" if stops else "bg"], rgb["accent" if stops else "border"], line)
        if spot is not None:
            on_chip = self._hover in actions or self._hover in ("hide", "image")
            round_fill(g, spot, sc(7), rgb["accent_bg" if on_chip else "hover"], rgb["accent"] if on_chip else None, line)

        for r, name in self._buttons:
            if not self._offered(name):
                continue
            on = self._enabled(name)
            lit = self._lit(r, spot) if on else 0.0
            ink = mix_rgb(rgb["text"], rgb["accent"], lit) if on else rgb["border"]
            if name in actions:
                self._draw_chip(g, texts, r, actions[name], name == row[0][0], on, lit, now)
            elif name == "close":
                texts.append(("close", "×", *r, mix_rgb(rgb["muted"], rgb["text"], lit), DT_LABEL_CENTER, None))
            elif name == "more":
                glyph = ICON_GLYPHS["collapse" if self._unfolded else "expand"]
                texts.append(("icon", glyph, *r, mix_rgb(rgb["muted"], rgb["text"], lit), DT_LABEL_CENTER, None))
            elif name == "image":
                self._draw_chip(g, texts, r, IMAGE_CHIP, False, on, lit, now)
            elif name == "hide":
                self._draw_hide(g, texts, r, lit)
            elif name.startswith("an:"):
                if answer is not None:
                    tone = mix_rgb(rgb["muted"], rgb["text"], lit) if on else mix_rgb(rgb["bg"], rgb["muted"], 0.5)
                    capture_answer.draw_button(texts, name, r, tone, answer, self._is_speaking("answer"), look.measure, sc)
            elif name == "number":
                self._draw_tool_icon(g, r, name, rgb["accent" if name == self._tool else "muted"])
                texts.append(("num", "1", *r, rgb["accent" if name == self._tool else "muted"], DT_LABEL_CENTER, None))
            elif name == "text":
                texts.append(("label", "文", *r, rgb["accent"] if name == self._tool else rgb["muted"], DT_LABEL_CENTER, None))
            elif name == "marker":
                texts.append(("tool", "\ue7e6", *r, rgb["accent" if name == self._tool else "muted"], DT_LABEL_CENTER, None))
            elif name in TOOLS or name == "select":
                self._draw_tool_icon(g, r, name, rgb["accent" if name == self._tool_shown else "muted"])
            else:
                texts.append(("tool", TOOL_GLYPHS[name], *r, mix_rgb(rgb["muted"], rgb["text"], lit) if on else ink, DT_LABEL_CENTER, None))
        look.text(g, texts)
        if words and not strip:
            card.face.flush()
            x, y = self._words_origin()
            page = self._words_page()
            _gdi32.BitBlt(
                card.face.hdc, x, y, page.w, min(shown, page.h - self._scroll), page.hdc, 0, self._scroll, SRCCOPY,
            )
            if self._selected:
                page = self._words_page(selected=True)
                for l, t, r, b in self._layout().rects(min(self._selected), max(self._selected)):
                    t, b = max(t, self._scroll), min(b, self._scroll + shown, page.h)
                    if t < b:
                        _gdi32.BitBlt(card.face.hdc, x + l, y + t - self._scroll, r - l, b - t, page.hdc, l, t, SRCCOPY)
        if answer is not None:
            card.face.flush()
            for page, x, y, w, h, l, t in answer.parts(look, self._answer_field(), self._answer_width(), sc):
                _gdi32.BitBlt(card.face.hdc, x, y, w, h, page.hdc, l, t, SRCCOPY)
        card.compose(moving=bool(self._panel_t0) or self._ghost is not None)
        self._invalidate(card.room(*self._panel_at))

    def _mark_hint(self) -> str:
        """What can be done now with the tool or the chosen mark."""
        if self._typing is not None and self._typing.note:
            return NOTE_HINT
        mark = self._chosen
        if mark is None:
            return TOOL_HINT_ON.get(self._tool, "")
        if mark.kind == "text":
            return TEXT_HINT
        if mark.handles():
            return GRIP_HINT
        return NUMBER_HINT if mark.kind == "number" else CHOSEN_HINT

    def _highlight(self, held: Any, name: str, now: float) -> tuple[float, float, float, float] | None:
        """Where a gliding highlight is now, squeezed while its button is pressed."""
        target = self._button_rect(name)
        if held is None or target is None or not self._enabled(name):
            return None
        x, y, w, h = held[0].value(now), held[1].value(now), held[2].value(now), target[3] - target[1]
        k = self._squeeze(name, now)
        return x + w * (1 - k) / 2, y + h * (1 - k) / 2, x + w * (1 + k) / 2, y + h * (1 + k) / 2

    def _squeeze(self, name: str, now: float) -> float:
        if self._press_at0 is None or self._press_at0[0] != name:
            return 1.0
        return press_scale(now - self._press_at0[1], PRESS_SCALE)

    @staticmethod
    def _lit(r: Rect, spot: tuple[float, float, float, float] | None) -> float:
        """How much of a button the highlight covers: its ink turns as the light arrives."""
        if spot is None or spot[1] > r[3] or spot[3] < r[1]:
            return 0.0
        return max(0.0, min(1.0, (min(r[2], spot[2]) - max(r[0], spot[0])) / max(1, r[2] - r[0])))

    def _draw_chip(
        self, g: Any, texts: list[tuple[Any, ...]], r: Rect, action: tuple[str, str, str], primary: bool,
        on: bool, lit: float, now: float,
    ) -> None:
        """An action: icon and words, in the toolbar's colours. Its key is in its hint."""
        sc, look = self._sc, self._look
        assert look is not None
        rgb, k = look.rgb, self._squeeze(action[0], now)
        stops = action[0] == "speak" and self._is_speaking("words")  # as wide as 朗讀
        if primary:
            fill = mix_rgb(rgb["accent"], rgb["accent_hover"], lit)
            mx, my = (r[2] - r[0]) * (1 - k) / 2, (r[3] - r[1]) * (1 - k) / 2
            round_fill(g, (r[0] + mx, r[1] + my, r[2] - mx, r[3] - my), sc(7), fill)
            ink = icon = rgb["accent_fg"]
        else:
            ink = mix_rgb(rgb["text"], rgb["accent"], lit) if on else mix_rgb(rgb["bg"], rgb["muted"], 0.5)
            icon = mix_rgb(rgb["muted"], rgb["accent"], lit) if on else ink
            if stops:
                ink = icon = rgb["accent"]
        x = r[0] + sc(9)
        if not self._asking or action is IMAGE_CHIP:
            texts.append(("icon", ICON_GLYPHS["stop"] if stops else action_glyph(action[2], look.fluent), x, r[1], x + sc(13), r[3], icon, DT_LABEL_CENTER, None))
            x += sc(13) + sc(6)
        texts.append(("label", "停止" if stops else action[1], x, r[1], r[2], r[3], ink, DT_LABEL, None))

    def _draw_hide(self, g: Any, texts: list[tuple[Any, ...]], r: Rect, lit: float) -> None:
        """遮住 N 處個資, with the colour its finds have on the picture."""
        assert self._look is not None
        rgb = self._look.rgb
        ink = mix_rgb(rgb["warning"], rgb["accent"], lit)
        texts.append(("label", f"遮住 {len(self._private)} 處個資", *r, ink, DT_LABEL_CENTER, None))

    def _draw_tool_icon(self, g: Any, r: Rect, name: str, ink: tuple[int, int, int]) -> None:
        import System.Drawing as Drawing  # type: ignore

        u = self._scale
        cx, cy = (r[0] + r[2]) / 2.0, (r[1] + r[3]) / 2.0
        if name == "mosaic":
            t = 4.0 * u
            brush = Drawing.SolidBrush(colour(ink))
            for row in range(3):
                for col in range(3):
                    if (row + col) % 2 == 0:
                        g.FillRectangle(brush, float(cx + (col - 1.5) * t), float(cy + (row - 1.5) * t), float(t), float(t))
            brush.Dispose()
            return
        pen = make_pen("#%02X%02X%02X" % ink, max(1.0, 1.35 * u))
        if name == "spotlight":  # a bright part, with the rest shaded
            brush = Drawing.SolidBrush(Drawing.Color.FromArgb(110, *ink))
            for l, t, r, b in ((-8, -7, 8, -3), (-8, 3, 8, 7), (-8, -3, -4, 3), (4, -3, 8, 3)):
                g.FillRectangle(brush, float(cx + l * u), float(cy + t * u), float((r - l) * u), float((b - t) * u))
            brush.Dispose()
            g.DrawRectangle(pen, float(cx - 4 * u), float(cy - 3 * u), float(8 * u), float(6 * u))
        elif name == "select":  # a pointer
            tip = ((-6, -6), (-1.2, 7), (1, 1), (7, -1.2))
            for (ax, ay), (bx, by) in zip(tip, tip[1:] + tip[:1]):
                g.DrawLine(pen, float(cx + ax * u), float(cy + ay * u), float(cx + bx * u), float(cy + by * u))
        elif name == "number":
            g.DrawEllipse(pen, float(cx - 8 * u - 0.5), float(cy - 8 * u - 0.5), float(16 * u), float(16 * u))
        elif name == "rect":
            g.DrawRectangle(pen, float(cx - 6 * u), float(cy - 5 * u), float(12 * u), float(10 * u))
        elif name == "arrow":
            g.DrawLine(pen, float(cx - 5 * u), float(cy + 5 * u), float(cx + 5 * u), float(cy - 5 * u))
            g.DrawLine(pen, float(cx - 1 * u), float(cy - 5 * u), float(cx + 5 * u), float(cy - 5 * u))
            g.DrawLine(pen, float(cx + 5 * u), float(cy + 1 * u), float(cx + 5 * u), float(cy - 5 * u))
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

    def _cut_beside(self, surf: _Surface | None, form: Any, r: Rect) -> Image.Image | None:
        """_cut on a worker thread, in pieces: on the UI thread a large box took 20 ms, and
        in one piece it would hold the GIL as long. None once the picker has closed."""
        from PIL import Image

        picture = Image.new("RGB", (r[2] - r[0], r[3] - r[1]))
        for top in range(r[1], r[3], CUT_ROWS):
            with self._cutting:
                if self._form is not form or surf is None:
                    return None
                piece = self._cut(surf, (r[0], top, r[2], min(r[3], top + CUT_ROWS)))
            picture.paste(piece, (0, top - r[1]))
            time.sleep(0)
        return picture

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
        """Close and hand over what was chosen."""
        if not self._enabled(action):
            return
        if action == "copy" and self._selected:
            self._copy_selection()
            return
        if action == "copy" and not self._settled():
            self._wait_for("copy")
            return
        self._end_typed()
        box = self._box
        assert box is not None
        left, top = self._screen[:2]
        picked = Picked(
            (box[0] + left, box[1] + top, box[2] + left, box[3] + top),
            self._cut(self._shown, box), action, self._text, path,
        )
        if self._answer is not None:
            picked.about = self._answer.action
            picked.answer = self._answer.text if action == "continue" else self._answer.chosen()
        if self._panel_at is not None and self._panel is not None:
            x, y = self._panel_at
            picked.spot = (x + left, y - self._cut_off + top, x + left + self._panel.w, y + top + self._panel.h)
            picked.above = self._dragged_to is None and y + self._panel.h <= box[1]
        on_pick = self._on_pick
        log.info(
            "screen capture: %s %dx%d (marks=%d chars=%d)",
            action, picked.picture.width, picked.picture.height, len(self._marks.done), len(self._text),
        )
        self._go(lambda: on_pick(picked) if on_pick is not None else None)

    def _end_typed(self) -> None:
        if self._typing is not None:
            self._end_typing(keep=True)
        self._end_entry(keep=False)

    # ---- UI thread: what the panel stays open for ------------------------------------

    def _settled(self) -> bool:
        """The words are read, also by 加強文字辨識."""
        return self._text_ready() and self._refining is None

    def _wait_for(self, action: str) -> None:
        """朗讀 or 複製文字 goes on by itself once the words are there; again, it does not."""
        self._waiting_for = "" if self._waiting_for == action else action
        self._draw_panel()

    def _words_settled(self) -> None:
        if not self._waiting_for or not self._settled() or self._leave is not None:
            return
        action, self._waiting_for = self._waiting_for, ""
        if self._text:
            self._command(action)
        else:
            self._draw_panel()

    def _is_speaking(self, what: str) -> bool:
        return self._speaking is not None and self._speaking[0] == what

    def _speak(self, what: str = "words") -> None:
        """Read the words (the selected ones) or the answer aloud, or stop."""
        if self._is_speaking(what):
            self._stop_speech()
            self._draw_panel()
            return
        if not self._enabled("speak" if what == "words" else "an:speak") or self._desk is None:
            return
        if what == "words" and not self._selected and not self._settled():
            self._wait_for("speak")
            return
        text = self._answer.chosen() if what == "answer" and self._answer is not None else self._selection() or self._text
        clip = self._speaking = [what]  # a new one each time: compared by identity
        self._waiting_for = self._note = ""

        def _ended(error: str | None) -> None:
            if self._speaking is not clip:
                return
            self._speaking = None
            self._note = "朗讀失敗，請再試一次" if error else ""
            self._draw_panel()

        self._desk.speak(text, lambda error: self._post(lambda: _ended(error)))
        self._draw_panel()

    def _stop_speech(self) -> None:
        if self._speaking is not None:
            self._speaking = None
            if self._desk is not None:
                self._desk.stop_speech()

    def _ask(self, action: str) -> None:
        """Send the picture to the model; what it says comes under the actions."""
        desk, box = self._desk, self._box
        if desk is None or box is None or (self._answer is not None and self._answer.running and self._answer.action == action):
            return
        self._end_typed()
        self._drop_answer(replaced=True)
        self._set_tool("")  # the strip has no room for it
        self._asking = action != "translate"
        self._waiting_for = self._note = ""
        answer = self._answer = Answer(action, self._text)
        answer.since = _now()
        answer.wants_more(self._use_look(), self._answer_width())
        picture = self._cut(self._shown, box)
        log.info(
            "screen capture: %s %dx%d (marks=%d chars=%d)",
            action, picture.width, picture.height, len(self._marks.done), len(self._text),
        )
        self._put_panel()
        self._hover_at(self._pointer_at)
        self._pump.start()
        hidden = self._marks.hidden()
        latest: list[tuple[str, str, str, float | None]] = []
        lock = threading.Lock()

        def _show(text: str, original: str, error: str, elapsed: float | None) -> None:
            with lock:
                waiting = bool(latest)
                latest[:] = [(text, original, error, elapsed)]
            if not waiting:  # one render at a time, of the newest text
                self._post(_render)

        def _render() -> None:
            with lock:
                text, original, error, elapsed = latest.pop()
            if self._answer is not answer or self._leave is not None:
                return
            answer.put(text, error, elapsed)
            if original and not self._selected and self._selecting is None and hidden == self._marks.hidden():
                self._original = original, hidden
                self._mark_words()
            self._fit_answer()
            self._draw_panel()

        desk.answer(action, picture, _show)

    def _drop_answer(self, replaced: bool = False) -> None:
        """`replaced`: the next question ends the run itself."""
        answer, self._answer = self._answer, None
        if answer is None:
            return
        if self._is_speaking("answer"):
            self._stop_speech()
        if answer.running and not replaced and self._desk is not None:
            self._desk.cancel()
        answer.dispose()

    def _answer_command(self, name: str) -> None:
        answer = self._answer
        if answer is None or not self._enabled(name):
            return
        if name == "an:speak":
            self._speak("answer")
        elif name == "an:copy":
            answer.copied = set_clipboard_text(answer.chosen())
            self._note = "" if answer.copied else "沒有複製成功，請再試一次"
            log.info("screen capture: answer copied (%s)", "ok" if answer.copied else "failed")
            self._draw_panel()
        elif name == "an:retry":
            self._ask(answer.action)
        else:
            self._finish(name.removeprefix("an:"))

    def _fit_answer(self) -> None:
        """Make the panel larger for the lines that have come, unless the user is in the
        middle of something the panel's going and coming back would end."""
        answer = self._answer
        if (
            answer is None or self._panel_at is None or self._tool or self._drag is not None or self._pressed
            or self._selecting is not None or answer.selecting is not None or self._entry is not None
        ):
            return
        if answer.wants_more(self._use_look(), self._answer_width()):
            self._put_panel()
            self._hover_at(self._pointer_at)

    def _answer_field(self) -> Rect:
        """Where the answer's words are, in panel pixels."""
        return self._sc(10), self._row(168), self._wide - self._sc(10), self._row(125, tools=True)

    def _answer_wants(self) -> int:
        """How much taller the panel is to be for the answer, in pixels."""
        return self._answer.height(self._use_look(), self._sc) if self._answer is not None else 0

    def _answer_width(self) -> int:
        return self._wide - self._sc(20) - self._sc(9) - self._sc(18)

    def _answer_overflow(self) -> int:
        if self._answer is None:
            return 0
        return self._answer.overflow(self._use_look(), self._answer_field(), self._answer_width(), self._sc)

    def _on_answer(self, p: tuple[int, int]) -> bool:
        if self._answer is None or not self._answer.text or self._tool or self._panel_at is None or self._button_at(p) != "panel":
            return False
        return _inside(self._answer_field(), (p[0] - self._panel_at[0], p[1] - self._panel_at[1]))

    def _in_answer(self, p: tuple[int, int]) -> tuple[int, int]:
        """`p` from the top left of the answer's first line that shows."""
        assert self._panel_at is not None
        l, t, _r, _b = self._answer_field()
        return p[0] - self._panel_at[0] - l - self._sc(9), p[1] - self._panel_at[1] - t - self._sc(8)

    def _press_answer(self, p: tuple[int, int], extend: bool) -> None:
        assert self._answer is not None
        self._select(0, 0)
        self._answer.layout(self._use_look(), self._answer_width())
        self._answer.press(self._in_answer(p), extend, _now(), _user32.GetDoubleClickTime() / 1000, self._sc(5))
        self._draw_panel()

    def _drag_answer(self, p: tuple[int, int]) -> None:
        assert self._answer is not None
        self._answer.drag(self._in_answer(p), self._use_look(), self._answer_field(), self._answer_overflow(), self._sc)
        self._draw_panel()

    def _end_work(self) -> None:
        """The panel goes: nothing goes on that it was open for."""
        self._stop_speech()
        self._drop_answer()

    def _go(self, then: Callable[[], None] | None) -> None:
        """Leave: `then` runs at once, on a worker thread, while the picker fades out
        (motion off: once it is gone)."""
        self._end_work()
        form = self._form
        if self._motion == "off" or form is None:
            self._close(then)
            return
        if self._typing is not None:
            self._end_typing(keep=False)
        self._end_entry(keep=False)
        self._tip.drop()
        self._leave = (_now(), float(form.Opacity))
        self._open_t0 = 0.0
        # Clicks already go to what is under it.
        hwnd = int(form.Handle.ToInt64())
        _user32.SetWindowLongW(hwnd, GWL_EXSTYLE, _user32.GetWindowLongW(hwnd, GWL_EXSTYLE) | WS_EX_TRANSPARENT)
        self._pump.stop()  # a frame thread that is just ending would not start again
        self._pump.start()
        if then is not None:
            threading.Thread(target=then, daemon=True, name="ScreenCapture").start()

    def _keep_styles(self) -> None:
        """On the disk for the next start, when something was changed."""
        now = capture_style.clean(self._styles)
        if self._style_file is not None and now != self._kept_styles:
            self._kept_styles = now
            capture_style.save(self._style_file, now)

    def _close(self, then: Callable[[], None] | None) -> None:
        """Take the picker down, free the pictures, then run `then` on a worker thread."""
        self._end_work()
        form, self._form = self._form, None
        self._pump.stop()
        self._tip.dispose()
        surfaces = (
            self._bright, self._shown, self._undimmed, self._dim, self._hint, self._panel, *self._sides.values(), self._ghost and self._ghost[0],
            self._spare, self._light, self._look, *self._pages.values(),
        )
        self._bright = self._shown = self._undimmed = self._dim = self._hint = self._panel = self._light = self._look = None
        self._sides = {}
        self._painter.dispose()
        self._reset()
        self._on_pick = self._on_cancel = self._desk = None
        if form is not None:
            try:
                form.Hide()
                form.Dispose()
                _keep_paint_buffer(None)
            except Exception:
                log.exception("screen capture: closing the picker failed")
        self._handlers = ()
        with self._cutting:  # self._form is None by now: no worker starts another piece
            for surf in surfaces:
                if surf is not None:
                    surf.dispose()
        if form is None:
            return

        def _after() -> None:
            if then is not None:
                then()
            self._keep_styles()
            free_memory()

        threading.Thread(target=_after, daemon=True, name="ScreenCapture").start()
