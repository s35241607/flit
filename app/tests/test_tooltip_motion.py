from __future__ import annotations

import inspect
import math
import re
from pathlib import Path

import pytest

import selection_tooltip as st
from word_card import WordCard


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


def test_a_run_with_nothing_new_for_a_minute_says_so():
    tip = object.__new__(st.FloatingSelectionTooltip)
    tip._streaming, tip._pending, tip._progress_at, tip._result_elapsed = True, True, 100.0, None
    tip._word, tip._drawn, tip._result_note = None, None, ""
    assert tip._result_suffix(100.0 + st.STALL_HINT_S - 1).startswith("思考中")
    assert tip._result_suffix(175.4) == "已 75 秒沒有新內容"
    tip._text_w = lambda _font, text: len(text) * 10
    assert tip._result_suffix(175.4, 80) == "已等 75 秒"  # beside a long action name
    tip._pending = False
    assert tip._result_suffix(175.4, 300) == "已 75 秒沒有新內容"
    tip._progress_at = 170.0  # words came
    assert tip._result_suffix(175.4).startswith("回覆中")
    tip._streaming, tip._result_elapsed = False, 80.0
    assert tip._result_suffix(900.0) == "80.0s"
    tip._result_note = "結果不完整：已達長度上限"  # an answer cut short: why, not how long
    assert tip._result_suffix(900.0) == "結果不完整：已達長度上限"
    tip._result_note = ""
    tip._word = WordCard(word="x")  # a dictionary entry says who wrote it
    assert tip._result_suffix(900.0) == "80.0s · AI 產生"
    assert tip._result_suffix(900.0, 60) == "80.0s"


def test_system_reduced_motion_is_a_bool():
    assert isinstance(st.system_reduced_motion(), bool)


def test_cubic_bezier_matches_css_curves():
    for curve in (st.EASE_IN, st.EASE_OUT, st.SHEEN_EASE):
        assert st.cubic_bezier(*curve, 0.0) == 0.0
        assert st.cubic_bezier(*curve, 1.0) == 1.0
        assert st.cubic_bezier(*curve, -1.0) == 0.0
        assert st.cubic_bezier(*curve, 2.0) == 1.0
    # A straight curve is linear.
    assert st.cubic_bezier(0.25, 0.25, 0.75, 0.75, 0.3) == pytest.approx(0.3, abs=1e-6)
    # CSS ease-out (0, 0, .58, 1) at .5, solved by hand from the curve's definition.
    assert st.cubic_bezier(*st.EASE_OUT, 0.5) == pytest.approx(0.6846, abs=1e-3)
    assert st.cubic_bezier(*st.EASE_IN, 0.5) < 0.5
    values = [st.cubic_bezier(*st.SHEEN_EASE, i / 50) for i in range(51)]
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


def test_beam_goes_round_once_a_period():
    assert st.beam_phase(0.0) == 0.0
    assert st.beam_phase(st.BEAM_PERIOD_S / 4) == pytest.approx(0.25)
    assert st.beam_phase(0.3) == pytest.approx(st.beam_phase(0.3 + st.BEAM_PERIOD_S))
    phases = [st.beam_phase(i * st.BEAM_PERIOD_S / 20) for i in range(20)]
    assert phases == sorted(phases)


def test_beam_swells_and_sinks_back_without_a_visible_step():
    assert st.beam_strength(0.0) == 0.0 and st.beam_strength(1.0) == 0.0
    assert st.beam_strength(st.BEAM_PEAK_U) == pytest.approx(1.0)
    values = [st.beam_strength(i / 200) for i in range(201)]
    peak = values.index(max(values))
    assert values[: peak + 1] == sorted(values[: peak + 1])
    assert values[peak:] == sorted(values[peak:], reverse=True)
    # A long tail, a short nose; neighbouring strokes of a result card stay close.
    assert st.BEAM_PEAK_U > 0.6
    steps = st.beam_steps(0.42 * 1800.0, 1.5)
    k = [0.0] + [st.beam_strength((i + 0.5) / steps) for i in range(steps)] + [0.0]
    assert max(abs(b - a) for a, b in zip(k, k[1:])) < 0.16
    assert steps <= st.BEAM_STEPS_MAX and st.beam_steps(10.0, 1.0) == 12


def test_beam_line_is_whole_pixels_inside_the_windows_border():
    assert st.beam_line(1.0, 1.0) == (1, 2)
    assert st.beam_line(1.5, 1.5) == (2, 2)
    assert st.beam_line(2.0, 2.0) == (2, 3)
    for scale in (0.7, 1.0, 1.25, 1.5, 2.0, 2.25):
        border, width = st.beam_line(scale, scale)
        assert border + width < round(8 * scale)  # inside every view's padding


def test_rounded_outline_pieces_follow_the_edge_clockwise():
    w, h, r = 100.0, 40.0, 8.0
    total = st.round_rect_perimeter(w, h, r)
    assert total == pytest.approx(2 * 84 + 2 * 24 + 2 * math.pi * 8)
    # The whole lap: four edges and four corners, as long as the perimeter.
    lap = st.outline_pieces(0.0, 0.0, w, h, r, 0.0, total)
    assert [p[0] for p in lap] == ["line", "arc"] * 4
    assert sum(st.piece_length(p) for p in lap) == pytest.approx(total)
    assert lap[0][1:] == pytest.approx((8.0, 0.0, 92.0, 0.0))  # top edge, left to right
    assert lap[1][4:] == pytest.approx((270.0, 90.0))  # top right corner
    # A corner's two ends (what a sliver too short for GDI+'s DrawArc is drawn as).
    assert st.arc_chord(lap[1]) == pytest.approx((92.0, 0.0, 100.0, 8.0))
    assert st.arc_chord(lap[7]) == pytest.approx((0.0, 8.0, 8.0, 0.0))
    assert lap[4][1:] == pytest.approx((92.0, 40.0, 8.0, 40.0))  # bottom edge, right to left
    # A stretch across the top right corner: the end of the top edge, the corner, the
    # start of the right edge.
    arc = math.pi * r / 2
    across = st.outline_pieces(0.0, 0.0, w, h, r, 84.0 - 5.0, 84.0 + arc + 5.0)
    assert [p[0] for p in across] == ["line", "arc", "line"]
    assert across[0][1:] == pytest.approx((87.0, 0.0, 92.0, 0.0))
    assert across[2][1:] == pytest.approx((100.0, 8.0, 100.0, 13.0))
    # Past the end of a lap it carries on from the start; before the start it wraps back.
    wrapped = st.outline_pieces(0.0, 0.0, w, h, r, total - 3.0, total + 3.0)
    assert [p[0] for p in wrapped] == ["arc", "line"]
    assert sum(st.piece_length(p) for p in wrapped) == pytest.approx(6.0)
    back = st.outline_pieces(0.0, 0.0, w, h, r, -3.0, 3.0)
    assert [p[0] for p in back] == ["arc", "line"]
    for a, b in zip(back, wrapped):
        assert a[1:] == pytest.approx(b[1:])
    # At most one lap, and nothing for an empty stretch.
    assert sum(st.piece_length(p) for p in st.outline_pieces(0, 0, w, h, r, 10.0, 10.0 + 3 * total)) == (
        pytest.approx(total)
    )
    assert st.outline_pieces(0.0, 0.0, w, h, r, 5.0, 5.0) == []
    # Square corners: no arcs.
    assert {p[0] for p in st.outline_pieces(0.0, 0.0, w, h, 0.0, 0.0, 280.0)} == {"line"}


def test_a_finished_run_fills_the_ring_then_fades_it():
    assert st.done_fill(0.0) == 0.0
    assert st.done_fill(st.BEAM_FILL_S) == 1.0
    assert 0.5 < st.done_fill(st.BEAM_FILL_S / 2) < 1.0  # ease-out: races ahead first
    # Full: the ring holds while it fills, then fades out by the end.
    assert st.done_strength(0.0, "full") == 1.0
    assert st.done_strength(st.BEAM_FILL_S, "full") == 1.0
    assert 0.0 < st.done_strength(st.BEAM_FILL_S + st.BEAM_FADE_S / 2, "full") < 1.0
    assert st.done_strength(st.done_duration("full"), "full") == pytest.approx(0.0)
    # Reduced: the beam only fades; off: gone at once.
    assert st.done_strength(0.0, "reduced") == 1.0
    assert st.done_strength(st.done_duration("reduced"), "reduced") == pytest.approx(0.0)
    assert st.done_strength(0.0, "off") == 0.0 and st.done_duration("off") == 0.0


def test_sheen_crosses_the_card_once():
    w = 400.0
    span = st.SHEEN_SPAN * w
    assert st.sheen_left(0.0, w) is None  # waits a moment
    assert st.sheen_left(st.SHEEN_DELAY_S, w) == pytest.approx(st.SHEEN_FROM * span)
    assert st.sheen_left(st.SHEEN_DELAY_S, w) + span < 0.0  # starts off the card
    end = st.sheen_left(st.SHEEN_DELAY_S + st.SHEEN_S, w)
    assert end == pytest.approx(st.SHEEN_TO * span) and end > w  # leaves it
    assert st.sheen_left(st.SHEEN_DELAY_S + st.SHEEN_S + 0.01, w) is None
    xs = [st.sheen_left(st.SHEEN_DELAY_S + st.SHEEN_S * i / 20, w) for i in range(21)]
    assert xs == sorted(xs)
    # Over before the ring has faded.
    assert st.SHEEN_DELAY_S + st.SHEEN_S <= st.done_duration("full")


def test_placeholder_lines_follow_the_selected_text():
    # A word: one short line; a sentence on one line: as long as it.
    assert st.skeleton_lines(20.0, 300.0) == [st.SKELETON_MIN]
    assert st.skeleton_lines(240.0, 300.0) == [pytest.approx(0.8)]
    assert st.skeleton_lines(300.0, 300.0) == [st.SKELETON_FULL]
    # Longer: full lines, then what is left.
    assert st.skeleton_lines(450.0, 300.0) == [st.SKELETON_FULL, pytest.approx(0.5)]
    assert st.skeleton_lines(610.0, 300.0) == [st.SKELETON_FULL, st.SKELETON_FULL, st.SKELETON_MIN]
    # Never more than the cap, the last one shorter.
    assert st.skeleton_lines(5000.0, 300.0) == [st.SKELETON_FULL, st.SKELETON_FULL, st.SKELETON_LAST]
    assert len(st.skeleton_lines(5000.0, 300.0, max_lines=2)) == 2
    assert st.skeleton_lines(0.0, 300.0) == [st.SKELETON_MIN]
    assert st.skeleton_lines(100.0, 0.0) == [st.SKELETON_MIN]


def test_placeholder_lines_pulse_between_dim_and_full():
    assert st.skeleton_pulse(0.0) == pytest.approx(0.45)
    assert st.skeleton_pulse(st.SKELETON_PULSE_S / 2) == pytest.approx(1.0)
    assert st.skeleton_pulse(0.3) == pytest.approx(st.skeleton_pulse(0.3 + st.SKELETON_PULSE_S))


def test_action_icons_map_to_glyphs():
    assert st.action_glyph("languages") == st.ACTION_GLYPHS["languages"]
    assert st.action_glyph(" Feather ") == st.ACTION_GLYPHS["feather"]
    assert st.action_glyph("no-such-icon") == st.ACTION_GLYPHS["sparkles"]
    assert st.action_glyph(None) == st.ACTION_GLYPHS["sparkles"]
    # Windows 10's icon font has no sparkle.
    assert st.action_glyph("sparkles", fluent=False) == "\ue734"
    assert st.action_glyph("languages", fluent=False) == st.ACTION_GLYPHS["languages"]
    # Every icon the settings offer (PresetsPane.vue iconOptions) has its own glyph.
    pane = Path(__file__).resolve().parents[1] / "ui_src" / "src" / "components" / "settings" / "PresetsPane.vue"
    block = re.search(r"const iconOptions = \[(.*?)\]", pane.read_text(encoding="utf-8"), re.S)
    assert block is not None
    offered = re.findall(r"'([a-z0-9-]+)'", block.group(1))
    assert offered and set(offered) <= set(st.ACTION_GLYPHS)


def test_the_bar_has_its_actions_above_and_the_rest_below():
    sc = lambda v: round(v * 1.5)  # noqa: E731
    chips, foot, rule, w, h = st.bar_layout([120, 160, 200], 90, [100, 90, 42], 2000, sc)
    assert len({r[1] for r in chips}) == 1 and chips[0][0] == sc(7) == w - chips[-1][0] - chips[-1][2]
    count, *buttons = foot
    assert count[0] == chips[0][0] and buttons[-1][0] + buttons[-1][2] == chips[-1][0] + chips[-1][2]
    assert max(r[1] + r[3] for r in chips) < rule < min(r[1] for r in foot) and h > foot[0][1] + foot[0][3]
    row = [count, *buttons]
    assert all(a[0] + a[2] < b[0] for a, b in zip(row, row[1:]))
    # One short action: the line below decides the width, and nothing in it touches.
    _c, foot, _r, w, _h = st.bar_layout([60], 90, [100, 90, 42], 2000, sc)
    assert foot[0][0] + foot[0][2] + sc(16) == foot[1][0] and foot[-1][0] + foot[-1][2] == w - sc(7)
    # A narrow screen: the actions wrap, the line stays one line under them.
    chips, foot, rule, w, _h = st.bar_layout([300] * 4, 90, [100, 90, 42], 700, sc)
    assert len({r[1] for r in chips}) == 2 and w <= 700 and rule > chips[-1][1] + chips[-1][3]
    # After a capture there is no second line, and without actions no hairline.
    assert st.bar_layout([120, 42], 0, [], 2000, sc)[1:3] == ([], -1)
    assert st.bar_layout([], 90, [42], 2000, sc)[2] == -1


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
        for key in ("bg", "elevated", "hover", "border", "text", "muted", "accent", "accent_bg", "accent_fg"):
            assert len(st.hex_rgb(pal[key])) == 3, (skin, key)
        assert isinstance(pal["light"], bool), skin
    assert st.hex_rgb("#1C1420") == (0x1C, 0x14, 0x20)


def test_text_on_the_accent_matches_the_page():
    # The primary chip's text is the page's --skin-accent-fg of the same theme.
    css = (Path(__file__).resolve().parents[1] / "ui_src" / "src" / "styles" / "main.css").read_text(encoding="utf-8")
    page: dict[str, str] = {}
    for block in re.finditer(r"([^{}]+)\{([^{}]*--skin-accent-fg:[^{}]*)\}", css):
        fg = re.search(r"--skin-accent-fg:\s*(#[0-9a-fA-F]{6})", block.group(2))
        for theme in re.findall(r"data-theme='([a-z-]+)'", block.group(1)):
            page[theme] = fg.group(1).upper()
    for skin, pal in st.SKIN_PALETTES.items():
        assert pal["accent_fg"].upper() == page[skin], skin


def test_colours_match_the_page():
    # Each palette's solid colours are the page's tokens of the same theme; the toolbar's
    # labels are .act-btn's (--text-secondary).
    css = (Path(__file__).resolve().parents[1] / "ui_src" / "src" / "styles" / "main.css").read_text(encoding="utf-8")
    tokens = {"bg": "--bg-surface", "elevated": "--bg-elevated", "text": "--text-primary",
              "muted": "--text-secondary", "accent": "--skin-accent", "danger": "--danger"}
    for skin, pal in st.SKIN_PALETTES.items():
        block = next(b.group(1) for b in re.finditer(r"\[data-theme='%s'\]\s*\{([^{}]*)\}" % skin, css)
                     if "--bg-surface:" in b.group(1))
        for key, token in tokens.items():
            value = re.search(re.escape(token) + r":\s*(#[0-9a-fA-F]{6})", block).group(1)
            assert pal[key].upper() == value.upper(), (skin, key)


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


def test_window_edges_settle_without_overshoot():
    peak = max(1.0 - st.spring_step(1.0, 0.0, i / 1000, *st.MORPH)[0] for i in range(1000))
    assert peak <= 1.001
    assert abs(st.spring_step(1.0, 0.0, st.MORPH_S, *st.MORPH)[0]) < 0.005
    assert st.view_in_rise(st.XFADE_S + 0.001) == pytest.approx(0.0, abs=0.005)


def test_the_circled_check_replaces_the_dot_circle_first():
    dot, ring, drawn, scale = st.check_frame(0.0)
    assert dot == 1.0 and ring == 0.0 and drawn == 0.0 and scale == st.CHECK_FROM_SCALE
    assert st.check_frame(st.CHECK_DOT_OUT_S)[0] == 0.0
    # The circle is well on its way before the check starts.
    _dot, ring, drawn, _scale = st.check_frame(st.CHECK_DELAY_S)
    assert ring > 0.6 and drawn == 0.0
    dot, ring, drawn, scale = st.check_frame(1.0)
    assert dot == 0.0 and ring == 1.0 and drawn == 1.0 and scale == pytest.approx(1.0, abs=0.01)
    # Room between the badge and the title.
    assert st.RESULT_TITLE_DIP - st.CHECK_INSET_DIP - st.CHECK_BADGE_DIP >= 6.0
    # Drawn in order: the short stroke first, then the long one.
    pts = st.check_points(0.0, 0.0, 10.0)
    first = st.polyline_part(pts, 0.2)
    assert len(first) == 1 and first[0][:2] == pts[0]
    whole = st.polyline_part(pts, 1.0)
    assert len(whole) == 2 and whole[1][2:] == pytest.approx(pts[2])
    assert st.polyline_part(pts, 0.0) == []


def test_ink_comes_out_of_the_background_into_the_text_colour():
    bg, text, accent = (0, 0, 0), (200, 200, 200), (100, 150, 255)
    assert st.ink_colour(0.0, bg, text, accent) == bg
    tint = st.mix_rgb(text, accent, st.INK_TINT)
    assert st.ink_colour(st.INK_S * st.INK_TINT_AT, bg, text, accent) == tint
    assert st.ink_colour(st.INK_S, bg, text, accent) == text


def test_ink_runs_follow_the_streamed_text():
    runs = st.next_ink_runs([], "", "Hello", 1.0)
    assert runs == [(0, 5, 1.0)]
    runs = st.next_ink_runs(runs, "Hello", "Hello world", 1.1)
    assert runs == [(0, 5, 1.0), (5, 11, 1.1)]
    # An earlier part changed shape: runs are cut back to the common prefix.
    runs = st.next_ink_runs(runs, "Hello world", "Hello there", 1.2)
    assert runs == [(0, 5, 1.0), (5, 6, 1.1), (6, 11, 1.2)]
    # Settled runs are dropped; the same text adds none.
    assert st.next_ink_runs(runs, "Hello there", "Hello there", 1.0 + st.INK_S + 0.3) == []


def test_line_ranges_follow_the_edit_control():
    text = "ab\r\ncd ef\r\n"
    # "cd ef" wrapped after the space: the space stays on the first line.
    assert st.line_ranges(text, [0, 4, 7, 11]) == [(0, 2), (4, 7), (7, 9), (11, 11)]
    # UTF-16 indexes past an emoji (two units) map back to Python indexes.
    emoji = "a\U0001F600b\r\nc"
    assert st.line_ranges(emoji, [0, 6]) == [(0, 3), (5, 6)]


def test_a_moved_toolbar_stays_inside_the_work_area():
    work = (0, 0, 1000, 800)
    assert st.clamp_to_work(100, 100, 300, 120, work, 8) == (100, 100)
    assert st.clamp_to_work(900, 790, 300, 120, work, 8) == (692, 672)
    assert st.clamp_to_work(-50, -50, 300, 120, work, 8) == (8, 8)



def _card(orig: bool) -> list:
    """A 480-wide result card at 100%; 原文 takes 60 px and a 6 px gap."""
    room = 66 if orig else 0
    rects = [
        (8, 8, 300, 26, {"kind": "status", "ax": "s"}),
        (440, 8, 26, 26, {"kind": "close", "ax": "r"}),
        (8, 40 + room, 464, 100, {"kind": "body", "ax": "s", "ay": "s"}),
        (8, 146 + room, 90, 26, {"kind": "retry", "ay": "b"}),
    ]
    if orig:
        rects.insert(2, (8, 40, 464, 60, {"kind": "orig_body", "ax": "s"}))
    return rects


@pytest.mark.parametrize("opening", [True, False])
def test_the_original_text_slides_without_moving_anything_sideways(opening):
    """The whole card used to shrink to 97% and grow back when 原文 was pressed."""
    rects = _card(opening)
    full = 66 if opening else 0
    for room in range(0, 67, 6):
        dy = room - full  # the window's height follows the same spring
        out = {it["kind"]: (x, y, w, h) for x, y, w, h, it in st.fold_rects(rects, 0, dy, room, 40, 6, 6)}
        assert out["status"] == (8, 8, 300, 26) and out["close"] == (440, 8, 26, 26)
        assert out["body"] == (8, 40 + room, 464, 100)  # moves down, keeps its size
        assert out["retry"] == (8, 146 + room, 90, 26)
        assert out.get("orig_body") == ((8, 40, 464, room - 6) if room > 6 else None)


def test_the_result_card_has_one_width():
    """Its width never comes from the answer: it followed the words as they came."""
    source = inspect.getsource(st.FloatingSelectionTooltip._show_result_on_ui_thread)
    width = next(line for line in source.splitlines() if line.strip().startswith("total_w ="))
    assert width.split("=", 1)[1].strip() == "max(header_w, footer_w, card_w)"
    lines = [line for line in source.splitlines() if "header_w =" in line or "footer_w =" in line]
    assert len(lines) == 2 and not any("result" in line or "text" in line for line in lines)


def test_the_toolbar_has_its_keys_on_the_buttons_and_no_second_time_in_a_hint():
    # DESIGN.md "Hints".
    assert st.button_hint({"label": "潤飾", "num": "2"}) == ("", "")
    assert st.button_hint({"label": "×", "hint": "關閉", "key": "Esc"}) == ("關閉", "Esc")
    source = inspect.getsource(st.FloatingSelectionTooltip._draw_view)
    assert 'it["num"]' in source and 'ICON_GLYPHS["enter"]' in source


def test_a_hint_stays_on_the_screen_and_away_from_the_selection():
    work, place = (0, 0, 1920, 1040), lambda b, above: st.place_hint(b, 200, 30, work, above, 8, 6)
    button = (900, 500, 1000, 530)
    assert place(button, True) == (850, 462)  # the toolbar above the selection: over the button
    assert place(button, False) == (850, 538)
    assert place((900, 10, 1000, 40), True)[1] == 48  # no room there: the other side
    assert place((900, 1000, 1000, 1030), False)[1] == 962
    assert place((0, 500, 60, 530), True)[0] == 6 and place((1880, 500, 1915, 530), True)[0] == 1714


def test_a_hint_waits_and_a_neighbour_follows_at_once(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(st, "_now", lambda: clock[0])

    class Timer:
        on = False

        def Start(self):  # noqa: N802
            self.on = True

        def Stop(self):  # noqa: N802
            self.on = False

    class Bubble:
        active = False

        def stop(self):
            self.active = False

    box = st.HintBox()
    box._timer, box._bubble = Timer(), Bubble()
    show = lambda: setattr(box._bubble, "active", True)  # noqa: E731
    box.plan(show)
    assert box._timer.on and not box.active
    show()
    box.plan(show)  # the next button
    assert box.active and not box._timer.on
    box.plan(None)  # one without a hint
    assert not box.active and not box._timer.on
    clock[0] += st.HINT_WARM_S + 0.1
    box.plan(show)
    assert box._timer.on and not box.active
    box.drop()  # a press, a key, hiding
    assert not box._timer.on


def test_a_changes_words_can_be_read_in_every_skin():
    for name, pal in st.SKIN_PALETTES.items():
        rgb = st.palette_rgb(pal)
        for tint in ("danger", "success", "muted"):
            for strength in (st.CHANGE_FILL, st.CHANGE_HOVER):
                ground = st.mix_rgb(rgb["elev"], rgb[tint], strength)
                ink = st.readable(rgb[tint], ground, rgb["text"])
                over, under = sorted((st._luminance(ink), st._luminance(ground)), reverse=True)
                assert (over + 0.05) / (under + 0.05) >= st.MIN_CONTRAST, (name, tint, strength)
