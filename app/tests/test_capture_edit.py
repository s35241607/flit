"""After a part of the screen is boxed: which words count, changing the box, where the
panel goes on any monitor, and what is drawn on the picture."""
from __future__ import annotations

import io
import itertools

import pytest

import capture_marks as cm
import capture_look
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
    edge, places = round(10 * scale), []
    for picker._asking, picker._choosing in ((False, False), (True, False), (False, True)):
        picker._lay_out_panel()
        rects = [r for r, _name in picker._buttons]
        for r in rects:
            assert r[0] >= edge and r[2] <= round(sc.PANEL_W * scale) - edge and r[3] <= round(sc.PANEL_H * scale)
        for a, b in itertools.combinations(rects, 2):
            assert a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1], (a, b)
        places.append({n: r for r, n in picker._buttons})
    # Opening the questions or the colours moves nothing that stays.
    for other in places[1:]:
        assert all(other[n] == r for n, r in places[0].items() if n in other)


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


def test_size_and_colours_show_only_with_a_tool_they_change() -> None:
    picker = sc.RegionPicker(lambda: None)
    shown = {}
    for tool in ("", *cm.TOOLS):
        picker._tool = tool
        shown[tool] = picker._offered("size") and picker._offered("colour")
        assert picker._offered("undo") and picker._offered("translate") and not picker._offered("delete")
    assert shown == {"": False, "mosaic": False} | {t: True for t in cm.TOOLS if t != "mosaic"}
    picker._tool, picker._chosen = "", _mark("arrow", (0, 0), (50, 0))
    assert picker._offered("size") and picker._offered("colour") and picker._offered("delete")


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
        moved = marks.swap(moved, moved.moved(1, 0), nudge=True)
    assert moved.rect[0] == 15 and not marks.can_redo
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
