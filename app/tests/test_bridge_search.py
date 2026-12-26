"""Claude Code web search: a session's caps decide its command line, search steps reach
the page as `activity` events, a session that reports more than it was started with is
ended, and the log counts searches without their queries."""
from __future__ import annotations

import io
import json
import logging
import threading
import time
from typing import Any

import pytest

import agy_bridge
from agy_bridge import INLINE_RUN, INLINE_RUN_2, INLINE_RUN_CHAT, INLINE_STANDBY_2, AgyBridge, PresetSession
from engines import ENGINE_CLAUDE_CODE, NO_CAPS, SessionCaps

SEARCH = SessionCaps(web_search=True)
MODEL = "cc:claude-haiku-5-5"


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
    b.events = events  # type: ignore[attr-defined]
    monkeypatch.setattr(agy_bridge, "clean_conversation_async", lambda _cid: None)
    yield b
    b._stop_reaper.set()


def _session(b: AgyBridge, preset_id: str = "casual", caps: SessionCaps = SEARCH, busy: bool = True) -> PresetSession:
    s = PresetSession(
        preset_id=preset_id, model=MODEL, proc=_FakeProc(), engine=ENGINE_CLAUDE_CODE, caps=caps  # type: ignore[arg-type]
    )
    b._sessions[preset_id] = s
    if busy:
        s.busy, s.current_message_id, s.current_user_text = True, "m1", "今天台北天氣？"
    return s


def _tool_start(tool_id: str = "toolu_1", name: str = "WebSearch") -> dict[str, Any]:
    return {
        "type": "stream_event",
        "event": {
            "type": "content_block_start",
            "index": 1,
            "content_block": {"type": "tool_use", "id": tool_id, "name": name, "input": {}},
        },
    }


def _tool_call(query: str, tool_id: str = "toolu_1") -> dict[str, Any]:
    return {
        "type": "assistant",
        "message": {
            "content": [
                {"type": "tool_use", "id": tool_id, "name": "WebSearch", "input": {"query": query, "mode": "standard"}}
            ]
        },
    }


def _tool_result(result: Any, tool_id: str = "toolu_1", is_error: bool = False) -> dict[str, Any]:
    return {
        "type": "user",
        "message": {
            "content": [{"type": "tool_result", "tool_use_id": tool_id, "content": "…", "is_error": is_error}]
        },
        "tool_use_result": result,
    }


def _text(text: str) -> dict[str, Any]:
    return {"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": text}}}


def _result(text: str) -> dict[str, Any]:
    return {"type": "result", "subtype": "success", "is_error": False, "result": text}


def _init(tools: list[str], mode: str = "dontAsk") -> dict[str, Any]:
    return {"type": "system", "subtype": "init", "tools": tools, "permissionMode": mode}


FOUND = {
    "query": "台北 天氣",
    "results": [
        {"tool_use_id": "srvtoolu_1", "content": [{"title": "a", "url": "https://a.example"}, {"title": "b", "url": "https://b.example"}]},
        "summary text",
    ],
    "searchCount": 1,
    "durationSeconds": 3.2,
}


def _activities(b: AgyBridge) -> list[dict[str, Any]]:
    return [e for e in b.events if e["type"] == "activity"]  # type: ignore[attr-defined]


def test_search_steps_become_activity_events(bridge: AgyBridge) -> None:
    s = _session(bridge)
    for event in (_tool_start(), _tool_call("台北 天氣"), _tool_result(FOUND)):
        bridge._handle_claude_code_event(s, event)
    acts = _activities(bridge)
    assert [a["content"]["status"] for a in acts] == ["searching", "searching", "done"]
    assert acts[0]["content"]["query"] == ""  # the block starts before its input streams
    assert acts[1]["content"]["query"] == "台北 天氣"
    assert acts[2]["content"] == {
        "status": "done",
        "query": "台北 天氣",
        "resultCount": 2,
        "results": [{"title": "a", "url": "https://a.example"}, {"title": "b", "url": "https://b.example"}],
    }
    assert all(
        a["activityType"] == "SEARCH" and a["activityId"] == "toolu_1" and a["messageId"] == "m1" for a in acts
    )


def test_search_without_results_or_budget_reports_failed(bridge: AgyBridge) -> None:
    s = _session(bridge)
    used_up = {"searchCount": 0, "results": ["Web search was not performed: this turn's web search budget is used up"]}
    bridge._handle_claude_code_event(s, _tool_call("x"))
    bridge._handle_claude_code_event(s, _tool_result(used_up))
    assert _activities(bridge)[-1]["content"]["status"] == "failed"
    bridge._handle_claude_code_event(s, _tool_call("y", "toolu_2"))
    bridge._handle_claude_code_event(s, _tool_result("Error: denied", "toolu_2", is_error=True))
    assert _activities(bridge)[-1]["content"] == {"status": "failed", "query": "y"}


def test_text_after_a_search_is_a_new_paragraph_and_kept_whole(bridge: AgyBridge) -> None:
    s = _session(bridge)
    for event in (
        _text("我先查一下。"),
        _tool_start(),
        _tool_call("台北 天氣"),
        _tool_result(FOUND),
        _text("今天晴，"),
        _text("26 度。"),
        _result("今天晴，26 度。"),  # the CLI's result holds only the last segment
    ):
        bridge._handle_claude_code_event(s, event)
    deltas = [e["text"] for e in bridge.events if e["type"] == "delta"]  # type: ignore[attr-defined]
    assert deltas == ["我先查一下。", "\n\n今天晴，", "26 度。"]
    done = bridge.events[-1]  # type: ignore[attr-defined]
    assert done["type"] == "done" and done["text"] == "我先查一下。\n\n今天晴，26 度。"
    assert bridge._transcripts["casual"][-1] == ("assistant", "我先查一下。\n\n今天晴，26 度。")
    # The next turn starts clean.
    assert s.turn_text == [] and s.turn_tool_calls == {} and not s.pending_break


def test_a_reply_without_tools_keeps_the_cli_result(bridge: AgyBridge) -> None:
    s = _session(bridge)
    bridge._handle_claude_code_event(s, _text("嗨"))
    bridge._handle_claude_code_event(s, _result("嗨！"))
    assert bridge.events[-1]["text"] == "嗨！"  # type: ignore[attr-defined]


def test_a_second_toolbar_run_goes_beside_the_first(bridge: AgyBridge, monkeypatch: pytest.MonkeyPatch) -> None:
    """A word's translation and its entry are asked for together; a new run ends both."""
    ended: list[Any] = []
    monkeypatch.setattr(bridge, "_start_session", lambda pid, _m, *_c: PresetSession(
        preset_id=pid, model=MODEL, proc=_FakeProc(), engine=ENGINE_CLAUDE_CODE  # type: ignore[arg-type]
    ))
    monkeypatch.setattr(bridge, "_write_user", lambda *_a: None)
    monkeypatch.setattr(bridge, "_terminate_session", lambda s, auto_clean=False: ended.append(s))

    def until(ready: Any) -> None:
        end = time.monotonic() + 5
        while not ready() and time.monotonic() < end:
            time.sleep(0.005)
        assert ready()

    got: list[str] = []

    def run(name: str, run_id: str = INLINE_RUN) -> None:
        bridge.run_inline_oneshot(
            name, "", MODEL, "", threading.Event(), lambda t, _e: got.append(f"{name}:{t}"),
            keep_standby=False, run_id=run_id,
        )

    def busy(pid: str) -> bool:
        return pid in bridge._sessions and bridge._sessions[pid].busy

    run("term")
    run("entry", INLINE_RUN_2)
    until(lambda: busy(INLINE_RUN) and busy(INLINE_RUN_2))
    first, second = bridge._sessions[INLINE_RUN], bridge._sessions[INLINE_RUN_2]
    bridge._handle_claude_code_event(first, _result("滿的"))
    until(lambda: first in ended)
    assert got == ["term:滿的"] and bridge._sessions[INLINE_RUN_2] is second and second not in ended
    run("next")
    until(lambda: second in ended and busy(INLINE_RUN))
    run("more", INLINE_RUN_2)
    run("chat", INLINE_RUN_CHAT)  # a word asked in the main window: none of the toolbar's
    until(lambda: busy(INLINE_RUN_2) and busy(INLINE_RUN_CHAT))
    chat = bridge._sessions[INLINE_RUN_CHAT]
    both = [bridge._sessions[INLINE_RUN], bridge._sessions[INLINE_RUN_2]]
    bridge.cancel_inline()
    assert all(s in ended for s in both) and INLINE_RUN_2 not in bridge._sessions
    assert chat not in ended
    bridge._handle_claude_code_event(chat, _result("滿"))
    until(lambda: chat in ended)
    assert got[-1] == "chat:滿"


def test_the_second_standby_goes_first(bridge: AgyBridge) -> None:
    waiting = _session(bridge, preset_id=INLINE_STANDBY_2, busy=False)
    bridge._reap_once(waiting.last_activity + agy_bridge.SECOND_IDLE_S - 1)
    assert INLINE_STANDBY_2 in bridge._sessions
    bridge._reap_once(waiting.last_activity + agy_bridge.SECOND_IDLE_S + 1)
    assert INLINE_STANDBY_2 not in bridge._sessions


def test_selection_toolbar_sessions_send_no_activity(bridge: AgyBridge) -> None:
    s = _session(bridge, preset_id=INLINE_RUN)
    for event in (_tool_start(), _tool_call("q"), _tool_result(FOUND)):
        bridge._handle_claude_code_event(s, event)
    assert _activities(bridge) == []


@pytest.mark.parametrize(
    ("tools", "mode"),
    [
        (["Read", "WebSearch", "Bash"], "dontAsk"),
        (["Read", "WebSearch", "WebFetch"], "dontAsk"),
        (["Read", "WebSearch"], "default"),
        (["Read", "WebSearch"], "bypassPermissions"),
    ],
)
def test_init_reporting_more_than_the_caps_ends_the_session(bridge: AgyBridge, tools: list[str], mode: str) -> None:
    s = _session(bridge)
    bridge._handle_claude_code_event(s, _init(tools, mode))
    assert s.refused and s.proc.terminated  # type: ignore[attr-defined]
    error = bridge.events[-1]  # type: ignore[attr-defined]
    assert error["type"] == "error" and error["messageId"] == "m1"
    # Whatever it prints afterwards is ignored.
    count = len(bridge.events)  # type: ignore[attr-defined]
    bridge._handle_claude_code_event(s, _text("late"))
    bridge._handle_claude_code_event(s, _tool_call("q"))
    assert len(bridge.events) == count  # type: ignore[attr-defined]


def test_init_before_any_turn_ends_the_session_quietly(bridge: AgyBridge) -> None:
    s = _session(bridge, busy=False)
    bridge._handle_claude_code_event(s, _init(["Read", "WebSearch", "Bash"]))
    assert s.refused and s.proc.terminated  # type: ignore[attr-defined]
    assert bridge.events == []  # type: ignore[attr-defined]


def test_init_matching_the_caps_keeps_the_session(bridge: AgyBridge) -> None:
    s = _session(bridge)
    bridge._handle_claude_code_event(s, _init(["Read", "WebSearch"]))
    bridge._handle_claude_code_event(s, _init(["Read", "WebSearch"]))  # per turn: idempotent
    assert not s.refused and not s.proc.terminated  # type: ignore[attr-defined]
    assert bridge.events == []  # type: ignore[attr-defined]


def test_plain_sessions_skip_the_init_check(bridge: AgyBridge) -> None:
    s = _session(bridge, caps=NO_CAPS)
    bridge._handle_claude_code_event(s, _init(["Read"], "default"))
    assert not s.refused


def test_restricted_plain_sessions_are_checked_too(bridge: AgyBridge) -> None:
    ok = _session(bridge, caps=NO_CAPS)
    ok.restricted_plain = True
    bridge._handle_claude_code_event(ok, _init(["Read"]))
    assert not ok.refused and bridge.events == []  # type: ignore[attr-defined]

    for tools, mode in ((["Read", "Bash"], "dontAsk"), (["Read"], "default")):
        s = _session(bridge, caps=NO_CAPS)
        s.restricted_plain = True
        bridge._handle_claude_code_event(s, _init(tools, mode))
        assert s.refused and s.proc.terminated  # type: ignore[attr-defined]
        assert "casual" not in bridge._sessions


def test_caps_need_claude_code_and_a_new_enough_cli(bridge: AgyBridge, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agy_bridge, "find_claude_executable", lambda: "claude.exe")
    monkeypatch.setattr(agy_bridge, "claude_code_supports_web_search", lambda _exe: True)
    assert bridge._resolve_caps(MODEL, SEARCH) == SEARCH
    assert bridge._resolve_caps("capi:claude-opus-5-5", SEARCH) == NO_CAPS
    assert bridge._resolve_caps("gemini-4-hydrogen-low", SEARCH) == NO_CAPS
    monkeypatch.setattr(agy_bridge, "claude_code_supports_web_search", lambda _exe: False)
    assert bridge._resolve_caps(MODEL, SEARCH) == NO_CAPS


def test_turning_search_on_starts_a_new_process_that_replays_the_chat(
    bridge: AgyBridge, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = _session(bridge, caps=NO_CAPS, busy=False)
    old.first_turn_sent = True
    bridge._transcripts["casual"] = [("user", "第一題"), ("assistant", "第一答")]
    fresh = PresetSession(preset_id="casual", model=MODEL, proc=_FakeProc(), engine=ENGINE_CLAUDE_CODE, caps=SEARCH)  # type: ignore[arg-type]
    started: list[SessionCaps] = []
    monkeypatch.setattr(bridge, "_resolve_caps", lambda _m, caps: caps)
    monkeypatch.setattr(bridge, "_start_session", lambda _p, _m, caps=NO_CAPS: started.append(caps) or fresh)
    bridge.send_message("casual", "m2", "今天新聞？", "", MODEL, caps=SEARCH)
    assert fresh.proc.written.wait(5)  # type: ignore[attr-defined]
    assert started == [SEARCH]
    assert old.proc.terminated  # type: ignore[attr-defined]
    payload = json.loads(fresh.proc.stdin.getvalue().splitlines()[0])["message"]["content"][0]["text"]  # type: ignore[attr-defined]
    assert "[Conversation so far]\nUser: 第一題\n\nAssistant: 第一答" in payload
    assert "WebSearch" in payload  # the tool line names the new tool


def test_same_caps_reuse_the_running_process(bridge: AgyBridge, monkeypatch: pytest.MonkeyPatch) -> None:
    s = _session(bridge, busy=False)
    monkeypatch.setattr(bridge, "_resolve_caps", lambda _m, caps: caps)
    monkeypatch.setattr(bridge, "_start_session", lambda *_a, **_k: pytest.fail("started a process"))
    bridge.send_message("casual", "m2", "再查一次", "", MODEL, caps=SEARCH)
    assert s.proc.written.wait(5)  # type: ignore[attr-defined]


def test_prewarm_replaces_an_idle_process_with_other_caps(bridge: AgyBridge, monkeypatch: pytest.MonkeyPatch) -> None:
    old = _session(bridge, caps=NO_CAPS, busy=False)
    fresh = PresetSession(preset_id="casual", model=MODEL, proc=_FakeProc(), engine=ENGINE_CLAUDE_CODE, caps=SEARCH)  # type: ignore[arg-type]
    warmed = threading.Event()
    monkeypatch.setattr(bridge, "_resolve_caps", lambda _m, caps: caps)
    monkeypatch.setattr(bridge, "_start_session", lambda _p, _m, caps=NO_CAPS: fresh)
    bridge._emit = lambda e: warmed.set() if e.get("statusText") == "warm" else None  # type: ignore[method-assign]
    bridge.prewarm("casual", "", MODEL, SEARCH)
    assert warmed.wait(5)
    assert bridge._sessions["casual"] is fresh
    assert old.proc.terminated  # type: ignore[attr-defined]


def test_log_counts_searches_without_queries(bridge: AgyBridge, caplog: pytest.LogCaptureFixture) -> None:
    s = _session(bridge)
    bridge._turn_log.start("m1", "casual", MODEL)
    caplog.set_level(logging.INFO, logger="flit")
    for event in (
        _tool_call("秘密 查詢 甲"),
        _tool_result(FOUND),
        _tool_call("秘密 查詢 乙", "toolu_2"),
        _tool_result(FOUND, "toolu_2"),
        _text("答案"),
        _result("答案"),
    ):
        bridge._handle_claude_code_event(s, event)
    line = next(r.getMessage() for r in caplog.records if "chat turn ok" in r.getMessage())
    assert "searches=2" in line
    assert "秘密" not in caplog.text


def _read(b: AgyBridge, session: PresetSession, *events: Any) -> None:
    session.proc.stdout = io.StringIO("".join(json.dumps(e) + "\n" for e in events))  # type: ignore[attr-defined]
    b._read_stdout(session)


ODD = {"type": "assistant", "message": "changed"}
RESULT = {"type": "result", "subtype": "success", "result": "晴", "usage": {"input_tokens": "x", "output_tokens": 4}}


def test_a_progress_event_of_another_shape_does_not_end_the_reply(bridge: AgyBridge) -> None:
    _read(bridge, _session(bridge), ODD, RESULT)
    done = [e for e in bridge.events if e["type"] in ("done", "error")]  # type: ignore[attr-defined]
    assert [(e["type"], e.get("text"), e.get("totalTokens")) for e in done] == [("done", "晴", 4)]


@pytest.mark.parametrize("caps, odd", [
    (SessionCaps(computer=True, work_folder="C:\\work"), ODD),
    (SEARCH, {"type": "system", "subtype": "init", "tools": ["Read"], "permissionMode": "dontAsk"}),
])
def test_an_event_flit_cannot_check_ends_the_session(
    bridge: AgyBridge, monkeypatch: pytest.MonkeyPatch, caps: SessionCaps, odd: dict[str, Any]
) -> None:
    def fail(*_a: Any) -> None:
        raise TypeError("odd")

    monkeypatch.setattr(bridge, "_check_claude_init", fail)
    session = _session(bridge, caps=caps)
    _read(bridge, session, odd, RESULT)
    ends = [e["type"] for e in bridge.events if e["type"] in ("done", "error")]  # type: ignore[attr-defined]
    assert ends == ["error"]
    assert session.proc.terminated and "casual" not in bridge._sessions  # type: ignore[attr-defined]
