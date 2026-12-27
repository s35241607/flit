"""Sending and stopping a turn: the process starts outside the bridge's lock, so a stop
that arrives meanwhile still drops the turn, a process that cannot start leaves no old
one behind, nothing is emitted under the lock, and stopping never waits on a read."""
from __future__ import annotations

import io
import json
import sys
import threading
import time
import types
from typing import Any

import pytest

import agy_bridge
from agy_bridge import AgyBridge, PresetSession, _close_pipes
from engines import ENGINE_AGY, ENGINE_CLAUDE_API, ENGINE_CLAUDE_CODE, ENGINE_CODEX, ENGINE_GEMINI_API

MODEL = "gemini-4-hydrogen-low"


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
        self.terminated = False

    def poll(self) -> int | None:
        return 0 if self.terminated else None

    def terminate(self) -> None:
        self.terminated = True

    def wait(self, timeout: float | None = None) -> int:
        return 0

    def kill(self) -> None:
        self.terminated = True


@pytest.fixture
def bridge(monkeypatch: pytest.MonkeyPatch):
    events: list[dict[str, Any]] = []
    b = AgyBridge(emit_event=events.append, auto_clean=False)
    b._stop_reaper.set()
    b.events = events  # type: ignore[attr-defined]
    monkeypatch.setattr(agy_bridge, "clean_conversation_async", lambda _cid: None)
    yield b


def _new(preset_id: str = "casual", model: str = MODEL, **kw: Any) -> PresetSession:
    return PresetSession(preset_id=preset_id, model=model, proc=_FakeProc(), **kw)  # type: ignore[arg-type]


def _settled(b: AgyBridge, preset_id: str = "casual") -> None:
    """Wait for the send thread of `preset_id` to end."""
    deadline = time.monotonic() + 5
    while preset_id in b._dispatch_counts:
        assert time.monotonic() < deadline, "the send thread did not end"
        time.sleep(0.005)


def _errors(b: AgyBridge) -> list[str]:
    return [e["error"] for e in b.events if e["type"] == "error"]  # type: ignore[attr-defined]


class _SlowStart:
    """A `_start_session` that waits until the test lets it return."""

    def __init__(self, session: PresetSession) -> None:
        self.session = session
        self.entered = threading.Event()
        self.release = threading.Event()

    def __call__(self, *_a: Any) -> PresetSession:
        self.entered.set()
        assert self.release.wait(5)
        return self.session


@pytest.mark.parametrize("how", ["stop", "clear", "restore"])
def test_a_stop_while_the_process_starts_drops_the_turn(
    bridge: AgyBridge, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    fresh = _new()
    start = _SlowStart(fresh)
    monkeypatch.setattr(bridge, "_start_session", start)
    bridge.send_message("casual", "m1", "你好", "", MODEL)
    assert start.entered.wait(5)
    if how == "stop":
        bridge.stop_generation("casual", auto_clean=False)
    elif how == "clear":
        bridge.clear_session("casual", auto_clean=False)
    else:
        bridge.restore_context("casual", [{"user": "舊題", "assistant": "舊答", "attachments": []}], auto_clean=False)
    start.release.set()
    _settled(bridge)
    assert fresh.proc.stdin.getvalue() == ""  # type: ignore[attr-defined]  # nothing was sent
    assert not fresh.busy and fresh.current_message_id is None
    assert not fresh.first_turn_sent  # its first real turn still gets the instructions
    assert bridge.events == []  # type: ignore[attr-defined]
    assert not bridge.has_active_streams()


def test_a_turn_sent_after_a_stop_goes_through(bridge: AgyBridge, monkeypatch: pytest.MonkeyPatch) -> None:
    fresh = _new()
    monkeypatch.setattr(bridge, "_start_session", lambda *_a: fresh)
    bridge.stop_generation("casual", auto_clean=False)
    bridge.send_message("casual", "m1", "你好", "", MODEL)
    assert fresh.proc.written.wait(5)  # type: ignore[attr-defined]
    _settled(bridge)
    assert fresh.busy and fresh.current_message_id == "m1" and fresh.first_turn_sent


def test_a_stop_after_the_turn_was_written_ends_the_process(bridge: AgyBridge, monkeypatch: pytest.MonkeyPatch) -> None:
    fresh = _new()
    monkeypatch.setattr(bridge, "_start_session", lambda *_a: fresh)
    bridge.send_message("casual", "m1", "你好", "", MODEL)
    assert fresh.proc.written.wait(5)  # type: ignore[attr-defined]
    _settled(bridge)
    bridge.stop_generation("casual", auto_clean=False)
    assert fresh.proc.terminated and "casual" not in bridge._sessions  # type: ignore[attr-defined]


def test_a_process_that_cannot_start_does_not_leave_the_old_one(
    bridge: AgyBridge, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = _new(model="gemini-4-helium-low")
    bridge._sessions["casual"] = old

    def _fail(*_a: Any) -> PresetSession:
        raise RuntimeError("找不到 Antigravity CLI")

    monkeypatch.setattr(bridge, "_start_session", _fail)
    bridge.send_message("casual", "m1", "你好", "", MODEL)
    _settled(bridge)
    assert old.proc.terminated  # type: ignore[attr-defined]  # (it was left running, unreachable)
    assert "casual" not in bridge._sessions
    assert _errors(bridge) == ["找不到 Antigravity CLI"]


def test_the_busy_error_is_not_emitted_under_the_lock(bridge: AgyBridge) -> None:
    """_emit waits for the UI thread; under the lock it deadlocked with a UI-thread
    caller waiting for that lock."""
    busy = _new()
    busy.busy, busy.current_message_id = True, "m0"
    bridge._sessions["casual"] = busy
    held: list[bool] = []

    emit = bridge._emit

    def _emit(event: dict[str, Any]) -> None:
        free = bridge._lock.acquire(timeout=1)
        if free:
            bridge._lock.release()
        held.append(not free)
        emit(event)

    bridge._emit = _emit
    bridge.send_message("casual", "m1", "再一題", "", MODEL)
    _settled(bridge)
    assert _errors(bridge) == [agy_bridge._BUSY_ERROR]
    assert held == [False]
    assert busy.current_message_id == "m0" and not busy.proc.terminated  # type: ignore[attr-defined]


def test_stop_does_not_wait_for_an_api_stream_to_close(bridge: AgyBridge) -> None:
    release = threading.Event()
    closed = threading.Event()

    def _closer() -> None:  # like resp.close() while another thread is inside read()
        release.wait(5)
        closed.set()

    cancel = threading.Event()
    bridge._api_busy["casual"] = bridge._api_cancel["casual"] = cancel
    bridge._api_closers["casual"] = _closer
    t0 = time.monotonic()
    bridge.stop_generation("casual", auto_clean=False)
    assert time.monotonic() - t0 < 1 and cancel.is_set() and not closed.is_set()
    release.set()
    assert closed.wait(5)


def test_pipes_are_closed_without_waiting_for_a_reader() -> None:
    class _Pipe:
        closed = False

        def close(self) -> None:
            self.closed = True

    class _Proc:
        def __init__(self) -> None:
            self.stdin, self.stdout, self.stderr = _Pipe(), _Pipe(), _Pipe()

    done = threading.Event()
    reader = threading.Thread(target=done.wait, daemon=True)
    reader.start()
    proc = _Proc()
    _close_pipes(proc, reader)
    assert proc.stdin.closed and proc.stdout.closed and not proc.stderr.closed  # its reader is still in a read
    done.set()
    reader.join(5)
    _close_pipes(proc, reader)
    assert proc.stderr.closed


# --- which engine's history is current ------------------------------------------------


def _cli_turn(b: AgyBridge, user: str, answer: str, engine: str = ENGINE_AGY) -> None:
    s = _new(engine=engine)
    b._sessions["casual"] = s
    s.busy, s.current_message_id, s.current_user_text = True, "m", user
    b._turn_finished(s, True, answer, "")


def test_an_api_engine_catches_up_after_another_engine_answered(bridge: AgyBridge) -> None:
    rich = [
        {"role": "user", "content": [{"type": "image", "source": {}}, {"type": "text", "text": "第一題"}]},
        {"role": "assistant", "content": [{"type": "text", "text": "第一答"}]},
    ]
    bridge._claude_histories["casual"] = list(rich)
    bridge._record_transcript("casual", "第一題", "第一答", ENGINE_CLAUDE_API)

    # Its own turn was the newest: the history (with the image) is kept as it is.
    bridge._seed_external_from_transcript("casual", ENGINE_CLAUDE_API)
    assert bridge._claude_histories["casual"] == rich

    # The model was changed to agy for one turn, and back.
    _cli_turn(bridge, "第二題", "第二答")
    held = bridge._claude_histories["casual"]
    bridge._seed_external_from_transcript("casual", ENGINE_CLAUDE_API)
    assert held is bridge._claude_histories["casual"]  # rebuilt in place
    assert [m["content"][0]["text"] for m in held] == ["第一題", "第一答", "第二題", "第二答"]

    # Codex never answered: its empty history is filled the same way.
    bridge._seed_external_from_transcript("casual", ENGINE_CODEX)
    assert bridge._codex_histories["casual"] == [
        ("user", "第一題"), ("assistant", "第一答"), ("user", "第二題"), ("assistant", "第二答"),
    ]
    bridge._seed_external_from_transcript("casual", ENGINE_GEMINI_API)
    assert bridge._api_histories["casual"][-1] == {"role": "model", "parts": [{"text": "第二答"}]}


def test_a_restored_conversation_is_not_rebuilt(bridge: AgyBridge) -> None:
    bridge.restore_context("casual", [{"user": "q", "assistant": "a", "attachments": []}], auto_clean=False)
    before = [dict(m) for m in bridge._claude_histories["casual"]]
    bridge._seed_external_from_transcript("casual", ENGINE_CLAUDE_API)
    assert bridge._claude_histories["casual"] == before
    assert "casual" not in bridge._transcript_engine


def test_clear_forgets_which_engine_answered(bridge: AgyBridge) -> None:
    _cli_turn(bridge, "q", "a", ENGINE_CLAUDE_CODE)
    assert bridge._transcript_engine["casual"] == ENGINE_CLAUDE_CODE
    bridge.clear_session("casual", auto_clean=False)
    assert "casual" not in bridge._transcript_engine


# --- Claude API client ------------------------------------------------------------------


def test_a_client_without_a_key_is_built_again_each_time(bridge: AgyBridge, monkeypatch: pytest.MonkeyPatch) -> None:
    built: list[dict[str, Any]] = []

    class _Client:
        def __init__(self, **kw: Any) -> None:
            built.append(kw)

        def close(self) -> None:
            pass

    monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(Anthropic=_Client))
    # No key: the Console login is read when the client is built, so one made after a
    # failed turn is found by the next.
    assert bridge._get_anthropic_client("") is not bridge._get_anthropic_client("")
    assert built == [{}, {}]
    with_key = bridge._get_anthropic_client("sk-test")
    assert bridge._get_anthropic_client("sk-test") is with_key
    assert built[2:] == [{"api_key": "sk-test"}]


def test_a_claude_api_preset_loads_the_sdk_ahead_and_sends_nothing(
    bridge: AgyBridge, monkeypatch: pytest.MonkeyPatch
) -> None:
    built = threading.Event()

    class _Client:  # no other method: a request would fail
        def __init__(self, **_kw: Any) -> None:
            built.set()

    monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(Anthropic=_Client))
    bridge._anthropic_api_key = "sk-test"
    bridge.prewarm(agy_bridge.INLINE_STANDBY, "", "capi:claude-x")
    assert not built.wait(0.1)  # not while the toolbar opens
    bridge.prewarm("casual", "", "capi:claude-x")
    assert built.wait(5)
    assert not bridge._sessions


# --- Codex ------------------------------------------------------------------------------


class _CodexProc:
    def __init__(self, lines: list[dict[str, Any]], stderr: str = "") -> None:
        self.stdin = io.StringIO()
        self.stdout = io.StringIO("".join(json.dumps(line) + "\n" for line in lines))
        self.stderr = io.StringIO(stderr)

    def wait(self, timeout: float | None = None) -> int:
        return 0

    def poll(self) -> int:
        return 0

    def kill(self) -> None:
        pass

    def terminate(self) -> None:
        pass


def _run_codex(bridge: AgyBridge, monkeypatch: pytest.MonkeyPatch, proc: _CodexProc) -> dict[str, Any]:
    monkeypatch.setattr(agy_bridge, "find_codex_executable", lambda: "codex.exe")
    monkeypatch.setattr(agy_bridge.subprocess, "Popen", lambda *_a, **_k: proc)
    out: dict[str, Any] = {"deltas": []}
    bridge._run_codex(
        "casual", "gpt-5.5", "prompt", [], threading.Event(),
        out["deltas"].append,
        lambda text, _elapsed, tokens: out.update(done=text, tokens=tokens),
        lambda msg: out.update(error=msg),
    )
    return out


def test_codex_error_event_does_not_void_an_answer(bridge: AgyBridge, monkeypatch: pytest.MonkeyPatch) -> None:
    out = _run_codex(bridge, monkeypatch, _CodexProc([
        {"type": "error", "message": "Reconnecting... 1/5"},
        {"type": "item.completed", "item": {"type": "agent_message", "text": "答案"}},
        {"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 2}},
    ]))
    assert out.get("done") == "答案" and out["tokens"] == 12 and "error" not in out


def test_codex_error_without_an_answer_is_reported(bridge: AgyBridge, monkeypatch: pytest.MonkeyPatch) -> None:
    out = _run_codex(bridge, monkeypatch, _CodexProc([
        {"type": "turn.failed", "error": {"message": "model overloaded"}},
    ]))
    assert "done" not in out and "model overloaded" in out["error"]


def test_codex_events_of_another_shape_keep_the_answer(bridge: AgyBridge, monkeypatch: pytest.MonkeyPatch) -> None:
    out = _run_codex(bridge, monkeypatch, _CodexProc([
        {"type": "item.completed", "item": "odd"},
        {"type": "item.completed", "item": {"type": "agent_message", "text": ["odd"]}},
        {"type": "item.completed", "item": {"type": "agent_message", "text": "答案"}},
        {"type": "turn.completed", "usage": {"input_tokens": "x"}},
    ]))
    assert out["done"] == "答案" and "error" not in out
