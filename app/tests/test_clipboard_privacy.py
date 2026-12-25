"""Flit's own clipboard writes on the way into another window stay out of clipboard
history, the cloud clipboard and clipboard managers (SECURITY.md). The Win32 calls
are faked: the real clipboard is never touched."""
from __future__ import annotations

import pytest

import hotkey


@pytest.fixture
def fake_clipboard(monkeypatch: pytest.MonkeyPatch) -> dict[int, bytes]:
    board: dict[int, bytes] = {}
    names: dict[str, int] = {}

    def register(name: str) -> int:
        return names.setdefault(name, 0xC000 + len(names))

    def set_bytes(fmt: int, data: bytes) -> bool:
        board[fmt] = data
        return True

    monkeypatch.setattr(hotkey, "_open_clipboard", lambda: True)
    monkeypatch.setattr(hotkey.user32, "EmptyClipboard", lambda: board.clear() or True)
    monkeypatch.setattr(hotkey.user32, "CloseClipboard", lambda: True)
    monkeypatch.setattr(hotkey.user32, "RegisterClipboardFormatW", register)
    monkeypatch.setattr(hotkey, "_set_clipboard_bytes", set_bytes)
    return board


def _private_formats(board: dict[int, bytes]) -> set[str]:
    register = hotkey.user32.RegisterClipboardFormatW  # the fake, while the fixture is on
    return {name for name, _ in hotkey.PRIVATE_CLIPBOARD_FORMATS if register(name) in board}


def test_private_write_carries_every_exclusion_format(fake_clipboard: dict[int, bytes]) -> None:
    assert hotkey.set_clipboard_text("回覆", private=True)
    assert fake_clipboard[hotkey.CF_UNICODETEXT] == "回覆\0".encode("utf-16le")
    assert _private_formats(fake_clipboard) == {
        "ExcludeClipboardContentFromMonitorProcessing",
        "CanIncludeInClipboardHistory",
        "CanUploadToCloudClipboard",
    }
    register = hotkey.user32.RegisterClipboardFormatW
    assert fake_clipboard[register("CanIncludeInClipboardHistory")] == b"\0\0\0\0"


def test_explicit_copy_stays_a_normal_copy(fake_clipboard: dict[int, bytes]) -> None:
    assert hotkey.set_clipboard_text("複製這段")
    assert _private_formats(fake_clipboard) == set()


def test_private_copy_never_falls_back_to_clip_exe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hotkey, "set_clipboard_text", lambda text, private=False: False)
    ran: list[object] = []
    monkeypatch.setattr(hotkey.subprocess, "run", lambda *a, **k: ran.append(a))
    hotkey.copy_to_clipboard("secret", private=True)
    assert ran == []
    hotkey.copy_to_clipboard("plain")
    assert len(ran) == 1


def _paste_fakes(monkeypatch: pytest.MonkeyPatch, writes: list[bool], reach: bool = True) -> list[tuple]:
    """Fake the clipboard write (one result per try), the activation and the keys."""
    keys: list[tuple] = []
    results = list(writes)
    monkeypatch.setattr(hotkey, "set_clipboard_text", lambda text, private=False: results.pop(0))
    monkeypatch.setattr(hotkey, "activate_window", lambda hwnd: reach)
    monkeypatch.setattr(hotkey, "_release_modifiers", lambda: None)
    monkeypatch.setattr(hotkey.time, "sleep", lambda _s: None)
    monkeypatch.setattr(hotkey.user32, "keybd_event", lambda *a: keys.append(a))
    return keys


def test_paste_never_sends_ctrl_v_without_the_text_on_the_clipboard(monkeypatch: pytest.MonkeyPatch) -> None:
    keys = _paste_fakes(monkeypatch, [False, False])
    assert hotkey.paste_text(42, "結果") == hotkey.PASTE_FAILED  # (it would paste what was there before)
    assert keys == [] and hotkey.paste_text(42, "") == hotkey.PASTE_FAILED


def test_paste_tries_the_clipboard_a_second_time(monkeypatch: pytest.MonkeyPatch) -> None:
    keys = _paste_fakes(monkeypatch, [False, True])
    assert hotkey.paste_text(42, "結果") == hotkey.PASTED
    assert [k[0] for k in keys] == [hotkey.VK_CONTROL, ord("V"), ord("V"), hotkey.VK_CONTROL]


def test_paste_reports_copied_when_the_window_cannot_be_reached(monkeypatch: pytest.MonkeyPatch) -> None:
    keys = _paste_fakes(monkeypatch, [True], reach=False)
    assert hotkey.paste_text(42, "結果") == hotkey.PASTE_COPIED and keys == []
    _paste_fakes(monkeypatch, [True])
    assert hotkey.paste_text(0, "結果") == hotkey.PASTE_COPIED  # no window to paste into
    _paste_fakes(monkeypatch, [True])
    assert hotkey.paste_text(42, "結果") == hotkey.PASTED
