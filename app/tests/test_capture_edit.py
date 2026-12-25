"""After a part of the screen is boxed: which words count, changing the box, where the
panel goes on any monitor, and what is drawn on the picture."""
from __future__ import annotations

import io
import itertools

import pytest

import capture_marks as cm
import screen_capture as sc
import screen_text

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
    [("The deployment rolled back.", 4), ("請把 API 調成 30 秒，謝謝。", 9), ("sk-test-12 0912-345-678", 2), ("", 0), ("，。!", 0)],
)
def test_count_words(text: str, count: int) -> None:
    assert screen_text.count_words(text) == count


def test_changing_the_box() -> None:
    bounds, box = (0, 0, 800, 600), (100, 100, 300, 200)
    assert sc.resized(box, "se", 50, 20, bounds) == (100, 100, 350, 220)
    assert sc.resized(box, "w", 250, 9, bounds) == (300, 100, 350, 200)  # past the other edge
    assert sc.moved(box, -500, 900, bounds) == (0, 500, 200, 600)  # stops at the edges, same size
    assert [sc.handle_at(box, p, 8) for p in ((98, 102), (300, 200), (200, 99), (302, 150), (200, 150), (90, 150))] == [
        "nw", "se", "n", "e", "", "",
    ]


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
    picker._lay_out_panel()
    rects = [r for r, _name in picker._buttons]
    edge = round(10 * scale)
    for r in rects:
        assert r[0] >= edge and r[2] <= round(sc.PANEL_W * scale) - edge and r[3] <= round(sc.PANEL_H * scale)
    for a, b in itertools.combinations(rects, 2):
        assert a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1], (a, b)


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


def test_size_and_colours_show_only_with_a_tool_they_change() -> None:
    picker = sc.RegionPicker(lambda: None)
    shown = {}
    for tool in ("", "rect", "arrow", "pen", "text", "mosaic"):
        picker._tool = tool
        shown[tool] = picker._offered("size") and picker._offered(cm.COLOURS[0])
        assert picker._offered("undo") and picker._offered("translate")
    assert shown == {"": False, "rect": True, "arrow": True, "pen": True, "text": True, "mosaic": False}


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
    for kind in ("rect", "arrow", "mosaic"):
        assert not cm.Mark(kind, "#EF4444", 4, [(5, 5)]).drawn()
    assert cm.Mark("arrow", "#EF4444", 4, [(5, 5), (60, 5)]).drawn()
    assert not cm.Mark("mosaic", "#EF4444", 4, [(5, 5), (60, 5)]).drawn()  # no height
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
