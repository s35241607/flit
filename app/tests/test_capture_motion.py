"""The capture picker's motion: every effect starts and ends where it should, so nothing
is left on the screen, and the marks and buttons never move sideways."""
from __future__ import annotations

import capture_motion as m

def test_the_picker_fades_in_and_out_whole() -> None:
    came = [m.open_alpha(m.OPEN_S * i / 20) for i in range(21)]
    assert came[0] == 0.0 and came == sorted(came) and abs(came[-1] - 1.0) < 1e-6
    left = [m.leave_alpha(m.LEAVE_S * i / 20) for i in range(21)]
    assert left[0] == 1.0 and left == sorted(left, reverse=True) and abs(left[-1]) < 1e-6
    assert m.open_alpha(9.0) == came[-1] and m.leave_alpha(9.0) == left[-1]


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
