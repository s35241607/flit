from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest

import engines
import model_store


@pytest.mark.parametrize(
    ("slug", "expected"),
    [
        ("cc:sonnet", (engines.ENGINE_CLAUDE_CODE, "sonnet")),
        ("capi:claude-opus-5-5", (engines.ENGINE_CLAUDE_API, "claude-opus-5-5")),
        ("codex:gpt-5", (engines.ENGINE_CODEX, "gpt-5")),
        ("gapi:gemini-2.5-flash", (engines.ENGINE_GEMINI_API, "gemini-2.5-flash")),
        ("Gemini 4 Hydrogen (Low)", (engines.ENGINE_AGY, "Gemini 4 Hydrogen (Low)")),
        ("", (engines.ENGINE_AGY, "")),
    ],
)
def test_split_engine(slug: str, expected: tuple[str, str]) -> None:
    assert engines.split_engine(slug) == expected


def test_split_effort() -> None:
    assert engines.split_effort("claude-opus-5-5@high") == ("claude-opus-5-5", "high")
    assert engines.split_effort("claude-sonnet-5-5")[1] == engines.QUICK_EFFORT
    # Legacy short aliases map to full model ids; the effort suffix is kept.
    model_store.save(engines.ENGINE_CLAUDE_CODE, [_cc("claude-opus-9")])
    base, effort = engines.split_effort("opus@max")
    assert base.startswith("claude-") and effort == "max"


@pytest.mark.parametrize("bad", ["sonnet&calc", "a|b", "x>y", "a b", "a\"b", ""])
def test_claude_code_command_rejects_shell_characters(bad: str) -> None:
    with pytest.raises(ValueError):
        engines.claude_code_command("claude.cmd", bad)
    with pytest.raises(ValueError):
        engines.claude_code_command("claude.cmd", bad, caps=engines.SessionCaps(web_search=True))


def test_claude_code_command_is_read_only() -> None:
    cmd = engines.claude_code_command("claude.cmd", "claude-sonnet-5-5[1m]", "low")
    assert cmd[cmd.index("--tools") + 1] == "Read"
    assert "--no-session-persistence" in cmd


def test_claude_code_command_without_caps_is_unchanged() -> None:
    assert engines.claude_code_command("claude.cmd", "claude-sonnet-5-5", "low") == [
        "claude.cmd",
        "-p",
        "--input-format", "stream-json",
        "--output-format", "stream-json",
        "--verbose",
        "--include-partial-messages",
        "--model", "claude-sonnet-5-5",
        "--effort", "low",
        "--tools", "Read",
        "--strict-mcp-config",
        "--disable-slash-commands",
        "--no-session-persistence",
        "--settings", '{"disableAllHooks": true}',
        "--system-prompt", engines.QUICK_SYSTEM_PROMPT,
    ]


def test_claude_code_command_restricted_plain() -> None:
    plain = engines.claude_code_command("claude.exe", "claude-haiku-5-5", "low")
    cmd = engines.claude_code_command("claude.exe", "claude-haiku-5-5", "low", restrict_plain=True)
    assert cmd[cmd.index("--tools") + 1] == "Read"
    assert cmd[cmd.index("--permission-mode") + 1] == "dontAsk"
    assert cmd[cmd.index("--permission-prompts") + 1] == "none"
    assert "--restricted" in cmd and "--allowedTools" not in cmd
    assert cmd[-1] == engines.QUICK_SYSTEM_PROMPT
    settings_raw = cmd[cmd.index("--settings") + 1]
    settings = json.loads(settings_raw)
    assert settings["disableAllHooks"] is True
    deny = settings["permissions"]["deny"]
    assert "Read(~/.ssh/**)" in deny and all(rule.startswith("Read(") for rule in deny)
    assert set(plain) - {plain[plain.index("--settings") + 1]} <= set(cmd)  # nothing of a plain session is lost
    # Capabilities win: the flag changes nothing for a search session.
    caps = engines.SessionCaps(web_search=True)
    assert engines.claude_code_command("claude.exe", "claude-haiku-5-5", "low", caps, restrict_plain=True) == (
        engines.claude_code_command("claude.exe", "claude-haiku-5-5", "low", caps)
    )


def test_deny_rules_stay_out_of_a_cmd_shim_when_a_path_is_unsafe_there(monkeypatch: pytest.MonkeyPatch) -> None:
    rules = ["Read(~/.ssh/**)", "Read(//c/Users/R&D/AppData/Local/Flit/settings.json)"]
    monkeypatch.setattr(engines, "deny_rules", lambda read_only=False: list(rules))
    for caps in (engines.NO_CAPS, engines.SessionCaps(web_search=True)):
        shim = engines.claude_code_command("claude.cmd", "claude-haiku-5-5", "low", caps, restrict_plain=True)
        assert json.loads(shim[shim.index("--settings") + 1]) == {"disableAllHooks": True}  # cmd.exe would run "D/..."
        assert "--restricted" in shim
        native = engines.claude_code_command("claude.exe", "claude-haiku-5-5", "low", caps, restrict_plain=True)
        assert json.loads(native[native.index("--settings") + 1])["permissions"]["deny"] == rules


def test_claude_code_command_with_web_search() -> None:
    caps = engines.SessionCaps(web_search=True)
    cmd = engines.claude_code_command("claude.cmd", "claude-haiku-5-5", "low", caps)
    assert cmd[cmd.index("--tools") + 1] == "Read,WebSearch"
    assert cmd[cmd.index("--allowedTools") + 1] == "WebSearch"
    assert cmd[cmd.index("--permission-mode") + 1] == "dontAsk"
    assert cmd[cmd.index("--permission-prompts") + 1] == "none"
    assert "--restricted" in cmd
    assert cmd[cmd.index("--system-prompt") + 1] == engines.SEARCH_SYSTEM_PROMPT
    plain = engines.claude_code_command("claude.cmd", "claude-haiku-5-5", "low")
    plain_settings = plain[plain.index("--settings") + 1]
    assert set(plain[:-1]) - {"Read", plain_settings} <= set(cmd)  # everything else of a plain session stays
    ws_settings_raw = cmd[cmd.index("--settings") + 1]
    ws_settings = json.loads(ws_settings_raw)
    assert ws_settings["disableAllHooks"] is True
    assert "Read(~/.ssh/**)" in ws_settings["permissions"]["deny"]
    flags = " ".join(x for x in cmd[:-1] if x != ws_settings_raw)  # all but the prompt text & deny JSON
    for never in ("WebFetch", "Bash", "PowerShell", "Write", "Edit", "bypassPermissions", "--dangerously"):
        assert never not in flags
    assert engines.claude_code_tools(caps) == ("Read", "WebSearch")
    assert engines.claude_code_tools(engines.NO_CAPS) == ("Read",)


def test_claude_code_command_with_computer_access(tmp_path_factory) -> None:
    folder = str(tmp_path_factory.mktemp("work"))
    caps = engines.SessionCaps(computer=True, work_folder=folder)
    cmd = engines.claude_code_command("claude.cmd", "claude-haiku-5-5", "low", caps)
    assert cmd[cmd.index("--tools") + 1] == "Read,Glob,Grep,Edit,Write,PowerShell"
    assert cmd[cmd.index("--permission-prompt-tool") + 1] == "stdio"
    assert "--restricted" in cmd
    assert cmd[cmd.index("--add-dir") + 1] == str(engines_scratch())
    # Nothing pre-approved, no mode that skips the user.
    for never in ("--allowedTools", "--permission-mode", "--permission-prompts", "WebFetch", "Bash", "--dangerously"):
        assert never not in cmd[:-1]
    settings = json.loads(cmd[cmd.index("--settings") + 1])
    assert settings["disableAllHooks"] is True
    assert "Read(~/.ssh/**)" in settings["permissions"]["deny"]
    prompt = cmd[cmd.index("--system-prompt") + 1]
    assert folder in prompt and "WebSearch" not in prompt
    # The reply language comes first: placed last, Haiku wrote the sentence before a tool
    # call in English when a Chinese request quoted an English command (1 run in 3).
    assert "language of the user's own words" in prompt.split("\n\n")[0]
    assert engines.claude_code_tools(caps) == ("Read", "Glob", "Grep", "Edit", "Write", "PowerShell")

    both = engines.SessionCaps(web_search=True, computer=True, work_folder=folder)
    cmd = engines.claude_code_command("claude.cmd", "claude-haiku-5-5", "low", both)
    # Searching joins the tools but is not pre-approved: each query goes to the user.
    assert cmd[cmd.index("--tools") + 1].endswith(",WebSearch")
    assert "--allowedTools" not in cmd and "dontAsk" not in cmd
    assert "WebSearch" in cmd[cmd.index("--system-prompt") + 1]


def engines_scratch():
    from storage import get_scratch_dir

    return get_scratch_dir()


def test_computer_access_needs_a_newer_cli(tmp_path, monkeypatch) -> None:
    exe = str(tmp_path / "claude.exe")
    (tmp_path / "claude.exe").write_text("x")
    monkeypatch.setattr(engines, "_claude_versions", {})
    monkeypatch.setattr(engines.subprocess, "run", lambda *a, **k: _Version("2.1.300"))
    assert engines.claude_code_supports_web_search(exe)
    assert not engines.claude_code_supports_computer(exe)
    monkeypatch.setattr(engines, "_claude_versions", {})
    (tmp_path / "claude_code_version.json").unlink(missing_ok=True)
    monkeypatch.setattr(engines.subprocess, "run", lambda *a, **k: _Version("2.1.337"))
    assert engines.claude_code_supports_computer(exe)


def test_parse_cli_version() -> None:
    assert engines.parse_cli_version("2.1.337 (Claude Code)\n") == (2, 1, 337)
    assert engines.parse_cli_version("claude") is None
    assert engines.parse_cli_version("") is None


class _Version:
    def __init__(self, text: str) -> None:
        self.stdout = text


def test_claude_code_version_is_remembered_until_the_cli_changes(tmp_path, monkeypatch) -> None:
    import os

    exe = str(tmp_path / "claude.exe")
    (tmp_path / "claude.exe").write_text("x")
    runs: list[Any] = []
    monkeypatch.setattr(engines, "_claude_versions", {})
    monkeypatch.setattr(engines.subprocess, "run", lambda *a, **k: runs.append(a) or _Version("2.1.337 (Claude Code)"))
    assert engines.claude_code_version(exe) == (2, 1, 337)
    assert engines.claude_code_version(exe) == (2, 1, 337)
    assert len(runs) == 1
    # A restart reads it from disk without starting the CLI.
    monkeypatch.setattr(engines, "_claude_versions", {})
    monkeypatch.setattr(engines.subprocess, "run", lambda *a, **k: pytest.fail("ran the CLI"))
    assert engines.claude_code_supports_web_search(exe)
    # An update replaces the executable (new mtime): asked again.
    os.utime(exe, (1_000_000, 1_000_000))
    monkeypatch.setattr(engines.subprocess, "run", lambda *a, **k: _Version("2.1.100 (Claude Code)"))
    assert engines.claude_code_version(exe) == (2, 1, 100)
    assert not engines.claude_code_supports_web_search(exe)


def test_failed_version_check_is_not_remembered(tmp_path, monkeypatch) -> None:
    exe = str(tmp_path / "claude.exe")
    (tmp_path / "claude.exe").write_text("x")
    monkeypatch.setattr(engines, "_claude_versions", {})

    def gone(*_a: Any, **_k: Any) -> Any:
        raise OSError("gone")

    monkeypatch.setattr(engines.subprocess, "run", gone)
    assert not engines.claude_code_supports_web_search(exe)
    monkeypatch.setattr(engines.subprocess, "run", lambda *a, **k: _Version("2.1.259"))
    assert engines.claude_code_supports_web_search(exe)
    assert not engines.claude_code_supports_web_search(None)


def test_web_search_outcome_counts_links() -> None:
    found = {
        "query": "q",
        "searchCount": 1,
        "results": [
            {"tool_use_id": "srvtoolu_1", "content": [{"title": "a", "url": "https://a"}, {"title": "b", "url": "https://b"}]},
            "summary",
        ],
    }
    assert engines.web_search_outcome(found) == 2
    assert engines.web_search_outcome({"searchCount": 1, "results": ["no links"]}) == 0
    # This turn's search budget was used up: no search ran.
    assert engines.web_search_outcome({"searchCount": 0, "results": ["Web search was not performed: …"]}) is None
    assert engines.web_search_outcome("Error: denied") is None
    assert engines.web_search_outcome({"results": "x"}) is None


def test_web_search_links_keeps_http_links_in_order() -> None:
    found = {
        "searchCount": 1,
        "results": [
            {
                "tool_use_id": "srvtoolu_1",
                "content": [
                    {"title": "  A\n page ", "url": "https://a.example/x"},
                    {"title": "dup", "url": "https://a.example/x"},
                    {"title": "script", "url": "javascript:alert(1)"},
                    {"title": "file", "url": "file:///C:/secret"},
                    {"url": "http://b.example"},
                    "not a link",
                ],
            },
            "summary",
            {"content": [{"title": "c", "url": "HTTPS://c.example"}]},
        ],
    }
    assert engines.web_search_links(found) == [
        {"title": "A page", "url": "https://a.example/x"},
        {"title": "", "url": "http://b.example"},
        {"title": "c", "url": "HTTPS://c.example"},
    ]
    assert len(engines.web_search_links(found, limit=2)) == 2
    many = {"results": [{"content": [{"title": str(i), "url": f"https://e.example/{i}"} for i in range(30)]}]}
    assert len(engines.web_search_links(many)) == engines.WEB_SEARCH_LINKS_MAX
    assert engines.web_search_links("Error: denied") == []
    assert engines.web_search_links({"results": "x"}) == []


def test_no_window_kwargs_hide_the_console() -> None:
    kw = engines._no_window_kwargs()
    assert kw["creationflags"] and kw["startupinfo"].wShowWindow == 0


# ---- model lists: asked from each engine, never written into Flit ------------------------

def _cc(model: str, **extra: object) -> dict[str, object]:
    return {"slug": f"cc:{model}", "label": f"Claude · {model}", "engine": engines.ENGINE_CLAUDE_CODE, **extra}


def _fake_claude(monkeypatch: pytest.MonkeyPatch, listed: list[str], aliases: dict[str, str]) -> list[str]:
    """A CLI that lists `listed` and resolves `aliases`; returns the log of what it was asked."""
    asked: list[str] = []

    def ask(exe: str, requests: list[dict[str, object]], model: str = "") -> dict[int, dict[str, object]]:
        asked.append(model or "list")
        if not model:
            models = [{"value": m, "resolvedModel": m, "displayName": m} for m in listed]
            return {0: {"response": {"models": models}}} if listed else {}
        return {
            0: {"response": {"applied": {"model": aliases.get(model, model)}}},
            1: {"subtype": "error", "error": "requires a plan"},
        }

    monkeypatch.setattr(engines, "_ask_claude", ask)
    return asked


def test_a_family_the_cli_leaves_out_is_resolved_by_the_cli(tmp_path, monkeypatch) -> None:
    _fake_claude(
        monkeypatch, ["claude-novel-1", "claude-sonnet-9", "claude-haiku-9"], {"opus": "claude-opus-9-1"}
    )
    out = engines.claude_code_models(str(tmp_path / "claude.exe"))
    # Fixed family order, an unknown family last; "fable" is not known to this CLI.
    assert [m["slug"] for m in out] == [
        "cc:claude-opus-9-1", "cc:claude-sonnet-9", "cc:claude-haiku-9", "cc:claude-novel-1",
    ]
    assert out[0]["label"] == "Claude · Opus 9.1"
    assert "requires a plan" in out[0]["description"]
    assert engines.resolve_claude_alias("opus") == "claude-opus-9-1"
    assert engines.split_effort("opus@max") == ("claude-opus-9-1", "max")
    assert engines.resolve_claude_alias("fable") == "fable"  # left to the CLI


def test_claude_models_are_asked_once_a_day_or_on_refresh(tmp_path, monkeypatch) -> None:
    exe = tmp_path / "claude.exe"
    exe.write_text("x")
    every = [f"claude-{f}-9" for f in engines.CLAUDE_FAMILIES]
    asked = _fake_claude(monkeypatch, every, {})
    engines.claude_code_models(str(exe))
    engines.claude_code_models(str(exe))
    assert asked == ["list"]
    engines.claude_code_models(str(exe), refresh=True)
    assert asked == ["list"] * 2
    os.utime(exe, (1_000_000, 1_000_000))  # an update replaces the executable
    engines.claude_code_models(str(exe))
    assert asked == ["list"] * 3
    now = time.time()
    monkeypatch.setattr(model_store.time, "time", lambda: now + engines.MODEL_LIST_TTL_S + 60)
    engines.claude_code_models(str(exe))
    assert asked == ["list"] * 4


def test_a_silent_cli_keeps_the_last_list(tmp_path, monkeypatch) -> None:
    exe = str(tmp_path / "claude.exe")
    _fake_claude(monkeypatch, [], {})
    # Never answered: the family names, which the CLI resolves itself.
    assert [m["slug"] for m in engines.claude_code_models(exe)] == [f"cc:{f}" for f in engines.CLAUDE_FAMILIES]
    model_store.save(engines.ENGINE_CLAUDE_CODE, [_cc("claude-opus-9")])
    assert [m["slug"] for m in engines.claude_code_models(exe, refresh=True)] == ["cc:claude-opus-9"]


def test_codex_models_come_from_its_app_server(tmp_path, monkeypatch) -> None:
    answer = {"model/list": {"data": [
        {"model": "gpt-9", "displayName": "GPT-9", "defaultReasoningEffort": "medium",
         "supportedReasoningEfforts": [{"reasoningEffort": "medium"}, {"reasoningEffort": "high"}]},
        {"model": "gpt-secret", "hidden": True},
    ]}}
    monkeypatch.setattr(engines, "_ask_codex", lambda exe, methods: answer)
    exe = str(tmp_path / "codex.exe")
    out = engines.codex_models(exe)
    assert [m["slug"] for m in out] == ["codex:gpt-9"]
    assert out[0]["defaultEffort"] == "medium"
    monkeypatch.setattr(engines, "_ask_codex", lambda exe, methods: {})
    assert engines.codex_models(exe, refresh=True) == out


_ON, _OFF = {"supported": True}, {"supported": False}
_API_MODELS = [
    {"id": "claude-opus-9", "display_name": "Claude Opus 9", "lifecycle": "active", "max_tokens": 128000,
     "capabilities": {"effort": {"supported": True, "low": _ON, "medium": _ON, "high": _ON, "xhigh": None, "max": _ON}}},
    {"id": "claude-haiku-9", "display_name": "Claude Haiku 9", "max_tokens": 32000,
     "capabilities": {"effort": {"supported": False, "low": _OFF, "medium": _OFF, "high": _OFF, "max": _OFF}}},
    {"id": "claude-opus-8", "display_name": "Claude Opus 8", "lifecycle": "deprecated", "capabilities": None},
]


@pytest.fixture
def models_server(monkeypatch):
    """A stand-in for GET /v1/models, two models a page. Yields (requests, redirect)."""
    seen: list[tuple[str, str | None, str | None]] = []
    redirect: list[str] = []

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen.append((self.path, self.headers.get("Authorization"), self.headers.get("anthropic-version")))
            if redirect:
                self.send_response(302)
                self.send_header("Location", redirect[0])
                self.end_headers()
                return
            page = _API_MODELS[2:] if "after_id=claude-haiku-9" in self.path else _API_MODELS[:2]
            body = json.dumps({"data": page, "has_more": page[0] is _API_MODELS[0], "last_id": page[-1]["id"]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_CUSTOM_HEADERS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{server.server_port}/")
    yield seen, redirect
    server.shutdown()
    server.server_close()


def test_a_key_lists_the_api_models_without_the_sdk(models_server, monkeypatch) -> None:
    seen, redirect = models_server
    monkeypatch.setitem(sys.modules, "anthropic", None)  # importing it fails
    assert engines._claude_api_list("sk-test") == _API_MODELS
    assert [path for path, _key, _version in seen] == [
        "/v1/models?limit=100", "/v1/models?limit=100&after_id=claude-haiku-9",
    ]
    assert {(key, version) for _path, key, version in seen} == {("Bearer sk-test", engines.CLAUDE_API_VERSION)}
    # Sent elsewhere, the key does not go along; the list last seen stays.
    out = engines.claude_api_models("sk-test")
    seen.clear()
    redirect.append("/elsewhere")
    assert engines.claude_api_models("sk-test", refresh=True) == out
    assert len(seen) == 1


@pytest.mark.parametrize("name", ["ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_CUSTOM_HEADERS"])
def test_other_credentials_are_left_to_the_sdk(models_server, monkeypatch, name: str) -> None:
    from types import SimpleNamespace as NS

    listed = [NS(model_dump=lambda mode, m=m: m) for m in _API_MODELS]
    client = NS(models=NS(list=lambda limit: iter(listed)))
    monkeypatch.setitem(sys.modules, "anthropic", NS(Anthropic=lambda **kw: client))
    monkeypatch.setenv(name, "x: y")
    assert engines._claude_api_list("sk-test") == _API_MODELS
    assert models_server[0] == []


def test_claude_api_models_and_their_limits(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(engines, "_claude_api_list", lambda key: _API_MODELS)
    out = engines.claude_api_models("sk-test")
    assert [m["slug"] for m in out] == ["capi:claude-opus-9", "capi:claude-haiku-9"]
    assert out[0]["efforts"] == ["low", "medium", "high", "max"]
    assert engines.claude_api_limits("claude-haiku-9") == (False, 32000)
    assert engines.claude_api_limits("not-listed") == (True, 0)
    # The key itself is never written with the list.
    assert "sk-test" not in (model_store._path()).read_text(encoding="utf-8")
    monkeypatch.setattr(engines, "claude_api_connected", lambda key: False)
    assert engines.claude_api_models("") == []


def test_gemini_versions_sort_as_numbers() -> None:
    ids = ["gemini-9-pro", "gemini-10-pro", "gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-flash"]
    assert sorted(ids, key=engines._version_key, reverse=True)[:3] == [
        "gemini-10-pro", "gemini-9-pro", "gemini-2.5-flash-lite",
    ]


def test_default_model_is_picked_from_what_is_there() -> None:
    agy = [
        {"slug": "a", "label": "Gemini Big (Low)"}, {"slug": "b", "label": "Gemini Small (High)"},
        {"slug": "c", "label": "Gemini Small (Low)"}, {"slug": "d", "label": "Claude X (Low)"},
    ]
    cc = [_cc("claude-opus-9"), _cc("claude-sonnet-9")]
    assert engines.pick_default_model([*agy, *cc]) == "c"
    assert engines.pick_default_model(cc) == "cc:claude-sonnet-9"
    assert engines.pick_default_model([{"slug": "codex:x", "label": "X", "engine": "codex"}]) == "codex:x"
    assert engines.pick_default_model([]) == ""


def test_claude_usage_is_asked_from_the_cli(tmp_path, monkeypatch) -> None:
    exe = str(tmp_path / "claude.exe")
    monkeypatch.setattr(engines, "find_claude_executable", lambda: exe)
    monkeypatch.setattr(engines.subprocess, "run", lambda *a, **k: pytest.fail("signed in: no second process"))
    engines.record_claude_rate_limit({"rateLimitType": "five_hour", "utilization": 0.0})  # an old reply's
    limits = {
        "five_hour": {"utilization": 15, "resets_at": "2027-01-01T10:00:00.5+00:00"},
        "seven_day": {"utilization": 1, "resets_at": None},  # 1 is one percent here, not all of it
        "seven_day_opus": None,
        "extra_usage": {"utilization": 50},
    }
    monkeypatch.setattr(engines, "_ask_claude", lambda exe, requests, model="": {
        1: {"response": {"subscription_type": "max", "rate_limits": limits}},
    })
    group = engines.claude_code_quota()
    assert group["name"] == "Claude（Max 方案）"
    assert [(b["window"], b["percent"]) for b in group["buckets"]] == [("5h", 85), ("weekly", 99)]
    assert group["buckets"][0]["resetTime"] == "2027-01-01T10:00:00Z"


def test_claude_usage_falls_back_to_the_last_reply(tmp_path, monkeypatch) -> None:
    from types import SimpleNamespace as NS

    monkeypatch.setattr(engines, "find_claude_executable", lambda: str(tmp_path / "claude.exe"))
    monkeypatch.setattr(engines, "_ask_claude", lambda exe, requests, model="": {1: {"subtype": "error"}})
    status = {"loggedIn": True, "subscriptionType": "pro"}
    monkeypatch.setattr(engines.subprocess, "run", lambda *a, **k: NS(stdout=json.dumps(status)))
    engines.record_claude_rate_limit({"rateLimitType": "five_hour", "utilization": 0.25})
    group = engines.claude_code_quota()
    assert (group["status"], [b["percent"] for b in group["buckets"]]) == ("ok", [75])
    status["loggedIn"] = False
    assert engines.claude_code_quota()["status"] == "disconnected"


def test_cli_stamps_change_with_an_update(tmp_path, monkeypatch) -> None:
    exe = tmp_path / "claude.exe"
    exe.write_text("x")
    monkeypatch.setattr(engines, "find_claude_executable", lambda: str(exe))
    monkeypatch.setattr(engines, "find_codex_executable", lambda: None)
    before = engines.cli_stamps(None)
    assert before == engines.cli_stamps(None)
    assert before[engines.ENGINE_CODEX] == before[engines.ENGINE_AGY] == ""
    os.utime(exe, (1_000_000, 1_000_000))
    assert engines.cli_stamps(None) != before


def test_no_model_version_is_written_into_flit() -> None:
    """Every list is dynamic: a model name in the source would go stale. Comments and
    docstrings may give examples; tests may too."""
    import io
    import tokenize

    app = Path(engines.__file__).parent
    name = re.compile(r"(claude|gemini|gpt)-(\w+-)?\d|\b(opus|sonnet|haiku|fable|gemini|gpt)[ -]\d", re.I)
    bad: list[str] = []
    for path in app.glob("*.py"):
        line_start = True
        for tok in tokenize.generate_tokens(io.StringIO(path.read_text(encoding="utf-8")).readline):
            if tok.type == tokenize.STRING and not line_start and name.search(tok.string):
                bad.append(f"{path.name}:{tok.start[0]}")
            if tok.type not in (tokenize.COMMENT, tokenize.NL):
                line_start = tok.type in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT)
    for path in (app / "ui_src" / "src").rglob("*"):
        if path.suffix not in (".ts", ".vue") or "__tests__" in path.parts:
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            code = re.sub(r"(^\s*(//|/?\*|<!--).*)|(\s//.*)", "", line)
            if name.search(code):
                bad.append(f"{path.name}:{n}")
    assert not bad, bad



def test_one_engine_with_an_odd_answer_does_not_hide_the_others(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engines, "find_claude_executable", lambda: None)
    monkeypatch.setattr(engines, "find_codex_executable", lambda: "codex.exe")
    monkeypatch.setattr(engines, "_ask_codex", lambda _exe, _methods: {"model/list": {"data": ["odd"]}})
    monkeypatch.setattr(engines, "gemini_api_models", lambda _key, _refresh: [{"slug": "gapi:x", "label": "x"}])
    monkeypatch.setattr(engines, "claude_api_models", lambda _key, _refresh: [])
    assert [m["slug"] for m in engines.extra_models("key", refresh=True)] == ["gapi:x"]
