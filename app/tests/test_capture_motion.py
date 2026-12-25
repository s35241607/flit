"""The capture picker's motion: every effect starts and ends where it should, so nothing
is left on the screen, and the marks and buttons never move sideways."""
from __future__ import annotations

import math

import capture_motion as m

SCREEN = (0, 0, 3840, 2160)


def test_the_opening_covers_the_screen_from_any_point() -> None:
    for centre in ((0, 0), (1900, 1000), (3839, 2159)):
        full = m.reach(centre, SCREEN)
        assert all(math.dist(centre, c) <= full for c in ((0, 0), (3840, 0), (0, 2160), (3840, 2160)))
    radii = [m.open_radius(m.OPEN_S * i / 20, 2000.0) for i in range(20)]
    assert radii[0] == 0.0 and radii == sorted(radii) and max(radii) <= 2000.0
    assert m.open_radius(m.OPEN_S, 2000.0) is None


def test_leaving_closes_in_to_nothing() -> None:
    radii = [m.leave_radius(m.LEAVE_S * i / 20, 2000.0) for i in range(21)]
    assert radii[0] == 2000.0 and abs(radii[-1]) < 1e-6
    assert radii == sorted(radii, reverse=True)
    assert m.leave_radius(9.0, 2000.0) == radii[-1]


def test_the_flash_only_fades() -> None:
    alphas = [m.flash_alpha(m.FLASH_S * i / 10) for i in range(11)]
    assert alphas[0] == m.FLASH and alphas == sorted(alphas, reverse=True) and alphas[-1] == 0.0
    assert m.flash_alpha(-1.0) == 0.0


def test_the_scan_crosses_the_whole_box_once() -> None:
    box = (100, 200, 500, 700)
    assert m.scan_band(-0.01, box) is None and m.scan_band(m.SCAN_S, box) is None
    first, last = m.scan_band(0.0, box), m.scan_band(m.SCAN_S * 0.9999, box)
    assert first is not None and last is not None
    assert first[1] <= box[1] + 1 and last[0] >= box[3] - 1


def test_the_panel_and_handles_come_to_rest_exactly() -> None:
    assert m.panel_frame(0.0) == (m.PANEL_FROM, 0.0)
    assert m.panel_frame(m.SPRING_S) == (1.0, 1.0)
    assert abs(m.panel_frame(m.SPRING_S * 0.99)[0] - 1.0) < 0.002
    for order in range(8):
        assert m.handle_size(0.0, order) == 0.0
        assert abs(m.handle_size(m.HANDLES_S, order) - 1.0) < 0.01


def test_a_mark_that_grows_keeps_what_was_drawn() -> None:
    old = (10, 10, 100, 30)
    wipes = m.carry_wipes({}, [old], 1.0)
    assert wipes[old] == (1.0, 10)
    # Long done; the same line now reaches one word further.
    longer, other = (10, 9, 160, 31), (10, 50, 90, 70)
    later = m.carry_wipes(wipes, [longer, other], 5.0)
    assert later[longer] == (5.0, 100)  # only the new word is wiped in
    assert later[other] == (5.0, 10)  # another line starts at its left
    assert m.carry_wipes(later, [longer], 6.0) == {longer: (5.0, 100)}  # unchanged: not restarted
    # Half drawn: goes on from there; made shorter: never past its new end.
    half = m.carry_wipes({old: (5.0, 10)}, [longer], 5.0 + m.WIPE_S / 2)[longer][1]
    assert 10 < half < 100
    assert m.carry_wipes(wipes, [(10, 10, 60, 30)], 5.0)[(10, 10, 60, 30)][1] == 60
