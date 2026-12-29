from __future__ import annotations

import pytest

from inline_text import clean_result, preview_result

# Answers recorded from the translate action (cc:claude-haiku-5-5@low), plus other shapes.
ANSWERS = [
    "[ITEM lang=zh-TW]意外之喜；偶然發現美好事物的機緣[/ITEM] — 指在無意中遇見美好或有價值的事物，"
    "常譯為「機緣巧合」或「福至心靈」。",
    "[MAIN lang=zh-TW]季度報告的截止日是下週五，所以請在週三前把你的數據寄給我。[/MAIN]",
    "[main lang=en-US]\n  Please send the numbers by Wednesday.\n[/main]",
    "意外之喜\n指在無意中發現美好事物。",
    "```text\nThe report is due Friday.\n```",
    "Check [Important] items first, then [Mon] tasks.",
    "[MAIN lang=en-US]Thank you so much for your help!",  # no closing tag
]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (ANSWERS[0], "意外之喜；偶然發現美好事物的機緣"),
        (ANSWERS[1], "季度報告的截止日是下週五，所以請在週三前把你的數據寄給我。"),
        (ANSWERS[2], "Please send the numbers by Wednesday."),
        (ANSWERS[3], ANSWERS[3]),
        (ANSWERS[4], "The report is due Friday."),
        ("  ", ""),
        # A tag after a few words of the model's own: in capitals, or with lang=.
        ("譯文：[MAIN]Hello there.[/MAIN]", "Hello there."),
        ("Here you go: [main lang=en-US]Hello there.[/main]", "Hello there."),
        # Ordinary words in brackets are not tags.
        ("Switch to [main] first, then delete [/main] from the note.",) * 2,
        ("See [Maintenance] and [Items] in the menu.",) * 2,
        ("```powershell\r\nGet-Date\r\n```", "Get-Date"),
        ("```c++\nint x;\n```", "int x;"),
        ("```\ncode\n```\nand a remark after it",) * 2,
    ],
)
def test_clean_result(raw: str, expected: str) -> None:
    assert clean_result(raw) == expected


@pytest.mark.parametrize("raw", ANSWERS)
def test_streamed_preview_only_grows_into_the_final_text(raw: str) -> None:
    final = clean_result(raw)
    shown = ""
    for end in range(1, len(raw) + 1):
        preview = preview_result(raw[:end])
        assert final.startswith(preview), (raw[:end], preview)
        assert "[MAIN" not in preview.upper() and "[ITEM" not in preview.upper(), preview
        assert "[/" not in preview, preview
        assert preview.startswith(shown), (shown, preview)  # never shrinks
        shown = preview
    assert preview_result(raw) == final


def test_preview_waits_for_a_tag_to_finish() -> None:
    assert preview_result("[ITE") == ""
    assert preview_result("[MAIN lang=zh-TW") == ""
    assert preview_result("[ITEM lang=zh-TW]意外之喜[") == "意外之喜"
    assert preview_result("[ITEM lang=zh-TW]意外之喜[/IT") == "意外之喜"
    assert preview_result("```py") == ""


def test_an_opening_tag_without_its_end_is_not_kept() -> None:
    assert clean_result("[MAIN lang=en-US]Thank you!") == "Thank you!"
    assert clean_result("[ITEM]謝謝") == "謝謝"
    assert clean_result("See [MAIN] in the file.") == "See [MAIN] in the file."
