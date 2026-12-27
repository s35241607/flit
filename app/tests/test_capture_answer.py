"""What the capture panel stays open for: 朗讀, and the model's answer under the actions."""
from __future__ import annotations

import itertools
from typing import Any
from unittest.mock import MagicMock

import pytest

import capture_answer as ca
import capture_marks as cm
import screen_capture as sc

BOX = (300, 100, 900, 380)


class _Font:
    """Every character 10 wide, lines 17 high."""

    rgb: dict[str, Any] = {}

    def font_for(self, _text: str) -> str:
        return "label"

    def char_ends(self, text: str, _font: str = "label") -> list[int]:
        return [10 * (i + 1) for i in range(len(text))]

    def measure(self, text: str, *_font: str) -> tuple[int, int]:
        return 10 * len(text), 17


def _sc(dip: float) -> int:
    return round(dip)


class _Desk:
    def __init__(self) -> None:
        self.asked: list[tuple[str, Any, Any]] = []
        self.said: list[tuple[str, Any]] = []
        self.calls: list[str] = []

    def desk(self) -> ca.Desk:
        return ca.Desk(
            answer=lambda action, picture, show: self.asked.append((action, picture, show)),
            cancel=lambda: self.calls.append("cancel"),
            speak=lambda text, on_end: self.said.append((text, on_end)),
            stop_speech=lambda: self.calls.append("stop"),
            is_engine=lambda: False,
        )


@pytest.fixture
def desk() -> _Desk:
    return _Desk()


@pytest.fixture
def picker(desk: _Desk, monkeypatch: pytest.MonkeyPatch) -> sc.RegionPicker:
    """A box whose words were read, with its panel open."""
    where = {"workLeft": 0, "workTop": 0, "workRight": 1920, "workBottom": 1040, "dpi": 96}
    monkeypatch.setattr(sc, "region_anchor", lambda *_a: where)
    p = sc.RegionPicker(lambda: None)
    p._scale, p._work, p._screen, p._motion = 1.0, (0, 0, 1920, 1040), (0, 0, 1920, 1040), "off"
    p._box = p._read_box = BOX
    p._editing, p._text, p._desk = True, "還沒推送，請執行", desk.desk()
    p._pump, p._form, p._look = MagicMock(), MagicMock(), _Font()
    monkeypatch.setattr(sc, "Card", lambda w, h, *_a, **_k: MagicMock(w=w, h=h, room=lambda x, y: (x, y, x + w, y + h)))
    for name, stand_in in {
        "_use_look": lambda: p._look, "_draw_panel": lambda: None, "_invalidate": lambda _r: None,
        "_post": lambda fn: fn(), "_hover_at": lambda _p: None, "_cut": lambda _s, box: MagicMock(width=600, height=280),
        "_show_tip": lambda: None, "_update_side": lambda: None,
    }.items():
        monkeypatch.setattr(p, name, stand_in)
    p._put_panel()
    return p


def _press(picker: sc.RegionPicker, key: str, ctrl: bool = False) -> None:
    picker._key(key, ctrl=ctrl, shift=False)


@pytest.fixture
def left(picker: sc.RegionPicker, monkeypatch: pytest.MonkeyPatch) -> list[sc.Picked]:
    """What the panel was closed for."""
    out: list[sc.Picked] = []
    picker._on_pick = out.append
    monkeypatch.setattr(picker, "_go", lambda then: then() if then else None)
    return out


@pytest.mark.parametrize("extra", [59, 100, 160, 300, 900])
@pytest.mark.parametrize(("words", "answer"), [(0, 93), (0, 297), (200, 93), (400, 297), (30, 297)])
def test_the_words_and_the_answer_share_the_room(extra: int, words: int, answer: int) -> None:
    for_words, for_answer = ca.share_room(extra, words, answer, 59)
    assert 0 <= for_words <= words and min(answer, 59) <= for_answer <= answer
    assert for_words + for_answer <= max(extra, 59)
    if extra >= words + answer:
        assert (for_words, for_answer) == (words, answer)


def test_reading_aloud_stays_in_the_panel(picker: sc.RegionPicker, desk: _Desk, left: list) -> None:
    before = picker._panel_at, list(picker._buttons)
    _press(picker, "D2")
    assert [text for text, _end in desk.said] == ["還沒推送，請執行"] and picker._is_speaking("words")
    assert picker._tip_of("speak") == ("停止朗讀", "2")
    _press(picker, "D2")  # the same key stops it
    assert desk.calls == ["stop"] and not picker._is_speaking("words")
    _press(picker, "D2")
    desk.said[0][1](None)  # the end of the first clip, late
    assert picker._is_speaking("words")
    desk.said[1][1]("no network")
    assert not picker._is_speaking("words") and "朗讀失敗" in picker._note
    picker._select(2, 4)
    _press(picker, "D2")
    assert desk.said[-1][0] == "推送"
    assert (picker._panel_at, picker._buttons) == before and not left and not desk.asked


def test_what_needs_the_words_waits_for_them(picker: sc.RegionPicker, desk: _Desk, left: list) -> None:
    picker._refining = BOX  # 加強文字辨識 is still at it
    _press(picker, "D2")
    assert not desk.said and picker._waiting_for == "speak"
    _press(picker, "D2")
    assert picker._waiting_for == ""
    _press(picker, "D3")
    picker._refining, picker._text = None, "讀好的字"
    picker._words_settled()
    assert not desk.said and [(p.action, p.text) for p in left] == [("copy", "讀好的字")]


def test_an_answer_comes_under_the_actions(picker: sc.RegionPicker, desk: _Desk, left: list) -> None:
    plain, at = dict((n, r) for r, n in picker._buttons), picker._panel_at
    _press(picker, "Return")
    assert [a for a, _p, _s in desk.asked] == ["translate"] and picker._answer.state == "wait"
    _press(picker, "Return")  # once is enough
    assert len(desk.asked) == 1
    places = dict((n, r) for r, n in picker._buttons)
    assert picker._panel_at == at and all(places[n] == plain[n] for n, _l, _i in sc.ACTIONS)
    assert {n for n, _l, _i in ca.BUTTONS} <= places.keys() and not picker._enabled("an:copy")
    show, small = desk.asked[0][2], picker._panel.h
    show("Not pushed", "", "", None)
    assert picker._answer.state == "stream" and picker._panel.h == small and not picker._enabled("an:paste")
    show("Not pushed yet.\n" * 8, "還沒推送。", "", 1.2)
    assert picker._answer.state == "done" and picker._panel.h > small and picker._panel_at == at
    assert picker._text == "還沒推送。"  # as the model read it
    assert picker._enabled("an:paste") and not left
    _press(picker, "Escape")  # closes the answer, not the picker
    assert picker._answer is None and picker._panel.h == sc.PANEL_H and not left
    show("late", "", "", 2.0)
    assert picker._answer is None


def test_mosaic_takes_back_the_words_the_model_read(picker: sc.RegionPicker, desk: _Desk) -> None:
    picker._lines = [[("秘密", (310, 110, 350, 130)), ("公開", (400, 110, 440, 130))]]
    _press(picker, "Return")
    picker._marks.add(cm.Mark("mosaic", "#EF4444", 16, [(305, 105), (355, 135)]))
    desk.asked[0][2]("Secret public", "秘密 公開", "", 1.0)  # of the picture without it
    picker._mark_words()
    assert picker._text == "公開"


def test_another_question_or_box_ends_the_answer(picker: sc.RegionPicker, desk: _Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    _press(picker, "Return")
    _press(picker, "D4")
    _press(picker, "D3")
    assert [a for a, _p, _s in desk.asked] == ["translate", "points"]
    assert desk.calls == [] and picker._answer.action == "points" and picker._asking  # the run replaces the other itself
    desk.asked[0][2]("old", "", "", 1.0)
    assert picker._answer.state == "wait"
    monkeypatch.setattr(picker, "_read_words", lambda: None)
    picker._set_box((300, 100, 800, 380))
    assert picker._answer is None and desk.calls == ["cancel"]


def test_leaving_ends_what_the_panel_was_open_for(picker: sc.RegionPicker, desk: _Desk) -> None:
    _press(picker, "Return")
    _press(picker, "D2")
    picker._end_work()
    assert desk.calls == ["stop", "cancel"]
    picker._end_work()
    assert desk.calls == ["stop", "cancel"]


def test_the_answers_own_buttons(
    picker: sc.RegionPicker, desk: _Desk, left: list, monkeypatch: pytest.MonkeyPatch,
) -> None:
    copied: list[str] = []
    monkeypatch.setattr(sc, "set_clipboard_text", lambda text: copied.append(text) or True)
    picker._ask("explain")
    desk.asked[0][2]("這是終端機。", "", "", 1.0)
    picker._command("an:copy")
    assert copied == ["這是終端機。"] and picker._answer.copied
    picker._press_at((5, 5))
    picker._release_at((5, 5))
    assert picker._answer.copied is False
    picker._answer.selected = (2, 5)
    _press(picker, "C", ctrl=True)
    picker._command("an:speak")
    assert copied[-1] == "終端機" == desk.said[-1][0] and picker._is_speaking("answer") and not picker._is_speaking("words")
    _press(picker, "Escape")
    assert picker._answer.selected is None  # first the selection
    picker._command("an:paste")
    picker._command("an:continue")
    assert [(p.action, p.about, p.answer) for p in left] == [
        ("paste", "explain", "這是終端機。"), ("continue", "explain", "這是終端機。"),
    ]
    picker._command("an:retry")
    assert [a for a, _p, _s in desk.asked] == ["explain", "explain"] and picker._answer.state == "wait"
    desk.asked[1][2]("", "", "沒有連線", 0.4)
    assert picker._answer.words == "沒有連線" and not picker._enabled("an:copy") and picker._enabled("an:retry")


def test_an_answer_cut_short_says_so_and_can_be_used(picker: sc.RegionPicker, desk: _Desk) -> None:
    picker._ask("points")
    desk.asked[0][2]("- 第一點", "", "回覆超過長度上限", 1.0)
    assert picker._answer.title() == ("抓重點", "text", "回覆超過長度上限", "warning") and picker._enabled("an:copy")


def test_a_tool_folds_the_answer_away_and_brings_it_back(picker: sc.RegionPicker, desk: _Desk) -> None:
    _press(picker, "Return")
    desk.asked[0][2]("Not pushed yet.\n" * 8, "", "", 1.0)
    whole = dict((n, r) for r, n in picker._buttons)
    picker._tool = "arrow"
    picker._lay_out_panel()
    strip, low = dict((n, r) for r, n in picker._buttons), picker._cut_off
    assert not any(n.startswith("an:") for n in strip)
    assert strip["select"][1] + low == whole["select"][1]  # the tools stay on the same pixels
    assert all(0 <= r[1] < r[3] <= sc.STRIP_H for r in strip.values())
    _press(picker, "Escape")
    assert picker._answer is not None  # the tool goes first


@pytest.mark.parametrize("scale", [0.7, 1.0, 1.25, 1.5, 2.25])
@pytest.mark.parametrize("unfolded", [False, True])
def test_an_answers_buttons_fit(picker: sc.RegionPicker, scale: float, unfolded: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    where = {"workLeft": 0, "workTop": 0, "workRight": 3840, "workBottom": 2088, "dpi": 96 * scale}
    monkeypatch.setattr(sc, "region_anchor", lambda *_a: where)
    picker._put_panel()
    monkeypatch.setattr(picker._look, "measure", lambda text, *_a: (round(13 * scale * len(text)), round(17 * scale)), raising=False)
    picker._text, picker._unfolded = "字" * 600, unfolded
    picker._ask("explain")
    picker._answer.put("答" * 400, "", 1.0)
    picker._fit_answer()
    edge, w, h = round(10 * scale), round(sc.PANEL_W * scale), picker._panel.h
    for r, _n in picker._buttons:
        assert r[0] >= edge and r[2] <= w - edge and r[3] <= h
    for (a, m), (b, n) in itertools.combinations(picker._buttons, 2):
        assert a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1], (m, n)
    field, places = picker._answer_field(), {n: r for r, n in picker._buttons}
    assert places["an:speak"][3] <= field[1] and field[3] <= places["select"][1] and field[3] - field[1] >= 2 * 17 * scale
    # The name of the longest one and the time it took fit beside the buttons.
    assert places["an:speak"][0] - edge > 13 * scale * (len("解釋畫面") + 4)


def test_the_panel_grows_only_when_nothing_is_held(picker: sc.RegionPicker, desk: _Desk) -> None:
    _press(picker, "Return")
    small = picker._panel.h
    picker._pressed = "translate"
    desk.asked[0][2]("line\n" * 12, "", "", None)
    assert picker._panel.h == small
    picker._pressed = ""
    picker._fit_answer()
    grown = picker._panel.h
    assert grown > small
    desk.asked[0][2]("line\n" * 60, "", "", 1.0)
    assert picker._panel.h >= grown and picker._answer.lines == ca.MOST_LINES and picker._answer_overflow() > 0


def test_a_pulled_panel_keeps_the_answers_height(picker: sc.RegionPicker, desk: _Desk) -> None:
    _press(picker, "Return")
    desk.asked[0][2]("line\n" * 8, "", "", 1.0)
    (x, y), w, h, tall = picker._panel_at, picker._panel.w, picker._panel.h, picker._answer_h

    def pull(dx: int, dy: int) -> None:
        left, top = picker._panel_at
        start = left + picker._panel.w, top + picker._panel.h
        picker._press_at(start)
        picker._move_to((start[0] + dx, start[1] + dy))
        picker._release_at((start[0] + dx, start[1] + dy))

    pull(200, 120)
    assert picker._panel_at == (x, y) and (picker._panel.w, picker._panel.h) == (w + 200, h + 120)
    assert (picker._taller, picker._answer_h) == (120, tall)
    field, places = picker._answer_field(), {n: r for r, n in picker._buttons}
    assert field[2] == places["an:continue"][2] == w + 200 - 10 and field[3] <= places["select"][1]
    pull(-900, -900)  # never lower than two lines and the answer
    assert (picker._panel.w, picker._panel.h, picker._answer_h) == (w, h, tall)
    pull(0, 90)
    picker._drop_answer()
    picker._put_panel()
    assert picker._panel.h == sc.PANEL_H + 90  # the words keep what was pulled


def test_selecting_in_the_answer() -> None:
    answer, look = ca.Answer("explain"), _Font()
    answer.put("one two\nthree", "", 1.0)
    answer.layout(look, 200)
    answer.press((45, 3), False, 1.0, 0.5, 5)
    assert answer.chosen() == answer.text  # a click selects nothing
    answer.press((45, 3), False, 1.1, 0.5, 5)
    assert answer.chosen() == "two"
    answer.drag((12, 20), look, (0, 0, 200, 60), 0, _sc)
    assert answer.chosen() == "two\nthree"
    answer.put(answer.text + " four", "", 1.0)
    assert answer.chosen() == "two\nthree"  # more words change nothing before them
    answer.put("other", "", 1.0)
    assert answer.selected is None
