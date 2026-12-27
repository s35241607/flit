"""The style card of a boxed picture: what it offers for each mark, what its controls change,
the shape of the box, the picture's frame, and what is remembered."""
from __future__ import annotations

import itertools
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import capture_inspector as ci
import capture_marks as cm
import capture_style as cs
import screen_capture as sc

BOX = (300, 100, 900, 380)


def _picker(monkeypatch: pytest.MonkeyPatch, tool: str = "", style_file: Path | None = None) -> sc.RegionPicker:
    monkeypatch.setattr(sc, "text_size", lambda text, height: (round(len(text) * height), round(height * 1.3)))
    picker = sc.RegionPicker(lambda: None, style_file=style_file)
    picker._scale, picker._work, picker._screen = 1.0, (0, 0, 1920, 1040), (0, 0, 1920, 1040)
    picker._box, picker._editing, picker._panel_at, picker._tool = BOX, True, (360, 392), tool
    picker._look = SimpleNamespace(measure=lambda text, *_a: (len(text) * 13, 17))
    picker._use_look = lambda: picker._look
    for name in ("_redraw_marks", "_draw_panel", "_invalidate", "_put_panel", "_read_words", "_refine", "_hide_panel"):
        monkeypatch.setattr(picker, name, lambda *_a, **_k: None)
    return picker


def _add(picker: sc.RegionPicker, kind: str, *points: tuple[int, int], text: str = "") -> cm.Mark:
    mark = cm.replace(picker._new_mark(kind, list(points)), text=text, size=(60, 30) if text else (0, 0))
    picker._marks.add(mark)
    picker._chosen = mark
    return mark


def _views() -> list[ci.View]:
    out = []
    for kind, style in cs.FIRST.items():
        looks = [style, {**style, "line": "#123456"}] if "line" in style else [style]
        for look, (part, _label), mixing, chosen in itertools.product(
            looks, ci.PARTS.get(kind) or (("line", ""),), (False, True), (False, True),
        ):
            hint = max(
                (sc.TOOL_HINT_ON[kind], sc.TEXT_HINT, sc.GRIP_HINT), key=lambda h: h.count("，")
            ).replace("，", "\n")
            out.append(ci.View(kind, look, part, chosen, mixing, hint=hint))
    return out


@pytest.mark.parametrize("scale", [0.7, 1.0, 1.25, 1.5, 2.25])
def test_everything_on_the_card_fits(scale: float) -> None:
    sizes: dict[tuple, set] = {}
    for view in _views():
        measure = lambda text, *_a: (round(len(text) * 13 * scale), round(17 * scale) * (text.count("\n") + 1))  # noqa: E731
        laid = ci.lay_out(view, lambda dip: int(round(dip * scale)), measure)
        assert laid.height <= round(ci.CARD_H * scale), (view.kind, laid.height)
        for r, name in laid.buttons:
            assert r[0] >= 0 and r[2] <= round(ci.CARD_W * scale) and 0 < r[1] < r[3] <= laid.height, name
        for (a, one), (b, two) in itertools.combinations(laid.buttons, 2):
            assert a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1], (view.kind, one, two)
        if not view.mixing:  # choosing a tab or a colour moves nothing
            sizes.setdefault((view.kind, view.hint), set()).add(laid.height)
    assert all(len(heights) == 1 for heights in sizes.values())


def test_every_control_has_a_look_and_a_limit() -> None:
    assert set(cs.FIRST) == set(cm.TOOLS) == set(ci.TITLES)
    for kind, style in cs.FIRST.items():
        for key, value in style.items():
            if isinstance(value, int):
                low, high = cs.limits(kind, key)
                assert low <= value <= high
        assert {key for key, _label in ci.PARTS.get(kind, ())} == {k for k, v in style.items() if isinstance(v, str)}
    assert len({*cs.COLOURS, cs.TEAL}) == 11 and all(cs.hex_colour(c) == c for c in (*cs.COLOURS, cs.TEAL))


@pytest.mark.parametrize(("typed", "colour"), [
    ("#e0555a", "#E0555A"), ("11AABB", "#11AABB"), (" #1ab ", "#11AABB"), ("", ""), ("#12345", ""), ("red", ""), ("#GG0000", ""),
])
def test_typed_colours(typed: str, colour: str) -> None:
    assert cs.hex_colour(typed) == colour


def test_a_mixed_colour_is_the_one_it_began_with() -> None:
    for colour in (*cs.COLOURS, cs.TEAL, "#000000"):
        assert ci.hex_of(ci.hsv_of(colour)) == colour
    assert ci.hsv_of("#808080", 0.6)[0] == 0.6  # a grey keeps the hue that was there


def test_the_common_sizes() -> None:
    for (kind, key), values in cs.PRESETS.items():
        low, high = cs.limits(kind, key)
        assert len(values) == 5 and list(values) == sorted(set(values)) and low <= values[0] and values[-1] <= high
        assert cs.FIRST[kind][key] in values  # what a mark starts with shows as chosen
    assert set(cs.PRESETS) == {(k, key) for k, look in cs.FIRST.items() for key in ("size", "alpha") if key in look}


def test_a_common_size_is_one_press_and_any_other_is_typed(monkeypatch: pytest.MonkeyPatch) -> None:
    picker = _picker(monkeypatch)
    _add(picker, "arrow", (400, 200), (500, 260))
    picker._command("in:set:size:10")
    picker._command("in:set:size:16")
    picker._typed("size", "7")
    assert picker._chosen.width == 7 and picker._styles["arrow"]["size"] == 7
    for width in (16, 10, 4):
        assert picker._marks.undo() and picker._marks.done[0].width == width
    picker._tool, picker._chosen = "spotlight", None
    picker._command("in:set:alpha:75")
    assert picker._styles["spotlight"]["alpha"] == 75


def test_a_slider_reaches_both_ends() -> None:
    assert [ci.part_at((12, 0, 188, 18), x, 7) for x in (-50, 19, 100, 181, 900)] == [0, 0, 0.5, 1, 1]


def test_the_chosen_mark_changes_and_the_next_one_looks_the_same(monkeypatch: pytest.MonkeyPatch) -> None:
    picker = _picker(monkeypatch)
    _add(picker, "rect", (400, 200), (500, 260))
    for name in ("in:c:#5285D6", "in:dash:1", "in:round:0", "in:part:fill", "in:c:#EEC04A"):
        picker._command(name)
    picker._typed("alpha", "60%")
    mark = picker._chosen
    assert (mark.colour, mark.dash, mark.radius, mark.fill, mark.alpha) == ("#5285D6", 1, 0, "#EEC04A", 60)
    assert mark.rect == (400, 200, 500, 260) and picker._marks.done == [mark]
    after = picker._new_mark("rect", [(0, 0), (9, 9)])
    assert (after.colour, after.dash, after.radius, after.fill, after.alpha) == ("#5285D6", 1, 0, "#EEC04A", 60)
    assert picker._styles["arrow"]["line"] == "#5285D6" and picker._styles["marker"]["line"] == "#EEC04A"
    for _ in range(5):
        assert picker._marks.undo()
    assert picker._marks.done[0].colour == "#E0555A" and picker._marks.undo() and not picker._marks.can_undo


def test_a_box_never_becomes_invisible(monkeypatch: pytest.MonkeyPatch) -> None:
    picker = _picker(monkeypatch)
    _add(picker, "rect", (400, 200), (500, 260))
    picker._command("in:c:")  # no line: it is filled with that colour
    assert (picker._chosen.colour, picker._chosen.fill) == ("", "#E0555A")
    assert not ci.usable(picker._view(), "set:size:4") and picker._chosen.hit((450, 230), 5)
    picker._command("in:part:fill")
    picker._command("in:c:")
    assert (picker._chosen.colour, picker._chosen.fill) == ("#E0555A", "")
    assert not picker._chosen.hit((450, 230), 5)


def test_one_pull_along_the_hues_is_one_step_to_undo(monkeypatch: pytest.MonkeyPatch) -> None:
    picker = _picker(monkeypatch)
    _add(picker, "arrow", (400, 200), (500, 260))
    picker._side_at, picker._side = (920, 100), SimpleNamespace(w=200, h=300)
    picker._panel = SimpleNamespace(w=480, h=178)
    monkeypatch.setattr(picker, "_hover_at", lambda _p: None)
    picker._command("in:mix")
    picker._laid = ci.lay_out(picker._view(), picker._sc, picker._look.measure)
    r = picker._laid.rect("hue")
    at = lambda x: (920 + x, 100 + r[1] + 5)  # noqa: E731
    for ends in ((60, 90, 130), (100, 40)):
        picker._press_at(at(ends[0]))
        for x in ends[1:]:
            picker._move_to(at(x))
        picker._release_at(at(ends[-1]))
    last = picker._chosen.colour
    assert picker._marks.undo() and picker._marks.done[0].colour not in (last, "#E0555A")
    assert picker._marks.undo() and picker._marks.done[0].colour == "#E0555A" and picker._drag is None


def test_the_look_of_a_text(monkeypatch: pytest.MonkeyPatch) -> None:
    picker = _picker(monkeypatch)
    mark = _add(picker, "text", (400, 200), text="看這裡")
    assert (mark.colour, mark.fill, mark.edge) == ("#1F2937", "#FFFFFF", "")  # on a white note
    looks = []
    for _ in range(3):
        picker._key("B", ctrl=False, shift=False)
        looks.append((bool(picker._chosen.fill), bool(picker._chosen.edge)))
    assert looks == [(False, True), (False, False), (True, False)]
    picker._typed("size", "48")
    assert picker._chosen.width == 48 and picker._chosen.size == (144, 62)
    picker._typed("size", "9999")
    assert picker._chosen.width == cs.SIZES_DIP["text"][-1]
    before = picker._chosen
    for key, text in (("size", ""), ("size", "abc"), ("hex", "nope")):
        picker._typed(key, text)
    assert picker._chosen is before


def test_the_next_colour_goes_around(monkeypatch: pytest.MonkeyPatch) -> None:
    picker = _picker(monkeypatch, "arrow")
    seen = []
    for _ in range(11):
        picker._key("C", ctrl=False, shift=False)
        seen.append(picker._styles["arrow"]["line"])
    assert set(seen) == {*cs.COLOURS, cs.TEAL} and seen[-1] == "#E0555A"


def test_the_colour_under_the_pointer(monkeypatch: pytest.MonkeyPatch) -> None:
    import ctypes

    picker = _picker(monkeypatch, "pen")
    data = ctypes.create_string_buffer(bytes([0x11, 0x22, 0x33, 0]) * 40 + bytes([0xAA, 0xBB, 0xCC, 0]) * 40)
    picker._bright = SimpleNamespace(w=40, h=2, bits=ctypes.addressof(data))
    picker._command("in:mix")
    picker._command("in:pick")
    assert picker._picking and picker._key("Escape", ctrl=False, shift=False) and not picker._picking and picker._mixing
    picker._command("in:pick")
    monkeypatch.setattr(picker, "_button_at", lambda _p: "")
    picker._press_at((5, 1))
    assert picker._styles["pen"]["line"] == "#CCBBAA" and not picker._picking and picker._marks.done == []
    assert picker._pixel((-9, -9)) == "#332211" and picker._pixel((99, 99)) == "#CCBBAA"


@pytest.mark.parametrize("scale", [1.0, 1.5])
@pytest.mark.parametrize("box", [
    (300, 100, 900, 380), (0, 0, 1920, 1040), (1500, 700, 1915, 1035), (5, 5, 400, 300), (700, 20, 900, 1030), (20, 300, 1900, 500),
])
def test_the_style_card_stands_beside_the_box(box: sc.Rect, scale: float) -> None:
    work, gap = (0, 0, 1920, 1040), round(12 * scale)
    pw, ph, w, h = (round(v * scale) for v in (sc.PANEL_W, sc.PANEL_H, ci.CARD_W, ci.CARD_H))
    x, y = sc.panel_place(box, pw, ph, work, gap)
    panel = x, y, x + pw, y + ph
    a, b = sc.beside_place(box, w, h, work, panel, gap)
    card = a, b, a + w, b + h
    assert 0 <= a and a + w <= 1920 and 0 <= b and b + h <= 1040 and not sc._overlaps(card, panel)
    if box[2] - box[0] < 1000:
        assert not sc._overlaps(card, box)


def test_how_marks_look_is_kept(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    file = tmp_path / "capture_style.json"
    picker = _picker(monkeypatch, "arrow", file)
    picker._styles = cs.load(file)
    picker._kept_styles = cs.clean(picker._styles)
    picker._keep_styles()
    assert not file.exists()  # nothing was changed
    picker._command("in:c:#3FA877")
    picker._command("in:ends:2")
    picker._keep_styles()
    again = cs.load(file)
    assert again["arrow"] == {"line": "#3FA877", "size": 4, "dash": 0, "ends": 2}
    assert [f.name for f in tmp_path.iterdir()] == ["capture_style.json"]


@pytest.mark.parametrize("text", [
    "", "[]", "null", "{", '{"rect": 5}', '{"rect": {"line": 7, "size": "x", "alpha": null, "dash": true}}',
    '{"rect": {"line": "", "fill": ""}, "arrow": {"line": "", "size": NaN, "ends": 9}, "text": {"size": 1e999}}',
    '{"mosaic": {"size": 1}}', '{"page": {"line": "#FFFFFF", "size": 8, "radius": 10}}', "[" * 100000,
])
def test_a_damaged_file_starts_with_the_first_looks(text: str, tmp_path: Path) -> None:
    file = tmp_path / "capture_style.json"
    file.write_text(text, encoding="utf-8")
    assert cs.load(file) == {**cs.FIRST, "panel": cs.PANEL}


def test_saving_that_fails_is_no_error(tmp_path: Path) -> None:
    cs.save(tmp_path / "missing" / "capture_style.json", cs.clean(None))
    cs.save(tmp_path / "ok.json", cs.clean({"pen": {"size": 9}}))
    assert json.loads((tmp_path / "ok.json").read_text(encoding="utf-8"))["pen"]["size"] == 9


def test_two_headed_arrows_keep_their_heads_apart() -> None:
    for length in (6, 20, 300):
        mark = cm.Mark("arrow", "#E0555A", 8, [(0, 0), (length, 0)], ends=2)
        (a, tail), (b, head) = cm.arrow_heads(mark)
        assert max(x for x, _y in tail) < min(x for x, _y in head) and 0 <= a[0] <= b[0] <= length
    line = cm.Mark("arrow", "#E0555A", 8, [(0, 0), (90, 0)], ends=0)
    assert cm.arrow_heads(line) == [((0, 0), []), ((90, 0), [])]


def test_the_darkest_spotlight_counts() -> None:
    marks = cm.Marks()
    assert marks.shade == 0
    for alpha in (30, 70, 50):
        marks.add(cm.Mark("spotlight", "", 0, [(0, 0), (50, 50)], alpha=alpha))
    assert marks.shade == 70


def test_the_card_goes_with_the_pointer_when_dragged(monkeypatch: pytest.MonkeyPatch) -> None:
    picker = _picker(monkeypatch)
    picker._form, picker._cursors = MagicMock(), MagicMock()
    picker._panel = SimpleNamespace(w=480, h=178, room=lambda x, y: (x, y, x + 480, y + 178))
    picker._side = SimpleNamespace(w=200, h=300, room=lambda x, y: (x, y, x + 200, y + 300))
    picker._side_at = (920, 100)
    picker._press_at((930, 390))
    picker._move_to((932, 391))
    assert picker._side_at == (920, 100)
    picker._move_to((1030, 340))
    assert picker._side_at == picker._side_to == (1020, 50)
    picker._release_at((9999, 340))
    assert picker._side_at == (1920 - 8 - 200, 50) and picker._drag is None and picker._box == BOX


def test_there_is_no_card_without_a_tool_or_a_mark(monkeypatch: pytest.MonkeyPatch) -> None:
    picker = _picker(monkeypatch)
    picker._form, picker._look, picker._painter = MagicMock(), MagicMock(), MagicMock()
    monkeypatch.setattr(sc, "Card", lambda w, h, *_a: SimpleNamespace(
        w=w, h=h, room=lambda x, y: (x, y, x + w, y + h), stale=lambda: None, compose=lambda moving: None,
    ))
    monkeypatch.setattr(ci, "lay_out", lambda *_a: ci.Laid(height=300))
    picker._side_at, picker._side_home, picker._motion = None, (920, 100), "full"
    picker._pump = MagicMock()
    picker._update_side()
    assert picker._side_at is None and not picker._offered("colour") and picker._styled() == ""
    picker._tool = "pen"
    picker._update_side()
    assert picker._side_at == (920, 100) and picker._side_t0  # it comes in
    picker._hide_side()  # the panel folds: the card is back at once
    picker._update_side()
    assert picker._side_at == (920, 100) and not picker._side_t0
    picker._tool = ""
    picker._update_side()
    assert picker._side_at is None and picker._side is None
