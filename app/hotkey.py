from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import logging
import math
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

from brand import APP_USER_MODEL_ID, LEGACY_STARTUP_SCRIPT, MUTEX_NAME, SHOW_EVENT_NAME, STARTUP_SCRIPT

log = logging.getLogger("flit")

# Private user32 instance: argtypes declared below must not leak into the shared
# ctypes.windll.user32 that pywebview uses (e.g. its window.move passes None to
# SetWindowPos, which our c_ssize_t hWndInsertAfter declaration would reject).
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shell32 = getattr(ctypes.windll, "shell32", None)
dwmapi = getattr(ctypes.windll, "dwmapi", None)

DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_BORDER_COLOR = 34
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14
GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
DWMWA_SYSTEMBACKDROP_TYPE = 38
DWMWCP_ROUND = 2
DWMSBT_AUTO = 0
DWMSBT_TRANSIENTWINDOW = 3  # the acrylic Windows 11 uses for flyouts and menus
# DWMWA_SYSTEMBACKDROP_TYPE exists from Windows 11 22H2 on.
GLASS_MIN_BUILD = 22621

# Private dwmapi with declared argtypes for set_glass_backdrop: the shared
# ctypes.windll.dwmapi above is also pywebview's.
try:
    _dwm = ctypes.WinDLL("dwmapi")
    _dwm.DwmExtendFrameIntoClientArea.argtypes = [wintypes.HWND, ctypes.c_void_p]
    _dwm.DwmExtendFrameIntoClientArea.restype = ctypes.c_long
    _dwm.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    _dwm.DwmSetWindowAttribute.restype = ctypes.c_long
except (OSError, AttributeError):
    _dwm = None


class _MARGINS(ctypes.Structure):
    _fields_ = [
        ("cxLeftWidth", ctypes.c_int),
        ("cxRightWidth", ctypes.c_int),
        ("cyTopHeight", ctypes.c_int),
        ("cyBottomHeight", ctypes.c_int),
    ]

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
WM_APP_REBIND = 0x8001
WM_SETICON = 0x0080

ICON_SMALL = 0
ICON_BIG = 1
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x00000010
LR_DEFAULTSIZE = 0x00000040

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

SW_RESTORE = 9
SW_SHOW = 5
HWND_TOP = 0
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
MONITOR_DEFAULTTONEAREST = 2
ASFW_ANY = 0xFFFFFFFF

CF_UNICODETEXT = 13
CF_DIB = 8
GMEM_MOVEABLE = 0x0002

VK_CONTROL = 0x11
VK_LBUTTON = 0x01
VK_RBUTTON = 0x02
SM_SWAPBUTTON = 23
WM_NCLBUTTONDOWN = 0x00A1
HTCAPTION = 2
VK_MENU = 0x12
VK_SHIFT = 0x10
VK_LCONTROL = 0xA2
VK_LMENU = 0xA4
VK_LSHIFT = 0xA0
VK_RMENU = 0xA5
VK_RSHIFT = 0xA1
VK_RCONTROL = 0xA3
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_HOME = 0x24
VK_RIGHT = 0x27
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002

ERROR_ALREADY_EXISTS = 183

# Configure Win32 clipboard function signatures safely for 64-bit Windows
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalUnlock.restype = wintypes.BOOL
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
user32.RegisterClipboardFormatW.restype = wintypes.UINT
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalFree.restype = wintypes.HGLOBAL
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.OpenEventW.restype = wintypes.HANDLE
kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateEventW.restype = wintypes.HANDLE
kernel32.SetEvent.argtypes = [wintypes.HANDLE]
kernel32.SetEvent.restype = wintypes.BOOL
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.WaitForSingleObject.restype = wintypes.DWORD
kernel32.GetCurrentThreadId.argtypes = []
kernel32.GetCurrentThreadId.restype = wintypes.DWORD
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.OpenClipboard.restype = wintypes.BOOL
user32.EmptyClipboard.argtypes = []
user32.EmptyClipboard.restype = wintypes.BOOL
user32.CloseClipboard.argtypes = []
user32.CloseClipboard.restype = wintypes.BOOL
user32.GetClipboardSequenceNumber.argtypes = []
user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]
user32.keybd_event.restype = None
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.RegisterHotKey.restype = wintypes.BOOL
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
user32.UnregisterHotKey.restype = wintypes.BOOL
user32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
user32.PeekMessageW.restype = wintypes.BOOL
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = ctypes.c_int
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostThreadMessageW.restype = wintypes.BOOL
_ENUM_WINDOWS_PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [_ENUM_WINDOWS_PROC, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = wintypes.LONG
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.LoadImageW.argtypes = [
    wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT,
]
user32.LoadImageW.restype = wintypes.HANDLE
user32.GetClipboardData.argtypes = [wintypes.UINT]
user32.GetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
GA_ROOT = 2
GA_ROOTOWNER = 3


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND),
        ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND),
        ("hwndCaret", wintypes.HWND),
        ("rcCaret", wintypes.RECT),
    ]


user32.GetLastInputInfo.argtypes = [ctypes.POINTER(LASTINPUTINFO)]
user32.GetLastInputInfo.restype = wintypes.BOOL
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HMONITOR
user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
user32.MonitorFromPoint.restype = wintypes.HMONITOR
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
user32.GetMonitorInfoW.restype = wintypes.BOOL
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
user32.MapVirtualKeyW.restype = wintypes.UINT
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.GetCursorPos.restype = wintypes.BOOL
user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowExW.restype = wintypes.HWND
user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
user32.ClientToScreen.restype = wintypes.BOOL
user32.GetGUIThreadInfo.argtypes = [wintypes.DWORD, ctypes.POINTER(GUITHREADINFO)]
user32.GetGUIThreadInfo.restype = wintypes.BOOL
user32.SetWindowPos.argtypes = [
    wintypes.HWND,
    ctypes.c_ssize_t,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
]
user32.SetWindowPos.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.BringWindowToTop.restype = wintypes.BOOL
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.SetFocus.argtypes = [wintypes.HWND]
user32.SetFocus.restype = wintypes.HWND
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.AttachThreadInput.restype = wintypes.BOOL
if hasattr(user32, "AllowSetForegroundWindow"):
    user32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
    user32.AllowSetForegroundWindow.restype = wintypes.BOOL
if hasattr(user32, "SwitchToThisWindow"):
    user32.SwitchToThisWindow.argtypes = [wintypes.HWND, wintypes.BOOL]
    user32.SwitchToThisWindow.restype = None
if hasattr(user32, "GetDpiForWindow"):
    user32.GetDpiForWindow.argtypes = [wintypes.HWND]
    user32.GetDpiForWindow.restype = wintypes.UINT
if hasattr(user32, "GetDpiForSystem"):
    user32.GetDpiForSystem.argtypes = []
    user32.GetDpiForSystem.restype = wintypes.UINT
try:
    _shcore: Any = ctypes.WinDLL("shcore", use_last_error=True)
    _shcore.GetDpiForMonitor.argtypes = [
        wintypes.HMONITOR, ctypes.c_int, ctypes.POINTER(wintypes.UINT), ctypes.POINTER(wintypes.UINT)
    ]
    _shcore.GetDpiForMonitor.restype = ctypes.c_long  # HRESULT
except (OSError, AttributeError):
    _shcore = None
if hasattr(user32, "SetProcessDpiAwarenessContext"):
    user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_ssize_t]
    user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
if _shcore is not None and hasattr(_shcore, "SetProcessDpiAwareness"):
    _shcore.SetProcessDpiAwareness.argtypes = [ctypes.c_int]
    _shcore.SetProcessDpiAwareness.restype = ctypes.c_long  # HRESULT
# comctl32 window subclassing: how DpiFollower sees WM_DPICHANGED on a WinForms window
# (pythonnet does not dispatch WndProc overrides reliably).
SUBCLASSPROC = ctypes.WINFUNCTYPE(
    wintypes.LPARAM, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
    ctypes.c_size_t, ctypes.c_size_t,
)
try:
    _comctl32: Any = ctypes.WinDLL("comctl32", use_last_error=True)
    _comctl32.SetWindowSubclass.argtypes = [wintypes.HWND, SUBCLASSPROC, ctypes.c_size_t, ctypes.c_size_t]
    _comctl32.SetWindowSubclass.restype = wintypes.BOOL
    _comctl32.RemoveWindowSubclass.argtypes = [wintypes.HWND, SUBCLASSPROC, ctypes.c_size_t]
    _comctl32.RemoveWindowSubclass.restype = wintypes.BOOL
    _comctl32.DefSubclassProc.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _comctl32.DefSubclassProc.restype = wintypes.LPARAM
except (OSError, AttributeError):
    _comctl32 = None
kernel32.GetTickCount.restype = wintypes.DWORD

VK_MAP: dict[str, int] = {
    "SPACE": 0x20,
    "TAB": 0x09,
    "ENTER": 0x0D,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "BACKSPACE": 0x08,
    "INSERT": 0x2D,
    "DELETE": 0x2E,
    "HOME": 0x24,
    "END": 0x23,
    "PAGEUP": 0x21,
    "PAGEDOWN": 0x22,
    "UP": 0x26,
    "DOWN": 0x28,
    "LEFT": 0x25,
    "RIGHT": 0x27,
    "`": 0xC0,
    "BACKQUOTE": 0xC0,
    "-": 0xBD,
    "=": 0xBB,
    "[": 0xDB,
    "]": 0xDD,
    "\\": 0xDC,
    ";": 0xBA,
    "'": 0xDE,
    ",": 0xBC,
    ".": 0xBE,
    "/": 0xBF,
    "F1": 0x70,
    "F2": 0x71,
    "F3": 0x72,
    "F4": 0x73,
    "F5": 0x74,
    "F6": 0x75,
    "F7": 0x76,
    "F8": 0x77,
    "F9": 0x78,
    "F10": 0x79,
    "F11": 0x7A,
    "F12": 0x7B,
}
for _ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
    VK_MAP[_ch] = ord(_ch)


def parse_hotkey(hotkey_str: str) -> tuple[int, int]:
    parts = [p.strip().upper() for p in hotkey_str.split("+") if p.strip()]
    mods = MOD_NOREPEAT
    vk = 0
    for part in parts:
        if part in ("ALT", "OPTION"):
            mods |= MOD_ALT
        elif part in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif part == "SHIFT":
            mods |= MOD_SHIFT
        elif part in ("WIN", "META", "SUPER"):
            mods |= MOD_WIN
        elif part in VK_MAP:
            vk = VK_MAP[part]
        else:
            raise ValueError(f"不支援的按鍵: {part}")
    if vk == 0:
        raise ValueError(f"熱鍵缺少主按鍵: {hotkey_str}")
    return mods, vk


class SingleInstanceLock:
    def __init__(self, name: str = MUTEX_NAME) -> None:
        self._name = name
        self._handle: int | None = None

    def acquire(self) -> bool:
        handle = kernel32.CreateMutexW(None, False, self._name)
        if not handle:
            return True
        if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            return False
        self._handle = handle
        return True

    def release(self) -> None:
        if self._handle:
            kernel32.CloseHandle(self._handle)
            self._handle = None


class MultiHotkeyManager:
    """Manages multiple Windows global hotkeys on a single Win32 message thread."""

    def __init__(
        self,
        bindings: dict[str, str],
        callbacks: dict[str, Callable[[], None]],
    ) -> None:
        self._bindings = dict(bindings)
        self._callbacks = dict(callbacks)
        self._id_to_name: dict[int, str] = {}
        self._thread: threading.Thread | None = None
        self._thread_id: int = 0
        self._ready = threading.Event()
        self._rebind_done = threading.Event()
        self._lock = threading.Lock()
        self.statuses: dict[str, tuple[bool, str | None]] = {}

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, daemon=True, name="FlitHotkeys")
        self._thread.start()
        self._ready.wait(timeout=3.0)

    def _register_all(self) -> None:
        for hk_id in list(self._id_to_name.keys()):
            user32.UnregisterHotKey(None, hk_id)
        self._id_to_name.clear()
        self.statuses.clear()

        next_id = 1
        for name, hk_str in self._bindings.items():
            hk_clean = (hk_str or "").strip()
            if not hk_clean:
                self.statuses[name] = (False, None)
                continue
            try:
                mods, vk = parse_hotkey(hk_clean)
            except ValueError as exc:
                self.statuses[name] = (False, str(exc))
                continue
            ok = bool(user32.RegisterHotKey(None, next_id, mods, vk))
            if ok:
                self._id_to_name[next_id] = name
                self.statuses[name] = (True, None)
                next_id += 1
            else:
                err_code = ctypes.get_last_error()
                self.statuses[name] = (
                    False,
                    f"無法註冊 {hk_clean}（錯誤碼 {err_code}，可能被其他應用程式佔用）",
                )

    def _loop(self) -> None:
        self._thread_id = kernel32.GetCurrentThreadId()
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        self._register_all()
        self._ready.set()

        while True:
            res = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if res <= 0:
                break
            if msg.message == WM_HOTKEY:
                name = self._id_to_name.get(int(msg.wParam))
                # Mask a held Alt / Win now, before the user lets go of it: on a lone Alt
                # release the foreground app moves focus to its menu and Alt+E's Ctrl+C
                # copies nothing. lParam's low word is the hotkey's modifiers.
                if int(msg.lParam) & (MOD_ALT | MOD_WIN) and not mask_alt_win():
                    log.info("hotkey %s: Alt / Win already released, could not mask it", name)
                cb = self._callbacks.get(name or "")
                if cb:
                    # Run callback on worker thread so message loop stays instant
                    threading.Thread(target=cb, daemon=True, name=f"HotkeyCb-{name}").start()
            elif msg.message == WM_APP_REBIND:
                self._register_all()
                self._rebind_done.set()

        for hk_id in list(self._id_to_name.keys()):
            user32.UnregisterHotKey(None, hk_id)

    def update_hotkeys(self, bindings: dict[str, str]) -> dict[str, tuple[bool, str | None]]:
        with self._lock:
            self._bindings = dict(bindings)
            if not self._thread_id:
                return self.statuses
            self._rebind_done.clear()
            user32.PostThreadMessageW(self._thread_id, WM_APP_REBIND, 0, 0)
            self._rebind_done.wait(timeout=2.0)
            return dict(self.statuses)

    def get_status(self, name: str) -> tuple[bool, str | None]:
        return self.statuses.get(name, (False, None))

    def stop(self) -> None:
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)


def _open_clipboard() -> bool:
    """OpenClipboard with a short retry: clipboard managers, RDP and Office hold it
    for a few ms right after a copy, and a single failed attempt used to read as
    "nothing selected"."""
    for _ in range(8):
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.01)
    return False


def get_clipboard_text() -> str | None:
    if not _open_clipboard():
        return None
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return None
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return None
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(handle)
    except Exception:
        return None
    finally:
        user32.CloseClipboard()


# Formats Windows reads to keep an entry out of clipboard history (Win+V), out of the
# cloud clipboard sync, and away from clipboard managers.
# https://learn.microsoft.com/windows/win32/dataxchg/clipboard-formats#cloud-clipboard-and-clipboard-history-formats
PRIVATE_CLIPBOARD_FORMATS: tuple[tuple[str, int], ...] = (
    ("ExcludeClipboardContentFromMonitorProcessing", 0),
    ("CanIncludeInClipboardHistory", 0),
    ("CanUploadToCloudClipboard", 0),
)


def _set_clipboard_bytes(fmt: int, data: bytes) -> bool:
    """Put `data` on the (already open) clipboard in format `fmt`."""
    hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not hmem:
        return False
    ptr = kernel32.GlobalLock(hmem)
    if not ptr:
        kernel32.GlobalFree(hmem)
        return False
    ctypes.memmove(ptr, data, len(data))
    kernel32.GlobalUnlock(hmem)
    if not user32.SetClipboardData(fmt, hmem):
        kernel32.GlobalFree(hmem)  # ownership only moves to the system on success
        return False
    return True


def set_clipboard_text(text: str, private: bool = False) -> bool:
    """Replace the clipboard with `text`.

    private: the text only rides the clipboard on its way into another window (paste
    back, restoring what the user had before Alt+E). It is then kept out of clipboard
    history, cloud sync and clipboard managers; an explicit copy is left as a normal one.
    """
    if not _open_clipboard():
        return False
    try:
        user32.EmptyClipboard()
        if not _set_clipboard_bytes(CF_UNICODETEXT, (text + "\0").encode("utf-16le", errors="surrogatepass")):
            return False
        if private:
            for name, value in PRIVATE_CLIPBOARD_FORMATS:
                fmt = user32.RegisterClipboardFormatW(name)
                if fmt:
                    _set_clipboard_bytes(fmt, value.to_bytes(4, "little"))
        return True
    except Exception:
        return False
    finally:
        user32.CloseClipboard()


def set_clipboard_image(png: bytes, dib: bytes) -> bool:
    """Replace the clipboard with a picture: CF_DIB for every program, and "PNG" for the
    ones that take it (browsers, Office)."""
    if not _open_clipboard():
        return False
    try:
        user32.EmptyClipboard()
        if not _set_clipboard_bytes(CF_DIB, dib):
            return False
        fmt = user32.RegisterClipboardFormatW("PNG")
        if fmt:
            _set_clipboard_bytes(fmt, png)
        return True
    except Exception:
        return False
    finally:
        user32.CloseClipboard()


VK_MASK = 0xE8  # unassigned: a key press every app ignores (AutoHotkey's menu mask key)


def mask_alt_win() -> bool:
    """Tap an unassigned key while Alt or Win is physically held. A hotkey swallows its
    letter (Alt+E's E), so the foreground app would otherwise see a lone Alt press:
    on its release Win32 menus and Chromium (browsers, Electron apps) move focus to the
    menu bar / menu button, and the Ctrl+C that follows copies nothing (a lone Win opens
    Start). Returns True when a held Alt / Win was masked."""
    held = any(int(user32.GetAsyncKeyState(vk)) & 0x8000 for vk in (VK_MENU, VK_LWIN, VK_RWIN))
    if held:
        user32.keybd_event(VK_MASK, 0, 0, 0)
        user32.keybd_event(VK_MASK, 0, KEYEVENTF_KEYUP, 0)
    return held


def _release_modifiers() -> None:
    # Releasing a held Alt ourselves is a lone Alt press too, unless it is masked first.
    mask_alt_win()
    for vk in (
        VK_LMENU,
        VK_RMENU,
        VK_MENU,
        VK_LSHIFT,
        VK_RSHIFT,
        VK_SHIFT,
        VK_LCONTROL,
        VK_RCONTROL,
        VK_CONTROL,
        VK_LWIN,
        VK_RWIN,
    ):
        user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)


# How long C is held at most, how often the clipboard is asked meanwhile and after, and how
# often it is opened again while its number stands still (opening it can be in the way of the
# program that is still writing).
COPY_HOLD_S = 0.02
COPY_POLL_S = 0.004
COPY_REOPEN_S = 0.025

_HOTKEY_MODIFIER_VKS = (VK_MENU, VK_SHIFT, VK_CONTROL, VK_LWIN, VK_RWIN)


def _wait_modifiers_released(max_wait_s: float = 0.18) -> bool:
    """Poll until the user physically lets go of the hotkey modifiers (Alt/Shift/Ctrl/Win)
    so our synthetic Ctrl+C isn't seen as Ctrl+Alt+C. Returns True if all were released."""
    deadline = time.monotonic() + max_wait_s
    while True:
        held = any(int(user32.GetAsyncKeyState(vk)) & 0x8000 for vk in _HOTKEY_MODIFIER_VKS)
        if not held:
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.005)


class NoSelection(threading.Event):
    """Set by the UIA probe that found the focused edit box empty of selection."""

    probe_s: float = 0.0  # how long that probe took: a slow one means a busy app or PC


def _send_ctrl_c_and_read(
    timeout_s: float = 0.22,
    give_up: threading.Event | None = None,
    min_wait_s: float = 0.15,
    seq_before: int | None = None,
) -> str:
    """Send Ctrl+C and wait up to `timeout_s` for the clipboard to change. When
    `give_up` is set (UIA saw no selection), stop waiting once `min_wait_s` has passed,
    or three times what the probe took: an app that answers slowly also copies slowly.

    A change without text does not end the wait: the sequence number already moves when
    the other program empties the clipboard, before its text is there. `seq_before` is
    the number from before an earlier Ctrl+C, whose copy then still counts.

    The clipboard is watched from the moment the keys are down: most programs have copied
    before a fixed hold is over."""
    if seq_before is None:
        seq_before = int(user32.GetClipboardSequenceNumber())
    scan_ctrl = int(user32.MapVirtualKeyW(VK_CONTROL, 0))
    scan_c = int(user32.MapVirtualKeyW(ord("C"), 0))
    user32.keybd_event(VK_CONTROL, scan_ctrl, 0, 0)
    user32.keybd_event(ord("C"), scan_c, 0, 0)
    start = time.perf_counter() + COPY_HOLD_S  # the keys are up by then
    held, seen, read_at, text = True, seq_before, 0.0, ""
    try:
        while True:
            time.sleep(COPY_POLL_S)
            seq, now = int(user32.GetClipboardSequenceNumber()), time.perf_counter()
            if seq != seq_before and (seq != seen or now - read_at >= COPY_REOPEN_S):
                seen, text = seq, (get_clipboard_text() or "").strip()
                read_at = time.perf_counter()
            if held and (text or now >= start):
                held = False
                _release_ctrl_c(scan_ctrl, scan_c)
            if text or now - start >= timeout_s:
                return text
            if (
                give_up is not None
                and give_up.is_set()
                and now - start >= max(min_wait_s, 3 * getattr(give_up, "probe_s", 0.0))
            ):
                log.info("selection copy: stopped waiting after %.0fms (UIA: no selection)", (now - start) * 1000)
                return ""
    finally:
        if held:
            _release_ctrl_c(scan_ctrl, scan_c)


def _release_ctrl_c(scan_ctrl: int, scan_c: int) -> None:
    user32.keybd_event(ord("C"), scan_c, KEYEVENTF_KEYUP, 0)
    user32.keybd_event(VK_CONTROL, scan_ctrl, KEYEVENTF_KEYUP, 0)


def _send_select_to_start(include_ctrl: bool = True) -> None:
    """Select from the current caret to the beginning of the text box (Ctrl+Shift+Home)
    or beginning of the current line (Shift+Home). Uses KEYEVENTF_EXTENDEDKEY so VK_HOME
    works reliably even when NumLock is enabled."""
    scan_home = int(user32.MapVirtualKeyW(VK_HOME, 0))
    if include_ctrl:
        user32.keybd_event(VK_CONTROL, 0, 0, 0)
    user32.keybd_event(VK_SHIFT, 0, 0, 0)
    time.sleep(0.015)
    user32.keybd_event(VK_HOME, scan_home, KEYEVENTF_EXTENDEDKEY, 0)
    time.sleep(0.02)
    user32.keybd_event(VK_HOME, scan_home, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0)
    time.sleep(0.015)
    user32.keybd_event(VK_SHIFT, 0, KEYEVENTF_KEYUP, 0)
    if include_ctrl:
        user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)


def collapse_selection_to_end(hwnd: int) -> None:
    """Restore focus to hwnd and tap Right Arrow to collapse an auto-selection back to the caret."""
    if not hwnd or not activate_window(hwnd):
        return
    try:
        time.sleep(0.05)
        _release_modifiers()
        scan_right = int(user32.MapVirtualKeyW(VK_RIGHT, 0))
        user32.keybd_event(VK_RIGHT, scan_right, KEYEVENTF_EXTENDEDKEY, 0)
        time.sleep(0.015)
        user32.keybd_event(VK_RIGHT, scan_right, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0)
    except Exception:
        pass


def select_to_start_allowed(state: str, caret: bool) -> bool:
    """Whether the select-to-start fallback may run, from the UIA probe's `state`
    (`probe_focused_text`) and whether the window has a real Win32 caret: in a text box
    ("editable" / "edit-no-selection"), or with no UIA answer ("unknown") where a Win32
    caret shows the focus is in editable text. Never on "readonly" content."""
    if state in ("editable", "edit-no-selection"):
        return True
    return state == "unknown" and caret


def capture_selected_text(
    no_selection: threading.Event | None = None,
    may_select_to_start: Callable[[], bool] | None = None,
) -> tuple[str, bool]:
    """Release modifier keys, send Ctrl+C to the active window and capture the selected
    text. When nothing is highlighted, selects from the caret to the beginning of the
    text box (Ctrl+Shift+Home, then Shift+Home). Returns (captured_text, auto_selected)
    and restores the previous clipboard text afterwards.

    `no_selection` is set by a concurrent UIA probe that found the focused edit box
    empty of selection; the first Ctrl+C then waits only ~0.15 s instead of 0.35 s.

    `may_select_to_start` is asked once the first Ctrl+C copied nothing; False skips
    the select-to-start fallback. It is meant for text boxes only: on read-only content
    (a web page, an Electron app's chat) Ctrl+Shift+Home stretched the selection to the
    top of the document, copied a large block and marked it for replacing in place."""
    prev_text = get_clipboard_text()

    # Wait for the hotkey's physical modifiers (e.g. Alt+E / Alt+Q) to come up, then
    # force-release any still reported down.
    released = _wait_modifiers_released(0.18)
    _release_modifiers()
    time.sleep(0.01 if released else 0.05)

    # Chromium with many tabs (plus a concurrent cross-process UIA probe) can take well
    # over 160ms to service Ctrl+C. The loop returns as soon as the clipboard changes,
    # so a longer ceiling costs nothing for fast apps — and timing out too early makes
    # the fallback auto-select the (empty) input box instead. Only when UIA already says
    # the focused box holds no selection do we stop at ~0.15 s.
    seq_start = int(user32.GetClipboardSequenceNumber())
    captured = _send_ctrl_c_and_read(timeout_s=0.35, give_up=no_selection, seq_before=seq_start)
    auto_selected = False
    allowed = True
    if not captured:
        allowed = may_select_to_start is None or may_select_to_start()
        # A copy that landed since (asking may wait for the probe) is the user's own
        # selection: take it before anything here changes what is selected.
        if int(user32.GetClipboardSequenceNumber()) != seq_start:
            captured = (get_clipboard_text() or "").strip()

    if not captured and not allowed:
        # Read-only content: nothing else can be tried on it, and copying again does no
        # harm. A busy app misses the first Ctrl+C or serves it late (the log had up to
        # five presses in a row that copied nothing).
        captured = _send_ctrl_c_and_read(timeout_s=0.5, seq_before=seq_start)
        if captured:
            log.info("selection copy: got it on the second Ctrl+C")
    elif not captured:
        # 1. Select from caret to the very start of the input box (Ctrl+Shift+Home)
        _send_select_to_start(include_ctrl=True)
        time.sleep(0.04)
        captured = _send_ctrl_c_and_read(timeout_s=0.20)
        if captured:
            auto_selected = True
        else:
            # 2. Fallback for single-line controls that only handle Shift+Home
            _send_select_to_start(include_ctrl=False)
            time.sleep(0.04)
            captured = _send_ctrl_c_and_read(timeout_s=0.18)
            if captured:
                auto_selected = True

    if prev_text is not None and captured:
        def _restore() -> None:
            # The program may still be adding other formats of the same copy.
            time.sleep(0.03)
            seq_after = int(user32.GetClipboardSequenceNumber())
            time.sleep(0.09)
            # Only restore if nothing else wrote to the clipboard in the meantime.
            if int(user32.GetClipboardSequenceNumber()) == seq_after:
                set_clipboard_text(prev_text, private=True)

        threading.Thread(target=_restore, daemon=True).start()

    return captured, auto_selected


def activate_window(hwnd: int) -> bool:
    """Bring an existing external window to foreground without modifying its TopMost flag."""
    if not hwnd or not user32.IsWindow(wintypes.HWND(hwnd)):
        return False
    try:
        if user32.IsIconic(wintypes.HWND(hwnd)):
            user32.ShowWindow(wintypes.HWND(hwnd), SW_RESTORE)
        fg_hwnd = user32.GetForegroundWindow()
        fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
        cur_tid = kernel32.GetCurrentThreadId()
        win_tid = user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), None)

        attached_fg = False
        attached_win = False
        if fg_tid and fg_tid != cur_tid:
            attached_fg = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
        if win_tid and win_tid != cur_tid:
            attached_win = bool(user32.AttachThreadInput(cur_tid, win_tid, True))

        user32.BringWindowToTop(wintypes.HWND(hwnd))
        ok = bool(user32.SetForegroundWindow(wintypes.HWND(hwnd)))

        if attached_win:
            user32.AttachThreadInput(cur_tid, win_tid, False)
        if attached_fg:
            user32.AttachThreadInput(cur_tid, fg_tid, False)
        return ok
    except Exception:
        return False


PASTED = "pasted"  # on the clipboard and Ctrl+V sent to the window
PASTE_COPIED = "copied"  # on the clipboard, but the window could not be reached
PASTE_FAILED = "failed"  # the clipboard could not be written: nothing was sent


def paste_text(hwnd: int, text: str) -> str:
    """Copy text to the clipboard, activate the target window and send Ctrl+V. The answer
    tells whether the text reached the clipboard (PASTED, PASTE_COPIED or PASTE_FAILED): what the user is told depends on it."""
    if not text:
        return PASTE_FAILED
    if not set_clipboard_text(text, private=True):
        # A second round after a pause: a clipboard manager reading the previous write
        # can hold the clipboard longer than one round of retries.
        time.sleep(0.05)
        if not set_clipboard_text(text, private=True):
            # Never send Ctrl+V without having placed `text` on the clipboard first:
            # doing so would paste whatever stale content was already there.
            return PASTE_FAILED
    if not hwnd or not activate_window(hwnd):
        return PASTE_COPIED
    try:
        time.sleep(0.11)
        _release_modifiers()
        time.sleep(0.02)
        user32.keybd_event(VK_CONTROL, 0, 0, 0)
        user32.keybd_event(ord("V"), 0, 0, 0)
        time.sleep(0.02)
        user32.keybd_event(ord("V"), 0, KEYEVENTF_KEYUP, 0)
        user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)
        return PASTED
    except Exception:
        return PASTE_COPIED


def find_window_by_title(title: str) -> int:
    return int(user32.FindWindowW(None, title) or 0)


def get_foreground_info() -> tuple[int, int]:
    """Return (foreground root hwnd, owning pid); (0, 0) when there is none."""
    fg = user32.GetForegroundWindow()
    if not fg:
        return 0, 0
    root = user32.GetAncestor(fg, GA_ROOT) or fg
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(root, ctypes.byref(pid))
    return int(root), int(pid.value)


# SHQueryUserNotificationState (shell32), on a private instance: the shared
# ctypes.windll.shell32 above is also pywebview's.
QUNS_BUSY = 2
QUNS_RUNNING_D3D_FULL_SCREEN = 3
QUNS_PRESENTATION_MODE = 4
try:
    _shell32_private = ctypes.WinDLL("shell32", use_last_error=True)
    _shell32_private.SHQueryUserNotificationState.argtypes = [ctypes.POINTER(ctypes.c_int)]
    _shell32_private.SHQueryUserNotificationState.restype = ctypes.c_long
except (OSError, AttributeError):
    _shell32_private = None


def user_is_busy() -> bool:
    """A full-screen program or presentation mode: Windows holds back its own
    notifications then, and Flit's completion notices stay away too."""
    if _shell32_private is None:
        return False
    state = ctypes.c_int(0)
    try:
        if _shell32_private.SHQueryUserNotificationState(ctypes.byref(state)) != 0:
            return False
    except OSError:
        return False
    return state.value in (QUNS_BUSY, QUNS_RUNNING_D3D_FULL_SCREEN, QUNS_PRESENTATION_MODE)


def notice_anchor(fg_hwnd: int = 0) -> dict[str, int]:
    """Where a completion notice goes: the bottom right of the work area of the monitor
    the user works on (the foreground window's, else the cursor's), in the toolbar's
    anchor shape; its placement clamps the card into that corner."""
    hmon = 0
    if fg_hwnd:
        hmon = int(user32.MonitorFromWindow(wintypes.HWND(fg_hwnd), MONITOR_DEFAULTTONEAREST) or 0)
    if not hmon:
        hmon = _monitor_from_point(None)
    left, top, right, bottom = 0, 0, int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))
    if hmon:
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            mon = (int(mi.rcMonitor.left), int(mi.rcMonitor.top), int(mi.rcMonitor.right), int(mi.rcMonitor.bottom))
            work = (int(mi.rcWork.left), int(mi.rcWork.top), int(mi.rcWork.right), int(mi.rcWork.bottom))
            left, top, right, bottom = clear_autohide_taskbars(mon, work)
    return {
        "x": right,
        "top": bottom,
        "bottom": bottom,
        "workLeft": left,
        "workTop": top,
        "workRight": right,
        "workBottom": bottom,
        "dpi": get_monitor_dpi(hmon),
        "caret": 0,
        "monX": (left + right) // 2,
        "monY": (top + bottom) // 2,
    }


def get_idle_ms() -> int:
    """Milliseconds since the last keyboard/mouse input anywhere on the desktop."""
    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not user32.GetLastInputInfo(ctypes.byref(info)):
        return 0
    return (int(kernel32.GetTickCount()) - int(info.dwTime)) & 0xFFFFFFFF


def get_process_image(pid: int) -> str:
    """Full path of a process's executable; '' when it cannot be read."""
    if not pid:
        return ""
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        n = wintypes.DWORD(1024)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            return buf.value
        return ""
    finally:
        kernel32.CloseHandle(h)


def describe_window(hwnd: int, pid: int, include_title: bool = False) -> str:
    """'exe | class' of the window that took the foreground, safe to log. Window
    titles carry page names, mail subjects and file names, so they are added only
    with include_title=True, for in-memory checks that never reach the log."""
    exe = "?"
    try:
        exe = get_process_image(pid) or "?"
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(wintypes.HWND(hwnd), cls, 256)
        if not include_title:
            return f"{exe} | {cls.value}"
        title = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(wintypes.HWND(hwnd), title, 256)
        return f"{exe} | {cls.value} | {title.value[:60]}"
    except Exception:
        return exe


def get_root_owner(hwnd: int) -> int:
    """Top-level owner of a window (e.g. the form that owns a modal file dialog)."""
    if not hwnd:
        return 0
    return int(user32.GetAncestor(hwnd, GA_ROOTOWNER) or 0)


def force_foreground(title: str, always_on_top: bool = True, hwnd: int = 0) -> None:
    if not hwnd:
        hwnd = find_window_by_title(title)
    if not hwnd:
        return
    try:
        if get_foreground_info()[0] == hwnd:
            # Already active (WinForms Show+Activate succeeded): ensure z-order only.
            set_window_topmost(hwnd, always_on_top)
            return

        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        else:
            user32.ShowWindow(hwnd, SW_SHOW)

        if hasattr(user32, "AllowSetForegroundWindow"):
            user32.AllowSetForegroundWindow(ASFW_ANY)

        fg_hwnd = user32.GetForegroundWindow()
        fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
        cur_tid = kernel32.GetCurrentThreadId()
        win_tid = user32.GetWindowThreadProcessId(hwnd, None)

        attached_fg = False
        attached_win = False
        if fg_tid and fg_tid != cur_tid:
            attached_fg = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
        if win_tid and win_tid != cur_tid:
            attached_win = bool(user32.AttachThreadInput(cur_tid, win_tid, True))

        try:
            flags = SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW
            # Raise above all normal windows via TOPMOST first, activate while on top,
            # then drop TOPMOST flag if unpinned so it stays on top of the normal z-order.
            user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)
            user32.BringWindowToTop(hwnd)
            ok = bool(user32.SetForegroundWindow(hwnd))
            if not ok and hasattr(user32, "SwitchToThisWindow"):
                user32.SwitchToThisWindow(hwnd, True)
                user32.SetForegroundWindow(hwnd)
            user32.SetFocus(hwnd)
            if not always_on_top:
                user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, flags)
                user32.SetWindowPos(hwnd, HWND_TOP, 0, 0, 0, 0, flags)
        finally:
            if attached_win:
                user32.AttachThreadInput(cur_tid, win_tid, False)
            if attached_fg:
                user32.AttachThreadInput(cur_tid, fg_tid, False)
    except Exception:
        pass


def signal_existing_instance() -> bool:
    EVENT_MODIFY_STATE = 0x0002
    handle = kernel32.OpenEventW(EVENT_MODIFY_STATE, False, SHOW_EVENT_NAME)
    if not handle:
        return False
    try:
        return bool(kernel32.SetEvent(handle))
    finally:
        kernel32.CloseHandle(handle)


class ShowSignalListener:
    def __init__(self, on_show: Callable[[], None]) -> None:
        self._on_show = on_show
        self._handle: int | None = None
        self._thread: threading.Thread | None = None
        self._stop = False

    def start(self) -> None:
        self._handle = kernel32.CreateEventW(None, False, False, SHOW_EVENT_NAME)
        if not self._handle:
            return
        self._stop = False
        self._thread = threading.Thread(target=self._loop, args=(self._handle,), daemon=True, name="FlitShowSignal")
        self._thread.start()

    def _loop(self, handle: int) -> None:
        WAIT_OBJECT_0 = 0x00000000
        try:
            while not self._stop:
                res = kernel32.WaitForSingleObject(handle, 500)
                if res == WAIT_OBJECT_0 and not self._stop:
                    try:
                        self._on_show()
                    except Exception:
                        pass
        finally:
            kernel32.CloseHandle(handle)

    def stop(self) -> None:
        self._stop = True
        handle = self._handle
        self._handle = None
        thread = self._thread
        self._thread = None
        if handle:
            kernel32.SetEvent(handle)
            if thread is not None and thread.is_alive():
                thread.join(timeout=1.0)
            elif thread is None:
                kernel32.CloseHandle(handle)


def _monitor_work_area(hmon: int) -> tuple[int, int, int, int]:
    """(left, top, right, bottom) of a monitor's work area; primary screen on failure."""
    if hmon:
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            return (
                int(mi.rcWork.left),
                int(mi.rcWork.top),
                int(mi.rcWork.right),
                int(mi.rcWork.bottom),
            )
    return 0, 0, int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))


def get_cursor_point() -> tuple[int, int] | None:
    pt = wintypes.POINT(0, 0)
    if user32.GetCursorPos(ctypes.byref(pt)):
        return int(pt.x), int(pt.y)
    return None


def _monitor_from_point(point: tuple[int, int] | None) -> int:
    if point is None:
        point = get_cursor_point()
    if point is None:
        return 0
    return int(user32.MonitorFromPoint(wintypes.POINT(point[0], point[1]), MONITOR_DEFAULTTONEAREST) or 0)


def _centered_in_work_area(
    work: tuple[int, int, int, int], width: int, height: int
) -> tuple[int, int, int, int]:
    """Top-left (x, y) plus clamped (w, h) placing a window near the upper-center of `work`."""
    left, top, right, bottom = work
    w = max(1, min(width, right - left))
    h = max(1, min(height, bottom - top))
    x = left + max(0, (right - left - w) // 2)
    y = top + max(0, int((bottom - top - h) * 0.36))
    return x, y, w, h


def get_screen_center(
    width: int, height: int, point: tuple[int, int] | None = None
) -> tuple[int, int]:
    """Top-left position centering a window on the monitor containing `point`
    (default: the mouse cursor), so the window follows the active screen.

    `width` / `height` and the result are pywebview's logical pixels: it multiplies
    both by the DPI of the monitor Windows creates the window on (the primary one,
    whose DPI is the system DPI unless the scale changed since sign-in). The work area
    comes in whatever space the process is in (96-DPI logical while DPI unaware,
    physical once aware), so it is converted with the DPI read at the same moment. On
    a mixed-DPI setup this is only a first guess: FlitApp places the window exactly
    with `place_window_on_monitor` once it exists."""
    scale = get_system_dpi() / 96.0
    work = _monitor_work_area(_monitor_from_point(point))
    x, y, _w, _h = _centered_in_work_area(work, int(round(width * scale)), int(round(height * scale)))
    return int(round(x / scale)), int(round(y / scale))


def _mostly_visible(rect: tuple[int, int, int, int], work: tuple[int, int, int, int]) -> bool:
    """True when at least half of `rect` lies in `work` and its top strip (where the
    window is dragged from) is inside it, so the user can still see and move it."""
    left, top, right, bottom = rect
    w_left, w_top, w_right, w_bottom = work
    area = max(1, right - left) * max(1, bottom - top)
    seen_w = max(0, min(right, w_right) - max(left, w_left))
    seen_h = max(0, min(bottom, w_bottom) - max(top, w_top))
    if seen_w * seen_h * 2 < area:
        return False
    # A little above the work area is fine (a maximized frameless window may overhang).
    return w_top - 16 <= top <= w_bottom - 40


def fit_in_work_area(
    rect: tuple[int, int, int, int], work: tuple[int, int, int, int]
) -> tuple[int, int, int, int]:
    """`rect` shrunk to the work area if larger, then shifted the least to lie inside it."""
    left, top, right, bottom = rect
    w_left, w_top, w_right, w_bottom = work
    w = min(right - left, w_right - w_left)
    h = min(bottom - top, w_bottom - w_top)
    x = min(max(left, w_left), w_right - w)
    y = min(max(top, w_top), w_bottom - h)
    return x, y, x + w, y + h


def move_window_to_active_monitor(
    hwnd: int, point: tuple[int, int] | None = None, settle: bool = True, fit: bool = True
) -> bool:
    """If `hwnd` sits on a different monitor than `point` (default: mouse cursor),
    re-center it on that monitor's work area. A window already on the target monitor
    keeps its user-chosen position unless it is mostly off that monitor's work area
    (a monitor unplugged or a resolution lowered while it was hidden): it would show
    where nobody can see or drag it. One of Flit's own windows that is still mostly
    there but no longer fits (its bottom, where the composer is, past a work area that
    got smaller) is pulled inside it instead (`fit`; off for maximized / full screen,
    which the caller refits). Returns True when the window was moved.

    One of Flit's own windows (a DpiFollower) is resized for the target monitor's DPI;
    another program's window keeps its size and handles its DPI change itself, then is
    centred again at its new size (`settle`; see `_recenter_once_resized`)."""
    if not hwnd:
        return False
    try:
        target = _monitor_from_point(point)
        if not target:
            return False
        rect = wintypes.RECT()
        if not user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
            return False
        work = _monitor_work_area(target)
        current = int(user32.MonitorFromWindow(wintypes.HWND(hwnd), MONITOR_DEFAULTTONEAREST) or 0)
        now = (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
        follower = _dpi_followers.get(int(hwnd))
        if current == target and _mostly_visible(now, work):
            fitted = fit_in_work_area(now, work)
            if follower is None or not fit or fitted == now:
                return False
            x, y, right, bottom = fitted
            return bool(
                user32.SetWindowPos(
                    wintypes.HWND(hwnd), 0, x, y, right - x, bottom - y,
                    SWP_NOZORDER | SWP_NOACTIVATE,
                )
            )
        w, h = now[2] - now[0], now[3] - now[1]
        target_dpi = get_monitor_dpi(target)
        if follower is not None:
            w, h = _scaled_size(w, h, follower.size_dpi, target_dpi)
            follower.size_dpi = target_dpi  # before the move: its WM_DPICHANGED must not scale again
        x, y, w, h = _centered_in_work_area(work, w, h)
        moved = bool(
            user32.SetWindowPos(
                wintypes.HWND(hwnd), 0, int(x), int(y), int(w), int(h),
                SWP_NOZORDER | SWP_NOACTIVATE,
            )
        )
        if moved and settle and follower is None and current and get_monitor_dpi(current) != target_dpi:
            _recenter_once_resized(hwnd, work, (w, h))
        return moved
    except Exception:
        return False


# How long a moved window gets to resize itself for a new DPI before it is left as is.
DPI_SETTLE_S = 0.3


def _recenter_once_resized(hwnd: int, work: tuple[int, int, int, int], placed: tuple[int, int]) -> bool:
    """Centre another program's window again once it has resized for the DPI of the
    monitor it was moved to. A per-monitor aware program takes Windows' suggested rect
    (same top-left), and Windows rescales a DPI-unaware one, so the window had grown
    past the work area's bottom-right, or shrunk into its top-left. Waits until the size
    is the same two reads running, at most DPI_SETTLE_S; True when it was moved again."""
    deadline = time.perf_counter() + DPI_SETTLE_S
    last: tuple[int, int] | None = None
    while time.perf_counter() < deadline:
        time.sleep(0.025)
        r = get_window_rect(hwnd)
        if r is None:
            return False
        size = (r[2] - r[0], r[3] - r[1])
        if size == placed:
            continue
        if size == last:
            break
        last = size
    if last is None:
        return False
    x, y, w, h = _centered_in_work_area(work, *last)
    return bool(
        user32.SetWindowPos(
            wintypes.HWND(hwnd), 0, int(x), int(y), int(w), int(h),
            SWP_NOZORDER | SWP_NOACTIVATE,
        )
    )


Rect = tuple[int, int, int, int]


def get_window_rect(hwnd: int) -> Rect | None:
    """(left, top, right, bottom) of a window in screen pixels."""
    if not hwnd:
        return None
    rect = wintypes.RECT()
    if not user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
        return None
    return int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)


def monitor_rect_at(point: tuple[int, int]) -> Rect | None:
    """The full rect of the monitor a point is on."""
    hmon = user32.MonitorFromPoint(wintypes.POINT(*point), MONITOR_DEFAULTTONEAREST)
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if not hmon or not user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
        return None
    m = mi.rcMonitor
    return int(m.left), int(m.top), int(m.right), int(m.bottom)


def visible_window_rects(least: int = 40) -> list[Rect]:
    """Where the windows on the screen are, front first, as they look (without the wide
    invisible border GetWindowRect counts). Only their places: no title is read, and no
    window is asked anything it would have to answer."""
    out: list[Rect] = []
    if dwmapi is None:
        return out

    def _each(hwnd: int, _param: int) -> bool:
        h = wintypes.HWND(hwnd)
        if not user32.IsWindowVisible(h) or user32.IsIconic(h):
            return True
        cloaked = wintypes.DWORD(0)
        dwmapi.DwmGetWindowAttribute(h, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        # A click-through layer (a game overlay) covers the screen without being there.
        ex_style = int(user32.GetWindowLongW(h, GWL_EXSTYLE))
        if cloaked.value or ex_style & WS_EX_TRANSPARENT:
            return True
        name = ctypes.create_unicode_buffer(32)
        user32.GetClassNameW(h, name, len(name))
        if name.value in ("Progman", "WorkerW"):  # the desktop: a whole monitor instead
            return True
        r = wintypes.RECT()
        if dwmapi.DwmGetWindowAttribute(h, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(r), ctypes.sizeof(r)) != 0:
            if not user32.GetWindowRect(h, ctypes.byref(r)):
                return True
        if r.right - r.left >= least and r.bottom - r.top >= least:
            out.append((int(r.left), int(r.top), int(r.right), int(r.bottom)))
        return True

    user32.EnumWindows(_ENUM_WINDOWS_PROC(_each), 0)
    return out


def get_window_monitor_rects(hwnd: int) -> tuple[Rect, Rect] | None:
    """(full monitor rect, work area rect) of the monitor a window is mostly on."""
    if not hwnd:
        return None
    hmon = user32.MonitorFromWindow(wintypes.HWND(hwnd), MONITOR_DEFAULTTONEAREST)
    if not hmon:
        return None
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if not user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
        return None
    mon = (int(mi.rcMonitor.left), int(mi.rcMonitor.top), int(mi.rcMonitor.right), int(mi.rcMonitor.bottom))
    work = (int(mi.rcWork.left), int(mi.rcWork.top), int(mi.rcWork.right), int(mi.rcWork.bottom))
    return mon, work


def set_window_rect(hwnd: int, rect: Rect) -> bool:
    """Move/resize a window to `rect` (left, top, right, bottom) without changing
    its z-order or activating it."""
    if not hwnd:
        return False
    left, top, right, bottom = rect
    return bool(
        user32.SetWindowPos(
            wintypes.HWND(hwnd), 0, int(left), int(top), int(right - left), int(bottom - top),
            SWP_NOZORDER | SWP_NOACTIVATE,
        )
    )


DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
PROCESS_PER_MONITOR_DPI_AWARE = 2
WM_DPICHANGED = 0x02E0
WM_NCDESTROY = 0x0082


def enable_per_monitor_dpi() -> str:
    """Make Flit Per-Monitor V2 DPI aware. Call before the process creates any window
    (pywebview's own SetProcessDPIAware() then fails and changes nothing). Each window
    is then drawn at the DPI of the monitor it is on; system DPI awareness let Windows
    stretch it, blurred, on a monitor whose scale differs from the one at sign-in, and
    on every monitor after the scale was changed without signing out. Coordinates are
    physical pixels everywhere. Returns the awareness reached."""
    try:
        if hasattr(user32, "SetProcessDpiAwarenessContext") and user32.SetProcessDpiAwarenessContext(
            DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        ):
            return "per-monitor-v2"
        # Windows 8.1 / 10 before 1703: per-monitor v1 (Flit's windows have no frame to scale).
        if _shcore is not None and hasattr(_shcore, "SetProcessDpiAwareness"):
            if _shcore.SetProcessDpiAwareness(PROCESS_PER_MONITOR_DPI_AWARE) == 0:
                return "per-monitor"
    except Exception:
        log.exception("setting DPI awareness failed")
    return "unchanged"


class DpiFollower:
    """Keeps one of Flit's own windows at the same logical size when its DPI changes:
    dragged onto a monitor with another scale, or the scale changed. Windows sends a
    Per-Monitor V2 window WM_DPICHANGED with a suggested rect, and nothing else resizes
    it: WinForms on .NET Framework ignores the message (measured).

    `size_dpi` is the DPI the window's current size was made for. Code that sizes the
    window for a DPI itself (`place_window_on_monitor`, `move_window_to_active_monitor`)
    sets it first, so the WM_DPICHANGED its move causes does not scale it a second time.
    `install()` must run on the window's thread (comctl32 subclassing is per thread)."""

    _SUBCLASS_ID = 0xF117

    def __init__(self, hwnd: int, on_changed: Callable[[int, int], None] | None = None) -> None:
        self.hwnd = int(hwnd)
        self.size_dpi = get_window_dpi(self.hwnd)
        self.changes = 0
        self._on_changed = on_changed
        self._proc = SUBCLASSPROC(self._wndproc)  # kept alive as long as the window

    def install(self) -> bool:
        if _comctl32 is None or not self.hwnd:
            return False
        if not _comctl32.SetWindowSubclass(wintypes.HWND(self.hwnd), self._proc, self._SUBCLASS_ID, 0):
            return False
        _dpi_followers[self.hwnd] = self
        return True

    def _wndproc(self, hwnd: Any, msg: int, wparam: int, lparam: int, _id: int, _ref: int) -> int:
        if msg == WM_DPICHANGED:
            try:
                rc = ctypes.cast(lparam, ctypes.POINTER(wintypes.RECT)).contents
                self.dpi_changed(int(wparam) & 0xFFFF, (int(rc.left), int(rc.top), int(rc.right), int(rc.bottom)))
                return 0
            except Exception:
                log.exception("WM_DPICHANGED handling failed")
        elif msg == WM_NCDESTROY:
            _dpi_followers.pop(self.hwnd, None)
            try:
                _comctl32.RemoveWindowSubclass(hwnd, self._proc, self._SUBCLASS_ID)
            except Exception:
                pass
        return int(_comctl32.DefSubclassProc(hwnd, msg, wparam, lparam))

    def dpi_changed(self, new_dpi: int, suggested: Rect) -> None:
        """The window now has `new_dpi`; `suggested` is Windows' rect for it at that DPI."""
        self.changes += 1
        old_dpi = self.size_dpi
        if new_dpi > 0 and new_dpi != old_dpi:
            self.size_dpi = new_dpi
            left, top, right, bottom = suggested
            user32.SetWindowPos(
                wintypes.HWND(self.hwnd), 0, left, top, right - left, bottom - top,
                SWP_NOZORDER | SWP_NOACTIVATE,
            )
        if self._on_changed is not None:
            self._on_changed(old_dpi, new_dpi)


_dpi_followers: dict[int, DpiFollower] = {}


def _scaled_size(w: int, h: int, from_dpi: int, to_dpi: int) -> tuple[int, int]:
    if from_dpi <= 0 or to_dpi <= 0 or from_dpi == to_dpi:
        return w, h
    return max(1, int(round(w * to_dpi / from_dpi))), max(1, int(round(h * to_dpi / from_dpi)))


def place_window_on_monitor(
    hwnd: int, logical_width: int, logical_height: int, point: tuple[int, int] | None = None
) -> bool:
    """Size a window for the DPI of the monitor containing `point` (default: the mouse
    cursor) and put it at that work area's upper centre. pywebview places the new
    window by multiplying logical pixels by the DPI of wherever Windows created it,
    which is another monitor's DPI on a mixed setup, so Flit places it once itself."""
    if not hwnd:
        return False
    try:
        target = _monitor_from_point(point)
        dpi = get_monitor_dpi(target)
        w, h = _scaled_size(int(logical_width), int(logical_height), 96, dpi)
        x, y, w, h = _centered_in_work_area(_monitor_work_area(target), w, h)
        follower = _dpi_followers.get(int(hwnd))
        if follower is not None:
            follower.size_dpi = dpi
        return bool(
            user32.SetWindowPos(wintypes.HWND(hwnd), 0, x, y, w, h, SWP_NOZORDER | SWP_NOACTIVATE)
        )
    except Exception:
        return False


def sync_window_dpi(hwnd: int) -> bool:
    """Rescale a followed window whose size was made for another DPI than it has now
    (the scale changed while it was hidden and no WM_DPICHANGED reached it), around its
    centre and inside its monitor's work area. True when it was resized."""
    follower = _dpi_followers.get(int(hwnd)) if hwnd else None
    if follower is None:
        return False
    dpi = get_window_dpi(hwnd)
    if dpi == follower.size_dpi:
        return False
    rect = get_window_rect(hwnd)
    if rect is None:
        return False
    left, top, right, bottom = rect
    w, h = _scaled_size(right - left, bottom - top, follower.size_dpi, dpi)
    follower.size_dpi = dpi
    w_left, w_top, w_right, w_bottom = _monitor_work_area(
        int(user32.MonitorFromWindow(wintypes.HWND(hwnd), MONITOR_DEFAULTTONEAREST) or 0)
    )
    w, h = min(w, w_right - w_left), min(h, w_bottom - w_top)
    x = max(w_left, min((left + right - w) // 2, w_right - w))
    y = max(w_top, min((top + bottom - h) // 2, w_bottom - h))
    return bool(user32.SetWindowPos(wintypes.HWND(hwnd), 0, x, y, w, h, SWP_NOZORDER | SWP_NOACTIVATE))


def get_window_dpi(hwnd: int) -> int:
    if hwnd and hasattr(user32, "GetDpiForWindow"):
        try:
            dpi = int(user32.GetDpiForWindow(wintypes.HWND(hwnd)))
            if dpi > 0:
                return dpi
        except Exception:
            pass
    return 96


def get_system_dpi() -> int:
    """The system DPI (the primary monitor's at sign-in); 96 while the process is still
    DPI unaware (coordinates are then 96-DPI logical)."""
    if hasattr(user32, "GetDpiForSystem"):
        try:
            dpi = int(user32.GetDpiForSystem())
            if dpi > 0:
                return dpi
        except Exception:
            pass
    return 96


def get_monitor_dpi(hmon: int) -> int:
    """The DPI Flit's own windows are drawn at on monitor `hmon`. Windows answers for
    the calling process: the monitor's own DPI under per-monitor awareness (Flit's,
    see enable_per_monitor_dpi), the system DPI under system awareness. Never the DPI
    of another program's window: a DPI-unaware program reports 96 on a 150% screen,
    which drew the toolbar at two thirds of its size."""
    if hmon and _shcore is not None:
        try:
            dx, dy = wintypes.UINT(0), wintypes.UINT(0)
            if _shcore.GetDpiForMonitor(wintypes.HMONITOR(hmon), 0, ctypes.byref(dx), ctypes.byref(dy)) == 0:
                if dx.value > 0:
                    return int(dx.value)
        except Exception:
            pass
    return get_system_dpi()


def _taskbar_rects() -> list[tuple[int, int, int, int]]:
    """Window rects of the taskbars: the primary one and one per other monitor."""
    rects = []
    for cls in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
        h = None
        for _ in range(16):
            h = user32.FindWindowExW(None, h, cls, None)
            if not h:
                break
            r = get_window_rect(int(h))
            if r:
                rects.append(r)
    return rects


# What a hidden auto-hide taskbar leaves on its monitor (Windows keeps 2 px), with slack.
_HIDDEN_SLIVER = 4


def clear_autohide_taskbars(
    mon: tuple[int, int, int, int],
    work: tuple[int, int, int, int],
    bars: list[tuple[int, int, int, int]] | None = None,
) -> tuple[int, int, int, int]:
    """The work area minus an auto-hide taskbar on one of the monitor's edges.

    An auto-hide taskbar reserves no work area, so a toolbar placed against that edge
    was covered when the taskbar slid in. A taskbar lying along an edge (hidden: almost
    all of it past the edge; shown: inside it) whose edge the work area does not already
    stop short of is taken off that edge, by its thickness. At least a pixel of it must
    be on this monitor, so the taskbar of the screen below (along its top edge) does not
    count for the screen above; and it must be either all inside the monitor (shown) or
    all but a sliver past the edge (hidden), so the hidden taskbar of the screen above,
    whose 2 px sit on that screen and the rest reaches into this one, does not count
    either. Read from window rects only:
    no message to Explorer, which could hang the hotkey path if Explorer did."""
    m_left, m_top, m_right, m_bottom = mon
    left, top, right, bottom = work
    for b_left, b_top, b_right, b_bottom in _taskbar_rects() if bars is None else bars:
        bw, bh = b_right - b_left, b_bottom - b_top
        if bw <= 0 or bh <= 0:
            continue
        if bw >= bh:  # along the top or bottom edge
            overlap = min(b_right, m_right) - max(b_left, m_left)
            if overlap * 2 < m_right - m_left:
                continue
            thick = min(bh, (m_bottom - m_top) // 4)
            if (
                bottom >= m_bottom
                and m_bottom - thick - 2 <= b_top < m_bottom
                and (b_bottom <= m_bottom or b_top >= m_bottom - _HIDDEN_SLIVER)
            ):
                bottom = m_bottom - thick
            elif (
                top <= m_top
                and m_top < b_bottom <= m_top + thick + 2
                and (b_top >= m_top or b_bottom <= m_top + _HIDDEN_SLIVER)
            ):
                top = m_top + thick
        else:  # along the left or right edge
            overlap = min(b_bottom, m_bottom) - max(b_top, m_top)
            if overlap * 2 < m_bottom - m_top:
                continue
            thick = min(bw, (m_right - m_left) // 4)
            if (
                right >= m_right
                and m_right - thick - 2 <= b_left < m_right
                and (b_right <= m_right or b_left >= m_right - _HIDDEN_SLIVER)
            ):
                right = m_right - thick
            elif (
                left <= m_left
                and m_left < b_right <= m_left + thick + 2
                and (b_left >= m_left or b_right <= m_left + _HIDDEN_SLIVER)
            ):
                left = m_left + thick
    return left, top, right, bottom


def caret_scale(hwnd: int) -> float:
    """Physical pixels per client pixel of another program's window: its monitor's DPI
    over the DPI it draws at (96 for a DPI-unaware program, the system DPI for a
    system-aware one; the same as the monitor's for a per-monitor aware one)."""
    own = get_window_dpi(hwnd)
    mon = get_monitor_dpi(int(user32.MonitorFromWindow(wintypes.HWND(hwnd), MONITOR_DEFAULTTONEAREST) or 0))
    return mon / own if own > 0 and mon > 0 else 1.0


def _intersect(a: Rect, b: Rect) -> Rect | None:
    """The part two rects share; None when they do not meet."""
    left, top, right, bottom = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    return (left, top, right, bottom) if right >= left and bottom > top else None


def _anchor_in_window(hwnd: int, win: Rect, cursor: tuple[int, int]) -> tuple[int, int, int] | None:
    """(x, top, bottom) for a selection nobody can locate while the cursor is not over its
    window (text selected with the keyboard, the mouse left on another screen): the upper
    part of what the window shows on its own monitor. None: the cursor is over it."""
    if win[0] <= cursor[0] < win[2] and win[1] <= cursor[1] < win[3]:
        return None
    hmon = int(user32.MonitorFromWindow(wintypes.HWND(hwnd), MONITOR_DEFAULTTONEAREST) or 0)
    seen = _intersect(win, _monitor_work_area(hmon)) if hmon else None
    if seen is None or seen[2] - seen[0] < 40:  # minimized, or off every screen
        return None
    top = seen[1] + (seen[3] - seen[1]) // 3
    return (seen[0] + seen[2]) // 2, top, top + 1


def get_selection_anchor(
    fg_hwnd: int = 0,
    text_rect: tuple[int, int, int, int] | None = None,
) -> dict[str, int]:
    """Locate the best screen anchor point near the active text box / caret / cursor,
    along with the monitor work area and DPI for placing a floating tooltip toolbar.

    `text_rect` (left, top, right, bottom) is an optional UI Automation rect of the
    selection / caret (see `probe_focused_text`). It is used when the app has no real
    Win32 caret (Chromium, Electron, Qt, WPF), so the toolbar lands next to the text
    instead of the mouse cursor. The result's "caret" key is 1 when a Win32 caret or
    `text_rect` was used."""
    cur_pt = wintypes.POINT(0, 0)
    user32.GetCursorPos(ctypes.byref(cur_pt))
    anchor_x = int(cur_pt.x)
    anchor_top = int(cur_pt.y) - 10
    anchor_bottom = int(cur_pt.y) + 16
    used_caret = False
    moved_anchor = False  # the anchor is a caret / text box, not the cursor

    if fg_hwnd and user32.IsWindow(wintypes.HWND(fg_hwnd)):
        try:
            win_rect = wintypes.RECT()
            has_win_rect = bool(user32.GetWindowRect(wintypes.HWND(fg_hwnd), ctypes.byref(win_rect)))
            fg_tid = int(user32.GetWindowThreadProcessId(wintypes.HWND(fg_hwnd), None) or 0)
            if fg_tid:
                gti = GUITHREADINFO()
                gti.cbSize = ctypes.sizeof(GUITHREADINFO)
                if user32.GetGUIThreadInfo(fg_tid, ctypes.byref(gti)):
                    # 1. Prefer true Win32 caret rect when non-zero (Notepad, Office, WinForms, etc.)
                    rc = gti.rcCaret
                    if gti.hwndCaret and (rc.right > rc.left or rc.bottom > rc.top):
                        # rcCaret is in the caret window's own client pixels: logical for
                        # a DPI-unaware or system-aware program on a monitor of another
                        # scale. ClientToScreen maps the client origin to physical pixels
                        # but adds the offset as is (measured: 122 px short at 150%), so
                        # the offset is scaled here.
                        origin = wintypes.POINT(0, 0)
                        if user32.ClientToScreen(gti.hwndCaret, ctypes.byref(origin)):
                            k = caret_scale(int(gti.hwndCaret))
                            p1 = wintypes.POINT(origin.x + round(rc.left * k), origin.y + round(rc.top * k))
                            p2 = wintypes.POINT(origin.x + round(rc.right * k), origin.y + round(rc.bottom * k))
                            in_win = (
                                not has_win_rect
                                or (
                                    win_rect.left - 20 <= p1.x <= win_rect.right + 20
                                    and win_rect.top - 20 <= p1.y <= win_rect.bottom + 20
                                )
                            )
                            if in_win:
                                anchor_x = int((p1.x + p2.x) // 2)
                                anchor_top = int(min(p1.y, p2.y))
                                anchor_bottom = int(max(p1.y, p2.y))
                                used_caret = True

                    # 2. If caret is virtualized (Chrome/Electron/VS Code) and a smaller focused
                    #    edit control exists while the cursor is far away (e.g. keyboard Ctrl+A),
                    #    anchor near the top-center of that focused control.
                    if not used_caret and gti.hwndFocus and gti.hwndFocus != fg_hwnd:
                        focus_rect = wintypes.RECT()
                        if user32.GetWindowRect(gti.hwndFocus, ctypes.byref(focus_rect)):
                            fw = focus_rect.right - focus_rect.left
                            fh = focus_rect.bottom - focus_rect.top
                            win_w = max(1, (win_rect.right - win_rect.left) if has_win_rect else 1920)
                            win_h = max(1, (win_rect.bottom - win_rect.top) if has_win_rect else 1080)
                            is_discrete_box = 40 <= fw < int(win_w * 0.85) and 16 <= fh < int(win_h * 0.75)
                            cursor_inside = (
                                focus_rect.left - 30 <= cur_pt.x <= focus_rect.right + 30
                                and focus_rect.top - 30 <= cur_pt.y <= focus_rect.bottom + 30
                            )
                            if is_discrete_box and not cursor_inside:
                                anchor_x = int((focus_rect.left + focus_rect.right) // 2)
                                anchor_top = int(focus_rect.top)
                                anchor_bottom = int(focus_rect.bottom)
                                moved_anchor = True

            # 3. UI Automation selection / caret rect (virtualized-caret apps).
            if not used_caret and text_rect:
                l, t, r, b = (int(v) for v in text_rect)
                if has_win_rect:
                    # Only what shows of it: a selection scrolled past the window's edges
                    # (select all in a long page) used to be dropped for the cursor, which
                    # may be on another screen.
                    seen = _intersect(
                        (l, t, r, b),
                        (win_rect.left - 20, win_rect.top - 20, win_rect.right + 20, win_rect.bottom + 20),
                    )
                    l, t, r, b = seen or (0, 0, -1, 0)
                if r >= l and b > t:
                    anchor_x = int((l + r) // 2)
                    anchor_top = t
                    anchor_bottom = b
                    used_caret = True

            # 4. Nothing located it and the cursor is elsewhere: the window itself.
            if not used_caret and not moved_anchor and has_win_rect:
                spot = _anchor_in_window(
                    fg_hwnd,
                    (win_rect.left, win_rect.top, win_rect.right, win_rect.bottom),
                    (int(cur_pt.x), int(cur_pt.y)),
                )
                if spot:
                    anchor_x, anchor_top, anchor_bottom = spot
                    moved_anchor = True
        except Exception:
            pass

    # The point the anchor stands for: the middle of a caret / text box,
    # else the cursor itself. `anchor_top` is 10 px above the cursor, which picked the
    # monitor above when the cursor was near the top of a lower one (stacked screens).
    if used_caret or moved_anchor:
        pt = wintypes.POINT(anchor_x, (anchor_top + anchor_bottom) // 2)
    else:
        pt = wintypes.POINT(int(cur_pt.x), int(cur_pt.y))
    return _anchor_dict(anchor_x, anchor_top, anchor_bottom, pt, used_caret)


def region_anchor(
    rect: tuple[int, int, int, int], spot: tuple[int, int, int, int] | None = None, above: bool = False
) -> dict[str, int]:
    """The anchor for a part of the screen (left, top, right, bottom): the toolbar goes
    above or below it, on the monitor its middle is on; with a `spot`, exactly where that
    card stood (`above`: its bottom edge stays, else its top)."""
    left, top, right, bottom = rect
    pt = wintypes.POINT((left + right) // 2, (top + bottom) // 2)
    anchor = _anchor_dict(int(pt.x), top, bottom, pt, True)
    if spot is not None:
        anchor.update(spotX=(spot[0] + spot[2]) // 2, spotY=spot[3] if above else spot[1], spotAbove=int(above))
    return anchor


def _anchor_dict(
    anchor_x: int, anchor_top: int, anchor_bottom: int, pt: wintypes.POINT, used_caret: bool
) -> dict[str, int]:
    """An anchor with the work area and DPI of the monitor `pt` is on."""
    work_left = 0
    work_top = 0
    work_right = int(user32.GetSystemMetrics(0))
    work_bottom = int(user32.GetSystemMetrics(1))
    hmon = user32.MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST)
    if hmon:
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            mon = (int(mi.rcMonitor.left), int(mi.rcMonitor.top), int(mi.rcMonitor.right), int(mi.rcMonitor.bottom))
            work = (int(mi.rcWork.left), int(mi.rcWork.top), int(mi.rcWork.right), int(mi.rcWork.bottom))
            work_left, work_top, work_right, work_bottom = clear_autohide_taskbars(mon, work)

    dpi = get_monitor_dpi(int(hmon or 0))
    return {
        "x": anchor_x,
        "top": anchor_top,
        "bottom": anchor_bottom,
        "workLeft": work_left,
        "workTop": work_top,
        "workRight": work_right,
        "workBottom": work_bottom,
        "dpi": dpi,
        "caret": 1 if used_caret else 0,
        # The point the monitor was chosen by: the main window opened from this
        # selection goes to the same monitor as the toolbar.
        "monX": int(pt.x),
        "monY": int(pt.y),
    }


def has_win32_caret(fg_hwnd: int) -> bool:
    """True when the window's GUI thread owns a real Win32 caret (Notepad, Office,
    WinForms/WPF edits) — a strong hint that keyboard focus sits in editable text."""
    if not fg_hwnd or not user32.IsWindow(wintypes.HWND(fg_hwnd)):
        return False
    try:
        fg_tid = int(user32.GetWindowThreadProcessId(wintypes.HWND(fg_hwnd), None) or 0)
        if not fg_tid:
            return False
        gti = GUITHREADINFO()
        gti.cbSize = ctypes.sizeof(GUITHREADINFO)
        if not user32.GetGUIThreadInfo(fg_tid, ctypes.byref(gti)):
            return False
        rc = gti.rcCaret
        return bool(gti.hwndCaret) and (rc.right > rc.left or rc.bottom > rc.top)
    except Exception:
        return False


def _uia_rect_tuple(rect: object) -> tuple[int, int, int, int] | None:
    try:
        x, y, w, h = float(rect.X), float(rect.Y), float(rect.Width), float(rect.Height)  # type: ignore[attr-defined]
    except Exception:
        return None
    if not all(math.isfinite(v) for v in (x, y, w, h)) or w < 0 or h <= 0:
        return None
    return (int(round(x)), int(round(y)), int(round(x + w)), int(round(y + h)))


def _union_rects(rects: list[tuple[int, int, int, int]]) -> tuple[int, int, int, int] | None:
    if not rects:
        return None
    # Anchor to the first line of a multi-line selection horizontally, but keep the
    # full vertical span so the toolbar never covers the selected text.
    first = rects[0]
    top = min(r[1] for r in rects)
    bottom = max(r[3] for r in rects)
    if len(rects) == 1:
        return (first[0], top, first[2], bottom)
    left = min(r[0] for r in rects)
    right = max(r[2] for r in rects)
    return (left, top, right, bottom)


# PropertyInfo of AutomationElement.FocusedElement, read through GetValue (see below).
_uia_focused_prop: object | None = None


def _uia_focus_probe() -> tuple[str, tuple[int, int, int, int] | None]:
    # Everything that crosses into the target app is a .NET *method* call: pythonnet
    # keeps the GIL for the whole of a property get (measured: a 200 ms property held
    # another thread for 192 ms, the same through PropertyInfo.GetValue for 6 ms), and
    # `FocusedElement` or `.Current.X` on a slow app (a large web page builds its
    # accessibility tree on the first query) froze every Python thread: the Ctrl+C
    # capture waited for the probe instead of running beside it, and the probe's own
    # timeout could not fire.
    global _uia_focused_prop
    import clr  # type: ignore

    clr.AddReference("UIAutomationClient, Version=4.0.0.0, Culture=neutral, PublicKeyToken=31bf3856ad364e35")
    clr.AddReference("UIAutomationTypes, Version=4.0.0.0, Culture=neutral, PublicKeyToken=31bf3856ad364e35")
    from System.Windows.Automation import (  # type: ignore
        AutomationElement,
        ControlType,
        TextPattern,
        ValuePattern,
    )
    from System.Windows.Automation.Text import TextUnit  # type: ignore

    if _uia_focused_prop is None:
        _uia_focused_prop = clr.GetClrType(AutomationElement).GetProperty("FocusedElement")
    el = _uia_focused_prop.GetValue(None, None)  # type: ignore[attr-defined]
    if el is None:
        return "unknown", None

    editable = False
    has_value, vp = el.TryGetCurrentPattern(ValuePattern.Pattern, None)
    if has_value and vp is not None:
        editable = not bool(el.GetCurrentPropertyValue(ValuePattern.IsReadOnlyProperty))
    elif el.GetCurrentPropertyValue(AutomationElement.ControlTypeProperty) == ControlType.Edit:
        editable = True

    selected = ""
    rect: tuple[int, int, int, int] | None = None
    has_text, tp = el.TryGetCurrentPattern(TextPattern.Pattern, None)
    text_ok = False
    if has_text and tp is not None:
        try:
            ranges = tp.GetSelection()
            text_ok = True
            if ranges:
                # Only need to know whether anything non-whitespace is selected; bounded read
                # avoids copying megabytes of text over cross-process COM IPC.
                selected = "".join(str(r.GetText(64) or "") for r in ranges)
                line_rects: list[tuple[int, int, int, int]] = []
                for r in ranges:
                    for br in r.GetBoundingRectangles() or []:
                        t = _uia_rect_tuple(br)
                        if t:
                            line_rects.append(t)
                rect = _union_rects(line_rects)
                if rect is None and editable:
                    # Degenerate range = bare caret: widen to one character for a rect.
                    probe = ranges[0].Clone()
                    probe.ExpandToEnclosingUnit(TextUnit.Character)
                    caret_rects = [t for t in (_uia_rect_tuple(br) for br in probe.GetBoundingRectangles() or []) if t]
                    if caret_rects:
                        c = caret_rects[0]
                        rect = (c[0], c[1], c[0] + 1, c[3])
        except Exception:
            text_ok = False

    if rect is None and editable:
        # No text geometry: fall back to the focused box itself when it is a
        # reasonably small control (not a whole document / web view).
        box = _uia_rect_tuple(el.GetCurrentPropertyValue(AutomationElement.BoundingRectangleProperty))
        # 240 px at 100%; get_monitor_dpi: the box is in physical pixels.
        if box and (box[3] - box[1]) <= 240 * get_monitor_dpi(_monitor_from_point((box[0], box[1]))) / 96:
            rect = box

    if not editable:
        state = "readonly"
    elif text_ok:
        state = "editable" if selected.strip() else "edit-no-selection"
    else:
        state = "editable"
    if state == "readonly" and not selected.strip():
        rect = None
    return state, rect


def probe_focused_text(timeout_s: float = 0.6) -> dict[str, object]:
    """Single UI Automation pass over the focused element, bounded by `timeout_s`.
    Returns {"state": ..., "rect": (l, t, r, b) | None}, where rect is the screen rect
    of the selection (or the caret / focused edit box) for anchoring the floating
    toolbar, and state classifies where the selection lives:
    - "editable": focus is an editable text control that holds the selection
    - "edit-no-selection": focus is editable but holds no selection (selection is elsewhere,
      e.g. a chat bubble while the input box keeps keyboard focus)
    - "readonly": focus is read-only content (web page text, document viewer, label)
    - "unknown": UIA unavailable or timed out
    Must run before anything steals focus (e.g. the floating tooltip)."""
    result: dict[str, object] = {"state": "unknown", "rect": None}

    def _probe() -> None:
        try:
            state, rect = _uia_focus_probe()
            result["state"] = state
            result["rect"] = rect
        except Exception as exc:
            log.debug("UIA focus probe failed: %s", exc)

    t = threading.Thread(target=_probe, daemon=True, name="UiaFocusProbe")
    t.start()
    t.join(timeout_s)
    return dict(result)


def resize_window_centered(
    hwnd: int,
    logical_width: int,
    logical_height: int,
    min_logical_width: int = 500,
    min_logical_height: int = 420,
) -> bool:
    """Resize a Win32 window around its current center using per-monitor DPI,
    clamped within the current monitor's work area."""
    if not hwnd:
        return False
    try:
        rect = wintypes.RECT()
        if not user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
            return False

        dpi = get_window_dpi(hwnd)
        dpi_scale = dpi / 96.0
        min_w = max(100, int(round(min_logical_width * dpi_scale)))
        min_h = max(100, int(round(min_logical_height * dpi_scale)))
        target_w = max(min_w, int(round(logical_width * dpi_scale)))
        target_h = max(min_h, int(round(logical_height * dpi_scale)))

        cx = (rect.left + rect.right) // 2
        cy = (rect.top + rect.bottom) // 2

        hmon = user32.MonitorFromWindow(wintypes.HWND(hwnd), MONITOR_DEFAULTTONEAREST)
        work_left = 0
        work_top = 0
        work_right = int(user32.GetSystemMetrics(0))
        work_bottom = int(user32.GetSystemMetrics(1))
        if hmon:
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                work_left = int(mi.rcWork.left)
                work_top = int(mi.rcWork.top)
                work_right = int(mi.rcWork.right)
                work_bottom = int(mi.rcWork.bottom)

        work_w = max(min_w, work_right - work_left)
        work_h = max(min_h, work_bottom - work_top)
        target_w = min(target_w, work_w)
        target_h = min(target_h, work_h)

        new_x = cx - target_w // 2
        new_y = cy - target_h // 2
        new_x = max(work_left, min(new_x, work_right - target_w))
        new_y = max(work_top, min(new_y, work_bottom - target_h))

        follower = _dpi_followers.get(int(hwnd))
        if follower is not None:
            follower.size_dpi = dpi

        return bool(
            user32.SetWindowPos(
                wintypes.HWND(hwnd),
                0,
                int(new_x),
                int(new_y),
                int(target_w),
                int(target_h),
                SWP_NOZORDER | SWP_NOACTIVATE,
            )
        )
    except Exception:
        return False


def _primary_mouse_vk() -> int:
    """Physical primary mouse button VK (respects Windows left-handed button swap)."""
    return VK_RBUTTON if user32.GetSystemMetrics(SM_SWAPBUTTON) else VK_LBUTTON


def interactive_resize_window(
    hwnd: int,
    edge: str,
    min_logical_width: int = 520,
    min_logical_height: int = 380,
) -> tuple[int, int] | None:
    """Smooth Win32 8-direction drag-resize loop for frameless windows.

    Tracks physical screen cursor while the primary mouse button is held, clamping strictly to
    (min_logical_width, min_logical_height) scaled by per-monitor DPI so the
    opposite anchor edge never drifts. Returns final (logical_w, logical_h) or None.
    """
    valid_edges = {"n", "s", "e", "w", "ne", "nw", "se", "sw"}
    if not hwnd or edge not in valid_edges:
        return None
    start_rect = get_window_rect(hwnd)
    start_pt = get_cursor_point()
    if not start_rect or not start_pt:
        return None

    l0, t0, r0, b0 = start_rect
    sx, sy = start_pt
    dpi_scale = get_window_dpi(hwnd) / 96.0

    # Clamp minimum size to current monitor work area so a small screen never locks up.
    rects = get_window_monitor_rects(hwnd)
    work_top = -10000
    work_w = 10000
    work_h = 10000
    if rects:
        _mon, (wl, wt, wr, wb) = rects
        work_top = wt
        work_w = max(320, wr - wl)
        work_h = max(260, wb - wt)

    min_w = min(work_w, max(240, int(round(min_logical_width * dpi_scale))))
    min_h = min(work_h, max(220, int(round(min_logical_height * dpi_scale))))

    has_w = "w" in edge
    has_e = "e" in edge
    has_n = "n" in edge
    has_s = "s" in edge

    primary_vk = _primary_mouse_vk()
    last_rect = start_rect
    deadline = time.monotonic() + 60.0

    while time.monotonic() < deadline:
        if not user32.IsWindow(wintypes.HWND(hwnd)):
            break
        if not (user32.GetAsyncKeyState(primary_vk) & 0x8000):
            break
        pt = get_cursor_point()
        if pt:
            dx = pt[0] - sx
            dy = pt[1] - sy
            nl, nt, nr, nb = l0, t0, r0, b0
            if has_e:
                nr = max(l0 + min_w, r0 + dx)
            if has_w:
                nl = min(r0 - min_w, l0 + dx)
            if has_s:
                nb = max(t0 + min_h, b0 + dy)
            if has_n:
                nt = max(work_top, min(b0 - min_h, t0 + dy))

            next_rect = (nl, nt, nr, nb)
            if next_rect != last_rect:
                user32.SetWindowPos(
                    wintypes.HWND(hwnd),
                    0,
                    int(nl),
                    int(nt),
                    int(nr - nl),
                    int(nb - nt),
                    SWP_NOZORDER | SWP_NOACTIVATE,
                )
                last_rect = next_rect
        time.sleep(0.008)

    final_rect = get_window_rect(hwnd) or last_rect
    fl, ft, fr, fb = final_rect
    final_dpi = get_window_dpi(hwnd) / 96.0
    logical_w = max(min_logical_width, int(round((fr - fl) / final_dpi)))
    logical_h = max(min_logical_height, int(round((fb - ft) / final_dpi)))
    return logical_w, logical_h


def set_app_user_model_id(app_id: str = APP_USER_MODEL_ID) -> None:
    if shell32 is None:
        return
    try:
        shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:
        pass


# Icon handles per .ico path. Loaded once: this runs on every show_window, and fresh
# LoadImageW handles each time would leak until the 10k USER-object limit.
_icon_cache: dict[str, tuple[int | None, int | None]] = {}


SM_CXICON = 11
SM_CXSMICON = 49


def load_icon(ico_path: str, small: bool) -> int | None:
    """A new HICON from `ico_path` at the system's icon size for this DPI (small: 16 px at
    100%, 20 at 125%, 24 at 150%), so Windows uses the frame drawn for that size instead
    of scaling another one. Big icons are at least 48 px for the taskbar. The caller owns
    the handle."""
    metric = int(user32.GetSystemMetrics(SM_CXSMICON if small else SM_CXICON) or 0)
    size = (metric or 16) if small else max(48, metric)
    return user32.LoadImageW(None, ico_path, IMAGE_ICON, size, size, LR_LOADFROMFILE) or user32.LoadImageW(
        None, ico_path, IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE
    ) or None


def set_window_icon(hwnd: int, ico_path: str) -> None:
    if not hwnd or not ico_path:
        return
    try:
        if ico_path not in _icon_cache:
            _icon_cache[ico_path] = (load_icon(ico_path, True), load_icon(ico_path, False))
        h_small, h_big = _icon_cache[ico_path]
        if h_small:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, h_small)
        if h_big:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, h_big)
    except Exception:
        pass


def set_window_topmost(hwnd: int, always_on_top: bool) -> None:
    """Thread-safe Win32 TopMost toggle (avoids pywebview WinForms cross-thread TopMost deadlock)."""
    if not hwnd:
        return
    try:
        z_order = HWND_TOPMOST if always_on_top else HWND_NOTOPMOST
        user32.SetWindowPos(
            hwnd, z_order, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
        )
    except Exception:
        pass


def apply_window_chrome(hwnd: int, dark: bool = True) -> None:
    if not hwnd or _dwm is None:
        return
    try:
        corner = ctypes.c_int(DWMWCP_ROUND)
        _dwm.DwmSetWindowAttribute(
            hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(corner), ctypes.sizeof(corner)
        )
        dark_val = ctypes.c_int(1 if dark else 0)
        _dwm.DwmSetWindowAttribute(
            hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(dark_val), ctypes.sizeof(dark_val)
        )
        border_color = ctypes.c_uint(0x002C2A2A if dark else 0x00DEDCE0)
        _dwm.DwmSetWindowAttribute(
            hwnd, DWMWA_BORDER_COLOR, ctypes.byref(border_color), ctypes.sizeof(border_color)
        )
    except Exception:
        pass


def glass_supported(build: int | None = None) -> bool:
    """Whether DWM offers the acrylic system backdrop (Windows 11 22H2 and later)."""
    if build is None:
        try:
            build = sys.getwindowsversion().build
        except AttributeError:  # not Windows
            return False
    return build >= GLASS_MIN_BUILD


def set_glass_backdrop(hwnd: int, on: bool) -> bool:
    """On: acrylic behind the whole client area, showing wherever the window paints black.
    Off: pywebview's own 1 px frame margins (they keep the drop shadow) and no backdrop.
    True when DWM accepted both calls. The caller swaps the form and WebView2 background
    colours on the UI thread; the backdrop itself only shows while the window is active
    (an inactive one gets a flat fallback colour from Windows)."""
    if not hwnd or _dwm is None:
        return False
    edge = -1 if on else 1
    margins = _MARGINS(edge, edge, edge, edge)
    kind = ctypes.c_int(DWMSBT_TRANSIENTWINDOW if on else DWMSBT_AUTO)
    try:
        extended = _dwm.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(margins))
        backdrop = _dwm.DwmSetWindowAttribute(
            hwnd, DWMWA_SYSTEMBACKDROP_TYPE, ctypes.byref(kind), ctypes.sizeof(kind)
        )
    except OSError:
        return False
    return extended == 0 and backdrop == 0


def copy_to_clipboard(text: str, private: bool = False) -> bool:
    """Whether the text is on the clipboard now."""
    if set_clipboard_text(text, private=private):
        return True
    if private:
        return False  # clip.exe cannot mark the entry private: leave the clipboard as it is
    try:
        done = subprocess.run(
            ["clip"],
            input=text.encode("utf-16", errors="surrogatepass"),
            creationflags=subprocess.CREATE_NO_WINDOW,
            check=False,
            timeout=3,
        )
        return done.returncode == 0
    except Exception:
        return False


def _startup_dir() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def _startup_vbs_path() -> Path:
    return _startup_dir() / STARTUP_SCRIPT


def get_startup_enabled() -> bool:
    return _startup_vbs_path().exists()


def set_startup_enabled(enabled: bool, pythonw_path: Path, app_path: Path) -> bool:
    vbs = _startup_vbs_path()
    try:
        if enabled:
            vbs.parent.mkdir(parents=True, exist_ok=True)
            py_esc = str(pythonw_path).replace('"', '""')
            app_esc = str(app_path).replace('"', '""')
            cwd_esc = str(app_path.parent).replace('"', '""')
            script = (
                'Set WshShell = CreateObject("WScript.Shell")\n'
                f'WshShell.CurrentDirectory = "{cwd_esc}"\n'
                f'WshShell.Run """{py_esc}"" ""{app_esc}""", 0, False\n'
            )
            # UTF-16 with BOM: Windows Script Host reads BOM-less files as ANSI, which
            # breaks non-ASCII profile / install paths.
            vbs.write_text(script, encoding="utf-16")
            return True
        else:
            if vbs.exists():
                vbs.unlink()
            return False
    except Exception:
        return get_startup_enabled()


def retire_legacy_startup(pythonw_path: Path, launcher_path: Path) -> bool:
    """Replace the Antigravity plugin build's login entry with Flit's own.

    The old script starts a copy that no longer exists (install.ps1 removes it), and
    Windows Script Host would greet every login with an error box. Login start stays on
    if it was on. True when an old entry was found."""
    legacy = _startup_dir() / LEGACY_STARTUP_SCRIPT
    if not legacy.exists():
        return False
    try:
        legacy.unlink()
    except OSError:
        log.warning("could not remove the old login entry %s", legacy.name)
        return False
    if not get_startup_enabled():
        set_startup_enabled(True, pythonw_path, launcher_path)
    log.info("old login entry replaced by %s", STARTUP_SCRIPT)
    return True


user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SendMessageW.restype = wintypes.LPARAM
user32.ReleaseCapture.argtypes = []
user32.ReleaseCapture.restype = wintypes.BOOL


def begin_caption_drag(hwnd: int) -> bool:
    """On the window's UI thread: run Windows' own move loop, as if the caption were
    pressed; returns once the button is released. Windows keeps the window under the
    cursor and gives it each monitor's DPI on the way (WM_DPICHANGED, which the
    DpiFollower applies). Only while the primary button is still down: entered without
    it, the loop would wait for the arrow keys (a keyboard move). False when not run."""
    if not hwnd or not (user32.GetAsyncKeyState(_primary_mouse_vk()) & 0x8000):
        return False
    pt = get_cursor_point() or (0, 0)
    # The press position as a POINTS (two signed 16-bit coordinates).
    lparam = (pt[0] & 0xFFFF) | ((pt[1] & 0xFFFF) << 16)
    user32.ReleaseCapture()  # the WebView2 input window holds the capture of the press
    user32.SendMessageW(wintypes.HWND(hwnd), WM_NCLBUTTONDOWN, HTCAPTION, lparam)
    return True
