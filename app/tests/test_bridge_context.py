"""The engine's context follows the conversation on screen: regenerate drops the old
exchange, a new agy / Claude Code process replays earlier turns, and a saved
conversation can be restored into every engine's history."""
from __future__ import annotations

import io
import json
import threading
from typing import Any

import pytest

import agy_bridge
from agy_bridge import HISTORY_MAX_TURNS, AgyBridge, PresetSession, _trim_history
from engines import ENGINE_CLAUDE_API, ENGINE_CODEX, ENGINE_GEMINI_API


class _FakeStdin(io.StringIO):
    def __init__(self, written: threading.Event) -> None:
        super().__init__()
        self._written = written

    def flush(self) -> None:
        super().flush()
        self._written.set()


class _FakeProc:
    def __init__(self) -> None:
        self.written = threading.Event()
        self.stdin = _FakeStdin(self.written)

    def poll(self) -> None:
        return None

    def terminate(self) -> None:
        pass

    def wait(self, timeout: float | None = None) -> int:
        return 0

    def kill(self) -> None:
        pass


@pytest.fixture
def bridge(monkeypatch: pytest.MonkeyPatch):
    events: list[dict[str, Any]] = []
    b = AgyBridge(emit_event=events.append, auto_clean=False)
    b.events = events  # type: ignore[attr-defined]
    monkeypatch.setattr(agy_bridge, "clean_conversation_async", lambda _cid: None)
    yield b
    b._stop_reaper.set()


def _session(b: AgyBridge, preset_id: str, model: str = "gemini-4-hydrogen-low") -> PresetSession:
    s = PresetSession(preset_id=preset_id, model=model, proc=_FakeProc())  # type: ignore[arg-type]
    b._sessions[preset_id] = s
    return s


def _turns(n: int) -> list[dict[str, Any]]:
    return [{"conv": "c1", "ts": i, "user": f"q{i}", "assistant": f"a{i}", "attachments": []} for i in range(n)]


def test_trim_history_keeps_newest_pairs_and_drops_old_attachments() -> None:
    history: list[Any] = []
    for i in range(HISTORY_MAX_TURNS + 3):
        history.append({"role": "user", "parts": [{"text": f"q{i}"}, {"inlineData": {"data": "x"}}]})
        history.append({"role": "model", "parts": [{"text": f"a{i}"}]})
    _trim_history(history)
    assert len(history) == HISTORY_MAX_TURNS * 2
    assert history[0]["parts"][0]["text"] == "q3"
    assert history[0]["parts"][1] == {"text": "[附件已省略]"}
    assert history[-2]["parts"][1] == {"inlineData": {"data": "x"}}  # newest keeps it


def test_finished_cli_turn_joins_transcript(bridge: AgyBridge) -> None:
    s = _session(bridge, "casual")
    s.busy, s.current_message_id, s.current_user_text = True, "m1", "你好"
    bridge._turn_finished(s, True, "嗨", "")
    assert bridge._transcripts["casual"] == [("user", "你好"), ("assistant", "嗨")]
    assert bridge.events[-1]["type"] == "done"


def test_failed_cli_turn_is_not_kept(bridge: AgyBridge) -> None:
    s = _session(bridge, "casual")
    s.busy, s.current_message_id, s.current_user_text = True, "m1", "你好"
    bridge._turn_finished(s, False, "", "boom")
    assert "casual" not in bridge._transcripts


def test_new_process_replays_earlier_turns(bridge: AgyBridge, monkeypatch: pytest.MonkeyPatch) -> None:
    bridge._transcripts["casual"] = [("user", "第一題"), ("assistant", "第一答")]
    fresh = PresetSession(preset_id="casual", model="gemini-4-hydrogen-low", proc=_FakeProc())  # type: ignore[arg-type]
    monkeypatch.setattr(bridge, "_start_session", lambda *_a: fresh)
    bridge.send_message("casual", "m2", "第二題", "", "gemini-4-hydrogen-low")
    assert fresh.proc.written.wait(5)  # type: ignore[attr-defined]
    payload = json.loads(fresh.proc.stdin.getvalue().splitlines()[0])["message"]["content"]  # type: ignore[attr-defined]
    assert "[Conversation so far]\nUser: 第一題\n\nAssistant: 第一答" in payload
    assert payload.endswith("[User Message]\n第二題")
    assert fresh.current_user_text == "第二題"


def test_drop_last_turn_edits_only_the_engine_that_answered(bridge: AgyBridge) -> None:
    pair = [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}]
    bridge._claude_histories["p"] = list(pair) * 2
    bridge._api_histories["p"] = list(pair)
    bridge._last_engine["p"] = ENGINE_CLAUDE_API
    assert bridge.drop_last_turn("p", auto_clean=False) is True
    assert len(bridge._claude_histories["p"]) == 2
    assert len(bridge._api_histories["p"]) == 2  # Gemini history untouched


def _next_payload(b: AgyBridge, s: PresetSession, text: str) -> str:
    b.send_message("p", "m9", text, "sys", s.model)
    assert s.proc.written.wait(5)  # type: ignore[attr-defined]
    return s.proc.stdin.getvalue()  # type: ignore[attr-defined]


def test_a_known_answer_is_part_of_the_conversation(bridge: AgyBridge) -> None:
    """The running process was not asked: it hears of the turn before its next message, once."""
    s = _session(bridge, "p")
    s.first_turn_sent = True
    assert bridge.answer_known("p", "m1", "arrogant", "ENTRY", s.model) is True
    done = bridge.events[-1]  # type: ignore[attr-defined]
    assert (done["type"], done["messageId"], done["text"]) == ("done", "m1", "ENTRY")
    assert bridge._transcripts["p"] == [("user", "arrogant"), ("assistant", "ENTRY")]
    assert bridge.last_user_text("p") == "arrogant"
    sent = _next_payload(bridge, s, "use it in a sentence")
    assert sent.index("arrogant") < sent.index("ENTRY") < sent.index("use it in a sentence")
    with s.lock:
        assert s.unseen == []


def test_a_known_answer_waits_for_a_running_turn(bridge: AgyBridge) -> None:
    _session(bridge, "p").busy = True
    assert bridge.answer_known("p", "m1", "arrogant", "ENTRY", "x") is False
    assert not bridge.events and "p" not in bridge._transcripts  # type: ignore[attr-defined]


def test_an_api_engine_learns_a_known_answer(bridge: AgyBridge) -> None:
    bridge._record_transcript("p", "q1", "a1", ENGINE_CLAUDE_API)
    bridge._claude_histories["p"] = [
        {"role": r, "content": [{"type": "text", "text": t}]} for r, t in (("user", "q1"), ("assistant", "a1"))
    ]
    assert bridge.answer_known("p", "m1", "arrogant", "ENTRY", "capi:x")
    bridge._seed_external_from_transcript("p", ENGINE_CLAUDE_API)
    assert [t["content"][0]["text"] for t in bridge._claude_histories["p"]] == ["q1", "a1", "arrogant", "ENTRY"]


def test_drop_last_turn_on_cli_ends_the_idle_process(bridge: AgyBridge) -> None:
    _session(bridge, "p")
    bridge._transcripts["p"] = [("user", "q1"), ("assistant", "a1"), ("user", "q2"), ("assistant", "a2")]
    bridge._last_engine["p"] = "agy"
    assert bridge.drop_last_turn("p", auto_clean=False) is True
    assert bridge._transcripts["p"] == [("user", "q1"), ("assistant", "a1")]
    assert "p" not in bridge._sessions  # next turn starts a process that replays q1/a1


def test_restore_context_fills_every_engine(bridge: AgyBridge) -> None:
    bridge._transcripts["p"] = [("user", "old"), ("assistant", "old")]
    turns = _turns(HISTORY_MAX_TURNS + 2)
    turns[-1]["attachments"] = ["shot.png"]
    turns[-1]["user"] = ""
    assert bridge.restore_context("p", turns, auto_clean=False) == HISTORY_MAX_TURNS
    gem = bridge._api_histories["p"]
    assert gem[0] == {"role": "user", "parts": [{"text": "q2"}]}
    assert gem[1] == {"role": "model", "parts": [{"text": "a2"}]}
    assert bridge._claude_histories["p"][-1] == {"role": "assistant", "content": [{"type": "text", "text": f"a{HISTORY_MAX_TURNS + 1}"}]}
    assert bridge._codex_histories["p"][-2] == ("user", "（附件：shot.png）")
    assert bridge._transcripts["p"][0] == ("user", "q2")
    # Nothing answered yet: regenerating the restored last turn drops it everywhere.
    bridge.drop_last_turn("p", auto_clean=False)
    for store in (bridge._api_histories, bridge._claude_histories, bridge._codex_histories, bridge._transcripts):
        assert len(store["p"]) == (HISTORY_MAX_TURNS - 1) * 2


def test_clear_session_forgets_transcript_and_engine(bridge: AgyBridge) -> None:
    bridge._transcripts["p"] = [("user", "q"), ("assistant", "a")]
    bridge._last_engine["p"] = ENGINE_CODEX
    bridge._codex_histories["p"] = [("user", "q"), ("assistant", "a")]
    bridge.clear_session("p", auto_clean=False)
    assert "p" not in bridge._transcripts and "p" not in bridge._last_engine
    assert "p" not in bridge._codex_histories


def _cleared_with_undo(b: AgyBridge) -> None:
    b._transcripts["p"] = [("user", "q"), ("assistant", "a")]
    b._transcript_engine["p"] = b._last_engine["p"] = ENGINE_CODEX
    b._codex_histories["p"] = [("user", "q"), ("assistant", "a")]
    b.clear_session("p", auto_clean=False, undo_id="u1")
    assert "p" not in b._transcripts and "p" not in b._codex_histories


def test_a_cleared_conversation_can_be_put_back_once(bridge: AgyBridge) -> None:
    _cleared_with_undo(bridge)
    assert bridge.undo_clear("p", "other") is False
    assert bridge.undo_clear("p", "u1") is True
    assert bridge._transcripts["p"] == bridge._codex_histories["p"] == [("user", "q"), ("assistant", "a")]
    assert bridge._last_engine["p"] == bridge._transcript_engine["p"] == ENGINE_CODEX
    assert bridge.undo_clear("p", "u1") is False


def test_after_an_undo_the_new_process_hears_the_conversation(bridge: AgyBridge) -> None:
    _cleared_with_undo(bridge)
    s = _session(bridge, "p")  # started ahead by the clear, sent nothing yet
    assert bridge.undo_clear("p", "u1") is True
    assert "[Conversation so far]\\nUser: q\\n\\nAssistant: a" in _next_payload(bridge, s, "next")


def test_a_cleared_conversation_is_not_kept_for_long(bridge: AgyBridge) -> None:
    _cleared_with_undo(bridge)
    assert bridge._cleared is not None
    bridge._reap_once(bridge._cleared.at + agy_bridge.CLEARED_KEEP_S + 1)
    assert bridge._cleared is None
    _cleared_with_undo(bridge)
    bridge._cleared.at -= agy_bridge.CLEARED_KEEP_S + 1  # the reaper has not come by yet
    assert bridge.undo_clear("p", "u1") is False


def test_clearing_the_empty_chat_again_keeps_the_conversation(bridge: AgyBridge) -> None:
    _cleared_with_undo(bridge)
    bridge.clear_session("p", auto_clean=False, undo_id="u1")
    assert bridge.undo_clear("p", "u1") is True
    assert bridge._transcripts["p"] == [("user", "q"), ("assistant", "a")]


def test_a_new_message_ends_the_undo(bridge: AgyBridge) -> None:
    _cleared_with_undo(bridge)
    s = _session(bridge, "p")
    assert "Assistant: a" not in _next_payload(bridge, s, "something new")
    assert bridge.undo_clear("p", "u1") is False


def test_a_word_answered_from_memory_ends_the_undo_too(bridge: AgyBridge) -> None:
    _cleared_with_undo(bridge)  # (it never reaches send_message)
    assert bridge.answer_known("p", "m2", "word", "ENTRY", "x") is True
    assert bridge.undo_clear("p", "u1") is False
    assert bridge._transcripts["p"] == [("user", "word"), ("assistant", "ENTRY")]


def test_a_clear_without_undo_keeps_nothing(bridge: AgyBridge) -> None:
    bridge._transcripts["p"] = [("user", "q"), ("assistant", "a")]
    bridge.clear_session("p", auto_clean=False)
    assert bridge._cleared is None


def test_gemini_instructions_say_attachments_are_inline(bridge: AgyBridge) -> None:
    text = bridge._build_initial_instructions("Be brief.", ENGINE_GEMINI_API)
    assert "view_file" not in text
    assert "[Persona / Theme Instructions]\nBe brief." in text
