"""改寫對照: what counts as a change, turning one back, and how it is laid out."""

from text_diff import MAX_TOKENS, compare, lay_out

OLD = "Hi Anna, I want to ask about the report, can you send me it before Friday?"
NEW = "Hi Anna, I'd like to ask about the report. Could you send it to me by Friday?"


def _sides(diff):
    return [(p.old, p.new) for p in diff.pieces if p.changed]


def _back(diff):
    for i in diff.changes:
        diff.toggle(i)
    return diff.text()


def test_all_changes_give_the_new_text_and_none_the_old():
    for old, new in [(OLD, NEW), ("這個功能我下午會補上測試", "這項功能我會在下午補上測試。"),
                     ("a\r\nb", "a\nc\nd"), ("same", "same"), ("one two", "one  two three")]:
        diff = compare(old, new)
        assert diff.text() == new.replace("\r\n", "\n")
        if not diff.rewritten:
            assert _back(diff) == old.replace("\r\n", "\n")


def test_one_change_turned_back_leaves_the_others():
    diff = compare("I has two cat here today", "I have two cats here today")
    assert _sides(diff) == [("has", "have"), ("cat", "cats")]
    diff.toggle(diff.changes[0])
    assert diff.text() == "I has two cats here today"
    assert diff.summary() == "採用 1 / 2 處修改"


def test_no_crumbs_between_changes():
    # Only a blank or one Chinese character stayed between them: one change.
    assert len(compare("please do fix it now", "please go repair it now").changes) == 1
    assert len(compare("我想要跟你討論這個問題的細節", "我希望和你討論這個問題的細節").changes) == 1


def test_a_new_text_is_not_marked():
    diff = compare("今天天氣很好", "The weather is nice today")
    assert diff.rewritten and diff.text() == "The weather is nice today" and not diff.changes
    assert compare("a " * MAX_TOKENS, "b").rewritten


def _measure(text):
    return sum(10 if ord(c) < 128 else 20 for c in text)


def test_lines_keep_to_the_width_and_lose_nothing():
    diff = compare(OLD, NEW)
    runs, lines = lay_out(diff, _measure, 200, 5)
    assert lines == max(r.line for r in runs) + 1
    assert all(r.x + _measure(r.text.rstrip()) <= 200 for r in runs)
    assert "".join(r.text for r in runs if r.state != "old") == NEW
    assert "".join(r.text for r in runs if r.state != "new") == OLD


def test_turning_back_moves_nothing():
    diff = compare(OLD, NEW)
    before = lay_out(diff, _measure, 200, 5)
    diff.toggle(diff.changes[0])
    assert lay_out(diff, _measure, 200, 5) == before


def test_long_words_line_ends_and_punctuation():
    runs, _ = lay_out(compare("x" * 50, "x" * 50), _measure, 200)
    assert [len(r.text) for r in runs] == [20, 20, 10]
    runs, lines = lay_out(compare("好好好好好，好", "好好好好好，好"), _measure, 100)
    assert lines == 2 and not any(r.text.startswith("，") for r in runs)
    runs, lines = lay_out(compare("one\ntwo", "one two"), _measure, 400)
    assert lines == 1 and any("↵" in r.text and r.state == "old" for r in runs)
