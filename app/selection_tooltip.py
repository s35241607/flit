from __future__ import annotations

import ctypes
import functools
import logging
import math
import threading
import time
from ctypes import wintypes
from typing import Any, Callable

from hotkey import (
    HWND_TOPMOST,
    SWP_NOACTIVATE,
    SWP_NOMOVE,
    SWP_NOSIZE,
    SWP_NOZORDER,
    SWP_SHOWWINDOW,
    apply_window_chrome,
    begin_caption_drag,
    clear_autohide_taskbars,
    force_foreground,
    get_cursor_point,
    get_foreground_info,
    get_monitor_dpi,
    get_window_monitor_rects,
)
from hotkey import kernel32 as _kernel32
from hotkey import user32 as _user32
from quick_answer import QuickAnswer
from screen_text import count_chars
from text_diff import TextDiff, lay_out
from word_card import WordCard, is_chinese

log = logging.getLogger("flit")

# hotkey.py's private user32 / kernel32 (its declarations hold here too) and a private gdi32:
# never mutate the shared ctypes.windll ones pywebview uses.
_gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
_msimg32 = ctypes.WinDLL("msimg32", use_last_error=True)
_uxtheme = ctypes.WinDLL("uxtheme")
_uxtheme.SetWindowTheme.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
_uxtheme.SetWindowTheme.restype = ctypes.c_long
try:
    _dwmapi: Any = ctypes.WinDLL("dwmapi")
    _dwmapi.DwmFlush.argtypes = []
    _dwmapi.DwmFlush.restype = ctypes.c_long
except OSError:  # pragma: no cover - dwmapi ships with every supported Windows
    _dwmapi = None


class _BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte),
        ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte),
        ("AlphaFormat", ctypes.c_ubyte),
    ]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


class _WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", ctypes.c_void_p),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


_user32.GetSystemMetricsForDpi.argtypes = [ctypes.c_int, wintypes.UINT]
_user32.GetSystemMetricsForDpi.restype = ctypes.c_int
_SM_CXVSCROLL = 2


def _vscroll_width(dpi: int) -> int:
    """Width of a vertical scroll bar drawn at `dpi`. A text box on a per-monitor aware
    window draws it at its monitor's DPI; SystemInformation answers for the system DPI,
    so the snapshot taken for a morph wrapped at another width than the box."""
    try:
        width = int(_user32.GetSystemMetricsForDpi(_SM_CXVSCROLL, int(dpi)))
        if width > 0:
            return width
    except (AttributeError, OSError):
        pass
    return round(17 * dpi / 96)


_user32.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT]
_user32.SystemParametersInfoW.restype = wintypes.BOOL
_user32.DrawTextW.argtypes = [wintypes.HDC, wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(wintypes.RECT), wintypes.UINT]
_user32.DrawTextW.restype = ctypes.c_int
_user32.UpdateLayeredWindow.argtypes = [
    wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT), ctypes.POINTER(wintypes.SIZE),
    wintypes.HDC, ctypes.POINTER(wintypes.POINT), wintypes.COLORREF, ctypes.POINTER(_BLENDFUNCTION), wintypes.DWORD,
]
_user32.UpdateLayeredWindow.restype = wintypes.BOOL
_user32.RegisterClassExW.argtypes = [ctypes.POINTER(_WNDCLASSEXW)]
_user32.RegisterClassExW.restype = wintypes.ATOM
_user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
_user32.CreateWindowExW.restype = wintypes.HWND
_user32.DestroyWindow.argtypes = [wintypes.HWND]
_user32.DestroyWindow.restype = wintypes.BOOL
_user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_user32.DefWindowProcW.restype = ctypes.c_ssize_t
_kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
_kernel32.GetModuleHandleW.restype = wintypes.HMODULE
_gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
_gdi32.SelectObject.restype = wintypes.HGDIOBJ
_gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
_gdi32.DeleteObject.restype = wintypes.BOOL
_gdi32.SetTextColor.argtypes = [wintypes.HDC, wintypes.COLORREF]
_gdi32.SetTextColor.restype = wintypes.COLORREF
_gdi32.SetBkMode.argtypes = [wintypes.HDC, ctypes.c_int]
_gdi32.SetBkMode.restype = ctypes.c_int
_gdi32.SaveDC.argtypes = [wintypes.HDC]
_gdi32.SaveDC.restype = ctypes.c_int
_gdi32.RestoreDC.argtypes = [wintypes.HDC, ctypes.c_int]
_gdi32.RestoreDC.restype = wintypes.BOOL
_gdi32.IntersectClipRect.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
_gdi32.IntersectClipRect.restype = ctypes.c_int
_gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
_gdi32.CreateCompatibleDC.restype = wintypes.HDC
_gdi32.DeleteDC.argtypes = [wintypes.HDC]
_gdi32.DeleteDC.restype = wintypes.BOOL


class _LOGFONTW(ctypes.Structure):
    _fields_ = [
        ("lfHeight", wintypes.LONG), ("lfWidth", wintypes.LONG), ("lfEscapement", wintypes.LONG),
        ("lfOrientation", wintypes.LONG), ("lfWeight", wintypes.LONG), ("lfItalic", wintypes.BYTE),
        ("lfUnderline", wintypes.BYTE), ("lfStrikeOut", wintypes.BYTE), ("lfCharSet", wintypes.BYTE),
        ("lfOutPrecision", wintypes.BYTE), ("lfClipPrecision", wintypes.BYTE), ("lfQuality", wintypes.BYTE),
        ("lfPitchAndFamily", wintypes.BYTE), ("lfFaceName", wintypes.WCHAR * 32),
    ]


_FONTENUMPROCW = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, wintypes.LPARAM)
_gdi32.EnumFontFamiliesExW.argtypes = [
    wintypes.HDC, ctypes.POINTER(_LOGFONTW), _FONTENUMPROCW, wintypes.LPARAM, wintypes.DWORD,
]
_gdi32.EnumFontFamiliesExW.restype = ctypes.c_int
_user32.GetDC.argtypes = [wintypes.HWND]
_user32.GetDC.restype = wintypes.HDC
_user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
_user32.ReleaseDC.restype = ctypes.c_int
_DEFAULT_CHARSET = 1


def _font_installed(name: str) -> bool:
    """True when a font family of that name is installed. Asks GDI for that one family
    (~0.1 ms) instead of listing every installed family through GDI+'s
    InstalledFontCollection, which took 50 ms with 212 fonts on the first Alt+E and
    grows with the font count. GDI and GDI+ name the families alike (checked against
    the full list for every candidate the toolbar uses)."""
    if not name or len(name) >= 32:
        return False
    hdc = _user32.GetDC(None)
    if not hdc:
        return False
    found: list[int] = []
    try:
        lf = _LOGFONTW()
        lf.lfCharSet = _DEFAULT_CHARSET
        lf.lfFaceName = name
        proc = _FONTENUMPROCW(lambda _lf, _tm, _type, _lp: found.append(1) or 0)  # stop at the first
        _gdi32.EnumFontFamiliesExW(hdc, ctypes.byref(lf), proc, 0, 0)
    finally:
        _user32.ReleaseDC(None, hdc)
    return bool(found)
_gdi32.CreateDIBSection.argtypes = [
    wintypes.HDC, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
]
_gdi32.CreateDIBSection.restype = wintypes.HBITMAP
_gdi32.BitBlt.argtypes = [
    wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD,
]
_gdi32.BitBlt.restype = wintypes.BOOL
_gdi32.GdiFlush.argtypes = []
_gdi32.GdiFlush.restype = wintypes.BOOL
_msimg32.AlphaBlend.argtypes = [
    wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, _BLENDFUNCTION,
]
_msimg32.AlphaBlend.restype = wintypes.BOOL

SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
SPI_GETCLIENTAREAANIMATION = 0x1042
SWP_NOCOPYBITS = 0x0100
SWP_NOOWNERZORDER = 0x0200
SRCCOPY = 0x00CC0020
WS_POPUP = 0x80000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
ULW_ALPHA = 0x00000002
AC_SRC_ALPHA = 0x01
EM_SETMARGINS = 0x00D3
EM_GETLINECOUNT = 0x00BA
EM_LINEINDEX = 0x00BB
EC_LEFTMARGIN = 0x0001
EC_RIGHTMARGIN = 0x0002
ERROR_CLASS_ALREADY_EXISTS = 1410
GDI_TRANSPARENT = 1
DT_CENTER = 0x0001
DT_VCENTER = 0x0004
DT_WORDBREAK = 0x0010
DT_SINGLELINE = 0x0020
DT_CALCRECT = 0x0400
DT_NOPREFIX = 0x0800
DT_EDITCONTROL = 0x2000
DT_END_ELLIPSIS = 0x8000
DT_LABEL = DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX
DT_LABEL_CENTER = DT_LABEL | DT_CENTER
# Wrapped like the result TextBox (an EDIT control with zero margins, see _show_result).
DT_BODY = DT_WORDBREAK | DT_EDITCONTROL | DT_NOPREFIX
DT_NOCLIP = 0x0100
DT_RUN = DT_SINGLELINE | DT_NOPREFIX | DT_NOCLIP  # a piece of one line of the result text

# GDI text (gamma-corrected ClearType) renders Noto Sans TC Medium as crisp and
# full-bodied as Chromium WebView2 does. The first installed one is used.
LABEL_FONTS = ("Noto Sans TC Medium", "Noto Sans TC", "Microsoft JhengHei UI", "Segoe UI Variable Text", "Segoe UI")
MONO_FONTS = ("JetBrainsMono NF", "Cascadia Code", "Consolas")
ICON_FONTS = ("Segoe Fluent Icons", "Segoe MDL2 Assets")
# Segoe Fluent Icons / MDL2 glyphs for the result-mode action buttons (same icons
# as the Web UI's Lucide Copy / ClipboardPaste / Check).
ICON_GLYPHS = {
    "copy": "\ue8c8",
    "paste": "\ue77f",
    "check": "\ue73e",
    "retry": "\ue72c",
    "switch": "\ue8ab",
    "expand": "\ue70d",
    "collapse": "\ue70e",
    "continue": "\ue8a7",
    "warn": "\ue7ba",
    "enter": "\ue751",
    "speak": "\ue767",
    "stop": "\ue71a",
    "back": "\ue72b",
}
# A selection action's icon (its lucide name in settings, like the page's PresetIcon)
# drawn in Segoe Fluent Icons. Segoe MDL2 Assets (Windows 10) has no sparkle: a star there.
ACTION_GLYPHS = {
    "languages": "\ue8c1",
    "message-circle": "\ue8bd",
    "terminal": "\ue756",
    "pen-line": "\ue70f",
    "book-open": "\ue736",
    "brain": "\ue82f",
    "zap": "\ue945",
    "target": "\ue81d",
    "search": "\ue721",
    "sparkles": "\uf4a5",
    "code-2": "\ue943",
    "compass": "\ue707",
    "file-text": "\ue8a5",
    "feather": "\uee56",
    "globe": "\ue774",
    "wand-2": "\uf4a5",
    "volume-2": "\ue767",
    "copy": "\ue8c8",
}
MDL2_GLYPHS = {"\uf4a5": "\ue734"}
# Header / footer buttons drawn as ghost buttons (Web UI .act-btn.ghost).
GHOST_KINDS = (
    "copy", "paste", "retry", "switch", "orig", "continue", "speak", "speak_orig", "speak_slow", "back",
)
SPEECH_KINDS = ("speak", "speak_orig", "speak_slow", "speak_sel")
# Action-bar chips the gliding highlight moves between.
# What the wheel and the arrow keys move a comparison by, in lines.
WHEEL_LINES = 3
CHANGE_FILL = 0.16  # a change's ground: this much of its colour in the body's fill
CHANGE_HOVER = 0.30
MIN_CONTRAST = 4.5  # small text (DESIGN.md "Contrast")
GLIDE_KINDS = ("action", "speak_sel", "custom", "close")
SUCCESS_DARK = "#34D399"
SUCCESS_LIGHT = "#059669"
# A completion notice waiting on an approval (the page's --warning).
WARNING_DARK = "#FBBF24"
WARNING_LIGHT = "#B45309"
# The selection hotkey: a capture still running after this long puts up the reading
# pill, so the press shows at once; a faster one goes straight to the action bar.
READING_DELAY_S = 0.12
# A run without anything new for this long says so (the page's STALL_AFTER_MS).
STALL_HINT_S = 60.0
READING_TEXT = "讀取選取文字"
EMPTY_TEXT = "沒有選到文字"
# A completion notice (show_notice) stays this long, and this long again once the
# pointer has left it (it stays while the pointer is on it).
NOTICE_S = 6.0
NOTICE_HOLD_S = 2.0
# Windows 11 rounds a small window's corners by 8 px (at 96 dpi) and draws its border in
# the colour apply_window_chrome() sets; the afterimage copies both.
DWM_CORNER_DIP = 8.0
DWM_BORDER_DARK = (0x2A, 0x2A, 0x2C)
DWM_BORDER_LIGHT = (0xE0, 0xDC, 0xDE)

# Motion (DESIGN.md "Motion"): the toolbar follows the page's level (resolve_motion).
#   full    - it pops out of the selection (scale + rise on the spring), the action chips
#             rise in one after another, a highlight glides from chip to chip and squeezes
#             when pressed, a new view (busy pill, result card...) morphs the window to its
#             size while the old content fades out and the new one fades in, and on hiding
#             a stand-in shrinks back toward the selection;
#   reduced - fades only (window, hover colours, view changes, hiding);
#   off     - everything instant.
# Progress (breathing dot, shimmering busy text, the beam round the border, a waiting
# card's pulsing placeholder lines) runs at every level, like the page's spinners; the
# finish of a run (the ring filling, the circled check drawn in, the sheen) is full
# motion only, and so are streamed words settling out of a faint accent tint (ink).
# Frames come from _FramePump only while something moves.
SPRING = (380.0, 27.0)  # stiffness, damping (unit mass): the page's --spring, ~5% past the target
GLIDE = (520.0, 38.0)  # --glide: a highlight moving between chips, ~1% past
BOUNCY = (560.0, 24.0)  # --bouncy: a pressed key springing back, ~16% past
SPRING_S = 0.41  # until --spring has settled (--dur-spring)
BOUNCY_S = 0.51
# The window's own edges (opening, a change of view, the card growing as words stream
# in) move on a softer spring that does not overshoot: a window edge bouncing past its
# place reads as a jolt, unlike a chip.
MORPH = (320.0, 35.0)
MORPH_S = 0.42
EASE_IN = (0.42, 0.0, 1.0, 1.0)
EASE_OUT = (0.0, 0.0, 0.58, 1.0)
FADE_S = 0.15  # window fade-in
CARD_ROOM_DIP = 260  # the height a result card is given before it scrolls, at least
RESULT_W_DIP = 480.0  # the result card: one width, so nothing on it moves sideways
POP_SCALE = 0.9  # the window starts at this size...
POP_RISE_DIP = 8.0  # ...this far toward the selection...
POP_ORIGIN_DIP = 10.0  # ...scaling around a point this far beyond its edge, at the selection
HOVER_S = 0.12  # hover colour fade (--dur-fast)
HL_FADE_S = 0.12  # the highlight fading in / out
CHIP_S = SPRING_S  # one chip rising in, on the spring (SelectionActionBar.vue selChipIn)
CHIP_LEAD_S = 0.06  # before the first chip
CHIP_STAGGER_S = 0.024  # between two chips
CHIP_RISE_DIP = 4.0
PRESS_IN_S = 0.08  # a pressed chip squeezes in...
PRESS_HOLD_S = 0.12  # ...stays pressed until here, then springs back (--bouncy)
PRESS_SCALE = 0.93  # highlight / ghost button
PRESS_BADGE_SCALE = 0.82  # key badge
PRESS_S = PRESS_HOLD_S + BOUNCY_S
XFADE_OUT_S = 0.12  # the old view fades out (ease-in)...
XFADE_IN_DELAY_S = 0.05  # ...the new one fades in after this, overlapping it (ease-out)...
XFADE_IN_S = 0.22
VIEW_IN_DELAY_S = 0.06  # ...rising the last few px on the spring
VIEW_IN_RISE_DIP = 3.0
VIEW_IN_SCALE = 0.97  # ...from slightly smaller (full)
XFADE_S = max(XFADE_IN_DELAY_S + XFADE_IN_S, VIEW_IN_DELAY_S + MORPH_S)
# A button's hint (DESIGN.md "Hints"; the page's utils/tooltip.ts has the same times).
HINT_DELAY_S = 0.3  # after the pointer settles on a button...
HINT_WARM_S = 0.4  # ...at once when the last hint closed less than this ago
HINT_FADE_S = 0.12
HINT_GAP_DIP = 8.0  # button to bubble
HINT_MARGIN_DIP = 6.0  # kept from the screen's edges
HINT_TEXT_DIP = 340.0  # one line: the shipped descriptions fit
HINT_CORNER_DIP = 7.0
EXIT_S = 0.18  # the afterimage fades out (ease-in)...
EXIT_SCALE = 0.94  # ...shrinking to this toward the selection (full)
SHIMMER_PERIOD_S = 1.6  # busy text: a light sweeps across it
SHIMMER_SPAN = 2.0  # one band of light (muted -> peak -> muted) is this many text widths wide
# Border beam: while a run is in flight a fine line of accent light runs round the
# window's rounded edge. It swells out of the border and sinks back into it at both ends
# (a long tail, a short soft nose): no glow, no white head, no blunt end.
BEAM_PERIOD_S = 2.6  # one lap
BEAM_LEN = 0.42  # tail to nose, of the perimeter
BEAM_PEAK_U = 0.80  # full accent here, fading to nothing at both ends
BEAM_DIP = 1.5  # line width
BEAM_STEP_DIP = 8.0  # one stroke of the gradient; short enough that no step shows
BEAM_STEPS_MAX = 56
# A finished run (full motion): the head races on until the ring is full, then the ring
# fades while a sheen crosses the card once; reduced motion fades the beam out only.
BEAM_FILL_S = 0.42
BEAM_FADE_S = 0.45
BEAM_FADE_REDUCED_S = 0.20
DONE_FULL_S = BEAM_FILL_S + BEAM_FADE_S
SHEEN_DELAY_S = 0.12
SHEEN_S = 0.70
SHEEN_SPAN = 0.45  # band width, of the card's width
SHEEN_FROM, SHEEN_TO = -1.1, 2.6  # band's left edge, in band widths (translateX -110% -> 260%)
SHEEN_EASE = (0.42, 0.0, 0.58, 1.0)
SHEEN_PEAK = 0.14  # the head colour's strength in the band's middle
# A result card waiting for its first words shows placeholder lines, about as many as
# the selected text would fill, pulsing like the page's skeletons.
SKELETON_FULL = 0.92
SKELETON_LAST = 0.64
SKELETON_MIN = 0.30
SKELETON_MAX_LINES = 3
SKELETON_PULSE_S = 1.4
# A dictionary entry's placeholder: rows of an entry, as many as the card has room for.
WORD_SKELETON = (0.34, 0.58, 0.86, 0.72, 0.5, 0.64, 0.44)
# The least: the card then hardly changes size when words come. A Chinese word brings two
# or three rows of translations, another one a whole entry.
WORD_SKELETON_LINES, ITEM_SKELETON_LINES = 7, 4
# The answer is complete: a check in a circle (success colour, a faint fill inside). At
# full motion the breathing dot shrinks away, the circle is drawn round from the top,
# then the check inside it, the whole badge settling from a little smaller on --bouncy;
# reduced motion fades it in. The dot sits at the badge's centre, so nothing moves.
CHECK_DOT_OUT_S = 0.09
CHECK_RING_DELAY_S = 0.04
CHECK_RING_S = 0.34
CHECK_DELAY_S = 0.22
CHECK_DRAW_S = 0.24
CHECK_FROM_SCALE = 0.85
CHECK_FADE_S = 0.18  # reduced
CHECK_BADGE_DIP = 14.0  # the circle's diameter
# The badge (and the dot before it) starts where the card's text and the footer's icons
# do: 9 px inside the row, so everything on the left shares one edge.
CHECK_INSET_DIP = 9.0
CHECK_GAP_DIP = 8.0  # badge to title
RESULT_TITLE_DIP = CHECK_INSET_DIP + CHECK_BADGE_DIP + CHECK_GAP_DIP
CHECK_FILL = 0.16  # the success colour's strength inside the circle
# Streamed words settle from nothing through a faint accent tint into the text colour,
# like the page's ink (MessageBubble.vue inkSettle: transparent, 28% accent at 35%, text).
INK_S = 0.45
INK_TINT_AT = 0.35
INK_TINT = 0.28
BREATH_S = 1.1  # status dot breathing period
PROGRESS_FRAME_S = 0.012  # progress alone: ~72 fps on a 144 Hz screen, every frame at 60 Hz


def resolve_motion(level: object, theme: str, system_reduced: bool) -> str:
    """The level the toolbar runs at: utils/motion.ts resolveMotion(), for the native side.
    The Windows "Animation effects" switch and the contrast theme lower full to reduced."""
    if level == "off":
        return "off"
    if level == "reduced" or system_reduced or theme == "contrast":
        return "reduced"
    return "full"


def system_reduced_motion() -> bool:
    """True when Windows "Animation effects" is off (the page's prefers-reduced-motion)."""
    enabled = wintypes.BOOL(1)
    try:
        ok = _user32.SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(enabled), 0)
    except Exception:
        return False
    return bool(ok) and not enabled.value


def cubic_bezier(x1: float, y1: float, x2: float, y2: float, t: float) -> float:
    """CSS cubic-bezier(x1, y1, x2, y2) timing function at time fraction t (clamped)."""
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    cx = 3.0 * x1
    bx = 3.0 * (x2 - x1) - cx
    ax = 1.0 - cx - bx
    cy = 3.0 * y1
    by = 3.0 * (y2 - y1) - cy
    ay = 1.0 - cy - by

    def x_at(u: float) -> float:
        return ((ax * u + bx) * u + cx) * u

    u = t
    for _ in range(8):  # Newton
        err = x_at(u) - t
        if abs(err) < 1e-7:
            break
        slope = (3.0 * ax * u + 2.0 * bx) * u + cx
        if abs(slope) < 1e-6:
            break
        u -= err / slope
    if not 0.0 <= u <= 1.0 or abs(x_at(u) - t) > 1e-6:
        lo, hi = 0.0, 1.0  # bisection fallback (x(u) is monotonic for 0 <= x1, x2 <= 1)
        u = t
        for _ in range(40):
            if x_at(u) < t:
                lo = u
            else:
                hi = u
            u = (lo + hi) / 2.0
    return ((ay * u + by) * u + cy) * u


def spring_step(x0: float, v0: float, t: float, k: float, c: float) -> tuple[float, float]:
    """Displacement and velocity, t seconds on, of a unit mass on a spring (stiffness k,
    damping c) that starts x0 from its rest point moving at v0. Exact, so a frame that
    comes late lands where it should."""
    if t <= 0.0:
        return x0, v0
    w0 = math.sqrt(k)
    zeta = c / (2.0 * w0)
    if zeta < 1.0 - 1e-9:
        a = zeta * w0
        wd = w0 * math.sqrt(1.0 - zeta * zeta)
        b = (v0 + a * x0) / wd
        e = math.exp(-a * t)
        cs, sn = math.cos(wd * t), math.sin(wd * t)
        return e * (x0 * cs + b * sn), e * ((b * wd - a * x0) * cs - (x0 * wd + a * b) * sn)
    if zeta <= 1.0 + 1e-9:
        e = math.exp(-w0 * t)
        b = v0 + w0 * x0
        return (x0 + b * t) * e, (v0 - w0 * b * t) * e
    root = w0 * math.sqrt(zeta * zeta - 1.0)
    r1, r2 = -zeta * w0 + root, -zeta * w0 - root
    c2 = (v0 - r1 * x0) / (r2 - r1)
    c1 = x0 - c2
    e1, e2 = math.exp(r1 * t), math.exp(r2 * t)
    return c1 * e1 + c2 * e2, c1 * r1 * e1 + c2 * r2 * e2


def spring_progress(t: float, spring: tuple[float, float] = SPRING) -> float:
    """0 at t = 0, then on to 1 (passing it when the spring is underdamped)."""
    x, _ = spring_step(1.0, 0.0, t, spring[0], spring[1])
    return 1.0 - x


def spring_curve(frac: float, spring: tuple[float, float] = SPRING, duration: float = SPRING_S) -> float:
    """The page's linear() spring easing at time fraction `frac` of `duration`: exactly 0
    before the start and 1 from the end on."""
    if frac <= 0.0:
        return 0.0
    if frac >= 1.0:
        return 1.0
    return spring_progress(frac * duration, spring)


class SpringValue:
    """A number that follows its target like a damped spring. Moving the target keeps the
    current velocity, so a highlight sent on to another chip mid-glide curves over to it
    instead of restarting."""

    __slots__ = ("k", "c", "target", "_x0", "_v0", "_t0")

    def __init__(
        self, value: float, spring: tuple[float, float] = GLIDE, now: float = 0.0, velocity: float = 0.0
    ) -> None:
        self.k, self.c = spring
        self.target = float(value)
        self._x0 = 0.0
        self._v0 = float(velocity)
        self._t0 = now

    def state(self, now: float) -> tuple[float, float]:
        x, v = spring_step(self._x0, self._v0, now - self._t0, self.k, self.c)
        return self.target + x, v

    def value(self, now: float) -> float:
        return self.state(now)[0]

    def set_target(self, target: float, now: float) -> None:
        target = float(target)
        if target == self.target and self._x0 == 0.0 and self._v0 == 0.0:
            return
        pos, vel = self.state(now)
        self.target, self._x0, self._v0, self._t0 = target, pos - target, vel, now

    def snap(self, value: float, now: float) -> None:
        self.target, self._x0, self._v0, self._t0 = float(value), 0.0, 0.0, now

    def settled(self, now: float, eps: float = 0.25) -> bool:
        """At rest within `eps` (and moving slower than 20 eps per second); a settled
        value snaps onto its target."""
        if self._x0 == 0.0 and self._v0 == 0.0:
            return True
        x, v = spring_step(self._x0, self._v0, now - self._t0, self.k, self.c)
        if abs(x) < eps and abs(v) < eps * 20.0:
            self._x0 = self._v0 = 0.0
            return True
        return False


def press_scale(t: float, depth: float) -> float:
    """Scale of a pressed element t seconds after the press: in to `depth` (80 ms ease-out),
    held until 120 ms, then back on the bouncy spring (the demo's .press class)."""
    if t < 0.0:
        return 1.0
    if t < PRESS_IN_S:
        return 1.0 - (1.0 - depth) * cubic_bezier(*EASE_OUT, t / PRESS_IN_S)
    if t < PRESS_HOLD_S:
        return depth
    rel = t - PRESS_HOLD_S
    if rel >= BOUNCY_S:
        return 1.0
    return depth + (1.0 - depth) * spring_progress(rel, BOUNCY)


def pop_rect(
    rect: tuple[float, float, float, float], origin: tuple[float, float], p: float, rise: float
) -> tuple[float, float, float, float]:
    """The window `p` of the way through popping in (p from the spring, may pass 1): scaled
    from POP_SCALE around `origin` (a point at the selection) and `rise` px toward it."""
    x, y, w, h = rect
    ox, oy = origin
    s = POP_SCALE + (1.0 - POP_SCALE) * p
    return ox + (x - ox) * s, oy + (y - oy) * s + rise * (1.0 - p), w * s, h * s


def xfade_alphas(t: float, delay: float = XFADE_IN_DELAY_S) -> tuple[float, float]:
    """(old view, new view) opacity t seconds into a view change; the new view starts
    `delay` seconds in (reduced motion: once the old one has gone, XFADE_OUT_S)."""
    old = 1.0 - cubic_bezier(*EASE_IN, t / XFADE_OUT_S) if t < XFADE_OUT_S else 0.0
    t_in = t - delay
    if t_in <= 0.0:
        return old, 0.0
    return old, cubic_bezier(*EASE_OUT, t_in / XFADE_IN_S)


def view_in_rise(t: float) -> float:
    """1 -> 0: how much of its rise (VIEW_IN_RISE_DIP) and growth (from VIEW_IN_SCALE) the
    new view still has to go, t seconds into a view change."""
    return 1.0 - spring_curve((t - VIEW_IN_DELAY_S) / MORPH_S, MORPH, MORPH_S)


def exit_frame(t: float, shrink: bool = True) -> tuple[float, float]:
    """(scale, opacity) of the afterimage t seconds after the toolbar hid."""
    e = cubic_bezier(*EASE_IN, t / EXIT_S)
    return (1.0 - (1.0 - EXIT_SCALE) * e) if shrink else 1.0, 1.0 - e


def button_hint(item: dict[str, Any]) -> tuple[str, str]:
    """(what an action bar button does, its key) for its hint; ("", "") for no hint. The
    buttons with a key badge on them have none (DESIGN.md "Hints")."""
    return str(item.get("hint") or ""), str(item.get("key") or "")


def place_hint(
    button: tuple[int, int, int, int], w: int, h: int, work: tuple[int, int, int, int], above: bool, gap: int, margin: int
) -> tuple[int, int]:
    """Top-left of a hint `w` x `h` centred on `button` (left, top, right, bottom): on the
    side away from the selection (`above`: the toolbar stands above it), else the other."""
    left, top, right, bottom = button
    over, under = top - gap - h, bottom + gap
    fits_over, fits_under = over >= work[1] + margin, under + h <= work[3] - margin
    y = over if (fits_over if above else not fits_under) else under
    x = min((left + right - w) // 2, work[2] - margin - w)
    return max(x, work[0] + margin), max(work[1], min(y, work[3] - h))


def beam_phase(t: float) -> float:
    """Where the beam's head is at time t, as a fraction of the perimeter: one lap every
    BEAM_PERIOD_S, clockwise from the top edge's left end."""
    return (t % BEAM_PERIOD_S) / BEAM_PERIOD_S


def beam_strength(u: float) -> float:
    """The accent's strength at `u` along the beam (0 its tail, 1 its nose): a smooth
    swell (smoothstep, flat at both ends and at the peak) up to BEAM_PEAK_U and back."""
    if u <= 0.0 or u >= 1.0:
        return 0.0
    p = u / BEAM_PEAK_U if u <= BEAM_PEAK_U else (1.0 - u) / (1.0 - BEAM_PEAK_U)
    return p * p * (3.0 - 2.0 * p)


def beam_line(monitor_scale: float, scale: float) -> tuple[int, int]:
    """(the border Windows draws, the beam's line width), in whole pixels: a line on the
    pixel grid is equally thick on all four edges and its strokes join without a dot."""
    return max(1, int(monitor_scale + 0.5)), max(1, int(BEAM_DIP * scale + 0.5))


def beam_steps(length: float, scale: float) -> int:
    """How many strokes draw a beam `length` px long."""
    return max(12, min(BEAM_STEPS_MAX, int(math.ceil(length / (BEAM_STEP_DIP * scale)))))


def round_rect_perimeter(w: float, h: float, r: float) -> float:
    r = max(0.0, min(r, w / 2.0, h / 2.0))
    return 2.0 * (w - 2.0 * r) + 2.0 * (h - 2.0 * r) + 2.0 * math.pi * r


def outline_pieces(x: float, y: float, w: float, h: float, r: float, s0: float, s1: float) -> list[tuple[Any, ...]]:
    """The stretch of a rounded rectangle's outline from arc length s0 to s1 (clockwise
    from the top edge's left end; wraps past the perimeter, at most one lap) as GDI+
    pieces: ("line", x1, y1, x2, y2) and ("arc", left, top, size, start, sweep), angles in
    degrees clockwise from 3 o'clock."""
    r = max(0.0, min(r, w / 2.0, h / 2.0))
    lw, lh, arc = w - 2.0 * r, h - 2.0 * r, math.pi * r / 2.0
    total = 2.0 * (lw + lh) + 4.0 * arc
    if total <= 0.0 or s1 <= s0:
        return []
    span = min(s1 - s0, total)
    start = s0 % total
    parts = [(start, min(start + span, total))]
    if start + span > total:
        parts.append((0.0, start + span - total))
    right, bottom = x + w, y + h
    segs: tuple[tuple[Any, ...], ...] = (
        ("line", lw, (x + r, y), (right - r, y)),
        ("arc", arc, (right - r, y + r), 270.0),
        ("line", lh, (right, y + r), (right, bottom - r)),
        ("arc", arc, (right - r, bottom - r), 0.0),
        ("line", lw, (right - r, bottom), (x + r, bottom)),
        ("arc", arc, (x + r, bottom - r), 90.0),
        ("line", lh, (x, bottom - r), (x, y + r)),
        ("arc", arc, (x + r, y + r), 180.0),
    )
    out: list[tuple[Any, ...]] = []
    for a, b in parts:
        pos = 0.0
        for seg in segs:
            length = seg[1]
            lo, hi = max(a, pos), min(b, pos + length)
            # Slivers under a thousandth of a pixel are left out: GDI+ refuses an arc
            # that small (OutOfMemoryException).
            if length > 0.0 and hi - lo > 1e-3:
                f0, f1 = (lo - pos) / length, (hi - pos) / length
                if seg[0] == "line":
                    (x1, y1), (x2, y2) = seg[2], seg[3]
                    out.append(("line", x1 + (x2 - x1) * f0, y1 + (y2 - y1) * f0,
                                x1 + (x2 - x1) * f1, y1 + (y2 - y1) * f1))
                else:
                    cx, cy = seg[2]
                    out.append(("arc", cx - r, cy - r, 2.0 * r, seg[3] + 90.0 * f0, 90.0 * (f1 - f0)))
            pos += length
    return out


def arc_chord(piece: tuple[Any, ...]) -> tuple[float, float, float, float]:
    """The two ends (x1, y1, x2, y2) of an ("arc", left, top, size, start, sweep) piece."""
    _kind, left, top, size, start, sweep = piece
    r = size / 2.0
    cx, cy = left + r, top + r
    a0, a1 = math.radians(start), math.radians(start + sweep)
    return cx + r * math.cos(a0), cy + r * math.sin(a0), cx + r * math.cos(a1), cy + r * math.sin(a1)


def piece_length(piece: tuple[Any, ...]) -> float:
    if piece[0] == "line":
        return math.hypot(piece[3] - piece[1], piece[4] - piece[2])
    return math.radians(abs(piece[5])) * piece[3] / 2.0


def done_fill(t: float) -> float:
    """A finished run at full motion: how much of the ring the solid arc running ahead
    of the head covers, t seconds after the result came."""
    return cubic_bezier(*EASE_OUT, max(0.0, min(1.0, t / BEAM_FILL_S)))


def done_strength(t: float, motion: str) -> float:
    """A finished run: the ring's (and beam's) strength t seconds after the result came.
    Full motion keeps it while the ring fills and then fades it; reduced fades it at once."""
    t = max(0.0, t)
    if motion == "full":
        if t <= BEAM_FILL_S:
            return 1.0
        return 1.0 - cubic_bezier(*EASE_OUT, min(1.0, (t - BEAM_FILL_S) / BEAM_FADE_S))
    if motion == "reduced":
        return 1.0 - cubic_bezier(*EASE_OUT, min(1.0, t / BEAM_FADE_REDUCED_S))
    return 0.0


def done_duration(motion: str) -> float:
    return {"full": DONE_FULL_S, "reduced": BEAM_FADE_REDUCED_S}.get(motion, 0.0)


def sheen_left(t: float, width: float) -> float | None:
    """x of the sheen band's left edge t seconds after a result came (full motion); None
    before it starts and once it has crossed."""
    p = (t - SHEEN_DELAY_S) / SHEEN_S
    if p < 0.0 or p > 1.0:
        return None
    span = SHEEN_SPAN * width
    return span * (SHEEN_FROM + (SHEEN_TO - SHEEN_FROM) * cubic_bezier(*SHEEN_EASE, p))


def skeleton_lines(text_w: float, inner_w: float, max_lines: int = SKELETON_MAX_LINES) -> list[float]:
    """Widths (fractions of the card's text width) of the placeholder lines shown until
    the first words come: as much as the selected text, `text_w` px on one line, would
    fill; one short line at least, `max_lines` at most, the last one shorter."""
    if inner_w <= 0.0 or text_w <= 0.0:
        return [SKELETON_MIN]
    lines = text_w / inner_w
    if lines <= 1.0:
        return [max(SKELETON_MIN, min(SKELETON_FULL, lines))]
    if lines > max_lines:
        return [SKELETON_FULL] * (max_lines - 1) + [SKELETON_LAST]
    n = math.ceil(lines - 1e-9)
    last = max(SKELETON_MIN, min(SKELETON_FULL, lines - (n - 1)))
    return [SKELETON_FULL] * (n - 1) + [last]


def word_skeleton(room: float, line_h: float) -> list[float]:
    """The placeholder rows of an entry that fill `room` px."""
    count = max(0, int(room // line_h)) if line_h > 0 else 0
    return [WORD_SKELETON[i % len(WORD_SKELETON)] for i in range(count)]


def skeleton_pulse(t: float) -> float:
    """0.45..1: the placeholder lines' strength at time t (opacity 45% -> 100% -> 45%)."""
    return 0.45 + 0.55 * (0.5 - 0.5 * math.cos(2.0 * math.pi * t / SKELETON_PULSE_S))


def check_frame(t: float) -> tuple[float, float, float, float]:
    """The answer came t seconds ago (full motion): (the dot's scale as it leaves, how
    much of the circle is drawn, how much of the check, the badge's scale)."""
    dot = 1.0 - cubic_bezier(*EASE_IN, max(0.0, min(1.0, t / CHECK_DOT_OUT_S)))
    tr = t - CHECK_RING_DELAY_S
    if tr <= 0.0:
        return dot, 0.0, 0.0, CHECK_FROM_SCALE
    ring = cubic_bezier(*EASE_OUT, min(1.0, tr / CHECK_RING_S))
    scale = CHECK_FROM_SCALE + (1.0 - CHECK_FROM_SCALE) * spring_progress(tr, BOUNCY)
    tc = t - CHECK_DELAY_S
    drawn = cubic_bezier(*EASE_OUT, min(1.0, tc / CHECK_DRAW_S)) if tc > 0.0 else 0.0
    return dot, ring, drawn, scale


def check_points(cx: float, cy: float, size: float) -> tuple[tuple[float, float], ...]:
    """The check's three points, centred on (cx, cy), `size` wide."""
    return (
        (cx - 0.40 * size, cy + 0.02 * size),
        (cx - 0.12 * size, cy + 0.30 * size),
        (cx + 0.42 * size, cy - 0.30 * size),
    )


def polyline_part(points: tuple[tuple[float, float], ...], frac: float) -> list[tuple[float, float, float, float]]:
    """The segments (x1, y1, x2, y2) covering the first `frac` of a polyline's length."""
    segs = list(zip(points, points[1:]))
    lengths = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in segs]
    left = max(0.0, min(1.0, frac)) * sum(lengths)
    out: list[tuple[float, float, float, float]] = []
    for (a, b), length in zip(segs, lengths):
        if left <= 1e-6 or length <= 0.0:
            break
        k = min(1.0, left / length)
        out.append((a[0], a[1], a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k))
        left -= length
    return out


def ink_colour(
    age: float, bg: tuple[int, int, int], text: tuple[int, int, int], accent: tuple[int, int, int]
) -> tuple[int, int, int]:
    """Colour of streamed text `age` seconds after it came: out of the background into a
    faint accent tint, then into the text colour (MessageBubble.vue inkSettle)."""
    if age >= INK_S:
        return text
    split = INK_TINT_AT * INK_S
    tint = mix_rgb(text, accent, INK_TINT)
    a = max(0.0, age)
    if a < split:
        return mix_rgb(bg, tint, cubic_bezier(*EASE_OUT, a / split))
    return mix_rgb(tint, text, cubic_bezier(*EASE_OUT, (a - split) / (INK_S - split)))


def next_ink_runs(
    runs: list[tuple[int, int, float]], prev: str, new: str, now: float, settle: float = INK_S
) -> list[tuple[int, int, float]]:
    """The stretches (start, end, since) of a streamed answer still settling after it
    changed from `prev` to `new` (motion.ts nextInkRuns): what follows their common
    prefix is new; runs past it are cut back to it, settled ones dropped."""
    limit = min(len(prev), len(new))
    p = 0
    while p < limit and prev[p] == new[p]:
        p += 1
    out = [(s, min(e, p), at) for s, e, at in runs if now - at < settle and s < p]
    if len(new) > p:
        out.append((p, len(new), now))
    return out


def fold_rects(
    rects: list[tuple[Any, Any, Any, Any, dict[str, Any]]],
    dx: int, dy: int, room: int, orig_y: int, gap: int, body_gap: int,
) -> list[tuple[Any, Any, Any, Any, dict[str, Any]]]:
    """The result card while 原文 slides open or shut: its panel takes `room` px (its gap
    included) under the header, the answer moves down by that much, the buttons keep to
    the window's edges. Nothing changes its width."""
    out: list[tuple[Any, Any, Any, Any, dict[str, Any]]] = []
    footer = min((y + dy for _x, y, _w, _h, it in rects if it.get("ay") == "b"), default=None)
    for x, y, w, h, it in rects:
        if it["kind"] == "orig_body":
            continue
        ax = it.get("ax")
        if ax == "r":
            x += dx
        elif ax == "s":
            w = max(0, w + dx)
        if it["kind"] == "body":
            if room > gap:
                out.append((x, orig_y, w, room - gap, {"kind": "orig_body", "label": "", "clickable": False}))
            y = orig_y + max(0, room)
            if footer is not None:
                h = max(0, footer - body_gap - y)
        elif it.get("ay") == "b":
            y += dy
        out.append((x, y, w, h, it))
    return out


def line_ranges(text: str, starts: list[int]) -> list[tuple[int, int]]:
    """An edit control's lines as (start, end) indexes of `text`, line ends left out, from
    the first character of each line in UTF-16 units (EM_LINEINDEX)."""
    if any(ord(c) > 0xFFFF for c in text):
        table: list[int] = []
        for i, c in enumerate(text):
            table.append(i)
            if ord(c) > 0xFFFF:
                table.append(i)
        table.append(len(text))
        py = [table[max(0, min(u, len(table) - 1))] for u in starts]
    else:
        py = [max(0, min(u, len(text))) for u in starts]
    out: list[tuple[int, int]] = []
    for i, s in enumerate(py):
        e = py[i + 1] if i + 1 < len(py) else len(text)
        while e > s and text[e - 1] in "\r\n":
            e -= 1
        out.append((s, max(s, e)))
    return out


def clamp_to_work(
    x: int, y: int, w: int, h: int, work: tuple[int, int, int, int], margin: int
) -> tuple[int, int]:
    """A window's top-left kept inside a work area (left, top, right, bottom)."""
    left, top, right, bottom = work
    x = max(left + margin, min(x, right - w - margin))
    y = max(top + margin, min(y, bottom - h - margin))
    return int(x), int(y)


def action_glyph(icon: object, fluent: bool = True) -> str:
    """The icon-font glyph for a selection action's icon name (a sparkle when unknown)."""
    glyph = ACTION_GLYPHS.get(str(icon or "").strip().lower(), ACTION_GLYPHS["sparkles"])
    return glyph if fluent else MDL2_GLYPHS.get(glyph, glyph)


def shimmer_shift(t: float, width: float) -> float:
    """x of the shimmer gradient's left edge relative to text `width` px wide. The light
    moves right one whole gradient (the tile it repeats) every SHIMMER_PERIOD_S, so the
    wrap lands on the same picture: the demo's CSS slid 2.88 widths over a 2.2-width
    tile and jumped once a cycle."""
    phase = (t % SHIMMER_PERIOD_S) / SHIMMER_PERIOD_S
    return SHIMMER_SPAN * width * (phase - 1.0)


def mix_rgb(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    """The colour `t` of the way from `a` to `b` (t clamped to 0..1)."""
    if t <= 0.0:
        return a
    if t >= 1.0:
        return b
    return (
        int(round(a[0] + (b[0] - a[0]) * t)),
        int(round(a[1] + (b[1] - a[1]) * t)),
        int(round(a[2] + (b[2] - a[2]) * t)),
    )


def hex_rgb(value: str) -> tuple[int, int, int]:
    v = value.lstrip("#")
    return int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16)


def _luminance(c: tuple[int, int, int]) -> float:
    r, g, b = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in (x / 255.0 for x in c))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


@functools.lru_cache(maxsize=256)
def readable(
    colour: tuple[int, int, int], ground: tuple[int, int, int], ink: tuple[int, int, int]
) -> tuple[int, int, int]:
    """`colour` as small text on `ground`: moved toward the text colour until it can be read."""
    under = _luminance(ground)
    out = colour
    for step in range(1, 11):
        over = _luminance(out)
        if (max(over, under) + 0.05) / (min(over, under) + 0.05) >= MIN_CONTRAST:
            break
        out = mix_rgb(colour, ink, step / 10.0)
    return out


def chip_progress(order: int, elapsed: float) -> float:
    """0..1: how far through its entrance chip number `order` (0-based) is, `elapsed`
    seconds after the toolbar opened at full motion (time, before the spring easing).
    Chips after the ninth share the ninth's delay."""
    start = CHIP_LEAD_S + min(max(order, 0), 8) * CHIP_STAGGER_S
    p = (elapsed - start) / CHIP_S
    return 1.0 if p >= 1.0 - 1e-9 else max(0.0, p)


def chips_duration(count: int) -> float:
    """Seconds until the last of `count` chips has fully appeared."""
    return CHIP_LEAD_S + min(max(count - 1, 0), 8) * CHIP_STAGGER_S + CHIP_S


def bar_layout(
    chips: list[int], left: int, right: list[int], max_w: int, sc: Callable[[float], int]
) -> tuple[list[tuple[int, int, int, int]], list[tuple[int, int, int, int]], int, int, int]:
    """The action bar: the actions, in rows, over a quiet line that says how much is selected
    (`left` wide, 0 for nothing) and holds the other buttons at its right end (`right`, the
    last one parted from them). Without `right` there is no such line. Returns the places of
    the actions, those of the line (what is selected first), the hairline's y (-1: none), and
    the bar's width and height."""
    pad, gap, high, low = sc(7), sc(5), sc(30), sc(28)
    rows: list[tuple[int, int, int, int]] = []
    x = y = pad
    for w in chips:
        if x > pad and x + w + pad > max_w:
            x, y = pad, y + high + gap
        rows.append((x, y, w, high))
        x += w + gap
    wide = max((r[0] + r[2] for r in rows), default=pad) + pad
    bottom = y + high + pad if rows else 0
    if not right:
        return rows, [], -1, wide, bottom
    part = sc(9)  # around the hairline before the last button
    group = sum(right) + sc(2) * max(0, len(right) - 2) + (part if len(right) > 1 else 0)
    wide = max(wide, pad + left + (sc(16) if left else 0) + group + pad)
    rule = bottom if rows else -1
    top = bottom + (max(1, sc(1)) if rows else 0) + sc(3)
    foot = [(pad, top, left, low)]
    x = wide - pad - group
    for i, w in enumerate(right):
        if i and i == len(right) - 1:
            x += part
        elif i:
            x += sc(2)
        foot.append((x, top, w, low))
        x += w
    return rows, foot, rule, wide, top + low + sc(3)


def _item_key(item: dict[str, Any]) -> tuple[str, str]:
    """Stable identity of a toolbar button across re-layouts (a streamed result card is
    laid out again many times a second; its hover fade must not restart)."""
    return (str(item.get("kind", "")), str(item.get("id", "")))


def _guarded(handler: Any) -> Any:
    """Wrap a CLR event handler: a Python exception escaping into WinForms surfaces as
    an unhandled .NET exception on the UI thread and can take the whole app down."""

    @functools.wraps(handler)
    def _wrapper(sender: Any, e: Any) -> None:
        try:
            handler(sender, e)
        except Exception:
            log.exception("tooltip handler %s failed", handler.__name__)

    return _wrapper


def _now() -> float:
    # time.monotonic() is GetTickCount64 here: 15.6 ms steps, so motion timed with it
    # stalls one frame and jumps the next. perf_counter() is QueryPerformanceCounter.
    return time.perf_counter()


def _intptr(handle: int) -> Any:
    """System.IntPtr for a handle from ctypes: GDI handles come back sign-extended
    (0xFFFFFFFF........) as unsigned ints, which IntPtr(Int64) refuses."""
    import System  # type: ignore

    value = int(handle or 0)
    if value >= 1 << 63:
        value -= 1 << 64
    return System.IntPtr(value)


def _round_up(value: int, step: int) -> int:
    return max(step, (int(value) + step - 1) // step * step)


def _scaled(x: float, y: float, w: float, h: float, s: float) -> tuple[float, float, float, float]:
    """(x, y, w, h) scaled by `s` around its centre."""
    if s == 1.0:
        return x, y, w, h
    return x + w * (1.0 - s) / 2.0, y + h * (1.0 - s) / 2.0, w * s, h * s


_ADD_ARC: Any = None


_DRAW_IMAGE_RECT: Any = None


def _draw_image_rect(g: Any, image: Any, dest: tuple[float, float, float, float], sw: int, sh: int) -> None:
    """Copy the top-left sw x sh of `image` onto `dest` (x, y, w, h, sub-pixel) with g's
    filter. Rectangles, not the PointF[3] overload: pythonnet's first conversion to a .NET
    array costs ~20 ms, and the explicit overload skips its lookup on every call."""
    global _DRAW_IMAGE_RECT
    import System.Drawing as Drawing  # type: ignore

    if _DRAW_IMAGE_RECT is None:
        _DRAW_IMAGE_RECT = Drawing.Graphics.DrawImage.Overloads[
            Drawing.Image, Drawing.RectangleF, Drawing.RectangleF, Drawing.GraphicsUnit
        ]
    x, y, w, h = dest
    _DRAW_IMAGE_RECT(
        g,
        image,
        Drawing.RectangleF(float(x), float(y), float(w), float(h)),
        Drawing.RectangleF(0.0, 0.0, float(sw), float(sh)),
        Drawing.GraphicsUnit.Pixel,
    )


def _make_round_path(x: float, y: float, w: float, h: float, r: float) -> Any:
    """A new GraphicsPath for a rounded rectangle (AddArc through its float overload:
    pythonnet's overload lookup costs more than the arc itself)."""
    import System  # type: ignore
    import System.Drawing as Drawing  # type: ignore
    import System.Drawing.Drawing2D as Drawing2D  # type: ignore

    global _ADD_ARC
    if _ADD_ARC is None:
        single = System.Single
        _ADD_ARC = Drawing2D.GraphicsPath.AddArc.Overloads[single, single, single, single, single, single]
    path = Drawing2D.GraphicsPath()
    d = min(r * 2.0, w, h)
    if d <= 0.0:
        path.AddRectangle(Drawing.RectangleF(float(x), float(y), float(max(w, 0.0)), float(max(h, 0.0))))
        return path
    arc = _ADD_ARC
    arc(path, float(x), float(y), float(d), float(d), 180.0, 90.0)
    arc(path, float(x + w - d), float(y), float(d), float(d), 270.0, 90.0)
    arc(path, float(x + w - d), float(y + h - d), float(d), float(d), 0.0, 90.0)
    arc(path, float(x), float(y + h - d), float(d), float(d), 90.0, 90.0)
    path.CloseFigure()
    return path


SKIN_PALETTES: dict[str, dict[str, Any]] = {
    "midnight": {
        "bg": "#141923",
        "elevated": "#1B2230",
        "hover": "#253044",
        "border": "#2B364B",
        "text": "#EEF2F8",
        "muted": "#9AA7BD",
        "accent": "#60A5FA",
        "accent_bg": "#1B2C44",
        "accent_fg": "#0B0E14",
        "danger": "#F87171",
        "light": False,
    },
    "sakura-night": {
        "bg": "#1C1420",
        "elevated": "#261B2C",
        "hover": "#35243D",
        "border": "#462E50",
        "text": "#FAF0F6",
        "muted": "#BFA3B6",
        "accent": "#F472B6",
        "accent_bg": "#3A1E33",
        "accent_fg": "#1B0D17",
        "danger": "#FB7185",
        "light": False,
    },
    "cyberpunk": {
        "bg": "#10101E",
        "elevated": "#17172B",
        "hover": "#21213D",
        "border": "#1F5D6B",
        "text": "#EEF9FF",
        "muted": "#8EA7C4",
        "accent": "#00F0FF",
        "accent_bg": "#10323F",
        "accent_fg": "#050A10",
        "danger": "#FF2A85",
        "light": False,
    },
    "matcha": {
        "bg": "#141C18",
        "elevated": "#1C2721",
        "hover": "#26362E",
        "border": "#2E4338",
        "text": "#ECF5EF",
        "muted": "#98B3A1",
        "accent": "#4ADE80",
        "accent_bg": "#193424",
        "accent_fg": "#07140B",
        "danger": "#F87171",
        "light": False,
    },
    "espresso": {
        "bg": "#1D1714",
        "elevated": "#28201B",
        "hover": "#362B24",
        "border": "#4A3A30",
        "text": "#F7EFE8",
        "muted": "#BFA999",
        "accent": "#F59E0B",
        "accent_bg": "#3A2A15",
        "accent_fg": "#180F05",
        "danger": "#F87171",
        "light": False,
    },
    "aurora": {
        "bg": "#101827",
        "elevated": "#172236",
        "hover": "#21314D",
        "border": "#29445C",
        "text": "#ECF8F9",
        "muted": "#92B2C0",
        "accent": "#2DD4BF",
        "accent_bg": "#14343B",
        "accent_fg": "#051615",
        "danger": "#FB7185",
        "light": False,
    },
    "sakura-light": {
        "bg": "#FFFFFF",
        "elevated": "#FCEEF4",
        "hover": "#F9DFEA",
        "border": "#F2C6D9",
        "text": "#2C1622",
        "muted": "#6E455B",
        "accent": "#EC4899",
        "accent_bg": "#FDE4F0",
        "accent_fg": "#FFFFFF",
        "danger": "#E11D48",
        "light": True,
    },
    "nordic": {
        "bg": "#FFFFFF",
        "elevated": "#EFF1F5",
        "hover": "#E2E8F0",
        "border": "#D1D9E6",
        "text": "#111827",
        "muted": "#4B5563",
        "accent": "#2563EB",
        "accent_bg": "#DBEAFE",
        "accent_fg": "#FFFFFF",
        "danger": "#DC2626",
        "light": True,
    },
    "cream": {
        "bg": "#FFFDF9",
        "elevated": "#F3ECE2",
        "hover": "#EAE0D0",
        "border": "#DDD0BD",
        "text": "#291E14",
        "muted": "#5F4B39",
        "accent": "#D97706",
        "accent_bg": "#FEF3C7",
        "accent_fg": "#FFFFFF",
        "danger": "#DC2626",
        "light": True,
    },
    "mint-breeze": {
        "bg": "#FFFFFF",
        "elevated": "#E7F6F0",
        "hover": "#D5EFE5",
        "border": "#BCE3D5",
        "text": "#102620",
        "muted": "#365C53",
        "accent": "#0D9488",
        "accent_bg": "#CCFBF1",
        "accent_fg": "#FFFFFF",
        "danger": "#DC2626",
        "light": True,
    },
    "lavender-mist": {
        "bg": "#FFFFFF",
        "elevated": "#EFEAFD",
        "hover": "#E3DAFB",
        "border": "#D3C5F8",
        "text": "#1F1636",
        "muted": "#554777",
        "accent": "#7C3AED",
        "accent_bg": "#EDE9FE",
        "accent_fg": "#FFFFFF",
        "danger": "#E11D48",
        "light": True,
    },
    "sunset-peach": {
        "bg": "#FFFFFF",
        "elevated": "#FDEEE5",
        "hover": "#FBE0D0",
        "border": "#F5CCB4",
        "text": "#2D180E",
        "muted": "#724732",
        "accent": "#EA580C",
        "accent_bg": "#FFEDD5",
        "accent_fg": "#FFFFFF",
        "danger": "#DC2626",
        "light": True,
    },
    "oled": {
        "bg": "#0A0A0A",
        "elevated": "#141414",
        "hover": "#202020",
        "border": "#2E2E2E",
        "text": "#F5F5F5",
        "muted": "#A3A3A3",
        "accent": "#F0F0F0",
        "accent_bg": "#262626",
        "accent_fg": "#000000",
        "danger": "#F87171",
        "light": False,
    },
    "terminal": {
        "bg": "#071009",
        "elevated": "#0C190F",
        "hover": "#13261A",
        "border": "#1F4A22",
        "text": "#B9F6A8",
        "muted": "#74CF5E",
        "accent": "#4AF626",
        "accent_bg": "#123A12",
        "accent_fg": "#031003",
        "danger": "#FF5F56",
        "success": "#4AF626",
        "light": False,
    },
    "wine": {
        "bg": "#1B0E12",
        "elevated": "#26141A",
        "hover": "#351C25",
        "border": "#4A2733",
        "text": "#F8ECEA",
        "muted": "#C9A3A8",
        "accent": "#F43F5E",
        "accent_bg": "#3D1520",
        "accent_fg": "#1A0509",
        "danger": "#FB7185",
        "light": False,
    },
    "paper": {
        "bg": "#FAF8F3",
        "elevated": "#ECE6DA",
        "hover": "#E2DACB",
        "border": "#CFC5B4",
        "text": "#1F1C18",
        "muted": "#504A44",
        "accent": "#B42318",
        "accent_bg": "#F3DCD6",
        "accent_fg": "#FFFFFF",
        "danger": "#B91C1C",
        "success": "#15803D",
        "light": True,
    },
    "contrast": {
        "bg": "#FFFFFF",
        "elevated": "#F1F1F1",
        "hover": "#E2E2E2",
        "border": "#000000",
        "text": "#000000",
        "muted": "#1F1F1F",
        "accent": "#0039B3",
        "accent_bg": "#DCE4F7",
        "accent_fg": "#FFFFFF",
        "danger": "#B00020",
        "success": "#006B2E",
        "light": True,
    },
    "morandi": {
        "bg": "#F7F5F2",
        "elevated": "#E7E2DC",
        "hover": "#DCD5CD",
        "border": "#CBC2B9",
        "text": "#3A3633",
        "muted": "#4F4A45",
        "accent": "#566985",
        "accent_bg": "#DFE3EA",
        "accent_fg": "#FFFFFF",
        "danger": "#A4474D",
        "success": "#5E8A6C",
        "light": True,
    },
}


class _Surface:
    """A 32-bit top-down DIB section shared by GDI and GDI+. Views are painted into it
    through its memory DC (GDI text with a transparent background comes out exact on a
    DIB section, unlike on a GDI+ bitmap's DC) and drawn from it through a GDI+ Bitmap
    over the same pixels, with no copy in between. `alpha` surfaces hold premultiplied
    ARGB for UpdateLayeredWindow and are drawn by GDI+ alone."""

    def __init__(self, w: int, h: int, alpha: bool = False) -> None:
        import System.Drawing as Drawing  # type: ignore
        import System.Drawing.Imaging as Imaging  # type: ignore

        self.w = max(1, int(w))
        self.h = max(1, int(h))
        self.alpha = alpha
        info = _BITMAPINFO()
        info.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        info.bmiHeader.biWidth = self.w
        info.bmiHeader.biHeight = -self.h  # top-down rows, like a GDI+ bitmap
        info.bmiHeader.biPlanes = 1
        info.bmiHeader.biBitCount = 32
        bits = ctypes.c_void_p()
        self.hbmp = _gdi32.CreateDIBSection(None, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
        if not self.hbmp or not bits.value:
            raise OSError(f"CreateDIBSection failed ({ctypes.get_last_error()})")
        self.hdc = _gdi32.CreateCompatibleDC(None)
        if not self.hdc:
            _gdi32.DeleteObject(self.hbmp)
            raise OSError(f"CreateCompatibleDC failed ({ctypes.get_last_error()})")
        self._old_bmp = _gdi32.SelectObject(self.hdc, self.hbmp)
        self.bits = int(bits.value)  # w * h * 4 bytes, rows top-down without padding
        fmt = Imaging.PixelFormat.Format32bppPArgb if alpha else Imaging.PixelFormat.Format32bppRgb
        self.bitmap = Drawing.Bitmap(self.w, self.h, self.w * 4, fmt, _intptr(bits.value))
        if alpha:
            self.graphics = Drawing.Graphics.FromImage(self.bitmap)
        else:
            self.graphics = Drawing.Graphics.FromHdc(_intptr(self.hdc))

    def fits(self, w: int, h: int) -> bool:
        return w <= self.w and h <= self.h

    def flush(self) -> None:
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore

        self.graphics.Flush(Drawing2D.FlushIntention.Sync)
        _gdi32.GdiFlush()

    def dispose(self) -> None:
        for obj in (getattr(self, "graphics", None), getattr(self, "bitmap", None)):
            if obj is not None:
                try:
                    obj.Dispose()
                except Exception:
                    pass
        if self.hdc:
            _gdi32.SelectObject(self.hdc, self._old_bmp)
            _gdi32.DeleteDC(self.hdc)
            self.hdc = None
        if self.hbmp:
            _gdi32.DeleteObject(self.hbmp)
            self.hbmp = None


def draw_texts(g: Any, hfonts: dict[str, int], texts: list[tuple[Any, ...]]) -> None:
    """(font, text, left, top, right, bottom, colour, DT_ flags, clip) each, in one GDI pass."""
    if not texts:
        return
    hp = g.GetHdc()
    try:
        hdc = int(hp.ToInt64())
        _gdi32.SetBkMode(hdc, GDI_TRANSPARENT)
        rect = wintypes.RECT()
        first_font = None
        current = 0
        for font, text, left, top, right, bottom, colour, flags, clip in texts:
            hfont = hfonts.get(font, 0)
            if not hfont or not text:
                continue
            if hfont != current:
                prev = _gdi32.SelectObject(hdc, hfont)
                if first_font is None:
                    first_font = prev
                current = hfont
            _gdi32.SetTextColor(hdc, colour[0] | (colour[1] << 8) | (colour[2] << 16))
            rect.left, rect.top, rect.right, rect.bottom = int(left), int(top), int(right), int(bottom)
            if clip is None:
                _user32.DrawTextW(hdc, text, -1, ctypes.byref(rect), flags)
            else:
                saved = _gdi32.SaveDC(hdc)
                _gdi32.IntersectClipRect(hdc, *clip)
                _user32.DrawTextW(hdc, text, -1, ctypes.byref(rect), flags)
                _gdi32.RestoreDC(hdc, saved)
        if first_font is not None:
            _gdi32.SelectObject(hdc, first_font)
    finally:
        g.ReleaseHdc(hp)


def palette_rgb(pal: dict[str, Any]) -> dict[str, tuple[int, int, int]]:
    """A skin's colours as the toolbar (and the capture picker) uses them."""
    light = bool(pal.get("light"))
    rgb = {
        "bg": hex_rgb(pal["bg"]),
        "elev": hex_rgb(pal["elevated"]),
        "hover": hex_rgb(pal["hover"]),
        "border": hex_rgb(pal["border"]),
        "text": hex_rgb(pal["text"]),
        "muted": hex_rgb(pal["muted"]),
        "accent": hex_rgb(pal["accent"]),
        "accent_bg": hex_rgb(pal["accent_bg"]),
        "danger": hex_rgb(pal.get("danger", "#F87171")),
        "success": hex_rgb(pal.get("success", SUCCESS_LIGHT if light else SUCCESS_DARK)),
        "warning": hex_rgb(pal.get("warning", WARNING_LIGHT if light else WARNING_DARK)),
    }
    # Busy text shimmer: a white light on dark skins, the ink colour on light ones.
    rgb["peak"] = rgb["text"] if light else (255, 255, 255)
    # The sheen's light: the accent lifted 40% towards white on dark skins (--sheen).
    rgb["head"] = rgb["accent"] if light else mix_rgb(rgb["accent"], (255, 255, 255), 0.40)
    # Text on an accent fill (--skin-accent-fg), and the primary chip under the pointer:
    # the accent lifted on dark skins, deepened on light ones.
    rgb["accent_fg"] = hex_rgb(pal.get("accent_fg", "#FFFFFF" if light else "#0B0E14"))
    rgb["accent_hover"] = (
        mix_rgb(rgb["accent"], (0, 0, 0), 0.12) if light else mix_rgb(rgb["accent"], (255, 255, 255), 0.16)
    )
    # Placeholder lines at full strength (they pulse from the card's own fill).
    rgb["skeleton"] = mix_rgb(rgb["border"], rgb["muted"], 0.35)
    return rgb


class _PaintRes:
    """Fonts (GDI+ fonts and their GDI HFONTs), colours and the reusable GDI+ objects of
    one toolbar look; rebuilt when the scale or the skin changes."""

    def __init__(self) -> None:
        self.key: tuple[Any, ...] | None = None
        self.fonts: dict[str, Any] = {}
        self.hfonts: dict[str, int] = {}
        self.rgb: dict[str, tuple[int, int, int]] = {}
        self.light = False
        self.brush: Any = None
        self.pen: Any = None
        self.fmt: Any = None
        self.shimmer: Any = None
        self.shimmer_key: tuple[Any, ...] | None = None
        self.sheen: Any = None
        self.sheen_key: tuple[Any, ...] | None = None
        self.round_pen: Any = None  # round caps and joins (the check)

    def dispose(self) -> None:
        for handle in self.hfonts.values():
            if handle:
                _gdi32.DeleteObject(handle)
        self.hfonts = {}
        for obj in (*self.fonts.values(), self.brush, self.pen, self.fmt, self.shimmer, self.sheen, self.round_pen):
            if obj is not None:
                try:
                    obj.Dispose()
                except Exception:
                    pass
        self.fonts = {}


class _FramePump:
    """Animation frames for the toolbar, paced by the compositor: a worker thread waits
    for each DWM frame (DwmFlush) and posts one frame at a time to the UI thread, so the
    motion lands on the display's own refresh (144 Hz included) instead of a 15.6 ms
    WinForms timer tick. It runs only while something moves; the frame callback returns
    False when nothing does, which ends the thread."""

    def __init__(self, get_host: Callable[[], Any], on_frame: Callable[[], bool]) -> None:
        self._get_host = get_host
        self._on_frame = on_frame
        self._lock = threading.Lock()
        self._gen = 0
        self._running = False
        self._pending = False
        self._beat = 0.0
        self._action: Any = None
        self._action_gen = -1
        # Progress alone (busy dot, beam) needs no more than ~72 fps.
        self.min_interval = 0.0

    @property
    def running(self) -> bool:
        return self._running

    def start(self) -> None:
        with self._lock:
            # A worker that stopped beating (a DwmFlush that never returned while the
            # display slept) is replaced instead of waited for.
            if self._running and _now() - self._beat < 0.5:
                return
            self._gen += 1
            gen = self._gen
            self._running = True
            self._pending = False
            self._beat = _now()
        threading.Thread(target=self._loop, args=(gen,), daemon=True, name="TooltipFrames").start()

    def stop(self) -> None:
        with self._lock:
            self._running = False
            self._gen += 1

    def _alive(self, gen: int) -> bool:
        return self._running and self._gen == gen

    def _loop(self, gen: int) -> None:
        last = _now()
        last_post = 0.0
        while True:
            ok = False
            if _dwmapi is not None:
                try:
                    ok = _dwmapi.DwmFlush() == 0
                except Exception:
                    ok = False
            now = _now()
            if not ok or now - last < 0.0025:
                # No compositor clock to follow (or it returned at once): ~60 Hz.
                time.sleep(max(0.001, 1.0 / 60.0 - (now - last)))
                now = _now()
            last = now
            with self._lock:
                if not self._alive(gen):
                    return
                self._beat = now
                if self._pending or now - last_post < self.min_interval:
                    continue
                self._pending = True
            last_post = now
            try:
                host = self._get_host()
                if host is None or host.IsDisposed:
                    raise RuntimeError("no host window")
                host.BeginInvoke(self._action_for(gen))
            except Exception:
                with self._lock:
                    if self._gen == gen:
                        self._running = False
                        self._pending = False
                return

    def _action_for(self, gen: int) -> Any:
        if self._action_gen != gen:
            from System import Action  # type: ignore

            self._action = Action(lambda: self._tick(gen))
            self._action_gen = gen
        return self._action

    def _tick(self, gen: int) -> None:
        with self._lock:
            self._pending = False
            if not self._alive(gen):
                return
        try:
            keep = bool(self._on_frame())
        except Exception:
            log.exception("tooltip frame failed")
            keep = False
        if not keep:
            with self._lock:
                if self._gen == gen:
                    self._running = False
                    self._gen += 1


class _Afterimage:
    """The toolbar's exit, played after the real window has already hidden (so focus
    goes straight back to the target app): a click-through layered window showing the
    last frame, fading out and, at full motion, shrinking toward the selection."""

    CLASS_NAME = "FlitTooltipAfterimage"
    _class_ok = False
    # The shadow Windows 11 gives the real window, which goes when it hides: fitted to
    # captures of it (light skin, 150 %): ~0.22 alpha just below the window, ~0.11 at
    # the sides, ~0.06 above, fading out ~24 DIP away; twice as dark on dark skins.
    SHADOW_MARGINS_DIP = (28.0, 22.0, 28.0, 40.0)  # left, top, right, bottom
    SHADOW_BLUR_DIP = 20.0  # the shapes are drawn this many times smaller, then scaled up
    SHADOW_LAYERS_DIP = ((-6.0, 1.5, 0.08), (2.0, 10.0, 0.14))  # (inset, drop, alpha)
    SHADOW_DARK_GAIN = 2.0

    def __init__(self) -> None:
        self.hwnd = 0
        self.active = False
        self._src: _Surface | None = None
        self._card: _Surface | None = None
        self._dst: _Surface | None = None
        # The shadow alone, at the card's size: kept while the toolbar keeps its size and
        # look (it nearly always does), so a hide only copies it (~0.05 ms, not ~2 ms).
        self._shadow: _Surface | None = None
        self._shadow_key: tuple[Any, ...] | None = None
        self._shown = False
        self._t0 = 0.0
        self._rect = (0, 0, 1, 1)
        self._origin = (0.0, 0.0)
        self._shrink = True
        self._alpha0 = 1.0

    def ensure_window(self) -> bool:
        if self.hwnd:
            return True
        hinst = _kernel32.GetModuleHandleW(None)
        if not _Afterimage._class_ok:
            wc = _WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(_WNDCLASSEXW)
            wc.lpfnWndProc = ctypes.cast(_user32.DefWindowProcW, ctypes.c_void_p).value
            wc.hInstance = hinst
            wc.lpszClassName = self.CLASS_NAME
            if not _user32.RegisterClassExW(ctypes.byref(wc)):
                err = ctypes.get_last_error()
                if err != ERROR_CLASS_ALREADY_EXISTS:
                    log.warning("tooltip afterimage: RegisterClassExW failed (%s)", err)
                    return False
            _Afterimage._class_ok = True
        hwnd = _user32.CreateWindowExW(
            WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST,
            self.CLASS_NAME, "", WS_POPUP, 0, 0, 1, 1, None, None, hinst, None,
        )
        if not hwnd:
            log.warning("tooltip afterimage: CreateWindowExW failed (%s)", ctypes.get_last_error())
            return False
        self.hwnd = int(hwnd)
        return True

    def source(self, w: int, h: int) -> _Surface:
        """The opaque surface the caller renders the last frame into."""
        src = self._src
        if src is None or not src.fits(w, h):
            if src is not None:
                src.dispose()
            src = self._src = _Surface(_round_up(w, 64), _round_up(h, 32))
        return src

    def start(
        self,
        rect: tuple[int, int, int, int],
        origin: tuple[float, float],
        shrink: bool,
        alpha0: float,
        corner: float,
        border: tuple[int, int, int],
        now: float,
        scale: float = 1.0,
        light: bool = False,
    ) -> None:
        import System.Drawing as Drawing  # type: ignore
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore

        self.stop()
        x, y, w, h = rect
        ml, mt, mr, mb = (int(round(m * scale)) for m in self.SHADOW_MARGINS_DIP)
        cw, ch = w + ml + mr, h + mt + mb
        self._rect = (x - ml, y - mt, cw, ch)
        self._origin = origin
        self._shrink = shrink
        self._alpha0 = max(0.0, min(1.0, alpha0))
        self._t0 = now
        card = self._card
        if card is None or not card.fits(cw, ch):
            if card is not None:
                card.dispose()
            card = self._card = _Surface(_round_up(cw, 64), _round_up(ch, 32), alpha=True)
        # The last frame with the corners, border and shadow Windows 11 gives the real
        # window, drawn once: the frames only scale and fade it.
        brush = Drawing.TextureBrush(
            self._src.bitmap, Drawing2D.WrapMode.Clamp, Drawing.RectangleF(0.0, 0.0, float(w), float(h))
        )
        fill = _make_round_path(0.0, 0.0, float(w), float(h), corner)
        # Windows draws its border over the window's outer pixels (2 px at 150 %).
        bw = float(max(1, round(scale)))
        edge = _make_round_path(bw / 2, bw / 2, float(w - bw), float(h - bw), max(0.0, corner - bw / 2))
        pen = Drawing.Pen(Drawing.Color.FromArgb(255, border[0], border[1], border[2]), bw)
        try:
            self._copy_shadow(card, (ml, mt, w, h), (cw, ch), corner, scale, light)
            g = card.graphics
            g.ResetTransform()
            g.SmoothingMode = Drawing2D.SmoothingMode.AntiAlias
            g.TranslateTransform(float(ml), float(mt))
            g.FillPath(brush, fill)
            g.DrawPath(pen, edge)
            g.ResetTransform()
            card.flush()
        finally:
            for obj in (brush, fill, edge, pen):
                obj.Dispose()
        self.active = True
        self._render(now)

    def _copy_shadow(
        self,
        card: _Surface,
        rect: tuple[int, int, int, int],
        size: tuple[int, int],
        corner: float,
        scale: float,
        light: bool,
    ) -> None:
        """Fill `card` with the shadow (transparent elsewhere), drawn again only when
        the size or look changed since the last exit."""
        import System.Drawing as Drawing  # type: ignore

        key = (card.w, card.h, rect, size, round(corner, 3), round(scale, 4), light)
        shadow = self._shadow
        if shadow is None or self._shadow_key != key:
            if shadow is None or (shadow.w, shadow.h) != (card.w, card.h):
                if shadow is not None:
                    shadow.dispose()
                shadow = self._shadow = _Surface(card.w, card.h, alpha=True)
            sg = shadow.graphics
            sg.ResetTransform()
            sg.Clear(Drawing.Color.Transparent)
            self._draw_shadow(sg, rect, size, corner, scale, light)
            shadow.flush()
            self._shadow_key = key
        ctypes.memmove(card.bits, shadow.bits, card.w * card.h * 4)

    @classmethod
    def _draw_shadow(
        cls,
        g: Any,
        rect: tuple[int, int, int, int],
        size: tuple[int, int],
        corner: float,
        scale: float,
        light: bool,
    ) -> None:
        """A soft shadow under `rect`: its layers drawn small, then scaled up (the blur)."""
        import System.Drawing as Drawing  # type: ignore
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore
        import System.Drawing.Imaging as Imaging  # type: ignore

        x, y, w, h = rect
        f = max(2, int(round(cls.SHADOW_BLUR_DIP * scale)))
        sw, sh = size[0] // f + 3, size[1] // f + 3
        gain = 1.0 if light else cls.SHADOW_DARK_GAIN
        small = Drawing.Bitmap(sw, sh, Imaging.PixelFormat.Format32bppPArgb)
        try:
            sg = Drawing.Graphics.FromImage(small)
            try:
                sg.SmoothingMode = Drawing2D.SmoothingMode.AntiAlias
                sg.PixelOffsetMode = Drawing2D.PixelOffsetMode.Half  # as the scale-up reads it
                sg.Clear(Drawing.Color.Transparent)
                for inset_dip, drop_dip, alpha in cls.SHADOW_LAYERS_DIP:
                    inset, drop = inset_dip * scale, drop_dip * scale
                    path = _make_round_path(
                        (x + inset) / f, (y + inset + drop) / f, (w - 2 * inset) / f, (h - 2 * inset) / f,
                        max(0.5, (corner - inset) / f),
                    )
                    brush = Drawing.SolidBrush(Drawing.Color.FromArgb(int(round(255 * alpha * gain)), 0, 0, 0))
                    try:
                        sg.FillPath(brush, path)
                    finally:
                        brush.Dispose()
                        path.Dispose()
            finally:
                sg.Dispose()
            g.InterpolationMode = Drawing2D.InterpolationMode.HighQualityBicubic
            g.PixelOffsetMode = Drawing2D.PixelOffsetMode.Half
            g.DrawImage(small, Drawing.Rectangle(0, 0, sw * f, sh * f), 0, 0, sw, sh, Drawing.GraphicsUnit.Pixel)
            g.PixelOffsetMode = Drawing2D.PixelOffsetMode.Default
            g.InterpolationMode = Drawing2D.InterpolationMode.Default
        finally:
            small.Dispose()

    def step(self, now: float) -> bool:
        if not self.active:
            return False
        if now - self._t0 >= EXIT_S:
            self.stop()
            return False
        try:
            self._render(now)
        except Exception:
            log.exception("tooltip afterimage frame failed")
            self.stop()
            return False
        return True

    def _render(self, now: float) -> None:
        import System.Drawing as Drawing  # type: ignore
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore

        scale, alpha = exit_frame(now - self._t0, self._shrink)
        x, y, w, h = self._rect
        if scale >= 0.9995:
            left, top, sw, sh = x, y, w, h
            src = self._card
        else:
            ox, oy = self._origin
            fx = ox + (x - ox) * scale
            fy = oy + (y - oy) * scale
            left, top = math.floor(fx), math.floor(fy)
            sw = max(1, math.ceil(fx + w * scale) - left)
            sh = max(1, math.ceil(fy + h * scale) - top)
            dst = self._dst
            if dst is None or not dst.fits(sw, sh):
                if dst is not None:
                    dst.dispose()
                dst = self._dst = _Surface(_round_up(max(sw, w), 64), _round_up(max(sh, h), 32), alpha=True)
            g = dst.graphics
            g.Clear(Drawing.Color.Transparent)
            g.InterpolationMode = Drawing2D.InterpolationMode.HighQualityBilinear
            g.PixelOffsetMode = Drawing2D.PixelOffsetMode.Half
            _draw_image_rect(g, self._card.bitmap, (fx - left, fy - top, w * scale, h * scale), w, h)
            dst.flush()
            src = dst
        self._push(src, left, top, sw, sh, alpha * self._alpha0)

    def _push(self, src: _Surface, left: int, top: int, sw: int, sh: int, alpha: float) -> None:
        blend = _BLENDFUNCTION(0, 0, max(0, min(255, int(round(255.0 * alpha)))), AC_SRC_ALPHA)
        _user32.UpdateLayeredWindow(
            self.hwnd, None, ctypes.byref(wintypes.POINT(left, top)), ctypes.byref(wintypes.SIZE(sw, sh)),
            src.hdc, ctypes.byref(wintypes.POINT(0, 0)), 0, ctypes.byref(blend), ULW_ALPHA,
        )
        if not self._shown:
            _user32.SetWindowPos(
                self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW
            )
            self._shown = True

    def stop(self) -> None:
        if self._shown and self.hwnd:
            _user32.ShowWindow(self.hwnd, SW_HIDE)
        self._shown = False
        self.active = False

    def release_buffers(self) -> None:
        """Free temporary DIB surfaces once the exit afterimage finishes."""
        for surf in (self._src, self._card, self._dst):
            if surf is not None:
                surf.dispose()
        self._src = self._card = self._dst = None

    def dispose(self) -> None:
        self.stop()
        if self.hwnd:
            _user32.DestroyWindow(self.hwnd)
            self.hwnd = 0
        for surf in (self._src, self._card, self._dst, self._shadow):
            if surf is not None:
                surf.dispose()
        self._src = self._card = self._dst = self._shadow = None
        self._shadow_key = None


class _HintBubble(_Afterimage):
    """A button's hint: the same click-through window that never takes the focus, with its
    corners, border and shadow, but fading in and staying until stop()."""

    fades = False  # still coming in: it needs frames

    def step(self, now: float) -> bool:
        if not (self.active and self.fades):
            return False
        self.fades = now - self._t0 < HINT_FADE_S
        self._render(now)
        return self.fades

    def _render(self, now: float) -> None:
        alpha = min(1.0, max(0.0, (now - self._t0) / HINT_FADE_S)) if self.fades else 1.0
        x, y, w, h = self._rect
        self._push(self._card, x, y, w, h, alpha)


class HintBox:
    """The hint of a native window's button (DESIGN.md "Hints"): what it does and its key,
    once the pointer has rested on it, or at once when it comes from a button whose hint was
    up. The toolbar and the capture picker have one each. UI thread only."""

    def __init__(self) -> None:
        self._bubble: _HintBubble | None = None
        # Runs once per wait, only while the pointer rests on a button.
        self._timer: Any = None
        self._tick: Any = None
        self._show: Callable[[], None] | None = None
        self._gone = -HINT_WARM_S

    @property
    def active(self) -> bool:
        return self._bubble is not None and self._bubble.active

    @property
    def fading(self) -> bool:
        return self.active and self._bubble.fades

    def plan(self, show: Callable[[], None] | None) -> None:
        """The pointer is on another button (`show` puts its hint up), or on none that has one."""
        self.drop()
        if show is None:
            return
        if _now() - self._gone < HINT_WARM_S:
            show()
            return
        self._show = show
        if self._timer is None:
            import System.Windows.Forms as WF  # type: ignore

            @_guarded
            def _on_tick(_sender: Any, _e: Any) -> None:
                self._timer.Stop()
                if self._show is not None:
                    self._show()

            self._timer = WF.Timer()
            self._timer.Interval = int(HINT_DELAY_S * 1000)
            self._tick = _on_tick
            self._timer.Tick += _on_tick
        self._timer.Start()

    def drop(self) -> None:
        """Gone at once: a press, a key, another view or button, hiding."""
        self._show = None
        if self._timer is not None:
            self._timer.Stop()
        if self.active:
            self._bubble.stop()
            self._gone = _now()

    def put(
        self,
        text: str,
        key: str,
        button: tuple[int, int, int, int],
        work: tuple[int, int, int, int],
        above: bool,
        rgb: dict[str, tuple[int, int, int]],
        measure: Callable[[str, str], int],
        draw: Callable[[Any, list[tuple[Any, ...]]], None],
        scale: float,
        dpi_scale: float,
        light: bool,
        fades: bool,
    ) -> bool:
        """Draw it beside `button` (left, top, right, bottom on the screen). `scale` is that
        of the window's drawing, `dpi_scale` its monitor's (the border and shadow)."""
        import System.Drawing as Drawing  # type: ignore
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore

        if self._bubble is None:
            self._bubble = _HintBubble()
        bubble = self._bubble
        if not bubble.ensure_window():
            return False

        def sc(dip: float) -> int:
            return int(round(dip * scale))

        text_w = min(measure("label", text), sc(HINT_TEXT_DIP))
        cap = max(sc(18), measure("num", key) + sc(10)) if key else 0  # a digit's keycap is square
        w, h = sc(9) + text_w + sc(9) + (cap + sc(6) if key else 0), sc(30)
        src = bubble.source(w, h)
        g = src.graphics
        g.SmoothingMode = Drawing2D.SmoothingMode.AntiAlias
        g.Clear(Drawing.Color.FromArgb(255, *rgb["elev"]))
        texts: list[tuple[Any, ...]] = [
            ("label", text, sc(9), 0, sc(9) + text_w, h, rgb["text"], DT_LABEL | DT_END_ELLIPSIS, None),
        ]
        if key:
            kx, ky = w - sc(6) - cap, (h - sc(18)) // 2
            brush = Drawing.SolidBrush(Drawing.Color.FromArgb(255, *mix_rgb(rgb["elev"], rgb["accent"], 0.18)))
            path = _make_round_path(float(kx), float(ky), float(cap), float(sc(18)), 4.5 * scale)
            g.FillPath(brush, path)
            path.Dispose()
            brush.Dispose()
            texts.append(("num", key, kx, ky, kx + cap, ky + sc(18), rgb["accent"], DT_LABEL_CENTER, None))
        draw(g, texts)
        src.flush()
        x, y = place_hint(button, w, h, work, above, sc(HINT_GAP_DIP), sc(HINT_MARGIN_DIP))
        bubble.fades = fades
        bubble.start(
            (x, y, w, h), (0.0, 0.0), shrink=False, alpha0=1.0, corner=HINT_CORNER_DIP * scale, border=rgb["border"],
            now=_now(), scale=dpi_scale, light=light,
        )
        return True

    def step(self, now: float) -> bool:
        """One frame of its fade; True while there is another."""
        return self._bubble is not None and self._bubble.step(now)

    def release_buffers(self) -> None:
        if self._bubble is not None and not self._bubble.active:
            self._bubble.release_buffers()

    def dispose(self) -> None:
        self.drop()
        if self._timer is not None:
            self._timer.Dispose()
            self._timer = self._tick = None
        if self._bubble is not None:
            self._bubble.dispose()
            self._bubble = None


class FloatingSelectionTooltip:
    """Native WinForms floating toolbar anchored near the focused Windows text box /
    caret / cursor: picks an action, shows the run in flight (busy pill), its result
    (card) or a confirmation toast. Shapes are drawn with GDI+ and text with GDI, as
    sharp as the WebView's; a change of view morphs the window like the page's popovers
    (see the Motion notes above)."""

    def __init__(
        self,
        get_host_form: Callable[[], Any],
        on_select_action: Callable[[str, str], None],
        on_custom: Callable[[str], None],
        on_dismiss: Callable[[bool], None],
        on_cancel_busy: Callable[[], None] | None = None,
        on_copy_result: Callable[[str], None] | None = None,
        on_paste_result: Callable[[str], None] | None = None,
        should_ignore_blur: Callable[[int, int], bool] | None = None,
        on_continue_result: Callable[[str, str, str], Callable[[], None]] | None = None,
        get_motion: Callable[[], str] | None = None,
        on_speak: Callable[[str, str, str], None] | None = None,
        on_stop_speech: Callable[[], None] | None = None,
    ) -> None:
        self._get_host_form = get_host_form
        # (kind of the button, text, its language or "") -> read it aloud; the app reports the end with
        # speech_ended().
        self._on_speak = on_speak
        self._on_stop_speech = on_stop_speech
        # The button (one of SPEECH_KINDS) whose text is being read, or just failed.
        self._speaking: str = ""
        self._speak_failed: str = ""
        self._show_custom: bool = True  # 自訂… at the end of the action bar
        # -> "full" | "reduced" | "off" (resolve_motion of the saved settings), read
        # each time the toolbar appears.
        self._get_motion = get_motion
        # (fg_hwnd, fg_pid) -> True when the new foreground is a transient focus thief
        # (e.g. the console window flashed by a background agy.exe start-up).
        self._should_ignore_blur = should_ignore_blur
        self._on_select_action = on_select_action
        self._on_custom = on_custom
        self._on_dismiss = on_dismiss
        self._on_cancel_busy = on_cancel_busy
        self._on_copy_result = on_copy_result
        self._on_paste_result = on_paste_result
        # (original text, result, action name) -> what opens the main window to follow up,
        # called once the toolbar is gone.
        self._on_continue_result = on_continue_result
        self._result_text: str = ""
        # A word's dictionary entry (word_card.WordCard): the card draws it instead of
        # _result_text, which is then what 複製 and 貼回 take. `_word_run`: the run in hand
        # looks a word up. `_word_trail`: the entries a click on a word left, for 返回:
        # (looked up text, entry, text, seconds). `_word_hold`: the body keeps at least
        # this height until the next entry is complete.
        self._word: WordCard | None = None
        self._word_run: bool = False
        self._word_trail: list[tuple[str, WordCard, str, float | None]] = []
        self._word_hold: int = 0
        self._word_ops: list[tuple[Any, ...]] = []
        # What else the card draws in place of the text box: a rewrite beside its original
        # (改寫對照), or an answer worked out here. `_drawn_form`: the form chosen of that
        # answer; `_drawn_top`: the first line of the comparison that shows.
        self._drawn: TextDiff | QuickAnswer | None = None
        self._drawn_form: int = 0
        self._drawn_top: int = 0
        self._orig_box: Any = None
        self._orig_expanded: bool = False
        self._streaming: bool = False
        # A result card waiting for its first words (placeholder lines, no text yet).
        self._pending: bool = False
        # A run just finished: {"t0": when}; the beam's finish plays until done_duration.
        self._done: dict[str, float] | None = None
        self._result_elapsed: float | None = None
        self._result_note: str = ""  # why the answer on the card is not whole
        # Coalesced partial answers (show_result): the newest one, and whether a flush
        # is already queued on the UI thread.
        self._stream_lock = threading.Lock()
        self._stream_next: tuple[str, str, float | None, WordCard | None] | None = None
        self._stream_posted = False
        self._busy_started: float = 0.0
        self._progress_at: float = 0.0  # when the card's run started or last brought words
        self._last_actions: list[dict[str, Any]] = []
        self._last_action_id: str = ""
        self._skin_id: str = "midnight"
        self._ui_zoom: int = 100
        self._toast_token: object | None = None
        self._toast_kind: str = "success"
        # Completion notice (show_notice): its token, kind (done / error / approval),
        # what a click opens, and when it leaves unless the pointer is on it.
        self._notice_token: object | None = None
        self._notice_kind: str = "done"
        self._notice_open: Callable[[], None] | None = None
        self._notice_deadline: float = 0.0
        self._notice_held: bool = False
        self._cursor_hand: bool = False
        self._result_box: Any = None
        self._form: Any = None
        # The form's hwnd, kept so other threads can tell whether it is in front without
        # touching the form (press_again).
        self._form_hwnd: int = 0
        self._handlers: tuple[Any, ...] = ()
        # "actions" | "busy" | "error" | "result" | "toast" | "notice" | "reading" | "empty"
        self._mode: str = "actions"
        # The "nothing selected" pill: the clipboard's text it offers, the actions to run
        # on it, and what 開主視窗 calls.
        self._empty_clip: str = ""
        self._empty_actions: list[dict[str, Any]] = []
        self._empty_on_window: Callable[[], None] | None = None
        self._status_text: str = ""
        self._items: list[dict[str, Any]] = []
        # Layout of the current view at its own size; items may carry "ax" / "ay"
        # anchors ("r" / "b": follow the right / bottom edge, "s": stretch) for while
        # the window is between two sizes (_live_rects).
        self._rects: list[tuple[int, int, int, int, dict[str, Any]]] = []
        self._hover_idx: int = -1
        self._text: str = ""
        self._anchor: dict[str, int] = {}
        self._palette: dict[str, Any] = SKIN_PALETTES["midnight"]
        self._dpi: int = 96
        self._dpi_scale: float = 1.0
        self._visible: bool = False
        self._shown_at: float = 0.0
        self._font_label_family: str | None = None
        self._font_mono_family: str | None = None
        self._font_icon_family: str | None = None
        self._installed_fonts: dict[str, bool] = {}  # family name -> installed
        # Drawing resources (see _paint_resources); caches are cleared, not grown.
        self._res: _PaintRes | None = None
        self._ovl: dict[str, Any] | None = None
        self._colors: dict[tuple[Any, ...], Any] = {}
        self._paths: dict[tuple[float, ...], Any] = {}
        self._measure_dc: int = 0
        self._measure_font0: int = 0
        self._measure_cache: dict[tuple[str, str], int] = {}
        self._surfaces: dict[str, _Surface] = {}
        self._snaps: list[_Surface | None] = [None, None]
        self._snap_idx: int = 0
        self._paint_clip: tuple[int, int, int, int] | None = None
        self._paint_errors: int = 0
        self._form_bg: str | None = None
        # Window geometry: the layout's own size, where it belongs, where it is now.
        self._layout_size: tuple[int, int] = (1, 1)
        self._target_rect: tuple[int, int, int, int] = (0, 0, 1, 1)
        self._win_rect: tuple[int, int, int, int] = (0, 0, 0, 0)
        self._above: bool = True
        # The side of the selection a result card opened on (True: above). It keeps it
        # while the answer grows; None: no card yet.
        self._card_above: bool | None = None
        self._view: tuple[Any, ...] | None = None
        # Motion state (all on _now()); None / 0.0 means "not running".
        self._motion: str = "full"
        self._pop: dict[str, Any] | None = None
        self._geo: list[SpringValue] | None = None
        self._geo_active: bool = False
        self._xfade: dict[str, Any] | None = None
        # 原文 opening or closing: the room its panel takes (it slides, nothing is scaled
        # or faded) and, while it closes, the panel's place in the layout it left.
        self._fold: dict[str, Any] | None = None
        self._fade_t0: float = 0.0
        self._chips_t0: float = 0.0
        self._chip_count: int = 0
        self._hl: dict[str, Any] | None = None
        self._press: dict[str, Any] | None = None
        self._hover_t: dict[tuple[str, str], float] = {}  # button key -> hover 0..1
        self._hover_last: float = 0.0
        # Set when an opening starts: the first frame re-bases its clocks.
        self._rebase_clocks: bool = False
        # Result card text boxes: shown only while the card is painted live.
        self._boxes_live: bool = False
        self._box_bounds: dict[str, tuple[int, int, int, int]] = {}
        self._box_info: dict[str, Any] = {}
        self._box_font: Any = None
        self._box_font_key: tuple[Any, ...] | None = None
        self._ghost: _Afterimage | None = None
        self._hint = HintBox()
        # Moved by the user (dragged by any part that is not a button): the top-left it was
        # left at, kept by every later view until a new selection; the work area of the
        # monitor it was left on.
        self._user_pos: tuple[int, int] | None = None
        self._user_work: tuple[int, int, int, int] | None = None
        self._drag_from: tuple[int, int] | None = None  # pressed here (screen), not moved yet
        self._dragging = False  # Windows' move loop is running
        # Streamed answer settling into its colour: (start, end, since) of the text as the
        # box holds it (CRLF line ends), that text, and the box's line layout of it.
        self._ink_runs: list[tuple[int, int, float]] = []
        self._ink_text: str = ""
        self._ink_was: bool = False
        self._ink_layout: dict[str, Any] | None = None
        self._pump = _FramePump(self._get_host_form, self._on_frame)

    # ---- public API (any thread) ----------------------------------------------------

    def show(
        self,
        text: str,
        actions: list[dict[str, Any]],
        anchor: dict[str, int],
        skin_id: str = "midnight",
        ui_zoom: int = 100,
        custom: bool = True,
        quick: QuickAnswer | None = None,
    ) -> bool:
        """The action bar for `text`; with `quick`, first the answer that needs no model."""

        def _ui_show() -> None:
            self._stop_speech()
            self._word_trail = []
            self._show_custom = custom
            # A fresh selection: collapse the original-text panel again, and place the
            # toolbar at the selection even if the last one was moved.
            self._orig_expanded = False
            self._user_pos = None
            self._user_work = None
            self._result_elapsed = None
            if quick is None:
                self._show_on_ui_thread(text, actions, anchor, skin_id, ui_zoom)
                return
            self._set_look(anchor, skin_id, ui_zoom)
            self._text = text
            self._last_actions = [dict(a) for a in actions]
            self._last_action_id = ""
            self._drawn_form = 0
            self._show_drawn_on_ui_thread(quick.title, quick)

        return self._post(_ui_show, "show")

    def warm(self, dpi: int, skin_id: str = "midnight", ui_zoom: int = 100) -> bool:
        """Make the window, fonts and brushes ahead of the first selection, without showing
        anything (that one waited 45 ms for them)."""

        def _ui_warm() -> None:
            if self._form is None:
                self._set_look({"dpi": dpi}, skin_id, ui_zoom)
                self._ensure_form()
                self._paint_resources()
                self._ov()

        return self._post(_ui_warm, "warm")

    def prepare(self, anchor: dict[str, int], skin_id: str = "midnight", ui_zoom: int = 100) -> bool:
        """Set the toolbar up at `anchor` without showing it: the next show_toast opens
        there (what was chosen in the capture panel)."""

        def _ui_prepare() -> None:
            self._stop_speech()
            self._word_trail = []
            self._show_custom = False
            self._orig_expanded = False
            self._result_elapsed = None
            self._result_text = self._text = ""
            self._last_actions, self._last_action_id = [], ""
            self._set_look(anchor, skin_id, ui_zoom)

        return self._post(_ui_prepare, "prepare")

    def speech_ended(self, kind: str, failed: bool = False) -> None:
        """The clip `kind` started has ended (or could not be made)."""

        def _ui_ended() -> None:
            if self._speaking != kind:
                return
            self._speaking = ""
            self._speak_failed = kind if failed else ""
            self._refresh_speech()
            if failed:
                threading.Thread(target=_clear_later, daemon=True, name="TooltipSpeechFailed").start()

        def _clear_later() -> None:
            time.sleep(2.0)
            self._post(_ui_clear, "speech_ended")

        def _ui_clear() -> None:
            if self._speak_failed == kind:
                self._speak_failed = ""
                self._refresh_speech()

        self._post(_ui_ended, "speech_ended")

    def _speak_look(self, kind: str) -> dict[str, Any]:
        """Label and icon of a speech button; its width never changes (steady width)."""
        if self._speaking == kind:
            return {"label": "停止", "icon": "stop"}
        if self._speak_failed == kind:
            return {"label": "失敗", "icon": "warn"}
        return {"label": {"speak_orig": "朗讀原文", "speak_slow": "0.75x"}.get(kind, "朗讀"), "icon": "speak"}

    def _refresh_speech(self) -> None:
        """Labels only: nothing is laid out again."""
        for _x, _y, _w, _h, it in self._rects:
            if it.get("kind") in SPEECH_KINDS:
                it.update(self._speak_look(it["kind"]))
        if self._form is not None and not self._form.IsDisposed:
            self._form.Invalidate()

    def _toggle_speech(self, kind: str) -> None:
        if self._speaking == kind:
            self._stop_speech()
        elif self._on_speak is not None:
            lang = ""
            if kind in ("speak_orig", "speak_sel"):
                text = self._text.strip()
            elif self._word is not None:
                text, lang = self._word.spoken
            else:
                text = self._result_text.strip()
            if not text:
                return
            self._speaking = kind
            self._speak_failed = ""
            self._on_speak(kind, text, lang)
        self._refresh_speech()

    def _stop_speech(self) -> None:
        if self._speaking and self._on_stop_speech is not None:
            self._on_stop_speech()
        self._speaking = self._speak_failed = ""

    def _relayout_result(self) -> None:
        if self._drawn is not None:
            self._show_drawn_on_ui_thread(self._status_text, self._drawn, self._result_elapsed)
            return
        self._show_result_on_ui_thread(
            self._status_text, self._result_text, self._streaming, self._result_elapsed, pending=self._pending,
            word=self._word,
        )

    def _post(self, fn: Callable[[], None], what: str) -> bool:
        """Run `fn` on the WinForms UI thread (inline when already there). Returns
        False when there is no host window or the hand-off failed."""
        host = self._get_host_form()
        if host is None:
            return False
        try:
            if host.InvokeRequired:
                from System import Action  # type: ignore

                host.BeginInvoke(Action(fn))
            else:
                fn()
            return True
        except Exception:
            log.exception("FloatingSelectionTooltip.%s failed", what)
            return False

    def show_busy(self, action_name: str, card: bool = False, word: bool = False) -> None:
        """A run started: a pill with the running action and 取消, or, when its answer will
        be shown here (`card`), the result card itself with placeholder lines until the
        first words come, so the toolbar changes shape once. `word`: the answer will be a
        dictionary entry, so the card has its buttons from the start."""
        self._drop_pending_stream()
        if card:
            def _start() -> None:
                self._progress_at = _now()
                self._word_run = word
                if not word:
                    self._word_trail = []
                self._show_result_on_ui_thread(action_name, "", True, None, pending=True)

            self._post(_start, "show_busy")
            return
        self._post(
            lambda: self._show_status_on_ui_thread("busy", f"正在執行「{action_name}」"),
            "show_busy",
        )

    def show_error(self, message: str) -> None:
        short = (message or "執行失敗").splitlines()[0][:64]
        self._drop_pending_stream()
        self._post(lambda: self._show_status_on_ui_thread("error", short), "show_error")

    def show_result(
        self, title: str, result: str, streaming: bool = False, elapsed: float | None = None,
        word: WordCard | None = None, note: str = "",
    ) -> None:
        """Show an AI result (e.g. translation of read-only text) inside the tooltip,
        with Copy / Paste / Close in the header and Retry / Switch action / Original /
        Continue in the footer, instead of replacing the selection. ``streaming`` marks
        a partial answer that is still being written. ``note`` stands beside the title in
        place of the time: the answer was cut short, and why.

        Partial answers are coalesced: at most one waits for the UI thread and it
        renders the newest text. Each render measures and lays out the whole answer, so
        on a slow PC queued updates would pile up behind each other (and delay Esc)."""
        if streaming:
            with self._stream_lock:
                self._stream_next = (title, result, elapsed, word)
                if self._stream_posted:
                    return
                self._stream_posted = True
            if not self._post(self._flush_stream, "show_result"):
                with self._stream_lock:
                    self._stream_posted = False
                    self._stream_next = None
            return
        self._drop_pending_stream()  # the final answer replaces a partial still waiting

        def _ui_result() -> None:
            self._result_note = note
            self._show_result_on_ui_thread(title, result, False, elapsed, word=word)

        self._post(_ui_result, "show_result")

    def show_changes(self, title: str, diff: TextDiff, elapsed: float | None = None) -> None:
        """A rewrite of the selected text beside the original: every change can be turned
        back before 取代原文 puts the text in its place."""
        self._drop_pending_stream()

        def _ui_changes() -> None:
            self._drawn_top = 0
            self._show_drawn_on_ui_thread(title, diff, elapsed)

        self._post(_ui_changes, "show_changes")

    def _drop_pending_stream(self) -> None:
        with self._stream_lock:
            self._stream_next = None

    def _flush_stream(self) -> None:
        with self._stream_lock:
            pending = self._stream_next
            self._stream_next = None
            self._stream_posted = False
        if pending is None or not self._takes_partial():
            return
        title, result, elapsed, word = pending
        self._show_result_on_ui_thread(title, result, True, elapsed, word=word)

    def _takes_partial(self) -> bool:
        """A partial answer belongs on the toolbar only while its run shows there: the
        busy pill, or the card already streaming. One that was queued just before the
        user dismissed the toolbar (which cancels the run) would bring the card back,
        marked as still being written, with no final answer ever coming."""
        return self._visible and (self._mode == "busy" or (self._mode == "result" and self._streaming))

    def show_toast(self, message: str, kind: str = "success", duration: float = 1.6) -> None:
        """Briefly show a small confirmation pill near the selection WITHOUT taking
        focus (the target app keeps focus so Ctrl+Z still undoes the replacement)."""
        host = self._get_host_form()
        if host is None:
            return
        token = object()
        try:
            from System import Action  # type: ignore

            def _ui_toast() -> None:
                self._toast_token = token
                self._toast_kind = kind
                self._show_status_on_ui_thread("toast", message)

            def _ui_expire() -> None:
                # Leaves like any other hide: at once, with the afterimage fading out.
                if self._mode == "toast" and self._toast_token is token:
                    self._hide_on_ui_thread(restore_prev=False)

            def _expire_later() -> None:
                time.sleep(duration)
                try:
                    host.BeginInvoke(Action(_ui_expire))
                except Exception:
                    pass

            host.BeginInvoke(Action(_ui_toast))
            threading.Thread(target=_expire_later, daemon=True, name="TooltipToastExpire").start()
        except Exception:
            log.exception("FloatingSelectionTooltip.show_toast failed")

    def show_notice(
        self,
        text: str,
        kind: str,
        anchor: dict[str, int],
        on_open: Callable[[], None],
        skin_id: str = "midnight",
        ui_zoom: int = 100,
        duration: float = NOTICE_S,
    ) -> bool:
        """A completion notice (DESIGN.md "Completion Notices"): a pill at the anchor
        (the bottom right of a work area) shown WITHOUT taking focus, `text` with a dot
        for `kind` (done / error / approval) and 打開; a click anywhere on it hides it
        and calls `on_open`. It replaces a toast or an older notice, never the toolbar in
        use (then nothing shows). Leaves after `duration`, held while the pointer is on
        it and for NOTICE_HOLD_S after the pointer leaves."""
        token = object()

        def _ui_notice() -> None:
            if self._is_shown() and self._mode not in ("toast", "notice"):
                return  # the toolbar is in use: the rail's unread dot tells instead
            self._notice_token = token
            self._notice_kind = kind
            self._notice_open = on_open
            self._notice_deadline = _now() + duration
            self._notice_held = False
            self._toast_token = None
            self._set_look(anchor, skin_id, ui_zoom)
            self._show_status_on_ui_thread("notice", text)
            threading.Thread(
                target=lambda: self._expire_notice(token), daemon=True, name="TooltipNoticeExpire"
            ).start()

        return self._post(_ui_notice, "notice")

    def _expire_notice(self, token: object) -> None:
        """Hide the notice once its time is up (the pointer on it holds it). Ends with
        the notice: another view replacing it, or a click, stops it."""
        while True:
            time.sleep(0.25)
            if self._notice_token is not token or self._mode != "notice":
                return
            if self._notice_held or _now() < self._notice_deadline:
                continue

            def _ui_expire() -> None:
                if self._mode == "notice" and self._notice_token is token:
                    self._notice_token = None
                    self._hide_on_ui_thread(restore_prev=False)

            self._post(_ui_expire, "notice expire")
            return

    def _open_notice(self) -> None:
        """The notice was clicked: it leaves, and what it is about opens."""
        on_open = self._notice_open
        self._notice_token = None
        self._notice_open = None
        self._hide_on_ui_thread(restore_prev=False)
        if on_open is not None:
            on_open()

    def _set_look(self, anchor: dict[str, int], skin_id: str, ui_zoom: int) -> None:
        """Skin, zoom, anchor and DPI for a view that does not lay out chips itself."""
        self._skin_id = skin_id
        self._ui_zoom = ui_zoom
        self._anchor = dict(anchor)
        self._card_above = None
        self._user_pos = None
        self._user_work = None
        self._palette = SKIN_PALETTES.get(skin_id, SKIN_PALETTES["midnight"])
        dpi = max(96, int(anchor.get("dpi", 96)))
        self._dpi = dpi
        self._dpi_scale = (dpi / 96.0) * max(0.7, min(1.5, float(ui_zoom) / 100.0))

    def show_reading(self, anchor: dict[str, int], skin_id: str = "midnight", ui_zoom: int = 100) -> bool:
        """The selection hotkey was pressed and the capture is still running: a pill at the
        anchor, WITHOUT taking focus (Ctrl+C still has to reach the target app), with the
        busy shimmer and beam. show() or show_empty() then morphs it into what follows."""

        def _ui_reading() -> None:
            self._notice_token = None
            self._toast_token = None
            self._set_look(anchor, skin_id, ui_zoom)
            self._show_status_on_ui_thread("reading", READING_TEXT)

        return self._post(_ui_reading, "reading")

    def show_empty(
        self,
        anchor: dict[str, int],
        actions: list[dict[str, Any]],
        clipboard_text: str,
        on_window: Callable[[], None],
        skin_id: str = "midnight",
        ui_zoom: int = 100,
    ) -> bool:
        """The capture found no selected text: say so at the selection, and offer the
        clipboard's text (用剪貼簿, Ctrl+V: the action bar for it) and the main window
        (開主視窗, Enter: `on_window`, called on the UI thread after the pill hides)."""

        def _ui_empty() -> None:
            self._notice_token = None
            self._toast_token = None
            self._empty_clip = clipboard_text
            self._empty_actions = [dict(a) for a in actions]
            self._empty_on_window = on_window
            self._set_look(anchor, skin_id, ui_zoom)
            self._show_status_on_ui_thread("empty", EMPTY_TEXT)

        return self._post(_ui_empty, "empty")

    def press_again(self) -> bool:
        """The selection hotkey was pressed while the toolbar is the foreground window
        (Alt+E, then E again): the action bar runs its first action, as 1 does. True when
        the toolbar is in front, whatever it shows, so the caller does not send Ctrl+C to
        the toolbar itself (that copied nothing and opened the main window a second later)."""
        hwnd = self._form_hwnd
        if not hwnd or get_foreground_info()[0] != hwnd:
            return False
        self._post(self._press_again_on_ui_thread, "press_again")
        return True

    def _press_again_on_ui_thread(self) -> None:
        if self._is_shown() and self._mode == "result" and isinstance(self._drawn, QuickAnswer):
            self._trigger_item({"kind": "switch"})  # not that answer: the actions
            return
        if not self._is_shown() or self._mode != "actions":
            return  # running, a result, an error: nothing to start from here
        items = [it for it in self._items if it["kind"] == "action"]
        if items:
            self._start_press(items[0])
            self._trigger_item(items[0])

    def hide(self, restore_prev: bool = False) -> None:
        self._drop_pending_stream()
        if self._form is not None:
            self._post(lambda: self._hide_on_ui_thread(restore_prev=restore_prev), "hide")

    def dispose(self) -> None:
        def _ui_dispose() -> None:
            self._pump.stop()
            if self._ghost is not None:
                self._ghost.dispose()
                self._ghost = None
            self._hint.dispose()
            if self._form is not None:
                try:
                    self._form.Close()
                    self._form.Dispose()
                except Exception:
                    pass
                self._form = None
                self._form_hwnd = 0
                self._handlers = ()
                self._visible = False
            for surf in (*self._surfaces.values(), *self._snaps):
                if surf is not None:
                    surf.dispose()
            self._surfaces = {}
            self._snaps = [None, None]
            self._clear_paths()
            if self._measure_dc:
                if self._measure_font0:
                    _gdi32.SelectObject(self._measure_dc, self._measure_font0)
                _gdi32.DeleteDC(self._measure_dc)
                self._measure_dc = 0
                self._measure_font0 = 0
            if self._res is not None:
                self._res.dispose()
                self._res = None
            if self._box_font is not None:
                try:
                    self._box_font.Dispose()
                except Exception:
                    pass
                self._box_font = None

        if self._form is None and self._ghost is None:
            return
        self._post(_ui_dispose, "dispose")

    # ---- motion bookkeeping ---------------------------------------------------------

    def _needs_progress(self) -> bool:
        """A run is in flight: the status dot, busy text, elapsed time and beam move."""
        return self._mode in ("busy", "reading") or (self._mode == "result" and self._streaming)

    def _is_shown(self) -> bool:
        form = self._form
        return bool(self._visible and form is not None and not form.IsDisposed and form.Visible)

    def _current_motion(self) -> str:
        if self._get_motion is None:
            return "full"
        try:
            level = str(self._get_motion())
        except Exception:
            log.exception("tooltip motion level lookup failed")
            return "full"
        return level if level in ("full", "reduced", "off") else "full"

    def _refresh_motion(self) -> None:
        """Each fresh appearance reads the motion level again (the setting may have
        changed); a re-layout of a shown toolbar keeps the level it opened with."""
        if not self._is_shown():
            self._motion = self._current_motion()

    def _glide_active(self) -> bool:
        return self._motion == "full" and self._mode == "actions"

    def _wants_frames(self) -> bool:
        if self._ghost is not None and self._ghost.active:
            return True
        if not self._visible or self._form is None:
            return False
        return bool(
            self._pop is not None
            or self._geo_active
            or self._fade_t0
            or self._xfade is not None
            or self._chips_t0
            or self._press is not None
            or self._hl is not None
            or self._hover_moving()
            or self._hint.fading
            or self._needs_progress()
            or self._done is not None
            or bool(self._ink_runs)
        )

    def _sync_pump(self) -> None:
        """Frames run exactly while something moves (the frame callback stops them)."""
        if self._wants_frames():
            self._pump.start()

    def _on_frame(self) -> bool:
        """One animation frame on the UI thread; False when nothing moves any more."""
        now = _now()
        ghost = self._ghost is not None and self._ghost.step(now)
        form = self._form
        if not self._visible or form is None or form.IsDisposed:
            if not ghost:
                self._release_idle_surfaces()
            return ghost
        hint = self._hint.step(now)
        if self._rebase_clocks:
            # An opening starts with the first frame that can reach the screen: showing
            # and activating the window took ~100 ms in tests, longer than the whole
            # fade, which would then jump straight to its end.
            self._rebase_clocks = False
            first = now - 1.0 / 120.0
            if self._pop is not None:
                self._pop["t0"] = max(self._pop["t0"], first)
            if self._fade_t0:
                self._fade_t0 = max(self._fade_t0, first)
            if self._chips_t0:
                self._chips_t0 = max(self._chips_t0, first)
        pop = self._pop
        if pop is not None:
            t = now - pop["t0"]
            if t >= MORPH_S:
                self._pop = None
                self._apply_rect(self._target_rect)
            else:
                rect = pop_rect(pop["target"], pop["origin"], spring_progress(t, MORPH), pop["rise"])
                self._apply_rect(self._rect_from_float(*rect))
        elif self._geo_active and self._geo is not None:
            edges = [spring.value(now) for spring in self._geo]
            if all(spring.settled(now) for spring in self._geo):
                self._geo_active = False
                self._apply_rect(self._target_rect)
            else:
                self._apply_rect(self._rect_from_edges(*edges))
        if self._fade_t0:
            e = (now - self._fade_t0) / FADE_S
            if e >= 1.0:
                self._fade_t0 = 0.0
                form.Opacity = 1.0  # leaves the layered style: a plain window again
            else:
                form.Opacity = max(0.0, min(1.0, cubic_bezier(*EASE_OUT, e)))
        xf = self._xfade
        if xf is not None:
            if xf.get("fold"):
                done = not self._geo_active and (self._fold is None or self._fold["room"].settled(now))
            else:
                done = now - xf["t0"] >= xf["dur"]
            if xf.get("hold") is not None and (xf.get("empty") or done):
                self._apply_rect(xf["hold"])  # the old view has gone (reduced motion)
                xf["hold"] = None
            if done:
                self._xfade = None
                self._fold = None
        if self._chips_t0 and now - self._chips_t0 >= chips_duration(self._chip_count):
            self._chips_t0 = 0.0
        if self._press is not None and now - self._press["t0"] >= PRESS_S:
            self._press = None
        finished = False
        if self._done is not None and now - self._done["t0"] >= done_duration(self._motion):
            self._done = None
            finished = True  # one more frame paints the ring away (and the text box returns)
        hover = self._step_hover(now)
        highlight = self._step_highlight(now)
        ink = self._ink_step(now)
        ink_end = self._ink_was and not ink  # one more frame hands the text to the box
        self._ink_was = ink
        self._sync_boxes()
        moving = bool(
            self._pop is not None
            or self._geo_active
            or self._fade_t0
            or self._xfade is not None
            or self._chips_t0
            or self._press is not None
            or hover
            or highlight
            or self._done is not None
            or finished
            or ink
            or ink_end
        )
        progress = self._needs_progress()
        if moving or progress:
            # The beam runs round the whole edge, so progress repaints the window too; the
            # result text box is a child window and is left alone.
            form.Invalidate()
        if moving or progress:
            form.Update()  # paint now, inside this compositor frame
        self._pump.min_interval = 0.0 if (moving or ghost or hint) else PROGRESS_FRAME_S
        return moving or progress or ghost or hint

    # ---- hover, highlight, press ----------------------------------------------------

    def _hover_key(self) -> tuple[str, str] | None:
        if 0 <= self._hover_idx < len(self._rects):
            return _item_key(self._rects[self._hover_idx][4])
        return None

    def _hover_moving(self) -> bool:
        if self._motion == "off":
            return False
        target = self._hover_key()
        if target is not None and self._hover_t.get(target, 0.0) < 1.0:
            return True
        return any(v > 0.0 for k, v in self._hover_t.items() if k != target)

    def _step_hover(self, now: float) -> bool:
        """Move every button's hover level toward its goal; True while any moved."""
        if self._motion == "off" or not self._hover_moving():
            self._hover_last = 0.0
            return False
        dt = (now - self._hover_last) if self._hover_last else 1.0 / 120.0
        self._hover_last = now
        step = max(0.0, dt) / HOVER_S
        target = self._hover_key()
        if target is not None:
            self._hover_t.setdefault(target, 0.0)
        for key, value in list(self._hover_t.items()):
            goal = 1.0 if key == target else 0.0
            if value == goal:
                continue
            value = min(goal, value + step) if goal > value else max(goal, value - step)
            if value <= 0.0:
                del self._hover_t[key]
            else:
                self._hover_t[key] = value
        return True

    def _hover_level(self, idx: int, item: dict[str, Any]) -> float:
        if self._motion == "off":
            return 1.0 if idx == self._hover_idx else 0.0
        return self._hover_t.get(_item_key(item), 0.0)

    def _set_hover(self, idx: int) -> None:
        """Mouse moved onto / off a button: fade its colours (or switch them at once)
        and, at full motion, send the highlight gliding over."""
        self._sync_cursor(idx >= 0 or self._mode == "notice")
        if idx == self._hover_idx:
            return
        # A fade that starts now measures its first step from now, not from whenever
        # the last one ended.
        if not self._hover_moving():
            self._hover_last = _now()
        self._hover_idx = idx
        form = self._form
        if form is None or form.IsDisposed:
            return
        self._plan_hint()
        if self._motion == "off":
            form.Invalidate()
            return
        self._sync_pump()

    # ---- the hint of a button ---------------------------------------------------------

    def _hinted(self) -> tuple[str, str]:
        """The hint of the button under the pointer. Only the action bar's have one."""
        if self._mode != "actions" or not self._visible or not 0 <= self._hover_idx < len(self._rects):
            return "", ""
        return button_hint(self._rects[self._hover_idx][4])

    def _plan_hint(self) -> None:
        self._hint.plan(self._show_hint if self._hinted()[0] else None)

    def _show_hint(self) -> None:
        text, key = self._hinted()
        if not text or self._dragging:
            return
        res = self._paint_resources()
        left, top = self._target_rect[:2]
        rx, ry, rw, rh, _it = self._rects[self._hover_idx]
        a = self._anchor
        work = self._user_work or (
            int(a.get("workLeft", 0)), int(a.get("workTop", 0)), int(a.get("workRight", 1920)), int(a.get("workBottom", 1080)),
        )
        if self._hint.put(
            text, key, (left + rx, top + ry, left + rx + rw, top + ry + rh), work, self._above,
            rgb=res.rgb, measure=self._text_w, draw=self._draw_texts, scale=self._dpi_scale, dpi_scale=self._dpi / 96.0,
            light=res.light, fades=self._motion != "off",
        ):
            self._sync_pump()

    def _hl_target(self) -> tuple[tuple[str, str], tuple[int, int, int, int]] | None:
        """(key, rect) of the chip the highlight belongs on: the pressed one, else the
        hovered one; None when it should fade out."""
        press = self._press
        if press is not None:
            for rx, ry, rw, rh, it in self._rects:
                if it["kind"] in GLIDE_KINDS and _item_key(it) == press["key"]:
                    return press["key"], (rx, ry, rw, rh)
        if 0 <= self._hover_idx < len(self._rects):
            rx, ry, rw, rh, it = self._rects[self._hover_idx]
            if it["kind"] in GLIDE_KINDS:
                return _item_key(it), (rx, ry, rw, rh)
        return None

    def _step_highlight(self, now: float) -> bool:
        """Glide the highlight toward its chip and fade it in / out; True while moving."""
        if not self._glide_active():
            self._hl = None
            return False
        target = self._hl_target()
        hl = self._hl
        if target is not None:
            key, (x, y, w, h) = target
            if hl is None or hl["alpha"] <= 0.0:
                # Hidden: appear on the chip (fading in) rather than fly in from afar.
                hl = self._hl = {
                    "x": SpringValue(x, GLIDE, now),
                    "y": SpringValue(y, GLIDE, now),
                    "w": SpringValue(w, GLIDE, now),
                    "h": SpringValue(h, GLIDE, now),
                    "alpha": 0.0,
                    "key": key,
                    "t": now,
                }
            elif hl["key"] != key:
                for name, value in (("x", x), ("y", y), ("w", w), ("h", h)):
                    hl[name].set_target(value, now)
                hl["key"] = key
            goal = 1.0
        else:
            if hl is None:
                return False
            goal = 0.0
        dt = max(0.0, now - hl["t"])
        hl["t"] = now
        alpha = hl["alpha"]
        step = dt / HL_FADE_S
        alpha = min(goal, alpha + step) if goal > alpha else max(goal, alpha - step)
        hl["alpha"] = alpha
        if alpha <= 0.0 and goal == 0.0:
            self._hl = None
            return True  # one more frame to paint it away
        settled = all(hl[name].settled(now) for name in ("x", "y", "w", "h"))
        return alpha != goal or not settled

    def _start_press(self, item: dict[str, Any]) -> None:
        """Pressed (mouse or key): the highlight / button squeezes in and springs back.
        A view change or hide right after shows the pressed pose in its snapshot."""
        if self._motion != "full" or not item.get("clickable", True):
            return
        now = _now()
        key = _item_key(item)
        self._press = {"key": key, "t0": now}
        if self._glide_active() and item.get("kind") in GLIDE_KINDS:
            for rx, ry, rw, rh, it in self._rects:
                if _item_key(it) == key:
                    hl = self._hl
                    if hl is None:
                        hl = self._hl = {
                            "x": SpringValue(rx, GLIDE, now),
                            "y": SpringValue(ry, GLIDE, now),
                            "w": SpringValue(rw, GLIDE, now),
                            "h": SpringValue(rh, GLIDE, now),
                        }
                    else:
                        for name, value in (("x", rx), ("y", ry), ("w", rw), ("h", rh)):
                            hl[name].snap(value, now)
                    hl.update(alpha=1.0, key=key, t=now)
                    break
        self._sync_pump()

    def _press_kind(self, kind: str) -> None:
        for _rx, _ry, _rw, _rh, it in self._rects:
            if it.get("kind") == kind:
                self._start_press(it)
                return

    def _press_scale_of(self, item: dict[str, Any], depth: float, now: float, pose: bool) -> float:
        press = self._press
        if press is None or self._motion != "full" or press["key"] != _item_key(item):
            return 1.0
        return depth if pose else press_scale(now - press["t0"], depth)

    # ---- actions --------------------------------------------------------------------

    def _action_items(self) -> list[dict[str, Any]]:
        return [a for a in self._last_actions[:9] if str(a.get("id", ""))]

    def _run_action(self, action_id: str) -> None:
        if not action_id:
            return
        self._last_action_id = action_id
        self._on_select_action(action_id, self._text)

    def _forget_lookups(self) -> None:
        """Back to the selected text itself: what another action works on."""
        if self._word_trail:
            self._text = self._word_trail[0][0]
            self._word_trail = []

    def _word_view(self) -> bool:
        """The card is (or is about to be) a dictionary entry."""
        return self._word is not None or self._drawn is not None or (self._pending and self._word_run)

    def _cancel_if_streaming(self) -> None:
        if self._streaming and self._on_cancel_busy:
            self._streaming = False
            self._on_cancel_busy()

    def _ensure_form(self) -> Any:
        if self._form is not None and not self._form.IsDisposed:
            return self._form

        import clr  # type: ignore

        clr.AddReference("System.Windows.Forms")
        clr.AddReference("System.Drawing")
        import System.Drawing as Drawing  # type: ignore
        import System.Reflection as Reflection  # type: ignore
        import System.Windows.Forms as WF  # type: ignore

        form = WF.Form()
        form.FormBorderStyle = getattr(WF.FormBorderStyle, "None")
        form.ShowInTaskbar = False
        form.StartPosition = WF.FormStartPosition.Manual
        form.KeyPreview = True
        form.BackColor = Drawing.ColorTranslator.FromHtml("#141923")

        try:
            prop = form.GetType().GetProperty(
                "DoubleBuffered",
                Reflection.BindingFlags.Instance | Reflection.BindingFlags.NonPublic,
            )
            if prop is not None:
                prop.SetValue(form, True, None)
        except Exception:
            pass

        def _on_paint(_sender: Any, e: Any) -> None:
            try:
                clip = e.ClipRectangle
                size = form.ClientSize
                if clip.X <= 0 and clip.Y <= 0 and clip.Right >= size.Width and clip.Bottom >= size.Height:
                    self._paint_clip = None
                else:
                    self._paint_clip = (int(clip.X), int(clip.Y), int(clip.Right), int(clip.Bottom))
                self._paint(e.Graphics)
            except Exception:
                self._paint_errors += 1
                if self._paint_errors <= 3:
                    log.exception("FloatingSelectionTooltip paint failed")

        @_guarded
        def _on_mouse_move(_sender: Any, e: Any) -> None:
            if self._mode == "notice":
                self._notice_held = True
            start = self._drag_from
            if start is not None:
                pt = get_cursor_point() or start
                # Past 4 px a press becomes a move, so a click stays a click (the move
                # loop starts only while the button is really still down).
                if abs(pt[0] - start[0]) >= 4 or abs(pt[1] - start[1]) >= 4:
                    self._drag_from = None
                    self._begin_drag()
                    return
            self._set_hover(self._hit_test(int(e.X), int(e.Y)))

        @_guarded
        def _on_mouse_leave(_sender: Any, _e: Any) -> None:
            if self._mode == "notice" and self._notice_held:
                self._notice_held = False
                self._notice_deadline = max(self._notice_deadline, _now() + NOTICE_HOLD_S)
            self._set_hover(-1)

        @_guarded
        def _on_mouse_down(_sender: Any, e: Any) -> None:
            self._hint.drop()
            if e.Button != WF.MouseButtons.Left:
                return
            idx = self._hit_test(int(e.X), int(e.Y))
            if idx < 0 and self._mode == "notice":
                self._open_notice()  # the whole card opens, not only its button
                return
            if idx < 0 and self._mode != "toast":
                # Not a button: the press may become a move (out of the selection's way).
                self._drag_from = get_cursor_point()
                return
            if idx >= 0:
                item = self._rects[idx][4]
                self._start_press(item)
                self._trigger_item(item)

        @_guarded
        def _on_mouse_up(_sender: Any, _e: Any) -> None:
            self._drag_from = None

        @_guarded
        def _on_key_down(_sender: Any, e: Any) -> None:
            self._hint.drop()
            code = int(e.KeyCode)
            if e.KeyCode == WF.Keys.Escape:
                if self._mode == "busy" and self._on_cancel_busy:
                    self._on_cancel_busy()
                self._hide_on_ui_thread(restore_prev=True)
                return
            if self._mode == "empty":
                # Nothing selected: Enter opens the main window, Ctrl+V takes the clipboard.
                mods = int(e.Modifiers)
                kind = ""
                if e.KeyCode == WF.Keys.Return and mods == 0:
                    kind = "window"
                elif e.KeyCode == WF.Keys.V and mods == int(WF.Keys.Control) and self._empty_clip:
                    kind = "clip"
                if kind:
                    e.Handled = True
                    e.SuppressKeyPress = True
                    self._press_kind(kind)
                    self._trigger_item({"kind": kind})
                return
            if int(e.Modifiers) != 0:
                return  # leave Ctrl+C / Ctrl+A etc. to the result text box
            num = -1
            if 49 <= code <= 57:  # D1..D9
                num = code - 49
            elif 97 <= code <= 105:  # NumPad1..NumPad9
                num = code - 97
            if self._mode == "actions":
                if e.KeyCode == WF.Keys.Return:
                    num = 0  # Enter runs the first action (the highlighted chip)
                    e.Handled = True
                    e.SuppressKeyPress = True
                if num >= 0:
                    action_items = [it for it in self._items if it["kind"] == "action"]
                    if num < len(action_items):
                        self._start_press(action_items[num])
                        self._trigger_item(action_items[num])
                elif e.KeyCode == WF.Keys.S and any(r[4].get("kind") == "speak_sel" for r in self._rects):
                    e.Handled = True
                    e.SuppressKeyPress = True
                    self._press_kind("speak_sel")
                    self._trigger_item({"kind": "speak_sel"})
                return
            if self._mode not in ("result", "error"):
                return
            # Result / error card: 1-9 runs another action on the same text,
            # R retries, O toggles the original text, S reads the result aloud.
            if self._drawn is not None and self._drawn_key(int(e.KeyCode)):
                e.Handled = True
                e.SuppressKeyPress = True
                return
            if num >= 0:
                items = self._action_items()
                if num < len(items):
                    e.Handled = True
                    e.SuppressKeyPress = True
                    self._forget_lookups()
                    self._run_action(str(items[num].get("id", "")))
                return
            if e.KeyCode == WF.Keys.R:
                e.Handled = True
                e.SuppressKeyPress = True
                self._press_kind("retry")
                self._trigger_item({"kind": "retry"})
            elif e.KeyCode == WF.Keys.Back and self._mode == "result" and self._word_trail:
                e.Handled = True
                e.SuppressKeyPress = True
                self._press_kind("back")
                self._trigger_item({"kind": "back"})
            elif e.KeyCode == WF.Keys.O and self._mode == "result" and not self._word_view():
                e.Handled = True
                e.SuppressKeyPress = True
                self._press_kind("orig")
                self._trigger_item({"kind": "orig"})
            elif e.KeyCode == WF.Keys.S and self._mode == "result" and not self._pending and self._drawn is None:
                e.Handled = True
                e.SuppressKeyPress = True
                self._press_kind("speak")
                self._trigger_item({"kind": "speak"})

        @_guarded
        def _on_mouse_wheel(_sender: Any, e: Any) -> None:
            if self._mode == "result" and isinstance(self._drawn, TextDiff):
                self._scroll_drawn(-WHEEL_LINES if int(e.Delta) > 0 else WHEEL_LINES)

        @_guarded
        def _on_deactivate(_sender: Any, _e: Any) -> None:
            # A run that has not answered yet stays up (busy pill, or a card waiting).
            if not self._visible or self._mode in ("busy", "toast", "notice", "reading") or self._pending:
                return
            shown_at = self._shown_at
            # Read WinForms Handle on the UI thread before handing off to a worker thread.
            tip_hwnd = 0
            try:
                if self._form is not None and not self._form.IsDisposed:
                    tip_hwnd = int(self._form.Handle.ToInt64())
            except Exception:
                pass

            def _check_blur() -> None:
                remaining = 0.22 - (_now() - shown_at)
                if remaining > 0:
                    time.sleep(remaining)
                else:
                    time.sleep(0.05)
                if (
                    not self._visible
                    or self._mode in ("busy", "toast", "notice", "reading")
                    or self._pending
                    or self._shown_at != shown_at
                ):
                    return
                fg_hwnd, fg_pid = get_foreground_info()
                if tip_hwnd and fg_hwnd == tip_hwnd:
                    return
                if fg_hwnd and self._should_ignore_blur is not None:
                    try:
                        ignore = bool(self._should_ignore_blur(fg_hwnd, fg_pid))
                    except Exception:
                        ignore = False
                    if ignore:
                        log.info("tooltip ignored blur: transient focus thief (pid=%s)", fg_pid)
                        if tip_hwnd and self._visible:
                            force_foreground("", always_on_top=True, hwnd=tip_hwnd)
                        return
                self.hide(restore_prev=False)

            threading.Thread(target=_check_blur, daemon=True, name="TooltipBlurCheck").start()

        form.Paint += _on_paint
        form.MouseMove += _on_mouse_move
        form.MouseLeave += _on_mouse_leave
        form.MouseDown += _on_mouse_down
        form.MouseUp += _on_mouse_up
        form.KeyDown += _on_key_down
        form.MouseWheel += _on_mouse_wheel
        form.Deactivate += _on_deactivate

        boxes = []
        for _ in range(2):
            box = WF.TextBox()
            box.Multiline = True
            box.ReadOnly = True
            box.WordWrap = True
            box.BorderStyle = getattr(WF.BorderStyle, "None")
            box.ScrollBars = getattr(WF.ScrollBars, "None")
            box.TabStop = False
            box.Visible = False
            form.Controls.Add(box)
            boxes.append(box)
        self._result_box, self._orig_box = boxes
        self._box_bounds = {}
        self._box_font_key = None

        self._handlers = (
            _on_paint,
            _on_mouse_move,
            _on_mouse_leave,
            _on_mouse_down,
            _on_mouse_up,
            _on_key_down,
            _on_mouse_wheel,
            _on_deactivate,
        )
        self._form = form
        self._cursor_hand = False  # a new form starts with the arrow
        self._form_hwnd = int(form.Handle.ToInt64())
        # Not form.TopMost: WinForms then calls SetWindowPos without SWP_NOACTIVATE while it
        # creates the window, which took the keyboard focus before anything was shown (the
        # first reading pill, toast or notice: Ctrl+C no longer reached the user's app).
        _user32.SetWindowPos(
            self._form_hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
        )
        bounds = form.Bounds
        self._win_rect = (int(bounds.X), int(bounds.Y), int(bounds.Width), int(bounds.Height))
        self._form_bg = None
        return form

    def _begin_drag(self) -> None:
        """On the UI thread, the left button still down: move the toolbar with Windows' own
        move loop (returns once the button is released). Where it is left, it stays: later
        views (the answer, another action, 原文) keep that place, inside the work area of
        the monitor it was left on."""
        form = self._form
        if form is None or form.IsDisposed or not self._visible:
            return
        # Settle the window first: an opening or a morph would fight the move.
        if self._pop is not None or self._geo_active:
            self._pop = None
            self._geo_active = False
            self._apply_rect(self._target_rect)
        hwnd = int(form.Handle.ToInt64())
        self._dragging = True
        try:
            moved = begin_caption_drag(hwnd)
        finally:
            self._dragging = False
        if not moved:
            return
        x, y, w, h = self._real_rect()
        self._win_rect = (x, y, w, h)
        rects = get_window_monitor_rects(hwnd)
        self._user_work = clear_autohide_taskbars(*rects) if rects else None
        self._user_pos = (x, y)
        self._target_rect = (x, y, w, h)
        log.info("tooltip moved by the user")
        self._follow_monitor_dpi(get_monitor_dpi(int(_user32.MonitorFromWindow(wintypes.HWND(hwnd), 2) or 0)))

    def _follow_monitor_dpi(self, dpi: int) -> None:
        """Dragged onto a monitor of another scale: lay the current view out again at that
        scale (WinForms here ignores WM_DPICHANGED, so it stayed too big or too small)."""
        dpi = max(96, int(dpi))
        if dpi == self._dpi:
            return
        self._anchor["dpi"] = dpi
        if self._user_work:
            for key, value in zip(("workLeft", "workTop", "workRight", "workBottom"), self._user_work):
                self._anchor[key] = int(value)
        self._dpi_scale *= dpi / self._dpi
        self._dpi = dpi
        if self._mode == "actions":
            self._show_on_ui_thread(self._text, self._last_actions, self._anchor, self._skin_id, self._ui_zoom)
        elif self._mode == "result":
            self._relayout_result()
        else:
            started = self._busy_started
            self._show_status_on_ui_thread(self._mode, self._status_text)
            self._busy_started = started

    def _real_rect(self) -> tuple[int, int, int, int]:
        """Where the window really is (the move loop moves it behind our back)."""
        rect = wintypes.RECT()
        form = self._form
        if form is not None and not form.IsDisposed and _user32.GetWindowRect(
            int(form.Handle.ToInt64()), ctypes.byref(rect)
        ):
            return (int(rect.left), int(rect.top), int(rect.right - rect.left), int(rect.bottom - rect.top))
        return self._win_rect

    def _sync_cursor(self, hand: bool) -> None:
        """A hand over a button, and over the whole of a notice (a click opens it)."""
        form = self._form
        if hand == self._cursor_hand or form is None or form.IsDisposed:
            return
        import System.Windows.Forms as WF  # type: ignore

        self._cursor_hand = hand
        form.Cursor = WF.Cursors.Hand if hand else WF.Cursors.Default

    def _hit_test(self, x: int, y: int) -> int:
        xf = self._xfade
        if xf is not None and xf.get("hold") is not None:
            return -1  # the old view is fading out over a window not yet laid out anew
        w, h = self._client_size()
        if self._pop is not None:
            # Popping in: the view is drawn scaled to the window.
            lw, lh = self._layout_size
            if w > 0 and h > 0:
                x, y = x * lw / w, y * lh / h
            rects = self._rects
        else:
            rects = self._live_rects(w, h)
        for i, (rx, ry, rw, rh, item) in enumerate(rects):
            if item.get("clickable", True) and rx <= x <= rx + rw and ry <= y <= ry + rh:
                return i
        return -1

    def _trigger_item(self, item: dict[str, Any]) -> None:
        text = self._text
        kind = item["kind"]
        if kind == "retry":
            self._run_action(self._last_action_id)
            return
        if kind == "switch":
            self._cancel_if_streaming()
            self._forget_lookups()
            self._show_on_ui_thread(
                self._text, self._last_actions, self._anchor, self._skin_id, self._ui_zoom
            )
            return
        if kind == "orig":
            if self._mode == "result":
                self._orig_expanded = not self._orig_expanded
                self._relayout_result()
            return
        if kind in SPEECH_KINDS:
            self._toggle_speech(kind)
            return
        if kind == "change":
            if isinstance(self._drawn, TextDiff):
                self._drawn.toggle(int(item["piece"]))
                self._relayout_result()
            return
        if kind == "form":
            self._drawn_form = int(item["form"])
            self._relayout_result()
            return
        if kind == "lookup":
            # Another word of the entry: looked up in its place, with a way back.
            if self._word is None or self._streaming:
                return
            self._word_trail.append((self._text, self._word, self._result_text, self._result_elapsed))
            self._word_hold = int(self._box_info.get("body_h", 0))
            self._text = str(item["word"])
            self._run_action(self._last_action_id)
            return
        if kind == "back":
            if not self._word_trail:
                return
            self._cancel_if_streaming()
            self._stop_speech()
            self._text, word, result, elapsed = self._word_trail.pop()
            self._word_hold = 0
            self._done = None
            self._show_result_on_ui_thread(self._status_text, result, False, elapsed, word=word, settled=True)
            return
        if kind == "continue":
            self._cancel_if_streaming()
            result, title = self._word.plain() if self._word else self._result_text, self._status_text
            follow_up = self._on_continue_result(text, result, title) if self._on_continue_result else None
            self._hide_on_ui_thread(restore_prev=False)
            if follow_up:
                follow_up()
            return
        if kind == "cancel":
            if self._on_cancel_busy:
                self._on_cancel_busy()
            self._hide_on_ui_thread(restore_prev=True)
            return
        if kind == "close":
            self._hide_on_ui_thread(restore_prev=True)
            return
        if kind == "open":
            self._open_notice()
            return
        if kind == "clip":
            clip = self._empty_clip
            if clip:
                self._orig_expanded = False
                self._result_elapsed = None
                self._show_custom = True
                self._show_on_ui_thread(clip, self._empty_actions, self._anchor, self._skin_id, self._ui_zoom)
            return
        if kind == "window":
            on_window = self._empty_on_window
            self._empty_on_window = None
            self._hide_on_ui_thread(restore_prev=False)
            if on_window is not None:
                on_window()
            return
        if kind == "copy":
            if self._on_copy_result:
                self._on_copy_result(self._result_text)
            item["label"] = "已複製"
            item["copied"] = True
            token = object()
            item["copied_token"] = token
            if self._form is not None and not self._form.IsDisposed:
                self._form.Invalidate()

            def _revert() -> None:
                time.sleep(1.5)
                form = self._form
                if form is None or form.IsDisposed:
                    return
                try:
                    from System import Action  # type: ignore

                    def _ui() -> None:
                        changed = False
                        # Streamed re-layouts rebuild self._rects and copy copied_token onto
                        # the new copy button dict, so update every matching dict in self._rects.
                        if item.get("copied_token") is token:
                            item["label"] = "複製"
                            item["copied"] = False
                            changed = True
                        for _rx, _ry, _rw, _rh, cur in self._rects:
                            if cur.get("kind") == "copy" and cur.get("copied_token") is token:
                                cur["label"] = "複製"
                                cur["copied"] = False
                                changed = True
                        if changed and self._form is not None and not self._form.IsDisposed:
                            self._form.Invalidate()

                    form.BeginInvoke(Action(_ui))
                except Exception:
                    pass

            threading.Thread(target=_revert, daemon=True, name="TooltipCopiedRevert").start()
            return
        if kind in ("paste", "replace"):
            result = self._result_text
            self._hide_on_ui_thread(restore_prev=False)
            if self._on_paste_result:
                self._on_paste_result(result)
            return
        if kind == "custom":
            self._hide_on_ui_thread(restore_prev=False)
            self._on_custom(text)
            return
        if kind == "action":
            self._stop_speech()  # its button is gone in the next view
            self._last_action_id = str(item["id"])
            # Let app decide whether to morph tooltip into inline busy pill (replace mode)
            # or hide tooltip and open Flit (chat mode).
            self._on_select_action(str(item["id"]), text)

    def _release_idle_surfaces(self) -> None:
        """Free cached DIB backing surfaces while the tooltip is hidden and idle."""
        for surf in (*self._surfaces.values(), *self._snaps):
            if surf is not None:
                surf.dispose()
        self._surfaces = {}
        self._snaps = [None, None]
        if self._ghost is not None and not self._ghost.active:
            self._ghost.release_buffers()
        self._hint.release_buffers()

    def _hide_on_ui_thread(self, restore_prev: bool = False) -> None:
        form = self._form
        if not self._visible and (form is None or form.IsDisposed or not form.Visible):
            return
        # Always cancel an in-flight stream when the tooltip is dismissed (including
        # blur-hide), so late chunks cannot pop the dismissed card back on screen; a
        # partial already waiting for this thread is dropped with it.
        self._hint.drop()
        self._drop_pending_stream()
        self._cancel_if_streaming()
        self._stop_speech()
        # Hiding is always instant (focus goes straight back to the target app); the
        # exit plays on a stand-in window.
        if self._motion != "off" and self._is_shown():
            try:
                self._start_ghost()
            except Exception:
                log.exception("tooltip afterimage failed")
        self._visible = False
        self._streaming = False
        self._hover_idx = -1
        self._hover_t = {}
        self._hl = None
        self._press = None
        self._pop = None
        self._xfade = None
        self._fold = None
        self._geo_active = False
        self._fade_t0 = 0.0
        self._chips_t0 = 0.0
        self._done = None
        self._pending = False
        self._word = None
        self._drawn = None
        self._word_trail = []
        self._word_hold = 0
        self._word_ops = []
        self._drag_from = None
        self._ink_runs = []
        self._ink_text = ""
        self._ink_was = False
        self._rebase_clocks = False
        if form is not None and not form.IsDisposed:
            try:
                form.Hide()
            except Exception:
                pass
            try:
                if form.Opacity < 1.0:
                    form.Opacity = 1.0
            except Exception:
                pass
        if self._ghost is None or not self._ghost.active:
            self._release_idle_surfaces()
        self._sync_pump()
        if restore_prev:
            self._on_dismiss(True)

    def _start_ghost(self) -> None:
        form = self._form
        w, h = self._client_size()
        if w < 2 or h < 2:
            return
        if self._ghost is None:
            self._ghost = _Afterimage()
        ghost = self._ghost
        if not ghost.ensure_window():
            return
        src = ghost.source(w, h)
        self._render_snapshot(src, w, h, overlay=True)
        rect = (self._win_rect[0], self._win_rect[1], w, h)
        light = bool(self._palette.get("light"))
        dwm_scale = self._dpi / 96.0  # Windows scales its corners and shadow by DPI only
        ghost.start(
            rect,
            self._origin_for(rect, self._above),
            shrink=self._motion == "full",
            alpha0=float(form.Opacity),
            corner=DWM_CORNER_DIP * dwm_scale,
            border=DWM_BORDER_LIGHT if light else DWM_BORDER_DARK,
            now=_now(),
            scale=dwm_scale,
            light=light,
        )

    # ---- drawing resources ----------------------------------------------------------

    def _first_installed(self, candidates: tuple[str, ...]) -> str:
        """The first installed family of `candidates`, or "" (lookups are cached)."""
        known = self._installed_fonts
        for name in candidates:
            if name not in known:
                known[name] = _font_installed(name)
            if known[name]:
                return name
        return ""

    def _resolve_font_families(self) -> tuple[str, str]:
        if self._font_label_family and self._font_mono_family:
            return self._font_label_family, self._font_mono_family
        self._font_label_family = self._first_installed(LABEL_FONTS) or "Microsoft JhengHei UI"
        self._font_mono_family = self._first_installed(MONO_FONTS) or "Consolas"
        return self._font_label_family, self._font_mono_family

    def _make_icon_font(self) -> Any | None:
        """12px (DIP) icon font matching the Web UI's 12px Lucide icons, or None when
        neither Segoe Fluent Icons (Win11) nor Segoe MDL2 Assets (Win10) exists."""
        import System.Drawing as Drawing  # type: ignore

        if self._font_icon_family is None:
            self._font_icon_family = self._first_installed(ICON_FONTS)
        if not self._font_icon_family:
            return None
        size = float(max(10.0, 12.0 * self._dpi_scale))
        return Drawing.Font(self._font_icon_family, size, Drawing.FontStyle.Regular, Drawing.GraphicsUnit.Pixel)

    def _paint_resources(self) -> _PaintRes:
        """Fonts, HFONTs, colours and GDI+ objects for the current scale and skin."""
        import System.Drawing as Drawing  # type: ignore

        pal = self._palette
        key = (self._dpi_scale, id(pal))
        old = self._res
        if old is not None and old.key == key:
            return old
        res = _PaintRes()
        res.key = key
        s = self._dpi_scale
        px = Drawing.GraphicsUnit.Pixel
        label_fam, mono_fam = self._resolve_font_families()
        res.fonts["label"] = Drawing.Font(label_fam, float(max(11.0, 13.0 * s)), Drawing.FontStyle.Regular, px)
        res.fonts["word"] = Drawing.Font(label_fam, float(max(15.0, 18.0 * s)), Drawing.FontStyle.Bold, px)
        res.fonts["num"] = Drawing.Font(mono_fam, float(max(9.5, 11.0 * s)), Drawing.FontStyle.Bold, px)
        res.fonts["close"] = Drawing.Font(label_fam, float(max(12.0, 14.5 * s)), Drawing.FontStyle.Regular, px)
        icon = self._make_icon_font()
        if icon is not None:
            res.fonts["icon"] = icon
        for name, font in res.fonts.items():
            res.hfonts[name] = int(font.ToHfont().ToInt64())
        res.light = bool(pal.get("light"))
        rgb = palette_rgb(pal)
        res.rgb = rgb
        res.brush = Drawing.SolidBrush(Drawing.Color.Black)
        res.pen = Drawing.Pen(Drawing.Color.Black, 1.0)
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore

        rp = Drawing.Pen(Drawing.Color.Black, 1.0)
        rp.StartCap = Drawing2D.LineCap.Round
        rp.EndCap = Drawing2D.LineCap.Round
        rp.LineJoin = Drawing2D.LineJoin.Round
        res.round_pen = rp
        fmt = Drawing.StringFormat(Drawing.StringFormat.GenericTypographic)
        fmt.LineAlignment = Drawing.StringAlignment.Center
        fmt.FormatFlags = fmt.FormatFlags | Drawing.StringFormatFlags.NoWrap
        fmt.Trimming = getattr(Drawing.StringTrimming, "None")
        res.fmt = fmt
        if self._measure_dc and self._measure_font0:
            _gdi32.SelectObject(self._measure_dc, self._measure_font0)
        self._measure_cache.clear()
        self._res = res
        if old is not None:
            old.dispose()
        return res

    def _ov(self) -> dict[str, Any]:
        """Explicit overloads of the hot GDI+ calls (pythonnet's own overload lookup
        costs more than the call: ~75 us against ~10 us)."""
        ov = self._ovl
        if ov is None:
            import System  # type: ignore
            import System.Drawing as Drawing  # type: ignore

            single, int32 = System.Single, System.Int32
            ov = self._ovl = {
                "fill_rect": Drawing.Graphics.FillRectangle.Overloads[Drawing.Brush, single, single, single, single],
                "fill_ellipse": Drawing.Graphics.FillEllipse.Overloads[Drawing.Brush, single, single, single, single],
                "draw_rect": Drawing.Graphics.DrawRectangle.Overloads[Drawing.Pen, int32, int32, int32, int32],
                "draw_line": Drawing.Graphics.DrawLine.Overloads[Drawing.Pen, single, single, single, single],
                "draw_arc": Drawing.Graphics.DrawArc.Overloads[
                    Drawing.Pen, single, single, single, single, single, single
                ],
            }
        return ov

    def _gcol(self, rgb: tuple[int, int, int], a: int = 255) -> Any:
        key = (rgb, a)
        col = self._colors.get(key)
        if col is None:
            import System.Drawing as Drawing  # type: ignore

            if len(self._colors) > 1024:
                self._colors.clear()
            col = Drawing.Color.FromArgb(int(a), int(rgb[0]), int(rgb[1]), int(rgb[2]))
            self._colors[key] = col
        return col

    def _round_path(self, x: float, y: float, w: float, h: float, r: float) -> Any:
        key = (round(x, 2), round(y, 2), round(w, 2), round(h, 2), round(r, 2))
        path = self._paths.get(key)
        if path is None:
            if len(self._paths) >= 160:
                self._clear_paths()
            path = _make_round_path(x, y, w, h, r)
            self._paths[key] = path
        return path

    def _clear_paths(self) -> None:
        for path in self._paths.values():
            try:
                path.Dispose()
            except Exception:
                pass
        self._paths = {}

    def _mdc(self) -> int:
        if not self._measure_dc:
            self._measure_dc = int(_gdi32.CreateCompatibleDC(None) or 0)
        return self._measure_dc

    def _select_measure_font(self, font: str) -> int:
        res = self._res or self._paint_resources()
        hfont = res.hfonts.get(font, 0)
        dc = self._mdc()
        if not dc or not hfont:
            return 0
        prev = _gdi32.SelectObject(dc, hfont)
        if not self._measure_font0:
            self._measure_font0 = int(prev or 0)
        return dc

    def _text_w(self, font: str, text: str, cache: bool = True) -> int:
        """Single-line width in px (what TextRenderer.MeasureText with NoPadding gave)."""
        key = (font, text)
        if cache:
            hit = self._measure_cache.get(key)
            if hit is not None:
                return hit
        dc = self._select_measure_font(font)
        if not dc:
            return 0
        rect = wintypes.RECT(0, 0, 1 << 20, 1 << 12)
        _user32.DrawTextW(dc, text, -1, ctypes.byref(rect), DT_CALCRECT | DT_SINGLELINE | DT_NOPREFIX)
        width = max(0, int(rect.right - rect.left))
        if cache:
            if len(self._measure_cache) > 512:
                self._measure_cache.clear()
            self._measure_cache[key] = width
        return width

    def _text_h(self, font: str, text: str, width: int) -> int:
        """Height of `text` wrapped like the result text box at `width` px."""
        dc = self._select_measure_font(font)
        if not dc:
            return 0
        rect = wintypes.RECT(0, 0, max(1, int(width)), 0)
        _user32.DrawTextW(dc, text or " ", -1, ctypes.byref(rect), DT_CALCRECT | DT_BODY)
        return max(0, int(rect.bottom - rect.top))

    def _box_font_for_scale(self) -> Any:
        """The result text boxes' font (their own: the paint fonts get rebuilt)."""
        import System.Drawing as Drawing  # type: ignore

        label_fam, _ = self._resolve_font_families()
        key = (self._dpi_scale, label_fam)
        if self._box_font is None or self._box_font_key != key:
            font = Drawing.Font(
                label_fam, float(max(11.0, 13.0 * self._dpi_scale)), Drawing.FontStyle.Regular,
                Drawing.GraphicsUnit.Pixel,
            )
            for box in (self._result_box, self._orig_box):
                if box is not None and not box.IsDisposed:
                    box.Font = font
            old = self._box_font
            self._box_font = font
            self._box_font_key = key
            self._box_bounds = {}
            if old is not None:
                try:
                    old.Dispose()
                except Exception:
                    pass
        return self._box_font

    @staticmethod
    def _theme_scrollbar(box: Any, ground: str) -> None:
        """The system scrollbar in dark on a dark skin (it was a white strip on the card).
        Set again on every layout: changing ScrollBars creates a new control."""
        r, g, b = (int(ground[i:i + 2], 16) for i in (1, 3, 5))
        dark = 0.299 * r + 0.587 * g + 0.114 * b < 128
        _uxtheme.SetWindowTheme(int(box.Handle.ToInt64()), "DarkMode_Explorer" if dark else "Explorer", None)

    @staticmethod
    def _edit_margins(box: Any, right: int = 0) -> None:
        """No inner margins but the free room of a scrollbar (`right`): the text sits exactly where a snapshot of the card draws it
        (the margins come back whenever the edit control is re-created)."""
        try:
            _user32.SendMessageW(int(box.Handle.ToInt64()), EM_SETMARGINS, EC_LEFTMARGIN | EC_RIGHTMARGIN, int(right) << 16)
        except Exception:
            pass

    # ---- geometry -------------------------------------------------------------------

    def _client_size(self) -> tuple[int, int]:
        w, h = self._win_rect[2], self._win_rect[3]
        if w > 0 and h > 0:
            return w, h
        form = self._form
        if form is None or form.IsDisposed:
            return 0, 0
        size = form.ClientSize
        return int(size.Width), int(size.Height)

    def _live_rects(self, w: int | None = None, h: int | None = None) -> list[tuple[Any, Any, Any, Any, dict[str, Any]]]:
        """The layout at the window's current size (anchored items follow its edges)."""
        if w is None or h is None:
            w, h = self._client_size()
        lw, lh = self._layout_size
        dx, dy = w - lw, h - lh
        if self._fold is not None:
            return fold_rects(
                self._rects, dx, dy, int(round(self._fold["room"].value(_now()))),
                self._fold["y"], self._fold["gap"], self._fold["body_gap"],
            )
        if not dx and not dy:
            return list(self._rects)
        out = []
        for x, y, rw, rh, it in self._rects:
            ax, ay = it.get("ax"), it.get("ay")
            if ax == "r":
                x += dx
            elif ax == "s":
                rw = max(0, rw + dx)
            if ay == "b":
                y += dy
            elif ay == "s":
                rh = max(0, rh + dy)
            out.append((x, y, rw, rh, it))
        return out

    def _place(self, total_w: int, total_h: int) -> tuple[int, int, bool]:
        """Where a window of this size goes: centred above the selection, or below it
        when there is no room; where the user left it once moved; (x, y, above)."""
        sc = self._sc

        if self._dragging:
            x, y, _w, _h = self._real_rect()  # being moved: grow where it is now
            return x, y, self._above
        if self._user_pos is not None:
            work = self._user_work or (
                int(self._anchor.get("workLeft", 0)),
                int(self._anchor.get("workTop", 0)),
                int(self._anchor.get("workRight", 1920)),
                int(self._anchor.get("workBottom", 1080)),
            )
            x, y = clamp_to_work(self._user_pos[0], self._user_pos[1], total_w, total_h, work, sc(8))
            return x, y, self._above

        work_left = int(self._anchor.get("workLeft", 0))
        work_top = int(self._anchor.get("workTop", 0))
        work_right = int(self._anchor.get("workRight", 1920))
        work_bottom = int(self._anchor.get("workBottom", 1080))
        ax = int(self._anchor.get("x", work_left + (work_right - work_left) // 2))
        atop = int(self._anchor.get("top", work_top + 120))
        abottom = int(self._anchor.get("bottom", atop + 24))
        if "spotY" in self._anchor:
            # It takes the place of the capture panel: the edge that faced the box stays.
            above, spot = bool(self._anchor["spotAbove"]), int(self._anchor["spotY"])
            ax, pos_y = int(self._anchor["spotX"]), spot - total_h if above else spot
        else:
            if self._card_above is None:
                # One side for everything shown at this selection, chosen for the tallest
                # of it: the bar went above and its result card then opened below.
                self._card_above = self._side_above(max(total_h, sc(CARD_ROOM_DIP)))
            above = self._card_above
            pos_y = atop - total_h - sc(10) if above else abottom + sc(10)

        pos_x = ax - total_w // 2
        pos_x = max(work_left + sc(8), min(pos_x, work_right - total_w - sc(8)))
        pos_y = max(work_top + sc(8), min(pos_y, work_bottom - total_h - sc(8)))
        return int(pos_x), int(pos_y), above

    def _rooms(self) -> tuple[int, int]:
        """The height free above and below the selection, inside the work area."""
        a, sc = self._anchor, self._sc
        work_top = int(a.get("workTop", 0))
        atop = int(a.get("top", work_top + 120))
        abottom = int(a.get("bottom", atop + 24))
        edge = sc(10) + sc(8)
        return atop - work_top - edge, int(a.get("workBottom", 1080)) - abottom - edge

    def _side_above(self, height: int) -> bool:
        """Above the selection when `height` fits there, else below, else the roomier side."""
        above, below = self._rooms()
        return above >= height or (below < height and above >= below)

    @staticmethod
    def _rect_from_float(x: float, y: float, w: float, h: float) -> tuple[int, int, int, int]:
        return FloatingSelectionTooltip._rect_from_edges(x, y, x + w, y + h)

    @staticmethod
    def _rect_from_edges(left: float, top: float, right: float, bottom: float) -> tuple[int, int, int, int]:
        # Rounding the edges (not x and width) keeps a still edge exactly still.
        l, t = int(round(left)), int(round(top))
        return l, t, max(1, int(round(right)) - l), max(1, int(round(bottom)) - t)

    def _apply_rect(self, rect: tuple[int, int, int, int]) -> None:
        x, y, w, h = (int(v) for v in rect)
        w, h = max(1, w), max(1, h)
        if (x, y, w, h) == self._win_rect:
            return
        form = self._form
        hwnd = int(form.Handle.ToInt64())
        flags = SWP_NOZORDER | SWP_NOACTIVATE | SWP_NOOWNERZORDER | SWP_NOCOPYBITS
        if not _user32.SetWindowPos(hwnd, 0, x, y, w, h, flags):
            import System.Drawing as Drawing  # type: ignore

            form.Bounds = Drawing.Rectangle(x, y, w, h)
        self._win_rect = (x, y, w, h)

    def _origin_for(self, rect: tuple[int, int, int, int], above: bool) -> tuple[float, float]:
        """The point the window grows out of / shrinks into: at the selection, just
        beyond the window's edge that faces it."""
        x, y, w, h = rect
        lift = POP_ORIGIN_DIP * self._dpi_scale
        ax = float(self._anchor.get("x", x + w // 2))
        if self._user_pos is not None:
            ax = float(x + w // 2)  # moved away from the selection: into its own edge
        return (ax, y + h + lift) if above else (ax, y - lift)

    def _geo_retarget(self, target: tuple[int, int, int, int], now: float) -> None:
        x, y, w, h = target
        goal = (float(x), float(y), float(x + w), float(y + h))
        if not self._geo_active or self._geo is None:
            cx, cy, cw, ch = self._win_rect
            self._geo = [SpringValue(v, MORPH, now) for v in (cx, cy, cx + cw, cy + ch)]
        for spring, value in zip(self._geo, goal):
            spring.set_target(value, now)
        self._geo_active = True

    def _pop_to_springs(self, now: float) -> None:
        """A view change while still popping in: carry on from the current size and
        speed on the edge springs."""
        pop = self._pop
        self._pop = None
        if pop is None:
            return
        disp, vel = spring_step(1.0, 0.0, max(0.0, now - pop["t0"]), *MORPH)
        p, dp = 1.0 - disp, -vel
        x, y, w, h = pop["target"]
        ox, oy = pop["origin"]
        rise = pop["rise"]
        k = 1.0 - POP_SCALE
        s = POP_SCALE + k * p
        left = ox + (x - ox) * s
        top = oy + (y - oy) * s + rise * (1.0 - p)
        d_left = (x - ox) * k * dp
        d_top = (y - oy) * k * dp - rise * dp
        self._geo = [
            SpringValue(left, MORPH, now, velocity=d_left),
            SpringValue(top, MORPH, now, velocity=d_top),
            SpringValue(left + w * s, MORPH, now, velocity=d_left + w * k * dp),
            SpringValue(top + h * s, MORPH, now, velocity=d_top + h * k * dp),
        ]
        self._geo_active = True

    def _surface(self, name: str, w: int, h: int, alpha: bool = False) -> _Surface:
        surf = self._surfaces.get(name)
        if surf is None or not surf.fits(w, h):
            cw, ch = max(w, surf.w if surf else 0), max(h, surf.h if surf else 0)
            if surf is not None:
                surf.dispose()
            surf = self._surfaces[name] = _Surface(_round_up(cw, 64), _round_up(ch, 32), alpha=alpha)
        return surf

    def _snapshot_for(self, view: tuple[Any, ...]) -> tuple[_Surface, int, int] | None:
        """The old view as it is on screen now (pressed pose included), taken before a
        shown toolbar switches to another view; None when there is nothing to morph."""
        if view == self._view or self._motion == "off" or not self._is_shown():
            return None
        w, h = self._client_size()
        if w < 2 or h < 2:
            return None
        try:
            idx = 1 - self._snap_idx  # the other one may still be fading out
            surf = self._snaps[idx]
            if surf is None or not surf.fits(w, h):
                if surf is not None:
                    surf.dispose()
                surf = self._snaps[idx] = _Surface(_round_up(w, 64), _round_up(h, 32))
            self._render_snapshot(surf, w, h, overlay=False)
            self._snap_idx = idx
            return surf, w, h
        except Exception:
            log.exception("tooltip snapshot failed")
            return None

    def _render_snapshot(self, surf: _Surface, w: int, h: int, overlay: bool) -> None:
        now = _now()
        pose = self._motion == "full" and self._press is not None and now - self._press["t0"] < 0.25
        self._compose(surf.graphics, w, h, now, overlay=overlay, pressed_pose=pose, snapshot=True)
        surf.flush()

    def _present(
        self,
        total_w: int,
        total_h: int,
        activate: bool = True,
        view: tuple[Any, ...] | None = None,
        snapshot: tuple[_Surface, int, int] | None = None,
        old_progress: bool = False,
        fold: dict[str, Any] | None = None,
    ) -> None:
        """Put the laid-out view on screen: pop in (not shown yet), morph (another
        view), glide (same view, new size or place), or just place it (motion off)."""
        import System.Drawing as Drawing  # type: ignore

        form = self._ensure_form()
        self._hint.drop()
        was_shown = self._is_shown()
        if self._dragging:
            self._win_rect = self._real_rect()
        x, y, above = self._place(int(total_w), int(total_h))
        target = (x, y, int(total_w), int(total_h))
        now = _now()
        if view != self._view or not was_shown:
            if fold is not None and was_shown and self._pop is None:
                if self._fold is None:
                    self._fold = {"room": SpringValue(float(fold["from"]), MORPH, now)}
                self._fold["room"].set_target(float(fold["to"]), now)
                self._fold.update(y=fold["y"], gap=fold["gap"], body_gap=fold["body_gap"])
            else:
                self._fold = None
        elif self._fold is not None and fold is not None:  # words came while it slides
            self._fold["room"].set_target(float(fold["to"]), now)
            self._fold.update(y=fold["y"], gap=fold["gap"], body_gap=fold["body_gap"])
        self._layout_size = (int(total_w), int(total_h))
        self._target_rect = target
        self._above = above
        if self._form_bg != self._palette["bg"]:
            form.BackColor = Drawing.ColorTranslator.FromHtml(self._palette["bg"])
            self._form_bg = self._palette["bg"]
        motion = self._motion
        if not was_shown:
            self._view = view
            self._xfade = None
            self._geo_active = False
            self._pop = None
            if motion == "off":
                self._fade_t0 = 0.0
                if form.Opacity < 1.0:
                    form.Opacity = 1.0
                self._apply_rect(target)
            else:
                form.Opacity = 0.0
                self._fade_t0 = now
                self._rebase_clocks = True
                if motion == "full":
                    origin = self._origin_for(target, above)
                    rise = POP_RISE_DIP * self._dpi_scale * (1.0 if above else -1.0)
                    self._pop = {"t0": now, "target": target, "origin": origin, "rise": rise}
                    self._apply_rect(self._rect_from_float(*pop_rect(target, origin, 0.0, rise)))
                else:
                    self._apply_rect(target)
        else:
            if self._pop is not None:
                self._pop_to_springs(now)
            if view != self._view:
                self._view = view
                if self._fold is not None:
                    # The card draws its text itself while 原文 slides.
                    self._xfade = {"t0": now, "fold": True}
                elif snapshot is not None:
                    surf, sw, sh = snapshot
                    self._xfade = {
                        "t0": now,
                        "surf": surf,
                        "w": sw,
                        "h": sh,
                        "scale_in": motion == "full",
                        # Reduced motion has no morph: the old view fades out at its own
                        # size, then the window takes the new one and that view fades in
                        # (resized at once, the old view would fade out cut off).
                        "delay": XFADE_IN_DELAY_S if motion == "full" else XFADE_OUT_S,
                        "dur": XFADE_S if motion == "full" else XFADE_OUT_S + XFADE_IN_S,
                        "hold": None if motion == "full" else target,
                        "old_progress": old_progress,
                    }
            if motion == "full" and not self._dragging:
                self._geo_retarget(target, now)
            else:
                self._geo_active = False
                xf = self._xfade
                if xf is not None and xf.get("hold") is not None:
                    xf["hold"] = target  # still fading the old view out: resize after it
                else:
                    self._apply_rect(target)
        self._shown_at = now
        self._visible = True
        self._sync_boxes()

        hwnd = int(form.Handle.ToInt64())
        dark = not bool(self._palette["light"])
        if not activate:
            # Toast: show without activation so the target app keeps keyboard focus.
            if not was_shown:
                try:
                    _user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
                    _user32.SetWindowPos(
                        hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                        SWP_NOACTIVATE | SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW,
                    )
                    apply_window_chrome(hwnd, dark=dark)
                except Exception:
                    log.exception("tooltip toast show failed")
        elif not was_shown:
            form.Show()
            try:
                apply_window_chrome(hwnd, dark=dark)
                force_foreground("", always_on_top=True, hwnd=hwnd)
            except Exception:
                pass
        else:
            try:
                if get_foreground_info()[0] != hwnd:
                    force_foreground("", always_on_top=True, hwnd=hwnd)
            except Exception:
                pass
        form.Invalidate()
        form.Update()
        self._sync_pump()

    def _sync_boxes(self) -> None:
        """Result card text boxes follow the card's body while it is painted live; a
        snapshot (pop, morph) draws their text itself."""
        # Also hidden while the card waits for its first words (placeholder lines) and
        # while the sheen crosses a finished card: the card draws their text meanwhile.
        # And while streamed words settle into their colour (ink): the card draws them,
        # line by line as the hidden box lays them out, so the box takes over in place.
        inking = self._mode == "result" and self._visible and bool(self._ink_runs)
        live = (
            self._mode == "result"
            and self._visible
            and self._pop is None
            and self._xfade is None
            and not self._pending
            and self._word is None  # drawn in rows, not by a box
            and self._drawn is None
            and not (self._done is not None and self._motion == "full")
            and not inking
        )
        self._boxes_live = live
        box, orig = self._result_box, self._orig_box
        info = self._box_info
        if not live and not inking:
            for b in (box, orig):
                if b is not None and not b.IsDisposed and b.Visible:
                    b.Visible = False
            return
        w, h = self._client_size()
        body_rect = orig_rect = None
        for rx, ry, rw, rh, it in self._live_rects(w, h):
            if it["kind"] == "body":
                body_rect = (rx, ry, rw, rh)
            elif it["kind"] == "orig_body":
                orig_rect = (rx, ry, rw, rh)
        bp = int(info.get("body_pad", 0))
        op = int(info.get("orig_pad", 0))
        ext = int(info.get("bar_ext", 0))
        targets: list[tuple[str, Any, tuple[int, int, int, int] | None]] = [
            ("body", box, (body_rect[0] + bp, body_rect[1] + bp, max(1, body_rect[2] - 2 * bp + ext),
                           max(1, body_rect[3] - 2 * bp)) if body_rect else None),
            ("orig", orig, (orig_rect[0] + bp, orig_rect[1] + op, max(1, orig_rect[2] - 2 * bp + ext),
                            max(1, orig_rect[3] - 2 * op)) if orig_rect and info.get("show_orig") else None),
        ]
        for name, b, rect in targets:
            if b is None or b.IsDisposed:
                continue
            if rect is None:
                if b.Visible:
                    b.Visible = False
                continue
            rect = tuple(int(v) for v in rect)
            moved = self._box_bounds.get(name) != rect
            if moved:
                b.SetBounds(*rect)  # hidden too: the ink follows its line layout
                self._box_bounds[name] = rect
            if not live:
                if b.Visible:
                    b.Visible = False
                continue
            if not b.Visible:
                b.Visible = True
                moved = True
            if moved:
                b.Update()

    # ---- views ----------------------------------------------------------------------

    def _refresh_hover(self) -> None:
        """Re-derive the hovered button after a re-layout (streaming re-renders the
        card many times a second; resetting hover would make it flicker)."""
        import System.Windows.Forms as WF  # type: ignore

        try:
            pt = self._form.PointToClient(WF.Cursor.Position)
            idx = self._hit_test(int(pt.X), int(pt.Y))
        except Exception:
            idx = -1
        if idx != self._hover_idx and not self._hover_moving():
            self._hover_last = _now()
        self._hover_idx = idx
        try:
            self._sync_cursor(idx >= 0 or self._mode == "notice")
        except Exception:
            pass

    def _show_status_on_ui_thread(self, mode: str, text: str) -> None:
        """Single-row pill: busy ("running X" + elapsed + Cancel), error (message +
        Retry + Close), toast (confirmation, shown without focus), notice (a turn
        ended while the user was away + 打開, shown without focus), reading (the
        selection is being captured, shown without focus) or empty (nothing was selected
        + 用剪貼簿 when the clipboard has text + 開主視窗)."""
        self._refresh_motion()
        self._ensure_form()
        view = (mode, text)
        snapshot = self._snapshot_for(view)  # before anything changes
        old_progress = self._needs_progress()
        self._mode = mode
        self._status_text = text
        self._streaming = False
        self._pending = False
        self._done = None
        self._chips_t0 = 0.0
        self._hover_t = {}  # new buttons
        self._hover_idx = -1
        self._hl = None
        self._press = None
        if mode == "busy":
            self._busy_started = _now()
        self._paint_resources()
        sc = self._sc

        pad_x = sc(10)
        pad_y = sc(6)
        btn_h = sc(28)
        dot_space = sc(18)
        gap = sc(10)
        btn_gap = sc(4)

        if mode == "busy":
            buttons = [("cancel", "取消 Esc")]
        elif mode == "error":
            buttons = ([("retry", "重試")] if self._last_action_id else []) + [("close", "關閉")]
        elif mode == "notice":
            buttons = [("open", "打開")]
        elif mode == "empty":
            buttons = ([("clip", "用剪貼簿 Ctrl+V")] if self._empty_clip else []) + [("window", "開主視窗 Enter")]
        else:
            buttons = []

        text_w = self._text_w("label", text) + sc(6)
        if mode == "busy":
            # Room for the live elapsed counter (e.g. "12.3s").
            text_w += self._text_w("label", "  88.8s")
        btn_ws = [self._text_w("label", label) + sc(18) for _, label in buttons]

        # A long message is cut (with an ellipsis) before its buttons leave the screen.
        work_w = int(self._anchor.get("workRight", 1920)) - int(self._anchor.get("workLeft", 0))
        taken = dot_space + 2 * pad_x + (gap + sum(btn_ws) + btn_gap * (len(btn_ws) - 1) if btn_ws else 0)
        text_w = max(sc(60), min(text_w, work_w - 2 * sc(8) - taken))

        status_w = dot_space + text_w
        self._rects = [(pad_x, pad_y, status_w, btn_h, {"kind": "status", "label": text, "clickable": False})]
        cur_x = pad_x + status_w + gap
        for (kind, label), bw in zip(buttons, btn_ws):
            self._rects.append(
                (cur_x, pad_y, bw, btn_h, {"kind": kind, "label": label, "clickable": True, "style": "pill"})
            )
            cur_x += bw + btn_gap
        total_w = (cur_x - btn_gap if buttons else pad_x + status_w) + pad_x
        total_h = btn_h + pad_y * 2

        quiet = mode in ("toast", "notice", "reading")  # shown without taking focus
        self._present(total_w, total_h, activate=not quiet, view=view, snapshot=snapshot,
                      old_progress=old_progress)
        if mode != "toast":
            self._refresh_hover()
        self._sync_cursor(mode == "notice" or self._hover_idx >= 0)

    def _sc(self, v: float) -> int:
        """Design pixels to whole device pixels, at least one."""
        return max(1, int(round(v * self._dpi_scale)))

    def _result_suffix(self, now: float, room: int = 0) -> str:
        """What follows the card's title; `room` (pixels) is what a long title leaves."""
        if isinstance(self._drawn, TextDiff):
            return self._drawn.summary()
        if self._drawn is not None:
            return "本地零額度"
        if self._streaming:
            idle = now - self._progress_at
            if idle >= STALL_HINT_S:
                said = f"已 {int(idle)} 秒沒有新內容"  # the page's words too
                return said if not room or self._text_w("label", said) <= room else f"已等 {int(idle)} 秒"
            # The page's words for the same two states (思考中, 回覆中).
            if self._word is not None:
                return "補上例句與用法" + "." * (int(now / 0.4) % 3 + 1)
            return ("思考中" if self._pending else "回覆中") + "." * (int(now / 0.4) % 3 + 1)
        if self._result_note:
            return self._result_note
        if self._result_elapsed is not None:
            said = f"{self._result_elapsed:.1f}s"
            if self._word is not None:  # no dictionary was opened: say who wrote it
                full = f"{said} · AI 產生"
                return full if not room or self._text_w("label", full) <= room else said
            return said
        return ""

    def _lay_out_word(
        self, card: WordCard, width: int, max_h: int
    ) -> tuple[list[tuple[Any, ...]], list[tuple[int, int, int, int, dict[str, Any]]], int]:
        """A dictionary entry in a body `width` wide: what to draw (op, x, y, w, h, text,
        font, colour, flags), its buttons, and its height. Rows that would pass `max_h`
        are left out, from the last one up."""
        sc, tw = self._sc, self._text_w
        ops: list[tuple[Any, ...]] = []
        chips: list[tuple[int, int, int, int, dict[str, Any]]] = []
        line_h = self._text_h("label", "國", width)
        chip_h, chip_pad, chip_gap, btn_h = sc(23), sc(8), sc(5), sc(26)

        def text(x: int, y: int, w: int, body: str, colour: str = "text") -> int:
            h = self._text_h("label", body, w)
            ops.append(("text", x, y, w, h + sc(2), body, "label", colour, DT_BODY))
            return h

        def chip(x: int, y: int, w: int, word: str, label: str, group: str) -> None:
            chips.append((x, y, w, chip_h, {
                "kind": "lookup", "id": f"{group}:{label}", "word": word, "label": label,
                "clickable": not self._streaming, "in_word": True,
            }))

        if card.items:
            # The words to choose from; a click opens the entry of one.
            col = min(max(tw("label", w) for w, _n, _l in card.items) + 2 * chip_pad, int(width * 0.45))
            y = 0
            for i, (word, note, _lang) in enumerate(card.items):
                rest = width - col - sc(10)
                note_h = self._text_h("label", note, rest) if note else 0
                row_h = max(chip_h, note_h)
                if i and y + sc(7) + row_h > max_h:
                    break
                y += sc(7) if i else 0
                chip(0, y, min(col, tw("label", word) + 2 * chip_pad), word, word, "item")
                if note:
                    text(col + sc(10), y + max(0, (chip_h - line_h) // 2), rest, note, "muted")
                y += row_h
            return ops, chips, y + sc(2)

        def button(kind: str, right: int) -> int:
            label = "朗讀" if kind == "speak" else "0.75x"
            w = tw("label", label) + sc(12) + sc(5) + sc(18)
            chips.append((right - w, 0, w, btn_h, {
                "kind": kind, **self._speak_look(kind), "clickable": True, "in_word": True,
            }))
            return right - w - sc(2)

        room = button("speak", button("speak_slow", width)) - sc(8)
        word_w = tw("word", card.word)
        ops.append(("text", 0, 0, min(room, word_w + sc(2)), btn_h, card.word, "word", "text",
                    DT_LABEL | DT_END_ELLIPSIS))
        y = btn_h
        if card.sound:
            sound_w = tw("label", card.sound)
            if word_w + sc(10) + sound_w <= room:
                ops.append(("text", word_w + sc(10), 0, sound_w + sc(2), btn_h, card.sound, "label", "muted", DT_LABEL))
            else:
                y += text(0, y, width, card.sound, "muted")
        said_pos = ""
        # One column for all: the translation comes before its part of speech does, and
        # stays where it is when that takes its place in front.
        column = max(tw("label", p) for p in ("形容詞", *(pos for _m, pos in card.means))) + sc(10)
        for meaning, pos in card.means:
            pos, indent = pos or "意思", column
            if indent > width // 2:
                meaning, indent = f"{pos}　{meaning}", 0
            h = self._text_h("label", meaning, width - indent)
            if y + sc(5) + h > max_h:
                return ops, chips, y
            y += sc(5)
            if indent and pos != said_pos:
                text(0, y, indent, pos, "muted")
            said_pos = pos
            text(indent, y, width - indent, meaning)
            y += h

        label_w = tw("label", "例句") + sc(12)
        rest = width - label_w

        def flow(words: list[tuple[str, str]], group: str) -> tuple[int, list[tuple[int, int, int, str, str]]]:
            cx = cy = 0
            placed = []
            for word, label in words:
                w = min(rest, tw("label", label) + 2 * chip_pad)
                if cx and cx + w > rest:
                    cx, cy = 0, cy + chip_h + chip_gap
                placed.append((cx, cy, w, word, label))
                cx += w + chip_gap
            return cy + chip_h, placed

        rows: list[tuple[str, str, Any]] = []
        if card.examples:
            rows.append(("例句", "", card.examples))
        for name, group, words in (
            ("同義", "syn", [(w, w) for w in card.synonyms]),
            ("反義", "ant", [(w, w) for w in card.antonyms]),
            ("詞形", "form", [(w, f"{w} {n}".strip()) for w, n in card.forms]),
        ):
            if words:
                rows.append((name, group, words))
        if card.usage:
            rows.append(("用法", "", [(card.usage, "")]))
        for name, group, content in rows:
            if group:
                h, placed = flow(content, group)
            else:
                h = sum(self._text_h("label", s, rest) for pair in content for s in pair if s)
            if y + sc(17) + h > max_h:
                break
            y += sc(8)
            ops.append(("line", 0, y, width, max(1, sc(1)), "", "", "", 0))
            y += sc(9)
            if group:
                text(0, y + (chip_h - line_h) // 2, label_w, name, "muted")
                for cx, cy, w, word, label in placed:
                    chip(label_w + cx, y + cy, w, word, label, group)
            else:
                text(0, y, label_w, name, "muted")
                at = y
                for said, translated in content:
                    at += text(label_w, at, rest, said)
                    if translated:
                        at += text(label_w, at, rest, translated, "muted")
            y += h
        return ops, chips, y + sc(2)

    def _show_result_on_ui_thread(
        self,
        title: str,
        result: str,
        streaming: bool = False,
        elapsed: float | None = None,
        pending: bool = False,
        word: WordCard | None = None,
        settled: bool = False,
    ) -> None:
        """The result card. `pending`: a run whose answer will land here has started and
        nothing has come yet: placeholder lines stand in for the text (show_busy). `word`:
        the answer is this dictionary entry, drawn in rows. `settled`: shown before, so
        nothing is announced as finished."""
        import System.Drawing as Drawing  # type: ignore
        import System.Windows.Forms as WF  # type: ignore

        self._refresh_motion()
        self._ensure_form()
        self._word = word
        self._drawn = None
        word_view = word is not None or (pending and self._word_run)
        if word_view:
            self._orig_expanded = False  # the entry begins with the word itself
        if not streaming and not pending:
            self._word_hold = 0
        view = ("result", bool(self._orig_expanded))
        new_card = self._mode != "result" or not self._is_shown()
        same_view = self._is_shown() and self._view == view
        # 原文 opened or closed on a card at rest: it slides (full motion) or is just there;
        # any other change of view morphs from a picture of the old one.
        slides = (
            not new_card and not same_view and self._pop is None
            and (self._xfade is None or bool(self._xfade.get("fold")))
        )
        old_room = next((r[3] for r in self._rects if r[4]["kind"] == "orig_body"), 0) if slides else 0
        snapshot = None if slides else self._snapshot_for(view)  # before anything changes
        old_progress = self._needs_progress()
        streaming = streaming or pending
        if streaming or word is not None:
            self._result_note = ""  # another answer than the one it was about
        if view != self._view or self._mode != "result":
            self._hover_t = {}  # new buttons; a streamed re-layout keeps its hover fade
            self._press = None
        self._chips_t0 = 0.0
        self._hl = None
        self._mode = "result"
        self._status_text = title
        if result != self._result_text:
            self._progress_at = _now()  # (a card laid out again brings nothing new)
        self._result_text = result
        self._streaming = streaming
        self._pending = pending
        if pending:
            self._stop_speech()  # another run: what is being read belongs to the last one
        box_text = result.replace("\r\n", "\n").replace("\n", "\r\n")
        if pending or word is not None or self._motion != "full":  # like the page: ink at full motion only
            self._ink_runs = []
            self._ink_text = ""
        else:
            if streaming or self._ink_text:
                # New words settle into their colour (a plain re-layout adds none).
                self._ink_runs = next_ink_runs(self._ink_runs, self._ink_text, box_text, _now())
            self._ink_text = box_text
        if streaming:
            self._done = None
        elif old_progress and same_view and self._motion != "off" and not settled:
            self._done = {"t0": _now()}  # the run's answer is complete: the beam finishes
        self._result_elapsed = elapsed
        self._paint_resources()
        sc = self._sc

        work_left = int(self._anchor.get("workLeft", 0))
        work_top = int(self._anchor.get("workTop", 0))
        work_right = int(self._anchor.get("workRight", 1920))
        work_bottom = int(self._anchor.get("workBottom", 1080))

        pad = sc(8)
        gap = sc(6)
        btn_gap = sc(2)
        btn_h = sc(26)
        body_pad = sc(9)
        orig_pad = sc(6)
        # One width for every card, whatever it says: a width that followed the text
        # shook the card (and moved it, as it is centred) while an answer came in.
        card_w = min(sc(RESULT_W_DIP), (work_right - work_left) - sc(24))
        max_body_h = max(sc(80), min(sc(320), int((work_bottom - work_top) * 0.5)))
        max_orig_h = sc(110)

        orig_text = (self._text or "").strip()
        show_orig = self._orig_expanded and bool(orig_text)

        tw = self._text_w
        title_w = tw("label", title) + sc(RESULT_TITLE_DIP + 4)
        title_w += tw("label", "  回覆中...")
        # Same anatomy as the Web UI .act-btn: 9px side padding, 12px icon, 5px gap.
        icon_w = sc(12) + sc(5)

        def ghost_w(label: str) -> int:
            return tw("label", label) + icon_w + sc(18)

        copy_w = ghost_w("已複製")
        paste_w = ghost_w("貼回")
        speak_w = ghost_w("朗讀")  # 停止 and 失敗 are as wide
        speak_orig_w = ghost_w("朗讀原文")
        close_w = sc(26)
        retry_w = ghost_w("重新生成")
        switch_w = ghost_w("換動作")
        orig_w = ghost_w("原文")
        cont_w = ghost_w("在主視窗繼續")
        header_w = pad + title_w + gap + speak_w + btn_gap + copy_w + btn_gap + paste_w + btn_gap + close_w + pad
        footer_w = pad + retry_w + btn_gap + switch_w + btn_gap + orig_w + btn_gap + speak_orig_w + gap * 2 + cont_w + pad
        total_w = max(header_w, footer_w, card_w)
        # The text always leaves the scrollbar's room free, so it does not wrap anew when
        # one appears; the bar itself reaches into the body's padding.
        vscroll = _vscroll_width(self._dpi)
        bar_ext = max(0, body_pad - sc(2))
        inner_w = total_w - 2 * (pad + body_pad) + bar_ext - vscroll
        skeleton: list[float] = []
        skeleton_top = 0
        word_rows = ITEM_SKELETON_LINES if is_chinese(orig_text) else WORD_SKELETON_LINES
        line_h = self._text_h("label", "國", inner_w)
        if pending:
            # As many lines as the selected text would take.
            one_line_w = tw("label", orig_text.replace("\n", " ")[:400], cache=False)
            skeleton = skeleton_lines(float(one_line_w), float(inner_w))
            text_h = line_h * len(skeleton) + sc(4)
            if self._word_run:
                text_h = max(line_h * word_rows + sc(4), self._word_hold)
                skeleton = word_skeleton(text_h, line_h)
        elif word is not None:
            text_h = 0  # laid out below, once the room is known
        else:
            text_h = self._text_h("label", result or " ", inner_w) + sc(4)
        orig_h = self._text_h("label", orig_text, inner_w) + sc(4) if show_orig else 0

        # The card grows on one side of the selection, up to the room there, and scrolls
        # from then on: it used to jump to the other side halfway through an answer, and
        # with 原文 open it could be taller than a small screen.
        chrome = 2 * pad + 2 * btn_h + 2 * gap + 2 * body_pad
        if self._card_above is None:
            self._card_above = self._side_above(max(chrome + sc(140), sc(CARD_ROOM_DIP)))
        avail = work_bottom - work_top - 2 * sc(8)
        if self._user_pos is None and "spotY" not in self._anchor:
            room = self._rooms()[0 if self._card_above else 1]
            if room >= chrome + sc(80):  # else a selection filling the screen: over it
                avail = room
        if show_orig:
            chrome += 2 * orig_pad + gap
            max_orig_h = max(line_h, min(max_orig_h, (avail - chrome) // 3))
            chrome += min(orig_h, max_orig_h)
        chips: list[tuple[int, int, int, int, dict[str, Any]]] = []
        self._word_ops = []
        if word is not None:
            # An entry is seen whole: over the selection when it must, and on a very low
            # screen without its last rows (在主視窗繼續 has them all).
            max_body_h = work_bottom - work_top - 2 * sc(8) - chrome
            entry_w = total_w - 2 * (pad + body_pad)
            self._word_ops, chips, text_h = self._lay_out_word(word, entry_w, max_body_h)
            if streaming:
                # Rows still to come: placeholders down to the end of the card.
                skeleton_top = text_h + sc(8)
                text_h = max(text_h, line_h * word_rows + sc(4), self._word_hold)
                skeleton = word_skeleton(text_h - skeleton_top, line_h)
            text_h = min(max_body_h, max(text_h, self._word_hold))
        else:
            max_body_h = max(line_h, min(max_body_h, avail - chrome))

        overflow = text_h > max_body_h
        body_h = min(text_h, max_body_h)
        orig_overflow = orig_h > max_orig_h
        orig_box_h = min(orig_h, max_orig_h)

        header_y = pad
        cur_y = header_y + btn_h + gap
        orig_y = cur_y
        if show_orig:
            cur_y += orig_box_h + 2 * orig_pad + gap
        body_y = cur_y
        footer_y = body_y + body_h + 2 * body_pad + gap
        total_h = footer_y + btn_h + pad

        right = total_w - pad
        close_x = right - close_w
        paste_x = close_x - btn_gap - paste_w
        copy_x = paste_x - btn_gap - copy_w
        speak_x = copy_x - btn_gap - speak_w
        rects: list[tuple[int, int, int, int, dict[str, Any]]] = [
            (pad, header_y, max(sc(40), speak_x - gap - pad), btn_h,
             {"kind": "status", "label": title, "clickable": False, "ax": "s"}),
            (copy_x, header_y, copy_w, btn_h,
             {"kind": "copy", "label": "複製", "icon": "copy", "clickable": not pending, "disabled": pending,
              "ax": "r"}),
            (paste_x, header_y, paste_w, btn_h,
             {"kind": "paste", "label": "貼回", "icon": "paste", "clickable": not pending, "disabled": pending,
              "ax": "r"}),
            (close_x, header_y, close_w, btn_h, {"kind": "close", "label": "×", "clickable": True, "ax": "r"}),
        ]
        if not word_view or (word is not None and word.items):  # an entry has it beside the word
            rects.append((speak_x, header_y, speak_w, btn_h,
                          {"kind": "speak", **self._speak_look("speak"), "clickable": not pending,
                           "disabled": pending, "ax": "r"}))
        # Keep the copied state across a streamed re-layout of the same card.
        if self._view == view:
            for _x, _y, _w, _h, old in self._rects:
                if old.get("kind") == "copy" and old.get("copied"):
                    rects[1][4].update(label=old["label"], copied=True, copied_token=old.get("copied_token"))
                    break
        if show_orig:
            rects.append(
                (pad, orig_y, total_w - 2 * pad, orig_box_h + 2 * orig_pad,
                 {"kind": "orig_body", "label": "", "clickable": False, "ax": "s"})
            )
        rects.append(
            (pad, body_y, total_w - 2 * pad, body_h + 2 * body_pad,
             {"kind": "body", "label": "", "clickable": False, "ax": "s", "ay": "s"})
        )
        for cx, cy, cw, ch, it in chips:
            rects.append((pad + body_pad + cx, body_y + body_pad + cy, cw, ch, it))
        fx = pad
        footer = [("retry", "重新生成", "retry", retry_w), ("switch", "換動作", "switch", switch_w)]
        if not word_view:
            footer.append(("orig", "原文", "collapse" if show_orig else "expand", orig_w))
        elif self._word_trail:
            footer.append(("back", "返回", "back", ghost_w("返回")))
        for kind, label, icon, bw in footer:
            rects.append((fx, footer_y, bw, btn_h,
                          {"kind": kind, "label": label, "icon": icon, "clickable": True, "ay": "b"}))
            fx += bw + btn_gap
        if not word_view:
            rects.append((fx, footer_y, speak_orig_w, btn_h,
                          {"kind": "speak_orig", **self._speak_look("speak_orig"), "clickable": bool(orig_text),
                           "disabled": not orig_text, "ay": "b"}))
        if self._on_continue_result is not None:
            rects.append(
                (right - cont_w, footer_y, cont_w, btn_h,
                 {"kind": "continue", "label": "在主視窗繼續", "icon": "continue", "clickable": not pending,
                  "disabled": pending, "ax": "r", "ay": "b"})
            )
        self._rects = rects

        pal = self._palette
        self._box_font_for_scale()
        none_bars = getattr(WF.ScrollBars, "None")
        box = self._result_box
        if box is not None and not box.IsDisposed:
            box.BackColor = Drawing.ColorTranslator.FromHtml(pal["elevated"])
            box.ForeColor = Drawing.ColorTranslator.FromHtml(pal["text"])
            bars = WF.ScrollBars.Vertical if overflow else none_bars
            recreated = box.ScrollBars != bars
            if recreated:
                box.ScrollBars = bars  # re-creates the edit control
                self._box_bounds.pop("body", None)
            self._edit_margins(box, 0 if overflow else vscroll)
            if overflow:
                self._theme_scrollbar(box, pal["elevated"])
            self._size_box("body", box, inner_w + vscroll, body_h, recreated)
            box.Text = box_text
        orig = self._orig_box
        if orig is not None and not orig.IsDisposed and show_orig:
            orig.BackColor = Drawing.ColorTranslator.FromHtml(pal["bg"])
            orig.ForeColor = Drawing.ColorTranslator.FromHtml(pal["muted"])
            bars = WF.ScrollBars.Vertical if orig_overflow else none_bars
            orig_new = orig.ScrollBars != bars
            if orig_new:
                orig.ScrollBars = bars
                self._box_bounds.pop("orig", None)
            self._edit_margins(orig, 0 if orig_overflow else vscroll)
            if orig_overflow:
                self._theme_scrollbar(orig, pal["bg"])
            self._size_box("orig", orig, inner_w + vscroll, orig_box_h, orig_new)
            orig.Text = orig_text.replace("\r\n", "\n").replace("\n", "\r\n")
        self._box_info = {
            "body_text": result,
            "body_h": body_h,
            "orig_text": orig_text,
            "overflow": overflow,
            "orig_overflow": orig_overflow,
            "show_orig": show_orig,
            "body_pad": body_pad,
            "orig_pad": orig_pad,
            "vscroll": vscroll,
            "bar_ext": bar_ext,
            "skeleton": skeleton,
            "skeleton_top": skeleton_top,
            "line_h": line_h,
        }

        room = orig_box_h + 2 * orig_pad + gap if show_orig else 0
        fold = None
        if self._motion == "full" and (slides or self._fold is not None):
            fold = {"from": old_room + gap if old_room else 0, "to": room, "y": orig_y, "gap": gap, "body_gap": gap}
        self._present(
            int(total_w), int(total_h), view=view, snapshot=snapshot, old_progress=old_progress, fold=fold
        )
        if box is not None and not box.IsDisposed:
            if streaming and overflow:
                # Follow the answer as it grows.
                box.SelectionStart = len(box.Text)
                box.SelectionLength = 0
                box.ScrollToCaret()
            else:
                box.SelectionStart = 0
                box.SelectionLength = 0
        if orig is not None and not orig.IsDisposed and show_orig:
            orig.SelectionStart = 0
            orig.SelectionLength = 0
        self._refresh_hover()

    def _drawn_key(self, code: int) -> bool:
        """Keys of a card with a comparison or an answer worked out here."""
        diff = isinstance(self._drawn, TextDiff)
        if code == 13:  # Enter
            kind = "replace" if diff else "copy"
            for _x, _y, _w, _h, it in self._rects:
                if it.get("kind") == kind:
                    self._start_press(it)
                    self._trigger_item(it)
                    return True
        elif code == 9 and not diff:  # Tab
            self._press_kind("switch")
            self._trigger_item({"kind": "switch"})
            return True
        elif diff and code in (33, 34, 38, 40):  # Page Up, Page Down, Up, Down
            page = max(1, int(self._box_info.get("lines_seen", 1)) - 1)
            self._scroll_drawn({33: -page, 34: page, 38: -1, 40: 1}[code])
            return True
        return False

    def _scroll_drawn(self, lines: int) -> None:
        last = max(0, int(self._box_info.get("lines", 0)) - int(self._box_info.get("lines_seen", 0)))
        top = max(0, min(last, self._drawn_top + lines))
        if top != self._drawn_top:
            self._drawn_top = top
            self._relayout_result()

    def _show_drawn_on_ui_thread(
        self, title: str, content: TextDiff | QuickAnswer, elapsed: float | None = None
    ) -> None:
        """The result card with its body drawn here: a rewrite beside its original, or an
        answer worked out on this machine. As wide as every result card, and turning a
        change back or choosing another form moves nothing."""
        self._refresh_motion()
        self._ensure_form()
        view = ("result", False)
        same_view = self._is_shown() and self._view == view
        again = same_view and self._drawn is content
        snapshot = self._snapshot_for(view)  # before anything changes
        old_progress = self._needs_progress()
        self._word = None
        self._word_trail = []
        self._word_hold = 0
        self._drawn = content
        self._orig_expanded = False
        self._result_note = ""
        if not again:
            self._hover_t = {}
            self._press = None
        self._chips_t0 = 0.0
        self._hl = None
        self._mode = "result"
        self._status_text = title
        self._streaming = False
        self._pending = False
        self._ink_runs = []
        self._ink_text = ""
        if old_progress and same_view and self._motion != "off":
            self._done = {"t0": _now()}
        elif not again:
            self._done = None
        self._result_elapsed = elapsed
        self._paint_resources()
        sc, tw = self._sc, self._text_w

        work_h = int(self._anchor.get("workBottom", 1080)) - int(self._anchor.get("workTop", 0))
        work_w = int(self._anchor.get("workRight", 1920)) - int(self._anchor.get("workLeft", 0))
        pad, gap, btn_gap, btn_h, body_pad = sc(8), sc(6), sc(2), sc(26), sc(9)
        total_w = min(sc(RESULT_W_DIP), work_w - sc(24))
        inner_w = total_w - 2 * (pad + body_pad)
        chrome = 2 * pad + 2 * btn_h + 2 * gap + 2 * body_pad
        if self._card_above is None:
            self._card_above = self._side_above(max(chrome + sc(140), sc(CARD_ROOM_DIP)))
        avail = work_h - 2 * sc(8)
        if self._user_pos is None and "spotY" not in self._anchor:
            room = self._rooms()[0 if self._card_above else 1]
            if room >= chrome + sc(80):
                avail = room
        line_h = self._text_h("label", "國", inner_w)
        ops: list[tuple[Any, ...]] = []
        marks: list[tuple[int, int, int, int, dict[str, Any]]] = []
        lines = seen = 0
        if isinstance(content, TextDiff):
            self._result_text = content.text()
            row_h = line_h + sc(5)
            bar_w = sc(3)  # the scroll mark's room is always free
            runs, lines = lay_out(content, lambda t: tw("label", t), inner_w - bar_w - sc(5), sc(4))
            most = max(line_h, min(sc(320), int(work_h * 0.5), avail - chrome))
            seen = max(1, min(lines, most // row_h))
            top = self._drawn_top = max(0, min(self._drawn_top, lines - seen))
            body_h = seen * row_h
            for run in runs:
                if not top <= run.line < top + seen:
                    continue
                y = (run.line - top) * row_h
                if run.state == "same":
                    ops.append(("text", run.x, y, run.w + sc(2), row_h, run.text, "label", "text", DT_LABEL))
                    continue
                off = content.pieces[run.piece].off
                marks.append((run.x, y + sc(1), run.w, row_h - 2 * sc(1), {
                    "kind": "change", "id": str(run.piece), "piece": run.piece, "label": run.text,
                    "state": run.state, "off": off, "struck": (run.state == "old") != off,
                    "clickable": True, "in_word": True,
                }))
            if lines > seen:
                thumb = max(sc(16), body_h * seen // lines)
                at = (body_h - thumb) * top // (lines - seen)
                ops.append(("line", inner_w - bar_w, at, bar_w, thumb, "", "", "", 0))
        else:
            self._drawn_form = min(self._drawn_form, len(content.forms) - 1)
            _name, value, under = content.forms[self._drawn_form]
            self._result_text = value
            value_h = sc(26)
            x = 0
            if content.swatch is not None:
                ops.append(("swatch", 0, (value_h - sc(14)) // 2, sc(14), sc(14), "", "", content.swatch, 0))
                x = sc(14) + sc(9)
            ops.append(("text", x, 0, inner_w - x, value_h, value, "word", "text", DT_LABEL | DT_END_ELLIPSIS))
            ops.append(("text", 0, value_h + sc(2), inner_w, line_h + sc(2), under, "label", "muted",
                        DT_LABEL | DT_END_ELLIPSIS))
            body_h = value_h + sc(2) + line_h + sc(2)
        self._word_ops = ops

        icon_w = sc(12) + sc(5)

        def ghost_w(label: str) -> int:
            return tw("label", label) + icon_w + sc(18)

        body_y = pad + btn_h + gap
        footer_y = body_y + body_h + 2 * body_pad + gap
        total_h = footer_y + btn_h + pad
        right = total_w - pad
        x = right - sc(26)
        close = (x, pad, sc(26), btn_h, {"kind": "close", "label": "×", "clickable": True, "ax": "r"})
        head: list[tuple[int, int, int, int, dict[str, Any]]] = []
        buttons = [("copy", "複製", ghost_w("已複製"))]
        if not isinstance(content, TextDiff):
            buttons.insert(0, ("paste", "貼回", ghost_w("貼回")))
        for kind, label, w in buttons:
            x -= btn_gap + w
            head.append((x, pad, w, btn_h, {"kind": kind, "label": label, "icon": kind, "clickable": True, "ax": "r"}))
        rects = [
            (pad, pad, max(sc(40), x - gap - pad), btn_h,
             {"kind": "status", "label": title, "clickable": False, "ax": "s"}),
            *head, close,
            (pad, body_y, total_w - 2 * pad, body_h + 2 * body_pad,
             {"kind": "body", "label": "", "clickable": False, "ax": "s", "ay": "s"}),
        ]
        if again:  # the 已複製 state goes with the text that was copied
            old = next((it for *_r, it in self._rects if it.get("kind") == "copy" and it.get("copied")), None)
            if old is not None and old.get("text") == self._result_text:
                for *_r, it in head:
                    if it["kind"] == "copy":
                        it.update(label=old["label"], copied=True, copied_token=old.get("copied_token"))
        for *_r, it in head:
            it["text"] = self._result_text
        rects += [(pad + body_pad + mx, body_y + body_pad + my, mw, mh, it) for mx, my, mw, mh, it in marks]
        x = pad
        if isinstance(content, TextDiff):
            w = sc(9) + sc(13) + sc(6) + tw("label", "取代原文") + sc(8) + sc(18) + sc(6)
            rects.append((x, footer_y, w, btn_h, {"kind": "replace", "label": "取代原文", "icon": "check", "num": "1",
                                                  "primary": True, "clickable": True, "ay": "b"}))
            x += w + gap
            for kind, label in (("retry", "重新生成"), ("switch", "換動作")):
                w = ghost_w(label)
                rects.append((x, footer_y, w, btn_h, {"kind": kind, "label": label, "icon": kind,
                                                      "clickable": True, "ay": "b"}))
                x += w + btn_gap
            if content.changes:
                said = "點修改處可改回原文"
                w = tw("label", said) + sc(8)
                if x + w <= right:
                    rects.append((right - w, footer_y, w, btn_h, {"kind": "count", "label": said, "clickable": False,
                                                                  "ax": "r", "ay": "b"}))
        else:
            for i, (name, _value, _under) in enumerate(content.forms):
                w = tw("label", name) + sc(18)
                rects.append((x, footer_y, w, btn_h, {"kind": "form", "id": str(i), "form": i, "label": name,
                                                      "on": i == self._drawn_form, "clickable": True,
                                                      "style": "pill", "ay": "b"}))
                x += w + sc(4)
            w = ghost_w("改用 AI 動作 Tab")
            rects.append((right - w, footer_y, w, btn_h, {"kind": "switch", "label": "改用 AI 動作 Tab", "icon": "switch",
                                                          "clickable": True, "ax": "r", "ay": "b"}))
        self._rects = rects
        self._box_info = {"body_h": body_h, "body_pad": body_pad, "line_h": line_h, "lines": lines, "lines_seen": seen}
        self._present(int(total_w), int(total_h), view=view, snapshot=snapshot, old_progress=old_progress)
        self._form.Invalidate()
        self._refresh_hover()

    def _show_on_ui_thread(
        self,
        text: str,
        actions: list[dict[str, Any]],
        anchor: dict[str, int],
        skin_id: str,
        ui_zoom: int = 100,
    ) -> None:
        self._refresh_motion()
        self._ensure_form()
        view = ("actions",)
        same_view = self._is_shown() and self._view == view
        snapshot = self._snapshot_for(view)  # before anything changes
        old_progress = self._needs_progress()
        self._mode = "actions"
        self._streaming = False
        self._pending = False
        self._done = None
        self._text = text
        self._last_actions = [dict(a) for a in actions]
        self._skin_id = skin_id
        self._ui_zoom = ui_zoom
        self._anchor = dict(anchor)
        self._card_above = None
        self._palette = SKIN_PALETTES.get(skin_id, SKIN_PALETTES["midnight"])
        dpi = max(96, int(anchor.get("dpi", 96)))
        zoom_factor = max(0.7, min(1.5, float(ui_zoom) / 100.0))
        scale = (dpi / 96.0) * zoom_factor
        self._dpi = dpi
        self._dpi_scale = scale
        self._paint_resources()
        sc = self._sc

        fluent = self._font_icon_family == "Segoe Fluent Icons"
        items: list[dict[str, Any]] = []
        for idx, act in enumerate(actions[:9]):
            items.append(
                {
                    "kind": "action",
                    "id": str(act.get("id", "")),
                    "num": str(idx + 1),
                    "label": str(act.get("name", "")).strip() or f"動作 {idx + 1}",
                    "glyph": action_glyph(act.get("icon"), fluent),
                    # The first action stands out and Enter runs it.
                    "primary": idx == 0,
                    "clickable": True,
                }
            )
        close = {"kind": "close", "id": "__close__", "key": "Esc", "hint": "關閉", "label": "×", "clickable": True}
        foot: list[dict[str, Any]] = []
        chars = 0
        if self._show_custom:
            chars = count_chars(text)
            if text.strip() and self._on_speak is not None:
                # The selected text itself, read at once: no model is asked.
                foot.append({"kind": "speak_sel", "id": "__speak__", "num": "S", "clickable": True, "quiet": True,
                             **self._speak_look("speak_sel")})
            foot.append({"kind": "custom", "id": "__custom__", "label": "自訂…", "clickable": True, "quiet": True,
                         "glyph": ACTION_GLYPHS["pen-line"]})
            foot.append(close)
        else:
            items.append(close)  # a capture's panel has said and offered the rest
        self._items = [*items, *foot]

        work_left = int(anchor.get("workLeft", 0))
        work_right = int(anchor.get("workRight", 1920))
        max_bar_w = (work_right - work_left) - sc(24)

        has_icon = bool(self._res is not None and self._res.hfonts.get("icon"))

        def width(it: dict[str, Any]) -> int:
            if it["kind"] == "close":
                return sc(28)
            # icon, name, then its key (↵ / 1-9) on the right.
            w = sc(9) + (sc(13) + sc(6) if has_icon else 0) + self._text_w("label", it["label"])
            w += sc(8) + sc(18) + sc(6) if it.get("num") else sc(9)
            return min(w, max_bar_w - 2 * sc(7))  # a very long action name

        count = {"kind": "count", "label": f"已選 {chars:,} 字元" if chars else "", "clickable": False}
        chips, line, rule, total_w, total_h = bar_layout(
            [width(it) for it in items], sc(6) + self._text_w("label", count["label"]) + sc(2) if chars else 0,
            [width(it) for it in foot], max_bar_w, sc,
        )
        rects = [(*r, it) for r, it in zip(chips, items)]
        rects += [(*r, it) for r, it in zip(line, [count, *foot])]
        hair = max(1, sc(1))
        if rule >= 0:
            rects.append((0, rule, total_w, hair, {"kind": "rule", "label": "", "clickable": False}))
        if len(line) > 2:
            x, y, _w, h = line[-1]
            rects.append((x - sc(5), y + sc(5), hair, h - 2 * sc(5), {"kind": "rule", "label": "", "clickable": False}))
        self._rects = rects
        self._chip_count = len(rects)
        self._hover_idx = -1
        self._hover_t = {}
        self._hl = None
        self._press = None
        # Full motion: the chips rise in one after another when the bar opens or
        # comes back (換動作); a bar that is already up just moves.
        self._chips_t0 = _now() if (self._motion == "full" and not same_view) else 0.0
        self._present(total_w, total_h, view=view, snapshot=snapshot, old_progress=old_progress)

    # ---- painting -------------------------------------------------------------------

    def _paint(self, g: Any) -> None:
        form = self._form
        size = form.ClientSize
        self._compose(g, int(size.Width), int(size.Height), _now(), clip=self._paint_clip)

    def _compose(
        self,
        g: Any,
        w: int,
        h: int,
        now: float,
        overlay: bool = True,
        clip: tuple[int, int, int, int] | None = None,
        pressed_pose: bool = False,
        snapshot: bool = False,
    ) -> None:
        """One frame of the window's content at w x h: the view live, scaled while it
        pops in, or cross-faded with the old view during a morph; then (`overlay`) the
        sheen of a finished run, the outline and the beam."""
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore

        res = self._paint_resources()
        pop, xf = self._pop, self._xfade
        beam = 1.0 if self._needs_progress() else 0.0
        if pop is not None:
            lw, lh = self._layout_size
            surf = self._surface("view", lw, lh)
            self._draw_view(surf.graphics, lw, lh, now, pressed_pose=pressed_pose, box_text=True)
            surf.flush()
            self._blit(g, surf, lw, lh, 0.0, 0.0, float(w), float(h), smooth=(lw, lh) != (w, h))
        elif xf is not None and not xf.get("fold"):
            g.Clear(self._gcol(res.rgb["bg"]))
            t = now - xf["t0"]
            a_old, a_new = xfade_alphas(t, xf["delay"])
            if xf.get("hold") is not None:
                # Reduced motion, still at the old view's size: the new view waits for the
                # window to take its own, which happens after a frame shows the old view
                # gone (a resized window shows its last frame until it is painted again).
                a_new = 0.0
                if not snapshot and a_old <= 0.0:
                    xf["empty"] = True
            if a_old > 0.0:
                ow, oh = xf["w"], xf["h"]
                self._blit(g, xf["surf"], ow, oh, 0.0, 0.0, float(ow), float(oh), alpha=a_old)
            if a_new > 0.0:
                surf = self._surface("view", w, h)
                self._draw_view(surf.graphics, w, h, now, pressed_pose=pressed_pose, box_text=True)
                surf.flush()
                if xf["scale_in"]:
                    rest = view_in_rise(t)
                    k = 1.0 - (1.0 - VIEW_IN_SCALE) * rest
                    dy = VIEW_IN_RISE_DIP * self._dpi_scale * rest
                    dw, dh = w * k, h * k
                    self._blit(g, surf, w, h, (w - dw) / 2.0, (h - dh) / 2.0 + dy, dw, dh, alpha=a_new, smooth=True)
                else:
                    self._blit(g, surf, w, h, 0.0, 0.0, float(w), float(h), alpha=a_new)
            old_p, new_p = bool(xf["old_progress"]), beam > 0.0
            beam = 1.0 if (old_p and new_p) else (a_new if new_p else (a_old if old_p else 0.0))
        else:
            self._draw_view(
                g, w, h, now, clip=clip, pressed_pose=pressed_pose, box_text=snapshot or not self._boxes_live
            )
        if overlay:
            g.SmoothingMode = Drawing2D.SmoothingMode.AntiAlias
            done = self._done
            if done is not None and self._motion == "full":
                left = sheen_left(now - done["t0"], float(w))
                if left is not None:
                    self._draw_sheen(g, w, h, left)
            pen = res.pen
            pen.Color = self._gcol(res.rgb["border"])
            pen.Width = float(max(1.0, self._dpi_scale))
            self._ov()["draw_rect"](g, pen, 0, 0, w - 1, h - 1)
            if beam > 0.0 or done is not None:
                self._draw_beam(g, w, h, now, beam)

    def _blit(
        self,
        g: Any,
        surf: _Surface,
        sw: int,
        sh: int,
        dx: float,
        dy: float,
        dw: float,
        dh: float,
        alpha: float = 1.0,
        smooth: bool = False,
    ) -> None:
        """Draw the top-left sw x sh of `surf` into (dx, dy, dw, dh), translucent when
        alpha < 1; `smooth` resamples it (scaled or between pixels). Fades go through
        GDI's AlphaBlend: GDI+ fades an image with a colour matrix at ~35 ns a pixel,
        7 ms a frame for a result card."""
        alpha = max(0.0, min(1.0, float(alpha)))
        if alpha <= 0.0 or sw < 1 or sh < 1:
            return
        if smooth:
            # Resample over the background into a GDI+ bitmap: drawn straight onto a DC,
            # GDI+ resamples at half the speed (~30 ns a pixel, 5 ms for a result card).
            left, top = max(0, math.floor(dx)), max(0, math.floor(dy))
            right, bottom = math.ceil(dx + dw), math.ceil(dy + dh)
            if right <= left or bottom <= top:
                return
            scratch = self._surface("scaled", right, bottom, alpha=True)
            scratch.graphics.Clear(self._gcol(self._res.rgb["bg"]))
            self._draw_scaled(scratch.graphics, surf, sw, sh, dx, dy, dw, dh)
            scratch.flush()
            src, sx, sy = scratch, left, top
            ox, oy, ow, oh = left, top, right - left, bottom - top
        else:
            src, sx, sy = surf, 0, 0
            ox, oy, ow, oh = int(round(dx)), int(round(dy)), int(sw), int(sh)
        hp = g.GetHdc()
        try:
            hdc = int(hp.ToInt64())
            if alpha >= 0.999:
                _gdi32.BitBlt(hdc, ox, oy, ow, oh, src.hdc, sx, sy, SRCCOPY)
            else:
                blend = _BLENDFUNCTION(0, 0, max(1, min(255, int(round(255.0 * alpha)))), 0)
                _msimg32.AlphaBlend(hdc, ox, oy, ow, oh, src.hdc, sx, sy, ow, oh, blend)
        finally:
            g.ReleaseHdc(hp)

    @staticmethod
    def _draw_scaled(g: Any, surf: _Surface, sw: int, sh: int, dx: float, dy: float, dw: float, dh: float) -> None:
        """Filtered, sub-pixel placed copy of the top-left sw x sh of `surf`. GDI+'s
        HighQualityBilinear runs twice as fast as its Bilinear (3 against 7 ms for a
        result card), and image attributes would put either on a slow path."""
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore

        g.InterpolationMode = Drawing2D.InterpolationMode.HighQualityBilinear
        g.PixelOffsetMode = Drawing2D.PixelOffsetMode.Half
        _draw_image_rect(g, surf.bitmap, (dx, dy, dw, dh), sw, sh)
        g.PixelOffsetMode = Drawing2D.PixelOffsetMode.Default
        g.InterpolationMode = Drawing2D.InterpolationMode.Default

    def _draw_view(
        self,
        g: Any,
        w: int,
        h: int,
        now: float,
        clip: tuple[int, int, int, int] | None = None,
        pressed_pose: bool = False,
        box_text: bool = False,
    ) -> None:
        """The current view at w x h. Shapes first (GDI+), the gliding highlight over the
        chips, badges and dots, then every label in one GDI pass (ClearType text exactly
        like TextRenderer's) and the busy text's shimmer (GDI+)."""
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore

        res = self._res
        ov = self._ov()
        rgb = res.rgb
        s = self._dpi_scale
        gcol = self._gcol
        brush, pen = res.brush, res.pen
        g.SmoothingMode = Drawing2D.SmoothingMode.AntiAlias
        g.Clear(gcol(rgb["bg"]))
        c_bg, c_elev, c_hover, c_border = rgb["bg"], rgb["elev"], rgb["hover"], rgb["border"]
        c_text, c_muted, c_accent, c_accent_bg = rgb["text"], rgb["muted"], rgb["accent"], rgb["accent_bg"]
        c_danger, c_success, c_accent_fg = rgb["danger"], rgb["success"], rgb["accent_fg"]
        pen_w = float(max(1.0, s))
        r7 = 7.0 * s
        glide = self._glide_active()
        progress = self._needs_progress()
        chips_elapsed = (now - self._chips_t0) if self._chips_t0 else None
        has_icon = bool(res.hfonts.get("icon"))
        texts: list[tuple[Any, ...]] = []
        badges: list[tuple[float, float, float, float, float, tuple[int, int, int], float]] = []
        dots: list[tuple[float, float, float, tuple[int, int, int], int]] = []
        # The primary chip's fill goes over the gliding highlight (it has its own hover).
        late: list[tuple[float, float, float, float, float, tuple[int, int, int]]] = []
        shimmer: tuple[Any, ...] | None = None
        word_bottom = 0.0  # what is drawn of a word entry ends here

        for idx, (rx, ry, rw, rh, it) in enumerate(self._live_rects(w, h)):
            if rw < 1 or rh < 1:
                continue
            if clip is not None and (rx > clip[2] or ry > clip[3] or rx + rw < clip[0] or ry + rh < clip[1]):
                continue
            kind = it["kind"]
            if kind == "rule":
                brush.Color = gcol(c_border)
                ov["fill_rect"](g, brush, float(rx), float(ry), float(rw), float(rh))
                continue
            hv = self._hover_level(idx, it)
            appear = 1.0
            if chips_elapsed is not None:
                # Just opened: chip i rises into place with its colours coming out of the
                # background (GDI text cannot be drawn translucent: a colour mix).
                prog = chip_progress(idx, chips_elapsed)
                if prog <= 0.0:
                    continue
                if prog < 1.0:
                    e = spring_curve(prog)
                    ry = ry + int(round((1.0 - e) * CHIP_RISE_DIP * s))
                    appear = min(1.0, e)

            if kind == "status":
                mode = self._mode
                x0 = int(round(rx + (CHECK_INSET_DIP if mode == "result" else 2.0) * s))
                answered = mode == "result" and not self._streaming
                if answered:
                    leaving = self._draw_check(g, x0, ry, rh, now, c_success, c_bg, c_accent)
                    if leaving is not None:
                        dots.append(leaving)
                elif mode == "toast" and has_icon:
                    ok = self._toast_kind == "success"
                    ix = x0 - int(s)
                    texts.append(("icon", ICON_GLYPHS["check" if ok else "warn"], ix, int(ry),
                                  ix + int(round(14 * s)), int(ry + rh), c_success if ok else c_danger,
                                  DT_LABEL_CENTER, None))
                else:
                    dot_d = max(6, int(round(7 * s)))
                    dot_y = int(ry + (rh - dot_d) / 2)
                    if mode == "notice":
                        dot_c = {"error": c_danger, "approval": rgb["warning"]}.get(self._notice_kind, c_success)
                    else:
                        dot_c = c_danger if mode == "error" else (c_success if mode == "toast" else c_accent)
                        if mode == "empty":
                            dot_c = c_muted
                    alpha = 255
                    if progress:
                        # Breathing dot: between 35% and 100% opacity.
                        alpha = int(90 + 165 * (0.5 + 0.5 * math.sin(now * 2.0 * math.pi / BREATH_S)))
                    dot_x = float(x0)
                    if mode == "result":  # centred in the slot the check badge takes
                        dot_x = x0 + CHECK_BADGE_DIP * s / 2.0 - dot_d / 2.0
                    dots.append((dot_x, float(dot_y), float(dot_d), dot_c, alpha))
                lead = RESULT_TITLE_DIP if mode == "result" else 16.0
                tx = int(round(rx + lead * s))
                main = self._status_text
                if mode == "busy" and now - self._busy_started >= STALL_HINT_S:
                    main = "還在等待回應"  # shorter than any action's text: the pill keeps its width
                main_w = self._text_w("label", main)
                avail = int(rw - (lead - 2.0) * s)
                main_box = max(1, min(avail, main_w + int(2 * s)))
                if mode in ("busy", "reading"):
                    shimmer = (main, tx, int(ry), main_box, int(rh), main_w)
                else:
                    texts.append(("label", main, tx, int(ry), tx + main_box, int(ry + rh),
                                  c_danger if mode == "error" else c_text,
                                  DT_LABEL if mode == "result" else DT_LABEL | DT_END_ELLIPSIS, None))
                sx = tx + main_w + int(8 * s)
                sw = int(rx + rw) - sx
                suffix = ""
                if mode == "busy":
                    suffix = f"{max(0.0, now - self._busy_started):.1f}s"
                elif mode == "result":
                    suffix = self._result_suffix(now, max(1, sw))
                if suffix:
                    if sw > 4:
                        texts.append(("label", suffix, sx, int(ry), sx + sw, int(ry + rh),
                                      rgb["warning"] if mode == "result" and self._result_note
                                      else readable(c_success, c_bg, c_text) if isinstance(self._drawn, QuickAnswer)
                                      and mode == "result" else c_muted,
                                      DT_LABEL | DT_END_ELLIPSIS, None))
                continue

            if kind == "count":  # how much is selected: said, not pressed
                texts.append(("label", str(it["label"]), int(round(rx + 6 * s)), int(ry), int(rx + rw), int(ry + rh),
                              mix_rgb(c_bg, c_muted, appear), DT_LABEL, None))
                continue

            if kind == "orig_body":
                # Original text: quiet panel with a rail on the left.
                brush.Color = gcol(c_border)
                ov["fill_rect"](g, brush, float(int(rx + s)), float(int(ry + 2 * s)),
                                float(max(2, int(round(2.5 * s)))), float(int(rh - 4 * s)))
                if box_text:
                    self._box_text_op(texts, "orig", rx, ry, rw, rh)
                continue

            if kind == "body":
                path = self._round_path(float(rx), float(ry), float(rw), float(rh), r7)
                brush.Color = gcol(c_elev)
                g.FillPath(brush, path)
                pen.Color = gcol(c_border)
                pen.Width = pen_w
                g.DrawPath(pen, path)
                if self._pending:
                    self._draw_skeleton(g, rx, ry, rw, rh, now)
                elif self._word is not None or self._drawn is not None:
                    if self._streaming:
                        self._draw_skeleton(g, rx, ry, rw, rh, now)
                    inset = int(self._box_info.get("body_pad", 0))
                    word_bottom = ry + rh - inset // 2
                    x0, y0 = int(rx) + inset, int(ry) + inset
                    word_clip = (int(rx), int(ry), int(rx + rw), int(ry + rh))
                    for op, ox, oy, ow, oh, body, font, colour, flags in self._word_ops:
                        if y0 + oy + (oh if op == "text" else 0) > word_bottom and y0 + oy >= word_bottom:
                            continue  # the window is still growing down to it
                        if op == "swatch":
                            path = self._round_path(float(x0 + ox), float(y0 + oy), float(ow), float(oh), 4.0 * s)
                            brush.Color = gcol(colour)
                            g.FillPath(brush, path)
                            pen.Color = gcol(c_border)
                            pen.Width = pen_w
                            g.DrawPath(pen, path)
                        elif op == "line":
                            brush.Color = gcol(c_border)
                            ov["fill_rect"](g, brush, float(x0 + ox), float(y0 + oy), float(ow), float(oh))
                        else:
                            texts.append((font, body, x0 + ox, y0 + oy, x0 + ox + ow, y0 + oy + oh, rgb[colour],
                                          flags, word_clip))
                elif box_text:
                    self._box_text_op(texts, "body", rx, ry, rw, rh)
                continue

            if it.get("in_word") and ry + rh > word_bottom:
                continue
            if kind == "change":
                # What went (struck) and what came; turned back, the other way round.
                tint = c_muted if it["off"] else (c_danger if it["state"] == "old" else c_success)
                ground = mix_rgb(c_elev, tint, CHANGE_FILL + (CHANGE_HOVER - CHANGE_FILL) * hv)
                brush.Color = gcol(ground)
                g.FillPath(brush, self._round_path(float(rx), float(ry), float(rw), float(rh), 3.0 * s))
                if it["off"]:
                    fg = c_text if it["state"] == "old" else readable(c_muted, ground, c_text)
                else:
                    fg = readable(tint, ground, c_text)
                if it["struck"]:
                    brush.Color = gcol(fg)
                    ov["fill_rect"](g, brush, float(rx), float(int(ry + rh / 2.0 + s)), float(rw), float(max(1, int(s))))
                texts.append(("label", str(it["label"]), int(rx), int(ry), int(rx + rw + 2 * s), int(ry + rh), fg,
                              DT_LABEL, None))
                continue
            if kind in GHOST_KINDS and it.get("style") != "pill":
                ground = c_elev if it.get("in_word") else c_bg
                # Ghost action button (Web UI .act-btn.ghost): no fill or border at rest,
                # accent tint on hover (and while pressed), success colour once copied.
                copied = bool(it.get("copied"))
                ps = self._press_scale_of(it, PRESS_SCALE, now, pressed_pose)
                pressed = (1.0 - ps) / (1.0 - PRESS_SCALE) if ps < 1.0 else 0.0
                hf = max(hv, min(1.0, pressed))
                if it.get("disabled"):
                    fg = mix_rgb(ground, c_muted, 0.45)  # nothing to copy or paste yet
                else:
                    fg = c_success if copied else mix_rgb(c_muted, c_accent, hv)
                if hf > 0.0:
                    fx, fy, fw, fh = _scaled(float(rx), float(ry), float(rw), float(rh), ps)
                    brush.Color = gcol(mix_rgb(ground, c_accent_bg, hf))
                    g.FillPath(brush, self._round_path(fx, fy, fw, fh, r7 * ps))
                label = str(it["label"])
                label_w = self._text_w("label", label)
                icon_sz = int(round(12 * s))
                icon_gap = int(round(5 * s))
                content_w = (icon_sz + icon_gap if has_icon else 0) + label_w
                cx = int(round(rx + (rw - content_w) / 2.0))
                if has_icon:
                    glyph = ICON_GLYPHS.get("check" if copied else str(it.get("icon", "copy")), "")
                    texts.append(("icon", glyph, cx, int(ry), cx + icon_sz, int(ry + rh), fg, DT_LABEL_CENTER, None))
                    cx += icon_sz + icon_gap
                texts.append(("label", label, cx, int(ry), cx + max(1, label_w + int(2 * s)), int(ry + rh), fg,
                              DT_LABEL, None))
                continue

            pill = it.get("style") == "pill"
            primary = bool(it.get("primary"))
            icon_c: tuple[int, int, int] | None = None
            if primary:
                # The first action: filled with the accent, its own hover and press.
                rest_fill, hover_fill = c_accent, rgb["accent_hover"]
                txt = icon_c = c_accent_fg
            elif kind == "close" and not pill:
                rest_fill, hover_fill = c_bg, c_hover
                txt = mix_rgb(c_muted, c_text, hv)
            elif kind == "lookup":
                rest_fill, hover_fill = c_bg, c_accent_bg
                txt = mix_rgb(c_text, c_accent, hv)
            elif kind == "form" and it.get("on"):
                rest_fill, hover_fill, txt = c_accent_bg, c_accent_bg, c_accent
            elif it.get("quiet") or kind == "cancel" or pill:
                # (quiet: under the actions, no outline until hovered)
                rest_fill = c_bg if it.get("quiet") else c_elev
                hover_fill = c_accent_bg
                txt = mix_rgb(c_muted, c_accent, hv)
            else:
                # The other actions: outlined, their icon quiet until hovered.
                rest_fill, hover_fill = c_bg, c_accent_bg
                txt = mix_rgb(c_text, c_accent, hv)
                icon_c = mix_rgb(c_muted, c_accent, hv)
            outlined = (kind in ("action", "lookup") and not primary) or pill
            rest_border = c_border if outlined else rest_fill
            # At full motion the chips' hover fill is the gliding highlight (drawn over
            # them below); elsewhere each button fades its own fill.
            on_glide = glide and kind in GLIDE_KINDS and not primary
            ps = 1.0 if on_glide else self._press_scale_of(it, PRESS_SCALE, now, pressed_pose)
            pressed = (1.0 - ps) / (1.0 - PRESS_SCALE) if ps < 1.0 else 0.0
            hf = 0.0 if on_glide else max(hv, min(1.0, pressed))
            fill = mix_rgb(rest_fill, hover_fill, hf)
            # Buttons with no border at rest grow one out of their own fill on hover.
            has_border = outlined or (hf > 0.0 and not primary)
            border = mix_rgb(rest_border, c_accent, hf)
            if primary:
                badge_bg = mix_rgb(fill, c_accent_fg, 0.2)
                num_c = c_accent_fg
            else:
                badge_bg = mix_rgb(c_bg, c_accent, hv)
                # The digit switches colour halfway through the badge fill: blended, both
                # would pass through the same mid colour and the digit would vanish.
                num_c = c_bg if hv >= 0.5 else c_accent
            if appear < 1.0:
                fill = mix_rgb(c_bg, fill, appear)
                txt = mix_rgb(fill, txt, appear)
                if icon_c is not None:
                    icon_c = mix_rgb(fill, icon_c, appear)
                border = mix_rgb(c_bg, border, appear)
                badge_bg = mix_rgb(fill, badge_bg, appear)
                num_c = mix_rgb(badge_bg, num_c, appear)

            bx, by, bw, bh = _scaled(float(rx), float(ry), float(rw), float(rh), ps)
            if primary:
                late.append((bx, by, bw, bh, r7 * ps, fill))
            else:
                path = self._round_path(bx, by, bw, bh, r7 * ps)
                brush.Color = gcol(fill)
                g.FillPath(brush, path)
                if has_border:
                    pen.Color = gcol(border)
                    pen.Width = pen_w
                    g.DrawPath(pen, path)

            if kind == "close" and not pill:
                texts.append(("close", "×", int(rx), int(ry), int(rx + rw), int(ry + rh), txt, DT_LABEL_CENTER, None))
            elif kind in ("action", "speak_sel", "custom", "replace"):
                lx = int(round(rx + 9 * s))
                if has_icon:
                    isz = int(round(13 * s))
                    texts.append(("icon", str(it.get("glyph") or ICON_GLYPHS.get(str(it.get("icon", "")), "")), lx, int(ry), lx + isz, int(ry + rh),
                                  icon_c or txt, DT_LABEL_CENTER, None))
                    lx += isz + int(round(6 * s))
                kw = int(round(18 * s))
                keyed = bool(it.get("num"))
                kx = int(round(rx + rw - 6 * s)) - kw if keyed else int(rx + rw)
                ky = int(round(ry + (rh - kw) / 2.0))
                if keyed:
                    badges.append((float(kx), float(ky), float(kw), float(kw), 4.5 * s, badge_bg,
                                   self._press_scale_of(it, PRESS_BADGE_SCALE, now, pressed_pose)))
                if keyed and primary and has_icon:
                    texts.append(("icon", ICON_GLYPHS["enter"], kx, ky, kx + kw, ky + kw, num_c, DT_LABEL_CENTER, None))
                elif keyed:
                    texts.append(("num", "↵" if primary else str(it["num"]), kx, ky, kx + kw, ky + kw, num_c,
                                  DT_LABEL_CENTER, None))
                texts.append(("label", str(it["label"]), lx, int(ry), max(lx + 1, kx - int(round(6 * s))),
                              int(ry + rh), txt, DT_LABEL | DT_END_ELLIPSIS, None))
            else:
                texts.append(("label", str(it["label"]), int(rx), int(ry), int(rx + rw), int(ry + rh), txt,
                              DT_LABEL_CENTER, None))

        if glide and self._hl is not None:
            self._draw_highlight(g, now, pressed_pose)
        for bx, by, bw, bh, br, colour in late:
            brush.Color = gcol(colour)
            g.FillPath(brush, self._round_path(bx, by, bw, bh, br))
        for bx, by, bw, bh, br, colour, bs in badges:
            bx, by, bw, bh = _scaled(bx, by, bw, bh, bs)
            brush.Color = gcol(colour)
            g.FillPath(brush, self._round_path(bx, by, bw, bh, br * bs))
        for dx, dy, dd, colour, alpha in dots:
            brush.Color = gcol(colour, alpha)
            ov["fill_ellipse"](g, brush, dx, dy, dd, dd)
        self._draw_texts(g, texts)
        if shimmer is not None:
            self._draw_shimmer(g, now, *shimmer)

    def _box_text_op(self, texts: list[tuple[Any, ...]], which: str, rx: float, ry: float, rw: float, rh: float) -> None:
        """Stand in for a result text box that is hidden (pop, morph, snapshot): its
        text, wrapped and placed like the box shows it."""
        info = self._box_info
        rgb = self._res.rgb
        bp = int(info.get("body_pad", 0))
        if which == "body":
            text, inset, colour = info.get("body_text", ""), bp, rgb["text"]
            overflow = bool(info.get("overflow"))
            bottom = overflow and self._streaming  # the box follows the end
        else:
            text, inset, colour = info.get("orig_text", ""), int(info.get("orig_pad", 0)), rgb["muted"]
            bottom = False
        if not text:
            return
        x0, y0 = int(rx + bp), int(ry + inset)
        x1, y1 = int(rx + rw - bp) + int(info.get("bar_ext", 0)), int(ry + rh - inset)
        if x1 <= x0 or y1 <= y0:
            return
        if which == "body" and self._ink_runs and self._ink_text_ops(texts, x0, y0, x1, y1, bottom):
            return
        width = max(1, x1 - x0 - int(info.get("vscroll", 0)))
        top = y0
        if bottom:
            key = f"{which}_h"
            if info.get(f"{key}_w") != width:
                info[key] = self._text_h("label", text, width)
                info[f"{key}_w"] = width
            top = min(y0, y1 - int(info[key]))
        lines = self._box_lines(which)
        if lines is not None:
            # The box's own line breaks: DrawText breaks before other characters (it keeps
            # a comma off the start of a line), and the text jumped as the box took over.
            text, width = lines, 100_000
        texts.append(("label", text, x0, top, x0 + width, top + 1_000_000, colour, DT_BODY, (x0, y0, x1, y1)))

    def _ink_step(self, now: float) -> bool:
        """Drop runs that have settled; True while some streamed text is still settling."""
        if self._ink_runs:
            self._ink_runs = [r for r in self._ink_runs if now - r[2] < INK_S]
        return bool(self._ink_runs) and self._mode == "result"

    def _box_lines(self, which: str) -> str | None:
        """The text of a result box with a line feed where the box wraps it; None when the
        box cannot say. Read once a layout: the box keeps one width (`_size_box`)."""
        info = self._box_info
        key = f"{which}_lines"
        if key not in info:
            info[key] = None
            box = self._result_box if which == "body" else self._orig_box
            shown = info.get("show_orig") if which == "orig" else not self._pending
            if box is not None and not box.IsDisposed and shown:
                try:
                    hwnd = int(box.Handle.ToInt64())
                    count = int(_user32.SendMessageW(hwnd, EM_GETLINECOUNT, 0, 0))
                    starts = [int(_user32.SendMessageW(hwnd, EM_LINEINDEX, i, 0)) for i in range(count)]
                    text = str(box.Text)
                    info[key] = "\n".join(text[a:b].rstrip("\r\n") for a, b in line_ranges(text, starts))
                except Exception:
                    log.exception("tooltip line breaks failed")
        return info[key]

    def _size_box(self, name: str, box: Any, width: int, height: int, anew: bool) -> None:
        """Give a result box its width before anything is drawn: the pop and the slide
        draw its text with its line breaks."""
        width, height = max(1, int(width)), max(1, int(height))
        if int(box.Width) != width or anew:
            x, y = int(box.Left), int(box.Top)
            if anew:  # a re-created control wraps by its margins only once resized
                box.SetBounds(x, y, width + 1, height)
            box.SetBounds(x, y, width, height)
            self._box_bounds.pop(name, None)

    def _ink_lines(self) -> list[tuple[int, int]] | None:
        """The result text's lines exactly as the (hidden) result box wraps them."""
        box = self._result_box
        if box is None or box.IsDisposed or not self._ink_text:
            return None
        try:
            hwnd = int(box.Handle.ToInt64())
        except Exception:
            return None
        key = (hwnd, self._ink_text, self._box_bounds.get("body"))
        lay = self._ink_layout
        if lay is not None and lay["key"] == key:
            return lay["lines"]
        count = max(1, int(_user32.SendMessageW(hwnd, EM_GETLINECOUNT, 0, 0)))
        starts = [int(_user32.SendMessageW(hwnd, EM_LINEINDEX, i, 0)) for i in range(count)]
        lines = line_ranges(self._ink_text, starts)
        self._ink_layout = {"key": key, "lines": lines, "x": {}}
        return lines

    def _ink_text_ops(
        self, texts: list[tuple[Any, ...]], x0: int, y0: int, x1: int, y1: int, bottom: bool
    ) -> bool:
        """The result text drawn line by line where the box puts it, each new stretch in
        its settling colour (False: no layout to follow)."""
        lines = self._ink_lines()
        lay = self._ink_layout
        if not lines or lay is None:
            return False
        rgb = self._res.rgb
        lh = int(self._box_info.get("line_h") or 0) or int(round(17 * self._dpi_scale))
        text = self._ink_text
        top = min(y0, y1 - lh * len(lines)) if bottom else y0
        now = _now()
        runs = [(s, e, ink_colour(now - at, rgb["elev"], rgb["text"], rgb["accent"])) for s, e, at in self._ink_runs]
        xs: dict[tuple[int, int], int] = lay["x"]
        clip = (x0, y0, x1, y1)
        for i, (s, e) in enumerate(lines):
            y = top + i * lh
            if y + lh <= y0 or e <= s:
                continue
            if y >= y1:
                break
            cuts = {s, e}
            for rs, re_, _c in runs:
                if s < rs < e:
                    cuts.add(rs)
                if s < re_ < e:
                    cuts.add(re_)
            line_clip = clip if (y < y0 or y + lh > y1) else None
            points = sorted(cuts)
            for a, b in zip(points, points[1:]):
                colour = rgb["text"]
                for rs, re_, c in runs:
                    if rs <= a < re_:
                        colour = c
                xa = 0
                if a > s:
                    xa = xs.get((s, a), -1)
                    if xa < 0:
                        xa = xs[(s, a)] = self._text_w("label", text[s:a], cache=False)
                texts.append(("label", text[a:b], x0 + xa, y, x1, y + lh, colour, DT_RUN, line_clip))
        return True

    def _draw_check(
        self, g: Any, x0: int, ry: float, rh: float, now: float, colour: tuple[int, int, int],
        bg: tuple[int, int, int], dot_colour: tuple[int, int, int],
    ) -> tuple[float, float, float, tuple[int, int, int], int] | None:
        """The answer is complete: a check in a circle, in the success colour, centred in
        the dot's slot (x0 is the slot's left edge). Just after (full motion) the dot
        shrinks away, the circle is drawn round from the top and the check inside it;
        reduced motion fades it in. Returns the leaving dot, if any, for the dot pass."""
        res = self._res
        s = self._dpi_scale
        ov = self._ov()
        dot_d = float(max(6, int(round(7 * s))))
        cx, cy = x0 + CHECK_BADGE_DIP * s / 2.0, float(ry) + float(rh) / 2.0
        dot_scale, ring, drawn, scale, fade = 0.0, 1.0, 1.0, 1.0, 1.0
        done = self._done
        if done is not None:
            t = now - done["t0"]
            if self._motion == "full":
                dot_scale, ring, drawn, scale = check_frame(t)
            elif self._motion == "reduced":
                fade = cubic_bezier(*EASE_OUT, max(0.0, min(1.0, t / CHECK_FADE_S)))
        col = mix_rgb(bg, colour, fade)
        r = CHECK_BADGE_DIP * s * scale / 2.0 - 0.75 * s
        if ring > 0.0:
            # A faint fill comes up with the circle.
            res.brush.Color = self._gcol(mix_rgb(bg, colour, CHECK_FILL * fade * ring))
            ov["fill_ellipse"](g, res.brush, float(cx - r), float(cy - r), float(2 * r), float(2 * r))
            pen = res.round_pen
            pen.Width = float(max(1.2, 1.4 * s))
            pen.Color = self._gcol(col)
            sweep = 360.0 * ring
            if sweep >= 359.5:
                g.DrawEllipse(pen, float(cx - r), float(cy - r), float(2 * r), float(2 * r))
            elif sweep >= 4.0:  # GDI+ refuses a very short arc (OutOfMemoryException)
                try:
                    ov["draw_arc"](g, pen, float(cx - r), float(cy - r), float(2 * r), float(2 * r), -90.0, float(sweep))
                except Exception:
                    pass
        if drawn > 0.0:
            pen = res.round_pen
            pen.Width = float(max(1.3, 1.6 * s))
            pen.Color = self._gcol(col)
            for seg in polyline_part(check_points(cx, cy, 7.4 * s * scale), drawn):
                ov["draw_line"](g, pen, *(float(v) for v in seg))
        if dot_scale > 0.0:
            d = dot_d * dot_scale
            return (float(cx - d / 2.0), float(cy - d / 2.0), float(d), dot_colour, 255)
        return None

    def _draw_highlight(self, g: Any, now: float, pressed_pose: bool) -> None:
        hl = self._hl
        if hl is None or hl["alpha"] <= 0.0:
            return
        x, y = hl["x"].value(now), hl["y"].value(now)
        w, h = hl["w"].value(now), hl["h"].value(now)
        if w < 1.0 or h < 1.0:
            return
        s = self._dpi_scale
        k = 1.0
        press = self._press
        if press is not None and press["key"] == hl["key"] and self._motion == "full":
            k = PRESS_SCALE if pressed_pose else press_scale(now - press["t0"], PRESS_SCALE)
        x, y, w, h = _scaled(x, y, w, h, k)
        alpha = max(0, min(255, int(round(255.0 * cubic_bezier(*EASE_OUT, hl["alpha"])))))
        res = self._res
        path = self._round_path(x, y, w, h, 7.0 * s * k)
        res.brush.Color = self._gcol(res.rgb["accent_bg"], alpha)
        g.FillPath(res.brush, path)
        res.pen.Color = self._gcol(res.rgb["accent"], alpha)
        res.pen.Width = float(max(1.0, s))
        g.DrawPath(res.pen, path)

    def _draw_texts(self, g: Any, texts: list[tuple[Any, ...]]) -> None:
        """All labels of a frame in one GDI pass on the frame's own DC: DrawTextW with a
        transparent background, ClearType blended onto what is already drawn."""
        draw_texts(g, self._res.hfonts, texts)

    def _draw_shimmer(self, g: Any, now: float, text: str, x: int, y: int, w: int, h: int, text_w: int) -> None:
        """The busy text with a light sweeping across it (the demo's background-clip
        text gradient), at every motion level like the page's other progress cues."""
        import System.Drawing as Drawing  # type: ignore
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore
        import System.Drawing.Text as DrawingText  # type: ignore

        res = self._res
        width = max(1.0, float(text_w))
        span = max(8.0, SHIMMER_SPAN * width)
        key = (round(span, 1),)
        if res.shimmer is None or res.shimmer_key != key:
            # One light band per tile, muted -> peak -> muted. A triangular blend rather
            # than a ColorBlend: its .NET arrays cost ~20 ms on first use (a hitch in the
            # first morph into the running view).
            brush = Drawing2D.LinearGradientBrush(
                Drawing.PointF(0.0, 0.0),
                Drawing.PointF(float(span), 0.0),
                self._gcol(res.rgb["muted"]),
                self._gcol(res.rgb["peak"]),
            )
            brush.SetBlendTriangularShape(0.5)
            brush.WrapMode = Drawing2D.WrapMode.Tile
            if res.shimmer is not None:
                res.shimmer.Dispose()
            res.shimmer = brush
            res.shimmer_key = key
        brush = res.shimmer
        brush.ResetTransform()
        brush.TranslateTransform(float(x + shimmer_shift(now, width)), 0.0)
        g.TextRenderingHint = DrawingText.TextRenderingHint.ClearTypeGridFit
        g.DrawString(
            text, res.fonts["label"], brush, Drawing.RectangleF(float(x), float(y), float(w), float(h)), res.fmt
        )
        g.TextRenderingHint = DrawingText.TextRenderingHint.SystemDefault

    def _draw_beam(self, g: Any, w: int, h: int, now: float, strength: float) -> None:
        """The light running round the window's rounded edge while a run is in flight,
        swelling out of the background into the accent and back, drawn as short strokes
        along the outline (no .NET arrays). A finished run (self._done): the light races
        on until the ring is full, then the ring fades (full motion), or the beam just
        fades out (reduced)."""
        res = self._res
        rgb = res.rgb
        done = self._done
        fill = 0.0
        if done is not None:
            t = now - done["t0"]
            strength = done_strength(t, self._motion)
            if self._motion == "full":
                fill = done_fill(t)
        if strength <= 0.0:
            return
        border, pw = beam_line(self._dpi / 96.0, self._dpi_scale)
        # GDI+ puts pixel centres on whole coordinates, hence the half pixel.
        inset = border + pw / 2.0 - 0.5
        bw, bh = float(w - 2 * border - pw), float(h - 2 * border - pw)
        if bw < 4.0 or bh < 4.0:
            return
        radius = max(0.0, DWM_CORNER_DIP * self._dpi / 96.0 - border - pw / 2.0)
        total = round_rect_perimeter(bw, bh, radius)
        head = beam_phase(now) * total
        length = BEAM_LEN * total
        bg, accent = rgb["bg"], rgb["accent"]
        ov = self._ov()
        line, arc = ov["draw_line"], ov["draw_arc"]
        pen = res.pen
        pen.Width = float(pw)

        def stroke(s0: float, s1: float, colour: tuple[int, int, int]) -> None:
            pen.Color = self._gcol(colour)
            for p in outline_pieces(inset, inset, bw, bh, radius, s0, s1):
                if p[0] == "line":
                    line(g, pen, float(p[1]), float(p[2]), float(p[3]), float(p[4]))
                elif piece_length(p) >= 1.0:
                    arc(g, pen, float(p[1]), float(p[2]), float(p[3]), float(p[3]), float(p[4]), float(p[5]))
                else:
                    # GDI+ refuses an arc a few hundredths of a pixel long
                    # (OutOfMemoryException): a short one is drawn as its chord.
                    line(g, pen, *arc_chord(p))

        tail = head - length
        steps = beam_steps(length, self._dpi_scale)
        for i in range(steps):
            k = beam_strength((i + 0.5) / steps)
            # Opaque colours over the background, each stroke reaching a little under the
            # next: two antialiased ends meeting exactly would leave a notch.
            s1 = tail + (i + 1) * length / steps + (1.0 if i + 1 < steps else 0.0)
            stroke(tail + i * length / steps, s1, mix_rgb(bg, accent, k * strength))
        if fill > 0.0:
            # The ring fills ahead from the brightest point and eats the tail.
            peak = tail + BEAM_PEAK_U * length
            stroke(peak, peak + fill * total, mix_rgb(bg, accent, strength))

    def _draw_sheen(self, g: Any, w: int, h: int, left: float) -> None:
        """The soft band of light crossing a finished card once (full motion): one
        two-colour gradient (transparent -> the head colour -> transparent), slid along."""
        import System.Drawing as Drawing  # type: ignore
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore

        res = self._res
        span = max(8.0, SHEEN_SPAN * w)
        key = (round(span, 1),)
        if res.sheen is None or res.sheen_key != key:
            head = res.rgb["head"]
            brush = Drawing2D.LinearGradientBrush(
                Drawing.PointF(0.0, 0.0),
                Drawing.PointF(float(span), 0.0),
                self._gcol(head, 0),
                self._gcol(head, max(1, int(round(255 * SHEEN_PEAK)))),
            )
            brush.SetBlendTriangularShape(0.5)
            if res.sheen is not None:
                res.sheen.Dispose()
            res.sheen, res.sheen_key = brush, key
        x0, x1 = max(0.0, left), min(float(w), left + span)
        if x1 <= x0:
            return
        brush = res.sheen
        brush.ResetTransform()
        brush.TranslateTransform(float(left), 0.0)
        self._ov()["fill_rect"](g, brush, float(x0), 0.0, float(x1 - x0), float(h))

    def _draw_skeleton(self, g: Any, rx: float, ry: float, rw: float, rh: float, now: float) -> None:
        """Placeholder lines of a card waiting for its first words, pulsing together out
        of the card's fill (a colour mix: no translucent fills)."""
        info = self._box_info
        res = self._res
        bp = float(info.get("body_pad", 0))
        line_h = float(info.get("line_h") or 0) or 17.0 * self._dpi_scale
        inner = float(rw) - 2.0 * bp
        if inner < 4.0:
            return
        bar_h = float(max(4, int(round(line_h * 0.5))))
        res.brush.Color = self._gcol(mix_rgb(res.rgb["elev"], res.rgb["skeleton"], skeleton_pulse(now)))
        bottom = float(ry + rh) - bp + 1.0
        y = float(ry) + bp + float(info.get("skeleton_top", 0)) + (line_h - bar_h) / 2.0
        for frac in info.get("skeleton", ()):
            top = float(int(round(y)))
            if top + bar_h > bottom:
                break
            width = float(max(int(bar_h), int(round(inner * frac))))
            g.FillPath(res.brush, self._round_path(float(int(rx + bp)), top, width, bar_h, bar_h / 2.0))
            y += line_h
