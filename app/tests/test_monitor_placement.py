"""Window placement across monitors and DPI (per-monitor DPI included), and the
toolbar's coalesced streaming. Win32 calls are faked: nothing is moved or shown."""
from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes

import pytest

import hotkey
import selection_tooltip

WORK = (0, 0, 2560, 1392)


@pytest.mark.parametrize(
    ("rect", "visible"),
    [
        ((877, 269, 1668, 860), True),  # where it normally is
        ((-8, -8, 2568, 1400), True),  # maximized, frameless overhang
        ((1900, 300, 2700, 900), True),  # partly past the right edge, mostly on screen
        ((2600, 300, 3400, 900), False),  # on a monitor that is gone
        ((-1900, 200, -1100, 800), False),  # same, on the left
        ((900, 1370, 1700, 1960), False),  # title strip below the work area
        ((900, -400, 1700, 300), False),  # title strip above it
    ],
)
def test_mostly_visible(rect: tuple[int, int, int, int], visible: bool) -> None:
    assert hotkey._mostly_visible(rect, WORK) is visible


@pytest.mark.parametrize(
    ("dpi", "work"),
    [
        (96, (0, 0, 2560, 1392)),  # DPI unaware still: 96-DPI logical coordinates
        (144, (0, 0, 3840, 2088)),  # DPI aware at 150%: physical coordinates
    ],
)
def test_screen_center_is_logical_whatever_the_dpi_state(
    monkeypatch: pytest.MonkeyPatch, dpi: int, work: tuple[int, int, int, int]
) -> None:
    """pywebview multiplies the result by the DPI scale; both states land on the same
    physical spot (measured on a 3840x2160 screen at 150%)."""
    monkeypatch.setattr(hotkey, "get_system_dpi", lambda: dpi)
    monkeypatch.setattr(hotkey, "_monitor_from_point", lambda point: 1)
    monkeypatch.setattr(hotkey, "_monitor_work_area", lambda hmon: work)
    x, y = hotkey.get_screen_center(527, 394)
    assert abs(x - 1016) <= 1 and abs(y - 359) <= 1  # rounding through physical pixels


def test_monitor_dpi_falls_back_to_system_dpi(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hotkey, "_shcore", None)
    monkeypatch.setattr(hotkey, "get_system_dpi", lambda: 144)
    assert hotkey.get_monitor_dpi(123) == 144
    assert hotkey.get_monitor_dpi(0) == 144


def _bare_tooltip() -> tuple[selection_tooltip.FloatingSelectionTooltip, list, list]:
    """A toolbar without a window: _post queues work as BeginInvoke would."""
    tip = object.__new__(selection_tooltip.FloatingSelectionTooltip)
    tip._stream_lock = threading.Lock()
    tip._stream_next = None
    tip._stream_posted = False
    tip._form = None
    tip._visible, tip._mode, tip._streaming = True, "busy", False  # a run shows its busy pill
    queue: list = []
    rendered: list = []
    tip._post = lambda fn, what: queue.append(fn) or True  # type: ignore[method-assign]
    tip._show_result_on_ui_thread = lambda t, r, s, e, word=None: rendered.append((r, s))  # type: ignore[method-assign]
    return tip, queue, rendered


def test_streamed_results_coalesce_to_the_newest() -> None:
    tip, queue, rendered = _bare_tooltip()
    for n in range(1, 51):
        tip.show_result("翻譯", "x" * n, streaming=True)
    assert len(queue) == 1  # one flush waits, however many partials arrived
    queue.pop(0)()
    assert rendered == [("x" * 50, True)]
    tip.show_result("翻譯", "y", streaming=True)
    assert len(queue) == 1  # a new flush once the last one ran


@pytest.mark.parametrize(
    ("visible", "mode", "streaming", "shown"),
    [
        (True, "busy", False, True),  # the first partial replaces the busy pill
        (True, "result", True, True),  # the card goes on growing
        (False, "result", False, False),  # dismissed (which cancels the run) meanwhile
        (True, "result", False, False),  # a finished card
        (True, "actions", False, False),  # the toolbar of a new selection
    ],
)
def test_a_partial_only_shows_while_its_run_does(visible: bool, mode: str, streaming: bool, shown: bool) -> None:
    tip, queue, rendered = _bare_tooltip()
    tip.show_result("翻譯", "partial", streaming=True)
    tip._visible, tip._mode, tip._streaming = visible, mode, streaming
    queue.pop(0)()
    assert rendered == ([("partial", True)] if shown else [])
    assert not tip._stream_posted  # the next partial posts a flush again


def test_final_result_supersedes_a_waiting_partial() -> None:
    tip, queue, rendered = _bare_tooltip()
    tip.show_result("翻譯", "partial", streaming=True)
    tip.show_result("翻譯", "final", elapsed=1.2)
    for fn in queue:
        fn()
    assert rendered == [("final", False)]


# --- per-monitor DPI ---------------------------------------------------------------------
# Monitor 1: 3840x2160 at 150% (144 dpi); monitor 2 to its right: 1920x1080 at 100%.
WORKS = {1: (0, 0, 3840, 2088), 2: (3840, 0, 5760, 1040)}


class FakeDesk:
    """Two monitors and the windows on them; SetWindowPos calls are recorded."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.dpis = {1: 144, 2: 96}
        self.cursor_monitor = 1
        self.rects: dict[int, tuple[int, int, int, int]] = {}
        self.moves: list[tuple[int, int, int, int, int]] = []
        monkeypatch.setattr(hotkey, "_monitor_from_point", self._monitor_from_point)
        monkeypatch.setattr(hotkey, "_monitor_work_area", lambda hmon: WORKS[hmon])
        monkeypatch.setattr(hotkey, "get_monitor_dpi", lambda hmon: self.dpis[hmon])
        monkeypatch.setattr(hotkey, "get_window_dpi", lambda hwnd: self.dpis[self.monitor_of(hwnd)])
        monkeypatch.setattr(hotkey, "get_window_rect", lambda hwnd: self.rects.get(int(hwnd)))
        monkeypatch.setattr(hotkey.user32, "GetWindowRect", self._get_window_rect)
        monkeypatch.setattr(hotkey.user32, "MonitorFromWindow", lambda h, flags: self.monitor_of(self._id(h)))
        monkeypatch.setattr(hotkey.user32, "SetWindowPos", self._set_window_pos)
        monkeypatch.setattr(hotkey, "_dpi_followers", {})
        monkeypatch.setattr(hotkey, "DPI_SETTLE_S", 0.1)
        # hwnd -> callback run after each SetWindowPos (a program reacting to its move)
        self.on_move: dict[int, object] = {}

    @staticmethod
    def _id(h: object) -> int:
        return int(getattr(h, "value", h) or 0)

    def _monitor_from_point(self, point: tuple[int, int] | None) -> int:
        if point is None:
            return self.cursor_monitor
        return 1 if point[0] < 3840 else 2

    def monitor_of(self, hwnd: int) -> int:
        left, _top, right, _bottom = self.rects[hwnd]
        return 1 if (left + right) // 2 < 3840 else 2

    def _get_window_rect(self, h: object, ref: object) -> int:
        rect = ref._obj  # type: ignore[attr-defined]
        rect.left, rect.top, rect.right, rect.bottom = self.rects[self._id(h)]
        return 1

    def _set_window_pos(self, h: object, _after: int, x: int, y: int, w: int, h_: int, _flags: int) -> int:
        hwnd = self._id(h)
        self.rects[hwnd] = (x, y, x + w, y + h_)
        self.moves.append((hwnd, x, y, w, h_))
        react = self.on_move.get(hwnd)
        if react:
            react()  # type: ignore[operator]
        return 1

    def rescales_itself(self, hwnd: int) -> None:
        """Make `hwnd` a per-monitor aware program: on a new monitor's DPI it takes
        Windows' suggested rect (same top-left, size scaled), as WM_DPICHANGED asks."""
        state = {"dpi": self.dpis[self.monitor_of(hwnd)]}

        def react() -> None:
            dpi = self.dpis[self.monitor_of(hwnd)]
            if dpi != state["dpi"]:
                left, top, right, bottom = self.rects[hwnd]
                w, h = hotkey._scaled_size(right - left, bottom - top, state["dpi"], dpi)
                self.rects[hwnd] = (left, top, left + w, top + h)
                state["dpi"] = dpi

        self.on_move[hwnd] = react

    def size(self, hwnd: int) -> tuple[int, int]:
        left, top, right, bottom = self.rects[hwnd]
        return right - left, bottom - top

    def follow(self, hwnd: int, changes: list | None = None) -> hotkey.DpiFollower:
        follower = hotkey.DpiFollower(hwnd, (lambda o, n: changes.append((o, n))) if changes is not None else None)
        hotkey._dpi_followers[hwnd] = follower
        return follower


@pytest.fixture
def desk(monkeypatch: pytest.MonkeyPatch) -> FakeDesk:
    return FakeDesk(monkeypatch)


def test_flit_window_keeps_its_logical_size_on_another_monitor(desk: FakeDesk) -> None:
    desk.rects[7] = (1200, 400, 2640, 1450)  # 960x700 logical at 150%
    follower = desk.follow(7)
    assert hotkey.move_window_to_active_monitor(7, (4500, 500))
    assert desk.monitor_of(7) == 2 and desk.size(7) == (960, 700)
    assert follower.size_dpi == 96
    # The WM_DPICHANGED that move causes must not scale it a second time.
    desk.moves.clear()
    follower.dpi_changed(96, (4320, 120, 4960, 587))
    assert desk.moves == [] and desk.size(7) == (960, 700)
    # And back: 150% again.
    assert hotkey.move_window_to_active_monitor(7, (100, 100))
    assert desk.size(7) == (1440, 1050) and follower.size_dpi == 144


def test_other_programs_windows_keep_their_pixel_size(desk: FakeDesk) -> None:
    desk.rects[9] = (100, 100, 1300, 900)  # not one of Flit's: it handles its own DPI change
    assert hotkey.move_window_to_active_monitor(9, (4500, 500))
    assert desk.monitor_of(9) == 2 and desk.size(9) == (1200, 800)


@pytest.mark.parametrize(("start", "point", "rect"), [
    # 150% -> 100%: it shrank into the top-left of where it was put; centred again
    ((100, 100, 1300, 900), (4500, 500), (4400, 182, 5200, 715)),
    # 100% -> 150%: it grew past the work area's bottom-right; centred again
    ((4000, 100, 5200, 900), (100, 100), (1020, 319, 2820, 1519)),
])
def test_other_programs_window_is_centred_again_after_its_dpi_change(
    desk: FakeDesk, start: tuple[int, int, int, int], point: tuple[int, int], rect: tuple[int, int, int, int]
) -> None:
    desk.rects[9] = start
    desk.rescales_itself(9)
    assert hotkey.move_window_to_active_monitor(9, point)
    assert desk.rects[9] == rect
    assert len(desk.moves) == 2  # the move, then once more at its new size


def test_no_settling_for_a_window_maximized_again(desk: FakeDesk) -> None:
    desk.rects[9] = (100, 100, 1300, 900)
    desk.rescales_itself(9)
    assert hotkey.move_window_to_active_monitor(9, (4500, 500), settle=False)
    assert len(desk.moves) == 1


def test_dragged_across_monitors_takes_the_suggested_rect(desk: FakeDesk) -> None:
    desk.rects[7] = (1200, 400, 2640, 1450)
    changes: list = []
    follower = desk.follow(7, changes)
    follower.dpi_changed(96, (3700, 400, 4660, 1100))  # Windows' rect for the drag
    assert desk.rects[7] == (3700, 400, 4660, 1100)
    assert follower.size_dpi == 96 and changes == [(144, 96)]


def test_wm_dpichanged_reads_the_suggested_rect(desk: FakeDesk, monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeComctl:
        def DefSubclassProc(self, hwnd: object, msg: int, wp: int, lp: int) -> int:  # noqa: N802
            return 99

    monkeypatch.setattr(hotkey, "_comctl32", FakeComctl())
    desk.rects[7] = (1200, 400, 2640, 1450)
    follower = desk.follow(7)
    suggested = wintypes.RECT(3700, 400, 4660, 1100)
    wparam = 96 | (96 << 16)
    assert follower._wndproc(7, hotkey.WM_DPICHANGED, wparam, ctypes.addressof(suggested), 0, 0) == 0
    assert desk.rects[7] == (3700, 400, 4660, 1100)
    assert follower._wndproc(7, 0x0005, 0, 0, 0, 0) == 99  # anything else goes on down the chain


@pytest.mark.parametrize(("cursor_monitor", "rect"), [
    (1, (1200, 373, 2640, 1423)),  # 960x700 logical at 150%, upper centre of the work area
    (2, (4320, 122, 5280, 822)),  # the same logical size at 100%
])
def test_start_position_is_sized_for_the_cursors_monitor(
    desk: FakeDesk, cursor_monitor: int, rect: tuple[int, int, int, int]
) -> None:
    desk.rects[7] = (0, 0, 10, 10)
    follower = desk.follow(7)
    desk.cursor_monitor = cursor_monitor
    assert hotkey.place_window_on_monitor(7, 960, 700)
    assert desk.rects[7] == rect
    assert follower.size_dpi == desk.dpis[cursor_monitor]


def test_scale_changed_while_hidden_is_caught_up_on_show(desk: FakeDesk) -> None:
    desk.rects[7] = (1200, 400, 2640, 1450)
    follower = desk.follow(7)
    desk.dpis[1] = 120  # 150% -> 125% without a WM_DPICHANGED reaching the window
    assert hotkey.sync_window_dpi(7)
    assert desk.size(7) == (1200, 875) and follower.size_dpi == 120
    assert desk.rects[7] == (1320, 487, 2520, 1362)  # same centre
    assert not hotkey.sync_window_dpi(7)  # nothing more to do


def test_enable_per_monitor_dpi(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeShcore:
        def __init__(self, hr: int) -> None:
            self.hr = hr

        def SetProcessDpiAwareness(self, value: int) -> int:  # noqa: N802
            return self.hr

    monkeypatch.setattr(hotkey.user32, "SetProcessDpiAwarenessContext", lambda ctx: 1)
    assert hotkey.enable_per_monitor_dpi() == "per-monitor-v2"
    monkeypatch.setattr(hotkey.user32, "SetProcessDpiAwarenessContext", lambda ctx: 0)
    monkeypatch.setattr(hotkey, "_shcore", FakeShcore(0))
    assert hotkey.enable_per_monitor_dpi() == "per-monitor"
    monkeypatch.setattr(hotkey, "_shcore", FakeShcore(-2147024891))  # E_ACCESSDENIED: already set
    assert hotkey.enable_per_monitor_dpi() == "unchanged"


# --- toolbar anchor: monitor and auto-hide taskbar ---------------------------------------
MON = (0, 0, 3840, 2160)


@pytest.mark.parametrize(("bar", "work", "cleared"), [
    # auto-hide taskbar at the bottom, hidden (2 px showing) and shown
    ((0, 2158, 3840, 2230), (0, 0, 3840, 2160), (0, 0, 3840, 2088)),
    ((0, 2088, 3840, 2160), (0, 0, 3840, 2160), (0, 0, 3840, 2088)),
    # an ordinary taskbar already outside the work area: nothing changes
    ((0, 2088, 3840, 2160), (0, 0, 3840, 2088), (0, 0, 3840, 2088)),
    # auto-hide on the top and on the left
    ((0, -70, 3840, 2), (0, 0, 3840, 2160), (0, 72, 3840, 2160)),
    ((-70, 0, 2, 2160), (0, 0, 3840, 2160), (72, 0, 3840, 2160)),
    # the taskbar of the screen below, along its top edge, is not this screen's
    ((0, 2160, 3840, 2232), (0, 0, 3840, 2160), (0, 0, 3840, 2160)),
    # the taskbar of the screen to the right
    ((3840, 1008, 5760, 1080), (0, 0, 3840, 2160), (0, 0, 3840, 2160)),
])
def test_autohide_taskbar_is_kept_clear(
    bar: tuple[int, int, int, int], work: tuple[int, int, int, int], cleared: tuple[int, int, int, int]
) -> None:
    assert hotkey.clear_autohide_taskbars(MON, work, [bar]) == cleared


def _anchor_at(monkeypatch: pytest.MonkeyPatch, cursor: tuple[int, int]) -> list[tuple[int, int]]:
    """get_selection_anchor without a foreground window: the cursor fallback."""
    asked: list[tuple[int, int]] = []

    def get_cursor_pos(ref: object) -> int:
        pt = ref._obj  # type: ignore[attr-defined]
        pt.x, pt.y = cursor
        return 1

    def monitor_from_point(pt: wintypes.POINT, flags: int) -> int:
        asked.append((pt.x, pt.y))
        return 1 if pt.y < 1080 else 2

    monkeypatch.setattr(hotkey.user32, "GetCursorPos", get_cursor_pos)
    monkeypatch.setattr(hotkey.user32, "MonitorFromPoint", monitor_from_point)
    monkeypatch.setattr(hotkey.user32, "GetMonitorInfoW", lambda hmon, ref: 0)
    monkeypatch.setattr(hotkey, "get_monitor_dpi", lambda hmon: 96 if hmon == 1 else 144)
    return asked


def test_cursor_fallback_picks_the_cursors_own_monitor(monkeypatch: pytest.MonkeyPatch) -> None:
    """Screens stacked: the cursor 4 px into the lower one. The anchor's top is 10 px
    above the cursor, on the upper screen; the monitor must still be the lower one."""
    asked = _anchor_at(monkeypatch, (500, 1084))
    anchor = hotkey.get_selection_anchor(0)
    assert asked == [(500, 1084)]
    assert anchor["dpi"] == 144 and anchor["top"] == 1074


@pytest.mark.parametrize(("bar", "cleared"), [
    # the hidden taskbar of the screen above: 2 px on that screen, the rest reaching
    # 70 px into this one, which it does not belong to
    ((0, -2, 3840, 70), (0, 0, 3840, 2160)),
    # the same from the screen below (its hidden top-edge taskbar) and from the left
    ((0, 2090, 3840, 2162), (0, 0, 3840, 2160)),
    ((-2, 0, 70, 2160), (0, 0, 3840, 2160)),
])
def test_a_neighbours_hidden_taskbar_is_not_this_screens(
    bar: tuple[int, int, int, int], cleared: tuple[int, int, int, int]
) -> None:
    assert hotkey.clear_autohide_taskbars(MON, MON, [bar]) == cleared


@pytest.mark.parametrize(("rect", "fitted"), [
    ((100, 100, 1300, 900), (100, 100, 1300, 900)),  # inside: as it is
    ((100, 1500, 1300, 2400), (100, 1188, 1300, 2088)),  # bottom past the work area
    ((-300, 100, 900, 900), (0, 100, 1200, 900)),  # off the left edge
    ((0, 0, 4000, 2500), (0, 0, 3840, 2088)),  # larger than the work area
])
def test_fit_in_work_area(rect: tuple[int, int, int, int], fitted: tuple[int, int, int, int]) -> None:
    assert hotkey.fit_in_work_area(rect, (0, 0, 3840, 2088)) == fitted


def test_flit_window_that_no_longer_fits_is_pulled_inside(desk: FakeDesk) -> None:
    """Still mostly on its monitor, but the composer (its bottom) is past a work area
    that got smaller while it was hidden: one of Flit's windows is pulled inside it."""
    _l, w_top, _r, w_bottom = WORKS[1]
    tall = (200, w_bottom - 1000, 1400, w_bottom + 300)
    desk.rects[7] = tall
    desk.follow(7)
    assert hotkey.move_window_to_active_monitor(7, (100, 100))
    assert desk.rects[7] == (200, w_bottom - 1300, 1400, w_bottom)
    # Maximized / full screen are refitted by the caller instead.
    desk.rects[7] = tall
    assert not hotkey.move_window_to_active_monitor(7, (100, 100), fit=False)
    # Another program's window is left where its user put it.
    desk.rects[9] = tall
    assert not hotkey.move_window_to_active_monitor(9, (100, 100))
    assert desk.rects[9] == tall


def test_caret_scale_for_programs_that_are_not_per_monitor_aware(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hotkey.user32, "MonitorFromWindow", lambda h, flags: 1)
    monkeypatch.setattr(hotkey, "get_monitor_dpi", lambda hmon: 144)
    for own, scale in ((96, 1.5), (144, 1.0), (120, 1.2)):
        monkeypatch.setattr(hotkey, "get_window_dpi", lambda hwnd, own=own: own)
        assert hotkey.caret_scale(5) == pytest.approx(scale)


def test_anchor_reports_the_point_its_monitor_was_chosen_by(monkeypatch: pytest.MonkeyPatch) -> None:
    _anchor_at(monkeypatch, (500, 1084))
    anchor = hotkey.get_selection_anchor(0)
    assert (anchor["monX"], anchor["monY"]) == (500, 1084)


# --- toolbar placement on any screen -----------------------------------------------------
LEFT_FHD, MAIN_4K = 2, 1  # a 1920x1080 screen left of a 3840x2160 one at 150%
AREAS = {MAIN_4K: (0, 0, 3840, 2088), LEFT_FHD: (-1920, 300, 0, 1332)}


def _two_screens(
    monkeypatch: pytest.MonkeyPatch, window: tuple[int, int, int, int], cursor: tuple[int, int]
) -> None:
    """A foreground window without a caret, and the cursor anywhere."""
    def get_cursor_pos(ref: object) -> int:
        ref._obj.x, ref._obj.y = cursor  # type: ignore[attr-defined]
        return 1

    def get_window_rect(_h: object, ref: object) -> int:
        r = ref._obj  # type: ignore[attr-defined]
        r.left, r.top, r.right, r.bottom = window
        return 1

    def monitor_info(hmon: int, ref: object) -> int:
        for rc in (ref._obj.rcMonitor, ref._obj.rcWork):  # type: ignore[attr-defined]
            rc.left, rc.top, rc.right, rc.bottom = AREAS[int(hmon)]
        return 1

    monkeypatch.setattr(hotkey.user32, "GetCursorPos", get_cursor_pos)
    monkeypatch.setattr(hotkey.user32, "GetWindowRect", get_window_rect)
    monkeypatch.setattr(hotkey.user32, "IsWindow", lambda h: 1)
    monkeypatch.setattr(hotkey.user32, "GetWindowThreadProcessId", lambda h, p: 1)
    monkeypatch.setattr(hotkey.user32, "GetGUIThreadInfo", lambda tid, ref: 0)
    monkeypatch.setattr(hotkey.user32, "MonitorFromPoint", lambda pt, flags: MAIN_4K if pt.x >= 0 else LEFT_FHD)
    monkeypatch.setattr(
        hotkey.user32, "MonitorFromWindow", lambda h, flags: MAIN_4K if window[0] + window[2] >= 0 else LEFT_FHD
    )
    monkeypatch.setattr(hotkey.user32, "GetMonitorInfoW", monitor_info)
    monkeypatch.setattr(hotkey, "get_monitor_dpi", lambda hmon: 144 if hmon == MAIN_4K else 96)
    monkeypatch.setattr(hotkey, "_taskbar_rects", lambda: [])


def test_the_mouse_on_another_screen_does_not_take_the_toolbar_there(monkeypatch: pytest.MonkeyPatch) -> None:
    _two_screens(monkeypatch, (1000, 300, 2000, 1200), cursor=(-900, 700))
    anchor = hotkey.get_selection_anchor(5)
    assert (anchor["x"], anchor["top"], anchor["dpi"], anchor["workLeft"]) == (1500, 600, 144, 0)
    assert anchor["caret"] == 0  # a UIA rect may still do better


def test_the_mouse_over_the_window_is_still_the_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    _two_screens(monkeypatch, (1000, 300, 2000, 1200), cursor=(1700, 900))
    anchor = hotkey.get_selection_anchor(5)
    assert (anchor["x"], anchor["top"]) == (1700, 890)


def test_a_minimized_window_leaves_the_cursor(monkeypatch: pytest.MonkeyPatch) -> None:
    _two_screens(monkeypatch, (-32000, -32000, -31840, -31972), cursor=(-900, 700))
    assert hotkey.get_selection_anchor(5)["x"] == -900


def test_a_selection_past_the_window_counts_for_what_shows(monkeypatch: pytest.MonkeyPatch) -> None:
    _two_screens(monkeypatch, (1000, 300, 2000, 1200), cursor=(-900, 700))
    anchor = hotkey.get_selection_anchor(5, text_rect=(1100, -5000, 1900, 9000))
    assert (anchor["x"], anchor["top"], anchor["bottom"], anchor["caret"]) == (1500, 280, 1220, 1)
    assert anchor["workLeft"] == 0  # the window's screen, not the mouse's
    # Wholly outside (scrolled away): the window itself.
    anchor = hotkey.get_selection_anchor(5, text_rect=(1100, 5000, 1900, 5030))
    assert (anchor["x"], anchor["caret"]) == (1500, 0)


def _placed(anchor: dict[str, int], mode: str = "actions", card_above: bool | None = None):
    tip = object.__new__(selection_tooltip.FloatingSelectionTooltip)
    tip._anchor, tip._mode, tip._card_above = anchor, mode, card_above
    tip._dragging, tip._user_pos, tip._user_work, tip._above = False, None, None, True
    tip._dpi_scale = anchor["dpi"] / 96
    return tip


@pytest.mark.parametrize("area", [
    (0, 0, 1366, 720), (0, 0, 3840, 2088), (-1920, 300, 0, 1332), (-200, -1080, 1720, -48), (2560, -400, 3640, 1472),
])
@pytest.mark.parametrize("dpi", [96, 144, 192])
@pytest.mark.parametrize("size", [(500, 42), (480, 300)])
def test_the_toolbar_stays_on_its_screen_and_off_the_selection(
    area: tuple[int, int, int, int], dpi: int, size: tuple[int, int]
) -> None:
    left, top, right, bottom = area
    w, h = (v * dpi // 96 for v in size)
    for x in (left, (left + right) // 2, right):
        for y in (top, top + 60, (top + bottom) // 2, bottom - 30):
            tip = _placed({
                "x": x, "top": y, "bottom": y + 30, "dpi": dpi,
                "workLeft": left, "workTop": top, "workRight": right, "workBottom": bottom,
            })
            px, py, above = tip._place(w, h)
            assert left <= px and px + w <= right and top <= py and py + h <= bottom
            if max(tip._rooms()) >= h:
                assert py + h <= y if above else py >= y + 30


def test_the_bar_and_its_result_card_open_on_one_side() -> None:
    """Room for the bar above but not for a card: the bar went above, the card below."""
    anchor = {"x": 600, "top": 150, "bottom": 170, "dpi": 96,
              "workLeft": 0, "workTop": 0, "workRight": 1366, "workBottom": 720}
    tip = _placed(anchor)
    sides = [tip._place(500, 42)[2]]
    tip._mode = "result"
    assert [*sides, tip._place(480, 300)[2]] == [False, False]


@pytest.mark.parametrize("above", [False, True])
def test_what_follows_a_capture_opens_where_the_panel_was(above: bool) -> None:
    spot = (300, 400, 780, 578)
    anchor = {**hotkey.region_anchor((200, 600, 900, 700) if above else (200, 100, 900, 380), spot, above),
              "workLeft": 0, "workTop": 0, "workRight": 1920, "workBottom": 1040, "dpi": 96}
    tip = _placed(anchor, "result")
    for h in (60, 200, 390):
        x, y, side = tip._place(480, h)
        assert x == spot[0] and side == above and (y + h == spot[3] if above else y == spot[1])
    assert tip._place(480, 1000)[1] >= 0  # never past the screen


def test_a_growing_card_keeps_its_side() -> None:
    """Mid-screen on a small screen: it was above until too tall, then jumped below."""
    anchor = {"x": 600, "top": 330, "bottom": 350, "dpi": 96,
              "workLeft": 0, "workTop": 0, "workRight": 1366, "workBottom": 720}
    tip = _placed(anchor, "result", card_above=True)
    assert [tip._place(400, h)[2] for h in (150, 300, 340)] == [True, True, True]
    assert _placed(anchor)._place(400, 340)[2] is False  # a fresh view picks the side it fits
