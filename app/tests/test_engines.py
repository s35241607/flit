from __future__ import annotations

import json
from typing import Any

import pytest

import engines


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


def test_claude_models_cache_skips_the_cli_for_a_day(tmp_path, monkeypatch) -> None:
    import engines

    exe = tmp_path / "claude.exe"
    exe.write_text("x")
    models = [{"slug": "cc:claude-test", "label": "Claude · Test", "engine": "claude-code"}]
    monkeypatch.setattr(engines, "_claude_code_models_cache", None)
    engines._save_claude_models_cache(str(exe), models)
    assert engines._load_claude_models_cache(str(exe)) == models
    # The CLI is never started on a cache hit.
    monkeypatch.setattr(engines.subprocess, "Popen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("spawned")))
    assert engines._claude_code_models(str(exe)) == models


def test_claude_models_cache_expires_and_follows_updates(tmp_path, monkeypatch) -> None:
    import os
    import engines

    exe = tmp_path / "claude.exe"
    exe.write_text("x")
    models = [{"slug": "cc:claude-test"}]
    engines._save_claude_models_cache(str(exe), models)
    # An update replaces the executable: its mtime changes.
    os.utime(exe, (1_000_000, 1_000_000))
    assert engines._load_claude_models_cache(str(exe)) is None
    engines._save_claude_models_cache(str(exe), models)
    real_time = engines.time.time
    monkeypatch.setattr(engines.time, "time", lambda: real_time() + engines.CLAUDE_MODELS_CACHE_TTL_S + 1)
    assert engines._load_claude_models_cache(str(exe)) is None
    assert engines._load_claude_models_cache(str(tmp_path / "other.exe")) is None
