"""A reply an API ended early is told apart from a complete one, says why, and never
replaces the user's text. The APIs are stood in for by their documented answers."""
from __future__ import annotations

import io
import json
import re
import sys
import threading
import types
from pathlib import Path
from typing import Any

import pytest

import agy_bridge
import history
from agy_bridge import AgyBridge
from cut_short import CUT_KINDS, claude_cut, cut_note, gemini_cut
from word_card import WordMemory

PAGE = Path(__file__).resolve().parent.parent / "ui_src" / "src"


@pytest.mark.parametrize(("reason", "kind"), [
    ("end_turn", ""), ("stop_sequence", ""), ("max_tokens", "length"),
    ("model_context_window_exceeded", "context"), (None, "ended"), ("something_new", "other"),
])
def test_claude_stop_reasons(reason: Any, kind: str) -> None:
    assert claude_cut(reason) == kind


@pytest.mark.parametrize(("reason", "kind"), [
    ("STOP", ""), ("MAX_TOKENS", "length"), ("SAFETY", "safety"), ("PROHIBITED_CONTENT", "safety"),
    ("SPII", "safety"), ("RECITATION", "recitation"), ("LANGUAGE", "other"), ("", "ended"), (None, "ended"),
])
def test_gemini_finish_reasons(reason: Any, kind: str) -> None:
    assert gemini_cut(reason) == kind


def test_the_page_knows_the_same_kinds() -> None:
    notes = (PAGE / "utils" / "incomplete.ts").read_text(encoding="utf-8")
    assert re.findall(r"^  (\w+): '", notes, re.M) == list(CUT_KINDS)


@pytest.fixture
def bridge():
    events: list[dict[str, Any]] = []
    b = AgyBridge(emit_event=events.append, auto_clean=False)
    b.events = events  # type: ignore[attr-defined]
    yield b
    b._stop_reaper.set()


def _last(b: AgyBridge, name: str) -> dict[str, Any]:
    for t in threading.enumerate():
        if t.name.startswith(name):
            t.join(5)
    return b.events[-1]  # type: ignore[attr-defined]


def _chunk(text: str = "", finish: str = "") -> dict[str, Any]:
    cand: dict[str, Any] = {}
    if text:
        cand["content"] = {"role": "model", "parts": [{"text": text}]}
    if finish:
        cand["finishReason"] = finish
    return {"candidates": [cand]}


def _gemini(monkeypatch: pytest.MonkeyPatch, *chunks: dict[str, Any], stream: bool = True) -> None:
    raw = "".join(f"data: {json.dumps(c)}\r\n\r\n" for c in chunks) if stream else json.dumps(chunks[0])
    monkeypatch.setattr(agy_bridge.urllib.request, "urlopen", lambda *_a, **_k: io.BytesIO(raw.encode()))


@pytest.mark.parametrize(("finish", "kind"), [
    ("STOP", ""), ("MAX_TOKENS", "length"), ("SAFETY", "safety"), ("", "ended"),
])
def test_a_gemini_reply_says_whether_it_is_whole(bridge, monkeypatch, finish: str, kind: str) -> None:
    _gemini(monkeypatch, _chunk("前半"), _chunk("後半", finish))
    bridge.send_message("p", "m", "q", "", "gapi:x", gemini_api_key="k")
    done = _last(bridge, "GeminiApi")
    assert (done["type"], done["text"], done["incomplete"]) == ("done", "前半後半", kind)
    # What arrived is context, so 「繼續」 has something to go on from.
    assert bridge._transcripts["p"][-1] == ("assistant", "前半後半")


def test_a_gemini_reply_cut_before_its_first_word_is_an_error(bridge, monkeypatch) -> None:
    _gemini(monkeypatch, _chunk("", "MAX_TOKENS"))
    bridge.send_message("p", "m", "q", "", "gapi:x", gemini_api_key="k")
    last = _last(bridge, "GeminiApi")
    assert last["type"] == "error" and "已達長度上限" in last["error"]
    assert "p" not in bridge._transcripts


class _Block:
    type = "text"

    def __init__(self, text: str) -> None:
        self.text = text

    def model_dump(self, **_k: Any) -> dict[str, Any]:
        return {"type": "text", "text": self.text}


def _claude(monkeypatch: pytest.MonkeyPatch, bridge: AgyBridge, text: str, reason: str) -> None:
    class _Stream:
        text_stream = [text] if text else []

        def __enter__(self) -> Any:
            return self

        def __exit__(self, *_a: Any) -> None:
            pass

        def close(self) -> None:
            pass

        def get_final_message(self) -> Any:
            return types.SimpleNamespace(stop_reason=reason, content=[_Block(text)] if text else [], usage=None)

    errors = ("AuthenticationError", "PermissionDeniedError", "NotFoundError", "RateLimitError",
              "APIStatusError", "APIConnectionError", "AnthropicError")
    monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(
        **{name: type(name, (Exception,), {}) for name in errors}))
    messages = types.SimpleNamespace(stream=lambda **_k: _Stream())
    client = types.SimpleNamespace(beta=types.SimpleNamespace(messages=messages))
    monkeypatch.setattr(bridge, "_get_anthropic_client", lambda _key: client)


@pytest.mark.parametrize(("reason", "kind"), [
    ("end_turn", ""), ("max_tokens", "length"), ("model_context_window_exceeded", "context"),
])
def test_a_claude_reply_says_whether_it_is_whole(bridge, monkeypatch, reason: str, kind: str) -> None:
    _claude(monkeypatch, bridge, "一半", reason)
    bridge.send_message("p", "m", "q", "", "capi:x")
    done = _last(bridge, "ClaudeApi")
    assert (done["type"], done["text"], done["incomplete"]) == ("done", "一半", kind)
    assert len(bridge._claude_histories["p"]) == 2


def test_a_claude_reply_cut_before_its_first_word_is_an_error(bridge, monkeypatch) -> None:
    _claude(monkeypatch, bridge, "", "max_tokens")
    bridge.send_message("p", "m", "q", "", "capi:x")
    assert _last(bridge, "ClaudeApi")["type"] == "error"
    assert bridge._claude_histories["p"] == []


def _inline(bridge: AgyBridge, model: str) -> tuple[str, str | None]:
    got: list[tuple[str, str | None]] = []
    ended = threading.Event()

    def _complete(text: str, err: str | None) -> None:
        got.append((text, err))
        ended.set()

    bridge.run_inline_oneshot("q", "", model, "k", threading.Event(), _complete)
    assert ended.wait(5)
    return got[0]


def test_the_toolbar_gets_a_cut_answer_with_its_reason(bridge, monkeypatch) -> None:
    _gemini(monkeypatch, _chunk("一半", "MAX_TOKENS"), stream=False)
    assert _inline(bridge, "gapi:x") == ("一半", cut_note("length"))
    _gemini(monkeypatch, _chunk("全部", "STOP"), stream=False)
    assert _inline(bridge, "gapi:x") == ("全部", None)
    _claude(monkeypatch, bridge, "一半", "max_tokens")
    assert _inline(bridge, "capi:x") == ("一半", cut_note("length"))


def test_history_keeps_why_and_only_known_kinds() -> None:
    turn = {"conv": "c", "user": "q", "assistant": "a"}
    history.append({**turn, "ts": 1, "incomplete": "length"})
    history.append({**turn, "ts": 2, "incomplete": ["x"]})
    history.append({**turn, "ts": 3})
    assert [t.get("incomplete") for t in history.get_conversation("c")] == ["length", None, None]
    damaged = history._parse('{"conv": "c", "ts": 1, "incomplete": {"a": 1}}')
    assert damaged is not None and "incomplete" not in damaged


def test_half_a_dictionary_entry_is_not_remembered() -> None:
    entry = "[WORD]run[/WORD]\n[MEAN]跑[/MEAN]"
    for incomplete, kept in (("length", False), ("", True)):
        words = WordMemory()
        words.ask("m", "x", "run")
        words.observe({"type": "done", "messageId": "m", "text": entry, "incomplete": incomplete})
        assert (words.known("x", "run") is not None) is kept
