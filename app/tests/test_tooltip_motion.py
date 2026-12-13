from __future__ import annotations

import pytest

import selection_tooltip as st


def test_resolve_motion_matches_the_page():
    # Same table as utils/__tests__/motion.test.ts (resolveMotion).
    assert st.resolve_motion("full", "midnight", False) == "full"
    assert st.resolve_motion("reduced", "midnight", False) == "reduced"
    assert st.resolve_motion("off", "midnight", False) == "off"
    assert st.resolve_motion("full", "midnight", True) == "reduced"
    assert st.resolve_motion("full", "contrast", False) == "reduced"
    assert st.resolve_motion("off", "contrast", True) == "off"
    assert st.resolve_motion(None, "midnight", False) == "full"
    assert st.resolve_motion("wild", "midnight", False) == "full"


def test_system_reduced_motion_is_a_bool():
    assert isinstance(st.system_reduced_motion(), bool)


def test_cubic_bezier_matches_css_curves():
    for curve in (st.EASE_IN, st.EASE_OUT, st.COMET_EASE):
        assert st.cubic_bezier(*curve, 0.0) == 0.0
        assert st.cubic_bezier(*curve, 1.0) == 1.0
        assert st.cubic_bezier(*curve, -1.0) == 0.0
        assert st.cubic_bezier(*curve, 2.0) == 1.0
    # A straight curve is linear.
    assert st.cubic_bezier(0.25, 0.25, 0.75, 0.75, 0.3) == pytest.approx(0.3, abs=1e-6)
    # CSS ease-out (0, 0, .58, 1) at .5, solved by hand from the curve's definition.
    assert st.cubic_bezier(*st.EASE_OUT, 0.5) == pytest.approx(0.6846, abs=1e-3)
    assert st.cubic_bezier(*st.EASE_IN, 0.5) < 0.5
    values = [st.cubic_bezier(*st.COMET_EASE, i / 50) for i in range(51)]
    assert values == sorted(values)


@pytest.mark.parametrize(
    "spring",
    [st.SPRING, st.GLIDE, st.BOUNCY, (100.0, 20.0), (100.0, 40.0)],  # under, critically, over damped
)
def test_spring_step_solves_the_spring_exactly(spring):
    k, c = spring
    assert st.spring_step(5.0, -2.0, 0.0, k, c) == (5.0, -2.0)
    # Against a numerical solution of x'' = -k x - c x' (RK4, 0.1 ms steps).
    x, v, dt = 5.0, -2.0, 1e-4

    def acc(x_: float, v_: float) -> float:
        return -k * x_ - c * v_

    for _ in range(3000):  # 0.3 s
        k1x, k1v = v, acc(x, v)
        k2x, k2v = v + k1v * dt / 2, acc(x + k1x * dt / 2, v + k1v * dt / 2)
        k3x, k3v = v + k2v * dt / 2, acc(x + k2x * dt / 2, v + k2v * dt / 2)
        k4x, k4v = v + k3v * dt, acc(x + k3x * dt, v + k3v * dt)
        x += (k1x + 2 * k2x + 2 * k3x + k4x) * dt / 6
        v += (k1v + 2 * k2v + 2 * k3v + k4v) * dt / 6
    ex, ev = st.spring_step(5.0, -2.0, 0.3, k, c)
    assert ex == pytest.approx(x, abs=1e-6) and ev == pytest.approx(v, abs=1e-5)
    # And it comes to rest.
    x, v = st.spring_step(5.0, -2.0, 10.0, k, c)
    assert abs(x) < 1e-6 and abs(v) < 1e-5


def test_springs_overshoot_like_the_page_springs():
    def peak(spring):
        return max(st.spring_progress(i / 1000, spring) for i in range(1000))

    assert st.spring_progress(0.0) == 0.0
    assert peak(st.SPRING) == pytest.approx(1.049, abs=0.01)  # --spring, ~5 % past
    assert peak(st.GLIDE) < 1.02  # --glide, ~1 %
    assert peak(st.BOUNCY) == pytest.approx(1.157, abs=0.015)  # --bouncy, ~16 %
    # At rest (within 1 %) by the durations the page uses.
    assert st.spring_progress(st.SPRING_S) == pytest.approx(1.0, abs=0.01)
    assert st.spring_progress(st.BOUNCY_S, st.BOUNCY) == pytest.approx(1.0, abs=0.01)


def test_spring_curve_is_exact_at_its_ends():
    assert st.spring_curve(-0.5) == 0.0
    assert st.spring_curve(0.0) == 0.0
    assert st.spring_curve(1.0) == 1.0
    assert st.spring_curve(3.0) == 1.0
    assert st.spring_curve(0.5) == pytest.approx(st.spring_progress(0.5 * st.SPRING_S))


def test_spring_value_keeps_its_speed_when_retargeted_and_settles():
    sv = st.SpringValue(0.0, st.GLIDE, now=0.0)
    sv.set_target(100.0, 0.0)
    x1, v1 = sv.state(0.05)
    assert 0.0 < x1 < 100.0 and v1 > 0.0
    # Sent somewhere else mid-way: no jump, same speed, then it curves over.
    sv.set_target(-50.0, 0.05)
    x2, v2 = sv.state(0.05)
    assert x2 == pytest.approx(x1) and v2 == pytest.approx(v1)
    assert not sv.settled(0.06)
    assert sv.settled(2.0)
    # Settled means snapped exactly onto the target from then on.
    assert sv.value(2.5) == -50.0
    sv.snap(7.0, 3.0)
    assert sv.value(3.5) == 7.0 and sv.settled(3.5)


def test_press_scale_squeezes_holds_and_springs_back():
    d = st.PRESS_SCALE
    assert st.press_scale(-0.01, d) == 1.0
    assert st.press_scale(0.0, d) == 1.0
    assert d < st.press_scale(st.PRESS_IN_S / 2, d) < 1.0
    assert st.press_scale(st.PRESS_IN_S, d) == d
    assert st.press_scale((st.PRESS_IN_S + st.PRESS_HOLD_S) / 2, d) == d
    # Back on the bouncy spring: a little past full size, then exactly at rest.
    back = [st.press_scale(st.PRESS_HOLD_S + i / 200, d) for i in range(int(st.BOUNCY_S * 200))]
    assert max(back) > 1.0
    assert st.press_scale(st.PRESS_S, d) == 1.0


def test_pop_rect_grows_out_of_the_selection():
    rect = (100.0, 50.0, 200.0, 40.0)
    origin = (180.0, 100.0)  # the window opened above the selection
    assert st.pop_rect(rect, origin, 1.0, 12.0) == pytest.approx(rect)
    x, y, w, h = st.pop_rect(rect, origin, 0.0, 12.0)
    assert (w, h) == pytest.approx((200.0 * st.POP_SCALE, 40.0 * st.POP_SCALE))
    # Smaller around the origin, and moved toward it by the rise.
    assert x == pytest.approx(180.0 + (100.0 - 180.0) * st.POP_SCALE)
    assert y == pytest.approx(100.0 + (50.0 - 100.0) * st.POP_SCALE + 12.0)


def test_xfade_hands_over_from_the_old_view_to_the_new():
    assert st.xfade_alphas(0.0) == (1.0, 0.0)
    old, new = st.xfade_alphas(st.XFADE_IN_DELAY_S / 2)
    assert 0.0 < old < 1.0 and new == 0.0
    assert st.xfade_alphas(st.XFADE_OUT_S)[0] == 0.0
    assert st.xfade_alphas(st.XFADE_IN_DELAY_S + st.XFADE_IN_S + 0.001) == (0.0, 1.0)
    # The new view is in, and has stopped moving, when the change ends.
    assert st.view_in_rise(0.0) == 1.0
    assert st.view_in_rise(st.XFADE_S + 0.001) == 0.0
    assert st.XFADE_S >= st.XFADE_IN_DELAY_S + st.XFADE_IN_S
    # Reduced motion (no morph): the new view waits until the old one has gone.
    old, new = st.xfade_alphas(st.XFADE_OUT_S - 0.001, st.XFADE_OUT_S)
    assert old > 0.0 and new == 0.0
    assert st.xfade_alphas(st.XFADE_OUT_S, st.XFADE_OUT_S) == (0.0, 0.0)
    assert st.xfade_alphas(st.XFADE_OUT_S + st.XFADE_IN_S + 0.001, st.XFADE_OUT_S) == (0.0, 1.0)


def test_exit_shrinks_toward_the_selection_and_fades():
    assert st.exit_frame(0.0) == (1.0, 1.0)
    scale, alpha = st.exit_frame(st.EXIT_S)
    assert scale == pytest.approx(st.EXIT_SCALE) and alpha == 0.0
    assert st.exit_frame(st.EXIT_S / 2, shrink=False)[0] == 1.0
    # Ease-in: still mostly there halfway through.
    assert st.exit_frame(st.EXIT_S / 2)[1] > 0.5


def test_comet_crosses_the_track_every_period():
    left, right = st.comet_span(0.0)
    assert left == pytest.approx(-st.COMET_LEN) and right == pytest.approx(0.0)
    assert st.comet_span(st.COMET_PERIOD_S * 0.999)[0] == pytest.approx(1.0, abs=1e-3)
    assert st.comet_span(0.3) == pytest.approx(st.comet_span(0.3 + st.COMET_PERIOD_S))
    for i in range(20):
        left, right = st.comet_span(i * 0.07)
        assert right - left == pytest.approx(st.COMET_LEN)


def test_shimmer_light_moves_right_without_a_jump():
    w = 100.0
    span = st.SHIMMER_SPAN * w
    assert st.shimmer_shift(0.0, w) == pytest.approx(-span)
    # Left to right, steadily...
    shifts = [st.shimmer_shift(i * st.SHIMMER_PERIOD_S / 40, w) for i in range(40)]
    assert shifts == sorted(shifts)
    steps = [b - a for a, b in zip(shifts, shifts[1:])]
    assert max(steps) == pytest.approx(min(steps))
    # ...one whole tile of the repeating gradient per cycle, so the wrap shows the same
    # picture (the gradient tiles every `span` px).
    end = st.shimmer_shift(st.SHIMMER_PERIOD_S * (1 - 1e-9), w)
    assert end - st.shimmer_shift(0.0, w) == pytest.approx(span, abs=1e-3)
    assert st.shimmer_shift(0.4, w) == pytest.approx(st.shimmer_shift(0.4 + st.SHIMMER_PERIOD_S, w))


def test_mix_rgb_ends_middle_and_clamp():
    a, b = (0, 100, 255), (255, 0, 55)
    assert st.mix_rgb(a, b, 0.0) == a
    assert st.mix_rgb(a, b, 1.0) == b
    assert st.mix_rgb(a, b, 0.5) == (128, 50, 155)
    assert st.mix_rgb(a, b, -3.0) == a
    assert st.mix_rgb(a, b, 7.0) == b


def test_palettes_have_every_colour_the_toolbar_paints():
    for skin, pal in st.SKIN_PALETTES.items():
        for key in ("bg", "elevated", "hover", "border", "text", "muted", "accent", "accent_bg"):
            assert len(st.hex_rgb(pal[key])) == 3, (skin, key)
        assert isinstance(pal["light"], bool), skin
    assert st.hex_rgb("#1C1420") == (0x1C, 0x14, 0x20)


def test_window_edges_round_on_their_own():
    # Rounding the edges, not x and width: a still edge stays still while the other moves.
    edges = st.FloatingSelectionTooltip._rect_from_edges
    assert edges(10.4, 20.0, 110.4, 60.0) == (10, 20, 100, 40)
    assert edges(10.4, 20.0, 110.6, 60.0) == (10, 20, 101, 40)
    assert edges(10.6, 20.0, 110.6, 60.0) == (11, 20, 100, 40)
    assert st._round_up(65, 64) == 128 and st._round_up(64, 64) == 64


def test_chips_appear_one_after_another():
    assert st.chip_progress(0, 0.0) == 0.0
    # The first chip starts after the lead-in and is done one chip duration later.
    assert st.chip_progress(0, st.CHIP_LEAD_S) == 0.0
    assert st.chip_progress(0, st.CHIP_LEAD_S + st.CHIP_S) == 1.0
    # Each later chip starts one stagger step after the one before it.
    mid = st.CHIP_LEAD_S + st.CHIP_S / 2
    assert st.chip_progress(0, mid) > st.chip_progress(1, mid) > st.chip_progress(2, mid)
    # Chips after the ninth share the ninth's delay.
    assert st.chip_progress(10, 0.25) == st.chip_progress(8, 0.25)


def test_chips_duration_covers_the_last_chip():
    for count in (1, 3, 9, 11):
        end = st.chips_duration(count)
        assert st.chip_progress(count - 1, end) == 1.0
        assert st.chip_progress(count - 1, end - 0.01) < 1.0
    # The whole row is in within 0.7 s (the spring's own 0.41 s plus the stagger),
    # however many actions there are.
    assert st.chips_duration(11) < 0.7
