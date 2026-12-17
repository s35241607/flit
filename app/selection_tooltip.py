from __future__ import annotations

import ctypes
import functools
import logging
import math
import threading
import time
from ctypes import wintypes
from typing import Any, Callable

from hotkey import apply_window_chrome, force_foreground, get_foreground_info

log = logging.getLogger("flit")

# Private user32 / gdi32 instances (never mutate the shared ctypes.windll ones pywebview uses).
_user32 = ctypes.WinDLL("user32", use_last_error=True)
_gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_msimg32 = ctypes.WinDLL("msimg32", use_last_error=True)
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


_user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.ShowWindow.restype = wintypes.BOOL
_user32.SetWindowPos.argtypes = [
    wintypes.HWND, ctypes.c_ssize_t, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint,
]
_user32.SetWindowPos.restype = wintypes.BOOL
_user32.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT]
_user32.SystemParametersInfoW.restype = wintypes.BOOL
_user32.DrawTextW.argtypes = [wintypes.HDC, wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(wintypes.RECT), wintypes.UINT]
_user32.DrawTextW.restype = ctypes.c_int
_user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_user32.SendMessageW.restype = ctypes.c_ssize_t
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
HWND_TOPMOST = -1
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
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
}
# Header / footer buttons drawn as ghost buttons (Web UI .act-btn.ghost).
GHOST_KINDS = ("copy", "paste", "retry", "switch", "orig", "continue")
# Action-bar chips the gliding highlight moves between.
GLIDE_KINDS = ("action", "custom", "close")
SUCCESS_DARK = "#34D399"
SUCCESS_LIGHT = "#059669"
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
# Progress (breathing dot, shimmering busy text, comet bar) runs at every level, like the
# page's spinners. Frames come from _FramePump only while something moves.
SPRING = (380.0, 27.0)  # stiffness, damping (unit mass): the page's --spring, ~5% past the target
GLIDE = (520.0, 38.0)  # --glide: a highlight moving between chips, ~1% past
BOUNCY = (560.0, 24.0)  # --bouncy: a pressed key springing back, ~16% past
SPRING_S = 0.41  # until --spring has settled (--dur-spring)
BOUNCY_S = 0.51
EASE_IN = (0.42, 0.0, 1.0, 1.0)
EASE_OUT = (0.0, 0.0, 0.58, 1.0)
FADE_S = 0.12  # window fade-in (--dur-fast)
POP_SCALE = 0.86  # the window starts at this size...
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
PRESS_BADGE_SCALE = 0.82  # number badge
PRESS_S = PRESS_HOLD_S + BOUNCY_S
XFADE_OUT_S = 0.10  # the old view fades out (ease-in)...
XFADE_IN_DELAY_S = 0.08  # ...the new one fades in after this (ease-out)...
XFADE_IN_S = 0.18
VIEW_IN_DELAY_S = 0.06  # ...rising the last few px on the spring
VIEW_IN_RISE_DIP = 3.0
VIEW_IN_SCALE = 0.97  # ...from slightly smaller (full)
XFADE_S = max(XFADE_IN_DELAY_S + XFADE_IN_S, VIEW_IN_DELAY_S + SPRING_S)
EXIT_S = 0.16  # the afterimage fades out (ease-in)...
EXIT_SCALE = 0.9  # ...shrinking to this toward the selection (full)
SHIMMER_PERIOD_S = 1.6  # busy text: a light sweeps across it
SHIMMER_SPAN = 2.0  # one band of light (muted -> peak -> muted) is this many text widths wide
COMET_PERIOD_S = 1.25  # progress comet crossing the bottom edge
COMET_LEN = 0.40  # of the track
COMET_EASE = (0.65, 0.0, 0.35, 1.0)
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
    return 1.0 - spring_curve((t - VIEW_IN_DELAY_S) / SPRING_S)


def exit_frame(t: float, shrink: bool = True) -> tuple[float, float]:
    """(scale, opacity) of the afterimage t seconds after the toolbar hid."""
    e = cubic_bezier(*EASE_IN, t / EXIT_S)
    return (1.0 - (1.0 - EXIT_SCALE) * e) if shrink else 1.0, 1.0 - e


def comet_span(t: float) -> tuple[float, float]:
    """(left, right) of the progress comet as fractions of the track at time t: it enters
    from the left and leaves on the right every COMET_PERIOD_S, easing in and out."""
    phase = (t % COMET_PERIOD_S) / COMET_PERIOD_S
    left = -COMET_LEN + cubic_bezier(*COMET_EASE, phase) * (1.0 + COMET_LEN)
    return left, left + COMET_LEN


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
        "muted": "#8A98B0",
        "accent": "#60A5FA",
        "accent_bg": "#1B2C44",
        "danger": "#F87171",
        "light": False,
    },
    "sakura-night": {
        "bg": "#1C1420",
        "elevated": "#261B2C",
        "hover": "#35243D",
        "border": "#462E50",
        "text": "#FAF0F6",
        "muted": "#B597AC",
        "accent": "#F472B6",
        "accent_bg": "#3A1E33",
        "danger": "#FB7185",
        "light": False,
    },
    "cyberpunk": {
        "bg": "#10101E",
        "elevated": "#17172B",
        "hover": "#21213D",
        "border": "#1F5D6B",
        "text": "#EEF9FF",
        "muted": "#849FBC",
        "accent": "#00F0FF",
        "accent_bg": "#10323F",
        "danger": "#FF2A85",
        "light": False,
    },
    "matcha": {
        "bg": "#141C18",
        "elevated": "#1C2721",
        "hover": "#26362E",
        "border": "#2E4338",
        "text": "#ECF5EF",
        "muted": "#8FA998",
        "accent": "#4ADE80",
        "accent_bg": "#193424",
        "danger": "#F87171",
        "light": False,
    },
    "espresso": {
        "bg": "#1D1714",
        "elevated": "#28201B",
        "hover": "#362B24",
        "border": "#4A3A30",
        "text": "#F7EFE8",
        "muted": "#B49E8E",
        "accent": "#F59E0B",
        "accent_bg": "#3A2A15",
        "danger": "#F87171",
        "light": False,
    },
    "aurora": {
        "bg": "#101827",
        "elevated": "#172236",
        "hover": "#21314D",
        "border": "#29445C",
        "text": "#ECF8F9",
        "muted": "#8AA9B8",
        "accent": "#2DD4BF",
        "accent_bg": "#14343B",
        "danger": "#FB7185",
        "light": False,
    },
    "sakura-light": {
        "bg": "#FFFFFF",
        "elevated": "#FCEEF4",
        "hover": "#F9DFEA",
        "border": "#F2C6D9",
        "text": "#2C1622",
        "muted": "#8A6076",
        "accent": "#EC4899",
        "accent_bg": "#FDE4F0",
        "danger": "#E11D48",
        "light": True,
    },
    "nordic": {
        "bg": "#FFFFFF",
        "elevated": "#EFF1F5",
        "hover": "#E2E8F0",
        "border": "#D1D9E6",
        "text": "#111827",
        "muted": "#64748B",
        "accent": "#2563EB",
        "accent_bg": "#DBEAFE",
        "danger": "#DC2626",
        "light": True,
    },
    "cream": {
        "bg": "#FFFDF9",
        "elevated": "#F3ECE2",
        "hover": "#EAE0D0",
        "border": "#DDD0BD",
        "text": "#291E14",
        "muted": "#806B58",
        "accent": "#D97706",
        "accent_bg": "#FEF3C7",
        "danger": "#DC2626",
        "light": True,
    },
    "mint-breeze": {
        "bg": "#FFFFFF",
        "elevated": "#E7F6F0",
        "hover": "#D5EFE5",
        "border": "#BCE3D5",
        "text": "#102620",
        "muted": "#537A6F",
        "accent": "#0D9488",
        "accent_bg": "#CCFBF1",
        "danger": "#DC2626",
        "light": True,
    },
    "lavender-mist": {
        "bg": "#FFFFFF",
        "elevated": "#EFEAFD",
        "hover": "#E3DAFB",
        "border": "#D3C5F8",
        "text": "#1F1636",
        "muted": "#6B5D8C",
        "accent": "#7C3AED",
        "accent_bg": "#EDE9FE",
        "danger": "#E11D48",
        "light": True,
    },
    "sunset-peach": {
        "bg": "#FFFFFF",
        "elevated": "#FDEEE5",
        "hover": "#FBE0D0",
        "border": "#F5CCB4",
        "text": "#2D180E",
        "muted": "#8C5E48",
        "accent": "#EA580C",
        "accent_bg": "#FFEDD5",
        "danger": "#DC2626",
        "light": True,
    },
    "oled": {
        "bg": "#0A0A0A",
        "elevated": "#141414",
        "hover": "#202020",
        "border": "#2E2E2E",
        "text": "#F5F5F5",
        "muted": "#9A9A9A",
        "accent": "#F0F0F0",
        "accent_bg": "#262626",
        "danger": "#F87171",
        "light": False,
    },
    "terminal": {
        "bg": "#071009",
        "elevated": "#0C190F",
        "hover": "#13261A",
        "border": "#1F4A22",
        "text": "#B9F6A8",
        "muted": "#6FB85C",
        "accent": "#4AF626",
        "accent_bg": "#123A12",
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
        "muted": "#BE97A0",
        "accent": "#F43F5E",
        "accent_bg": "#3D1520",
        "danger": "#FB7185",
        "light": False,
    },
    "paper": {
        "bg": "#FAF8F3",
        "elevated": "#ECE6DA",
        "hover": "#E2DACB",
        "border": "#CFC5B4",
        "text": "#1F1C18",
        "muted": "#6E655B",
        "accent": "#B42318",
        "accent_bg": "#F3DCD6",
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
        "muted": "#3D3D3D",
        "accent": "#0039B3",
        "accent_bg": "#DCE4F7",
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
        "muted": "#7D756E",
        "accent": "#566985",
        "accent_bg": "#DFE3EA",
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
        self.attrs: Any = None
        self.matrix: Any = None
        self.fmt: Any = None
        self.shimmer: Any = None
        self.shimmer_key: tuple[Any, ...] | None = None
        self.comet: Any = None
        self.comet_key: tuple[Any, ...] | None = None
        self.comet_pad = 0

    def dispose(self) -> None:
        for handle in self.hfonts.values():
            if handle:
                _gdi32.DeleteObject(handle)
        self.hfonts = {}
        for obj in (*self.fonts.values(), self.brush, self.pen, self.attrs, self.fmt, self.shimmer, self.comet):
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
        # Progress alone (busy dot, comet) needs no more than ~72 fps.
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

    def _draw_shadow(
        self,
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
        f = max(2, int(round(self.SHADOW_BLUR_DIP * scale)))
        sw, sh = size[0] // f + 3, size[1] // f + 3
        gain = 1.0 if light else self.SHADOW_DARK_GAIN
        small = Drawing.Bitmap(sw, sh, Imaging.PixelFormat.Format32bppPArgb)
        try:
            sg = Drawing.Graphics.FromImage(small)
            try:
                sg.SmoothingMode = Drawing2D.SmoothingMode.AntiAlias
                sg.PixelOffsetMode = Drawing2D.PixelOffsetMode.Half  # as the scale-up reads it
                sg.Clear(Drawing.Color.Transparent)
                for inset_dip, drop_dip, alpha in self.SHADOW_LAYERS_DIP:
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
        blend = _BLENDFUNCTION(0, 0, max(0, min(255, int(round(255.0 * alpha * self._alpha0)))), AC_SRC_ALPHA)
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
        on_continue_result: Callable[[str, str, str], None] | None = None,
        get_motion: Callable[[], str] | None = None,
    ) -> None:
        self._get_host_form = get_host_form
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
        # (original text, result, action name) -> open the main window to follow up.
        self._on_continue_result = on_continue_result
        self._result_text: str = ""
        self._result_box_text: str = ""
        self._orig_box: Any = None
        self._orig_expanded: bool = False
        self._streaming: bool = False
        self._result_elapsed: float | None = None
        # Coalesced partial answers (show_result): the newest one, and whether a flush
        # is already queued on the UI thread.
        self._stream_lock = threading.Lock()
        self._stream_next: tuple[str, str, float | None] | None = None
        self._stream_posted = False
        self._busy_started: float = 0.0
        self._last_actions: list[dict[str, Any]] = []
        self._last_action_id: str = ""
        self._skin_id: str = "midnight"
        self._ui_zoom: int = 100
        self._toast_token: object | None = None
        self._toast_kind: str = "success"
        self._result_box: Any = None
        self._form: Any = None
        self._handlers: tuple[Any, ...] = ()
        self._mode: str = "actions"  # "actions" | "busy" | "error" | "result" | "toast"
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
        self._view: tuple[Any, ...] | None = None
        # Motion state (all on _now()); None / 0.0 means "not running".
        self._motion: str = "full"
        self._pop: dict[str, Any] | None = None
        self._geo: list[SpringValue] | None = None
        self._geo_active: bool = False
        self._xfade: dict[str, Any] | None = None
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
        self._pump = _FramePump(self._get_host_form, self._on_frame)

    # ---- public API (any thread) ----------------------------------------------------

    def show(
        self,
        text: str,
        actions: list[dict[str, Any]],
        anchor: dict[str, int],
        skin_id: str = "midnight",
        ui_zoom: int = 100,
    ) -> bool:
        def _ui_show() -> None:
            # A fresh selection: collapse the original-text panel again.
            self._orig_expanded = False
            self._result_elapsed = None
            self._show_on_ui_thread(text, actions, anchor, skin_id, ui_zoom)

        return self._post(_ui_show, "show")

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

    def show_busy(self, action_name: str) -> None:
        self._drop_pending_stream()
        self._post(
            lambda: self._show_status_on_ui_thread("busy", f"正在執行「{action_name}」"),
            "show_busy",
        )

    def show_error(self, message: str) -> None:
        short = (message or "執行失敗").splitlines()[0][:64]
        self._drop_pending_stream()
        self._post(lambda: self._show_status_on_ui_thread("error", short), "show_error")

    def show_result(
        self, title: str, result: str, streaming: bool = False, elapsed: float | None = None
    ) -> None:
        """Show an AI result (e.g. translation of read-only text) inside the tooltip,
        with Copy / Paste / Close in the header and Retry / Switch action / Original /
        Continue in the footer, instead of replacing the selection. ``streaming`` marks
        a partial answer that is still being written.

        Partial answers are coalesced: at most one waits for the UI thread and it
        renders the newest text. Each render measures and lays out the whole answer, so
        on a slow PC queued updates would pile up behind each other (and delay Esc)."""
        if streaming:
            with self._stream_lock:
                self._stream_next = (title, result, elapsed)
                if self._stream_posted:
                    return
                self._stream_posted = True
            if not self._post(self._flush_stream, "show_result"):
                with self._stream_lock:
                    self._stream_posted = False
                    self._stream_next = None
            return
        self._drop_pending_stream()  # the final answer replaces a partial still waiting
        self._post(
            lambda: self._show_result_on_ui_thread(title, result, False, elapsed),
            "show_result",
        )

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
        title, result, elapsed = pending
        self._show_result_on_ui_thread(title, result, True, elapsed)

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
            if self._form is not None:
                try:
                    self._form.Close()
                    self._form.Dispose()
                except Exception:
                    pass
                self._form = None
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
        """A run is in flight: the status dot, busy text, elapsed time and comet move."""
        return self._mode == "busy" or (self._mode == "result" and self._streaming)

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
            or self._needs_progress()
        )

    def _sync_pump(self) -> None:
        """Frames run exactly while something moves (the frame callback stops them)."""
        if self._wants_frames():
            self._pump.start()

    def _on_frame(self) -> bool:
        """One animation frame on the UI thread; False when nothing moves any more."""
        import System.Drawing as Drawing  # type: ignore

        now = _now()
        ghost = self._ghost is not None and self._ghost.step(now)
        form = self._form
        if not self._visible or form is None or form.IsDisposed:
            if not ghost:
                self._release_idle_surfaces()
            return ghost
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
            if t >= SPRING_S:
                self._pop = None
                self._apply_rect(self._target_rect)
            else:
                rect = pop_rect(pop["target"], pop["origin"], spring_progress(t), pop["rise"])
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
            done = now - xf["t0"] >= xf["dur"]
            if xf.get("hold") is not None and (xf.get("empty") or done):
                self._apply_rect(xf["hold"])  # the old view has gone (reduced motion)
                xf["hold"] = None
            if done:
                self._xfade = None
        if self._chips_t0 and now - self._chips_t0 >= chips_duration(self._chip_count):
            self._chips_t0 = 0.0
        if self._press is not None and now - self._press["t0"] >= PRESS_S:
            self._press = None
        hover = self._step_hover(now)
        highlight = self._step_highlight(now)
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
        )
        progress = self._needs_progress()
        if moving:
            form.Invalidate()
        elif progress:
            # Only the moving chrome: the status row and the comet strip.
            for x, y, w, h in self._progress_rects():
                form.Invalidate(Drawing.Rectangle(x, y, w, h))
        if moving or progress:
            form.Update()  # paint now, inside this compositor frame
        self._pump.min_interval = 0.0 if (moving or ghost) else PROGRESS_FRAME_S
        return moving or progress or ghost

    def _progress_rects(self) -> list[tuple[int, int, int, int]]:
        w, h = self._client_size()
        out = [
            (int(rx) - 1, int(ry) - 1, int(rw) + 2, int(rh) + 2)
            for rx, ry, rw, rh, it in self._live_rects(w, h)
            if it["kind"] == "status"
        ]
        strip = max(2, int(round(2 * self._dpi_scale))) + int(round(9 * self._dpi_scale)) + 3
        out.append((0, h - strip - 1, w, strip + 1))
        return out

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
        import System.Windows.Forms as WF  # type: ignore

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
        form.Cursor = WF.Cursors.Hand if idx >= 0 else WF.Cursors.Default
        if self._motion == "off":
            form.Invalidate()
            return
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
        form.TopMost = True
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
            self._set_hover(self._hit_test(int(e.X), int(e.Y)))

        @_guarded
        def _on_mouse_leave(_sender: Any, _e: Any) -> None:
            self._set_hover(-1)

        @_guarded
        def _on_mouse_down(_sender: Any, e: Any) -> None:
            if e.Button != WF.MouseButtons.Left:
                return
            idx = self._hit_test(int(e.X), int(e.Y))
            if idx >= 0:
                item = self._rects[idx][4]
                self._start_press(item)
                self._trigger_item(item)

        @_guarded
        def _on_key_down(_sender: Any, e: Any) -> None:
            code = int(e.KeyCode)
            if e.KeyCode == WF.Keys.Escape:
                if self._mode == "busy" and self._on_cancel_busy:
                    self._on_cancel_busy()
                self._hide_on_ui_thread(restore_prev=True)
                return
            if int(e.Modifiers) != 0:
                return  # leave Ctrl+C / Ctrl+A etc. to the result text box
            num = -1
            if 49 <= code <= 57:  # D1..D9
                num = code - 49
            elif 97 <= code <= 105:  # NumPad1..NumPad9
                num = code - 97
            if self._mode == "actions":
                if num >= 0:
                    action_items = [it for it in self._items if it["kind"] == "action"]
                    if num < len(action_items):
                        self._start_press(action_items[num])
                        self._trigger_item(action_items[num])
                return
            if self._mode not in ("result", "error"):
                return
            # Result / error card: 1-9 runs another action on the same text,
            # R retries, O toggles the original text.
            if num >= 0:
                items = self._action_items()
                if num < len(items):
                    e.Handled = True
                    e.SuppressKeyPress = True
                    self._run_action(str(items[num].get("id", "")))
                return
            if e.KeyCode == WF.Keys.R:
                e.Handled = True
                e.SuppressKeyPress = True
                self._press_kind("retry")
                self._trigger_item({"kind": "retry"})
            elif e.KeyCode == WF.Keys.O and self._mode == "result":
                e.Handled = True
                e.SuppressKeyPress = True
                self._press_kind("orig")
                self._trigger_item({"kind": "orig"})

        @_guarded
        def _on_deactivate(_sender: Any, _e: Any) -> None:
            if not self._visible or self._mode in ("busy", "toast"):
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
                if not self._visible or self._mode in ("busy", "toast") or self._shown_at != shown_at:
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
        form.KeyDown += _on_key_down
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
            _on_key_down,
            _on_deactivate,
        )
        self._form = form
        _ = form.Handle
        bounds = form.Bounds
        self._win_rect = (int(bounds.X), int(bounds.Y), int(bounds.Width), int(bounds.Height))
        self._form_bg = None
        return form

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
            self._show_on_ui_thread(
                self._text, self._last_actions, self._anchor, self._skin_id, self._ui_zoom
            )
            return
        if kind == "orig":
            if self._mode == "result":
                self._orig_expanded = not self._orig_expanded
                self._show_result_on_ui_thread(
                    self._status_text, self._result_text, self._streaming, self._result_elapsed
                )
            return
        if kind == "continue":
            self._cancel_if_streaming()
            result, title = self._result_text, self._status_text
            self._hide_on_ui_thread(restore_prev=False)
            if self._on_continue_result:
                self._on_continue_result(text, result, title)
            return
        if kind == "cancel":
            if self._on_cancel_busy:
                self._on_cancel_busy()
            self._hide_on_ui_thread(restore_prev=True)
            return
        if kind == "close":
            self._hide_on_ui_thread(restore_prev=True)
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
        if kind == "paste":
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

    def _hide_on_ui_thread(self, restore_prev: bool = False) -> None:
        form = self._form
        if not self._visible and (form is None or form.IsDisposed or not form.Visible):
            return
        # Always cancel an in-flight stream when the tooltip is dismissed (including
        # blur-hide), so late chunks cannot pop the dismissed card back on screen; a
        # partial already waiting for this thread is dropped with it.
        self._drop_pending_stream()
        self._cancel_if_streaming()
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
        self._geo_active = False
        self._fade_t0 = 0.0
        self._chips_t0 = 0.0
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
        # GDI text (gamma-corrected ClearType) renders Noto Sans TC Medium as crisp and
        # full-bodied as Chromium WebView2 does.
        label_candidates = (
            "Noto Sans TC Medium",
            "Noto Sans TC",
            "Microsoft JhengHei UI",
            "Segoe UI Variable Text",
            "Segoe UI",
        )
        mono_candidates = (
            "JetBrainsMono NF",
            "Cascadia Code",
            "Consolas",
        )
        self._font_label_family = self._first_installed(label_candidates) or "Microsoft JhengHei UI"
        self._font_mono_family = self._first_installed(mono_candidates) or "Consolas"
        return self._font_label_family, self._font_mono_family

    def _make_icon_font(self) -> Any | None:
        """12px (DIP) icon font matching the Web UI's 12px Lucide icons, or None when
        neither Segoe Fluent Icons (Win11) nor Segoe MDL2 Assets (Win10) exists."""
        import System.Drawing as Drawing  # type: ignore

        if self._font_icon_family is None:
            self._font_icon_family = self._first_installed(("Segoe Fluent Icons", "Segoe MDL2 Assets"))
        if not self._font_icon_family:
            return None
        size = float(max(10.0, 12.0 * self._dpi_scale))
        return Drawing.Font(self._font_icon_family, size, Drawing.FontStyle.Regular, Drawing.GraphicsUnit.Pixel)

    def _paint_resources(self) -> _PaintRes:
        """Fonts, HFONTs, colours and GDI+ objects for the current scale and skin."""
        import System.Drawing as Drawing  # type: ignore
        import System.Drawing.Imaging as Imaging  # type: ignore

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
        res.fonts["num"] = Drawing.Font(mono_fam, float(max(9.5, 11.0 * s)), Drawing.FontStyle.Bold, px)
        res.fonts["close"] = Drawing.Font(label_fam, float(max(12.0, 14.5 * s)), Drawing.FontStyle.Regular, px)
        icon = self._make_icon_font()
        if icon is not None:
            res.fonts["icon"] = icon
        for name, font in res.fonts.items():
            res.hfonts[name] = int(font.ToHfont().ToInt64())
        light = bool(pal.get("light"))
        res.light = light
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
        }
        # Busy text shimmer: a white light on dark skins, the ink colour on light ones.
        rgb["peak"] = rgb["text"] if light else (255, 255, 255)
        # Comet head: a pale tint of the accent on dark skins (the demo's #d6e8ff).
        rgb["head"] = rgb["accent"] if light else mix_rgb(rgb["accent"], (255, 255, 255), 0.72)
        res.rgb = rgb
        res.brush = Drawing.SolidBrush(Drawing.Color.Black)
        res.pen = Drawing.Pen(Drawing.Color.Black, 1.0)
        # Only for the small comet sprite fading with a morph (a colour matrix is slow).
        res.matrix = Imaging.ColorMatrix()
        res.attrs = Imaging.ImageAttributes()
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
    def _edit_margins(box: Any) -> None:
        """No inner margins: the text sits exactly where a snapshot of the card draws it
        (the margins come back whenever the edit control is re-created)."""
        try:
            _user32.SendMessageW(int(box.Handle.ToInt64()), EM_SETMARGINS, EC_LEFTMARGIN | EC_RIGHTMARGIN, 0)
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
        when there is no room; (x, y, above)."""
        scale = self._dpi_scale

        def sc(v: float) -> int:
            return max(1, int(round(v * scale)))

        work_left = int(self._anchor.get("workLeft", 0))
        work_top = int(self._anchor.get("workTop", 0))
        work_right = int(self._anchor.get("workRight", 1920))
        work_bottom = int(self._anchor.get("workBottom", 1080))
        ax = int(self._anchor.get("x", work_left + (work_right - work_left) // 2))
        atop = int(self._anchor.get("top", work_top + 120))
        abottom = int(self._anchor.get("bottom", atop + 24))
        margin = sc(10)

        pos_x = ax - total_w // 2
        pos_x = max(work_left + sc(8), min(pos_x, work_right - total_w - sc(8)))
        pos_y = atop - total_h - margin
        if pos_y < work_top + sc(8):
            pos_y = abottom + margin
        pos_y = max(work_top + sc(8), min(pos_y, work_bottom - total_h - sc(8)))
        return int(pos_x), int(pos_y), pos_y < atop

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
        return (ax, y + h + lift) if above else (ax, y - lift)

    def _geo_retarget(self, target: tuple[int, int, int, int], now: float) -> None:
        x, y, w, h = target
        goal = (float(x), float(y), float(x + w), float(y + h))
        if not self._geo_active or self._geo is None:
            cx, cy, cw, ch = self._win_rect
            self._geo = [SpringValue(v, SPRING, now) for v in (cx, cy, cx + cw, cy + ch)]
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
        disp, vel = spring_step(1.0, 0.0, max(0.0, now - pop["t0"]), *SPRING)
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
            SpringValue(left, SPRING, now, velocity=d_left),
            SpringValue(top, SPRING, now, velocity=d_top),
            SpringValue(left + w * s, SPRING, now, velocity=d_left + w * k * dp),
            SpringValue(top + h * s, SPRING, now, velocity=d_top + h * k * dp),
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
    ) -> None:
        """Put the laid-out view on screen: pop in (not shown yet), morph (another
        view), glide (same view, new size or place), or just place it (motion off)."""
        import System.Drawing as Drawing  # type: ignore

        form = self._ensure_form()
        was_shown = self._is_shown()
        x, y, above = self._place(int(total_w), int(total_h))
        target = (x, y, int(total_w), int(total_h))
        now = _now()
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
                if snapshot is not None:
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
            if motion == "full":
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
        live = self._mode == "result" and self._visible and self._pop is None and self._xfade is None
        self._boxes_live = live
        box, orig = self._result_box, self._orig_box
        info = self._box_info
        if not live:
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
        targets: list[tuple[str, Any, tuple[int, int, int, int] | None]] = [
            ("body", box, (body_rect[0] + bp, body_rect[1] + bp, max(1, body_rect[2] - 2 * bp),
                           max(1, body_rect[3] - 2 * bp)) if body_rect else None),
            ("orig", orig, (orig_rect[0] + bp, orig_rect[1] + op, max(1, orig_rect[2] - 2 * bp),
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
                b.SetBounds(*rect)
                self._box_bounds[name] = rect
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
            self._form.Cursor = WF.Cursors.Hand if idx >= 0 else WF.Cursors.Default
        except Exception:
            pass

    def _show_status_on_ui_thread(self, mode: str, text: str) -> None:
        """Single-row pill: busy ("running X" + elapsed + Cancel), error (message +
        Retry + Close) or toast (confirmation, shown without focus)."""
        self._refresh_motion()
        self._ensure_form()
        view = (mode, text)
        snapshot = self._snapshot_for(view)  # before anything changes
        old_progress = self._needs_progress()
        self._mode = mode
        self._status_text = text
        self._streaming = False
        self._chips_t0 = 0.0
        self._hover_t = {}  # new buttons
        self._hover_idx = -1
        self._hl = None
        self._press = None
        if mode == "busy":
            self._busy_started = _now()
        self._paint_resources()
        scale = self._dpi_scale

        def sc(v: float) -> int:
            return max(1, int(round(v * scale)))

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
        else:
            buttons = []

        text_w = self._text_w("label", text) + sc(6)
        if mode == "busy":
            # Room for the live elapsed counter (e.g. "12.3s").
            text_w += self._text_w("label", "  88.8s")
        btn_ws = [self._text_w("label", label) + sc(18) for _, label in buttons]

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

        self._present(total_w, total_h, activate=(mode != "toast"), view=view, snapshot=snapshot,
                      old_progress=old_progress)
        if mode != "toast":
            self._refresh_hover()

    def _result_suffix(self, now: float) -> str:
        if self._streaming:
            return "生成中" + "." * (int(now / 0.4) % 3 + 1)
        if self._result_elapsed is not None:
            return f"{self._result_elapsed:.1f}s"
        return ""

    def _show_result_on_ui_thread(
        self, title: str, result: str, streaming: bool = False, elapsed: float | None = None
    ) -> None:
        import System.Drawing as Drawing  # type: ignore
        import System.Windows.Forms as WF  # type: ignore

        self._refresh_motion()
        self._ensure_form()
        view = ("result", bool(self._orig_expanded))
        snapshot = self._snapshot_for(view)  # before anything changes
        old_progress = self._needs_progress()
        if view != self._view or self._mode != "result":
            self._hover_t = {}  # new buttons; a streamed re-layout keeps its hover fade
            self._press = None
        self._chips_t0 = 0.0
        self._hl = None
        self._mode = "result"
        self._status_text = title
        self._result_text = result
        self._streaming = streaming
        self._result_elapsed = elapsed
        self._paint_resources()
        scale = self._dpi_scale

        def sc(v: float) -> int:
            return max(1, int(round(v * scale)))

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
        min_w = sc(340)
        max_w = min(sc(480), (work_right - work_left) - sc(24))
        max_body_h = max(sc(80), min(sc(320), int((work_bottom - work_top) * 0.5)))
        max_orig_h = sc(110)

        orig_text = (self._text or "").strip()
        show_orig = self._orig_expanded and bool(orig_text)

        tw = self._text_w
        title_w = tw("label", title) + sc(22)
        title_w += tw("label", "  生成中...")
        # Same anatomy as the Web UI .act-btn: 9px side padding, 12px icon, 5px gap.
        icon_w = sc(12) + sc(5)

        def ghost_w(label: str) -> int:
            return tw("label", label) + icon_w + sc(18)

        copy_w = ghost_w("已複製")
        paste_w = ghost_w("貼回")
        close_w = sc(26)
        retry_w = ghost_w("重試")
        switch_w = ghost_w("換動作")
        orig_w = ghost_w("原文")
        cont_w = ghost_w("在主視窗繼續")
        header_w = pad + title_w + gap + copy_w + btn_gap + paste_w + btn_gap + close_w + pad
        footer_w = pad + retry_w + btn_gap + switch_w + btn_gap + orig_w + gap * 2 + cont_w + pad
        # Past max_w the rest of a long answer cannot widen the card.
        one_line_w = tw("label", result.replace("\n", " ")[:400], cache=False)
        total_w = max(min_w, min(max_w, max(header_w, footer_w, one_line_w + 2 * (pad + body_pad))))
        inner_w = total_w - 2 * (pad + body_pad)
        text_h = self._text_h("label", result or " ", inner_w) + sc(4)
        orig_h = self._text_h("label", orig_text, inner_w) + sc(4) if show_orig else 0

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
        rects: list[tuple[int, int, int, int, dict[str, Any]]] = [
            (pad, header_y, max(sc(40), copy_x - gap - pad), btn_h,
             {"kind": "status", "label": title, "clickable": False, "ax": "s"}),
            (copy_x, header_y, copy_w, btn_h,
             {"kind": "copy", "label": "複製", "icon": "copy", "clickable": True, "ax": "r"}),
            (paste_x, header_y, paste_w, btn_h,
             {"kind": "paste", "label": "貼回", "icon": "paste", "clickable": True, "ax": "r"}),
            (close_x, header_y, close_w, btn_h, {"kind": "close", "label": "×", "clickable": True, "ax": "r"}),
        ]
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
        fx = pad
        for kind, label, icon, bw in (
            ("retry", "重試", "retry", retry_w),
            ("switch", "換動作", "switch", switch_w),
            ("orig", "原文", "collapse" if show_orig else "expand", orig_w),
        ):
            rects.append((fx, footer_y, bw, btn_h,
                          {"kind": kind, "label": label, "icon": icon, "clickable": True, "ay": "b"}))
            fx += bw + btn_gap
        if self._on_continue_result is not None:
            rects.append(
                (right - cont_w, footer_y, cont_w, btn_h,
                 {"kind": "continue", "label": "在主視窗繼續", "icon": "continue", "clickable": True,
                  "ax": "r", "ay": "b"})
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
                self._result_box_text = ""
            self._edit_margins(box)
            next_crlf = result.replace("\r\n", "\n").replace("\n", "\r\n")
            prev_crlf = self._result_box_text
            if (
                streaming
                and not recreated
                and prev_crlf
                and next_crlf.startswith(prev_crlf)
                and len(next_crlf) > len(prev_crlf)
            ):
                box.AppendText(next_crlf[len(prev_crlf):])
            elif next_crlf != prev_crlf or recreated:
                box.Text = next_crlf
            self._result_box_text = next_crlf
        orig = self._orig_box
        if orig is not None and not orig.IsDisposed and show_orig:
            orig.BackColor = Drawing.ColorTranslator.FromHtml(pal["bg"])
            orig.ForeColor = Drawing.ColorTranslator.FromHtml(pal["muted"])
            bars = WF.ScrollBars.Vertical if orig_overflow else none_bars
            if orig.ScrollBars != bars:
                orig.ScrollBars = bars
                self._box_bounds.pop("orig", None)
            self._edit_margins(orig)
            orig.Text = orig_text.replace("\r\n", "\n").replace("\n", "\r\n")
        self._box_info = {
            "body_text": result,
            "orig_text": orig_text,
            "overflow": overflow,
            "orig_overflow": orig_overflow,
            "show_orig": show_orig,
            "body_pad": body_pad,
            "orig_pad": orig_pad,
            "vscroll": _vscroll_width(self._dpi),
        }

        self._present(int(total_w), int(total_h), view=view, snapshot=snapshot, old_progress=old_progress)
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
        self._text = text
        self._last_actions = [dict(a) for a in actions]
        self._skin_id = skin_id
        self._ui_zoom = ui_zoom
        self._anchor = dict(anchor)
        self._palette = SKIN_PALETTES.get(skin_id, SKIN_PALETTES["midnight"])
        dpi = max(96, int(anchor.get("dpi", 96)))
        zoom_factor = max(0.7, min(1.5, float(ui_zoom) / 100.0))
        scale = (dpi / 96.0) * zoom_factor
        self._dpi = dpi
        self._dpi_scale = scale
        self._paint_resources()

        def sc(v: float) -> int:
            return max(1, int(round(v * scale)))

        items: list[dict[str, Any]] = []
        for idx, act in enumerate(actions[:9]):
            items.append(
                {
                    "kind": "action",
                    "id": str(act.get("id", "")),
                    "num": str(idx + 1),
                    "label": str(act.get("name", "")).strip() or f"動作 {idx + 1}",
                    "clickable": True,
                }
            )
        items.append({"kind": "custom", "id": "__custom__", "num": "", "label": "自訂…", "clickable": True})
        items.append({"kind": "close", "id": "__close__", "num": "", "label": "×", "clickable": True})
        self._items = items

        work_left = int(anchor.get("workLeft", 0))
        work_right = int(anchor.get("workRight", 1920))
        max_bar_w = max(sc(340), (work_right - work_left) - sc(24))

        pad_x = sc(7)
        pad_y = sc(6)
        gap_x = sc(5)
        gap_y = sc(5)
        btn_h = sc(30)
        badge_w = sc(18)

        widths: list[int] = []
        for it in items:
            if it["kind"] == "close":
                widths.append(sc(26))
                continue
            text_w = self._text_w("label", it["label"])
            if it["num"]:
                widths.append(sc(7) + badge_w + sc(6) + text_w + sc(10))
            else:
                widths.append(sc(10) + text_w + sc(10))

        rects: list[tuple[int, int, int, int, dict[str, Any]]] = []
        cur_x = pad_x
        cur_y = pad_y
        max_row_right = pad_x
        for it, bw in zip(items, widths):
            if cur_x > pad_x and cur_x + bw + pad_x > max_bar_w:
                cur_x = pad_x
                cur_y += btn_h + gap_y
            rects.append((cur_x, cur_y, bw, btn_h, it))
            cur_x += bw + gap_x
            max_row_right = max(max_row_right, cur_x - gap_x)

        total_w = max_row_right + pad_x
        total_h = cur_y + btn_h + pad_y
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
        pops in, or cross-faded with the old view during a morph; then the outline and
        the progress comet (`overlay`)."""
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore

        res = self._paint_resources()
        pop, xf = self._pop, self._xfade
        comet = 1.0 if self._needs_progress() else 0.0
        if pop is not None:
            lw, lh = self._layout_size
            surf = self._surface("view", lw, lh)
            self._draw_view(surf.graphics, lw, lh, now, pressed_pose=pressed_pose, box_text=True)
            surf.flush()
            self._blit(g, surf, lw, lh, 0.0, 0.0, float(w), float(h), smooth=(lw, lh) != (w, h))
        elif xf is not None:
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
            old_p, new_p = bool(xf["old_progress"]), comet > 0.0
            comet = 1.0 if (old_p and new_p) else (a_new if new_p else (a_old if old_p else 0.0))
        else:
            self._draw_view(
                g, w, h, now, clip=clip, pressed_pose=pressed_pose, box_text=snapshot or not self._boxes_live
            )
        if overlay:
            g.SmoothingMode = Drawing2D.SmoothingMode.AntiAlias
            if comet > 0.0:
                self._draw_comet(g, w, h, now, comet)
            pen = res.pen
            pen.Color = self._gcol(res.rgb["border"])
            pen.Width = float(max(1.0, self._dpi_scale))
            self._ov()["draw_rect"](g, pen, 0, 0, w - 1, h - 1)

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
        c_danger, c_success = rgb["danger"], rgb["success"]
        pen_w = float(max(1.0, s))
        r7 = 7.0 * s
        glide = self._glide_active()
        progress = self._needs_progress()
        chips_elapsed = (now - self._chips_t0) if self._chips_t0 else None
        has_icon = bool(res.hfonts.get("icon"))
        texts: list[tuple[Any, ...]] = []
        badges: list[tuple[float, float, float, float, float, tuple[int, int, int], float]] = []
        dots: list[tuple[float, float, float, tuple[int, int, int], int]] = []
        shimmer: tuple[Any, ...] | None = None

        for idx, (rx, ry, rw, rh, it) in enumerate(self._live_rects(w, h)):
            if rw < 1 or rh < 1:
                continue
            if clip is not None and (rx > clip[2] or ry > clip[3] or rx + rw < clip[0] or ry + rh < clip[1]):
                continue
            kind = it["kind"]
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
                x0 = int(rx + 2 * s)
                if mode == "toast" and has_icon:
                    ok = self._toast_kind == "success"
                    ix = x0 - int(s)
                    texts.append(("icon", ICON_GLYPHS["check" if ok else "warn"], ix, int(ry),
                                  ix + int(round(14 * s)), int(ry + rh), c_success if ok else c_danger,
                                  DT_LABEL_CENTER, None))
                else:
                    dot_d = max(6, int(round(7 * s)))
                    dot_y = int(ry + (rh - dot_d) / 2)
                    dot_c = c_danger if mode == "error" else (c_success if mode == "toast" else c_accent)
                    alpha = 255
                    if progress:
                        # Breathing dot: between 35% and 100% opacity.
                        alpha = int(90 + 165 * (0.5 + 0.5 * math.sin(now * 2.0 * math.pi / BREATH_S)))
                    dots.append((float(x0), float(dot_y), float(dot_d), dot_c, alpha))
                tx = int(rx + 16 * s)
                main = self._status_text
                main_w = self._text_w("label", main)
                avail = int(rw - 14 * s)
                main_box = max(1, min(avail, main_w + int(2 * s)))
                if mode == "busy":
                    shimmer = (main, tx, int(ry), main_box, int(rh), main_w)
                else:
                    texts.append(("label", main, tx, int(ry), tx + main_box, int(ry + rh),
                                  c_danger if mode == "error" else c_text, DT_LABEL, None))
                suffix = ""
                if mode == "busy":
                    suffix = f"{max(0.0, now - self._busy_started):.1f}s"
                elif mode == "result":
                    suffix = self._result_suffix(now)
                if suffix:
                    sx = tx + main_w + int(8 * s)
                    sw = int(rx + rw) - sx
                    if sw > 4:
                        texts.append(("label", suffix, sx, int(ry), sx + sw, int(ry + rh), c_muted,
                                      DT_LABEL | DT_END_ELLIPSIS, None))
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
                if box_text:
                    self._box_text_op(texts, "body", rx, ry, rw, rh)
                continue

            if kind in GHOST_KINDS and it.get("style") != "pill":
                # Ghost action button (Web UI .act-btn.ghost): no fill or border at rest,
                # accent tint on hover (and while pressed), success colour once copied.
                copied = bool(it.get("copied"))
                ps = self._press_scale_of(it, PRESS_SCALE, now, pressed_pose)
                pressed = (1.0 - ps) / (1.0 - PRESS_SCALE) if ps < 1.0 else 0.0
                hf = max(hv, min(1.0, pressed))
                fg = c_success if copied else mix_rgb(c_muted, c_accent, hv)
                if hf > 0.0:
                    fx, fy, fw, fh = _scaled(float(rx), float(ry), float(rw), float(rh), ps)
                    brush.Color = gcol(mix_rgb(c_bg, c_accent_bg, hf))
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
            if kind == "close" and not pill:
                rest_fill, hover_fill = c_bg, c_hover
                txt = mix_rgb(c_muted, c_text, hv)
            elif kind in ("custom", "cancel") or pill:
                rest_fill = c_elev if kind != "custom" else c_bg
                hover_fill = c_accent_bg
                txt = mix_rgb(c_muted, c_accent, hv)
            else:
                rest_fill, hover_fill = c_elev, c_accent_bg
                txt = mix_rgb(c_text, c_accent, hv)
            rest_border = c_border if (kind == "action" or pill) else rest_fill
            # At full motion the chips' hover fill is the gliding highlight (drawn over
            # them below); elsewhere each button fades its own fill.
            on_glide = glide and kind in GLIDE_KINDS
            ps = 1.0 if on_glide else self._press_scale_of(it, PRESS_SCALE, now, pressed_pose)
            pressed = (1.0 - ps) / (1.0 - PRESS_SCALE) if ps < 1.0 else 0.0
            hf = 0.0 if on_glide else max(hv, min(1.0, pressed))
            fill = mix_rgb(rest_fill, hover_fill, hf)
            # Buttons with no border at rest grow one out of their own fill on hover.
            has_border = kind == "action" or pill or hf > 0.0
            border = mix_rgb(rest_border, c_accent, hf)
            badge_bg = mix_rgb(c_bg, c_accent, hv)
            # The digit switches colour halfway through the badge fill: blended, both
            # would pass through the same mid colour and the digit would vanish.
            num_c = c_bg if hv >= 0.5 else c_accent
            if appear < 1.0:
                fill = mix_rgb(c_bg, fill, appear)
                txt = mix_rgb(fill, txt, appear)
                border = mix_rgb(c_bg, border, appear)
                badge_bg = mix_rgb(fill, badge_bg, appear)
                num_c = mix_rgb(badge_bg, num_c, appear)

            bx, by, bw, bh = _scaled(float(rx), float(ry), float(rw), float(rh), ps)
            path = self._round_path(bx, by, bw, bh, r7 * ps)
            brush.Color = gcol(fill)
            g.FillPath(brush, path)
            if has_border:
                pen.Color = gcol(border)
                pen.Width = pen_w
                g.DrawPath(pen, path)

            if kind == "close" and not pill:
                texts.append(("close", "×", int(rx), int(ry), int(rx + rw), int(ry + rh), txt, DT_LABEL_CENTER, None))
            elif it.get("num"):
                nx = int(round(rx + 6 * s))
                nw = int(round(18 * s))
                ny = int(round(ry + (rh - nw) / 2.0))
                badges.append((float(nx), float(ny), float(nw), float(nw), 4.5 * s, badge_bg,
                               self._press_scale_of(it, PRESS_BADGE_SCALE, now, pressed_pose)))
                texts.append(("num", str(it["num"]), nx, ny, nx + nw, ny + nw, num_c, DT_LABEL_CENTER, None))
                lx = nx + nw + int(round(6 * s))
                texts.append(("label", str(it["label"]), lx, int(ry), lx + max(1, int(rx + rw - lx - 2 * s)),
                              int(ry + rh), txt, DT_LABEL, None))
            else:
                texts.append(("label", str(it["label"]), int(rx), int(ry), int(rx + rw), int(ry + rh), txt,
                              DT_LABEL_CENTER, None))

        if glide and self._hl is not None:
            self._draw_highlight(g, now, pressed_pose)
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
            overflow = bool(info.get("orig_overflow"))
            bottom = False
        if not text:
            return
        x0, y0 = int(rx + bp), int(ry + inset)
        x1, y1 = int(rx + rw - bp), int(ry + rh - inset)
        if x1 <= x0 or y1 <= y0:
            return
        width = max(1, x1 - x0 - (int(info.get("vscroll", 0)) if overflow else 0))
        top = y0
        if bottom:
            key = f"{which}_h"
            if info.get(f"{key}_w") != width:
                info[key] = self._text_h("label", text, width)
                info[f"{key}_w"] = width
            top = min(y0, y1 - int(info[key]))
        texts.append(("label", text, x0, top, x0 + width, top + 1_000_000, colour, DT_BODY, (x0, y0, x1, y1)))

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
        if not texts:
            return
        hfonts = self._res.hfonts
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

    def _draw_comet(self, g: Any, w: int, h: int, now: float, alpha: float) -> None:
        """Progress comet: a short bar with a soft glow crossing the bottom edge,
        easing in and out, at every motion level."""
        import System.Drawing as Drawing  # type: ignore
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore

        s = self._dpi_scale
        bar_h = max(2, int(round(2 * s)))
        track = w - 2
        if track < 8:
            return
        length = max(4, int(round(max(8, self._layout_size[0] - 2) * COMET_LEN)))
        sprite, pad = self._comet_sprite(length, bar_h)
        left, _right = comet_span(now)
        x = 1 + int(round(left * track))
        strip = bar_h + pad
        sw, sh = int(sprite.Width), int(sprite.Height)
        unit = Drawing.GraphicsUnit.Pixel
        dest = Drawing.Rectangle(x - pad, h - 1 - bar_h - pad, sw, sh)
        state = g.Save()
        try:
            g.SetClip(Drawing.Rectangle(1, h - 1 - strip, track, strip), Drawing2D.CombineMode.Intersect)
            if alpha >= 0.999:
                g.DrawImage(sprite, dest, 0, 0, sw, sh, unit)
            else:
                res = self._res
                res.matrix.Matrix33 = float(max(0.0, alpha))
                res.attrs.SetColorMatrix(res.matrix)
                g.DrawImage(sprite, dest, 0, 0, sw, sh, unit, res.attrs)
        finally:
            g.Restore(state)

    def _comet_sprite(self, length: int, bar_h: int) -> tuple[Any, int]:
        """The comet drawn once per size: glow layers, then the bar fading in from its
        tail to a bright head."""
        import System.Drawing as Drawing  # type: ignore
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore
        import System.Drawing.Imaging as Imaging  # type: ignore

        res = self._res
        key = (length, bar_h)
        if res.comet is not None and res.comet_key == key:
            return res.comet, res.comet_pad
        s = self._dpi_scale
        pad = int(round(9 * s)) + 1
        sw, sh = length + 2 * pad, bar_h + 2 * pad
        bmp = Drawing.Bitmap(sw, sh, Imaging.PixelFormat.Format32bppPArgb)
        gg = Drawing.Graphics.FromImage(bmp)
        try:
            gg.SmoothingMode = Drawing2D.SmoothingMode.AntiAlias
            gg.Clear(Drawing.Color.Transparent)
            acc = res.rgb["accent"]
            # The demo's box-shadow (9px blur): ~36% at the bar, gone 9px out; half that
            # on light skins, where a glow reads as a smudge.
            peak = 0.18 if res.light else 0.36
            layers = 6
            layer_a = 1.0 - (1.0 - peak) ** (1.0 / layers)
            glow = Drawing.SolidBrush(self._gcol(acc, max(1, int(round(255 * layer_a)))))
            try:
                for i in range(layers, 0, -1):
                    e = pad * (i / layers) ** 1.4
                    path = _make_round_path(pad - e, pad - e, length + 2 * e, bar_h + 2 * e, e + bar_h / 2.0)
                    gg.FillPath(glow, path)
                    path.Dispose()
            finally:
                glow.Dispose()
            # The bar fades in from its tail (transparent -> 55 % accent at 55 % of its
            # length -> the bright head): two two-colour gradients, each clipped to its
            # side of a pixel boundary (no ColorBlend: its .NET arrays cost ~20 ms on
            # first use). Each brush reaches a pixel past its part, so neither shows
            # LinearGradientBrush's wrapped first pixel.
            x0, x1 = pad - 1, pad + length + 1
            split = int(round(x0 + 0.55 * (x1 - x0)))
            mid = self._gcol(acc, 140)
            parts = (
                (x0, split + 1, self._gcol(acc, 0), mid, Drawing.Rectangle(0, 0, split, sh)),
                (split - 1, x1, mid, self._gcol(res.rgb["head"]), Drawing.Rectangle(split, 0, sw - split, sh)),
            )
            for a, b, c0, c1, clip in parts:
                bar = Drawing2D.LinearGradientBrush(Drawing.PointF(float(a), 0.0), Drawing.PointF(float(b), 0.0), c0, c1)
                try:
                    gg.SetClip(clip)
                    self._ov()["fill_rect"](gg, bar, float(pad), float(pad), float(length), float(bar_h))
                finally:
                    bar.Dispose()
            gg.ResetClip()
        finally:
            gg.Dispose()
        if res.comet is not None:
            res.comet.Dispose()
        res.comet, res.comet_key, res.comet_pad = bmp, key, pad
        return bmp, pad
