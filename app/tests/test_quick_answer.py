"""Answers without a model: what is taken for one, and what is left to the action bar."""

from datetime import timedelta, timezone

import pytest

from quick_answer import quick_answer

TAIPEI = timezone(timedelta(hours=8))


def _values(text):
    answer = quick_answer(text, TAIPEI)
    return [value for _name, value, _under in answer.forms] if answer else None


def test_timestamps():
    assert _values(" 1798550878 ") == ["2026-12-29 21:27:58", "2026-12-29 13:27:58", "2026-12-29T21:27:58+08:00"]
    assert _values("1798550878123")[0] == "2026-12-29 21:27:58"
    assert "UTC+08:00，星期二" in quick_answer("1798550878", TAIPEI).forms[0][2]
    assert quick_answer("1798550878")  # the computer's own zone


@pytest.mark.parametrize("text, first", [
    ("1,280 × 1.05 + 300", "1,644"), ("1280*1.05", "1344"), ("0.1 + 0.2", "0.3"), ("(2+3)*4=", "20"),
    ("10 / 4", "2.5"), ("-5 + 5", "0"), ("１２＋３", "15"), ("100 - 35", "65"), ("1/3 + 0", "0.333333333333"),
    ("200 * 500", "100000"),
])
def test_sums(text, first):
    assert _values(text)[0] == first


def test_the_sum_can_go_with_its_result():
    assert _values("1,280 × 1.05 + 300")[1] == "1,280 × 1.05 + 300 = 1,644"


def test_colours():
    assert _values("#F472B6") == ["rgb(244, 114, 182)", "hsl(329, 86%, 70%)", "#F472B6"]
    assert _values("rgb(244, 114, 182)")[0] == "#F472B6"
    assert _values("hsl(0, 100%, 50%)")[0] == "#FF0000"
    assert _values("#fff")[0] == "rgb(255, 255, 255)"
    assert _values("#00000080")[0] == "rgba(0, 0, 0, 0.5)"
    assert quick_answer("#F472B6").swatch == (244, 114, 182)


@pytest.mark.parametrize("text", [
    "", "hello", "42", "2026-12-29", "12/29", "10-20", "02-1234-5678", "0912345678", "(02) 1234-5678", "#123",
    "192.168.0.1", "1.2.3 + 4", "1 / 0", "1 +", "(1 + 2", "1 2 + 3", "12,34 + 1", "9999999999", "3 - abc", "+886 912 345 678",
    "1 + 2\n3 + 4", "__import__('os')", "9" * 300, "rgb(300, 0, 0)", "4111 1111 1111 1111", "0912-345-678",
    "1+" * 90, "(" * 150 + "1+1", "5 - 10 頁", "2026 - 2027 年",
])
def test_everything_else_opens_the_action_bar(text):
    assert quick_answer(text, TAIPEI) is None
