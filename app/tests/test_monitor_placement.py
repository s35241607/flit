"""Window placement across monitors and DPI, and the toolbar's coalesced streaming.
Win32 calls are faked: nothing is moved or shown."""
from __future__ import annotations

import threading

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
        (144, (0, 0, 3840, 2088)),  # system DPI aware at 150%: physical coordinates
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
    queue: list = []
    rendered: list = []
    tip._post = lambda fn, what: queue.append(fn) or True  # type: ignore[method-assign]
    tip._show_result_on_ui_thread = lambda t, r, s, e: rendered.append((r, s))  # type: ignore[method-assign]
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


def test_final_result_supersedes_a_waiting_partial() -> None:
    tip, queue, rendered = _bare_tooltip()
    tip.show_result("翻譯", "partial", streaming=True)
    tip.show_result("翻譯", "final", elapsed=1.2)
    for fn in queue:
        fn()
    assert rendered == [("final", False)]
