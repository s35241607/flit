"""Window switcher (switch hotkey / "/w"): the Alt+Tab set of top-level windows, their
icons, and how often each program is picked.

Window titles are private: they go to the WebView only, never to the log or to disk;
the usage stats keep executable names only. Nothing here runs in the background:
windows are enumerated when the switcher opens, icons when the list asks for them.
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import threading
import time
from collections import OrderedDict
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hotkey import (
    ICON_BIG,
    ICON_SMALL,
    MONITOR_DEFAULTTONEAREST,
    PROCESS_QUERY_LIMITED_INFORMATION,
    SW_RESTORE,
    activate_window,
    get_process_image,
    move_window_to_active_monitor,
)

log = logging.getLogger("flit")

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)

LONG_PTR = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
MONITORENUMPROC = ctypes.WINFUNCTYPE(
    wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM
)

user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL
user32.EnumChildWindows.argtypes = [wintypes.HWND, WNDENUMPROC, wintypes.LPARAM]
user32.EnumChildWindows.restype = wintypes.BOOL
user32.EnumDisplayMonitors.argtypes = [
    wintypes.HDC, ctypes.POINTER(wintypes.RECT), MONITORENUMPROC, wintypes.LPARAM,
]
user32.EnumDisplayMonitors.restype = wintypes.BOOL
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.IsWindowEnabled.argtypes = [wintypes.HWND]
user32.IsWindowEnabled.restype = wintypes.BOOL
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL
user32.IsZoomed.argtypes = [wintypes.HWND]
user32.IsZoomed.restype = wintypes.BOOL
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetWindow.restype = wintypes.HWND
user32.GetLastActivePopup.argtypes = [wintypes.HWND]
user32.GetLastActivePopup.restype = wintypes.HWND
user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = LONG_PTR
user32.GetClassLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetClassLongPtrW.restype = ULONG_PTR
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HMONITOR
user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
user32.MonitorFromPoint.restype = wintypes.HMONITOR
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.SendMessageTimeoutW.argtypes = [
    wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
    wintypes.UINT, wintypes.UINT, ctypes.POINTER(ULONG_PTR),
]
user32.SendMessageTimeoutW.restype = LONG_PTR
dwmapi.DwmGetWindowAttribute.argtypes = [
    wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
]
dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long  # HRESULT
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.GetCurrentProcess.argtypes = []
kernel32.GetCurrentProcess.restype = wintypes.HANDLE
advapi32.OpenProcessToken.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE),
]
advapi32.OpenProcessToken.restype = wintypes.BOOL
advapi32.GetTokenInformation.argtypes = [
    wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
]
advapi32.GetTokenInformation.restype = wintypes.BOOL

GW_OWNER = 4
GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
WS_EX_NOACTIVATE = 0x08000000
DWMWA_CLOAKED = 14
WM_GETICON = 0x007F
ICON_SMALL2 = 2
GCLP_HICON = -14
GCLP_HICONSM = -34
SMTO_ABORTIFHUNG = 0x0002
SW_MAXIMIZE = 3
TOKEN_QUERY = 0x0008
TOKEN_ELEVATION_CLASS = 20  # TokenElevation

ICON_TIMEOUT_MS = 40
ICON_PX = 32
UWP_FRAME_EXE = "applicationframehost.exe"
UWP_CORE_CLASS = "Windows.UI.Core.CoreWindow"
# Shell surfaces that pass the taskbar rule but are not windows anyone switches to.
SKIP_CLASSES = frozenset({"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"})


# --- which windows are listed (pure: tested with fake data) -----------------------------


@dataclass(frozen=True)
class WindowProbe:
    hwnd: int
    title: str
    class_name: str
    pid: int
    visible: bool
    cloaked: bool
    ex_style: int
    owned: bool
    minimized: bool = False
    size: tuple[int, int] = (800, 600)


MIN_WINDOW_PX = 8


def is_switchable(p: WindowProbe, own_pid: int) -> bool:
    """The taskbar / Alt+Tab rule: a visible, uncloaked top-level window with a title,
    unowned and not a tool window, or one that asks for a taskbar button
    (WS_EX_APPWINDOW). Cloaked covers suspended UWP frames and other virtual desktops.
    A window that refuses activation (WS_EX_NOACTIVATE) or a restored one a few pixels
    wide (a launcher parked out of sight) is no place to switch to."""
    if not p.visible or p.cloaked or p.pid == own_pid or not p.title.strip():
        return False
    if p.class_name in SKIP_CLASSES or p.ex_style & WS_EX_NOACTIVATE:
        return False
    if not p.minimized and min(p.size) < MIN_WINDOW_PX:
        return False
    app_window = bool(p.ex_style & WS_EX_APPWINDOW)
    if p.ex_style & WS_EX_TOOLWINDOW and not app_window:
        return False
    return app_window or not p.owned


def resolve_app_exe(frame_exe: str, core_exe: str) -> str:
    """UWP apps live in an ApplicationFrameHost frame; the program is the process of its
    CoreWindow child (missing while the app is suspended: keep the frame's)."""
    if os.path.basename(frame_exe).lower() == UWP_FRAME_EXE and core_exe:
        return core_exe
    return frame_exe


def switch_order(z_order: list[int], current: set[int], topmost: set[int]) -> list[int]:
    """Z order approximates Alt+Tab's most-recently-used order, except that other apps'
    always-on-top windows sit above everything: those go last (they are in view
    anyway), and the window the user came from goes first, as Alt+Tab shows it."""
    def group(hwnd: int) -> int:
        if hwnd in current:
            return 0
        return 2 if hwnd in topmost else 1

    return sorted(z_order, key=group)  # stable: Z order within each group


# --- usage stats and icon cache ---------------------------------------------------------


class UsageStats:
    """How often, and when last, each program was picked: executable names only, capped
    at MAX_ENTRIES (the least recently used go first)."""

    MAX_ENTRIES = 200

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._data: dict[str, list[float]] | None = None

    def _load(self) -> dict[str, list[float]]:
        if self._data is None:
            data: dict[str, list[float]] = {}
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for key, val in raw.items():
                        if (
                            isinstance(key, str)
                            and isinstance(val, list)
                            and len(val) == 2
                            and all(isinstance(x, (int, float)) for x in val)
                        ):
                            data[key.lower()[:260]] = [int(val[0]), float(val[1])]
            except FileNotFoundError:
                pass
            except Exception:
                log.warning("switcher stats unreadable; starting fresh")
            self._data = data
        return self._data

    def get(self, exe: str) -> tuple[int, float]:
        with self._lock:
            entry = self._load().get(exe.lower())
        return (int(entry[0]), float(entry[1])) if entry else (0, 0.0)

    def record(self, exe: str, now: float | None = None) -> None:
        key = exe.lower()[:260]
        if not key:
            return
        with self._lock:
            data = self._load()
            count = int(data.get(key, [0, 0.0])[0])
            data[key] = [count + 1, float(time.time() if now is None else now)]
            if len(data) > self.MAX_ENTRIES:
                for old in sorted(data, key=lambda k: data[k][1])[: len(data) - self.MAX_ENTRIES]:
                    del data[old]
            snapshot = json.dumps(data, ensure_ascii=False)
            tmp = self._path.with_name(f"{self._path.name}.{threading.get_ident()}.tmp")
            try:
                tmp.write_text(snapshot, encoding="utf-8")
                os.replace(tmp, self._path)
            except OSError:
                log.warning("could not save switcher stats", exc_info=True)
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass


class IconCache:
    """PNG data URLs by (executable, icon handle), least recently used dropped first.
    A failed conversion is kept as "" so it is not retried on every open."""

    def __init__(self, capacity: int = 64) -> None:
        self._capacity = capacity
        self._items: OrderedDict[tuple[str, int], str] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: tuple[str, int]) -> str | None:
        with self._lock:
            if key not in self._items:
                return None
            self._items.move_to_end(key)
            return self._items[key]

    def put(self, key: tuple[str, int], value: str) -> None:
        with self._lock:
            self._items[key] = value
            self._items.move_to_end(key)
            while len(self._items) > self._capacity:
                self._items.popitem(last=False)

    def __len__(self) -> int:
        return len(self._items)


# --- Win32 probes -----------------------------------------------------------------------


def _window_pid(hwnd: int) -> int:
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
    return int(pid.value)


def _is_cloaked(hwnd: int) -> bool:
    val = wintypes.DWORD(0)
    hr = dwmapi.DwmGetWindowAttribute(
        wintypes.HWND(hwnd), DWMWA_CLOAKED, ctypes.byref(val), ctypes.sizeof(val)
    )
    return hr == 0 and val.value != 0


def _class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(128)
    user32.GetClassNameW(wintypes.HWND(hwnd), buf, len(buf))
    return buf.value


def _probe_switchable(hwnd: int, own_pid: int) -> WindowProbe | None:
    """Fast pre-filtered probe: checks cheap Win32 styles/owner/size/title length before
    calling DwmGetWindowAttribute(DWMWA_CLOAKED) or copying window text."""
    h = wintypes.HWND(hwnd)
    pid = _window_pid(hwnd)
    if pid == own_pid:
        return None
    ex_style = int(user32.GetWindowLongPtrW(h, GWL_EXSTYLE))
    if ex_style & WS_EX_NOACTIVATE:
        return None
    app_window = bool(ex_style & WS_EX_APPWINDOW)
    if (ex_style & WS_EX_TOOLWINDOW) and not app_window:
        return None
    owned = bool(user32.GetWindow(h, GW_OWNER))
    if owned and not app_window:
        return None
    length = user32.GetWindowTextLengthW(h)
    if length <= 0:
        return None
    minimized = bool(user32.IsIconic(h))
    rect = wintypes.RECT()
    if not user32.GetWindowRect(h, ctypes.byref(rect)):
        rect = wintypes.RECT(0, 0, 800, 600)
    size = (int(rect.right - rect.left), int(rect.bottom - rect.top))
    if not minimized and min(size) < MIN_WINDOW_PX:
        return None
    cls = _class_name(hwnd)
    if cls in SKIP_CLASSES:
        return None
    buf = ctypes.create_unicode_buffer(min(length, 512) + 1)
    user32.GetWindowTextW(h, buf, len(buf))
    title = buf.value
    if not title.strip():
        return None
    if _is_cloaked(hwnd):
        return None
    return WindowProbe(
        hwnd=hwnd,
        title=title,
        class_name=cls,
        pid=pid,
        visible=True,
        cloaked=False,
        ex_style=ex_style,
        owned=owned,
        minimized=minimized,
        size=size,
    )


def _visible_top_level() -> list[int]:
    """Visible top-level windows in Z order (front first)."""
    found: list[int] = []

    def _cb(hwnd: Any, _lparam: Any) -> bool:
        if hwnd and user32.IsWindowVisible(hwnd):
            found.append(int(hwnd))
        return True

    user32.EnumWindows(WNDENUMPROC(_cb), 0)
    return found


def _core_window_pid(frame_hwnd: int) -> int:
    found = [0]

    def _cb(child: Any, _lparam: Any) -> bool:
        if child and _class_name(int(child)) == UWP_CORE_CLASS:
            found[0] = _window_pid(int(child))
            return False
        return True

    user32.EnumChildWindows(wintypes.HWND(frame_hwnd), WNDENUMPROC(_cb), 0)
    return found[0]


def _monitor_handles() -> list[int]:
    handles: list[int] = []

    def _cb(hmon: Any, _hdc: Any, _rect: Any, _lparam: Any) -> bool:
        handles.append(int(hmon or 0))
        return True

    user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(_cb), 0)
    return handles


def _icon_handle(hwnd: int) -> int:
    """The window's own icon (big first), then its class icon; 0 when it has none.
    A hung window is skipped (SMTO_ABORTIFHUNG) instead of stalling the list."""
    h = wintypes.HWND(hwnd)
    for kind in (ICON_BIG, ICON_SMALL2, ICON_SMALL):
        result = ULONG_PTR(0)
        if not user32.SendMessageTimeoutW(
            h, WM_GETICON, kind, 0, SMTO_ABORTIFHUNG, ICON_TIMEOUT_MS, ctypes.byref(result)
        ):
            break  # busy or hung: one timeout per window at most, then the class icon
        if result.value:
            return int(result.value)
    for index in (GCLP_HICON, GCLP_HICONSM):
        value = int(user32.GetClassLongPtrW(h, index) or 0)
        if value:
            return value
    return 0


def _icon_data_url(hicon: int, exe_path: str) -> str:
    """A 32 px PNG data URL of the icon handle, or of the program's file icon when the
    window has none; "" when neither can be read. System.Drawing is imported here, never
    at module load (pythonnet must be initialised by pywebview first)."""
    try:
        import System  # type: ignore
        import System.Drawing as Drawing  # type: ignore
        import System.Drawing.Drawing2D as Drawing2D  # type: ignore
        import System.Drawing.Imaging as Imaging  # type: ignore
        import System.IO as SysIO  # type: ignore
    except Exception:
        return ""
    icon = None
    src = None
    try:
        if hicon:
            # Convert unsigned 64-bit HICON to signed 64-bit for System.IntPtr, and fall back
            # to the executable's associated icon if the handle is invalid or destroyed.
            try:
                signed_hicon = ctypes.c_ssize_t(hicon).value
                icon = Drawing.Icon.FromHandle(System.IntPtr(signed_hicon))
                src = icon.ToBitmap()
            except Exception:
                if icon is not None:
                    try:
                        icon.Dispose()
                    except Exception:
                        pass
                    icon = None
                src = None
        if src is None and exe_path and os.path.isfile(exe_path):
            icon = Drawing.Icon.ExtractAssociatedIcon(exe_path)
            if icon is not None:
                src = icon.ToBitmap()
        if src is None:
            return ""
        bmp = Drawing.Bitmap(ICON_PX, ICON_PX)
        stream = SysIO.MemoryStream()
        try:
            g = Drawing.Graphics.FromImage(bmp)
            try:
                g.InterpolationMode = Drawing2D.InterpolationMode.HighQualityBicubic
                g.DrawImage(src, 0, 0, ICON_PX, ICON_PX)
            finally:
                g.Dispose()
            bmp.Save(stream, Imaging.ImageFormat.Png)
            return "data:image/png;base64," + str(System.Convert.ToBase64String(stream.ToArray()))
        finally:
            stream.Dispose()
            bmp.Dispose()
            src.Dispose()
    except Exception:
        log.debug("window icon conversion failed", exc_info=True)
        return ""
    finally:
        if icon is not None:
            icon.Dispose()


def _token_elevated(process: Any) -> bool | None:
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(process, TOKEN_QUERY, ctypes.byref(token)):
        return None
    try:
        elevation = wintypes.DWORD(0)
        size = wintypes.DWORD(0)
        if not advapi32.GetTokenInformation(
            token, TOKEN_ELEVATION_CLASS, ctypes.byref(elevation),
            ctypes.sizeof(elevation), ctypes.byref(size),
        ):
            return None
        return bool(elevation.value)
    finally:
        kernel32.CloseHandle(token)


def _process_elevated(pid: int) -> bool | None:
    """True / False from the process token; None when it cannot be read."""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        return _token_elevated(handle)
    finally:
        kernel32.CloseHandle(handle)


_SELF_ELEVATED: bool | None = None


def _self_elevated() -> bool:
    global _SELF_ELEVATED
    if _SELF_ELEVATED is None:
        _SELF_ELEVATED = bool(_token_elevated(kernel32.GetCurrentProcess()))
    return _SELF_ELEVATED


def input_blocked(hwnd: int) -> bool:
    """Whether Windows drops our synthetic keys and moves for this window (UIPI): it
    belongs to an elevated process and we are not. When the token cannot be read the
    paste is tried anyway (the text is on the clipboard either way)."""
    return not _self_elevated() and _process_elevated(_window_pid(hwnd)) is True


def prepare_activation(hwnd: int) -> int:
    """Restore a minimized window and return the one Alt+Tab would activate for it:
    a dialog in use (e.g. a modal Save As) rather than its disabled owner."""
    h = wintypes.HWND(hwnd)
    if user32.IsIconic(h):
        user32.ShowWindow(h, SW_RESTORE)
    popup = int(user32.GetLastActivePopup(h) or 0)
    if (
        popup
        and popup != hwnd
        and user32.IsWindowVisible(wintypes.HWND(popup))
        and user32.IsWindowEnabled(wintypes.HWND(popup))
    ):
        return popup
    return hwnd


def bring_to_front(hwnd: int) -> bool:
    return activate_window(prepare_activation(hwnd))


def move_to_monitor_at(hwnd: int, point: tuple[int, int]) -> bool:
    """Bring a window onto the monitor containing `point`, centred there; a maximized
    window is restored, moved and maximized again. True when it is on that monitor."""
    h = wintypes.HWND(hwnd)
    target = int(user32.MonitorFromPoint(wintypes.POINT(*point), MONITOR_DEFAULTTONEAREST) or 0)
    if target and int(user32.MonitorFromWindow(h, MONITOR_DEFAULTTONEAREST) or 0) == target:
        return True
    # A minimized window first comes back to the state it was minimized from: IsZoomed
    # is False while it is minimized, so a window maximized then minimized was moved
    # maximized, left at its restored size on the new monitor, and went back to the
    # old one when restored.
    if user32.IsIconic(h):
        user32.ShowWindow(h, SW_RESTORE)
    was_maximized = bool(user32.IsZoomed(h))
    if was_maximized:
        user32.ShowWindow(h, SW_RESTORE)
    # A window maximized again takes the new monitor's size anyway: no settling.
    moved = move_window_to_active_monitor(hwnd, point, settle=not was_maximized)
    if was_maximized:
        user32.ShowWindow(h, SW_MAXIMIZE)
    return moved


def is_window(hwnd: int) -> bool:
    return bool(hwnd) and bool(user32.IsWindow(wintypes.HWND(hwnd)))


def monitor_of(hwnd: int) -> int:
    """Handle of the monitor a window is mostly on; 0 without a window."""
    if not hwnd:
        return 0
    return int(user32.MonitorFromWindow(wintypes.HWND(hwnd), MONITOR_DEFAULTTONEAREST) or 0)


# --- the switcher -----------------------------------------------------------------------


class WindowSwitcher:
    """State behind the JS API: the windows of the last listing (only those may be
    switched to), the icon cache and the usage stats."""

    def __init__(self, own_pid: int, stats_path: Path) -> None:
        self._own_pid = own_pid
        self._stats = UsageStats(stats_path)
        self._icons = IconCache()
        self._lock = threading.Lock()
        # hwnd -> (executable path, icon handle or None if deferred) of the last listing
        self._listed: dict[int, tuple[str, int | None]] = {}
        # Remembered icon handle per live hwnd so repeat listings hit IconCache without WM_GETICON.
        self._hwnd_hicon: dict[int, int] = {}

    def list_windows(self, current: set[int], here_monitor: int) -> dict[str, Any]:
        """Switchable windows, the one the user came from (`current`) first. `here_monitor`
        is the monitor Flit is on: windows elsewhere are flagged otherMonitor."""
        monitors = len(_monitor_handles())
        exe_by_pid: dict[int, str] = {}
        elevated_by_pid: dict[int, bool] = {}
        listed: dict[int, tuple[str, int | None]] = {}
        rows: dict[int, dict[str, Any]] = {}
        topmost: set[int] = set()
        with self._lock:
            known_hicons = dict(self._hwnd_hicon)
        for hwnd in _visible_top_level():
            probe = _probe_switchable(hwnd, self._own_pid)
            if probe is None or not is_switchable(probe, self._own_pid):
                continue
            exe_path = exe_by_pid.get(probe.pid)
            if exe_path is None:
                exe_path = exe_by_pid[probe.pid] = get_process_image(probe.pid)
            if os.path.basename(exe_path).lower() == UWP_FRAME_EXE:
                core_pid = _core_window_pid(hwnd)
                if core_pid:
                    exe_path = resolve_app_exe(exe_path, get_process_image(core_pid))
            if probe.pid not in elevated_by_pid:
                elevated_by_pid[probe.pid] = _process_elevated(probe.pid) is True
            if probe.ex_style & WS_EX_TOPMOST:
                topmost.add(hwnd)
            exe_name = os.path.basename(exe_path) or "?"
            # Defer WM_GETICON IPC to icons() so opening the switcher never stalls on hung apps;
            # reuse cached icons immediately when this hwnd's handle was seen before.
            cached_hicon = known_hicons.get(hwnd)
            cached_url = self._icons.get((exe_path.lower(), cached_hicon)) if cached_hicon is not None else None
            uses, last_used = self._stats.get(exe_name)
            monitor = int(user32.MonitorFromWindow(wintypes.HWND(hwnd), MONITOR_DEFAULTTONEAREST) or 0)
            listed[hwnd] = (exe_path, cached_hicon if cached_url is not None else None)
            rows[hwnd] = {
                "hwnd": hwnd,
                "title": probe.title,
                "exe": exe_name,
                "minimized": probe.minimized,
                "otherMonitor": monitors > 1 and bool(here_monitor) and monitor != here_monitor,
                "elevated": elevated_by_pid[probe.pid] and not _self_elevated(),
                "current": hwnd in current,
                "uses": uses,
                "lastUsed": last_used,
                "icon": cached_url or "",
            }
        with self._lock:
            self._listed = listed
            # Drop stale handles of closed windows so _hwnd_hicon stays bounded.
            self._hwnd_hicon = {h: v for h, v in self._hwnd_hicon.items() if h in listed}
        order = switch_order(list(rows), current, topmost)
        log.info("window switcher: %d windows on %d monitors", len(order), monitors)
        return {"ok": True, "windows": [rows[h] for h in order]}

    def icons(self, hwnds: list[Any]) -> dict[str, str]:
        """The listed windows' icons as they are now, by hwnd (as a string key). The
        list itself shows the icon remembered for a window at once and never asks the
        window (a busy one would hold the list up); this second call does, so an icon
        that changed since (a browser's, a status in a title-bar icon) still arrives."""
        with self._lock:
            listed = dict(self._listed)
        out: dict[str, str] = {}
        resolved_handles: dict[int, int] = {}
        for raw in list(hwnds or [])[:64]:
            try:
                hwnd = int(raw)
            except (TypeError, ValueError):
                continue
            entry = listed.get(hwnd)
            if not entry:
                continue
            exe_path = entry[0]
            hicon = _icon_handle(hwnd)
            resolved_handles[hwnd] = hicon
            key = (exe_path.lower(), hicon)
            url = self._icons.get(key)
            if url is None:
                url = _icon_data_url(hicon, exe_path)
                self._icons.put(key, url)
            if url:
                out[str(hwnd)] = url
        if resolved_handles:
            with self._lock:
                for hwnd, hicon in resolved_handles.items():
                    if hwnd in self._listed:
                        self._hwnd_hicon[hwnd] = hicon
                        self._listed[hwnd] = (self._listed[hwnd][0], hicon)
        return out

    def checked(self, raw: Any) -> int:
        """`raw` as an hwnd if the last listing had it and it still exists, else 0."""
        try:
            hwnd = int(raw)
        except (TypeError, ValueError):
            return 0
        with self._lock:
            listed = hwnd in self._listed
        return hwnd if listed and is_window(hwnd) else 0

    def record_use(self, hwnd: int) -> None:
        with self._lock:
            entry = self._listed.get(hwnd)
        if entry:
            self._stats.record(os.path.basename(entry[0]))
