"""Completion notices (notices.py): which turn ends get a card while the user is away."""

from __future__ import annotations

from notices import APPROVAL, DONE, ERROR, NOTICE_MIN_TURN_S, NoticeTracker, notice_text

AWAY = {"flit_in_front": False, "enabled": True, "quiet": False}


def _tracker(t: float = 100.0) -> NoticeTracker:
    tracker = NoticeTracker()
    tracker.turn_started("casual", "m1", t)
    return tracker


def _done(mid: str = "m1", preset: str = "casual") -> dict:
    return {"type": "done", "presetId": preset, "messageId": mid, "text": "secret reply"}


def test_a_long_turn_finished_while_away_gets_a_card_without_its_text():
    notice = _tracker().decide(_done(), 112.0, preset_name="閒聊", **AWAY)
    assert notice is not None
    assert (notice.preset_id, notice.kind, notice.text) == ("casual", DONE, "「閒聊」回覆好了")
    assert "secret" not in notice.text


def test_a_turn_ends_once():
    tracker = _tracker()
    assert tracker.decide(_done(), 112.0, **AWAY) is not None
    assert tracker.decide(_done(), 113.0, **AWAY) is None


def test_no_card_while_flit_is_in_front_and_the_turn_still_ends():
    tracker = _tracker()
    assert tracker.decide(_done(), 112.0, flit_in_front=True, enabled=True, quiet=False) is None
    assert tracker.decide(_done(), 113.0, **AWAY) is None


def test_no_card_for_a_short_turn():
    assert _tracker().decide(_done(), 100.0 + NOTICE_MIN_TURN_S - 0.1, **AWAY) is None


def test_no_card_when_turned_off_or_the_user_is_busy():
    assert _tracker().decide(_done(), 112.0, flit_in_front=False, enabled=False, quiet=False) is None
    assert _tracker().decide(_done(), 112.0, flit_in_front=False, enabled=True, quiet=True) is None


def test_stop_and_clear_end_the_turns_of_that_preset_only():
    tracker = _tracker()
    tracker.turn_started("code", "m2", 100.0)
    tracker.turn_stopped("casual")
    assert tracker.decide(_done(), 112.0, **AWAY) is None
    assert tracker.decide(_done("m2", "code"), 112.0, **AWAY) is not None


def test_turns_flit_did_not_start_are_ignored():
    # The selection toolbar's runs never pass through send_message.
    tracker = _tracker()
    assert tracker.decide(_done("other", "__inline_run__"), 112.0, **AWAY) is None
    assert tracker.decide(_done("m1", "code"), 112.0, **AWAY) is None  # another preset's id


def test_an_error_gets_its_own_card():
    event = {"type": "error", "presetId": "casual", "messageId": "m1", "error": "boom"}
    notice = _tracker().decide(event, 110.0, preset_name="閒聊", **AWAY)
    assert notice is not None and notice.kind == ERROR and notice.text == "「閒聊」回覆失敗"


def test_a_refused_second_turn_leaves_the_running_one():
    tracker = _tracker()
    tracker.turn_started("casual", "m2", 105.0)
    busy = {"type": "error", "presetId": "casual", "messageId": "m2", "error": "busy"}
    assert tracker.decide(busy, 105.1, **AWAY) is None  # its own turn, too short
    assert tracker.decide(_done(), 112.0, **AWAY) is not None


def test_an_approval_card_asks_at_once_and_keeps_the_turn():
    tracker = _tracker()
    ask = {"type": "interrupt", "presetId": "casual", "messageId": "m1", "interruptId": "i1"}
    notice = tracker.decide(ask, 100.5, preset_name="操作電腦", **AWAY)
    assert notice is not None and notice.kind == APPROVAL and notice.text == "「操作電腦」等待你允許"
    assert tracker.decide(_done(), 112.0, **AWAY) is not None


def test_other_events_are_not_turn_ends():
    tracker = _tracker()
    assert tracker.decide({"type": "delta", "presetId": "casual", "messageId": "m1"}, 112.0, **AWAY) is None
    assert tracker.decide(_done(), 112.0, **AWAY) is not None


def test_notice_text_cuts_a_long_name():
    assert notice_text("一二三四五六七八九十一二三四五六七八", DONE) == "「一二三四五六七八九十一二三四五…」回覆好了"
    assert notice_text("", DONE) == "回覆好了"
