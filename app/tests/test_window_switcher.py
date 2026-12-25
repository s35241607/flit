from __future__ import annotations

import json
import os
from pathlib import Path

import window_switcher as ws
from window_switcher import IconCache, UsageStats, WindowProbe, WindowSwitcher

OWN_PID = 4242


def probe(**overrides: object) -> WindowProbe:
    base: dict[str, object] = dict(
        hwnd=100, title="Untitled - Notepad", class_name="Notepad", pid=7,
        visible=True, cloaked=False, ex_style=0, owned=False,
    )
    base.update(overrides)
    return WindowProbe(**base)  # type: ignore[arg-type]


def test_plain_app_window_is_listed() -> None:
    assert ws.is_switchable(probe(), OWN_PID)


def test_hidden_cloaked_untitled_and_own_windows_are_skipped() -> None:
    assert not ws.is_switchable(probe(visible=False), OWN_PID)
    assert not ws.is_switchable(probe(cloaked=True), OWN_PID)  # other desktop / suspended UWP
    assert not ws.is_switchable(probe(title="   "), OWN_PID)
    assert not ws.is_switchable(probe(pid=OWN_PID), OWN_PID)
    assert not ws.is_switchable(probe(class_name="Progman", title="Program Manager"), OWN_PID)


def test_tool_and_owned_windows_follow_the_taskbar_rule() -> None:
    assert not ws.is_switchable(probe(ex_style=ws.WS_EX_TOOLWINDOW), OWN_PID)
    assert not ws.is_switchable(probe(owned=True), OWN_PID)  # e.g. a Save As dialog
    # WS_EX_APPWINDOW asks for a taskbar button, so it wins over both.
    assert ws.is_switchable(probe(owned=True, ex_style=ws.WS_EX_APPWINDOW), OWN_PID)
    assert ws.is_switchable(
        probe(ex_style=ws.WS_EX_APPWINDOW | ws.WS_EX_TOOLWINDOW), OWN_PID
    )


def test_windows_that_cannot_be_switched_to_are_skipped() -> None:
    # A launcher parked as a 1x1 no-activate window still asks for a taskbar button.
    parked = ws.WS_EX_NOACTIVATE | ws.WS_EX_APPWINDOW | ws.WS_EX_TOOLWINDOW
    assert not ws.is_switchable(probe(ex_style=parked, size=(1, 1)), OWN_PID)
    assert not ws.is_switchable(probe(ex_style=ws.WS_EX_NOACTIVATE), OWN_PID)
    assert not ws.is_switchable(probe(size=(1, 1)), OWN_PID)
    # Minimized windows report a tiny off-screen rect: they stay.
    assert ws.is_switchable(probe(minimized=True, size=(160, 26)), OWN_PID)
    assert ws.is_switchable(probe(minimized=True, size=(0, 0)), OWN_PID)


def test_uwp_frame_resolves_to_the_app_inside() -> None:
    frame = r"C:\Windows\System32\ApplicationFrameHost.exe"
    calc = r"C:\Program Files\WindowsApps\Calc\CalculatorApp.exe"
    assert ws.resolve_app_exe(frame, calc) == calc
    assert ws.resolve_app_exe(frame, "") == frame  # suspended: no CoreWindow child
    notepad = r"C:\Windows\notepad.exe"
    assert ws.resolve_app_exe(notepad, calc) == notepad


def test_switch_order_puts_origin_first_and_topmost_last() -> None:
    z = [1, 2, 3, 4, 5]
    # 1 is another app's always-on-top window, 3 the window the user came from.
    assert ws.switch_order(z, current={3}, topmost={1}) == [3, 2, 4, 5, 1]
    assert ws.switch_order(z, current=set(), topmost=set()) == z


def test_usage_stats_count_and_persist(tmp_path: Path) -> None:
    path = tmp_path / "switcher_stats.json"
    stats = UsageStats(path)
    stats.record("Code.exe", now=10.0)
    stats.record("code.exe", now=20.0)
    assert stats.get("CODE.EXE") == (2, 20.0)
    assert UsageStats(path).get("code.exe") == (2, 20.0)
    assert stats.get("never.exe") == (0, 0.0)


def test_usage_stats_store_exe_names_only_and_are_capped(tmp_path: Path) -> None:
    path = tmp_path / "switcher_stats.json"
    stats = UsageStats(path)
    for i in range(UsageStats.MAX_ENTRIES + 5):
        stats.record(f"app{i}.exe", now=float(i))
    data = json.loads(path.read_text(encoding="utf-8"))
    assert len(data) == UsageStats.MAX_ENTRIES
    assert "app0.exe" not in data  # the least recently used go first
    assert f"app{UsageStats.MAX_ENTRIES + 4}.exe" in data
    assert all(isinstance(v, list) and len(v) == 2 for v in data.values())


def test_unreadable_stats_start_fresh(tmp_path: Path) -> None:
    path = tmp_path / "switcher_stats.json"
    path.write_text("{oops", encoding="utf-8")
    stats = UsageStats(path)
    assert stats.get("code.exe") == (0, 0.0)
    path.write_text(json.dumps({"ok.exe": [3, 5.0], "bad.exe": "x", "bad2.exe": [1]}), encoding="utf-8")
    stats = UsageStats(path)
    assert stats.get("ok.exe") == (3, 5.0)
    assert stats.get("bad.exe") == (0, 0.0)


def test_icon_cache_drops_least_recently_used() -> None:
    cache = IconCache(capacity=2)
    cache.put(("a.exe", 1), "A")
    cache.put(("b.exe", 2), "B")
    assert cache.get(("a.exe", 1)) == "A"  # a is now the most recent
    cache.put(("c.exe", 3), "C")
    assert cache.get(("b.exe", 2)) is None
    assert cache.get(("a.exe", 1)) == "A"
    assert len(cache) == 2
    cache.put(("d.exe", 4), "")  # a failed conversion is remembered as ""
    assert cache.get(("d.exe", 4)) == ""


def test_live_listing_shape_and_hwnd_check(tmp_path: Path) -> None:
    """Runs the real Win32 enumeration (whatever windows are open): checks the shape,
    that our own process is left out, and that only listed windows can be targeted."""
    switcher = WindowSwitcher(os.getpid(), tmp_path / "switcher_stats.json")
    result = switcher.list_windows(set(), 0)
    assert result["ok"] is True
    rows = result["windows"]
    keys = {"hwnd", "title", "exe", "minimized", "otherMonitor", "elevated", "current", "uses", "lastUsed", "icon"}
    for row in rows:
        assert set(row) == keys
        assert row["title"].strip()
        assert row["otherMonitor"] is False  # no "here" monitor given
        assert switcher.checked(row["hwnd"]) == row["hwnd"]
    assert switcher.checked(0) == 0
    assert switcher.checked("not a handle") == 0
    assert switcher.checked(123456789) == 0  # never listed


def test_icons_are_read_again_from_the_window(tmp_path: Path, monkeypatch) -> None:
    """The list shows the icon remembered for a window; the second call asks the window,
    so one that changed since is not shown stale for as long as the window lives."""
    switcher = WindowSwitcher(os.getpid(), tmp_path / "switcher_stats.json")
    switcher._listed = {10: ("C:/a.exe", 111), 11: ("C:/b.exe", None)}
    switcher._hwnd_hicon = {10: 111}
    switcher._icons.put(("c:/a.exe", 111), "OLD")
    handles = {10: 222, 11: 333}
    monkeypatch.setattr(ws, "_icon_handle", lambda hwnd: handles[hwnd])
    monkeypatch.setattr(ws, "_icon_data_url", lambda hicon, exe: f"ICON{hicon}")
    assert switcher.icons([10, 11, 99, "x"]) == {"10": "ICON222", "11": "ICON333"}
    assert switcher._hwnd_hicon == {10: 222, 11: 333}  # what the next listing shows at once
    handles[10] = 111
    assert switcher.icons([10]) == {"10": "OLD"}  # conversions stay cached by handle


class _FakeWindow:
    """IsIconic / IsZoomed / ShowWindow of one window, minimized from maximized."""

    def __init__(self, minimized: bool, maximized: bool) -> None:
        self.minimized = minimized
        self.maximized = maximized
        self.calls: list[int] = []

    def show(self, h: object, cmd: int) -> int:
        self.calls.append(cmd)
        if cmd == ws.SW_RESTORE:
            if self.minimized:
                self.minimized = False  # back to what it was minimized from
            else:
                self.maximized = False
        elif cmd == ws.SW_MAXIMIZE:
            self.minimized, self.maximized = False, True
        return 1


def test_moving_a_window_minimized_from_maximized(monkeypatch) -> None:
    win = _FakeWindow(minimized=True, maximized=True)
    moved: list[tuple] = []
    monkeypatch.setattr(ws.user32, "MonitorFromPoint", lambda pt, flags: 2)
    monkeypatch.setattr(ws.user32, "MonitorFromWindow", lambda h, flags: 1)
    monkeypatch.setattr(ws.user32, "IsIconic", lambda h: win.minimized)
    monkeypatch.setattr(ws.user32, "IsZoomed", lambda h: win.maximized and not win.minimized)
    monkeypatch.setattr(ws.user32, "ShowWindow", win.show)

    def move(hwnd, point, settle=True):
        moved.append((win.minimized, win.maximized, settle))
        return True

    monkeypatch.setattr(ws, "move_window_to_active_monitor", move)
    assert ws.move_to_monitor_at(42, (4000, 500))
    # Moved at its restored size (not maximized), then maximized again on the new monitor.
    assert moved == [(False, False, False)]
    assert win.calls == [ws.SW_RESTORE, ws.SW_RESTORE, ws.SW_MAXIMIZE] and win.maximized
