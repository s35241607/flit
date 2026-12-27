"""After a part of the screen is boxed: which words count, changing the box, where the
panel goes on any monitor, and what is drawn on the picture."""
from __future__ import annotations

import ast
import collections
import ctypes
import io
import itertools
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import capture_marks as cm
import capture_look
import capture_snap as snap
import screen_capture as sc
import screen_text
from capture_answer import Answer
from capture_style import COLOURS, FIRST, TEAL, clean
from selection_tooltip import HINT_TEXT_DIP

LINE = [("Send", (10, 10, 50, 30)), ("it", (56, 10, 70, 30)), ("today", (76, 10, 130, 30))]


def _words(lines: list) -> list[str]:
    return [w for line in lines for w, _r in line]


def test_only_words_mostly_in_the_box_count() -> None:
    kept, bars = sc.boxed_words([LINE], (0, 0, 200, 100), [])
    assert _words(kept) == ["Send", "it", "today"] and len(bars) == 1
    kept, bars = sc.boxed_words([LINE], (0, 0, 95, 100), [])  # cuts through "today"
    assert _words(kept) == ["Send", "it"] and bars[0][2] < 76
    assert sc.boxed_words([LINE], (0, 25, 200, 100), []) == ([], [])  # only their feet


def test_words_under_mosaic_are_not_read_or_marked() -> None:
    kept, bars = sc.boxed_words([LINE], (0, 0, 200, 100), [(54, 5, 72, 35)])
    assert _words(kept) == ["Send", "today"] and len(bars) == 2
    # A part of a word showing beside the mosaic does not give it away.
    assert _words(sc.boxed_words([LINE], (0, 0, 200, 100), [(90, 5, 140, 35)])[0]) == ["Send", "it"]


def test_english_lines_come_from_the_english_reading() -> None:
    zh = [[("PIease", (0, 0, 50, 20)), ("t0", (60, 0, 80, 20))], [("請", (0, 40, 20, 60)), ("API", (30, 40, 60, 60))]]
    en = [[("Please", (0, 1, 50, 19)), ("to", (60, 1, 80, 19))], [("aA", (0, 40, 20, 60)), ("API", (30, 40, 60, 60))]]
    assert screen_text.lines_text(screen_text.with_english_lines(zh, en)) == "Please to\n請 API"
    assert screen_text.with_english_lines(zh, []) == zh


@pytest.mark.parametrize(
    ("text", "count"),
    [("The deployment rolled back.", 27), ("請把 API 調成 30 秒，謝謝。", 18), ("two\nlines\r\n", 8), ("", 0), ("，。!", 3), ("𠮷😀", 2)],
)
def test_count_chars(text: str, count: int) -> None:
    assert screen_text.count_chars(text) == count


def test_changing_the_box() -> None:
    bounds, box = (0, 0, 800, 600), (100, 100, 300, 200)
    assert sc.resized(box, "se", 50, 20, bounds) == (100, 100, 350, 220)
    assert sc.resized(box, "w", 250, 9, bounds) == (300, 100, 350, 200)  # past the other edge
    assert sc.moved(box, -500, 900, bounds) == (0, 500, 200, 600)  # stops at the edges, same size
    assert [sc.handle_at(box, p, 8) for p in ((98, 102), (300, 200), (200, 99), (302, 150), (200, 150), (90, 150))] == [
        "nw", "se", "n", "e", "", "",
    ]


@pytest.mark.parametrize("new", [
    (100, 100, 350, 200), (100, 100, 260, 230), (140, 90, 340, 190), (100, 150, 300, 200), (290, 190, 310, 260),
])
def test_only_what_a_drag_changes_is_painted(new: sc.Rect) -> None:
    old, out, corner = (100, 100, 300, 200), 4, 24
    parts = sc.moved_sides(old, new, out, corner)

    def looks(box: sc.Rect, x: int, y: int) -> str:
        l, t, r, b = box
        if l <= x < r and t <= y < b:
            return "bright"
        near = (x < l + corner - out or x >= r - corner + out) and (y < t + corner - out or y >= b - corner + out)
        if l - 1 <= x < r + 1 and t - 1 <= y < b + 1 or (near and l - out <= x < r + out and t - out <= y < b + out):
            return "line"
        return "dim"

    for x in range(80, 380, 3):
        for y in range(80, 280, 3):
            if looks(old, x, y) != looks(new, x, y):
                assert any(p[0] <= x < p[2] and p[1] <= y < p[3] for p in parts), (x, y)
    assert sc.moved_sides(old, old, out, corner) == []


def test_all_of_a_small_box_is_painted_when_it_changes() -> None:
    """Its corners are as long as half of it, so those of the sides that stay change too."""
    assert sc.moved_sides((100, 80, 118, 140), (100, 80, 124, 140), 4, 17) == [(96, 76, 128, 144)]
    assert sc.moved_sides((100, 80, 118, 140), (100, 80, 118, 140), 4, 17) == []


def test_a_paint_between_two_frames_shows_the_box_of_the_last_frame(monkeypatch: pytest.MonkeyPatch) -> None:
    """With the newer box, the part Windows asked for kept its edges when the drag turned back."""
    for name in ("System", "System.Drawing", "System.Drawing.Drawing2D"):
        monkeypatch.setitem(sys.modules, name, MagicMock())
    gdi = MagicMock()
    monkeypatch.setattr(sc, "_gdi32", gdi)
    picker = sc.RegionPicker(lambda: None)
    picker._pump = MagicMock()
    picker._bright = picker._shown = SimpleNamespace(hdc="bright")
    picker._dim = SimpleNamespace(hdc="dim")
    picker._screen, picker._scale, picker._accent = (0, 0, 800, 600), 1.0, (0, 120, 255)
    picker._line, picker._border, picker._hint, picker._panel = 1, 3, None, None
    for name in ("_paint_words", "_paint_size", "_invalidate"):
        monkeypatch.setattr(picker, name, lambda *_a: None)
    monkeypatch.setattr(picker, "_size_rect", lambda box: (box[0], box[1], box[0] + 104, box[1] + 24))
    monkeypatch.setattr(picker, "_paint_region", lambda _region: None)

    def lit() -> sc.Rect:
        gdi.BitBlt.reset_mock()
        picker._paint(MagicMock(), SimpleNamespace(X=0, Y=0, Width=800, Height=600))
        x, y, w, h = next(c.args[1:5] for c in gdi.BitBlt.call_args_list if c.args[5] == "bright")
        return x, y, x + w, y + h

    first = (100, 80, 300, 220)
    picker._form, picker._box, picker._drag = MagicMock(), first, ("size", (300, 220), first, "se")
    picker._set_box((100, 80, 240, 260))
    assert lit() == first
    picker._set_box((100, 80, 420, 225))
    assert lit() == first
    picker._slide_box()  # the frame
    assert lit() == (100, 80, 420, 225)


@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5, 2.0])
@pytest.mark.parametrize("work", [(0, 0, 1366, 728), (-1920, -300, 0, 740), (2560, -400, 3640, 1472), (0, 0, 3840, 2088)])
def test_panel_stays_on_the_monitor_and_off_the_box(work: sc.Rect, scale: float) -> None:
    left, top, right, bottom = work
    scale = min(scale, (right - left) / (sc.PANEL_W + 24))
    w, h, gap = round(sc.PANEL_W * scale), round(sc.PANEL_H * scale), round(12 * scale)
    xs, ys = (0.0, 0.03, 0.3, 0.6, 0.97, 1.0), (0.0, 0.05, 0.4, 0.7, 0.95, 1.0)
    for (x0, x1), (y0, y1) in itertools.product(itertools.combinations(xs, 2), itertools.combinations(ys, 2)):
        box = (
            round(left + x0 * (right - left)), round(top + y0 * (bottom - top)),
            round(left + x1 * (right - left)), round(top + y1 * (bottom - top)),
        )
        x, y = sc.panel_place(box, w, h, work, gap)
        assert left <= x and x + w <= right and top <= y and y + h <= bottom, (box, x, y)
        covers = x < box[2] and x + w > box[0] and y < box[3] and y + h > box[1]
        room = bottom - box[3] >= h + 2 * gap or box[1] - top >= h + 2 * gap
        assert not (covers and room), (box, x, y)


@pytest.mark.parametrize("scale", [0.7, 1.0, 1.25, 1.5, 2.25])
def test_the_panel_is_as_wide_as_the_result_card_and_its_buttons_fit(scale: float) -> None:
    from selection_tooltip import RESULT_W_DIP

    assert sc.PANEL_W == RESULT_W_DIP
    picker = sc.RegionPicker(lambda: None)
    picker._scale = scale
    # Noto Sans TC: a CJK character is as wide as the font size.
    picker._use_look = lambda: type("L", (), {"measure": lambda _s, text: (round(len(text) * 13 * scale), 0)})()
    edge, places = round(10 * scale), []
    for picker._asking in (False, True):
        picker._lay_out_panel()
        rects = [r for r, _name in picker._buttons]
        for r in rects:
            assert r[0] >= edge and r[2] <= round(sc.PANEL_W * scale) - edge and r[3] <= round(sc.PANEL_H * scale)
        for a, b in itertools.combinations(rects, 2):
            assert a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1], (a, b)
        places.append({n: r for r, n in picker._buttons})
    # Opening the questions moves nothing that stays.
    for other in places[1:]:
        assert all(other[n] == r for n, r in places[0].items() if n in other)
    # The strip of a tool is the panel's lower part: the tools stay on the same pixels.
    low = round(sc.PANEL_H * scale) - round(sc.STRIP_H * scale)
    picker._asking, picker._tool = False, "text"
    picker._lay_out_panel()
    strip = {n: r for r, n in picker._buttons}
    assert {"select", "translate", "hide", "image"} <= strip.keys() and not {"close", "more"} & strip.keys()
    for n, r in strip.items():
        assert r[0] >= edge and r[2] <= round(sc.PANEL_W * scale) - edge and 0 <= r[1] < r[3] <= round(sc.STRIP_H * scale)
        assert places[0][n] == (r[0], r[1] + low, r[2], r[3] + low)


def test_keys_are_in_the_hints_and_not_on_the_buttons() -> None:
    """DESIGN.md "Hints": the panel's buttons do not carry their keys, the hint beside them does."""
    for row in (sc.ACTIONS, sc.QUESTIONS):
        for (name, _label, _icon), key in zip(row, ("Enter", "2", "3", "4"), strict=True):
            assert sc.TOOL_HINTS[name][1] == key
    assert sc.TOOL_HINTS["hide"][1] == "H"

    picker = sc.RegionPicker(lambda: None)
    picker._scale, picker._private = 1.0, [(0, 0, 1, 1)]
    width = lambda text: round(sum(13 if ord(ch) > 0x2E80 else 7.5 for ch in text))  # noqa: E731
    rgb = dict.fromkeys(("bg", "text", "muted", "accent", "accent_fg", "accent_hover", "warning"), (0, 0, 0))
    picker._look = type("L", (), {"rgb": rgb, "fluent": True, "measure": lambda _s, text: (width(text), 0)})()
    picker._use_look = lambda: picker._look
    for picker._asking in (True, False):
        row = sc.QUESTIONS if picker._asking else sc.ACTIONS
        picker._lay_out_panel()
        places = {n: r for r, n in picker._buttons}
        for action in row:
            texts: list = []
            # (not the primary one: its fill needs GDI+)
            picker._draw_chip(None, texts, places[action[0]], action, False, True, 0.0, 0.0)
            assert [t[1] for t in texts if t[0] != "icon"] == [action[1]]
    texts = []
    picker._draw_hide(None, texts, places["hide"], 0.0)
    assert [t[1] for t in texts] == ["遮住 1 處個資"]
    # Every button of the panel has one, in one line that is never cut.
    for picker._tool in ("", "text"):
        picker._lay_out_panel()
        for _r, name in picker._buttons:
            text, _key = picker._tip_of(name)
            assert text, name
            assert width(text) <= HINT_TEXT_DIP


def test_the_hint_stands_beside_its_button_and_goes_with_it() -> None:
    picker = sc.RegionPicker(lambda: None)
    picker._scale, picker._panel_zoom, picker._pump, picker._tip = 1.0, 1.0, MagicMock(), MagicMock()
    picker._look = SimpleNamespace(rgb={}, light=False, measure=lambda text: (len(text) * 13, 0), text=None, scale=1.0)
    picker._use_look = lambda: picker._look
    picker._screen, picker._work, picker._panel_at = (-1920, 0, 1920, 1080), (1920, 0, 3840, 1040), (2000, 500)
    picker._buttons, picker._hover = [((10, 94, 80, 124), "translate")], "translate"
    picker._show_tip()
    args = picker._tip.put.call_args
    assert args.args == ("AI 看圖翻譯", "Enter", (90, 594, 160, 624), (0, 0, 1920, 1040)) and args.kwargs["above"]
    picker._selected, picker._text = (0, 2), "文字"
    assert picker._tip_of("copy") == ("複製選取的文字", "3") and picker._tip_of("speak") == ("朗讀選取的文字", "2")
    picker._unfolded = True
    assert picker._tip_of("more") == ("收合文字", "")
    assert picker._tip_of("in:mix") == ("自訂顏色與吸色", "") and picker._tip_of("in:c:#E5484D") == ("", "")
    picker._hide_panel()
    picker._tip.drop.assert_called()


@pytest.mark.parametrize("lines", [1, 2, 9, 300])
def test_the_words_start_at_the_top_of_a_tall_panel(lines: int) -> None:
    picker = sc.RegionPicker(lambda: None)
    picker._scale, picker._work = 1.5, (0, 0, 2560, 1400)
    picker._layout = lambda: SimpleNamespace(line_h=29, height=lines * 29)
    picker._text = "x"
    start = picker._words_origin()
    assert 0 < start[1] - picker._field()[1] < 29
    for picker._taller in (30, 400, 900):  # unfolded or pulled: nothing moves
        assert picker._words_origin() == start
        assert start[1] + picker._words_shown() <= picker._field()[3]


def test_a_pulled_panel_keeps_the_other_edges_and_its_least_size() -> None:
    was, least, room = (700, 400, 1180, 578), (480, 178), (8, 8, 1912, 1032)
    assert sc.stretched(was, "se", 100, 50, least, room) == (700, 400, 1280, 628)
    assert sc.stretched(was, "nw", -100, -50, least, room) == (600, 350, 1180, 578)
    assert sc.stretched(was, "nw", 300, 300, least, room) == was == sc.stretched(was, "se", -300, -300, least, room)
    assert sc.stretched(was, "se", 9000, 9000, least, room) == (700, 400, 1912, 1032)
    assert sc.stretched(was, "nw", -9000, -9000, least, room) == (8, 8, 1180, 578)


@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5, 2.0])
def test_the_panel_is_pulled_to_a_size_and_keeps_it(monkeypatch: pytest.MonkeyPatch, scale: float) -> None:
    work = (0, 0, 2560, 1400)
    monkeypatch.setattr(sc, "region_anchor", lambda _r: {
        "workLeft": 0, "workTop": 0, "workRight": work[2], "workBottom": work[3], "dpi": 96 * scale})
    monkeypatch.setattr(sc, "Card", lambda w, h, *_a, **_k: SimpleNamespace(
        w=w, h=h, dispose=lambda: None, room=lambda x, y: (x, y, x + w, y + h)))
    picker = sc.RegionPicker(lambda: None)
    look = SimpleNamespace(measure=lambda text, *_a, **_k: (len(text) * 13, 17))
    picker._look = look
    picker._use_look = lambda: look
    picker._pump = MagicMock()
    picker._form = MagicMock()
    picker._cursors = {name: name for name in ("nw", "ne", "se", "sw", "n", "s", "e", "w", "text", "move", "hand", "")}
    for name in ("_draw_panel", "_invalidate", "_measure_lines", "_arrow_cursor"):
        monkeypatch.setattr(picker, name, lambda *_a, **_k: None)
    monkeypatch.setattr(picker, "_layout", lambda: SimpleNamespace(line_h=17, height=40 * 17))
    monkeypatch.setattr(sc.RegionPicker, "_on_words", lambda _self, _p: False)
    monkeypatch.setattr(sc._user32, "GetDoubleClickTime", lambda: 500)
    picker._box, picker._editing = (900, 100, 1500, 300), True
    picker._put_panel()
    (x, y), w, h = picker._panel_at, picker._panel.w, picker._panel.h
    assert picker._stretch_at((x + w // 2, y + h // 2)) == "" and picker._stretch_at((x + w, y + h)) == "se"

    def pull(start: tuple[int, int], *steps: tuple[int, int]) -> None:
        picker._press_at(start)
        for p in steps:
            picker._move_to(p)
            picker._stretch()  # the frame
        picker._release_at(steps[-1] if steps else start)

    pull((x + w, y + h), (x + w + 50, y + h + 40), (x + w + 210, y + h + 330))
    assert picker._panel_at == (x, y) and (picker._panel.w, picker._panel.h) == (w + 210, h + 330)
    assert picker._unfolded and picker._drag is None and picker._words_shown() >= 330
    # Every button is inside, and those of the right end went along.
    assert all(r[2] <= w + 210 and r[3] <= h + 330 for r, _n in picker._buttons)
    assert next(r for r, n in picker._buttons if n == "image")[2] == w + 210 - picker._sc(10)
    pull((x, y + 60), (x - 30, y + 90))  # the left edge alone: the height stays
    assert picker._panel_at == (x - 30, y) and (picker._panel.w, picker._panel.h) == (w + 240, h + 330)
    # The chevron still folds it, at the same width, and opens it to the same size.
    picker._command("more")
    assert (picker._panel.w, picker._panel.h) == (w + 240, h)
    picker._command("more")
    assert (picker._panel.w, picker._panel.h) == (w + 240, h + 330)
    kept = clean(picker._styles)["panel"]
    assert kept["open"] == 1 and abs(kept["wide"] * scale - w - 240) <= scale and abs(kept["more"] * scale - 330) <= scale
    # Another box: as large, inside the screen. With a tool on it is the strip and has no edges to pull.
    picker._dragged_to = None
    picker._set_box((100, 900, 700, 1300))
    picker._put_panel()
    x, y = picker._panel_at
    assert picker._panel.h > h and x >= 0 and y >= 0 and x + picker._panel.w <= work[2] and y + picker._panel.h <= work[3]
    picker._tool = "pen"
    picker._put_panel()
    assert picker._panel.h == picker._sc(sc.STRIP_H) and picker._stretch_at((picker._panel_at[0], picker._panel_at[1] + 30)) == ""
    picker._tool = ""
    picker._put_panel()
    # A double click on an edge: its own size again.
    edge = picker._panel_at[0] + picker._panel.w, picker._panel_at[1] + picker._panel.h // 2
    pull(edge)
    assert picker._panel.w == w + 240  # a click alone changes nothing
    pull(edge)
    assert (picker._panel.w, picker._panel.h) == (w, h) and clean(picker._styles)["panel"]["open"] == 0


@pytest.mark.parametrize("box", [(100, 100, 700, 300), (100, 700, 700, 1000), (0, 0, 1900, 1040), (700, 20, 900, 1030)])
@pytest.mark.parametrize("more", [30, 300, 5000])
def test_unfolding_the_words_moves_nothing_away_from_the_box(box: sc.Rect, more: int) -> None:
    work, w, h, gap = (0, 0, 1920, 1040), 480, 178, 12
    at = sc.panel_place(box, w, h, work, gap)
    (x, y), tall = sc.panel_unfold(box, at, h, more, work, gap)
    assert x == at[0] and h < tall <= 3 * h and y >= 0 and y + tall <= work[3]
    if box == (100, 100, 700, 300):
        assert y == at[1]  # below the box: its top stays
    if box == (100, 700, 700, 1000):
        assert y + tall == at[1] + h  # above it: its bottom stays


class _Font:
    """Every character 10 wide (Chinese 20), lines 24 high."""

    def font_for(self, text: str) -> str:
        return "label"

    def char_ends(self, text: str, font: str = "label") -> list[int]:
        ends, at = [], 0
        for ch in text:
            at += 20 if capture_look._wide(ch) else 10
            ends.append(at)
        return ends

    def measure(self, _text: str) -> tuple[int, int]:
        return 20, 24


def _laid_out(text: str, width: int = 200) -> capture_look.TextLayout:
    return capture_look.TextLayout(_Font(), text, width)


@pytest.mark.parametrize("text", [
    "還沒推送，請執行指令並等待它完成。", "one two three four five six seven", "C:\\Users\\Test\\AppData\\Local\\Programs\\Flit",
    "混合 mixed 文字 with words 和標點。", "", "a\n\nb",
])
def test_wrapping_loses_nothing_and_fits(text: str) -> None:
    words = _laid_out(text)
    assert "".join(text[a:b] for a, b in words.lines) == text.replace("\n", "")
    for (a, b), ends in zip(words.lines, words._ends):
        assert not ends or ends[len(text[a:b].rstrip()) - 1] <= 200
        assert text[a:b][:1] not in tuple("，。、")


def test_a_place_in_the_words_and_what_it_covers_agree() -> None:
    text = "還沒推送，請執行指令並等待完成\nstopping pythonw.exe"
    words = _laid_out(text)
    for i, (a, b) in enumerate(words.lines):
        left = 0
        for k in range(a, b):
            right = words._ends[i][k - a]
            assert words.index_at(left + 1, i * 24 + 3) == k and words.index_at(right - 1, i * 24 + 3) == k + 1
            assert words.rects(k, k + 1) == [(left, i * 24, right, i * 24 + 24)]
            left = right
    assert words.index_at(999, 999) == len(text) and words.index_at(-5, -5) == 0
    assert words.rects(3, 3) == [] and len(words.rects(0, len(text))) == len(words.lines)


def test_words_and_lines_to_click_on() -> None:
    text = "還沒推送，請執行 deploy_local.ps1\nPID 40556"
    words = _laid_out(text)
    pick = lambda at, find: text[slice(*find(at))]  # noqa: E731
    assert pick(1, words.word_at) == "還沒推送" and pick(4, words.word_at) == "，"
    assert pick(text.index("local"), words.word_at) == "deploy_local" and pick(len(text), words.word_at) == "40556"
    assert pick(3, words.paragraph_at) == text.split("\n")[0] and pick(len(text), words.paragraph_at) == "PID 40556"


def test_copying_takes_the_selected_part_and_keeps_the_panel(monkeypatch: pytest.MonkeyPatch) -> None:
    copied: list[str] = []
    monkeypatch.setattr(sc, "set_clipboard_text", lambda text: copied.append(text) or True)
    picker = sc.RegionPicker(lambda: None)
    left: list[str] = []
    monkeypatch.setattr(picker, "_go", lambda *_a: left.append("left"))
    picker._box, picker._editing, picker._text = (0, 0, 90, 90), True, "還沒推送，請執行"
    picker._select(5, 3)  # dragged backwards
    assert picker._key("C", ctrl=True, shift=False) and copied == ["送，"]
    picker._finish("copy")
    assert copied == ["送，", "送，"] and not left
    picker._key("A", ctrl=True, shift=False)
    assert picker._selection() == picker._text
    picker._key("Escape", ctrl=False, shift=False)
    assert picker._selection() == "" and not left  # the first Esc only clears it
    picker._key("Escape", ctrl=False, shift=False)
    assert left


def test_keys_change_only_what_a_mark_has() -> None:
    picker = sc.RegionPicker(lambda: None)
    shown = {}
    for picker._tool in ("", *cm.TOOLS):
        shown[picker._tool] = picker._offered("colour")
        assert picker._offered("undo") and picker._offered("translate") and not picker._offered("delete")
        assert picker._offered("style") == (picker._tool == "text")
    assert shown == {t: t not in ("", "mosaic", "spotlight") for t in ("", *cm.TOOLS)}
    picker._tool, picker._chosen = "", _mark("arrow", (0, 0), (50, 0))
    assert picker._offered("colour") and picker._offered("delete") and picker._offered("again")


def _mark(kind: str, *points: tuple[int, int], width: float = 4, text: str = "") -> cm.Mark:
    return cm.Mark(kind, "#EF4444", width, list(points), text, (80, 30) if kind == "text" else (0, 0))


def test_the_mark_under_the_pointer() -> None:
    marks = cm.Marks()
    marks.add(_mark("rect", (10, 10), (210, 110)))
    marks.add(_mark("mosaic", (300, 10), (400, 60), width=16))
    marks.add(_mark("arrow", (10, 200), (110, 200)))
    marks.add(_mark("text", (300, 200), width=24, text="看這裡"))
    marks.add(_mark("number", (105, 200), width=26))  # over the arrow's end

    def kind(x: int, y: int) -> str:
        found = marks.at((x, y), 5)
        return found.kind if found else ""

    assert kind(12, 60) == "rect" and kind(100, 60) == ""  # what the box goes around stays free
    assert kind(350, 30) == "mosaic" and kind(50, 204) == "arrow" and kind(50, 215) == ""
    assert kind(320, 215) == "text" and kind(390, 215) == ""
    assert kind(105, 200) == "number"  # the one on top


def test_a_spotlight_lies_under_the_other_marks() -> None:
    marks = cm.Marks()
    marks.add(_mark("arrow", (20, 50), (90, 50)))
    marks.add(_mark("spotlight", (10, 10), (210, 110), width=0))  # drawn around the arrow
    arrow, spot = marks.done
    assert marks.at((50, 52), 5) is arrow and marks.at((150, 90), 5) is spot and marks.at((300, 50), 5) is None
    assert marks.dims and marks.spots() == [(10, 10, 210, 110)] and marks.spots(but=spot) == []
    assert marks.hidden() == []  # words around it can be read


def test_moving_changing_and_deleting_are_undone() -> None:
    marks = cm.Marks()
    a, b = _mark("rect", (0, 0), (50, 50)), _mark("pen", (5, 5), (9, 9))
    marks.add(a)
    marks.add(b)
    moved = marks.swap(a, a.moved(10, -3))
    assert marks.done == [moved, b] and moved.rect == (10, -3, 60, 47) and a.rect == (0, 0, 50, 50)
    marks.remove(moved)
    assert marks.done == [b] and not marks.has(moved) and not marks.has(None)
    assert marks.undo() and marks.undo() and marks.done == [a, b]
    assert marks.redo() and marks.has(moved) and marks.can_redo
    for _ in range(5):  # the arrow keys: one step back
        moved = marks.swap(moved, moved.moved(1, 0), nudge="move")
    assert moved.rect[0] == 15 and not marks.can_redo
    marks.swap(moved, cm.replace(moved, width=6), nudge="size")  # another sort: a step of its own
    assert marks.undo() and marks.done[0].rect[0] == 15 and marks.done[0].width == 4
    assert marks.undo() and marks.done[0].rect[0] == 10


def test_steps_are_numbered_in_order() -> None:
    marks = cm.Marks()
    for i in range(3):
        marks.add(_mark("number", (i * 40, 0), width=26))
        marks.add(_mark("rect", (0, 0), (9, 9)))
    assert [m.text for m in marks.done if m.kind == "number"] == ["1", "2", "3"]
    marks.remove(marks.done[2])
    assert [(m.points[0][0], m.text) for m in marks.done if m.kind == "number"] == [(0, "1"), (80, "2")]
    marks.undo()
    assert [m.text for m in marks.done if m.kind == "number"] == ["1", "2", "3"]


def test_sizes_go_one_step_at_a_time() -> None:
    for kind, sizes in cm.SIZES_DIP.items():
        assert list(sizes) == sorted(set(sizes)) and FIRST[kind]["size"] in sizes
        assert cm.next_size(kind, sizes[0], -1) == sizes[0] and cm.next_size(kind, sizes[-1], 1) == sizes[-1]
        size, seen = sizes[0], [sizes[0]]
        while cm.next_size(kind, size, 1) != size:
            size = cm.next_size(kind, size, 1)
            seen.append(size)
        assert seen == list(sizes)
    # A dragged text lies between two; it shows as 24, so + always shows another number.
    assert cm.next_size("text", 23.6, 1) == 28 and cm.next_size("text", 24.4, -1) == 20
    assert cm.next_size("marker", 90, 1) == 90  # along very large words


def _sizing(monkeypatch: pytest.MonkeyPatch) -> sc.RegionPicker:
    monkeypatch.setattr(sc, "text_size", lambda text, height: (round(len(text) * height), round(height * 1.3)))
    picker = sc.RegionPicker(lambda: None)
    picker._box, picker._editing = (0, 0, 1000, 600), True
    for name in ("_redraw_marks", "_draw_panel"):
        monkeypatch.setattr(picker, name, lambda *_a, **_k: None)
    monkeypatch.setattr(picker, "_invalidate", lambda *_a: None)
    return picker


def test_the_wheel_and_the_keys_change_the_size(monkeypatch: pytest.MonkeyPatch) -> None:
    picker = _sizing(monkeypatch)
    picker._wheel((50, 50), 120)  # nothing it could change
    assert picker._styles == clean(None)
    picker._tool = "arrow"
    for delta in (40, 40, 40, 240, -60):  # a touchpad sends parts of a notch
        picker._wheel((50, 50), delta)
    assert picker._look_now()["size"] == 8 and picker._styles["text"]["size"] == 24
    picker._tool = "rect"
    assert picker._look_now()["size"] == 8  # the lines share theirs
    picker._tool, picker._chosen = "", cm.Mark("text", "#E0555A", 24, [(100, 100)], "看這裡", (72, 31), fill="#FFFFFF")
    picker._marks.add(picker._chosen)
    picker._key("Oem6", ctrl=False, shift=False)
    picker._key("Oem6", ctrl=False, shift=False)
    assert picker._chosen.width == 32 == picker._styles["text"]["size"] and picker._chosen.size == (96, 42)
    assert picker._marks.undo() and picker._marks.done[0].width == 24  # both at once


def test_the_corner_of_a_text_sets_its_size(monkeypatch: pytest.MonkeyPatch) -> None:
    picker = _sizing(monkeypatch)
    sizes = cm.SIZES_DIP["text"]
    for fill in ("#FFFFFF", ""):
        mark = cm.Mark("text", "#E0555A", 24, [(100, 100)], "看這裡", (72, 31), fill=fill)
        (_l, _t, r, b), at = mark.label(), mark.handles()["se"]
        assert at == (r, b) and mark.pulled(0, 0) == 24
        assert mark.pulled(r - 100, b - 100) == pytest.approx(48)  # twice as far, twice as high
        assert mark.pulled(-500, -500) == 0
        picker._chosen = picker._live = mark
        picker._pull_text(r - 100, b - 100)
        now = picker._live
        assert picker._look_now()["size"] == 48 and now.points == mark.points and now.size == (144, 62)
        assert abs(now.label()[2] - (2 * r - 100)) <= 2 and abs(now.label()[3] - (2 * b - 100)) <= 2
        picker._pull_text(-500, -500)
        assert picker._look_now()["size"] == sizes[0]
        picker._pull_text(9000, 9000)
        assert picker._look_now()["size"] == sizes[-1]
    # Its dot can always be reached, also when the text runs out of the box.
    picker._live, picker._chosen = None, cm.replace(mark, points=[(980, 590)])
    assert picker._grips(picker._chosen) == {"se": (1000, 600)} and picker._grip_at((998, 598)) == "se"


def test_edges_show_the_colour_on_any_picture() -> None:
    for colour in (*COLOURS, TEAL):
        edge = cm.edge_of(colour)
        light = sum(edge) / 3 > 200
        assert light == cm.is_dark(colour)  # white around dark colours, a dark tone around light ones
    assert cm.edge_width(2) == 1 and 1.5 < cm.edge_width(12) < 2


BOX = (0, 0, 1000, 600)


def test_a_mark_is_reshaped_by_its_handles() -> None:
    rect = _mark("rect", (100, 100), (200, 160))
    assert rect.handles() == {
        "nw": (100, 100), "ne": (200, 100), "se": (200, 160), "sw": (100, 160),
        "n": (150, 100), "e": (200, 130), "s": (150, 160), "w": (100, 130),
    }
    assert rect.reshaped("n", (400, 40), BOX).rect == (100, 40, 200, 160)  # a side goes one way only
    assert rect.reshaped("w", (250, 999), BOX).rect == (200, 100, 250, 160)
    assert rect.reshaped("ne", (260, 40), BOX).rect == (100, 40, 260, 160)
    assert rect.reshaped("nw", (300, 200), BOX).rect == (200, 160, 300, 200)  # past the other corner
    arrow = _mark("arrow", (100, 100), (200, 100))
    assert arrow.reshaped("from", (90, 150), BOX).points == [(90, 150), (200, 100)]
    assert arrow.reshaped("to", (210, 190), BOX).points == [(100, 100), (210, 190)]
    assert _mark("pen", (0, 0), (9, 9)).handles() == {} == _mark("number", (5, 5)).handles()


def test_shift_draws_squares_and_even_arrows() -> None:
    assert cm.evened("rect", (100, 100), (180, 130), BOX) == (180, 180)
    assert cm.evened("rect", (100, 100), (90, 40), BOX) == (40, 40)
    assert cm.evened("arrow", (100, 100), (200, 108), BOX) == (200, 100)
    x, y = cm.evened("arrow", (100, 100), (190, 210), BOX)
    assert x == y
    assert cm.evened("rect", (950, 100), (999, 500), BOX) == (1000, 150)  # still a square at the edge


def test_a_number_has_its_note_beside_it() -> None:
    mark = cm.Mark("number", "#EF4444", 26, [(100, 100)], "1", (80, 18), note="先登入")
    right, left = mark.label(), cm.replace(mark, style="left").label()
    assert right[0] > 113 and left[2] < 87 and right[2] - right[0] == left[2] - left[0] > 80
    assert mark.hit((right[2] - 2, 100), 5) and not cm.replace(mark, note="").hit((right[2] - 2, 100), 5)
    picker = sc.RegionPicker(lambda: None)
    picker._box = (0, 0, 180, 200)
    assert picker._sided(mark).style == "left"
    picker._box = (60, 0, 400, 200)
    assert picker._sided(cm.replace(mark, style="left")).style == ""


ZH = [("請把", (10, 50, 50, 70)), ("報告", (54, 50, 94, 70)), ("，", (94, 50, 114, 70)), ("寄出", (114, 50, 154, 70))]


def test_the_word_a_click_takes() -> None:
    lines = [LINE, ZH]
    assert snap.word_at(lines, (60, 20), 3) == (56, 10, 70, 30)
    assert snap.word_at(lines, (30, 60), 3) == (10, 50, 94, 70)  # Chinese up to its punctuation
    assert snap.word_at(lines, (150, 60), 3) == (114, 50, 154, 70)
    assert snap.word_at(lines, (300, 20), 3) is None and snap.word_at([], (5, 5), 3) is None


def test_the_highlighter_follows_the_lines() -> None:
    lines = [LINE, ZH]
    assert snap.selected(lines, (12, 20), (60, 14), 3) == [(10, 10, 70, 30)]
    assert snap.selected(lines, (60, 14), (12, 20), 3) == [(10, 10, 70, 30)]  # drawn backwards
    assert snap.selected(lines, (80, 20), (35, 60), 3) == [(76, 10, 130, 30), (10, 50, 50, 70)]
    assert snap.selected(lines, (400, 300), (60, 14), 3) == []  # not begun on a word: a free line
    width, points = snap.strokes([(76, 10, 130, 30), (10, 30, 50, 50)], 2, (0, 0, 131, 100))
    assert width == 20 and points == [(74, 20), (131, 20), (8, 40), (52, 40)]  # no dark band between


def test_a_box_goes_around_whole_words_and_never_shrinks() -> None:
    lines = [LINE]
    assert snap.grown(lines, (30, 12, 100, 26), 2) == (8, 8, 132, 32)
    assert snap.grown(lines, (48, 0, 78, 40), 2) == (48, 0, 78, 40)  # it only brushes the words beside
    assert snap.grown(lines, (200, 200, 260, 240), 2) == (200, 200, 260, 240)


def _drawing(tool: str) -> sc.RegionPicker:
    picker = _picker_with_panel((0, 0, 1920, 1040), (360, 392))
    picker._lines = [[("deploy", (400, 200, 480, 220)), ("now", (488, 200, 530, 220))]]
    picker._add_mark = lambda mark, drawn=False: picker._marks.add(mark)
    picker._redraw_marks = lambda but=None: None
    picker._set_tool(tool)
    return picker


@pytest.mark.parametrize("tool", snap.TOOLS)
def test_a_click_marks_the_word(tool: str) -> None:
    picker = _drawing(tool)
    picker._press_at((420, 210))
    picker._release_at((421, 210))
    (mark,) = picker._marks.done
    l, _t, r, _b = mark.outline()
    assert mark.kind == tool and l <= 400 and 480 <= r < 488 and picker._chosen is mark
    picker._free = True  # Alt: a click is no mark
    picker._press_at((510, 210))
    picker._release_at((510, 210))
    assert len(picker._marks.done) == 1


def test_a_drag_follows_the_words_unless_alt_is_held() -> None:
    picker = _drawing("mosaic")
    for free, right in ((False, 531), (True, 510)):
        picker._free = free
        picker._press_at((430, 205))
        picker._move_to((510, 215))
        picker._release_at((510, 215))
        assert picker._marks.done[-1].rect[2] >= right
    assert picker._marks.done[-1].rect == (430, 205, 510, 215)


def test_the_handle_of_the_last_mark_is_taken_with_its_tool_on() -> None:
    picker = _drawing("arrow")
    picker._press_at((600, 300))
    picker._move_to((700, 300))
    picker._release_at((700, 300))
    picker._press_at((702, 301))
    picker._move_to((752, 331))
    picker._release_at((752, 331))
    assert [m.points for m in picker._marks.done] == [[(600, 300), (750, 330)]]
    picker._press_at((650, 200))  # elsewhere: the next one
    picker._move_to((690, 240))
    picker._release_at((690, 240))
    assert len(picker._marks.done) == 2 and picker._tool == "arrow"
    picker._key("Return", ctrl=False, shift=False)
    assert picker._tool == "" and picker._chosen is None


def test_another_one_stays_in_the_box() -> None:
    picker = _drawing("")
    picker._marks.add(_mark("rect", (850, 340), (890, 370)))
    picker._choose(picker._marks.done[0])
    picker._key("D", ctrl=True, shift=False)
    assert [m.rect for m in picker._marks.done] == [(850, 340, 890, 370), (832, 322, 872, 352)]
    assert picker._chosen is picker._marks.done[1]


def test_the_highlighter_straightens() -> None:
    assert cm.straight((0, 0), (200, 20)) == (200, 0)
    assert cm.straight((0, 0), (10, -200)) == (0, -200)
    assert cm.straight((0, 0), (100, 90)) == (100, 90)


def test_what_looks_private_until_it_is_covered() -> None:
    found = [[(10, 10, 60, 30), (66, 10, 120, 30)], [(10, 210, 90, 230)]]
    assert sc.private_boxes(found, (0, 0, 200, 100), [], 3) == [(7, 7, 124, 34)]  # the other is outside
    assert sc.private_boxes(found, (0, 0, 20, 100), [], 3) == [(7, 7, 124, 34)]  # the edge cuts it
    assert sc.private_boxes(found, (0, 0, 200, 300), [(7, 7, 62, 34)], 3) == [(7, 7, 124, 34), (7, 207, 94, 234)]
    assert sc.private_boxes(found, (0, 0, 200, 100), [(7, 7, 124, 34)], 3) == []


def test_covering_what_is_private_is_one_step(monkeypatch: pytest.MonkeyPatch) -> None:
    picker = sc.RegionPicker(lambda: None)
    picker._box, picker._read_box, picker._editing = (0, 0, 400, 100), (0, 0, 400, 100), True
    picker._lines = [[("Call", (10, 10, 50, 30)), ("0912-345-678", (60, 10, 180, 30)), ("a@b.com", (200, 10, 270, 30))]]
    picker._found = sc.find_private(picker._lines)
    picker._redraw_marks = picker._mark_words
    picker._mark_words()
    assert picker._offered("hide") and len(picker._private) == 2
    picker._key("H", ctrl=False, shift=False)
    assert picker._text == "Call" and not picker._offered("hide") and "再檢查" in picker._note
    assert all(m.kind == "mosaic" and m.width >= m.rect[3] - m.rect[1] for m in picker._marks.done)  # one tile high
    assert picker._marks.undo() and picker._marks.done == []


def test_questions_take_the_place_of_the_actions(monkeypatch: pytest.MonkeyPatch) -> None:
    picker = _picker_with_panel((0, 0, 1920, 1040), (360, 392))
    picker._swap_buttons = lambda: None
    done: list[str] = []
    monkeypatch.setattr(picker, "_finish", lambda name, _path="": done.append(name))
    monkeypatch.setattr(picker, "_ask", done.append)
    monkeypatch.setattr(picker, "_go", lambda *_a: done.append("left"))
    press = lambda key: picker._key(key, ctrl=False, shift=False)  # noqa: E731
    press("D4")
    assert picker._asking and not done
    press("Escape")
    assert not picker._asking and not done
    for key in ("D4", "D2", "D4", "Return"):
        press(key)
        picker._asking = picker._asking and key == "D4"
    press("D4")
    press("D4")
    assert done == ["table", "explain", "ask"]


def test_a_mark_is_moved_and_deleted_not_the_box() -> None:
    picker = _picker_with_panel((0, 0, 1920, 1040), (360, 392))
    redrawn: list = []
    picker._redraw_marks = lambda but=None: redrawn.append(but)
    picker._marks.add(_mark("arrow", (400, 200), (500, 200)))
    old = picker._marks.done[0]
    picker._press_at((450, 201))
    picker._move_to((451, 202))  # a hand that shakes
    assert picker._chosen is old and picker._live is None
    picker._move_to((480, 231))
    picker._release_at((480, 231))
    assert picker._box == (300, 100, 900, 380) and picker._marks.done[0].points == [(430, 230), (530, 230)]
    assert redrawn == [old, None] and picker._chosen is picker._marks.done[0]
    picker._key("Right", ctrl=False, shift=False)
    assert picker._marks.done[0].points[0] == (431, 230) and picker._box == (300, 100, 900, 380)
    picker._key("Delete", ctrl=False, shift=False)
    assert picker._marks.done == []
    # With a tool on a press draws, also over another mark; a number is taken by its own tool.
    picker._marks.add(_mark("number", (600, 200), width=26))
    picker._tool = "arrow"
    assert picker._mark_at((600, 200)) is None
    picker._tool = "number"
    assert picker._mark_at((600, 200)) is picker._marks.done[0]


def test_undo_and_redo() -> None:
    marks = cm.Marks()
    a = cm.Mark("rect", "#EF4444", 4, [(0, 0), (50, 50)])
    b = cm.Mark("mosaic", "#EF4444", 16, [(60, 40), (10, 5)])
    marks.add(a)
    marks.add(b)
    assert marks.hidden() == [(10, 5, 60, 40)]
    assert marks.undo() and marks.done == [a] and marks.hidden() == []
    assert marks.redo() and marks.done == [a, b]
    marks.undo()
    marks.add(a)
    assert not marks.redo()  # a new mark ends what could be redone
    assert marks.undo() and marks.undo() and not marks.undo()


def test_a_click_draws_nothing() -> None:
    for kind in ("rect", "arrow", "mosaic", "spotlight"):
        assert not cm.Mark(kind, "#EF4444", 4, [(5, 5)]).drawn()
    assert cm.Mark("arrow", "#EF4444", 4, [(5, 5), (60, 5)]).drawn()
    assert not cm.Mark("mosaic", "#EF4444", 4, [(5, 5), (60, 5)]).drawn()  # no height
    assert not cm.Mark("spotlight", "#EF4444", 0, [(5, 5), (60, 5)]).drawn()
    assert not cm.Mark("text", "#EF4444", 24, [(5, 5)], "  ").drawn()


@pytest.mark.parametrize("length", [5, 20, 300])
def test_arrow_head_never_passes_its_start(length: int) -> None:
    end, head = cm.arrow_shape((0, 0), (length, 0), 7)
    assert head[0] == (length, 0)
    assert min(x for x, _y in head) >= 0 and 0 <= end[0] <= length


def test_picture_for_file_and_clipboard() -> None:
    image = pytest.importorskip("PIL.Image")
    picture = image.new("RGB", (31, 7), (200, 10, 30))
    assert image.open(io.BytesIO(sc.picture_file(picture, ".JPG"))).format == "JPEG"
    png, dib = sc.picture_for_clipboard(picture)
    assert image.open(io.BytesIO(png)).getpixel((3, 3)) == (200, 10, 30)
    assert int.from_bytes(dib[:4], "little") == 40  # a BITMAPINFOHEADER, not a BMP file
    whole = b"BM" + (14 + len(dib)).to_bytes(4, "little") + bytes(4) + (54).to_bytes(4, "little") + dib
    assert image.open(io.BytesIO(whole)).getpixel((3, 3)) == (200, 10, 30)


def _picker_with_panel(work: tuple, at: tuple[int, int]) -> sc.RegionPicker:
    picker = sc.RegionPicker(lambda: None)
    picker._scale, picker._work, picker._screen = 1.0, work, (0, 0, work[2], work[3])
    picker._box, picker._editing, picker._panel_at = (300, 100, 900, 380), True, at
    picker._panel = type("P", (), {"w": 480, "h": 178, "room": lambda _s, x, y: (x, y, x + 480, y + 178)})()
    picker._draw_panel = lambda: None
    picker._hover_at = lambda _p: None
    return picker


def test_the_panel_is_dragged_by_its_empty_parts() -> None:
    picker = _picker_with_panel((0, 0, 1920, 1040), (360, 392))
    picker._text, picker._selected = "還沒推送", (1, 3)
    picker._on_words = lambda _p: False
    picker._press_at((400, 400))
    picker._move_to((402, 402))  # a hand that shakes
    assert picker._panel_at == (360, 392)
    picker._move_to((500, 300))
    assert picker._panel_at == picker._dragged_to == (460, 292)
    picker._move_to((402, 402))  # once it moves it follows every pixel
    assert picker._panel_at == (362, 394)
    picker._move_to((5000, 5000))
    picker._release_at((5000, 5000))
    assert picker._panel_at == (1920 - 8 - 480, 1040 - 8 - 178)
    assert picker._box == (300, 100, 900, 380) and picker._selected == (1, 3) and picker._drag is None


def test_a_click_on_the_panel_moves_nothing() -> None:
    picker = _picker_with_panel((0, 0, 1920, 1040), (360, 392))
    picker._text, picker._selected = "還沒推送", (1, 3)
    picker._on_words = lambda _p: False
    picker._press_at((400, 400))
    picker._release_at((401, 401))
    assert picker._panel_at == (360, 392) and picker._dragged_to is None and picker._selection() == ""
    # On the words the same press selects, as before.
    pressed: list = []
    picker._on_words = lambda _p: True
    picker._press_words = lambda p, extend: pressed.append(p)
    picker._press_at((400, 440))
    assert pressed == [(400, 440)] and picker._drag is None


def test_a_dragged_panel_unfolds_from_its_top_edge() -> None:
    box, work = (300, 600, 900, 800), (0, 0, 1920, 1040)
    assert sc.panel_unfold(box, (360, 300), 178, 100, work, 8) == ((360, 200), 278)  # above the box
    assert sc.panel_unfold(box, (360, 300), 178, 100, work, 8, True) == ((360, 300), 278)
    (_x, y), tall = sc.panel_unfold(box, (360, 854), 178, 100, work, 8, True)  # no room below
    assert y + tall == 1032 and tall == 278


class _Pixels:
    """A surface in plain memory, one grey value a pixel."""

    def __init__(self, w: int, h: int, ground: int = 0) -> None:
        self.w, self.h, self.hdc, self.gone = w, h, self, False
        self.data = ctypes.create_string_buffer(bytes([ground]) * (w * h * 4), w * h * 4)
        self.bits = ctypes.addressof(self.data)

    def at(self, x: int, y: int) -> int:
        return self.data.raw[(y * self.w + x) * 4]

    def fill(self, r: tuple, value: int) -> None:
        for y in range(r[1], r[3]):
            ctypes.memset(self.bits + (y * self.w + r[0]) * 4, value, (r[2] - r[0]) * 4)

    def dispose(self) -> None:
        self.gone = True


class _Gdi:
    @staticmethod
    def BitBlt(dst: _Pixels, x: int, y: int, w: int, h: int, src: _Pixels, sx: int, sy: int, _how: int) -> int:
        for row in range(h):
            ctypes.memmove(dst.bits + ((y + row) * dst.w + x) * 4, src.bits + ((sy + row) * src.w + sx) * 4, w * 4)
        return 1

    @staticmethod
    def GdiFlush() -> int:
        return 1


SCREEN, DIMMED, MARK = 200, 110, 250


def _spotlighting(monkeypatch: pytest.MonkeyPatch) -> sc.RegionPicker:
    """A picker on a small screen in memory; a mark is a flat patch."""
    monkeypatch.setattr(sc, "_gdi32", _Gdi)
    monkeypatch.setattr(sc, "_Surface", _Pixels)
    monkeypatch.setattr(sc, "draw_on_surface", lambda surf, mark, _make: surf.fill(mark.rect, MARK))
    picker = _picker_with_panel((0, 0, 160, 100), (0, 0))
    picker._panel_at, picker._box = None, (10, 10, 150, 90)
    picker._bright, picker._dim, picker._shown = (_Pixels(160, 100, v) for v in (SCREEN, DIMMED, SCREEN))
    picker._mark_words = lambda: None
    picker._invalidate = lambda *_a: None
    return picker


def _on_screen(picker: sc.RegionPicker) -> bytes:
    window = _Pixels(160, 100)
    picker._paint_picture(window, (0, 0, 160, 100), picker._box)
    return sc.RegionPicker._cut(window, picker._box).tobytes()


def _drag(picker: sc.RegionPicker, *points: tuple[int, int]) -> None:
    picker._press_at(points[0])
    for p in points[1:]:
        picker._move_to(p)


def test_a_spotlight_dims_the_rest_in_the_window_and_in_the_picture(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("PIL.Image")
    picker = _spotlighting(monkeypatch)
    picker._marks.add(_mark("rect", (20, 70), (30, 80)))
    picker._redraw_marks()
    picker._key("S", ctrl=False, shift=False)
    assert picker._tool == "spotlight"
    _drag(picker, (40, 30), (41, 31))
    assert picker._undimmed is None  # a click so far: nothing dims
    picker._move_to((80, 60))
    dragging = _on_screen(picker)
    picker._release_at((80, 60))
    shown = picker._shown
    assert _on_screen(picker) == dragging  # letting go changes nothing
    assert [shown.at(*p) for p in ((40, 30), (79, 59), (39, 30), (80, 59), (60, 60))] == [SCREEN] * 2 + [DIMMED] * 3
    assert shown.at(25, 75) == MARK  # the other marks are not dimmed
    _drag(picker, (100, 30), (120, 50))  # a second one: both are bright, the rest is dimmed once
    picker._release_at((120, 50))
    assert [shown.at(*p) for p in ((50, 40), (110, 40), (90, 40))] == [SCREEN, SCREEN, DIMMED]

    picked: list[sc.Picked] = []
    picker._on_pick = picked.append
    monkeypatch.setattr(picker, "_go", lambda then: then())
    for action in ("image", "save"):  # what is copied and saved is what the window shows
        picker._finish(action, "x.png")
    assert [p.picture.size for p in picked] == [(140, 80)] * 2
    assert all(p.picture.tobytes() == _on_screen(picker) for p in picked)
    assert picked[0].picture.getpixel((0, 0)) == (DIMMED,) * 3 and picked[0].picture.getpixel((40, 30)) == (SCREEN,) * 3


def test_a_spotlight_is_moved_reshaped_and_undone(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("PIL.Image")
    picker = _spotlighting(monkeypatch)
    picker._set_tool("spotlight")
    _drag(picker, (40, 30), (80, 60))
    picker._release_at((80, 60))
    picker._set_tool("")
    lit, shown = picker._undimmed, picker._shown
    _drag(picker, (60, 45), (70, 50))  # taken anywhere in it
    dragging = _on_screen(picker)
    picker._release_at((70, 50))
    assert picker._marks.done[0].rect == (50, 35, 90, 65) and _on_screen(picker) == dragging
    assert (shown.at(45, 40), shown.at(85, 60)) == (DIMMED, SCREEN)
    _drag(picker, (90, 65), (100, 75))  # by its corner
    dragging = _on_screen(picker)
    picker._release_at((100, 75))
    assert picker._marks.done[0].rect == (50, 35, 100, 75) and _on_screen(picker) == dragging
    for rect in ((50, 35, 90, 65), (40, 30, 80, 60)):
        picker._command("undo")
        assert picker._marks.done[0].rect == rect and shown.at(rect[0], rect[1]) == SCREEN
    picker._command("undo")
    assert _on_screen(picker) == bytes([SCREEN]) * (140 * 80 * 3)
    assert picker._undimmed is None and lit.gone  # the second picture is not kept for nothing
    picker._command("redo")
    assert (shown.at(50, 40), shown.at(100, 80)) == (SCREEN, DIMMED)
    picker._choose(picker._marks.done[0])
    picker._key("Delete", ctrl=False, shift=False)
    assert shown.at(100, 80) == SCREEN


def test_a_spotlight_given_up_leaves_nothing_dimmed(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("PIL.Image")
    picker = _spotlighting(monkeypatch)
    picker._set_tool("spotlight")
    plain = _on_screen(picker)
    _drag(picker, (40, 30), (80, 60))
    assert _on_screen(picker) != plain
    picker._back()  # Esc while the button is down
    assert _on_screen(picker) == plain and picker._marks.done == []
    _drag(picker, (40, 30), (80, 60))
    picker._release_at((41, 60))  # back to no width
    assert _on_screen(picker) == plain and picker._marks.done == [] and picker._undimmed is None


def test_no_attribute_takes_the_name_of_a_method() -> None:
    """`self._lit = None` hid the method `_lit`: "'NoneType' object is not callable" at the
    first drawing of the panel."""
    taken = []
    for file in Path(sc.__file__).parent.glob("*.py"):
        for cls in (n for n in ast.walk(ast.parse(file.read_text(encoding="utf-8"))) if isinstance(n, ast.ClassDef)):
            methods = {
                f.name for f in cls.body if isinstance(f, ast.FunctionDef)
                and not any("property" in ast.unparse(d) or ".setter" in ast.unparse(d) for d in f.decorator_list)
            }
            taken += [
                f"{file.name}: {cls.name}.{n.attr}" for n in ast.walk(cls)
                if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store) and n.attr in methods
                and isinstance(n.value, ast.Name) and n.value.id == "self"
            ]
    assert taken == []


@pytest.mark.parametrize("answer", ["", "wait", "done", "failed"])
@pytest.mark.parametrize("tool", ["", *cm.TOOLS])
def test_the_panel_and_the_window_are_drawn_with_every_tool(
    tool: str, answer: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real drawing code, on a stand-in for System.Drawing."""
    drawing = MagicMock()
    for name in ("System", "System.Drawing", "System.Drawing.Drawing2D", "System.Drawing.Text", "System.Windows.Forms"):
        monkeypatch.setitem(sys.modules, name, drawing)
    monkeypatch.setattr(sc, "_gdi32", MagicMock())
    monkeypatch.setattr(sc, "draw_mosaic", MagicMock())
    picker = _picker_with_panel((0, 0, 1920, 1040), (360, 392))
    del picker._draw_panel
    look = MagicMock(rgb=collections.defaultdict(lambda: (90, 90, 90)), scale=1.0, fluent=True)
    look.measure.side_effect = lambda text, *_a: (len(text) * 13, 17)
    look.char_ends.side_effect = _Font().char_ends
    picker._look = look
    picker._use_look = lambda: look
    if answer:
        monkeypatch.setattr(capture_look.TextLayout, "page", lambda *_a: MagicMock(w=400, h=900))
        picker._answer, picker._answer_h = Answer("explain", "原文 " * 20), 93
        if answer != "wait":
            picker._answer.put("答案" * 90 if answer == "done" else "", "" if answer == "done" else "沒有連線", 1.0)
            picker._answer.selected = (3, 60) if answer == "done" else None
        picker._speaking = ["words"]
    card = MagicMock(w=480, h=178)
    card.room.side_effect = lambda x, y: (x, y, x + 480, y + 178)
    picker._panel, picker._form, picker._tool = card, MagicMock(), tool
    monkeypatch.setattr(sc, "Card", lambda w, h, *_a: MagicMock(w=w, h=h, room=lambda x, y: (x, y, x + w, y + h)))
    picker._bright = picker._shown = picker._dim = picker._undimmed = MagicMock()
    picker._side_home = (920, 100)
    picker._lay_out_panel()
    mark = cm.Mark(tool or "spotlight", "#E0555A", 4.0, [(400, 200), (500, 260)], "1")
    picker._marks.add(mark)
    clip = type("Clip", (), {"X": 0, "Y": 0, "Width": 1920, "Height": 1040})
    for chosen, live, hover in ((None, None, ""), (None, None, tool or "save"), (None, mark, ""), (mark, None, "undo")):
        picker._chosen, picker._live, picker._hover = chosen, live, hover
        picker._draw_panel()
        picker._paint(drawing.Graphics, clip)
        assert (picker._side is not None) == bool(tool or chosen)  # nothing to set: no style card
    assert card.compose.call_count == 4
    assert picker._side is not None and picker._laid.rect("delete")  # the chosen mark's


def test_the_picture_is_copied_with_the_first_mark_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """Until then what is handed over is the screen itself, which is never drawn on."""
    pytest.importorskip("PIL.Image")
    picker = _spotlighting(monkeypatch)
    screen = picker._shown = picker._bright
    plain = _on_screen(picker)
    picker._redraw_marks()  # nothing to draw
    picker._set_tool("mosaic")
    picker._back()
    assert picker._shown is screen
    picker._add_mark(_mark("rect", (20, 70), (30, 80)))
    assert picker._shown is not screen and picker._shown.at(25, 75) == MARK and screen.at(25, 75) == SCREEN
    picker._command("undo")
    assert _on_screen(picker) == plain
    picker._shown = screen
    picker._marks = cm.Marks()
    picker._set_tool("spotlight")
    _drag(picker, (40, 30), (80, 60))
    picker._release_at((80, 60))
    assert screen.at(100, 80) == SCREEN and picker._shown.at(100, 80) == DIMMED
