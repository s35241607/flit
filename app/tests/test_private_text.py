"""What 遮住個資 finds in the words of a picture, and what it leaves alone. The keys and
numbers here are made up."""
from __future__ import annotations

import pytest

import private_text as pt


def _line(*words: str, gap: float = 8.0) -> list:
    """The words side by side, 10 px a character, 20 high."""
    out, x = [], 0.0
    for word in words:
        out.append((word, (x, 0.0, x + 10 * len(word), 20.0)))
        x += 10 * len(word) + gap
    return out


def _found(text: str) -> list[str]:
    line = _line(*text.split(" "))
    names = {r: w for w, r in line}
    return [" ".join(names[r] for r in hit) for hit in pt.find_private([line])]


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("Account 0912-345-678 ok", ["0912-345-678"]),
        ("手機 0912 345 678", ["0912 345 678"]),
        ("手機 O9l2-345-678", ["O9l2-345-678"]),  # letters the OCR takes for digits
        ("電話 (02) 2345-6789 分機", ["(02) 2345-6789"]),
        ("tel 02-2345-6789", ["02-2345-6789"]),
        ("call +886 912 345 678 now", ["+886 912 345 678"]),
        ("call (415) 555-0132", ["(415) 555-0132"]),
        ("Write to kevin.lee@example.com today", ["kevin.lee@example.com"]),
        ("寄到 kevin＠example.com。", ["kevin＠example.com。"]),
        ("卡號 4111 1111 1111 1111", ["4111 1111 1111 1111"]),
        ("卡號 4111111111111111", ["4111111111111111"]),
        ("身分證 A123456789", ["A123456789"]),
        ("Token: sk-test-1234567890 Next", ["sk-test-1234567890"]),
        ("ghp_abcdefghij1234567890 pushed", ["ghp_abcdefghij1234567890"]),
        ("password: hunter22 saved", ["hunter22"]),
        ("密碼： abc12345", ["abc12345"]),
        ("Authorization: Bearer abcd.efgh", ["abcd.efgh"]),
        ("key aB3dE5fG7hJ9kL1mN3pQ5rS7", ["aB3dE5fG7hJ9kL1mN3pQ5rS7"]),
    ],
)
def test_finds(text: str, found: list[str]) -> None:
    assert _found(text) == found


@pytest.mark.parametrize(
    "text",
    [
        "2026-12-25 14:30:05 build 1024 of 2048", "192.168.1.100:8080", "NT$ 1,234,567 (12.5%)", "version 10.0.26300.1",
        "tokens: 512", "The password was changed yesterday", "C:\\Users\\Test\\AppData\\Local\\Programs\\Flit",
        "4111 1111 1111", "order 1234567890123", "git ce7cfba 5f53ca2", "test_the_panel_is_as_wide_as_the_result_card",
        "2560 x 1440", "",
    ],
)
def test_leaves_alone(text: str) -> None:
    assert _found(text) == []


def test_words_the_ocr_cut_apart_are_one_find() -> None:
    # Pieces that touch, and a separator read as a word of its own.
    assert len(pt.find_private([_line("0912", "-", "345", "-", "678", gap=1.0)])[0]) == 5
    assert pt.find_private([_line("0", "9", "1", "2", "3", "4", "5", "6", "7", "8", gap=0.0)])[0][-1][2] == 100
    # A label and a key of a known kind around the same word count once.
    assert len(pt.find_private([_line("token=sk-test-1234567890")])) == 1
    assert len(pt.find_private([_line("a@example.com,", "b@example.com")])) == 2
    assert pt.find_private([[], _line("hi")]) == []
