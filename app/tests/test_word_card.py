from __future__ import annotations

import pytest

import selection_tooltip as st
from word_card import (
    WORD_EXAMPLE_TURN,
    WordCard,
    WordMemory,
    detail_prompt,
    is_chinese,
    looks_like_word,
    parse_word,
    quick_card,
    quick_prompt,
    with_term,
)

ANSWER = """[WORD lang=en-US]arrogant[/WORD] — /ˈærəɡənt/
[MEAN]傲慢的、自大的[/MEAN] — 形容詞
[EX]He was too arrogant to listen.[/EX] — 他太傲慢，聽不進別人的話。
[SYN]haughty、conceited, haughty[/SYN]
[ANT]humble、modest[/ANT]
[FORM]arrogance（名詞）、arrogantly (副詞)[/FORM]
[USE]語氣負面；想說有自信用 confident。[/USE]"""


def test_every_field_is_read() -> None:
    card = parse_word(ANSWER)
    assert card is not None
    assert (card.word, card.lang, card.sound) == ("arrogant", "en-US", "/ˈærəɡənt/")
    assert card.means == [("傲慢的、自大的", "形容詞")]
    assert card.examples == [("He was too arrogant to listen.", "他太傲慢，聽不進別人的話。")]
    assert card.synonyms == ["haughty", "conceited"]
    assert card.antonyms == ["humble", "modest"]
    assert card.forms == [("arrogance", "名詞"), ("arrogantly", "副詞")]
    assert card.usage.startswith("語氣負面")
    assert card.spoken == ("arrogant", "en-US")


def test_a_paste_takes_one_translation() -> None:
    assert parse_word(ANSWER).paste_text == "傲慢的"
    aside = parse_word("[WORD]deadlock[/WORD]\n[MEAN]僵持（談判、爭執時）、僵局[/MEAN] — 名詞")
    assert aside.paste_text == "僵持"
    items = parse_word("[ITEM lang=en-US]arrogance[/ITEM] — 名詞\n[ITEM lang=en-US]pride[/ITEM] — 名詞")
    assert items.paste_text == "arrogance"
    assert items.spoken == ("arrogance, pride", "en-US")


def test_a_streaming_answer_only_grows_and_shows_no_tag() -> None:
    shown = ""
    for end in range(len(ANSWER) + 1):
        card = parse_word(ANSWER[:end])
        text = card.plain() if card else ""
        assert "[" not in text
        assert len(text) >= len(shown)
        shown = text
    assert "同義：haughty、conceited" in shown


def test_other_answers_are_no_word_card() -> None:
    assert parse_word("[MAIN lang=zh-TW]你好[/MAIN]") is None
    assert parse_word("意外之喜") is None
    assert parse_word("[WORD]...[/WORD]") is None
    assert parse_word("") is None


@pytest.mark.parametrize("text", ["arrogant", "take off", "傲慢", "取り消す", "well-known", "It's", "arrogant.", "café"])
def test_words(text: str) -> None:
    assert looks_like_word(text)


@pytest.mark.parametrize(
    "text",
    ["", "  ", "1234", "C:\\Users", "a@b.com", "https://x.y", "Hello, how are you", "one two three four five",
     "這是一個很長的句子不是單字喔", "line\nline", "foo_bar", "...", "get(x)"],
)
def test_not_words(text: str) -> None:
    assert not looks_like_word(text)


def _tooltip() -> tuple[st.FloatingSelectionTooltip, list]:
    n = lambda *_a: None  # noqa: E731
    did: list = []
    tip = st.FloatingSelectionTooltip(
        lambda: None, n, n, n, on_speak=lambda k, t, lang: did.append((k, t, lang)), on_stop_speech=n
    )
    tip._run_action = lambda _id: did.append(("run", tip._text))  # type: ignore[method-assign]
    tip._start_press = n  # type: ignore[method-assign]
    tip._show_result_on_ui_thread = (  # type: ignore[method-assign]
        lambda title, result, streaming, elapsed, word=None, settled=False: did.append(("show", word and word.word, settled))
    )
    tip._text, tip._mode = "arrogant", "result"
    tip._word = parse_word(ANSWER)
    tip._result_text = tip._word.paste_text
    return tip, did


def test_a_word_of_the_card_is_looked_up_and_back() -> None:
    tip, did = _tooltip()
    tip._trigger_item({"kind": "lookup", "word": "haughty"})
    assert did == [("run", "haughty")] and tip._word_view()
    tip._streaming = True
    tip._trigger_item({"kind": "lookup", "word": "modest"})  # not while one is written
    assert len(did) == 1
    tip._streaming = False
    tip._trigger_item({"kind": "back"})
    assert did[-1] == ("show", "arrogant", True)
    assert tip._text == "arrogant" and tip._word_trail == []
    tip._trigger_item({"kind": "back"})
    assert len(did) == 2


def test_another_action_works_on_the_selected_text_again() -> None:
    tip, _did = _tooltip()
    tip._trigger_item({"kind": "lookup", "word": "haughty"})
    tip._forget_lookups()
    assert tip._text == "arrogant" and tip._word_trail == []


def test_the_card_speaks_the_word_not_its_translation() -> None:
    tip, did = _tooltip()
    tip._toggle_speech("speak_slow")
    assert did == [("speak_slow", "arrogant", "en-US")]


def test_a_word_is_asked_for_twice_the_translation_first() -> None:
    # Every rule more makes the model think before it answers: this one has to stay short.
    assert quick_prompt("arrogant").endswith("\narrogant") and len(quick_prompt("arrogant")) < 70
    assert "英文" in quick_prompt("傲慢") and "繁體中文" in quick_prompt("arrogant")
    assert detail_prompt("arrogant").endswith("\n\narrogant")
    assert "[WORD" in detail_prompt("arrogant") and "[ITEM" in detail_prompt("傲慢")
    assert is_chinese("傲慢") and is_chinese("「傲慢」") and not is_chinese("取り消す") and not is_chinese("C槽 disk")


def test_the_examples_are_in_the_format_that_is_read() -> None:
    word = parse_word(detail_prompt("x").split("\n\n")[0])
    assert word is not None and word.word == "deadlock" and len(word.means) == 2 and word.usage and word.antonyms
    items = parse_word(detail_prompt("傲慢").split("\n\n")[0])
    assert items is not None and [i[0] for i in items.items] == ["modest", "humble"]


def test_the_translation_alone_is_a_card() -> None:
    card = quick_card(" arrogant ", "傲慢的。\n")
    assert card is not None and (card.word, card.means, card.paste_text) == ("arrogant", [("傲慢的", "")], "傲慢的")
    chinese = quick_card("傲慢", "arrogant")
    assert chinese is not None and chinese.items == [("arrogant", "", "en-US")] and chinese.paste_text == "arrogant"
    assert quick_card("arrogant", " \n") is None


def test_the_word_before_an_arrow_is_no_translation() -> None:
    card = quick_card("取り消す", "取り消す → 撤銷")
    assert card is not None and card.paste_text == "撤銷"


def test_the_entry_keeps_the_translation_already_shown() -> None:
    quick = quick_card("arrogant", "傲慢的")
    assert quick is not None
    assert with_term(None, quick) is quick
    lines = ANSWER.split("\n")
    for end in range(1, len(lines) + 1):  # as the rows come in
        assert with_term(parse_word("\n".join(lines[:end])), quick).paste_text == "傲慢的"
    other = quick_card("arrogant", "自大的")
    assert other is not None
    card = with_term(parse_word(ANSWER), other)
    assert card.means == [("自大的、傲慢的", "形容詞")] and card.synonyms == ["haughty", "conceited"]
    full = parse_word("[WORD]full[/WORD]\n[MEAN]滿的、充滿的[/MEAN] — 形容詞\n[MEAN]完整的、全部的[/MEAN] — 形容詞")
    term = quick_card("full", "完整")
    assert full is not None and term is not None
    assert [m for m, _pos in with_term(full, term).means] == ["完整、全部的", "滿的、充滿的"]
    plane = parse_word("[WORD]take off[/WORD]\n[MEAN]離地、起飛（飛機）[/MEAN] — 動詞")
    leaves = quick_card("take off", "起飛")
    assert plane is not None and leaves is not None
    assert with_term(plane, leaves).means == [("起飛、離地", "動詞")]
    echo = quick_card("arrogant", "Arrogant")
    assert echo is not None and with_term(parse_word(ANSWER), echo).paste_text == "傲慢的"
    # A sentence after all, or an answer of another kind: the translation stands.
    assert with_term(WordCard(items=[("a", "", "")]), quick) is quick


def test_the_translations_of_a_chinese_word_keep_the_first() -> None:
    quick = quick_card("謙虛", "humble")
    assert quick is not None
    rows = "[ITEM lang=en-US]modest[/ITEM] — 最常用\n[ITEM lang=en-US]Humble[/ITEM] — 更謙卑"
    assert [i[0] for i in with_term(parse_word(rows.split("\n")[0]), quick).items] == ["humble", "modest"]
    assert with_term(parse_word(rows), quick).items[0] == ("Humble", "更謙卑", "en-US")


def test_the_placeholder_fills_the_card() -> None:
    assert len(st.word_skeleton(300, 17)) == 17
    assert st.word_skeleton(300, 17)[:3] == list(st.WORD_SKELETON[:3])
    assert st.word_skeleton(10, 17) == [] and st.word_skeleton(-5, 17) == [] and st.word_skeleton(50, 0) == []


def test_the_example_of_the_preset_is_a_whole_entry() -> None:
    card = parse_word(WORD_EXAMPLE_TURN)
    assert card is not None and card.word == "deadlock" and len(card.means) == 2 and card.usage


def test_a_word_asked_again_is_known() -> None:
    memory = WordMemory()
    quick = {"word": "arrogant", "text": "傲慢", "lang": ""}
    memory.ask("m1", "cc:a", "arrogant")
    memory.translated("m1", quick)
    memory.observe({"type": "delta", "messageId": "m1", "text": ANSWER})
    assert memory.known("cc:a", "arrogant") is None  # not while it is written
    memory.observe({"type": "done", "messageId": "m1", "text": ANSWER})
    assert memory.known("cc:a", " arrogant ") == (ANSWER, quick)
    assert memory.known("cc:b", "arrogant") is None and memory.known("cc:a", "Arrogant") is None
    memory.forget("arrogant")
    assert memory.known("cc:a", "arrogant") is None


def test_only_a_finished_entry_is_kept() -> None:
    memory = WordMemory()
    memory.ask("m1", "m", "thanks")
    memory.observe({"type": "done", "messageId": "m1", "text": "[MAIN lang=zh-TW]謝謝[/MAIN]"})
    memory.ask("m2", "m", "arrogant")
    memory.observe({"type": "error", "messageId": "m2", "text": ANSWER})
    memory.observe({"type": "done", "messageId": "other", "text": ANSWER})
    assert memory.known("m", "thanks") is None and memory.known("m", "arrogant") is None


def test_a_translation_that_came_too_late_is_not_kept() -> None:
    """The page shows the reply's own by then: the same card has to come again."""
    memory = WordMemory()
    memory.ask("m1", "m", "arrogant")
    memory.observe({"type": "delta", "messageId": "m1", "text": ANSWER[:90]})
    memory.translated("m1", {"word": "arrogant", "text": "自負", "lang": ""})
    memory.observe({"type": "done", "messageId": "m1", "text": ANSWER})
    assert memory.known("m", "arrogant") == (ANSWER, None)


def test_the_memory_has_an_end() -> None:
    memory = WordMemory()
    for i in range(memory.MAX_WORDS + 5):
        memory.ask(f"m{i}", "m", f"word{i}")
        memory.observe({"type": "done", "messageId": f"m{i}", "text": ANSWER})
    assert len(memory._known) == memory.MAX_WORDS and memory.known("m", "word0") is None
