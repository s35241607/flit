"""Standalone Flit: data moved from the Antigravity plugin build, the launcher's restart
policy, the old login entry, and the engine picked when agy is missing."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

import hotkey
import launcher
import storage


def _legacy(tmp_path: Path) -> Path:
    legacy = tmp_path / "legacy" / "data"
    (legacy / "history").mkdir(parents=True)
    (legacy / "plugins").mkdir()
    (legacy / "scratch").mkdir()
    (legacy / "history" / "2026-12.jsonl").write_text('{"id": "a"}\n', encoding="utf-8")
    (legacy / "plugins" / "hello.py").write_text("PLUGIN = {}\n", encoding="utf-8")
    (legacy / "scratch" / "paste.png").write_bytes(b"png")
    (legacy / "switcher_stats.json").write_text("{}", encoding="utf-8")
    (legacy / "flit.log").write_text("old log", encoding="utf-8")
    settings = {
        "theme": "sakura-night",
        "geminiApiKey": "dpapi:abc",
        "trustedPlugins": {
            str(legacy / "plugins" / "hello.py"): "sha-1",
            "D:\\elsewhere\\other.py": "sha-2",
        },
    }
    (legacy / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    return legacy


def test_migration_copies_settings_history_and_plugins(tmp_path: Path) -> None:
    legacy = _legacy(tmp_path)
    target = tmp_path / "Flit"
    assert storage.migrate_legacy_data(legacy, target) == "copied"
    moved = json.loads((target / "settings.json").read_text(encoding="utf-8"))
    assert moved["theme"] == "sakura-night"
    assert moved["geminiApiKey"] == "dpapi:abc"  # DPAPI is per user: still readable
    # The trusted plugin follows its file; a path outside the old folder is kept as is.
    assert moved["trustedPlugins"] == {
        str(target / "plugins" / "hello.py"): "sha-1",
        "D:\\elsewhere\\other.py": "sha-2",
    }
    assert (target / "history" / "2026-12.jsonl").read_text(encoding="utf-8") == '{"id": "a"}\n'
    assert (target / "plugins" / "hello.py").exists()
    assert (target / "switcher_stats.json").exists()
    assert (target / storage.MIGRATION_MARKER).exists()
    # Scratch images and old logs stay behind; the old folder is untouched.
    assert not (target / "scratch").exists()
    assert not (target / "flit.log").exists()
    assert (legacy / "settings.json").exists()


def test_migration_never_overwrites_flit_settings(tmp_path: Path) -> None:
    legacy = _legacy(tmp_path)
    target = tmp_path / "Flit"
    target.mkdir()
    (target / "settings.json").write_text('{"theme": "paper"}', encoding="utf-8")
    assert storage.migrate_legacy_data(legacy, target) == "present"
    assert json.loads((target / "settings.json").read_text(encoding="utf-8")) == {"theme": "paper"}


def test_migration_without_legacy_data(tmp_path: Path) -> None:
    assert storage.migrate_legacy_data(tmp_path / "missing", tmp_path / "Flit") == "none"
    assert not (tmp_path / "Flit").exists()


def test_migrated_plugin_stays_trusted(tmp_path: Path, data_dir: Path) -> None:
    """The moved trustedPlugins key matches how plugin_loader names the file."""
    legacy = _legacy(tmp_path)
    assert storage.migrate_legacy_data(legacy, storage.data_dir_path()) == "copied"
    trusted = storage.load_settings()["trustedPlugins"]
    assert str(storage.get_plugins_dir() / "hello.py") in trusted


def test_the_launcher_stays_small_and_turns_its_log_over(tmp_path: Path) -> None:
    code = (
        "import sys, launcher; launcher._setup_logging(); launcher.log.info('up');"
        "print([m for m in ('storage', 'word_card', 'logging.handlers') if m in sys.modules])"
    )
    (tmp_path / "launcher.log").write_text("x" * (launcher.MAX_LOG_BYTES + 1), encoding="utf-8")
    out = subprocess.run([sys.executable, "-c", code], cwd=launcher.APP_DIR, capture_output=True, text=True, timeout=60)
    assert out.stdout.strip() == "[]", out.stderr
    assert (tmp_path / "launcher.log.1").stat().st_size > launcher.MAX_LOG_BYTES
    assert (tmp_path / "launcher.log").read_text(encoding="utf-8").endswith("up\n")


def test_data_dir_defaults_to_local_appdata(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("FLIT_DATA_DIR", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert storage.data_dir_path() == tmp_path / "Flit"


def test_restart_policy_backs_off_then_gives_up() -> None:
    policy = launcher.RestartPolicy(max_crashes=5, window_s=120)
    delays = [policy.next_delay(t) for t in (0, 1, 2, 3)]
    assert delays == [1, 2, 4, 8]
    assert policy.next_delay(4) is None


def test_restart_policy_forgets_old_crashes() -> None:
    policy = launcher.RestartPolicy(max_crashes=3, window_s=60)
    assert policy.next_delay(0) == 1
    assert policy.next_delay(10) == 2
    # Both earlier crashes are older than the window: counts from one again.
    assert policy.next_delay(100) == 1


def test_supervisor_restarts_after_a_crash_and_stops_on_clean_exit(monkeypatch: pytest.MonkeyPatch) -> None:
    codes = iter([3, 0])
    started: list[list[str]] = []

    class FakeProc:
        def __init__(self, args: list[str], cwd: str) -> None:
            started.append(args)

        def wait(self) -> int:
            return next(codes)

    monkeypatch.setattr(launcher.subprocess, "Popen", FakeProc)
    monkeypatch.setattr(launcher.time, "sleep", lambda _s: None)
    monkeypatch.setattr(launcher, "_shutting_down", lambda: False)
    assert launcher.run_supervised(show_first=True) == 0
    assert len(started) == 2
    assert "--supervised" in started[0] and "--show" in started[0]
    assert "--show" not in started[1]  # a restart comes back hidden


def test_supervisor_does_not_restart_during_shutdown(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[list[str]] = []

    class FakeProc:
        def __init__(self, args: list[str], cwd: str) -> None:
            started.append(args)

        def wait(self) -> int:
            return 1

    monkeypatch.setattr(launcher.subprocess, "Popen", FakeProc)
    monkeypatch.setattr(launcher, "_shutting_down", lambda: True)
    assert launcher.run_supervised(show_first=False) == 0
    assert len(started) == 1


def test_legacy_login_entry_is_replaced(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path))
    startup = hotkey._startup_dir()
    startup.mkdir(parents=True)
    (startup / "AntigravityQuickChat.vbs").write_text("old", encoding="utf-16")
    assert hotkey.retire_legacy_startup(Path("C:/Flit/pythonw.exe"), Path("C:/Flit/launcher.py")) is True
    assert not (startup / "AntigravityQuickChat.vbs").exists()
    script = (startup / "Flit.vbs").read_text(encoding="utf-16")
    assert "launcher.py" in script
    assert hotkey.get_startup_enabled() is True
    # Nothing to do the second time.
    assert hotkey.retire_legacy_startup(Path("C:/Flit/pythonw.exe"), Path("C:/Flit/launcher.py")) is False


def test_no_legacy_login_entry_leaves_login_start_off(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert hotkey.retire_legacy_startup(Path("C:/p.exe"), Path("C:/l.py")) is False
    assert hotkey.get_startup_enabled() is False


