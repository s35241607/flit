from __future__ import annotations

import pytest

import selection_tooltip as st
from word_card import looks_like_word, parse_word, word_prompt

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


def test_the_prompt_carries_the_text_last() -> None:
    assert word_prompt("arrogant").endswith("[要查的文字]\narrogant")
