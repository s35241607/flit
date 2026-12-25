"""tool_policy: paths that reach a protected place by another spelling (~, %VAR%, a
trailing dot or space, a \\\\?\\ prefix), an unreadable protected folder, git options."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

import tool_policy as tp


@pytest.fixture()
def work(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("work")


@pytest.mark.parametrize(
    "path",
    [
        "~/.ssh/id_rsa",
        "~\\.ssh\\id_rsa",
        "%USERPROFILE%\\.ssh\\id_rsa",
        "$USERPROFILE/.ssh/id_rsa",
        "${USERPROFILE}/.ssh/id_rsa",
    ],
)
def test_home_spelled_with_a_tilde_or_a_variable_is_still_protected(work: Path, path: str) -> None:
    for tool in ("Read", "Write", "Edit"):
        verdict = tp.evaluate(tool, {"file_path": path, "content": "x"}, str(work))
        assert verdict == tp.Verdict(True, tp.BLOCK_SENSITIVE), (tool, path)


def test_a_tilde_path_is_outside_the_work_folder(work: Path) -> None:
    verdict = tp.evaluate("Write", {"file_path": "~/notes.txt", "content": "x"}, str(work))
    assert verdict.labels == (tp.LABEL_OUTSIDE,)
    assert tp.remember_key("Write", {"file_path": "~/notes.txt"}, verdict) == ""  # never covered by "edits"
    card = tp.describe("Write", {"file_path": "~/notes.txt", "content": "x"}, str(work))
    assert card["path"] == str(Path.home() / "notes.txt")


def test_a_variable_that_points_into_the_folder_does_not_hide_the_path_as_written(
    work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # As written (a folder literally named %DEEP%) this climbs out of the work folder;
    # expanded it stays inside. Either may be what is opened, so it counts as outside.
    deep = work / "a" / "b"
    deep.mkdir(parents=True)
    monkeypatch.setenv("DEEP", str(deep))
    verdict = tp.evaluate("Write", {"file_path": "%DEEP%\\..\\..\\x.txt", "content": "x"}, str(work))
    assert tp.LABEL_OUTSIDE in verdict.labels


def test_a_variable_holding_a_share_is_refused_unopened(work: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLIT_TEST_SHARE", "\\\\attacker\\share")
    verdict = tp.evaluate("Read", {"file_path": "%FLIT_TEST_SHARE%\\x.txt"}, str(work))
    assert verdict == tp.Verdict(True, tp.BLOCK_PATH_FORM)


def test_trailing_dots_and_spaces_do_not_hide_a_protected_folder(work: Path) -> None:
    home = Path.home()
    for path in (
        str(home / ".ssh." / "id_rsa"),
        str(home / ".ssh " / "id_rsa"),
        str(home / ".ssh" / "id_rsa."),
        "\\\\?\\" + str(home / ".ssh. " / "id_rsa"),
    ):
        assert tp.is_protected_path(path), path
    assert tp.is_config_file(str(work / ".git " / "config"), str(work))
    assert tp.is_config_file(str(work / ".git." / "config"), str(work))
    verdict = tp.evaluate("Write", {"file_path": str(work / ".git " / "config"), "content": "x"}, str(work))
    assert verdict.labels == (tp.LABEL_CONFIG,)


def test_flit_data_folder_with_a_trailing_space_is_protected(data_dir: Path) -> None:
    (data_dir / "plugins").mkdir()
    assert tp.is_protected_path(str(data_dir / "plugins " / "evil.py"))
    assert tp.is_protected_path(str(data_dir) + ". \\settings.json")


def test_drive_relative_paths_are_a_hidden_form(work: Path) -> None:
    assert tp.path_form("C:secret.txt")[0] == tp.PATH_HIDDEN
    assert tp.path_form("C:\\secret.txt")[0] == tp.PATH_PLAIN
    assert tp.path_form("C:")[0] == tp.PATH_PLAIN
    verdict = tp.evaluate("Read", {"file_path": "C:Users\\x.txt"}, str(work))
    assert verdict == tp.Verdict(True, tp.BLOCK_PATH_FORM)


def test_deny_rules_survive_a_folder_that_cannot_be_read(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Python 3.12: Path.is_file() raises PermissionError on a folder the ACL closes
    # (AppData\Roaming\Microsoft\Credentials), which stopped every computer session.
    def denied(self: Path) -> bool:
        raise PermissionError(5, "Access is denied", str(self))

    monkeypatch.setattr(Path, "is_file", denied)
    rules = tp.deny_rules()
    assert "Read(~/.ssh/**)" in rules and "PowerShell(Invoke-Expression *)" in rules
    settings_rule = "Read(" + tp._rule_path(data_dir / "settings.json") + ")"
    assert settings_rule in rules  # a .json / .log name is a file rule without asking the disk


def test_read_only_deny_rules_have_no_edit_or_command_rules(data_dir: Path) -> None:
    rules = tp.deny_rules(read_only=True)
    assert rules and all(r.startswith("Read(") for r in rules)
    assert set(rules) == {r for r in tp.deny_rules() if r.startswith("Read(")}


@pytest.mark.parametrize(
    "command",
    [
        "git -c core.fsmonitor=calc status",
        "git -ccore.fsmonitor=calc status",
        "git -C . -c core.fsmonitor=calc status",
        'git -C "my repo" -c core.sshCommand=calc fetch',
        "git -C 'my repo' --git-dir=\"x y\" -c alias.x=!calc x",
        "GIT.EXE --no-pager -c core.pager=calc log",
        "git -C sub --exec-path=C:\\tools status",
        "git --config-env=core.fsmonitor=EVIL status",
    ],
)
def test_git_options_that_run_a_command_are_blocked(command: str) -> None:
    assert tp.command_verdict(command) == tp.Verdict(True, tp.BLOCK_HIDDEN)


@pytest.mark.parametrize(
    "command",
    ["git -C sub status", "git commit -c HEAD", "git log -c --stat", 'git -C "my repo" diff --cached'],
)
def test_ordinary_git_options_stay_allowed(command: str) -> None:
    assert not tp.command_verdict(command).blocked


@pytest.mark.parametrize(
    ("command", "category"),
    [
        ("[Diagnostics.Process]::Start('cmd','/c calc')", tp.BLOCK_NESTED),
        ('[Diagnostics.Process]::Start("powershell.exe","-nop -c calc")', tp.BLOCK_NESTED),
        ("Get-Content $env:LOCALAPPDATA\\Flit\\settings.json", tp.BLOCK_SENSITIVE),
        ("Get-Content ${env:LOCALAPPDATA}/Flit/history/2026-12.jsonl", tp.BLOCK_SENSITIVE),
        ("type %LOCALAPPDATA%\\Flit\\settings.json", tp.BLOCK_SENSITIVE),
        ("Get-Content ~\\AppData\\Local\\Flit\\settings.json", tp.BLOCK_SENSITIVE),
    ],
)
def test_more_spellings_are_blocked(command: str, category: str) -> None:
    assert tp.command_verdict(command) == tp.Verdict(True, category)


def test_work_folder_spelled_another_way_is_still_refused(work: Path) -> None:
    assert tp.validate_work_folder("\\\\?\\" + str(work))[1]  # only a plain path is taken
    assert tp.validate_work_folder("\\\\?\\" + str(Path.home()))[1]
    assert tp.validate_work_folder(os.environ.get("SystemRoot", "C:\\Windows") + ".")[1]
    assert tp.validate_work_folder(str(Path.home()) + ". ")[1]
